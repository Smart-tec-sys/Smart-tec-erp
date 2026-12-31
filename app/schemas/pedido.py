from app.schemas.orcamento import OrcamentoParcelaInput, OrcamentoInput
from pydantic import conint
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional, Literal

from pydantic import BaseModel, Field, root_validator


class ConverterOrcamentoInput(BaseModel):
    prazo_entrega: Optional[date] = None
    canal_venda: Optional[str] = None


class PedidoItemOut(BaseModel):
    id: int
    tipo_item: str
    produto_id: Optional[int] = None
    servico_id: Optional[int] = None
    descricao: Optional[str] = None
    codigo_interno: Optional[str] = None
    grupo_tecnico: Optional[str] = None
    modelo_tecnico: Optional[str] = None
    unidade: Optional[str] = None

    quantidade: Decimal
    largura: Decimal
    altura: Decimal
    area: Decimal

    preco_unitario: Decimal
    desconto: Decimal
    subtotal: Decimal

    observacao_item: Optional[str] = None
    material: Optional[str] = None
    cor: Optional[str] = None
    acionamento: Optional[str] = None
    lado_comando: Optional[str] = None
    ambiente: Optional[str] = None
    calculo_producao_status: Optional[str] = None
    dados_tecnicos: Optional[Any] = None


class ClienteFinalRevenda(BaseModel):
    cliente_final_nome: Optional[str] = None
    cliente_final_documento: Optional[str] = None
    cliente_final_telefone: Optional[str] = None
    cliente_final_email: Optional[str] = None
    cliente_final_endereco: Optional[str] = None
    producao_aprovado_por: Optional[str] = None
    producao_aprovado_em: Optional[datetime] = None
    producao_liberado_por: Optional[str] = None
    producao_liberado_em: Optional[datetime] = None
    producao_historico: list[dict[str, Any]] = Field(default_factory=list)


class PedidoParcelaOut(BaseModel):
    id: int
    numero: int
    tipo: Literal["PARCELA", "ENTRADA", "SALDO"]
    valor: Decimal
    vencimento: date
    forma_pagamento_id: int
    forma_pagamento_nome: str


class PedidoOut(ClienteFinalRevenda):
    id: int
    numero: Optional[str] = None
    empresa_id: Optional[int] = None
    cliente_id: Optional[int] = None
    orcamento_id: Optional[int] = None
    vendedor_id: Optional[int] = None
    parceiro_id: Optional[int] = None
    representante_id: Optional[int] = None

    status: Optional[str] = None
    perfil_comercial: str

    data_venda: Optional[date] = None
    prazo_entrega: Optional[date] = None
    canal_venda: Optional[str] = None

    total: Decimal
    desconto: Decimal
    total_final: Decimal

    percentual_parceiro: Optional[Decimal] = None
    incluir_rt: Optional[bool] = None
    tipo_rt: Optional[str] = None
    percentual_rt: Optional[Decimal] = None
    valor_rt: Optional[Decimal] = None
    incluir_taxa_bancaria: Optional[bool] = None
    taxa_bancaria_percentual: Optional[Decimal] = None
    valor_parceiro: Optional[Decimal] = None
    valor_taxa_bancaria: Optional[Decimal] = None
    total_cliente_final: Optional[Decimal] = None

    observacao: Optional[str] = None
    observacao_interna: Optional[str] = None

    criado_em: Optional[datetime] = None
    atualizado_em: Optional[datetime] = None

    pagamento_modalidade: Optional[str] = None
    pagamento_numero_parcelas: Optional[int] = None
    pagamento_intervalo_dias: Optional[int] = None
    pagamento_primeiro_vencimento: Optional[date] = None
    pagamento_parcelas: list[PedidoParcelaOut] = Field(default_factory=list)

    itens: list[PedidoItemOut] = []

class GerarContaReceberInput(BaseModel):
    vencimento: date
    categoria: Optional[str] = "VENDAS"
    observacao: Optional[str] = None


class ContaReceberOut(BaseModel):
    id: int
    pedido_id: int
    cliente_id: Optional[int] = None
    descricao: str
    valor: Decimal
    vencimento: date
    status: str
    categoria: Optional[str] = None
    observacao: Optional[str] = None

class PedidoServicoEdicao(BaseModel):
    class Config:
        extra = "forbid"
    id: Optional[int] = Field(default=None, gt=0)
    excluir: bool = False
    descricao: Optional[str] = Field(default=None, max_length=1000)
    observacao_item: Optional[str] = Field(default=None, max_length=4000)
    unidade: Optional[str] = Field(default=None, max_length=30)
    quantidade: Optional[Decimal] = Field(default=None, gt=0, max_digits=14, decimal_places=4)
    preco_unitario: Optional[Decimal] = Field(default=None, ge=0, max_digits=14, decimal_places=4)
    desconto: Optional[Decimal] = Field(default=None, ge=0, max_digits=14, decimal_places=2)

    @root_validator(skip_on_failure=True)
    def validar_edicao(cls, values):
        if values.get("excluir"):
            if values.get("id") is None:
                raise ValueError("Identifique o serviço a excluir.")
        elif (not str(values.get("descricao") or "").strip()
              or not str(values.get("unidade") or "").strip()
              or any(values.get(c) is None for c in ("quantidade", "preco_unitario", "desconto"))):
            raise ValueError("Preencha descrição, unidade, quantidade, preço e desconto do serviço.")
        return values


class PedidoServicosEdicao(BaseModel):
    class Config:
        extra = "forbid"
    atualizado_em: Optional[datetime] = Field(...)
    itens: list[PedidoServicoEdicao] = Field(min_length=1, max_length=500)


class PedidoUpdate(ClienteFinalRevenda):
    servicos_edicao: Optional[PedidoServicosEdicao] = None
    percentual_parceiro: Optional[Decimal] = None
    incluir_rt: Optional[bool] = None
    tipo_rt: Optional[str] = None
    percentual_rt: Optional[Decimal] = None
    valor_rt: Optional[Decimal] = None
    incluir_taxa_bancaria: Optional[bool] = None
    taxa_bancaria_percentual: Optional[Decimal] = None
    valor_parceiro: Optional[Decimal] = None
    valor_taxa_bancaria: Optional[Decimal] = None
    total_cliente_final: Optional[Decimal] = None
    # Campos omitidos permanecem intactos; null explícito remove o vínculo.
    class Config:
        extra = "forbid"
    cliente_id: Optional[int] = None
    vendedor_id: Optional[int] = None
    parceiro_id: Optional[int] = None
    representante_id: Optional[int] = None
    status: Optional[str] = None
    perfil_comercial: Optional[str] = None
    data_venda: Optional[date] = None
    prazo_entrega: Optional[date] = None
    canal_venda: Optional[str] = None
    observacao: Optional[str] = None
    observacao_interna: Optional[str] = None


class PedidoItemCreate(BaseModel):
    class Config:
        extra = "forbid"
    tipo_item: Literal["PRODUTO", "SERVICO"] = "PRODUTO"
    produto_id: Optional[int] = Field(default=None, gt=0)
    servico_id: Optional[int] = Field(default=None, gt=0)
    descricao: str = Field(min_length=1)
    codigo_interno: Optional[str] = None
    grupo_tecnico: Optional[str] = None
    modelo_tecnico: Optional[str] = None
    unidade: Optional[str] = None
    quantidade: Decimal = Field(default=1, gt=0)
    largura: Decimal = Field(default=0, ge=0)
    altura: Decimal = Field(default=0, ge=0)
    area: Decimal = Field(default=0, ge=0)
    preco_unitario: Decimal = Field(default=0, ge=0)
    preco_unitario_manual: bool = False
    desconto: Decimal = Field(default=0, ge=0)
    subtotal: Decimal = Field(default=0, ge=0)
    observacao_item: Optional[str] = None
    material: Optional[str] = None
    cor: Optional[str] = None
    acionamento: Optional[str] = None
    lado_comando: Optional[str] = None
    ambiente: Optional[str] = Field(default=None, max_length=200)
    calculo_producao_status: Optional[str] = None
    dados_tecnicos: Optional[dict] = None

    @root_validator(skip_on_failure=True)
    def validar_item(cls, values):
        if values.get("tipo_item") == "PRODUTO" and values.get("produto_id") is None:
            config = (values.get("dados_tecnicos") or {}).get("cortina") or {}
            tecido_id = config.get("tecidoProdutoId") if isinstance(config, dict) else None
            cortina_virtual = (values.get("modelo_tecnico") == "CORTINA" and
                               type(tecido_id) is int and tecido_id > 0)
            if not cortina_virtual:
                raise ValueError("Selecione o produto.")
        if values.get("tipo_item") == "SERVICO" and values.get("produto_id") is not None:
            raise ValueError("Serviço não deve informar produto.")
        if values.get("tipo_item") == "PRODUTO" and values.get("servico_id") is not None:
            raise ValueError("Produto não deve informar serviço.")
        return values


class PedidoCreate(ClienteFinalRevenda):
    class Config:
        extra = "forbid"
    cliente_id: Optional[int] = Field(default=None, gt=0)
    vendedor_id: Optional[int] = Field(default=None, gt=0)
    parceiro_id: Optional[int] = Field(default=None, gt=0)
    representante_id: Optional[int] = Field(default=None, gt=0)
    perfil_comercial: Literal["VAREJO", "DECORADOR", "CONSUMIDOR_FINAL"] = "VAREJO"
    status: Literal["ABERTO"] = "ABERTO"
    data_venda: Optional[date] = None
    prazo_entrega: Optional[date] = None
    canal_venda: Optional[str] = None
    observacao: Optional[str] = None
    observacao_interna: Optional[str] = None
    desconto: Decimal = Field(default=0, ge=0)
    percentual_parceiro: Decimal = Field(default=0, ge=0, le=1000)
    incluir_rt: bool = False
    tipo_rt: Optional[Literal["PERCENTUAL", "VALOR_FIXO"]] = None
    percentual_rt: Decimal = Field(default=0, ge=0, le=100)
    valor_rt: Decimal = Field(default=0, ge=0)
    incluir_taxa_bancaria: bool = False
    taxa_bancaria_percentual: Decimal = Field(default=0, ge=0, lt=100)
    pagamento_modalidade: Optional[Literal["AVISTA", "PARCELADO", "ENTRADA_SALDO"]] = None
    pagamento_numero_parcelas: Optional[conint(strict=True, ge=1, le=24)] = None
    pagamento_intervalo_dias: Optional[conint(strict=True, ge=0, le=365)] = None
    pagamento_primeiro_vencimento: Optional[date] = None
    pagamento_parcelas: Optional[list[OrcamentoParcelaInput]] = None
    itens: list[PedidoItemCreate] = Field(min_items=1)


class PedidoEdicaoCompleta(OrcamentoInput):
    """Edição do documento existente, sem renumerar nem converter novamente."""
    atualizado_em_esperado: Optional[datetime] = Field(...)
    data_venda: Optional[date] = None
    prazo_entrega: Optional[date] = None
    canal_venda: Optional[str] = Field(default=None, max_length=100)
    itens_removidos_ids: list[int] = Field(default_factory=list, max_length=500)
    # O status inicial ABERTO/EM_ABERTO é verificado sob bloqueio no serviço.
    status: Literal["ABERTO", "EM_ABERTO", "APROVADO", "CONCLUIDO", "CANCELADO", "FATURADO"]
