import { moneyToCents } from '../utils/commercialDecimal'
import { useEffect, useMemo, useState } from 'react'
import { listFinanceRecords, type FinanceRecord } from '../services/api'
import { formatCurrency, type ApiBudget, type BudgetPaymentInstallment, type PaymentMode } from '../types/budget'
import { addCivilDays } from '../utils/civilDate'
import { ZeroNumberInput } from './ZeroNumberInput'

export type BudgetPaymentState = {
  mode: PaymentMode | ''
  count: number
  intervalDays: number
  firstDueDate: string
  defaultPaymentMethodId: number
  saldoPaymentMethodId?: number
  saldoDueDate?: string
  installments: BudgetPaymentInstallment[]
}

const cents = moneyToCents

export function BudgetPaymentSection({ total, value, onChange, alternative, onAlternativeChange }: {
  total: number
  value: BudgetPaymentState
  onChange: (value: BudgetPaymentState) => void
  alternative?: NonNullable<ApiBudget['pagamento_alternativo']> | null
  onAlternativeChange?: (value: NonNullable<ApiBudget['pagamento_alternativo']> | null) => void
}) {
  const [methods, setMethods] = useState<FinanceRecord[]>([])
  const [loadError, setLoadError] = useState('')

  useEffect(() => {
    void listFinanceRecords('formas-pagamento')
      .then(rows => setMethods(rows.filter(row => row.ativo && ['RECEBER', 'AMBOS'].includes(row.disponivel_para || 'AMBOS'))))
      .catch(error => setLoadError(error instanceof Error ? error.message : String(error)))
  }, [])

  const totalCents = cents(total)
  const installmentsCents = value.installments.reduce((sum, installment) => sum + cents(installment.valor), 0)
  const difference = (totalCents - installmentsCents) / 100
  const consistent = value.mode === '' || (value.installments.length > 0 && cents(difference) === 0)
  const expectedCount = value.mode === 'AVISTA' ? 1 : value.mode === 'ENTRADA_SALDO' ? 2 : Math.max(2, value.count)

  const mixed = value.mode === 'ENTRADA_SALDO'
  const saldoDate = value.saldoDueDate || (value.firstDueDate ? addCivilDays(value.firstDueDate, value.intervalDays) : '')
  const saldoMethod = value.saldoPaymentMethodId ?? value.defaultPaymentMethodId
  const canGenerate = Boolean(value.mode && value.firstDueDate && value.defaultPaymentMethodId && totalCents >= expectedCount &&
    (!mixed || (saldoMethod && saldoDate >= value.firstDueDate)))

  const generate = () => {
    if (!canGenerate) return
    const count = expectedCount
    const base = Math.floor(totalCents / count)
    const generated = Array.from({ length: count }, (_, index): BudgetPaymentInstallment => ({
      numero: index + 1,
      tipo: value.mode === 'ENTRADA_SALDO' ? (index === 0 ? 'ENTRADA' : 'SALDO') : 'PARCELA',
      valor: (index === count - 1 ? totalCents - base * (count - 1) : base) / 100,
      vencimento: mixed && index === 1 ? saldoDate : addCivilDays(value.firstDueDate, index * value.intervalDays),
      forma_pagamento_id: mixed && index === 1 ? saldoMethod : value.defaultPaymentMethodId,
    }))
    onChange({ ...value, count, installments: generated, ...(mixed ? { intervalDays: Math.min(365, Math.round((Date.parse(saldoDate) - Date.parse(value.firstDueDate)) / 86400000)) } : {}) })
  }

  const methodOptions = useMemo(() => methods.map(method => <option key={method.id} value={method.id}>{method.nome}</option>), [methods])

  return <div className="payment-plan">
    {onAlternativeChange && <><label className="field"><span>Apresentar alternativas comerciais no orçamento</span>
      <input type="checkbox" checked={alternative != null} onChange={event => onAlternativeChange(event.target.checked ? { desconto_avista_percentual: 0, parcelas_cartao: 1 } : null)} />
    </label>
    {alternative && <div className="form-grid relationship-grid">
      <label className="field"><span>Desconto à vista (%)</span><ZeroNumberInput min="0" max="99.99" step="0.01" value={alternative.desconto_avista_percentual}
        onValueChange={number => onAlternativeChange({ ...alternative, desconto_avista_percentual: Math.max(0, Math.min(99.99, number)) })}/></label>
      <label className="field"><span>Parcelas alternativas no cartão</span><ZeroNumberInput integer min="1" max="24" step="1" value={alternative.parcelas_cartao}
        onValueChange={number => onAlternativeChange({ ...alternative, parcelas_cartao: Math.max(1, Math.min(24, number)) })}/></label>
    </div>}
    <p className="payment-plan-help">Alternativas são apenas uma proposta; não criam parcelas contratadas nem recebíveis.</p>
    </>}
    <div className="form-grid relationship-grid">
      <label className="field"><span>Condição</span><select value={value.mode} onChange={event => onChange({ ...value, mode: event.target.value as PaymentMode | '', installments: [] })}>
        <option value="">Não definida</option><option value="AVISTA">À vista</option><option value="PARCELADO">Parcelado</option><option value="ENTRADA_SALDO">Entrada + saldo</option>
      </select></label>
      <label className="field"><span>{mixed ? 'Forma da entrada' : 'Forma padrão'}</span><select value={value.defaultPaymentMethodId || ''} onChange={event => onChange({ ...value, defaultPaymentMethodId: Number(event.target.value), installments: [] })} disabled={!value.mode}>
        <option value="">Selecione</option>{methodOptions}
      </select></label>
      {mixed && <label className="field"><span>Forma do saldo</span><select value={saldoMethod || ''} onChange={event => onChange({ ...value, saldoPaymentMethodId: Number(event.target.value), installments: [] })}>
        <option value="">Selecione</option>{methodOptions}
      </select></label>}
      {value.mode === 'PARCELADO' && <label className="field"><span>Número de parcelas</span><ZeroNumberInput integer min="2" max="24" value={value.count} onValueChange={number => onChange({ ...value, count: Math.max(2, Math.min(24, number)), installments: [] })}/></label>}
      <label className="field"><span>{mixed ? 'Vencimento da entrada' : 'Primeiro vencimento'}</span><input type="date" value={value.firstDueDate} onChange={event => onChange({ ...value, firstDueDate: event.target.value, installments: [] })} disabled={!value.mode}/></label>
      {mixed ? <label className="field"><span>Vencimento do saldo (entrega)</span><input type="date" min={value.firstDueDate} value={saldoDate} onChange={event => onChange({ ...value, saldoDueDate: event.target.value, installments: [] })}/></label> : <label className="field"><span>Intervalo em dias</span><ZeroNumberInput integer min="0" max="365" value={value.intervalDays} onValueChange={number => onChange({ ...value, intervalDays: Math.max(0, Math.min(365, number)), installments: [] })} disabled={!value.mode || value.mode === 'AVISTA'}/></label>}
    </div>
    <p className="payment-plan-help">Base das parcelas: <strong>{formatCurrency(total)}</strong>. Desconto e taxa bancária são aplicados pelos controles comerciais existentes antes da geração.</p>
    {loadError && <div className="api-message error">Não foi possível carregar as formas de pagamento: {loadError}</div>}
    <button type="button" className="secondary-button" onClick={generate} disabled={!canGenerate}>Gerar parcelas</button>
    {value.installments.length > 0 && <div className="payment-installments">
      {value.installments.map((installment, index) => <div className="payment-installment" key={installment.numero}>
        <strong>{installment.tipo === 'ENTRADA' ? 'Entrada' : installment.tipo === 'SALDO' ? 'Saldo' : `Parcela ${installment.numero}/${value.installments.length}`}</strong>
        <label className="field"><span>Valor</span><ZeroNumberInput min="0.01" step="0.01" value={installment.valor} onValueChange={valor => onChange({ ...value, installments: value.installments.map((item, itemIndex) => itemIndex === index ? { ...item, valor } : mixed && value.installments.length === 2 ? { ...item, valor: (totalCents - cents(valor)) / 100 } : item) })}/></label>
        <label className="field"><span>Vencimento</span><input type="date" value={installment.vencimento} onChange={event => onChange({ ...value, ...(index === 0 ? { firstDueDate: event.target.value } : mixed ? { saldoDueDate: event.target.value } : {}), installments: value.installments.map((item, itemIndex) => itemIndex === index ? { ...item, vencimento: event.target.value } : item) })}/></label>
        <label className="field"><span>Forma</span><select value={installment.forma_pagamento_id} onChange={event => onChange({ ...value, ...(index === 0 ? { defaultPaymentMethodId: Number(event.target.value) } : mixed ? { saldoPaymentMethodId: Number(event.target.value) } : {}), installments: value.installments.map((item, itemIndex) => itemIndex === index ? { ...item, forma_pagamento_id: Number(event.target.value) } : item) })}>{methodOptions}</select></label>
      </div>)}
      <div className={`api-message${consistent ? '' : ' error'}`}>Soma: <strong>{formatCurrency(installmentsCents / 100)}</strong> · Diferença: <strong>{formatCurrency(difference)}</strong></div>
    </div>}
  </div>
}

export const paymentPlanIsConsistent = (total: number, state: BudgetPaymentState) => state.mode === '' || (
  state.installments.length === (state.mode === 'AVISTA' ? 1 : state.mode === 'ENTRADA_SALDO' ? 2 : state.count) &&
  state.installments.every((installment, index) => installment.valor > 0 && installment.vencimento && installment.forma_pagamento_id > 0 &&
    installment.numero === index + 1 && (index === 0 || installment.vencimento >= state.installments[index - 1].vencimento) &&
    installment.tipo === (state.mode === 'ENTRADA_SALDO' ? (index === 0 ? 'ENTRADA' : 'SALDO') : 'PARCELA')) &&
  state.installments.reduce((sum, installment) => sum + cents(installment.valor), 0) === cents(total)
)
