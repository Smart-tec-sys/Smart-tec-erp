"""Ensaio local XMLDSig da DPS, com PFX autossinado e transporte simulado.

Não usa o cofre da empresa, CPF/CNPJ do certificado real, rede, sistema de
arquivos ou sequência fiscal. O manual de integração histórico documenta
RSA-SHA1/SHA1; a exceção legada fica restrita a este laboratório. O algoritmo
e o contrato efetivos da API 1.02 deverão ser reconfirmados em homologação.
"""
import base64
from datetime import datetime, timedelta, timezone
import gzip
import json
import os
import re

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from lxml import etree
from signxml import XMLSigner, SignatureConfiguration, SignatureMethod, DigestAlgorithm, methods
from signxml.exceptions import InvalidInput, InvalidSignature

from app.services.fiscal_nfse_xmlsig_dps import validar_namespaces_dps, VerificadorDpsSemPrefixos

NS = "http://www.sped.fazenda.gov.br/nfse"
DS = "http://www.w3.org/2000/09/xmldsig#"
CN_LAB = "SMARTTEC-NFSE-LAB-NAO-REAL"


def _ler(xml):
    if not isinstance(xml, bytes) or not 0 < len(xml) <= 65536:
        raise ValueError("XML de ensaio fora do limite.")
    root = etree.fromstring(xml, parser=etree.XMLParser(
        no_network=True, resolve_entities=False, load_dtd=False, huge_tree=False,
    ))
    if root.getroottree().docinfo.doctype or root.tag != f"{{{NS}}}DPS":
        raise ValueError("XML de ensaio inválido.")
    inf = root.find(f"{{{NS}}}infDPS")
    if (inf is None or inf.findtext(f"{{{NS}}}tpAmb") != "2"
            or inf.findtext(f"{{{NS}}}verAplic") != "SmartTec-DEV"
            or inf.findtext(f"{{{NS}}}serie") != "80000"
            or inf.findtext(f"{{{NS}}}nDPS") != "1"
            or not re.fullmatch(r"DPS[0-9]{42}", inf.get("Id") or "")
            or len(root.xpath("//*[@Id or @id or @ID]")) != 1):
        raise ValueError("Somente identificadores descartáveis de desenvolvimento são aceitos.")
    return root, inf


class _AssinadorLaboratorio(XMLSigner):
    def check_deprecated_methods(self):
        # Exceção legada apenas neste ensaio, nenhum certificado ICP-Brasil.
        if self.sign_alg != SignatureMethod.RSA_SHA1 or self.digest_alg != DigestAlgorithm.SHA1:
            raise ValueError("Algoritmo de ensaio não reconhecido.")


def _pfx_temporario():
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, CN_LAB)])
    agora = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome)
            .public_key(chave.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(agora - timedelta(minutes=5))
            .not_valid_after(agora + timedelta(hours=1))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(chave, hashes.SHA256()))
    senha = base64.urlsafe_b64encode(os.urandom(32))
    pfx = pkcs12.serialize_key_and_certificates(
        b"nfse-lab", chave, cert, None, serialization.BestAvailableEncryption(senha),
    )
    return pfx, senha


def _algoritmos(algoritmo):
    if algoritmo == "RSA_SHA1":
        return _AssinadorLaboratorio, SignatureMethod.RSA_SHA1, DigestAlgorithm.SHA1
    if algoritmo == "RSA_SHA256":
        return XMLSigner, SignatureMethod.RSA_SHA256, DigestAlgorithm.SHA256
    raise ValueError("Algoritmo de laboratório não reconhecido.")


def assinar_xml_laboratorio(xml, *, algoritmo="RSA_SHA1"):
    root, inf = _ler(xml)
    if len(root) != 1 or root.findall(f".//{{{DS}}}Signature"):
        raise ValueError("Esperada DPS de ensaio sem assinatura anterior.")
    validar_namespaces_dps(root)
    pfx, senha = _pfx_temporario()
    chave, certificado, cadeia = pkcs12.load_key_and_certificates(pfx, senha)
    if not isinstance(chave, rsa.RSAPrivateKey) or certificado is None or cadeia:
        raise ValueError("Certificado de ensaio inválido.")
    pem = certificado.public_bytes(serialization.Encoding.PEM)
    classe, assinatura, digest = _algoritmos(algoritmo)
    signer = classe(
        method=methods.enveloped, signature_algorithm=assinatura,
        digest_algorithm=digest,
        c14n_algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315",
    )
    # E1228: assinatura com namespace padrão, sem prefixo.
    signer.namespaces = {None: DS}
    assinado = signer.sign(root, key=chave, cert=pem, reference_uri="#" + inf.get("Id"), id_attribute="Id")
    result = etree.tostring(assinado, encoding="UTF-8", xml_declaration=True)
    verificar_xml_laboratorio(result, certificado, algoritmo=algoritmo)
    return result, certificado


def verificar_xml_laboratorio(xml, certificado, *, algoritmo="RSA_SHA1"):
    root, inf = _ler(xml)
    if [el.tag for el in root] != [f"{{{NS}}}infDPS", f"{{{DS}}}Signature"]:
        raise ValueError("Estrutura da assinatura de ensaio inválida.")
    validar_namespaces_dps(root)
    nome = certificado.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if len(nome) != 1 or nome[0].value != CN_LAB or certificado.issuer != certificado.subject:
        raise ValueError("Não é certificado fictício de laboratório.")
    certs = root.findall(f".//{{{DS}}}X509Certificate")
    if len(certs) != 1 or base64.b64decode("".join((certs[0].text or "").split()), validate=True) != certificado.public_bytes(serialization.Encoding.DER):
        raise ValueError("Certificado incorporado diverge do certificado de ensaio.")
    _, assinatura, digest = _algoritmos(algoritmo)
    config = SignatureConfiguration(
        signature_methods=frozenset({assinatura}),
        digest_algorithms=frozenset({digest}),
        expect_references=1, location="./",
    )
    try:
        verificado = VerificadorDpsSemPrefixos().verify(
            xml, x509_cert=certificado.public_bytes(serialization.Encoding.PEM),
            id_attribute="Id", expect_config=config,
        )
    except (InvalidInput, InvalidSignature) as exc:
        raise ValueError("Assinatura de ensaio inválida.") from exc
    if verificado.signed_xml.tag != inf.tag or verificado.signed_xml.get("Id") != inf.get("Id"):
        raise ValueError("Assinatura não corresponde à DPS de ensaio.")
    return True


def ensaiar_pacote_api(xml, schema, *, algoritmo="RSA_SHA1"):
    """Testa assinatura, schema e ida/volta JSON/GZip/Base64; NÃO envia."""
    try:
        assinado, cert = assinar_xml_laboratorio(xml, algoritmo=algoritmo)
        root, _ = _ler(assinado)
        if not schema.validate(root):
            raise ValueError("DPS assinada de ensaio não passou no XSD.")
        pacote = json.dumps({
            "dpsXmlGZipB64": base64.b64encode(gzip.compress(assinado, mtime=0)).decode("ascii"),
        })
        # Simulação do receptor, com bytes exatos e assinatura verificada novamente.
        recuperado = gzip.decompress(base64.b64decode(json.loads(pacote)["dpsXmlGZipB64"], validate=True))
        if recuperado != assinado or not verificar_xml_laboratorio(recuperado, cert, algoritmo=algoritmo):
            raise ValueError("Pacote de ensaio não preservou a assinatura.")
        return True
    except (ValueError, TypeError, etree.XMLSyntaxError, InvalidInput, InvalidSignature, OSError) as exc:
        raise RuntimeError("O ensaio local de assinatura e pacote da DPS não foi concluído.") from exc
