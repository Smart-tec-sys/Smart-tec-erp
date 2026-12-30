import { request } from './api'
import type { ApiBudget, ApiBudgetItem, ApiProduct } from '../types/budget'
import { roloKind } from '../types/rolo'

export type Drive = 'manual' | 'motorizado'
export type DriveChoice = { item_id: number; produto_id?: number; motor_produto_id?: number; kit_produto_id?: number }
export type InstallationChoice = { item_id:number; servico_id:number }
export type DriveAlternativeInput = { acionamento: Drive; itens: DriveChoice[]; servicos?: InstallationChoice[] }
export type DriveAlternative = { revisao: string; acionamento: Drive; proposta: ApiBudget; vigente: boolean; editavel: boolean }
export const getDriveAlternative = (id: number) => request<DriveAlternative | null>(`/orcamentos/${id}/alternativa-acionamento`)
export const generateDriveAlternative = (id: number, data: DriveAlternativeInput) => request<DriveAlternative>(`/orcamentos/${id}/alternativa-acionamento`, { method: 'POST', body:JSON.stringify(data) })
export const applyDriveAlternative = (id: number, revisao: string) => request<ApiBudget>(`/orcamentos/${id}/alternativa-acionamento/aplicar`, { method: 'POST', body:JSON.stringify({revisao}) })
export const driveLabel = (drive: Drive) => drive === 'manual' ? 'Manual' : 'Motorizada'
const active = (p: ApiProduct) => (p.situacao || 'ATIVO').toUpperCase() === 'ATIVO' && !['INATIVO','INATIVA'].includes((p.status_comercial || 'ATIVO').toUpperCase())
const norm = (v: string) => v.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toUpperCase().trim()
const collection = (v: string) => norm(v).replace(/\s*(?:[—–-]\s*)?\b(?:MANUAL|MOTORIZAD[OA])\b\s*$/, '').trim()

export function driveOf(item: ApiBudgetItem): Drive | undefined {
  const saved = item.dados_tecnicos?.fornecedor?.acionamento
  if (saved === 'MANUAL') return 'manual'
  if (saved === 'MOTORIZADA') return 'motorizado'
  if (item.acionamento?.toLowerCase() === 'manual') return 'manual'
  if (['motorizado','motorizada'].includes(item.acionamento?.toLowerCase() || '')) return 'motorizado'
  return undefined
}
export function budgetDrive(budget: ApiBudget): Drive | undefined {
  const drives=new Set(budget.itens.filter(i=>i.tipo_item==='PRODUTO' && !i.dados_tecnicos?.acessorio_rolo).map(driveOf).filter(Boolean))
  return drives.size===1 ? [...drives][0] : undefined
}

export function driveEligible(item: ApiBudgetItem, product?: ApiProduct): boolean {
  if (!item.id || !product || !active(product) || item.tipo_item !== 'PRODUTO' || item.dados_tecnicos?.acessorio_rolo || item.dados_tecnicos?.tipo_fornecimento === 'SUBSTITUICAO_TECIDO') return false
  if (!driveOf(item)) return false
  if (product.oferta_fornecedor) return ['MANUAL','MOTORIZADA'].includes(product.oferta_fornecedor.acionamento || '')
  if (product.oferta_fornecedor_indisponivel || item.dados_tecnicos?.fornecedor) return false
  return Boolean(roloKind(product))
}
export function supplierAlternatives(original: ApiProduct, item: ApiBudgetItem, catalog: ApiProduct[], drive: Drive) {
  const o=original.oferta_fornecedor
  if (!o) return []
  return catalog.filter(p => {
    const f=p.oferta_fornecedor
    return active(p) && f && f.fornecedor_id===o.fornecedor_id && f.tabela_id===o.tabela_id && f.modalidade===o.modalidade && f.unidade===o.unidade &&
      f.acionamento===(drive==='manual'?'MANUAL':'MOTORIZADA') &&
      (!f.cores?.length || f.cores.includes(item.cor || '')) &&
      (!original.modelo_tecnico || !p.modelo_tecnico || norm(original.modelo_tecnico)===norm(p.modelo_tecnico))
  })
}
export function automaticSupplierAlternative(original:ApiProduct, candidates:ApiProduct[]) {
  // SKU ou nome comercial idêntico, desconsiderando somente o sufixo do acionamento.
  const matches=candidates.filter(p => (original.codigo_fornecedor && p.codigo_fornecedor && norm(original.codigo_fornecedor)===norm(p.codigo_fornecedor)) || collection(original.nome)===collection(p.nome))
  return matches.length===1 ? matches[0].id : undefined
}
