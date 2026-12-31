"""Instalador local Windows: backup e migracao especifica da Smart-tec Persianas.

Execute no checkout ERP, com Git e PostgreSQL 18 instalados. Nao faz deploy,
nao transmite notas, nao altera configuracoes fiscais ou credenciais.
"""
from datetime import datetime
from getpass import getpass
from hashlib import sha256
from pathlib import Path
from urllib.parse import unquote, urlsplit
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import unicodedata

DATABASE = "smarttec_persianas_prod"
INSTANCE = "dpg-dbl3mj6tlv9c73cpgao0-a"
COMMIT = "a91d6f4f68cac8c24cbc1a59612fd066d785e85c"
MIGRATION = "migrations/20261230_integracao_visita_comercial_up.sql"
SQL_SHA256 = "7624106e0501e587697a0e155a639ab6749546fa122b3992645bb5a52543fb47"
TABLES = ("integracao_visita_empresas", "integracao_visita_acessos", "integracao_visita_solicitacoes")


def fail(message):
    raise RuntimeError(message)


def migration_sql():
    data = subprocess.run(["git", "show", f"{COMMIT}:{MIGRATION}"], check=True,
                          capture_output=True).stdout
    if sha256(data).hexdigest() != SQL_SHA256:
        fail("SQL divergente. Operacao interrompida.")
    sql = data.decode("utf-8")
    if not sql.rstrip().endswith("COMMIT;") or sql.count("COMMIT;") != 1:
        fail("Migracao nao esta no formato revisado.")
    return sql


def env_for_url(value):
    try:
        url = urlsplit(value.strip())
        port = url.port or 5432
        host = url.hostname or ""
        db = unquote(url.path.lstrip("/"))
        username, password = unquote(url.username or ""), unquote(url.password or "")
        if (url.scheme not in ("postgres", "postgresql") or not host.startswith(INSTANCE + ".")
                or not host.endswith(".render.com") or db != DATABASE or port != 5432
                or not username or not password or url.fragment):
            fail("URL externa nao corresponde a instancia de producao esperada.")
    except ValueError:
        fail("URL externa invalida.")
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith("PG")}
    env.update(PGHOST=host, PGPORT=str(port), PGDATABASE=db, PGUSER=username, PGPASSWORD=password,
               PGSSLMODE="verify-full", PGSSLROOTCERT="system", PGCONNECT_TIMEOUT="12",
               PGCLIENTENCODING="UTF8", LC_ALL="C", LANG="C", LANGUAGE="C")
    return env


def binary(name):
    base = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "PostgreSQL" / "18" / "bin" / (name + ".exe")
    found = str(base) if base.is_file() else shutil.which(name)
    if not found:
        fail(f"{name} nao encontrado. Instale ou localize o PostgreSQL 18.")
    result = subprocess.run([found, "--version"], capture_output=True, text=True, check=True)
    if " 18." not in result.stdout:
        fail(f"Versao de {name} diferente do PostgreSQL 18.")
    return found


def trust_bundle(folder):
    """Exporta somente autoridades de confianca ja instaladas; nunca o
    certificado recebido do servidor. Nao reduz verify-full."""
    if os.name == "nt":
        # O OpenSSL do PostgreSQL pode nao encontrar o repositorio de CA
        # do Windows quando sslrootcert=system.
        server_auth = "1.3.6.1.5.5.7.3.1"
        certs = [der for der, encoding, trust in ssl.enum_certificates("ROOT")
                 if encoding == "x509_asn" and (trust is True or
                    (isinstance(trust, (set, frozenset)) and server_auth in trust))]
    else:
        certs = ssl.create_default_context(ssl.Purpose.SERVER_AUTH).get_ca_certs(binary_form=True)
    if not certs:
        fail("Nenhuma CA confiavel encontrada no sistema. TLS mantido bloqueado.")
    target = Path(folder) / "ca-confiaveis.pem"
    target.write_text("".join(ssl.DER_cert_to_PEM_cert(cert) for cert in dict.fromkeys(certs)),
                      encoding="ascii")
    # Falha antes da conexao se o bundle nao puder ser carregado.
    ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cafile=str(target))
    return str(target)


def classify_error(stderr):
    # Apenas mensagens fixas. Nao devolve stderr, URL, usuario, senha,
    # nomes de registros nem SQL que possa conter dados de producao.
    raw = stderr.decode("utf-8", "replace") + " " + stderr.decode("cp1252", "replace")
    raw = "".join(c for c in unicodedata.normalize("NFKD", raw.lower()) if not unicodedata.combining(c))
    if any(x in raw for x in ("password authentication failed", "no password supplied",
                                "authentication failed", "autenticacao por senha falhou",
                                "falha na autenticacao", "senha incorreta")):
        return "AUTENTICACAO: confira se a External Database URL foi copiada novamente do Render."
    if any(x in raw for x in ("certificate", "certificado", "sslrootcert", "ssl error", "erro ssl", "tls error")):
        return "TLS: certificado ou cadeia de confianca nao validado. Nenhuma verificacao foi desabilitada."
    if any(x in raw for x in ("no pg_hba.conf entry", "not allowed", "access denied", "ip address not allowed")):
        return "ACESSO: verifique a lista de rede autorizada da instancia no Render."
    if any(x in raw for x in ("could not translate host name", "getaddrinfo", "could not resolve", "nome de host")):
        return "DNS: o endereco externo nao foi resolvido."
    if any(x in raw for x in ("timeout expired", "connection timed out", "timed out", "tempo limite", "tempo esgotado")):
        return "REDE: tempo limite excedido na conexao ou operacao."
    if any(x in raw for x in ("connection refused", "network is unreachable", "conexao recusada")):
        return "REDE: conexao recusada ou destino inacessivel."
    if "lock timeout" in raw:
        return "BANCO: tempo de bloqueio excedido."
    if "permission denied" in raw or "permissao negada" in raw:
        return "PERMISSAO: o usuario do banco nao tem a permissao necessaria."
    return "DIAGNOSTICO: falha nao classificada; verifique o estado do Render e informe esta mensagem."


def run(exe, args, env, *, stdin=None):
    outcome = subprocess.run([exe, *args], env=env, input=stdin, capture_output=True)
    if outcome.returncode:
        fail(f"{Path(exe).stem} terminou com codigo {outcome.returncode}. "
             f"{classify_error(outcome.stderr)} Operacao interrompida; nao publique.")
    return outcome.stdout


def install():
    sql = migration_sql()
    psql, dump, restore = (binary(name) for name in ("psql", "pg_dump", "pg_restore"))
    print("BANCO ALVO:", DATABASE, flush=True)
    print("SOMENTE tres tabelas novas da integracao comercial.", flush=True)
    if input("Digite MIGRAR para autorizar backup e instalacao: ").strip().upper() != "MIGRAR":
        print("Cancelado. Nenhuma alteracao.")
        return
    # O usuario copia a URL somente neste momento. A URL nao vai para comandos,
    # historico do PowerShell, Git, arquivos ou argumentos de subprocessos.
    external = getpass("Cole a External Database URL e pressione Enter: ")
    env = env_for_url(external)
    del external
    with tempfile.TemporaryDirectory(prefix="SmartTec-CA-") as ca_dir:
        try:
            env["PGSSLROOTCERT"] = trust_bundle(ca_dir)
            print("CERTIFICADOS CONFIAVEIS DO SISTEMA: OK", flush=True)
            common = ["-X", "-w", "-v", "ON_ERROR_STOP=1", "-At"]
            print("CONECTANDO AO BANCO...", flush=True)
            identity = run(psql, common + ["-c", "SELECT current_database() || '|' || ssl::text FROM pg_stat_ssl WHERE pid=pg_backend_pid()"], env).decode().strip()
            if identity != DATABASE + "|true":
                fail("Banco ou TLS divergente.")
            print("CONEXAO SEGURA: OK", flush=True)
            condition = ",".join("'" + name + "'" for name in TABLES)
            schema_query = ("SELECT count(*) FROM information_schema.tables "
                            f"WHERE table_schema='public' AND table_name IN ({condition})")
            before = run(psql, common + ["-c", schema_query], env).decode().strip()
            if before != "0":
                fail("Tabela da integracao ja existe. Revise o esquema antes de executar novamente.")
            folder = Path.home() / "Backup-SmartTec"
            folder.mkdir(exist_ok=True)
            backup = folder / ("Integracao-Visita-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".dump")
            if backup.exists():
                fail("Arquivo de backup ja existe.")
            print("CRIANDO BACKUP...", flush=True)
            run(dump, ["-w", "-Fc", "-f", str(backup)], env)
            if not backup.is_file() or backup.stat().st_size <= 0:
                fail("Arquivo de backup invalido.")
            archive = run(restore, ["-l", str(backup)], env)
            if b"TABLE" not in archive or b"empresas" not in archive or b"usuarios" not in archive:
                fail("Inventario do backup nao contem as tabelas esperadas.")
            print("BACKUP E INVENTARIO: APROVADOS", flush=True)
            print("BACKUP:", backup, flush=True)
            # Teste no destino, rollback obrigatorio antes de instalar. O SQL
            # cria somente tabelas novas, com tempos-limite para evitar bloqueios.
            guarded = "SET lock_timeout='5s'; SET statement_timeout='60s'; SET search_path=public;\n" + sql
            trial = guarded.rstrip().removesuffix("COMMIT;") + "ROLLBACK;\n"
            run(psql, common + ["-f", "-"], env, stdin=trial.encode("utf-8"))
            if run(psql, common + ["-c", schema_query], env).decode().strip() != "0":
                fail("Rollback do ensaio nao confirmado.")
            print("ENSAIO SQL / ROLLBACK: OK", flush=True)
            run(psql, common + ["-f", "-"], env, stdin=guarded.encode("utf-8"))
            after = run(psql, common + ["-c", schema_query], env).decode().strip()
            if after != "3":
                fail("Instalacao nao confirmada. Nao publicar.")
            print("MIGRACAO INTEGRACAO VISITA: APROVADA", flush=True)
            print("SEM NOTAS EMITIDAS. NENHUM DEPLOY EXECUTADO.", flush=True)
        finally:
            env.pop("PGPASSWORD", None)


if __name__ == "__main__":
    try:
        if "--check" in sys.argv:
            migration_sql()
            print("SQL revisado: OK")
        else:
            install()
    except (RuntimeError, OSError, subprocess.CalledProcessError, KeyboardInterrupt) as exc:
        print(str(exc) if isinstance(exc, RuntimeError) else "Operacao interrompida.", file=sys.stderr)
        sys.exit(1)
