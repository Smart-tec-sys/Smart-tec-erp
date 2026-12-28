"""Classificação conservadora de respostas Sefin, ensaio em memória.

Nenhum transporte, certificado de empresa, persistência ou autorização.
Um retorno estrutural compatível NÃO comprova assinatura da Sefin ou emissão.
Qualquer resultado incerto deve ser conciliado por ID, nunca reenviado às cegas.
"""
import base64
import gzip
import json
import re
import zlib
from datetime import datetime, timezone

from lxml import etree

from app.services.fiscal_nfse_assinatura_lab import (
    NS, assinar_xml_laboratorio, ensaiar_pacote_api,
)
from app.services.fiscal_nfse_dps import _schema

COMPATIVEL = "ESTRUTURA_COMPATIVEL"
REJEICAO = "REJEICAO_INFORMADA"
CONSULTA = "CONSULTA_NECESSARIA"
MAX_BODY = 512 * 1024
MAX_XML = 256 * 1024
CHAVE = re.compile(r"[0-9]{9}[0-9A-Z]{14}[0-9]{22}[0-9A-Z]{4}[0-9]")
ID_DPS = re.compile(r"DPS[0-9]{42}")


def _json_unico(pares):
    obj = {}
    for k, v in pares:
        if k in obj:
            raise ValueError("Chave JSON repetida.")
        obj[k] = v
    return obj


def _tag(nome):
    return f"{{{NS}}}{nome}"


def _unico(no, nome):
    elementos = no.findall(_tag(nome))
    if len(elementos) != 1:
        raise ValueError("Elemento ausente ou duplicado.")
    return elementos[0]


def _descompactar(campo):
    if not isinstance(campo, str) or not 0 < len(campo) <= MAX_BODY:
        raise ValueError("Pacote inválido.")
    comprimido = base64.b64decode(campo, validate=True)
    dec = zlib.decompressobj(31)
    xml = dec.decompress(comprimido, MAX_XML + 1)
    if not 0 < len(xml) <= MAX_XML or not dec.eof or dec.unused_data or dec.unconsumed_tail:
        raise ValueError("GZip inválido ou fora do limite.")
    return xml


def classificar_retorno(codigo_http, corpo, id_dps):
    """Resultado sem dados de terceiros; não autoriza nem libera reenvio."""
    if not isinstance(id_dps, str) or not ID_DPS.fullmatch(id_dps):
        return CONSULTA
    if (type(codigo_http) is not int or codigo_http not in (201, 400)
            or not isinstance(corpo, bytes) or not 0 < len(corpo) <= MAX_BODY):
        return CONSULTA
    try:
        res = json.loads(corpo.decode("utf-8"), object_pairs_hook=_json_unico)
        if not isinstance(res, dict) or type(res.get("tipoAmbiente")) is not int or res["tipoAmbiente"] != 2:
            return CONSULTA
        # Exige identidade explícita; não interpreta erro de duplicidade como
        # permissão para reenviar. REJEICAO também exige revisão/consulta.
        ids = [res[k] for k in ("idDps", "idDPS") if k in res]
        if not ids or any(v != id_dps for v in ids):
            return CONSULTA
        if codigo_http == 400:
            erros = res.get("erros")
            if (isinstance(erros, list) and 0 < len(erros) <= 100
                    and all(isinstance(e, dict) and isinstance(e.get("codigo"), str)
                            and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", e["codigo"]) for e in erros)):
                return REJEICAO
            return CONSULTA
        chave = res.get("chaveAcesso")
        if not isinstance(chave, str) or not CHAVE.fullmatch(chave) or res.get("erros"):
            return CONSULTA
        xml = _descompactar(res.get("nfseXmlGZipB64"))
        raiz = etree.fromstring(xml, parser=etree.XMLParser(
            no_network=True, resolve_entities=False, load_dtd=False, huge_tree=False,
        ))
        if (raiz.getroottree().docinfo.doctype or raiz.tag != _tag("NFSe")
                or raiz.get("versao") != "1.02"):
            return CONSULTA
        inf = _unico(raiz, "infNFSe")
        dps = _unico(inf, "DPS")
        dados = _unico(dps, "infDPS")
        if (inf.get("Id") != "NFS" + chave or dps.get("versao") != "1.02"
                or dados.get("Id") != id_dps or _unico(dados, "tpAmb").text != "2"
                or len(raiz.findall(".//" + _tag("infNFSe"))) != 1
                or len(raiz.findall(".//" + _tag("infDPS"))) != 1):
            return CONSULTA
        return COMPATIVEL
    except (ValueError, TypeError, UnicodeError, etree.XMLSyntaxError, zlib.error, RecursionError):
        return CONSULTA


def dps_sintetica():
    # Série descartável, IDs zerados deliberadamente não fiscais, valores
    # puramente sintéticos, nunca originados de cadastro ou venda.
    agora = datetime.now(timezone.utc)
    ident = "DPS" + "3550308" + "2" + "0" * 14 + "80000" + "0" * 14 + "1"
    xml = f"""<DPS xmlns="{NS}" versao="1.02"><infDPS Id="{ident}">
    <tpAmb>2</tpAmb><dhEmi>{agora.isoformat(timespec='seconds')}</dhEmi>
    <verAplic>SmartTec-DEV</verAplic><serie>80000</serie><nDPS>1</nDPS>
    <dCompet>{agora.date().isoformat()}</dCompet><tpEmit>1</tpEmit><finNFSe>0</finNFSe>
    <cLocEmi>3550308</cLocEmi><prest><CNPJ>00000000000000</CNPJ>
    <regTrib><opSimpNac>2</opSimpNac><regEspTrib>0</regEspTrib></regTrib></prest>
    <toma><CPF>00000000000</CPF><xNome>LABORATORIO FICTICIO</xNome></toma>
    <indDest>0</indDest><serv><locPrest><cLocPrestacao>3550308</cLocPrestacao></locPrest>
    <cServ><cTribNac>010101</cTribNac><xDescServ>ENSAIO SEM VALOR FISCAL</xDescServ></cServ>
    </serv><valores><vServPrest><vServ>1.00</vServ></vServPrest>
    <trib><tribMun><tribISSQN>1</tribISSQN><tpRetISSQN>1</tpRetISSQN></tribMun>
    <totTrib><indTotTrib>0</indTotTrib></totTrib></trib></valores></infDPS></DPS>""".encode()
    return xml, ident


def retorno_sintetico(xml, ident):
    # Envelope mínimo, NÃO um XML NFSe integral nem assinado pela Sefin.
    chave = "0" * 50
    raiz = etree.Element(_tag("NFSe"), nsmap={None: NS}, versao="1.02")
    inf = etree.SubElement(raiz, _tag("infNFSe"), Id="NFS" + chave)
    inf.append(etree.fromstring(xml))
    return {
        "tipoAmbiente": 2, "idDps": ident, "chaveAcesso": chave,
        "nfseXmlGZipB64": base64.b64encode(gzip.compress(etree.tostring(raiz))).decode("ascii"),
    }


def executar_ensaio():
    xml, ident = dps_sintetica()
    for algoritmo in ("RSA_SHA1", "RSA_SHA256"):
        if not ensaiar_pacote_api(xml, _schema(), algoritmo=algoritmo):
            raise RuntimeError("Assinatura de laboratório não concluída.")
    assinado, _ = assinar_xml_laboratorio(xml, algoritmo="RSA_SHA256")
    sucesso = retorno_sintetico(assinado, ident)
    rejeicao = {"tipoAmbiente": 2, "idDPS": ident, "erros": [{"codigo": "LAB_REJEICAO"}]}
    corpo = lambda obj: json.dumps(obj).encode("utf-8")
    casos = [
        (201, sucesso, COMPATIVEL),
        (400, rejeicao, REJEICAO),
        (201, {**sucesso, "idDps": "DPS" + "1" * 42}, CONSULTA),
        (201, {**sucesso, "nfseXmlGZipB64": "invalido"}, CONSULTA),
        (500, {}, CONSULTA),
        (None, {}, CONSULTA),
    ]
    if any(classificar_retorno(http, corpo(obj), ident) != esperado for http, obj, esperado in casos):
        raise RuntimeError("Classificação conservadora não concluída.")
    return True
