"""Conferência consultiva de NFS-e a partir da venda. Sem DPS/XML ou emissão."""
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.schemas.fiscal import DadosFiscais, PendenciaFiscal, PreparacaoFiscal


class ParteNfse(DadosFiscais):
    nome: str | None = None
    documento: str | None = None
    inscricao_municipal: str | None = None
    logradouro: str | None = None
    numero: str | None = None
    complemento: str | None = None
    bairro: str | None = None
    cidade: str | None = None
    uf: str | None = None
    cep: str | None = None
    municipio_codigo_ibge: str | None = None


class RevisaoNfseInput(DadosFiscais):
    referencia_preparacao: str = Field(pattern=r"^[a-f0-9]{64}$")
    competencia: date
    municipio_prestacao: str = Field(pattern=r"^[0-9]{7}$")
    codigo_tributacao_nacional: str = Field(pattern=r"^[0-9]{6}$")
    codigo_tributacao_municipal: str | None = Field(default=None, pattern=r"^[0-9]{3}$")
    codigo_nbs: str | None = Field(default=None, pattern=r"^[0-9]{9}$")
    discriminacao: str = Field(min_length=1, max_length=2000)
    retencao_iss: Literal["RETIDO", "NAO_RETIDO"]
    confirmacao_mesma_classificacao: Literal[True]


class PerfilServicoInput(DadosFiscais):
    referencia: str = Field(pattern=r"^[a-f0-9]{64}$")
    codigo_tributacao_nacional: str = Field(pattern=r"^[0-9]{6}$")
    codigo_nbs: str | None = Field(default=None, pattern=r"^[0-9]{9}$")
    confirmacao_responsavel: Literal[True]


class PerfilServicoNfse(DadosFiscais):
    empresa_id: int
    servico_id: int
    descricao_servico: str
    estado: Literal["NAO_CONFIGURADO", "CONFIRMADO", "REVISAR"]
    codigo_tributacao_nacional: str | None = None
    descricao_tributacao: str | None = None
    codigo_nbs: str | None = None
    versao_catalogo: str
    referencia: str
    consulta_aliquota_disponivel: bool = False


class PerfilItemNfse(PerfilServicoNfse):
    item_id: int


class ClassificacaoVendaNfse(DadosFiscais):
    estado: Literal["INDISPONIVEL", "PENDENTE", "DIVERGENTE", "CONFIRMADO"]
    perfis: list[PerfilItemNfse]
    codigo_tributacao_nacional: str | None = None
    codigo_nbs: str | None = None
    descricao_tributacao: str | None = None


class ParametrosNfsePeriodoInput(DadosFiscais):
    referencia: str = Field(pattern=r"^[a-f0-9]{64}$")
    competencia: str = Field(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")
    percentual_total_tributos_sn: Decimal | None = Field(
        default=None, ge=0, le=Decimal("99.99"), decimal_places=2,
    )
    sem_estimativa_tributos: bool = Field(default=False, strict=True)
    confirmacao_responsavel: Literal[True]


class ParametrosNfsePeriodo(DadosFiscais):
    competencia: str
    estado: Literal["CONFIRMADO", "REVISAR"]
    regime_tributario: Literal["SIMPLES_NACIONAL", "MEI"]
    percentual_total_tributos_sn: Decimal | None = None
    sem_estimativa_tributos: bool = False


class ParametrosNfseEmpresa(DadosFiscais):
    empresa_id: int
    ambiente: Literal["HOMOLOGACAO", "PRODUCAO"] = "HOMOLOGACAO"
    regime_tributario: str | None = None
    referencia: str
    periodos: list[ParametrosNfsePeriodo]
    controle_homologacao: "ControleNfse | None" = None
    controle_producao: "ControleNfse | None" = None
    emissao_habilitada: bool = False


class PreparacaoNfse(DadosFiscais):
    tipo_documento: Literal["NFSE"] = "NFSE"
    preparacao: PreparacaoFiscal
    prestador: ParteNfse
    tomador: ParteNfse | None = None
    # Data comercial registrada; sugestão de competência, nunca fato gerador confirmado.
    data_venda: date | None = None
    regime_tributario: str | None = None
    provedor_alvo: Literal["EMISSOR_NACIONAL"] | None = None
    leiaute_alvo: Literal["1.02"] | None = None
    pendencias_cadastrais: list[PendenciaFiscal]
    classificacao: ClassificacaoVendaNfse
    parametros_nfse: ParametrosNfseEmpresa | None = None
    revisao: RevisaoNfseInput | None = None
    pode_revisar: bool
    controle_homologacao: bool = False
    controle_producao: bool = False
    envio_teste_disponivel: bool = False
    pode_reservar_dps_local: bool = False
    dps_local: "DpsLocal | None" = None
    ambiente: Literal["DESENVOLVIMENTO", "HOMOLOGACAO", "PRODUCAO"] = "DESENVOLVIMENTO"
    emissao_habilitada: bool = False
    persistido: Literal[False] = False
    transmitido: Literal[False] = False
    aviso: str = (
        "Prévia sem valor fiscal. A revisão verifica apenas dados locais e formatos; "
        "confere existência dos códigos nacional/NBS no catálogo disponibilizado, mas não valida enquadramento, incidência, código municipal, retenções, alíquotas ou IBS/CBS. "
        "Esta revisão não emite NFS-e. A validação técnica da DPS é separada."
    )


class DpsPreviaInput(DadosFiscais):
    """Confirmação explícita do cenário limitado para teste estrutural."""
    revisao: RevisaoNfseInput
    confirmacao_cenario: Literal[True]
    # Opcional: somente quando o responsável fiscal já forneceu a estimativa.
    # Não calculada com base no preço ou no código de serviço.
    percentual_total_tributos_sn: Decimal | None = Field(
        default=None, ge=0, le=Decimal("99.99"), decimal_places=2,
    )


class DpsPrevia(DadosFiscais):
    empresa_id: int
    pedido_id: int
    referencia_preparacao: str
    status: Literal["ESTRUTURA_VALIDADA"] = "ESTRUTURA_VALIDADA"
    leiaute: Literal["1.02"] = "1.02"
    ambiente: Literal["DESENVOLVIMENTO"] = "DESENVOLVIMENTO"
    total_servicos: Decimal
    xml_sha256: str
    esquema_validado: Literal[True] = True
    parametros_recuperados: bool = False
    assinatura_laboratorio_verificada: bool = False
    pacote_api_laboratorio_validado: bool = False
    numero_reservado: None = None
    assinado: Literal[False] = False
    persistido: Literal[False] = False
    transmitido: Literal[False] = False
    apto_transmissao: Literal[False] = False
    pendencias_fiscais: list[str]
    aviso: str = (
        "Estrutura XML conferida localmente pelo XSD oficial. "
        "Não é validação das regras fiscais nem autorização da NFS-e."
    )


class NumeracaoDpsInput(DadosFiscais):
    serie: int = Field(ge=1, le=49999, strict=True)
    proximo_numero: int = Field(ge=1, le=999999999999999, strict=True)
    confirmacao_exclusiva_homologacao: Literal[True]


class DpsLocalInput(DpsPreviaInput):
    confirmacao_reserva_homologacao: Literal[True]


class NumeracaoDpsProducaoInput(DadosFiscais):
    ambiente: Literal["PRODUCAO"]
    serie: int = Field(ge=1, le=49999, strict=True)
    proximo_numero: int = Field(ge=1, le=999999999999999, strict=True)
    confirmacao_producao: Literal[True]


class DpsLocalProducaoInput(DpsPreviaInput):
    ambiente: Literal["PRODUCAO"]
    confirmacao_reserva_producao: Literal[True]


class DpsLocal(DadosFiscais):
    empresa_id: int
    pedido_id: int
    ambiente: Literal["HOMOLOGACAO", "PRODUCAO"] = "HOMOLOGACAO"
    status: Literal["PREPARADA_LOCAL"] = "PREPARADA_LOCAL"
    serie: int
    numero: str  # preservar precisão e impedir arredondamento em JS
    total_servicos: Decimal
    criado_em: str
    assinado: Literal[False] = False
    transmitido: Literal[False] = False
    autorizado: Literal[False] = False
    aviso: str = "Reserva local de homologação, sem valor fiscal. Consulte a situação de envio separadamente."


class DiagnosticoConexaoNfseInput(DadosFiscais):
    confirmacao_teste_conexao: Literal[True]


class ConsultaMunicipalNfse(DadosFiscais):
    status: Literal[
        "DESABILITADA", "TLS_PENDENTE", "MUNICIPIO_PENDENTE", "SEM_RESPOSTA",
        "HTTP_NAO_OK", "RESPOSTA_INCOMPATIVEL", "JSON_RECEBIDO",
    ] = "DESABILITADA"
    codigo_http: int | None = Field(default=None, ge=100, le=599)


class DiagnosticoConexaoNfse(DadosFiscais):
    empresa_id: int
    ambiente: Literal["HOMOLOGACAO", "PRODUCAO"] = "HOMOLOGACAO"
    status: Literal["TLS_ESTABELECIDO", "TLS_INDISPONIVEL"]
    a1_validado: Literal[True] = True
    validade_ate: str
    tls_estabelecido: bool
    consulta_municipal: ConsultaMunicipalNfse = Field(default_factory=ConsultaMunicipalNfse)
    credenciamento_verificado: Literal[False] = False
    transmissao_habilitada: Literal[False] = False
    dps_enviada: Literal[False] = False


class ContratoApiNfseInput(DadosFiscais):
    confirmacao_consulta_documentacao: Literal[True]


class ContratoApiNfse(DadosFiscais):
    empresa_id: int
    ambiente: Literal["HOMOLOGACAO", "PRODUCAO"] = "HOMOLOGACAO"
    status: Literal["SEM_RESPOSTA", "HTTP_NAO_OK", "DOCUMENTACAO_SEM_OPENAPI", "OPENAPI_IDENTIFICADO"]
    codigo_http_docs: int | None = Field(default=None, ge=100, le=599)
    codigo_http_openapi: int | None = Field(default=None, ge=100, le=599)
    codigo_http_inicializador: int | None = Field(default=None, ge=100, le=599)
    detalhe_documentacao: Literal["SEM_RESPOSTA", "HTTP_NAO_OK", "CONTEUDO_INCOMPATIVEL",
        "HTML_SEM_REFERENCIA", "INICIALIZADOR_SEM_REFERENCIA", "OPENAPI_NAO_IDENTIFICADO",
        "OPENAPI_IDENTIFICADO"]
    formato: Literal["SWAGGER_2", "OPENAPI_3"] | None = None
    base_documentada: str | None = Field(default=None, max_length=240, pattern=r"^/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]*$")
    rota_post_documentada: str | None = Field(default=None, max_length=240, pattern=r"^/(?:[A-Za-z0-9_-]+/)*[Nn][Ff][Ss][Ee]/?$")
    rota_head_documentada: str | None = Field(default=None, max_length=240, pattern=r"^/(?:[A-Za-z0-9_-]+/)*[Dd][Pp][Ss]/\{[A-Za-z][A-Za-z0-9_]*\}/?$")
    campo_dps_gzip_documentado: bool = False
    algoritmo_api_confirmado: Literal[False] = False
    credenciamento_verificado: Literal[False] = False
    transmissao_habilitada: Literal[False] = False
    dps_enviada: Literal[False] = False
    persistido: Literal[False] = False


class EnsaioNfseInput(DadosFiscais):
    confirmacao_ensaio_local: Literal[True]


class EnsaioNfse(DadosFiscais):
    empresa_id: int
    ambiente: Literal["LABORATORIO"] = "LABORATORIO"
    assinatura_sha1_lab: Literal[True] = True
    assinatura_sha256_lab: Literal[True] = True
    pacote_lab_validado: Literal[True] = True
    retorno_compativel: Literal[True] = True
    rejeicao_informada: Literal[True] = True
    retorno_inconclusivo_bloqueado: Literal[True] = True
    a1_real_utilizado: Literal[False] = False
    dps_enviada: Literal[False] = False
    nfse_autorizada: Literal[False] = False
    persistido: Literal[False] = False


class EnsaioAssinaturaA1NfseInput(DadosFiscais):
    confirmacao_ensaio_a1_sem_envio: Literal[True]


class EnsaioAssinaturaA1Nfse(DadosFiscais):
    empresa_id: int
    pedido_id: int
    serie: int
    numero: str
    ambiente: Literal["HOMOLOGACAO", "PRODUCAO"] = "HOMOLOGACAO"
    algoritmo: Literal["RSA_SHA256"] = "RSA_SHA256"
    assinatura_verificada_localmente: Literal[True] = True
    pacote_verificado_localmente: Literal[True] = True
    a1_real_utilizado: Literal[True] = True
    algoritmo_api_confirmado: Literal[False] = False
    persistido: Literal[False] = False
    transmitido: Literal[False] = False
    autorizado: Literal[False] = False


class ConsultaDpsNfseInput(DadosFiscais):
    serie: int = Field(ge=1, le=49999, strict=True)
    numero: int = Field(ge=1, le=999999999999999, strict=True)
    confirmacao_consulta_homologacao: Literal[True]
    sondar_rotas: bool = Field(default=False, strict=True)


class SondagemRotaDps(DadosFiscais):
    base: Literal["/SefinNacional", "/API/SefinNacional"]
    codigo_http: int | None = Field(default=None, ge=100, le=599)
    estado: Literal["SEM_RESPOSTA", "HTTP_SEM_JSON", "JSON_RECEBIDO", "ERRO_FISCAL", "POSSIVEL_NFSE"]
    codigos_erro: list[str] = Field(default_factory=list, max_length=8)


class ConsultaDpsNfse(DadosFiscais):
    empresa_id: int
    ambiente: Literal["HOMOLOGACAO", "PRODUCAO"] = "HOMOLOGACAO"
    serie: int
    numero: str
    status: Literal["HTTP_RECEBIDO", "SEM_RESPOSTA"]
    codigo_http: int | None = Field(default=None, ge=100, le=599)
    disponibilidade_confirmada: Literal[False] = False
    dps_enviada: Literal[False] = False
    numero_reservado: Literal[False] = False
    sondagens_rotas: list[SondagemRotaDps] = Field(default_factory=list, max_length=2)


class ConsultaAliquotaNfseInput(DadosFiscais):
    codigo_tributacao_nacional: str = Field(pattern=r"^[0-9]{6}$")
    desdobramento_municipal: str = Field(pattern=r"^[0-9]{3}$")
    competencia: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}$")
    confirmacao_consulta_homologacao: Literal[True]


class ParametroAliquotaNfse(DadosFiscais):
    incidencia: Literal["SIM", "NAO"] | None = None
    aliquota_parametrizada: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=4)
    vigencia_inicio: date
    vigencia_fim: date | None = None


class ConsultaAliquotaNfse(DadosFiscais):
    empresa_id: int
    servico_id: int
    ambiente: Literal["HOMOLOGACAO", "PRODUCAO"] = "HOMOLOGACAO"
    municipio: str
    codigo_completo: str
    competencia: date
    status: Literal["PARAMETRO_ENCONTRADO", "SEM_PARAMETRO", "SEM_RESPOSTA",
                    "HTTP_NAO_OK", "RESPOSTA_INCOMPATIVEL"]
    codigo_http: int | None = Field(default=None, ge=100, le=599)
    parametro: ParametroAliquotaNfse | None = None
    classificacao_confirmada: Literal[False] = False
    persistido: Literal[False] = False
    dps_enviada: Literal[False] = False


class ControleNfse(DadosFiscais):
    empresa_id: int
    ambiente: Literal["HOMOLOGACAO", "PRODUCAO"] = "HOMOLOGACAO"
    emissao_habilitada: bool = False
    disponivel: bool
    serie: int | None = None
    proximo_numero: str | None = None
    contexto_valido: bool = False
    cofre_a1_armazenado: bool | None = None
    diagnostico_conexao_disponivel: bool = False
    consulta_dps_disponivel: bool = False
    envio_teste_disponivel: bool = False
    registros: list[DpsLocal] = Field(default_factory=list)
    transmissao_habilitada: Literal[False] = False
    aviso: str


ParametrosNfseEmpresa.model_rebuild()
PreparacaoNfse.model_rebuild()


class EmissaoNfseHomologInput(DadosFiscais):
    serie: int = Field(ge=1, le=49999, strict=True)
    numero: str = Field(pattern=r"^[1-9][0-9]{0,14}$")
    acao: Literal["ENVIAR", "CONSULTAR"]
    confirmacao_exclusiva_homologacao: Literal[True]


class EmissaoNfseProducaoInput(DadosFiscais):
    ambiente: Literal["PRODUCAO"]
    serie: int = Field(ge=1, le=49999, strict=True)
    numero: str = Field(pattern=r"^[1-9][0-9]{0,14}$")
    acao: Literal["ENVIAR", "CONSULTAR"]
    confirmacao_emissao_producao: Literal[True]


class SondagemEmissaoNfse(DadosFiscais):
    base: Literal["/SefinNacional", "/API/SefinNacional", "/v2"]
    codigo_http: int | None = None


class EmissaoNfseHomolog(DadosFiscais):
    empresa_id: int
    pedido_id: int
    serie: int
    numero: str
    ambiente: Literal["HOMOLOGACAO", "PRODUCAO"] = "HOMOLOGACAO"
    status: Literal["PREPARADA_LOCAL", "ASSINADA_LOCAL", "ENVIO_INICIADO",
                    "CONSULTA_NECESSARIA", "REJEICAO_INFORMADA", "RETORNO_COMPATIVEL",
                    "ROTA_PENDENTE", "CONSULTA_PREVIA_PENDENTE"]
    tentativas_envio: Literal[0, 1]
    codigo_http: int | None = None
    codigos_erro: list[str] = Field(default_factory=list)
    xml_retorno_preservado: bool = False
    validacao_retorno: Literal["XSD_INTEGRAL", "XSD_CEP_EMITENTE_SEM_ZERO"] | None = None
    assinatura_retorno: Literal["VALIDADA", "NAO_CONFIRMADA", "CADEIA_PENDENTE"] | None = None
    numero_nfse: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,12}$")
    sondagens: list[SondagemEmissaoNfse] = Field(default_factory=list)
    autorizado: Literal[False] = False
