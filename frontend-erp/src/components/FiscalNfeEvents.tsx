import { useEffect, useRef, useState } from 'react'
import { Download } from 'lucide-react'
import { downloadFiscalNoteEvent, getFiscalNoteEvents, registerFiscalNoteEvent } from '../services/fiscalInfrastructure'
import type { FiscalCentralNote, FiscalEventType, FiscalNfeEvents } from '../services/fiscalInfrastructure'

const names = { CANCELAMENTO: 'Cancelamento', CCE: 'Carta de correção' }
const statuses = { REGISTRADO: 'Registrado', REJEITADO: 'Rejeitado', INCONCLUSIVO: 'Em consulta' }
const errorMessage = (e: unknown) => e instanceof Error ? e.message : 'Operação fiscal indisponível.'

export function FiscalNfeEvents({ note, companyId, refresh }: { note: FiscalCentralNote; companyId: string; refresh: () => void }) {
  const [data, setData] = useState<FiscalNfeEvents | null>(null)
  const [type, setType] = useState<FiscalEventType | null>(null)
  const [value, setValue] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const running = useRef(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  useEffect(() => {
    let alive = true
    setLoading(true); setError(''); setData(null)
    getFiscalNoteEvents(note, companyId).then(result => { if (alive) setData(result) })
      .catch(e => { if (alive) setError(errorMessage(e)) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [note.id, note.situacao, companyId])

  function begin(next: FiscalEventType | null) {
    setType(next); setValue(''); setConfirm(false); setError(''); setNotice('')
  }
  const limit = type === 'CANCELAMENTO' ? 255 : 1000
  const valid = value.trim().length >= 15 && value.trim().length <= limit && !/[\u0000-\u001f]/.test(value)
  async function submit() {
    if (!type || !valid || !confirm || running.current || !data ||
        (type === 'CANCELAMENTO' ? !data.cancelamento_habilitado : !data.cce_habilitada)) return
    running.current = true; setBusy(true); setError(''); setNotice('')
    try {
      const result = await registerFiscalNoteEvent(note, companyId, type, value.trim())
      const last = result.eventos.at(-1)
      setData(result); begin(null)
      if (type === 'CANCELAMENTO') refresh()
      if (last?.status === 'REGISTRADO') {
        setNotice('Evento registrado pela SEFAZ.')
      } else if (last?.status === 'REJEITADO') {
        setNotice('Evento rejeitado. Confira o motivo no histórico.')
      } else {
        setNotice('Retorno inconclusivo. Não transmita novamente.')
      }
    } catch (e) {
      setError(errorMessage(e))
      // Não oferecer reenvio imediato: uma falha HTTP pode ocultar um registro.
      setType(null); setData(null)
      try { setData(await getFiscalNoteEvents(note, companyId)) } catch { /* manter bloqueado */ }
    } finally { running.current = false; setBusy(false) }
  }
  const pending = data?.eventos.some(event => event.status === 'INCONCLUSIVO')
  return <div className="fiscal-event-section">
    <h4>Eventos fiscais</h4>
    {loading && <p role="status">Carregando eventos...</p>}
    {error && <p role="alert" className="fiscal-central-action-error">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {pending && <p role="alert">Existe evento em consulta. Novos envios estão bloqueados até a conferência do retorno.</p>}
    {data && note.situacao === 'AUTORIZADO' && !pending && !type && <div className="fiscal-event-actions">
      <button type="button" className="fiscal-v1-add" disabled={busy || !data.cce_habilitada} onClick={() => begin('CCE')}>Carta de correção</button>
      <button type="button" className="fiscal-v1-add fiscal-event-cancel" disabled={busy || !data.cancelamento_habilitado} onClick={() => begin('CANCELAMENTO')}>Cancelar NF-e</button>
    </div>}
    {data && note.situacao === 'AUTORIZADO' && !pending && !data.cancelamento_habilitado && !data.cce_habilitada &&
      <p className="fiscal-v1-muted">Envio de eventos de homologação ainda não habilitado.</p>}
    {type && <div className="fiscal-event-form">
      <h4>{names[type]} · NF-e {note.numero}</h4>
      <p><strong>Homologação — sem valor fiscal.</strong> {type === 'CANCELAMENTO'
        ? 'A nota só será marcada como cancelada depois da confirmação da SEFAZ.'
        : 'Não use a CC-e para mudar valores, impostos, quantidade, destinatário ou data. Inclua também as correções anteriores, se houver.'}</p>
      <label><span>{type === 'CANCELAMENTO' ? 'Motivo do cancelamento' : 'Texto da correção'}</span>
        <textarea rows={3} maxLength={limit} value={value} disabled={busy} onChange={e => setValue(e.target.value.replace(/[\r\n\t]/g, ' '))} />
      </label>
      <p className="fiscal-v1-muted">{value.trim().length}/{limit} caracteres (mínimo 15).</p>
      <label className="fiscal-event-confirm"><input type="checkbox" checked={confirm} disabled={busy} onChange={e => setConfirm(e.target.checked)} />
        <span>{type === 'CANCELAMENTO' ? 'Confirmo que não houve circulação da mercadoria e autorizo o cancelamento de teste.' : 'Confirmo que a correção respeita os limites fiscais e autorizo o envio de teste.'}</span>
      </label>
      <div className="fiscal-event-actions">
        <button type="button" className="fiscal-v1-add" disabled={busy} onClick={() => begin(null)}>Voltar</button>
        <button type="button" className="fiscal-v1-save" disabled={!valid || !confirm || busy} onClick={() => void submit()}>{busy ? 'Enviando...' : type === 'CANCELAMENTO' ? 'Confirmar cancelamento' : 'Transmitir correção'}</button>
      </div>
    </div>}
    {data?.eventos.map(event => <article key={event.id} className="fiscal-event-record">
      <strong>{names[event.tipo]}{event.tipo === 'CCE' && ` · ${event.sequencia}`} · {statuses[event.status]}</strong>
      <p>{event.texto}</p>
      {event.motivo && <p>{event.codigo_sefaz} · {event.motivo}</p>}
      {event.protocolo && <p>Protocolo: {event.protocolo}</p>}
      {event.xml_disponivel && <button type="button" className="fiscal-v1-add" disabled={busy} onClick={() => {
        setError(''); setBusy(true)
        void downloadFiscalNoteEvent(note, event.id, companyId).catch(e => setError(errorMessage(e))).finally(() => setBusy(false))
      }}><Download size={14} aria-hidden="true" /> XML do evento</button>}
    </article>)}
  </div>
}
