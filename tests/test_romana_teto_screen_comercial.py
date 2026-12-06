from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from test_orcamento_pagamentos import db, entrada, salvar  # noqa: F401
from app.models.produto import ProdutoDB
from app.models.empresa import EmpresaDB
from test_romana_teto_receita_v1 import componentes_sinteticos
from app.schemas.pedido import PedidoCreate
from app.services import orcamento_service, producao_service
from app.services.composicao_comercial import calcular_itens
from app.tenant.context import TenantContext


TENANT = TenantContext(empresa_id=1)


@pytest.fixture
def produto_screen(db):
    produto = ProdutoDB(
        id=4175, empresa_id=1, nome="ROMANA TETO SCREEN 0,8%",
        modelo_tecnico="ROMANA_TETO", familia_tecnica="ROMANA_TETO_SCREEN_08_ACAO",
        unidade_venda="M²", cor="BRANCO", situacao="Ativo",
        custo_final=0, valor_custo=0, valor_venda=0,
    )
    empresa = db.get(EmpresaDB, 1)
    configs = dict(empresa.configuracoes or {})
    configs["receitas_romana_teto_v1"] = {
        "4175:manual_bastao:BRANCO": {
            "produto_id": 4175,
            "cor": "BRANCO",
            "acionamento": "MANUAL_BASTAO",
            "status": "PENDENTE_VALIDACAO",
            "componentes": componentes_sinteticos(),
        }
    }
    empresa.configuracoes = configs
    db.add(produto)
    db.commit()
    return produto


def item_screen(**mudancas):
    item = {
        "produto_id": 4175, "descricao": "ROMANA TETO SCREEN 0,8%",
        "modelo_tecnico": "ROMANA_TETO", "unidade": "M²", "cor": "BRANCO",
        "quantidade": 16, "largura": 2, "altura": 2,
        "preco_unitario": 125, "preco_unitario_manual": True,
        "dados_tecnicos": {"romana_teto": {
            "acionamento": "MANUAL_BASTAO", "lado_comando": "DIREITA",
            "comprimento_bastao_m": 1.5,
        }},
    }
    item.update(mudancas)
    return item


def test_salvar_reabrir_editar_preserva_preco_e_dados(db, produto_screen):
    criado = salvar(db, entrada(itens=[item_screen()]))
    item = criado["itens"][0]
    assert (item["quantidade"], item["preco_unitario"], item["subtotal"]) == (16, 125, 8000)
    assert item["dados_tecnicos"]["romana_teto"]["comprimento_bastao_m"] == 1.5
    assert item["preco_unitario_manual"] is True
    db.expire_all()
    reaberto = orcamento_service.obter(db, criado["id"], TENANT)
    assert reaberto["itens"][0]["cor"] == "BRANCO"
    editado = dict(reaberto["itens"][0], largura=1, altura=1, recalcular=True)
    atualizado = orcamento_service.atualizar(db, criado["id"], entrada(itens=[editado]), TENANT)
    assert atualizado["itens"][0]["preco_unitario"] == 125
    assert atualizado["itens"][0]["subtotal"] == 3000
    assert atualizado["total_final"] == 3000
    db.expire_all()
    assert orcamento_service.obter(db, criado["id"], TENANT)["itens"][0]["subtotal"] == 3000
    assert db.get(ProdutoDB, 4175).custo_final == 0


def test_venda_manual_usa_a_mesma_base_comercial(db, produto_screen):
    banco = MagicMock()
    banco.query.return_value.filter.return_value.first.return_value = produto_screen
    banco.query.return_value.filter_by.return_value.one_or_none.return_value = db.get(EmpresaDB, 1)
    documento = SimpleNamespace(itens=[])
    calcular_itens(banco, documento, PedidoCreate(cliente_id=1, itens=[item_screen()]), 1, SimpleNamespace)
    assert documento.itens[0].preco_unitario == 125
    assert documento.itens[0].subtotal == 8000
    assert documento.total == 8000
    banco.commit.assert_not_called()


@pytest.mark.parametrize("mudancas,mensagem", [
    ({"preco_unitario_manual": False}, "custo_industrial_integral_nao_homologado"),
    ({"preco_unitario": 0}, "custo_industrial_integral_nao_homologado"),
    ({"cor": None}, "Selecione uma cor"),
    ({"cor": "PRETO"}, "Selecione uma cor"),
    ({"quantidade": 1.5}, "quantidade inteira"),
    ({"largura": 0}, "largura_modulo_m"),
    ({"dados_tecnicos": {"romana_teto": {"acionamento": "MOTORIZADA"}}}, "motorizada"),
])
def test_preco_manual_nao_contorna_validacoes(db, produto_screen, mudancas, mensagem):
    with pytest.raises(ValueError, match=mensagem):
        salvar(db, entrada(itens=[item_screen(**mudancas)]))


def test_fabricacao_bloqueada_mesmo_com_ficha_manual_conferida():
    peca = SimpleNamespace(id=1, pedido_item_id=10, modo_fabricacao="MANUAL_SUPERVISIONADA")
    ordem = SimpleNamespace(
        empresa_id=1, pecas=[peca],
        snapshot={"itens": [{"id": 10, "produto_id": 4175}], "perfil_comercial": "VAREJO"},
    )
    with patch.object(producao_service, "_validar_composicao_manual", return_value=({"componentes": []}, [])):
        _, pendencias = producao_service.avaliar(None, ordem)
    assert any("bloqueada para fabricação" in p for p in pendencias)
    outra = deepcopy(ordem)
    outra.snapshot["itens"][0]["produto_id"] = 4176
    with patch.object(producao_service, "_validar_composicao_manual", return_value=({}, [])):
        assert producao_service.avaliar(None, outra)[1] == []


def test_corrente_sem_receita_permanece_bloqueada(db, produto_screen):
    item = item_screen(dados_tecnicos={"romana_teto": {
        "acionamento": "MANUAL_CORRENTE",
        "lado_comando": "DIREITA",
        "comprimento_corrente_sem_fim_m": 1.75,
    }})
    with pytest.raises(ValueError, match="receita_nao_configurada"):
        salvar(db, entrada(itens=[item]))
