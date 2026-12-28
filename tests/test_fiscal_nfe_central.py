"""Consulta fiscal central: dados artificiais, sem chamadas à SEFAZ."""
from datetime import datetime, timezone

from app.models.empresa_usuario import EmpresaUsuarioDB
from app.models.fiscal import DocumentoFiscalDB, EmissaoFiscalDB, EstabelecimentoFiscalDB
from app.models.pedido import PedidoDB
from test_fiscal_infra import infra, est  # noqa: F401
from test_fiscal_preparacao import fiscal  # noqa: F401


def _documento(ident, estabelecimento, ambiente, numero, *, empresa=1, pedido=1, tipo="NFE",
               status="ASSINADO", nome=None, instante=None):
    return DocumentoFiscalDB(id=ident, empresa_id=empresa, estabelecimento_id=estabelecimento,
        pedido_id=pedido, usuario_id=1, idempotencia=f"central-{ident}", requisicao_hash="0" * 64,
        snapshot={"venda": {"numero_venda": "VEN-ENSAIO" if empresa == 1 else "VEN-ALHEIA",
            "destinatario_fiscal": {"nome": nome} if nome else None,
            "total_fiscal_nfe": "160.00", "total_comercial_venda": "200.00"},
            "estabelecimento": {"configuracao": {"segredo": "NUNCA MOSTRAR"}}},
        tipo=tipo, modelo="55" if tipo == "NFE" else "65", ambiente=ambiente,
        serie=1, numero=numero, status=status, xml_assinado=b"XML NAO DEVE SAIR NA LISTA",
        chave=str(ident).zfill(44), criado_em=instante or datetime(2026, 12, 18, 1, tzinfo=timezone.utc))


def test_listagem_fiscal_isolada_filtrada_sem_transmitir(infra):
    db, venda, _, _, client = infra
    ident = est(infra)
    outro = EstabelecimentoFiscalDB(empresa_id=2, cnpj="00000000000000", nome="Outra empresa", configuracao={})
    db.add_all([outro, EmpresaUsuarioDB(empresa_id=2, usuario_id=1, papel="OWNER", ativo=True),
                PedidoDB(id=2, empresa_id=2, numero="VEN-ALHEIA", cliente_id=2, perfil_comercial="VAREJO")])
    db.flush()
    db.add_all([
        _documento(1, ident, "HOMOLOGACAO", 7),
        _documento(2, ident, "PRODUCAO", 7, nome="Destinatário Revisado",
                   instante=datetime(2026, 12, 18, 15, tzinfo=timezone.utc)),
        _documento(3, ident, "HOMOLOGACAO", 9, tipo="NFCE"),
        _documento(4, ident, "HOMOLOGACAO", None, status="PREPARADO"),
        _documento(5, outro.id, "HOMOLOGACAO", 10, empresa=2, pedido=2, nome="NAO EXIBIR"),
    ])
    db.flush()
    db.add_all([
        EmissaoFiscalDB(empresa_id=1, documento_id=1, pedido_id=1, ambiente="HOMOLOGACAO", status="AUTORIZADA",
            protocolo="123456789000000", codigo_sefaz="100", motivo_sefaz="Autorizacao simulada",
            xml_autorizado=b"XML AUTORIZADO TESTE", criado_em=datetime(2026, 12, 18, 2, tzinfo=timezone.utc)),
        EmissaoFiscalDB(empresa_id=1, documento_id=2, pedido_id=1, ambiente="PRODUCAO", status="INCONCLUSIVA",
            criado_em=datetime(2026, 12, 18, 16, tzinfo=timezone.utc)),
    ])
    db.commit()
    url = "/fiscal/infra/documentos"
    resposta = client.get(url)
    assert resposta.status_code == 200, resposta.text
    assert resposta.headers["cache-control"] == "no-store"
    dados = resposta.json()
    assert dados["total"] == 2 and dados["empresa_id"] == 1
    prod, hom = dados["itens"]
    assert prod["situacao"] == "INCONCLUSIVO" and prod["cliente"] == "Destinatário Revisado"
    assert prod["data_registro"] == "2026-12-18" and not prod["arquivos_disponiveis"]
    assert hom["situacao"] == "AUTORIZADO" and hom["cliente"] == "Cliente Local"
    assert hom["data_registro"] == "2026-12-17" and hom["arquivos_disponiveis"]
    assert hom["total_fiscal"] == "160.00" and hom["numero"] == 7
    assert hom["protocolo"] == "123456789000000"
    assert "NUNCA MOSTRAR" not in resposta.text and "XML AUTORIZADO" not in resposta.text and "NAO EXIBIR" not in resposta.text
    assert client.get(url, params={"ambiente": "HOMOLOGACAO"}).json()["itens"] == [hom]
    assert client.get(url, params={"busca": "cliente local"}).json()["itens"] == [hom]
    assert client.get(url, params={"busca": "7"}).json()["total"] == 2
    assert client.get(url, params={"busca": "VEN-ENSAIO"}).json()["total"] == 2
    assert client.get(url, params={"busca": "%"}).json()["total"] == 0
    assert client.get(url, params={"inicio": "2026-12-17", "fim": "2026-12-17"}).json()["itens"] == [hom]
    assert client.get(url, params={"limite": 1, "pagina": 2}).json()["itens"] == [hom]
    assert client.get(url, params={"inicio": "2026-12-18", "fim": "2026-12-17"}).status_code == 409
    assert client.get(url, params={"ambiente": "INVALIDO"}).status_code == 422
    assert client.get("/fiscal/infra/documentos/5/xml-autorizado").status_code == 404
    # Mesmo um vínculo comercial inválido nunca pode exibir cliente de outro tenant.
    venda.cliente_id = 2
    db.commit()
    assert client.get(url, params={"ambiente": "HOMOLOGACAO"}).json()["itens"][0]["cliente"] is None
    # Todas as operações anteriores foram leitura: nenhum documento ou emissão novo.
    assert db.query(DocumentoFiscalDB).count() == 5
    assert db.query(EmissaoFiscalDB).count() == 2
    db.query(EmpresaUsuarioDB).filter_by(empresa_id=1).update({"papel": "USUARIO"})
    db.commit()
    assert client.get(url).status_code == 403
    assert client.get("/fiscal/infra/documentos/5/xml-autorizado").status_code == 403
