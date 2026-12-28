import { useRef, useState } from 'react'
import { NfseHomologEmission } from './NfseHomologEmission'
import { formatCurrency } from '../types/budget'
import { prepareNfse, validateNfseDps, reserveNfseLocalDps, getNfseLocalDps, type NfseLocalDps, type NfseDpsPreview, type NfseParty, type NfsePreparation, type NfseReview } from '../services/fiscalNfse'

const monthLabel = (date: string) => date.slice(5, 7) + '/' + date.slice(0, 4)
const money = (value: string | null | undefined) => value == null ? 'Não informado' : formatCurrency(Number(value))
function Party({ party, title }: { party: NfseParty | null; title: string }) {
  return <fieldset><legend>{title}</legend>
    {party ? <div className="sale-fiscal-party">
      <strong>{party.nome || 'Nome não informado'}</strong>
      <span>CPF/CNPJ: {party.documento || 'Não informado'}</span>
      {title === 'Prestador' && <span>Inscrição municipal: {party.inscricao_municipal || 'Não informada'}</span>}
      <span>{[party.logradouro, party.numero, party.complemento, party.bairro].filter(Boolean).join(', ') || 'Endereço não informado'}</span>
      <span>{[party.cidade, party.uf, party.cep].filter(Boolean).join(' · ')}</span>
    </div> : <p>Tomador não definido. Confira o cadastro ou o vínculo comercial da venda.</p>}
  </fieldset>
}

export function FiscalNfseReview({ initial }: { initial: NfsePreparation }) {
  const [data, setData] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [changed, setChanged] = useState(false)
  const [municipality, setMunicipality] = useState('')
  const [competence, setCompetence] = useState(initial.data_venda || '')
  const [retentionChoice, setRetentionChoice] = useState('')
  const [fastConfirmed, setFastConfirmed] = useState(false)
  const [manualConfirmed, setManualConfirmed] = useState(false)
  const [reservationUncertain, setReservationUncertain] = useState(false)
  const submitting = useRef(false)
  const [dps, setDps] = useState<NfseDpsPreview | null>(null)
  const [dpsConfirmed, setDpsConfirmed] = useState(false)
  const [dpsError, setDpsError] = useState('')
  const [local, setLocal] = useState<NfseLocalDps | null>(initial.dps_local || null)
  const [localError, setLocalError] = useState('')
  const invalidateDps = () => { setDps(null); setDpsConfirmed(false); setDpsError('') }
  const prep = data.preparacao
  const classification = data.classificacao
  const hasProfile = classification?.estado === 'CONFIRMADO' 
  const description = prep.itens.map(item => item.descricao || '').filter(Boolean).join('\n')
  const reviewed = !!data.revisao && !changed
  const confirmedFor = (date: string | undefined) => data.parametros_nfse?.periodos.find(p =>
    p.estado === 'CONFIRMADO' && p.competencia === date?.slice(0, 7) &&
    p.regime_tributario === data.regime_tributario)
  const params = confirmedFor(data.revisao?.competencia)
  const confirmedPeriod = confirmedFor(competence)
  // Only offer the shortcut when the existing backend says a local reservation
  // is available and the selected scenario and competency are confirmed.
  const fast = Boolean(data.pode_revisar && data.controle_homologacao &&
    data.pode_reservar_dps_local && hasProfile && confirmedPeriod &&
    data.provedor_alvo === 'EMISSOR_NACIONAL' && retentionChoice === 'NAO_RETIDO')
  const changeReview = () => {
    setChanged(true); setError(''); setFastConfirmed(false); setManualConfirmed(false); invalidateDps()
  }
  return <div className="sale-fiscal-flow">
    <div className="sale-fiscal-note-heading">
      <div><h4>Nota fiscal de serviços</h4><small>{data.provedor_alvo ? 'Emissor Nacional · leiaute alvo ' + data.leiaute_alvo : 'Integração a definir'}</small></div>
      <span>Prévia sem valor fiscal</span>
    </div>
    <div className="sale-fiscal-preview-parties">
      <Party title="Prestador" party={data.prestador} />
      <Party title="Tomador" party={data.tomador} />
    </div>
    <section className="sale-fiscal-stage">
      <h4>Serviços da venda</h4>
      {prep.itens.length ? <div className="sale-fiscal-items">
        {prep.itens.map(item => <div className="sale-fiscal-item" key={item.item_id}>
          <div><strong>{item.descricao || 'Serviço sem descrição'}</strong>
            <small>{item.quantidade ?? '—'} {item.unidade || ''} · {money(item.preco_unitario)}/unidade
              {Number(item.desconto) > 0 && ' · Desconto ' + money(item.desconto)}</small></div>
          <strong>{money(item.subtotal_comercial)}</strong>
        </div>)}
      </div> : <p>Nenhum serviço encontrado nesta venda.</p>}
      <div className="sale-fiscal-total"><span>Total comercial dos serviços</span><strong>{money(prep.total_comercial_itens_selecionados)}</strong></div>
      {!!prep.itens_fora_escopo.length && <small>{prep.itens_fora_escopo.length} item(ns) fora da NFS-e. Produtos permanecem no fluxo da NF-e.</small>}
    </section>
    {!!data.pendencias_cadastrais.length && <section className="sale-fiscal-stage sale-fiscal-pending" role="alert">
      <h4>Pendências para a revisão</h4>
      <ul>{data.pendencias_cadastrais.map((p, i) => <li key={p.codigo + p.campo + i}>{p.mensagem}</li>)}</ul>
    </section>}
    {classification && <section className="sale-fiscal-stage">
      <h4>Classificação fiscal</h4>
      {hasProfile ? <p><strong>{classification.codigo_tributacao_nacional}</strong> · {classification.descricao_tributacao}</p>
        : classification.estado === 'DIVERGENTE' ? <p>Os serviços precisam ser separados por classificação.</p>
        : <p>Classificação ainda não confirmada para todos os serviços. Configure em Serviços → NFS-e. A revisão manual é apenas consultiva.</p>}
      {!!classification.perfis.some(p => p.estado !== 'CONFIRMADO') &&
        <small>Conferir: {classification.perfis.filter(p => p.estado !== 'CONFIRMADO').map(p => p.descricao_servico).join(', ')}</small>}
    </section>}
    {data.pode_revisar && !local && <form className="sale-fiscal-note" onChange={e => {
      const target: EventTarget = e.target
      if (!(target instanceof HTMLInputElement && ['confirmacao_preparo','confirmacao'].includes(target.name))) changeReview()
    }} onSubmit={async e => {
      e.preventDefault()
      if (busy || submitting.current || reservationUncertain) return
      const form = new FormData(e.currentTarget)
      const value = (name: string) => String(form.get(name) ?? '').trim()
      const retention = value('retencao_iss')
      if ((retention !== 'RETIDO' && retention !== 'NAO_RETIDO') ||
          (fast ? !fastConfirmed || form.get('confirmacao_preparo') !== 'on' : (!manualConfirmed || form.get('confirmacao') !== 'on'))) {
        setError('Confirme a retenção de ISS e a classificação dos serviços.'); return
      }
      const review: NfseReview = {
        referencia_preparacao: prep.referencia_preparacao,
        competencia: value('competencia'), municipio_prestacao: value('municipio_prestacao'),
        codigo_tributacao_nacional: value('codigo_tributacao_nacional'),
        codigo_tributacao_municipal: value('codigo_tributacao_municipal') || null,
        codigo_nbs: value('codigo_nbs') || null,
        discriminacao: value('discriminacao'), retencao_iss: retention,
        confirmacao_mesma_classificacao: true,
      }
      submitting.current = true
      setBusy(true); setError(''); setChanged(true); invalidateDps()
      let reservationStarted = false
      try {
        if (fast) {
          // Both existing endpoints independently re-check the sale/cadastro
          // reference. The first validates XSD and the lab package; the second
          // atomically reserves only in homologation and repeats checks.
          const total = prep.total_comercial_itens_selecionados
          if (retention !== 'NAO_RETIDO' || !total) throw new Error('Confira os dados do serviço antes de preparar a DPS.')
          const validated = await validateNfseDps(prep.pedido_id, prep.empresa_id, review, total)
          if (!validated.parametros_recuperados || !validated.assinatura_laboratorio_verificada ||
              !validated.pacote_api_laboratorio_validado) {
            throw new Error('Os parâmetros fiscais ou o ensaio da DPS não estão confirmados. Confira a configuração da competência.')
          }
          reservationStarted = true
          setLocal(await reserveNfseLocalDps(prep.empresa_id, prep.pedido_id, review, total))
          setDps(validated)
        } else {
          setData(await prepareNfse(prep.pedido_id, review, prep.empresa_id))
          setChanged(false)
        }
      } catch (err) {
        const message = err instanceof Error ? err.message : 'Não foi possível preparar a NFS-e.'
        if (reservationStarted) {
          // A server commit may have succeeded despite a lost response.
          // Do not retry automatically or allow another reservation in this modal.
          setReservationUncertain(true)
          setError(message + ' Reabra a venda para consultar o registro local antes de repetir.')
        } else {
          setError(message)
          setFastConfirmed(false)
        }
      } finally { submitting.current = false; setBusy(false) }
    }}>
      <fieldset disabled={busy || reservationUncertain}>
        <legend>Dados do serviço</legend>
        <label>Competência da prestação<input name="competencia" type="date" value={competence} onChange={e => setCompetence(e.target.value)} required /></label>
        {data.data_venda && competence === data.data_venda && <small>Data sugerida pela venda. Confira a data efetiva da prestação.</small>}
        {competence && <div className="sale-fiscal-notice" role="status">
          {confirmedPeriod ? <>
            <strong>Parâmetros fiscais confirmados · {monthLabel(competence)}</strong>
            {confirmedPeriod.regime_tributario === 'SIMPLES_NACIONAL' && confirmedPeriod.percentual_total_tributos_sn != null &&
              <p>Estimativa de tributos do Simples: {Number(confirmedPeriod.percentual_total_tributos_sn).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})}% (não é a alíquota do ISS).</p>}
            {confirmedPeriod.regime_tributario === 'MEI' && <p>Perfil MEI confirmado para a competência.</p>}
          </> : <>
            <strong>Parâmetros fiscais não confirmados · {monthLabel(competence)}</strong>
            <p><a href="#/fiscal/nfse">Conferir parâmetros em Fiscal → NFS-e</a>. A revisão local continua disponível; não há reserva automática.</p>
          </>}
        </div>}
        <div className="sale-fiscal-note-fields" style={{ gridColumn: 'auto', gridTemplateColumns: 'minmax(0, 1fr)' }}>
          <label>Município da prestação (IBGE)
            <input name="municipio_prestacao" value={municipality} onChange={e => setMunicipality(e.target.value)} inputMode="numeric" pattern="[0-9]{7}" maxLength={7} required />
          </label>
          {data.prestador.municipio_codigo_ibge && <button className="sale-fiscal-secondary" type="button" onClick={() => {
            setMunicipality(data.prestador.municipio_codigo_ibge!); changeReview()
          }}>Usar {data.prestador.cidade || 'município do prestador'}{data.prestador.uf ? '/' + data.prestador.uf : ''}</button>}
        </div>
        <label>Código de tributação nacional<input name="codigo_tributacao_nacional" defaultValue={hasProfile ? classification.codigo_tributacao_nacional || "" : ""} readOnly={hasProfile} inputMode="numeric" pattern="[0-9]{6}" maxLength={6} required /></label>
        <label>Retenção do ISS<select name="retencao_iss" required value={retentionChoice} onChange={e => setRetentionChoice(e.target.value)}>
          <option value="" disabled>Selecione após conferência</option><option value="NAO_RETIDO">Não retido</option><option value="RETIDO">Retido</option>
        </select></label>
        <label>Discriminação dos serviços<textarea name="discriminacao" defaultValue={description} required maxLength={2000} /></label>
        <details className="sale-fiscal-disclosure">
          <summary>Outros códigos (se aplicáveis)</summary>
          <label>Código de tributação municipal<input name="codigo_tributacao_municipal" inputMode="numeric" pattern="[0-9]{3}" maxLength={3} /></label>
          <label>Código NBS<input name="codigo_nbs" defaultValue={hasProfile ? classification.codigo_nbs || "" : ""} readOnly={hasProfile} inputMode="numeric" pattern="[0-9]{9}" maxLength={9} /></label>
        </details>
        {fast ? <>
          <small>Parâmetros da competência recuperados automaticamente.</small>
          <small>Cenário de teste: Simples Nacional/MEI, operação nacional tributável pelo ISS, sem retenções ou regime especial; destinatário igual ao tomador.</small>
          <label><input type="checkbox" name="confirmacao_preparo" required checked={fastConfirmed}
            onChange={e => { setFastConfirmed(e.target.checked); setError('') }} />
            Conferi a competência, o município da prestação, a classificação comum, os códigos e a retenção. O responsável fiscal confirmou o cenário acima. Autorizo a reserva da DPS local, sem emissão.
          </label>
        </> : <>
          <label><input type="checkbox" name="confirmacao" required checked={manualConfirmed}
            onChange={e => { if (!e.target.checked) changeReview(); else { setManualConfirmed(true); setError('') } }} />Conferi a competência, o município da prestação, os códigos, a retenção e a classificação comum dos serviços.</label>
          <small>Se houver serviços de classificações diferentes, será necessário separá-los antes da emissão.</small>
          {data.controle_homologacao && hasProfile && !data.pode_reservar_dps_local &&
            <small>Para preparar em uma etapa, confira a numeração e a permissão administrativa em <a href="#/fiscal/nfse">Fiscal → NFS-e</a>.</small>}
        </>}
      </fieldset>
      {error && <p className="api-message error" role="alert">{error}</p>}
      {reviewed && !fast && <p className="sale-fiscal-notice" role="status">Revisão local conferida quanto aos formatos, catálogo de códigos e dados da venda. Ainda não é uma nota fiscal nem validação oficial.</p>}
      <button className="sale-fiscal-primary" type="submit" disabled={busy || reservationUncertain || (fast ? !fastConfirmed : !manualConfirmed)}>
        {fast ? (busy ? 'Preparando…' : 'Preparar NFS-e de teste') : (busy ? 'Conferindo…' : reviewed ? 'Conferir novamente' : 'Conferir revisão')}
      </button>
    </form>}
    {reviewed && !fast && !local && data.revisao && <section className="sale-fiscal-stage">
      <h4>Validação da DPS de teste</h4>
      {!hasProfile ? <p>Confirme a classificação fiscal dos serviços no cadastro para validar a DPS.</p>
        : data.revisao.retencao_iss !== 'NAO_RETIDO' ? <p>ISS retido: a DPS precisa de conferência fiscal específica.</p>
        : <>
          {params ? <p>Parâmetros da competência recuperados automaticamente.</p>
            : <p>Sem parâmetros confirmados desta competência, a validação será apenas estrutural. <a href="#/fiscal/nfse">Configurar NFS-e</a></p>}
          <label>
            <input type="checkbox" checked={dpsConfirmed} disabled={busy} onChange={e => {
              setDpsConfirmed(e.target.checked); setDps(null); setDpsError('')
            }} />
            O responsável fiscal confirmou que a operação é nacional, tributável pelo ISS, sem retenções ou regime especial,
            com destinatário igual ao tomador e apuração pelo Simples Nacional/MEI.
          </label>
          <button className="sale-fiscal-primary" type="button" disabled={!dpsConfirmed || busy} onClick={async () => {
            if (!data.revisao || !prep.total_comercial_itens_selecionados) return
            setBusy(true); setDps(null); setDpsError('')
            try {
              setDps(await validateNfseDps(prep.pedido_id, prep.empresa_id, data.revisao, prep.total_comercial_itens_selecionados))
            } catch (err) { setDpsError(err instanceof Error ? err.message : 'Não foi possível validar a DPS de teste.') }
            finally { setBusy(false) }
          }}>{busy ? 'Validando…' : 'Validar DPS de teste'}</button>
          {dpsError && <p className="api-message error" role="alert">{dpsError}</p>}
          {dps && <div className="sale-fiscal-notice" role="status">
            <strong>Estrutura da DPS validada · leiaute {dps.leiaute}</strong>
            <p>Total dos serviços: {money(dps.total_servicos)}. Sem emissão ou numeração fiscal.</p>
            {dps.assinatura_laboratorio_verificada && dps.pacote_api_laboratorio_validado &&
              <p>Assinatura fictícia e pacote da API verificados em laboratório. Certificado real não utilizado.</p>}
            {data.controle_homologacao && !data.pode_reservar_dps_local && <p>Para reservar, confira a numeração e a permissão administrativa. <a href="#/fiscal/nfse">Controle de homologação</a></p>}
            {data.pode_reservar_dps_local && dps.parametros_recuperados &&
              <p>Reabra a venda para recuperar os parâmetros atualizados e preparar a DPS em uma etapa.</p>}
            {localError && <p role="alert" className="api-message error">{localError} <a href="#/fiscal/nfse">Controle de homologação</a></p>}
            <details className="sale-fiscal-disclosure"><summary>O que falta para emitir</summary>
              <ul>{dps.pendencias_fiscais.map(p => <li key={p}>{p}</li>)}</ul>
            </details>
          </div>}
        </>}
    </section>}
    {local && <section className="sale-fiscal-stage">
      <h4>DPS local de homologação</h4>
      <p><strong>Número {local.numero} / Série {local.serie}</strong> · {money(local.total_servicos)}</p>
      <p role="status">Reserva de homologação, sem valor fiscal. Não gere outra DPS para esta venda.</p>
      {data.envio_teste_disponivel === true && <NfseHomologEmission record={local} />}
      {dps && <details className="sale-fiscal-disclosure">
        <summary>Validações e pendências para emitir</summary>
        <p>Estrutura da DPS validada · leiaute {dps.leiaute}. Assinatura fictícia e pacote de laboratório verificados.</p>
        <ul>{dps.pendencias_fiscais.map(p => <li key={p}>{p}</li>)}</ul>
      </details>}
      <button className="sale-fiscal-secondary" type="button" disabled={busy} onClick={async () => {
        setBusy(true); setLocalError('')
        try { const record = await getNfseLocalDps(prep.empresa_id, prep.pedido_id); if (!record) throw new Error('Registro não localizado. Consulte o suporte.'); setLocal(record) }
        catch (err) { setLocalError(err instanceof Error ? err.message : 'Consulta local indisponível.') }
        finally { setBusy(false) }
      }}>{busy ? 'Consultando…' : 'Consultar registro local'}</button>
      {localError && <p role="alert" className="api-message error">{localError}</p>}
    </section>}
    <p className="sale-fiscal-notice">{local
      ? (data.envio_teste_disponivel ? 'Somente homologação. Emissão fiscal de produção indisponível.' : 'A integração de emissão ainda não está habilitada.')
      : fast
        ? 'Validação e reserva locais de homologação. Nenhuma nota fiscal será emitida.'
        : data.aviso + ' A integração de emissão ainda não está habilitada. Ao fechar, a revisão não será gravada.'}</p>
  </div>
}
