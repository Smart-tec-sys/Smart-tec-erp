"""Composicao tecnica proposta para homologacao da Romana manual.

Este modulo transforma apenas as saidas do motor geometrico em requisitos
referenciais. Nao consulta produtos, grava equivalencias nem autoriza producao.
"""

from dataclasses import dataclass
from enum import Enum

from app.services.romana_calculo_producao import (
    RomanaFabricacaoResultado,
    TIPO_COMANDO_NORMAL,
    TIPO_CORRENTE_JUTA_BOLA10_PERSONALIZADA,
)
from app.technical.catalog import get_technical_function
from app.technical.units import TechnicalUnit


class StatusRegraComposicao(str, Enum):
    CALCULADA_NAO_HOMOLOGADA = "CALCULADA_NAO_HOMOLOGADA"
    SEM_REGRA_VALIDADA = "SEM_REGRA_VALIDADA"


@dataclass(frozen=True)
class AprovacaoTecnicaPendente:
    aprovado_por: str | None = None
    aprovado_em: str | None = None
    referencia_evidencia: str | None = None
    observacao: str | None = None


@dataclass(frozen=True)
class ItemComposicaoRomanaProposta:
    funcao_tecnica: str
    unidade: TechnicalUnit
    quantidade_referencial: float | None
    medida_referencial_m: float | None
    regra_existente: str
    status_regra: StatusRegraComposicao
    selecionado_pelo_calculo: bool = False
    status_homologacao: str = "PENDENTE"
    aprovacao: AprovacaoTecnicaPendente = AprovacaoTecnicaPendente()


@dataclass(frozen=True)
class ComposicaoRomanaProposta:
    status: str
    liberacao_permitida: bool
    itens: tuple[ItemComposicaoRomanaProposta, ...]
    bloqueios: tuple[str, ...]


def preparar_composicao_romana_manual(
    calculo: RomanaFabricacaoResultado,
) -> ComposicaoRomanaProposta:
    """Prepara requisitos de homologacao sem associar IDs comerciais."""
    if not isinstance(calculo, RomanaFabricacaoResultado):
        raise TypeError("calculo deve ser RomanaFabricacaoResultado")

    def item(
        codigo: str,
        quantidade: float | None,
        regra: str,
        *,
        status_regra: StatusRegraComposicao,
        medida_m: float | None = None,
        selecionado: bool = False,
    ) -> ItemComposicaoRomanaProposta:
        funcao = get_technical_function(codigo)
        return ItemComposicaoRomanaProposta(
            funcao_tecnica=funcao.codigo,
            unidade=funcao.unidade_tecnica,
            quantidade_referencial=quantidade,
            medida_referencial_m=medida_m,
            regra_existente=regra,
            status_regra=status_regra,
            selecionado_pelo_calculo=selecionado,
        )

    calculada = StatusRegraComposicao.CALCULADA_NAO_HOMOLOGADA
    pendente = StatusRegraComposicao.SEM_REGRA_VALIDADA
    corrente_personalizada = (
        calculo.tipo_corrente == TIPO_CORRENTE_JUTA_BOLA10_PERSONALIZADA
    )
    comando_normal = calculo.tipo_comando == TIPO_COMANDO_NORMAL

    itens = (
        item("TECIDO_ROMANA", None, "Consumo de tecido industrial nao definido.",
             status_regra=pendente),
        item(
            "VARETA_ROMANA",
            calculo.quantidade_varetas * calculo.largura_vareta_cm / 100,
            "Motor: quantidade_varetas x (largura_pronta - 1,5 cm); corte, "
            "compra e aproveitamento da barra de 6 m nao homologados.",
            status_regra=calculada,
        ),
        item(
            "TAMPA_VARETA_ROMANA",
            calculo.quantidade_tampas_varetas,
            "Motor: duas tampas por vareta; variante e aplicacao precisam "
            "de aprovacao.",
            status_regra=calculada,
        ),
        item("CABECEIRA_ROMANA", None, "Perfil/corte e comprimento comercial pendentes.",
             status_regra=pendente),
        item("EIXO_ROMANA", None, "Compatibilidade e corte do eixo pendentes.",
             status_regra=pendente),
        item("BASE_ROMANA", None, "Perfil/base e corte pendentes.",
             status_regra=pendente),
        item("TAMPA_BASE_ROMANA", None, "Produto e quantidade pendentes.",
             status_regra=pendente),
        item(
            "CAVALETE_CARRETEL_ROMANA",
            None,
            "Motor calcula linhas/cavaletes por faixa de largura, mas nao "
            "define quantidade de carretel/cavalete por produto.",
            status_regra=pendente,
        ),
        item(
            "GUIA_CORDA_ROMANA",
            calculo.quantidade_guias_corda,
            "Motor: guias nos passadores das varetas pares, conforme "
            "quantidade_cavaletes; correspondencia entre guia comum e guia "
            "da ultima vareta nao homologada.",
            status_regra=calculada,
        ),
        item(
            "CORDA_ROMANA_1MM",
            calculo.corda_total_m,
            "Motor fornece apenas referencia geometrica pela ultima vareta "
            "mais 5 cm por linha; consumo e produto comercial permanecem "
            "pendentes.",
            status_regra=calculada if calculo.corda_total_m is not None else pendente,
        ),
        item(
            "ESPAGUETE_ROMANA_2_5MM",
            calculo.espaguete_romana_2_5_total_m,
            "Motor: (quantidade_varetas + 1) x largura_vareta; unidade "
            "comercial e conversao RL/UN nao homologadas.",
            status_regra=calculada,
        ),
        item(
            "ESPAGUETE_BASE_ROMANA_3MM",
            calculo.espaguete_base_romana_3mm_total_m,
            "Motor: largura_pronta - 1 cm; unidade comercial e conversao "
            "RL/UN nao homologadas.",
            status_regra=calculada,
        ),
        item(
            "COMANDO_NORMAL_ROMANA",
            calculo.quantidade_comando if comando_normal else None,
            "Alternativa normal selecionada pelo motor; compatibilidade e "
            "fornecedor pendentes.",
            status_regra=calculada,
            selecionado=comando_normal,
        ),
        item(
            "COMANDO_REDUCAO_ROMANA",
            None if comando_normal else calculo.quantidade_comando,
            "Alternativa com reducao; compatibilidade e criterio de selecao "
            "pendentes.",
            status_regra=calculada,
            selecionado=not comando_normal,
        ),
        item(
            "CORRENTE_SEM_FIM_ROMANA_BOLA10",
            None if corrente_personalizada else calculo.quantidade_correntes,
            "Motor fornece medida de referencia por faixa de altura; produto "
            "pronto, comprimento e unidade comercial pendentes.",
            status_regra=calculada,
            medida_m=None if corrente_personalizada else calculo.medida_corrente_selecionada_m,
            selecionado=not corrente_personalizada,
        ),
        item(
            "CORRENTE_JUTA_BOLA10_PERSONALIZADA",
            calculo.medida_corrente_selecionada_m if corrente_personalizada else None,
            "Motor aceita medida personalizada informada; confirmacao de "
            "corte, fornecedor e unidade comercial pendente.",
            status_regra=calculada,
            selecionado=corrente_personalizada,
        ),
        item("PENDULO_CORRENTE_ROMANA", None, "Produto e regra de consumo pendentes.",
             status_regra=pendente),
    )
    return ComposicaoRomanaProposta(
        status="NAO_HOMOLOGADA",
        liberacao_permitida=False,
        itens=itens,
        bloqueios=tuple(
            f"{componente.funcao_tecnica}: homologacao tecnica pendente"
            for componente in itens
        ),
    )
