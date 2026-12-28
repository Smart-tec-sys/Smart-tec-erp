"""Assinatura interna da DPS 1.02 reservada localmente no ambiente registrado.

Perfil legado candidato, historicamente documentado; não habilita transporte.
O chamador deve validar o contexto da empresa, revisão e cofre previamente.
"""
import base64
from hashlib import sha256
import re

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from lxml import etree
from signxml import XMLSigner, SignatureConfiguration, SignatureMethod, DigestAlgorithm, methods

from app.services.fiscal_crypto import validar_a1
from app.services.fiscal_nfse_ambiente import tp_amb
from app.services.fiscal_nfse_dps import NS, _schema, validar_tributos_dps_homologacao
from app.services.fiscal_nfse_assinatura_lab import DS
from app.services.fiscal_nfse_xml import conteudo
from app.services.fiscal_nfse_xmlsig_dps import validar_namespaces_dps, VerificadorDpsSemPrefixos

C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"


def _tag(nome):
    return f"{{{NS}}}{nome}"


def ler_xml(xml):
    if not isinstance(xml, bytes) or not 0 < len(xml) <= 65536:
        raise ValueError("XML DPS fora do limite.")
    root = etree.fromstring(xml, parser=etree.XMLParser(
        no_network=True, resolve_entities=False, load_dtd=False, huge_tree=False,
    ))
    if root.getroottree().docinfo.doctype or any(not isinstance(n.tag, str) for n in root.iter()):
        raise ValueError("XML DPS contém elementos não permitidos.")
    return root


def _validar_local(row):
    xml = bytes(row.xml)
    if row.ambiente not in ("HOMOLOGACAO", "PRODUCAO") or row.status != "PREPARADA_LOCAL" or sha256(xml).hexdigest() != row.xml_sha256:
        raise ValueError("Integridade/contexto da DPS local inválido.")
    raiz = ler_xml(xml)
    inf = raiz.find(_tag("infDPS"))
    esperado = f"DPS{row.municipio}2{row.cnpj}{row.serie:05d}{row.numero:015d}"
    if (raiz.tag != _tag("DPS") or raiz.get("versao") != "1.02"
            or len(raiz) != 1 or inf is None or not _schema().validate(raiz)
            or not re.fullmatch(r"DPS[0-9]{42}", esperado)
            or inf.get("Id") != esperado or row.identificador != esperado
            or not 1 <= row.serie <= 49999 or not 1 <= row.numero <= 999999999999999
            or len(raiz.xpath("//*[@Id or @id or @ID]")) != 1
            or inf.findtext(_tag("tpAmb")) != tp_amb(row.ambiente)
            or inf.findtext(_tag("verAplic")) != "SmartTec-ERP"
            or inf.findtext(_tag("serie")) != str(row.serie)
            or inf.findtext(_tag("nDPS")) != str(row.numero)
            or inf.findtext(_tag("cLocEmi")) != row.municipio
            or inf.findtext(f"{_tag('prest')}/{_tag('CNPJ')}") != row.cnpj):
        raise ValueError("DPS não corresponde à reserva e ao ambiente registrado.")
    validar_tributos_dps_homologacao(inf)
    validar_namespaces_dps(raiz)
    return raiz, inf


class _AssinadorDpsCompatibilidade(XMLSigner):
    def check_deprecated_methods(self):
        # Exceção limitada ao perfil XMLDSig candidato desta DPS; não muda a
        # configuração global de SignXML nem qualquer assinatura de NF-e.
        if self.sign_alg != SignatureMethod.RSA_SHA1 or self.digest_alg != DigestAlgorithm.SHA1:
            raise ValueError("Perfil de assinatura DPS não reconhecido.")


def verificar_assinada(row, xml, certificado_sha256):
    _, original = _validar_local(row)
    raiz = ler_xml(xml)
    inf = raiz.find(_tag("infDPS"))
    if ([el.tag for el in raiz] != [_tag("infDPS"), f"{{{DS}}}Signature"]
            or raiz.get("versao") != "1.02" or not _schema().validate(raiz)
            or len(raiz.xpath("//*[@Id or @id or @ID]")) != 1
            or conteudo(inf) != conteudo(original)):
        raise ValueError("Conteúdo ou estrutura da DPS assinada inválido.")
    validar_namespaces_dps(raiz)
    sig = raiz[1]
    certs = sig.findall(f".//{{{DS}}}X509Certificate")
    ref = sig.findall(f".//{{{DS}}}Reference")
    transforms = sig.findall(f".//{{{DS}}}Transform")
    canonical = sig.findall(f".//{{{DS}}}CanonicalizationMethod")
    if (len(certs) != 1 or len(ref) != 1 or ref[0].get("URI") != "#" + row.identificador
            or [t.get("Algorithm") for t in transforms] != [DS + "enveloped-signature", C14N]
            or len(canonical) != 1 or canonical[0].get("Algorithm") != C14N):
        raise ValueError("Referência ou perfil XMLDSig inválido.")
    der = base64.b64decode("".join((certs[0].text or "").split()), validate=True)
    if sha256(der).hexdigest() != certificado_sha256:
        raise ValueError("Certificado da assinatura divergente.")
    cert = x509.load_der_x509_certificate(der)
    conf = SignatureConfiguration(
        signature_methods=frozenset({SignatureMethod.RSA_SHA1}),
        digest_algorithms=frozenset({DigestAlgorithm.SHA1}), expect_references=1, location="./",
    )
    verificado = VerificadorDpsSemPrefixos().verify(
        xml, x509_cert=cert.public_bytes(serialization.Encoding.PEM),
        id_attribute="Id", expect_config=conf,
    )
    if conteudo(verificado.signed_xml) != conteudo(original):
        raise ValueError("Dados verificados não correspondem à DPS reservada.")
    return True


def assinar_dps_local(row, pfx, senha):
    raiz, inf = _validar_local(row)
    chave, cert, _ = validar_a1(pfx, senha, row.cnpj)
    if (cert.version != x509.Version.v3
            or not cert.extensions.get_extension_for_class(x509.KeyUsage).value.content_commitment):
        raise ValueError("Certificado não atende ao perfil de assinatura DPS.")
    signer = _AssinadorDpsCompatibilidade(
        method=methods.enveloped, signature_algorithm=SignatureMethod.RSA_SHA1,
        digest_algorithm=DigestAlgorithm.SHA1, c14n_algorithm=C14N,
    )
    signer.namespaces = {None: DS}
    signed = signer.sign(raiz, key=chave, cert=cert.public_bytes(serialization.Encoding.PEM),
                         reference_uri="#" + inf.get("Id"), id_attribute="Id")
    xml = etree.tostring(signed, encoding="UTF-8", xml_declaration=True)
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    verificar_assinada(row, xml, fingerprint)
    return xml, fingerprint
