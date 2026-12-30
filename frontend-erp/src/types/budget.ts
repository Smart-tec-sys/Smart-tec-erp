import Decimal from 'decimal.js'
import { larguraTranspassada, type RoloInstallation } from '../utils/roloInstallation'
import { romanaKey } from './romana'
import { romanaTetoKey } from './romana_teto'
import { normalizeRoloDrive, roloKey } from './rolo'
import { doubleVisionKey } from './double_vision'
import type { RomanaState } from './romana'
import type { RomanaTetoState } from './romana_teto'
import type { RoloState } from './rolo'
import type { DoubleVisionState } from './double_vision'
export type CommercialType = 'Decorador' | 'Varejo' | 'Consumidor final'
export type CommercialProfile = 'DECORADOR' | 'VAREJO' | 'CONSUMIDOR_FINAL'
export type AcionamentoFornecedor = 'MANUAL' | 'MOTORIZADA' | 'NAO_SE_APLICA'
export const labelAcionamentoFornecedor = (value?: AcionamentoFornecedor | null) =>
  value === 'MANUAL' ? 'Manual' : value === 'MOTORIZADA' ? 'Motorizada' : value === 'NAO_SE_APLICA' ? 'Não se aplica' : 'Não informado'
export type OfertaFornecedor = {
  acionamento?: AcionamentoFornecedor | null
  modalidade: 'FORNECEDOR_SOB_MEDIDA' | 'FORNECEDOR_PRONTO'
  unidade: 'M2' | 'UN'
  fornecedor_id: number
  fornecedor_nome: string
  tabela_id: string
  condicao: string
  custo_liquido: string
  preco_bruto?: string | number
  area_minima_m2?: number | string | null
  cores?: string[]
}
export const acionamentoItemFornecedor = (oferta: OfertaFornecedor) =>
  oferta.acionamento === 'MANUAL' ? 'manual' : oferta.acionamento === 'MOTORIZADA' ? 'motorizado' : undefined
export type ApiProduct = {
  oferta_fornecedor?: OfertaFornecedor
  oferta_fornecedor_indisponivel?: boolean
  rolo_liberado_comercial?: boolean
  rolo_cores_disponiveis?: string[]
  romana_teto_cores_disponiveis?: string[]

  id: number
  nome: string
  codigo?: string | null
  codigo_interno?: string | null
  codigo_barras?: string | null
  grupo_produto?: string | null
  grupo_tecnico?: string | null
  modelo_tecnico?: string | null
  familia_tecnica?: string | null
  produto_base?: string | null
  variacao_cor?: string | null
  variacao_lado?: string | null
  variacao_tamanho?: string | null
  varia_cor?: boolean | null
  cor_componente?: string | null
  cor?: string | null
  unidade?: string | null
  unidade_venda?: string | null
  unidade_compra?: string | null
  unidade_controle?: string | null
  comprimento_compra?: number | string | null
  saldo_metros?: number | string | null
  tipo_produto?: string | null
  movimenta_estoque?: string | null
  habilitar_nota_fiscal?: string | null
  possui_variacoes?: string | null
  possui_composicao?: string | null
  situacao?: string | null
  status_comercial?: string | null
  linha?: string | null
  modelo?: string | null
  tipo_cortina_persiana?: string | null
  material_tecido?: string | null
  largura?: number | string | null
  altura?: number | string | null
  comprimento?: number | string | null
  peso?: number | string | null
  descricao?: string | null
  observacoes?: string | null
  valor_custo?: number | string | null
  despesas_acessorias?: number | string | null
  outras_despesas?: number | string | null
  custo_final?: number | string | null
  margem_lucro?: number | string | null
  valor_venda?: number | string | null
  estoque_minimo?: number | string | null
  estoque_maximo?: number | string | null
  estoque_atual?: number | string | null
  ncm?: string | null
  cest?: string | null
  origem?: string | null
  fornecedores?: string | null
  nome_fornecedor?: string | null
  codigo_fornecedor?: string | null
}
export type ApiClient = {
  id: number
  nome: string
  situacao?: string | null
  tipo?: string | null
  email?: string | null
  telefone_comercial?: string | null
  telefone_celular?: string | null
  documento?: string | null
  site?: string | null
  vendedor_responsavel?: string | null
  parceiro_id?: number | null
  representante_id?: number | null
  cep?: string | null
  logradouro?: string | null
  numero?: string | null
  complemento?: string | null
  bairro?: string | null
  cidade?: string | null
  estado?: string | null
  limite_credito?: number | null
  permitir_exceder?: boolean | null
  observacoes?: string | null
}
export type ApiBudgetItem = { dados_tecnicos?: { instalacao_rolo?: RoloInstallation; tipo_fornecimento?: 'SUBSTITUICAO_TECIDO' | 'FORNECEDOR_SOB_MEDIDA' | 'FORNECEDOR_PRONTO'; fornecedor?: { acionamento?: AcionamentoFornecedor | null }; cortina?: CurtainState; rolo?: { comando_manual?: 'CONVENCIONAL' | 'JETTA'; motor_produto_id?: number | null; incluir_kit_instalacao?: boolean; kit_produto_id?: number | null }; acessorio_rolo?: { vinculo: 'AMBIENTE' }; romana_teto?: { acionamento?: string; lado_comando?: string; comprimento_bastao_m?: number; comprimento_corrente_sem_fim_m?: number }; comercial?: { preco_unitario_manual?: boolean; preco_unitario_sugerido?: number; preco_unitario_motor_manual?: boolean; preco_unitario_motor_sugerido?: number; preco_unitario_motor_negociado?: number } } | null; id?:number; recalcular?:boolean; tipo_item:string; produto_id?:number|null; servico_id?:number|null; descricao:string; codigo_interno?:string|null; grupo_tecnico?:string|null; modelo_tecnico?:string|null; unidade?:string|null; quantidade:number; largura:number; altura:number; area:number; preco_unitario:number; preco_unitario_manual?:boolean|null; preco_unitario_sugerido?:number|null; desconto:number; subtotal:number; observacao_item?:string|null; ambiente?:string|null; cor?:string|null; acionamento?:string|null }
export type PaymentMode = 'AVISTA' | 'PARCELADO' | 'ENTRADA_SALDO'
export type BudgetPaymentInstallment = {
  id?: number
  numero: number
  tipo: 'PARCELA' | 'ENTRADA' | 'SALDO'
  valor: number
  vencimento: string
  forma_pagamento_id: number
  forma_pagamento_nome?: string
}
export type ApiBudget = {
  itens_removidos_ids?: number[]
  cliente_final_nome?: string | null
  cliente_final_documento?: string | null
  cliente_final_telefone?: string | null
  cliente_final_email?: string | null
  cliente_final_endereco?: string | null

  id:number
  numero:string
  cliente_id:number|null
  cliente_nome?:string|null
  perfil_comercial?:CommercialProfile
  status:string
  validade?:string|null

  total:number
  desconto:number
  total_final:number

  observacao?:string|null
  observacao_interna?:string|null

  parceiro_id?:number|null
  percentual_parceiro?:number

  representante_id?:number|null
  vendedor_id?:number|null
  incluir_rt?:boolean
  tipo_rt?:'VALOR_FIXO'|'PERCENTUAL'|null
  percentual_rt?:number
  valor_rt?:number

  incluir_taxa_bancaria?:boolean
  taxa_bancaria_percentual?:number

  valor_parceiro?:number
  base_protegida?:number
  valor_taxa_bancaria?:number
  total_cliente_final?:number

  pagamento_modalidade?:PaymentMode|null
  pagamento_numero_parcelas?:number|null
  pagamento_intervalo_dias?:number|null
  pagamento_primeiro_vencimento?:string|null
  pagamento_total?:number
  pagamento_parcelas?:BudgetPaymentInstallment[]
  pagamento_alternativo?:{desconto_avista_percentual:number;parcelas_cartao:number}|null

  criado_em?:string|null
  atualizado_em?:string|null
  itens:ApiBudgetItem[]
}
export type BudgetPayload = Omit<ApiBudget, 'id'|'numero'|'cliente_nome'|'criado_em'|'atualizado_em'>
export type CurtainComponent = { produto_id?: number; quantidade: number; unidades_por_embalagem?: number }
export type CurtainState = {
  baseMaoObra?: 'ALTURA_VERTICAL_150' | 'ALTURAS_TECIDO'
  componentes?: CurtainComponent[]
  tecido: string
  tecidoProdutoId?: number
  tecidoNome?: string
  fornecedorTecido?: string
  colecaoTecido?: string
  cor: string
  larguraTecido: 1.4 | 1.5 | 2.8 | 3
  possuiForro: boolean
  tipoForro?: string
  forroProdutoId?: number
  larguraForro?: number
  trilhoProdutoId?: number
  rodizioProdutoId?: number
  ganchoProdutoId?: number
  botaoProdutoId?: number
  entretelaProdutoId?: number
  modeloPrega: string
  fator: number
  trilhoLinha?: 'MINI' | 'MAX' | 'MASTER'
  trilhoModelo?: string
  rodizioTipo?: 'MINI' | 'MAX' | 'BOTAO'
  possuiGancho?: boolean
  cabecaCm: number
  barraCm: 0 | 5 | 10 | 15 | 20 | 25 | 30 | 35 | 40 | 45 | 50
  barraDupla: boolean
  usaEntretela: boolean
  tipoEntretela: 'TNT'
  fixacaoCortina: 'RODIZIO' | 'GANCHO'
  trilhoComCordas: boolean
  sistemaWave: 'PREGA_PRONTA' | 'BOTAO'
  espacamentoBotaoCm: 7 | 10
  aberturaCortina:
    | 'LATERAL_ESQUERDA'
    | 'LATERAL_DIREITA'
    | 'CENTRAL'
    | 'DUAS_LATERAIS'
  observacaoTecnica?: string

  simulationKey?: string
  error?: string
  result?: {
    composicao?: Array<{componente:string;produto_id:number|null;quantidade:number;custo_unitario:number;custo_total:number;custo_embalagem?:number;unidades_por_embalagem?:number}>
    desenvolvimento_m: number
    custo_total?: number
    custo_completo?: boolean
    pendencias_custo?: string[]
    custo_cadastrado?: number | null
    preco_unitario?: number
    subtotal?: number
    preco_disponivel?: boolean
    origem_preco?: string
    avisos?: string[]
    quantidade_alturas: number

    tecido: {
      quantidade_alturas: number
      cabeca_cm: number
      barra_cm: number
      barra_dupla: boolean
      tipo_barra: string
      consumo_barra_m: number
      consumo_por_altura_m: number
      consumo_total_ml: number
      status_calculo: string
    }

    entretela: {
      usa: boolean
      tipo: string
      quantidade_ml: number
      status_calculo: string
    }

    mao_de_obra: {
      quantidade_alturas: number
      valor_por_altura: number
      total: number
    }

    trilho: {
      linha?: string | null
      modelo?: string | null
      quantidade_ml: number
    }

    rodizios: {
      tipo?: string | null
      quantidade_cortina_un: number
      quantidade_trilho_un: number
      quantidade_total_un: number
      regra: string
    }

    ganchos: {
      quantidade_cortina_un: number
      regra: string
    }

    wave: {
      aplicavel: boolean
      sistema?: string | null
      abertura?: string | null
      quantidade_folhas: number
      pontos_por_folha: number
      quantidade_pontos_total: number
      espacamento_cm?: number | null
      quantidade_botoes: number
      paridade_por_folha?: string | null
    }
  }
}

export type BudgetProduct = { instalacaoRolo?: RoloInstallation; ofertaFornecedor?: OfertaFornecedor; substituicaoTecido?: boolean; id:number; historico?:ApiBudgetItem; recalcular?:boolean; productId:number|null; product:string; code:string; family:string; groupTechnical:string; modelTechnical:string; unit:string; color:string; details:string; environment:string; quantity:number; width:string; height:string; price:number; priceManual?:boolean; suggestedPrice?:number; motorPrice?:number; motorPriceManual?:boolean; motorSuggestedPrice?:number; discount:number; romanaKind?: 'MANUAL' | 'MOTORIZADA' | null; romana?: RomanaState; romanaTetoKind?: 'MANUAL_BASTAO' | 'MANUAL_CORRENTE' | 'MOTORIZADA' | null; romanaTeto?: RomanaTetoState; roloKind?: 'MANUAL' | 'MOTORIZADA' | null; rolo?: RoloState; comandoManual?: 'CONVENCIONAL' | 'JETTA'; motorProdutoId?: number; kitProdutoId?: number; incluirKitInstalacao?: boolean; acessorioRolo?: boolean; doubleVisionKind?: 'MANUAL' | 'MOTORIZADA' | null; doubleVision?: DoubleVisionState; curtain?: CurtainState; acionamento?: string; acao_acionamento?: string; lado_comando?: string; comprimento_bastao?: string; comprimento_corrente_sem_fim?: string }
export type BudgetService = { trocaPreview?: BudgetProduct; id:number; historico?:ApiBudgetItem; recalcular?:boolean; service:string; details:string; quantity:number; value:number; discount:number; serviceId?:number|null; unit?:string; heightCm?:number; priceManual?:boolean }
export type BudgetInstallment = { id:number; dueDate:string; description:string; value:number; paymentMethod:string; note:string }
export const formatCurrency = (value:number) => value.toLocaleString('pt-BR', { style:'currency', currency:'BRL' })
export const parseDecimal = (value:string) => Number(value.replace(',', '.')) || 0
export const normalizeSearch = (value:string) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toUpperCase().trim()
export const productColor = (product:ApiProduct) => product.cor_componente || product.cor || product.variacao_cor || ''
export const productCost = (product:ApiProduct) => Number(product.custo_final || product.valor_custo || product.valor_venda || 0)
export const commercialPercent:Record<CommercialType,number> = { Decorador:50, Varejo:100, 'Consumidor final':150 }
export const roundHalfUp = (
  value: number | string,
  places = 2
): number =>
  new Decimal(value)
    .toDecimalPlaces(places, Decimal.ROUND_HALF_UP)
    .toNumber()
export const commercialPrice = (product:ApiProduct, type:CommercialType) => {
  const cost = Number(product.oferta_fornecedor?.custo_liquido ?? (product.custo_final || product.valor_custo || 0))
  return cost > 0 ? roundHalfUp(new Decimal(cost)
    .times(new Decimal(commercialPercent[type]).div(100).plus(1))
    .toString()) : roundHalfUp(Number(product.valor_venda || 0))
}
export const suggestedMotorSalePrice = (motor:ApiProduct, type:CommercialType):number|undefined => {
  const costFinal = Number(motor.custo_final)
  const cost = Number.isFinite(costFinal) && costFinal > 0
    ? costFinal
    : Number(motor.valor_custo || 0)
  return Number.isFinite(cost) && cost > 0
    ? roundHalfUp(new Decimal(cost).times(new Decimal(commercialPercent[type]).div(100).plus(1)).toString())
    : undefined
}
export const usesArea = (model:string) => ['ROLO','ROLÔ','DOUBLE_VISION','DOUBLE VISION','ROMANA','ROMANA_TETO','ROMANA DE TETO'].some(value=>normalizeSearch(model).startsWith(normalizeSearch(value)))
export const usesLinearMeter = (unit:string) => ['ML','M','METRO','METRO LINEAR'].includes(normalizeSearch(unit))
export const usesSquareMeter = (unit:string) => ['M2','M²','METRO QUADRADO','MQ'].includes(normalizeSearch(unit))
export const curtainKey = (item:BudgetProduct, profile:CommercialType) => {
  const c=item.curtain
  if(!c) return ''
  return JSON.stringify([Object.entries(profileLabel).find(([,label])=>label===profile)?.[0],item.discount,c.tecidoProdutoId??null,parseDecimal(item.width),parseDecimal(item.height),Math.max(1,item.quantity||1),c.fator,c.larguraTecido,c.modeloPrega,c.possuiForro,c.tipoForro??'',c.trilhoLinha??'',c.trilhoModelo??'',c.rodizioTipo??'',c.cabecaCm,c.barraCm,c.barraDupla,c.usaEntretela,c.tipoEntretela,c.fixacaoCortina,c.trilhoComCordas,c.sistemaWave,c.espacamentoBotaoCm,c.aberturaCortina,c.possuiForro?c.forroProdutoId??null:null,c.possuiForro?c.larguraForro??null:null,c.trilhoProdutoId??null,c.rodizioProdutoId??null,c.ganchoProdutoId??null,c.botaoProdutoId??null,c.entretelaProdutoId??null,c.componentes?.map(l=>[l.produto_id??null,l.quantidade,l.unidades_por_embalagem??1])??null,c.baseMaoObra??'ALTURA_VERTICAL_150'])
}
// Sugestão e negociação têm estados distintos: a simulação nunca apaga um preço manual.
export const applySuggestedProductPrice = (item:BudgetProduct, price:number|undefined):BudgetProduct =>
  price !== undefined && Number.isFinite(price) && price >= 0
    ? { ...item, suggestedPrice:price, price:item.priceManual ? item.price : price }
    : item
export const negotiateProductPrice = (item:BudgetProduct, price:number):BudgetProduct => ({
  ...item, price:roundHalfUp(price, 4), priceManual:true,
})
export const negotiateMotorSalePrice = (item:BudgetProduct, price:number):BudgetProduct => ({
  ...item, priceManual:false, motorPrice:roundHalfUp(price), motorPriceManual:true,
})
export const restoreSuggestedMotorSalePrice = (item:BudgetProduct):BudgetProduct => ({
  ...item, priceManual:false, motorPrice:item.motorSuggestedPrice, motorPriceManual:false,
})
export const suggestedProductPrice = (item:BudgetProduct, profile:CommercialType):number|undefined => {
  if(item.romanaKind) return item.romana?.key === romanaKey(item,profile) && !item.romana.error && item.romana.result?.preco_disponivel ? item.romana.result.preco_unitario : undefined
  if(item.romanaTetoKind) return item.romanaTeto?.key === romanaTetoKey(item,profile) && !item.romanaTeto.error && item.romanaTeto.result?.preco_disponivel ? item.romanaTeto.result.preco_unitario : undefined
  if(item.roloKind) return item.rolo?.key === roloKey(item,profile) && !item.rolo.error && item.rolo.result?.preco_disponivel ? item.rolo.result.preco_unitario : undefined
  if(item.doubleVisionKind) return item.doubleVision?.key === doubleVisionKey(item,profile) && !item.doubleVision.error && item.doubleVision.result?.preco_disponivel ? item.doubleVision.result.preco_unitario : undefined
  if(item.curtain) return item.curtain.simulationKey === curtainKey(item,profile) && !item.curtain.error && item.curtain.result?.preco_disponivel ? item.curtain.result.preco_unitario : undefined
  return item.suggestedPrice
}
export const restoreSuggestedProductPrice = (item:BudgetProduct, profile:CommercialType):BudgetProduct => {
  const price = suggestedProductPrice(item,profile)
  return price === undefined ? item : { ...item, price, suggestedPrice:price, priceManual:false }
}
export const commercialSubtotal = (
  quantity: number,
  price: number,
  discount = 0
): number => Decimal.max(
  0,
  new Decimal(quantity).times(price).minus(discount)
).toDecimalPlaces(2, Decimal.ROUND_HALF_UP).toNumber()

export const permiteSubstituicaoTecido = (item: BudgetProduct) =>
  Boolean(item.productId && !item.ofertaFornecedor && !item.acessorioRolo && !item.curtain &&
    /^(ROLO|ROMANA|PAINEL|DOUBLE VISION|SHANGRILA|SHANGRI LA)/.test(
      normalizeSearch(item.modelTechnical).replace(/_/g, ' ')
    ))

export const precoUnitarioFornecimento = (item: BudgetProduct) =>
  item.substituicaoTecido && !(item.historico && !item.recalcular)
    ? roundHalfUp(new Decimal(item.price).times('0.80').toString(), 4)
    : item.price

export const productLineSubtotal = (item:BudgetProduct, profile?:CommercialType) => {
  if (item.historico && !item.recalcular) return item.historico.subtotal
  if (item.instalacaoRolo && (!larguraTranspassada(item.instalacaoRolo,item.quantity) || parseDecimal(larguraTranspassada(item.instalacaoRolo,item.quantity)) !== parseDecimal(item.width) || parseDecimal(item.height) <= 0)) return 0
  if (item.ofertaFornecedor) {
    const oferta = item.ofertaFornecedor
    if (oferta.cores?.length && !oferta.cores.includes(item.color)) return 0
    if (!Number.isInteger(item.quantity) || item.quantity <= 0) return 0
    const l = parseDecimal(item.width), a = parseDecimal(item.height)
    if (oferta.modalidade === 'FORNECEDOR_SOB_MEDIDA' && (l <= 0 || a <= 0)) return 0
    const base = oferta.modalidade === 'FORNECEDOR_SOB_MEDIDA'
      ? Decimal.max(new Decimal(l).times(a), oferta.area_minima_m2 ?? 0).times(item.quantity)
      : new Decimal(item.quantity)
    return Decimal.max(0, base.times(item.price).minus(item.discount)).toDecimalPlaces(2, Decimal.ROUND_HALF_UP).toNumber()
  }
  // Um resultado de simulação pertence às entradas que o geraram.
  if(profile){
    if(item.romanaKind && (item.romana?.error || item.romana?.key !== romanaKey(item,profile))) return 0
    if(item.romanaTetoKind && (item.romanaTeto?.error || item.romanaTeto?.key !== romanaTetoKey(item,profile))) return 0
    if(item.roloKind && (item.rolo?.error || item.rolo?.key !== roloKey(item,profile))) return 0
    if(item.doubleVisionKind && (item.doubleVision?.error || item.doubleVision?.key !== doubleVisionKey(item,profile))) return 0
    if(item.curtain){
      if(item.curtain.error || item.curtain.simulationKey !== curtainKey(item,profile)) return 0
    }
  }
  const areaPerPiece = new Decimal(parseDecimal(item.width))
    .times(parseDecimal(item.height))
    .toDecimalPlaces(4, Decimal.ROUND_HALF_UP)
    .toNumber()
  const commercialBase = usesLinearMeter(item.unit)
    ? new Decimal(parseDecimal(item.width)).times(item.quantity).toNumber()
    : usesSquareMeter(item.unit) || usesArea(item.modelTechnical)
      ? new Decimal(
          usesSquareMeter(item.unit)
            ? Math.max(1.5, areaPerPiece)
            : areaPerPiece
        ).times(item.quantity)
         .toDecimalPlaces(4, Decimal.ROUND_HALF_UP)
         .toNumber()
      : item.quantity
  if(item.substituicaoTecido){
    const result = item.romana?.result ?? item.romanaTeto?.result ?? item.rolo?.result ?? item.doubleVision?.result
    const base = result ? Number(result.area_faturavel_m2) : commercialBase
    return commercialSubtotal(base, precoUnitarioFornecimento(item), item.discount)
  }
  if(item.priceManual){
    const result = item.romana?.result ?? item.romanaTeto?.result ?? item.rolo?.result ?? item.doubleVision?.result
    const base = item.curtain ? item.quantity : result ? Number(result.area_faturavel_m2) : commercialBase
    return commercialSubtotal(base, item.price, item.discount)
  }
  if(item.roloKind && normalizeRoloDrive(item.acionamento ?? (item.roloKind === 'MOTORIZADA' ? 'motorizado' : 'manual')) === 'motorizado' && item.motorProdutoId != null && item.rolo?.result) {
    const suggested = item.motorSuggestedPrice
    const negotiated = item.motorPriceManual ? item.motorPrice : suggested
    if(suggested === undefined || negotiated === undefined) return 0
    return Decimal.max(0, new Decimal(item.rolo.result.preco_unitario)
      .times(item.rolo.result.area_faturavel_m2)
      .minus(item.discount)
      .minus(new Decimal(suggested).times(item.quantity))
      .plus(new Decimal(negotiated).times(item.quantity)))
      .toDecimalPlaces(2, Decimal.ROUND_HALF_UP)
      .toNumber()
  }
  return item.romanaKind ? Number(item.romana?.result?.subtotal || 0) : item.romanaTetoKind ? Number(item.romanaTeto?.result?.subtotal || 0) : item.roloKind ? Number(item.rolo?.result?.subtotal || 0) : item.doubleVisionKind ? Number(item.doubleVision?.result?.subtotal || 0) : item.curtain?.result?.preco_disponivel ? Number(item.curtain.result.subtotal || 0) : commercialSubtotal(commercialBase, item.price, item.discount)
}
export const profileLabel:Record<CommercialProfile,CommercialType>={DECORADOR:'Decorador',VAREJO:'Varejo',CONSUMIDOR_FINAL:'Consumidor final'}
export const emptyProduct = (id:number):BudgetProduct => ({ id, productId:null, product:'', code:'', family:'', groupTechnical:'', modelTechnical:'', unit:'', color:'', details:'', environment:'', quantity:1, width:'0,00', height:'0,00', price:0, discount:0, romanaKind:undefined, romana:undefined, romanaTetoKind:undefined, romanaTeto:undefined, roloKind:undefined, rolo:undefined, doubleVisionKind:undefined, doubleVision:undefined, curtain:undefined, acionamento:undefined, lado_comando:undefined, comprimento_bastao:undefined, comprimento_corrente_sem_fim:undefined })

export type ClientCompleteness = {
  isComplete: boolean
  missingGroups: string[]
  missingFields: string[]
}

export function getClientCompleteness(client: ApiClient): ClientCompleteness {
  const missingFields: string[] = []
  const missingGroups: string[] = []

  // Documento
  if (!client.documento?.trim()) {
    missingFields.push('documento')
  }

  // Email
  if (!client.email?.trim()) {
    missingFields.push('email')
  }

  // Telefone (pelo menos um)
  const hasPhone = client.telefone_comercial?.trim() || client.telefone_celular?.trim()
  if (!hasPhone) {
    missingFields.push('telefone')
  }

  // Endereço - todos os campos obrigatórios
  const addressFields = [
    { key: 'cep', label: 'CEP' },
    { key: 'logradouro', label: 'Logradouro' },
    { key: 'numero', label: 'Número' },
    { key: 'bairro', label: 'Bairro' },
    { key: 'cidade', label: 'Cidade' },
    { key: 'estado', label: 'Estado' }
  ] as const

  let addressMissing = false
  for (const field of addressFields) {
    if (!client[field.key]?.trim()) {
      missingFields.push(field.label.toLowerCase())
      addressMissing = true
    }
  }
  if (addressMissing) {
    missingGroups.push('endereço')
  }

  // Agrupar campos faltantes
  if (missingFields.includes('documento')) {
    missingGroups.push('documento')
  }
  if (missingFields.includes('email')) {
    missingGroups.push('contato')
  }
  if (missingFields.includes('telefone')) {
    if (!missingGroups.includes('contato')) {
      missingGroups.push('contato')
    }
  }

  // Remover duplicatas
  const uniqueGroups = [...new Set(missingGroups)]

  return {
    isComplete: missingFields.length === 0,
    missingGroups: uniqueGroups,
    missingFields
  }
}

export function formatClientCompletenessMessage(client: ApiClient): string {
  const { isComplete, missingGroups } = getClientCompleteness(client)
  if (isComplete) return ''
  return `Cadastro incompleto — faltam ${missingGroups.join(', ')}.`
}

export type ProductCompleteness = {
  isComplete: boolean
  missingGroups: string[]
  missingFields: string[]
}

export function getProductCompleteness(product: ApiProduct): ProductCompleteness {
  const missingFields: string[] = []
  const missingGroups: string[] = []

  // Nome (obrigatório)
  if (!product.nome?.trim()) {
    missingFields.push('nome')
  }

  // Unidade de venda
  if (!product.unidade_venda?.trim()) {
    missingFields.push('unidade de venda')
  }

  // Custo
  const hasCost = (product.custo_final !== null && product.custo_final !== undefined && Number(product.custo_final) > 0) ||
                  (product.valor_custo !== null && product.valor_custo !== undefined && Number(product.valor_custo) > 0) ||
                  (product.valor_venda !== null && product.valor_venda !== undefined && Number(product.valor_venda) > 0)
  if (!hasCost) {
    missingFields.push('custo/valor')
  }

  // Cor / variação (campos que existem no tipo atual)
  if (!product.cor?.trim() && !product.cor_componente?.trim() && !product.variacao_cor?.trim()) {
    missingFields.push('cor/variação')
  }

  // Dados técnicos (campos que existem no tipo atual)
  if (!product.grupo_tecnico?.trim()) {
    missingFields.push('grupo técnico')
  }
  if (!product.modelo_tecnico?.trim()) {
    missingFields.push('modelo técnico')
  }
  if (!product.familia_tecnica?.trim()) {
    missingFields.push('família técnica')
  }

  // Agrupar campos faltantes
  if (missingFields.includes('nome')) {
    missingGroups.push('identificação')
  }
  if (missingFields.includes('unidade de venda')) {
    missingGroups.push('comercial')
  }
  if (missingFields.includes('custo/valor')) {
    missingGroups.push('preço')
  }
  if (missingFields.includes('cor/variação')) {
    missingGroups.push('cor/variação')
  }
  if (missingFields.includes('grupo técnico') || missingFields.includes('modelo técnico') || missingFields.includes('família técnica')) {
    missingGroups.push('dados técnicos')
  }

  const uniqueGroups = [...new Set(missingGroups)]

  return {
    isComplete: missingFields.length === 0,
    missingGroups: uniqueGroups,
    missingFields
  }
}

export function formatProductCompletenessMessage(product: ApiProduct): string {
  const { isComplete, missingGroups } = getProductCompleteness(product)
  if (isComplete) return ''
  return `Cadastro incompleto — faltam ${missingGroups.join(', ')}.`
}
