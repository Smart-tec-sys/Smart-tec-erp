"""Eventos testados com A1 sintético e SEFAZ simulada; nunca usar rede."""
from datetime import datetime, timezone
import ssl

import pytest

from app.models.fiscal import DocumentoFiscalDB, EmissaoFiscalDB, EventoFiscalDB
from app.services import fiscal_nfe_eventos as eventos
from app.services.fiscal_crypto import AssinadorA1, NFE_NS
from app.services.fiscal_nfe_autorizacao_sp import RetornoAutorizacaoInconclusivo
from test_fiscal_infra import a1, infra, est  # noqa: F401
from test_fiscal_preparacao import fiscal  # noqa: F401
from test_fiscal_nfe_central import _documento

CNPJ = "11222333000181"
CHAVE = "352612" + CNPJ + "55" + "0010000000071000000000"
PROTOCOLO = "135260000000001"
MOTIVO = "Motivo sintético para teste de homologação"
NS = {"n": NFE_NS}


def resposta(chave=CHAVE, tipo="110111", seq=1, lote=1, codigo="135", ambiente="2", protocolo=PROTOCOLO):
    return (f'<retEnvEvento xmlns="{NFE_NS}" versao="1.00"><idLote>{lote}</idLote>'
            f'<tpAmb>{ambiente}</tpAmb><cOrgao>35</cOrgao><cStat>128</cStat><retEvento versao="1.00">'
            f'<infEvento><tpAmb>{ambiente}</tpAmb><cOrgao>35</cOrgao><cStat>{codigo}</cStat>'
            f'<xMotivo>Resultado simulado</xMotivo><chNFe>{chave}</chNFe><tpEvento>{tipo}</tpEvento>'
            f'<nSeqEvento>{seq}</nSeqEvento>{f"<nProt>{protocolo}</nProt>" if protocolo else ""}'
            '</infEvento></retEvento></retEnvEvento>').encode()


@pytest.mark.parametrize("tipo,seq", [("CANCELAMENTO", 1), ("CCE", 2)])
def test_assinatura_sintetica_e_retorno(a1, tipo, seq):
    xml, ident = eventos.montar_evento(tipo, MOTIVO, CHAVE, CNPJ, PROTOCOLO, seq, datetime.now(timezone.utc))
    assinado = AssinadorA1(a1[0], "senha-sintetica", CNPJ).assinar_evento(xml, ident)
    lote = eventos._lote(assinado, 1)
    root = eventos.ler_xml(lote)
    assert root.findtext("n:evento/n:infEvento/n:tpAmb", namespaces=NS) == "2"
    assert root.find("n:evento/n:infEvento", NS).get("Id") == ident
    result = eventos.interpretar_retorno(resposta(tipo=eventos._TIPOS[tipo], seq=seq),
                                           CHAVE, tipo, seq, 1, assinado)
    assert result["status"] == "REGISTRADO" and result["protocolo"] == PROTOCOLO
    assert result["xml_processado_b64"]


@pytest.mark.parametrize("dados", [{"ambiente": "1"}, {"chave": "0"*44}, {"tipo": "110110"},
                                {"seq": 2}, {"lote": 2}, {"protocolo": None}])
def test_resposta_divergente_nunca_confirma(dados):
    with pytest.raises(RetornoAutorizacaoInconclusivo):
        eventos.interpretar_retorno(resposta(**dados), CHAVE, "CANCELAMENTO", 1, 1, b"<evento/>")


@pytest.mark.parametrize("codigo,status", [("136", "INCONCLUSIVO"), ("573", "INCONCLUSIVO"), ("501", "REJEITADO")])
def test_resposta_nao_vinculada_ou_rejeitada(codigo, status):
    result = eventos.interpretar_retorno(resposta(codigo=codigo, protocolo=None), CHAVE,
                                           "CANCELAMENTO", 1, 1, b"<evento/>")
    assert result["status"] == status and not result.get("xml_processado_b64")


@pytest.fixture
def nota(infra, a1, monkeypatch):
    db, venda, tenant, _, client = infra
    ident = est(infra)
    row = _documento(7, ident, "HOMOLOGACAO", 7)
    row.chave = CHAVE
    row.schema_hash = "1" * 64
    db.add(row)
    db.flush()
    db.add(EmissaoFiscalDB(empresa_id=1, documento_id=7, pedido_id=1, ambiente="HOMOLOGACAO",
                           status="AUTORIZADA", protocolo=PROTOCOLO, xml_autorizado=b"ORIGINAL"))
    db.commit()
    monkeypatch.setattr(eventos, "habilitado", lambda tenant: True)
    monkeypatch.setattr(eventos, "_validar_original", lambda *args: None)
    monkeypatch.setattr(eventos, "abrir_certificado_kms_empresa", lambda *args: (a1[0], "senha-sintetica"))
    monkeypatch.setattr(eventos, "_contexto_tls", lambda *args: ssl.create_default_context())
    monkeypatch.setattr(eventos, "validar_xsd", lambda *args, **kw: "1"*64)
    return db, client, row


def body(tipo="CANCELAMENTO", **kw):
    return {"tipo": tipo, "texto": MOTIVO, "confirmacao": True, "chave": CHAVE, **kw}


def test_cces_sequenciais_cancelamento_e_xml(nota, monkeypatch):
    db, client, row = nota
    envios = []
    def enviar(xml, contexto):
        doc = eventos.ler_xml(xml)
        lote = doc.findtext("n:idLote", namespaces=NS)
        info = doc.find("n:evento/n:infEvento", NS)
        tipo, seq = info.findtext("n:tpEvento", namespaces=NS), info.findtext("n:nSeqEvento", namespaces=NS)
        assert db.query(EventoFiscalDB).filter_by(id=int(lote)).one().acao == eventos._INICIO
        envios.append((tipo, seq))
        return resposta(tipo=tipo, seq=seq, lote=lote)
    monkeypatch.setattr(eventos, "_transmitir", enviar)
    url = "/fiscal/infra/documentos/7/eventos-nfe"
    assert client.get(url).json()["cancelamento_habilitado"]
    for tipo in ["CCE", "CCE", "CANCELAMENTO"]:
        r = client.post(url, json=body(tipo))
        assert r.status_code == 200, r.text
        ultimo = r.json()["eventos"][-1]
        assert ultimo["status"] == "REGISTRADO" and ultimo["xml_disponivel"]
        assert client.get(f"{url}/{ultimo['id']}/xml").status_code == 200
    assert envios == [("110110", "1"), ("110110", "2"), ("110111", "1")]
    db.refresh(row)
    assert row.status == "CANCELADO"
    e = db.query(EmissaoFiscalDB).filter_by(documento_id=7).one()
    assert e.status == "AUTORIZADA" and e.xml_autorizado == b"ORIGINAL"
    item = client.get("/fiscal/infra/documentos").json()["itens"][0]
    assert item["situacao"] == "CANCELADO" and item["xml_original_disponivel"]
    assert not item["arquivos_disponiveis"] and not item["cancelamento_em_consulta"]
    assert client.get("/fiscal/infra/documentos/7/danfe").status_code == 409
    assert client.post(url, json=body()).status_code == 409
    assert "xml_enviado_b64" not in client.get("/fiscal/infra/documentos/7/eventos").text


def test_timeout_bloqueia_segundo_envio(nota, monkeypatch):
    db, client, row = nota
    envios = []
    def falha(*args):
        envios.append(1)
        raise RetornoAutorizacaoInconclusivo("Teste")
    monkeypatch.setattr(eventos, "_transmitir", falha)
    url = "/fiscal/infra/documentos/7/eventos-nfe"
    r = client.post(url, json=body())
    assert r.status_code == 200 and r.json()["eventos"][0]["status"] == "INCONCLUSIVO"
    assert not r.json()["cancelamento_habilitado"] and not r.json()["cce_habilitada"]
    assert client.post(url, json=body("CCE")).status_code == 409
    db.refresh(row)
    assert row.status == "ASSINADO" and len(envios) == 1
    item = client.get("/fiscal/infra/documentos").json()["itens"][0]
    assert item["cancelamento_em_consulta"] and item["xml_original_disponivel"] and not item["arquivos_disponiveis"]
    assert client.get("/fiscal/infra/documentos/7/danfe").status_code == 409


def test_bloqueios_de_ambiente_confirmacao_schema(nota, monkeypatch):
    db, client, row = nota
    monkeypatch.setattr(eventos, "_transmitir", lambda *args: pytest.fail("Envio proibido"))
    url = "/fiscal/infra/documentos/7/eventos-nfe"
    assert client.post(url, json=body(confirmacao=False)).status_code == 422
    assert client.post(url, json=body(chave="0"*44)).status_code == 409
    monkeypatch.setattr(eventos, "validar_xsd", lambda *args, **kw: (_ for _ in ()).throw(eventos.InfraFiscalIndisponivel("XSD ausente")))
    assert client.post(url, json=body()).status_code == 503
    assert client.get(url).json()["eventos"] == []
    row.ambiente = "PRODUCAO"; db.commit()
    assert client.post(url, json=body()).status_code == 503
    assert client.get(url).json()["cancelamento_habilitado"] is False
