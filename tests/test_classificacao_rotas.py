"""Testes sem acesso ao PostgreSQL e sem modificar app.main."""
import os
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from fastapi import HTTPException

from app.routes.classificacao_comercial import (
    ClassificacaoEntrada, _empresa_id, buscar_atuacoes, salvar_atuacoes,
    verificar_liberacao,
)


def test_trava_desligada_por_padrao():
    with patch.dict(os.environ, {}, clear=True):
        with pytest.raises(HTTPException) as e:
            verificar_liberacao()
        assert e.value.status_code == 503


def test_trava_ligada_explicitamente():
    with patch.dict(os.environ, {"SMARTTEC_CLASSIFICACAO_MULTIPLA_ENABLED": "true"}):
        verificar_liberacao()


def test_empresa_ausente_bloqueada():
    with pytest.raises(HTTPException) as e:
        _empresa_id(SimpleNamespace(empresa_id=None))
    assert e.value.status_code == 403


def test_consulta_passa_empresa_e_cliente():
    tenant = SimpleNamespace(empresa_id=3)
    db = Mock()
    with patch("app.routes.classificacao_comercial.listar_atuacoes", return_value=[{"atuacao": "CLIENTE", "especialidade": None}]) as f:
        assert buscar_atuacoes(5, db, tenant)["atuacoes"][0]["atuacao"] == "CLIENTE"
        f.assert_called_once_with(db, 3, 5)


def test_gravacao_confirmada_em_transacao():
    tenant = SimpleNamespace(empresa_id=3)
    db = Mock()
    data = ClassificacaoEntrada(atuacoes=[{"atuacao": "CLIENTE"}, {"atuacao": "REPRESENTANTE", "especialidade": "ARQUITETO"}])
    with patch("app.routes.classificacao_comercial.substituir_atuacoes", return_value=2) as f:
        assert salvar_atuacoes(5, data, db, tenant) == {"salvo": True, "quantidade": 2}
        db.commit.assert_called_once()
        assert f.call_args.args[:3] == (db, 3, 5)


def test_gravacao_invalida_faz_rollback():
    tenant = SimpleNamespace(empresa_id=3)
    db = Mock()
    data = ClassificacaoEntrada(atuacoes=[{"atuacao": "CLIENTE"}])
    with patch("app.routes.classificacao_comercial.substituir_atuacoes", side_effect=ValueError("Inválida")):
        with pytest.raises(HTTPException) as e:
            salvar_atuacoes(5, data, db, tenant)
        assert e.value.status_code == 422
        db.rollback.assert_called_once()
        db.commit.assert_not_called()
