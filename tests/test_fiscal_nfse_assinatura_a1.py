"""Assinatura A1 de ensaio: cofre sintetico, sem transmissao ou reserva."""
from hashlib import sha256
from unittest.mock import Mock

import pytest
from lxml import etree

from app.models.empresa_usuario import EmpresaUsuarioDB
from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
from app.services import fiscal_nfse_conexao as conexao
from app.services.fiscal_nfse_retorno_lab import dps_sintetica
from app.services.fiscal_nfse_dps import NS, _schema
from test_fiscal_nfse_conexao import diagnostico, infra, a1, fiscal  # noqa: F401
from test_fiscal_preparacao import configurar_nfse_teste

ROTA = "/fiscal/vendas/1/nfse/dps-local/ensaio-assinatura-a1"
CONFIRMACAO = {"confirmacao_ensaio_a1_sem_envio": True}


@pytest.fixture
def assinatura(diagnostico, monkeypatch):
    (db, _, _, _, client), abertura, tls = diagnostico
    # Funciona tambem no Windows: o ensaio nao deve criar contexto TLS/memfd.
    monkeypatch.setattr(conexao.os, "memfd_create", Mock(side_effect=AssertionError("memfd proibido")), raising=False)
    monkeypatch.setattr(conexao, "_contexto_tls", Mock(side_effect=AssertionError("TLS proibido")))
    configurar_nfse_teste(diagnostico[0])
    xml, _ = dps_sintetica()
    root = etree.fromstring(xml)
    inf = root.find(f"{{{NS}}}infDPS")
    ident = "DPS355030821122233300018100012000000000000007"
    inf.set("Id", ident)
    inf.find(f"{{{NS}}}verAplic").text = "SmartTec-ERP"
    inf.find(f"{{{NS}}}serie").text = "12"
    inf.find(f"{{{NS}}}nDPS").text = "7"
    inf.find(f"{{{NS}}}prest/{{{NS}}}CNPJ").text = "11222333000181"
    assert _schema().validate(root)
    xml = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
    db.add(NumeracaoDpsDB(empresa_id=1, ambiente="HOMOLOGACAO", cnpj="11222333000181",
                          municipio="3550308", serie=12, proximo_numero=8, usuario_id=1))
    db.flush()
    db.add(DpsLocalDB(empresa_id=1, pedido_id=1, usuario_id=1, ambiente="HOMOLOGACAO",
                     cnpj="11222333000181", municipio="3550308", serie=12, numero=7,
                     identificador=ident, referencia_preparacao="a"*64, requisicao_hash="b"*64,
                     xml_sha256=sha256(xml).hexdigest(), xml=xml, total_servicos=1,
                     status="PREPARADA_LOCAL"))
    db.commit()
    return db, client, abertura, tls, xml


def test_ensaio_a1_reutiliza_cofre_e_preserva_dps(assinatura):
    db, client, abertura, tls, xml = assinatura
    resposta = client.post(ROTA, json=CONFIRMACAO)
    assert resposta.status_code == 200, resposta.text
    assert resposta.headers["cache-control"] == "no-store"
    data = resposta.json()
    assert data["numero"] == "7" and data["serie"] == 12 and data["pedido_id"] == 1
    assert data["algoritmo"] == "RSA_SHA256"
    assert all(data[k] is True for k in ("assinatura_verificada_localmente", "pacote_verificado_localmente", "a1_real_utilizado"))
    assert all(data[k] is False for k in ("algoritmo_api_confirmado", "persistido", "transmitido", "autorizado"))
    assert not set(data) & {"xml", "pfx", "senha", "certificado", "identificador"}
    db.expire_all()
    row = db.query(DpsLocalDB).one()
    assert row.xml == xml and row.xml_sha256 == sha256(xml).hexdigest()
    assert row.status == "PREPARADA_LOCAL"
    assert db.query(NumeracaoDpsDB).one().proximo_numero == 8
    abertura.assert_called_once_with(1)
    tls.assert_not_called()


@pytest.mark.parametrize("campo,valor", [("SMARTTEC_ENV", "production"),
    ("SMARTTEC_NFSE_HOMOLOGACAO_CONEXAO", "0"), ("SMARTTEC_NFSE_HOMOLOGACAO_EMPRESA_ID", "2")])
def test_ensaio_a1_bloqueado_fora_ambiente(assinatura, monkeypatch, campo, valor):
    _, client, abertura, tls, _ = assinatura
    monkeypatch.setenv(campo, valor)
    assert client.post(ROTA, json=CONFIRMACAO).status_code == 404
    abertura.assert_not_called()
    tls.assert_not_called()


def test_ensaio_a1_requer_admin_e_confirmacao(assinatura):
    db, client, abertura, tls, _ = assinatura
    assert client.post(ROTA, json={"confirmacao_ensaio_a1_sem_envio": False}).status_code == 422
    assert client.post(ROTA, json={**CONFIRMACAO, "xml": "externo"}).status_code == 422
    db.query(EmpresaUsuarioDB).update({"papel": "USUARIO"})
    db.commit()
    assert client.post(ROTA, json=CONFIRMACAO).status_code == 403
    abertura.assert_not_called()
    tls.assert_not_called()


def test_ensaio_a1_bloqueia_xml_corrompido_antes_cofre(assinatura):
    db, client, abertura, tls, xml = assinatura
    row = db.query(DpsLocalDB).one()
    row.xml = xml.replace(b"<nDPS>7</nDPS>", b"<nDPS>8</nDPS>")
    db.commit()
    assert client.post(ROTA, json=CONFIRMACAO).status_code == 409
    abertura.assert_not_called()
    tls.assert_not_called()


def test_ensaio_a1_recusa_ambiente_xml_producao_mesmo_com_hash(assinatura):
    db, client, abertura, tls, xml = assinatura
    row = db.query(DpsLocalDB).one()
    row.xml = xml.replace(b"<tpAmb>2</tpAmb>", b"<tpAmb>1</tpAmb>")
    row.xml_sha256 = sha256(row.xml).hexdigest()
    db.commit()
    assert client.post(ROTA, json=CONFIRMACAO).status_code == 409
    abertura.assert_not_called()
    tls.assert_not_called()


def test_diagnostico_tls_ainda_reutiliza_a1(assinatura, monkeypatch):
    _, client, abertura, tls, _ = assinatura
    contexto = Mock()
    construir = Mock(return_value=contexto)
    monkeypatch.setattr(conexao, "_contexto_tls", construir)
    resposta = client.post("/fiscal/nfse/diagnostico-conexao", json={"confirmacao_teste_conexao": True})
    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["a1_validado"] is True
    construir.assert_called_once()
    tls.assert_called_once_with(contexto)
    abertura.assert_called_once_with(1)


def test_ensaio_venda_sem_dps_nao_abre_cofre(assinatura):
    _, client, abertura, tls, _ = assinatura
    resposta = client.post(ROTA.replace("/vendas/1/", "/vendas/999/"), json=CONFIRMACAO)
    assert resposta.status_code == 404
    abertura.assert_not_called()
    tls.assert_not_called()
