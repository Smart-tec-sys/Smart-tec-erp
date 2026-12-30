import type { ApiProduct } from '../types/budget'

// Isolado do orçamento: todos os termos podem ocorrer em campos diferentes.
export const normalizeProductSearch = (value: string) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('pt-BR').trim().replace(/\s+/g, ' ')
export const productFilterLabels = {
    group: 'Grupo comercial',
    technicalGroup: 'Grupo técnico',
    family: 'Família técnica',
    model: 'Modelo técnico',
    unit: 'Unidade de venda',
    color: 'Cor/variação',
    supplier: 'Fornecedor',
}
export type ProductFilterKey = keyof typeof productFilterLabels
export const productFilterKeys = Object.keys(productFilterLabels) as ProductFilterKey[]
export const emptyProductFilters = {
    group: '', technicalGroup: '', family: '', model: '', unit: '', color: '', supplier: '',
}
export const productFilterValues = (p: ApiProduct): Record<ProductFilterKey, string[]> => ({
    group: [p.grupo_produto ?? ''],
    technicalGroup: [p.grupo_tecnico ?? ''],
    family: [p.familia_tecnica ?? ''],
    model: [p.modelo_tecnico ?? ''],
    unit: [p.unidade_venda?.trim() || p.unidade?.trim() || ''],
    color: [p.cor ?? '', p.cor_componente ?? '', p.variacao_cor ?? ''],
    supplier: [p.oferta_fornecedor?.fornecedor_nome ?? '', p.nome_fornecedor ?? '', p.fornecedores ?? ''],
})
export function indexProduct(p: ApiProduct) {
    const values = productFilterValues(p)
    return {
        product: p,
        text: normalizeProductSearch([
            p.nome, p.descricao, p.codigo, p.codigo_interno, p.codigo_barras,
            p.codigo_fornecedor, p.grupo_tecnico, p.modelo_tecnico,
            p.familia_tecnica, p.nome_fornecedor, p.fornecedores,
            p.oferta_fornecedor?.tabela_id, p.oferta_fornecedor?.acionamento === 'NAO_SE_APLICA' ? 'Não se aplica' : p.oferta_fornecedor?.acionamento,
            ...Object.values(values).flat(),
        ].filter(Boolean).join(' ')),
        values: Object.fromEntries(productFilterKeys.map(key => [key, values[key].map(normalizeProductSearch)])) as Record<ProductFilterKey, string[]>,
    }
}
export function productFilterOptions(products: ApiProduct[]) {
    const maps = Object.fromEntries(productFilterKeys.map(key => [key, new Map<string, string>()])) as Record<ProductFilterKey, Map<string, string>>
    products.forEach(p => {
        const values = productFilterValues(p)
        productFilterKeys.forEach(key => values[key].forEach(value => {
            const normalized = normalizeProductSearch(value)
            if (normalized && !maps[key].has(normalized)) maps[key].set(normalized, value.trim())
        }))
    })
    return Object.fromEntries(productFilterKeys.map(key => [key, [...maps[key]].map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label, 'pt-BR'))])) as Record<ProductFilterKey, { value: string; label: string }[]>
}
