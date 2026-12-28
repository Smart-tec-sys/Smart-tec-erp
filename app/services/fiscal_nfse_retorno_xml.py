"""Gate estrutural da NFS-e nacional 1.02, com correlação explícita do ambiente.

Recebe XML já descompactado e a DPS ORIGINAL da reserva imutável. Não depende
de envelope HTTP ainda não confirmado, não verifica assinatura criptográfica
da Sefin, não declara autorização e não persiste nem transmite documentos.
Um resultado False exige conciliação; não autoriza reenvio.
"""
from copy import deepcopy
from functools import lru_cache
import re

from lxml import etree

from app.services.fiscal_nfse_xml import NS, DS, carregar_schema, conteudo
from app.services.fiscal_nfse_ambiente import tp_amb

MAX_NFSE = 256 * 1024
MAX_DPS = 64 * 1024
CHAVE = re.compile(r"[0-9]{9}[0-9A-Z]{14}[0-9]{22}[0-9A-Z]{4}[0-9]")
ID_DPS = re.compile(r"DPS[0-9]{42}")
XSD_INTEGRAL = "XSD_INTEGRAL"
XSD_CEP_EMITENTE = "XSD_CEP_EMITENTE_SEM_ZERO"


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


def _perfil_xsd_nfse(raiz, *, permitir_cep):
    if _schema_nfse().validate(raiz):
        return XSD_INTEGRAL
    if not permitir_cep:
        return None
    # Retorno oficial de homologacao observado com CEP numerico de sete
    # digitos (o zero inicial foi perdido pelo gerador). O XML assinado
    # original nunca e alterado; apenas a copia transitoria passa no XSD.
    # Nao normalizar qualquer outro campo, nem aceitar outro erro de schema.
    copia = deepcopy(raiz)
    inf = _unico(copia, "infNFSe")
    endereco = _unico(_unico(inf, "emit"), "enderNac")
    cep = _unico(endereco, "CEP")
    if len(cep) or cep.attrib or not re.fullmatch(r"[1-9][0-9]{6}", cep.text or ""):
        return None
    cep.text = "0" + cep.text
    return XSD_CEP_EMITENTE if _schema_nfse().validate(copia) else None


def _conferir(xml, *, dps_original, chave_acesso, id_dps, permitir_cep, ambiente="HOMOLOGACAO"):
    """Perfil estrutural ou None. Nao comprova autenticidade/autoriza nota."""
    if (not isinstance(chave_acesso, str) or not CHAVE.fullmatch(chave_acesso)
            or not isinstance(id_dps, str) or not ID_DPS.fullmatch(id_dps)):
        return None
    try:
        esperado = tp_amb(ambiente)
        original = _ler(dps_original, MAX_DPS)
        raiz = _ler(xml, MAX_NFSE)
        if (original.tag != _tag("DPS") or original.get("versao") != "1.02"
                or len(original) != 1 or not _schema_dps().validate(original)
                or raiz.tag != _tag("NFSe") or raiz.get("versao") != "1.02"):
            return None
        perfil = _perfil_xsd_nfse(raiz, permitir_cep=permitir_cep and ambiente == "HOMOLOGACAO")
        if perfil is None:
            return None
        orig = _unico(original, "infDPS")
        inf = _unico(raiz, "infNFSe")
        dps = _unico(inf, "DPS")
        dados = _unico(dps, "infDPS")
        # Evita estruturas extras escondidas em extensoes XMLDSig.
        for nome in ("NFSe", "infNFSe", "DPS", "infDPS"):
            if sum(1 for _ in raiz.iter(_tag(nome))) != 1:
                return None
        if (orig.get("Id") != id_dps or inf.get("Id") != "NFS" + chave_acesso
                or dps.get("versao") != "1.02" or dados.get("Id") != id_dps
                or _unico(orig, "tpAmb").text != esperado or _unico(dados, "tpAmb").text != esperado
                or _unico(orig, "tpEmit").text != "1"
                or _unico(inf, "ambGer").text != "2" or _unico(inf, "tpEmis").text != "1"):
            return None
        cnpj = _unico(_unico(orig, "prest"), "CNPJ").text
        emit = _unico(inf, "emit")
        if (not re.fullmatch(r"[0-9]{14}", cnpj or "")
                or _unico(emit, "CNPJ").text != cnpj):
            return None
        if perfil == XSD_CEP_EMITENTE:
            # A excecao so vale para o endereco gerado do proprio prestador,
            # na mesma cidade da emissao. Nunca para o tomador ou a DPS.
            if _unico(_unico(emit, "enderNac"), "cMun").text != _unico(orig, "cLocEmi").text:
                return None
        assinatura = f"{{{DS}}}Signature"
        assinaturas_dps = dps.findall(assinatura)
        if (len(raiz.findall(assinatura)) != 1 or len(assinaturas_dps) > 1
                or len(list(raiz.iter(assinatura))) != 1 + len(assinaturas_dps)):
            return None
        return perfil if conteudo(dados) == conteudo(orig) else None
    except (ValueError, TypeError, RuntimeError, etree.LxmlError, RecursionError):
        return None


def validar_retorno_nfse_xml(xml, *, dps_original, chave_acesso, id_dps, ambiente="HOMOLOGACAO"):
    """Gate XSD estrito, mantido para todos os chamadores anteriores."""
    return _conferir(xml, dps_original=dps_original, chave_acesso=chave_acesso,
                     id_dps=id_dps, permitir_cep=False, ambiente=ambiente) == XSD_INTEGRAL


def conferir_retorno_nfse_homologacao(xml, *, dps_original, chave_acesso, id_dps):
    """Apenas homologacao: distingue XSD integral da excecao de CEP.

    A excecao ocorre em copia e nunca significa XSD valido no XML original.
    Nao valida assinatura ou cadeia oficial; nao altera o documento.
    """
    return _conferir(xml, dps_original=dps_original, chave_acesso=chave_acesso,
                     id_dps=id_dps, permitir_cep=True)


def conferir_retorno_nfse_xml(xml, *, dps_original, chave_acesso, id_dps, ambiente):
    """Perfil por ambiente; a exceção de CEP permanece exclusiva da homologação."""
    return _conferir(xml, dps_original=dps_original, chave_acesso=chave_acesso,
                     id_dps=id_dps, permitir_cep=ambiente == "HOMOLOGACAO", ambiente=ambiente)
