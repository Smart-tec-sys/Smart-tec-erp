"""Isolamento de transporte/contrato V2 com HTTP e banco simulados."""
import base64
import gzip
import json
import ssl
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import HTTPException
from sqlalchemy.engine import make_url

from app.services import fiscal_nfse_transporte as t, fiscal_nfse_conexao as c, fiscal_nfse_contrato as ct
from app.tenant.context import TenantContext


@pytest.fixture
def producao(monkeypatch):
    monkeypatch.setenv("SMARTTEC_NFSE_AMBIENTE", "PRODUCAO")
    monkeypatch.setenv("SMARTTEC_ENV", "production")


@pytest.fixture
def http(producao, monkeypatch):
    fabrica = MagicMock()
    sessao = fabrica.return_value
    sessao.sock.version.return_value = "TLSv1.3"
    sessao.sock.getpeercert.return_value = {"subject": "sintetico"}
    resposta = sessao.getresponse.return_value.__enter__.return_value
    resposta.status = 200
    resposta.getheader.side_effect = {"Content-Type": "application/json", "Content-Encoding": "identity"}.get
    resposta.read.return_value = b'{"tipoAmbiente":1}'
    monkeypatch.setattr(t.http.client, "HTTPSConnection", fabrica)
    return fabrica, sessao, resposta, SimpleNamespace(check_hostname=True, verify_mode=ssl.CERT_REQUIRED)


def test_producao_so_v2_mesmo_apos_redirect_ou_timeout(http):
    fabrica, sessao, resposta, ctx = http
    resposta.status = 302
    assert t.bases() == ("/v2",)
    assert t.consultar_dps(ctx, "/v2", "1" * 42).codigo_http == 302
    fabrica.assert_called_once_with("sefin.nfse.gov.br", 443, context=ctx, timeout=t.TIMEOUT_TLS)
    assert sessao.request.call_args.args == ("GET", "/v2/dps/" + "1" * 42)
    sessao.request.assert_called_once()
    resposta.read.assert_not_called()
    sessao.connect.side_effect = TimeoutError()
    assert t.consultar_nfse(ctx, "/v2", "2" * 50).codigo_http is None
    assert sessao.request.call_count == 1


@pytest.mark.parametrize("base", ["/SefinNacional", "/API/SefinNacional", "https://sefin.nfse.gov.br/v2", "/v2/../SefinNacional"])
def test_producao_rejeita_bases_cruzadas_antes_http(http, base):
    fabrica, _, _, ctx = http
    with pytest.raises(ValueError):
        t.consultar_dps(ctx, base, "1" * 42)
    fabrica.assert_not_called()


def test_producao_sem_sondagem_e_sem_envio_xml_de_outro_ambiente(http):
    fabrica, _, _, ctx = http
    with pytest.raises(ValueError):
        t.sondar_emissao(ctx, "/v2")
    for versao, tpamb in (("1.01", "1"), ("1.02", "2")):
        xml = f'<DPS xmlns="http://www.sped.fazenda.gov.br/nfse" versao="{versao}"><infDPS><tpAmb>{tpamb}</tpAmb></infDPS></DPS>'.encode()
        with pytest.raises(ValueError):
            t.enviar_dps(ctx, "/v2", xml)
    fabrica.assert_not_called()


def test_producao_um_post_v2_xml_102(http):
    _, sessao, _, ctx = http
    xml = b'<DPS xmlns="http://www.sped.fazenda.gov.br/nfse" versao="1.02"><infDPS><tpAmb>1</tpAmb></infDPS></DPS>'
    t.enviar_dps(ctx, "/v2", xml)
    sessao.request.assert_called_once()
    args, kwargs = sessao.request.call_args
    assert args == ("POST", "/v2/nfse")
    assert gzip.decompress(base64.b64decode(json.loads(kwargs["body"])["dpsXmlGZipB64"])) == xml


def test_producao_json_ambiente_divergente_nao_confirma_retorno(producao):
    for amb, esperado in ((1, "ERRO_FISCAL"), (2, "JSON_RECEBIDO")):
        r = t.resumo_sondagem("/v2", "1" * 42, t.RespostaLeitura(422, {"tipoAmbiente": amb, "erros": [{"codigo": "E0001"}]}))
        assert r["estado"] == esperado


def test_producao_conexao_exige_flags_empresa_e_bind_exatos(producao, monkeypatch):
    tenant = TenantContext(1, 1)
    bind = SimpleNamespace(url=make_url("postgresql://teste@pg-prod-sintetico/fiscal_prod_sintetico"))
    db = SimpleNamespace(get_bind=lambda: bind, connection=lambda: object())
    monkeypatch.setattr(c, "inspect", lambda conn: SimpleNamespace(has_table=lambda nome: True))
    monkeypatch.setattr(c, "importacao_empresa_disponivel", lambda tenant: True)
    monkeypatch.setattr(c.os, "memfd_create", Mock(), raising=False)
    for suffix in ("CONTROLE", "CONEXAO"):
        monkeypatch.setenv("SMARTTEC_NFSE_HOMOLOGACAO_" + suffix, "1")
        monkeypatch.delenv("SMARTTEC_NFSE_PRODUCAO_" + suffix, raising=False)
    assert not c.disponivel(db, tenant)
    monkeypatch.setenv("SMARTTEC_NFSE_PRODUCAO_CONTROLE", "1")
    monkeypatch.setenv("SMARTTEC_NFSE_PRODUCAO_CONEXAO", "1")
    monkeypatch.setenv("SMARTTEC_NFSE_PRODUCAO_EMPRESA_ID", "1")
    monkeypatch.setenv("SMARTTEC_NFSE_PRODUCAO_DB_HOST", "pg-prod-sintetico")
    monkeypatch.setenv("SMARTTEC_NFSE_PRODUCAO_DB_NAME", "fiscal_prod_sintetico")
    assert c.disponivel(db, tenant)
    for url in (f"postgresql://teste@{c.HOST}/{c.BANCO}", "postgresql://teste@outro/fiscal_prod_sintetico", "sqlite://"):
        bind.url = make_url(url)
        assert not c.disponivel(db, tenant)
    bind.url = make_url("postgresql://teste@pg-prod-sintetico/fiscal_prod_sintetico")
    monkeypatch.setenv("SMARTTEC_NFSE_PRODUCAO_EMPRESA_ID", "2")
    assert not c.disponivel(db, tenant)


def test_legado_homologacao_nao_consulta_em_producao(producao, monkeypatch):
    contexto = Mock(side_effect=AssertionError("cofre não pode abrir"))
    monkeypatch.setattr(c, "_preparar_contexto", contexto)
    for func in (c.diagnosticar, ct.consultar_contrato):
        with pytest.raises(HTTPException) as erro:
            func(Mock(), TenantContext(1, 1))
        assert erro.value.status_code == 404
    with pytest.raises(HTTPException):
        c.consultar_dps(Mock(), TenantContext(1, 1), Mock())
    with pytest.raises(ValueError):
        c._get_json_adn(Mock(), "3550308")
    contexto.assert_not_called()


def test_contrato_v2_apenas_documentos_do_mesmo_host(producao):
    assert ct.doc_path() == "/v2/docs/index"
    assert ct._path_especificacao("./v1/swagger.json") == "/v2/docs/v1/swagger.json"
    assert ct._path_inicializador("./swagger-initializer.js") == "/v2/docs/swagger-initializer.js"
    for url in ("https://sefin.producaorestrita.nfse.gov.br/v2/docs/v1/swagger.json",
                "/SefinNacional/docs/v1/swagger.json", "/v2/nfse", "../../../swagger.json"):
        assert ct._path_especificacao(url) is None
    doc = {"openapi": "3.0.1", "servers": [{"url": "https://sefin.nfse.gov.br/v2"}], "paths": {"/nfse": {"post": {}}, "/dps/{id}": {"head": {}}}}
    assert ct._resumo_openapi(json.dumps(doc).encode())["base_documentada"] == "/v2"
    doc["servers"] = [{"url": "https://sefin.nfse.gov.br/SefinNacional"}]
    assert ct._resumo_openapi(json.dumps(doc).encode())["base_documentada"] is None


@pytest.mark.parametrize("codigo,dados,esperado", [
    (404, {"tipoAmbiente":1,"versaoAplicativo":"sintetico","dataHoraProcessamento":"2026-12-29T12:00:00-03:00","erro":{"codigo":"E9999"}}, True),
    (404, {}, False),
    (404, None, False),
    (404, {"tipoAmbiente":2,"versaoAplicativo":"sintetico","dataHoraProcessamento":"2026-12-29T12:00:00-03:00","erro":{"codigo":"E9999"}}, False),
    (404, {"tipoAmbiente":1,"versaoAplicativo":"sintetico","dataHoraProcessamento":"2026-12-29T12:00:00-03:00","erro":{"codigo":"E9999"},"chaveAcesso":"1"*50}, False),
    (200, {"tipoAmbiente":1,"chaveAcesso":"1"*50}, False),
])
def test_404_exige_envelope_oficial_producao(producao, codigo, dados, esperado):
    assert t.dps_sem_nfse_producao(t.RespostaLeitura(codigo,dados), "1"*42) == esperado


def test_configuracao_consulta_primeira_dps_sem_post(producao, monkeypatch):
    from app.services import fiscal_nfse_controle as controle
    empresa = SimpleNamespace(id=1)
    tenant = TenantContext(1,1)
    ctx = object()
    cnpj = "11222333000181"
    monkeypatch.setattr(c, "consulta_dps_disponivel", lambda *_: True)
    monkeypatch.setattr(c, "_preparar_contexto", lambda *_: (empresa,cnpj,None,ctx))
    consulta = Mock(return_value=t.RespostaLeitura(404,{"tipoAmbiente":1,
        "versaoAplicativo":"sintetico","dataHoraProcessamento":"2026-12-29T12:00:00-03:00",
        "erro":{"codigo":"E9999"}}))
    enviar = Mock(side_effect=AssertionError("POST proibido"))
    monkeypatch.setattr(t, "consultar_dps", consulta)
    monkeypatch.setattr(t, "enviar_dps", enviar)
    controle._verificar_numero_nacional(Mock(),tenant,empresa,cnpj,"3550308",10001,1)
    consulta.assert_called_once_with(ctx,"/v2","35503082"+cnpj+"10001"+"000000000000001")
    for response in (t.RespostaLeitura(200,{}), t.RespostaLeitura(404,None), t.RespostaLeitura(503,None)):
        consulta.return_value=response
        with pytest.raises(ValueError):
            controle._verificar_numero_nacional(Mock(),tenant,empresa,cnpj,"3550308",10001,1)
    enviar.assert_not_called()
