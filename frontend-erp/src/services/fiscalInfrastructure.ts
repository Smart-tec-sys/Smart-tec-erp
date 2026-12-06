import { request, apiConfig } from './api'
import { getApiAuthHeaders } from './auth'

export type FiscalEstablishment = { id: number; empresa_id: number; cnpj: string; nome: string; configuracao: Record<string, unknown> }
export type NcmCharacteristics = { descricao: string; composicao: string; finalidade: string; tipo: string; funcionamento: string }
export type NcmAnalysis = {
  situacao: 'PENDENTE' | 'SUGESTAO' | 'VALIDADO'; codigo?: string; motivo?: string; versao_id?: number
  sugestoes: { codigo: string; exige_aprovacao: true; similaridade?: number }[]
}

async function company() {
  const headers = await getApiAuthHeaders()
  const id = headers['X-Empresa-ID']
  if (!id || !Number.isSafeInteger(Number(id)) || Number(id) <= 0) throw new Error('Empresa ativa não identificada.')
  return { headers, id }
}

async function sameCompany(id: string) {
  if ((await company()).id !== id) throw new Error('A empresa ativa mudou. Reabra a configuração fiscal.')
}

async function call<T>(path: string, method = 'GET', body?: unknown, empresaEsperada?: string): Promise<T> {
  const { id, headers } = await company()
  if (empresaEsperada !== undefined && id !== empresaEsperada) {
    throw new Error('A empresa ativa mudou. Reabra o produto.')
  }
  const result = await request<T>(`/fiscal/infra${path}`, {
    method, headers, ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  await sameCompany(id)
  return result
}

export const listFiscalEstablishments = () => call<FiscalEstablishment[]>('/estabelecimentos')
export const createFiscalEstablishment = (cnpj: string, nome: string, configuracao: Record<string, unknown>) =>
  call<FiscalEstablishment>('/estabelecimentos', 'POST', { cnpj, nome, configuracao })
export const updateFiscalEstablishment = (id: number, cnpj: string, nome: string, configuracao: Record<string, unknown>) =>
  call<FiscalEstablishment>(`/estabelecimentos/${id}`, 'PUT', { cnpj, nome, configuracao })
export const configureFiscalNumbering = (id: number, ambiente: string, serie: number, proximo_numero: number) =>
  call<{ configurada: boolean }>(`/estabelecimentos/${id}/numeracao`, 'POST', { ambiente, serie, proximo_numero, modelo: '55' })
export const getFiscalCertificate = (id: number) =>
  call<{ situacao: 'AUSENTE' | 'VALIDO' | 'EXPIRADO'; valido_ate?: string }>(`/estabelecimentos/${id}/certificado`)
export const updateOfficialNcm = () => call<{ id: number; versao: string; codigos: number }>('/ncm/atualizar', 'POST')
export const analyzeNcm = (id: number, characteristics: NcmCharacteristics) =>
  call<NcmAnalysis>(`/ncm/produtos/${id}/analisar`, 'POST', characteristics)
export const approveNcm = (id: number, versao_id: number, codigo: string, caracteristicas: NcmCharacteristics, justificativa: string, empresaEsperada?: string) =>
  call<{ codigo: string }>(`/ncm/produtos/${id}/aprovar`, 'POST', {
    versao_id, codigo, caracteristicas, justificativa, origem: 'REVISAO_MANUAL_RESPONSAVEL_FISCAL',
  }, empresaEsperada)
export type FiscalDocumentSummary = {
  id: number
  empresa_id: number
  estabelecimento_id: number
  pedido_id: number
  tipo: 'NFE' | 'NFCE'
  referencia_preparacao: string
  status: 'PREPARADO'
  numero: null
  serie: number
  ambiente: 'HOMOLOGACAO' | 'PRODUCAO'
  modelo: '55' | '65'
  autorizado: false
  persistido: true
  transmissao_disponivel: false
  pendencias: { codigo: string; campo: string; mensagem: string }[]
  pendencias_preparacao: { codigo: string; campo: string; mensagem: string }[]
}

export async function saveFiscalDraft(
  pedidoId: number, establishmentId: number, type: 'NFE' | 'NFCE', reference: string,
): Promise<FiscalDocumentSummary> {
  if (!Number.isSafeInteger(pedidoId) || pedidoId <= 0 ||
      !Number.isSafeInteger(establishmentId) || establishmentId <= 0 ||
      !/^[a-f0-9]{64}$/.test(reference)) {
    throw new Error('Preparação fiscal ou estabelecimento inválido.')
  }
  const companyId = (await company()).id
  const idempotencia = `sale_${pedidoId}_${type}_${establishmentId}_${reference}`
  const result = await call<FiscalDocumentSummary>('/documentos', 'POST', {
    pedido_id: pedidoId, estabelecimento_id: establishmentId, tipo: type,
    referencia_preparacao: reference, idempotencia,
  })
  if (String(result.empresa_id) !== companyId || result.pedido_id !== pedidoId ||
      result.estabelecimento_id !== establishmentId || result.tipo !== type ||
      result.referencia_preparacao !== reference || result.status !== 'PREPARADO' ||
      result.numero !== null || result.autorizado !== false || result.persistido !== true ||
      result.transmissao_disponivel !== false) {
    throw new Error('Documento retornado não corresponde à preparação fiscal solicitada.')
  }
  return result
}

export async function uploadFiscalCertificate(establishmentId: number, file: File, password: string) {
  const { headers, id } = await company()
  const endpoint = new URL(apiConfig.baseUrl)
  if (endpoint.protocol !== 'https:' && !['127.0.0.1', 'localhost', '[::1]'].includes(endpoint.hostname)) {
    throw new Error('Upload de certificado exige HTTPS fora do ambiente local.')
  }
  if (file.size > 1000000 || !/\.(pfx|p12)$/i.test(file.name)) throw new Error('Certificado deve ser .pfx/.p12 e ter até 1 MB.')
  const body = new FormData()
  body.append('arquivo', file)
  body.append('senha', password)
  const response = await fetch(`${apiConfig.baseUrl}/fiscal/infra/estabelecimentos/${establishmentId}/certificado`, {
    method: 'POST', headers, body, cache: 'no-store', redirect: 'error',
  })
  await sameCompany(id)
  if (!response.ok) throw new Error(`Importação A1 recusada (${response.status}). Verifique permissão, senha, CNPJ, cadeia e validade.`)
  return response.json() as Promise<{ situacao: string }>
}


export type OfficialNcm = {
  codigo: string
  descricao: string
  versao_id: number
  vigente: boolean
  exige_aprovacao: boolean
}

export const searchOfficialNcm = (
  busca: string, empresaEsperada: string
) => call<OfficialNcm[]>(
  '/ncm/pesquisar?' + new URLSearchParams({
    busca, limite: '30'
  }),
  'GET', undefined, empresaEsperada
)
