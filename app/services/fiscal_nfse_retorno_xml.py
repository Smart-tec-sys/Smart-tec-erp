"""Gate estrutural da NFS-e nacional 1.02, exclusivamente homologação.

Recebe XML já descompactado e a DPS ORIGINAL da reserva imutável. Não depende
de envelope HTTP ainda não confirmado, não verifica assinatura criptográfica
da Sefin, não declara autorização e não persiste nem transmite documentos.
Um resultado False exige conciliação; não autoriza reenvio.
"""
from functools import lru_cache
import re

from lxml import etree

from app.services.fiscal_nfse_xml import NS, DS, carregar_schema, conteudo

MAX_NFSE = 256 * 1024
MAX_DPS = 64 * 1024
CHAVE = re.compile(r"[0-9]{9}[0-9A-Z]{14}[0-9]{22}[0-9A-Z]{4}[0-9]")
ID_DPS = re.compile(r"DPS[0-9]{42}")


@lru_cache(maxsize=1)
def _schema_nfse():
    return carregar_schema("NFSe_v1.02.xsd")


@lru_cache(maxsize=1)
def _schema_dps():
    return carregar_schema("DPS_v1.02.xsd")


def _tag(nome):
    return f"{{{NS}}}{nome}"


def _ler(xml, limite):
    if not isinstance(xml, bytes) or not 0 < len(xml) <= limite:
        raise ValueError("XML fora do limite.")
    raiz = etree.fromstring(xml, parser=etree.XMLParser(
        no_network=True, resolve_entities=False, load_dtd=False, huge_tree=False,
    ))
    if raiz.getroottree().docinfo.doctype:
        raise ValueError("DTD não permitido.")
    ids = set()
    for no in raiz.iter():
        if not isinstance(no.tag, str):
            raise ValueError("Elemento não permitido.")
        for nome, valor in no.attrib.items():
            if etree.QName(nome).localname.casefold() == "id":
                if not valor or valor in ids:
                    raise ValueError("Identificador duplicado ou vazio.")
                ids.add(valor)
    return raiz


def _unico(raiz, nome):
    elementos = raiz.findall(_tag(nome))
    if len(elementos) != 1:
        raise ValueError("Elemento ausente ou duplicado.")
    return elementos[0]


def validar_retorno_nfse_xml(xml, *, dps_original, chave_acesso, id_dps):
    """True = estrutura XSD e conteúdo da DPS correlacionados; NÃO autorização.

    O chamador deve obter a DPS original da reserva da empresa, previamente
    conferida por hash. O gate cobre o cenário atual: prestador CNPJ, emissão
    própria, ambiente 2. Não presume percentual, situação fiscal ou algoritmo.
    """
    if (not isinstance(chave_acesso, str) or not CHAVE.fullmatch(chave_acesso)
            or not isinstance(id_dps, str) or not ID_DPS.fullmatch(id_dps)):
        return False
    try:
        original = _ler(dps_original, MAX_DPS)
        raiz = _ler(xml, MAX_NFSE)
        if (original.tag != _tag("DPS") or original.get("versao") != "1.02"
                or len(original) != 1 or not _schema_dps().validate(original)
                or raiz.tag != _tag("NFSe") or raiz.get("versao") != "1.02"
                or not _schema_nfse().validate(raiz)):
            return False
        orig = _unico(original, "infDPS")
        inf = _unico(raiz, "infNFSe")
        dps = _unico(inf, "DPS")
        dados = _unico(dps, "infDPS")
        # Evita estruturas extras escondidas em extensões XMLDSig.
        for nome in ("NFSe", "infNFSe", "DPS", "infDPS"):
            if sum(1 for _ in raiz.iter(_tag(nome))) != 1:
                return False
        if (orig.get("Id") != id_dps or inf.get("Id") != "NFS" + chave_acesso
                or dps.get("versao") != "1.02" or dados.get("Id") != id_dps
                or _unico(orig, "tpAmb").text != "2" or _unico(dados, "tpAmb").text != "2"
                or _unico(orig, "tpEmit").text != "1"
                or _unico(inf, "ambGer").text != "2" or _unico(inf, "tpEmis").text != "1"):
            return False
        cnpj = _unico(_unico(orig, "prest"), "CNPJ").text
        if (not re.fullmatch(r"[0-9]{14}", cnpj or "")
                or _unico(_unico(inf, "emit"), "CNPJ").text != cnpj):
            return False
        # A assinatura externa é obrigatória no XSD, mas sua presença não
        # prova autenticidade. O perfil criptográfico da API não é presumido.
        assinatura = f"{{{DS}}}Signature"
        assinaturas_dps = dps.findall(assinatura)
        if (len(raiz.findall(assinatura)) != 1 or len(assinaturas_dps) > 1
                or len(list(raiz.iter(assinatura))) != 1 + len(assinaturas_dps)):
            return False
        return conteudo(dados) == conteudo(orig)
    except (ValueError, TypeError, RuntimeError, etree.LxmlError, RecursionError):
        return False
