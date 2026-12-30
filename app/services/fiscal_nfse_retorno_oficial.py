"""Verificação do retorno nacional, com política separada por ambiente.

Manual Integrado NFS-e, 6.1.4: a SEFIN Nacional assina com certificado SERPRO.
Produção exige confirmação independente pelo GET autenticado da SEFIN V2,
CNPJ institucional do SERPRO, identidade DNS no domínio nacional não restrito,
perfil criptográfico permitido, cadeia fixada e revogação. Não presume o CN
exato de produção nem confia em certificados municipais ou de usuários.
Sem transporte fiscal, sem chave privada e sem alteração do XML original.
"""
import base64
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
import re

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import ObjectIdentifier
from lxml import etree
from OpenSSL import crypto

from app.services import fiscal_lcr
from app.services.fiscal_nfse_retorno_assinatura import (
    _ds, _filhos, _algoritmo, ENVELOPED, MAX_CERT,
)
from app.services.fiscal_nfse_retorno_xml import (
    MAX_NFSE, _ler, conferir_retorno_nfse_xml,
)
from app.services.fiscal_nfse_xml import NS

VALIDADA = "VALIDADA"
NAO_CONFIRMADA = "NAO_CONFIRMADA"
CADEIA_PENDENTE = "CADEIA_PENDENTE"
C14N = "http://www.w3.org/2001/10/xml-exc-c14n#WithComments"
RSA_SHA256 = "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"
SHA256 = "http://www.w3.org/2001/04/xmlenc#sha256"
CN_HOMOLOG = "APP10449.PRODUCAORESTRITA.NFSE.GOV.BR"
CNPJ_SERPRO = b"33683111000107"
POLITICA = ObjectIdentifier("2.16.76.1.2.1.89")
CNPJ_OID = ObjectIdentifier("2.16.76.1.3.3")
# Certificados de autoridades, obtidos por HTTPS nos links oficiais do SERPRO.
# A raiz já integra o ERP; os intermediários são imutáveis neste perfil.
FINGERPRINTS = (
    "caa53fc6091c6951887c976e378f6ef89aa6377c55d97b6475422b71ed7e9b17",
    "a662265119e95e01b257a5aefac4b8e1c09725d8e59081b7785522f33b1a150f",
    "35330581e9224b72cb340fa44b8f57da79ac0a3c95160cbd4519ecc11bab5c12",
)


def _b64(no):
    if len(no) or no.attrib:
        raise ValueError("Elemento XMLDSig inesperado.")
    return base64.b64decode("".join((no.text or "").split()), validate=True)


def _identidade(cert, agora, ambiente="HOMOLOGACAO"):
    cn = cert.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
    chave = cert.public_key()
    try:
        # O certificado real de aplicação não possui BasicConstraints.
        if cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            return False
    except x509.ExtensionNotFound:
        pass
    nomes = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    cnpjs = [n.value for n in nomes.get_values_for_type(x509.OtherName) if n.type_id == CNPJ_OID]
    politicas = cert.extensions.get_extension_for_class(x509.CertificatePolicies).value
    if len(cn) != 1:
        return False
    nome = cn[0].value
    if ambiente == "HOMOLOGACAO":
        nome_valido = nome == CN_HOMOLOG
    elif ambiente == "PRODUCAO":
        # Não adivinhar o nome exato do aplicativo. Exigir domínio nacional
        # e excluir qualquer identidade explicitamente não produtiva.
        nome = nome.upper()
        nome_valido = (re.fullmatch(r"(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+NFSE\.GOV\.BR", nome)
                       is not None and not any(token in nome for token in (
                           "PRODUCAORESTRITA", "HOMOLOG", "TESTE", "STAGING", "HML", "SANDBOX", "DESENV")))
    else:
        return False
    return (
        nome_valido
        and cnpjs == [b"\x04\x0e" + CNPJ_SERPRO]
        and any(p.policy_identifier == POLITICA for p in politicas)
        and isinstance(chave, rsa.RSAPublicKey) and chave.key_size >= 2048
        and cert.not_valid_before_utc <= agora <= cert.not_valid_after_utc
        and cert.extensions.get_extension_for_class(x509.KeyUsage).value.digital_signature
    )


def _cadeia(cert):
    raiz = x509.load_pem_x509_certificate((fiscal_lcr.PASTA / "icp-brasil-v5.pem").read_bytes())
    intermediarias = x509.load_pem_x509_certificates(
        (fiscal_lcr.PASTA / "nfse-serpro-acfssl-intermediarias.pem").read_bytes())
    autoridades = [raiz, *intermediarias]
    if tuple(c.fingerprint(hashes.SHA256()).hex() for c in autoridades) != FINGERPRINTS:
        raise ValueError("Cadeia SERPRO divergente.")
    final, superior = intermediarias
    raiz.verify_directly_issued_by(raiz)
    superior.verify_directly_issued_by(raiz)
    final.verify_directly_issued_by(superior)
    cert.verify_directly_issued_by(final)
    store = crypto.X509Store()
    store.add_cert(crypto.X509.from_cryptography(raiz))
    for ac in autoridades:
        # Cache e verificação de vigência/assinatura existentes do ERP.
        store.add_crl(fiscal_lcr.obter_lcr(ac, timeout=4, https_raiz=True))
    store.set_flags(crypto.X509StoreFlags.CRL_CHECK | crypto.X509StoreFlags.CRL_CHECK_ALL |
                    crypto.X509StoreFlags.X509_STRICT)
    verificada = crypto.X509StoreContext(store, crypto.X509.from_cryptography(cert),
                   [crypto.X509.from_cryptography(c) for c in intermediarias]).get_verified_chain()
    esperada = (cert, final, superior, raiz)
    if tuple(c.to_cryptography().fingerprint(hashes.SHA256()) for c in verificada) != tuple(
            c.fingerprint(hashes.SHA256()) for c in esperada):
        raise ValueError("Cadeia de assinatura inesperada.")


def _criptografia(xml, *, dps_original, chave_acesso, id_dps, ambiente="HOMOLOGACAO"):
    if not conferir_retorno_nfse_xml(
            xml, dps_original=dps_original, chave_acesso=chave_acesso, id_dps=id_dps, ambiente=ambiente):
        raise ValueError("Retorno não correlacionado.")
    raiz = _ler(xml, MAX_NFSE)
    inf = raiz.find(f"{{{NS}}}infNFSe")
    sig = raiz.find(_ds("Signature"))
    # A validação estrutural exclui IDs duplicados, elementos extras e DTD.
    # Não permite atributos XML de contexto nem transformações adicionais.
    if any(k.startswith("{http://www.w3.org/XML/1998/namespace}")
           for no in raiz.iter() for k in no.attrib):
        raise ValueError("Contexto XML não permitido.")
    si, assinatura, ki = _filhos(sig, ("SignedInfo", "SignatureValue", "KeyInfo"))
    c14n, metodo, ref = _filhos(si, ("CanonicalizationMethod", "SignatureMethod", "Reference"))
    _algoritmo(c14n, C14N)
    _algoritmo(metodo, RSA_SHA256)
    if ref.attrib != {"URI": "#NFS" + chave_acesso} or inf.get("Id") != "NFS" + chave_acesso:
        raise ValueError("Referência de assinatura divergente.")
    transforms, digest_method, digest = _filhos(ref, ("Transforms", "DigestMethod", "DigestValue"))
    enveloped, c14n_ref = _filhos(transforms, ("Transform", "Transform"))
    _algoritmo(enveloped, ENVELOPED)
    _algoritmo(c14n_ref, C14N)
    _algoritmo(digest_method, SHA256)
    # A assinatura externa é irmã de infNFSe; enveloped não remove a
    # assinatura da DPS interna. C14N aplica-se aos nós originais (sem CEP normalizado).
    def canon(no):
        return etree.tostring(no, method="c14n", exclusive=True, with_comments=True)
    if not compare_digest(sha256(canon(inf)).digest(), _b64(digest)):
        raise ValueError("Digest do retorno divergente.")
    (x509data,) = _filhos(ki, ("X509Data",))
    (incorporado,) = _filhos(x509data, ("X509Certificate",))
    der = _b64(incorporado)
    if not 0 < len(der) <= MAX_CERT:
        raise ValueError("Certificado fora do limite.")
    cert = x509.load_der_x509_certificate(der)
    if cert.public_bytes(serialization.Encoding.DER) != der or not _identidade(cert, datetime.now(timezone.utc), ambiente):
        raise ValueError("Identidade de aplicação não confirmada.")
    cert.public_key().verify(_b64(assinatura), canon(si), padding.PKCS1v15(), hashes.SHA256())
    numero = inf.findtext(f"{{{NS}}}nNFSe")
    if inf.findtext(f"{{{NS}}}cStat") != "100" or not re.fullmatch(r"[1-9][0-9]{0,12}", numero or ""):
        raise ValueError("Situação ou número de NFS-e não confirmados.")
    return cert, numero


def verificar_retorno_oficial(xml, *, dps_original, chave_acesso, id_dps,
                              ambiente="HOMOLOGACAO", origem_confirmada=False):
    """Produção exige confirmação da origem oficial pelo orquestrador.

    O indicador é exclusivamente interno: confere o SHA-256 persistido após
    GET autenticado DPS + NFS-e, não pode vir do cliente. Não substitui XSD,
    assinatura, cadeia ou LCR; um perfil novo continua falhando fechado.
    """
    if ambiente not in ("HOMOLOGACAO", "PRODUCAO") or (
            ambiente == "PRODUCAO" and origem_confirmada is not True):
        return NAO_CONFIRMADA, None
    try:
        cert, numero = _criptografia(xml, dps_original=dps_original,
                                    chave_acesso=chave_acesso, id_dps=id_dps, ambiente=ambiente)
    except (ValueError, TypeError, RuntimeError, AttributeError, OverflowError,
            etree.LxmlError, InvalidSignature, UnsupportedAlgorithm, x509.ExtensionNotFound):
        return NAO_CONFIRMADA, None
    try:
        _cadeia(cert)
    except (OSError, ValueError, TypeError, RuntimeError, InvalidSignature,
            UnsupportedAlgorithm, x509.ExtensionNotFound, crypto.Error, crypto.X509StoreContextError):
        # Inclui indisponibilidade, revogação, cadeia incorreta ou LCR vencida.
        # Nenhum desses casos recebe confirmação positiva. Não perde o XML.
        return CADEIA_PENDENTE, None
    return VALIDADA, numero
