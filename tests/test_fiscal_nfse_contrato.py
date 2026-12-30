"""Contrato oficial consultado somente por GET em homologacao, com rede simulada."""
import json
import ssl
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
from app.models.empresa_usuario import EmpresaUsuarioDB
from app.services import fiscal_nfse_conexao as conexao, fiscal_nfse_contrato as contrato
from test_fiscal_nfse_conexao import diagnostico, infra, a1, fiscal  # noqa: F401

ROTA = "/fiscal/nfse/diagnostico-contrato-homologacao"
CONFIRMACAO = {"confirmacao_consulta_documentacao": True}
SPEC = {
    "openapi": "3.0.1",
    "servers": [{"url": "/API/SefinNacional"}],
    "paths": {
        "/nfse": {"post": {"requestBody": {"content": {"application/json": {
            "schema": {"$ref": "#/components/schemas/DpsInput"}
        }}}}},
        "/dps/{id}": {"head": {}},
    },
    "components": {"schemas": {"DpsInput": {"properties": {
        "dpsXmlGZipB64": {"type": "string"}
    }}}},
}
DOC = b"""<html><script>var config={urls:[{"url":"v1/swagger.json"}]};</script></html>"""
SPEC_PATH = "/API/SefinNacional/docs/v1/swagger.json"


@pytest.mark.parametrize("url", [
    "v1/swagger.json",
    "/API/SefinNacional/docs/v1/swagger.json",
    "https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional/docs/v1/swagger.json",
])
def test_caminho_explicitamente_documentado(url):
    assert contrato._path_especificacao(url) == SPEC_PATH
    assert contrato._url_anunciada(json.dumps({"url": url}).encode()) == SPEC_PATH


@pytest.mark.parametrize("url", [
    "https://sefin.nfse.gov.br/API/SefinNacional/docs/v1/swagger.json",
    "https://evil.invalid/API/SefinNacional/docs/v1/swagger.json",
    "http://sefin.producaorestrita.nfse.gov.br/API/SefinNacional/docs/v1/swagger.json",
    "/API/SefinNacional/../v1/swagger.json",
    "/API/SefinNacional/%2e%2e/v1/swagger.json",
    "/API/SefinNacional/nfse",
    "v1/swagger.json?redirect=x",
])
def test_caminho_inseguro_ou_operacao_fiscal_nao_consultados(url):
    assert contrato._path_especificacao(url) is None
    assert contrato._url_anunciada(json.dumps({"url": url}).encode()) is None


def test_multiplas_bases_de_especificacao_nao_escolhe_uma():
    assert contrato._url_anunciada(b'{"urls":[{"url":"v1/swagger.json"},{"url":"v2/swagger.json"}]}') is None


def test_resumo_openapi_com_referencia_local():
    assert contrato._resumo_openapi(json.dumps(SPEC).encode()) == {
        "formato": "OPENAPI_3",
        "base_documentada": "/API/SefinNacional",
        "rota_post_documentada": "/nfse",
        "rota_head_documentada": "/dps/{id}",
        "campo_dps_gzip_documentado": True,
    }


def test_resumo_swagger_2():
    swagger = {
        "swagger": "2.0", "host": conexao.HOST_SEFIN_TESTE, "basePath": "/SefinNacional",
        "paths": {"/nfse": {"post": {"parameters": [{"in": "body", "schema": {
            "$ref": "#/definitions/DpsInput"
        }}]}}, "/dps/{id}": {"head": {}}},
        "definitions": {"DpsInput": {"properties": {"dpsXmlGZipB64": {"type": "string"}}}},
    }
    data = contrato._resumo_openapi(json.dumps(swagger).encode())
    assert data["formato"] == "SWAGGER_2"
    assert data["base_documentada"] == "/SefinNacional"
    assert data["campo_dps_gzip_documentado"] is True


def test_resumo_nao_inventa_base_campos_ou_rota():
    doc = {
        "openapi": "3.0.0", "servers": [{"url": "https://sefin.nfse.gov.br/v2"}],
        "paths": {"/nfse": {"get": {}}, "/dps/{id}": {"get": {}}},
    }
    data = contrato._resumo_openapi(json.dumps(doc).encode())
    assert data["base_documentada"] is None
    assert data["rota_post_documentada"] is None and data["rota_head_documentada"] is None
    assert data["campo_dps_gzip_documentado"] is False
    assert contrato._resumo_openapi(b'{"paths":{}}') is None
    assert contrato._resumo_openapi(b'<html>erro</html>') is None


@pytest.mark.parametrize("status", [301, 403, 404, 500])
def test_get_sem_redirect_ou_corpo_de_erro(monkeypatch, status):
    http = MagicMock()
    sessao = http.return_value
    sessao.sock.version.return_value = "TLSv1.3"
    sessao.sock.getpeercert.return_value = {"subject": "sintetico"}
    resposta = sessao.getresponse.return_value.__enter__.return_value
    resposta.status = status
    monkeypatch.setattr(contrato.http.client, "HTTPSConnection", http)
    ctx = SimpleNamespace(check_hostname=True, verify_mode=ssl.CERT_REQUIRED)
    assert contrato._get(ctx, contrato.DOC_PATH) == (status, None, None)
    http.assert_called_once_with(conexao.HOST_SEFIN_TESTE, 443, context=ctx, timeout=conexao.TIMEOUT_TLS)
    assert sessao.request.call_args.args == ("GET", contrato.DOC_PATH)
    resposta.read.assert_not_called()
    sessao.close.assert_called_once()


def test_get_rejeita_contexto_inseguro_e_rota_fiscal(monkeypatch):
    http = Mock(side_effect=AssertionError("rede proibida"))
    monkeypatch.setattr(contrato.http.client, "HTTPSConnection", http)
    with pytest.raises(ValueError):
        contrato._get(SimpleNamespace(check_hostname=False), contrato.DOC_PATH)
    with pytest.raises(ValueError):
        contrato._get(SimpleNamespace(check_hostname=True, verify_mode=ssl.CERT_REQUIRED), "/SefinNacional/nfse")
    http.assert_not_called()


def test_get_rejeita_documento_acima_do_limite(monkeypatch):
    http = MagicMock()
    sessao = http.return_value
    sessao.sock.version.return_value = "TLSv1.3"
    sessao.sock.getpeercert.return_value = {"subject": "sintetico"}
    resposta = sessao.getresponse.return_value.__enter__.return_value
    resposta.status = 200
    resposta.getheader.side_effect = lambda key: "text/html" if key == "Content-Type" else None
    resposta.read.return_value = b"x" * (contrato.MAX_DOC_BYTES + 1)
    monkeypatch.setattr(contrato.http.client, "HTTPSConnection", http)
    ctx = SimpleNamespace(check_hostname=True, verify_mode=ssl.CERT_REQUIRED)
    assert contrato._get(ctx, contrato.DOC_PATH) == (200, None, None)
    resposta.read.assert_called_once_with(contrato.MAX_DOC_BYTES + 1)
    sessao.close.assert_called_once()


@pytest.fixture
def consulta_contrato(diagnostico, monkeypatch):
    monkeypatch.setenv(conexao.FLAG_CONSULTA_DPS, "1")
    monkeypatch.setattr(conexao.os, "memfd_create", Mock(), raising=False)
    contexto = SimpleNamespace(check_hostname=True, verify_mode=ssl.CERT_REQUIRED)
    monkeypatch.setattr(conexao, "_contexto_tls", Mock(return_value=contexto))
    get = Mock(side_effect=[
        (200, "text/html", DOC),
        (200, "application/json", json.dumps(SPEC).encode()),
    ])
    monkeypatch.setattr(contrato, "_get", get)
    return diagnostico, get, contexto


def test_rota_consulta_com_cofre_sem_dps_ou_reserva(consulta_contrato):
    ((db, _, _, _, client), abertura, _), get, contexto = consulta_contrato
    counts = [db.query(model).count() for model in (DpsLocalDB, NumeracaoDpsDB)]
    r = client.post(ROTA, json=CONFIRMACAO)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["empresa_id"] == 1 and data["ambiente"] == "HOMOLOGACAO"
    assert data["status"] == "OPENAPI_IDENTIFICADO"
    assert data["codigo_http_docs"] == data["codigo_http_openapi"] == 200
    assert data["rota_head_documentada"] == "/dps/{id}"
    assert not any(data[k] for k in ("algoritmo_api_confirmado", "credenciamento_verificado",
                                     "transmissao_habilitada", "dps_enviada", "persistido"))
    assert counts == [db.query(model).count() for model in (DpsLocalDB, NumeracaoDpsDB)]
    assert get.call_count == 2
    assert get.call_args_list[0].args == (contexto, contrato.DOC_PATH)
    assert get.call_args_list[1].args == (contexto, SPEC_PATH)
    assert get.call_args_list[1].kwargs == {"spec": True}
    abertura.assert_called_once_with(1)


@pytest.mark.parametrize("status", [403, 404])
def test_rota_documentacao_recusada_nao_busca_spec(consulta_contrato, status):
    ((_, _, _, _, client), _, _), get, _ = consulta_contrato
    get.side_effect = None
    get.return_value = (status, None, None)
    r = client.post(ROTA, json=CONFIRMACAO)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "HTTP_NAO_OK"
    assert r.json()["codigo_http_docs"] == status
    assert r.json()["codigo_http_openapi"] is None
    get.assert_called_once()


def test_rota_sem_url_explicito_nao_inventa_swagger(consulta_contrato):
    ((_, _, _, _, client), _, _), get, _ = consulta_contrato
    get.side_effect = None
    get.return_value = (200, "text/html", b"<html>sem URL</html>")
    r = client.post(ROTA, json=CONFIRMACAO)
    assert r.status_code == 200 and r.json()["status"] == "DOCUMENTACAO_SEM_OPENAPI"
    get.assert_called_once()


@pytest.mark.parametrize("flag,valor", [
    (conexao.FLAG_CONSULTA_DPS, "0"), ("SMARTTEC_ENV", "production"),
    ("SMARTTEC_NFSE_HOMOLOGACAO_EMPRESA_ID", "2"),
])
def test_rota_bloqueia_antes_de_acessar_cofre(consulta_contrato, monkeypatch, flag, valor):
    ((_, _, _, _, client), abertura, _), get, _ = consulta_contrato
    monkeypatch.setenv(flag, valor)
    assert client.post(ROTA, json=CONFIRMACAO).status_code == 404
    abertura.assert_not_called()
    get.assert_not_called()


def test_rota_exige_admin_e_confirmacao(consulta_contrato):
    ((db, _, _, _, client), abertura, _), get, _ = consulta_contrato
    assert client.post(ROTA, json={**CONFIRMACAO, "url": "https://evil.invalid"}).status_code == 422
    db.query(EmpresaUsuarioDB).update({"papel": "USUARIO"})
    db.commit()
    assert client.post(ROTA, json=CONFIRMACAO).status_code == 403
    abertura.assert_not_called()
    get.assert_not_called()



@pytest.mark.parametrize("url,esperado", [
    ("./v1/swagger.json", SPEC_PATH),
    ("../swagger/v1/swagger.json", "/API/SefinNacional/swagger/v1/swagger.json"),
])
def test_referencia_relativa_normalizada(url, esperado):
    assert contrato._path_especificacao(url) == esperado


@pytest.mark.parametrize("url", [
    "../../../swagger.json",
    "../nfse",
    "https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional/../swagger.json",
])
def test_referencia_relativa_nao_escapa_escopo(url):
    assert contrato._path_especificacao(url) is None


def test_referencia_escapada_html_e_json():
    assert contrato._url_anunciada(b'{&quot;url&quot;: &quot;./v1/swagger.json&quot;}') == SPEC_PATH
    assert contrato._url_anunciada(br'{\"url\":\"./v1/swagger.json\"}') == SPEC_PATH


def test_inicializador_apenas_script_explicitamente_anunciado():
    html = b'<script src="./swagger-initializer.js"></script><script src="./swagger-ui-bundle.js"></script>'
    assert contrato._inicializador_anunciado(html) == "/API/SefinNacional/docs/swagger-initializer.js"
    assert contrato._inicializador_anunciado(b'<script src="https://outro.invalid/API/SefinNacional/docs/index.js"></script>') is None
    assert contrato._inicializador_anunciado(b'<script src="../index.js"></script>') is None
    assert contrato._inicializador_anunciado(b'<script src="./index.js"></script><script src="./swagger-initializer.js"></script>') is None


def test_get_inicializador_sem_executar_js(monkeypatch):
    http = MagicMock()
    sessao = http.return_value
    sessao.sock.version.return_value = "TLSv1.3"
    sessao.sock.getpeercert.return_value = {"subject": "sintetico"}
    resposta = sessao.getresponse.return_value.__enter__.return_value
    resposta.status = 200
    resposta.getheader.side_effect = lambda key: "application/javascript" if key == "Content-Type" else None
    resposta.read.return_value = b'url: "./v1/swagger.json"'
    monkeypatch.setattr(contrato.http.client, "HTTPSConnection", http)
    ctx = SimpleNamespace(check_hostname=True, verify_mode=ssl.CERT_REQUIRED)
    path = "/API/SefinNacional/docs/swagger-initializer.js"
    assert contrato._get(ctx, path, init=True) == (200, "application/javascript", resposta.read.return_value)
    assert sessao.request.call_args.args == ("GET", path)
    sessao.close.assert_called_once()
    with pytest.raises(ValueError):
        contrato._get(ctx, path)
    with pytest.raises(ValueError):
        contrato._get(ctx, "/API/SefinNacional/nfse", init=True)
    http.assert_called_once()


def test_rota_le_inicializador_e_openapi_sem_executar_operacao_fiscal(consulta_contrato):
    ((_, _, _, _, client), _, _), get, contexto = consulta_contrato
    html = b'<script src="./swagger-initializer.js"></script>'
    get.side_effect = [
        (200, "text/html", html),
        (200, "application/javascript", b'url: "../swagger/v1/swagger.json"'),
        (200, "application/json", json.dumps(SPEC).encode()),
    ]
    r = client.post(ROTA, json=CONFIRMACAO)
    assert r.status_code == 200, r.text
    dados = r.json()
    assert dados["status"] == dados["detalhe_documentacao"] == "OPENAPI_IDENTIFICADO"
    assert dados["codigo_http_inicializador"] == 200 and dados["codigo_http_openapi"] == 200
    assert dados["dps_enviada"] is False
    assert get.call_count == 3
    assert get.call_args_list[1].args == (contexto, "/API/SefinNacional/docs/swagger-initializer.js")
    assert get.call_args_list[1].kwargs == {"init": True}
    assert get.call_args_list[2].args == (contexto, "/API/SefinNacional/swagger/v1/swagger.json")
    assert get.call_args_list[2].kwargs == {"spec": True}


def test_rota_html_nao_identificado_e_conteudo_incompativel(consulta_contrato):
    ((_, _, _, _, client), _, _), get, _ = consulta_contrato
    get.side_effect = None
    get.return_value = (200, None, None)
    r = client.post(ROTA, json=CONFIRMACAO)
    assert r.status_code == 200
    assert r.json()["detalhe_documentacao"] == "CONTEUDO_INCOMPATIVEL"
    get.assert_called_once()
    get.reset_mock()
    get.return_value = (200, "text/html", b"<html>sem configuracao</html>")
    r = client.post(ROTA, json=CONFIRMACAO)
    assert r.status_code == 200
    assert r.json()["detalhe_documentacao"] == "HTML_SEM_REFERENCIA"
    get.assert_called_once()


def test_swagger_v2_documentado_redoc_emissao_normal(monkeypatch):
    monkeypatch.setenv("SMARTTEC_NFSE_AMBIENTE", "PRODUCAO")
    # Recorte dos campos do Swagger 2.0 exportado do ReDoc oficial em
    # 29/12/2026. A declaração http jamais é usada pelo transporte TLS.
    spec = {
        "swagger": "2.0", "host": "sefin.nfse.gov.br",
        "basePath": "/v2/", "schemes": ["http"],
        "paths": {
            "/decisao-judicial/nfse": {"post": {}},
            "/nfse": {"post": {"parameters": [{"in": "body", "schema": {
                "$ref": "#/definitions/NFSePostRequest"
            }}]}},
            "/dps/{id}": {"get": {}, "head": {}},
            "/nfse/{chaveAcesso}": {"get": {}},
        },
        "definitions": {"NFSePostRequest": {
            "required": ["dpsXmlGZipB64"],
            "properties": {"dpsXmlGZipB64": {"type": "string"}},
        }},
    }
    assert contrato._resumo_openapi(json.dumps(spec).encode()) == {
        "formato": "SWAGGER_2", "base_documentada": "/v2",
        "rota_post_documentada": "/nfse", "rota_head_documentada": "/dps/{id}",
        "campo_dps_gzip_documentado": True,
    }
    spec["basePath"] = "/v2//"
    assert contrato._resumo_openapi(json.dumps(spec).encode())["base_documentada"] is None
    spec["paths"].pop("/nfse")
    assert contrato._resumo_openapi(json.dumps(spec).encode())["rota_post_documentada"] is None


@pytest.mark.parametrize("html", [
    b'<redoc spec-url="../swagger/v1/swagger.json"></redoc>',
    b'<script>Redoc.init("../swagger/v1/swagger.json", {}, document.body)</script>',
])
def test_redoc_referencia_explicita_mesmo_host(monkeypatch, html):
    monkeypatch.setenv("SMARTTEC_NFSE_AMBIENTE", "PRODUCAO")
    assert contrato._url_anunciada(html) == "/v2/swagger/v1/swagger.json"


@pytest.mark.parametrize("html", [
    b'<redoc spec-url="https://outro.invalid/v2/swagger.json"></redoc>',
    b'<redoc spec-url="http://sefin.nfse.gov.br/v2/swagger.json"></redoc>',
    b'<redoc spec-url="/v2/nfse"></redoc>',
    b'<redoc spec-url="/API/SefinNacional/swagger.json"></redoc>',
    b'<redoc spec-url="/v2/swagger.json"></redoc><redoc spec-url="/v2/openapi.json"></redoc>',
])
def test_redoc_nao_segue_referencias_inseguras_ou_ambiguas(monkeypatch, html):
    monkeypatch.setenv("SMARTTEC_NFSE_AMBIENTE", "PRODUCAO")
    assert contrato._url_anunciada(html) is None


def test_diagnostico_producao_exige_admin_da_plataforma(monkeypatch):
    from fastapi import HTTPException
    from app.routes import fiscal_nfse as rota

    monkeypatch.setenv("SMARTTEC_NFSE_AMBIENTE", "PRODUCAO")
    bloqueado = Mock(side_effect=AssertionError("não acessar o diagnóstico"))
    monkeypatch.setattr(rota, "_controle_local", bloqueado)
    with pytest.raises(HTTPException) as erro:
        rota.diagnosticar_contrato_producao(None, None, None, SimpleNamespace(
            is_platform_owner=False, is_platform_administrator=False,
        ))
    assert erro.value.status_code == 403
    bloqueado.assert_not_called()
