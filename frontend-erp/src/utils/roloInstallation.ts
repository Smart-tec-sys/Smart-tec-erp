import Decimal from 'decimal.js'
import type { BudgetProduct } from '../types/budget'

type AutomaticInstallation = { tipo: 'TRANSPASSADA'; largura_vao_m: string; transpasse_cm: string; modo?: undefined }
export type IndividualInstallation = { tipo: 'TRANSPASSADA' | 'LADO_A_LADO'; largura_vao_m: string; transpasse_cm: string; modo: 'INDIVIDUAL'; grupo: string; peca: number; total_pecas: number }
export type RoloInstallation = AutomaticInstallation | IndividualInstallation
export type RoloPieceDraft = { width: string; height: string; larguraFixada?: boolean }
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
// Medidas em milímetros inteiros: descartar a fração de mm e arredondar
// ao múltiplo de 5 mm mais próximo. Não normalizar o vão medido.
const formatarMm = (mm: Decimal) => mm.div(1000).toFixed(3).replace(/(\.\d{2})0$/, '$1').replace('.', ',')
export function normalizarMedidaPeca(valor: string): string {
  const n = decimal(valor)
  return n ? formatarMm(n.times(1000).floor().div(5).toDecimalPlaces(0, Decimal.ROUND_HALF_UP).times(5)) : valor
}

function alvoFisicoMm(item: BudgetProduct): Decimal | null {
  if (!validCount(item.quantity) || item.instalacaoRolo?.modo === 'INDIVIDUAL') return null
  const config = item.instalacaoRolo
  if (config) {
    if (!larguraTranspassada(config, item.quantity)) return null
    const vao = decimal(config.largura_vao_m)!, transpasse = decimal(config.transpasse_cm)!
    return vao.times(1000).plus(transpasse.times(10).times(item.quantity - 1)).ceil()
  }
  const largura = decimal(item.width)
  return largura?.gt(0) ? largura.times(item.quantity).times(1000).ceil() : null
}

/** Redistribuição por passos de 5 mm; sobra menor que 5 mm vai para a
 * última peça automática. A soma física cobre o vão sem acumular erros. */
export function redistribuirLargurasPecas(item: BudgetProduct, pecas: RoloPieceDraft[]): RoloPieceDraft[] {
  const alvo = alvoFisicoMm(item)
  if (!alvo || pecas.length !== item.quantity) return pecas
  const livres = pecas.filter(p => !p.larguraFixada).length
  if (!livres) return pecas
  const fixas = pecas.filter(p => p.larguraFixada).map(p => decimal(normalizarMedidaPeca(p.width)))
  const transpasseMm = (decimal(item.instalacaoRolo?.transpasse_cm ?? '0') ?? new Decimal(0)).times(10)
  if (fixas.some(w => !w || w.times(1000).lte(transpasseMm))) return pecas
  const resto = fixas.reduce<Decimal>((acc, w) => acc.minus(w!.times(1000)), alvo)
  if (resto.lte(0)) return pecas
  const passos = resto.div(5).floor(), base = passos.div(livres).floor()
  const extras = passos.minus(base.times(livres)).toNumber()
  const residual = resto.minus(passos.times(5))
  let indice = 0
  const sugeridas = pecas.map(p => {
    if (p.larguraFixada) return p
    const i = indice++
    const mm = base.plus(i >= livres - extras ? 1 : 0).times(5).plus(i === livres - 1 ? residual : 0)
    return {...p, width:formatarMm(mm)}
  })
  // Não substituir sugestões anteriores quando não há espaço para a
  // quantidade de peças restante (incluindo o transpasse mínimo).
  return sugeridas.some(p => !p.larguraFixada && !decimal(p.width)?.times(1000).gt(transpasseMm)) ? pecas : sugeridas
}

export function editarMedidaPeca(item: BudgetProduct, pecas: RoloPieceDraft[], indice: number,
  campo: 'width' | 'height', valor: string, redistribuir = true): RoloPieceDraft[] {
  const novas = pecas.map((p, i) => i === indice
    ? {...p, [campo]:valor, ...(campo === 'width' ? {larguraFixada:true} : {})}
    : p)
  return campo === 'width' && redistribuir ? redistribuirLargurasPecas(item, novas) : novas
}

/** Os valores digitados permanecem editáveis até sair do campo/aplicar.
 * A compensação em mm da peça automática não sofre outro arredondamento. */
export function prepararMedidasPecas(pecas: RoloPieceDraft[]): RoloPieceDraft[] {
  return pecas.map(p => ({
    width:p.larguraFixada ? normalizarMedidaPeca(p.width) : p.width,
    height:normalizarMedidaPeca(p.height),
  }))
}

export function conferirLargurasPecas(item: BudgetProduct, pecas: RoloPieceDraft[]) {
  const alvo = alvoFisicoMm(item)
  const larguras = prepararMedidasPecas(pecas).map(p => decimal(p.width))
  const soma = larguras.every(w => w && w.gt(0))
    ? larguras.reduce<Decimal>((acc,w)=>acc.plus(w!.times(1000)),new Decimal(0))
    : null
  const diferenca = alvo && soma ? alvo.minus(soma) : null
  return {
    alvo:alvo ? formatarMm(alvo) : '',
    soma:soma ? formatarMm(soma) : '',
    corresponde:diferenca?.eq(0) ?? false,
    diferenca:diferenca && !diferenca.eq(0) ? formatarMm(diferenca.abs()) : '',
    faltante:diferenca?.gt(0) ?? false,
  }
}
export function medidasIniciaisPecas(item: BudgetProduct): RoloPieceDraft[] {
  if (!validCount(item.quantity) || item.instalacaoRolo?.modo === 'INDIVIDUAL') return []
  const pecas = Array.from({length:item.quantity}, () => ({width:item.width,height:normalizarMedidaPeca(item.height)}))
  return redistribuirLargurasPecas(item, pecas)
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
