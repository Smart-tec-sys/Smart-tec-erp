"""Assinaturas reais de laboratório com certificados fictícios, sem rede."""
from datetime import datetime, timedelta, timezone
from unittest import TestCase, main
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree
from signxml import XMLSigner, methods

from app.services.fiscal_nfse_retorno_assinatura import (
    C14N, PERFIL_CANDIDATO, verificar_assinatura_retorno_nfse,
)
from app.services.fiscal_nfse_retorno_xml import validar_retorno_nfse_xml
from app.services.fiscal_nfse_xml import DS
from test_fiscal_nfse_retorno_xml import DPS, ID, CHAVE, nfse, tag


def ds(nome):
    return f"{{{DS}}}{nome}"


def certificado(chave, *, nome="SMARTTEC-LAB-NAO-OFICIAL", inicio=-1, fim=1,
                ca=False, assina=True):
    agora = datetime.now(timezone.utc)
    titular = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nome)])
    return (x509.CertificateBuilder().subject_name(titular).issuer_name(titular)
            .public_key(chave.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(agora + timedelta(days=inicio))
            .not_valid_after(agora + timedelta(days=fim))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(
                digital_signature=assina, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=ca,
                crl_sign=ca, encipher_only=False, decipher_only=False,
            ), critical=True)
            .sign(chave, hashes.SHA256()))


def der(cert):
    return cert.public_bytes(serialization.Encoding.DER)


def assinar(raiz, chave, cert, *, referencia="NFS" + CHAVE):
    # Remove somente a assinatura externa sintética; conserva a DPS embutida.
    anterior = raiz.find(ds("Signature"))
    if anterior is not None:
        raiz.remove(anterior)
    signer = XMLSigner(method=methods.enveloped, signature_algorithm="rsa-sha256",
                       digest_algorithm="sha256", c14n_algorithm=C14N)
    signer.namespaces = {"ds": DS}
    return signer.sign(raiz, key=chave, cert=cert.public_bytes(serialization.Encoding.PEM),
                       reference_uri="#" + referencia, id_attribute="Id")


class TestAssinaturaRetornoNfse(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.cert = certificado(cls.chave)
        cls.outro = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.outro_cert = certificado(cls.outro, nome="OUTRO-LAB-FICTICIO")

    def raiz_assinada(self, raiz=None, *, chave=None, cert=None, referencia="NFS" + CHAVE):
        return assinar(nfse() if raiz is None else raiz, chave or self.chave,
                       cert or self.cert, referencia=referencia)

    def validar(self, raiz=None, **kwargs):
        args = dict(dps_original=DPS, chave_acesso=CHAVE, id_dps=ID,
                    certificado_esperado_der=der(self.cert), perfil=PERFIL_CANDIDATO)
        args.update(kwargs)
        return verificar_assinatura_retorno_nfse(
            etree.tostring(self.raiz_assinada() if raiz is None else raiz), **args)

    def test_assinatura_cobre_nfse_integral(self):
        self.assertTrue(self.validar())

    def test_estrutura_xsd_sozinha_nao_comprova_assinatura(self):
        raiz = nfse()
        self.assertTrue(validar_retorno_nfse_xml(
            etree.tostring(raiz), dps_original=DPS, chave_acesso=CHAVE, id_dps=ID))
        self.assertFalse(self.validar(raiz))

    def test_certificado_externo_obrigatorio(self):
        for invalido in (None, b"", b"certificado invalido"):
            with self.subTest(cert=invalido):
                self.assertFalse(self.validar(certificado_esperado_der=invalido))

    def test_certificado_incorporado_de_outro_signatario(self):
        raiz = self.raiz_assinada(chave=self.outro, cert=self.outro_cert)
        self.assertFalse(self.validar(raiz))

    def test_certificado_substituido_com_mesma_chave_publica(self):
        raiz = self.raiz_assinada(cert=certificado(self.chave, nome="OUTRO-CERTIFICADO-MESMA-CHAVE"))
        self.assertFalse(self.validar(raiz))

    def test_certificado_expirado_ou_ainda_nao_valido(self):
        for inicio, fim in ((-3, -1), (1, 2)):
            with self.subTest(inicio=inicio):
                cert = certificado(self.chave, inicio=inicio, fim=fim)
                self.assertFalse(self.validar(self.raiz_assinada(cert=cert),
                                              certificado_esperado_der=der(cert)))

    def test_certificado_ca_ou_sem_uso_assinatura(self):
        for ca, assina in ((True, True), (False, False)):
            with self.subTest(ca=ca, assina=assina):
                cert = certificado(self.chave, ca=ca, assina=assina)
                self.assertFalse(self.validar(self.raiz_assinada(cert=cert),
                                              certificado_esperado_der=der(cert)))

    def test_nfse_adulterada_sem_alterar_dps(self):
        raiz = self.raiz_assinada()
        raiz.find(f"{tag('infNFSe')}/{tag('valores')}/{tag('vLiq')}").text = "2.00"
        self.assertTrue(validar_retorno_nfse_xml(
            etree.tostring(raiz), dps_original=DPS, chave_acesso=CHAVE, id_dps=ID))
        self.assertFalse(self.validar(raiz))

    def test_dps_diferente_mesmo_id_mesmo_signatario(self):
        raiz = self.raiz_assinada(nfse(DPS.replace(b"<vServ>1.00", b"<vServ>2.00")))
        self.assertFalse(self.validar(raiz))

    def test_assinatura_valida_apenas_sobre_dps_nao_basta(self):
        raiz = self.raiz_assinada(referencia=ID)
        self.assertTrue(validar_retorno_nfse_xml(
            etree.tostring(raiz), dps_original=DPS, chave_acesso=CHAVE, id_dps=ID))
        self.assertFalse(self.validar(raiz))

    def test_assinatura_externa_com_dps_assinada_embutida(self):
        raiz = nfse()
        inf_nfse = raiz.find(tag("infNFSe"))
        dps = inf_nfse.find(tag("DPS"))
        inf_nfse.remove(dps)
        inf_nfse.append(assinar(dps, self.outro, self.outro_cert, referencia=ID))
        self.assertTrue(self.validar(self.raiz_assinada(raiz)))

    def test_assinatura_interna_nao_substitui_externa(self):
        raiz = self.raiz_assinada(nfse(assinatura_dps=True))
        raiz.remove(raiz.find(ds("Signature")))
        self.assertFalse(self.validar(raiz))

    def test_valor_da_assinatura_forjado(self):
        raiz = self.raiz_assinada()
        valor = raiz.find(f"{ds('Signature')}/{ds('SignatureValue')}")
        valor.text = "AA=="
        self.assertFalse(self.validar(raiz))

    def test_perfil_explicito_sem_fallback_para_sha1(self):
        for perfil in (None, "RSA_SHA1", "OUTRO", ""):
            with self.subTest(perfil=perfil):
                self.assertFalse(self.validar(perfil=perfil))

    def test_algoritmos_sha1_recusados_no_perfil_candidato(self):
        for campo, algoritmo in (("SignatureMethod", DS + "rsa-sha1"),
                                 ("Reference/DigestMethod", DS + "sha1")):
            with self.subTest(campo=campo):
                raiz = self.raiz_assinada()
                caminho = "/".join(ds(parte) for parte in campo.split("/"))
                raiz.find(f"{ds('Signature')}/{ds('SignedInfo')}/{caminho}").set("Algorithm", algoritmo)
                with patch("app.services.fiscal_nfse_retorno_assinatura.XMLVerifier.verify") as ver:
                    self.assertFalse(self.validar(raiz))
                    ver.assert_not_called()

    def test_validacao_local_nao_abre_conexao(self):
        raiz = self.raiz_assinada()
        with patch("socket.socket", side_effect=AssertionError("rede não permitida")), \
                patch("urllib.request.urlopen", side_effect=AssertionError("rede não permitida")):
            self.assertTrue(self.validar(raiz))

    def test_referencia_externa_bloqueada(self):
        raiz = self.raiz_assinada()
        raiz.find(f"{ds('Signature')}/{ds('SignedInfo')}/{ds('Reference')}").set(
            "URI", "https://example.invalid/nao-consultar")
        with patch("app.services.fiscal_nfse_retorno_assinatura.XMLVerifier.verify") as ver:
            self.assertFalse(self.validar(raiz))
            ver.assert_not_called()

    def test_transform_extra_nao_permitido(self):
        raiz = self.raiz_assinada()
        t = raiz.find(f"{ds('Signature')}/{ds('SignedInfo')}/{ds('Reference')}/{ds('Transforms')}")
        etree.SubElement(t, ds("Transform"), Algorithm=DS + "base64")
        self.assertFalse(self.validar(raiz))

    def test_referencia_adicional_bloqueada(self):
        raiz = self.raiz_assinada()
        si = raiz.find(f"{ds('Signature')}/{ds('SignedInfo')}")
        si.append(etree.fromstring(etree.tostring(si.find(ds("Reference")))))
        self.assertFalse(self.validar(raiz))

    def test_producao_recusada_mesmo_com_assinatura_valida(self):
        prod = DPS.replace(b"<tpAmb>2", b"<tpAmb>1")
        self.assertFalse(self.validar(self.raiz_assinada(nfse(prod)), dps_original=prod))

    def test_chave_de_acesso_divergente(self):
        self.assertFalse(self.validar(chave_acesso="1" * 50))


if __name__ == "__main__":
    main()
