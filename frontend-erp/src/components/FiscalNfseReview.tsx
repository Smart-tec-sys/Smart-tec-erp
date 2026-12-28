import { useRef, useState } from 'react'
import { NfseHomologEmission } from './NfseHomologEmission'
import { formatCurrency } from '../types/budget'
import { prepareNfse, validateNfseDps, reserveNfseLocalDps, getNfseLocalDps, nfseEmission,
  type NfseEmissionStatus, type NfseLocalDps, type NfseDpsPreview, type NfseParty,
  type NfsePreparation, type NfseReview, type NfseEnvironment } from '../services/fiscalNfse'

const money = (value: string | null | undefined) => value == null ? 'Não informado' : formatCurrency(Number(value))
function Party({ party, title }: { party: NfseParty | null; title: string }) {
  return <fieldset><legend>{title}</legend>{party ? <div className="sale-fiscal-party">
    <strong>{party.nome || 'Nome não informado'}</strong><span>CPF/CNPJ: {party.documento || 'Não informado'}</span>
    {title === 'Prestador' && <span>Inscrição municipal: {party.inscricao_municipal || 'Não informada'}</span>}
    <span>{[party.logradouro, party.numero, party.complemento, party.bairro].filter(Boolean).join(', ') || 'Endereço não informado'}</span>
    <span>{[party.cidade, party.uf, party.cep].filter(Boolean).join(' · ')}</span>
  </div> : <p>Confira o cadastro do tomador da venda.</p>}</fieldset>
}

export function FiscalNfseReview({ initial }: { initial: NfsePreparation }) {
  const [data, setData] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [changed, setChanged] = useState(false)
  const [municipality, setMunicipality] = useState('')
  const [competence, setCompetence] = useState(initial.data_venda || '')
  const [confirmed, setConfirmed] = useState(false)
  const [reservationUncertain, setReservationUncertain] = useState(false)
  const [sendUncertain, setSendUncertain] = useState(false)
  const submitting = useRef(false)
  const [dps, setDps] = useState<NfseDpsPreview | null>(null)
  const [local, setLocal] = useState<NfseLocalDps | null>(initial.dps_local || null)
  const [emission, setEmission] = useState<NfseEmissionStatus | null>(null)
  const prep = data.preparacao
  const environment: NfseEnvironment = data.ambiente === 'PRODUCAO' ? 'PRODUCAO' : 'HOMOLOGACAO'
  const production = environment === 'PRODUCAO'
  const enabled = production ? data.emissao_habilitada === true : data.envio_teste_disponivel === true
  const classification = data.classificacao
  const hasProfile = classification?.estado === 'CONFIRMADO'
  const description = prep.itens.map(item => item.descricao || '').filter(Boolean).join('\n')
  const reviewed = !!data.revisao && !changed
  const period = data.parametros_nfse?.periodos.find(p => p.estado === 'CONFIRMADO' &&
    p.competencia === competence.slice(0, 7) && p.regime_tributario === data.regime_tributario)
  const ready = reviewed && hasProfile && period && dps?.parametros_recuperados &&
    dps.assinatura_laboratorio_verificada && dps.pacote_api_laboratorio_validado &&
    data.revisao?.retencao_iss === 'NAO_RETIDO' && data.pode_reservar_dps_local
  const changeReview = () => { setChanged(true); setError(''); setConfirmed(false); setDps(null) }

  async function emit() {
    if (submitting.current || busy || reservationUncertain || sendUncertain || !ready || !enabled || !data.revisao || !prep.total_comercial_itens_selecionados) return
    if (!window.confirm(production
      ? 'Emitir esta NFS-e em PRODUÇÃO, com valor fiscal? Confira os dados. A tentativa de envio será única.'
      : 'Emitir esta NFS-e exclusivamente em homologação, sem valor fiscal? A tentativa de envio será única.')) return
    submitting.current = true; setBusy(true); setError('')
    let reserved = false
    try {
      const record = await reserveNfseLocalDps(prep.empresa_id, prep.pedido_id, data.revisao, prep.total_comercial_itens_selecionados, environment)
      reserved = true; setLocal(record)
      setEmission(await nfseEmission(record, 'ENVIAR'))
    } catch (err) {
      if (reserved) setSendUncertain(true)
      else setReservationUncertain(true)
      setError((err instanceof Error ? err.message : 'Resposta indisponível.') +
        ' Consulte a situação antes de qualquer nova ação. Não repita o envio.')
    } finally { submitting.current = false; setBusy(false) }
  }

  async function recover() {
    if (busy || submitting.current) return
    setBusy(true); setError('')
    try {
      const record = await getNfseLocalDps(prep.empresa_id, prep.pedido_id, environment)
      if (!record) throw new Error('Registro ainda não localizado. Reabra a venda antes de continuar.')
      setLocal(record)
    } catch (err) { setError(err instanceof Error ? err.message : 'Consulta indisponível.') }
    finally { setBusy(false) }
  }

  return <div className="sale-fiscal-flow">
    <div className="sale-fiscal-note-heading">
      <div><h4>Conferir NFS-e</h4><small>{production ? 'Produção · documento com valor fiscal' : 'Homologação · sem valor fiscal'}</small></div>
      <span>{local ? 'DPS reservada' : reviewed ? 'Conferida' : 'Em conferência'}</span>
    </div>
    {production && !enabled && <p className="sale-fiscal-notice" role="status"><strong>Emissão em produção bloqueada</strong>. A conferência permanece disponível.</p>}
    <div className="sale-fiscal-preview-parties"><Party title="Prestador" party={data.prestador} /><Party title="Tomador" party={data.tomador} /></div>
    <section className="sale-fiscal-stage"><h4>Serviços da venda</h4>
      {prep.itens.length ? <div className="sale-fiscal-items">{prep.itens.map(item => <div className="sale-fiscal-item" key={item.item_id}>
        <div><strong>{item.descricao || 'Serviço sem descrição'}</strong><small>{item.quantidade ?? '—'} {item.unidade || ''} · {money(item.preco_unitario)}/unidade</small></div>
        <strong>{money(item.subtotal_comercial)}</strong>
      </div>)}</div> : <p>Nenhum serviço encontrado nesta venda.</p>}
      <div className="sale-fiscal-total"><span>Total dos serviços</span><strong>{money(prep.total_comercial_itens_selecionados)}</strong></div>
      {!!prep.itens_fora_escopo.length && <small>{prep.itens_fora_escopo.length} item(ns) fora da NFS-e. Produtos permanecem no fluxo da NF-e.</small>}
    </section>
    {!!data.pendencias_cadastrais.length && <section className="sale-fiscal-stage sale-fiscal-pending" role="alert"><h4>Pendências para a conferência</h4>
      <ul>{data.pendencias_cadastrais.map((p, i) => <li key={p.codigo + p.campo + i}>{p.mensagem}</li>)}</ul>
    </section>}
    {classification && !hasProfile && <p className="sale-fiscal-notice">{classification.estado === 'DIVERGENTE'
      ? 'Separe os serviços por classificação antes de emitir.'
      : 'Confirme a classificação fiscal dos serviços em Serviços → NFS-e. A conferência local continua disponível.'}</p>}
    {data.pode_revisar && !local && <form className="sale-fiscal-note" onChange={e => {
      if (!(e.target instanceof HTMLInputElement && e.target.name === 'confirmacao')) changeReview()
    }} onSubmit={async e => {
      e.preventDefault()
      if (submitting.current || busy || reservationUncertain || !confirmed) return
      const form = new FormData(e.currentTarget)
      const value = (name: string) => String(form.get(name) ?? '').trim()
      const retention = value('retencao_iss')
      if (retention !== 'RETIDO' && retention !== 'NAO_RETIDO') { setError('Confira a retenção do ISS.'); return }
      const review: NfseReview = { referencia_preparacao: prep.referencia_preparacao,
        competencia: value('competencia'), municipio_prestacao: value('municipio_prestacao'),
        codigo_tributacao_nacional: value('codigo_tributacao_nacional'), codigo_tributacao_municipal: value('codigo_tributacao_municipal') || null,
        codigo_nbs: value('codigo_nbs') || null, discriminacao: value('discriminacao'), retencao_iss: retention, confirmacao_mesma_classificacao: true }
      submitting.current = true; setBusy(true); setError(''); setChanged(true); setDps(null)
      try {
        // Conferência somente local: não reserva numeração nem transmite.
        const result = await prepareNfse(prep.pedido_id, review, prep.empresa_id, environment)
        setData(result)
        if (hasProfile && period && retention === 'NAO_RETIDO' && prep.total_comercial_itens_selecionados)
          setDps(await validateNfseDps(prep.pedido_id, prep.empresa_id, review, prep.total_comercial_itens_selecionados))
        setChanged(false)
      } catch (err) { setError(err instanceof Error ? err.message : 'Não foi possível conferir a NFS-e.'); setConfirmed(false) }
      finally { submitting.current = false; setBusy(false) }
    }}>
      <fieldset disabled={busy || reservationUncertain}><legend>Dados do serviço</legend>
        <label>Competência da prestação<input name="competencia" type="date" value={competence} onChange={e => setCompetence(e.target.value)} required /></label>
        {data.data_venda && competence === data.data_venda && <small>Data sugerida pela venda. Confira a data efetiva da prestação.</small>}
        {competence && <small role="status">{period ? 'Parâmetros fiscais confirmados' : 'Parâmetros fiscais não confirmados'} · {competence.slice(5, 7)}/{competence.slice(0, 4)}</small>}
        <label>Município da prestação (IBGE)<input name="municipio_prestacao" value={municipality} onChange={e => setMunicipality(e.target.value)} inputMode="numeric" pattern="[0-9]{7}" maxLength={7} required /></label>
        {data.prestador.municipio_codigo_ibge && <button className="sale-fiscal-secondary" type="button" onClick={() => { setMunicipality(data.prestador.municipio_codigo_ibge!); changeReview() }}>
          Usar {data.prestador.cidade || 'município do prestador'}{data.prestador.uf ? '/' + data.prestador.uf : ''}</button>}
        <label>Código de tributação nacional<input name="codigo_tributacao_nacional" defaultValue={hasProfile ? classification.codigo_tributacao_nacional || '' : ''} readOnly={hasProfile} inputMode="numeric" pattern="[0-9]{6}" maxLength={6} required /></label>
        <label>Retenção do ISS<select name="retencao_iss" defaultValue="" required><option value="" disabled>Selecione após conferência</option><option value="NAO_RETIDO">Não retido</option><option value="RETIDO">Retido</option></select></label>
        <label>Discriminação dos serviços<textarea name="discriminacao" defaultValue={description} required maxLength={2000} /></label>
        <details className="sale-fiscal-disclosure"><summary>Outros códigos (se aplicáveis)</summary>
          <label>Código de tributação municipal<input name="codigo_tributacao_municipal" inputMode="numeric" pattern="[0-9]{3}" maxLength={3} /></label>
          <label>Código NBS<input name="codigo_nbs" defaultValue={hasProfile ? classification.codigo_nbs || '' : ''} readOnly={hasProfile} inputMode="numeric" pattern="[0-9]{9}" maxLength={9} /></label>
        </details>
        <label><input type="checkbox" name="confirmacao" required checked={confirmed} onChange={e => { setConfirmed(e.target.checked); setError('') }} />
          Conferi a competência, o município, a classificação comum, os códigos, os valores e a retenção dos serviços. O responsável fiscal confirmou o cenário abaixo.
        </label>
        <small>Escopo da emissão: Simples Nacional/MEI, operação nacional tributável pelo ISS, sem retenções ou regime especial, com destinatário igual ao tomador. Confirme com o responsável fiscal.</small>
      </fieldset>
      <button className="sale-fiscal-secondary" type="submit" disabled={busy || !confirmed || reservationUncertain}>{busy ? 'Conferindo…' : 'Conferir'}</button>
    </form>}
    {reviewed && !local && <section className="sale-fiscal-stage"><p role="status">Dados conferidos. Revise o resumo antes de emitir.</p>
      {!ready && <p>Confira a classificação, os parâmetros da competência e a numeração em <a href="#/fiscal/nfse">Fiscal → NFS-e</a>.</p>}
      <button className="sale-fiscal-primary" type="button" disabled={busy || !ready || !enabled || reservationUncertain || sendUncertain} onClick={() => void emit()}>{busy ? 'Emitindo…' : 'Emitir'}</button>
      {!production && !enabled && <small>Emissão em homologação não habilitada.</small>}
    </section>}
    {local && <section className="sale-fiscal-stage"><h4>{production ? 'NFS-e em produção' : 'NFS-e em homologação'}</h4>
      <p>DPS {local.numero} / Série {local.serie} · {money(local.total_servicos)}</p>
      <NfseHomologEmission record={local} enabled={enabled} initialStatus={emission} parentBusy={busy} sendUncertain={sendUncertain} />
    </section>}
    {error && <p className="api-message error" role="alert">{error}</p>}
    {reservationUncertain && !local && <button className="sale-fiscal-secondary" type="button" disabled={busy} onClick={() => void recover()}>Consultar situação</button>}
    <details className="sale-fiscal-disclosure"><summary>Detalhes da conferência</summary>
      <p>{data.aviso}</p><p>Emissor Nacional · XML 1.02. A conferência não emite nem reserva uma DPS.</p>
      {dps && <><p>Estrutura XML e pacote de laboratório conferidos. Certificado real não utilizado nesta etapa.</p><ul>{dps.pendencias_fiscais.map(p => <li key={p}>{p}</li>)}</ul></>}
    </details>
  </div>
}
