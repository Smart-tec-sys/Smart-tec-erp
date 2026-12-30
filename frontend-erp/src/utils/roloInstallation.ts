import Decimal from 'decimal.js'

export type RoloInstallation = { tipo: 'TRANSPASSADA'; largura_vao_m: string; transpasse_cm: string }
const decimal = (v: string) => {
  const raw = v.trim().replace(',', '.')
  if (!/^\d+(\.\d+)?$/.test(raw)) return null
  try { return new Decimal(raw) } catch { return null }
}
export function larguraTranspassada(config: RoloInstallation, quantidade: number): string {
  const vao = decimal(config.largura_vao_m), transpasse = decimal(config.transpasse_cm)
  if (!vao || !transpasse || !vao.gt(0) || !transpasse.gt(0) || !Number.isInteger(quantidade) || quantidade < 2 || quantidade > 13) return ''
  if (transpasse.div(100).gte(vao)) return ''
  // Banco registra largura em milímetros. Arredondar para cima evita fresta.
  const largura = vao.plus(transpasse.div(100).times(quantidade - 1)).div(quantidade).toDecimalPlaces(3, Decimal.ROUND_CEIL)
  if (largura.lte(transpasse.div(100))) return ''
  return largura.toFixed(3).replace('.', ',')
}
export function configTranspassada(larguraPeca: string, quantidade: number): RoloInstallation {
  const l = decimal(larguraPeca)
  // Ao trocar, conservar o vão correspondente às medidas lado a lado.
  return { tipo: 'TRANSPASSADA', largura_vao_m: l && l.gt(0) ? l.times(quantidade).toString().replace('.', ',') : '', transpasse_cm: '7' }
}
export function larguraVaoAoVoltar(config: RoloInstallation, quantidade: number): string {
  const vao = decimal(config.largura_vao_m)
  return vao && vao.gt(0) && Number.isInteger(quantidade) && quantidade > 0
    ? vao.div(quantidade).toDecimalPlaces(3, Decimal.ROUND_CEIL).toFixed(3).replace('.', ',') : ''
}
export function roloCompradoSobMedida(produto: { nome: string; modelo_tecnico?: string | null; oferta_fornecedor?: { modalidade: string } }): boolean {
  const norm = (v: string) => v.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toUpperCase()
  return produto.oferta_fornecedor?.modalidade === 'FORNECEDOR_SOB_MEDIDA' &&
    (/^ROLO(?:\s|_|$)/.test(norm(produto.modelo_tecnico || '')) || /^(?:PERSIANA\s+)?ROLO(?:\s|$)/.test(norm(produto.nome)))
}
