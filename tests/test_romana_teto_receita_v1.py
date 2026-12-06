"""Regressoes da receita Romana Teto V1, com custos sinteticos e sem banco."""
from copy import deepcopy
from decimal import Decimal

import pytest

from app.services.romana_teto_calculo_producao import (
    RomanaTetoEntrada, calcular_romana_teto,
)
from app.services.romana_teto_receita import (
    COMPONENTES_MANUAL_BASTAO, calcular_custo_industrial,
    custo_unitario, validar_componentes,
)


def componentes_sinteticos():
    itens = {
        nome: {
            "produto_id": 10000 + indice,
            "origem": "TESTE_SINTETICO",
            "unidade_tecnica": unidade,
            "validado": True,
            "preco_compra": "1",
            "unidades_por_compra": "1",
            "ipi_percentual": "0",
        }
        for indice, (nome, unidade) in enumerate(COMPONENTES_MANUAL_BASTAO.items())
    }
    itens["guia_corda"]["produto_id"] = 667
    itens["rolete_bastao"].update(referencia="AC635", cor="BRANCO")
    itens["argola"].update(
        referencia="1121", preco_compra="21.50", unidades_por_compra="100",
    )
    return itens


def fabricacao(modulos=1, largura=0.70):
    return calcular_romana_teto(RomanaTetoEntrada(
        largura_modulo_m=largura, comprimento_avanco_m=5,
        quantidade_modulos=modulos, acionamento="MANUAL_BASTAO",
    ))


def complementos(itens=None, **campos):
    configuracao = {
        "homologado": True,
        "origem": "APROVACAO_SINTETICA_DE_TESTE",
        "itens": itens if itens is not None else [
            {"nome": "Custo por modulo de teste", "valor": "2.50", "base": "POR_MODULO"},
            {"nome": "Custo total de teste", "valor": "8", "base": "TOTAL"},
        ],
    }
    configuracao.update(campos)
    return configuracao


def test_embalagem_argola_e_ipi_preservados_sem_frete():
    assert custo_unitario("21.50", "100", "0") == Decimal("0.215")
    assert custo_unitario("100", "50", "3.25") == Decimal("2.065")
    componentes = componentes_sinteticos()
    componentes["argola"]["frete"] = "9999"
    resultado = calcular_custo_industrial(fabricacao(), componentes)
    argola = next(i for i in resultado["itens"] if i["componente"] == "argola")
    assert argola["quantidade"] == 34
    assert argola["custo_unitario"] == 0.215
    assert argola["subtotal"] == 7.31


def test_todas_varetas_recebem_guias_e_receita_escala_16_uma_vez():
    resultado = calcular_custo_industrial(fabricacao(16), componentes_sinteticos())
    itens = {item["componente"]: item for item in resultado["itens"]}
    esperadas = {
        "tecido": 62.72, "trilho": 160, "vareta": 179.2,
        "deslizante": 512, "tampa_vareta": 512, "base_conica": 22.4,
        "tampa_base": 64, "guia_corda": 512, "argola": 544, "puxador": 16,
        "espaguete_25": 179.2, "espaguete_30": 22.4, "rolete_bastao": 24,
        "tampa_rolete": 16, "gancho_acionamento": 16,
    }
    assert {nome: item["quantidade"] for nome, item in itens.items()} == esperadas
    assert itens["argola"]["subtotal"] == 116.96
    assert resultado["custo_materiais"] == 2414.88
    assert resultado["custo_industrial"] is None
    assert resultado["status"] == "MATERIAIS_CALCULADOS"


@pytest.mark.parametrize("campo", ["preco_compra", "unidades_por_compra", "ipi_percentual"])
def test_custos_obrigatorios_ausentes_viram_pendencia_sem_keyerror(campo):
    componentes = componentes_sinteticos()
    del componentes["trilho"][campo]
    assert validar_componentes(componentes) == ["trilho"]
    resultado = calcular_custo_industrial(fabricacao(), componentes)
    assert resultado["status"] == "PENDENTE"
    assert resultado["itens"] == []
    assert resultado["custo_industrial"] is None


@pytest.mark.parametrize("campo,valor", [
    ("preco_compra", None), ("preco_compra", "texto"),
    ("preco_compra", "NaN"), ("preco_compra", "Infinity"),
    ("preco_compra", "0"), ("preco_compra", "-1"),
    ("unidades_por_compra", "0"), ("unidades_por_compra", "-1"),
    ("unidades_por_compra", "NaN"), ("ipi_percentual", "101"),
    ("ipi_percentual", "-1"), ("ipi_percentual", "Infinity"),
])
def test_custos_invalidos_sao_rejeitados(campo, valor):
    componentes = componentes_sinteticos()
    componentes["vareta"][campo] = valor
    assert validar_componentes(componentes) == ["vareta"]


def test_guia_homologada_na_receita_independe_do_id():
    componentes = componentes_sinteticos()
    assert validar_componentes(componentes) == []
    componentes["guia_corda"].update(
        produto_id=2524, preco_compra="0.30", unidades_por_compra="1",
        ipi_percentual="9.75", origem="ACAO TABELA 2 GARRA BRANCA",
    )
    assert validar_componentes(componentes) == []
    resultado = calcular_custo_industrial(fabricacao(), componentes)
    guia = next(item for item in resultado["itens"] if item["componente"] == "guia_corda")
    assert guia["quantidade"] == 32
    assert guia["custo_unitario"] == 0.32925
    assert guia["subtotal"] == 10.54
    componentes["guia_corda"]["validado"] = False
    assert validar_componentes(componentes) == ["guia_corda"]


@pytest.mark.parametrize("nome,campos", [
    ("rolete_bastao", {"referencia": "AC777"}),
    ("rolete_bastao", {"cor": "AZUL"}),
    ("rolete_bastao", {"descricao": "Bastao acrilico transparente"}),
    ("tampa_rolete", {"referencia_rolete": "AC777"}),
    ("argola", {"referencia": "999"}),
    ("argola", {"preco_compra": "22.50"}),
    ("argola", {"ipi_percentual": "3.25"}),
])
def test_metadados_divergentes_da_identidade_homologada(nome, campos):
    componentes = componentes_sinteticos()
    componentes[nome].update(campos)
    assert validar_componentes(componentes) == [nome]


def test_metadados_opcionais_nao_inventam_ids_ou_custos():
    componentes = componentes_sinteticos()
    del componentes["rolete_bastao"]["referencia"]
    del componentes["rolete_bastao"]["cor"]
    del componentes["argola"]["referencia"]
    assert validar_componentes(componentes) == []


def test_custos_complementares_somente_homologados_com_bases_explicitas():
    configuracao = complementos()
    copia = deepcopy(configuracao)
    resultado = calcular_custo_industrial(
        fabricacao(16), componentes_sinteticos(), configuracao,
    )
    assert configuracao == copia
    assert resultado["status"] == "CUSTO_INDUSTRIAL_CALCULADO"
    assert resultado["pendencias"] == []
    assert resultado["custo_materiais"] == 2414.88
    assert resultado["custo_complementar"] == 48
    assert resultado["custo_industrial"] == 2462.88
    assert [i["subtotal"] for i in resultado["custos_complementares"]] == [40, 8]
    assert all(i["origem"] == configuracao["origem"]
               for i in resultado["custos_complementares"])


@pytest.mark.parametrize("configuracao", [
    {}, [], complementos(homologado=False), complementos(origem=" "),
    complementos(itens=[]),
    complementos(itens=[{"nome": "Teste", "valor": "1", "base": "M2"}]),
    complementos(itens=[{"nome": "Teste", "valor": "-1", "base": "TOTAL"}]),
    complementos(itens=[{"nome": "Teste", "valor": "NaN", "base": "TOTAL"}]),
    complementos(itens=[{"nome": "Teste", "base": "TOTAL"}]),
])
def test_complemento_invalido_preserva_materiais_sem_liberar_industrial(configuracao):
    resultado = calcular_custo_industrial(
        fabricacao(16), componentes_sinteticos(), configuracao,
    )
    assert resultado["status"] == "MATERIAIS_CALCULADOS"
    assert resultado["custo_materiais"] == 2414.88
    assert resultado["custo_industrial"] is None
    assert resultado["pendencias"] == [
        "custos_industriais_complementares_nao_homologados_ou_invalidos",
    ]


def test_complemento_zero_precisa_ser_explicito_e_homologado():
    resultado = calcular_custo_industrial(
        fabricacao(), componentes_sinteticos(),
        complementos(itens=[{"nome": "Isencao de teste", "valor": "0", "base": "TOTAL"}]),
    )
    assert resultado["custo_complementar"] == 0
    assert resultado["custo_industrial"] == resultado["custo_materiais"]


def test_avaliacao_estrutural_impede_custo_industrial_mesmo_com_complemento():
    resultado = calcular_custo_industrial(
        fabricacao(largura=1.21), componentes_sinteticos(), complementos(),
    )
    assert resultado["status"] == "PENDENTE"
    assert resultado["pendencias"] == ["avaliacao_trilho_central"]
    assert resultado["custo_industrial"] is None
