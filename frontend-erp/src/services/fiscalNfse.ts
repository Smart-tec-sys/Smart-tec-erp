import { apiConfig } from './api'
import { getApiAuthHeaders } from './auth'
import type { FiscalPreparation } from './fiscal'

export type NfseEnvironment = 'HOMOLOGACAO' | 'PRODUCAO'
const environmentOf = (value: NfseEnvironment | 'DESENVOLVIMENTO' | undefined): NfseEnvironment => value === 'PRODUCAO' ? 'PRODUCAO' : 'HOMOLOGACAO'

export type NfseParty = {
  nome: string | null; documento: string | null; inscricao_municipal: string | null
  logradouro: string | null; numero: string | null; complemento: string | null
  bairro: string | null; cidade: string | null; uf: string | null; cep: string | null
  municipio_codigo_ibge: string | null
}
export type NfseReview = {
  referencia_preparacao: string
  competencia: string
  municipio_prestacao: string
  codigo_tributacao_nacional: string
  codigo_tributacao_municipal: string | null
  codigo_nbs: string | null
  discriminacao: string
  retencao_iss: 'RETIDO' | 'NAO_RETIDO'
  confirmacao_mesma_classificacao: true
}
export type NfsePreparation = {
  tipo_documento: 'NFSE'
  preparacao: FiscalPreparation
  prestador: NfseParty
  tomador: NfseParty | null
  data_venda?: string | null
  regime_tributario: string | null
  provedor_alvo: 'EMISSOR_NACIONAL' | null
  leiaute_alvo: '1.02' | null
  pendencias_cadastrais: FiscalPreparation['pendencias']
  classificacao: NfseClassification
  parametros_nfse?: NfseParameters | null
  revisao: NfseReview | null
  pode_revisar: boolean
  controle_homologacao?: boolean
  envio_teste_disponivel?: boolean
  pode_reservar_dps_local?: boolean
  dps_local?: NfseLocalDps | null
  ambiente: NfseEnvironment | 'DESENVOLVIMENTO'
  emissao_habilitada: boolean
  persistido: false
  transmitido: false
  aviso: string
}

export async function prepareNfse(saleId: number, review?: NfseReview, expectedCompanyId?: number, expectedEnvironment?: NfseEnvironment): Promise<NfsePreparation> {
  if (!Number.isSafeInteger(saleId) || saleId <= 0) throw new Error('Venda inválida.')
  const headers = await getApiAuthHeaders()
  const companyId = Number(headers['X-Empresa-ID'])
  if (!Number.isSafeInteger(companyId) || companyId <= 0 ||
      (expectedCompanyId !== undefined && expectedCompanyId !== companyId)) {
    throw new Error('Empresa ativa incompatível. Reabra a preparação da NFS-e.')
  }
  const response = await fetch(`${apiConfig.baseUrl}/fiscal/vendas/${saleId}/nfse/preparacao`, {
    method: review ? 'POST' : 'GET',
    cache: 'no-store',
    headers: { 'Content-Type': 'application/json', ...headers },
    ...(review ? { body: JSON.stringify(review) } : {}),
  })
  if (Number((await getApiAuthHeaders())['X-Empresa-ID']) !== companyId) {
    throw new Error('A empresa ativa mudou. Reabra a preparação da NFS-e.')
  }
  if (!response.ok) {
    if (response.status === 409) {
      const data = await response.json().catch(() => null)
      throw new Error(typeof data?.detail === 'string' ? data.detail : 'Confira as pendências da NFS-e.')
    }
    throw new Error(response.status === 403 ? 'Acesso fiscal não permitido.' :
      response.status === 404 ? 'Venda não encontrada na empresa ativa.' :
      response.status === 422 ? 'Revise os formatos e os campos da NFS-e.' :
      'Não foi possível carregar a preparação da NFS-e. Tente novamente.')
  }
  const data = await response.json() as NfsePreparation
  const prep = data.preparacao
  if (data.tipo_documento !== 'NFSE' || !prep || prep.empresa_id !== companyId ||
      prep.pedido_id !== saleId || prep.tipo_documento !== 'NFSE' ||
      prep.modelo !== null || prep.status !== 'PREPARACAO_CONSULTIVA' ||
      prep.numero_reservado !== null || prep.persistido !== false || prep.autorizado !== false ||
      prep.apto_transmissao !== false || !['DESENVOLVIMENTO', 'HOMOLOGACAO', 'PRODUCAO'].includes(data.ambiente) ||
      (expectedEnvironment !== undefined && environmentOf(data.ambiente) !== expectedEnvironment) ||
      typeof data.emissao_habilitada !== 'boolean' || data.persistido !== false || data.transmitido !== false ||
      (data.data_venda != null && (typeof data.data_venda !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(data.data_venda))) ||
      (data.parametros_nfse != null && (data.parametros_nfse.empresa_id !== companyId ||
        data.parametros_nfse.regime_tributario !== data.regime_tributario ||
        !Array.isArray(data.parametros_nfse.periodos) ||
        !data.parametros_nfse.periodos.every(validPreparationPeriod) ||
        new Set(data.parametros_nfse.periodos.map(p => p.competencia)).size !== data.parametros_nfse.periodos.length ||
        typeof data.parametros_nfse.emissao_habilitada !== 'boolean' ||
        (data.ambiente === 'PRODUCAO' && data.parametros_nfse.ambiente !== 'PRODUCAO'))) ||
      (data.dps_local != null && !validLocalDps(data.dps_local, companyId, saleId, environmentOf(data.ambiente))) ||
      !prep.itens.every(item => item.tipo_item === 'SERVICO') ||
      (review ? data.revisao?.referencia_preparacao !== review.referencia_preparacao : data.revisao !== null)) {
    throw new Error('Resposta incompatível com a preparação consultiva da NFS-e.')
  }
  return data
}

export type FiscalServiceProfile = {
  empresa_id: number
  servico_id: number
  descricao_servico: string
  estado: 'NAO_CONFIGURADO' | 'CONFIRMADO' | 'REVISAR'
  codigo_tributacao_nacional: string | null
  descricao_tributacao: string | null
  codigo_nbs: string | null
  versao_catalogo: string
  referencia: string
  consulta_aliquota_disponivel?: boolean
}
export type NfseClassification = {
  estado: 'INDISPONIVEL' | 'PENDENTE' | 'DIVERGENTE' | 'CONFIRMADO'
  perfis: (FiscalServiceProfile & { item_id: number })[]
  codigo_tributacao_nacional: string | null
  codigo_nbs: string | null
  descricao_tributacao: string | null
}
export type NfseCatalog = {
  versao: string
  fonte: string
  resultados: { codigo: string; descricao: string }[]
  total: number
}
type FiscalServiceInput = {
  referencia: string
  codigo_tributacao_nacional: string
  codigo_nbs: string | null
  confirmacao_responsavel: true
}
async function nfseProfileRequest<T>(path: string, companyId: number, payload?: FiscalServiceInput): Promise<T> {
  const headers = await getApiAuthHeaders()
  if (companyId <= 0 || Number(headers['X-Empresa-ID']) !== companyId) throw new Error('Empresa ativa mudou. Reabra o cadastro.')
  const response = await fetch(`${apiConfig.baseUrl}/fiscal/nfse/${path}`, {
    method: payload ? 'PUT' : 'GET', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', ...headers },
    ...(payload ? { body: JSON.stringify(payload) } : {}),
  })
  if (Number((await getApiAuthHeaders())['X-Empresa-ID']) !== companyId) throw new Error('Empresa ativa mudou. Reabra o cadastro.')
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(typeof data?.detail === 'string' ? data.detail : 'Não foi possível consultar ou salvar a classificação fiscal.')
  }
  return await response.json() as T
}
export async function getFiscalServiceProfile(serviceId: number, companyId: number, payload?: FiscalServiceInput) {
  const profile = await nfseProfileRequest<FiscalServiceProfile>(`servicos/${serviceId}`, companyId, payload)
  if (profile.empresa_id !== companyId || profile.servico_id !== serviceId ||
      (profile.consulta_aliquota_disponivel !== undefined && typeof profile.consulta_aliquota_disponivel !== 'boolean')) throw new Error('Perfil incompatível com o serviço e empresa ativos.')
  return profile
}
export const searchNfseCatalog = (search: string, companyId: number) =>
  nfseProfileRequest<NfseCatalog>(`catalogo?busca=${encodeURIComponent(search)}`, companyId)

export type NfseDpsPreview = {
  empresa_id: number
  pedido_id: number
  referencia_preparacao: string
  status: 'ESTRUTURA_VALIDADA'
  leiaute: '1.02'
  ambiente: 'DESENVOLVIMENTO'
  total_servicos: string
  xml_sha256: string
  esquema_validado: true
  parametros_recuperados: boolean
  assinatura_laboratorio_verificada: boolean
  pacote_api_laboratorio_validado: boolean
  numero_reservado: null
  assinado: false
  persistido: false
  transmitido: false
  apto_transmissao: false
  pendencias_fiscais: string[]
  aviso: string
}

export async function validateNfseDps(
  saleId: number, companyId: number, review: NfseReview, expectedTotal: string,
): Promise<NfseDpsPreview> {
  const headers = await getApiAuthHeaders()
  if (!Number.isSafeInteger(saleId) || saleId <= 0 ||
      !Number.isSafeInteger(companyId) || companyId <= 0 ||
      Number(headers['X-Empresa-ID']) !== companyId) {
    throw new Error('Empresa ou venda incompatível. Reabra a preparação da NFS-e.')
  }
  const response = await fetch(`${apiConfig.baseUrl}/fiscal/vendas/${saleId}/nfse/dps-previa`, {
    method: 'POST', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', ...headers },
    body: JSON.stringify({ revisao: review, confirmacao_cenario: true }),
  })
  if (Number((await getApiAuthHeaders())['X-Empresa-ID']) !== companyId) {
    throw new Error('A empresa ativa mudou. Reabra a preparação da NFS-e.')
  }
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(typeof error?.detail === 'string' ? error.detail : 'Não foi possível validar a DPS de teste.')
  }
  const dps = await response.json() as NfseDpsPreview
  if (dps.empresa_id !== companyId || dps.pedido_id !== saleId ||
      dps.referencia_preparacao !== review.referencia_preparacao ||
      dps.status !== 'ESTRUTURA_VALIDADA' || dps.leiaute !== '1.02' ||
      dps.ambiente !== 'DESENVOLVIMENTO' || dps.esquema_validado !== true ||
      dps.numero_reservado !== null || dps.assinado !== false || dps.persistido !== false ||
      dps.transmitido !== false || dps.apto_transmissao !== false ||
      typeof dps.parametros_recuperados !== 'boolean' ||
      dps.assinatura_laboratorio_verificada !== dps.parametros_recuperados ||
      dps.pacote_api_laboratorio_validado !== dps.parametros_recuperados ||
      !/^[a-f0-9]{64}$/.test(dps.xml_sha256) ||
      !Number.isFinite(Number(dps.total_servicos)) ||
      Number(dps.total_servicos) !== Number(expectedTotal) ||
      !Array.isArray(dps.pendencias_fiscais) || !dps.pendencias_fiscais.every(p => typeof p === 'string')) {
    throw new Error('Resposta incompatível com a validação local da DPS.')
  }
  return dps
}

export type NfsePeriod = {
  competencia: string
  estado: 'CONFIRMADO' | 'REVISAR'
  regime_tributario: 'SIMPLES_NACIONAL' | 'MEI'
  percentual_total_tributos_sn: string | null
  sem_estimativa_tributos?: boolean
}
function validPreparationPeriod(period: NfsePeriod) {
  if (!period || typeof period.competencia !== 'string' || !/^20[0-9]{2}-(0[1-9]|1[0-2])$/.test(period.competencia) ||
      !['CONFIRMADO','REVISAR'].includes(period.estado) || !['SIMPLES_NACIONAL','MEI'].includes(period.regime_tributario)) return false
  const value = period.percentual_total_tributos_sn
  if (value !== null && (typeof value !== 'string' || !/^[0-9]{1,2}(\.[0-9]{1,2})?$/.test(value))) return false
  const semEstimativa = period.sem_estimativa_tributos
  if (semEstimativa !== undefined && typeof semEstimativa !== 'boolean') return false
  return period.estado !== 'CONFIRMADO' || (period.regime_tributario === 'MEI'
    ? value === null && !semEstimativa : value !== null && !semEstimativa)
}
export type NfseParameters = {
  empresa_id: number
  regime_tributario: string | null
  referencia: string
  periodos: NfsePeriod[]
  ambiente?: NfseEnvironment
  controle_homologacao?: NfseLocalControl | null
  controle_producao?: NfseLocalControl | null
  emissao_habilitada: boolean
}
type NfseParametersInput = {
  referencia: string
  competencia: string
  percentual_total_tributos_sn: string | null
  sem_estimativa_tributos?: boolean
  confirmacao_responsavel: true
}

export async function getNfseParameters(companyId: number, payload?: NfseParametersInput): Promise<NfseParameters> {
  const headers = await getApiAuthHeaders()
  if (!Number.isSafeInteger(companyId) || companyId <= 0 || Number(headers['X-Empresa-ID']) !== companyId) {
    throw new Error('Empresa ativa incompatível. Reabra as configurações fiscais.')
  }
  const response = await fetch(`${apiConfig.baseUrl}/fiscal/nfse/parametros`, {
    method: payload ? 'PUT' : 'GET', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', ...headers },
    ...(payload ? { body: JSON.stringify(payload) } : {}),
  })
  if (Number((await getApiAuthHeaders())['X-Empresa-ID']) !== companyId) throw new Error('A empresa ativa mudou.')
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(typeof data?.detail === 'string' ? data.detail : 'Não foi possível consultar ou salvar os parâmetros fiscais.')
  }
  const data = await response.json() as NfseParameters
  if (data.empresa_id !== companyId || typeof data.emissao_habilitada !== 'boolean' ||
      (data.ambiente !== undefined && !['HOMOLOGACAO', 'PRODUCAO'].includes(data.ambiente)) ||
      !/^[a-f0-9]{64}$/.test(data.referencia) || !Array.isArray(data.periodos) ||
      (data.controle_homologacao != null && !validControl(data.controle_homologacao, companyId, 'HOMOLOGACAO')) ||
      (data.controle_producao != null && !validControl(data.controle_producao, companyId, 'PRODUCAO'))) {
    throw new Error('Parâmetros fiscais incompatíveis com a empresa ativa.')
  }
  return data
}

export type NfseLocalDps = {
  empresa_id: number; pedido_id: number; ambiente: NfseEnvironment
  status: 'PREPARADA_LOCAL'; serie: number; numero: string
  total_servicos: string; criado_em: string; aviso: string
  assinado: false; transmitido: false; autorizado: false
}
export type NfseLocalControl = {
  empresa_id: number; ambiente?: NfseEnvironment; disponivel: boolean; serie: number | null
  proximo_numero: string | null; contexto_valido: boolean
  cofre_a1_armazenado: boolean | null; registros: NfseLocalDps[]
  diagnostico_conexao_disponivel?: boolean
  consulta_dps_disponivel?: boolean
  envio_teste_disponivel?: boolean
  emissao_habilitada?: boolean
  transmissao_habilitada: boolean; aviso: string
}
function validLocalDps(data: NfseLocalDps, companyId: number, saleId?: number, environment: NfseEnvironment = 'HOMOLOGACAO') {
  return data?.empresa_id === companyId && (saleId === undefined || data.pedido_id === saleId) &&
    Number.isSafeInteger(data.pedido_id) && data.pedido_id > 0 &&
    data.ambiente === environment && data.status === 'PREPARADA_LOCAL' &&
    Number.isInteger(data.serie) && data.serie >= 1 && data.serie <= 49999 &&
    /^[1-9]\d{0,14}$/.test(data.numero) && Number.isFinite(Number(data.total_servicos)) &&
    Number(data.total_servicos) > 0 && data.assinado === false && data.transmitido === false && data.autorizado === false
}
function validControl(data: NfseLocalControl, companyId: number, environment: NfseEnvironment = 'HOMOLOGACAO') {
  return data?.empresa_id === companyId && typeof data.transmissao_habilitada === 'boolean' &&
    (data.ambiente === undefined ? environment === 'HOMOLOGACAO' : data.ambiente === environment) &&
    typeof data.disponivel === 'boolean' && typeof data.contexto_valido === 'boolean' &&
    (data.diagnostico_conexao_disponivel === undefined || typeof data.diagnostico_conexao_disponivel === 'boolean') &&
    (data.consulta_dps_disponivel === undefined || typeof data.consulta_dps_disponivel === 'boolean') &&
    Array.isArray(data.registros) && data.registros.every(r => validLocalDps(r, companyId, undefined, environment))
}
async function localRequest<T>(companyId: number, path: string, method = 'GET', payload?: object): Promise<T> {
  const headers = await getApiAuthHeaders()
  if (!Number.isSafeInteger(companyId) || companyId <= 0 || Number(headers['X-Empresa-ID']) !== companyId)
    throw new Error('Empresa ativa incompatível.')
  const response = await fetch(apiConfig.baseUrl + '/fiscal/' + path, {
    method, cache: 'no-store', headers: { 'Content-Type': 'application/json', ...headers },
    ...(payload ? { body: JSON.stringify(payload) } : {}),
  })
  if (Number((await getApiAuthHeaders())['X-Empresa-ID']) !== companyId) throw new Error('Empresa ativa mudou.')
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(typeof error?.detail === 'string' ? error.detail : 'Controle local indisponível. Consulte novamente.')
  }
  return await response.json() as T
}
export async function saveNfseSequence(companyId: number, serie: number, numero: number, environment: NfseEnvironment = 'HOMOLOGACAO') {
  const production = environment === 'PRODUCAO'
  const result = await localRequest<NfseLocalControl>(companyId, production ? 'nfse/numeracao-producao' : 'nfse/numeracao-homologacao', 'PUT', {
    serie, proximo_numero: numero, ...(production ? { ambiente: 'PRODUCAO', confirmacao_producao: true } : { confirmacao_exclusiva_homologacao: true }),
  })
  if (!validControl(result, companyId, environment) || !result.disponivel) throw new Error('Resposta de numeração incompatível.')
  return result
}
export async function reserveNfseLocalDps(companyId: number, saleId: number, review: NfseReview, expectedTotal: string, environment: NfseEnvironment = 'HOMOLOGACAO') {
  const production = environment === 'PRODUCAO'
  const dps = await localRequest<NfseLocalDps>(companyId, `vendas/${saleId}/nfse/${production ? 'dps-local-producao' : 'dps-local'}`, 'POST', {
    revisao: review, confirmacao_cenario: true,
    ...(production ? { ambiente: 'PRODUCAO', confirmacao_reserva_producao: true } : { confirmacao_reserva_homologacao: true }),
  })
  if (!validLocalDps(dps, companyId, saleId, environment) || Number(dps.total_servicos) !== Number(expectedTotal)) {
    throw new Error('Resposta de DPS local incompatível.')
  }
  return dps
}
export async function getNfseLocalDps(companyId: number, saleId: number, environment: NfseEnvironment = 'HOMOLOGACAO') {
  const dps = await localRequest<NfseLocalDps | null>(companyId, `vendas/${saleId}/nfse/${environment === 'PRODUCAO' ? 'dps-local-producao' : 'dps-local'}`)
  if (dps !== null && !validLocalDps(dps, companyId, saleId, environment)) throw new Error('Resposta de consulta incompatível.')
  return dps
}

export type NfseA1SignatureLab = {
  empresa_id: number; pedido_id: number; serie: number; numero: string
  ambiente: 'HOMOLOGACAO'; algoritmo: 'RSA_SHA256'
  assinatura_verificada_localmente: true; pacote_verificado_localmente: true
  a1_real_utilizado: true; algoritmo_api_confirmado: false
  persistido: false; transmitido: false; autorizado: false
}

export async function testNfseA1Signature(companyId: number, record: NfseLocalDps): Promise<NfseA1SignatureLab> {
  if (!validLocalDps(record, companyId)) throw new Error('DPS incompatível com a empresa ativa.')
  const data = await localRequest<NfseA1SignatureLab>(
    companyId, `vendas/${record.pedido_id}/nfse/dps-local/ensaio-assinatura-a1`, 'POST',
    { confirmacao_ensaio_a1_sem_envio: true },
  )
  if (data?.empresa_id !== companyId || data.pedido_id !== record.pedido_id ||
      data.serie !== record.serie || data.numero !== record.numero || data.ambiente !== 'HOMOLOGACAO' ||
      data.algoritmo !== 'RSA_SHA256' || data.assinatura_verificada_localmente !== true ||
      data.pacote_verificado_localmente !== true || data.a1_real_utilizado !== true ||
      data.algoritmo_api_confirmado !== false || data.persistido !== false ||
      data.transmitido !== false || data.autorizado !== false) {
    throw new Error('Resposta de ensaio A1 incompatível.')
  }
  return data
}

export type NfseMunicipalQuery = {
  status: 'DESABILITADA' | 'TLS_PENDENTE' | 'MUNICIPIO_PENDENTE' | 'SEM_RESPOSTA' |
    'HTTP_NAO_OK' | 'RESPOSTA_INCOMPATIVEL' | 'JSON_RECEBIDO'
  codigo_http: number | null
}

function validMunicipalQuery(data: NfseMunicipalQuery, tls: boolean): boolean {
  if (!data || typeof data.status !== 'string') return false
  const code = data.codigo_http
  if (data.status === 'DESABILITADA') return code === null
  if (data.status === 'TLS_PENDENTE') return !tls && code === null
  if (!tls) return false
  if (data.status === 'MUNICIPIO_PENDENTE' || data.status === 'SEM_RESPOSTA') return code === null
  if (data.status === 'JSON_RECEBIDO' || data.status === 'RESPOSTA_INCOMPATIVEL') return code === 200
  return data.status === 'HTTP_NAO_OK' && typeof code === 'number' &&
    Number.isInteger(code) && code >= 100 && code <= 599 && code !== 200
}

export type NfseConnectionDiagnostic = {
  empresa_id: number
  ambiente: 'HOMOLOGACAO'
  status: 'TLS_ESTABELECIDO' | 'TLS_INDISPONIVEL'
  a1_validado: true
  validade_ate: string
  tls_estabelecido: boolean
  consulta_municipal?: NfseMunicipalQuery
  credenciamento_verificado: false
  transmissao_habilitada: false
  dps_enviada: false
}

export async function testNfseConnection(companyId: number): Promise<NfseConnectionDiagnostic> {
  const data = await localRequest<NfseConnectionDiagnostic>(companyId, 'nfse/diagnostico-conexao', 'POST', {
    confirmacao_teste_conexao: true,
  })
  if (data?.empresa_id !== companyId || data.ambiente !== 'HOMOLOGACAO' ||
      data.a1_validado !== true || data.credenciamento_verificado !== false ||
      data.transmissao_habilitada !== false || data.dps_enviada !== false ||
      typeof data.validade_ate !== 'string' || !Number.isFinite(Date.parse(data.validade_ate)) ||
      !['TLS_ESTABELECIDO', 'TLS_INDISPONIVEL'].includes(data.status) ||
      typeof data.tls_estabelecido !== 'boolean' ||
      data.tls_estabelecido !== (data.status === 'TLS_ESTABELECIDO') ||
      (data.consulta_municipal !== undefined && !validMunicipalQuery(data.consulta_municipal, data.tls_estabelecido))) {
    throw new Error('Resposta incompatível com o diagnóstico de homologação.')
  }
  return data
}


export type NfseApiContract = {
  empresa_id: number; ambiente: NfseEnvironment
  status: 'SEM_RESPOSTA' | 'HTTP_NAO_OK' | 'DOCUMENTACAO_SEM_OPENAPI' | 'OPENAPI_IDENTIFICADO'
  codigo_http_docs: number | null; codigo_http_openapi: number | null
  codigo_http_inicializador: number | null
  detalhe_documentacao: 'SEM_RESPOSTA' | 'HTTP_NAO_OK' | 'CONTEUDO_INCOMPATIVEL' | 'HTML_SEM_REFERENCIA' |
    'INICIALIZADOR_SEM_REFERENCIA' | 'OPENAPI_NAO_IDENTIFICADO' | 'OPENAPI_IDENTIFICADO'
  formato: 'SWAGGER_2' | 'OPENAPI_3' | null
  base_documentada: string | null
  rota_post_documentada: string | null
  rota_head_documentada: string | null
  campo_dps_gzip_documentado: boolean
  algoritmo_api_confirmado: false; credenciamento_verificado: false
  transmissao_habilitada: false; dps_enviada: false; persistido: false
}

export async function queryNfseApiContract(companyId: number, environment: NfseEnvironment = 'HOMOLOGACAO'): Promise<NfseApiContract> {
  if (environment !== 'PRODUCAO' && environment !== 'HOMOLOGACAO') throw new Error('Ambiente NFS-e incompatível.')
  const data = await localRequest<NfseApiContract>(companyId, environment === 'PRODUCAO' ? 'nfse/diagnostico-contrato-producao' : 'nfse/diagnostico-contrato-homologacao', 'POST', {
    confirmacao_consulta_documentacao: true,
  })
  const validCode = (v: unknown) => v === null || (typeof v === 'number' && Number.isInteger(v) && v >= 100 && v <= 599)
  const validPath = (v: unknown, re: RegExp) => v === null || (typeof v === 'string' && v.length <= 240 && re.test(v))
  if (data?.empresa_id !== companyId || data.ambiente !== environment ||
      (environment === 'PRODUCAO' && data.base_documentada !== null && data.base_documentada !== '/v2') ||
      !['SEM_RESPOSTA', 'HTTP_NAO_OK', 'DOCUMENTACAO_SEM_OPENAPI', 'OPENAPI_IDENTIFICADO'].includes(data.status) ||
      !validCode(data.codigo_http_docs) || !validCode(data.codigo_http_openapi) ||
      !validCode(data.codigo_http_inicializador) ||
      !['SEM_RESPOSTA', 'HTTP_NAO_OK', 'CONTEUDO_INCOMPATIVEL', 'HTML_SEM_REFERENCIA',
        'INICIALIZADOR_SEM_REFERENCIA', 'OPENAPI_NAO_IDENTIFICADO', 'OPENAPI_IDENTIFICADO'].includes(data.detalhe_documentacao) ||
      !validPath(data.base_documentada, /^\/(?:[A-Za-z0-9_-]+\/)*[A-Za-z0-9_-]*$/) ||
      !validPath(data.rota_post_documentada, /^\/(?:[A-Za-z0-9_-]+\/)*nfse\/?$/i) ||
      !validPath(data.rota_head_documentada, /^\/(?:[A-Za-z0-9_-]+\/)*dps\/\{[A-Za-z][A-Za-z0-9_]*\}\/?$/i) ||
      (data.formato !== null && !['SWAGGER_2', 'OPENAPI_3'].includes(data.formato)) ||
      typeof data.campo_dps_gzip_documentado !== 'boolean' ||
      data.algoritmo_api_confirmado !== false || data.credenciamento_verificado !== false ||
      data.transmissao_habilitada !== false || data.dps_enviada !== false || data.persistido !== false ||
      (data.status === 'OPENAPI_IDENTIFICADO' ? data.formato === null : data.formato !== null ||
        data.base_documentada !== null || data.rota_post_documentada !== null ||
        data.rota_head_documentada !== null || data.campo_dps_gzip_documentado)) {
    throw new Error('Resposta incompatível com o diagnóstico do contrato NFS-e.')
  }
  return data
}


export type NfseDpsRoute = {
  base: '/SefinNacional' | '/API/SefinNacional'
  codigo_http: number | null
  estado: 'SEM_RESPOSTA' | 'HTTP_SEM_JSON' | 'JSON_RECEBIDO' | 'ERRO_FISCAL' | 'POSSIVEL_NFSE'
  codigos_erro: string[]
}

export type NfseDpsQuery = {
  empresa_id: number; ambiente: 'HOMOLOGACAO'; serie: number; numero: string
  status: 'HTTP_RECEBIDO' | 'SEM_RESPOSTA'; codigo_http: number | null
  disponibilidade_confirmada: false; dps_enviada: false; numero_reservado: false
  sondagens_rotas: NfseDpsRoute[]
}

export async function queryNfseDps(companyId: number, serie: number, numero: number, sondarRotas = false): Promise<NfseDpsQuery> {
  const data = await localRequest<NfseDpsQuery>(companyId, 'nfse/consultar-dps-homologacao', 'POST', {
    serie, numero, confirmacao_consulta_homologacao: true,
    ...(sondarRotas ? { sondar_rotas: true } : {}),
  })
  const code = data?.codigo_http
  const sondagens = data?.sondagens_rotas ?? []
  if (!Array.isArray(sondagens) || sondagens.length !== (sondarRotas ? 2 : 0) ||
      new Set(sondagens.map(s => s.base)).size !== sondagens.length ||
      sondagens.some(s => !['/SefinNacional', '/API/SefinNacional'].includes(s.base) ||
        !['SEM_RESPOSTA', 'HTTP_SEM_JSON', 'JSON_RECEBIDO', 'ERRO_FISCAL', 'POSSIVEL_NFSE'].includes(s.estado) ||
        (s.codigo_http !== null && (!Number.isInteger(s.codigo_http) || s.codigo_http < 100 || s.codigo_http > 599)) ||
        !Array.isArray(s.codigos_erro) || s.codigos_erro.length > 8 ||
        s.codigos_erro.some(c => typeof c !== 'string' || !/^E[0-9]{3,5}$/.test(c)))) {
    throw new Error('Resposta incompatível com a sondagem de rotas.')
  }
  if (data?.empresa_id !== companyId || data.ambiente !== 'HOMOLOGACAO' ||
      data.serie !== serie || data.numero !== String(numero) ||
      data.disponibilidade_confirmada !== false || data.dps_enviada !== false ||
      data.numero_reservado !== false ||
      !((data.status === 'SEM_RESPOSTA' && code === null) ||
        (data.status === 'HTTP_RECEBIDO' && typeof code === 'number' &&
         Number.isInteger(code) && code >= 100 && code <= 599))) {
    throw new Error('Resposta incompatível com a consulta da DPS de homologação.')
  }
  return { ...data, sondagens_rotas: sondagens }
}


export type NfseAliquotaMunicipal = {
  empresa_id: number; servico_id: number; ambiente: 'HOMOLOGACAO'
  municipio: string; codigo_completo: string; competencia: string
  status: 'PARAMETRO_ENCONTRADO' | 'SEM_PARAMETRO' | 'SEM_RESPOSTA' | 'HTTP_NAO_OK' | 'RESPOSTA_INCOMPATIVEL'
  codigo_http: number | null
  parametro: { incidencia: 'SIM' | 'NAO' | null; aliquota_parametrizada: string | null; vigencia_inicio: string; vigencia_fim: string | null } | null
  classificacao_confirmada: false; persistido: false; dps_enviada: false
}

export async function queryNfseAliquota(companyId: number, serviceId: number, nacional: string, municipal: string, competencia: string): Promise<NfseAliquotaMunicipal> {
  const data = await localRequest<NfseAliquotaMunicipal>(companyId, `nfse/servicos/${serviceId}/consultar-aliquota-homologacao`, 'POST', {
    codigo_tributacao_nacional: nacional, desdobramento_municipal: municipal, competencia,
    confirmacao_consulta_homologacao: true,
  })
  const completo = `${nacional.slice(0,2)}.${nacional.slice(2,4)}.${nacional.slice(4,6)}.${municipal}`
  const p = data?.parametro, code = data?.codigo_http
  const isoDate = (v: unknown) => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v)
  const val = p?.aliquota_parametrizada
  if (data?.empresa_id !== companyId || data.servico_id !== serviceId || data.ambiente !== 'HOMOLOGACAO' ||
      data.codigo_completo !== completo || data.competencia !== competencia || !/^[0-9]{7}$/.test(data.municipio) ||
      data.classificacao_confirmada !== false || data.persistido !== false || data.dps_enviada !== false ||
      !['PARAMETRO_ENCONTRADO','SEM_PARAMETRO','SEM_RESPOSTA','HTTP_NAO_OK','RESPOSTA_INCOMPATIVEL'].includes(data.status) ||
      (data.status === 'SEM_RESPOSTA' ? code !== null : typeof code !== 'number' || !Number.isInteger(code) || code < 100 || code > 599) ||
      (data.status === 'HTTP_NAO_OK' ? code === 200 : data.status !== 'SEM_RESPOSTA' && code !== 200) ||
      (data.status === 'PARAMETRO_ENCONTRADO' ? !p ||
        ![null,'SIM','NAO'].includes(p.incidencia) ||
        (val !== null && (typeof val !== 'string' || !/^[0-9]+(\.[0-9]{1,4})?$/.test(val) || Number(val) > 100)) ||
        (val === null && p.incidencia === null) ||
        !isoDate(p.vigencia_inicio) || p.vigencia_inicio > competencia ||
        (p.vigencia_fim !== null && (!isoDate(p.vigencia_fim) || p.vigencia_fim < competencia))
        : p !== null)) {
    throw new Error('Resposta incompatível com a consulta de ISS municipal.')
  }
  return data
}


export type NfseSignatureLab = {
  empresa_id: number; ambiente: 'LABORATORIO'
  assinatura_sha1_lab: true; assinatura_sha256_lab: true; pacote_lab_validado: true
  retorno_compativel: true; rejeicao_informada: true; retorno_inconclusivo_bloqueado: true
  a1_real_utilizado: false; dps_enviada: false; nfse_autorizada: false; persistido: false
}
export async function testNfseSignatureResponse(companyId: number): Promise<NfseSignatureLab> {
  const data = await localRequest<NfseSignatureLab>(companyId, 'nfse/ensaio-assinatura-retorno', 'POST', {
    confirmacao_ensaio_local: true,
  })
  if (data?.empresa_id !== companyId || data.ambiente !== 'LABORATORIO' ||
      data.assinatura_sha1_lab !== true || data.assinatura_sha256_lab !== true ||
      data.pacote_lab_validado !== true || data.retorno_compativel !== true ||
      data.rejeicao_informada !== true || data.retorno_inconclusivo_bloqueado !== true ||
      data.a1_real_utilizado !== false || data.dps_enviada !== false ||
      data.nfse_autorizada !== false || data.persistido !== false) {
    throw new Error('Resposta de laboratório incompatível.')
  }
  return data
}


export type NfseEmissionStatus = {
  empresa_id: number; pedido_id: number; serie: number; numero: string
  ambiente: NfseEnvironment; autorizado: false; tentativas_envio: 0 | 1
  status: 'PREPARADA_LOCAL' | 'ASSINADA_LOCAL' | 'ENVIO_INICIADO' | 'CONSULTA_NECESSARIA'
    | 'REJEICAO_INFORMADA' | 'RETORNO_COMPATIVEL' | 'ROTA_PENDENTE' | 'CONSULTA_PREVIA_PENDENTE'
  codigo_http: number | null; codigos_erro: string[]; xml_retorno_preservado: boolean
  validacao_retorno?: 'XSD_INTEGRAL' | 'XSD_CEP_EMITENTE_SEM_ZERO' | null
  assinatura_retorno?: 'VALIDADA' | 'NAO_CONFIRMADA' | 'CADEIA_PENDENTE' | null
  numero_nfse?: string | null
  sondagens: { base: string; codigo_http: number | null }[]
}
export async function nfseEmission(record: NfseLocalDps, action?: 'ENVIAR' | 'CONSULTAR') {
  if (!validLocalDps(record, record.empresa_id, record.pedido_id, record.ambiente)) throw new Error('Registro fiscal incompatível.')
  const production = record.ambiente === 'PRODUCAO'
  const result = await localRequest<NfseEmissionStatus>(record.empresa_id,
    'vendas/' + record.pedido_id + '/nfse/' + (production ? 'emissao-producao' : 'emissao-homologacao'), action ? 'POST' : 'GET',
    action ? { serie: record.serie, numero: record.numero, acao: action,
      ...(production ? { ambiente: 'PRODUCAO', confirmacao_emissao_producao: true } : { confirmacao_exclusiva_homologacao: true }) } : undefined)
  const semEnvio = ['PREPARADA_LOCAL','ASSINADA_LOCAL','ROTA_PENDENTE','CONSULTA_PREVIA_PENDENTE']
  const comEnvio = ['ENVIO_INICIADO','CONSULTA_NECESSARIA','REJEICAO_INFORMADA','RETORNO_COMPATIVEL']
  if (!result || result.empresa_id !== record.empresa_id || result.pedido_id !== record.pedido_id ||
      result.serie !== record.serie || result.numero !== record.numero || result.ambiente !== record.ambiente ||
      result.autorizado !== false ||
      !(result.tentativas_envio === 0 && semEnvio.includes(result.status) ||
        result.tentativas_envio === 1 && comEnvio.includes(result.status)) ||
      !Array.isArray(result.codigos_erro) || !result.codigos_erro.every(c => typeof c === 'string' && /^E[0-9]{3,5}$/.test(c)) ||
      !Array.isArray(result.sondagens) || typeof result.xml_retorno_preservado !== 'boolean' ||
      (result.validacao_retorno != null && !['XSD_INTEGRAL', 'XSD_CEP_EMITENTE_SEM_ZERO'].includes(result.validacao_retorno)) ||
      (result.validacao_retorno != null && !result.xml_retorno_preservado) ||
      (result.assinatura_retorno != null && (!result.xml_retorno_preservado ||
        !['VALIDADA', 'NAO_CONFIRMADA', 'CADEIA_PENDENTE'].includes(result.assinatura_retorno))) ||
      (result.assinatura_retorno === 'VALIDADA' ?
        typeof result.numero_nfse !== 'string' || !/^[1-9][0-9]{0,12}$/.test(result.numero_nfse) :
        result.numero_nfse != null))
    throw new Error('Resposta de emissão incompatível. Consulte a situação antes de qualquer ação.')
  return result
}

// Mantém os consumidores do fluxo aprovado de homologação.
export const nfseHomologEmission = nfseEmission


export async function downloadNfseXml(
  record: NfseLocalDps,
  status: NfseEmissionStatus,
): Promise<void> {
  if (!validLocalDps(record, record.empresa_id, record.pedido_id, record.ambiente) ||
      status.empresa_id !== record.empresa_id ||
      status.pedido_id !== record.pedido_id ||
      status.ambiente !== record.ambiente ||
      status.serie !== record.serie ||
      status.numero !== record.numero ||
      status.assinatura_retorno !== 'VALIDADA' ||
      !status.xml_retorno_preservado ||
      !status.numero_nfse ||
      !/^[1-9][0-9]{0,12}$/.test(status.numero_nfse)) {
    throw new Error('XML autorizado ainda indisponivel.')
  }

  const headers = await getApiAuthHeaders()

  if (Number(headers['X-Empresa-ID']) !== record.empresa_id) {
    throw new Error('Empresa ativa mudou.')
  }

  const response = await fetch(
    `${apiConfig.baseUrl}/fiscal/vendas/${record.pedido_id}/nfse/xml`,
    { method: 'GET', cache: 'no-store', headers },
  )

  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(typeof error?.detail === 'string'
      ? error.detail : 'XML indisponivel.')
  }

  const blob = await response.blob()
  const xml = new DOMParser().parseFromString(
    await blob.text(), 'application/xml'
  )

  const ns = 'http://www.sped.fazenda.gov.br/nfse'
  const field = (name: string) =>
    xml.getElementsByTagNameNS(ns, name)[0]?.textContent

  if (xml.documentElement.localName !== 'NFSe' ||
      xml.documentElement.namespaceURI !== ns ||
      xml.getElementsByTagName('parsererror').length ||
      field('nNFSe') !== status.numero_nfse ||
      field('tpAmb') !== (record.ambiente === 'PRODUCAO' ? '1' : '2')) {
    throw new Error('XML incompativel com a NFS-e selecionada.')
  }

  if (Number((await getApiAuthHeaders())['X-Empresa-ID']) !== record.empresa_id) {
    throw new Error('Empresa ativa mudou.')
  }

  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `nfse-${status.numero_nfse}-${record.ambiente.toLowerCase()}.xml`
  document.body.appendChild(link)
  try {
    link.click()
  } finally {
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}


export async function downloadNfsePdf(
  record: NfseLocalDps,
  status: NfseEmissionStatus,
  visualizar = false,
): Promise<void> {
  if (!validLocalDps(record, record.empresa_id, record.pedido_id, record.ambiente) ||
      status.empresa_id !== record.empresa_id ||
      status.pedido_id !== record.pedido_id ||
      status.ambiente !== record.ambiente ||
      status.serie !== record.serie ||
      status.numero !== record.numero ||
      status.assinatura_retorno !== 'VALIDADA' ||
      !status.xml_retorno_preservado ||
      !status.numero_nfse ||
      !/^[1-9][0-9]{0,12}$/.test(status.numero_nfse)) {
    throw new Error('XML autorizado ainda indisponivel.')
  }

  const headers = await getApiAuthHeaders()

  if (Number(headers['X-Empresa-ID']) !== record.empresa_id) {
    throw new Error('Empresa ativa mudou.')
  }


  const response = await fetch(
    `${apiConfig.baseUrl}/fiscal/vendas/${record.pedido_id}/nfse/pdf`,
    { method: 'GET', cache: 'no-store', headers },
  )

  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(typeof error?.detail === 'string'
      ? error.detail : 'DANFSe indisponivel.')
  }

  const blob = await response.blob()

  if (blob.type.split(';')[0] !== 'application/pdf' ||
      await blob.slice(0, 5).text() !== '%PDF-') {
    throw new Error('PDF invalido.')
  }

  if (Number((await getApiAuthHeaders())['X-Empresa-ID']) !== record.empresa_id) {
    throw new Error('Empresa ativa mudou.')
  }

  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url

  if (visualizar) {
    link.target = '_blank'
    link.rel = 'noopener noreferrer'
  } else {
    link.download = `nfse-${status.numero_nfse}-${record.ambiente.toLowerCase()}.pdf`
  }

  document.body.appendChild(link)
  try {
    link.click()
  } finally {
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 60000)
  }
}
