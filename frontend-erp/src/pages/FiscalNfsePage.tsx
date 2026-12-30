import { useEffect, useRef, useState } from 'react'
import { getNfseParameters, saveNfseSequence, testNfseConnection, testNfseSignatureResponse, testNfseA1Signature, queryNfseApiContract, type NfseApiContract, type NfseEnvironment, type NfseLocalDps, type NfseSignatureLab, queryNfseDps, type NfseDpsQuery, type NfseConnectionDiagnostic, type NfseMunicipalQuery, type NfseParameters } from '../services/fiscalNfse'
import './FiscalPage.css'
import { NfseHomologEmission } from '../components/NfseHomologEmission'

function currentCompetence() {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit',
  }).formatToParts(new Date())
  return `${parts.find(p => p.type === 'year')?.value}-${parts.find(p => p.type === 'month')?.value}`
}

function municipalResult(query: NfseMunicipalQuery): string {
  switch (query.status) {
    case 'JSON_RECEBIDO': return 'Consulta municipal: API respondeu com JSON (HTTP 200).'
    case 'HTTP_NAO_OK': return `Consulta municipal: resposta HTTP ${query.codigo_http}; parâmetros não confirmados.`
    case 'RESPOSTA_INCOMPATIVEL': return 'Consulta municipal: resposta incompatível; parâmetros não confirmados.'
    case 'MUNICIPIO_PENDENTE': return 'Consulta municipal: confira o código IBGE da empresa.'
    case 'TLS_PENDENTE': return 'Consulta municipal não realizada: conexão TLS indisponível.'
    case 'SEM_RESPOSTA': return 'Consulta municipal sem resposta; tente novamente mais tarde.'
    default: return 'Consulta municipal ainda não habilitada.'
  }
}

function dpsResult(query: NfseDpsQuery): string {
  const prefix = `DPS ${query.numero} / ${query.serie}: `
  if (query.status === 'SEM_RESPOSTA') return prefix + 'consulta sem resposta; disponibilidade não confirmada.'
  if (query.codigo_http === 200) return prefix + 'HTTP 200, possível NFS-e existente. Não utilize este número sem conferência.'
  if (query.codigo_http === 404) return prefix + 'HTTP 404; a API não localizou o recurso consultado. Isso não confirma número livre.'
  return prefix + `HTTP ${query.codigo_http}; disponibilidade não confirmada.`
}

function NfseContractDiagnostic({ companyId, environment }: { companyId: number; environment: NfseEnvironment }) {
  const [busy, setBusy] = useState(false)
  const [data, setData] = useState<NfseApiContract | null>(null)
  const [error, setError] = useState('')
  const submitting = useRef(false)

  async function run() {
    if (submitting.current) return
    submitting.current = true
    setBusy(true); setData(null); setError('')
    try { setData(await queryNfseApiContract(companyId, environment)) }
    catch (e) { setError(e instanceof Error ? e.message : 'Documentação da API indisponível.') }
    finally { submitting.current = false; setBusy(false) }
  }

  return <details className="fiscal-v1-setup fiscal-v1-setup-compact" style={{marginBottom:16}}>
    <summary>Contrato da API de {environment === 'PRODUCAO' ? 'produção' : 'homologação'}</summary>
    <button type="button" className="fiscal-v1-add" disabled={busy} onClick={run}>
      {busy ? 'Consultando documentação…' : 'Verificar documentação oficial'}
    </button>
    {error && <p role="alert" className="fiscal-v1-error">{error}</p>}
    {data && <div role="status">
      <p>Documentação: {data.codigo_http_docs === null ? 'sem resposta' : 'HTTP ' + data.codigo_http_docs}.
        {data.codigo_http_inicializador !== null && ' Inicializador: HTTP ' + data.codigo_http_inicializador + '.'}
        {data.codigo_http_openapi !== null && ' Especificação: HTTP ' + data.codigo_http_openapi + '.'}</p>
      {data.status === 'OPENAPI_IDENTIFICADO' ? <>
        <p>Contrato {data.formato === 'OPENAPI_3' ? 'OpenAPI 3' : 'Swagger 2'} identificado.</p>
        <p>Base declarada: {data.base_documentada ?? 'não confirmada'}.</p>
        <p>Emissão: {data.rota_post_documentada ? 'POST ' + data.rota_post_documentada : 'rota não identificada'}.</p>
        <p>Consulta: {data.rota_head_documentada ? 'HEAD ' + data.rota_head_documentada : 'rota não identificada'}.</p>
        <p>Campo dpsXmlGZipB64: {data.campo_dps_gzip_documentado ? 'identificado no contrato' : 'não confirmado'}.</p>
      </> : <p>Contrato não identificado: {({
        SEM_RESPOSTA: 'sem resposta', HTTP_NAO_OK: 'resposta HTTP não OK',
        CONTEUDO_INCOMPATIVEL: 'formato ou conteúdo da documentação incompatível',
        HTML_SEM_REFERENCIA: 'HTML sem referência única e permitida ao OpenAPI',
        INICIALIZADOR_SEM_REFERENCIA: 'inicializador sem referência permitida ao OpenAPI',
        OPENAPI_NAO_IDENTIFICADO: 'especificação não reconhecida ou indisponível',
        OPENAPI_IDENTIFICADO: 'contrato identificado',
      })[data.detalhe_documentacao]}.</p>}
      <small>Informação documental; algoritmo, credenciamento e aceitação da DPS ainda não confirmados. Este diagnóstico não envia DPS.</small>
    </div>}
  </details>
}


function NfseDpsRemoteQuery({ record }: { record: NfseLocalDps }) {
  const [busy, setBusy] = useState(false)
  const [query, setQuery] = useState<NfseDpsQuery | null>(null)
  const [error, setError] = useState('')
  const submitting = useRef(false)

  async function run() {
    if (submitting.current) return
    submitting.current = true
    setBusy(true); setQuery(null); setError('')
    try {
      setQuery(await queryNfseDps(record.empresa_id, record.serie, Number(record.numero), true))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Consulta de DPS indisponível.')
    } finally {
      submitting.current = false; setBusy(false)
    }
  }

  return <div style={{display:'grid',gap:8,marginTop:8}}>
    <button type="button" className="fiscal-v1-add" disabled={busy} onClick={run}>
      {busy ? 'Consultando DPS…' : 'Consultar DPS na homologação'}
    </button>
    {error && <p role="alert" className="fiscal-v1-error">{error}</p>}
    {query && <div role="status">
      <p>{dpsResult(query)}</p>
      {query.sondagens_rotas.map(s => <p key={s.base}>
        <strong>{s.base}</strong> · {s.codigo_http == null ? 'sem resposta' : `HTTP ${s.codigo_http}`} · {
          s.estado === 'ERRO_FISCAL' ? 'JSON fiscal com erro' :
          s.estado === 'POSSIVEL_NFSE' ? 'possível NFS-e existente' :
          s.estado === 'JSON_RECEBIDO' ? 'JSON recebido, não confirmado' :
          s.estado === 'HTTP_SEM_JSON' ? 'sem JSON utilizável' : 'sem resposta'
        }{s.codigos_erro.length ? ' · ' + s.codigos_erro.join(', ') : ''}
      </p>)}
      <small>Consulta GET somente de leitura. Não confirma a rota de emissão nem autoriza reenvio.</small>
    </div>}
  </div>
}

function NfseA1Lab({ record }: { record: NfseLocalDps }) {
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(false)
  const [error, setError] = useState('')
  const submitting = useRef(false)
  async function run() {
    if (submitting.current) return
    submitting.current = true
    setBusy(true); setResult(false); setError('')
    try {
      await testNfseA1Signature(record.empresa_id, record)
      setResult(true)
    } catch (e) { setError(e instanceof Error ? e.message : 'Ensaio A1 indisponível.') }
    finally { submitting.current = false; setBusy(false) }
  }
  return <details className="fiscal-v1-setup fiscal-v1-setup-compact">
    <summary>Ensaio com certificado A1</summary>
    <p>Teste SHA-256 da DPS reservada em memória. Não grava assinatura, não envia documento e não consome número.</p>
    <button type="button" className="fiscal-v1-add" disabled={busy} onClick={run}>
      {busy ? 'Verificando assinatura…' : 'Ensaiar assinatura A1 — sem envio'}
    </button>
    {error && <p role="alert" className="fiscal-v1-error">{error}</p>}
    {result && <p role="status" className="fiscal-v1-success">A1 e assinatura SHA-256 verificados localmente, pacote preservado. Algoritmo da API ainda não confirmado. Nenhum XML assinado gravado ou enviado.</p>}
  </details>
}

export function FiscalNfsePage({ companyId, canEdit, technicalAdmin = false }: { companyId: number | undefined; canEdit: boolean; technicalAdmin?: boolean }) {
  const [data, setData] = useState<NfseParameters | null>(null)
  const [month, setMonth] = useState(currentCompetence)
  const [percent, setPercent] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [serie, setSerie] = useState('')
  const [sequence, setSequence] = useState('')
  const [sequenceConfirmed, setSequenceConfirmed] = useState(false)
  const [sequenceBusy, setSequenceBusy] = useState(false)
  const [sequenceError, setSequenceError] = useState('')
  const [diagnostic, setDiagnostic] = useState<NfseConnectionDiagnostic | null>(null)
  const [diagnosticBusy, setDiagnosticBusy] = useState(false)
  const [diagnosticError, setDiagnosticError] = useState('')
  const [lab, setLab] = useState<NfseSignatureLab | null>(null)
  const [labBusy, setLabBusy] = useState(false)
  const [labError, setLabError] = useState('')
  const labGeneration = useRef(0)
  const diagnosticGeneration = useRef(0)
  const dpsGeneration = useRef(0)
  const [dpsQuery, setDpsQuery] = useState<NfseDpsQuery | null>(null)
  const [dpsBusy, setDpsBusy] = useState(false)
  const [dpsError, setDpsError] = useState('')
  const validSequence = /^\d{1,5}$/.test(serie) && Number(serie) >= 1 && Number(serie) <= 49999 &&
    /^[1-9]\d{0,14}$/.test(sequence) && Number.isSafeInteger(Number(sequence))
  const production = data?.ambiente === 'PRODUCAO'
  const environment = production ? 'PRODUCAO' : 'HOMOLOGACAO'
  const control = data?.empresa_id === companyId ? (production ? data?.controle_producao : data?.controle_homologacao) : null
  const current = data?.periodos.find(p => p.competencia === month)
  const mei = data?.regime_tributario === 'MEI'
  const supported = mei || data?.regime_tributario === 'SIMPLES_NACIONAL'
  const fiscalReady = !!current && current.estado === 'CONFIRMADO'

  useEffect(() => {
    let active = true
    diagnosticGeneration.current += 1
    labGeneration.current += 1
    setLab(null); setLabBusy(false); setLabError('')
    dpsGeneration.current += 1
    setDpsQuery(null); setDpsBusy(false); setDpsError('')
    setSerie(''); setSequence(''); setSequenceConfirmed(false); setSequenceError('')
    setDiagnostic(null); setDiagnosticBusy(false); setDiagnosticError('')
    setData(null); setBusy(true); setError(''); setMessage('')
    if (!companyId) { setBusy(false); setError('Selecione a empresa ativa.'); return }
    getNfseParameters(companyId).then(result => {
      if (active) {
        setData(result)
        if (result.ambiente === 'PRODUCAO' && result.controle_producao?.serie == null) {
          setSerie('10001'); setSequence('1')
        }
      }
    }).catch(e => { if (active) setError(e.message) }).finally(() => { if (active) setBusy(false) })
    return () => { active = false; diagnosticGeneration.current += 1; labGeneration.current += 1; dpsGeneration.current += 1 }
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

  async function saveSequence(event: React.FormEvent) {
    event.preventDefault()
    if (!companyId || !data || !canEdit || !sequenceConfirmed || !control?.disponivel || dpsBusy || dpsQuery?.codigo_http === 200) return
    const s = Number(serie), n = Number(sequence)
    if (!/^\d{1,5}$/.test(serie) || !/^[1-9]\d{0,14}$/.test(sequence) || s < 1 || s > 49999 || !Number.isSafeInteger(n)) {
      setSequenceError('Informe uma série de 1 a 49999 e um próximo número válido.'); return
    }
    setSequenceBusy(true); setSequenceError('')
    try {
      const result = await saveNfseSequence(companyId, s, n, environment)
      setData(previous => previous ? { ...previous, [production ? 'controle_producao' : 'controle_homologacao']: result } : previous)
    } catch (e) { setSequenceError(e instanceof Error ? e.message : 'Não foi possível configurar a numeração.') }
    finally { setSequenceBusy(false) }
  }

  function changeSequence(setValue: (v: string) => void, value: string) {
    dpsGeneration.current += 1
    setValue(value); setDpsQuery(null); setDpsBusy(false); setDpsError(''); setSequenceConfirmed(false)
  }

  async function verifyDps() {
    if (!companyId || !canEdit || !control?.consulta_dps_disponivel ||
        control.cofre_a1_armazenado !== true || !validSequence || dpsBusy || sequenceBusy) return
    const request = ++dpsGeneration.current
    setDpsQuery(null); setDpsBusy(true); setDpsError(''); setSequenceConfirmed(false)
    try {
      const result = await queryNfseDps(companyId, Number(serie), Number(sequence))
      if (dpsGeneration.current === request) setDpsQuery(result)
    } catch (e) {
      if (dpsGeneration.current === request)
        setDpsError(e instanceof Error ? e.message : 'Não foi possível consultar a DPS.')
    } finally {
      if (dpsGeneration.current === request) setDpsBusy(false)
    }
  }

  async function verifyConnection() {
    if (!companyId || !canEdit || diagnosticBusy || !control?.diagnostico_conexao_disponivel ||
        control.cofre_a1_armazenado !== true) return
    const request = ++diagnosticGeneration.current
    setDiagnostic(null); setDiagnosticBusy(true); setDiagnosticError('')
    try {
      const result = await testNfseConnection(companyId)
      if (diagnosticGeneration.current === request) setDiagnostic(result)
    } catch (e) {
      if (diagnosticGeneration.current === request)
        setDiagnosticError(e instanceof Error ? e.message : 'Não foi possível verificar a conexão.')
    } finally {
      if (diagnosticGeneration.current === request) setDiagnosticBusy(false)
    }
  }

  async function runSignatureLab() {
    if (!companyId || !canEdit || labBusy || !control?.diagnostico_conexao_disponivel) return
    const request = ++labGeneration.current
    setLab(null); setLabBusy(true); setLabError('')
    try {
      const result = await testNfseSignatureResponse(companyId)
      if (labGeneration.current === request) setLab(result)
    } catch (e) {
      if (labGeneration.current === request)
        setLabError(e instanceof Error ? e.message : 'Ensaio local indisponível.')
    } finally {
      if (labGeneration.current === request) setLabBusy(false)
    }
  }

  return <main className="fiscal-v1">
    <header className="fiscal-v1-head"><h1>Notas fiscais de serviços</h1>
      <p>Emita suas notas pela venda. Configure os dados fiscais da empresa quando necessário.</p>
    </header>
    <section className="fiscal-v1-panel">
      <div className="fiscal-v1-selected-product">
        <div><strong>{production ? 'Emitir NFS-e' : technicalAdmin ? 'Preparação de NFS-e' : 'NFS-e indisponível'}</strong><small>{production ? 'Selecione a venda, confira e emita.' : technicalAdmin ? 'Homologação · sem valor fiscal' : 'Emissão real ainda não disponível.'}</small></div>
        <a className="fiscal-v1-save fiscal-v1-sales-link" href="#/vendas">Ir para vendas</a>
      </div>
      {production && !data?.emissao_habilitada && <p role="status" className="fiscal-v1-muted">{technicalAdmin ? 'Emissão em produção bloqueada.' : 'Emissão de NFS-e ainda indisponível.'}</p>}
      <h2>Parâmetros fiscais por competência</h2>
      <p>Configure os parâmetros da empresa. O ERP recupera os dados nas vendas do mesmo mês.</p>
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
                placeholder="Alíquota nominal confirmada" onChange={e => { setPercent(e.target.value); setConfirmed(false); setMessage('') }} />
            </label>}
          </div>
          <p role="status" className={fiscalReady ? 'fiscal-v1-success' : 'fiscal-v1-muted'}>
            {fiscalReady ? 'Parâmetros confirmados nesta competência.' : current?.sem_estimativa_tributos && !mei ? 'Revisão necessária: a modalidade sem estimativa não é permitida para ME/EPP (E0712).' : current ? 'Revisão necessária: confira os parâmetros da empresa.' : 'Competência ainda não configurada.'}
          </p>
          {supported && canEdit && <>
            <label style={{display:'flex',alignItems:'flex-start',gap:8,marginBottom:14}}>
              <input type="checkbox" style={{width:'auto',marginTop:3}} checked={confirmed} required disabled={busy} onChange={e => setConfirmed(e.target.checked)} />
              Confirmo que os parâmetros informados são aplicáveis à empresa nesta competência.
            </label>
            <button className="fiscal-v1-save" type="submit" disabled={busy || !confirmed || !month || (!mei && !percent.trim())}>{busy ? 'Salvando…' : 'Salvar parâmetros'}</button>
          </>}
          {!canEdit && <p>Somente administrador pode confirmar os parâmetros fiscais.</p>}
          {!supported && <p>Confira o regime e os dados da empresa antes de configurar a NFS-e.</p>}
        </form>
      </>}
      {!data && busy && <p role="status">Carregando configuração…</p>}
      {technicalAdmin && <details className="fiscal-v1-setup fiscal-v1-setup-compact">
        <summary>Limites do desenvolvimento</summary>
        <p>Conferência local dos serviços e parâmetros fiscais. Numeração, documentos e retornos isolados por ambiente. {production ? (data?.emissao_habilitada ? 'Produção habilitada explicitamente para esta empresa.' : 'Emissão em produção bloqueada.') : 'Homologação sem valor fiscal.'}</p>
      </details>}
    </section>
    {control?.disponivel && (production || technicalAdmin) && <section className="fiscal-v1-panel">
      <h2>{technicalAdmin ? (production ? 'Controle de produção' : 'Controle de homologação') : 'Configuração de emissão'}</h2>
      {technicalAdmin && <p>{control.aviso}</p>}
      <p>{technicalAdmin ? 'Certificado A1 no cofre:' : 'Certificado digital:'} <strong>{control.cofre_a1_armazenado === true ? (technicalAdmin ? 'Envelope armazenado (não validado)' : 'Cadastrado (será validado na emissão)') : control.cofre_a1_armazenado === false ? 'Não encontrado' : 'Disponibilidade não verificada'}</strong></p>
      {!production && technicalAdmin && canEdit && control.diagnostico_conexao_disponivel === true && control.cofre_a1_armazenado === true && <div className="fiscal-v1-selected-product" style={{display:'grid',gap:8,marginBottom:16}}>
        <p>Verifica o A1, a conexão segura e, quando habilitada, a resposta da consulta municipal em homologação. Não envia documentos fiscais.</p>
        <button type="button" className="fiscal-v1-add" disabled={diagnosticBusy} onClick={verifyConnection}>
          {diagnosticBusy ? 'Verificando conexão…' : 'Verificar conexão de teste'}
        </button>
        {diagnosticError && <p role="alert" className="fiscal-v1-error">{diagnosticError}</p>}
        {diagnostic && diagnostic.empresa_id === companyId && <>
          <p role="status" className={diagnostic.tls_estabelecido ? 'fiscal-v1-success' : 'fiscal-v1-error'}>
            A1 validado (ICP-Brasil e revogação). {diagnostic.tls_estabelecido ? 'Conexão TLS estabelecida.' : 'Conexão TLS indisponível.'}
          </p>
          {diagnostic.consulta_municipal && <p role="status">{municipalResult(diagnostic.consulta_municipal)}</p>}
          <small>Credenciamento individual e autorização de emissão ainda não verificados. Este diagnóstico não envia DPS.</small>
        </>}
      </div>}
      {technicalAdmin && canEdit && companyId && control.consulta_dps_disponivel === true && control.cofre_a1_armazenado === true &&
        <NfseContractDiagnostic key={`${companyId}/${environment}`} companyId={companyId} environment={environment} />}
      {!production && technicalAdmin && canEdit && control.diagnostico_conexao_disponivel === true && <details className="fiscal-v1-setup fiscal-v1-setup-compact" style={{marginBottom:16}}>
        <summary>Ensaio de assinatura e retorno</summary>
        <p>Teste local com dados fictícios. Não usa o A1 real, não envia DPS nem reserva números.</p>
        <button type="button" className="fiscal-v1-add" disabled={labBusy} onClick={runSignatureLab}>
          {labBusy ? 'Executando ensaio…' : 'Executar ensaio local'}
        </button>
        {labError && <p role="alert" className="fiscal-v1-error">{labError}</p>}
        {lab?.empresa_id === companyId && <>
          <p role="status" className="fiscal-v1-success">Ensaio concluído: assinaturas SHA-1 e SHA-256 e pacote da DPS verificados com certificado fictício.</p>
          <p>Retorno compatível, rejeição e resultado incerto simulados. Resultado incerto exige consulta antes de qualquer reenvio.</p>
          <small>O padrão de assinatura da API ainda precisa ser confirmado. Este ensaio não autoriza NFS-e.</small>
        </>}
      </details>}
      {control.serie != null ? <>
        <p>Série <strong>{control.serie}</strong> · Próximo número local <strong>{control.proximo_numero}</strong></p>
        {!control.contexto_valido && <p role="alert" className="fiscal-v1-error">O cadastro do prestador mudou. A sequência está bloqueada para revisão administrativa.</p>}
      </> : canEdit ? <form onSubmit={saveSequence}>
        <div className="fiscal-v1-grid">
          <label>Série da DPS (API)<input value={serie} onChange={e => changeSequence(setSerie, e.target.value)} inputMode="numeric" maxLength={5} required disabled={sequenceBusy || dpsBusy} /></label>
          <label>Próximo número da DPS{production ? ' de produção' : ' de teste'}<input value={sequence} onChange={e => changeSequence(setSequence, e.target.value)} inputMode="numeric" maxLength={15} required disabled={sequenceBusy || dpsBusy} /></label>
        </div>
        {production
          ? <p>O ERP sugere uma série própria. Antes de gravar, consulta a SEFIN Nacional com seu certificado A1; cada DPS será verificada novamente antes do envio. Uma consulta não comprova que toda a série esteja livre.</p>
          : <p>Configuração única de homologação. O número da última NFS-e não define a sequência da DPS.</p>}
        {!production && control.consulta_dps_disponivel === true && control.cofre_a1_armazenado === true && <>
          <button type="button" className="fiscal-v1-add" disabled={!validSequence || dpsBusy || sequenceBusy} onClick={verifyDps}>
            {dpsBusy ? 'Consultando número…' : 'Consultar número de teste'}
          </button>
          <p className="fiscal-v1-muted">Consulta nacional somente de leitura. Não reserva número nem emite nota.</p>
          {dpsError && <p role="alert" className="fiscal-v1-error">{dpsError}</p>}
          {dpsQuery && <p role="status" className="fiscal-v1-muted">{dpsResult(dpsQuery)}</p>}
        </>}
        <label style={{display:'flex',alignItems:'flex-start',gap:8,marginBottom:14}}>
          <input type="checkbox" style={{width:'auto',marginTop:3}} checked={sequenceConfirmed} onChange={e => setSequenceConfirmed(e.target.checked)} required disabled={sequenceBusy || dpsBusy || dpsQuery?.codigo_http === 200}/>
          {production ? 'Autorizo o ERP a consultar e iniciar esta sequência própria, se não existir NFS-e para a DPS inicial. A sequência não poderá ser reiniciada por esta tela.' :
            'Confirmo que a série e o número estão livres no ambiente de homologação. A sequência não poderá ser reiniciada por esta tela.'}
        </label>
        {sequenceError && <p role="alert" className="fiscal-v1-error">{sequenceError}</p>}
        <button className="fiscal-v1-save" type="submit" disabled={!sequenceConfirmed || sequenceBusy || dpsBusy || dpsQuery?.codigo_http === 200 || !validSequence}>{sequenceBusy ? 'Salvando…' : production ? 'Verificar e configurar numeração' : 'Configurar numeração de teste'}</button>
      </form> : <p>Numeração {production ? 'de produção' : 'de teste'} ainda não configurada. Solicite a um administrador.</p>}
      <h3>{technicalAdmin ? 'DPS locais recentes' : 'Documentos recentes'}</h3>
      {control.registros.length ? <div className="fiscal-v1-selected-product" style={{display:'grid',gap:12}}>
        {control.registros.map(r => <div key={`${r.empresa_id}/${r.pedido_id}/${r.serie}/${r.numero}`}><strong>{technicalAdmin ? `DPS ${r.numero} / ${r.serie}` : `Venda #${r.pedido_id}`}</strong><small>{technicalAdmin ? `Venda #${r.pedido_id} · Reserva local de ${production ? 'produção' : 'homologação'}` : 'Documento fiscal em acompanhamento'}</small>
          {canEdit && <NfseHomologEmission record={r} enabled={production ? control.emissao_habilitada === true : control.envio_teste_disponivel === true} />}
          {!production && canEdit && !control.envio_teste_disponivel && control.contexto_valido && control.diagnostico_conexao_disponivel === true && control.cofre_a1_armazenado === true && <NfseA1Lab record={r} />}
          {!production && canEdit && !control.envio_teste_disponivel && control.contexto_valido && control.cofre_a1_armazenado === true &&
            (control.consulta_dps_disponivel === true
              ? <NfseDpsRemoteQuery record={r} />
              : <small>Consulta externa de homologação indisponível.</small>)}
        </div>)}
      </div> : <p>{technicalAdmin ? 'Nenhuma DPS local registrada.' : 'Nenhum documento registrado.'}</p>}
      <a className="fiscal-v1-add" href="#/vendas">Ir para vendas</a>
    </section>}
  </main>
}
