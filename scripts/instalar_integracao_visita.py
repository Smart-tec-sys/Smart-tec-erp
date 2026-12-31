"""Instalador local Windows: backup e migração específica da Smart-tec Persianas.

Execute no checkout ERP, com Git e PostgreSQL 18 instalados. Não faz deploy,
não transmite notas, não altera configurações fiscais ou credenciais.
"""
from datetime import datetime
from getpass import getpass
from hashlib import sha256
from pathlib import Path
from urllib.parse import unquote, urlsplit
import os
import shutil
import subprocess
import sys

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
        fail("SQL divergente. Operação interrompida.")
    sql = data.decode("utf-8")
    if not sql.rstrip().endswith("COMMIT;") or sql.count("COMMIT;") != 1:
        fail("Migração não está no formato revisado.")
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
            fail("URL externa não corresponde à instância de produção esperada.")
    except ValueError:
        fail("URL externa inválida.")
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith("PG")}
    env.update(PGHOST=host, PGPORT=str(port), PGDATABASE=db, PGUSER=username, PGPASSWORD=password,
               PGSSLMODE="verify-full", PGSSLROOTCERT="system", PGCONNECT_TIMEOUT="12")
    return env


def binary(name):
    base = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "PostgreSQL" / "18" / "bin" / (name + ".exe")
    found = str(base) if base.is_file() else shutil.which(name)
    if not found:
        fail(f"{name} não encontrado. Instale ou localize o PostgreSQL 18.")
    result = subprocess.run([found, "--version"], capture_output=True, text=True, check=True)
    if " 18." not in result.stdout:
        fail(f"Versão de {name} diferente do PostgreSQL 18.")
    return found


def run(exe, args, env, *, stdin=None):
    outcome = subprocess.run([exe, *args], env=env, input=stdin, capture_output=True)
    if outcome.returncode:
        # Nunca exibe URL, senha, dados da conexão ou conteúdo do banco.
        fail(f"{Path(exe).stem} terminou com código {outcome.returncode}. Operação interrompida; não publique.")
    return outcome.stdout


def install():
    sql = migration_sql()
    psql, dump, restore = (binary(name) for name in ("psql", "pg_dump", "pg_restore"))
    print("BANCO ALVO:", DATABASE, flush=True)
    print("SOMENTE três tabelas novas da integração comercial.", flush=True)
    if input("Digite MIGRAR para autorizar backup e instalação: ").strip().upper() != "MIGRAR":
        print("Cancelado. Nenhuma alteração.")
        return
    # O usuário copia a URL somente neste momento. A URL não vai para comandos,
    # histórico do PowerShell, Git, arquivos ou argumentos de subprocessos.
    external = getpass("Cole a External Database URL e pressione Enter: ")
    env = env_for_url(external)
    del external
    try:
        common = ["-X", "-w", "-v", "ON_ERROR_STOP=1", "-At"]
        print("CONECTANDO AO BANCO...", flush=True)
        identity = run(psql, common + ["-c", "SELECT current_database() || '|' || ssl::text FROM pg_stat_ssl WHERE pid=pg_backend_pid()"], env).decode().strip()
        if identity != DATABASE + "|true":
            fail("Banco ou TLS divergente.")
        print("CONEXÃO SEGURA: OK", flush=True)
        condition = ",".join("'" + name + "'" for name in TABLES)
        schema_query = ("SELECT count(*) FROM information_schema.tables "
                        f"WHERE table_schema='public' AND table_name IN ({condition})")
        before = run(psql, common + ["-c", schema_query], env).decode().strip()
        if before != "0":
            fail("Tabela da integração já existe. Revise o esquema antes de executar novamente.")
        folder = Path.home() / "Backup-SmartTec"
        folder.mkdir(exist_ok=True)
        backup = folder / ("Integracao-Visita-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".dump")
        if backup.exists():
            fail("Arquivo de backup já existe.")
        print("CRIANDO BACKUP...", flush=True)
        run(dump, ["-w", "-Fc", "-f", str(backup)], env)
        if not backup.is_file() or backup.stat().st_size <= 0:
            fail("Arquivo de backup inválido.")
        archive = run(restore, ["-l", str(backup)], env)
        if b"TABLE" not in archive or b"empresas" not in archive or b"usuarios" not in archive:
            fail("Inventário do backup não contém as tabelas esperadas.")
        print("BACKUP E INVENTÁRIO: APROVADOS", flush=True)
        print("BACKUP:", backup, flush=True)
        # Teste no destino, rollback obrigatório antes de instalar. O SQL
        # cria somente tabelas novas, com tempos-limite para evitar bloqueios.
        guarded = "SET lock_timeout='5s'; SET statement_timeout='60s'; SET search_path=public;\n" + sql
        trial = guarded.rstrip().removesuffix("COMMIT;") + "ROLLBACK;\n"
        run(psql, common + ["-f", "-"], env, stdin=trial.encode("utf-8"))
        if run(psql, common + ["-c", schema_query], env).decode().strip() != "0":
            fail("Rollback do ensaio não confirmado.")
        print("ENSAIO SQL / ROLLBACK: OK", flush=True)
        run(psql, common + ["-f", "-"], env, stdin=guarded.encode("utf-8"))
        after = run(psql, common + ["-c", schema_query], env).decode().strip()
        if after != "3":
            fail("Instalação não confirmada. Não publicar.")
        print("MIGRAÇÃO INTEGRAÇÃO VISITA: APROVADA", flush=True)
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
        print(str(exc) if isinstance(exc, RuntimeError) else "Operação interrompida.", file=sys.stderr)
        sys.exit(1)
