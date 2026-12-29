"""Ensaio opt-in somente no cluster descartável criado para esta entrega."""
import getpass
import ipaddress
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest

if os.getenv("SMARTTEC_FISCAL_PG_ENSAIO") != "1":
    pytest.skip("Ensaio exige autorização explícita para o banco fiscal isolado.", allow_module_level=True)

import psycopg2
from psycopg2 import sql

ROOT = Path(__file__).resolve().parents[1]


def _pgpass_users():
    path = Path(os.environ["APPDATA"]) / "postgresql" / "pgpass.conf"
    if not path.is_file():
        return [os.getenv("PGUSER") or getpass.getuser()]
    resultado = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line or line.startswith("#"):
            continue
        fields, current, escaped = [], [], False
        for char in line:
            if escaped:
                current.append(char)
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == ":":
                fields.append("".join(current))
                current = []
            else:
                current.append(char)
        fields.append("".join(current))
        if len(fields) != 5:
            continue
        host, port, database, user, _ = fields
        if (host in {"127.0.0.1", "localhost", "*"} and port in {"5432", "*"}
                and database in {"smarttec_fiscal_homologacao", "*"} and user not in {"", "*"}
                and user not in resultado):
            resultado.append(user)
    if os.getenv("PGUSER") and os.getenv("PGUSER") not in resultado:
        resultado.insert(0, os.environ["PGUSER"])
    return resultado or [getpass.getuser()]


def conectar():
    for user in _pgpass_users():
        try:
            conn = psycopg2.connect(
                host="127.0.0.1", port=5432, dbname="smarttec_fiscal_homologacao",
                user=user, connect_timeout=3,
            )
        except psycopg2.OperationalError:
            continue
        with conn.cursor() as cur:
            cur.execute("select current_database(),inet_server_port(),inet_client_addr()::text")
            banco, porta, cliente = cur.fetchone()
        if (banco, porta) != ("smarttec_fiscal_homologacao", 5432) or not ipaddress.ip_interface(cliente).ip.is_loopback:
            conn.close()
            raise AssertionError("Destino fora do banco fiscal local autorizado; DDL recusado.")
        conn.rollback()
        return conn
    pytest.fail("Sem conexão autenticada via pgpass ao banco smarttec_fiscal_homologacao local.")


def migration_arquivo(nome):
    texto = (ROOT / "migrations" / nome).read_text(encoding="utf-8")
    # O teste é dono da transação externa.
    return "\n".join(l for l in texto.splitlines() if l.strip() not in {"BEGIN;", "COMMIT;"})


def migration(nome):
    return migration_arquivo(f"20261113_fiscal_infra_v1_{nome}.sql")


def emissao_migration(nome):
    return migration_arquivo(f"20261210_fiscal_emissao_homologacao_{nome}.sql")


def reemissao_migration(nome):
    return migration_arquivo(f"20261211_fiscal_nfe_reemissao_{nome}.sql")

@pytest.fixture
def pg():
    conn = conectar()
    schema = "ensaio_fiscal_" + uuid4().hex
    with conn.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        cur.execute("""
        CREATE TABLE empresas(id INTEGER PRIMARY KEY);
        CREATE TABLE usuarios(id INTEGER PRIMARY KEY);
        CREATE TABLE empresa_usuarios(empresa_id INTEGER REFERENCES empresas, usuario_id INTEGER REFERENCES usuarios,
                                     UNIQUE(empresa_id,usuario_id));
        CREATE TABLE produtos(id INTEGER PRIMARY KEY,empresa_id INTEGER REFERENCES empresas, UNIQUE(id,empresa_id));
        CREATE TABLE pedidos(id INTEGER PRIMARY KEY,empresa_id INTEGER REFERENCES empresas, UNIQUE(id,empresa_id));
        INSERT INTO empresas VALUES(1),(2);
        INSERT INTO usuarios VALUES(1);
        INSERT INTO empresa_usuarios VALUES(1,1),(2,1);
        INSERT INTO produtos VALUES(1,1),(2,2);
        INSERT INTO pedidos VALUES(1,1),(2,2);
        """)
        cur.execute(migration("up"))
        cur.execute(emissao_migration("up"))
        cur.execute(reemissao_migration("up"))
    conn.commit()
    try:
        yield conn, schema
    finally:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        conn.commit()
        conn.close()


def seed(conn):
    with conn.cursor() as c:
        c.execute("""INSERT INTO fiscal_estabelecimentos(id,empresa_id,cnpj,nome,configuracao)
                     VALUES(1,1,'11222333000181','Teste','{}');
                     INSERT INTO fiscal_numeracoes(id,empresa_id,estabelecimento_id,ambiente,modelo,serie,proximo_numero)
                     VALUES(1,1,1,'HOMOLOGACAO','55',1,1);""")
    conn.commit()


def criar_documento_assinado(conn, idempotencia, numero, reemitido_de=None, ambiente="HOMOLOGACAO"):
    snapshot = {"venda": {}, "estabelecimento": {}, "reemissao": None}
    if reemitido_de is not None:
        snapshot["reemissao"] = {
            "documento_anterior_id": reemitido_de,
            "fundamento": "Correção sintética confirmada para o ensaio local.",
        }
    with conn.cursor() as c:
        c.execute("""
            INSERT INTO fiscal_documentos(
              empresa_id,estabelecimento_id,pedido_id,usuario_id,idempotencia,requisicao_hash,
              snapshot,tipo,modelo,ambiente,serie,reemitido_de_documento_id)
            VALUES(1,1,1,1,%s,repeat('a',64),%s::json,'NFE','55',%s,1,%s)
            RETURNING id
        """, (idempotencia, json.dumps(snapshot), ambiente, reemitido_de))
        documento_id = c.fetchone()[0]
        c.execute("""
            UPDATE fiscal_documentos SET status='VALIDADO',numero=%s,
              xml=decode('3c783e3c2f783e','hex'),chave=repeat('1',44),schema_hash=repeat('b',64)
            WHERE id=%s
        """, (numero, documento_id))
        c.execute("""
            UPDATE fiscal_documentos SET status='ASSINADO',
              xml_assinado=decode('3c783e3c2f783e','hex'),certificado_fingerprint=repeat('c',64)
            WHERE id=%s
        """, (documento_id,))
    conn.commit()
    return documento_id


def test_up_down_preserva_tabelas_anteriores(pg):
    conn, _ = pg
    with conn.cursor() as c:
        c.execute("SELECT array_agg(id ORDER BY id) FROM produtos")
        assert c.fetchone()[0] == [1, 2]
        c.execute(reemissao_migration("down"))
        c.execute(emissao_migration("down"))
        c.execute(migration("down"))
        c.execute("SELECT count(*) FROM produtos")
        assert c.fetchone()[0] == 2
        c.execute("SELECT to_regclass('fiscal_documentos')")
        assert c.fetchone()[0] is None
        c.execute(migration("up"))
        c.execute(emissao_migration("up"))
        c.execute(reemissao_migration("up"))
    conn.commit()


def test_multiempresa_append_only_e_down_protegido(pg):
    conn, _ = pg
    seed(conn)
    with conn.cursor() as c:
        c.execute("""INSERT INTO fiscal_eventos(empresa_id,usuario_id,acao,detalhes)
                     VALUES(1,1,'ENSAIO','{}')""")
    conn.commit()
    for query in [
        "UPDATE fiscal_eventos SET acao='ADULTERADO'",
        "DELETE FROM fiscal_eventos",
        """INSERT INTO fiscal_documentos(empresa_id,estabelecimento_id,pedido_id,usuario_id,idempotencia,
             requisicao_hash,snapshot,tipo,modelo,ambiente,serie,status)
             VALUES(1,1,2,1,'ensaio',repeat('a',64),'{}','NFE','55','HOMOLOGACAO',1,'PREPARADO')""",
        """INSERT INTO fiscal_documentos(empresa_id,estabelecimento_id,pedido_id,usuario_id,idempotencia,
             requisicao_hash,snapshot,tipo,modelo,ambiente,serie,status)
             VALUES(1,1,1,1,'ensaio',repeat('a',64),'{}','NFE','55','HOMOLOGACAO',1,'AUTORIZADO')""",
        migration("down"),
    ]:
        with pytest.raises(psycopg2.Error):
            with conn.cursor() as c:
                c.execute(query)
        conn.rollback()
    with conn.cursor() as c:
        c.execute("SELECT count(*) FROM produtos")
        assert c.fetchone()[0] == 2


def test_numeracao_concorrente_e_rollback(pg):
    conn, schema = pg
    seed(conn)

    def reservar(_):
        outra = conectar()
        try:
            with outra.cursor() as c:
                c.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                c.execute("""UPDATE fiscal_numeracoes SET proximo_numero=proximo_numero+1
                             WHERE id=1 RETURNING proximo_numero-1""")
                numero = c.fetchone()[0]
            outra.commit()
            return numero
        finally:
            outra.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reservar, range(2))) == [1, 2]
    with conn.cursor() as c:
        c.execute("UPDATE fiscal_numeracoes SET proximo_numero=proximo_numero+1 WHERE id=1")
    conn.rollback()
    with conn.cursor() as c:
        c.execute("SELECT proximo_numero FROM fiscal_numeracoes")
        assert c.fetchone()[0] == 3
    with pytest.raises(psycopg2.Error):
        with conn.cursor() as c:
            c.execute("UPDATE fiscal_numeracoes SET proximo_numero=1 WHERE id=1")
    conn.rollback()


def test_rejeicao_corrigivel_permite_reemissao_unica_sem_dupla_emissao(pg):
    conn, _ = pg
    seed(conn)
    anterior = criar_documento_assinado(conn, "documento-rejeitado-original", 1)
    with conn.cursor() as c:
        c.execute("""INSERT INTO fiscal_emissoes(
                       empresa_id,documento_id,pedido_id,ambiente,status)
                     VALUES(1,%s,1,'HOMOLOGACAO','INCONCLUSIVA')""", (anterior,))
        c.execute("""UPDATE fiscal_emissoes SET status='REJEITADA',codigo_sefaz='297',
                       resposta_xml=decode('3c783e3c2f783e','hex')
                     WHERE documento_id=%s""", (anterior,))
    conn.commit()
    reemissao = criar_documento_assinado(conn, "documento-reemissao-corrigida", 2, anterior)
    with conn.cursor() as c:
        c.execute("""INSERT INTO fiscal_emissoes(
                       empresa_id,documento_id,pedido_id,ambiente,status)
                     VALUES(1,%s,1,'HOMOLOGACAO','INCONCLUSIVA')""", (reemissao,))
    conn.commit()
    with pytest.raises(psycopg2.Error):
        with conn.cursor() as c:
            c.execute("""INSERT INTO fiscal_emissoes(
                           empresa_id,documento_id,pedido_id,ambiente,status)
                         VALUES(1,%s,1,'HOMOLOGACAO','INCONCLUSIVA')""",
                      (criar_documento_assinado(conn, "documento-emissao-concorrente", 3),))
    conn.rollback()


def test_reemissao_sem_rejeicao_297_e_bloqueada(pg):
    conn, _ = pg
    seed(conn)
    anterior = criar_documento_assinado(conn, "documento-sem-rejeicao", 1)
    with pytest.raises(psycopg2.Error):
        criar_documento_assinado(conn, "documento-reemissao-sem-rejeicao", 2, anterior)
    conn.rollback()



def test_ncm_contexto_append_only(pg):
    conn, _ = pg

    with conn.cursor() as c:
        c.execute(migration_arquivo(
            "20261212_fiscal_ncm_contexto_up.sql"
        ))

        c.execute("""
            INSERT INTO fiscal_ncm_versoes
                (id, empresa_id, versao, origem, sha256, conteudo)
            VALUES
                (1, 1, 'TESTE', 'ENSAIO', repeat('a',64), '{}')
        """)

        c.execute("""
            INSERT INTO fiscal_ncm_contextos
                (versao_id, empresa_id, contexto)
            VALUES (1, 1, %s::json)
        """, (json.dumps({"63039200": "Cortinas e estores"}),))

    conn.commit()

    for query in [
        "UPDATE fiscal_ncm_versoes SET conteudo='{}'",
        "DELETE FROM fiscal_ncm_versoes",
        "UPDATE fiscal_ncm_contextos SET contexto='{}'",
        "DELETE FROM fiscal_ncm_contextos",
        """INSERT INTO fiscal_ncm_contextos
           VALUES (1, 2, '{}', now())""",
        """INSERT INTO fiscal_ncm_contextos
           VALUES (1, 1, '{}', now())""",
        migration_arquivo("20261212_fiscal_ncm_contexto_down.sql"),
    ]:
        with pytest.raises(psycopg2.Error):
            with conn.cursor() as c:
                c.execute(query)
        conn.rollback()

    with conn.cursor() as c:
        c.execute("""
            SELECT contexto FROM fiscal_ncm_contextos
            WHERE versao_id=1 AND empresa_id=1
        """)
        assert c.fetchone()[0] == {
            "63039200": "Cortinas e estores"
        }

        c.execute("SELECT conteudo FROM fiscal_ncm_versoes WHERE id=1")
        assert c.fetchone()[0] == {}



def test_ncm_importacao_oficial_integrada(pg, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from types import SimpleNamespace
    import test_fiscal_preparacao
    from app.services import fiscal_ncm
    from app.models.fiscal import VersaoNcmDB, ContextoNcmDB

    conn, schema = pg

    with conn.cursor() as c:
        c.execute(migration_arquivo(
            "20261212_fiscal_ncm_contexto_up.sql"
        ))

    conn.commit()

    engine = create_engine(
        "postgresql+psycopg2://",
        creator=lambda: conn,
    )

    tenant = SimpleNamespace(empresa_id=1, user_id=1)

    # A autorizacao real possui testes proprios.
    # Este ensaio usa o importador real e o PostgreSQL real.
    monkeypatch.setattr(fiscal_ncm, "autorizar", lambda db, t: t.empresa_id)

    db = Session(engine)

    try:
        import hashlib

        conteudo = fiscal_ncm.baixar_oficial()

        primeira = fiscal_ncm.importar_tabela(db, tenant, conteudo)
        original = db.get(VersaoNcmDB, primeira["id"])

        dados_legados = original.conteudo
        sha_original = hashlib.sha256(conteudo).hexdigest()
        versao_original = original.versao
        origem_original = original.origem

        db.rollback()

        legado = VersaoNcmDB(
            empresa_id=1,
            versao=versao_original,
            origem=origem_original,
            sha256=sha_original,
            conteudo=dados_legados,
        )

        db.add(legado)
        db.flush()

        legado_id = legado.id

        assert db.query(ContextoNcmDB).count() == 0

        primeira = fiscal_ncm.importar_tabela(db, tenant, conteudo)

        assert primeira["id"] == legado_id
        assert legado.conteudo == dados_legados

        print("VERSAO LEGADA RECUPERADA SEM ALTERAR HISTORICO")

        assert primeira["codigos"] > 10000

        versao = db.get(VersaoNcmDB, primeira["id"])
        assert "contexto" not in versao.conteudo["63039200"]

        complemento = db.query(ContextoNcmDB).filter_by(
            versao_id=versao.id, empresa_id=1
        ).one()

        assert complemento.contexto.get("63039200")

        for termo in ["cortinas", "persianas", "estores"]:
            resultados = fiscal_ncm.pesquisar_ncm(
                db, tenant, termo, limite=100
            )

            print(f"{termo}: {len(resultados)} resultados")

            assert any(
                item["codigo"] == "63039200"
                for item in resultados
            ), termo

        segunda = fiscal_ncm.importar_tabela(db, tenant, conteudo)

        assert segunda["id"] == primeira["id"]
        assert db.query(VersaoNcmDB).count() == 1
        assert db.query(ContextoNcmDB).count() == 1

        print(f"CODIGOS OFICIAIS: {primeira['codigos']}")
        print("IMPORTACAO E PESQUISA VALIDADAS")

    finally:
        db.rollback()
        db.close()


def test_emissao_ambientes_separados(pg):
    """DDL e invariantes no schema descartavel, sem certificado ou SEFAZ."""
    conn, _ = pg
    seed(conn)
    with conn.cursor() as c:
        c.execute(migration_arquivo("20261215_fiscal_emissao_ambientes_up.sql"))
        c.execute("""INSERT INTO fiscal_numeracoes(id,empresa_id,estabelecimento_id,ambiente,modelo,serie,proximo_numero)
                     VALUES(2,1,1,'PRODUCAO','55',1,47)""")
    conn.commit()
    hom = criar_documento_assinado(conn, "teste-ambiente-homologacao", 1)
    prod = criar_documento_assinado(conn, "teste-ambiente-producao", 47, ambiente="PRODUCAO")
    duplicado = criar_documento_assinado(conn, "teste-ambiente-duplicado", 48, ambiente="PRODUCAO")
    with pytest.raises(psycopg2.Error):
        with conn.cursor() as c:
            c.execute("""INSERT INTO fiscal_emissoes(empresa_id,documento_id,pedido_id,ambiente,status)
                         VALUES(1,%s,1,'PRODUCAO','INCONCLUSIVA')""", (hom,))
    conn.rollback()
    with conn.cursor() as c:
        for doc, amb in [(hom, "HOMOLOGACAO"), (prod, "PRODUCAO")]:
            c.execute("""INSERT INTO fiscal_emissoes(empresa_id,documento_id,pedido_id,ambiente,status)
                         VALUES(1,%s,1,%s,'INCONCLUSIVA')""", (doc, amb))
    conn.commit()
    for consulta, args in [
        ("""INSERT INTO fiscal_emissoes(empresa_id,documento_id,pedido_id,ambiente,status)
             VALUES(1,%s,1,'PRODUCAO','INCONCLUSIVA')""", (duplicado,)),
        ("UPDATE fiscal_emissoes SET ambiente='HOMOLOGACAO' WHERE documento_id=%s", (prod,)),
        ("UPDATE fiscal_emissoes SET status='AUTORIZADA',codigo_sefaz='100' WHERE documento_id=%s", (prod,)),
        ("DELETE FROM fiscal_emissoes WHERE documento_id=%s", (prod,)),
    ]:
        with pytest.raises(psycopg2.Error):
            with conn.cursor() as c:
                c.execute(consulta, args)
        conn.rollback()
    with conn.cursor() as c:
        c.execute("UPDATE fiscal_emissoes SET codigo_sefaz='1234' WHERE documento_id=%s", (prod,))
        c.execute("SELECT ambiente,proximo_numero FROM fiscal_numeracoes ORDER BY ambiente")
        assert c.fetchall() == [("HOMOLOGACAO", 1), ("PRODUCAO", 47)]
        c.execute("SELECT count(*) FROM fiscal_emissoes")
        assert c.fetchone()[0] == 2
    conn.rollback()



def test_instalador_producao_transacional_e_idempotente(pg):
    from app.services import fiscal_producao_migracao as mig
    conn, schema = pg
    with conn.cursor() as c:
        c.execute(reemissao_migration("down"))
        c.execute(emissao_migration("down"))
        assert mig.inspecionar(c, schema) == "PENDENTE"
        assert mig.instalar(c, schema) == "APLICADA"
        assert mig.inspecionar(c, schema) == "INSTALADA"
        assert mig.instalar(c, schema) == "JA_INSTALADA"
    # Reverte toda a instalacao: estrutura original do fixture deve voltar.
    conn.rollback()
    with conn.cursor() as c:
        c.execute("SELECT to_regclass(%s)", (schema + ".fiscal_ncm_contextos",))
        assert c.fetchone()[0] is None
        with pytest.raises(RuntimeError, match="parcial"):
            mig.inspecionar(c, schema)
    conn.rollback()


def test_migration_nfse_controle_separacao_restricoes(pg):
    """Executado somente no banco descartável opt-in já protegido por esta suíte."""
    conn, _ = pg
    with conn.cursor() as cur:
        cur.execute(migration_arquivo("20261224_fiscal_nfse_controle_up.sql"))
        cur.execute(migration_arquivo("20261224_fiscal_nfse_controle_up.sql"))
        cur.execute("""
            INSERT INTO fiscal_nfse_numeracoes
              (empresa_id, ambiente, cnpj, municipio, serie, proximo_numero, usuario_id)
              VALUES (1,'HOMOLOGACAO','11222333000181','3550308',12,7,1)
        """)
        for cmd in [
            """INSERT INTO fiscal_nfse_numeracoes
            (empresa_id, ambiente, cnpj, municipio, serie, proximo_numero, usuario_id)
            VALUES (2,'PRODUCAO','11222333000181','3550308',12,7,1)""",
            """INSERT INTO fiscal_nfse_numeracoes
            (empresa_id, ambiente, cnpj, municipio, serie, proximo_numero, usuario_id)
            VALUES (2,'HOMOLOGACAO','11222333000181','3550308',12,7,1)""",
        ]:
            cur.execute("SAVEPOINT nfse_teste")
            with pytest.raises(psycopg2.IntegrityError):
                cur.execute(cmd)
            cur.execute("ROLLBACK TO SAVEPOINT nfse_teste")
        cur.execute("SELECT count(*) FROM fiscal_nfse_numeracoes")
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT count(*) FROM fiscal_numeracoes")
        assert cur.fetchone()[0] == 0
    conn.rollback()
