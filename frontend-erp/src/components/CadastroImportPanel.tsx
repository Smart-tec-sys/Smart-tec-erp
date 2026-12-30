import { useRef, useState } from 'react'
import { Download, Upload, X } from 'lucide-react'
import { getEmpresaId } from '../services/auth'
import { downloadCadastroModel, uploadCadastro, type CadastroImportPreview, type CadastroImportReport } from '../services/cadastroImport'
import './clienteImport.css'

type Entidade = 'fornecedores' | 'produtos'

export function CadastroImportPanel({ entity, onComplete, onClose, onBusyChange }: {
  entity: Entidade; onComplete: () => Promise<void>; onClose: () => void; onBusyChange?: (busy: boolean) => void
}) {
  const company = useRef(getEmpresaId())
  const locked = useRef(false)
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<CadastroImportPreview | null>(null)
  const [report, setReport] = useState<CadastroImportReport | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [showRows, setShowRows] = useState(false)
  async function run(callback: () => Promise<void>) {
    if (locked.current) return
    locked.current = true; setBusy(true); setError(''); onBusyChange?.(true)
    try { await callback() }
    catch (e) { setError(e instanceof Error ? e.message : 'Não foi possível processar o arquivo.') }
    finally { locked.current = false; setBusy(false); onBusyChange?.(false) }
  }
  function analyze(selected: File) {
    if (locked.current) return
    setFile(selected); setPreview(null); setReport(null); setShowRows(false)
    if (!selected.name.toLowerCase().endsWith('.xlsx') || !selected.size || selected.size > 5 * 1024 * 1024) {
      setFile(null); setError('Selecione um modelo XLSX preenchido de até 5 MB.'); return
    }
    void run(async () => setPreview(await uploadCadastro<CadastroImportPreview>(entity, selected, company.current)))
  }
  function confirm() {
    if (!file || !preview || preview.erros || !preview.inserir) return
    void run(async () => {
      // Não oferecemos reenvio automático caso a resposta se perca.
      const hash = preview.previa_hash
      setPreview(null)
      const result = await uploadCadastro<CadastroImportReport>(entity, file, company.current, hash)
      setReport(result)
      if (result.concluido) await onComplete()
    })
  }
  const result = report ?? preview
  const pendencias = result?.linhas.filter(row => row.status !== 'inserir') ?? []
  const rows = showRows ? result?.linhas ?? [] : pendencias.slice(0, 10)
  return <section className="cliente-import" aria-label={`Importar ${entity}`} aria-busy={busy}>
    <div className="cliente-import-heading"><div>
      <h2 className="commercial-title">Importar {entity}</h2>
      <p>Baixe o modelo, preencha a planilha e selecione o arquivo. Cadastros existentes são preservados.</p>
    </div><button type="button" className="cad-secondary" aria-label="Fechar importação" disabled={busy} onClick={onClose}><X size={18}/></button></div>
    <button type="button" className="cad-secondary" disabled={busy} onClick={() => void run(() => downloadCadastroModel(entity, company.current))}><Download size={17}/> Baixar planilha modelo</button>
    {entity === 'produtos' && <p>Para produtos comprados, cadastre primeiro o fornecedor e informe sua tabela, código e acionamento. O próprio modelo explica as formas de fornecimento e as unidades.</p>}
    <div className="cliente-import-options" onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); const selected = e.dataTransfer.files[0]; if (selected) analyze(selected) }}>
      <button type="button" className="primary-button" disabled={busy} onClick={() => input.current?.click()}><Upload size={17}/> Selecionar planilha</button>
      <input type="file" ref={input} accept=".xlsx" hidden disabled={busy} onChange={e => { const selected = e.target.files?.[0]; e.target.value = ''; if (selected) analyze(selected) }}/>
      <p>{file ? file.name : 'Excel (.xlsx), até 5 MB e 2.000 linhas.'}</p>
    </div>
    {busy && <p role="status">Processando…</p>}
    {error && <p role="alert" className="api-message error">{error}</p>}
    {result && <div className="cliente-import-summary" role="status">
      <strong>{report ? report.mensagem : `${result.inserir} novos · ${result.ignorados} existentes/repetidos · ${result.erros} com erro`}</strong>
      {!report && !!result.erros && <p>Corrija as linhas indicadas e selecione novamente a planilha. Nada foi gravado.</p>}
      {rows.length > 0 && <div className="cliente-import-scroll"><table className="cad-table"><thead><tr><th>Linha</th><th>Nome</th>{entity === 'produtos' && <><th>Fornecedor / tabela</th><th>Acionamento</th></>}<th>Situação</th></tr></thead><tbody>
        {rows.map(r => <tr key={r.linha}><td>{r.linha}</td><td>{r.nome || '—'}</td>{entity === 'produtos' && <><td>{r.fornecedor} {r.tabela}</td><td>{({ MANUAL:'Manual', MOTORIZADA:'Motorizada', NAO_SE_APLICA:'Não se aplica' } as Record<string,string>)[r.acionamento || ''] || r.acionamento || '—'}</td></>}<td>{r.motivo || (report ? 'Importado' : 'Novo cadastro')}</td></tr>)}
      </tbody></table></div>}
      {!showRows && result.linhas.length > rows.length && <button type="button" className="cad-secondary" onClick={() => setShowRows(true)}>Ver todas as linhas ({result.total})</button>}
      {!report && <button type="button" className="primary-button" disabled={busy || !preview?.inserir || !!preview.erros} onClick={confirm}>Confirmar importação de {preview?.inserir ?? 0} {entity}</button>}
    </div>}
  </section>
}
