"""Somente certificado sintético, SQLite em memória e transporte fictício."""
import base64
import gzip
import json
from hashlib import sha256
from unittest.mock import Mock

import pytest
from lxml import etree
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from test_fiscal_preparacao import fiscal, instalar_controle_nfse, numerar_nfse
from test_fiscal_infra import a1
from app.database import Base
from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
from app.models.fiscal_nfse_tentativa import TentativaNfseDB
from app.schemas.fiscal_nfse import DpsLocalInput
from app.services import fiscal_nfse_tentativas as t
from app.services.fiscal_nfse_assinatura import assinar_dps_local, verificar_assinada
from app.services.fiscal_nfse_retorno_lab import retorno_sintetico, NS


@pytest.fixture
def reservada(fiscal, monkeypatch, a1):
    payload = instalar_controle_nfse(fiscal, monkeypatch)
    db, venda, tenant, _, client = fiscal
    assert numerar_nfse(client).status_code == 200
    assert client.post("/fiscal/vendas/1/nfse/dps-local", json=payload).status_code == 200
    Base.metadata.create_all(db.bind, tables=[TentativaNfseDB.__table__])
    monkeypatch.setattr(t.fiscal_nfse_conexao, "autorizar", lambda *_: None)
    monkeypatch.setattr(t.fiscal_nfse_conexao, "disponivel", lambda *_: True)
    monkeypatch.setenv(t.FLAG_ASSINATURA, "1")
    cofre = Mock(return_value=(a1[0], b"senha-sintetica"))
    monkeypatch.setattr(t.fiscal_nfse_conexao, "consultar_envelope_interno", lambda *_: object())
    monkeypatch.setattr(t.fiscal_nfse_conexao, "criar_provedor_kms_empresa", lambda *_: object())
    monkeypatch.setattr(t.fiscal_nfse_conexao, "abrir_a1_interno", cofre)
    return db, tenant, DpsLocalInput.model_validate(payload), cofre


@pytest.fixture
def assinada(reservada):
    db, tenant, dados, cofre = reservada
    assert t.preparar_assinatura(db, tenant, 1, dados) == t.ASSINADA
    return reservada


def _row(db):
    return db.query(DpsLocalDB).one()


def _tent(db):
    return db.query(TentativaNfseDB).one()


def _resposta(db):
    return json.dumps(retorno_sintetico(bytes(_tent(db).xml_assinado), _row(db).identificador)).encode()


def test_assinatura_persistente_idempotente_sem_consumir_numero(assinada):
    db, tenant, dados, cofre = assinada
    assinatura = _tent(db)
    xml = bytes(assinatura.xml_assinado)
    assert verificar_assinada(_row(db), xml, assinatura.certificado_sha256)
    from app.services.fiscal_nfse_xmlsig_dps import validar_namespaces_dps
    validar_namespaces_dps(etree.fromstring(xml))
    assert sha256(xml).hexdigest() == assinatura.xml_assinado_sha256
    assert t.preparar_assinatura(db, tenant, 1, dados) == t.ASSINADA
    assert cofre.call_count == 1
    assert bytes(_tent(db).xml_assinado) == xml
    assert db.query(NumeracaoDpsDB).one().proximo_numero == 8


def test_flag_desabilitada_nao_abre_cofre(reservada, monkeypatch):
    db, tenant, dados, cofre = reservada
    monkeypatch.delenv(t.FLAG_ASSINATURA)
    with pytest.raises(ValueError, match="habilitada"):
        t.preparar_assinatura(db, tenant, 1, dados)
    assert not cofre.called and db.query(TentativaNfseDB).count() == 0


def test_revisao_alterada_nao_abre_cofre(reservada):
    db, tenant, dados, cofre = reservada
    row = _row(db)
    row.requisicao_hash = "0" * 64
    db.commit()
    with pytest.raises(ValueError, match="Revisão divergente"):
        t.preparar_assinatura(db, tenant, 1, dados)
    assert not cofre.called


def test_integridade_original_e_certificado(assinada):
    db, _, _, _ = assinada
    row, tent = _row(db), _tent(db)
    root = etree.fromstring(bytes(tent.xml_assinado))
    root.find(f".//{{{NS}}}vServ").text = "999.00"
    with pytest.raises(ValueError):
        verificar_assinada(row, etree.tostring(root), tent.certificado_sha256)
    with pytest.raises(ValueError, match="Certificado"):
        verificar_assinada(row, bytes(tent.xml_assinado), "0" * 64)
    row.xml_sha256 = "0" * 64
    with pytest.raises(ValueError, match="Integridade"):
        verificar_assinada(row, bytes(tent.xml_assinado), tent.certificado_sha256)


def test_certificado_senha_invalida(reservada, a1):
    db, _, _, _ = reservada
    with pytest.raises(ValueError):
        assinar_dps_local(_row(db), a1[0], "incorreta")


def test_marca_duravel_antes_do_envio_e_retorno_compativel(assinada):
    db, *_ = assinada
    resposta = _resposta(db)
    transport = Mock()
    def enviar(pacote):
        # Sessão nova comprova commit anterior ao POST fictício.
        with Session(db.bind) as outra:
            reg = _tent(outra)
            assert (reg.status, reg.tentativas_envio) == (t.INICIADA, 1)
            assert gzip.decompress(base64.b64decode(json.loads(pacote)["dpsXmlGZipB64"])) == bytes(reg.xml_assinado)
        return 201, resposta
    transport.enviar.side_effect = enviar
    assert t.processar_ensaio(db, 1, 1, transport) == t.COMPATIVEL
    assert t.processar_ensaio(db, 1, 1, transport) == t.COMPATIVEL
    assert transport.enviar.call_count == 1 and not transport.consultar.called
    assert _tent(db).retorno_sha256 == sha256(resposta).hexdigest()


@pytest.mark.parametrize("codigo", [404, 500, 503, 201])
def test_resposta_incerta_consulta_sem_reenvio(assinada, codigo):
    db, *_ = assinada
    transport = Mock()
    transport.enviar.return_value = codigo, b"incerto"
    transport.consultar.return_value = 404, b"nao encontrado"
    assert t.processar_ensaio(db, 1, 1, transport) == t.CONSULTA
    ident = _row(db).identificador
    assert t.processar_ensaio(db, 1, 1, transport) == t.CONSULTA
    transport.consultar.assert_called_once_with(ident[3:])
    assert transport.enviar.call_count == 1 and _tent(db).tentativas_envio == 1


def test_rejeicao_nunca_libera_reenvio(assinada):
    db, *_ = assinada
    transport = Mock()
    transport.enviar.return_value = 400, json.dumps({
        "tipoAmbiente": 2, "idDps": _row(db).identificador, "erros": [{"codigo": "TESTE"}],
    }).encode()
    assert t.processar_ensaio(db, 1, 1, transport) == t.REJEICAO
    transport.consultar.return_value = 201, _resposta(db)
    assert t.processar_ensaio(db, 1, 1, transport) == t.COMPATIVEL
    assert transport.enviar.call_count == 1


def test_crash_depois_da_marca_reabre_apenas_consulta(assinada):
    db, *_ = assinada
    transport = Mock()
    class Queda(BaseException):
        pass
    transport.enviar.side_effect = Queda()
    with pytest.raises(Queda):
        t.processar_ensaio(db, 1, 1, transport)
    with Session(db.bind) as nova:
        assert _tent(nova).status == t.INICIADA
        transport.consultar.return_value = 201, _resposta(nova)
        assert t.processar_ensaio(nova, 1, 1, transport) == t.COMPATIVEL
    assert transport.enviar.call_count == 1 and transport.consultar.call_count == 1


def test_mesmo_id_dados_alterados_nao_e_retorno_compativel(assinada):
    db, *_ = assinada
    raiz = etree.fromstring(bytes(_tent(db).xml_assinado))
    raiz.find(f".//{{{NS}}}vServ").text = "999.00"
    transport = Mock()
    transport.enviar.return_value = 201, json.dumps(retorno_sintetico(etree.tostring(raiz), _row(db).identificador)).encode()
    assert t.processar_ensaio(db, 1, 1, transport) == t.CONSULTA


def test_estado_e_segunda_tentativa_invalidos_no_banco(assinada):
    db, *_ = assinada
    reg = _tent(db)
    reg.status, reg.tentativas_envio = t.INICIADA, 2
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    assert _tent(db).status == t.ASSINADA
    assert _tent(db).tentativas_envio == 0


def test_ensaio_recusa_banco_em_disco(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'nao_usar.db'}")
    transport = Mock()
    with Session(engine) as db:
        with pytest.raises(ValueError, match="memória"):
            t.processar_ensaio(db, 1, 1, transport)
    assert not transport.mock_calls
    engine.dispose()


def test_commit_falhou_nao_chama_transporte(assinada, monkeypatch):
    db, *_ = assinada
    transport = Mock()
    monkeypatch.setattr(db, "commit", Mock(side_effect=RuntimeError("commit falhou")))
    with pytest.raises(RuntimeError, match="commit falhou"):
        t.processar_ensaio(db, 1, 1, transport)
    assert not transport.mock_calls
    assert _tent(db).status == t.ASSINADA


def test_consulta_concorrente_nao_repete_post(assinada):
    db, *_ = assinada
    resposta = _resposta(db)
    conc = Mock()
    conc.consultar.return_value = 404, b"pendente"
    transport = Mock()
    def enviar(_pacote):
        with Session(db.bind) as outra:
            assert t.processar_ensaio(outra, 1, 1, conc) == t.CONSULTA
        return 201, resposta
    transport.enviar.side_effect = enviar
    assert t.processar_ensaio(db, 1, 1, transport) == t.COMPATIVEL
    assert not conc.enviar.called and conc.consultar.call_count == 1
    assert transport.enviar.call_count == 1 and _tent(db).tentativas_envio == 1


def test_tenant_alheio_nao_acessa_dps(assinada):
    from app.tenant.context import TenantContext
    db, _, dados, cofre = assinada
    with pytest.raises(LookupError):
        t.preparar_assinatura(db, TenantContext(empresa_id=2, user_id=1), 1, dados)
    assert cofre.call_count == 1
