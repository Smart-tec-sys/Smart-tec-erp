import { useEffect, useRef, useState } from 'react'
import { getAccessToken, type AuthCompany } from '../services/auth'

const API_URL = (import.meta.env.VITE_API_URL ?? '').replace(/\/+$/, '')
type Company = { id: number; name: string; document: string }
type Review = { visita: { empresa: string; email: string; document: string | null }; empresa: Company; verificacao: string }
type Management = { empresa: Company; autorizacoes: number }

export type VisitaIntent = { mode: 'approval'; code: string } | { mode: 'management' }
export function readVisitaIntent(hash: string, search: string): VisitaIntent | null {
  const match = /^#autorizar-visita=([A-Za-z0-9_-]{43})$/.exec(hash)
  if (match) return { mode: 'approval', code: match[1] }
  return new URLSearchParams(search).get('integracao_visita') === 'gerenciar' ? { mode: 'management' } : null
}

async function request<T>(path: 'revisar' | 'autorizar' | 'administracao', companyId: number, signal: AbortSignal,
  method: 'GET' | 'POST' | 'DELETE', code?: string): Promise<T> {
  if (!API_URL || !Number.isSafeInteger(companyId) || companyId <= 0) throw new Error('ERP não configurado.')
  const token = await getAccessToken()
  if (!token) throw new Error('Entre no ERP novamente.')
  const headers: Record<string, string> = { Authorization: 'Bearer ' + token, 'X-Empresa-ID': String(companyId), Accept: 'application/json' }
  if (method === 'POST') headers['Content-Type'] = 'application/json'
  const res = await fetch(API_URL + '/integracoes/visita/' + path, {
    method, headers, signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]),
    credentials: 'omit', redirect: 'error', cache: 'no-store', ...(method === 'POST' ? { body: JSON.stringify({ codigo: code }) } : {}),
  })
  const body = await res.json().catch(() => null)
  if (!res.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : 'Integração indisponível.')
  return body as T
}

export function VisitaIntegrationApproval({ intent, companies, activeId }: { intent: VisitaIntent; companies: AuthCompany[]; activeId: number }) {
  const admins = companies.filter(c => c.papel === 'OWNER' || c.papel === 'ADMIN')
  const [selected, setSelected] = useState(admins.some(c => c.id === activeId) ? activeId : admins[0]?.id ?? 0)
  const [review, setReview] = useState<Review | null>(null)
  const [management, setManagement] = useState<Management | null>(null)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [done, setDone] = useState(false)
  const abort = useRef<AbortController | null>(null)
  const lock = useRef(false)
  const code = intent.mode === 'approval' ? intent.code : undefined
  function begin() {
    abort.current?.abort()
    const next = new AbortController(); abort.current = next
    setBusy(true); setError('')
    return next
  }
  useEffect(() => {
    setReview(null); setManagement(null); setDone(false)
    if (!selected) { setBusy(false); return }
    const controller = begin()
    const pending = code
      ? request<Review>('revisar', selected, controller.signal, 'POST', code).then(r => {
          if (r.empresa.id !== selected || r.verificacao !== code.slice(-6)) throw new Error('Solicitação divergente.')
          if (!controller.signal.aborted) setReview(r)
        })
      : request<Management>('administracao', selected, controller.signal, 'GET').then(r => {
          if (r.empresa.id !== selected) throw new Error('Empresa divergente.')
          if (!controller.signal.aborted) setManagement(r)
        })
    void pending.catch(e => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Consulta indisponível.') })
      .finally(() => { if (!controller.signal.aborted) setBusy(false) })
    return () => { controller.abort() }
  }, [selected, code])
  useEffect(() => () => { abort.current?.abort() }, [])
  async function approve() {
    if (lock.current || busy || !review || !code || review.empresa.id !== selected) return
    lock.current = true
    const controller = begin()
    try {
      const r = await request<{ empresa: Company }>('autorizar', selected, controller.signal, 'POST', code)
      if (r.empresa.id !== selected || r.empresa.document !== review.empresa.document) throw new Error('Confirmação divergente. Consulte a Visita Técnica.')
      if (!controller.signal.aborted) {
        setDone(true); setReview(null)
        // Elimina o código consumido da barra de endereço.
        window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search)
      }
    } catch (e) { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Não foi possível confirmar. Consulte a Visita Técnica.') }
    finally { lock.current = false; if (!controller.signal.aborted) setBusy(false) }
  }
  async function revoke() {
    if (lock.current || busy || !management || !window.confirm('Desconectar a Visita Técnica desta empresa para todas as contas autorizadas?')) return
    lock.current = true
    const controller = begin()
    try {
      await request('administracao', selected, controller.signal, 'DELETE')
      if (!controller.signal.aborted) setManagement({ ...management, autorizacoes: 0 })
    } catch (e) { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Revogação indisponível.') }
    finally { lock.current = false; if (!controller.signal.aborted) setBusy(false) }
  }
  return <main className="auth-page">
    <section className="auth-card" style={{ maxWidth: 520, width: 'min(100%, 520px)' }}>
      <h1>Visita Técnica</h1>
      {done ? <div className="auth-message" role="status">Conexão autorizada. Volte à aba da Visita Técnica; os cadastros serão carregados automaticamente.</div> : <>
        {!admins.length ? <p role="alert">Somente proprietários ou administradores podem autorizar esta integração.</p> : <>
          {admins.length > 1 && <label>Empresa do ERP
            <select value={selected} onChange={e => setSelected(Number(e.target.value))} disabled={busy}>
              {admins.map(c => <option key={c.id} value={c.id}>{c.nome_fantasia || c.nome}</option>)}
            </select>
          </label>}
          {busy && <p role="status">Verificando conexão…</p>}
          {error && <div className="auth-error" role="alert">{error}</div>}
          {review && <div className="auth-form">
            <p><strong>Empresa ERP:</strong> {review.empresa.name} · {review.empresa.document}</p>
            <p><strong>Empresa Visita:</strong> {review.visita.empresa}{review.visita.document ? ' · ' + review.visita.document : ' · Documento ainda não cadastrado'}</p>
            <p><strong>Conta da Visita:</strong> {review.visita.email}</p>
            <p><strong>Código de conferência:</strong> {review.verificacao}</p>
            <p>Confira a empresa e o código mostrado na Visita Técnica. A autorização se limita a consultar cadastros comerciais com esta conta, sem acesso fiscal, financeiro ou alteração de dados.</p>
            <button type="button" className="primary-button auth-submit" disabled={busy} onClick={() => void approve()}>Autorizar conexão</button>
          </div>}
          {management && <div className="auth-form">
            <p>{management.empresa.name} · {management.empresa.document}</p>
            <p>{management.autorizacoes} conta(s) autorizada(s).</p>
            <button type="button" className="profile-secondary-button" disabled={busy} onClick={() => void revoke()}>Desconectar Visita Técnica</button>
          </div>}
        </>}
      </>}
      <button type="button" className="auth-link" onClick={() => { window.location.assign(window.location.pathname) }}>Ir para o ERP</button>
    </section>
  </main>
}
