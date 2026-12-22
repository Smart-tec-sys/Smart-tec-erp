import { Fragment, useEffect, useState } from 'react'
import { FiscalNfeEvents } from './FiscalNfeEvents'
import { ChevronLeft, ChevronRight, Download, RefreshCw, Search } from 'lucide-react'
import {
  consultFiscalHomologation, consultFiscalProduction, downloadFiscalAuthorizedXml, downloadFiscalDanfe,
  fiscalEmissionState, listFiscalNotes,
} from '../services/fiscalInfrastructure'
import type { FiscalCentralFilters, FiscalCentralNote, FiscalCentralResult } from '../services/fiscalInfrastructure'

const emptyFilters: FiscalCentralFilters = { busca: '', ambiente: '', inicio: '', fim: '' }
const labels: Record<FiscalCentralNote['situacao'], string> = {
  PREPARADO: 'Preparada', VALIDADO: 'Validada', ASSINADO: 'Assinada', TRANSMITIDO: 'Transmitida',
  AUTORIZADO: 'Autorizada', REJEITADO: 'Rejeitada', CANCELADO: 'Cancelada', INCONCLUSIVO: 'Em consulta',
}
const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })
function noteTotal(value: string | null) {
  return value !== null && Number.isFinite(Number(value)) ? money.format(Number(value)) : '—'
}
function dateLabel(value: string) {
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? value.split('-').reverse().join('/') : value
}
function noteNumber(note: FiscalCentralNote) { return `${note.numero} / ${note.serie}` }
function environment(note: FiscalCentralNote) { return note.ambiente === 'PRODUCAO' ? 'Produção' : 'Homologação' }
function messageFor(error: unknown) { return error instanceof Error ? error.message : 'Não foi possível concluir a consulta.' }

export function FiscalNfeCentral({ companyId }: { companyId: string }) {
  const [draft, setDraft] = useState<FiscalCentralFilters>(emptyFilters)
  const [filters, setFilters] = useState<FiscalCentralFilters>(emptyFilters)
  const [page, setPage] = useState(1)
  const [version, setVersion] = useState(0)
  const [result, setResult] = useState<FiscalCentralResult | null>(null)
  const [loading, setLoading] = useState(true)
  const [listError, setListError] = useState('')
  const [actionError, setActionError] = useState('')
  const [busy, setBusy] = useState<number | null>(null)
  const [selectedId, setSelectedId] = useState<number | null>(null)

  useEffect(() => {
    let active = true
    setLoading(true); setListError(''); setResult(null)
    listFiscalNotes(filters, page, companyId).then(data => {
      if (active) setResult(data)
    }).catch(error => {
      if (active) setListError(messageFor(error))
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [companyId, filters, page, version])

  function applyFilters(next: FiscalCentralFilters) {
    setSelectedId(null); setActionError(''); setPage(1); setFilters({ ...next })
  }
  function changePage(next: number) {
    setSelectedId(null); setActionError(''); setPage(next)
  }
  async function handleDownload(note: FiscalCentralNote, tipo: 'xml' | 'danfe') {
    setBusy(note.id); setActionError('')
    try {
      await (tipo === 'xml' ? downloadFiscalAuthorizedXml : downloadFiscalDanfe)(note.id, companyId, note)
    } catch (error) { setActionError(messageFor(error)) }
    finally { setBusy(null) }
  }
  async function consult(note: FiscalCentralNote) {
    setBusy(note.id); setActionError('')
    try {
      const state = await fiscalEmissionState(note.id, companyId)
      if (state.emissao && state.emissao.documento_id !== note.id) throw new Error('Retorno fiscal incompatível com a nota.')
      // Se a nota foi atualizada enquanto a lista estava aberta, não consultar nem transmitir novamente.
      if (state.emissao?.status !== 'INCONCLUSIVA') { setVersion(v => v + 1); return }
      if (!state.consulta_habilitada) throw new Error(state.aviso || 'Consulta SEFAZ indisponível.')
      await (note.ambiente === 'PRODUCAO' ? consultFiscalProduction : consultFiscalHomologation)(note.id, companyId)
      setVersion(v => v + 1)
    } catch (error) { setActionError(messageFor(error)) }
    finally { setBusy(null) }
  }

  const totalPages = Math.max(1, Math.ceil((result?.total ?? 0) / (result?.limite ?? 25)))
  return <div className="fiscal-central">
    <div className="fiscal-central-heading">
      <div><h2>Notas fiscais eletrônicas</h2><p>Consulte as NF-e numeradas e seus documentos.</p></div>
      <a className="fiscal-v1-save fiscal-v1-sales-link" href="#/vendas">Emitir pela venda</a>
    </div>
    <form className="fiscal-central-filters" onSubmit={event => { event.preventDefault(); applyFilters(draft) }}>
      <label className="fiscal-central-search"><span>Buscar nota ou cliente</span>
        <input value={draft.busca} maxLength={200} placeholder="Cliente, NF-e, venda ou chave" onChange={e => setDraft(v => ({ ...v, busca: e.target.value }))} />
      </label>
      <label><span>Ambiente</span><select value={draft.ambiente} onChange={e => setDraft(v => ({ ...v, ambiente: e.target.value as FiscalCentralFilters['ambiente'] }))}>
        <option value="">Todos</option><option value="PRODUCAO">Produção</option><option value="HOMOLOGACAO">Homologação</option>
      </select></label>
      <label><span>Registro de</span><input type="date" value={draft.inicio} max={draft.fim || undefined} onChange={e => setDraft(v => ({ ...v, inicio: e.target.value }))} /></label>
      <label><span>Até</span><input type="date" value={draft.fim} min={draft.inicio || undefined} onChange={e => setDraft(v => ({ ...v, fim: e.target.value }))} /></label>
      <div className="fiscal-central-filter-actions">
        <button className="fiscal-v1-save" type="submit"><Search size={16} aria-hidden="true"/> Buscar</button>
        <button className="fiscal-v1-add" type="button" onClick={() => { setDraft(emptyFilters); applyFilters(emptyFilters) }}>Limpar</button>
      </div>
    </form>
    <div className="fiscal-central-list-heading">
      <span role="status">{loading ? 'Carregando notas...' : result ? `${result.total} ${result.total === 1 ? 'nota encontrada' : 'notas encontradas'}` : 'Lista indisponível'}</span>
      <button className="fiscal-v1-add" type="button" disabled={loading || busy !== null} onClick={() => setVersion(v => v + 1)}><RefreshCw size={15} aria-hidden="true"/> Atualizar lista</button>
    </div>
    {listError && <p className="fiscal-v1-error" role="alert">{listError}</p>}
    {actionError && <p className="fiscal-central-action-error" role="alert">{actionError}</p>}
    {!loading && result && result.itens.length === 0 && <p className="fiscal-central-empty">Nenhuma NF-e encontrada para os filtros selecionados.</p>}
    {result && result.itens.length > 0 && <>
      <div className="fiscal-central-table-wrap">
        <table className="fiscal-central-table">
          <thead><tr><th>NF-e / Série</th><th>Cliente / destinatário</th><th>Registro</th><th>Situação</th><th className="fiscal-central-total">Total fiscal</th><th>Ações</th></tr></thead>
          <tbody>{result.itens.map(note => <Fragment key={note.id}><tr className={selectedId === note.id ? 'fiscal-central-selected' : undefined}>
            <td data-label="NF-e / Série"><button type="button" className="fiscal-central-number" onClick={() => { setSelectedId(selectedId === note.id ? null : note.id); setActionError('') }} aria-expanded={selectedId === note.id} aria-controls={selectedId === note.id ? `detalhe-nfe-${note.id}` : undefined}>{noteNumber(note)}</button><span className="fiscal-central-secondary">{note.numero_venda || `Venda #${note.pedido_id}`}</span></td>
            <td data-label="Cliente / destinatário">{note.cliente || '—'}</td>
            <td data-label="Registro">{dateLabel(note.data_registro)}</td>
            <td data-label="Situação"><span className={`fiscal-central-status ${note.situacao.toLowerCase()}`}>{labels[note.situacao] || note.situacao}</span><span className={`fiscal-central-secondary ${note.ambiente === 'HOMOLOGACAO' ? 'fiscal-central-test' : ''}`}>{environment(note)}{note.ambiente === 'HOMOLOGACAO' ? ' · sem valor fiscal' : ''}</span>{note.cancelamento_em_consulta && <span className="fiscal-central-secondary">Cancelamento em consulta</span>}</td>
            <td data-label="Total fiscal" className="fiscal-central-total">{noteTotal(note.total_fiscal)}</td>
            <td className="fiscal-central-actions" data-label="Ações"><button className="fiscal-v1-add" type="button" onClick={() => { setSelectedId(selectedId === note.id ? null : note.id); setActionError('') }} aria-expanded={selectedId === note.id}>Consultar</button>
              {(note.arquivos_disponiveis || note.xml_original_disponivel) && <button type="button" className="fiscal-v1-add" disabled={busy !== null} onClick={() => void handleDownload(note, 'xml')} aria-label={`Baixar XML da NF-e ${note.numero}`}><Download size={14} aria-hidden="true"/> {note.arquivos_disponiveis ? 'XML' : 'XML original'}</button>}{note.arquivos_disponiveis && <button type="button" className="fiscal-v1-add" disabled={busy !== null} onClick={() => void handleDownload(note, 'danfe')} aria-label={`Baixar DANFE da NF-e ${note.numero}`}><Download size={14} aria-hidden="true"/> DANFE</button>}
            </td>
          </tr>
            {selectedId === note.id && <tr className="fiscal-central-detail-row"><td colSpan={6}><section className="fiscal-central-detail" id={`detalhe-nfe-${note.id}`} aria-label={`Detalhes da NF-e ${note.numero}`}>
              <div className="fiscal-central-heading"><h3>NF-e nº {note.numero} · Série {note.serie}</h3><button type="button" className="fiscal-v1-add" onClick={() => setSelectedId(null)}>Fechar detalhes</button></div>
              <p><strong>{environment(note)}{note.ambiente === 'HOMOLOGACAO' ? ' — sem valor fiscal' : ''}</strong> · {labels[note.situacao]}</p>
              <dl><div><dt>Cliente / destinatário</dt><dd>{note.cliente || '—'}</dd></div><div><dt>Total fiscal</dt><dd>{noteTotal(note.total_fiscal)}</dd></div><div><dt>Protocolo</dt><dd>{note.protocolo || '—'}</dd></div><div><dt>Chave de acesso</dt><dd>{note.chave || '—'}</dd></div></dl>
              {note.motivo_sefaz && <p>{note.codigo_sefaz && `${note.codigo_sefaz} · `}{note.motivo_sefaz}</p>}
              {note.ambiente === 'HOMOLOGACAO' && ['AUTORIZADO', 'CANCELADO'].includes(note.situacao) && <FiscalNfeEvents key={note.id} note={note} companyId={companyId} refresh={() => setVersion(v => v + 1)} />}
              {note.situacao === 'INCONCLUSIVO' && <button className="fiscal-v1-save" type="button" disabled={busy !== null} onClick={() => void consult(note)}>Consultar situação na SEFAZ</button>}
            </section></td></tr>}
          </Fragment>)}</tbody>
        </table>
      </div>
      <div className="fiscal-central-pagination"><button className="fiscal-v1-add" type="button" disabled={page <= 1 || busy !== null} onClick={() => changePage(page - 1)}><ChevronLeft size={16} aria-hidden="true"/> Anterior</button><span>Página {page} de {totalPages}</span><button className="fiscal-v1-add" type="button" disabled={page >= totalPages || busy !== null} onClick={() => changePage(page + 1)}>Próxima <ChevronRight size={16} aria-hidden="true"/></button></div>
    </>}
    {busy !== null && <p role="status" className="fiscal-v1-muted">Processando documento fiscal...</p>}
  </div>
}
