"""Ensaio criptografico da DPS local com A1 ja validado, SEM envio.

SHA-256 e apenas o perfil deste ensaio; nao confirma o contrato da API.
Nao aceita XML do cliente, nao grava assinatura, nao devolve XML ou PFX.
"""
import base64
import gzip
import json
import re

from cryptography.exceptions import InvalidSignature as CryptoInvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from lxml import etree
from signxml import XMLSigner, SignatureConfiguration, SignatureMethod, DigestAlgorithm, methods
from signxml.exceptions import InvalidInput, InvalidSignature

from app.services.fiscal_nfse_dps import NS, _schema, validar_tributos_dps_homologacao
from app.services.fiscal_nfse_ambiente import tp_amb

from app.services.fiscal_nfse_xmlsig_dps import validar_namespaces_dps, VerificadorDpsSemPrefixos

DS = "http://www.w3.org/2000/09/xmldsig#"


def _ler(xml):
    if not isinstance(xml, bytes) or not 0 < len(xml) <= 65536:
        raise ValueError("XML fora do limite.")
    root = etree.fromstring(xml, parser=etree.XMLParser(
        no_network=True, resolve_entities=False, load_dtd=False, huge_tree=False,
    ))
    if root.getroottree().docinfo.doctype or root.tag != f"{{{NS}}}DPS" or root.get("versao") != "1.02":
        raise ValueError("XML de homologacao invalido.")
    return root


def validar_dps_local(xml, *, identificador, cnpj, municipio, serie, numero, ambiente="HOMOLOGACAO"):
    try:
        esperado = f"DPS{municipio}2{cnpj}{serie:05d}{numero:015d}"
        if (not re.fullmatch(r"DPS[0-9]{42}", esperado) or identificador != esperado
                or not 1 <= serie <= 49999 or not 1 <= numero <= 999999999999999):
            raise ValueError("Identificador incompatível.")
        root = _ler(xml)
        if ([el.tag for el in root] != [f"{{{NS}}}infDPS"]
                or len(root.xpath("//*[@Id or @id or @ID]")) != 1
                or root.findall(f".//{{{DS}}}Signature")):
            raise ValueError("DPS sem assinatura anterior esperada.")
        inf = root[0]
        def campo(nome):
            return inf.findtext(f"{{{NS}}}{nome}")
        if (inf.get("Id") != esperado or campo("tpAmb") != tp_amb(ambiente)
                or campo("verAplic") != "SmartTec-ERP" or campo("cLocEmi") != municipio
                or campo("serie") != str(serie) or campo("nDPS") != str(numero)
                or inf.findtext(f"{{{NS}}}prest/{{{NS}}}CNPJ") != cnpj
                or not _schema().validate(root)):
            raise ValueError("Conteúdo incompatível com a DPS local.")
        validar_tributos_dps_homologacao(inf)
        validar_namespaces_dps(root)
        return root
    except (ValueError, TypeError, AttributeError, RuntimeError, OSError, etree.XMLSyntaxError):
        raise ValueError("DPS local incompatível com o ensaio A1. Nenhum documento enviado.") from None


def ensaiar_xml_a1(xml, *, identificador, cnpj, municipio, serie, numero, chave, certificado, ambiente="HOMOLOGACAO"):
    root = validar_dps_local(xml, identificador=identificador, cnpj=cnpj,
                             municipio=municipio, serie=serie, numero=numero, ambiente=ambiente)
    inf = root[0]
    esperado = identificador
    try:
        if not isinstance(chave, rsa.RSAPrivateKey) or chave.key_size < 2048:
            raise ValueError("Chave inadequada.")
        pem = certificado.public_bytes(serialization.Encoding.PEM)
        signer = XMLSigner(method=methods.enveloped, signature_algorithm=SignatureMethod.RSA_SHA256,
                           digest_algorithm=DigestAlgorithm.SHA256,
                           c14n_algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315")
        # E1228: namespace padrão sem prefixo; algoritmo segue sendo de ensaio.
        signer.namespaces = {None: DS}
        assinado = signer.sign(root, key=chave, cert=pem, reference_uri="#" + esperado, id_attribute="Id")
        final = etree.tostring(assinado, encoding="UTF-8", xml_declaration=True)
        # Ida e volta do envelope em memoria; nenhuma chamada HTTP.
        pacote = json.dumps({"dpsXmlGZipB64": base64.b64encode(gzip.compress(final, mtime=0)).decode("ascii")})
        recuperado = gzip.decompress(base64.b64decode(json.loads(pacote)["dpsXmlGZipB64"], validate=True))
        if recuperado != final:
            raise ValueError("Pacote alterado.")
        signed = _ler(recuperado)
        if ([el.tag for el in signed] != [f"{{{NS}}}infDPS", f"{{{DS}}}Signature"]
                or len(signed.xpath("//*[@Id or @id or @ID]")) != 1
                or not _schema().validate(signed)):
            raise ValueError("XML assinado incompatível.")
        validar_namespaces_dps(signed)
        certs = signed.findall(f".//{{{DS}}}X509Certificate")
        refs = signed.findall(f"{{{DS}}}Signature/{{{DS}}}SignedInfo/{{{DS}}}Reference")
        if (len(certs) != 1 or len(refs) != 1 or refs[0].get("URI") != "#" + esperado
                or base64.b64decode("".join((certs[0].text or "").split()), validate=True)
                != certificado.public_bytes(serialization.Encoding.DER)):
            raise ValueError("Certificado ou referência divergente.")
        config = SignatureConfiguration(
            signature_methods=frozenset({SignatureMethod.RSA_SHA256}),
            digest_algorithms=frozenset({DigestAlgorithm.SHA256}),
            expect_references=1, location="./",
        )
        verified = VerificadorDpsSemPrefixos().verify(recuperado, x509_cert=pem, id_attribute="Id", expect_config=config)
        if verified.signed_xml.tag != inf.tag or verified.signed_xml.get("Id") != esperado:
            raise ValueError("Referência da assinatura local divergente.")
    except (ValueError, TypeError, AttributeError, RuntimeError, OSError, etree.XMLSyntaxError,
            InvalidInput, InvalidSignature, CryptoInvalidSignature, UnsupportedAlgorithm):
        # Nunca propagar XML, certificate, PFX ou detalhes do verificador.
        raise ValueError("Ensaio de assinatura A1 da DPS não concluído. Nenhum documento enviado.") from None
    return True
