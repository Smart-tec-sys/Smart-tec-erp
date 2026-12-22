"""Infraestrutura fiscal: certificados sintéticos, SQLite em memória e mocks."""
import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from unittest.mock import patch

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID, ObjectIdentifier
from signxml import XMLVerifier, SignatureConfiguration, SignatureMethod, DigestAlgorithm

from app.database import Base
from app.models.empresa_usuario import EmpresaUsuarioDB
from app.models.usuario import UsuarioDB
from app.models.produto import ProdutoDB
from app.models.fiscal import (
    CertificadoFiscalDB, ClassificacaoNcmDB, DocumentoFiscalDB, EstabelecimentoFiscalDB,
    EventoFiscalDB, NumeracaoFiscalDB, VersaoNcmDB,
)
from app.schemas.fiscal_infra import (
    AprovarNcmInput, CaracteristicasNcm, EstabelecimentoInput, NumeracaoInput, PrepararDocumentoInput, ValidarXmlInput,
)
from app.services import fiscal_crypto, fiscal_documentos, fiscal_infra, fiscal_ncm
from app.tenant.context import TenantContext
from test_fiscal_preparacao import fiscal  # noqa: F401


@pytest.fixture
def infra(fiscal, monkeypatch):
    db, venda, tenant, api, client = fiscal
    client.base_url = "https://testserver"
    names = ["usuarios", "empresa_usuarios"] + [n for n in Base.metadata.tables if n.startswith("fiscal_")]
    Base.metadata.create_all(db.bind, tables=[Base.metadata.tables[n] for n in names])
    db.add(UsuarioDB(id=1, nome="Operador Teste", email="teste@example.invalid", status="ATIVO"))
    db.flush()
    db.add(EmpresaUsuarioDB(empresa_id=1, usuario_id=1, papel="OWNER", ativo=True))
    db.commit()
    monkeypatch.setenv("FISCAL_KEY_ID", "ensaio-1")
    monkeypatch.setenv("FISCAL_KEYS_JSON", json.dumps({"ensaio-1": base64.b64encode(b"T" * 32).decode()}))
    return db, venda, tenant, api, client


@pytest.fixture
def a1(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    root_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CA SINTETICA NAO ICP-BRASIL")])
    root = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(root_key.public_key())
            .serial_number(1).not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(root_key.public_key()), critical=False)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
            .sign(root_key, hashes.SHA256()))
    leaf = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EMPRESA SINTETICA")]))
            .issuer_name(name).public_key(key.public_key()).serial_number(2)
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=5))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(True, True, True, False, False, False, False, False, False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()), critical=False)
            .add_extension(x509.SubjectAlternativeName([
                x509.OtherName(ObjectIdentifier("2.16.76.1.3.3"), b"\x0c\x0e11222333000181"),
            ]), critical=False).sign(root_key, hashes.SHA256()))
    crl = (x509.CertificateRevocationListBuilder().issuer_name(name).last_update(now - timedelta(hours=1))
           .next_update(now + timedelta(days=1))
           .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()), critical=False)
           .sign(root_key, hashes.SHA256()))
    root_path, crl_path = tmp_path / "raiz-sintetica.pem", tmp_path / "lcr-sintetica.pem"
    root_path.write_bytes(root.public_bytes(serialization.Encoding.PEM))
    crl_path.write_bytes(crl.public_bytes(serialization.Encoding.PEM))
    monkeypatch.setenv("FISCAL_ICP_ROOTS_PEM", str(root_path))
    monkeypatch.setenv("FISCAL_ICP_CRLS_PEM", str(crl_path))
    pfx = pkcs12.serialize_key_and_certificates(b"ensaio", key, leaf, [root],
                                              serialization.BestAvailableEncryption(b"senha-sintetica"))
    return pfx, leaf, root_key, root, crl_path


def est(infra):
    db, _, tenant, *_ = infra
    return fiscal_infra.criar_estabelecimento(db, tenant, EstabelecimentoInput(
        cnpj="11222333000181", nome="Estabelecimento Teste",
        configuracao={"documentos": {"NFE": {"ambiente": "HOMOLOGACAO", "serie": "1"}}},
    ))["id"]


def specs():
    return CaracteristicasNcm(descricao="Mercadoria genérica", composicao="Material sintético de ensaio",
                               finalidade="Uso técnico de teste", tipo="Artefato teste", funcionamento="Operação manual")


def tabela(descricao="Código somente para ensaio", fim="31/12/9999", versao="Versão de teste 1"):
    return json.dumps({"Data_Ultima_Atualizacao_NCM": versao, "Nomenclaturas": [
        {"Codigo": "01", "Descricao": "Capítulo"},
        {"Codigo": "0101.21.00", "Descricao": descricao, "Data_Inicio": "01/01/2022", "Data_Fim": fim},
    ]}).encode()


def test_rota_sem_migration_nao_quebra_consulta(fiscal):
    Base.metadata.create_all(fiscal[0].bind, tables=[UsuarioDB.__table__, EmpresaUsuarioDB.__table__])
    client = fiscal[-1]
    assert client.get("/fiscal/vendas/1/preparacao").status_code == 200
    # Sem membership não concede permissão, mesmo em contexto DEV.
    assert client.get("/fiscal/infra/estabelecimentos").status_code == 403


def test_instalacao_pendente_explicita(infra):
    db, _, tenant, *_ = infra
    with patch("app.services.fiscal_infra.inspect") as mock:
        mock.return_value.get_table_names.return_value = ["empresas"]
        with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel, match="Migration pendente"):
            fiscal_infra.exigir_instalacao(db)


@pytest.mark.parametrize("papel,ativo,status", [("USUARIO", True, "ATIVO"), ("ADMIN", False, "ATIVO"), ("OWNER", True, "INATIVO")])
def test_permissoes_exigem_vinculo_e_usuario_ativos(infra, papel, ativo, status):
    db, _, _, _, client = infra
    db.query(EmpresaUsuarioDB).update({"papel": papel, "ativo": ativo})
    db.get(UsuarioDB, 1).status = status
    db.commit()
    assert client.get("/fiscal/infra/estabelecimentos").status_code == 403


def test_tenant_alheio_bloqueado(infra):
    db, _, _, _, _ = infra
    ident = est(infra)
    with pytest.raises(PermissionError):
        fiscal_infra.estabelecimento(db, TenantContext(empresa_id=2, user_id=1), ident)


def test_cofre_contexto_rotacao_e_segredos(infra, monkeypatch):
    cofre = fiscal_crypto.CofreFiscal()
    envelope = cofre.selar(b"senha-e-pfx-sinteticos", "empresa1:est1")
    assert "senha" not in json.dumps(envelope)
    assert cofre.abrir(envelope, "empresa1:est1") == b"senha-e-pfx-sinteticos"
    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        cofre.abrir(envelope, "empresa2:est1")
    monkeypatch.setenv("FISCAL_KEY_ID", "ensaio-2")
    monkeypatch.setenv("FISCAL_KEYS_JSON", json.dumps({
        "ensaio-1": base64.b64encode(b"T" * 32).decode(), "ensaio-2": base64.b64encode(b"U" * 32).decode(),
    }))
    assert fiscal_crypto.CofreFiscal().abrir(envelope, "empresa1:est1") == b"senha-e-pfx-sinteticos"
    monkeypatch.delenv("FISCAL_KEYS_JSON")
    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        fiscal_crypto.CofreFiscal()


def test_a1_valida_chave_cnpj_cadeia_e_senha(a1):
    pfx = a1[0]
    _, cert, _ = fiscal_crypto.validar_a1(pfx, "senha-sintetica", "11222333000181")
    assert cert == a1[1]
    for senha, cnpj in [("errada", "11222333000181"), ("senha-sintetica", "00000000000000")]:
        with pytest.raises(ValueError):
            fiscal_crypto.validar_a1(pfx, senha, cnpj)


@pytest.mark.parametrize("unidade", ["UN", "M", "ML", "M²", "KG", "PÇ"])
def test_unidades_comerciais_basicas_no_schema_nfe(unidade, monkeypatch):
    from pathlib import Path
    from lxml import etree
    from app.services.fiscal_nfe_xml_homologacao import gerar_xml_ficticio_nao_assinado

    pasta = Path(__file__).resolve().parents[1] / "app" / "services" / "schemas" / "nfe-pl010i-v102"
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_DIR", str(pasta))
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_MANIFEST_SHA256",
                       hashlib.sha256((pasta / "manifest.json").read_bytes()).hexdigest())
    raiz = etree.fromstring(gerar_xml_ficticio_nao_assinado())
    campo = raiz.find(f".//{{{fiscal_crypto.NFE_NS}}}uCom")
    assert campo is not None
    campo.text = unidade
    assert fiscal_crypto.validar_xsd(etree.tostring(raiz, encoding="utf-8"))


def test_schema_oficial_valida_antes_e_depois_da_assinatura(a1, monkeypatch):
    from pathlib import Path
    from app.services.fiscal_nfe_xml_homologacao import gerar_xml_ficticio_nao_assinado

    pasta = Path(__file__).resolve().parents[1] / "app" / "services" / "schemas" / "nfe-pl010i-v102"
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_DIR", str(pasta))
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_MANIFEST_SHA256",
                       hashlib.sha256((pasta / "manifest.json").read_bytes()).hexdigest())
    xml = gerar_xml_ficticio_nao_assinado()
    schema_hash = fiscal_crypto.validar_xsd(xml)
    assert b"Signature" not in xml
    root = fiscal_crypto.ler_xml(xml)
    referencia = root.find(f"{{{fiscal_crypto.NFE_NS}}}infNFe").get("Id")
    assinado = fiscal_crypto.AssinadorA1(a1[0], "senha-sintetica", "11222333000181").assinar(xml, referencia)
    assert fiscal_crypto.validar_xsd(assinado, assinado=True) == schema_hash
    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        fiscal_crypto.validar_xsd(xml, assinado=True)
    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        fiscal_crypto.validar_xsd(xml.replace(b"<mod>55</mod>", b"<mod>99</mod>"))


def test_schema_oficial_alterado_falha_fechado(tmp_path, monkeypatch):
    from pathlib import Path
    from shutil import copytree
    from app.services.fiscal_nfe_xml_homologacao import gerar_xml_ficticio_nao_assinado

    origem = Path(__file__).resolve().parents[1] / "app" / "services" / "schemas" / "nfe-pl010i-v102"
    pasta = copytree(origem, tmp_path / "schema")
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_DIR", str(pasta))
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_MANIFEST_SHA256",
                       hashlib.sha256((pasta / "manifest.json").read_bytes()).hexdigest())
    (pasta / "nfe_v4.00.xsd").write_bytes(b"alterado")
    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        fiscal_crypto.validar_xsd(gerar_xml_ficticio_nao_assinado())


def test_a1_expirado_recusado(a1):
    class Futuro(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(days=10)
    with patch("app.services.fiscal_crypto.datetime", Futuro):
        with pytest.raises(ValueError, match="expirado"):
            fiscal_crypto.validar_a1(a1[0], "senha-sintetica", "11222333000181")


def test_cadeia_sem_lcr_e_lcr_revogada_bloqueadas(a1, monkeypatch):
    pfx, _, key, root, path = a1
    now = datetime.now(timezone.utc)
    crl = (x509.CertificateRevocationListBuilder().issuer_name(root.subject)
           .last_update(now - timedelta(hours=1)).next_update(now + timedelta(days=1))
           .add_revoked_certificate(x509.RevokedCertificateBuilder().serial_number(2)
                                    .revocation_date(now - timedelta(minutes=5)).build()).sign(key, hashes.SHA256()))
    path.write_bytes(crl.public_bytes(serialization.Encoding.PEM))
    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        fiscal_crypto.validar_a1(pfx, "senha-sintetica", "11222333000181")
    monkeypatch.delenv("FISCAL_ICP_CRLS_PEM")
    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        fiscal_crypto.validar_a1(pfx, "senha-sintetica", "11222333000181")


def test_upload_seguro_status_e_rollback(infra, a1):
    db, _, _, _, client = infra
    ident = est(infra)
    db.commit()
    assert client.get(f"/fiscal/infra/estabelecimentos/{ident}/certificado").json()["situacao"] == "AUSENTE"
    response = client.post(f"/fiscal/infra/estabelecimentos/{ident}/certificado",
                           files={"arquivo": ("teste.pfx", a1[0])}, data={"senha": "senha-sintetica"})
    assert response.status_code == 200, response.text
    assert "senha" not in response.text and "envelope" not in response.text
    row = db.query(CertificadoFiscalDB).one()
    antes = dict(row.envelope)
    assert base64.b64encode(a1[0]).decode() not in json.dumps(antes)
    assert client.get(f"/fiscal/infra/estabelecimentos/{ident}/certificado").json()["situacao"] == "VALIDO"
    response = client.post(f"/fiscal/infra/estabelecimentos/{ident}/certificado",
                           files={"arquivo": ("teste.pfx", a1[0])}, data={"senha": "SENHA_ERRADA_NAO_ECOAR"})
    assert response.status_code == 409 and "SENHA_ERRADA_NAO_ECOAR" not in response.text
    assert db.query(CertificadoFiscalDB).one().envelope == antes
    db.query(CertificadoFiscalDB).one().valido_ate = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()
    assert client.get(f"/fiscal/infra/estabelecimentos/{ident}/certificado").json()["situacao"] == "EXPIRADO"


def test_erros_validacao_nao_ecoam_inputs(infra):
    client = infra[-1]
    response = client.post("/fiscal/infra/estabelecimentos", json={"senha": "SEGREDO_NAO_ECOAR"})
    assert response.status_code == 422 and "SEGREDO_NAO_ECOAR" not in response.text
    response = client.post("/fiscal/infra/estabelecimentos/1/certificado",
                           files={"arquivo": ("grande.pfx", b"x" * (1024 * 1024 + 1))}, data={"senha": "x"})
    assert response.status_code == 413


def test_assinatura_real_sintetica_e_tamper(a1):
    from lxml import etree
    pfx, cert, *_ = a1
    ref = "NFe" + "1" * 44
    xml = f'<NFe xmlns="{fiscal_crypto.NFE_NS}"><infNFe Id="{ref}"><valor>100</valor></infNFe></NFe>'.encode()
    signed = fiscal_crypto.AssinadorA1(pfx, "senha-sintetica", "11222333000181").assinar(xml, ref)
    assert b"SignatureValue" in signed and b"PrivateKey" not in signed
    root = fiscal_crypto.ler_xml(signed)
    ns = fiscal_crypto.DS_NS
    sig = root.find(f"{{{ns}}}Signature")
    assert sig is not None and sig.prefix is None
    assert sig.nsmap[None] == ns
    assert all(node.prefix is None and node.tag.startswith("{" + ns + "}") for node in sig.iter())
    nodes = sig.findall(f"{{{ns}}}KeyInfo/{{{ns}}}X509Data/{{{ns}}}X509Certificate")
    assert len(nodes) == 1
    assert nodes[0].text == base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode("ascii")
    from lxml import etree
    from cryptography.hazmat.primitives.asymmetric import padding
    def c14n(no):
        return etree.tostring(etree.fromstring(etree.tostring(no, with_tail=False)),
                              method="c14n", exclusive=False, with_comments=False)
    si = sig.find(f"{{{ns}}}SignedInfo")
    digest = si.find(f"{{{ns}}}Reference/{{{ns}}}DigestValue").text
    inf = root.find(f"{{{fiscal_crypto.NFE_NS}}}infNFe")
    assert digest == base64.b64encode(hashlib.sha1(c14n(inf)).digest()).decode("ascii")
    cert.public_key().verify(base64.b64decode(sig.findtext(f"{{{ns}}}SignatureValue"), validate=True),
                             c14n(si), padding.PKCS1v15(), hashes.SHA1())
    config = SignatureConfiguration(signature_methods=frozenset([SignatureMethod.RSA_SHA1]),
                                    digest_algorithms=frozenset([DigestAlgorithm.SHA1]), expect_references=1)
    fiscal_crypto.VerificadorNfe().verify(signed, x509_cert=cert.public_bytes(serialization.Encoding.PEM), expect_config=config)
    with pytest.raises(Exception) as exc:
        fiscal_crypto.VerificadorNfe().verify(signed.replace(b">100<", b">101<"),
                             x509_cert=cert.public_bytes(serialization.Encoding.PEM), expect_config=config)
    assert "digest" in str(exc.value).lower()
    from signxml import CanonicalizationMethod
    si = sig.find(f"{{{ns}}}SignedInfo")
    esperado = etree.tostring(fiscal_crypto.ler_xml(etree.tostring(si, with_tail=False)),
                              method="c14n", exclusive=False, with_comments=False)
    assert fiscal_crypto.VerificadorNfe()._c14n(
        si, CanonicalizationMethod.CANONICAL_XML_1_0) == esperado
    alterada = fiscal_crypto.ler_xml(signed)
    valor = alterada.find(f"{{{ns}}}Signature/{{{ns}}}SignatureValue")
    raw = bytearray(base64.b64decode(valor.text))
    raw[0] ^= 1
    valor.text = base64.b64encode(raw).decode("ascii")
    with pytest.raises(Exception) as exc_rsa:
        fiscal_crypto.VerificadorNfe().verify(etree.tostring(alterada),
            x509_cert=cert.public_bytes(serialization.Encoding.PEM), expect_config=config)
    assert "signature" in str(exc_rsa.value).lower()

    for invalido in [b"<!DOCTYPE x [<!ENTITY x SYSTEM 'file:///segredo'>]><x>&x;</x>", b"<x>"]:
        with pytest.raises(ValueError):
            fiscal_crypto.ler_xml(invalido)


def test_xsd_manifesto_e_invalido(tmp_path, monkeypatch):
    # Esquema sintético para testar o verificador; não é pacote fiscal oficial.
    xsd = b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:element name="valor" type="xs:integer"/></xs:schema>'
    (tmp_path / "teste.xsd").write_bytes(xsd)
    manifest = json.dumps({"origem": "https://dfe-portal.svrs.rs.gov.br/fixture-sintetica",
                           "versao": "TESTE_NAO_OFICIAL", "principal": "teste.xsd", "principal_assinado": "teste.xsd",
                           "arquivos": {"teste.xsd": hashlib.sha256(xsd).hexdigest()}}).encode()
    (tmp_path / "manifest.json").write_bytes(manifest)
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_DIR", str(tmp_path))
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_MANIFEST_SHA256", hashlib.sha256(manifest).hexdigest())
    fiscal_crypto.validar_xsd(b"<valor>12</valor>")
    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        fiscal_crypto.validar_xsd(b"<valor>nao-inteiro</valor>")
    (tmp_path / "teste.xsd").write_bytes(xsd + b" ")
    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        fiscal_crypto.validar_xsd(b"<valor>12</valor>")


def test_ncm_aprovacao_reuso_e_sincronizacao_cadastro(infra):
    db, _, tenant, *_ = infra
    version = fiscal_ncm.importar_tabela(db, tenant, tabela())
    assert fiscal_ncm.importar_tabela(db, tenant, tabela())["id"] == version["id"]
    assert db.query(VersaoNcmDB).count() == 1
    assert db.get(ProdutoDB, 1).ncm is None
    assert fiscal_ncm.classificar(db, tenant, 1, specs())["situacao"] == "PENDENTE"
    dados = AprovarNcmInput(versao_id=version["id"], codigo="01012100", caracteristicas=specs(),
                           origem="REVISAO_SINTETICA", justificativa="Fundamentação de teste sem efeito real")
    aprovacao = fiscal_ncm.aprovar(db, tenant, 1, dados)
    assert aprovacao["produto_alterado"] is True
    assert aprovacao["cadastro_fiscal_sincronizado"] is True
    result = fiscal_ncm.classificar(db, tenant, 1, specs())
    assert result["situacao"] == "VALIDADO" and result["codigo"] == "01012100"
    from app.models.fiscal_produto import FiscalProdutoDB

    assert db.get(ProdutoDB, 1).ncm == dados.codigo

    fiscal = db.query(FiscalProdutoDB).filter_by(
        empresa_id=tenant.empresa_id,
        produto_id=1
    ).one()

    assert fiscal.ncm == dados.codigo
    assert fiscal_ncm.ncm_aprovado(db, tenant.empresa_id,
                                  db.get(ProdutoDB, 1))["codigo"] == dados.codigo
    db.get(ProdutoDB, 1).nome = "Cadastro alterado após aprovação"
    novo = specs().model_copy(update={"descricao": "Cadastro alterado após aprovação"})
    assert fiscal_ncm.classificar(db, tenant, 1, novo)["situacao"] != "VALIDADO"


def test_ncm_similaridade_sem_aprovacao_e_servico_bloqueado(infra):
    db, _, tenant, *_ = infra
    version = fiscal_ncm.importar_tabela(db, tenant, tabela())
    fiscal_ncm.aprovar(db, tenant, 1, AprovarNcmInput(
        versao_id=version["id"], codigo="01012100", caracteristicas=specs(),
        origem="REVISAO_SINTETICA", justificativa="Fundamentação de teste técnico"))
    db.add(ProdutoDB(id=3, empresa_id=1, nome="Outro produto", unidade="UN"))
    db.flush()
    result = fiscal_ncm.classificar(db, tenant, 3, specs().model_copy(update={"descricao": "Outro produto"}))
    assert result["situacao"] == "SUGESTAO"
    assert all(r["exige_aprovacao"] for r in result["sugestoes"])
    db.get(ProdutoDB, 3).tipo_produto = "Serviço"
    with pytest.raises(ValueError, match="serviço"):
        fiscal_ncm.classificar(db, tenant, 3, specs())


def test_ncm_codigo_vencido_ou_alheio_recusado(infra):
    db, _, tenant, *_ = infra
    version = fiscal_ncm.importar_tabela(db, tenant, tabela(fim="01/01/2023"))
    dados = AprovarNcmInput(versao_id=version["id"], codigo="01012100", caracteristicas=specs(),
                           origem="REVISAO_SINTETICA", justificativa="Fundamentação sintética")
    with pytest.raises(ValueError, match="não vigente"):
        fiscal_ncm.aprovar(db, tenant, 1, dados)
    with pytest.raises(LookupError):
        fiscal_ncm.aprovar(db, tenant, 2, dados)
    assert db.query(ClassificacaoNcmDB).count() == 0


def test_preparar_idempotente_nao_reserva_numero(infra):
    db, venda, tenant, *_ = infra
    ident = est(infra)
    client = infra[-1]
    scoped = client.get(
        f"/fiscal/vendas/1/preparacao?tipo_documento=NFE&estabelecimento_id={ident}",
    )
    assert scoped.status_code == 200 and scoped.json()["estabelecimento_id"] == ident
    referencia = scoped.json()["referencia_preparacao"]
    payload = PrepararDocumentoInput(
        pedido_id=1, estabelecimento_id=ident, idempotencia="requisicao-teste-0001",
        referencia_preparacao=referencia,
    )
    result = fiscal_documentos.preparar(db, tenant, payload)
    assert result["referencia_preparacao"] == referencia
    assert fiscal_documentos.preparar(db, tenant, payload)["id"] == result["id"]
    assert result["status"] == "PREPARADO" and result["numero"] is None and not result["autorizado"]
    assert db.query(DocumentoFiscalDB).count() == 1 and db.query(NumeracaoFiscalDB).count() == 0
    with pytest.raises(ValueError, match="outra requisição"):
        fiscal_documentos.preparar(db, tenant, payload.model_copy(update={"pedido_id": 99, "referencia_preparacao": None}))
    with pytest.raises(ValueError, match="pendências"):
        fiscal_documentos.validar(db, tenant, result["id"], revisao_xml("<xml>" + " " * 100 + "</xml>"))
    with pytest.raises(ValueError, match="validado"):
        fiscal_documentos.assinar(db, tenant, result["id"])
    assert db.query(DocumentoFiscalDB).one().status == "PREPARADO"
    # A nova análise do mesmo pedido não pode ser persistida sob referência antiga.
    venda.itens[0].descricao = "Descrição alterada depois da preparação"
    with pytest.raises(ValueError, match="preparação consultiva mudou"):
        fiscal_documentos.preparar(db, tenant, payload)
    assert db.query(DocumentoFiscalDB).count() == 1
    assert db.query(NumeracaoFiscalDB).count() == 0


def test_rollback_preparacao_nao_afeta_venda(infra):
    db, venda, _, _, client = infra
    ident = est(infra)
    db.commit()
    with patch("app.services.fiscal_documentos.auditar", side_effect=ValueError("Falha sintética de auditoria")):
        response = client.post("/fiscal/infra/documentos", json={
            "pedido_id": 1, "estabelecimento_id": ident, "idempotencia": "requisicao-rollback-001",
        })
    assert response.status_code == 409
    assert db.query(DocumentoFiscalDB).count() == 0
    assert str(venda.total_final) == "140.00"


def test_idempotencia_de_documento_legado_sem_composicao(documento_sintetico):
    infra, doc_id, _ = documento_sintetico
    db, _, tenant, _, _ = infra
    row = db.get(DocumentoFiscalDB, doc_id)
    dados = PrepararDocumentoInput(
        pedido_id=row.pedido_id, estabelecimento_id=row.estabelecimento_id,
        tipo="NFE", idempotencia=row.idempotencia,
        referencia_preparacao=row.snapshot["venda"]["referencia_preparacao"],
    )
    requisicao_legada = dados.model_dump(exclude={"idempotencia", "referencia_preparacao"})
    requisicao_legada.pop("composicao_fiscal", None)
    requisicao_legada["referencia_preparacao"] = dados.referencia_preparacao
    row.requisicao_hash = fiscal_infra.hash_json(requisicao_legada)

    resultado = fiscal_documentos.preparar(db, tenant, dados)
    assert resultado["id"] == doc_id
    assert db.query(DocumentoFiscalDB).count() == 1


def test_idempotencia_legada_com_composicao_sem_rateio_desconto(infra):
    from app.schemas.fiscal_infra import ComposicaoFiscalInput, PrepararDocumentoInput
    from app.services import fiscal_service

    db, venda, tenant, *_ = infra
    venda.parceiro_id = 1
    venda.valor_parceiro = Decimal("12.00")
    db.commit()
    estabelecimento_id = est(infra)
    composicao = ComposicaoFiscalInput(
        incluir_comissao_revenda=True, confirmacao_responsavel_fiscal=True,
        confirmacao_sem_nfse=False,
        fundamento="Composição legada sintética para testar idempotência.",
    )
    preparacao = fiscal_service.preparar_venda(
        db, venda.id, "NFE", tenant, estabelecimento_fiscal=db.get(
            EstabelecimentoFiscalDB, estabelecimento_id,
        ), composicao_fiscal=composicao,
    )
    dados = PrepararDocumentoInput(
        pedido_id=venda.id, estabelecimento_id=estabelecimento_id,
        idempotencia="rateio-legado-idempotencia-0001",
        referencia_preparacao=preparacao.referencia_preparacao,
        composicao_fiscal=composicao,
    )
    criado = fiscal_documentos.preparar(db, tenant, dados)
    row = db.get(DocumentoFiscalDB, criado["id"])
    requisicao_legada = dados.model_dump(exclude={"idempotencia", "referencia_preparacao"})
    requisicao_legada["composicao_fiscal"].pop("ratear_desconto_venda")
    requisicao_legada["referencia_preparacao"] = dados.referencia_preparacao
    row.requisicao_hash = fiscal_infra.hash_json(requisicao_legada)

    assert fiscal_documentos.preparar(db, tenant, dados)["id"] == criado["id"]
    assert db.query(DocumentoFiscalDB).count() == 1


def test_sem_rotas_transmissao_autorizacao(infra):
    client = infra[-1]
    for rota in ["transmitir", "autorizar", "cancelar"]:
        assert client.post(f"/fiscal/infra/documentos/1/{rota}").status_code == 404
    assert client.post("/fiscal/infra/documentos/1/danfe").status_code == 405
    assert "private" not in client.get("/fiscal/infra/estabelecimentos").text.lower()


def revisao_xml(xml):
    return ValidarXmlInput(xml=xml, revisao_fiscal_confirmada=True,
                          xml_sha256_conferido=hashlib.sha256(xml.encode()).hexdigest(),
                          fundamento_revisao="Revisão exclusivamente sintética para teste isolado",
                          tributacao_itens=[{"item_id": 1, "cfop": "5102", "cst_csosn": "00", "origem": "0"}])


@pytest.fixture
def documento_sintetico(infra, a1):
    """XML intencionalmente mínimo; teste de fluxo não substitui XSD oficial."""
    db, venda, tenant, _, _ = infra
    venda.itens = [venda.itens[0]]
    venda.total_final = Decimal("90.00")
    from app.models.cliente import ClienteDB
    cliente = db.get(ClienteDB, 1)
    for k, v in {"cep": "01001000", "logradouro": "Rua Sintética", "numero": "1",
                 "bairro": "Centro", "cidade": "São Paulo", "estado": "SP"}.items():
        setattr(cliente, k, v)
    db.get(ProdutoDB, 1).origem = "0"
    versao = fiscal_ncm.importar_tabela(db, tenant, tabela())
    fiscal_ncm.aprovar(db, tenant, 1, AprovarNcmInput(
        versao_id=versao["id"], codigo="01012100", caracteristicas=specs(), origem="ENSAIO_NAO_REAL",
        justificativa="Aprovação sintética para ensaio isolado"))
    cfg = {
        "regime_tributario": "REGIME_NORMAL", "cnaes": ["1234567"],
        "inscricao_estadual": "123456789", "indicador_ie": "CONTRIBUINTE",
        "endereco": {"logradouro": "Rua Teste", "numero": "1", "bairro": "Centro", "cidade": "São Paulo",
                     "uf": "SP", "cep": "01001000", "codigo_municipio": "3550308"},
        "documentos": {"NFE": {"ambiente": "HOMOLOGACAO", "serie": "1", "natureza_operacao": "ENSAIO",
                                "provedor": "sefaz"}},
    }
    ident = fiscal_infra.criar_estabelecimento(db, tenant, EstabelecimentoInput(
        cnpj="11222333000181", nome="Estabelecimento Sintético", configuracao=cfg))["id"]
    fiscal_infra.importar_certificado(db, tenant, ident, a1[0], "senha-sintetica")
    fiscal_documentos.configurar_numeracao(db, tenant, ident, NumeracaoInput(
        ambiente="HOMOLOGACAO", modelo="55", serie=1, proximo_numero=1))
    result = fiscal_documentos.preparar(db, tenant, PrepararDocumentoInput(
        pedido_id=1, estabelecimento_id=ident, idempotencia="documento-sintetico-0001"))
    base = "3526111122233300018155001000000001112345678"
    assert len(base) == 43
    resto = sum(int(d) * (2 + i % 8) for i, d in enumerate(reversed(base))) % 11
    chave = base + str(0 if resto in (0, 1) else 11 - resto)
    xml = f"""<NFe xmlns="{fiscal_crypto.NFE_NS}"><infNFe versao="4.00" Id="NFe{chave}">
    <ide><cUF>35</cUF><cNF>12345678</cNF><mod>55</mod><serie>1</serie><nNF>1</nNF>
    <tpEmis>1</tpEmis><cDV>{chave[-1]}</cDV><dhEmi>2026-11-13T10:00:00-03:00</dhEmi><tpAmb>2</tpAmb></ide>
    <emit><CNPJ>11222333000181</CNPJ></emit><dest><CNPJ>11222333000181</CNPJ></dest>
    <det nItem="1"><prod><xProd>Descrição congelada da venda</xProd><uCom>UN</uCom>
    <NCM>01012100</NCM><CFOP>5102</CFOP><qCom>1</qCom><vUnCom>100</vUnCom><vProd>100.00</vProd>
    <uTrib>UN</uTrib><qTrib>1</qTrib><vUnTrib>100</vUnTrib><vDesc>10</vDesc></prod>
    <imposto><ICMS><ICMS00><orig>0</orig><CST>00</CST></ICMS00></ICMS></imposto></det>
    <total><ICMSTot><vNF>90</vNF></ICMSTot></total></infNFe></NFe>"""
    return infra, result["id"], xml


def test_fluxo_validacao_reserva_assinatura_e_download(documento_sintetico):
    infra, doc_id, xml = documento_sintetico
    db, _, tenant, _, client = infra
    with patch("app.services.fiscal_documentos.validar_xsd", return_value="a" * 64):
        response = fiscal_documentos.validar(db, tenant, doc_id, revisao_xml(xml))
        assert response["status"] == "VALIDADO" and response["numero"] == 1
        response = fiscal_documentos.assinar(db, tenant, doc_id)
        assert response["status"] == "ASSINADO" and not response["autorizado"]
        db.commit()
    assert db.query(NumeracaoFiscalDB).one().proximo_numero == 2
    assert db.query(DocumentoFiscalDB).one().xml_assinado
    download = client.get(f"/fiscal/infra/documentos/{doc_id}/xml")
    assert download.status_code == 200 and download.headers["cache-control"] == "no-store"
    assert b"SignatureValue" in download.content and b"PrivateKey" not in download.content
    with pytest.raises(ValueError, match="preparado"):
        fiscal_documentos.validar(db, tenant, doc_id, revisao_xml(xml))
    assert "XML_ASSINADO" in [e["acao"] for e in fiscal_documentos.historico(db, tenant, doc_id)]


def test_certificado_kms_da_empresa_pode_validar_e_assinar(documento_sintetico, a1, monkeypatch):
    from app.services import fiscal_cofre_a1, fiscal_cofre_a1_repository, fiscal_importacao_a1_empresa

    infra, doc_id, xml = documento_sintetico
    db, _, tenant, _, _ = infra
    db.delete(db.query(CertificadoFiscalDB).one())
    db.flush()
    monkeypatch.setattr(fiscal_importacao_a1_empresa, "importacao_empresa_disponivel", lambda _: True)
    monkeypatch.setattr(fiscal_importacao_a1_empresa, "criar_provedor_kms_empresa", lambda _: object())
    monkeypatch.setattr(fiscal_cofre_a1_repository, "consultar_envelope_interno", lambda *_: object())
    monkeypatch.setattr(fiscal_cofre_a1, "abrir_a1_interno", lambda *_: (a1[0], b"senha-sintetica"))

    with patch("app.services.fiscal_documentos.validar_xsd", return_value="a" * 64):
        assert fiscal_documentos.validar(db, tenant, doc_id, revisao_xml(xml))["status"] == "VALIDADO"
        assert fiscal_documentos.assinar(db, tenant, doc_id)["status"] == "ASSINADO"
    row = db.get(DocumentoFiscalDB, doc_id)
    assert row.certificado_fingerprint == a1[1].fingerprint(hashes.SHA256()).hex()
    assert row.xml_assinado


def test_fluxo_kms_com_schema_oficial_sem_mocks_de_xsd(documento_sintetico, a1, monkeypatch):
    from pathlib import Path
    from lxml import etree
    from app.services import fiscal_cofre_a1, fiscal_cofre_a1_repository, fiscal_importacao_a1_empresa
    from app.services.fiscal_nfe_xml_homologacao import gerar_xml_ficticio_nao_assinado

    infra, doc_id, _ = documento_sintetico
    db, _, tenant, _, _ = infra
    db.delete(db.query(CertificadoFiscalDB).one())
    db.flush()
    monkeypatch.setattr(fiscal_importacao_a1_empresa, "importacao_empresa_disponivel", lambda _: True)
    monkeypatch.setattr(fiscal_importacao_a1_empresa, "criar_provedor_kms_empresa", lambda _: object())
    monkeypatch.setattr(fiscal_cofre_a1_repository, "consultar_envelope_interno", lambda *_: object())
    monkeypatch.setattr(fiscal_cofre_a1, "abrir_a1_interno", lambda *_: (a1[0], b"senha-sintetica"))
    pasta = Path(__file__).resolve().parents[1] / "app" / "services" / "schemas" / "nfe-pl010i-v102"
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_DIR", str(pasta))
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_MANIFEST_SHA256",
                       hashlib.sha256((pasta / "manifest.json").read_bytes()).hexdigest())

    root = fiscal_crypto.ler_xml(gerar_xml_ficticio_nao_assinado(
        quantidade="1.0000", preco_unitario="100.0000", subtotal="100.00"))
    ns = {"n": fiscal_crypto.NFE_NS}
    tag = lambda nome: f"{{{fiscal_crypto.NFE_NS}}}{nome}"
    dest = root.find(".//n:dest", ns)
    dest.find("n:CPF", ns).tag = tag("CNPJ")
    dest.find("n:CNPJ", ns).text = "11222333000181"
    prod = root.find(".//n:det/n:prod", ns)
    prod.find("n:xProd", ns).text = "Descrição congelada da venda"
    prod.find("n:NCM", ns).text = "01012100"
    prod.insert(list(prod).index(prod.find("n:indTot", ns)), etree.Element(tag("vDesc")))
    prod.find("n:vDesc", ns).text = "10.00"
    icms = root.find(".//n:det/n:imposto/n:ICMS", ns)
    icms.remove(icms[0])
    grupo = etree.SubElement(icms, tag("ICMS00"))
    for nome, valor in (("orig", "0"), ("CST", "00"), ("modBC", "3"), ("vBC", "100.00"),
                        ("pICMS", "0.0000"), ("vICMS", "0.00")):
        etree.SubElement(grupo, tag(nome)).text = valor
    total = root.find(".//n:ICMSTot", ns)
    total.find("n:vDesc", ns).text = "10.00"
    total.find("n:vNF", ns).text = "90.00"
    xml = etree.tostring(root, encoding="unicode")
    assert fiscal_documentos.validar(db, tenant, doc_id, revisao_xml(xml))["status"] == "VALIDADO"
    assert fiscal_documentos.assinar(db, tenant, doc_id)["status"] == "ASSINADO"
    assert fiscal_crypto.validar_xsd(db.get(DocumentoFiscalDB, doc_id).xml_assinado, assinado=True)


def test_gera_xml_da_venda_com_revisao_explicita_e_schema_oficial(documento_sintetico, a1, monkeypatch):
    from pathlib import Path
    from lxml import etree
    from app.schemas.fiscal_infra import GerarXmlNfeInput
    from app.services import fiscal_cofre_a1, fiscal_cofre_a1_repository, fiscal_importacao_a1_empresa
    from app.services import fiscal_nfe_emissao, fiscal_nfe_geracao
    from app.services.fiscal_nfe_autorizacao_sp import RetornoAutorizacaoInconclusivo, interpretar_consulta
    from app.services.fiscal_nfe_xml_homologacao import gerar_xml_ficticio_nao_assinado

    infra, doc_id, _ = documento_sintetico
    db, _, tenant, _, client = infra
    pasta = Path(__file__).resolve().parents[1] / "app" / "services" / "schemas" / "nfe-pl010i-v102"
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_DIR", str(pasta))
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_MANIFEST_SHA256",
                       hashlib.sha256((pasta / "manifest.json").read_bytes()).hexdigest())
    raiz = fiscal_crypto.ler_xml(gerar_xml_ficticio_nao_assinado(
        quantidade="1.0000", preco_unitario="100.0000", subtotal="100.00"))
    ns = {"n": fiscal_crypto.NFE_NS}
    tag = lambda nome: f"{{{fiscal_crypto.NFE_NS}}}{nome}"
    imposto = raiz.find(".//n:imposto", ns)
    icms = imposto.find("n:ICMS", ns)
    icms.remove(icms[0])
    grupo = etree.SubElement(icms, tag("ICMS00"))
    for nome, valor in (("orig", "0"), ("CST", "00"), ("modBC", "3"), ("vBC", "100.00"),
                        ("pICMS", "0.0000"), ("vICMS", "0.00")):
        etree.SubElement(grupo, tag(nome)).text = valor
    total = raiz.find(".//n:total", ns)
    total.find("n:ICMSTot/n:vDesc", ns).text = "10.00"
    total.find("n:ICMSTot/n:vNF", ns).text = "90.00"
    pag = raiz.find(".//n:pag", ns)
    pag.find("n:detPag/n:tPag", ns).text = "17"
    pag.find("n:detPag/n:vPag", ns).text = "90.00"
    dados = GerarXmlNfeInput(
        revisao_fiscal_confirmada=True, fundamento_revisao="Revisão exclusivamente sintética da operação",
        codigo_municipio_destinatario="3550308", indicador_ie_destinatario="9",
        tipo_operacao="1", destino_operacao="1", finalidade="1", consumidor_final="1",
        presenca="1", formato_danfe="1", modalidade_frete="9",
        itens=[{"item_id": 1, "cfop": "5102", "cst_csosn": "00", "origem": "0",
                "gtin": "SEM GTIN", "gtin_tributavel": "SEM GTIN", "unidade_tributavel": "UN",
                "quantidade_tributavel": "1.0000", "valor_unitario_tributavel": "100.0000",
                "imposto_xml": etree.tostring(imposto, encoding="unicode")}],
        total_xml=etree.tostring(total, encoding="unicode"), pagamento_xml=etree.tostring(pag, encoding="unicode"),
    )
    errado = dados.model_copy(update={"itens": [dados.itens[0].model_copy(update={"origem": "1"})]})
    with pytest.raises(ValueError, match="origem"):
        fiscal_nfe_geracao.gerar_xml(db, tenant, doc_id, errado)
    errado = dados.model_copy(update={"total_xml": dados.total_xml.replace("<vProd>100.00</vProd>", "<vProd>99.00</vProd>")})
    with pytest.raises(ValueError, match="Totais fiscais"):
        fiscal_nfe_geracao.gerar_xml(db, tenant, doc_id, errado)
    resposta = client.post(f"/fiscal/infra/documentos/{doc_id}/gerar-xml", json=dados.model_dump(mode="json"))
    assert resposta.status_code == 200, resposta.text
    assert resposta.headers["cache-control"] == "no-store"
    resultado = resposta.json()
    xml = resultado["xml"]
    assert "Descrição congelada da venda" in xml
    assert resultado["xml_sha256"] == hashlib.sha256(xml.encode()).hexdigest()
    assert db.query(NumeracaoFiscalDB).one().proximo_numero == 1
    assert fiscal_documentos.validar(db, tenant, doc_id, revisao_xml(xml))["status"] == "VALIDADO"
    assert fiscal_documentos.assinar(db, tenant, doc_id)["status"] == "ASSINADO"
    db.commit()
    from app.services import fiscal_service
    registro = db.get(DocumentoFiscalDB, doc_id)
    atual = fiscal_service.preparar_venda(db, 1, "NFE", tenant,
        estabelecimento_fiscal=fiscal_infra.estabelecimento(db, tenant, registro.estabelecimento_id)).model_dump(mode="json")
    assert atual == registro.snapshot["venda"], [(k, atual[k], registro.snapshot["venda"][k]) for k in atual if atual[k] != registro.snapshot["venda"][k]]
    bloqueado = client.post(f"/fiscal/infra/documentos/{doc_id}/emitir-homologacao")
    assert bloqueado.status_code == 503
    assert client.get(f"/fiscal/infra/documentos/{doc_id}/danfe").status_code == 409
    db.delete(db.query(CertificadoFiscalDB).one())
    db.commit()
    monkeypatch.setattr(fiscal_importacao_a1_empresa, "importacao_empresa_disponivel", lambda _: True)
    monkeypatch.setattr(fiscal_importacao_a1_empresa, "criar_provedor_kms_empresa", lambda _: object())
    monkeypatch.setattr(fiscal_cofre_a1_repository, "consultar_envelope_interno", lambda *_: object())
    monkeypatch.setattr(fiscal_cofre_a1, "abrir_a1_interno", lambda *_: (a1[0], b"senha-sintetica"))
    monkeypatch.setattr(fiscal_nfe_emissao, "_disponivel", lambda _: True)
    monkeypatch.setattr(fiscal_nfe_emissao, "consulta_status_disponivel", lambda _: True)
    monkeypatch.setattr(fiscal_nfe_emissao, "_contexto_tls", lambda *_: object())
    with patch.object(fiscal_nfe_emissao, "autorizar_homologacao_sp",
                      side_effect=RetornoAutorizacaoInconclusivo("timeout")) as enviar:
        registro.ambiente = "PRODUCAO"
        db.flush()
        assert client.post(f"/fiscal/infra/documentos/{doc_id}/emitir-homologacao").status_code == 409
        registro.ambiente = "HOMOLOGACAO"
        db.flush()
        enviar.assert_not_called()
        resultado = client.post(f"/fiscal/infra/documentos/{doc_id}/emitir-homologacao")
        assert resultado.status_code == 200, resultado.text
        assert resultado.json()["status"] == "INCONCLUSIVA"
        assert client.get(f"/fiscal/infra/documentos/{doc_id}/danfe").status_code == 409
        assert client.post(f"/fiscal/infra/documentos/{doc_id}/emitir-homologacao").json()["status"] == "INCONCLUSIVA"
        enviar.assert_called_once()

    row = db.get(DocumentoFiscalDB, doc_id)
    assinado = fiscal_crypto.ler_xml(row.xml_assinado)
    # Regressao 588: declaracao e whitespace externo nunca entram no lote.
    # Verifica os bytes internos e a assinatura apos extrair a nota do SOAP.
    from app.services.fiscal_nfe_autorizacao_sp import _montar_requisicao
    original_assinado = bytes(row.xml_assinado)
    nota_bytes = original_assinado.partition(b"?>")[2].strip(b" \t\r\n")
    assert nota_bytes.startswith(b"<NFe")
    for separador in (b"\n", b"\r\n", b" \t\r\n", b""):
        entrada = b'<?xml version="1.0" encoding="UTF-8"?>' + separador + nota_bytes + separador
        soap, chave_lote = _montar_requisicao(entrada, str(doc_id))
        assert chave_lote == row.chave
        assert b"</indSinc>" + nota_bytes + b"</enviNFe>" in soap
        envelope = fiscal_crypto.ler_xml(soap)
        nota_lote = envelope.find(".//n:enviNFe/n:NFe", {"n": fiscal_crypto.NFE_NS})
        assert nota_lote is not None
        fiscal_crypto.VerificadorNfe().verify(
            etree.tostring(nota_lote, with_tail=False),
            x509_cert=a1[1].public_bytes(serialization.Encoding.PEM),
            expect_config=SignatureConfiguration(
                signature_methods=frozenset([SignatureMethod.RSA_SHA1]),
                digest_algorithms=frozenset([DigestAlgorithm.SHA1]),
                expect_references=1, location="./"), id_attribute="Id",
        )
    assert bytes(row.xml_assinado) == original_assinado
    ds = {"ds": fiscal_crypto.DS_NS}
    digest = assinado.findtext("ds:Signature/ds:SignedInfo/ds:Reference/ds:DigestValue", namespaces=ds)
    resposta = f"""<Envelope xmlns="http://www.w3.org/2003/05/soap-envelope"><Body>
      <retConsSitNFe xmlns="{fiscal_crypto.NFE_NS}"><tpAmb>2</tpAmb><cStat>100</cStat>
      <xMotivo>Autorizado o uso da NF-e</xMotivo><chNFe>{row.chave}</chNFe>
      <protNFe versao="4.00"><infProt><tpAmb>2</tpAmb><verAplic>SP_TESTE</verAplic>
      <chNFe>{row.chave}</chNFe><dhRecbto>2026-12-10T10:00:00-03:00</dhRecbto>
      <nProt>135261000000001</nProt><digVal>{digest}</digVal><cStat>100</cStat>
      <xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe></retConsSitNFe>
      </Body></Envelope>""".encode()
    # Uma falha de rede nao autoriza automaticamente retransmissao.
    from app.models.fiscal import EmissaoFiscalDB
    recuperar = f"/fiscal/infra/documentos/{doc_id}/recuperar-217-homologacao"
    consultar_url = f"/fiscal/infra/documentos/{doc_id}/consultar-homologacao"
    estado_url = f"/fiscal/infra/documentos/{doc_id}/emissao"
    monkeypatch.setenv("SMARTTEC_ENV", "staging")
    tentativa = db.query(EmissaoFiscalDB).filter_by(documento_id=doc_id).one()
    tentativa.criado_em = datetime.now(timezone.utc) - timedelta(minutes=10)
    db.commit()
    xml_original = bytes(row.xml_assinado)
    chave_original = row.chave
    proximo = db.query(NumeracaoFiscalDB).one().proximo_numero
    nao_localizada = interpretar_consulta(f"""<Envelope xmlns="http://www.w3.org/2003/05/soap-envelope"><Body>
      <retConsSitNFe xmlns="{fiscal_crypto.NFE_NS}"><tpAmb>2</tpAmb><cStat>217</cStat>
      <xMotivo>NF-e nao consta na base de dados da SEFAZ</xMotivo><chNFe>{row.chave}</chNFe>
      </retConsSitNFe></Body></Envelope>""".encode(), row.chave)
    with patch.object(fiscal_nfe_emissao, "autorizar_homologacao_sp") as enviar:
        assert client.post(recuperar).status_code == 409
        enviar.assert_not_called()
    with patch.object(fiscal_nfe_emissao, "consultar_homologacao_sp", return_value=nao_localizada):
        assert client.post(consultar_url).json()["codigo_sefaz"] == "217"
    assert client.get(estado_url).json()["recuperacao_habilitada"] is True
    monkeypatch.setenv("SMARTTEC_ENV", "production")
    with patch.object(fiscal_nfe_emissao, "autorizar_homologacao_sp") as enviar:
        assert client.post(recuperar).status_code == 409
        enviar.assert_not_called()
    monkeypatch.setenv("SMARTTEC_ENV", "staging")
    with patch.object(fiscal_nfe_emissao, "consultar_homologacao_sp",
                      side_effect=RetornoAutorizacaoInconclusivo("timeout")), \
         patch.object(fiscal_nfe_emissao, "autorizar_homologacao_sp") as enviar:
        assert client.post(recuperar).json()["status"] == "INCONCLUSIVA"
        enviar.assert_not_called()
    with patch.object(fiscal_nfe_emissao, "consultar_homologacao_sp", return_value=nao_localizada) as reconferir, \
         patch.object(fiscal_nfe_emissao, "autorizar_homologacao_sp",
                      side_effect=RetornoAutorizacaoInconclusivo("timeout")) as enviar:
        recuperada = client.post(recuperar)
        assert recuperada.status_code == 200, recuperada.text
        assert recuperada.json()["status"] == "INCONCLUSIVA"
        reconferir.assert_called_once()
        enviar.assert_called_once()
        assert enviar.call_args.args[0] == xml_original
        assert enviar.call_args.args[1] == str(doc_id)
        assert client.post(recuperar).status_code == 409
        assert client.post(consultar_url).json()["codigo_sefaz"] == "217"
        assert client.post(recuperar).status_code == 409
        assert client.get(estado_url).json()["recuperacao_habilitada"] is False
        enviar.assert_called_once()
    assert db.get(DocumentoFiscalDB, doc_id).chave == chave_original
    assert db.query(NumeracaoFiscalDB).one().proximo_numero == proximo
    assert db.query(EventoFiscalDB).filter_by(documento_id=doc_id, acao=fiscal_nfe_emissao._RECUPERACAO).count() == 1
    consulta = interpretar_consulta(resposta, row.chave)
    with patch.object(fiscal_nfe_emissao, "consultar_homologacao_sp", return_value=consulta) as consultar:
        result = client.post(f"/fiscal/infra/documentos/{doc_id}/consultar-homologacao")
        assert result.status_code == 200, result.text
        assert result.json()["status"] == "AUTORIZADA"
        assert client.post(f"/fiscal/infra/documentos/{doc_id}/consultar-homologacao").json()["status"] == "AUTORIZADA"
        consultar.assert_called_once()
    download = client.get(f"/fiscal/infra/documentos/{doc_id}/xml-autorizado")
    assert download.status_code == 200 and b"nfeProc" in download.content
    danfe = client.get(f"/fiscal/infra/documentos/{doc_id}/danfe")
    assert danfe.status_code == 200, danfe.text
    assert danfe.headers["content-type"] == "application/pdf"
    assert danfe.headers["cache-control"] == "no-store"
    assert danfe.content.startswith(b"%PDF-")
    from app.models.fiscal import EmissaoFiscalDB
    emissao = db.query(EmissaoFiscalDB).filter_by(documento_id=doc_id).one()
    protocolo = emissao.protocolo
    emissao.protocolo = "135261000000002"
    db.flush()
    assert client.get(f"/fiscal/infra/documentos/{doc_id}/danfe").status_code == 409
    emissao.protocolo = protocolo
    original = emissao.xml_autorizado
    alterado = original.replace(b"5102", b"5103", 1)
    assert alterado != original
    emissao.xml_autorizado = alterado
    db.flush()
    assert client.get(f"/fiscal/infra/documentos/{doc_id}/danfe").status_code == 409
    emissao.xml_autorizado = original
    db.flush()
    detalhe = client.get(f"/fiscal/infra/documentos/{doc_id}").json()
    assert detalhe["status"] == "AUTORIZADO" and detalhe["autorizado"] is True
    assert fiscal_crypto.validar_xsd(download.content, processado=True)
    proc = fiscal_crypto.ler_xml(download.content)
    fiscal_crypto.VerificadorNfe().verify(
        etree.tostring(proc[0]), x509_cert=a1[1].public_bytes(serialization.Encoding.PEM),
        expect_config=SignatureConfiguration(signature_methods=frozenset([SignatureMethod.RSA_SHA1]),
                                             digest_algorithms=frozenset([DigestAlgorithm.SHA1]),
                                             expect_references=1, location="./"), id_attribute="Id",
    )
    from sqlalchemy.exc import IntegrityError
    outra = fiscal_documentos.preparar(db, tenant, PrepararDocumentoInput(
        pedido_id=1, estabelecimento_id=row.estabelecimento_id, idempotencia="outra-emissao-mesma-venda",
    ))
    db.add(EmissaoFiscalDB(empresa_id=1, documento_id=outra["id"], pedido_id=1,
                          ambiente="HOMOLOGACAO", status="INCONCLUSIVA"))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


@pytest.mark.parametrize("codigo, esperado", [
    ("297", "REJEITADA"), ("204", "INCONCLUSIVA"), ("105", "INCONCLUSIVA"),
    ("301", "REJEITADA"), ("302", "REJEITADA"), ("999", "INCONCLUSIVA"),
    ("1001", "INCONCLUSIVA"),
])
def test_retorno_rejeicao_e_duplicidade_nao_autorizam(documento_sintetico, codigo, esperado):
    from app.models.fiscal import EmissaoFiscalDB
    from app.services import fiscal_nfe_emissao
    from app.services.fiscal_nfe_autorizacao_sp import RetornoAutorizacao

    infra, doc_id, _ = documento_sintetico
    db, _, tenant, *_ = infra
    row = db.get(DocumentoFiscalDB, doc_id)
    emissao = EmissaoFiscalDB(empresa_id=1, documento_id=doc_id, pedido_id=1,
                              ambiente="HOMOLOGACAO", status="INCONCLUSIVA")
    db.add(emissao)
    db.flush()
    retorno = RetornoAutorizacao("104", "Lote processado", codigo, "Resposta sintética",
                                  None, None, b"<retorno/>")
    resultado = fiscal_nfe_emissao._registrar(db, tenant, emissao.id, row, retorno, consulta=False)
    assert resultado["status"] == esperado and resultado["autorizado"] is False
    assert resultado["codigo_sefaz"] == codigo
    assert resultado["aviso"]
    assert infra[-1].get(f"/fiscal/infra/documentos/{doc_id}/danfe").status_code == 409


def test_destinatario_revenda_revisado_sem_alterar_total_ou_comissao(documento_sintetico):
    from app.schemas.fiscal_infra import DestinatarioFiscalInput, PrepararDocumentoInput

    infra, documento_id, _ = documento_sintetico
    db, venda, tenant, _, client = infra
    anterior = db.get(DocumentoFiscalDB, documento_id)
    venda.parceiro_id = 1
    venda.valor_parceiro = Decimal("12.00")
    db.commit()
    destinatario = DestinatarioFiscalInput(
        nome="Destinatário sintético", documento="11222333000181",
        logradouro="Rua Teste", numero="10", bairro="Centro", cidade="São Paulo",
        estado="SP", cep="01001-000", codigo_municipio="3550308",
        indicador_ie="9",
    )
    pendente = client.get(
        f"/fiscal/vendas/1/preparacao?tipo_documento=NFE&estabelecimento_id={anterior.estabelecimento_id}"
    ).json()
    assert any(p["codigo"] == "DESTINATARIO_REQUER_ESCOLHA" for p in pendente["pendencias"])
    resposta = client.post("/fiscal/vendas/1/preparacao", json={
        "tipo_documento": "NFE", "estabelecimento_id": anterior.estabelecimento_id,
        "destinatario_fiscal": destinatario.model_dump(mode="json"),
    })
    assert resposta.status_code == 200, resposta.text
    preparada = resposta.json()
    assert preparada["destinatario_fiscal"]["documento"] == "11222333000181"
    assert "DESTINATARIO_REQUER_ESCOLHA" not in {p["codigo"] for p in preparada["pendencias"]}
    criada = fiscal_documentos.preparar(db, tenant, PrepararDocumentoInput(
        pedido_id=1, estabelecimento_id=anterior.estabelecimento_id, tipo="NFE",
        idempotencia="documento-revenda-sintetico-0002",
        referencia_preparacao=preparada["referencia_preparacao"],
        destinatario_fiscal=destinatario,
    ))
    salva = db.get(DocumentoFiscalDB, criada["id"])
    assert salva.snapshot["venda"]["destinatario_fiscal"]["documento"] == "11222333000181"
    assert venda.total_final == Decimal("90.00") and venda.valor_parceiro == Decimal("12.00")


def test_revisao_instalacao_persistida_sem_presumir_tributacao(infra):
    from app.schemas.fiscal_infra import PrepararDocumentoInput, RevisaoItemServicoInput
    from app.services import fiscal_infra as service_infra, fiscal_service

    db, venda, tenant, _, _ = infra
    pendente = fiscal_service.preparar_venda(db, 1, "NFE", tenant)
    assert [item.item_id for item in pendente.itens_fora_escopo_detalhes] == [2]
    assert any(p.codigo == "CLASSIFICACAO_INSTALACAO_PENDENTE" for p in pendente.pendencias)
    revisao = RevisaoItemServicoInput(
        item_id=2, encaminhamento="SERVICO_NFSE",
        fundamento="Encaminhado ao responsável para validar a incidência municipal.",
    )
    conferida = fiscal_service.preparar_venda(
        db, 1, "NFE", tenant, revisao_itens_servico=[revisao],
    )
    assert conferida.itens_fora_escopo == [2]
    assert conferida.itens_fora_escopo_detalhes[0].encaminhamento_revisado == "SERVICO_NFSE"
    assert not any(p.codigo == "CLASSIFICACAO_INSTALACAO_PENDENTE" for p in conferida.pendencias)
    assert conferida.total_comercial_venda == Decimal("140.00")
    assert venda.total_final == Decimal("140.00")
    estabelecimento_id = est(infra)
    estabelecimento = service_infra.estabelecimento(db, tenant, estabelecimento_id)
    revisao_atualizada = fiscal_service.preparar_venda(
        db, 1, "NFE", tenant, estabelecimento_fiscal=estabelecimento,
        revisao_itens_servico=[revisao],
    )
    criada = fiscal_documentos.preparar(db, tenant, PrepararDocumentoInput(
        pedido_id=1, estabelecimento_id=estabelecimento_id, tipo="NFE",
        idempotencia="revisao-instalacao-sintetica-0001",
        referencia_preparacao=revisao_atualizada.referencia_preparacao,
        revisao_itens_servico=[revisao],
    ))
    snapshot = db.get(DocumentoFiscalDB, criada["id"]).snapshot["venda"]
    assert snapshot["revisao_itens_servico"][0]["encaminhamento"] == "SERVICO_NFSE"
    assert snapshot["itens_fora_escopo"] == [2]
    assert snapshot["total_comercial_venda"] == "140.00"


def test_rateio_agrofoods_concilia_snapshot_xml_e_preserva_venda(documento_sintetico, monkeypatch):
    from copy import deepcopy
    from lxml import etree
    from app.models.pedido import PedidoDB, PedidoItemDB
    from app.schemas.fiscal_infra import (
        ComposicaoFiscalInput, GerarXmlNfeInput, ItemXmlNfeRevisado,
        PrepararDocumentoInput, RevisaoItemServicoInput, TributacaoItemRevisada,
    )
    from app.services import fiscal_nfe_geracao
    from app.services.fiscal_nfe_xml_homologacao import gerar_xml_ficticio_nao_assinado

    infra, _, _ = documento_sintetico
    db, _, tenant, _, client = infra
    from app.models.cliente import ClienteDB
    db.get(ClienteDB, 1).nome = "AGROFOODS BRASIL ALIMENTO S/A — DADOS SINTÉTICOS"
    venda = PedidoDB(
        id=28, empresa_id=1, numero="AGROFOODS-28-TESTE", cliente_id=1,
        status="ABERTO", total=1796.05, desconto=173.54, total_final=1622.51,
        valor_parceiro=649.00, total_cliente_final=2271.51,
        perfil_comercial="REVENDA",
    )
    venda.itens = [
        PedidoItemDB(
            id=75, empresa_id=1, tipo_item="PRODUTO", produto_id=1,
            descricao="Persiana AGROFOODS item 75 — ensaio", unidade="M²",
            quantidade=3, area=7.8000, preco_unitario=120.08, desconto=0, subtotal=936.62,
        ),
        PedidoItemDB(
            id=76, empresa_id=1, tipo_item="PRODUTO", produto_id=1,
            descricao="Persiana AGROFOODS item 76 — ensaio", unidade="M²",
            quantidade=1, area=2.5584, preco_unitario=120.08, desconto=0, subtotal=307.21,
        ),
        PedidoItemDB(
            id=77, empresa_id=1, tipo_item="PRODUTO", produto_id=1,
            descricao="Persiana AGROFOODS item 77 — ensaio", unidade="M²",
            quantidade=1, area=2.5168, preco_unitario=120.08, desconto=0, subtotal=302.22,
        ),
        PedidoItemDB(
            id=78, empresa_id=1, tipo_item="SERVICO", servico_id=1,
            descricao="Instalação AGROFOODS — ensaio", unidade="UN",
            quantidade=1, preco_unitario=250, desconto=0, subtotal=250,
        ),
    ]
    db.add(venda)
    db.flush()
    comercial_original = (
        Decimal(venda.total_final), Decimal(venda.valor_parceiro),
        Decimal(venda.total_cliente_final),
        *(
            (Decimal(item.quantidade), item.unidade, Decimal(item.area),
             Decimal(item.preco_unitario), Decimal(item.subtotal))
            for item in venda.itens
        ),
    )
    est_fiscal = db.query(EstabelecimentoFiscalDB).one()
    revisao_servico = RevisaoItemServicoInput(
        item_id=78, encaminhamento="MERCADORIA_NFE",
        fundamento="Composição classificada e aprovada em ensaio local.",
    )
    composicao = ComposicaoFiscalInput(
        incluir_comissao_revenda=True, itens_servico_para_rateio=[78],
        ratear_desconto_venda=True,
        confirmacao_responsavel_fiscal=True, confirmacao_sem_nfse=True,
        fundamento="Composição fiscal sintética aprovada para testar o rateio e o desconto.",
    )
    from app.services import fiscal_service
    sem_desconto_rateado = fiscal_service.preparar_venda(
        db, 28, "NFE", tenant, estabelecimento_fiscal=est_fiscal,
        revisao_itens_servico=[revisao_servico],
        composicao_fiscal=composicao.model_copy(update={"ratear_desconto_venda": False}),
    )
    assert Decimal(sem_desconto_rateado.total_fiscal_nfe) == Decimal("2445.05")
    assert any(p.codigo == "TOTAIS_REQUEREM_CONCILIACAO" for p in sem_desconto_rateado.pendencias)
    payload = {
        "tipo_documento": "NFE", "estabelecimento_id": est_fiscal.id,
        "revisao_itens_servico": [revisao_servico.model_dump(mode="json")],
        "composicao_fiscal": composicao.model_dump(mode="json"),
    }
    response = client.post("/fiscal/vendas/28/preparacao", json=payload)
    assert response.status_code == 200, response.text
    preparacao = response.json()
    assert preparacao["itens_fora_escopo"] == []
    assert Decimal(preparacao["total_comercial_venda"]) == Decimal("1622.51")
    assert Decimal(preparacao["total_comercial_itens_selecionados"]) == Decimal("1546.05")
    assert Decimal(preparacao["total_fiscal_nfe"]) == Decimal("2271.51")
    assert preparacao["composicao_fiscal"]["aprovacao"] == {"usuario_id": 1, "papel": "OWNER"}
    assert preparacao["composicao_fiscal"]["total_rateado"] == "899.00"
    assert preparacao["composicao_fiscal"]["desconto_venda_rateado"] == "173.54"
    assert preparacao["itens_fora_escopo_detalhes"][0]["incorporado_em_nfe"] is True
    assert [Decimal(item["subtotal_comercial"]) for item in preparacao["itens"]] == [
        Decimal("936.62"), Decimal("307.21"), Decimal("302.22"),
    ]
    assert [Decimal(item["area"]) for item in preparacao["itens"]] == [
        Decimal("7.8000"), Decimal("2.5584"), Decimal("2.5168"),
    ]
    assert [Decimal(item["quantidade"]) for item in preparacao["itens"]] == [
        Decimal("3.0000"), Decimal("1.0000"), Decimal("1.0000"),
    ]
    assert [Decimal(item["quantidade_fiscal"]) for item in preparacao["itens"]] == [
        Decimal("7.8000"), Decimal("2.5584"), Decimal("2.5168"),
    ]
    assert [item["unidade"] for item in preparacao["itens"]] == ["M²", "M²", "M²"]
    assert [item["unidade_fiscal"] for item in preparacao["itens"]] == ["M2", "M2", "M2"]
    assert [Decimal(item["preco_unitario"]) for item in preparacao["itens"]] == [
        Decimal("120.0800"), Decimal("120.0800"), Decimal("120.0800"),
    ]
    assert [
        (Decimal(item["area"]) * Decimal("120.08")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP,
        )
        for item in preparacao["itens"]
    ] == [Decimal(item["subtotal_comercial"]) for item in preparacao["itens"]]
    assert sum((Decimal(item["desconto_fiscal"]) for item in preparacao["itens"]), Decimal("0")) == Decimal("173.54")
    assert sum((Decimal(item["subtotal_fiscal"]) for item in preparacao["itens"]), Decimal("0")) == Decimal("2271.51")

    doc = fiscal_documentos.preparar(db, tenant, PrepararDocumentoInput(
        pedido_id=28, estabelecimento_id=est_fiscal.id, tipo="NFE",
        idempotencia="agrofoods-rateio-local-0001",
        referencia_preparacao=preparacao["referencia_preparacao"],
        revisao_itens_servico=[revisao_servico], composicao_fiscal=composicao,
    ))
    snapshot = db.get(DocumentoFiscalDB, doc["id"]).snapshot["venda"]
    assert snapshot["composicao_fiscal"]["itens_servico_incorporados"] == [78]
    assert snapshot["itens"][0]["subtotal_comercial"] == "936.62"
    assert snapshot["itens"][0]["desconto_fiscal"] == preparacao["itens"][0]["desconto_fiscal"]
    assert db.get(DocumentoFiscalDB, doc["id"]).snapshot["venda"]["composicao_fiscal"]["aprovacao"]["usuario_id"] == 1
    with pytest.raises(ValueError, match="simultaneamente em NF-e e NFS-e"):
        fiscal_service.preparar_venda(
            db, 28, "NFSE", tenant, estabelecimento_fiscal=est_fiscal,
        )

    raiz = fiscal_crypto.ler_xml(gerar_xml_ficticio_nao_assinado(
        quantidade="1.0000", preco_unitario="100.0000", subtotal="100.00"))
    ns = {"n": fiscal_crypto.NFE_NS}
    tag = lambda nome: f"{{{fiscal_crypto.NFE_NS}}}{nome}"
    info = raiz.find(".//n:infNFe", ns)
    primeiro_det = info.find("n:det", ns)
    total_node = info.find("n:total", ns)
    itens_xml = []
    quantidades_tributaveis = ["7.8000", "2.5584", "2.5168"]
    for posicao, item in enumerate(preparacao["itens"], 1):
        det = primeiro_det if posicao == 1 else deepcopy(primeiro_det)
        if posicao > 1:
            info.insert(info.index(total_node), det)
        det.set("nItem", str(posicao))
        produto = det.find("n:prod", ns)
        produto.find("n:xProd", ns).text = item["descricao"]
        produto.find("n:NCM", ns).text = "01012100"
        grupo_icms = det.find("n:imposto/n:ICMS", ns)
        grupo_icms.remove(grupo_icms[0])
        icms00 = etree.SubElement(grupo_icms, tag("ICMS00"))
        for nome, valor in (
            ("orig", "0"), ("CST", "00"), ("modBC", "3"),
            ("vBC", item["valor_bruto_fiscal"]), ("pICMS", "0.0000"), ("vICMS", "0.00"),
        ):
            etree.SubElement(icms00, tag(nome)).text = str(valor)
        quantidade_tributavel = Decimal(quantidades_tributaveis[posicao - 1])
        valor_unitario_tributavel = (
            Decimal(item["valor_bruto_fiscal"]) / quantidade_tributavel
        ).quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_UP)
        itens_xml.append(ItemXmlNfeRevisado(
            item_id=item["item_id"], cfop="5102", cst_csosn="00", origem="0",
            gtin="SEM GTIN", gtin_tributavel="SEM GTIN", unidade_tributavel="M2",
            quantidade_tributavel=quantidades_tributaveis[posicao - 1],
            valor_unitario_tributavel=str(valor_unitario_tributavel),
            imposto_xml=etree.tostring(det.find("n:imposto", ns), encoding="unicode"),
        ))
    total = raiz.find(".//n:ICMSTot", ns)
    valor_bruto_total = sum(
        (Decimal(item["valor_bruto_fiscal"]) for item in preparacao["itens"]), Decimal("0"),
    )
    desconto_total = sum(
        (Decimal(item["desconto_fiscal"]) for item in preparacao["itens"]), Decimal("0"),
    )
    total.find("n:vProd", ns).text = f"{valor_bruto_total:.2f}"
    total.find("n:vDesc", ns).text = f"{desconto_total:.2f}"
    total.find("n:vNF", ns).text = "2271.51"
    raiz.find(".//n:pag/n:detPag/n:vPag", ns).text = "2271.51"
    dados = GerarXmlNfeInput(
        revisao_fiscal_confirmada=True, fundamento_revisao="Revisão fiscal sintética para teste local.",
        codigo_municipio_destinatario="3550308", indicador_ie_destinatario="9",
        tipo_operacao="1", destino_operacao="1", finalidade="1", consumidor_final="1",
        presenca="1", formato_danfe="1", modalidade_frete="9",
        itens=itens_xml,
        total_xml=etree.tostring(raiz.find(".//n:total", ns), encoding="unicode"),
        pagamento_xml=etree.tostring(raiz.find(".//n:pag", ns), encoding="unicode"),
    )
    monkeypatch.setattr(fiscal_nfe_geracao, "validar_xsd", lambda *_args, **_kwargs: "a" * 64)
    monkeypatch.setattr(fiscal_documentos, "validar_xsd", lambda *_args, **_kwargs: "a" * 64)
    rascunho = fiscal_nfe_geracao.gerar_xml(db, tenant, doc["id"], dados)
    xml = fiscal_crypto.ler_xml(rascunho["xml"].encode())
    produtos_xml = xml.findall(".//n:det/n:prod", ns)
    assert len(produtos_xml) == 3
    for produto, item, quantidade_tributavel in zip(
        produtos_xml, preparacao["itens"], quantidades_tributaveis,
    ):
        bruto = Decimal(produto.findtext("n:vProd", namespaces=ns))
        assert produto.findtext("n:uCom", namespaces=ns) == "M2"
        assert Decimal(produto.findtext("n:qCom", namespaces=ns)) == Decimal(item["area"])
        assert Decimal(produto.findtext("n:vUnCom", namespaces=ns)) == Decimal(item["preco_unitario_fiscal"])
        assert produto.findtext("n:uTrib", namespaces=ns) == "M2"
        assert Decimal(produto.findtext("n:qTrib", namespaces=ns)) == Decimal(quantidade_tributavel)
        assert (
            Decimal(produto.findtext("n:qCom", namespaces=ns))
            * Decimal(produto.findtext("n:vUnCom", namespaces=ns))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) == bruto
        assert (
            Decimal(produto.findtext("n:qTrib", namespaces=ns))
            * Decimal(produto.findtext("n:vUnTrib", namespaces=ns))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) == bruto
    assert xml.findtext(".//n:total/n:ICMSTot/n:vProd", namespaces=ns) == "2445.05"
    assert xml.findtext(".//n:total/n:ICMSTot/n:vDesc", namespaces=ns) == "173.54"
    assert xml.findtext(".//n:total/n:ICMSTot/n:vNF", namespaces=ns) == "2271.51"
    xml_area_invalida = deepcopy(xml)
    primeiro_produto = xml_area_invalida.find(".//n:det/n:prod", ns)
    primeiro_produto.find("n:qTrib", ns).text = "7.7000"
    primeiro_bruto = Decimal(primeiro_produto.findtext("n:vProd", namespaces=ns))
    primeiro_produto.find("n:vUnTrib", ns).text = str(
        (primeiro_bruto / Decimal("7.7000")).quantize(
            Decimal("0.0000000001"), rounding=ROUND_HALF_UP,
        ),
    )
    texto_area_invalida = etree.tostring(xml_area_invalida, encoding="unicode")
    revisao_area_invalida = revisao_xml(texto_area_invalida).model_copy(update={
        "tributacao_itens": [
            TributacaoItemRevisada(
                item_id=item["item_id"], cfop="5102", cst_csosn="00", origem="0",
            )
            for item in preparacao["itens"]
        ],
    })
    with pytest.raises(ValueError, match="Quantidade tributável M2 diverge da área"):
        fiscal_documentos.validar(db, tenant, doc["id"], revisao_area_invalida)
    revisao_xml_rateada = revisao_xml(rascunho["xml"]).model_copy(update={
        "tributacao_itens": [
            TributacaoItemRevisada(
                item_id=item["item_id"], cfop="5102", cst_csosn="00", origem="0",
            )
            for item in preparacao["itens"]
        ],
    })
    assert fiscal_documentos.validar(
        db, tenant, doc["id"], revisao_xml_rateada,
    )["status"] == "VALIDADO"
    assert (
        Decimal(venda.total_final), Decimal(venda.valor_parceiro),
        Decimal(venda.total_cliente_final),
        *(
            (Decimal(item.quantidade), item.unidade, Decimal(item.area),
             Decimal(item.preco_unitario), Decimal(item.subtotal))
            for item in venda.itens
        ),
    ) == comercial_original


def test_rateio_fiscal_exige_aprovacao_e_revisao_da_instalacao(infra):
    from app.schemas.fiscal_infra import ComposicaoFiscalInput, RevisaoItemServicoInput
    from app.services import fiscal_service

    db, _, tenant, _, _ = infra
    composicao = ComposicaoFiscalInput(
        incluir_comissao_revenda=False, itens_servico_para_rateio=[2],
        confirmacao_responsavel_fiscal=True, confirmacao_sem_nfse=True,
        fundamento="Aprovação explícita para ensaio fiscal local.",
    )
    revisao = RevisaoItemServicoInput(
        item_id=2, encaminhamento="SERVICO_NFSE",
        fundamento="Serviço permanece fora da NF-e para este ensaio.",
    )
    with pytest.raises(ValueError, match="mercadoria em NF-e"):
        fiscal_service.preparar_venda(
            db, 1, "NFE", tenant, composicao_fiscal=composicao,
            revisao_itens_servico=[revisao],
        )
    with pytest.raises(PermissionError, match="OWNER/ADMIN"):
        fiscal_service.preparar_venda(
            db, 1, "NFE", TenantContext(empresa_id=1, user_id=2),
            composicao_fiscal=composicao,
            revisao_itens_servico=[revisao.model_copy(update={"encaminhamento": "MERCADORIA_NFE"})],
        )


@pytest.mark.parametrize(("item", "esperado"), [
    ({"desconto": "0.00", "desconto_fiscal": None}, "0.00"),
    ({"desconto": "10.25", "desconto_fiscal": None}, "10.25"),
    ({"desconto": "10.25"}, "10.25"),
    ({"desconto": "10.25", "desconto_fiscal": "0.00"}, "0.00"),
    ({"desconto": "10.25", "desconto_fiscal": Decimal("12.50")}, "12.50"),
    ({"desconto": "10.25", "desconto_fiscal": Decimal("0.00")}, "0.00"),
])
def test_desconto_fiscal_opcional_na_geracao_e_validacao(item, esperado):
    assert fiscal_documentos._desconto_fiscal_item(item) == Decimal(esperado)


def test_rateio_centavos_tem_desempate_deterministico():
    from app.services import fiscal_service

    valores = [
        {"item_id": 2, "subtotal_comercial": Decimal("1.00")},
        {"item_id": 1, "subtotal_comercial": Decimal("1.00")},
    ]
    assert fiscal_service._ratear_centavos(Decimal("0.01"), valores) == {
        2: Decimal("0.00"), 1: Decimal("0.01"),
    }


def test_reemissao_restrita_a_rejeicao_corrigivel(documento_sintetico):
    from app.models.fiscal import EmissaoFiscalDB
    from app.schemas.fiscal_infra import PrepararDocumentoInput

    infra, documento_id, _ = documento_sintetico
    db, _, tenant, *_ = infra
    anterior = db.get(DocumentoFiscalDB, documento_id)
    anterior.status = "ASSINADO"
    db.add(EmissaoFiscalDB(
        empresa_id=anterior.empresa_id, documento_id=anterior.id,
        pedido_id=anterior.pedido_id, ambiente=anterior.ambiente,
        status="REJEITADA", codigo_sefaz="297", resposta_xml=b"<retorno/>",
    ))
    db.commit()
    nova = fiscal_documentos.preparar(db, tenant, PrepararDocumentoInput(
        pedido_id=anterior.pedido_id, estabelecimento_id=anterior.estabelecimento_id,
        tipo="NFE", idempotencia="reemissao-corrigivel-sintetica-0002",
        referencia_preparacao=anterior.snapshot["venda"]["referencia_preparacao"],
        reemitir_documento_id=anterior.id,
        fundamento_reemissao="Assinatura revisada e causa técnica corrigida para o novo envio.",
    ))
    assert nova["reemitido_de_documento_id"] == anterior.id
    salva = db.get(DocumentoFiscalDB, nova["id"])
    assert salva.snapshot["reemissao"]["documento_anterior_id"] == anterior.id
    with pytest.raises(ValueError, match="Já existe documento de reemissão"):
        fiscal_documentos.preparar(db, tenant, PrepararDocumentoInput(
            pedido_id=anterior.pedido_id, estabelecimento_id=anterior.estabelecimento_id,
            tipo="NFE", idempotencia="reemissao-corrigivel-sintetica-0003",
            referencia_preparacao=anterior.snapshot["venda"]["referencia_preparacao"],
            reemitir_documento_id=anterior.id,
            fundamento_reemissao="Uma segunda reemissão duplicada deve permanecer bloqueada.",
        ))


def test_certificado_kms_nao_serve_estabelecimento_de_outro_cnpj(infra, monkeypatch):
    from types import SimpleNamespace
    from app.services import fiscal_cofre_a1_repository, fiscal_importacao_a1_empresa

    db, _, tenant, _, _ = infra
    monkeypatch.setattr(fiscal_importacao_a1_empresa, "importacao_empresa_disponivel", lambda _: True)
    monkeypatch.setattr(
        fiscal_cofre_a1_repository, "consultar_envelope_interno",
        lambda *_: pytest.fail("Não deve abrir certificado de outro CNPJ"),
    )
    with pytest.raises(ValueError, match="CNPJ"):
        fiscal_infra.abrir_certificado_kms_empresa(db, tenant, SimpleNamespace(empresa_id=1, cnpj="00000000000000"))


@pytest.mark.parametrize("antigo,novo", [
    ("<tpAmb>2</tpAmb>", "<tpAmb>1</tpAmb>"),
    ("<vNF>90</vNF>", "<vNF>91</vNF>"),
    ("<NCM>01012100</NCM>", "<NCM>99999999</NCM>"),
    ("<qCom>1</qCom>", "<qCom>2</qCom>"),
    ("<qTrib>1</qTrib>", "<qTrib>2</qTrib>"),
    ("<vUnTrib>100</vUnTrib>", "<vUnTrib>99</vUnTrib>"),
    ("<qTrib>1</qTrib>", ""),
    ("<vUnTrib>100</vUnTrib>", ""),
    ("<uTrib>UN</uTrib>", ""),
    ("<CFOP>5102</CFOP>", "<CFOP>6102</CFOP>"),
    ("<vDesc>10</vDesc>", "<vDesc>0</vDesc>"),
    ("<vProd>100.00</vProd>", "<vProd>500.00</vProd>"),
    ("<cNF>12345678</cNF>", "<cNF>87654321</cNF>"),
    ("<dest><CNPJ>11222333000181", "<dest><CNPJ>00000000000000"),
])
def test_xml_divergente_nao_reserva_numero(documento_sintetico, antigo, novo):
    infra, doc_id, xml = documento_sintetico
    db, _, tenant, *_ = infra
    with patch("app.services.fiscal_documentos.validar_xsd", return_value="a" * 64):
        with pytest.raises(ValueError):
            fiscal_documentos.validar(db, tenant, doc_id, revisao_xml(xml.replace(antigo, novo)))
    assert db.query(NumeracaoFiscalDB).one().proximo_numero == 1
    assert db.query(DocumentoFiscalDB).one().status == "PREPARADO"


def test_ncm_tabela_nova_exige_revisar_classificacao_alterada(infra):
    db, _, tenant, *_ = infra
    version = fiscal_ncm.importar_tabela(db, tenant, tabela())
    fiscal_ncm.aprovar(db, tenant, 1, AprovarNcmInput(
        versao_id=version["id"], codigo="01012100", caracteristicas=specs(), origem="TESTE",
        justificativa="Fundamento sintético para ensaio"))
    fiscal_ncm.importar_tabela(db, tenant, tabela(descricao="Nomenclatura alterada", versao="Versão de teste 2"))
    assert fiscal_ncm.ncm_aprovado(db, tenant.empresa_id, db.get(ProdutoDB, 1)) is None
    assert fiscal_ncm.classificar(db, tenant, 1, specs())["situacao"] != "VALIDADO"


def test_diagnostico_wsdl_somente_get():
    import ssl
    from unittest.mock import Mock
    from app.services import fiscal_nfe_autorizacao_sp as servico
    contexto = ssl.create_default_context()
    autorizacao = Mock()
    autorizacao.getresponse.return_value.status = 200
    autorizacao.getresponse.return_value.read.return_value = (
        '<definitions xmlns="http://schemas.xmlsoap.org/wsdl/" '
        'xmlns:s="http://schemas.xmlsoap.org/wsdl/soap12/">'
        f'<s:operation soapAction="{servico._WSDL}/nfeAutorizacaoLote"/>'
        '</definitions>'
    ).encode()
    consulta = Mock()
    consulta.getresponse.return_value.status = 403
    with patch.object(servico, "HTTPSConnection", side_effect=[autorizacao, consulta]) as conexao:
        resultado = servico.diagnosticar_wsdl_homologacao_sp(contexto)
        assert conexao.call_count == 2
    autorizacao.request.assert_called_once_with("GET", servico._PATH + "?WSDL")
    consulta.request.assert_called_once_with("GET", servico._PATH_CONSULTA + "?WSDL")
    assert resultado["autorizacao"]["soap12_acao"] is True
    assert resultado["consulta"]["http"] == 403
    consulta.getresponse.return_value.read.assert_not_called()
    autorizacao.close.assert_called_once()
    consulta.close.assert_called_once()
    contexto.check_hostname = False
    with patch.object(servico, "HTTPSConnection") as conexao:
        with pytest.raises(ValueError):
            servico.diagnosticar_wsdl_homologacao_sp(contexto)
        conexao.assert_not_called()


def test_sefaz_prepara_consulta_mas_nao_transmite():
    from app.services.fiscal_sefaz import DestinoSefaz, TransporteSefazBloqueado, consultar_protocolo_xml
    xml = consultar_protocolo_xml("1" * 44, "HOMOLOGACAO")
    assert b"<tpAmb>2</tpAmb>" in xml
    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        TransporteSefazBloqueado().transmitir(xml)
    with pytest.raises(ValueError):
        DestinoSefaz("SP", "PRODUCAO", "http://inseguro.example", "https://example.com")



def test_safeweb_auto_revogacao(a1, monkeypatch):
    from app.services import fiscal_lcr

    pfx, leaf, root_key, root, path = a1

    crl_valida = x509.load_pem_x509_crl(path.read_bytes())

    monkeypatch.setattr(
        fiscal_lcr,
        "preparar_cadeia_safeweb",
        lambda: (root, [], [crl_valida]),
    )

    fiscal_crypto._validar_cadeia_safeweb(leaf)

    now = datetime.now(timezone.utc)

    revogado = (
        x509.RevokedCertificateBuilder()
        .serial_number(leaf.serial_number)
        .revocation_date(now - timedelta(minutes=1))
        .build()
    )

    crl_revogada = (
        x509.CertificateRevocationListBuilder()
        .issuer_name(root.subject)
        .last_update(now - timedelta(hours=1))
        .next_update(now + timedelta(hours=1))
        .add_revoked_certificate(revogado)
        .sign(root_key, hashes.SHA256())
    )

    monkeypatch.setattr(
        fiscal_lcr,
        "preparar_cadeia_safeweb",
        lambda: (root, [], [crl_revogada]),
    )

    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        fiscal_crypto._validar_cadeia_safeweb(leaf)

    monkeypatch.setattr(
        fiscal_lcr,
        "preparar_cadeia_safeweb",
        lambda: (root, [], []),
    )

    with pytest.raises(fiscal_crypto.InfraFiscalIndisponivel):
        fiscal_crypto._validar_cadeia_safeweb(leaf)


@pytest.mark.parametrize("codigo,central_codigo,divergente", [
    (None, "3550308", False),
    ("3550308", "3550308", False),
    ("3509502", "3550308", True),
])
def test_sincronizacao_municipio_central(infra, codigo, central_codigo, divergente):
    from copy import deepcopy

    db, _, tenant, _, client = infra
    ident = est(infra)
    row = fiscal_infra.estabelecimento(db, tenant, ident)

    cfg = deepcopy(row.configuracao)
    cfg["endereco"].update({
        "uf": "SP",
        "cidade": "Sao Paulo",
        "cep": "01001000",
        "codigo_municipio": codigo,
    })
    row.configuracao = cfg
    db.commit()

    original = deepcopy(row.configuracao)
    central = deepcopy(original)
    central["endereco"]["codigo_municipio"] = central_codigo

    dados = {
        "empresa_id": row.empresa_id,
        "estabelecimento_id": ident,
        "cnpj": row.cnpj,
        "configuracao": central,
    }

    rota = f"/fiscal/infra/estabelecimentos/{ident}/sincronizar-municipio"

    with patch("app.services.fiscal_infra.preparar_estabelecimento_central", return_value=dados):
        resposta = client.post(rota)

        if divergente:
            assert resposta.status_code in (400, 409, 422)
            db.refresh(row)
            assert row.configuracao == original
        else:
            assert resposta.status_code == 200, resposta.text
            esperado = deepcopy(original)
            esperado["endereco"]["codigo_municipio"] = central_codigo
            db.refresh(row)
            assert row.configuracao == esperado
            assert client.post(rota).status_code == 200
            db.refresh(row)
            assert row.configuracao == esperado


def test_sincronizacao_municipio_bloqueia_outra_empresa(infra):
    db, _, tenant, _, _ = infra
    ident = est(infra)
    with pytest.raises(PermissionError):
        fiscal_infra.sincronizar_municipio_central(
            db, TenantContext(empresa_id=2, user_id=1), ident
        )


@pytest.mark.parametrize("original,esperado", [
    ("ESTOR TÊXTIL SCREEN 3% — TESTE FISCAL", "ESTOR TÊXTIL SCREEN 3% - TESTE FISCAL"),
    ("  A\u00a0– B\n", "A - B"),
    ("Descrição congelada da venda", "Descrição congelada da venda"),
    ("A", "A"),
])
def test_descricao_xml_tipografia(original, esperado):
    assert fiscal_documentos.descricao_xml(original) == esperado


@pytest.mark.parametrize("original", [None, "", "X" * 121, "Produto 😀"])
def test_descricao_xml_incompativel_bloqueia_sem_truncar(original):
    with pytest.raises(ValueError):
        fiscal_documentos.descricao_xml(original)



@pytest.mark.parametrize("codigo", ["217", "999", "1001"])
def test_cstat_tres_quatro_digitos(codigo):
    from app.services.fiscal_nfe_autorizacao_sp import interpretar_retorno, interpretar_consulta
    chave = "35" + "1" * 42
    ns = fiscal_crypto.NFE_NS
    envelope = 'http://www.w3.org/2003/05/soap-envelope'
    def soap(conteudo):
        return f'<Envelope xmlns="{envelope}"><Body>{conteudo}</Body></Envelope>'.encode()
    lote = soap(f'<retEnviNFe xmlns="{ns}"><tpAmb>2</tpAmb><cStat>{codigo}</cStat><xMotivo>Teste</xMotivo></retEnviNFe>')
    nota = soap(f'<retEnviNFe xmlns="{ns}"><tpAmb>2</tpAmb><cStat>104</cStat><xMotivo>Lote</xMotivo><protNFe><infProt><tpAmb>2</tpAmb><chNFe>{chave}</chNFe><cStat>{codigo}</cStat><xMotivo>Teste</xMotivo></infProt></protNFe></retEnviNFe>')
    consulta = soap(f'<retConsSitNFe xmlns="{ns}"><tpAmb>2</tpAmb><chNFe>{chave}</chNFe><cStat>{codigo}</cStat><xMotivo>Teste</xMotivo></retConsSitNFe>')
    assert interpretar_retorno(lote, chave).status_lote == codigo
    assert interpretar_retorno(nota, chave).status_nfe == codigo
    assert not interpretar_retorno(nota, chave).autorizada
    assert interpretar_consulta(consulta, chave).status == codigo
    assert not interpretar_consulta(consulta, chave).autorizada


def test_autorizacao_fault_sem_expor_payload():
    from app.services.fiscal_nfe_autorizacao_sp import interpretar_retorno, RetornoAutorizacaoInconclusivo
    resposta = b'<Envelope xmlns="http://www.w3.org/2003/05/soap-envelope"><Body><Fault><Reason><Text>DADO-NAO-LOGAR</Text></Reason></Fault></Body></Envelope>'
    with pytest.raises(RetornoAutorizacaoInconclusivo, match="Falha SOAP na autorizacao") as exc:
        interpretar_retorno(resposta, "35" + "1" * 42)
    assert "DADO-NAO-LOGAR" not in str(exc.value)


def test_autorizacao_diagnostico_http_sem_rede(monkeypatch, caplog):
    import ssl
    from app.services import fiscal_nfe_autorizacao_sp as cliente
    monkeypatch.setattr(cliente, "_montar_requisicao", lambda *_, **kwargs: (b"XML-SIGILOSO-TESTE", "35" + "1" * 42))
    class Resposta:
        status = 500
    class Conexao:
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self): return Resposta()
        def close(self): pass
    monkeypatch.setattr(cliente, "HTTPSConnection", Conexao)
    with pytest.raises(cliente.RetornoAutorizacaoInconclusivo):
        cliente.autorizar_homologacao_sp(b"", "1", ssl.create_default_context())
    assert "SEFAZ_AUTORIZACAO_DIAGNOSTICO" in caplog.text
    assert "http=500" in caplog.text
    assert "XML-SIGILOSO-TESTE" not in caplog.text

@pytest.mark.parametrize("ambiente,chave_tipo,codigo,esperado", [
    ("2", "zeros", "297", "cStat=297 ambiente=2 chave=zeros"),
    ("2", "ausente", "215", "cStat=215 ambiente=2 chave=ausente"),
    ("2", "divergente", "100", "cStat=100 ambiente=2 chave=divergente"),
    ("1", "igual", "100", "cStat=100 ambiente=1 chave=igual"),
    ("SIGILO", "invalida", "SIGILO", "cStat=invalido ambiente=ausente/invalido chave=invalida"),
])
def test_protocolo_divergente_diagnostico_sem_relaxar_validacao(ambiente, chave_tipo, codigo, esperado):
    from app.services.fiscal_nfe_autorizacao_sp import interpretar_retorno, RetornoAutorizacaoInconclusivo
    chave = "35" + "1" * 42
    chaves = {"zeros": "0" * 44, "ausente": None, "divergente": "35" + "2" * 42,
              "igual": chave, "invalida": "SIGILO"}
    retorno = chaves[chave_tipo]
    tag = "" if retorno is None else f"<chNFe>{retorno}</chNFe>"
    ns = fiscal_crypto.NFE_NS
    resposta = (f'<Envelope xmlns="http://www.w3.org/2003/05/soap-envelope"><Body>'
                f'<retEnviNFe xmlns="{ns}"><tpAmb>2</tpAmb><cStat>104</cStat><xMotivo>Lote</xMotivo>'
                f'<protNFe><infProt><tpAmb>{ambiente}</tpAmb>{tag}<cStat>{codigo}</cStat>'
                f'<xMotivo>SIGILO</xMotivo><nProt>135261000000001</nProt>'
                '</infProt></protNFe></retEnviNFe></Body></Envelope>').encode()
    with pytest.raises(RetornoAutorizacaoInconclusivo) as exc:
        interpretar_retorno(resposta, chave)
    mensagem = str(exc.value)
    assert esperado in mensagem
    assert chave not in mensagem and "SIGILO" not in mensagem
    if retorno:
        assert retorno not in mensagem



@pytest.mark.parametrize("caso", ["ok", "chave_errada", "lote", "protocolo", "consulta_errada", "producao"])
def test_reconciliar_391_sem_retransmitir(documento_sintetico, monkeypatch, caso):
    from app.models.fiscal import EmissaoFiscalDB
    from app.services import fiscal_nfe_emissao as svc
    from app.services.fiscal_nfe_autorizacao_sp import interpretar_consulta, RetornoConsulta

    infra, doc_id, _ = documento_sintetico
    db, _, tenant, *_ = infra
    row = db.get(DocumentoFiscalDB, doc_id)
    row.status = "ASSINADO"
    row.chave = "35" + "1" * 42
    chave = row.chave
    chave_retorno = "35" + "2" * 42 if caso == "chave_errada" else chave
    status_lote = "391" if caso == "lote" else "104"
    protocolo = "<nProt>135261000000001</nProt>" if caso == "protocolo" else ""
    resposta = f'''<Envelope xmlns="http://www.w3.org/2003/05/soap-envelope"><Body>
      <retEnviNFe xmlns="{fiscal_crypto.NFE_NS}"><tpAmb>2</tpAmb><cStat>{status_lote}</cStat>
      <xMotivo>Retorno de teste</xMotivo><protNFe><infProt><tpAmb>2</tpAmb>
      <chNFe>{chave_retorno}</chNFe><cStat>391</cStat><xMotivo>Pagamento</xMotivo>{protocolo}
      </infProt></protNFe></retEnviNFe></Body></Envelope>'''.encode()
    emissao = EmissaoFiscalDB(empresa_id=row.empresa_id, documento_id=row.id,
        pedido_id=row.pedido_id, ambiente="HOMOLOGACAO", status="INCONCLUSIVA",
        codigo_sefaz="391", resposta_xml=resposta)
    db.add(emissao)
    db.commit()
    consulta_xml = f'''<Envelope xmlns="http://www.w3.org/2003/05/soap-envelope"><Body>
      <retConsSitNFe xmlns="{fiscal_crypto.NFE_NS}"><tpAmb>2</tpAmb><cStat>217</cStat>
      <xMotivo>NF-e nao localizada</xMotivo><chNFe>{chave}</chNFe></retConsSitNFe>
      </Body></Envelope>'''.encode()
    consulta = interpretar_consulta(consulta_xml, chave)
    if caso == "consulta_errada":
        consulta = RetornoConsulta("217", "Teste", None, consulta_xml.replace(chave.encode(), b"35" + b"3" * 42))
    monkeypatch.setenv("SMARTTEC_ENV", "production" if caso == "producao" else "staging")
    monkeypatch.setattr(svc, "_preparar", lambda *a, **kw: (row, object()))
    monkeypatch.setattr(svc, "_contexto", lambda *a: object())
    with patch.object(svc, "consultar_homologacao_sp", return_value=consulta) as consultar, \
         patch.object(svc, "autorizar_homologacao_sp") as enviar:
        resultado = svc.consultar(db, tenant, doc_id)
        consultar.assert_called_once()
        enviar.assert_not_called()
    assert resultado["status"] == ("REJEITADA" if caso == "ok" else "INCONCLUSIVA")
    assert resultado["pode_reemitir"] is (caso == "ok")
    assert resultado["codigo_sefaz"] == "391" and not resultado["autorizado"]
    assert bytes(emissao.resposta_xml) == resposta
    assert db.query(EventoFiscalDB).filter_by(documento_id=doc_id, acao="REJEICAO_391_CONFIRMADA").count() == (1 if caso == "ok" else 0)
    dados = PrepararDocumentoInput(pedido_id=row.pedido_id,
        estabelecimento_id=row.estabelecimento_id, tipo="NFE", idempotencia="revisao-391-sintetica-0001",
        referencia_preparacao=row.snapshot["venda"]["referencia_preparacao"],
        reemitir_documento_id=row.id, fundamento_reemissao="Pagamento ficticio corrigido para teste de homologacao.")
    if caso == "ok":
        nova = fiscal_documentos.preparar(db, tenant, dados)
        assert nova["reemitido_de_documento_id"] == row.id
        assert nova["numero"] is None
    else:
        with pytest.raises(ValueError):
            fiscal_documentos.preparar(db, tenant, dados)


@pytest.mark.parametrize("modo_documento", [False, True])
def test_rascunho_producao_sem_reservar(documento_sintetico, a1, monkeypatch, modo_documento):
    monkeypatch.setenv("SMARTTEC_FISCAL_PRODUCAO_APROVACAO_DOCUMENTO", "1" if modo_documento else "0")
    from pathlib import Path
    from lxml import etree
    from app.schemas.fiscal_infra import GerarXmlNfeInput
    from app.services import fiscal_cofre_a1, fiscal_cofre_a1_repository, fiscal_importacao_a1_empresa
    from app.services import fiscal_nfe_emissao, fiscal_nfe_geracao
    from app.services.fiscal_nfe_autorizacao_sp import RetornoAutorizacaoInconclusivo, interpretar_consulta
    from app.services.fiscal_nfe_xml_homologacao import gerar_xml_ficticio_nao_assinado

    infra, doc_id, _ = documento_sintetico
    db, _, tenant, _, client = infra
    pasta = Path(__file__).resolve().parents[1] / "app" / "services" / "schemas" / "nfe-pl010i-v102"
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_DIR", str(pasta))
    monkeypatch.setenv("FISCAL_NFE_SCHEMA_MANIFEST_SHA256",
                       hashlib.sha256((pasta / "manifest.json").read_bytes()).hexdigest())
    raiz = fiscal_crypto.ler_xml(gerar_xml_ficticio_nao_assinado(
        quantidade="1.0000", preco_unitario="100.0000", subtotal="100.00"))
    ns = {"n": fiscal_crypto.NFE_NS}
    tag = lambda nome: f"{{{fiscal_crypto.NFE_NS}}}{nome}"
    imposto = raiz.find(".//n:imposto", ns)
    icms = imposto.find("n:ICMS", ns)
    icms.remove(icms[0])
    grupo = etree.SubElement(icms, tag("ICMS00"))
    for nome, valor in (("orig", "0"), ("CST", "00"), ("modBC", "3"), ("vBC", "100.00"),
                        ("pICMS", "0.0000"), ("vICMS", "0.00")):
        etree.SubElement(grupo, tag(nome)).text = valor
    total = raiz.find(".//n:total", ns)
    total.find("n:ICMSTot/n:vDesc", ns).text = "10.00"
    total.find("n:ICMSTot/n:vNF", ns).text = "90.00"
    pag = raiz.find(".//n:pag", ns)
    pag.find("n:detPag/n:tPag", ns).text = "17"
    pag.find("n:detPag/n:vPag", ns).text = "90.00"
    dados = GerarXmlNfeInput(
        revisao_fiscal_confirmada=True, fundamento_revisao="Revisão exclusivamente sintética da operação",
        codigo_municipio_destinatario="3550308", indicador_ie_destinatario="9",
        tipo_operacao="1", destino_operacao="1", finalidade="1", consumidor_final="1",
        presenca="1", formato_danfe="1", modalidade_frete="9",
        itens=[{"item_id": 1, "cfop": "5102", "cst_csosn": "00", "origem": "0",
                "gtin": "SEM GTIN", "gtin_tributavel": "SEM GTIN", "unidade_tributavel": "UN",
                "quantidade_tributavel": "1.0000", "valor_unitario_tributavel": "100.0000",
                "imposto_xml": etree.tostring(imposto, encoding="unicode")}],
        total_xml=etree.tostring(total, encoding="unicode"), pagamento_xml=etree.tostring(pag, encoding="unicode"),
    )
    from copy import deepcopy
    from app.models.cliente import ClienteDB
    row = db.get(DocumentoFiscalDB, doc_id)
    est_fiscal = fiscal_infra.estabelecimento(db, tenant, row.estabelecimento_id)
    cfg = deepcopy(est_fiscal.configuracao)
    cfg["documentos"]["NFE"]["ambiente"] = "PRODUCAO"
    est_fiscal.configuracao = cfg
    db.flush()
    fiscal_documentos.configurar_numeracao(db, tenant, est_fiscal.id, NumeracaoInput(
        ambiente="PRODUCAO", modelo="55", serie=1, proximo_numero=47))
    db.flush()
    nova = fiscal_documentos.preparar(db, tenant, PrepararDocumentoInput(
        pedido_id=1, estabelecimento_id=est_fiscal.id, idempotencia="rascunho-real-sintetico-0001"))
    monkeypatch.delenv("SMARTTEC_FISCAL_PRODUCAO_RASCUNHO", raising=False)
    with pytest.raises(ValueError, match="não habilitado"):
        fiscal_nfe_geracao.gerar_xml(db, tenant, nova["id"], dados)
    monkeypatch.setenv("SMARTTEC_FISCAL_PRODUCAO_RASCUNHO", "1")
    rascunho = fiscal_nfe_geracao.gerar_xml(db, tenant, nova["id"], dados)
    xml = fiscal_crypto.ler_xml(rascunho["xml"].encode())
    assert xml.findtext(".//n:ide/n:tpAmb", namespaces=ns) == "1"
    assert xml.findtext(".//n:dest/n:xNome", namespaces=ns) == db.get(ClienteDB, 1).nome
    assert rascunho["numero_sugerido"] == 47
    assert db.query(NumeracaoFiscalDB).filter_by(ambiente="PRODUCAO").one().proximo_numero == 47
    with pytest.raises(ValueError, match="permanece bloqueada"):
        fiscal_documentos.validar(db, tenant, nova["id"], revisao_xml(rascunho["xml"]))
    assert db.get(DocumentoFiscalDB, nova["id"]).numero is None
    assert db.query(NumeracaoFiscalDB).filter_by(ambiente="HOMOLOGACAO").one().proximo_numero == 1

    # O mesmo rascunho sintetico, com aprovacao explicita por hash.
    from app.services import fiscal_kms_lambda
    monkeypatch.setenv("SMARTTEC_ENV", "production")
    monkeypatch.setenv("SMARTTEC_AUTH_MODE", "authenticated")
    monkeypatch.setenv("SMARTTEC_FISCAL_PRODUCAO_VALIDACAO", "1")
    monkeypatch.setenv("SMARTTEC_FISCAL_A1_PRODUCAO_EMPRESA_ID", "1")
    monkeypatch.setattr(fiscal_kms_lambda, "lambda_configurado", lambda empresa_id: empresa_id == 1)
    monkeypatch.setenv("SMARTTEC_FISCAL_PRODUCAO_XML_SHA256", "a" * 64)
    if modo_documento:
        # Hash externo incorreto não é usado no piloto; alterações no XML do
        # último rascunho, ainda que tenham novo hash conferido, são bloqueadas.
        with pytest.raises(ValueError, match="hash autorizado"):
            fiscal_documentos.validar(db, tenant, nova["id"], revisao_xml(rascunho["xml"].replace("<ide>", "<ide> ", 1)))
        evento = db.query(EventoFiscalDB).filter_by(documento_id=nova["id"], acao="RASCUNHO_PRODUCAO_GERADO").one()
        assert evento.detalhes["xml_sha256"] == rascunho["xml_sha256"]
        assert evento.empresa_id == 1
        antigo = rascunho
        rascunho = fiscal_nfe_geracao.gerar_xml(db, tenant, nova["id"], dados)
        assert antigo["xml_sha256"] != rascunho["xml_sha256"]
        with pytest.raises(ValueError, match="hash autorizado"):
            fiscal_documentos.validar(db, tenant, nova["id"], revisao_xml(antigo["xml"]))
    else:
        with pytest.raises(ValueError, match="hash autorizado"):
            fiscal_documentos.validar(db, tenant, nova["id"], revisao_xml(rascunho["xml"]))
        monkeypatch.setenv("SMARTTEC_FISCAL_PRODUCAO_XML_SHA256", rascunho["xml_sha256"])
    with pytest.raises(ValueError, match="sem cofre legado"):
        fiscal_documentos.validar(db, tenant, nova["id"], revisao_xml(rascunho["xml"]))
    db.delete(db.query(CertificadoFiscalDB).one())
    db.flush()
    monkeypatch.setattr(fiscal_infra, "abrir_certificado_kms_empresa", lambda *_: (a1[0], "senha-sintetica"))
    resultado = fiscal_documentos.validar(db, tenant, nova["id"], revisao_xml(rascunho["xml"]))
    assert resultado["status"] == "VALIDADO" and resultado["numero"] == 47
    monkeypatch.delenv("SMARTTEC_FISCAL_PRODUCAO_VALIDACAO")
    with pytest.raises(ValueError, match="permanece bloqueada"):
        fiscal_documentos.assinar(db, tenant, nova["id"])
    monkeypatch.setenv("SMARTTEC_FISCAL_PRODUCAO_VALIDACAO", "1")
    resultado = fiscal_documentos.assinar(db, tenant, nova["id"])
    assert resultado["status"] == "ASSINADO" and not resultado["autorizado"]
    db.flush()
    assert db.query(NumeracaoFiscalDB).filter_by(ambiente="PRODUCAO").one().proximo_numero == 48
    assert db.query(NumeracaoFiscalDB).filter_by(ambiente="HOMOLOGACAO").one().proximo_numero == 1
    from app.models.fiscal import EmissaoFiscalDB
    assert db.query(EmissaoFiscalDB).count() == 0

    # Transporte de producao totalmente simulado; assinatura e XSD reais de ensaio.
    db.commit()
    row = db.get(DocumentoFiscalDB, nova["id"])
    monkeypatch.delenv("SMARTTEC_FISCAL_PRODUCAO_ENVIO", raising=False)
    monkeypatch.delenv("SMARTTEC_FISCAL_PRODUCAO_CONSULTA", raising=False)
    monkeypatch.setattr(fiscal_nfe_emissao, "_contexto_tls", lambda *_: object())
    monkeypatch.setattr(fiscal_nfe_emissao, "abrir_certificado_kms_empresa", lambda *_: (a1[0], "senha-sintetica"))
    emitir = f"/fiscal/infra/documentos/{row.id}/emitir-producao"
    consultar = f"/fiscal/infra/documentos/{row.id}/consultar-producao"
    estado_url = f"/fiscal/infra/documentos/{row.id}/emissao"
    estado = client.get(estado_url).json()
    assert estado["habilitada"] is False and estado["consulta_habilitada"] is False
    assert estado["recuperacao_habilitada"] is False
    assert estado["xml_assinado_sha256"] == hashlib.sha256(bytes(row.xml_assinado)).hexdigest()
    with patch.object(fiscal_nfe_emissao, "_autorizar_sp", side_effect=RetornoAutorizacaoInconclusivo("timeout")) as enviar:
        assert client.post(emitir).status_code == 503
        monkeypatch.setenv("SMARTTEC_FISCAL_PRODUCAO_ENVIO", "1")
        monkeypatch.setenv("SMARTTEC_FISCAL_PRODUCAO_XML_ASSINADO_SHA256", "a" * 64)
        assert client.post(emitir).status_code == 409
        digest_assinado = hashlib.sha256(bytes(row.xml_assinado)).hexdigest()
        confirmacao = {"autorizo_transmissao": True, "xml_assinado_sha256": digest_assinado}
        if modo_documento:
            assert client.get(estado_url).json()["habilitada"] is True
            assert client.post(emitir, json={**confirmacao, "xml_assinado_sha256": "b" * 64}).status_code == 409
            assert client.post(emitir, json={**confirmacao, "autorizo_transmissao": False}).status_code == 422
            evento = db.query(EventoFiscalDB).filter_by(documento_id=row.id, acao="XML_ASSINADO").one()
            assert evento.detalhes["xml_assinado_sha256"] == digest_assinado
            assert evento.detalhes["modo_aprovacao"] == "DOCUMENTO"
            detalhes = dict(evento.detalhes)
            evento.detalhes = {**detalhes, "xml_assinado_sha256": "b" * 64}
            db.commit()
            assert client.get(estado_url).json()["habilitada"] is False
            assert client.post(emitir, json=confirmacao).status_code == 409
            evento.detalhes = detalhes
            db.commit()
        else:
            assert client.get(estado_url).json()["habilitada"] is False
            monkeypatch.setenv("SMARTTEC_FISCAL_PRODUCAO_XML_ASSINADO_SHA256", digest_assinado)
        enviar.assert_not_called()
        assert client.get(estado_url).json()["habilitada"] is True
        resposta_envio = {"json": confirmacao} if modo_documento else {}
        resultado = client.post(emitir, **resposta_envio)
        assert resultado.status_code == 200, resultado.text
        assert resultado.json()["status"] == "INCONCLUSIVA"
        assert client.post(emitir, **resposta_envio).json()["status"] == "INCONCLUSIVA"
        enviar.assert_called_once()
        assert enviar.call_args.kwargs == {"tp_amb": "1"}
        assert client.post(consultar).status_code == 503
        monkeypatch.delenv("SMARTTEC_FISCAL_PRODUCAO_ENVIO")
        monkeypatch.setenv("SMARTTEC_FISCAL_PRODUCAO_CONSULTA", "1")
        estado = client.get(estado_url).json()
        assert estado["habilitada"] is False and estado["consulta_habilitada"] is True
        assert estado["recuperacao_habilitada"] is False
        resposta = f"""<Envelope xmlns="http://www.w3.org/2003/05/soap-envelope"><Body>
        <retConsSitNFe xmlns="{fiscal_crypto.NFE_NS}"><tpAmb>1</tpAmb><cStat>217</cStat>
        <xMotivo>NF-e nao localizada</xMotivo><chNFe>{row.chave}</chNFe></retConsSitNFe></Body></Envelope>""".encode()
        with patch.object(fiscal_nfe_emissao, "_consultar_sp", return_value=interpretar_consulta(resposta, row.chave, tp_amb="1")) as consultar_mock:
            assert client.post(consultar).json()["codigo_sefaz"] == "217"
            consultar_mock.assert_called_once()
            assert consultar_mock.call_args.kwargs == {"tp_amb": "1"}
        assert client.post(f"/fiscal/infra/documentos/{row.id}/recuperar-217-homologacao").status_code in (409, 503)
        enviar.assert_called_once()
        digest = fiscal_crypto.ler_xml(row.xml_assinado).findtext("ds:Signature/ds:SignedInfo/ds:Reference/ds:DigestValue", namespaces={"ds": fiscal_crypto.DS_NS})
        resposta = f"""<Envelope xmlns="http://www.w3.org/2003/05/soap-envelope"><Body>
        <retConsSitNFe xmlns="{fiscal_crypto.NFE_NS}"><tpAmb>1</tpAmb><cStat>100</cStat>
        <xMotivo>Autorizado o uso da NF-e</xMotivo><chNFe>{row.chave}</chNFe>
        <protNFe versao="4.00"><infProt><tpAmb>1</tpAmb><verAplic>SP_TESTE</verAplic>
        <chNFe>{row.chave}</chNFe><dhRecbto>2026-12-15T10:00:00-03:00</dhRecbto>
        <nProt>135261000000001</nProt><digVal>{digest}</digVal><cStat>100</cStat>
        <xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe></retConsSitNFe></Body></Envelope>""".encode()
        with patch.object(fiscal_nfe_emissao, "_consultar_sp", return_value=interpretar_consulta(resposta, row.chave, tp_amb="1")):
            resultado = client.post(consultar)
            assert resultado.status_code == 200, resultado.text
            assert resultado.json()["status"] == "AUTORIZADA"
        assert client.get(f"/fiscal/infra/documentos/{row.id}/xml-autorizado").status_code == 200
        assert client.get(f"/fiscal/infra/documentos/{row.id}/danfe").status_code == 200
        enviar.assert_called_once()


@pytest.mark.parametrize("ambiente,ambiente_emissao,amb_xml,amb_prot,ok", [
    ("HOMOLOGACAO", "HOMOLOGACAO", "2", "2", True),
    ("PRODUCAO", "PRODUCAO", "1", "1", True),
    ("PRODUCAO", "HOMOLOGACAO", "1", "1", False),
    ("PRODUCAO", "PRODUCAO", "2", "1", False),
    ("PRODUCAO", "PRODUCAO", "1", "2", False),
    ("HOMOLOGACAO", "HOMOLOGACAO", "1", "1", False),
    ("DESCONHECIDO", "DESCONHECIDO", "1", "1", False),
])
def test_danfe_ambientes_conferidos(ambiente, ambiente_emissao, amb_xml, amb_prot, ok, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from app.services import fiscal_nfe_danfe as svc
    chave = "1" * 44
    ns = svc.NFE_NS
    # Dados sintéticos. Validação XSD e renderizador simulados neste teste;
    # o teste de fluxo existente continua verificando XSD e PDF reais.
    nota = (f'<NFe xmlns="{ns}"><infNFe Id="NFe{chave}"><ide>'
            f'<tpAmb>{amb_xml}</tpAmb></ide></infNFe></NFe>')
    protocolo = "135261000000001"
    proc = (f'<nfeProc xmlns="{ns}">{nota}<protNFe><infProt>'
            f'<tpAmb>{amb_prot}</tpAmb><chNFe>{chave}</chNFe><nProt>{protocolo}</nProt>'
            '<cStat>100</cStat></infProt></protNFe></nfeProc>')
    row = SimpleNamespace(id=1, empresa_id=1, ambiente=ambiente, chave=chave,
                          schema_hash="teste", status="ASSINADO", xml_assinado=nota.encode())
    emissao = SimpleNamespace(ambiente=ambiente_emissao, protocolo=protocolo,
                              xml_autorizado=proc.encode())
    db = Mock()
    db.query.return_value.filter_by.return_value.one_or_none.return_value = emissao
    db.query.return_value.filter_by.return_value.filter.return_value.order_by.return_value.all.return_value = []
    monkeypatch.setattr(svc.fiscal_documentos, "documento", lambda *a: row)
    monkeypatch.setattr(svc.fiscal_nfe_emissao, "_exigir_tabela", lambda *a: None)
    monkeypatch.setattr(svc, "validar_xsd", lambda *a, **kw: "teste")
    renderer = Mock()
    renderer.return_value.output.return_value = b"%PDF-sintetico"
    monkeypatch.setattr(svc, "Danfe", renderer)
    if ok:
        assert svc.gerar(db, object(), 1) == b"%PDF-sintetico"
        renderer.assert_called_once()
    else:
        with pytest.raises(ValueError):
            svc.gerar(db, object(), 1)
        renderer.assert_not_called()



def test_conferencia_recupera_dados_sem_reservar_e_nota_numerada(documento_sintetico):
    infra, doc_id, xml = documento_sintetico
    db, venda, tenant, _, client = infra
    Base.metadata.create_all(db.bind, tables=[Base.metadata.tables[n] for n in ("formas_pagamento", "pedido_parcelas")])
    produto = db.get(ProdutoDB, 1)
    produto.codigo_barras = "SEM GTIN"
    db.commit()
    row = db.get(DocumentoFiscalDB, doc_id)
    url = f"/fiscal/infra/vendas/{venda.id}/nota-existente?estabelecimento_id={row.estabelecimento_id}"
    assert client.get(url).json() is None
    resposta = client.get(f"/fiscal/infra/documentos/{doc_id}/dados-conferencia")
    assert resposta.status_code == 200, resposta.text
    dados = resposta.json()
    assert dados["empresa_id"] == tenant.empresa_id and dados["pedido_id"] == venda.id
    assert dados["municipio"] == "3550308"
    assert dados["produtos"]["1"]["codigo_barras"] == "SEM GTIN"
    assert dados["pagamento"]["tipo"] is None
    assert resposta.headers["cache-control"] == "no-store"
    assert db.query(NumeracaoFiscalDB).one().proximo_numero == 1
    assert db.query(DocumentoFiscalDB).count() == 1
    with patch("app.services.fiscal_documentos.validar_xsd", return_value="a" * 64):
        fiscal_documentos.validar(db, tenant, doc_id, revisao_xml(xml))
        db.commit()
    existente = client.get(url)
    assert existente.status_code == 200
    assert existente.json()["documento"]["id"] == doc_id
    assert existente.json()["documento"]["status"] == "VALIDADO"
    assert db.query(DocumentoFiscalDB).count() == 1
    assert db.query(NumeracaoFiscalDB).one().proximo_numero == 2
    resposta = client.get(f"/fiscal/infra/documentos/{doc_id}/dados-conferencia")
    assert resposta.status_code == 409
