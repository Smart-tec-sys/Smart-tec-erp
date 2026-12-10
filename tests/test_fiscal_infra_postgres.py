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


def criar_documento_assinado(conn, idempotencia, numero, reemitido_de=None):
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
            VALUES(1,1,1,1,%s,repeat('a',64),%s::json,'NFE','55','HOMOLOGACAO',1,%s)
            RETURNING id
        """, (idempotencia, json.dumps(snapshot), reemitido_de))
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
