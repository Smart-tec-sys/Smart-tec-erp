"""Inspeção somente de documentação oficial no host do ambiente, sem operação fiscal."""
from html import unescape
from html.parser import HTMLParser
import http.client
import json
import re
import ssl
from urllib.parse import urljoin, urlsplit

from fastapi import HTTPException

from app.schemas.fiscal_nfse import ContratoApiNfse
from app.services import fiscal_nfse_conexao as conexao
from app.services import fiscal_nfse_ambiente as ambiente, fiscal_nfse_transporte as transporte

DOC_PATH = "/API/SefinNacional/docs/index"
DOC_PATH_PRODUCAO = "/v2/docs/index"


def doc_path():
    return DOC_PATH_PRODUCAO if ambiente.atual() == "PRODUCAO" else DOC_PATH

MAX_DOC_BYTES = 256 * 1024
MAX_SPEC_BYTES = 2 * 1024 * 1024
# Somente JSON de contrato explicitamente anunciado pelo documento oficial.
_SPEC_PATH = re.compile(
    r"/(?:v2|(?:API/)?SefinNacional)/(?:[A-Za-z0-9_.-]+/)*(?:swagger|openapi)\.json", re.I
)
_ROUTE_POST = re.compile(r"/(?:[A-Za-z0-9_-]+/)*nfse/?", re.I)
_ROUTE_HEAD = re.compile(r"/(?:[A-Za-z0-9_-]+/)*dps/\{[A-Za-z][A-Za-z0-9_]*\}/?", re.I)


def _path_documentacao(value, pattern):
    if not isinstance(value, str) or not value or len(value) > 400:
        return None
    value = value.replace(r"\/", "/")
    # Caminhos relativos do Swagger podem conter ./ e ../. Normalizar e
    # aceitar somente se o destino final continuar nas rotas de documentacao.
    if any(c in value for c in ("\\", "%", "?", "#", " ", "\r", "\n", "\t")):
        return None
    try:
        raw = urlsplit(value)
        if raw.scheme and raw.scheme != "https":
            return None
        if raw.netloc and raw.netloc.lower() not in (
            transporte.host(), transporte.host() + ":443",
        ):
            return None
        if raw.path.startswith("//") or ((raw.scheme or raw.netloc or raw.path.startswith("/"))
                and any(s in (".", "..") for s in raw.path.split("/"))):
            return None
        url = urlsplit(urljoin("https://" + transporte.host() + doc_path(), value))
    except ValueError:
        return None
    if (url.scheme == "https" and url.netloc.lower() in (
        transporte.host(), transporte.host() + ":443"
    ) and not any(s in (".", "..") for s in url.path.split("/"))
       and pattern.fullmatch(url.path)
       and any(url.path.startswith(base + "/") for base in transporte.bases())):
        return url.path
    return None


_INIT_PATH = re.compile(
    r"/(?:v2|(?:API/)?SefinNacional)/docs/(?:[A-Za-z0-9_.-]+/)*(?:swagger-initializer|swagger-ui-init|index)\.js",
    re.I,
)


def _path_especificacao(value):
    return _path_documentacao(value, _SPEC_PATH)


def _path_inicializador(value):
    return _path_documentacao(value, _INIT_PATH)


class _ScriptsDocumentacao(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            path = _path_inicializador(dict(attrs).get("src"))
            if path:
                self.paths.add(path)


class _RedocDocumentacao(HTMLParser):
    """Extrai somente referência explícita de ReDoc; não executa JavaScript."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        if tag == "redoc":
            for name, value in attrs:
                if name == "spec-url":
                    path = _path_especificacao(value)
                    if path:
                        self.paths.add(path)


def _inicializador_anunciado(conteudo):
    parser = _ScriptsDocumentacao()
    try:
        parser.feed(conteudo.decode("utf-8"))
        parser.close()
    except (ValueError, UnicodeError, RecursionError):
        return None
    return next(iter(parser.paths)) if len(parser.paths) == 1 else None


def _urls_anunciadas(html):
    # Não executar JavaScript. Ler apenas referências explícitas de Swagger
    # ou ReDoc, restritas ao próprio host, base e arquivo JSON.
    try:
        text = unescape(html.decode("utf-8")).replace(r'\"', '"').replace(r"\'", "'")
    except UnicodeError:
        return set()
    encontrados = {
        caminho for m in re.finditer(
            r"""(?<![\w])["']?url["']?\s*:\s*["']([^"'\r\n]{1,400})["']""", text, re.I
        ) if (caminho := _path_especificacao(m.group(1)))
    }
    # ReDoc usa o atributo spec-url ou a configuração literal Redoc.init.
    # Ambos continuam restritos pelo mesmo validador de host/HTTPS/base/JSON.
    parser = _RedocDocumentacao()
    try:
        parser.feed(text)
        parser.close()
    except (ValueError, RecursionError):
        return set()
    encontrados.update(parser.paths)
    encontrados.update(
        caminho for m in re.finditer(
            r"""(?<![\w.])Redoc\.init\s*\(\s*["']([^"'\r\n]{1,400})["']""", text
        ) if (caminho := _path_especificacao(m.group(1)))
    )
    return encontrados


def _url_anunciada(conteudo):
    encontrados = _urls_anunciadas(conteudo)
    return next(iter(encontrados)) if len(encontrados) == 1 else None


def _get(contexto, path, *, spec=False, init=False):
    if spec and init:
        raise ValueError("Tipo de consulta incompatível.")
    valido = (_path_especificacao(path) == path if spec else
              _path_inicializador(path) == path if init else path == doc_path())
    if not isinstance(path, str) or not valido:
        raise ValueError("Caminho de documentação incompatível.")
    if not contexto.check_hostname or contexto.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("Contexto TLS sem verificação obrigatória.")
    limite = MAX_SPEC_BYTES if spec else MAX_DOC_BYTES
    sessao = http.client.HTTPSConnection(
        transporte.host(), 443, context=contexto, timeout=conexao.TIMEOUT_TLS,
    )
    codigo = None
    try:
        sessao.connect()
        tls = sessao.sock
        if tls is None or tls.version() not in ("TLSv1.2", "TLSv1.3") or not tls.getpeercert():
            return None, None, None
        sessao.request("GET", path, headers={
            "Accept": ("application/json" if spec else "application/javascript, text/javascript" if init
                       else "text/html, application/json"),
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
            tipos_js = ("application/javascript", "text/javascript", "application/x-javascript")
            permitido = (tipo in tipos_js if init else tipo == "application/json"
                         or tipo.endswith("+json") or (not spec and tipo == "text/html"))
            if codificacao != "identity" or not permitido:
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
        if doc.get("host") not in (None, transporte.host(), transporte.host() + ":443"):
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
                transporte.host(), transporte.host() + ":443"
            ):
                return None
        if u.query or u.fragment or not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]*", u.path):
            return None
        # O Swagger V2 oficial declara /v2/; o transporte usa /v2.
        # Aceitar exclusivamente uma barra final da base documentada.
        base = u.path[:-1] if u.path.endswith("/") else u.path
        if base not in transporte.bases():
            return None
        bases.add(base)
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
        # Não confundir a emissão normal com /decisao-judicial/nfse.
        rota_post = (path in ("/nfse", "/nfse/") if ambiente.atual() == "PRODUCAO"
                     else _ROUTE_POST.fullmatch(path))
        if rota_post and isinstance(op.get("post"), dict):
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
    """Compatibilidade da rota legada de homologação."""
    if ambiente.atual() != "HOMOLOGACAO":
        raise HTTPException(404, "Consulta de contrato de homologação indisponível.")
    return consultar_contrato_ambiente(db, tenant)


def consultar_contrato_ambiente(db, tenant):
    # Mesmo escopo da consulta HEAD ja habilitada; nenhuma nova flag de envio.
    if not conexao.consulta_dps_disponivel(db, tenant):
        raise HTTPException(404, "Consulta de contrato NFS-e indisponível neste ambiente.")
    empresa, _, _, contexto = conexao._preparar_contexto(db, tenant)
    codigo_docs, tipo, corpo = _get(contexto, doc_path())
    codigo_spec = codigo_init = None
    dados = None
    detalhe = ("SEM_RESPOSTA" if codigo_docs is None else
               "HTTP_NAO_OK" if codigo_docs != 200 else "CONTEUDO_INCOMPATIVEL")
    if corpo is not None:
        if tipo == "text/html":
            detalhe = "HTML_SEM_REFERENCIA"
            referencias = _urls_anunciadas(corpo)
            path = next(iter(referencias)) if len(referencias) == 1 else None
            if not referencias:
                # Alguns Swaggers anunciam a configuracao em um script
                # estatico. Ler no mesmo host, sem executar JavaScript.
                init = _inicializador_anunciado(corpo)
                if init is not None:
                    detalhe = "INICIALIZADOR_SEM_REFERENCIA"
                    codigo_init, _, script = _get(contexto, init, init=True)
                    if script is not None:
                        path = _url_anunciada(script)
            if path is not None:
                detalhe = "OPENAPI_NAO_IDENTIFICADO"
                codigo_spec, _, spec = _get(contexto, path, spec=True)
                if spec is not None:
                    dados = _resumo_openapi(spec)
        else:
            detalhe = "OPENAPI_NAO_IDENTIFICADO"
            dados = _resumo_openapi(corpo)
    if dados is not None:
        detalhe = "OPENAPI_IDENTIFICADO"
    status = (
        "OPENAPI_IDENTIFICADO" if dados is not None
        else "SEM_RESPOSTA" if codigo_docs is None
        else "HTTP_NAO_OK" if codigo_docs != 200
        else "DOCUMENTACAO_SEM_OPENAPI"
    )
    return ContratoApiNfse(
        empresa_id=empresa.id, ambiente=ambiente.atual(), status=status, codigo_http_docs=codigo_docs,
        codigo_http_openapi=codigo_spec, codigo_http_inicializador=codigo_init,
        detalhe_documentacao=detalhe, **(dados or {}),
    )
