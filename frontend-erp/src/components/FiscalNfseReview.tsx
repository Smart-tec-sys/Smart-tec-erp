import { useState } from 'react'
import { formatCurrency } from '../types/budget'
import { prepareNfse, validateNfseDps, reserveNfseLocalDps, getNfseLocalDps, type NfseLocalDps, type NfseDpsPreview, type NfseParty, type NfsePreparation, type NfseReview } from '../services/fiscalNfse'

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
  const params = data.parametros_nfse?.periodos.find(p =>
    p.estado === 'CONFIRMADO' && p.competencia === data.revisao?.competencia.slice(0, 7))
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
    {data.pode_revisar && !local && <form className="sale-fiscal-note" onChange={() => { setChanged(true); setError(''); invalidateDps() }} onSubmit={async e => {
      e.preventDefault()
      const form = new FormData(e.currentTarget)
      const value = (name: string) => String(form.get(name) ?? '').trim()
      const retention = value('retencao_iss')
      if ((retention !== 'RETIDO' && retention !== 'NAO_RETIDO') || form.get('confirmacao') !== 'on') {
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
      setBusy(true); setError(''); setChanged(true); invalidateDps()
      try {
        setData(await prepareNfse(prep.pedido_id, review, prep.empresa_id))
        setChanged(false)
      } catch (err) { setError(err instanceof Error ? err.message : 'Não foi possível conferir a revisão.') }
      finally { setBusy(false) }
    }}>
      <fieldset disabled={busy}>
        <legend>Dados do serviço</legend>
        <label>Competência<input name="competencia" type="date" required /></label>
        <div className="sale-fiscal-note-fields" style={{ gridColumn: 'auto', gridTemplateColumns: 'minmax(0, 1fr)' }}>
          <label>Município da prestação (IBGE)
            <input name="municipio_prestacao" value={municipality} onChange={e => setMunicipality(e.target.value)} inputMode="numeric" pattern="[0-9]{7}" maxLength={7} required />
          </label>
          {data.prestador.municipio_codigo_ibge && <button className="sale-fiscal-secondary" type="button" onClick={() => {
            setMunicipality(data.prestador.municipio_codigo_ibge!); setChanged(true); setError(''); invalidateDps()
          }}>Usar {data.prestador.cidade || 'município do prestador'}{data.prestador.uf ? '/' + data.prestador.uf : ''}</button>}
        </div>
        <label>Código de tributação nacional<input name="codigo_tributacao_nacional" defaultValue={hasProfile ? classification.codigo_tributacao_nacional || "" : ""} readOnly={hasProfile} inputMode="numeric" pattern="[0-9]{6}" maxLength={6} required /></label>
        <label>Retenção do ISS<select name="retencao_iss" required defaultValue="">
          <option value="" disabled>Selecione após conferência</option><option value="NAO_RETIDO">Não retido</option><option value="RETIDO">Retido</option>
        </select></label>
        <label>Discriminação dos serviços<textarea name="discriminacao" defaultValue={description} required maxLength={2000} /></label>
        <details className="sale-fiscal-disclosure">
          <summary>Outros códigos (se aplicáveis)</summary>
          <label>Código de tributação municipal<input name="codigo_tributacao_municipal" inputMode="numeric" pattern="[0-9]{3}" maxLength={3} /></label>
          <label>Código NBS<input name="codigo_nbs" defaultValue={hasProfile ? classification.codigo_nbs || "" : ""} readOnly={hasProfile} inputMode="numeric" pattern="[0-9]{9}" maxLength={9} /></label>
        </details>
        <label><input type="checkbox" name="confirmacao" required />Confirmo que os serviços desta prévia pertencem à mesma classificação fiscal e que conferi o código e a retenção.</label>
        <small>Se houver serviços de classificações diferentes, será necessário separá-los antes da emissão.</small>
      </fieldset>
      {error && <p className="api-message error" role="alert">{error}</p>}
      {reviewed && <p className="sale-fiscal-notice" role="status">Revisão local conferida quanto aos formatos, catálogo de códigos e dados da venda. Ainda não é uma nota fiscal nem validação oficial.</p>}
      <button className="sale-fiscal-primary" type="submit" disabled={busy}>{busy ? 'Conferindo…' : reviewed ? 'Conferir novamente' : 'Conferir revisão'}</button>
    </form>}
    {reviewed && !local && data.revisao && <section className="sale-fiscal-stage">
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
            {data.pode_reservar_dps_local && dps.parametros_recuperados && <button className="sale-fiscal-secondary" type="button" disabled={busy} onClick={async () => {
              if (!data.revisao) return
              setBusy(true); setLocalError('')
              try { setLocal(await reserveNfseLocalDps(prep.empresa_id, prep.pedido_id, data.revisao)) }
              catch (err) { setLocalError(err instanceof Error ? err.message : 'Não foi possível reservar. Consulte antes de repetir.') }
              finally { setBusy(false) }
            }}>Reservar DPS local de homologação</button>}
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
      <p role="status">Preparada localmente. Não assinada, não enviada e sem valor fiscal. Não gere outra DPS para esta venda.</p>
      <button className="sale-fiscal-secondary" type="button" disabled={busy} onClick={async () => {
        setBusy(true); setLocalError('')
        try { const record = await getNfseLocalDps(prep.empresa_id, prep.pedido_id); if (!record) throw new Error('Registro não localizado. Consulte o suporte.'); setLocal(record) }
        catch (err) { setLocalError(err instanceof Error ? err.message : 'Consulta local indisponível.') }
        finally { setBusy(false) }
      }}>{busy ? 'Consultando…' : 'Consultar registro local'}</button>
      {localError && <p role="alert" className="api-message error">{localError}</p>}
    </section>}
    <p className="sale-fiscal-notice">{data.aviso} A integração de emissão ainda não está habilitada.{!local && ' Ao fechar, a revisão não será gravada.'}</p>
  </div>
}
