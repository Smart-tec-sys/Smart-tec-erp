"""Regressão da revisão comercial da venda, em SQLite descartável."""
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import text

from app.models.pedido import PedidoDB
from app.models.financeiro_cadastros import FormaPagamentoDB
from app.schemas.pedido import PedidoEdicaoCompleta
from app.services import pedido_service as service
from app.tenant.context import TenantContext
from test_cliente_final_revenda_10l29b import ClienteFinalTests


@pytest.fixture
def context():
    fixture = ClienteFinalTests()
    fixture.setUp()
    try:
        fixture.db.add_all([
            FormaPagamentoDB(id=1, empresa_id=1, nome="PIX", tipo="PIX", ativo=True, disponivel_para="AMBOS"),
            FormaPagamentoDB(id=2, empresa_id=1, nome="Cartão crédito", tipo="CARTAO", ativo=True, disponivel_para="RECEBER"),
            FormaPagamentoDB(id=3, empresa_id=2, nome="Outro PIX", tipo="PIX", ativo=True, disponivel_para="AMBOS"),
        ])
        fixture.db.commit()
        budget = fixture.budget(cliente_id=4, status="APROVADO", perfil_comercial="VAREJO",
            itens=[dict(tipo_item="SERVICO", descricao="Instalação", quantidade=1, preco_unitario=7454.71)],
            pagamento_modalidade="PARCELADO", pagamento_numero_parcelas=3,
            pagamento_intervalo_dias=30, pagamento_primeiro_vencimento="2026-12-31",
            pagamento_parcelas=[dict(numero=i+1, tipo="PARCELA", valor=v, forma_pagamento_id=2, vencimento=d)
                for i,(v,d) in enumerate([(2484.90,"2026-12-31"),(2484.90,"2027-01-30"),(2484.91,"2027-03-01")])])
        sale = service.converter_orcamento(fixture.db, budget.id, fixture.tenant)
        yield fixture, sale
    finally:
        fixture.tearDown()


def payload(sale, **changes):
    d = dict(cliente_id=sale["cliente_id"], perfil_comercial=sale["perfil_comercial"],
             status=sale["status"], atualizado_em_esperado=sale["atualizado_em"],
             data_venda=sale["data_venda"], prazo_entrega=sale["prazo_entrega"],
             canal_venda=sale["canal_venda"], itens=sale["itens"],
             pagamento_modalidade="ENTRADA_SALDO", pagamento_numero_parcelas=2,
             pagamento_intervalo_dias=15, pagamento_primeiro_vencimento="2026-12-31",
             pagamento_parcelas=[
                dict(numero=1,tipo="ENTRADA",valor="3727.35",vencimento="2026-12-31",forma_pagamento_id=1),
                dict(numero=2,tipo="SALDO",valor="3727.36",vencimento="2027-01-15",forma_pagamento_id=2)])
    d.update(changes)
    return PedidoEdicaoCompleta(**d)


def test_payment_edit_preserves_sale_quote_and_items(context):
    f, sale = context
    with patch.object(service, "_verificar_vinculos_exclusao") as check:
        result = service.editar_completo(f.db, sale["id"], f.tenant, payload(sale))
        check.assert_called_once()
    assert result["id"] == sale["id"]
    assert result["numero"] == sale["numero"]
    assert result["orcamento_id"] == sale["orcamento_id"]
    assert result["itens"][0]["id"] == sale["itens"][0]["id"]
    assert result["total_cliente_final"] == Decimal("7454.71")
    assert [(p["tipo"],p["valor"],p["forma_pagamento_id"]) for p in result["pagamento_parcelas"]] == [
        ("ENTRADA",Decimal("3727.35"),1),("SALDO",Decimal("3727.36"),2)]
    assert result["pagamento_parcelas"][1]["vencimento"] == date(2027,1,15)
    assert f.db.get(PedidoDB, sale["id"]).orcamento.pagamento_modalidade == "PARCELADO"


@pytest.mark.parametrize("reason", ["stale","linked","other_company","wrong_sum","foreign_method","omitted_item","production"])
def test_failed_edit_never_alters_payment(context, reason):
    f, sale = context
    data = payload(sale)
    tenant = f.tenant
    if reason == "stale":
        data.atualizado_em_esperado = datetime(2000,1,1)
    elif reason == "other_company":
        tenant = TenantContext(empresa_id=2)
    elif reason == "wrong_sum":
        data.pagamento_parcelas[1].valor = Decimal("3000")
    elif reason == "foreign_method":
        data.pagamento_parcelas[0].forma_pagamento_id = 3
    elif reason == "omitted_item":
        data.itens = [data.itens[0].model_copy(update={"id": None})]
    elif reason == "production":
        f.db.get(PedidoDB, sale["id"]).producao_aprovado_em = datetime(2026,12,31)
        f.db.commit()
        data.atualizado_em_esperado = f.db.get(PedidoDB,sale["id"]).atualizado_em
    with patch.object(service,"_verificar_vinculos_exclusao",side_effect=ValueError("financeiro vinculado") if reason=="linked" else None):
        if reason == "other_company":
            assert service.editar_completo(f.db,sale["id"],tenant,data) is None
        else:
            with pytest.raises(ValueError):
                service.editar_completo(f.db,sale["id"],tenant,data)
    actual = service.obter(f.db,sale["id"],f.tenant)
    assert actual["pagamento_modalidade"] == "PARCELADO"
    assert len(actual["pagamento_parcelas"]) == 3
    assert actual["total_cliente_final"] == Decimal("7454.71")


def test_add_service_recalculates_payment_and_preserves_original_item(context):
    f,sale = context
    data=payload(sale)
    data.itens.append(data.itens[0].model_copy(update={"id":None,"descricao":"Serviço adicional","preco_unitario":100,"subtotal":100}))
    data.pagamento_parcelas[1].valor=Decimal("3827.36")
    with patch.object(service,"_verificar_vinculos_exclusao"):
        result=service.editar_completo(f.db,sale["id"],f.tenant,data)
    assert result["total_cliente_final"] == Decimal("7554.71")
    assert len(result["itens"]) == 2
    assert result["itens"][0]["id"] == sale["itens"][0]["id"]
