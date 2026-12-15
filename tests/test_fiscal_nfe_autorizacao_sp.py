import ssl
from unittest.mock import Mock, patch

import pytest
from lxml import etree

from app.services import fiscal_nfe_autorizacao_sp as sefaz
from app.services.fiscal_nfe_xml_homologacao import NS_DS, NS_NFE
from app.services.fiscal_nfe_assinatura_laboratorio import (
    assinar_xml_ficticio_pfx_laboratorio, verificar_xml_assinado_laboratorio,
)
from test_fiscal_nfe_assinatura_laboratorio import criar_certificado_laboratorio


CHAVE = "35" + "1" * 42


def retorno(status="100", chave=CHAVE, protocolo="135261000000001"):
    numero = f"<nProt>{protocolo}</nProt>" if protocolo else ""
    return f"""
    <Envelope xmlns="http://www.w3.org/2003/05/soap-envelope"><Body>
      <retEnviNFe xmlns="{NS_NFE}" versao="4.00">
        <tpAmb>2</tpAmb><cStat>104</cStat><xMotivo>Lote processado</xMotivo>
        <protNFe versao="4.00"><infProt>
          <tpAmb>2</tpAmb><chNFe>{chave}</chNFe>{numero}
          <digVal>AA==</digVal>
          <cStat>{status}</cStat><xMotivo>Resultado da nota</xMotivo>
        </infProt></protNFe>
      </retEnviNFe>
    </Body></Envelope>
    """.encode()


def nota(ambiente="2"):
    # Fixture de transporte. O assinador e a validação XSD são etapas anteriores.
    return f"""<NFe xmlns="{NS_NFE}">
    <infNFe Id="NFe{CHAVE}" versao="4.00"><ide><cUF>35</cUF><mod>55</mod><tpAmb>{ambiente}</tpAmb></ide></infNFe>
    <Signature xmlns="{NS_DS}"><SignedInfo><Reference URI="#NFe{CHAVE}"><DigestValue>AA==</DigestValue></Reference></SignedInfo>
    <SignatureValue>AA==</SignatureValue></Signature></NFe>""".encode()


def test_autoriza_com_o_protocolo_correspondente_ao_xml_enviado():
    contexto = ssl.create_default_context()
    resposta = Mock(status=200)
    resposta.read.return_value = retorno()
    with patch.object(sefaz, "HTTPSConnection") as conexao:
        conexao.return_value.getresponse.return_value = resposta
        resultado = sefaz.autorizar_homologacao_sp(nota(), "1", contexto)

    conexao.assert_called_once_with("homologacao.nfe.fazenda.sp.gov.br", timeout=45, context=contexto)
    request = conexao.return_value.request.call_args
    assert request.args == ("POST", "/ws/nfeautorizacao4.asmx")
    assert b"<indSinc>1</indSinc>" in request.kwargs["body"]
    assert nota() in request.kwargs["body"]
    assert resultado.autorizada
    assert resultado.protocolo == "135261000000001"


def test_lote_processado_com_rejeicao_297_nao_autoriza_a_nota():
    resultado = sefaz.interpretar_retorno(retorno(status="297", protocolo=""), CHAVE)
    assert resultado.status_lote == "104"
    assert resultado.status_nfe == "297"
    assert not resultado.autorizada


def test_protocolo_de_outra_nota_e_inconclusivo():
    with pytest.raises(sefaz.RetornoAutorizacaoInconclusivo, match="não corresponde"):
        sefaz.interpretar_retorno(retorno(chave="35" + "2" * 42), CHAVE)


def test_xml_de_producao_e_bloqueado_antes_de_abrir_conexao():
    with patch.object(sefaz, "HTTPSConnection") as conexao:
        with pytest.raises(ValueError, match="homologação"):
            sefaz.autorizar_homologacao_sp(nota("1"), "1", ssl.create_default_context())
    conexao.assert_not_called()


def test_falha_de_rede_nao_retransmite_a_nota():
    with patch.object(sefaz, "HTTPSConnection") as conexao:
        conexao.return_value.getresponse.side_effect = TimeoutError()
        with pytest.raises(sefaz.RetornoAutorizacaoInconclusivo):
            sefaz.autorizar_homologacao_sp(nota(), "1", ssl.create_default_context())
    conexao.return_value.request.assert_called_once()


def resposta_consulta(status="100", chave=CHAVE, protocolo="135261000000001"):
    prot = (
        f'<protNFe versao="4.00"><infProt><tpAmb>2</tpAmb><chNFe>{chave}</chNFe>'
        f'<nProt>{protocolo}</nProt><cStat>100</cStat></infProt></protNFe>'
    ) if protocolo else ""
    return f'''<Envelope xmlns="http://www.w3.org/2003/05/soap-envelope"><Body>
      <retConsSitNFe xmlns="{NS_NFE}"><tpAmb>2</tpAmb><cStat>{status}</cStat>
      <xMotivo>Resultado</xMotivo><chNFe>{chave}</chNFe>{prot}</retConsSitNFe>
    </Body></Envelope>'''.encode()


def test_consulta_homologacao_por_chave_sem_retransmissao():
    resposta = Mock(status=200)
    resposta.read.return_value = resposta_consulta()
    with patch.object(sefaz, "HTTPSConnection") as conexao:
        conexao.return_value.getresponse.return_value = resposta
        resultado = sefaz.consultar_homologacao_sp(CHAVE, ssl.create_default_context())
    assert resultado.autorizada and resultado.protocolo == "135261000000001"
    assert conexao.return_value.request.call_args.args == ("POST", "/ws/nfeconsultaprotocolo4.asmx")


def test_consulta_divergente_ou_inconclusiva_nao_autoriza():
    with pytest.raises(sefaz.RetornoAutorizacaoInconclusivo):
        sefaz.interpretar_consulta(resposta_consulta(chave="35" + "2" * 42), CHAVE)
    resultado = sefaz.interpretar_consulta(resposta_consulta(status="217", protocolo=""), CHAVE)
    assert not resultado.autorizada and resultado.status == "217"


def test_nfe_proc_requer_protocolo_autorizado_e_digest_correspondente():
    autorizado = sefaz.montar_nfe_proc(nota(), retorno())
    assert nota() in autorizado
    assert b"<nfeProc " in autorizado and b"<protNFe " in autorizado
    with pytest.raises(ValueError, match="autorizada"):
        sefaz.montar_nfe_proc(nota(), retorno(status="297", protocolo=""))
    with pytest.raises(sefaz.RetornoAutorizacaoInconclusivo, match="Digest"):
        sefaz.montar_nfe_proc(nota(), retorno().replace(b"AA==", b"AQ=="))


def test_nfe_proc_preserva_assinatura_sintetica_original():
    pfx, senha = criar_certificado_laboratorio()
    xml = assinar_xml_ficticio_pfx_laboratorio(pfx, senha)
    root = etree.fromstring(xml)
    chave = root[0].get("Id")[3:]
    digest = root.findtext(f"{{{NS_DS}}}Signature/{{{NS_DS}}}SignedInfo/{{{NS_DS}}}Reference/{{{NS_DS}}}DigestValue")
    resposta = retorno(chave=chave).replace(b"AA==", digest.encode("ascii"))
    proc = etree.fromstring(sefaz.montar_nfe_proc(xml, resposta))
    assert verificar_xml_assinado_laboratorio(etree.tostring(proc[0]))


@pytest.mark.parametrize("protocolo", ["135261000000001", "13526100000000123"])
def test_transporte_producao_sp_ambiente_e_protocolo(protocolo):
    resposta = Mock(status=200)
    resposta.read.return_value = retorno(protocolo=protocolo).replace(b"<tpAmb>2</tpAmb>", b"<tpAmb>1</tpAmb>")
    contexto = ssl.create_default_context()
    with patch.object(sefaz, "HTTPSConnection") as conexao:
        conexao.return_value.getresponse.return_value = resposta
        resultado = sefaz._autorizar_sp(nota("1"), "1", contexto, tp_amb="1")
        assert resultado.autorizada and resultado.protocolo == protocolo
        conexao.assert_called_once_with("nfe.fazenda.sp.gov.br", timeout=45, context=contexto)
        assert b"<tpAmb>1</tpAmb>" in conexao.return_value.request.call_args.kwargs["body"]


@pytest.mark.parametrize("xml_amb, destino", [("1", "2"), ("2", "1"), ("2", "3")])
def test_transporte_recusa_ambiente_errado_antes_da_rede(xml_amb, destino):
    with patch.object(sefaz, "HTTPSConnection") as conexao:
        with pytest.raises(ValueError):
            sefaz._autorizar_sp(nota(xml_amb), "1", ssl.create_default_context(), tp_amb=destino)
        conexao.assert_not_called()


def test_producao_recusa_resposta_homologacao():
    with pytest.raises(sefaz.RetornoAutorizacaoInconclusivo):
        sefaz.interpretar_retorno(retorno(), CHAVE, tp_amb="1")
    with pytest.raises(sefaz.RetornoAutorizacaoInconclusivo):
        sefaz.interpretar_retorno(retorno().replace(b"<tpAmb>2</tpAmb>", b"<tpAmb>1</tpAmb>"), CHAVE)


def test_consulta_producao_sp_sem_transmissao_nfe():
    xml = f'<Envelope xmlns="http://www.w3.org/2003/05/soap-envelope"><Body><retConsSitNFe xmlns="{NS_NFE}"><tpAmb>1</tpAmb><cStat>217</cStat><xMotivo>Nao localizada</xMotivo><chNFe>{CHAVE}</chNFe></retConsSitNFe></Body></Envelope>'.encode()
    resposta = Mock(status=200)
    resposta.read.return_value = xml
    with patch.object(sefaz, "HTTPSConnection") as conexao:
        conexao.return_value.getresponse.return_value = resposta
        resultado = sefaz._consultar_sp(CHAVE, ssl.create_default_context(), tp_amb="1")
        assert resultado.status == "217"
        conexao.assert_called_once_with("nfe.fazenda.sp.gov.br", timeout=45, context=conexao.call_args.kwargs["context"])
        req = conexao.return_value.request.call_args
        assert req.args == ("POST", "/ws/nfeconsultaprotocolo4.asmx")
        assert b"<tpAmb>1</tpAmb>" in req.kwargs["body"]
        assert b"<enviNFe" not in req.kwargs["body"]
    with pytest.raises(sefaz.RetornoAutorizacaoInconclusivo):
        sefaz.interpretar_consulta(xml, CHAVE)
