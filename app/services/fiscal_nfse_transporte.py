"""Transporte Sefin Nacional isolado por ambiente; produção exclusivamente V2.

Manual do Contribuinte v1.2: GET /dps/{id} e GET /nfse/{chaveAcesso}.
As duas bases são candidatas a verificar; não pressupõem contrato confirmado.
Sem redirecionamento, proxy, log de payload ou autorização fiscal.
"""
from dataclasses import dataclass
from datetime import datetime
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
            if metodo == "HEAD" or 300 <= codigo <= 399:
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


def consultar_existencia_dps(contexto, base, identificador):
    """HEAD oficial: somente existência, sem corpo e sem transmissão fiscal."""
    if (ambiente.atual() != "PRODUCAO" or base != "/v2"
            or not isinstance(identificador, str) or not ID.fullmatch(identificador)):
        raise ValueError("Consulta de existência incompatível com produção.")
    return _request(contexto, "HEAD", f"{base}/dps/{identificador}")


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


def _envelope_404_dps(resposta, identificador):
    obj = resposta.dados
    if not (ambiente.atual() == "PRODUCAO" and isinstance(identificador, str)
            and ID.fullmatch(identificador) is not None
            and resposta.codigo_http == 404 and isinstance(obj, dict)
            and type(obj.get("tipoAmbiente")) is int and obj["tipoAmbiente"] in (0, 1)
            and isinstance(obj.get("dataHoraProcessamento"), str)
            and 0 < len(obj["dataHoraProcessamento"]) <= 64
            and isinstance(obj.get("erro"), dict) and bool(codigos_fiscais(obj))
            and not obj.get("chaveAcesso") and not obj.get("nfseXmlGZipB64")
            and all(obj[k] in (identificador, "DPS" + identificador)
                    for k in ("idDps", "idDPS") if k in obj)):
        return False
    try:
        dt = datetime.fromisoformat(obj["dataHoraProcessamento"].replace("Z", "+00:00"))
        return dt.tzinfo is not None
    except ValueError:
        return False


def _erro_dps_inexistente(resposta, identificador):
    """E2404 específico, sem presumir ambiente em um envelope de erro incompleto."""
    if not _envelope_404_dps(resposta, identificador):
        return False
    obj = resposta.dados
    erro = obj["erro"]
    descricao = erro.get("descricao")
    return (erro.get("codigo") == "E2404"
            and codigos_fiscais(obj) == ["E2404"]
            and not obj.get("erros")
            and isinstance(descricao, str)
            and descricao.strip().rstrip(".") ==
                "Não foi gerada uma NFS-e com o identificador de DPS informado")


def dps_sem_nfse_producao(resposta, identificador, *, confirmacao_head=None):
    """404 fiscal V2; variante incompleta exige E2404 e HEAD oficial 404.

    A ausência é restrita ao identificador, não à série inteira. Nenhum 404
    genérico, HTML, ambiente 2, chave existente ou consulta divergente aprova.
    A variante de erro com ambiente 0 só indica ausência quando confirmada no
    host e caminho fixos de produção, com o mesmo A1 e dois métodos oficiais.
    """
    if not _envelope_404_dps(resposta, identificador):
        return False
    obj = resposta.dados
    if (obj["tipoAmbiente"] == 1 and isinstance(obj.get("versaoAplicativo"), str)
            and bool(obj["versaoAplicativo"].strip())):
        return confirmacao_head is None or confirmacao_head.codigo_http == 404
    return (_erro_dps_inexistente(resposta, identificador)
            and confirmacao_head is not None and confirmacao_head.codigo_http == 404)


def verificar_ausencia_dps_producao(contexto, base, identificador, resposta=None):
    """Consulta GET e, somente para E2404 incompleto, HEAD corroborativo."""
    if base != "/v2" or ambiente.atual() != "PRODUCAO":
        raise ValueError("Consulta de ausência incompatível com produção.")
    if resposta is None:
        resposta = consultar_dps(contexto, base, identificador)
    head = None
    if not dps_sem_nfse_producao(resposta, identificador) and _erro_dps_inexistente(resposta, identificador):
        head = consultar_existencia_dps(contexto, base, identificador)
    return dps_sem_nfse_producao(resposta, identificador, confirmacao_head=head), resposta, head


def resumo_consulta_ausencia(resposta, head=None):
    """Status e códigos padronizados, nunca XML, CNPJ, identificador ou descrição externa."""
    obj = resposta.dados
    dados = obj if isinstance(obj, dict) else {}
    codigo = resposta.codigo_http
    tipo = dados.get("tipoAmbiente")
    tipo = str(tipo) if type(tipo) is int and tipo in (0, 1, 2) else "não informado"
    erros = ", ".join(codigos_fiscais(dados)) or "nenhum"
    get_http = str(codigo) if type(codigo) is int and 100 <= codigo <= 599 else "sem resposta"
    head_http = "não executado"
    if head is not None:
        valor = head.codigo_http
        head_http = str(valor) if type(valor) is int and 100 <= valor <= 599 else "sem resposta"
    return (f"GET: {get_http}; JSON: {'sim' if isinstance(obj, dict) else 'não'}; "
            f"ambiente: {tipo}; códigos: {erros}; HEAD: {head_http}.")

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
