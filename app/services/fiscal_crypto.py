"""Cofre e assinatura locais, sem exportação de segredos ou transmissão."""
import base64
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from cryptography import x509
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ObjectIdentifier
from lxml import etree
from OpenSSL import crypto
from signxml import XMLSigner, XMLVerifier, SignatureConfiguration, methods


class InfraFiscalIndisponivel(RuntimeError):
    pass


class ProvedorAssinatura(Protocol):
    """A3 requer agente/HSM remoto próprio, não upload de chave."""
    def assinar(self, xml: bytes, referencia: str) -> bytes: ...


def _b64(dado):
    return base64.b64encode(dado).decode("ascii")


class CofreFiscal:
    def __init__(self):
        try:
            self.ativo = os.environ["FISCAL_KEY_ID"]
            self.chaves = {k: base64.b64decode(v, validate=True)
                           for k, v in json.loads(os.environ["FISCAL_KEYS_JSON"]).items()}
            if not self.ativo or self.ativo not in self.chaves or any(len(k) != 32 for k in self.chaves.values()):
                raise ValueError()
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise InfraFiscalIndisponivel("Cofre fiscal não configurado. Configure chaves externas de 256 bits.") from exc

    def selar(self, dado: bytes, contexto: str):
        nonce = os.urandom(12)
        return {"kid": self.ativo, "nonce": _b64(nonce),
                "dado": _b64(AESGCM(self.chaves[self.ativo]).encrypt(nonce, dado, contexto.encode()))}

    def abrir(self, envelope, contexto: str):
        try:
            chave = self.chaves[envelope["kid"]]
            return AESGCM(chave).decrypt(base64.b64decode(envelope["nonce"], validate=True),
                                         base64.b64decode(envelope["dado"], validate=True), contexto.encode())
        except (KeyError, ValueError, TypeError, InvalidTag) as exc:
            raise InfraFiscalIndisponivel("Não foi possível abrir o certificado no contexto autorizado.") from exc


def validar_a1(conteudo: bytes, senha: str, cnpj: str):
    if not conteudo or len(conteudo) > 1024 * 1024 or len(senha) > 1024:
        raise ValueError("Certificado fora dos limites permitidos.")
    try:
        chave, certificado, cadeia = pkcs12.load_key_and_certificates(conteudo, senha.encode())
    except ValueError as exc:
        raise ValueError("PKCS#12 inválido ou senha incorreta.") from exc
    if not isinstance(chave, rsa.RSAPrivateKey) or chave.key_size < 2048 or certificado is None:
        raise ValueError("Certificado A1 exige chave RSA de assinatura de pelo menos 2048 bits.")
    agora = datetime.now(timezone.utc)
    if not certificado.not_valid_before_utc <= agora <= certificado.not_valid_after_utc:
        raise ValueError("Certificado expirado ou ainda não válido.")
    try:
        if certificado.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise ValueError("Certificado de autoridade não pode representar o emitente.")
        if not certificado.extensions.get_extension_for_class(x509.KeyUsage).value.digital_signature:
            raise ValueError("Certificado sem capacidade de assinatura digital.")
        nomes = certificado.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        valores = [n.value for n in nomes.get_values_for_type(x509.OtherName)
                   if n.type_id == ObjectIdentifier("2.16.76.1.3.3")]
    except x509.ExtensionNotFound as exc:
        raise ValueError("Certificado sem extensões de identificação/assinatura exigidas.") from exc
    # O OtherName ICP-Brasil contém uma string ASN.1 com os 14 dígitos do CNPJ.
    esperado = cnpj.encode("ascii")
    if len(valores) != 1 or valores[0] not in (
        b"\x0c\x0e" + esperado, b"\x13\x0e" + esperado, b"\x16\x0e" + esperado,
    ):
        raise ValueError("CNPJ do certificado diferente do estabelecimento.")
    desafio = os.urandom(32)
    certificado.public_key().verify(chave.sign(desafio, padding.PKCS1v15(), hashes.SHA256()),
                                   desafio, padding.PKCS1v15(), hashes.SHA256())
    _validar_cadeia(certificado, cadeia or [])
    return chave, certificado, cadeia or []


def _validar_cadeia_safeweb(certificado):
    from app.services.fiscal_lcr import preparar_cadeia_safeweb

    try:
        raiz, intermediarias, listas = preparar_cadeia_safeweb()

        store = crypto.X509Store()
        store.add_cert(crypto.X509.from_cryptography(raiz))

        for crl in listas:
            store.add_crl(crl)

        store.set_flags(
            crypto.X509StoreFlags.CRL_CHECK |
            crypto.X509StoreFlags.CRL_CHECK_ALL |
            crypto.X509StoreFlags.X509_STRICT
        )

        crypto.X509StoreContext(
            store,
            crypto.X509.from_cryptography(certificado),
            [crypto.X509.from_cryptography(c) for c in intermediarias],
        ).verify_certificate()

    except Exception as exc:
        raise InfraFiscalIndisponivel(
            "Cadeia SAFEWEB/LCR nao validada. Operacao bloqueada."
        ) from exc


def _validar_cadeia(certificado, cadeia):
    if os.getenv("FISCAL_ICP_SAFEWEB_AUTO", "0") == "1":
        nomes = certificado.issuer.get_attributes_for_oid(
            x509.NameOID.COMMON_NAME
        )
        if len(nomes) == 1 and nomes[0].value == "AC SAFEWEB RFB v5":
            return _validar_cadeia_safeweb(certificado)
    raiz, crls = os.getenv("FISCAL_ICP_ROOTS_PEM"), os.getenv("FISCAL_ICP_CRLS_PEM")
    if not raiz or not crls:
        raise InfraFiscalIndisponivel("Raízes ICP-Brasil e LCRs atualizadas não configuradas.")
    try:
        store = crypto.X509Store()
        store.load_locations(raiz)
        texto = Path(crls).read_bytes()
        blocos = re.findall(b"-----BEGIN X509 CRL-----.*?-----END X509 CRL-----", texto, re.S)
        if not blocos:
            raise ValueError("LCR ausente")
        for bloco in blocos:
            crl = x509.load_pem_x509_crl(bloco)
            if crl.next_update_utc is None or crl.next_update_utc < datetime.now(timezone.utc):
                raise ValueError("LCR vencida")
            store.add_crl(crl)
        store.set_flags(crypto.X509StoreFlags.CRL_CHECK | crypto.X509StoreFlags.CRL_CHECK_ALL |
                        crypto.X509StoreFlags.X509_STRICT)
        crypto.X509StoreContext(store, crypto.X509.from_cryptography(certificado),
                               [crypto.X509.from_cryptography(c) for c in cadeia]).verify_certificate()
    except (OSError, ValueError, crypto.Error, crypto.X509StoreContextError) as exc:
        raise InfraFiscalIndisponivel("Cadeia ICP-Brasil/LCR não validada. Operação bloqueada.") from exc


NFE_NS = "http://www.portalfiscal.inf.br/nfe"
DS_NS = "http://www.w3.org/2000/09/xmldsig#"


def ler_xml(xml: bytes):
    if len(xml) > 2000000 or b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
        raise ValueError("XML fiscal com tamanho ou declaração não permitidos.")
    try:
        return etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False, no_network=True,
                                                          load_dtd=False, huge_tree=False))
    except etree.XMLSyntaxError as exc:
        raise ValueError("XML fiscal malformado.") from exc


def _assinatura_estrutural_temporaria(root):
    if root.tag != f"{{{NFE_NS}}}NFe" or root.findall(f".//{{{DS_NS}}}Signature"):
        raise ValueError("A validação preliminar exige NF-e sem assinatura.")
    infos = root.findall(f"{{{NFE_NS}}}infNFe")
    if len(infos) != 1 or not re.fullmatch(r"NFe[0-9]{44}", infos[0].get("Id", "")):
        raise ValueError("Identificador de NF-e inválido.")
    assinatura = etree.fromstring(f"""<ds:Signature xmlns:ds="{DS_NS}">
      <ds:SignedInfo>
        <ds:CanonicalizationMethod Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315"/>
        <ds:SignatureMethod Algorithm="http://www.w3.org/2000/09/xmldsig#rsa-sha1"/>
        <ds:Reference URI="#{infos[0].get("Id")}">
          <ds:Transforms>
            <ds:Transform Algorithm="http://www.w3.org/2000/09/xmldsig#enveloped-signature"/>
            <ds:Transform Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315"/>
          </ds:Transforms>
          <ds:DigestMethod Algorithm="http://www.w3.org/2000/09/xmldsig#sha1"/>
          <ds:DigestValue>AA==</ds:DigestValue>
        </ds:Reference>
      </ds:SignedInfo>
      <ds:SignatureValue>AA==</ds:SignatureValue>
      <ds:KeyInfo><ds:X509Data><ds:X509Certificate>AA==</ds:X509Certificate></ds:X509Data></ds:KeyInfo>
    </ds:Signature>""".encode())
    root.append(assinatura)
    return root


def validar_xsd(xml: bytes, assinado=False, processado=False, *, evento=None):
    import logging

    etapa = "configuracao"
    if evento is not None and evento not in {"CANCELAMENTO", "CCE"}:
        raise ValueError("Tipo de evento fiscal inválido.")
    prefixo = "FISCAL_NFE_EVENTOS_SCHEMA" if evento else "FISCAL_NFE_SCHEMA"
    pasta = os.getenv(prefixo + "_DIR")
    if not pasta:
        raise InfraFiscalIndisponivel("Pacote XSD oficial versionado não configurado.")
    diretorio = Path(pasta).resolve()
    try:
        etapa = "manifesto"
        manifest_bytes = (diretorio / "manifest.json").read_bytes()
        if hashlib.sha256(manifest_bytes).hexdigest() != os.getenv(prefixo + "_MANIFEST_SHA256"):
            raise ValueError("Manifesto XSD não confere")
        manifest = json.loads(manifest_bytes)
        if not manifest["origem"].startswith(("https://www.nfe.fazenda.gov.br/", "https://dfe-portal.svrs.rs.gov.br/")):
            raise ValueError("Origem XSD não oficial")
        arquivos = manifest["arquivos"]
        principal = manifest["principal_" + evento.lower() if evento else
                             "principal_processado" if processado else "principal_assinado" if assinado else "principal"]
        if principal not in arquivos or not manifest["versao"]:
            raise ValueError("Manifesto incompleto")
        etapa = "integridade_arquivos"
        for nome, sha in arquivos.items():
            path = (diretorio / nome).resolve()
            if not path.is_relative_to(diretorio) or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
                raise ValueError("Pacote XSD alterado")

        class ResolverLocal(etree.Resolver):
            def resolve(self, url, pubid, context):
                from urllib.parse import urlsplit
                from urllib.request import url2pathname
                if url.startswith("file:"):
                    partes = urlsplit(url)
                    if partes.netloc:
                        raise ValueError("Dependência XSD remota não permitida")
                    path = Path(url2pathname(partes.path)).resolve()
                else:
                    path = Path(url).resolve()
                if not path.is_relative_to(diretorio) or path.relative_to(diretorio).as_posix() not in arquivos:
                    raise ValueError("Dependência XSD fora do manifesto")
                return self.resolve_filename(str(path), context)

        etapa = "compilacao_schema"
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
        parser.resolvers.add(ResolverLocal())
        schema = etree.XMLSchema(etree.parse(str(diretorio / principal), parser))
        etapa = "leitura_xml"
        root = ler_xml(xml)
        if not evento and not assinado and not processado and manifest.get("validacao_pre_assinatura") == "assinatura_estrutural_temporaria":
            # A assinatura sintética existe somente na cópia em memória para validar o leiaute.
            if principal != manifest["principal_assinado"]:
                raise ValueError("Schema preliminar incompatível.")
            etapa = "assinatura_estrutural"
            root = _assinatura_estrutural_temporaria(root)
        etapa = "validacao_leiaute"
        schema.assertValid(root)
    except (OSError, KeyError, TypeError, ValueError, etree.LxmlError) as exc:
        # Diagnostico de homologacao: nunca registrar XML, valores ou dados pessoais.
        if os.getenv("SMARTTEC_ENV") == "staging":
            logger = logging.getLogger(__name__)
            logger.warning("FISCAL_XSD_DIAGNOSTICO etapa=%s tipo=%s", etapa, type(exc).__name__)
            if isinstance(exc, etree.DocumentInvalid):
                for erro in list(exc.error_log)[-10:]:
                    tag = re.search(r"Element '\{[^}]+\}([A-Za-z0-9_]+)'", erro.message)
                    logger.warning(
                        "FISCAL_XSD_DIAGNOSTICO regra=%s elemento=%s",
                        erro.type_name, tag.group(1) if tag else "nao_identificado",
                    )
        raise InfraFiscalIndisponivel("XML/pacote XSD inválido ou não conferido. Nenhum documento autorizado.") from exc
    return hashlib.sha256(manifest_bytes).hexdigest()


class VerificadorNfe(XMLVerifier):
    """C14N 1.0 de SignedInfo NF-e com namespaces em escopo preservados.

    Nao altera algoritmos permitidos, referencias, schema ou verificacao RSA.
    A especializacao e limitada a SignedInfo XMLDSig no formato sem prefixo.
    """
    def _c14n(self, nodes, algorithm, inclusive_ns_prefixes=None):
        if (isinstance(nodes, etree._Element)
                and nodes.tag == f"{{{DS_NS}}}SignedInfo"
                and nodes.prefix is None
                and nodes.nsmap.get(None) == DS_NS
                and getattr(algorithm, "value", algorithm) == "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
                and not inclusive_ns_prefixes):
            # Nao perder atributos xml:* herdados ao isolar a subarvore.
            for ancestor in nodes.iterancestors():
                if any(k.startswith("{http://www.w3.org/XML/1998/namespace}") for k in ancestor.attrib):
                    raise ValueError("Contexto XML herdado nao permitido na assinatura NF-e.")
            nodes = ler_xml(etree.tostring(nodes, encoding="utf-8", with_tail=False))
        return super()._c14n(nodes, algorithm=algorithm, inclusive_ns_prefixes=inclusive_ns_prefixes)


class AssinadorA1:
    def __init__(self, conteudo: bytes, senha: str, cnpj: str):
        self.chave, self.certificado, _ = validar_a1(conteudo, senha, cnpj)

    def assinar(self, xml: bytes, referencia: str) -> bytes:
        return self._assinar(xml, referencia, "NFe", "infNFe", r"NFe[0-9]{44}")

    def assinar_evento(self, xml: bytes, referencia: str) -> bytes:
        return self._assinar(xml, referencia, "evento", "infEvento", r"ID11011[01][0-9]{46}")

    def _assinar(self, xml, referencia, tag, tag_info, padrao):
        root = ler_xml(xml)
        if root.tag != f"{{{NFE_NS}}}{tag}" or root.findall(f".//{{{DS_NS}}}Signature"):
            raise ValueError("Esperado XML fiscal sem assinatura anterior.")
        infos = root.findall(f"{{{NFE_NS}}}{tag_info}")
        if len(infos) != 1 or infos[0].get("Id") != referencia or not re.fullmatch(padrao, referencia):
            raise ValueError("Referência de assinatura inválida.")
        if len(root.xpath("//*[@Id or @ID or @id]")) != 1:
            raise ValueError("Identificadores XML ambíguos.")
        # MOC NF-e utiliza RSA-SHA1/SHA1. Permissão limitada ao assinador NF-e,
        # nunca aos mecanismos de cofre, fingerprints ou TLS.
        class AssinadorNfe(XMLSigner):
            def check_deprecated_methods(self):
                pass

        signer = AssinadorNfe(method=methods.enveloped, signature_algorithm="rsa-sha1",
                             digest_algorithm="sha1",
                             c14n_algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315")
        # Reproduz o namespace padrao da NF-e autorizada, sem prefixos.
        signer.namespaces = {None: DS_NS}
        cert_pem = self.certificado.public_bytes(serialization.Encoding.PEM)
        signed = signer.sign(root, key=self.chave, cert=cert_pem, reference_uri=f"#{referencia}",
                             id_attribute="Id")
        # Resolve os namespaces da arvore efetivamente serializada antes
        # de localizar KeyInfo; mesmo procedimento do diagnostico aprovado.
        signed = ler_xml(etree.tostring(signed, encoding="utf-8"))
        sig = signed.find(f"{{{DS_NS}}}Signature")
        if sig is None or sig.nsmap.get(None) != DS_NS or any(
            node.prefix is not None or etree.QName(node).namespace != DS_NS
            for node in sig.iter()
        ):
            raise ValueError("Namespace XMLDSig da assinatura NF-e invalido.")
        # EndCertOnly: um unico certificado DER em Base64, sem quebras.
        # KeyInfo nao integra SignedInfo nem a referencia a infNFe.
        nodes = signed.findall(f"{{{DS_NS}}}Signature/{{{DS_NS}}}KeyInfo/{{{DS_NS}}}X509Data/{{{DS_NS}}}X509Certificate")
        if len(nodes) != 1:
            raise ValueError("Esperado um unico certificado na assinatura NF-e.")
        der = self.certificado.public_bytes(serialization.Encoding.DER)
        if base64.b64decode("".join((nodes[0].text or "").split()), validate=True) != der:
            raise ValueError("Certificado incorporado difere do A1.")
        nodes[0].text = base64.b64encode(der).decode("ascii")
        # C14N 1.0 sobre subarvores independentes, preservando namespaces em
        # escopo. Evita variacoes de libxml2 ao canonicalizar nos anexados
        # (xmlns="" espurio observado no XML autorizado). O SignXML continua
        # montando a estrutura e validando integralmente o resultado final.
        def canonicalizar(no):
            isolado = ler_xml(etree.tostring(no, encoding="utf-8", with_tail=False))
            return etree.tostring(isolado, method="c14n", exclusive=False, with_comments=False)

        inf = signed.find(f"{{{NFE_NS}}}{tag_info}")
        si = sig.find(f"{{{DS_NS}}}SignedInfo")
        ref = si.find(f"{{{DS_NS}}}Reference")
        if ref.get("URI") != "#" + referencia or len(si.findall(f"{{{DS_NS}}}Reference")) != 1:
            raise ValueError("Referencia da assinatura NF-e invalida.")
        digest = ref.find(f"{{{DS_NS}}}DigestValue")
        valor = sig.find(f"{{{DS_NS}}}SignatureValue")
        digest.text = base64.b64encode(hashlib.sha1(canonicalizar(inf)).digest()).decode("ascii")
        valor.text = base64.b64encode(self.chave.sign(
            canonicalizar(si), padding.PKCS1v15(), hashes.SHA1()
        )).decode("ascii")
        xml_final = etree.tostring(signed, encoding="utf-8", xml_declaration=True)
        # Confirma sobre os bytes finais, antes de devolver o documento.
        final = ler_xml(xml_final)
        sig_final = final.find(f"{{{DS_NS}}}Signature")
        si_final = sig_final.find(f"{{{DS_NS}}}SignedInfo")
        digest_final = si_final.find(f"{{{DS_NS}}}Reference/{{{DS_NS}}}DigestValue").text
        inf_final = final.find(f"{{{NFE_NS}}}{tag_info}")
        if digest_final != base64.b64encode(hashlib.sha1(canonicalizar(inf_final)).digest()).decode("ascii"):
            raise ValueError("Digest da NF-e diverge apos serializacao.")
        self.certificado.public_key().verify(
            base64.b64decode(sig_final.findtext(f"{{{DS_NS}}}SignatureValue"), validate=True),
            canonicalizar(si_final), padding.PKCS1v15(), hashes.SHA1(),
        )
        config = SignatureConfiguration(
            signature_methods=frozenset([signer.sign_alg]), digest_algorithms=frozenset([signer.digest_alg]),
            expect_references=1, location="./",
        )
        verified = VerificadorNfe().verify(xml_final, x509_cert=cert_pem, expect_config=config, id_attribute="Id")
        if verified.signed_xml.get("Id") != referencia:
            raise ValueError("Assinatura não cobre o documento esperado.")
        return xml_final
