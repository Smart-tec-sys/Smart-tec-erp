import { request } from './api'

export type AtuacaoComercial = {
  atuacao: 'CLIENTE' | 'REVENDA' | 'REPRESENTANTE'
  especialidade?: 'COMERCIAL' | 'ENGENHEIRO' | 'DECORADOR' | 'ARQUITETO' | null
}

type RespostaConsulta = {
  atuacoes: AtuacaoComercial[]
}

type RespostaSalvamento = {
  salvo: boolean
  quantidade: number
}

export async function carregarClassificacoes(
  clienteId: number,
): Promise<AtuacaoComercial[]> {
  const resposta = await request<RespostaConsulta>(
    `/clientes/${clienteId}/atuacoes-comerciais`,
  )

  return resposta.atuacoes
}

export async function salvarClassificacoes(
  clienteId: number,
  atuacoes: AtuacaoComercial[],
): Promise<void> {
  const resposta = await request<RespostaSalvamento>(
    `/clientes/${clienteId}/atuacoes-comerciais`,
    {
      method: 'PUT',
      body: JSON.stringify({ atuacoes }),
    },
  )

  if (!resposta.salvo) {
    throw new Error('A API nao confirmou o salvamento.')
  }
}
