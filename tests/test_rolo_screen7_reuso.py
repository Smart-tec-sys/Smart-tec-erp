"""Testes isolados (SQLite temporário), sem conexão ao banco local."""
import pytest
from decimal import Decimal
from app.models.produto import ProdutoDB
from app.services.rolo_receita import simular_rolo_catalogo
from app.services.rolo_simulacao import RoloSimulacaoInput
from app.services.composicao_comercial import MULTIPLICADORES, _dinheiro
from test_rolo_picasso import picasso, ativar, configurar_screen_importado  # noqa: F401


def _produto7(db):
    p = ProdutoDB(
        id=7, empresa_id=1, nome="ROLO SCREEN 3% IMPORTADO",
        grupo_produto="PERSIANAS", grupo_tecnico="PERSIANA_ROLO",
        modelo_tecnico="ROLO", tipo_produto="Produto Fabricado",
        unidade_venda="M2", situacao="Ativo", custo_final=75, valor_custo=75,
    )
    # Objeto transitorio: o fixture Picasso ja usa o ID 7 em SQLite.
    # A simulacao recebe o produto diretamente, sem INSERT nem colisao.
    return p


@pytest.mark.parametrize("cor", ["BRANCO", "BEGE", "CINZA", "PRETO"])
@pytest.mark.parametrize("perfil", ["DECORADOR", "VAREJO", "CONSUMIDOR_FINAL"])
def test_id7_reutiliza_mecanica_sem_herdar_preco_do_84(picasso, cor, perfil):
    db, _ = picasso
    ativar(picasso)
    configurar_screen_importado(db)
    produto = _produto7(db)
    resultado = simular_rolo_catalogo(db, produto, RoloSimulacaoInput(
        produto_id=7, largura=1.2, altura=2, quantidade=1,
        cor=cor, perfil_comercial=perfil, acionamento="manual"), 1)
    preco_tecnico = _dinheiro(
        Decimal(str(resultado["custo_tecnico"])) * MULTIPLICADORES[perfil]
        / Decimal(str(resultado["area_faturavel_m2"])))

    referencia_propria = _dinheiro(
        Decimal("75") * MULTIPLICADORES[perfil])

    referencia_id84 = _dinheiro(
        Decimal("60") * MULTIPLICADORES[perfil])

    assert referencia_propria > referencia_id84
    assert resultado["preco_unitario"] == max(
        preco_tecnico, referencia_propria)

    origem_esperada = (
        "TABELA_COMERCIAL_PROTEGIDA"
        if referencia_propria > preco_tecnico
        else "RECEITA_TECNICA_EMPRESA"
    )

    assert resultado["origem_preco"] == origem_esperada
    assert produto.custo_final == 75
    assert produto.valor_custo == 75
    assert resultado["custo_tecnico"] > 0
    assert resultado["componentes_tecnicos"]["tecido"]["cor"] == cor
    assert len(resultado["fabricacao_por_peca"]["componentes"]) == 10
    assert resultado["receita"]["custeio_tecido"] == "AREA_CORTE"


def test_id7_sem_receita_motorizada_continua_bloqueado(picasso):
    db, _ = picasso
    ativar(picasso)
    configurar_screen_importado(db)
    produto = _produto7(db)
    with pytest.raises(ValueError, match="motorizad"):
        simular_rolo_catalogo(db, produto, RoloSimulacaoInput(
            produto_id=7, largura=1.2, altura=2, quantidade=1,
            cor="BRANCO", acionamento="motorizado"), 1)
