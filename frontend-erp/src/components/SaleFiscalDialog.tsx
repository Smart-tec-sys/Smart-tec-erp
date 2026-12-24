import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { fiscalDocumentLabels, prepareSaleFiscal, type FiscalDocumentType, type FiscalPreparation } from '../services/fiscal'
import { formatCurrency } from '../types/budget'
import { FiscalInfrastructurePanel } from './FiscalInfrastructurePanel'
import { FiscalNfseReview } from './FiscalNfseReview'
import { prepareNfse, type NfsePreparation } from '../services/fiscalNfse'
import './rowActionsMenu.css'
import './saleFiscal.css'

export function SaleFiscalDialog({ saleId, type, onClose }: {
  saleId: number; type: FiscalDocumentType; onClose: () => void
}) {
  const [preparation, setPreparation] = useState<FiscalPreparation | null>(null)
  const [nfse, setNfse] = useState<NfsePreparation | null>(null)
  const [error, setError] = useState('')
  const dialog = useRef<HTMLElement>(null)
  useEffect(() => {
    let cancelled = false
    const previous = document.activeElement as HTMLElement | null
    dialog.current?.querySelector<HTMLButtonElement>('button')?.focus()
    const loading = type === 'NFSE'
      ? prepareNfse(saleId).then(data => { if (!cancelled) setNfse(data) })
      : prepareSaleFiscal(saleId, type).then(data => { if (!cancelled) setPreparation(data) })
    loading.catch(err => { if (!cancelled) setError(err instanceof Error ? err.message : String(err)) })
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
  const saleNumber = (nfse?.preparacao ?? preparation)?.numero_venda
  return createPortal(<div className="modal-overlay"><section ref={dialog} tabIndex={-1}
    className="budget-preview sale-fiscal-dialog" role="dialog" aria-modal="true" aria-labelledby="sale-fiscal-title">
    <header className="sale-fiscal-header">
      <div><h2 id="sale-fiscal-title">{type === 'NFE' ? 'Emitir NF-e' : type === 'NFSE' ? 'Preparar NFS-e' : fiscalDocumentLabels[type]}</h2>
        <p>{saleNumber ? `Venda ${saleNumber}` : `Venda #${saleId}`}</p></div>
      <button type="button" className="secondary-button" onClick={onClose}>Fechar</button>
    </header>
    {error ? <p className="api-message error" role="alert">{error}</p> : nfse ? <FiscalNfseReview key={nfse.preparacao.referencia_preparacao} initial={nfse} /> : preparation ? <>
      <div className="sale-fiscal-overview">
        <div><span>Valor comercial</span><strong>{money(preparation.total_comercial_venda)}</strong></div>
      </div>
      <FiscalInfrastructurePanel key={`${saleId}-${type}-${preparation.empresa_id}`} saleId={saleId} type={type} preparation={preparation} />
      <details className="sale-fiscal-disclosure">
        <summary>Análise inicial da venda</summary>
        <p>Itens selecionados: {money(preparation.total_comercial_itens_selecionados)}. A análise inicial não representa uma NF-e emitida.</p>
        <ul>{preparation.itens.map(item => <li key={item.item_id}>
          {item.descricao || 'Sem descrição'} · {item.quantidade ?? '—'} {item.unidade || '—'} · {money(item.subtotal_comercial)}
          {item.tipo_item === 'PRODUTO' && <> · NCM {item.ncm || 'não informado'} · CEST {item.cest || 'não informado'} · Origem {item.origem || 'não informada'}</>}
        </li>)}</ul>
        {preparation.itens_fora_escopo.length > 0 && <p>Itens fora do escopo inicial: {preparation.itens_fora_escopo.map(id => `#${id}`).join(', ')}.</p>}
        <h4>Pendências da análise inicial</h4>
        <ul>{preparation.pendencias.map((item, index) => <li key={`${item.codigo}-${item.campo}-${index}`}>{item.mensagem}</li>)}</ul>
        <h4>Limites da análise inicial</h4>
        <ul>{preparation.limites.map(limite => <li key={limite}>{limite}</li>)}</ul>
        <p>Referência de análise: <code>{preparation.referencia_preparacao}</code>. Não é chave de acesso fiscal nem protocolo.</p>
      </details>
    </> : <p role="status">Consultando venda e cadastros da empresa...</p>}
  </section></div>, document.body)
}

