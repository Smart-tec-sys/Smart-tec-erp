"""Guarda de ambiente e ensaio opcional PostgreSQL 16 em banco local descartável."""
import os
from unittest.mock import patch

import psycopg2
import pytest
from sqlalchemy.engine import make_url

from app.services import fiscal_nfse_homolog_migracao as m


def test_guardas_migracao_nfse(monkeypatch):
    monkeypatch.setenv("SMARTTEC_ENV", "staging")
    monkeypatch.setenv("SMARTTEC_NFSE_HOMOLOGACAO_MIGRAR", "1")
    ok = f"postgresql://teste:segredo@{m.HOST}/{m.BANCO}"
    monkeypatch.setenv("DATABASE_URL", ok)
    assert m._destino(True).database == m.BANCO
    assert m._destino(False).host == m.HOST
    for url in [
        "postgresql://u:s@dpg-producao/smarttec_persianas_prod",
        f"postgresql://u:s@dpg-outro/{m.BANCO}",
        f"postgresql://u:s@{m.HOST}/outro_banco",
        f"postgresql://u:s@{m.HOST}.example.invalid/{m.BANCO}",
        "sqlite:///tmp/teste.db",
    ]:
        monkeypatch.setenv("DATABASE_URL", url)
        with pytest.raises(RuntimeError):
            m._destino(True)
    monkeypatch.setenv("DATABASE_URL", ok)
    monkeypatch.setenv("SMARTTEC_ENV", "production")
    with pytest.raises(RuntimeError):
        m._destino(False)
    monkeypatch.setenv("SMARTTEC_ENV", "staging")
    monkeypatch.delenv("SMARTTEC_NFSE_HOMOLOGACAO_MIGRAR")
    with pytest.raises(RuntimeError):
        m._destino(True)
    assert m._destino(False).database == m.BANCO


def test_backup_confirmado_antes_de_abertura_do_banco(monkeypatch):
    monkeypatch.setattr("sys.argv", ["migracao", "--apply"])
    with patch.object(m.psycopg2, "connect", side_effect=AssertionError("não conectar")):
        with pytest.raises(RuntimeError, match="backup"):
            m.main()


def test_check_preserva_literais():
    assert m._normalizar_definicao("CHECK ((ambiente)::text = 'HOMOLOGACAO'::text)") == m._normalizar_definicao("CHECK (ambiente = 'HOMOLOGACAO')")
    assert m._normalizar_definicao("CHECK (ambiente = 'HOMO LOGACAO')") != m._normalizar_definicao("CHECK (ambiente = 'HOMOLOGACAO')")


@pytest.fixture
def pg():
    raw = os.getenv("SMARTTEC_NFSE_TEST_PG_URL")
    if not raw:
        pytest.skip("Ensaio opt-in em banco PostgreSQL local descartável.")
    url = make_url(raw)
    if url.host != "127.0.0.1" or url.database != "nfse_migracao_test" or url.port != 55437:
        pytest.fail("Banco de ensaio diferente do destino local descartável.")
    conn = psycopg2.connect(host=url.host, port=url.port, dbname=url.database,
                            user=url.username, password=url.password or "", connect_timeout=3)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), inet_server_addr()::text")
            assert cur.fetchone() == ("nfse_migracao_test", "127.0.0.1/32")
            cur.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'")
            assert cur.fetchone()[0] == 0, "O banco de teste não está vazio."
        yield conn
    finally:
        conn.rollback()
        conn.close()


def _base(cur, *, unicidade_vendas=True):
    cur.execute("CREATE TABLE empresas(id integer primary key)")
    cur.execute("CREATE TABLE servicos(id integer,empresa_id integer references empresas,unique(id,empresa_id))")
    cur.execute("CREATE TABLE pedidos(id integer,empresa_id integer references empresas" + (", unique(id,empresa_id)" if unicidade_vendas else "") + ")")
    cur.execute("CREATE TABLE empresa_usuarios(empresa_id integer references empresas,usuario_id integer,unique(empresa_id,usuario_id))")
    cur.execute("CREATE TABLE fiscal_numeracoes(id integer primary key)")
    cur.execute("INSERT INTO empresas VALUES (1),(2)")
    cur.execute("INSERT INTO servicos VALUES (1,1),(2,2)")
    cur.execute("INSERT INTO pedidos VALUES (1,1),(2,2)")
    cur.execute("INSERT INTO empresa_usuarios VALUES (1,1),(2,1)")
    cur.execute("INSERT INTO fiscal_numeracoes VALUES (55)")


def test_postgres_instalacao_idempotente_e_restricoes(pg):
    with pg.cursor() as cur:
        _base(cur)
        assert not any(m._migrar(cur, False).values())
        assert all(m._migrar(cur, True).values())
        assert all(m._migrar(cur, True).values())
        cur.execute("""
            INSERT INTO fiscal_nfse_numeracoes
              (empresa_id,ambiente,cnpj,municipio,serie,proximo_numero,usuario_id)
            VALUES (1,'HOMOLOGACAO','11222333000181','3550308',12,7,1)
        """)
        for cmd in (
            "INSERT INTO fiscal_nfse_numeracoes(empresa_id,ambiente,cnpj,municipio,serie,proximo_numero,usuario_id) VALUES (2,'PRODUCAO','11222333000181','3550308',13,7,1)",
            "INSERT INTO fiscal_nfse_numeracoes(empresa_id,ambiente,cnpj,municipio,serie,proximo_numero,usuario_id) VALUES (2,'HOMOLOGACAO','11222333000181','3550308',12,7,1)",
        ):
            cur.execute("SAVEPOINT v")
            with pytest.raises(psycopg2.IntegrityError):
                cur.execute(cmd)
            cur.execute("ROLLBACK TO SAVEPOINT v")
        cur.execute("SELECT id FROM fiscal_numeracoes")
        assert cur.fetchall() == [(55,)]
        cur.execute("""INSERT INTO fiscal_nfse_dps_locais
            (empresa_id,pedido_id,usuario_id,ambiente,cnpj,municipio,serie,numero,identificador,
             referencia_preparacao,requisicao_hash,xml_sha256,xml,total_servicos,status)
            VALUES (1,1,1,'HOMOLOGACAO','11222333000181','3550308',12,7,
                    'DPS355030821122233300018100012000000000000007',
                    repeat('a',64),repeat('b',64),repeat('c',64),'x'::bytea,50,'PREPARADA_LOCAL')""")
        cur.execute("""INSERT INTO fiscal_nfse_tentativas
            (empresa_id,pedido_id,ambiente,usuario_id,xml_original_sha256,
             xml_assinado_sha256,certificado_sha256,xml_assinado,status,tentativas_envio)
            VALUES (1,1,'HOMOLOGACAO',1,repeat('c',64),repeat('d',64),repeat('e',64),
                    'x'::bytea,'ASSINADA_LOCAL',0)""")
        cur.execute("""UPDATE fiscal_nfse_tentativas
            SET status='ENVIO_INICIADO',tentativas_envio=1
            WHERE empresa_id=1 AND pedido_id=1 AND status='ASSINADA_LOCAL' AND tentativas_envio=0""")
        assert cur.rowcount == 1
        cur.execute("""UPDATE fiscal_nfse_tentativas
            SET status='ENVIO_INICIADO',tentativas_envio=1
            WHERE empresa_id=1 AND pedido_id=1 AND status='ASSINADA_LOCAL' AND tentativas_envio=0""")
        assert cur.rowcount == 0
        for cmd in (
            "UPDATE fiscal_nfse_tentativas SET tentativas_envio=2",
            "UPDATE fiscal_nfse_tentativas SET status='AUTORIZADA'",
            "UPDATE fiscal_nfse_tentativas SET ambiente='PRODUCAO'",
            "UPDATE fiscal_nfse_tentativas SET empresa_id=2",
        ):
            cur.execute("SAVEPOINT tentativa")
            with pytest.raises(psycopg2.IntegrityError):
                cur.execute(cmd)
            cur.execute("ROLLBACK TO SAVEPOINT tentativa")
        # Divergência estrutural: não tentar sobrescrever tabela preexistente.
        cur.execute("ALTER TABLE fiscal_nfse_numeracoes DROP CONSTRAINT ck_nfse_numeracao_ambiente")
        with pytest.raises(RuntimeError, match="Restrições"):
            m._migrar(cur, True)
        cur.execute("SELECT proximo_numero FROM fiscal_nfse_numeracoes")
        assert cur.fetchone() == (7,)


def test_postgres_falha_segundo_sql_reverte_toda_migracao(pg):
    with pg.cursor() as cur:
        _base(cur, unicidade_vendas=False)
        cur.execute("SAVEPOINT migracao")
        with pytest.raises(psycopg2.Error):
            m._migrar(cur, True)
        cur.execute("ROLLBACK TO SAVEPOINT migracao")
        for tabela in m.COLUNAS:
            cur.execute("SELECT to_regclass(%s)", (tabela,))
            assert cur.fetchone()[0] is None
        cur.execute("SELECT id FROM fiscal_numeracoes")
        assert cur.fetchone() == (55,)
