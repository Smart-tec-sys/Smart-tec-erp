import { apiConfig } from './api'
import { getApiAuthHeaders, getEmpresaId } from './auth'

export type CadastroImportEntity = 'clientes' | 'fornecedores' | 'produtos'
export type CadastroImportRow = {
  linha: number; nome: string; fornecedor: string; tabela: string; acionamento?: string
  status: 'inserir' | 'ignorado' | 'erro'; motivo: string
}
export type CadastroImportPreview = {
  total: number; inserir: number; ignorados: number; erros: number
  previa_hash: string; linhas: CadastroImportRow[]
}
export type CadastroImportReport = CadastroImportPreview & {
  inseridos: number; concluido: boolean; mensagem: string
}
async function authFor(company: ReturnType<typeof getEmpresaId>) {
  if (getEmpresaId() !== company) throw new Error('A empresa ativa mudou. Reabra o cadastro.')
  const headers = await getApiAuthHeaders()
  if (getEmpresaId() !== company || (company != null && headers['X-Empresa-ID'] !== String(company))) throw new Error('A empresa ativa mudou. Reabra o cadastro.')
  return headers
}
async function errorMessage(response: Response) {
  const payload = await response.json().catch(() => null)
  return typeof payload?.detail === 'string' ? payload.detail : `Não foi possível processar a solicitação (HTTP ${response.status}).`
}
export async function downloadCadastroModel(entity: CadastroImportEntity, company = getEmpresaId()) {
  const response = await fetch(`${apiConfig.baseUrl}/${entity}/importacao/modelo`, {
    headers: await authFor(company),
  })
  if (!response.ok) throw new Error(await errorMessage(response))
  const blob = await response.blob()
  if (getEmpresaId() !== company) throw new Error('A empresa ativa mudou. Reabra o cadastro.')
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = `modelo-${entity}-smarttec.xlsx`
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
export async function uploadCadastro<T>(entity: Exclude<CadastroImportEntity, 'clientes'>, file: File,
  company: ReturnType<typeof getEmpresaId>, previewHash?: string): Promise<T> {
  const body = new FormData()
  body.set('file', file)
  if (previewHash) { body.set('previa_hash', previewHash); body.set('confirmado', 'true') }
  const action = previewHash ? 'confirmar' : 'previa'
  const response = await fetch(`${apiConfig.baseUrl}/${entity}/importacao/${action}`, {
    method: 'POST', headers: await authFor(company), body,
  })
  if (!response.ok) throw new Error(await errorMessage(response))
  if (getEmpresaId() !== company) throw new Error('A empresa ativa mudou. Consulte a empresa original antes de tentar novamente.')
  return await response.json() as T
}
