import { useEffect, useRef, useState } from 'react'
import { Download, Upload, X } from 'lucide-react'
import {
  confirmClientImport, inspectClientImport, previewClientImport,
  type ImportConfig, type ImportPreview, type ImportReport, type ImportRow, type ImportTable,
} from '../services/clienteImport'
import { getEmpresaId } from '../services/auth'
import { downloadCadastroModel } from '../services/cadastroImport'
import { commercialDisplayText } from '../utils/commercialDisplay'
import './clienteImport.css'

const initialConfig: ImportConfig = {
  codigo_cliente: null, enderecos: null, contatos: null,
  complementar_vazios: false, ignorar_inconsistencias: true,
  mapeamento: {}, linha_cabecalho: 1, aba: null, separador: 'auto', encoding: 'auto', tipo_padrao: 'Física',
}

const statusNames: Record<ImportRow['status'], string> = {
  inserir: 'Novo cliente apto', inserido: 'Importado', ignorado: 'Existente ou duplicado preservado',
  revisar: 'Pendente de revisão', erro: 'Pendente por dados inválidos', nao_importado: 'Não importado',
  complementar: 'Complementação não autorizada neste fluxo', complementado: 'Complementado',
}

export function ClienteImportPanel({ onComplete, onClose, onBusyChange }: {
  onComplete: () => Promise<void>; onClose: () => void; onBusyChange?: (busy: boolean) => void
}) {
  const [file, setFile] = useState<File | null>(null)
  const [config, setConfig] = useState<ImportConfig>(initialConfig)
  const [table, setTable] = useState<ImportTable | null>(null)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [report, setReport] = useState<ImportReport | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const company = useRef(getEmpresaId())
  const generation = useRef(0)
  const busyRef = useRef(false)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; generation.current += 1 }
  }, [])

  function currentCompany() {
    if (getEmpresaId() !== company.current) {
      throw new Error('A empresa ativa mudou. Feche e reabra a importação para gerar uma nova prévia.')
    }
  }

  async function analyze(selected: File, options: ImportConfig = initialConfig) {
    if (busyRef.current) return
    const version = ++generation.current
    setFile(selected); setConfig(options); setPreview(null); setReport(null); setTable(null); setError('')
    const extension = selected.name.split('.').pop()?.toLowerCase()
    const limit = extension === 'zip' ? 10 * 1024 * 1024 : 5 * 1024 * 1024
    if (!['zip', 'xlsx', 'csv'].includes(extension ?? '') || selected.size < 1 || selected.size > limit) {
      setFile(null)
      setError('Selecione um ZIP GestãoClick de até 10 MB ou um arquivo XLSX/CSV de até 5 MB, com conteúdo.')
      return
    }
    busyRef.current = true; setBusy(true); onBusyChange?.(true)
    try {
      currentCompany()
      const inspected = await inspectClientImport(selected, options)
      currentCompany()
      if (!mounted.current || version !== generation.current) return
      if (!inspected.configuracao_detectada) {
        throw new Error('A API não retornou a identificação das colunas. Atualize o backend e analise o arquivo novamente.')
      }
      const detected: ImportConfig = {
        ...inspected.configuracao_detectada,
        complementar_vazios: false, ignorar_inconsistencias: true,
      }
      setConfig(detected); setTable(inspected)
      if ((inspected.campos_obrigatorios_pendentes?.length ?? 0) > 0 || detected.mapeamento.nome == null) return
      const result = await previewClientImport(selected, detected)
      currentCompany()
      if (!mounted.current || version !== generation.current) return
      if ((result.complementar ?? 0) !== 0) {
        throw new Error('A prévia propôs alterar clientes existentes. Este fluxo permite somente novos clientes; gere outra prévia.')
      }
      setPreview(result)
    } catch (err) {
      if (mounted.current && version === generation.current) {
        setPreview(null)
        setError(err instanceof Error ? err.message : 'Não foi possível analisar o arquivo.')
      }
    } finally {
      busyRef.current = false
      if (mounted.current) { setBusy(false); onBusyChange?.(false) }
    }
  }

  async function confirm() {
    if (!file || !preview || preview.inserir < 1 || (preview.complementar ?? 0) !== 0 || busyRef.current) return
    const version = generation.current
    busyRef.current = true; setBusy(true); onBusyChange?.(true); setError('')
    try {
      currentCompany()
      const result = await confirmClientImport(file, config, preview.previa_hash)
      currentCompany()
      if (!mounted.current || version !== generation.current) return
      setReport(result); setPreview(null)
      if (result.concluido) await onComplete()
    } catch (err) {
      if (mounted.current && version === generation.current) {
        setPreview(null)
        setError(err instanceof Error ? err.message : 'Não foi possível concluir a importação.')
      }
    } finally {
      busyRef.current = false
      if (mounted.current) { setBusy(false); onBusyChange?.(false) }
    }
  }

  function downloadReport() {
    const result = report ?? preview
    if (!result) return
    const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], { type: 'application/json;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url; link.download = report ? 'relatorio-importacao-clientes.json' : 'previa-importacao-clientes.json'
    link.click(); URL.revokeObjectURL(url)
  }

  const result = report ?? preview
  const rows = result?.linhas ?? []
  const pending = rows.filter(row => ['erro', 'revisar', 'nao_importado'].includes(row.status)).length
  const needsName = Boolean(table && !preview && !report &&
    ((table.campos_obrigatorios_pendentes?.includes('nome') ?? false) || config.mapeamento.nome == null))

  return <section className="cliente-import" aria-labelledby="cliente-import-title" aria-busy={busy}>
    <div className="cliente-import-heading"><div>
      <h2 className="commercial-title" id="cliente-import-title">Importar clientes</h2>
      <p>Selecione o arquivo. As colunas serão identificadas e a prévia será preparada automaticamente.</p>
    </div><button type="button" className="cad-secondary" aria-label="Fechar importação" disabled={busy}
      onClick={() => { generation.current += 1; onClose() }}><X size={18} /></button></div>

    <button type="button" className="cad-secondary" disabled={busy} onClick={async () => {
      if (busyRef.current) return
      busyRef.current = true; setBusy(true); onBusyChange?.(true); setError('')
      try { currentCompany(); await downloadCadastroModel('clientes', company.current) }
      catch (err) { setError(err instanceof Error ? err.message : 'Não foi possível baixar o modelo.') }
      finally { busyRef.current = false; if (mounted.current) { setBusy(false); onBusyChange?.(false) } }
    }}><Download size={17}/> Baixar planilha modelo</button>
    <fieldset className="cliente-import-options" disabled={busy}>
      <legend>Arquivo de clientes</legend>
      <label className="cliente-import-file">Planilha Smart-tec, XLSX/CSV ou backup ZIP GestãoClick
        <input type="file" accept=".zip,.xlsx,.csv" onChange={event => {
          const selected = event.target.files?.[0]
          if (selected) void analyze(selected)
        }} />
      </label>
      <p>ZIP GestãoClick: até 10 MB. XLSX ou CSV: até 5 MB. A análise não grava cadastros.</p>
    </fieldset>

    {needsName && !busy && <fieldset className="cliente-import-options">
      <legend>Confirme apenas o campo obrigatório</legend>
      <p>Não foi possível identificar com segurança a coluna do nome do cliente. As outras colunas reconhecidas serão mantidas.</p>
      <label>Nome do cliente *<select value="" onChange={event => {
        if (file && event.target.value !== '') {
          const index = Number(event.target.value)
          const mapping = Object.fromEntries(Object.entries(config.mapeamento).filter(([, value]) => value !== index))
          void analyze(file, { ...config, mapeamento: { ...mapping, nome: index } })
        }
      }}><option value="">Selecione a coluna que contém o nome</option>
        {table?.colunas.map((name, index) => <option key={index} value={index}>
          {name}{table.amostra[0]?.[index] ? ` — ${table.amostra[0][index].slice(0, 80)}` : ''}
        </option>)}</select></label>
    </fieldset>}

    {!busy && table && (table.avisos_identificacao?.length ?? 0) > 0 &&
      <div className="cliente-import-summary" role="status">{table.avisos_identificacao?.map((message, index) => <p key={index}>{message}</p>)}</div>}

    {preview && <div className="cliente-import-summary">
      <h3 className="commercial-title">Confira a prévia</h3>
      <p><strong>{preview.inserir} cliente(s) novo(s) válido(s)</strong> para importar · {preview.ignorados} existente(s) ou duplicado(s) preservado(s) · {pending} registro(s) pendente(s), que não serão importados.</p>
      <p>Somente novos clientes válidos serão inseridos. Clientes existentes, seus IDs e vínculos com orçamentos serão preservados.</p>
      {preview.inserir === 0 && <p role="status">Nenhum cliente novo apto para importar. Confira os detalhes dos registros preservados e pendentes.</p>}
      <button type="button" className="primary-button" disabled={busy || preview.inserir === 0}
        onClick={() => void confirm()}><Upload size={16} />{`Confirmar importação de ${preview.inserir} cliente(s) novo(s) válido(s)`}</button>
    </div>}

    {report && <div className="cliente-import-summary" role={report.concluido ? 'status' : 'alert'}>
      <h3 className="commercial-title">Resultado da importação</h3><p>{report.mensagem}</p>
      <p>{report.inseridos} importado(s) · {report.ignorados} preservado(s)/duplicado(s) · {report.nao_importados} não importado(s) · {report.erros} com erro.</p>
    </div>}

    {result && <details className="cliente-import-summary">
      <summary>Detalhes da prévia e dos registros pendentes</summary>
      {(result.ocorrencias ?? []).map((message, index) => <p key={index}>{message}</p>)}
      <p>Exibindo até 10 registros. O relatório completo mantém todas as linhas e os motivos de cada decisão.</p>
      <div className="cliente-import-scroll"><table className="cad-table">
        <caption>{report ? 'Resultado por cliente' : 'Amostra dos clientes identificados'}</caption>
        <thead><tr><th>Nome</th><th>CPF / CNPJ</th><th>Contato</th><th>Situação</th><th>Motivo</th></tr></thead>
        <tbody>{rows.slice(0, 10).map(row => <tr key={row.linha}>
          <td>{commercialDisplayText(row.dados.nome ?? '') || '—'}</td><td>{row.dados.documento || '—'}</td>
          <td>{[row.dados.email, row.dados.telefone_comercial, row.dados.telefone_celular].filter(Boolean).join(' · ') || '—'}</td>
          <td>{statusNames[row.status]}{row.cliente_existente_id != null && <small>ID ERP preservado: {row.cliente_existente_id}</small>}</td>
          <td>{[...(row.conflitos ?? []), ...row.motivos, ...row.avisos].join(' ') || 'Validado'}</td>
        </tr>)}</tbody>
      </table></div>
      <button type="button" className="cad-secondary" onClick={downloadReport}><Download size={16} /> Baixar relatório completo</button>
    </details>}
    {busy && <p role="status">{preview ? 'Confirmando a importação…' : 'Identificando colunas e conferindo os clientes…'}</p>}
    {error && <div className="cad-error" role="alert"><p>{error}</p>
      {file && !busy && !needsName && <button type="button" className="cad-secondary"
        onClick={() => void analyze(file, config)}>Analisar novamente</button>}
    </div>}
  </section>
}
