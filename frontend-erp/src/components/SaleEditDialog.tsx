import { commercialDisplayText } from '../utils/commercialDisplay'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { getOrder, getClients, getFuncionariosCadastro, getCommercialPartners, getRepresentatives, updateOrder, type ApiOrder, type ApiOrderItem, type OrderUpdate, type OrderServiceEdit } from '../services/api'

type Props = { order: ApiOrder; onClose: () => void; onSaved: (order: ApiOrder) => void }
const links = ['cliente_id', 'vendedor_id', 'parceiro_id', 'representante_id'] as const
const labels = ['Cliente', 'Vendedor Smart-tec', 'Revenda', 'Representante']
const finalFields = ['cliente_final_nome', 'cliente_final_documento', 'cliente_final_telefone', 'cliente_final_email', 'cliente_final_endereco'] as const
const finalLabels = ['Cliente final', 'CPF/CNPJ', 'Telefone', 'E-mail', 'Endereço']
const strings = ['status', 'perfil_comercial', 'data_venda', 'prazo_entrega', 'canal_venda', 'observacao', 'observacao_interna'] as const
const stringLabels = ['Situação', 'Perfil comercial', 'Data da venda', 'Prazo de entrega', 'Canal de venda', 'Observações', 'Observação interna']
type ServiceRow = { key: number; id?: number; servicoId?: number | null; descricao: string; observacao: string; unidade: string; quantidade: string; preco: string; desconto: string }
const editableService = (item: ApiOrderItem) => item.tipo_item === 'SERVICO' && !item.produto_id && !item.dados_tecnicos?.troca_tecido && item.dados_tecnicos?.tipo_fornecimento !== 'SUBSTITUICAO_TECIDO'
const serviceRow = (item: ApiOrderItem): ServiceRow => ({
  key: item.id, id: item.id, servicoId: item.servico_id, descricao: item.descricao || '', observacao: item.observacao_item || '',
  unidade: item.unidade || 'UN', quantidade: String(item.quantidade), preco: String(item.preco_unitario), desconto: String(item.desconto ?? 0),
})
const numberValue = (value: string) => value.trim() === '' ? NaN : Number(value.replace(',', '.'))
export function SaleEditDialog({ order, onClose, onSaved }: Props) {
  const [original, setOriginal] = useState<ApiOrder | null>(null)
  const [saleType, setSaleType] = useState<'DIRETA' | 'PARCEIRO'>('DIRETA')
  const [draft, setDraft] = useState<OrderUpdate>({})
  const [names, setNames] = useState<{ id: number; nome?: unknown }[][]>([[], [], [], []])
  const [available, setAvailable] = useState<boolean[]>([false, false, false, false])
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)
  const [serviceRows, setServiceRows] = useState<ServiceRow[]>([])
  const nextServiceKey = useRef(-1)
  const panel = useRef<HTMLElement>(null)
  useEffect(() => {
    let cancelled = false
    const previous = document.activeElement as HTMLElement | null
    panel.current?.querySelector<HTMLButtonElement>('button')?.focus()
    void Promise.all([getOrder(order.id), Promise.allSettled([getClients(), getFuncionariosCadastro(), getCommercialPartners(), getRepresentatives()])]).then(([sale, lists]) => {
      if (cancelled) return
      setOriginal(sale)
      setServiceRows((sale.itens || []).filter(editableService).map(serviceRow))
      setSaleType(sale.parceiro_id != null ? 'PARCEIRO' : 'DIRETA')
      const fields: OrderUpdate = {}
      links.forEach(key => { fields[key] = sale[key] ?? null })
      strings.forEach(key => { if (key === 'status' || key === 'perfil_comercial') fields[key] = sale[key] ?? ''; else fields[key] = sale[key] ?? null })
      finalFields.forEach(key => { fields[key] = sale[key] ?? null })
      setDraft(fields)
      setNames(lists.map(result => result.status === 'fulfilled' ? result.value : []))
      setAvailable(lists.map(result => result.status === 'fulfilled'))
    }).catch(err => { if (!cancelled) setError(err instanceof Error ? err.message : String(err)) })
    return () => { cancelled = true; previous?.focus() }
  }, [order.id])
  const canEditServices = !!original && ['ABERTO', 'EM_ABERTO'].includes(String(original.status || '').toUpperCase()) && !original.producao_aprovado_em && !original.producao_liberado_em
  function addService() {
    setServiceRows(rows => [...rows, { key: nextServiceKey.current--, descricao: '', observacao: '', unidade: 'UN', quantidade: '1', preco: '0', desconto: '0' }])
  }
  function updateService(key: number, field: keyof Pick<ServiceRow, 'descricao' | 'observacao' | 'unidade' | 'quantidade' | 'preco' | 'desconto'>, value: string) {
    setServiceRows(rows => rows.map(row => row.key === key ? { ...row, [field]: value } : row))
  }
  async function save() {
    if (!original || savingRef.current) return
    if (draft.cliente_id != null && draft.parceiro_id != null) { setError('Cliente direto e revenda não podem ser informados ao mesmo tempo. Altere o Tipo de venda para corrigir os vínculos.'); return }
    if (saleType === 'DIRETA' && draft.cliente_id == null) { setError('Venda direta exige cliente.'); return }
    if (saleType === 'PARCEIRO' && draft.parceiro_id == null) { setError('Selecione a revenda.'); return }
    setError('')
    const changes: OrderUpdate = {}
    links.forEach(key => { if (draft[key] !== (original[key] ?? null)) changes[key] = draft[key] })
    strings.forEach(key => { if (draft[key] !== (original[key] ?? null)) { if (key === 'status' || key === 'perfil_comercial') changes[key] = draft[key] ?? ''; else changes[key] = draft[key] } })
    finalFields.forEach(key => { if (draft[key] !== (original[key] ?? null)) changes[key] = draft[key] })
    const originalServices = (original.itens || []).filter(editableService)
    const serviceChanges: OrderServiceEdit[] = []
    for (const old of originalServices) {
      if (!serviceRows.some(row => row.id === old.id)) serviceChanges.push({ id: old.id, excluir: true })
    }
    for (const row of serviceRows) {
      const old = originalServices.find(item => item.id === row.id)
      const quantity = numberValue(row.quantidade), price = numberValue(row.preco), discount = numberValue(row.desconto)
      const changed = !old || row.descricao !== (old.descricao || '') || row.observacao !== (old.observacao_item || '') ||
        row.unidade !== (old.unidade || 'UN') || quantity !== Number(old.quantidade) ||
        price !== Number(old.preco_unitario) || discount !== Number(old.desconto ?? 0)
      if (!changed) continue
      if (!row.descricao.trim() || !row.unidade.trim() || !Number.isFinite(quantity) || quantity <= 0 ||
        !Number.isFinite(price) || price < 0 || !Number.isFinite(discount) || discount < 0) {
        setError('Revise a descrição, a unidade, a quantidade, o preço e o desconto dos serviços.'); return
      }
      if (discount > Math.round(quantity * price * 100 + 1e-8) / 100) {
        setError('O desconto do serviço não pode ser maior que o valor do item.'); return
      }
      serviceChanges.push({ id: row.id, descricao: row.descricao.trim(), observacao_item: row.observacao.trim() || null,
        unidade: row.unidade.trim(), quantidade: quantity, preco_unitario: price, desconto: discount })
    }
    if (serviceChanges.length) {
      if (!canEditServices) { setError('A venda não permite alterações nos serviços.'); return }
      if (Object.keys(changes).length) { setError('Salve separadamente as alterações cadastrais e os serviços.'); return }
      if (!serviceRows.length && (original.itens || []).every(editableService)) { setError('Mantenha pelo menos um item na venda.'); return }
      changes.servicos_edicao = { atualizado_em: original.atualizado_em ?? null, itens: serviceChanges }
    }
    savingRef.current = true; setSaving(true)
    try { onSaved(await updateOrder(order.id, changes)) }
    catch (err) { setError(err instanceof Error ? err.message : String(err)) }
    finally { savingRef.current = false; setSaving(false) }
  }
  return createPortal(<div className="modal-overlay"><section ref={panel} className="budget-preview" role="dialog" aria-modal="true" aria-labelledby="sale-edit-title" onKeyDown={event => {
    if (event.key === 'Escape' && !saving) onClose()
    if (event.key === 'Tab') {
      const controls = Array.from(panel.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled)') || [])
      if (event.shiftKey && document.activeElement === controls[0]) { event.preventDefault(); controls.at(-1)?.focus() }
      else if (!event.shiftKey && document.activeElement === controls.at(-1)) { event.preventDefault(); controls[0]?.focus() }
    }
  }}>
    <header><h2 id="sale-edit-title">{commercialDisplayText(`Editar venda ${order.numero || `#${order.id}`}`, [order.numero || ''])}</h2><button type="button" className="secondary-button" disabled={saving} onClick={onClose}>Cancelar</button></header>
    <p>Edite os serviços ou os dados da venda. O número e o orçamento de origem são preservados.</p>
    {error && <div className="api-message error" role="alert">{error}</div>}
    {!original ? <p>Carregando venda...</p> : <form onSubmit={event => { event.preventDefault(); void save() }}>
      <section aria-label="Serviços da venda">
        <h3>Serviços da venda</h3>
        {!canEditServices && <p>Os serviços só podem ser alterados em vendas em aberto, sem produção autorizada.</p>}
        {canEditServices && <p>Adicione, remova ou altere serviços. O total e o pagamento à vista serão atualizados ao salvar, quando aplicável.</p>}
        {serviceRows.map((row, index) => <div key={row.key} className="panel" style={{ padding: 12, marginBottom: 12 }}>
          <header><strong>{row.descricao || `Novo serviço ${index + 1}`}</strong>
            {canEditServices && <button type="button" className="secondary-button" disabled={saving} onClick={() => setServiceRows(rows => rows.filter(item => item.key !== row.key))}>Remover serviço</button>}
          </header>
          <div className="form-grid general-grid">
            <label className="field"><span>Serviço</span><input required disabled={saving || !canEditServices} value={row.descricao} onChange={event => updateService(row.key, 'descricao', event.target.value)} /></label>
            <label className="field"><span>Detalhe</span><input disabled={saving || !canEditServices} value={row.observacao} onChange={event => updateService(row.key, 'observacao', event.target.value)} /></label>
            <label className="field"><span>Quantidade</span><input required inputMode="decimal" disabled={saving || !canEditServices} value={row.quantidade} onChange={event => updateService(row.key, 'quantidade', event.target.value)} /></label>
            <label className="field"><span>Unidade</span><input required disabled={saving || !canEditServices || row.servicoId != null} value={row.unidade} onChange={event => updateService(row.key, 'unidade', event.target.value)} /></label>
            <label className="field"><span>Valor unitário (R$)</span><input required inputMode="decimal" disabled={saving || !canEditServices} value={row.preco} onChange={event => updateService(row.key, 'preco', event.target.value)} /></label>
            <label className="field"><span>Desconto (R$)</span><input required inputMode="decimal" disabled={saving || !canEditServices} value={row.desconto} onChange={event => updateService(row.key, 'desconto', event.target.value)} /></label>
          </div>
        </div>)}
        {canEditServices && <button type="button" className="secondary-button" disabled={saving} onClick={addService}>+ Adicionar serviço</button>}
        {(original.itens || []).filter(item => !editableService(item)).length > 0 && <p>Produtos e serviços técnicos existentes são preservados nesta edição.</p>}
      </section>
      <details style={{ margin: '16px 0' }}>
        <summary>Dados da venda</summary>
      <div className="form-grid general-grid">
        <label className="field"><span>Tipo de venda</span><select disabled={saving} value={saleType} onChange={event => {
          const type = event.target.value === 'PARCEIRO' ? 'PARCEIRO' : 'DIRETA'
          setSaleType(type)
          setDraft(current => {
            const next = { ...current }
            if (type === 'PARCEIRO') next.cliente_id = null
            else { next.parceiro_id = null; finalFields.forEach(key => { next[key] = null }) }
            return next
          })
        }}><option value="DIRETA">Venda direta</option><option value="PARCEIRO">Venda por revenda</option></select></label>
        {links.map((key, index) => (key === 'cliente_id' && saleType === 'PARCEIRO') || (key === 'parceiro_id' && saleType === 'DIRETA') ? null : <label className="field" key={key}><span>{labels[index]}</span><select required={key === 'cliente_id' || key === 'parceiro_id'} disabled={saving || !available[index]} value={draft[key] ?? ''} onChange={event => setDraft(current => ({ ...current, [key]: event.target.value ? Number(event.target.value) : null }))}>
          <option value="">—</option>
          {draft[key] != null && !names[index].some(item => item.id === draft[key]) && <option value={draft[key]!}>{labels[index]} #{draft[key]}</option>}
          {names[index].map(item => <option key={item.id} value={item.id}>{commercialDisplayText(typeof item.nome === 'string' ? item.nome : `${labels[index]} #${item.id}`)}</option>)}
        </select>{!available[index] && <small>Lista indisponível; vínculo preservado.</small>}</label>)}
        {saleType === 'PARCEIRO' && finalFields.map((key, index) => <label className="field" key={key}><span>{finalLabels[index]}</span><input className={(key === 'cliente_final_nome' || key === 'cliente_final_endereco') && commercialDisplayText(draft[key] ?? '') === (draft[key] ?? '').toLocaleUpperCase('pt-BR') ? (key === 'cliente_final_nome' ? 'commercial-name' : 'commercial-address') : undefined} disabled={saving} type={key === 'cliente_final_email' ? 'email' : 'text'} value={draft[key] ?? ''} onChange={event => setDraft(current => ({ ...current, [key]: event.target.value || null }))} /></label>)}
        {strings.map((key, index) => <label className="field" key={key}><span>{stringLabels[index]}</span>
          {key === 'status' || key === 'perfil_comercial' ? <select disabled={saving} value={draft[key] ?? ''} onChange={event => setDraft(current => ({ ...current, [key]: event.target.value }))}>
            {!['ABERTO', 'APROVADO', 'CONCLUIDO', 'CANCELADO', 'FATURADO', 'VAREJO', 'DECORADOR', 'CONSUMIDOR_FINAL'].includes(draft[key] || '') && <option value={draft[key] ?? ''}>{draft[key] || '—'}</option>}
            {(key === 'status' ? ['ABERTO', 'APROVADO', 'CONCLUIDO', 'CANCELADO', 'FATURADO'] : ['VAREJO', 'DECORADOR', 'CONSUMIDOR_FINAL']).map(value => <option key={value} value={value}>{value.replaceAll('_', ' ')}</option>)}
          </select> : key.startsWith('observacao') ? <textarea disabled={saving} value={draft[key] ?? ''} onChange={event => setDraft(current => ({ ...current, [key]: event.target.value || null }))} /> : <input disabled={saving} type={key === 'data_venda' || key === 'prazo_entrega' ? 'date' : 'text'} value={draft[key] ?? ''} onChange={event => setDraft(current => ({ ...current, [key]: event.target.value || null }))} />}
        </label>)}
      </div></details><button type="submit" className="primary-button" disabled={saving}>{saving ? 'Salvando...' : 'Salvar venda'}</button>
    </form>}
  </section></div>, document.body)
}
