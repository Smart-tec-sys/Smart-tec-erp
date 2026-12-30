import Decimal from 'decimal.js'
import type { BudgetProduct } from '../types/budget'

type AutomaticInstallation = { tipo: 'TRANSPASSADA'; largura_vao_m: string; transpasse_cm: string; modo?: undefined }
export type IndividualInstallation = { tipo: 'TRANSPASSADA' | 'LADO_A_LADO'; largura_vao_m: string; transpasse_cm: string; modo: 'INDIVIDUAL'; grupo: string; peca: number; total_pecas: number }
export type RoloInstallation = AutomaticInstallation | IndividualInstallation
export type RoloPieceDraft = { width: string; height: string }
const decimal = (v: string) => {
  const raw = v.trim().replace(',', '.')
  if (!/^\d+(\.\d+)?$/.test(raw) || raw.length > 30) return null
  try { return new Decimal(raw) } catch { return null }
}
const validCount = (n: number) => Number.isInteger(n) && n >= 2 && n <= 13
export function larguraTranspassada(config: RoloInstallation, quantidade: number): string {
  const vao = decimal(config.largura_vao_m), transpasse = decimal(config.transpasse_cm)
  if (config.modo === 'INDIVIDUAL' || !vao || !transpasse || !vao.gt(0) || !transpasse.gt(0) || !validCount(quantidade)) return ''
  if (transpasse.div(100).gte(vao)) return ''
  // Banco registra largura em milímetros. Arredondar para cima evita fresta.
  const largura = vao.plus(transpasse.div(100).times(quantidade - 1)).div(quantidade).toDecimalPlaces(3, Decimal.ROUND_CEIL)
  if (largura.lte(transpasse.div(100))) return ''
  return largura.toFixed(3).replace('.', ',')
}
export function configTranspassada(larguraPeca: string, quantidade: number): AutomaticInstallation {
  const l = decimal(larguraPeca)
  return { tipo: 'TRANSPASSADA', largura_vao_m: l && l.gt(0) ? l.times(quantidade).toString().replace('.', ',') : '', transpasse_cm: '7' }
}
export function larguraVaoAoVoltar(config: RoloInstallation, quantidade: number): string {
  const vao = decimal(config.largura_vao_m)
  return vao && vao.gt(0) && Number.isInteger(quantidade) && quantidade > 0
    ? vao.div(quantidade).toDecimalPlaces(3, Decimal.ROUND_CEIL).toFixed(3).replace('.', ',') : ''
}
export function medidaPecaValida(piece: RoloPieceDraft, transpasseCm = '0'): boolean {
  const w = decimal(piece.width), h = decimal(piece.height), t = decimal(transpasseCm)
  return Boolean(w && h && t && w.gt(t.div(100)) && h.gt(0) && w.decimalPlaces() <= 3 && h.decimalPlaces() <= 3)
}
export function instalacaoRoloValida(item: Pick<BudgetProduct, 'instalacaoRolo' | 'width' | 'height' | 'quantity'>): boolean {
  const config = item.instalacaoRolo
  if (!config) return true
  if (config.modo === 'INDIVIDUAL') return item.quantity === 1 && medidaPecaValida(item, config.transpasse_cm)
  const largura = larguraTranspassada(config, item.quantity)
  return Boolean(largura && decimal(largura)?.eq(decimal(item.width) ?? -1) && medidaPecaValida(item, config.transpasse_cm))
}
export function medidasIniciaisPecas(item: BudgetProduct): RoloPieceDraft[] {
  if (!validCount(item.quantity) || item.instalacaoRolo?.modo === 'INDIVIDUAL') return []
  return Array.from({length:item.quantity}, () => ({width:item.width,height:item.height}))
}
/** Substitui o grupo por itens reais de quantidade 1. Primeiro ID histórico
 * mantido, demais novos; desconto fixo dividido em centavos e sem simulação antiga. */
export function individualizarRolo(rows: BudgetProduct[], id: number, pieces: RoloPieceDraft[], grupo: string): BudgetProduct[] {
  const item = rows.find(p => p.id === id)
  if (!item || !validCount(item.quantity) || item.instalacaoRolo?.modo === 'INDIVIDUAL' || pieces.length !== item.quantity) return rows
  const trans = item.instalacaoRolo
  const base = configTranspassada(item.width,item.quantity)
  const reference = trans?.largura_vao_m || base.largura_vao_m
  if (!decimal(reference)?.gt(0) || (trans && !larguraTranspassada(trans,item.quantity)) || !pieces.every(p=>medidaPecaValida(p,trans?.transpasse_cm ?? '0'))) return rows
  const cents = new Decimal(item.discount || 0).times(100).toDecimalPlaces(0, Decimal.ROUND_HALF_UP).toNumber()
  const each = Math.floor(cents / pieces.length)
  let nextId = Math.max(0,...rows.map(p=>p.id))+1
  const newRows = pieces.map((p,i):BudgetProduct=>({
    ...item, id:i===0?item.id:nextId++, historico:i===0?item.historico:undefined, recalcular:true,
    pecasRoloDraft:undefined, quantity:1, width:p.width, height:p.height, discount:(each+(i<cents-each*pieces.length?1:0))/100,
    rolo:undefined, suggestedPrice:undefined,
    // A escolha anterior de motor é uma sugestão: a simulação existente
    // precisa confirmá-la para as novas medidas, antes de salvar.
    instalacaoRolo:{tipo:trans?'TRANSPASSADA':'LADO_A_LADO',modo:'INDIVIDUAL',grupo,peca:i+1,total_pecas:pieces.length,
      largura_vao_m:reference,transpasse_cm:trans?.transpasse_cm ?? '0'}
  }))
  return rows.flatMap(p=>p.id===id?newRows:[p])
}
export function roloCompradoSobMedida(produto: { nome: string; modelo_tecnico?: string | null; oferta_fornecedor?: { modalidade: string } }): boolean {
  const norm = (v: string) => v.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toUpperCase()
  return produto.oferta_fornecedor?.modalidade === 'FORNECEDOR_SOB_MEDIDA' &&
    (/^ROLO(?:\s|_|$)/.test(norm(produto.modelo_tecnico || '')) || /^(?:PERSIANA\s+)?ROLO(?:\s|$)/.test(norm(produto.nome)))
}
