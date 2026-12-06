import type { CurrentCompany, CompanyPublicProfile } from './api'
import type { DadosConsultaCnpj } from './cadastroConsultas'

export type CompanyLookupField = 'nome' | 'nome_fantasia' | 'logradouro' | 'numero' |
  'complemento' | 'bairro' | 'cidade' | 'estado' | 'cep' | 'cnae_principal'

export const companyLookupLabels: Record<CompanyLookupField, string> = {
  nome: 'Razão social', nome_fantasia: 'Nome fantasia', logradouro: 'Logradouro',
  numero: 'Número', complemento: 'Complemento', bairro: 'Bairro', cidade: 'Cidade',
  estado: 'UF', cep: 'CEP', cnae_principal: 'CNAE principal',
}

export function companyField(profile: CurrentCompany, field: CompanyLookupField): string {
  if (field === 'nome' || field === 'nome_fantasia') return profile[field] ?? ''
  return profile.perfil_publico[field] ?? ''
}

export function changeCompanyField(profile: CurrentCompany, field: CompanyLookupField, value: string): CurrentCompany {
  if (field === 'nome' || field === 'nome_fantasia') return { ...profile, [field]: value }
  return { ...profile, perfil_publico: { ...profile.perfil_publico, [field]: value } }
}

export function applyCompanyCnpj(
  snapshot: CurrentCompany, current: CurrentCompany, data: DadosConsultaCnpj,
  changed: Partial<Record<CompanyLookupField, boolean>> = {},
): { profile: CurrentCompany; invalid: CompanyLookupField[] } {
  const mapped: Partial<Record<CompanyLookupField, string | null>> = {
    nome: data.razao_social, nome_fantasia: data.nome_fantasia, logradouro: data.logradouro,
    numero: data.numero, complemento: data.complemento, bairro: data.bairro,
    cidade: data.cidade, estado: data.estado, cep: data.cep, cnae_principal: data.cnae_principal,
  }
  const limits: Partial<Record<keyof CompanyPublicProfile, number>> = {
    logradouro: 255, numero: 30, complemento: 150, bairro: 100, cidade: 100, estado: 2, cep: 9, cnae_principal: 7,
  }
  let profile = current
  const invalid: CompanyLookupField[] = []
  for (const field of Object.keys(mapped) as CompanyLookupField[]) {
    const value = mapped[field]?.trim()
    if (!value) continue
    if (value.length > (field === 'nome' || field === 'nome_fantasia' ? 255 : limits[field] ?? 0)) {
      invalid.push(field)
      continue
    }
    const existing = companyField(current, field)
    if (changed[field] || existing !== companyField(snapshot, field) || existing === value) continue
    profile = changeCompanyField(profile, field, value)
  }
  return { profile, invalid }
}
