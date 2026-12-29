"""Uma bateria integrada, com SQLite em memória, A1 sintético e zero rede."""
from contextlib import contextmanager
from unittest.mock import Mock
import base64
import gzip

import pytest
from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import etree
from sqlalchemy.orm import Session

from test_fiscal_nfse_tentativas import reservada, fiscal, a1, _row, _tent
from test_fiscal_nfse_retorno_xml import DPS, CHAVE, ID, nfse, tag
from app.database import Base
from app.models.fiscal_nfse_tentativa import ResultadoNfseDB, TentativaNfseDB
from app.schemas.fiscal_nfse import EmissaoNfseHomologInput
from app.services import fiscal_nfse_emissao as e
from app.services import fiscal_nfse_tentativas as t
from app.services import fiscal_nfse_transporte as tr


@pytest.fixture
def emissao(reservada, monkeypatch, a1):
    db, tenant, dados, _ = reservada
    Base.metadata.create_all(db.bind, tables=[ResultadoNfseDB.__table__])
    monkeypatch.setattr(e, "disponivel", lambda *_: True)
    monkeypatch.setattr(e.conexao, "consulta_dps_disponivel", lambda *_: True)
    chave, cert, _ = pkcs12.load_key_and_certificates(a1[0], b"senha-sintetica")
    @contextmanager
    def abrir(*_):
        yield None, _row(db).cnpj, a1[0], b"senha-sintetica", chave, cert
    monkeypatch.setattr(e.conexao, "_a1_validado", abrir)
    monkeypatch.setattr(e.conexao, "_contexto_tls", lambda *_: object())
    monkeypatch.setattr(e.conexao, "_preparar_contexto", lambda *_: (None, _row(db).cnpj, None, object()))
    sondar = Mock(return_value=tr.RespostaLeitura(400, {"errors": {"dpsXmlGZipB64": ["required"]}}))
    consultar = Mock(return_value=tr.RespostaLeitura(404, {}))
    enviar = Mock(return_value=tr.RespostaLeitura(None))
    monkeypatch.setattr(tr, "sondar_emissao", sondar)
    monkeypatch.setattr(tr, "consultar_dps", consultar)
    monkeypatch.setattr(tr, "enviar_dps", enviar)
    return db, tenant, sondar, consultar, enviar


def executar(db, tenant, acao="ENVIAR"):
    row = _row(db)
    dados = EmissaoNfseHomologInput(serie=row.serie, numero=str(row.numero), acao=acao,
                                    confirmacao_exclusiva_homologacao=True)
    return e.processar(db, tenant, row.pedido_id, dados)


def test_tentativa_gravada_antes_do_post_e_nao_repete(emissao):
    db, tenant, sondar, consultar, enviar = emissao

    def envio(*_):
        with Session(db.bind) as outra:
            tent = outra.query(TentativaNfseDB).one()
            assert (tent.status, tent.tentativas_envio) == (t.INICIADA, 1)
            assert outra.query(ResultadoNfseDB).one().base == tr.BASES_TESTE[0]
        raise TimeoutError("timeout sintético")

    enviar.side_effect = envio
    assert executar(db, tenant).status == t.CONSULTA
    assert executar(db, tenant).status == t.CONSULTA
    assert executar(db, tenant, "CONSULTAR").status == t.CONSULTA
    assert enviar.call_count == 1
    assert consultar.call_count == 2
    assert sondar.call_count == 1


def test_rota_inconclusiva_nao_consume_tentativa(emissao):
    db, tenant, sondar, consultar, enviar = emissao
    sondar.return_value = tr.RespostaLeitura(404, {})
    resposta = executar(db, tenant)
    assert resposta.status == "ROTA_PENDENTE" and resposta.tentativas_envio == 0
    assert sondar.call_count == 2
    assert not consultar.called and not enviar.called
    assert db.query(TentativaNfseDB).count() == 0


def test_consulta_previa_existente_bloqueia_envio(emissao):
    db, tenant, _, consultar, enviar = emissao
    consultar.return_value = tr.RespostaLeitura(200, {"chaveAcesso": CHAVE})
    assert executar(db, tenant).status == "CONSULTA_PREVIA_PENDENTE"
    assert not enviar.called


def test_rejeicao_sem_reenvio(emissao):
    db, tenant, _, _, enviar = emissao
    enviar.return_value = tr.RespostaLeitura(400, {"tipoAmbiente": 2, "erros": [{"codigo": "E1228"}]})
    r = executar(db, tenant)
    assert r.status == t.REJEICAO and r.codigos_erro == ["E1228"] and r.autorizado is False
    assert executar(db, tenant, "CONSULTAR").status == t.REJEICAO
    assert executar(db, tenant).status == t.REJEICAO and enviar.call_count == 1


def test_retorno_integral_correlacionado_sem_autorizacao():
    xml = etree.tostring(nfse())
    corpo = {"tipoAmbiente": 2, "idDps": ID[3:], "chaveAcesso": CHAVE,
             "nfseXmlGZipB64": base64.b64encode(gzip.compress(xml)).decode("ascii")}
    assert e._classificar(tr.RespostaLeitura(201, corpo), DPS, ID) == (t.COMPATIVEL, CHAVE, xml, [])
    corpo["tipoAmbiente"] = 1
    assert e._classificar(tr.RespostaLeitura(201, corpo), DPS, ID)[0] == t.CONSULTA
    corpo["tipoAmbiente"] = 2
    corpo["idDps"] = "1" * 42
    assert e._classificar(tr.RespostaLeitura(201, corpo), DPS, ID)[0] == t.CONSULTA


def test_flag_desligada_nao_faz_io(emissao, monkeypatch):
    db, tenant, sondar, consultar, enviar = emissao
    monkeypatch.setattr(e, "disponivel", lambda *_: False)
    with pytest.raises(ValueError, match="não habilitado"):
        executar(db, tenant)
    assert not sondar.called and not consultar.called and not enviar.called


def test_conciliacao_cep_oficial_sem_reenvio_preserva_bytes(emissao, monkeypatch):
    db, tenant, sondar, consultar, enviar = emissao
    assert executar(db, tenant).status == t.CONSULTA
    row = _row(db)
    raiz = nfse(bytes(row.xml))
    inf = raiz.find(tag("infNFSe"))
    emit = inf.find(tag("emit"))
    emit.find(tag("CNPJ")).text = row.cnpj
    end = emit.find(tag("enderNac"))
    end.find(tag("cMun")).text = row.municipio
    end.find(tag("CEP")).text = "1234567"
    xml = etree.tostring(raiz)
    consultar.return_value = tr.RespostaLeitura(200, {"chaveAcesso": CHAVE})
    consulta_nfse = Mock(return_value=tr.RespostaLeitura(
        200, {"chaveAcesso": CHAVE, "nfseXmlGZipB64": base64.b64encode(gzip.compress(xml)).decode("ascii")}))
    monkeypatch.setattr(tr, "consultar_nfse", consulta_nfse)
    r = executar(db, tenant, "CONSULTAR")
    assert r.status == t.COMPATIVEL
    assert r.validacao_retorno == "XSD_CEP_EMITENTE_SEM_ZERO"
    assert r.xml_retorno_preservado and r.autorizado is False and r.tentativas_envio == 1
    assert bytes(db.query(ResultadoNfseDB).one().xml_retorno) == xml
    assert r.assinatura_retorno == "NAO_CONFIRMADA" and r.numero_nfse is None
    assert executar(db, tenant, "CONSULTAR").validacao_retorno == r.validacao_retorno
    # Simula confirmação criptográfica do mesmo XML armazenado; não faz nova
    # consulta SEFIN, não transmite e não altera os bytes nem a numeração.
    verificar = Mock(return_value=("VALIDADA", "1"))
    monkeypatch.setattr(e, "verificar_retorno_oficial", verificar)
    conciliada = executar(db, tenant, "CONSULTAR")
    assert conciliada.assinatura_retorno == "VALIDADA" and conciliada.numero_nfse == "1"
    assert conciliada.autorizado is False and conciliada.tentativas_envio == 1
    assert bytes(db.query(ResultadoNfseDB).one().xml_retorno) == xml
    verificar.assert_called_once()
    assert verificar.call_args.args[0] == xml
    assert enviar.call_count == 1 and consulta_nfse.call_count == 1 and sondar.call_count == 1
