import { request, apiConfig } from './api'
import { getApiAuthHeaders } from './auth'
import type { FiscalCompositionInput, FiscalDestinationInput, FiscalServiceReviewInput } from './fiscal'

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

export type FiscalCentralEstablishment = {
  empresa_id: number
  cnpj: string
  nome: string
  configuracao: Record<string, unknown>
  estabelecimento_id: number | null
}

export async function prepareCentralFiscalEstablishment(): Promise<FiscalCentralEstablishment> {
  const { id } = await company()
  const result = await call<FiscalCentralEstablishment>(
    '/estabelecimentos/preparar-central',
    'GET',
    undefined,
    id,
  )
  if (String(result.empresa_id) !== id) {
    throw new Error('Cadastro fiscal incompatível com a empresa ativa.')
  }
  return result
}

// Reusa o cadastro fiscal existente; nunca usa dados de outra empresa.
export async function getFiscalProductProfile(productId: number, empresaEsperada: string) {
  const { id, headers } = await company()
  if (id !== empresaEsperada || !Number.isSafeInteger(productId) || productId <= 0) {
    throw new Error('Produto ou empresa ativa incompatíveis com a revisão fiscal.')
  }
  const result = await request<{ empresa_id: number; produto_id: number; configurado: boolean; dados: import('./fiscalGuidedReview').FiscalProductProfile }>(
    `/fiscal/cadastros/produtos/${productId}`, { method: 'GET', headers },
  )
  await sameCompany(id)
  if (String(result.empresa_id) !== id || result.produto_id !== productId || !result.configurado) {
    throw new Error('Classificação fiscal do produto não configurada.')
  }
  return result.dados
}

export type FiscalConferenceData = {
  empresa_id: number; pedido_id: number; documento_id: number; referencia_preparacao: string
  emitente: { nome: string; documento: string; cidade: string | null; uf: string | null }
  destinatario: { nome: string | null; documento: string | null; logradouro: string | null; numero: string | null;
    bairro: string | null; cidade: string | null; estado: string | null; cep: string | null } | null
  municipio: string | null
  pagamento: { formas: string[]; condicao: '0' | '1' | null; tipo: '01' | '03' | '20' | null }
  produtos: Record<number, { perfil: import('./fiscalGuidedReview').FiscalProductProfile; codigo_barras: string | null }>
}

export async function getFiscalConferenceData(documentId: number, companyId: string, saleId: number, reference: string) {
  const data = await call<FiscalConferenceData>(`/documentos/${documentId}/dados-conferencia`, 'GET', undefined, companyId)
  if (String(data.empresa_id) !== companyId || data.documento_id !== documentId ||
      data.pedido_id !== saleId || data.referencia_preparacao !== reference) {
    throw new Error('Dados de conferência incompatíveis com a venda e documento ativos.')
  }
  return data
}

export const listFiscalEstablishments = () => call<FiscalEstablishment[]>('/estabelecimentos')
export const createFiscalEstablishment = (cnpj: string, nome: string, configuracao: Record<string, unknown>) =>
  call<FiscalEstablishment>('/estabelecimentos', 'POST', { cnpj, nome, configuracao })
export const updateFiscalEstablishment = (id: number, cnpj: string, nome: string, configuracao: Record<string, unknown>) =>
  call<FiscalEstablishment>(`/estabelecimentos/${id}`, 'PUT', { cnpj, nome, configuracao })
export const syncFiscalMunicipality = (id: number) =>
  call<FiscalEstablishment>(`/estabelecimentos/${id}/sincronizar-municipio`, 'POST')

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
  status: 'PREPARADO' | 'VALIDADO' | 'ASSINADO' | 'TRANSMITIDO' | 'AUTORIZADO' | 'REJEITADO' | 'CANCELADO'
  numero: number | null
  serie: number
  ambiente: 'HOMOLOGACAO' | 'PRODUCAO'
  modelo: '55' | '65'
  autorizado: boolean
  persistido: true
  transmissao_disponivel: false
  reemitido_de_documento_id: number | null
  pendencias: { codigo: string; campo: string; mensagem: string }[]
  pendencias_preparacao: { codigo: string; campo: string; mensagem: string }[]
}

export async function getExistingSaleNfe(pedidoId: number, establishmentId: number, companyId: string) {
  const data = await call<{ documento: FiscalDocumentSummary; total_fiscal: string | null } | null>(
    `/vendas/${pedidoId}/nota-existente?estabelecimento_id=${establishmentId}`, 'GET', undefined, companyId)
  if (data && (String(data.documento.empresa_id) !== companyId || data.documento.pedido_id !== pedidoId ||
      data.documento.estabelecimento_id !== establishmentId || data.documento.tipo !== 'NFE' || data.documento.numero === null)) {
    throw new Error('Nota existente incompatível com a venda selecionada.')
  }
  return data
}

export async function saveFiscalDraft(
  pedidoId: number, establishmentId: number, type: 'NFE' | 'NFCE', reference: string,
  destinatarioFiscal?: FiscalDestinationInput, revisaoItensServico: FiscalServiceReviewInput[] = [],
  reemitir?: { documentoId: number; fundamento: string },
  composicaoFiscal?: FiscalCompositionInput,
): Promise<FiscalDocumentSummary> {
  if (!Number.isSafeInteger(pedidoId) || pedidoId <= 0 ||
      !Number.isSafeInteger(establishmentId) || establishmentId <= 0 ||
      !/^[a-f0-9]{64}$/.test(reference)) {
    throw new Error('Preparação fiscal ou estabelecimento inválido.')
  }
  const companyId = (await company()).id
  const idempotencia = reemitir
    ? `reissue_${reemitir.documentoId}_${crypto.randomUUID()}`
    : `sale_${pedidoId}_${type}_${establishmentId}_${reference}`
  const result = await call<FiscalDocumentSummary>('/documentos', 'POST', {
    pedido_id: pedidoId, estabelecimento_id: establishmentId, tipo: type,
    referencia_preparacao: reference, idempotencia,
    destinatario_fiscal: destinatarioFiscal,
    revisao_itens_servico: revisaoItensServico,
    composicao_fiscal: composicaoFiscal,
    reemitir_documento_id: reemitir?.documentoId,
    fundamento_reemissao: reemitir?.fundamento,
  })
  if (String(result.empresa_id) !== companyId || result.pedido_id !== pedidoId ||
      result.estabelecimento_id !== establishmentId || result.tipo !== type ||
      result.referencia_preparacao !== reference ||
      (result.status === 'PREPARADO' ? result.numero !== null : !Number.isSafeInteger(result.numero) || Number(result.numero) <= 0) ||
      result.autorizado !== (result.status === 'AUTORIZADO') || result.persistido !== true ||
      result.transmissao_disponivel !== false ||
      result.reemitido_de_documento_id !== (reemitir?.documentoId ?? null)) {
    throw new Error('Documento retornado não corresponde à preparação fiscal solicitada.')
  }
  return result
}

export type FiscalXmlDraft = {
  xml: string; xml_sha256: string; numero_sugerido: number; chave: string; aviso: string
}
export type FiscalTaxReview = { item_id: number; cfop: string; cst_csosn: string; origem: string }

export const generateFiscalXml = (id: number, input: Record<string, unknown>, empresaEsperada: string) =>
  call<FiscalXmlDraft>(`/documentos/${id}/gerar-xml`, 'POST', input, empresaEsperada)

export const validateFiscalXml = (
  id: number, draft: FiscalXmlDraft, fundamento: string, itens: FiscalTaxReview[], empresaEsperada: string,
) => call<FiscalDocumentSummary>(
  `/documentos/${id}/validar`, 'POST', {
    xml: draft.xml, xml_sha256_conferido: draft.xml_sha256, revisao_fiscal_confirmada: true,
    fundamento_revisao: fundamento, tributacao_itens: itens,
  }, empresaEsperada,
)

export const signFiscalXml = (id: number, empresaEsperada: string) =>
  call<FiscalDocumentSummary>(
    `/documentos/${id}/assinar`, 'POST', undefined, empresaEsperada,
  )

export type FiscalEmission = {
  documento_id: number; status: 'INCONCLUSIVA' | 'REJEITADA' | 'AUTORIZADA' | 'CANCELADA'
  codigo_sefaz: string | null; motivo_sefaz: string | null; protocolo: string | null
  autorizado: boolean; pode_reemitir: boolean; aviso?: string
}
export type FiscalEmissionState = { habilitada: boolean; consulta_habilitada: boolean; recuperacao_habilitada?: boolean; xml_assinado_sha256?: string | null; emissao: FiscalEmission | null; aviso: string }

type FiscalWsdlResult = { http: number | null; wsdl: boolean; soap12_acao: boolean; erro: string | null; codigo_tls: number | null }
export const diagnoseFiscalWsdl = (id: number, empresaEsperada: string) =>
  call<{ autorizacao: FiscalWsdlResult; consulta: FiscalWsdlResult }>(`/documentos/${id}/diagnostico-wsdl-homologacao`, 'GET', undefined, empresaEsperada)

export const fiscalEmissionState = (id: number, empresaEsperada: string) =>
  call<FiscalEmissionState>(`/documentos/${id}/emissao`, 'GET', undefined, empresaEsperada)
export const emitFiscalHomologation = (id: number, empresaEsperada: string) =>
  call<FiscalEmission>(`/documentos/${id}/emitir-homologacao`, 'POST', undefined, empresaEsperada)
export const consultFiscalHomologation = (id: number, empresaEsperada: string) =>
  call<FiscalEmission>(`/documentos/${id}/consultar-homologacao`, 'POST', undefined, empresaEsperada)

export const emitFiscalProduction = (id: number, empresaEsperada: string, xmlAssinadoSha256: string) => {
  if (!/^[a-f0-9]{64}$/.test(xmlAssinadoSha256)) throw new Error('Confira o XML assinado antes da transmissão.')
  return call<FiscalEmission>(`/documentos/${id}/emitir-producao`, 'POST', {
    autorizo_transmissao: true, xml_assinado_sha256: xmlAssinadoSha256,
  }, empresaEsperada)
}
export const consultFiscalProduction = (id: number, empresaEsperada: string) =>
  call<FiscalEmission>(`/documentos/${id}/consultar-producao`, 'POST', undefined, empresaEsperada)

export const recoverFiscalHomologation217 = (id: number, empresaEsperada: string) =>
  call<FiscalEmission>(`/documentos/${id}/recuperar-217-homologacao`, 'POST', undefined, empresaEsperada)

type FiscalFileIdentification = { numero: number; serie: number; ambiente: 'HOMOLOGACAO' | 'PRODUCAO'; situacao?: string; cancelamento_em_consulta?: boolean }
async function downloadFiscalFile(id: number, empresaEsperada: string, tipo: 'xml-autorizado' | 'danfe', nota?: FiscalFileIdentification) {
  const { headers, id: empresa } = await company()
  if (empresa !== empresaEsperada) throw new Error('A empresa ativa mudou. Reabra a emissão.')
  const response = await fetch(`${apiConfig.baseUrl}/fiscal/infra/documentos/${id}/${tipo}`, {
    headers, cache: 'no-store', redirect: 'error',
  })
  await sameCompany(empresa)
  if (!response.ok) throw new Error(`Arquivo fiscal indisponível (${response.status}).`)
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  try {
    const link = window.document.createElement('a')
    link.href = url
    const identificacao = nota ? `${nota.numero}-serie-${nota.serie}-${nota.ambiente.toLowerCase()}` : String(id)
    link.download = tipo === 'danfe' ? `danfe-${identificacao}.pdf` : `nfe-${identificacao}-${nota?.situacao === 'CANCELADO' || nota?.cancelamento_em_consulta ? 'original' : 'autorizada'}.xml`
    link.click()
  } finally { URL.revokeObjectURL(url) }
}

export const downloadFiscalAuthorizedXml = (id: number, empresaEsperada: string, nota?: FiscalFileIdentification) =>
  downloadFiscalFile(id, empresaEsperada, 'xml-autorizado', nota)
export const downloadFiscalDanfe = (id: number, empresaEsperada: string, nota?: FiscalFileIdentification) =>
  downloadFiscalFile(id, empresaEsperada, 'danfe', nota)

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


export type FiscalCentralFilters = { busca: string; ambiente: '' | 'HOMOLOGACAO' | 'PRODUCAO'; inicio: string; fim: string }
export type FiscalCentralNote = {
  id: number; empresa_id: number; numero: number; serie: number; ambiente: 'HOMOLOGACAO' | 'PRODUCAO';
  pedido_id: number; numero_venda: string | null; cliente: string | null; total_fiscal: string | null;
  data_registro: string; situacao: FiscalDocumentSummary['status'] | 'INCONCLUSIVO';
  chave: string | null; protocolo: string | null; codigo_sefaz: string | null; motivo_sefaz: string | null;
  arquivos_disponiveis: boolean; cancelamento_em_consulta?: boolean; xml_original_disponivel?: boolean;
}
export type FiscalCentralResult = { empresa_id: number; pagina: number; limite: number; total: number; itens: FiscalCentralNote[] }

export async function listFiscalNotes(filters: FiscalCentralFilters, page: number, companyId: string) {
  const params = new URLSearchParams({ pagina: String(page), limite: '25' })
  for (const [key, value] of Object.entries(filters)) if (value.trim()) params.set(key, value.trim())
  const result = await call<FiscalCentralResult>(`/documentos?${params}`, 'GET', undefined, companyId)
  if (String(result.empresa_id) !== companyId || result.pagina !== page || result.itens.some(note =>
    String(note.empresa_id) !== companyId || !Number.isSafeInteger(note.id) || note.id <= 0 ||
    !['HOMOLOGACAO', 'PRODUCAO'].includes(note.ambiente) || (filters.ambiente && note.ambiente !== filters.ambiente))) {
    throw new Error('Lista fiscal incompatível com a empresa ou ambiente selecionado.')
  }
  return result
}

export type FiscalEventType = 'CANCELAMENTO' | 'CCE'
export type FiscalNfeEvent = {
  id: number; tipo: FiscalEventType; sequencia: number; texto: string;
  status: 'REGISTRADO' | 'REJEITADO' | 'INCONCLUSIVO';
  codigo_sefaz: string | null; motivo: string | null; protocolo: string | null; xml_disponivel: boolean
}
export type FiscalNfeEvents = {
  empresa_id: number; documento_id: number; ambiente: FiscalCentralNote['ambiente'];
  cancelamento_habilitado: boolean; cce_habilitada: boolean; eventos: FiscalNfeEvent[]
}
async function fiscalNoteEvents(note: FiscalCentralNote, companyId: string, body?: unknown) {
  const result = await call<FiscalNfeEvents>(`/documentos/${note.id}/eventos-nfe`, body ? 'POST' : 'GET', body, companyId)
  if (String(result.empresa_id) !== companyId || result.documento_id !== note.id || result.ambiente !== note.ambiente) {
    throw new Error('Histórico fiscal incompatível com a nota ou empresa ativa.')
  }
  return result
}
export const getFiscalNoteEvents = (note: FiscalCentralNote, companyId: string) => fiscalNoteEvents(note, companyId)
export function registerFiscalNoteEvent(note: FiscalCentralNote, companyId: string, tipo: FiscalEventType, texto: string) {
  if (note.ambiente !== 'HOMOLOGACAO' || note.situacao !== 'AUTORIZADO' || !note.chave) {
    throw new Error('Evento disponível somente para NF-e autorizada em homologação.')
  }
  return fiscalNoteEvents(note, companyId, { tipo, texto, chave: note.chave, confirmacao: true })
}
export async function downloadFiscalNoteEvent(note: FiscalCentralNote, eventId: number, companyId: string) {
  const { headers, id } = await company()
  if (id !== companyId) throw new Error('A empresa ativa mudou.')
  const response = await fetch(`${apiConfig.baseUrl}/fiscal/infra/documentos/${note.id}/eventos-nfe/${eventId}/xml`, {
    headers, cache: 'no-store', redirect: 'error',
  })
  await sameCompany(id)
  if (!response.ok) throw new Error('XML do evento indisponível.')
  const url = URL.createObjectURL(await response.blob())
  try {
    const link = document.createElement('a')
    link.href = url; link.download = `nfe-${note.numero}-evento-${eventId}-homologacao.xml`; link.click()
  } finally { URL.revokeObjectURL(url) }
}
