from typing import Literal

from pydantic import Field, model_validator

from app.schemas.fiscal import ConfiguracaoFiscal, DadosFiscais


class RevisaoItemServicoInput(DadosFiscais):
    item_id: int = Field(gt=0)
    encaminhamento: Literal["PENDENTE", "MERCADORIA_NFE", "SERVICO_NFSE"]
    fundamento: str = Field(min_length=20, max_length=2000)


class ComposicaoFiscalInput(DadosFiscais):
    incluir_comissao_revenda: bool = False
    itens_servico_para_rateio: list[int] = Field(default_factory=list, max_length=990)
    ratear_desconto_venda: bool = False
    confirmacao_responsavel_fiscal: Literal[True]
    confirmacao_sem_nfse: bool = False
    fundamento: str = Field(min_length=20, max_length=2000)

    @model_validator(mode="after")
    def validar_composicao(self):
        if len(set(self.itens_servico_para_rateio)) != len(self.itens_servico_para_rateio):
            raise ValueError("A composição fiscal contém itens de serviço duplicados.")
        if any(item_id <= 0 for item_id in self.itens_servico_para_rateio):
            raise ValueError("A composição fiscal contém identificador de serviço inválido.")
        if self.itens_servico_para_rateio and not self.confirmacao_sem_nfse:
            raise ValueError("Confirme que as instalações selecionadas não foram documentadas em NFS-e.")
        if not self.incluir_comissao_revenda and not self.itens_servico_para_rateio:
            raise ValueError("Selecione ao menos um componente para a composição fiscal.")
        return self


class DestinatarioFiscalInput(DadosFiscais):
    nome: str = Field(min_length=2, max_length=255)
    documento: str = Field(min_length=11, max_length=18)
    logradouro: str = Field(min_length=1, max_length=255)
    numero: str = Field(min_length=1, max_length=30)
    bairro: str = Field(min_length=1, max_length=100)
    cidade: str = Field(min_length=1, max_length=100)
    estado: str = Field(pattern=r"^[A-Z]{2}$")
    cep: str = Field(pattern=r"^[0-9]{5}-?[0-9]{3}$")
    complemento: str | None = Field(default=None, max_length=150)
    codigo_municipio: str = Field(pattern=r"^[0-9]{7}$")
    indicador_ie: Literal["1", "2", "9"]
    inscricao_estadual: str | None = Field(default=None, min_length=2, max_length=14)


class EstabelecimentoInput(DadosFiscais):
    cnpj: str = Field(pattern=r"^[0-9]{14}$")
    nome: str = Field(min_length=2, max_length=255)
    configuracao: ConfiguracaoFiscal


class NumeracaoInput(DadosFiscais):
    ambiente: Literal["HOMOLOGACAO", "PRODUCAO"]
    modelo: Literal["55", "65"]
    serie: int = Field(strict=True, ge=0, le=999)
    proximo_numero: int = Field(strict=True, ge=1, le=999999999)


class CaracteristicasNcm(DadosFiscais):
    descricao: str = Field(min_length=3, max_length=1000)
    composicao: str = Field(min_length=3, max_length=1000)
    finalidade: str = Field(min_length=3, max_length=1000)
    tipo: str = Field(min_length=2, max_length=200)
    funcionamento: str = Field(min_length=3, max_length=1000)


class AprovarNcmInput(DadosFiscais):
    versao_id: int = Field(gt=0)
    codigo: str = Field(pattern=r"^[0-9]{8}$")
    caracteristicas: CaracteristicasNcm
    origem: str = Field(min_length=5, max_length=500)
    justificativa: str = Field(min_length=10, max_length=2000)


class PrepararDocumentoInput(DadosFiscais):
    pedido_id: int = Field(gt=0)
    estabelecimento_id: int = Field(gt=0)
    tipo: Literal["NFE", "NFCE"] = "NFE"
    idempotencia: str = Field(min_length=16, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    referencia_preparacao: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    destinatario_fiscal: DestinatarioFiscalInput | None = None
    revisao_itens_servico: list[RevisaoItemServicoInput] = Field(default_factory=list, max_length=990)
    composicao_fiscal: ComposicaoFiscalInput | None = None
    reemitir_documento_id: int | None = Field(default=None, gt=0)
    fundamento_reemissao: str | None = Field(default=None, min_length=20, max_length=2000)


class PrepararVendaFiscalInput(DadosFiscais):
    tipo_documento: Literal["NFE", "NFSE", "NFCE"] = "NFE"
    estabelecimento_id: int = Field(gt=0)
    destinatario_fiscal: DestinatarioFiscalInput | None = None
    revisao_itens_servico: list[RevisaoItemServicoInput] = Field(default_factory=list, max_length=990)
    composicao_fiscal: ComposicaoFiscalInput | None = None


class ValidarXmlInput(DadosFiscais):
    xml: str = Field(min_length=100, max_length=2000000)
    revisao_fiscal_confirmada: Literal[True]
    xml_sha256_conferido: str = Field(pattern=r"^[a-f0-9]{64}$")
    fundamento_revisao: str = Field(min_length=20, max_length=2000)
    tributacao_itens: list["TributacaoItemRevisada"] = Field(min_length=1, max_length=990)


class ConfirmarEmissaoProducaoInput(DadosFiscais):
    autorizo_transmissao: Literal[True]
    xml_assinado_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class TributacaoItemRevisada(DadosFiscais):
    item_id: int = Field(gt=0)
    cfop: str = Field(pattern=r"^[1-7][0-9]{3}$")
    cst_csosn: str = Field(pattern=r"^([0-9]{2}|[0-9]{3})$")
    origem: str = Field(pattern=r"^[0-8]$")


class ItemXmlNfeRevisado(TributacaoItemRevisada):
    gtin: str = Field(min_length=8, max_length=14)
    gtin_tributavel: str = Field(min_length=8, max_length=14)
    unidade_tributavel: str = Field(min_length=1, max_length=6)
    quantidade_tributavel: str = Field(pattern=r"^[0-9]{1,11}(\.[0-9]{1,4})?$")
    valor_unitario_tributavel: str = Field(pattern=r"^[0-9]{1,11}(\.[0-9]{1,10})?$")
    imposto_xml: str = Field(min_length=20, max_length=100000)


class GerarXmlNfeInput(DadosFiscais):
    revisao_fiscal_confirmada: Literal[True]
    fundamento_revisao: str = Field(min_length=20, max_length=2000)
    codigo_municipio_destinatario: str = Field(pattern=r"^[0-9]{7}$")
    indicador_ie_destinatario: Literal["1", "2", "9"]
    ie_destinatario: str | None = Field(default=None, min_length=2, max_length=14)
    tipo_operacao: Literal["0", "1"]
    destino_operacao: Literal["1", "2"]
    finalidade: Literal["1", "2", "3", "4"]
    consumidor_final: Literal["0", "1"]
    presenca: Literal["0", "1", "2", "3", "4", "5", "9"]
    intermediador: Literal["0", "1"] | None = None
    formato_danfe: Literal["1", "2"]
    modalidade_frete: Literal["0", "1", "2", "3", "4", "9"]
    itens: list[ItemXmlNfeRevisado] = Field(min_length=1, max_length=990)
    total_xml: str = Field(min_length=20, max_length=100000)
    pagamento_xml: str = Field(min_length=20, max_length=100000)


ValidarXmlInput.model_rebuild()


class RegistrarEventoNfeInput(DadosFiscais):
    tipo: Literal["CANCELAMENTO", "CCE"]
    texto: str = Field(min_length=15, max_length=1000)
    confirmacao: Literal[True]
    chave: str = Field(pattern=r"^[0-9]{44}$")
