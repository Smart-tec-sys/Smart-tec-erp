"""Perfil observado, certificados fictícios, sem acesso remoto nos testes."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from lxml import etree
from signxml import XMLSigner, methods
import pytest

from app.services import fiscal_nfse_retorno_oficial as o
from test_fiscal_nfse_retorno_xml import DPS, ID, CHAVE, nfse, tag
from test_fiscal_nfse_retorno_assinatura import ds


@pytest.fixture(scope="module")
def material():
    # Certificado falso com os campos esperados: não pode obter confiança.
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, o.CN_HOMOLOG)])
    agora = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome)
            .public_key(chave.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(agora - timedelta(days=1))
            .not_valid_after(agora + timedelta(days=1))
            .add_extension(x509.KeyUsage(True, True, False, False, False, False, False, False, False), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.OtherName(
                o.CNPJ_OID, b"\x04\x0e" + o.CNPJ_SERPRO)]), critical=False)
            .add_extension(x509.CertificatePolicies([x509.PolicyInformation(o.POLITICA, None)]), critical=False)
            .sign(chave, hashes.SHA256()))
    return chave, cert


def assinar(material, *, cep="1234567", c14n=o.C14N):
    chave, cert = material
    raiz = nfse(assinatura_dps=True)
    raiz.find(f"{tag('infNFSe')}/{tag('emit')}/{tag('enderNac')}/{tag('CEP')}").text = cep
    raiz.remove(raiz.find(ds("Signature")))
    return XMLSigner(method=methods.enveloped, signature_algorithm="rsa-sha256",
                     digest_algorithm="sha256", c14n_algorithm=c14n).sign(
        raiz, key=chave, cert=cert.public_bytes(serialization.Encoding.PEM),
        reference_uri="#NFS" + CHAVE, id_attribute="Id")


def verificar(raiz):
    return o.verificar_retorno_oficial(etree.tostring(raiz), dps_original=DPS,
                                     chave_acesso=CHAVE, id_dps=ID)


def test_cep_original_assinado_e_numero_somente_com_cadeia(material):
    raiz = assinar(material)
    original = etree.tostring(raiz)
    with patch.object(o, "_cadeia") as cadeia:
        assert verificar(raiz) == (o.VALIDADA, "1")
        cadeia.assert_called_once()
    assert etree.tostring(raiz) == original


def test_certificado_falso_nao_herda_confianca(material):
    # O certificado autossinado deve falhar antes de consultar qualquer LCR.
    with patch.object(o.fiscal_lcr, "obter_lcr") as rede:
        assert verificar(assinar(material)) == (o.CADEIA_PENDENTE, None)
        rede.assert_not_called()


def test_lcr_indisponivel_nao_aprova(material):
    with patch.object(o, "_cadeia", side_effect=ValueError("LCR indisponível")):
        assert verificar(assinar(material)) == (o.CADEIA_PENDENTE, None)


@pytest.mark.parametrize("alteracao", ["valor", "cep", "assinatura", "transform", "referencia"])
def test_adulteracao_barra_antes_da_cadeia(material, alteracao):
    raiz = assinar(material)
    sig = raiz.find(ds("Signature"))
    ref = sig.find(f"{ds('SignedInfo')}/{ds('Reference')}")
    if alteracao == "valor":
        raiz.find(f"{tag('infNFSe')}/{tag('valores')}/{tag('vLiq')}").text = "2.00"
    elif alteracao == "cep":
        raiz.find(f"{tag('infNFSe')}/{tag('emit')}/{tag('enderNac')}/{tag('CEP')}").text = "01234567"
    elif alteracao == "assinatura":
        sig.find(ds("SignatureValue")).text = "AA=="
    elif alteracao == "transform":
        ref.find(ds("Transforms"))[1].set("Algorithm", "http://www.w3.org/TR/2001/REC-xml-c14n-20010315")
    else:
        ref.set("URI", "#" + ID)
    with patch.object(o, "_cadeia") as cadeia:
        assert verificar(raiz) == (o.NAO_CONFIRMADA, None)
        cadeia.assert_not_called()
