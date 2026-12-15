"""Contratos da preparação fiscal; não representam autorização tributária."""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


TipoDocumentoFiscal = Literal["NFE", "NFSE", "NFCE"]
AmbienteFiscal = Literal["HOMOLOGACAO", "PRODUCAO"]


class DadosFiscais(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EnderecoFiscal(DadosFiscais):
    logradouro: str | None = Field(default=None, max_length=255)
    numero: str | None = Field(default=None, max_length=30)
    bairro: str | None = Field(default=None, max_length=100)
    complemento: str | None = Field(default=None, max_length=150)
    cidade: str | None = Field(default=None, max_length=100)
    uf: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    cep: str | None = Field(default=None, pattern=r"^[0-9]{8}$")
    codigo_municipio: str | None = Field(default=None, pattern=r"^[0-9]{7}$")


class OperacaoFiscal(DadosFiscais):
    ambiente: AmbienteFiscal | None = None
    serie: str | None = Field(default=None, min_length=1, max_length=20)
    proximo_numero: int | None = Field(default=None, strict=True, gt=0)
    natureza_operacao: str | None = Field(default=None, max_length=255)
    provedor: str | None = Field(default=None, pattern=r"^[a-z0-9_-]{1,60}$")


class ConfiguracaoFiscal(DadosFiscais):
    inscricao_estadual: str | None = Field(default=None, max_length=30)
    indicador_ie: Literal["CONTRIBUINTE", "ISENTO", "NAO_CONTRIBUINTE"] | None = None
    inscricao_municipal: str | None = Field(default=None, max_length=30)
    regime_tributario: Literal[
        "SIMPLES_NACIONAL", "SIMPLES_EXCESSO_SUBLIMITE", "REGIME_NORMAL", "MEI"
    ] | None = None
    cnaes: list[str] = Field(default_factory=list, max_length=100)
    endereco: EnderecoFiscal = Field(default_factory=EnderecoFiscal)
    # Somente referência opaca ao cofre; nunca chave, senha ou certificado em base64.
    certificado_referencia: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_/-]{1,150}$")
    documentos: dict[TipoDocumentoFiscal, OperacaoFiscal] = Field(default_factory=dict)


class PendenciaFiscal(BaseModel):
    codigo: str
    campo: str
    mensagem: str


class ItemPreparacaoFiscal(BaseModel):
    item_id: int
    tipo_item: str
    cadastro_id: int | None
    descricao: str | None
    unidade: str | None
    quantidade: Decimal | None
    area: Decimal | None = None
    quantidade_fiscal: Decimal | None = None
    unidade_fiscal: str | None = None
    preco_unitario: Decimal | None
    desconto: Decimal | None
    subtotal_comercial: Decimal | None
    desconto_fiscal: Decimal | None = None
    preco_unitario_fiscal: Decimal | None = None
    valor_bruto_fiscal: Decimal | None = None
    subtotal_fiscal: Decimal | None = None
    rateio_fiscal: dict[str, Decimal] = Field(default_factory=dict)
    ncm: str | None = None
    cest: str | None = None
    origem: str | None = None
    ncm_aprovacao_id: int | None = None
    ncm_versao_id: int | None = None


class ItemForaEscopoFiscal(BaseModel):
    item_id: int
    tipo_item: str
    descricao: str | None
    quantidade: Decimal | None
    preco_unitario: Decimal | None
    subtotal_comercial: Decimal | None
    encaminhamento_revisado: Literal["PENDENTE", "MERCADORIA_NFE", "SERVICO_NFSE"] | None = None
    fundamento_revisao: str | None = None
    incorporado_em_nfe: bool = False


class PreparacaoFiscal(BaseModel):
    empresa_id: int
    pedido_id: int
    estabelecimento_id: int | None = None
    numero_venda: str | None
    tipo_documento: TipoDocumentoFiscal
    modelo: Literal["55", "65"] | None
    ambiente_configurado: AmbienteFiscal | None
    status: Literal["PREPARACAO_CONSULTIVA"] = "PREPARACAO_CONSULTIVA"
    persistido: Literal[False] = False
    autorizado: Literal[False] = False
    apto_transmissao: Literal[False] = False
    numero_reservado: None = None
    referencia_preparacao: str
    total_comercial_venda: Decimal | None
    total_comercial_itens_selecionados: Decimal | None
    total_fiscal_nfe: Decimal | None = None
    composicao_fiscal: dict | None = None
    itens: list[ItemPreparacaoFiscal]
    itens_fora_escopo: list[int]
    itens_fora_escopo_detalhes: list[ItemForaEscopoFiscal] = Field(default_factory=list)
    destinatario_fiscal: dict | None = None
    revisao_itens_servico: list[dict] = Field(default_factory=list)
    pendencias: list[PendenciaFiscal]
    limites: list[str]
