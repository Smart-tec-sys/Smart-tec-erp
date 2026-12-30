"""Produção V2 exercitada só em SQLite em memória, A1 sintético e mocks."""
from contextlib import contextmanager
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock
import base64
import gzip

import pytest
from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import etree
from sqlalchemy.orm import Session

from test_fiscal_preparacao import (fiscal, instalar_controle_nfse, numerar_nfse,
    salvar_periodo_nfse_teste, dados_revisao_nfse)
from test_fiscal_infra import a1
from test_fiscal_nfse_retorno_xml import nfse, tag, CHAVE
from app.database import Base
from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
from app.models.fiscal_nfse_tentativa import TentativaNfseDB, ResultadoNfseDB
from app.schemas.fiscal_nfse import EmissaoNfseProducaoInput
from app.services import fiscal_nfse_ambiente as amb, fiscal_nfse_controle as c
from app.services import fiscal_nfse_emissao as e, fiscal_nfse_transporte as tr
from app.services import fiscal_nfse_tentativas as t
from app.services.fiscal_nfse_assinatura import _validar_local
from app.services.fiscal_nfse_retorno_xml import conferir_retorno_nfse_xml
from app.services.fiscal_nfse_retorno_oficial import verificar_retorno_oficial

PREP = "/fiscal/vendas/1/nfse/preparacao"
LOCAL = "/fiscal/vendas/1/nfse/dps-local-producao"
NUM = "/fiscal/nfse/numeracao-producao"


@pytest.fixture
def producao(fiscal, monkeypatch):
    payload = instalar_controle_nfse(fiscal, monkeypatch)
    db, venda, tenant, api, client = fiscal
    assert numerar_nfse(client).status_code == 200
    assert client.post("/fiscal/vendas/1/nfse/dps-local", json=payload).status_code == 200
    Base.metadata.create_all(db.bind, tables=[TentativaNfseDB.__table__, ResultadoNfseDB.__table__])
    monkeypatch.setenv("SMARTTEC_NFSE_AMBIENTE", "PRODUCAO")
    monkeypatch.setenv("SMARTTEC_ENV", "production")
    monkeypatch.setenv("SMARTTEC_NFSE_PRODUCAO_CONTROLE", "1")
    # Somente o teste de reserva troca a identificação do bind SQLite; a guarda
    # real PostgreSQL/host/database é coberta nos testes de transporte.
    monkeypatch.setattr(amb, "banco_producao_autorizado", lambda db: True)
    # Cenários de reserva usam confirmação nacional simulada; teste específico
    # abaixo exercita a consulta sem abrir certificado ou rede reais.
    monkeypatch.setattr(c, "_verificar_numero_nacional", lambda *_: None)
    return fiscal, payload


def reservar(producao):
    fiscal, _ = producao
    client = fiscal[-1]
    salvar_periodo_nfse_teste(client)
    assert client.put(NUM, json={"serie":12,"proximo_numero":7,"ambiente":"PRODUCAO",
        "confirmacao_producao":True}).status_code == 200
    prep = client.get(PREP).json()
    payload = {"ambiente":"PRODUCAO", "confirmacao_cenario":True,
        "confirmacao_reserva_producao":True,"revisao":dados_revisao_nfse(prep)}
    response = client.post(LOCAL, json=payload)
    assert response.status_code == 200, response.text
    return fiscal[0].query(DpsLocalDB).filter_by(ambiente="PRODUCAO").one(), payload


def test_isola_parametros_numeracao_documentos_e_preserva_comercial(producao):
    fiscal, _ = producao
    db, venda, _, _, client = fiscal
    params = client.get("/fiscal/nfse/parametros").json()
    assert params["ambiente"] == "PRODUCAO" and params["periodos"] == []
    assert params["controle_homologacao"] is None
    assert params["controle_producao"]["registros"] == []
    assert not params["emissao_habilitada"]
    assert client.get(LOCAL).json() is None
    row, payload = reservar(producao)
    assert client.post(LOCAL,json=payload).json()["numero"] == "7"
    hom = db.query(DpsLocalDB).filter_by(ambiente="HOMOLOGACAO").one()
    assert row.identificador == hom.identificador  # 2 é tipo de inscrição CNPJ, não tpAmb.
    assert _validar_local(row)[1].findtext(tag("tpAmb")) == "1"
    assert _validar_local(hom)[1].findtext(tag("tpAmb")) == "2"
    assert db.query(DpsLocalDB).count() == 2
    assert {s.ambiente:s.proximo_numero for s in db.query(NumeracaoDpsDB)} == {"HOMOLOGACAO":8,"PRODUCAO":8}
    assert venda.total_final == 140 and venda.itens[1].subtotal == 50
    assert client.put(NUM,json={"serie":12,"proximo_numero":7,"ambiente":"PRODUCAO","confirmacao_producao":True}).status_code == 409
    assert client.get(PREP).json()["dps_local"]["ambiente"] == "PRODUCAO"


def test_conferencia_nao_reserva_e_rotas_legadas_nao_operam_producao(producao):
    fiscal, payload_hom = producao
    db, _, _, _, client = fiscal
    before = db.query(DpsLocalDB).count()
    prep = client.get(PREP).json()
    assert prep["ambiente"] == "PRODUCAO" and not prep["emissao_habilitada"]
    response = client.post(PREP,json=dados_revisao_nfse(prep))
    assert response.status_code == 200 and not response.json()["emissao_habilitada"]
    assert db.query(DpsLocalDB).count() == before
    assert client.post("/fiscal/vendas/1/nfse/dps-local",json=payload_hom).status_code == 404
    assert client.get("/fiscal/vendas/1/nfse/dps-local").status_code == 404
    assert client.get("/fiscal/vendas/1/nfse/emissao-homologacao").status_code == 404
    assert client.post(LOCAL,json=payload_hom).status_code == 422
    assert client.put(NUM,json={"serie":12,"proximo_numero":7,"ambiente":"PRODUCAO","confirmacao_producao":False}).status_code == 422


def test_producao_bloqueada_por_padrao_nao_abre_a1_ou_transporte(producao, monkeypatch):
    row, _ = reservar(producao)
    db, _, tenant, _, client = producao[0]
    abrir = Mock(side_effect=AssertionError("A1 proibido"))
    enviar = Mock(side_effect=AssertionError("HTTP proibido"))
    monkeypatch.setattr(e.conexao,"autorizar",lambda *_:None)
    monkeypatch.setattr(e.conexao,"_a1_validado",abrir)
    monkeypatch.setattr(tr,"enviar_dps",enviar)
    for name in ("ENVIO","CONTRATO_CONFIRMADO"):
        monkeypatch.delenv("SMARTTEC_NFSE_PRODUCAO_"+name,raising=False)
    payload={"serie":row.serie,"numero":str(row.numero),"acao":"ENVIAR","ambiente":"PRODUCAO","confirmacao_emissao_producao":True}
    assert client.post("/fiscal/vendas/1/nfse/emissao-producao",json=payload).status_code == 409
    assert not abrir.called and not enviar.called
    assert db.query(TentativaNfseDB).count() == 0
    assert e.status(db,tenant,1).status == "PREPARADA_LOCAL"


def test_timeout_marca_antes_post_nao_reenvia_e_concilia_so_com_get(producao,monkeypatch,a1):
    row,_=reservar(producao)
    db,_,tenant,_,_=producao[0]
    chave,cert,_=pkcs12.load_key_and_certificates(a1[0],b"senha-sintetica")
    @contextmanager
    def abrir(*_):
        yield None,row.cnpj,a1[0],b"senha-sintetica",chave,cert
    monkeypatch.setattr(e.conexao,"autorizar",lambda *_:None)
    monkeypatch.setattr(e.conexao,"consulta_dps_disponivel",lambda *_:True)
    monkeypatch.setattr(e.conexao,"_a1_validado",abrir)
    monkeypatch.setattr(e.conexao,"_contexto_tls",lambda *_:object())
    monkeypatch.setattr(e.conexao,"_preparar_contexto",lambda *_:(None,row.cnpj,None,object()))
    monkeypatch.setenv("SMARTTEC_NFSE_PRODUCAO_ENVIO","1")
    monkeypatch.setenv("SMARTTEC_NFSE_PRODUCAO_CONTRATO_CONFIRMADO","1")
    sondar=Mock(side_effect=AssertionError("produção não sonda rotas"))
    consultar=Mock(return_value=tr.RespostaLeitura(404,{"tipoAmbiente":1,
        "versaoAplicativo":"sintetico","dataHoraProcessamento":"2026-12-29T12:00:00-03:00",
        "erro":{"codigo":"E9999"}}))
    def timeout(*_):
        with Session(db.bind) as outra:
            reg=outra.query(TentativaNfseDB).one()
            assert reg.ambiente=="PRODUCAO" and reg.tentativas_envio==1 and reg.status==t.INICIADA
            assert outra.query(ResultadoNfseDB).one().base=="/v2"
        raise TimeoutError("timeout sintético")
    enviar=Mock(side_effect=timeout)
    monkeypatch.setattr(tr,"sondar_emissao",sondar)
    monkeypatch.setattr(tr,"consultar_dps",consultar)
    monkeypatch.setattr(tr,"enviar_dps",enviar)
    def run(acao):
        return e.processar(db,tenant,1,EmissaoNfseProducaoInput(serie=row.serie,numero=str(row.numero),
            acao=acao,ambiente="PRODUCAO",confirmacao_emissao_producao=True))
    assert run("ENVIAR").status==t.CONSULTA
    monkeypatch.setenv("SMARTTEC_NFSE_PRODUCAO_ENVIO","0")
    assert run("ENVIAR").status==t.CONSULTA
    assert run("CONSULTAR").status==t.CONSULTA
    assert enviar.call_count==1 and consultar.call_count==2 and not sondar.called
    # Retorno estrutural é correlacionado e preservado; certificado de produção
    # ainda não confirmado nunca ganha autorização implícita.
    xml_root=nfse(bytes(row.xml),CHAVE)
    xml_root.find(tag("infNFSe")).find(tag("emit")).find(tag("CNPJ")).text=row.cnpj
    xml=etree.tostring(xml_root)
    consultar.return_value=tr.RespostaLeitura(200,{"tipoAmbiente":1,"chaveAcesso":CHAVE})
    consulta_nfse=Mock(return_value=tr.RespostaLeitura(200,{"tipoAmbiente":1,"nfseXmlGZipB64":base64.b64encode(gzip.compress(xml)).decode()}))
    monkeypatch.setattr(tr,"consultar_nfse",consulta_nfse)
    result=run("CONSULTAR")
    assert result.status==t.COMPATIVEL and result.ambiente=="PRODUCAO"
    assert result.assinatura_retorno=="NAO_CONFIRMADA" and result.autorizado is False
    assert bytes(db.query(ResultadoNfseDB).one().xml_retorno)==xml
    assert db.query(TentativaNfseDB).filter_by(ambiente="PRODUCAO").one().retorno_sha256 == sha256(xml).hexdigest()
    assert enviar.call_count==1


def test_retorno_cross_env_e_excecao_cep_homolog_nao_passam_em_producao():
    from test_fiscal_nfse_retorno_xml import DPS,ID
    original=DPS.replace(b"<tpAmb>2</tpAmb>",b"<tpAmb>1</tpAmb>")
    xml=etree.tostring(nfse(original))
    args=dict(dps_original=original,chave_acesso=CHAVE,id_dps=ID)
    assert conferir_retorno_nfse_xml(xml,ambiente="PRODUCAO",**args)=="XSD_INTEGRAL"
    assert conferir_retorno_nfse_xml(xml,ambiente="HOMOLOGACAO",**args) is None
    assert verificar_retorno_oficial(xml,ambiente="PRODUCAO",**args)==("NAO_CONFIRMADA",None)
    root=nfse(original)
    root.find('.//'+tag('CEP')).text='1001000'
    assert conferir_retorno_nfse_xml(etree.tostring(root),ambiente="PRODUCAO",**args) is None


def test_confirmacao_get_nao_substitui_xml_original(producao, monkeypatch):
    row, _ = reservar(producao)
    db, _, tenant, _, _ = producao[0]
    filtro = t._filtro(tenant.empresa_id, row.pedido_id)
    db.add(TentativaNfseDB(**filtro, usuario_id=tenant.user_id,
        xml_original_sha256=row.xml_sha256, xml_assinado_sha256="d"*64,
        certificado_sha256="e"*64, xml_assinado=b"assinatura sintetica",
        status=t.INICIADA, tentativas_envio=1))
    db.flush()
    db.add(ResultadoNfseDB(**filtro, base="/v2"))
    db.commit()
    monkeypatch.setattr(e, "_resumo", lambda *_, **__: None)
    xml = b"retorno POST sintetico"
    e._salvar_resultado(db, filtro, 201, (t.COMPATIVEL, CHAVE, xml, []))
    assert db.query(TentativaNfseDB).filter_by(**filtro).one().retorno_sha256 is None
    e._salvar_resultado(db, filtro, 200, (t.COMPATIVEL, CHAVE, b"retorno diferente", []),
                         consulta_confirmada=True)
    assert db.query(TentativaNfseDB).filter_by(**filtro).one().retorno_sha256 is None
    assert bytes(db.query(ResultadoNfseDB).filter_by(**filtro).one().xml_retorno) == xml
    e._salvar_resultado(db, filtro, 200, (t.COMPATIVEL, CHAVE, xml, []),
                         consulta_confirmada=True)
    assert db.query(TentativaNfseDB).filter_by(**filtro).one().retorno_sha256 == sha256(xml).hexdigest()
