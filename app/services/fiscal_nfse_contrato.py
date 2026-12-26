"""Inspecao de Swagger/OpenAPI oficial em homologacao. Nunca executa operacoes fiscais."""
import http.client
import json
import re
import ssl
from urllib.parse import urljoin, urlsplit

from fastapi import HTTPException

from app.schemas.fiscal_nfse import ContratoApiNfse
from app.services import fiscal_nfse_conexao as conexao

DOC_PATH = "/API/SefinNacional/docs/index"
MAX_DOC_BYTES = 256 * 1024
MAX_SPEC_BYTES = 2 * 1024 * 1024
# Somente JSON de contrato explicitamente anunciado pelo documento oficial.
_SPEC_PATH = re.compile(
    r"/(?:API/)?SefinNacional/(?:[A-Za-z0-9_.-]+/)*(?:swagger|openapi)\.json", re.I
)
_ROUTE_POST = re.compile(r"/(?:[A-Za-z0-9_-]+/)*nfse/?", re.I)
_ROUTE_HEAD = re.compile(r"/(?:[A-Za-z0-9_-]+/)*dps/\{[A-Za-z][A-Za-z0-9_]*\}/?", re.I)


def _path_especificacao(value):
    if not isinstance(value, str) or not value or len(value) > 400:
        return None
    value = value.replace(r"\/", "/")
    # Nao seguir redirecionamentos, percent encoding, query, fragment ou caminhos
    # ascendentes. Host fixo, sem credenciais em URL.
    if any(c in value for c in ("\\", "%", "?", "#", " ", "\r", "\n", "\t")):
        return None
    try:
        raw = urlsplit(value)
        if raw.scheme and raw.scheme != "https":
            return None
        if raw.netloc and raw.netloc.lower() not in (
            conexao.HOST_SEFIN_TESTE, conexao.HOST_SEFIN_TESTE + ":443",
        ):
            return None
        if raw.path.startswith("//") or any(s in (".", "..") for s in raw.path.split("/")):
            return None
        url = urlsplit(urljoin("https://" + conexao.HOST_SEFIN_TESTE + DOC_PATH, value))
    except ValueError:
        return None
    if (url.scheme == "https" and url.netloc.lower() in (
        conexao.HOST_SEFIN_TESTE, conexao.HOST_SEFIN_TESTE + ":443"
    ) and _SPEC_PATH.fullmatch(url.path)):
        return url.path
    return None


def _url_anunciada(html):
    # Nao executar JS nem interpretar HTML. Apenas um URL literal e unico
    # no campo url de configuracao Swagger, restrito ao proprio host.
    try:
        text = html.decode("utf-8")
    except UnicodeError:
        return None
    encontrados = {
        caminho for m in re.finditer(
            r"""(?<![\w])["']?url["']?\s*:\s*["']([^"'\r\n]{1,400})["']""", text, re.I
        ) if (caminho := _path_especificacao(m.group(1)))
    }
    return next(iter(encontrados)) if len(encontrados) == 1 else None


def _get(contexto, path, *, spec=False):
    if path != DOC_PATH and _path_especificacao(path) != path:
        raise ValueError("Caminho de documentação incompatível.")
    if not contexto.check_hostname or contexto.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("Contexto TLS sem verificação obrigatória.")
    limite = MAX_SPEC_BYTES if spec else MAX_DOC_BYTES
    sessao = http.client.HTTPSConnection(
        conexao.HOST_SEFIN_TESTE, 443, context=contexto, timeout=conexao.TIMEOUT_TLS,
    )
    codigo = None
    try:
        sessao.connect()
        tls = sessao.sock
        if tls is None or tls.version() not in ("TLSv1.2", "TLSv1.3") or not tls.getpeercert():
            return None, None, None
        sessao.request("GET", path, headers={
            "Accept": "application/json" if spec else "text/html, application/json",
            "Accept-Encoding": "identity", "Connection": "close",
        })
        with sessao.getresponse() as resposta:
            codigo = resposta.status
            if type(codigo) is not int or not 100 <= codigo <= 599:
                return None, None, None
            if codigo != 200:
                return codigo, None, None
            tipo = (resposta.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
            codificacao = (resposta.getheader("Content-Encoding") or "identity").strip().lower()
            if codificacao != "identity" or not (
                tipo == "application/json" or tipo.endswith("+json") or (not spec and tipo == "text/html")
            ):
                return codigo, None, None
            conteudo = resposta.read(limite + 1)
            if not 0 < len(conteudo) <= limite:
                return codigo, None, None
            return codigo, tipo, conteudo
    except (OSError, http.client.HTTPException):
        return codigo, None, None
    finally:
        sessao.close()


def _dict(value):
    return value if isinstance(value, dict) else {}


def _base_documentada(doc):
    # So apresentar base explicita e segura. Nao inferir uma rota efetiva
    # nem usar servidores de outros hosts/ambientes.
    valores = []
    if doc.get("swagger") == "2.0":
        if doc.get("host") not in (None, conexao.HOST_SEFIN_TESTE, conexao.HOST_SEFIN_TESTE + ":443"):
            return None
        valores = [doc.get("basePath")]
    else:
        servidores = doc.get("servers")
        if isinstance(servidores, list) and len(servidores) <= 20:
            valores = [_dict(item).get("url") for item in servidores]
    bases = set()
    for v in valores:
        if not isinstance(v, str) or len(v) > 240:
            return None
        try:
            u = urlsplit(v)
        except ValueError:
            return None
        if u.scheme or u.netloc:
            if u.scheme != "https" or u.netloc.lower() not in (
                conexao.HOST_SEFIN_TESTE, conexao.HOST_SEFIN_TESTE + ":443"
            ):
                return None
        if u.query or u.fragment or not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]*", u.path):
            return None
        bases.add(u.path)
    return next(iter(bases)) if len(bases) == 1 else None


def _resolve(doc, value):
    # Resolver apenas um nivel de referencia tipada e local. Nada de GET
    # de schemas externos ou referencias arbitrarias.
    value = _dict(value)
    ref = value.get("$ref")
    if not isinstance(ref, str):
        return value
    if not re.fullmatch(r"#/(?:components/(?:schemas|requestBodies)|definitions|parameters)/[A-Za-z0-9_.-]+", ref):
        return {}
    node = doc
    for part in ref[2:].split("/"):
        node = _dict(node).get(part)
    return _dict(node)


def _campo_gzip(doc, operacao):
    body = _resolve(doc, operacao.get("requestBody"))
    content = _dict(body.get("content"))
    schemas = [_dict(content.get("application/json")).get("schema")]
    parametros = operacao.get("parameters")
    if isinstance(parametros, list):
        for param in parametros[:30]:
            obj = _resolve(doc, param)
            if obj.get("in") == "body":
                schemas.append(obj.get("schema"))

    def encontrado(value, depth=0):
        if depth >= 3:
            return False
        obj = _resolve(doc, value)
        if "dpsXmlGZipB64" in _dict(obj.get("properties")):
            return True
        partes = obj.get("allOf")
        return isinstance(partes, list) and any(encontrado(p, depth + 1) for p in partes[:5])

    return any(encontrado(s) for s in schemas)


def _resumo_openapi(conteudo):
    try:
        doc = json.loads(conteudo)
    except (ValueError, UnicodeError, RecursionError):
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("paths"), dict):
        return None
    if doc.get("swagger") == "2.0":
        formato = "SWAGGER_2"
    elif isinstance(doc.get("openapi"), str) and re.fullmatch(r"3\.[0-9]+\.[0-9]+", doc["openapi"]):
        formato = "OPENAPI_3"
    else:
        return None
    posts, heads = [], []
    for path, op in doc["paths"].items():
        if not isinstance(path, str) or len(path) > 240:
            continue
        op = _dict(op)
        if _ROUTE_POST.fullmatch(path) and isinstance(op.get("post"), dict):
            posts.append((path, op["post"]))
        if _ROUTE_HEAD.fullmatch(path) and isinstance(op.get("head"), dict):
            heads.append(path)
    post, operacao = posts[0] if len(posts) == 1 else (None, {})
    return {
        "formato": formato,
        "base_documentada": _base_documentada(doc),
        "rota_post_documentada": post,
        "rota_head_documentada": heads[0] if len(heads) == 1 else None,
        "campo_dps_gzip_documentado": _campo_gzip(doc, operacao),
    }


def consultar_contrato(db, tenant):
    # Mesmo escopo da consulta HEAD ja habilitada; nenhuma nova flag de envio.
    if not conexao.consulta_dps_disponivel(db, tenant):
        raise HTTPException(404, "Consulta de contrato de homologação indisponível.")
    empresa, _, _, contexto = conexao._preparar_contexto(db, tenant)
    codigo_docs, tipo, corpo = _get(contexto, DOC_PATH)
    codigo_spec = None
    dados = None
    if corpo is not None:
        if tipo == "text/html":
            path = _url_anunciada(corpo)
            if path is not None:
                codigo_spec, _, spec = _get(contexto, path, spec=True)
                if spec is not None:
                    dados = _resumo_openapi(spec)
        else:
            dados = _resumo_openapi(corpo)
    status = (
        "OPENAPI_IDENTIFICADO" if dados is not None
        else "SEM_RESPOSTA" if codigo_docs is None
        else "HTTP_NAO_OK" if codigo_docs != 200
        else "DOCUMENTACAO_SEM_OPENAPI"
    )
    return ContratoApiNfse(
        empresa_id=empresa.id, status=status, codigo_http_docs=codigo_docs,
        codigo_http_openapi=codigo_spec, **(dados or {}),
    )
