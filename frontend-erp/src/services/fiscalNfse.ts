import { apiConfig } from './api'
import { getApiAuthHeaders } from './auth'
import type { FiscalPreparation } from './fiscal'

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
  regime_tributario: string | null
  provedor_alvo: 'EMISSOR_NACIONAL' | null
  leiaute_alvo: '1.02' | null
  pendencias_cadastrais: FiscalPreparation['pendencias']
  revisao: NfseReview | null
  pode_revisar: boolean
  ambiente: 'DESENVOLVIMENTO'
  emissao_habilitada: false
  persistido: false
  transmitido: false
  aviso: string
}

export async function prepareNfse(saleId: number, review?: NfseReview, expectedCompanyId?: number): Promise<NfsePreparation> {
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
      prep.apto_transmissao !== false || data.ambiente !== 'DESENVOLVIMENTO' ||
      data.emissao_habilitada !== false || data.persistido !== false || data.transmitido !== false ||
      !prep.itens.every(item => item.tipo_item === 'SERVICO') ||
      (review ? data.revisao?.referencia_preparacao !== review.referencia_preparacao : data.revisao !== null)) {
    throw new Error('Resposta incompatível com a preparação consultiva da NFS-e.')
  }
  return data
}
