import type { BudgetProduct, BudgetService, CommercialType } from '../types/budget'
import { parseDecimal, productLineSubtotal, permiteSubstituicaoTecido, roundHalfUp } from '../types/budget'

export function compactTechnicalReason(message: string): string {
  return message.split(/(?<=[.!?])\s+/u)[0]
}

export function technicalSimulationError(error: unknown): string {
  const message = error instanceof Error ? error.message : String(error)
  const match = /^API (\d+):\s*([\s\S]*)$/.exec(message)
  if (!match) return 'Não foi possível conectar ao cálculo técnico. Tente novamente; seus dados foram preservados.'
  const status = Number(match[1])
  if (status >= 500) return 'O cálculo técnico está temporariamente indisponível. Tente novamente.'
  if (status === 404) return 'Produto não encontrado para a empresa atual. Revise a seleção.'
  if (status === 401 || status === 403) return 'Sua sessão não permite acessar este cálculo. Entre novamente.'
  try {
    const detail: unknown = JSON.parse(match[2]).detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      const labels: Record<string, string> = { largura: 'largura', altura: 'altura', largura_modulo_m: 'largura do módulo', comprimento_avanco_m: 'avanço', quantidade: 'quantidade', quantidade_modulos: 'quantidade de módulos', fator: 'fator', largura_tecido: 'largura do tecido', cor: 'cor', acionamento: 'acionamento' }
      const fields = [...new Set(detail.flatMap(item => {
        const field = Array.isArray(item.loc) ? item.loc.at(-1) : undefined
        return labels[field] ? [labels[field]] : []
      }))]
      return fields.length ? `Revise os campos do cálculo técnico: ${fields.join(', ')}.` : 'Revise as medidas e as opções do modelo selecionado.'
    }
  } catch { /* A resposta não estruturada não deve aparecer como JSON na tela. */ }
  return 'Não foi possível validar o cálculo técnico. Revise as medidas e as opções do modelo.'
}

// Transporta somente as entradas dos componentes existentes; não calcula valores.
function technicalItemDataBase(product: BudgetProduct) {
  if (product.ofertaFornecedor) return null // A versão comprada já tem seu preço completo.
  if (product.acessorioRolo) return { acessorio_rolo: { vinculo: 'AMBIENTE' as const } }
  if (product.curtain) return { cortina: { ...product.curtain, result: undefined, error: undefined, simulationKey: undefined } }
  if (product.roloKind && product.motorProdutoId) return {
    rolo: {
      motor_produto_id: product.motorProdutoId,
      ...(product.kitProdutoId ? { kit_produto_id: product.kitProdutoId } : {}),
      incluir_kit_instalacao: product.incluirKitInstalacao ?? false,
    },
    comercial: {
      preco_unitario_motor_manual: Boolean(product.motorPriceManual),
      ...(product.motorSuggestedPrice === undefined ? {} : {
        preco_unitario_motor_sugerido: product.motorSuggestedPrice,
      }),
      ...(product.motorPrice === undefined ? {} : {
        preco_unitario_motor_negociado: product.motorPrice,
      }),
    },
  }
  if (product.roloKind) return { rolo: { comando_manual: product.comandoManual ?? 'CONVENCIONAL' } }
  if (product.romanaTetoKind) return { romana_teto: {
    acionamento: product.acao_acionamento || 'MANUAL_BASTAO',
    lado_comando: product.lado_comando || 'ESQUERDA',
    comprimento_bastao_m: Number((product.comprimento_bastao || '1.50').replace(',', '.')),
    comprimento_corrente_sem_fim_m: Number((product.comprimento_corrente_sem_fim || '1.50').replace(',', '.')),
  } }
  return null
}


export function technicalItemData(product: BudgetProduct) {
  const base = technicalItemDataBase(product)
  const dados = product.instalacaoRolo ? { ...base, instalacao_rolo: product.instalacaoRolo } : base
  return product.substituicaoTecido
    ? { ...dados, tipo_fornecimento: 'SUBSTITUICAO_TECIDO' as const }
    : dados
}


export function trocaTecidoValida(
  produto: BudgetProduct,
  perfil: CommercialType
): boolean {
  return Boolean(
    permiteSubstituicaoTecido(produto) &&
    produto.color.trim() &&
    parseDecimal(produto.width) > 0 &&
    parseDecimal(produto.height) > 0 &&
    Number.isInteger(produto.quantity) &&
    produto.quantity > 0 &&
    productLineSubtotal(produto, perfil) > 0
  )
}

export function montarItemTroca(
  servico: BudgetService,
  perfil: CommercialType
) {
  const p = servico.trocaPreview!
  const subtotal = productLineSubtotal(p, perfil)

  return {
    tipo_item: 'SERVICO' as const,
    produto_id: null,
    servico_id: null,
    descricao: 'TROCA DE TECIDO - ' + p.product,
    modelo_tecnico: p.modelTechnical,
    grupo_tecnico: p.groupTechnical,
    unidade: 'UN',
    quantidade: p.quantity,
    largura: parseDecimal(p.width),
    altura: parseDecimal(p.height),
    area: parseDecimal(p.width) * parseDecimal(p.height) * p.quantity,
    preco_unitario: roundHalfUp((subtotal + p.discount) / p.quantity, 4),
    preco_unitario_manual: false,
    desconto: p.discount,
    subtotal,
    cor: p.color,
    ambiente: p.environment || null,
    acionamento: p.acao_acionamento || p.acionamento || null,
    lado_comando: p.lado_comando || null,
    observacao_item: p.details || null,
    dados_tecnicos: {
      ...technicalItemData(p),
      tipo_fornecimento: 'SUBSTITUICAO_TECIDO' as const,
      troca_tecido: {
        produto_referencia_id: p.productId
      }
    }
  }
}
