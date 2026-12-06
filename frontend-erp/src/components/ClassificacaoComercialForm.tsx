import { useEffect, useState, type FormEvent } from 'react'

export type AtuacaoComercial = {
  atuacao: 'CLIENTE' | 'REVENDA' | 'REPRESENTANTE'
  especialidade?: 'COMERCIAL' | 'ENGENHEIRO' | 'DECORADOR' | 'ARQUITETO' | null
}

export type ClassificacaoComercialFormProps = {
  clienteId: number
  clienteNome: string
  initialValues: AtuacaoComercial[]
  onCancel: () => void
  /** Deve ser fornecido SOMENTE após homologação da API + migração isolada. */
  onSave?: (clienteId: number, atuacoes: AtuacaoComercial[]) => Promise<void>
}

const especialidades = [
  ['COMERCIAL', 'Representante comercial'],
  ['ENGENHEIRO', 'Engenheiro'],
  ['DECORADOR', 'Decorador'],
  ['ARQUITETO', 'Arquiteto'],
] as const

const key = (a: AtuacaoComercial) => `${a.atuacao}:${a.especialidade || ''}`

export function normalizarSelecao(input: AtuacaoComercial[]): AtuacaoComercial[] {
  if (!Array.isArray(input) || input.length < 1 || input.length > 12) {
    throw new Error('Selecione de 1 a 12 atuações comerciais.')
  }
  const seen = new Set<string>()
  return input.map(a => {
    if (!a || !['CLIENTE', 'REVENDA', 'REPRESENTANTE'].includes(a.atuacao)) {
      throw new Error('Atuação comercial inválida.')
    }
    if (a.atuacao === 'REPRESENTANTE') {
      if (!especialidades.some(([id]) => id === a.especialidade)) {
        throw new Error('Representante precisa de especialidade válida.')
      }
    } else if (a.especialidade) {
      throw new Error('Cliente ou Revenda não aceita especialidade.')
    }
    const normalized: AtuacaoComercial = a.atuacao === 'REPRESENTANTE'
      ? { atuacao: 'REPRESENTANTE', especialidade: a.especialidade }
      : { atuacao: a.atuacao }
    if (seen.has(key(normalized))) throw new Error('Atuação duplicada.')
    seen.add(key(normalized))
    return normalized
  })
}

export function ClassificacaoComercialForm({
  clienteId, clienteNome, initialValues, onCancel, onSave,
}: ClassificacaoComercialFormProps) {
  const [values, setValues] = useState<AtuacaoComercial[]>(() => [...initialValues])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState(false)

  useEffect(() => {
    setValues([...initialValues])
    setError('')
    setSuccess(false)
  }, [clienteId, initialValues])

  function toggle(entry: AtuacaoComercial, checked: boolean) {
    if (saving) return
    setValues(previous => checked
      ? [...previous.filter(p => key(p) !== key(entry)), entry]
      : previous.filter(p => key(p) !== key(entry)))
    setError('')
    setSuccess(false)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!onSave || saving) return
    try {
      const normalized = normalizarSelecao(values)
      setSaving(true)
      setError('')
      setSuccess(false)
      await onSave(clienteId, normalized)
      setSuccess(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao salvar a classificação.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={event => { void submit(event) }} aria-label="Classificação comercial" style={{ display: 'grid', gap: 14 }}>
      <div>
        <h3>Alterar classificação comercial</h3>
        <p>Cadastro: <strong>{clienteNome}</strong> (ID {clienteId})</p>
        <p>É possível selecionar mais de uma atuação. Preços e comissões não mudam automaticamente.</p>
      </div>
      <fieldset disabled={saving} style={{ border: '1px solid #ddd', borderRadius: 8, padding: 14 }}>
        <legend>Atuações comerciais</legend>
        {([
          ['CLIENTE', 'Cliente'],
          ['REVENDA', 'Revenda / Lojista'],
        ] as const).map(([id, label]) => (
          <label key={id} style={{ display: 'block', padding: 7 }}>
            <input type="checkbox" checked={values.some(v => v.atuacao === id)} onChange={e => toggle({ atuacao: id }, e.target.checked)} /> {label}
          </label>
        ))}
        <fieldset style={{ marginTop: 12, border: '1px solid #ddd', borderRadius: 8 }}>
          <legend>Representante / Parceiro — especialidades</legend>
          {especialidades.map(([id, label]) => (
            <label key={id} style={{ display: 'block', padding: 7 }}>
              <input type="checkbox" checked={values.some(v => v.atuacao === 'REPRESENTANTE' && v.especialidade === id)}
                onChange={e => toggle({ atuacao: 'REPRESENTANTE', especialidade: id }, e.target.checked)} /> {label}
            </label>
          ))}
        </fieldset>
      </fieldset>
      {error && <p role="alert" style={{ color: '#b42318' }}>{error}</p>}
      {success && <p role="status">Classificação salva pela API.</p>}
      {!onSave && <p role="status">Somente visualização: gravação indisponível até homologar a API e o banco.</p>}
      <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
        <button type="button" disabled={saving} onClick={onCancel}>Cancelar</button>
        <button type="submit" disabled={!onSave || saving || values.length === 0}>
          {saving ? 'Salvando…' : 'Salvar alterações'}
        </button>
      </div>
    </form>
  )
}
