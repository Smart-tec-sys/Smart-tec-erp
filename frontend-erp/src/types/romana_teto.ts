import type { ApiProduct, BudgetProduct, CommercialType } from './budget'

const normalize = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toUpperCase().replaceAll('_', ' ')

export function romanaTetoKind(p: Pick<ApiProduct, 'modelo_tecnico' | 'modelo' | 'nome' | 'oferta_fornecedor' | 'oferta_fornecedor_indisponivel'>): 'MANUAL_BASTAO' | 'MANUAL_CORRENTE' | 'MOTORIZADA' | null {
  if (p.oferta_fornecedor || p.oferta_fornecedor_indisponivel) return null
  const text = normalize(`${p.modelo_tecnico || ''} ${p.modelo || ''} ${p.nome}`)
  if (!text.includes('ROMANA') || !text.includes('TETO')) return null
  if (text.includes('MOTORIZ')) return 'MOTORIZADA'
  return 'MANUAL_BASTAO'
}

export type RomanaTetoComposition = {
  status?: string
  pendencias?: string[]
  custo_materiais?: number | null
  custo_complementar?: number | null
  custo_industrial?: number | null
  itens?: Array<{ componente: string; produto_id: number; unidade: string; quantidade: number; custo_unitario: number; subtotal: number }>
  custos_complementares?: Array<{ nome: string; valor: number; base: string; subtotal: number }>
}

export type RomanaTetoResult = {
  modelo: string
  quantidade_modulos: number
  area_real_m2: number
  area_faturavel_m2: number
  minimo_faturavel_aplicado: boolean
  fabricacao_por_modulo: Record<string, unknown>
  custo_tecnico: number | null
  custo_cadastrado: number | null
  preco_unitario: number
  subtotal: number
  preco_disponivel: boolean
  alertas: string[]
  origem_preco: string
  aviso: string
  receita_romana_teto?: {
    chave: string
    pendencias: string[]
    composicao?: RomanaTetoComposition | null
  }
  tecido_custo_resolvido?: {
    familia: string
    cor: string
    largura_modulo_m: number
    largura_tecido_selecionada_m: number | null
    codigo_fonte: string | null
    produto_fonte_id: number | null
    custo_tecido_m2: number | null
    status: string
  }
}

export type RomanaTetoState = { key: string; result?: RomanaTetoResult; error?: string }

export const romanaTetoPrecoManualPendente = (p: BudgetProduct) =>
  p.productId === 4175 && p.priceManual === true && Number.isFinite(p.price) && p.price > 0 &&
  p.romanaTeto?.result?.receita_romana_teto?.chave === '4175:manual_bastao:BRANCO' &&
  p.romanaTeto.result.receita_romana_teto.composicao != null

export const romanaTetoKey = (p: BudgetProduct, profile: CommercialType) =>
  JSON.stringify([
    p.productId,
    p.width,
    p.height,
    p.quantity,
    p.discount,
    profile,
    p.acao_acionamento || 'MANUAL_BASTAO',
    p.lado_comando || '',
    p.comprimento_bastao || '',
    p.comprimento_corrente_sem_fim || '',
    p.color || '',
  ])