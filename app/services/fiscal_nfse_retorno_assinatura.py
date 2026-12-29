"""Verificação criptográfica experimental da assinatura externa da NFS-e.

Sem transporte, persistência, cofre, chave privada real ou autorização.
O perfil SHA-256 abaixo é um candidato de laboratório, NÃO um contrato
confirmado da Sefin. O certificado esperado deve vir de fonte confiável
independente do XML. True prova correspondência criptográfica com esse
certificado, NÃO cadeia ICP-Brasil, revogação ou identidade fiscal oficial.
"""
import base64
from datetime import datetime, timezone
from hmac import compare_digest

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from lxml import etree
from signxml import XMLVerifier, SignatureConfiguration, SignatureMethod, DigestAlgorithm
from signxml.exceptions import SignXMLException

from app.services.fiscal_nfse_retorno_xml import (
    MAX_NFSE, _ler, validar_retorno_nfse_xml,
)
from app.services.fiscal_nfse_xml import NS, DS, conteudo

PERFIL_CANDIDATO = "RSA_SHA256_C14N10"
C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
ENVELOPED = DS + "enveloped-signature"
MAX_CERT = 32 * 1024


def _ds(nome):
    return f"{{{DS}}}{nome}"


def _filhos(no, nomes):
    if [filho.tag for filho in no] != [_ds(nome) for nome in nomes]:
        raise ValueError("Estrutura XMLDSig fora do perfil de ensaio.")
    return list(no)


def _algoritmo(no, esperado):
    if len(no) or no.attrib != {"Algorithm": esperado}:
        raise ValueError("Algoritmo ou parâmetros XMLDSig não permitidos.")


def _certificado_esperado(der):
    if not isinstance(der, bytes) or not 0 < len(der) <= MAX_CERT:
        raise ValueError("Certificado esperado ausente ou fora do limite.")
    cert = x509.load_der_x509_certificate(der)
    chave = cert.public_key()
    agora = datetime.now(timezone.utc)
    if (cert.public_bytes(serialization.Encoding.DER) != der
            or not isinstance(chave, rsa.RSAPublicKey) or chave.key_size < 2048
            or not cert.not_valid_before_utc <= agora <= cert.not_valid_after_utc
            or cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
            or not cert.extensions.get_extension_for_class(x509.KeyUsage).value.digital_signature):
        raise ValueError("Certificado não atende ao perfil de assinatura em ensaio.")
    return cert


def verificar_assinatura_retorno_nfse(
    xml, *, dps_original, chave_acesso, id_dps, certificado_esperado_der, perfil,
):
    """Gate experimental de assinatura: XSD, DPS, referência e certificado.

    Não obtém confiança do KeyInfo do documento ou do certificado A1 do
    prestador. Cabe à etapa futura estabelecer, por fonte oficial, o perfil
    efetivo, a identidade do emissor fiscal e a cadeia/LCR aplicáveis antes
    de fornecer um certificado esperado real. Não habilita reenvio ou emissão.
    """
    if perfil != PERFIL_CANDIDATO:
        return False
    try:
        cert = _certificado_esperado(certificado_esperado_der)
        if not validar_retorno_nfse_xml(
            xml, dps_original=dps_original, chave_acesso=chave_acesso, id_dps=id_dps,
        ):
            return False
        raiz = _ler(xml, MAX_NFSE)
        inf = raiz.find(f"{{{NS}}}infNFSe")
        sig = raiz.find(_ds("Signature"))
        # Não herda xml:base, xml:id ou outros atributos de contexto em C14N.
        if any(k.startswith("{http://www.w3.org/XML/1998/namespace}")
               for no in raiz.iter() for k in no.attrib):
            return False
        signed_info, _, key_info = _filhos(sig, ("SignedInfo", "SignatureValue", "KeyInfo"))
        c14n, metodo, ref = _filhos(signed_info, ("CanonicalizationMethod", "SignatureMethod", "Reference"))
        _algoritmo(c14n, C14N)
        _algoritmo(metodo, SignatureMethod.RSA_SHA256.value)
        if ref.attrib != {"URI": "#" + inf.get("Id")}:
            return False
        transforms, digest_method, _ = _filhos(ref, ("Transforms", "DigestMethod", "DigestValue"))
        enveloped, c14n_ref = _filhos(transforms, ("Transform", "Transform"))
        _algoritmo(enveloped, ENVELOPED)
        _algoritmo(c14n_ref, C14N)
        _algoritmo(digest_method, DigestAlgorithm.SHA256.value)
        (x509data,) = _filhos(key_info, ("X509Data",))
        (incorporado,) = _filhos(x509data, ("X509Certificate",))
        der = base64.b64decode("".join((incorporado.text or "").split()), validate=True)
        if not compare_digest(der, certificado_esperado_der):
            return False

        config = SignatureConfiguration(
            require_x509=True, location="./", expect_references=1,
            signature_methods=frozenset({SignatureMethod.RSA_SHA256}),
            digest_algorithms=frozenset({DigestAlgorithm.SHA256}),
        )
        resultado = XMLVerifier().verify(
            xml, x509_cert=cert, id_attribute="Id", expect_config=config,
        )
        # O conteúdo integral retornado pelo verificador (e não um nó de
        # mesmo Id escolhido pelo XML) deve ser o infNFSe conferido acima.
        assinado = resultado.signed_xml
        return (assinado is not None and assinado.tag == f"{{{NS}}}infNFSe"
                and assinado.get("Id") == "NFS" + chave_acesso
                and conteudo(assinado) == conteudo(inf))
    except (ValueError, TypeError, RuntimeError, AttributeError, AssertionError,
            OverflowError, etree.LxmlError, SignXMLException, InvalidSignature,
            UnsupportedAlgorithm, x509.ExtensionNotFound):
        return False
