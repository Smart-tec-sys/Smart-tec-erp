import { useEffect, useState } from 'react'
import { getFiscalServiceProfile, searchNfseCatalog, queryNfseAliquota, type NfseAliquotaMunicipal, type FiscalServiceProfile as Profile, type NfseCatalog } from '../services/fiscalNfse'
import type { Servico } from '../services/servicos'

function todayInSaoPaulo() {
  const parts = new Intl.DateTimeFormat('en-CA', {timeZone:'America/Sao_Paulo', year:'numeric', month:'2-digit', day:'2-digit'}).formatToParts(new Date())
  return ['year','month','day'].map(t => parts.find(p => p.type === t)?.value).join('-')
}

function aliquotaText(query: NfseAliquotaMunicipal) {
  const ref = `${query.codigo_completo} · IBGE ${query.municipio}`
  if (query.status === 'PARAMETRO_ENCONTRADO' && query.parametro) {
    const p = query.parametro
    const value = p.aliquota_parametrizada === null ? 'Alíquota não informada' :
      `Alíquota municipal parametrizada: ${Number(p.aliquota_parametrizada).toLocaleString('pt-BR',{maximumFractionDigits:4})}%`
    return `${ref} · ${value}${p.incidencia === null ? '' : ` · Incidência: ${p.incidencia === 'SIM' ? 'sim' : 'não'}`}`
  }
  if (query.status === 'SEM_PARAMETRO') return `${ref} · Nenhum parâmetro correspondente à data retornado.`
  if (query.status === 'HTTP_NAO_OK') return `${ref} · HTTP ${query.codigo_http}: parâmetros não confirmados.`
  if (query.status === 'RESPOSTA_INCOMPATIVEL') return `${ref} · Resposta incompatível; parâmetros não confirmados.`
  return `${ref} · Consulta sem resposta.`
}

export function FiscalServiceProfile({ service, close }: { service: Servico; close: () => void }) {
  const [profile, setProfile] = useState<Profile | null>(null)
  const [code, setCode] = useState('')
  const [description, setDescription] = useState('')
  const [nbs, setNbs] = useState('')
  const [search, setSearch] = useState('')
  const [catalog, setCatalog] = useState<NfseCatalog | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [municipal, setMunicipal] = useState('000')
  const [competence, setCompetence] = useState(todayInSaoPaulo)
  const [aliquota, setAliquota] = useState<NfseAliquotaMunicipal | null>(null)
  const [queryBusy, setQueryBusy] = useState(false)

  useEffect(() => {
    let active = true
    setBusy(true)
    getFiscalServiceProfile(service.id, service.empresa_id).then(p => {
      if (!active) return
      setProfile(p); setCode(p.codigo_tributacao_nacional || '')
      setDescription(p.descricao_tributacao || ''); setNbs(p.codigo_nbs || '')
    }).catch(e => { if (active) setError(e.message) })
      .finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [service.id, service.empresa_id])

  async function find() {
    setBusy(true); setError(''); setCatalog(null)
    try { setCatalog(await searchNfseCatalog(search.trim(), service.empresa_id)) }
    catch (e) { setError(e instanceof Error ? e.message : 'Busca indisponível.') }
    finally { setBusy(false) }
  }

  async function consultarIss() {
    if (!profile?.consulta_aliquota_disponivel || busy || queryBusy || !/^[0-9]{6}$/.test(code) ||
        !/^[0-9]{3}$/.test(municipal) || !/^20[0-9]{2}-[0-9]{2}-[0-9]{2}$/.test(competence)) return
    setBusy(true); setQueryBusy(true); setError(''); setAliquota(null); setConfirmed(false); setNotice('')
    try {
      setAliquota(await queryNfseAliquota(service.empresa_id, service.id, code, municipal, competence))
    } catch(e) { setError(e instanceof Error ? e.message : 'Consulta municipal indisponível.') }
    finally { setBusy(false); setQueryBusy(false) }
  }

  async function save(event: React.FormEvent) {
    event.preventDefault()
    if (!profile || !confirmed || !code) return
    setBusy(true); setError(''); setNotice('')
    try {
      const p = await getFiscalServiceProfile(service.id, service.empresa_id, {
        referencia: profile.referencia, codigo_tributacao_nacional: code,
        codigo_nbs: nbs || null, confirmacao_responsavel: true,
      })
      setProfile(p); setConfirmed(false); setNotice('Classificação fiscal salva. Será recuperada nas próximas preparações de NFS-e.')
      setCatalog(null)
    } catch (e) { setError(e instanceof Error ? e.message : 'Não foi possível salvar.') }
    finally { setBusy(false) }
  }

  return <div className="modal-overlay" onClick={() => { if (!busy) close() }}>
    <div className="modal-container" style={{maxHeight:'calc(100dvh - 40px)',overflowY:'auto'}} role="dialog" aria-modal="true" aria-label="Dados fiscais do serviço" onClick={e => e.stopPropagation()}>
      <div className="modal-header"><h2>Dados fiscais · NFS-e</h2><button type="button" className="modal-close" disabled={busy} onClick={close} aria-label="Fechar">×</button></div>
      <form className="modal-form" onSubmit={save}>
        <strong>{profile?.descricao_servico || service.descricao}</strong>
        {profile && <>
          <p role="status">{profile.estado === 'CONFIRMADO' ? 'Classificação confirmada no cadastro' : profile.estado === 'REVISAR' ? 'Revisão necessária: cadastro ou catálogo alterado' : 'Classificação ainda não configurada'}</p>
          <label className="field"><span>Buscar tributação nacional</span>
            <input value={search} placeholder="Ex.: manutenção, instalação ou código" maxLength={100} disabled={busy} onChange={e => setSearch(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); if (search.trim().length >= 2 && !busy) void find() } }} />
          </label>
          <button type="button" className="secondary-button" disabled={busy || search.trim().length < 2} onClick={() => void find()}>Buscar na tabela oficial</button>
          {catalog && <div>
            <small>{catalog.total} resultado(s){catalog.total > catalog.resultados.length ? ' · refine a busca' : ''}</small>
            <div style={{ maxHeight: 240, overflowY: 'auto', display: 'grid', gap: 6 }}>
              {catalog.resultados.map(item => <button type="button" key={item.codigo} className="secondary-button" style={{ textAlign: 'left', whiteSpace: 'normal' }} disabled={busy} aria-pressed={code === item.codigo} onClick={() => { setCode(item.codigo); setDescription(item.descricao); setMunicipal('000'); setAliquota(null); setConfirmed(false); setNotice('') }}>
                {item.codigo} · {item.descricao}
              </button>)}
            </div>
          </div>}
          <label className="field"><span>Código selecionado</span><input readOnly required value={code} placeholder="Selecione na busca" /></label>
          {description && <small>{description}</small>}
          {profile.consulta_aliquota_disponivel === true && code && <div className="field" style={{display:'grid',gap:8}}>
            <strong>ISS municipal · consulta de teste</strong>
            <label className="field"><span>Desdobramento municipal (000 = geral)</span>
              <input inputMode="numeric" maxLength={3} value={municipal} disabled={busy}
                onChange={e => { setMunicipal(e.target.value); setAliquota(null); setConfirmed(false) }} />
            </label>
            <label className="field"><span>Data da consulta municipal</span>
              <input type="date" min="2000-01-01" max="2099-12-31" value={competence} disabled={busy}
                onChange={e => { setCompetence(e.target.value); setAliquota(null); setConfirmed(false) }} />
            </label>
            <button type="button" className="secondary-button" disabled={busy || !/^[0-9]{3}$/.test(municipal) || !competence}
              onClick={() => void consultarIss()}>{queryBusy ? 'Consultando ISS…' : 'Consultar ISS municipal'}</button>
            {aliquota && <p role="status">{aliquotaText(aliquota)}</p>}
            <small>Consulta ao município do prestador, em homologação, sem salvar dados. A alíquota municipal não é o percentual do Simples Nacional nem confirma a classificação.</small>
          </div>}
          <label className="field"><span>NBS (se aplicável)</span><input value={nbs} inputMode="numeric" pattern="[0-9]{9}" maxLength={9} disabled={busy} onChange={e => { setNbs(e.target.value); setConfirmed(false); setNotice('') }} /></label>
          <small>Fonte: Anexo B oficial, versão {profile.versao_catalogo}. O código municipal, competência, local e retenção do ISS serão conferidos na venda. A tabela não determina o enquadramento fiscal.</small>
          <label><input type="checkbox" checked={confirmed} required disabled={busy} onChange={e => setConfirmed(e.target.checked)} /> Confirmo que o responsável fiscal conferiu esta classificação para o serviço.</label>
        </>}
        {error && <p className="api-message error" role="alert">{error}</p>}
        {notice && <p role="status">{notice}</p>}
        <div className="modal-actions">
          <button type="button" className="secondary-button" disabled={busy} onClick={close}>Fechar</button>
          <button type="submit" className="primary-button" disabled={busy || !profile || !confirmed || !code}>{busy ? 'Aguarde…' : 'Salvar classificação'}</button>
        </div>
      </form>
    </div>
  </div>
}
