"""Teste do executor de homologacao com conexao inteiramente simulada."""
from unittest.mock import MagicMock

import pytest

from app.services import fiscal_ncm_migracao


URL = "postgresql://usuario:senha@dpg-dbst1l6i0phs73e2goc0-a/smart_tec_fiscal_v1_homolog_db"


@pytest.mark.parametrize(("ambiente", "url"), [
    ("production", URL),
    ("staging", URL.replace("smart_tec_fiscal_v1_homolog_db", "outro_banco")),
    ("staging", URL.replace("dpg-dbst1l6i0phs73e2goc0-a", "outro-host")),
])
def test_destinos_nao_autorizados_nao_conectam(monkeypatch, ambiente, url):
    monkeypatch.setenv("SMARTTEC_ENV", ambiente)
    monkeypatch.setattr(fiscal_ncm_migracao, "get_database_url", lambda: url)
    conectar = MagicMock()
    monkeypatch.setattr(fiscal_ncm_migracao.psycopg2, "connect", conectar)
    with pytest.raises(RuntimeError):
        fiscal_ncm_migracao.main()
    conectar.assert_not_called()


@pytest.mark.parametrize("ncm_existente", [False, True])
@pytest.mark.parametrize("existente", [False, True])
def test_classificacoes_aplicadas_uma_vez_na_mesma_transacao(monkeypatch, existente, ncm_existente):
    monkeypatch.setenv("SMARTTEC_ENV", "staging")
    monkeypatch.setattr(fiscal_ncm_migracao, "get_database_url", lambda: URL)
    conn, cursor = MagicMock(), MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    cursor.fetchone.side_effect = [
        ("smart_tec_fiscal_v1_homolog_db",),
        ("fiscal_ncm_contextos" if ncm_existente else None,),
        (1,),
        ("classificacoes_tecnicas_produtos" if existente else None,),
    ]
    monkeypatch.setattr(fiscal_ncm_migracao.psycopg2, "connect", lambda **_: conn)
    fiscal_ncm_migracao.main()
    consultas = [call.args[0] for call in cursor.execute.call_args_list]
    assert any("pg_advisory_xact_lock" in sql for sql in consultas)
    assert any("SET LOCAL search_path TO public" in sql for sql in consultas)
    ncm = [sql for sql in consultas if "CREATE TABLE fiscal_ncm_contextos" in sql]
    assert len(ncm) == (0 if ncm_existente else 1)
    aplicadas = [sql for sql in consultas if "CREATE TABLE classificacoes_tecnicas_produtos" in sql]
    assert len(aplicadas) == (0 if existente else 1)
    if aplicadas:
        assert "INSERT INTO classificacoes_tecnicas_produtos" in aplicadas[0]
        assert "\nBEGIN;" not in aplicadas[0] and "\nCOMMIT;" not in aplicadas[0]
    conn.__exit__.assert_called_once_with(None, None, None)
    conn.close.assert_called_once()


@pytest.mark.parametrize(("banco", "trigger"), [
    ("outro_banco", 1),
    ("smart_tec_fiscal_v1_homolog_db", 0),
])
def test_destino_real_e_protecao_ncm_sao_exigidos(monkeypatch, banco, trigger):
    monkeypatch.setenv("SMARTTEC_ENV", "staging")
    monkeypatch.setattr(fiscal_ncm_migracao, "get_database_url", lambda: URL)
    conn, cursor = MagicMock(), MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    cursor.fetchone.side_effect = [(banco,), ("fiscal_ncm_contextos",), (trigger,)]
    monkeypatch.setattr(fiscal_ncm_migracao.psycopg2, "connect", lambda **_: conn)
    with pytest.raises(RuntimeError):
        fiscal_ncm_migracao.main()
    assert not any("CREATE TABLE classificacoes_tecnicas_produtos" in call.args[0]
                   for call in cursor.execute.call_args_list)
    assert conn.__exit__.call_args.args[0] is RuntimeError
    conn.close.assert_called_once()


def test_falha_na_migration_aborta_transacao(monkeypatch):
    monkeypatch.setenv("SMARTTEC_ENV", "staging")
    monkeypatch.setattr(fiscal_ncm_migracao, "get_database_url", lambda: URL)
    conn, cursor = MagicMock(), MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    cursor.fetchone.side_effect = [
        ("smart_tec_fiscal_v1_homolog_db",), ("fiscal_ncm_contextos",), (1,), (None,),
    ]

    def executar(sql):
        if "CREATE TABLE classificacoes_tecnicas_produtos" in sql:
            raise RuntimeError("erro sintetico")

    cursor.execute.side_effect = executar
    monkeypatch.setattr(fiscal_ncm_migracao.psycopg2, "connect", lambda **_: conn)
    with pytest.raises(RuntimeError, match="erro sintetico"):
        fiscal_ncm_migracao.main()
    assert conn.__exit__.call_args.args[0] is RuntimeError
    conn.close.assert_called_once()
