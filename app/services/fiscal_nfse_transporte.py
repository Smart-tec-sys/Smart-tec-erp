"""Transporte Sefin Nacional isolado por ambiente; produção exclusivamente V2.

Manual do Contribuinte v1.2: GET /dps/{id} e GET /nfse/{chaveAcesso}.
As duas bases são candidatas a verificar; não pressupõem contrato confirmado.
Sem redirecionamento, proxy, log de payload ou autorização fiscal.
"""
from dataclasses import dataclass
import base64
import gzip
import http.client
import json
import re
import ssl

from app.services import fiscal_nfse_ambiente as ambiente

HOST_SEFIN_TESTE = "sefin.producaorestrita.nfse.gov.br"
HOST_SEFIN_PRODUCAO = "sefin.nfse.gov.br"
BASES_PRODUCAO = ("/v2",)
TIMEOUT_TLS = 10
BASES_TESTE = ("/SefinNacional", "/API/SefinNacional")
MAX_BODY = 512 * 1024
ID = re.compile(r"[0-9]{42}")
CHAVE = re.compile(r"[0-9]{9}[0-9A-Z]{14}[0-9]{22}[0-9A-Z]{4}[0-9]")
ERRO = re.compile(r"E[0-9]{3,5}")


def bases():
    """Lista fechada do ambiente; produção nunca tenta bases da homologação."""
    return BASES_PRODUCAO if ambiente.atual() == "PRODUCAO" else BASES_TESTE


def host():
    return HOST_SEFIN_PRODUCAO if ambiente.atual() == "PRODUCAO" else HOST_SEFIN_TESTE


def _validar_caminho(metodo, caminho):
    if not isinstance(caminho, str):
        raise ValueError("Caminho fiscal inválido.")
    for base in bases():
        if metodo == "POST" and caminho == base + "/nfse":
            return
        for recurso, padrao in (("dps", ID), ("nfse", CHAVE)):
            prefixo = base + "/" + recurso + "/"
            if metodo in ("GET", "HEAD") and caminho.startswith(prefixo) and padrao.fullmatch(caminho[len(prefixo):]):
                return
    raise ValueError("Destino fiscal incompatível com o ambiente.")


@dataclass(frozen=True)
class RespostaLeitura:
    codigo_http: int | None
    dados: dict | None = None


def _json_unico(pares):
    resultado = {}
    for k, v in pares:
        if k in resultado:
            raise ValueError("Resposta JSON ambígua.")
        resultado[k] = v
    return resultado


def _get(contexto, base, recurso, valor):
    if (base not in bases() or recurso not in ("dps", "nfse")
            or not isinstance(valor, str)
            or not (ID if recurso == "dps" else CHAVE).fullmatch(valor)):
        raise ValueError("Caminho de consulta inválido.")
    return _request(contexto, "GET", f"{base}/{recurso}/{valor}")


def _request(contexto, metodo, caminho, corpo=None):
    _validar_caminho(metodo, caminho)
    if not contexto.check_hostname or contexto.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("Contexto TLS sem verificação obrigatória.")
    sessao = http.client.HTTPSConnection(
        host(), 443, context=contexto, timeout=TIMEOUT_TLS,
    )
    codigo = None
    try:
        sessao.connect()
        tls = sessao.sock
        if tls is None or tls.version() not in ("TLSv1.2", "TLSv1.3") or not tls.getpeercert():
            return RespostaLeitura(None)
        headers = {"Accept": "application/json", "Accept-Encoding": "identity", "Connection": "close"}
        if metodo == "POST":
            headers["Content-Type"] = "application/json"
            sessao.request(metodo, caminho, body=corpo, headers=headers)
        else:
            sessao.request(metodo, caminho, headers=headers)
        with sessao.getresponse() as resposta:
            status = resposta.status
            if type(status) is not int or not 100 <= status <= 599:
                return RespostaLeitura(None)
            codigo = status
            if 300 <= codigo <= 399:
                return RespostaLeitura(codigo)
            tipo = (resposta.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
            codificacao = (resposta.getheader("Content-Encoding") or "identity").strip().lower()
            if codificacao != "identity" or (tipo != "application/json" and not tipo.endswith("+json")):
                return RespostaLeitura(codigo)
            corpo = resposta.read(MAX_BODY + 1)
            if not 0 < len(corpo) <= MAX_BODY:
                return RespostaLeitura(codigo)
            obj = json.loads(corpo.decode("utf-8"), object_pairs_hook=_json_unico)
            return RespostaLeitura(codigo, obj if isinstance(obj, dict) else None)
    except (OSError, http.client.HTTPException, ValueError, UnicodeError, RecursionError):
        return RespostaLeitura(codigo)
    finally:
        sessao.close()


def consultar_dps(contexto, base, identificador):
    """Recebe o identificador de 42 dígitos, sem o literal DPS do XML."""
    return _get(contexto, base, "dps", identificador)


def consultar_nfse(contexto, base, chave):
    """Preparação da futura conciliação por chave (sem qualquer emissão)."""
    return _get(contexto, base, "nfse", chave)


def resumo_sondagem(base, identificador, resposta):
    """Somente metadados seguros; nunca devolve IDs, chaves ou XML ao navegador."""
    if base not in bases() or not ID.fullmatch(identificador):
        raise ValueError("Sondagem incompatível.")
    codigo, obj = resposta.codigo_http, resposta.dados
    estado = "SEM_RESPOSTA" if codigo is None else "HTTP_SEM_JSON"
    erros = []
    if obj is not None:
        estado = "JSON_RECEBIDO"
        ids = [obj[k] for k in ("idDps", "idDPS") if k in obj]
        identidade_compativel = all(v in (identificador, "DPS" + identificador) for v in ids)
        if type(obj.get("tipoAmbiente")) is int and obj["tipoAmbiente"] == int(ambiente.tp_amb()) and identidade_compativel:
            # Aceitar somente códigos de erro fiscais, não descrições arbitrárias.
            candidatos = obj.get("erros", obj.get("erro"))
            if isinstance(candidatos, dict):
                candidatos = [candidatos]
            if isinstance(candidatos, list):
                erros = sorted({v for e in candidatos[:100] if isinstance(e, dict)
                                for v in [e.get("codigo", e.get("Codigo"))]
                                if isinstance(v, str) and ERRO.fullmatch(v)})[:8]
            chave = obj.get("chaveAcesso")
            if codigo == 200 and isinstance(chave, str) and CHAVE.fullmatch(chave) and not erros:
                estado = "POSSIVEL_NFSE"
            elif erros:
                estado = "ERRO_FISCAL"
    return dict(base=base, codigo_http=codigo, estado=estado, codigos_erro=erros)


def _post(contexto, base, corpo):
    if base not in bases() or not isinstance(corpo, bytes) or not 0 < len(corpo) <= MAX_BODY:
        raise ValueError("Destino ou pacote incompatível com o ambiente.")
    return _request(contexto, "POST", base + "/nfse", corpo)


def sondar_emissao(contexto, base):
    """Sonda sem documento. HTTP 404/200 isolado não confirma a rota."""
    if ambiente.atual() != "HOMOLOGACAO":
        raise ValueError("Sondagem de emissão permitida somente na homologação.")
    return _post(contexto, base, b"{}")


def codigos_fiscais(obj):
    candidatos = obj.get("erros", obj.get("erro")) if isinstance(obj, dict) else None
    if isinstance(candidatos, dict):
        candidatos = [candidatos]
    if not isinstance(candidatos, list):
        return []
    return sorted({v for e in candidatos[:100] if isinstance(e, dict)
                   for v in [e.get("codigo", e.get("Codigo"))]
                   if isinstance(v, str) and ERRO.fullmatch(v)})[:8]


def dps_sem_nfse_producao(resposta, identificador):
    """404 fiscal do contrato V2: não há NFS-e para este identificador.

    Não confirma a série inteira livre, nem aceita um 404 de proxy, HTML,
    ambiente diferente, erro sem envelope oficial ou chave de acesso.
    """
    obj = resposta.dados
    return (ambiente.atual() == "PRODUCAO" and ID.fullmatch(identificador) is not None
            and resposta.codigo_http == 404 and isinstance(obj, dict)
            and type(obj.get("tipoAmbiente")) is int and obj["tipoAmbiente"] == 1
            and isinstance(obj.get("versaoAplicativo"), str) and bool(obj["versaoAplicativo"].strip())
            and isinstance(obj.get("dataHoraProcessamento"), str) and bool(obj["dataHoraProcessamento"].strip())
            and isinstance(obj.get("erro"), dict) and bool(codigos_fiscais(obj))
            and not obj.get("chaveAcesso") and not obj.get("nfseXmlGZipB64")
            and all(obj[k] in (identificador, "DPS" + identificador)
                    for k in ("idDps", "idDPS") if k in obj))


def rota_reconhecida(resposta):
    if resposta.codigo_http not in (400, 422) or not isinstance(resposta.dados, dict):
        return False
    obj = resposta.dados
    erros = obj.get("errors")
    return (isinstance(erros, dict) and any(k.lstrip("$.").casefold() == "dpsxmlgzipb64" for k in erros)
            or type(obj.get("tipoAmbiente")) is int and obj["tipoAmbiente"] == int(ambiente.tp_amb()) and bool(codigos_fiscais(obj)))


def enviar_dps(contexto, base, xml_assinado):
    """Um único POST; somente o orquestrador durável deve chamar."""
    from app.services.fiscal_nfse_assinatura import ler_xml
    ns = "{http://www.sped.fazenda.gov.br/nfse}"
    raiz = ler_xml(xml_assinado)
    if (raiz.tag != ns + "DPS"
            or raiz.findtext(ns + "infDPS/" + ns + "tpAmb") != ambiente.tp_amb()
            or (ambiente.atual() == "PRODUCAO" and raiz.get("versao") != "1.02")):
        raise ValueError("DPS incompatível com o ambiente e o leiaute fiscal.")
    corpo = json.dumps({"dpsXmlGZipB64": base64.b64encode(gzip.compress(xml_assinado, mtime=0)).decode("ascii")},
                       separators=(",", ":")).encode("ascii")
    return _post(contexto, base, corpo)
