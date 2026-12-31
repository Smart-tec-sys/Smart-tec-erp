import type { ApiOrder } from '../services/api'
import type { ApiBudget, ApiBudgetItem, PaymentMode, CommercialProfile } from '../types/budget'

const optional = (value: number | string | null | undefined) => value == null ? undefined : Number(value)
export function saleAsBudget(sale: ApiOrder): ApiBudget {
  if (!sale.itens?.every(item => Number.isSafeInteger(item.id) && item.id > 0)) throw new Error('Venda sem identidade de item válida.')
  const mode = sale.pagamento_modalidade
  if (mode && !['AVISTA', 'PARCELADO', 'ENTRADA_SALDO'].includes(mode)) throw new Error('Condição de pagamento não reconhecida.')
  return {
    ...sale,
    numero: sale.numero || String(sale.id),
    cliente_id: sale.cliente_id ?? null,
    perfil_comercial: ['VAREJO','DECORADOR','CONSUMIDOR_FINAL'].includes(sale.perfil_comercial) ? sale.perfil_comercial as CommercialProfile : undefined,
    status: sale.status || 'ABERTO',
    total: Number(sale.total), desconto: Number(sale.desconto), total_final: Number(sale.total_final),
    percentual_parceiro: optional(sale.percentual_parceiro), incluir_rt: sale.incluir_rt ?? undefined,
    tipo_rt: sale.tipo_rt === 'PERCENTUAL' || sale.tipo_rt === 'VALOR_FIXO' ? sale.tipo_rt : null,
    percentual_rt: optional(sale.percentual_rt), valor_rt: optional(sale.valor_rt),
    incluir_taxa_bancaria: sale.incluir_taxa_bancaria ?? undefined, taxa_bancaria_percentual: optional(sale.taxa_bancaria_percentual),
    valor_parceiro: optional(sale.valor_parceiro), valor_taxa_bancaria: optional(sale.valor_taxa_bancaria),
    total_cliente_final: optional(sale.total_cliente_final),
    pagamento_modalidade: mode ? mode as PaymentMode : null,
    pagamento_parcelas: (sale.pagamento_parcelas || []).map(p=>({...p,valor:Number(p.valor)})),
    itens: sale.itens.map((i): ApiBudgetItem=>({
      ...i,
      descricao:i.descricao || '',
      quantidade:Number(i.quantidade),largura:Number(i.largura),altura:Number(i.altura),area:Number(i.area),
      preco_unitario:Number(i.preco_unitario),desconto:Number(i.desconto),subtotal:Number(i.subtotal),
      dados_tecnicos: i.dados_tecnicos as ApiBudgetItem['dados_tecnicos'],
    })),
  }
}
