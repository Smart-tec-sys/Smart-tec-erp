from typing import Literal

from pydantic import Field

from app.schemas.fiscal import ConfiguracaoFiscal, DadosFiscais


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


class ValidarXmlInput(DadosFiscais):
    xml: str = Field(min_length=100, max_length=2000000)
    revisao_fiscal_confirmada: Literal[True]
    xml_sha256_conferido: str = Field(pattern=r"^[a-f0-9]{64}$")
    fundamento_revisao: str = Field(min_length=20, max_length=2000)
    tributacao_itens: list["TributacaoItemRevisada"] = Field(min_length=1, max_length=990)


class TributacaoItemRevisada(DadosFiscais):
    item_id: int = Field(gt=0)
    cfop: str = Field(pattern=r"^[1-7][0-9]{3}$")
    cst_csosn: str = Field(pattern=r"^([0-9]{2}|[0-9]{3})$")
    origem: str = Field(pattern=r"^[0-8]$")


ValidarXmlInput.model_rebuild()
