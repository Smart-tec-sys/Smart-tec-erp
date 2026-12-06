import pytest

from app.services.romana_calculo_producao import (
    RomanaCalculoEntrada,
    TIPO_COMANDO_REDUCAO,
    TIPO_CORRENTE_JUTA_BOLA10_PERSONALIZADA,
    calcular_distribuicao_fabricacao_romana,
)
from app.technical.romana_manual_composition import (
    StatusRegraComposicao,
    preparar_composicao_romana_manual,
)


def _composicao(**alteracoes):
    entrada = RomanaCalculoEntrada(180, 200, 1, **alteracoes)
    calculo = calcular_distribuicao_fabricacao_romana(entrada)
    return calculo, preparar_composicao_romana_manual(calculo)


def test_composicao_reusa_calculos_sem_homologar_nem_liberar():
    calculo, proposta = _composicao()
    itens = {item.funcao_tecnica: item for item in proposta.itens}

    assert proposta.status == "NAO_HOMOLOGADA"
    assert proposta.liberacao_permitida is False
    assert proposta.bloqueios
    assert itens["VARETA_ROMANA"].quantidade_referencial == pytest.approx(
        calculo.quantidade_varetas * calculo.largura_vareta_cm / 100
    )
    assert itens["TAMPA_VARETA_ROMANA"].quantidade_referencial == calculo.quantidade_tampas_varetas
    assert itens["GUIA_CORDA_ROMANA"].quantidade_referencial == calculo.quantidade_guias_corda
    assert itens["ESPAGUETE_ROMANA_2_5MM"].quantidade_referencial == calculo.espaguete_romana_2_5_total_m
    assert itens["ESPAGUETE_BASE_ROMANA_3MM"].quantidade_referencial == calculo.espaguete_base_romana_3mm_total_m
    assert all(item.status_homologacao == "PENDENTE" for item in proposta.itens)
    assert all(item.aprovacao.aprovado_por is None for item in proposta.itens)


def test_componentes_sem_regra_de_consumo_nao_recebem_quantidade_inventada():
    _, proposta = _composicao()
    itens = {item.funcao_tecnica: item for item in proposta.itens}

    for codigo in (
        "TECIDO_ROMANA",
        "CABECEIRA_ROMANA",
        "EIXO_ROMANA",
        "BASE_ROMANA",
        "TAMPA_BASE_ROMANA",
        "CAVALETE_CARRETEL_ROMANA",
        "PENDULO_CORRENTE_ROMANA",
    ):
        assert itens[codigo].quantidade_referencial is None
        assert itens[codigo].status_regra is StatusRegraComposicao.SEM_REGRA_VALIDADA


def test_comandos_sao_alternativas_e_nao_sao_vinculados_a_ids_comerciais():
    _, normal = _composicao()
    normal_items = {item.funcao_tecnica: item for item in normal.itens}
    assert normal_items["COMANDO_NORMAL_ROMANA"].quantidade_referencial == 1
    assert normal_items["COMANDO_NORMAL_ROMANA"].selecionado_pelo_calculo
    assert normal_items["COMANDO_REDUCAO_ROMANA"].quantidade_referencial is None
    assert not normal_items["COMANDO_REDUCAO_ROMANA"].selecionado_pelo_calculo

    _, reducao = _composicao(tipo_comando=TIPO_COMANDO_REDUCAO)
    reduction_items = {item.funcao_tecnica: item for item in reducao.itens}
    assert reduction_items["COMANDO_REDUCAO_ROMANA"].quantidade_referencial == 1
    assert reduction_items["COMANDO_REDUCAO_ROMANA"].selecionado_pelo_calculo
    assert reduction_items["COMANDO_NORMAL_ROMANA"].quantidade_referencial is None
    assert not reduction_items["COMANDO_NORMAL_ROMANA"].selecionado_pelo_calculo
    assert not hasattr(reduction_items["COMANDO_NORMAL_ROMANA"], "produto_id")


def test_correntes_sao_alternativas_e_preservam_medida_como_referencia():
    _, pronta = _composicao()
    pronta_items = {item.funcao_tecnica: item for item in pronta.itens}
    pronta_item = pronta_items["CORRENTE_SEM_FIM_ROMANA_BOLA10"]
    assert pronta_item.quantidade_referencial == 1
    assert pronta_item.medida_referencial_m == 1.5
    assert pronta_item.selecionado_pelo_calculo
    assert pronta_items["CORRENTE_JUTA_BOLA10_PERSONALIZADA"].quantidade_referencial is None

    _, personalizada = _composicao(
        tipo_corrente=TIPO_CORRENTE_JUTA_BOLA10_PERSONALIZADA,
        medida_personalizada_m=2.2,
    )
    custom_items = {item.funcao_tecnica: item for item in personalizada.itens}
    assert custom_items["CORRENTE_JUTA_BOLA10_PERSONALIZADA"].quantidade_referencial == 2.2
    assert custom_items["CORRENTE_JUTA_BOLA10_PERSONALIZADA"].selecionado_pelo_calculo
    assert custom_items["CORRENTE_SEM_FIM_ROMANA_BOLA10"].quantidade_referencial is None


def test_rejeita_resultado_que_nao_veio_do_motor_romana():
    with pytest.raises(TypeError, match="RomanaFabricacaoResultado"):
        preparar_composicao_romana_manual({})
