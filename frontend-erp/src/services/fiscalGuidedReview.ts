import type { FiscalPreparation } from './fiscal'

export type FiscalProductProfile = {
  ncm: string | null; cfop_padrao_saida: string | null; origem_mercadoria: string | null
  csosn: string | null; cst_pis: string | null; cst_cofins: string | null
}
type Item = FiscalPreparation['itens'][number]
const NS = 'http://www.portalfiscal.inf.br/nfe'

function decimal(value: string | null | undefined, digits: number, label: string): string {
  const s = value ?? ''
  if (!new RegExp('^[0-9]{1,11}(\\.[0-9]{1,' + digits + '})?$').test(s)) throw new Error(label + ' ausente ou inválido.')
  return s
}
function cents(value: string | null | undefined, label: string): bigint {
  const v = decimal(value, 2, label)
  const [whole, fraction = ''] = v.split('.')
  return BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0'))
}
function money(v: bigint): string {
  if (v < 0n) throw new Error('Valor fiscal negativo.')
  return (v / 100n).toString() + '.' + (v % 100n).toString().padStart(2, '0')
}
// Multiplicação decimal exata (arredondamento fiscal half-up em centavos).
function gross(quantity: string, price: string): bigint {
  const [q, qf = ''] = quantity.split('.')
  const [p, pf = ''] = price.split('.')
  const numerator = BigInt(q + qf) * BigInt(p + pf) * 100n
  const denominator = 10n ** BigInt(qf.length + pf.length)
  return (numerator * 2n + denominator) / (2n * denominator)
}

export function supportedProfile(item: Item, profile: FiscalProductProfile | undefined): boolean {
  return item.tipo_item === 'PRODUTO' && !!item.ncm && /^\d{8}$/.test(item.ncm) &&
    !!profile && profile.ncm === item.ncm && profile.origem_mercadoria === item.origem &&
    /^[0-8]$/.test(item.origem ?? '') && ['5101', '5102'].includes(profile.cfop_padrao_saida ?? '') &&
    profile.csosn === '102' && ['49', '99'].includes(profile.cst_pis ?? '') &&
    profile.cst_cofins === profile.cst_pis
}

export type GuidedPayment = '01' | '03' | '20'

/** Pix genérico sempre requer escolha explícita; dinâmico/integrado,
 * múltiplas formas ou parcelas sem conciliação ficam na revisão avançada. */
export function guidedPaymentOptions(payment: { formas: string[]; condicao: '0' | '1' | null; tipo: GuidedPayment | null }): GuidedPayment[] {
  const forms = [...new Set(payment.formas.map(s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').trim().replace(/\s+/g, ' ').toUpperCase()))]
  if (!forms.length) return ['01', '03', '20']
  if (forms.length !== 1 || !payment.condicao) return []
  const form = forms[0]
  if (form === 'DINHEIRO' && payment.condicao === '0') return ['01']
  if (['CARTAO', 'CARTAO DE CREDITO', 'CARTAO CREDITO'].includes(form)) return ['03']
  if (['PIX', 'PIX ESTATICO', 'PIX CHAVE', 'PIX POR CHAVE', 'PIX QR CODE ESTATICO', 'PIX QRCODE ESTATICO'].includes(form) && payment.condicao === '0') return ['20']
  return []
}
export type GuidedReview = {
  municipio: string; frete: '3' | '4' | '9'; pagamento: '01' | '03' | '20'
  pagamentoPrazo: '0' | '1'; fundamento: string; confirmado: boolean
  tributos: Record<number, string>; semGtin: Record<number, boolean>
  codigosGtin?: Record<number, string>
  cfopPorItem?: Record<number, string>
}

// A validação local verifica formato e dígito, não a titularidade no cadastro GS1.
export function fiscalGtin(value: string | null | undefined): string | null {
  const code = (value ?? '').trim().toUpperCase()
  if (code === 'SEM GTIN') return code
  if (!/^(?:[0-9]{8}|[0-9]{12}|[0-9]{13}|[0-9]{14})$/.test(code) || /^0+$/.test(code)) return null
  const digits = code.slice(0, -1).split('').reverse()
  const sum = digits.reduce((n, d, i) => n + Number(d) * (i % 2 === 0 ? 3 : 1), 0)
  return (10 - sum % 10) % 10 === Number(code.at(-1)) ? code : null
}

// Escopo deliberadamente estreito: venda interna presencial, consumidor final
// não contribuinte, Simples Nacional, CSOSN 102, PIS/COFINS 49/49 ou 99/99 explicitamente
// revisados a zero, sem cobrança de frete, seguro ou outros encargos.
// Outros casos continuam disponíveis pela revisão avançada, sem presunção.
export function buildGuidedNfeReview(
  preparation: FiscalPreparation, profiles: Record<number, FiscalProductProfile>, input: GuidedReview,
  regime: unknown,
): Record<string, unknown> {
  if (regime !== 'SIMPLES_NACIONAL' || preparation.tipo_documento !== 'NFE' ||
      preparation.itens_fora_escopo.length || !preparation.itens.length) {
    throw new Error('A revisão guiada não cobre esta operação. Use a revisão avançada.')
  }
  if (!input.confirmado || !/^\d{7}$/.test(input.municipio) ||
      !['3', '4', '9'].includes(input.frete) || !['01', '03', '20'].includes(input.pagamento) ||
      !['0', '1'].includes(input.pagamentoPrazo) || input.fundamento.trim().length < 20) {
    throw new Error('Confira município, transporte, pagamento e aprovação fiscal.')
  }
  if (input.pagamento === '01' && input.pagamentoPrazo !== '0') throw new Error('Dinheiro nesta operação exige pagamento à vista.')
  if (input.pagamento === '20' && input.pagamentoPrazo !== '0') throw new Error('Pix por chave ou QR estático nesta revisão exige pagamento à vista.')
  let produtos = 0n, descontos = 0n, estimativa = 0n
  const itens = preparation.itens.map(item => {
    const profile = profiles[item.cadastro_id ?? 0]
    if (!supportedProfile(item, profile)) throw new Error('Classificação fiscal não coberta ou divergente no produto ' + item.descricao + '.')
    const gtin = fiscalGtin(input.codigosGtin?.[item.item_id] ?? (input.semGtin[item.item_id] ? 'SEM GTIN' : null))
    if (!gtin) throw new Error('Informe o GTIN válido ou confirme SEM GTIN para ' + item.descricao + '.')
    if (gtin === 'SEM GTIN' && !input.semGtin[item.item_id]) throw new Error('Confirme a ausência de GTIN para ' + item.descricao + '.')
    const unidade = item.unidade_fiscal ?? item.unidade
    if (!unidade || !/^[A-Z0-9]{1,6}$/.test(unidade)) throw new Error('Unidade fiscal não suportada.')
    const quantidade = decimal(item.quantidade_fiscal ?? item.quantidade, 4, 'Quantidade')
    const preco = decimal(item.preco_unitario_fiscal ?? item.preco_unitario, 10, 'Preço')
    const bruto = gross(quantidade, preco)
    if (bruto <= 0n || (item.valor_bruto_fiscal != null && cents(item.valor_bruto_fiscal, 'Valor bruto') !== bruto)) throw new Error('Valor bruto não conciliado.')
    const desconto = cents(item.desconto_fiscal ?? item.desconto, 'Desconto')
    const subtotal = cents(item.subtotal_fiscal ?? item.subtotal_comercial, 'Subtotal')
    if (bruto - desconto !== subtotal || subtotal <= 0n) throw new Error('Subtotal não conciliado.')
    const tributo = cents(input.tributos[item.item_id], 'Estimativa de tributos')
    produtos += bruto; descontos += desconto; estimativa += tributo
    const origem = profile.origem_mercadoria!
    const cfop = input.cfopPorItem?.[item.item_id] ?? profile.cfop_padrao_saida!
    if (!['5101','5102'].includes(cfop)) throw new Error('CFOP fora do escopo guiado para ' + item.descricao + '.')
    const imposto = '<imposto xmlns="' + NS + '"><vTotTrib>' + money(tributo) + '</vTotTrib>' +
      '<ICMS><ICMSSN102><orig>' + origem + '</orig><CSOSN>102</CSOSN></ICMSSN102></ICMS>' +
      '<PIS><PISOutr><CST>' + profile.cst_pis + '</CST><vBC>0.00</vBC><pPIS>0.00</pPIS><vPIS>0.00</vPIS></PISOutr></PIS>' +
      '<COFINS><COFINSOutr><CST>' + profile.cst_cofins + '</CST><vBC>0.00</vBC><pCOFINS>0.00</pCOFINS><vCOFINS>0.00</vCOFINS></COFINSOutr></COFINS></imposto>'
    return { item_id: item.item_id, cfop, cst_csosn: '102', origem,
      gtin, gtin_tributavel: gtin, unidade_tributavel: unidade,
      quantidade_tributavel: quantidade, valor_unitario_tributavel: preco, imposto_xml: imposto }
  })
  const total = cents(preparation.total_fiscal_nfe ?? preparation.total_comercial_venda, 'Total fiscal')
  if (produtos - descontos !== total) throw new Error('O total contém componentes não atendidos pela revisão guiada.')
  const campos: [string, string][] = [
    ['vBC','0.00'],['vICMS','0.00'],['vICMSDeson','0.00'],['vFCP','0.00'],['vBCST','0.00'],
    ['vST','0.00'],['vFCPST','0.00'],['vFCPSTRet','0.00'],['vProd',money(produtos)],
    ['vFrete','0.00'],['vSeg','0.00'],['vDesc',money(descontos)],['vII','0.00'],
    ['vIPI','0.00'],['vIPIDevol','0.00'],['vPIS','0.00'],['vCOFINS','0.00'],
    ['vOutro','0.00'],['vNF',money(total)],['vTotTrib',money(estimativa)],
  ]
  return {
    revisao_fiscal_confirmada: true, fundamento_revisao: input.fundamento.trim(),
    codigo_municipio_destinatario: input.municipio, indicador_ie_destinatario: '9', ie_destinatario: null,
    tipo_operacao: '1', destino_operacao: '1', finalidade: '1', consumidor_final: '1', presenca: '1',
    intermediador: null, formato_danfe: '1', modalidade_frete: input.frete, itens,
    total_xml: '<total xmlns="' + NS + '"><ICMSTot>' + campos.map(([tag, v]) => '<' + tag + '>' + v + '</' + tag + '>').join('') + '</ICMSTot></total>',
    pagamento_xml: '<pag xmlns="' + NS + '"><detPag><indPag>' + input.pagamentoPrazo + '</indPag><tPag>' +
      input.pagamento + '</tPag><vPag>' + money(total) + '</vPag>' +
      (input.pagamento === '03' ? '<card><tpIntegra>2</tpIntegra></card>' : '') + '</detPag></pag>',
  }
}

