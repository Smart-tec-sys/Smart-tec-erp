"""Cliente interno para autorização de uma NF-e em homologação na SEFAZ-SP."""
from __future__ import annotations

from dataclasses import dataclass, field
from http.client import HTTPException, HTTPSConnection
import hmac
import logging
import re
import ssl

from lxml import etree

from app.services.fiscal_nfe_xml_homologacao import NS_DS, NS_NFE, VERSAO_XML

_HOST = "homologacao.nfe.fazenda.sp.gov.br"
_PATH = "/ws/nfeautorizacao4.asmx"
_PATH_CONSULTA = "/ws/nfeconsultaprotocolo4.asmx"
_SOAP = "http://www.w3.org/2003/05/soap-envelope"
_WSDL = f"{NS_NFE}/wsdl/NFeAutorizacao4"
_WSDL_CONSULTA = f"{NS_NFE}/wsdl/NFeConsultaProtocolo4"
_MAX_RESPOSTA = 512 * 1024
_MAX_NOTA = 500 * 1024
_NS = {"n": NS_NFE, "ds": NS_DS, "s": _SOAP}


class RetornoAutorizacaoInconclusivo(RuntimeError):
    """Consultar o protocolo pela chave antes de repetir a transmissão."""


@dataclass(frozen=True)
class RetornoAutorizacao:
    status_lote: str
    motivo_lote: str
    status_nfe: str | None
    motivo_nfe: str | None
    protocolo: str | None
    recibo: str | None
    xml_resposta: bytes = field(repr=False)

    @property
    def autorizada(self) -> bool:
        return self.status_lote == "104" and self.status_nfe == "100" and bool(self.protocolo)


@dataclass(frozen=True)
class RetornoConsulta:
    status: str
    motivo: str
    protocolo: str | None
    xml_resposta: bytes = field(repr=False)

    @property
    def autorizada(self) -> bool:
        return self.status == "100" and bool(self.protocolo)


def _ler_xml(xml: bytes):
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    raiz = etree.fromstring(xml, parser)
    if raiz.getroottree().docinfo.doctype:
        raise ValueError("DTD não permitido.")
    return raiz


def _montar_requisicao(xml_assinado: bytes, id_lote: str) -> tuple[bytes, str]:
    if not 0 < len(xml_assinado) <= _MAX_NOTA:
        raise ValueError("XML da NF-e ausente ou acima do limite.")
    if re.fullmatch(r"[1-9][0-9]{0,14}", id_lote) is None:
        raise ValueError("ID do lote inválido.")
    try:
        nota = _ler_xml(xml_assinado)
    except etree.XMLSyntaxError as exc:
        raise ValueError("XML assinado malformado.") from exc
    if nota.tag != f"{{{NS_NFE}}}NFe" or [no.tag for no in nota] != [
        f"{{{NS_NFE}}}infNFe", f"{{{NS_DS}}}Signature",
    ]:
        raise ValueError("O lote exige uma única NF-e assinada.")
    inf = nota[0]
    ident = inf.get("Id", "")
    if (
        inf.get("versao") != VERSAO_XML
        or re.fullmatch(r"NFe[0-9]{44}", ident) is None
        or inf.findtext("n:ide/n:tpAmb", namespaces=_NS) != "2"
        or inf.findtext("n:ide/n:cUF", namespaces=_NS) != "35"
        or inf.findtext("n:ide/n:mod", namespaces=_NS) != "55"
        or nota.findtext("ds:Signature/ds:SignatureValue", namespaces=_NS) in (None, "")
        or nota.find("ds:Signature/ds:SignedInfo/ds:Reference", _NS) is None
        or nota.find("ds:Signature/ds:SignedInfo/ds:Reference", _NS).get("URI") != "#" + ident
    ):
        raise ValueError("O XML precisa ser uma NF-e 4.00 assinada de homologação de SP.")

    # Remove apenas a declaracao XML e whitespace EXTERNO ao elemento NFe.
    # A quebra de linha apos ?> nao pode entrar no lote (rejeicao 588).
    # Os bytes internos da NFe assinada permanecem intocados.
    dados = xml_assinado.removeprefix(b"\xef\xbb\xbf").strip(b" \t\r\n")
    if dados.startswith(b"<?xml"):
        _, _, dados = dados.partition(b"?>")
        dados = dados.strip(b" \t\r\n")
    if not dados.startswith(b"<"):
        raise ValueError("O XML assinado precisa estar em UTF-8.")
    try:
        dados.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("O XML assinado precisa estar em UTF-8.") from exc
    inicio = (
        f'<Envelope xmlns="{_SOAP}"><Body><nfeDadosMsg xmlns="{_WSDL}">'
        f'<enviNFe xmlns="{NS_NFE}" versao="{VERSAO_XML}">'
        f"<idLote>{id_lote}</idLote><indSinc>1</indSinc>"
    ).encode("ascii")
    return inicio + dados + b"</enviNFe></nfeDadosMsg></Body></Envelope>", ident[3:]


def interpretar_retorno(resposta: bytes, chave: str) -> RetornoAutorizacao:
    if not 0 < len(resposta) <= _MAX_RESPOSTA:
        raise RetornoAutorizacaoInconclusivo("Resposta ausente ou acima do limite.")
    try:
        raiz = _ler_xml(resposta)
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise RetornoAutorizacaoInconclusivo("Resposta XML inválida.") from exc

    corpos = raiz.findall("s:Body", _NS) if raiz.tag == f"{{{_SOAP}}}Envelope" else []
    if len(corpos) == 1 and corpos[0].find("s:Fault", _NS) is not None:
        raise RetornoAutorizacaoInconclusivo("Falha SOAP na autorizacao.")
    lotes = corpos[0].findall(".//n:retEnviNFe", _NS) if len(corpos) == 1 else []
    if len(lotes) != 1 or lotes[0].findtext("n:tpAmb", namespaces=_NS) != "2":
        raise RetornoAutorizacaoInconclusivo("Retorno do lote de homologação ausente.")
    lote = lotes[0]

    status_lote = lote.findtext("n:cStat", namespaces=_NS)
    motivo_lote = lote.findtext("n:xMotivo", namespaces=_NS)
    if not re.fullmatch(r"[0-9]{3,4}", status_lote or "") or not motivo_lote or len(motivo_lote) > 255:
        raise RetornoAutorizacaoInconclusivo("Status do lote ausente.")
    recibo = lote.findtext("n:infRec/n:nRec", namespaces=_NS)
    if status_lote != "104":
        return RetornoAutorizacao(status_lote, motivo_lote, None, None, None, recibo, resposta)

    protocolos = lote.findall("n:protNFe/n:infProt", _NS)
    if len(protocolos) != 1:
        raise RetornoAutorizacaoInconclusivo("O retorno não contém exatamente um protocolo.")
    inf = protocolos[0]
    status_nfe = inf.findtext("n:cStat", namespaces=_NS)
    ambiente = inf.findtext("n:tpAmb", namespaces=_NS)
    chave_retorno = inf.findtext("n:chNFe", namespaces=_NS)
    if ambiente != "2" or chave_retorno != chave:
        # Diagnostico estritamente numerico/categorizado. Nunca registrar
        # a chave, o XML, xMotivo remoto ou qualquer identificador fiscal.
        codigo = status_nfe if re.fullmatch(r"[0-9]{3,4}", status_nfe or "") else "invalido"
        ambiente_info = ambiente if ambiente in ("1", "2") else "ausente/invalido"
        if not chave_retorno:
            chave_info = "ausente"
        elif chave_retorno == chave:
            chave_info = "igual"
        elif chave_retorno == "0" * 44:
            chave_info = "zeros"
        elif re.fullmatch(r"[0-9]{44}", chave_retorno):
            chave_info = "divergente"
        else:
            chave_info = "invalida"
        raise RetornoAutorizacaoInconclusivo(
            "Protocolo não corresponde à NF-e do lote. "
            f"cStat={codigo} ambiente={ambiente_info} chave={chave_info}"
        )
    motivo_nfe = inf.findtext("n:xMotivo", namespaces=_NS)
    protocolo = inf.findtext("n:nProt", namespaces=_NS)
    if (not re.fullmatch(r"[0-9]{3,4}", status_nfe or "") or not motivo_nfe or len(motivo_nfe) > 255
            or (status_nfe == "100" and not re.fullmatch(r"[0-9]{15}", protocolo or ""))):
        raise RetornoAutorizacaoInconclusivo("Resultado da nota incompleto.")
    return RetornoAutorizacao(status_lote, motivo_lote, status_nfe, motivo_nfe, protocolo, recibo, resposta)


def autorizar_homologacao_sp(
    xml_assinado: bytes, id_lote: str, contexto_tls: ssl.SSLContext,
) -> RetornoAutorizacao:
    """Envia uma nota já assinada e validada por XSD com contexto mTLS do emitente."""
    if not contexto_tls.check_hostname or contexto_tls.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("O contexto TLS deve verificar o certificado e o nome do servidor.")
    corpo, chave = _montar_requisicao(xml_assinado, id_lote)
    conexao = HTTPSConnection(_HOST, timeout=45, context=contexto_tls)
    etapa, http = "requisicao", None
    logger = logging.getLogger(__name__)
    try:
        conexao.request("POST", _PATH, body=corpo, headers={
            "Content-Type": f'application/soap+xml; charset=utf-8; action="{_WSDL}/nfeAutorizacaoLote"',
        })
        etapa = "resposta_http"
        resposta = conexao.getresponse()
        http = resposta.status
        if http != 200:
            raise RetornoAutorizacaoInconclusivo(f"HTTP {http} ao autorizar NF-e.")
        etapa = "leitura"
        xml = resposta.read(_MAX_RESPOSTA + 1)
        etapa = "interpretacao"
        resultado = interpretar_retorno(xml, chave)
        logger.info("SEFAZ_AUTORIZACAO_RETORNO http=%s lote=%s nota=%s",
                    http, resultado.status_lote, resultado.status_nfe)
        return resultado
    except RetornoAutorizacaoInconclusivo as exc:
        # Mensagens desta excecao sao fixas neste cliente; nao registrar XML,
        # xMotivo remoto, chave, cabecalhos, certificados ou dados pessoais.
        logger.warning("SEFAZ_AUTORIZACAO_DIAGNOSTICO etapa=%s http=%s motivo=%s causa=%s",
                       etapa, http, str(exc), type(exc.__cause__).__name__)
        raise
    except (OSError, HTTPException) as exc:
        logger.warning("SEFAZ_AUTORIZACAO_DIAGNOSTICO etapa=%s http=%s causa=%s codigo_tls=%s",
                       etapa, http, type(exc).__name__, getattr(exc, "verify_code", None))
        raise RetornoAutorizacaoInconclusivo("Falha de comunicação com a SEFAZ-SP.") from exc
    finally:
        conexao.close()


def diagnosticar_wsdl_homologacao_sp(contexto_tls: ssl.SSLContext) -> dict:
    """GET de metadados WSDL somente; jamais envia XML, chave ou nota."""
    if not contexto_tls.check_hostname or contexto_tls.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("TLS deve verificar certificado e hostname.")
    resultados = {}
    for nome, caminho, namespace, operacao in (
        ("autorizacao", _PATH, _WSDL, "nfeAutorizacaoLote"),
        ("consulta", _PATH_CONSULTA, _WSDL_CONSULTA, "nfeConsultaNF"),
    ):
        conexao = HTTPSConnection(_HOST, timeout=8, context=contexto_tls)
        info = {"http": None, "wsdl": False, "soap12_acao": False, "erro": None, "codigo_tls": None}
        try:
            conexao.request("GET", caminho + "?WSDL")
            resposta = conexao.getresponse()
            info["http"] = resposta.status
            if resposta.status == 200:
                dados = resposta.read(_MAX_RESPOSTA + 1)
                if not 0 < len(dados) <= _MAX_RESPOSTA:
                    raise ValueError("WSDL fora do limite.")
                raiz = _ler_xml(dados)
                info["wsdl"] = raiz.tag == "{http://schemas.xmlsoap.org/wsdl/}definitions"
                info["soap12_acao"] = info["wsdl"] and any(
                    no.get("soapAction") == namespace + "/" + operacao
                    for no in raiz.iter("{http://schemas.xmlsoap.org/wsdl/soap12/}operation")
                )
        except (OSError, HTTPException, ValueError, etree.XMLSyntaxError) as exc:
            info["erro"] = type(exc).__name__
            info["codigo_tls"] = getattr(exc, "verify_code", None)
        finally:
            conexao.close()
        resultados[nome] = info
    return resultados


def interpretar_consulta(resposta: bytes, chave: str) -> RetornoConsulta:
    if re.fullmatch(r"35[0-9]{42}", chave) is None:
        raise ValueError("Chave de NF-e de SP inválida.")
    if not 0 < len(resposta) <= _MAX_RESPOSTA:
        raise RetornoAutorizacaoInconclusivo("Resposta de consulta ausente ou acima do limite.")
    try:
        raiz = _ler_xml(resposta)
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise RetornoAutorizacaoInconclusivo("Resposta de consulta inválida.") from exc
    corpos = raiz.findall("s:Body", _NS) if raiz.tag == f"{{{_SOAP}}}Envelope" else []
    retornos = corpos[0].findall(".//n:retConsSitNFe", _NS) if len(corpos) == 1 else []
    if len(retornos) != 1:
        raise RetornoAutorizacaoInconclusivo("Retorno de consulta ausente ou ambíguo.")
    consulta = retornos[0]
    if consulta.findtext("n:tpAmb", namespaces=_NS) != "2" or consulta.findtext("n:chNFe", namespaces=_NS) != chave:
        raise RetornoAutorizacaoInconclusivo("Consulta não corresponde à chave ou ao ambiente.")
    status = consulta.findtext("n:cStat", namespaces=_NS)
    motivo = consulta.findtext("n:xMotivo", namespaces=_NS)
    if not re.fullmatch(r"[0-9]{3,4}", status or "") or not motivo or len(motivo) > 255:
        raise RetornoAutorizacaoInconclusivo("Resultado da consulta incompleto.")
    protocolo = None
    if status == "100":
        protocolos = consulta.findall("n:protNFe/n:infProt", _NS)
        if len(protocolos) != 1:
            raise RetornoAutorizacaoInconclusivo("Protocolo de autorização ausente ou ambíguo.")
        info = protocolos[0]
        protocolo = info.findtext("n:nProt", namespaces=_NS)
        if (info.findtext("n:tpAmb", namespaces=_NS) != "2"
                or info.findtext("n:chNFe", namespaces=_NS) != chave
                or info.findtext("n:cStat", namespaces=_NS) != "100"
                or not re.fullmatch(r"[0-9]{15}", protocolo or "")):
            raise RetornoAutorizacaoInconclusivo("Protocolo não corresponde à NF-e consultada.")
    return RetornoConsulta(status, motivo, protocolo, resposta)


def consultar_homologacao_sp(chave: str, contexto_tls: ssl.SSLContext) -> RetornoConsulta:
    if re.fullmatch(r"35[0-9]{42}", chave) is None:
        raise ValueError("Chave de NF-e de SP inválida.")
    if not contexto_tls.check_hostname or contexto_tls.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("O contexto TLS deve verificar o certificado e o nome do servidor.")
    corpo = (
        f'<Envelope xmlns="{_SOAP}"><Body><nfeDadosMsg xmlns="{_WSDL_CONSULTA}">'
        f'<consSitNFe xmlns="{NS_NFE}" versao="4.00">'
        f"<tpAmb>2</tpAmb><xServ>CONSULTAR</xServ><chNFe>{chave}</chNFe>"
        "</consSitNFe></nfeDadosMsg></Body></Envelope>"
    ).encode("ascii")
    conexao = HTTPSConnection(_HOST, timeout=45, context=contexto_tls)
    try:
        conexao.request("POST", _PATH_CONSULTA, body=corpo, headers={
            "Content-Type": f'application/soap+xml; charset=utf-8; action="{_WSDL_CONSULTA}/nfeConsultaNF"',
        })
        resposta = conexao.getresponse()
        if resposta.status != 200:
            raise RetornoAutorizacaoInconclusivo(f"HTTP {resposta.status} ao consultar NF-e.")
        xml = resposta.read(_MAX_RESPOSTA + 1)
    except (OSError, HTTPException) as exc:
        raise RetornoAutorizacaoInconclusivo("Falha de comunicação com a SEFAZ-SP.") from exc
    finally:
        conexao.close()
    return interpretar_consulta(xml, chave)


def montar_nfe_proc(xml_assinado: bytes, resposta: bytes) -> bytes:
    _, chave = _montar_requisicao(xml_assinado, "1")
    resultado = interpretar_retorno(resposta, chave)
    if not resultado.autorizada:
        raise ValueError("Somente uma NF-e autorizada pode gerar nfeProc.")
    raiz = _ler_xml(resposta)
    lote = raiz.find("s:Body", _NS).find(".//n:retEnviNFe", _NS)
    protocolos = lote.findall("n:protNFe", _NS)
    return _montar_nfe_proc(xml_assinado, protocolos)


def montar_nfe_proc_consulta(xml_assinado: bytes, resposta: bytes) -> bytes:
    _, chave = _montar_requisicao(xml_assinado, "1")
    resultado = interpretar_consulta(resposta, chave)
    if not resultado.autorizada:
        raise ValueError("Somente uma NF-e autorizada pode gerar nfeProc.")
    raiz = _ler_xml(resposta)
    consulta = raiz.find("s:Body", _NS).find(".//n:retConsSitNFe", _NS)
    return _montar_nfe_proc(xml_assinado, consulta.findall("n:protNFe", _NS))


def _montar_nfe_proc(xml_assinado: bytes, protocolos) -> bytes:
    if len(protocolos) != 1 or protocolos[0].get("versao") != VERSAO_XML:
        raise RetornoAutorizacaoInconclusivo("Protocolo de autorização inválido.")
    nota_xml = _ler_xml(xml_assinado)
    digest = nota_xml.findtext("ds:Signature/ds:SignedInfo/ds:Reference/ds:DigestValue", namespaces=_NS)
    digest_protocolo = protocolos[0].findtext("n:infProt/n:digVal", namespaces=_NS)
    if not digest or not digest_protocolo or not hmac.compare_digest(digest, digest_protocolo):
        raise RetornoAutorizacaoInconclusivo("Digest do protocolo não corresponde à NF-e assinada.")
    nota = xml_assinado.removeprefix(b"\xef\xbb\xbf").lstrip()
    if nota.startswith(b"<?xml"):
        _, _, nota = nota.partition(b"?>")
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        + f'<nfeProc xmlns="{NS_NFE}" versao="{VERSAO_XML}">'.encode("ascii")
        + nota + etree.tostring(protocolos[0], encoding="utf-8")
        + b"</nfeProc>"
    )
