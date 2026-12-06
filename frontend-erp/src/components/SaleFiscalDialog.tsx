import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { fiscalDocumentLabels, prepareSaleFiscal, type FiscalDocumentType, type FiscalPreparation } from '../services/fiscal'
import { formatCurrency } from '../types/budget'
import { FiscalInfrastructurePanel } from './FiscalInfrastructurePanel'
import './rowActionsMenu.css'

export function SaleFiscalDialog({ saleId, type, onClose }: {
  saleId: number; type: FiscalDocumentType; onClose: () => void
}) {
  const [preparation, setPreparation] = useState<FiscalPreparation | null>(null)
  const [error, setError] = useState('')
  const dialog = useRef<HTMLElement>(null)
  useEffect(() => {
    let cancelled = false
    const previous = document.activeElement as HTMLElement | null
    dialog.current?.querySelector<HTMLButtonElement>('button')?.focus()
    prepareSaleFiscal(saleId, type).then(data => { if (!cancelled) setPreparation(data) })
      .catch(err => { if (!cancelled) setError(err instanceof Error ? err.message : String(err)) })
    function keys(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
      if (event.key === 'Tab') {
        const controls = dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), summary')
        const visible = Array.from(controls ?? []).filter(el => el.getClientRects().length > 0)
        const first = visible[0], last = visible[visible.length - 1]
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus() }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
      }
    }
    document.addEventListener('keydown', keys)
    return () => { cancelled = true; document.removeEventListener('keydown', keys); previous?.focus() }
  }, [saleId, type, onClose])
  const money = (value: string | null) => value === null ? 'Não informado' : formatCurrency(Number(value))
  return createPortal(<div className="modal-overlay"><section ref={dialog} tabIndex={-1}
    className="budget-preview" role="dialog" aria-modal="true" aria-labelledby="sale-fiscal-title">
    <header><h2 id="sale-fiscal-title">Preparar {fiscalDocumentLabels[type]}</h2>
      <button type="button" className="secondary-button" onClick={onClose}>Fechar</button></header>
    <p role="status">Somente análise cadastral. Nenhuma nota foi salva, transmitida ou autorizada. Nenhum número foi reservado.</p>
    {error ? <p className="api-message error" role="alert">{error}</p> : preparation ? <>
      <h3>Venda {preparation.numero_venda || `#${saleId}`} · Empresa #{preparation.empresa_id}</h3>
      <p>Ambiente configurado: {preparation.ambiente_configurado || 'Não configurado'}.
        Transmissão indisponível nesta etapa.</p>
      <p>Valor comercial da venda: {money(preparation.total_comercial_venda)}.
        Itens selecionados: {money(preparation.total_comercial_itens_selecionados)}.
        Estes valores não são totais de uma nota fiscal.</p>
      <h3>Itens para análise ({preparation.itens.length})</h3>
      <ul>{preparation.itens.map(item => <li key={item.item_id}>
        #{item.item_id} · {item.descricao || 'Sem descrição'} · {item.quantidade ?? '—'} {item.unidade || '—'}
        {' · '}{money(item.subtotal_comercial)}
        {item.tipo_item === 'PRODUTO' && <> · NCM {item.ncm || 'não informado'} · CEST {item.cest || 'não informado'} · Origem {item.origem || 'não informada'}</>}
      </li>)}</ul>
      {preparation.itens_fora_escopo.length > 0 && <p role="alert">
        Itens fora do escopo desta modalidade: {preparation.itens_fora_escopo.map(id => `#${id}`).join(', ')}.
        A separação da operação exige revisão fiscal; nenhum item foi removido da venda.
      </p>}
      <h3>Pendências para revisão ({preparation.pendencias.length})</h3>
      <ul>{preparation.pendencias.map((item, index) => <li key={`${item.codigo}-${item.campo}-${index}`}>
        <strong>{item.campo}</strong>: {item.mensagem}
      </li>)}</ul>
      <h3>Limites desta preparação</h3>
      <ul>{preparation.limites.map(limite => <li key={limite}>{limite}</li>)}</ul>
      <p>Referência de análise: <code>{preparation.referencia_preparacao}</code>. Não é chave de acesso fiscal nem protocolo.</p>
      <button type="button" className="secondary-button" disabled title="Integração e homologação fiscal ainda pendentes">Transmitir indisponível</button>
      <FiscalInfrastructurePanel saleId={saleId} type={type} preparation={preparation} />
    </> : <p role="status">Consultando venda e cadastros da empresa...</p>}
  </section></div>, document.body)
}
