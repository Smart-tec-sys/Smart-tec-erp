from unittest.mock import Mock

import pytest

from app.services.fiscal_cofre_a1 import CofreIndisponivel
from app.services.fiscal_kms_lambda import ClienteKmsViaLambda, lambda_configurado


def test_lambda_exige_staging_e_empresa_autorizada(monkeypatch):
    config = {
        "SMARTTEC_ENV": "staging",
        "SMARTTEC_AUTH_MODE": "authenticated",
        "SMARTTEC_FISCAL_A1_LAMBDA_ENABLED": "1",
        "SMARTTEC_FISCAL_SEFAZ_SP_EMPRESA_ID": "42",
        "SMARTTEC_FISCAL_A1_KMS_KEY_ARN": "arn:aws:kms:us-east-2:123456789012:key/1234567890abcdef",
        "SMARTTEC_FISCAL_A1_LAMBDA_ARN": "arn:aws:lambda:us-east-2:123456789012:function:test-fiscal",
        "SMARTTEC_FISCAL_A1_LAMBDA_ACCESS_KEY_ID": "test-key",
        "SMARTTEC_FISCAL_A1_LAMBDA_SECRET_ACCESS_KEY": "test-secret",
    }
    for key, value in config.items():
        monkeypatch.setenv(key, value)
    assert lambda_configurado(42)
    assert not lambda_configurado(43)
    monkeypatch.setenv("SMARTTEC_ENV", "production")
    assert not lambda_configurado(42)


def test_lambda_nao_aceita_contexto_de_outra_empresa():
    client = Mock()
    kms = ClienteKmsViaLambda(client, "funcao-teste", 42)
    with pytest.raises(CofreIndisponivel, match="Empresa"):
        kms.encrypt(Plaintext=b"x" * 32, EncryptionContext={"smarttec:empresa_id": "43"})
    client.invoke.assert_not_called()


@pytest.fixture
def cofre_producao(monkeypatch):
    config = {
        "SMARTTEC_ENV": "production",
        "SMARTTEC_AUTH_MODE": "authenticated",
        "SMARTTEC_FISCAL_A1_LAMBDA_PRODUCAO": "1",
        "SMARTTEC_FISCAL_A1_PRODUCAO_EMPRESA_ID": "1",
        "SMARTTEC_FISCAL_A1_KMS_KEY_ARN": "arn:aws:kms:us-east-2:123456789012:key/1234567890abcdef",
        "SMARTTEC_FISCAL_A1_LAMBDA_ARN": "arn:aws:lambda:us-east-2:123456789012:function:smarttec-fiscal-a1-producao-cofre",
        "SMARTTEC_FISCAL_A1_LAMBDA_ACCESS_KEY_ID": "test-key",
        "SMARTTEC_FISCAL_A1_LAMBDA_SECRET_ACCESS_KEY": "test-secret",
        "SMARTTEC_FISCAL_A1_LAMBDA_ENABLED": "1",
        "SMARTTEC_FISCAL_SEFAZ_SP_EMPRESA_ID": "1",
    }
    for k, v in config.items():
        monkeypatch.setenv(k, v)


def test_cofre_producao_exige_empresa_correta(cofre_producao):
    assert lambda_configurado(1)
    assert not lambda_configurado(2)


@pytest.mark.parametrize("nome,valor", [
    ("SMARTTEC_FISCAL_A1_LAMBDA_PRODUCAO", "0"),
    ("SMARTTEC_FISCAL_A1_PRODUCAO_EMPRESA_ID", "2"),
    ("SMARTTEC_AUTH_MODE", "dev"),
    ("SMARTTEC_FISCAL_A1_LAMBDA_ARN", "arn:aws:lambda:us-east-2:123456789012:function:smarttec-fiscal-a1-homolog-cofre"),
    ("SMARTTEC_FISCAL_A1_KMS_KEY_ARN", "arn:aws:kms:us-east-2:987654321000:key/1234567890abcdef"),
    ("SMARTTEC_FISCAL_A1_LAMBDA_SECRET_ACCESS_KEY", ""),
    ("SMARTTEC_ENV", "staging"),
    ("SMARTTEC_ENV", "dev"),
])
def test_cofre_producao_bloqueia_config_incompativel(cofre_producao, monkeypatch, nome, valor):
    monkeypatch.setenv(nome, valor)
    assert not lambda_configurado(1)


def test_producao_nao_recua_para_kms_staging(cofre_producao, monkeypatch):
    from app.services import fiscal_importacao_a1_empresa as imp
    monkeypatch.setenv("SMARTTEC_FISCAL_A1_LAMBDA_PRODUCAO", "0")
    fallback = Mock()
    monkeypatch.setattr(imp, "criar_provedor_kms_staging", fallback)
    with pytest.raises(CofreIndisponivel):
        imp.criar_provedor_kms_empresa(1)
    fallback.assert_not_called()
