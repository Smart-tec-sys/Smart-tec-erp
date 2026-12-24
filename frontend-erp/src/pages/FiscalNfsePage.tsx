import { useEffect, useState } from 'react'
import { getNfseParameters, type NfseParameters } from '../services/fiscalNfse'
import './FiscalPage.css'

function currentCompetence() {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit',
  }).formatToParts(new Date())
  return `${parts.find(p => p.type === 'year')?.value}-${parts.find(p => p.type === 'month')?.value}`
}

export function FiscalNfsePage({ companyId, canEdit }: { companyId: number | undefined; canEdit: boolean }) {
  const [data, setData] = useState<NfseParameters | null>(null)
  const [month, setMonth] = useState(currentCompetence)
  const [percent, setPercent] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const current = data?.periodos.find(p => p.competencia === month)
  const mei = data?.regime_tributario === 'MEI'
  const supported = mei || data?.regime_tributario === 'SIMPLES_NACIONAL'
  const fiscalReady = !!current && current.estado === 'CONFIRMADO'

  useEffect(() => {
    let active = true
    setData(null); setBusy(true); setError(''); setMessage('')
    if (!companyId) { setBusy(false); setError('Selecione a empresa ativa.'); return }
    getNfseParameters(companyId).then(result => {
      if (active) setData(result)
    }).catch(e => { if (active) setError(e.message) }).finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [companyId])

  useEffect(() => {
    setPercent(current?.percentual_total_tributos_sn?.replace('.', ',') || '')
    setConfirmed(false)
  }, [month, data])

  async function save(event: React.FormEvent) {
    event.preventDefault()
    if (!data || !companyId || !canEdit || !confirmed || !supported) return
    const normalized = percent.trim().replace(',', '.')
    if (!mei && (!/^\d{1,2}(\.\d{1,2})?$/.test(normalized) || Number(normalized) > 99.99)) {
      setError('Informe a estimativa percentual confirmada, com até duas casas decimais.'); return
    }
    setBusy(true); setError(''); setMessage('')
    try {
      const result = await getNfseParameters(companyId, {
        referencia: data.referencia, competencia: month,
        percentual_total_tributos_sn: mei ? null : normalized,
        confirmacao_responsavel: true,
      })
      setData(result); setMessage('Parâmetros salvos para esta competência. Serão recuperados automaticamente na venda.')
    } catch (e) { setError(e instanceof Error ? e.message : 'Não foi possível salvar.') }
    finally { setBusy(false) }
  }

  return <main className="fiscal-v1">
    <header className="fiscal-v1-head"><h1>Notas fiscais de serviços</h1>
      <p>Configure a tributação da empresa e prepare a NFS-e pela venda.</p>
    </header>
    <section className="fiscal-v1-panel">
      <div className="fiscal-v1-selected-product">
        <div><strong>Preparação de NFS-e</strong><small>Desenvolvimento · sem emissão fiscal</small></div>
        <a className="fiscal-v1-save fiscal-v1-sales-link" href="#/vendas">Ir para vendas</a>
      </div>
      <h2>Parâmetros fiscais por competência</h2>
      <p>Confirme com o responsável fiscal. O ERP recupera esses dados nas vendas do mesmo mês, sem recalcular tributos.</p>
      <div className="fiscal-v1-tabs">
        <a className="fiscal-v1-add" href="#/cadastros/servicos">Classificar serviços</a>
        <a className="fiscal-v1-add" href="#/fiscal/nfe">Dados fiscais da empresa</a>
      </div>
      {error && <p className="fiscal-v1-error" role="alert">{error}</p>}
      {message && <p className="fiscal-v1-success" role="status">{message}</p>}
      {data && <>
        <p>Regime: <strong>{mei ? 'MEI' : data.regime_tributario === 'SIMPLES_NACIONAL' ? 'Simples Nacional' : 'Fora do escopo inicial'}</strong></p>
        <form onSubmit={save}>
          <div className="fiscal-v1-grid">
            <label>Competência<input type="month" value={month} required disabled={busy} min="2000-01" max="2099-12" onChange={e => { setMonth(e.target.value); setMessage(''); setError('') }} /></label>
            {!mei && supported && <label>Estimativa aproximada dos tributos do Simples (%)
              <input value={percent} required disabled={!canEdit || busy} inputMode="decimal" maxLength={5}
                placeholder="Percentual informado pelo contador" onChange={e => { setPercent(e.target.value); setConfirmed(false); setMessage('') }} />
            </label>}
          </div>
          <p role="status" className={fiscalReady ? 'fiscal-v1-success' : 'fiscal-v1-muted'}>
            {fiscalReady ? 'Parâmetros confirmados nesta competência.' : current ? 'Revisão necessária: dados da empresa alterados.' : 'Competência ainda não configurada.'}
          </p>
          {supported && canEdit && <>
            <label style={{display:'flex',alignItems:'flex-start',gap:8,marginBottom:14}}>
              <input type="checkbox" style={{width:'auto',marginTop:3}} checked={confirmed} required disabled={busy} onChange={e => setConfirmed(e.target.checked)} />
              Confirmo que o responsável fiscal conferiu os parâmetros desta competência.
            </label>
            <button className="fiscal-v1-save" type="submit" disabled={busy || !confirmed || !month || (!mei && !percent.trim())}>{busy ? 'Salvando…' : 'Salvar parâmetros'}</button>
          </>}
          {!canEdit && <p>Somente administrador pode confirmar os parâmetros fiscais.</p>}
          {!supported && <p>Confira o regime e os dados da empresa antes de configurar a NFS-e.</p>}
        </form>
      </>}
      {!data && busy && <p role="status">Carregando configuração…</p>}
      <details className="fiscal-v1-setup fiscal-v1-setup-compact">
        <summary>Limites do desenvolvimento</summary>
        <p>Validação XSD, assinatura fictícia e pacote de integração local. Numeração definitiva, certificado A1 real, transmissão e documentos autorizados ainda não habilitados.</p>
      </details>
    </section>
  </main>
}
