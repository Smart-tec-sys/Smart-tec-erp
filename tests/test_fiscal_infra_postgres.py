"""Ensaio opt-in somente no cluster descartável criado para esta entrega."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest

if os.getenv("SMARTTEC_FISCAL_PG_ENSAIO") != "1":
    pytest.skip("Ensaio exige cluster PostgreSQL descartável autorizado.", allow_module_level=True)

import psycopg2
from psycopg2 import sql

ROOT = Path(__file__).resolve().parents[1]


def conectar():
    conn = psycopg2.connect(host="127.0.0.1", port=55433, dbname="postgres", user="fiscal_ensaio",
                            connect_timeout=3)
    with conn.cursor() as cur:
        cur.execute("select current_database(),current_user,inet_server_port(),current_setting('data_directory')")
        banco, usuario, porta, pasta = cur.fetchone()
        esperado = Path(os.environ["TEMP"]) / "smarttec-fiscal-ensaio-20261113"
        assert (banco, usuario, porta) == ("postgres", "fiscal_ensaio", 55433)
        assert Path(pasta).resolve() == esperado.resolve(), "Destino não descartável: recusa de DDL"
    conn.rollback()
    return conn


def migration(nome):
    texto = (ROOT / "migrations" / f"20261113_fiscal_infra_v1_{nome}.sql").read_text(encoding="utf-8")
    # O teste é dono da transação externa.
    return "\n".join(l for l in texto.splitlines() if l.strip() not in {"BEGIN;", "COMMIT;"})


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


def test_up_down_preserva_tabelas_anteriores(pg):
    conn, _ = pg
    with conn.cursor() as c:
        c.execute("SELECT array_agg(id ORDER BY id) FROM produtos")
        assert c.fetchone()[0] == [1, 2]
        c.execute(migration("down"))
        c.execute("SELECT count(*) FROM produtos")
        assert c.fetchone()[0] == 2
        c.execute("SELECT to_regclass('fiscal_documentos')")
        assert c.fetchone()[0] is None
        c.execute(migration("up"))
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
