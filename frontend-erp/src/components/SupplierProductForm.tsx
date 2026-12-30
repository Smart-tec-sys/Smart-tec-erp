import { useEffect, useRef, useState } from 'react'
import { createSupplierProduct, updateSupplierProduct, getFornecedoresCadastro, type CadastroRecord, type ProdutoFornecedorPayload } from '../services/api'
import { getEmpresaId } from '../services/auth'
import { labelAcionamentoFornecedor, type ApiProduct, type AcionamentoFornecedor } from '../types/budget'

export function SupplierProductForm({ modalidade, product, onCancel, onSaved, onBusy, allowCreateAnother }: {
  modalidade: ProdutoFornecedorPayload['modalidade']; product?: ApiProduct
  onCancel: () => void; onSaved: (produto: ApiProduct, another?: boolean) => void
  onBusy: (busy: boolean) => void; allowCreateAnother?: boolean
}) {
  const [fornecedores, setFornecedores] = useState<CadastroRecord[]>([])
  const oferta = product?.oferta_fornecedor
  const [loading, setLoading] = useState(!product)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [draft, setDraft] = useState({ nome: product?.nome || '', fornecedor_id: oferta ? String(oferta.fornecedor_id) : '',
    tabela: oferta?.tabela_id || '', codigo_fornecedor: product?.codigo_fornecedor || '', codigo_interno: product?.codigo_interno || '',
    preco: String(oferta?.preco_bruto ?? ''), area_minima: String(oferta?.area_minima_m2 ?? ''),
    cores: oferta?.cores?.join(';') || '', descricao: product?.descricao || '' })
  const [acionamento, setAcionamento] = useState<AcionamentoFornecedor | ''>(oferta?.acionamento || '')
  const [situacao, setSituacao] = useState<'Ativo' | 'Inativo'>(product?.situacao?.toLowerCase() === 'inativo' ? 'Inativo' : 'Ativo')
  const company = useRef(getEmpresaId())
  const locked = useRef(false)
  const sobMedida = modalidade === 'FORNECEDOR_SOB_MEDIDA'
  useEffect(() => {
    if (product) return
    let active = true
    getFornecedoresCadastro().then(rows => {
      if (!active) return
      if (getEmpresaId() !== company.current) throw new Error('A empresa ativa mudou. Reabra o cadastro.')
      setFornecedores(rows.filter(r => String(r.situacao).toUpperCase() === 'ATIVO'))
    }).catch(e => { if (active) setError(e instanceof Error ? e.message : 'Não foi possível carregar fornecedores.') })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [])
  const field = (key: keyof typeof draft, label: string, required = false, maxLength = 100) =>
    <label className="modal-field" key={key}>{label}<input required={required} maxLength={maxLength}
      inputMode={key === 'preco' || key === 'area_minima' ? 'decimal' : undefined}
      value={draft[key]} onChange={e => setDraft(d => ({ ...d, [key]: e.target.value }))} /></label>
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (locked.current) return
    const another = (event.nativeEvent as SubmitEvent | undefined)?.submitter?.getAttribute('data-another') === 'true'
    const fornecedor = fornecedores.find(f => String(f.id) === draft.fornecedor_id)
    if (!acionamento && !product) { setError('Selecione o acionamento.'); return }
    if (!product && !fornecedor) { setError('Selecione um fornecedor ativo.'); return }
    if (getEmpresaId() !== company.current) { setError('A empresa ativa mudou. Reabra o cadastro.'); return }
    locked.current = true; setBusy(true); setError(''); onBusy(true)
    try {
      const area_minima = sobMedida ? draft.area_minima : ''
      const result = product ? await updateSupplierProduct(product.id, { nome: draft.nome, preco: draft.preco, area_minima,
        cores: draft.cores, descricao: draft.descricao, situacao, ...(acionamento ? { acionamento } : {}) }, company.current) :
        await createSupplierProduct({ ...draft, fornecedor_id: fornecedor!.id, modalidade, acionamento: acionamento as AcionamentoFornecedor,
          unidade: sobMedida ? 'M2' : 'UN', area_minima }, company.current)
      if (getEmpresaId() !== company.current) throw new Error('A empresa ativa mudou. Consulte o cadastro na empresa original.')
      onSaved(result, another)
    } catch (e) { setError(e instanceof Error ? e.message : 'Não foi possível confirmar o cadastro.') }
    finally { locked.current = false; setBusy(false); onBusy(false) }
  }
  return <form onSubmit={submit} aria-busy={busy}>
    <fieldset disabled={busy || loading} style={{ border: 0, margin: 0, padding: 0 }}>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 16 }}>
        {field('nome', 'Nome comercial na tabela', true, 255)}
        {product ? <><label className="modal-field">Fornecedor<input readOnly value={oferta?.fornecedor_nome || ''}/></label><label className="modal-field">Tabela<input readOnly value={draft.tabela}/></label><label className="modal-field">Código no fornecedor<input readOnly value={draft.codigo_fornecedor}/></label><label className="modal-field">Situação<select value={situacao} onChange={e => setSituacao(e.target.value as typeof situacao)}><option>Ativo</option><option>Inativo</option></select></label></> : <>
        <label className="modal-field">Fornecedor<select required value={draft.fornecedor_id} onChange={e => setDraft(d => ({ ...d, fornecedor_id: e.target.value }))}>
          <option value="">Selecione</option>{fornecedores.map(f => <option key={f.id} value={f.id}>{String(f.nome)}{f.documento ? ` — ${f.documento}` : ''}</option>)}
        </select></label>
        {field('tabela', 'Tabela do fornecedor', true)}
        {field('codigo_fornecedor', 'Código na tabela (SKU)', true)}
        {field('codigo_interno', 'Código interno (opcional)')}</>}
        <label className="modal-field">Acionamento<select required={!product} value={acionamento} disabled={Boolean(oferta?.acionamento)} onChange={e => setAcionamento(e.target.value as AcionamentoFornecedor | '')}>
          <option value="">{product ? 'Não informado' : 'Selecione'}</option>
          {(['MANUAL','MOTORIZADA','NAO_SE_APLICA'] as const).map(a => <option key={a} value={a}>{labelAcionamentoFornecedor(a)}</option>)}
        </select></label>
        {field('preco', `Preço bruto da tabela (R$ / ${sobMedida ? 'm²' : 'unidade'})`, true, 30)}
        {sobMedida && field('area_minima', 'Área mínima da tabela por peça (m²)', true, 30)}
        {field('cores', 'Cores separadas por ; (opcional)', false, 4000)}
        <label className="modal-field">Descrição<textarea maxLength={4000} value={draft.descricao} onChange={e => setDraft(d => ({ ...d, descricao: e.target.value }))} /></label>
      </div>
      <p>{acionamento === 'MOTORIZADA' ? 'Informe o preço completo da versão motorizada, incluindo o motor fornecido. O ERP não adicionará outro motor.' : 'O orçamento usa a tabela do fornecedor, sem calcular componentes de fabricação.'}</p>
      {!product && !loading && !fornecedores.length && <p role="status">Cadastre um fornecedor ativo antes de criar produtos comprados.</p>}
      {error && <p role="alert" className="modal-error">{error}</p>}
      <div className="modal-actions">
        <button type="button" className="secondary-button" onClick={onCancel}>Cancelar</button>
        {allowCreateAnother && <button type="submit" data-another="true" className="secondary-button" disabled={!fornecedores.length}>Salvar e cadastrar outro</button>}
        <button type="submit" className="primary-button" disabled={!product && !fornecedores.length}>{busy ? 'Salvando…' : product ? 'Salvar alterações' : 'Salvar produto'}</button>
      </div>
    </fieldset>
  </form>
}
