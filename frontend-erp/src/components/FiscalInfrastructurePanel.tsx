import { prepareCentralFiscalEstablishment, type FiscalCentralEstablishment } from '../services/fiscalInfrastructure'
import { useEffect, useRef, useState } from 'react'
import { FiscalGuidedReview } from './FiscalGuidedReview'
import { FiscalNfePreview } from './FiscalNfePreview'
import { emitReviewedNfe } from '../services/fiscalReviewedEmission'
import { formatCurrency } from '../types/budget'
import { canAutoOpenNfeReview, fiscalFlowPresentation } from '../services/fiscalFlowPresentation'
import {
  analyzeNcm, approveNcm, createFiscalEstablishment, getFiscalCertificate, listFiscalEstablishments,
  saveFiscalDraft, getExistingSaleNfe, updateOfficialNcm, uploadFiscalCertificate,
  updateFiscalEstablishment, syncFiscalMunicipality, configureFiscalNumbering, generateFiscalXml, validateFiscalXml, signFiscalXml,
  diagnoseFiscalWsdl, fiscalEmissionState, emitFiscalHomologation, consultFiscalHomologation, emitFiscalProduction, consultFiscalProduction, recoverFiscalHomologation217, downloadFiscalAuthorizedXml, downloadFiscalDanfe,
  type FiscalDocumentSummary, type FiscalEmissionState, type FiscalEstablishment, type FiscalTaxReview, type FiscalXmlDraft, type NcmAnalysis, type NcmCharacteristics,
} from '../services/fiscalInfrastructure'
import {
  prepareSaleFiscal, type FiscalDestinationInput, type FiscalDocumentType, type FiscalPreparation,
  type FiscalCompositionInput, type FiscalServiceReviewInput,
} from '../services/fiscal'

function tipoComReemissaoNfe(tipo: FiscalDocumentType): 'NFE' | 'NFCE' {
  if (tipo === 'NFSE') throw new Error('Reemissão de NFS-e ainda não está disponível.')
  return tipo
}

export function FiscalInfrastructurePanel({ saleId, type, preparation }: {
  saleId: number; type: FiscalDocumentType; preparation: FiscalPreparation
}) {
  const [establishments, setEstablishments] = useState<FiscalEstablishment[]>([])
  const [central, setCentral] = useState<FiscalCentralEstablishment | null>(null)
  const [selected, setSelected] = useState('')
  const [loadingEstablishments, setLoadingEstablishments] = useState(type === 'NFE')
  const [showPreparation, setShowPreparation] = useState(false)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [analysis, setAnalysis] = useState<NcmAnalysis | null>(null)
  const [analyzedProduct, setAnalyzedProduct] = useState<number | null>(null)
  const [characteristics, setCharacteristics] = useState<NcmCharacteristics | null>(null)
  const [classificationTarget, setClassificationTarget] = useState<{ id: number; description: string } | null>(null)
  const classificationRef = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    if (classificationTarget) {
      classificationRef.current?.scrollIntoView({ block: 'nearest' })
      classificationRef.current?.querySelector('summary')?.focus()
    }
  }, [classificationTarget])
  const [scopedPreparation, setScopedPreparation] = useState<FiscalPreparation | null>(null)
  const [preparingSale, setPreparingSale] = useState(false)
  const [document, setDocument] = useState<FiscalDocumentSummary | null>(null)
  const [recoveredTotal, setRecoveredTotal] = useState<string | null>(null)
  const [xmlDraft, setXmlDraft] = useState<{ draft: FiscalXmlDraft; fundamento: string; itens: FiscalTaxReview[] } | null>(null)
  const [emission, setEmission] = useState<FiscalEmissionState | null>(null)
  const [fiscalDestination, setFiscalDestination] = useState<FiscalDestinationInput | null>(null)
  const [serviceReviews, setServiceReviews] = useState<FiscalServiceReviewInput[]>([])
  const [fiscalComposition, setFiscalComposition] = useState<FiscalCompositionInput | null>(null)
  const selectionRequest = useRef(0)
  const selectedRef = useRef('')
  const autoPrepared = useRef(new Set<string>())
  const current = establishments.find(est => String(est.id) === selected)
  const producao = document?.ambiente === 'PRODUCAO'
  async function run(action: () => Promise<string>) {
    setBusy(true); setError(''); setMessage('')
    try { setMessage(await action()) } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }
  function value(data: FormData, key: string) { return String(data.get(key) ?? '').trim() }
  async function selectEstablishment(value: string) {
    selectedRef.current = value
    setSelected(value)
    setScopedPreparation(null)
    setClassificationTarget(null); setAnalysis(null); setCharacteristics(null); setAnalyzedProduct(null)
    setDocument(null)
    setRecoveredTotal(null)
    setXmlDraft(null)
    setEmission(null)
    setFiscalDestination(null)
    setServiceReviews([])
    setFiscalComposition(null)
    const requestId = ++selectionRequest.current
    if (!value) { setPreparingSale(false); return }
    setPreparingSale(true)
    setError('')
    try {
      const prepared = await prepareSaleFiscal(saleId, type, Number(value))
      const old = type === 'NFE' ? await getExistingSaleNfe(saleId, Number(value), String(prepared.empresa_id)) : null
      if (requestId !== selectionRequest.current || selectedRef.current !== value) return
      setScopedPreparation(prepared)
      if (old) {
        setDocument(old.documento); setRecoveredTotal(old.total_fiscal)
        if (['ASSINADO', 'AUTORIZADO', 'REJEITADO'].includes(old.documento.status)) {
          const state = await fiscalEmissionState(old.documento.id, String(prepared.empresa_id))
          if (requestId === selectionRequest.current && selectedRef.current === value) setEmission(state)
        }
      }
    } catch (e) {
      if (requestId === selectionRequest.current) setError(e instanceof Error ? e.message : String(e))
    } finally {
      if (requestId === selectionRequest.current) setPreparingSale(false)
    }
  }
  useEffect(() => {
    let active = true
    if (type !== 'NFE') return
    listFiscalEstablishments().then(list => {
      if (!active) return
      if (list.some(est => est.empresa_id !== preparation.empresa_id)) throw new Error('Estabelecimento incompatível com a empresa da venda.')
      setEstablishments(list)
      if (list.length === 1 && !selectedRef.current) void selectEstablishment(String(list[0].id))
    }).catch(err => { if (active) setError(err instanceof Error ? err.message : String(err)) })
      .finally(() => { if (active) setLoadingEstablishments(false) })
    return () => { active = false }
  }, [saleId, type, preparation.empresa_id])
  async function openDraft() {
    if (type === 'NFSE' || !scopedPreparation || scopedPreparation.estabelecimento_id !== Number(selected)) {
      throw new Error('Atualize a preparação para o estabelecimento selecionado antes de abrir a nota.')
    }
    const result = await saveFiscalDraft(
      saleId, Number(selected), type, scopedPreparation.referencia_preparacao,
      fiscalDestination ?? undefined, serviceReviews, undefined, fiscalComposition ?? undefined,
    )
    setDocument(result); setShowPreparation(false); setRecoveredTotal(null)
    if (['ASSINADO', 'AUTORIZADO', 'REJEITADO'].includes(result.status)) {
      setEmission(await fiscalEmissionState(result.id, String(scopedPreparation.empresa_id)))
    }
    return result.status === 'PREPARADO' ? 'Dados recuperados da venda.' : 'Documento existente recuperado.'
  }
  useEffect(() => {
    if (type !== 'NFE' || !scopedPreparation || !selected || document || busy || preparingSale || loadingEstablishments ||
        scopedPreparation.estabelecimento_id !== Number(selected) || scopedPreparation.pedido_id !== saleId ||
        scopedPreparation.empresa_id !== preparation.empresa_id || scopedPreparation.tipo_documento !== type ||
        !canAutoOpenNfeReview(scopedPreparation)) return
    const key = scopedPreparation.referencia_preparacao
    if (autoPrepared.current.has(key)) return
    autoPrepared.current.add(key)
    // Apenas cria/recupera a preparação idempotente, sem reservar número ou transmitir.
    void run(openDraft)
  }, [type, scopedPreparation, selected, document, busy, preparingSale, loadingEstablishments, saleId, preparation.empresa_id])
  const activePreparation = scopedPreparation ?? preparation
  const pending = document?.pendencias ?? activePreparation.pendencias
  const actionablePending = pending.filter(p => !['TRIBUTACAO_ITEM_PENDENTE', 'REVISAO_FISCAL_COMPLETA',
    'INTEGRACAO_INDISPONIVEL', 'PRODUCAO_BLOQUEADA'].includes(p.codigo))
  const presentation = fiscalFlowPresentation(document, emission, !!xmlDraft, showPreparation)
  const { authorized, stage, canEditPreparation } = presentation
  const documentLabel = type === 'NFE' ? 'NF-e' : type === 'NFCE' ? 'NFC-e' : 'NFS-e'
  const stageRef = useRef<HTMLDivElement>(null)
  const lastStage = useRef(stage)
  const hasDraft = !!xmlDraft
  const lastDraft = useRef(hasDraft)
  useEffect(() => {
    if (lastStage.current !== stage || lastDraft.current !== hasDraft) {
      lastStage.current = stage
      lastDraft.current = hasDraft
      stageRef.current?.scrollIntoView({ block: 'nearest' })
      stageRef.current?.focus({ preventScroll: true })
    }
  }, [stage, hasDraft])
  useEffect(() => {
    if (error) stageRef.current?.scrollIntoView({ block: 'nearest' })
  }, [error])
  const needsComposition = !!scopedPreparation?.itens_fora_escopo_detalhes.length
  const snapshotMatches = !document || document.referencia_preparacao === scopedPreparation?.referencia_preparacao
  const fiscalTotal = recoveredTotal ?? (snapshotMatches ? activePreparation.total_fiscal_nfe : null)
  const classificationPanel = <details ref={classificationRef} className="sale-fiscal-disclosure" open={classificationTarget ? true : undefined}>
    <summary>Classificação assistida de mercadorias (NCM)</summary>
    <p>Use os dados técnicos reais do produto. A aprovação atualiza o NCM do produto e seu cadastro fiscal; não altera preços ou quantidades.</p>
    <button type="button" disabled={busy} onClick={() => void run(async () => {
      const result = await updateOfficialNcm()
      return `Tabela oficial: ${result.versao} · ${result.codigos} códigos. Nenhum produto alterado.`
    })}>Atualizar tabela oficial NCM</button>
    <form key={classificationTarget?.id ?? "manual"} onSubmit={e => {
      e.preventDefault(); const data = new FormData(e.currentTarget)
      setAnalysis(null); setCharacteristics(null); setAnalyzedProduct(null)
      void run(async () => {
        const id = Number(value(data, 'produto_id'))
        const specs: NcmCharacteristics = {
          descricao: value(data, 'descricao'), composicao: value(data, 'composicao'),
          finalidade: value(data, 'finalidade'), tipo: value(data, 'tipo'), funcionamento: value(data, 'funcionamento'),
        }
        const result = await analyzeNcm(id, specs)
        setAnalysis(result); setCharacteristics(specs); setAnalyzedProduct(id)
        return `Classificação: ${result.situacao}${result.codigo ? ` · ${result.codigo}` : ''}. Sugestão não é aprovação fiscal.`
      })
    }}>
      <label>ID do produto (não serviço)<input name="produto_id" type="number" min={1} required defaultValue={classificationTarget?.id} readOnly={!!classificationTarget} /></label>
      {(['descricao', 'composicao', 'finalidade', 'tipo', 'funcionamento'] as const).map(field =>
        <label key={field}>{field}<input name={field} required minLength={3} maxLength={1000} defaultValue={field === "descricao" ? classificationTarget?.description : undefined} /></label>)}
      <button type="submit" disabled={busy}>Analisar sem alterar produto</button>
    </form>
    {analysis && <>
      <p>{analysis.motivo}</p>
      <ul>{analysis.sugestoes.map((item, index) => <li key={`${item.codigo}-${index}`}>
        NCM {item.codigo} — exige conferência e aprovação.
      </li>)}</ul>
      {analysis.versao_id && characteristics && analyzedProduct && <form onSubmit={e => {
        e.preventDefault(); const data = new FormData(e.currentTarget)
        const version = analysis.versao_id
        void run(async () => {
          if (!version) throw new Error('Analise o produto novamente.')
          await approveNcm(analyzedProduct, version, value(data, 'codigo'), characteristics, value(data, 'justificativa'))
          setAnalysis(null)
          // Atualize o snapshot da nota somente depois da aprovação explícita.
          try {
            if (selected && scopedPreparation) {
              const refreshed = await prepareSaleFiscal(saleId, type, Number(selected), fiscalDestination ?? undefined, serviceReviews, fiscalComposition ?? undefined)
              setScopedPreparation(refreshed)
              if (document && refreshed.referencia_preparacao !== document.referencia_preparacao) {
                setDocument(null); setXmlDraft(null); setEmission(null); setShowPreparation(false)
              }
            }
          } catch {
            return 'NCM aprovado e registrado. Atualize os dados da venda antes de continuar a nota.'
          }
          setClassificationTarget(null)
          return 'Aprovação fiscal registrada e dados da venda atualizados. Nenhuma nota transmitida.'
        })
      }}>
        <label>NCM conferido<input name="codigo" pattern="[0-9]{8}" required maxLength={8} /></label>
        <label>Fundamentação fiscal<textarea name="justificativa" minLength={10} required maxLength={2000} /></label>
        <label><input type="checkbox" required />Confirmo a revisão técnica e autorizo atualizar o NCM deste produto no cadastro fiscal.</label>
        <button type="submit" disabled={busy}>Registrar aprovação fiscal</button>
      </form>}
    </>}
    </details>
  return <div className="sale-fiscal-flow" aria-busy={busy || preparingSale || loadingEstablishments}>
    <div className="sale-fiscal-stage" ref={stageRef} tabIndex={-1}>
      <div className="sale-fiscal-stage-title">
        <h3>{authorized ? `${documentLabel} autorizada` : stage === 'prepare' ? 'Dados da nota fiscal' : stage === 'review' ? 'Conferência da NF-e' : 'Situação da NF-e'}</h3>
        {document && <span className="sale-fiscal-status" data-authorized={authorized}>{authorized ? 'Autorizada' : emission?.emissao?.status === 'REJEITADA' ? 'Rejeitada' : emission?.emissao?.status === 'INCONCLUSIVA' ? 'Retorno inconclusivo' : document.status === 'PREPARADO' ? 'Rascunho' : document.status === 'VALIDADO' ? 'Validada' : document.status === 'ASSINADO' ? 'Assinada' : document.status}</span>}
      </div>
      {fiscalTotal !== null && <div className="sale-fiscal-total"><span>Total fiscal previsto</span><strong>{formatCurrency(Number(fiscalTotal))}</strong></div>}
      <p className="sale-fiscal-muted">{current ? `${current.nome} · ` : ''}{document?.ambiente === 'PRODUCAO' || (!document && activePreparation.ambiente_configurado === 'PRODUCAO') ? 'Produção — valor fiscal real' : document?.ambiente === 'HOMOLOGACAO' || activePreparation.ambiente_configurado === 'HOMOLOGACAO' ? 'Homologação — sem valor fiscal' : 'Ambiente a confirmar'}</p>
      {busy && <p className="sale-fiscal-notice" role="status">Processando operação fiscal…</p>}
      {message && <p className="sale-fiscal-notice" role="status">{message}</p>}
      {error && <p role="alert" className="api-message error">{error}</p>}
      {!authorized && pending.length > 0 && <details className="sale-fiscal-disclosure sale-fiscal-pending" key={activePreparation.referencia_preparacao}>
        <summary>{actionablePending.length ? `${actionablePending.length} ponto(s) a revisar` : 'Informações técnicas da preparação'}</summary>
        <ul>{pending.map((item, index) => <li key={`${item.codigo}-${item.campo}-${index}`}>{item.mensagem}</li>)}</ul>
      </details>}
    </div>
    {document?.status === 'PREPARADO' && <button className="sale-fiscal-secondary" type="button" disabled={busy} onClick={() => setShowPreparation(v => !v)}
      aria-expanded={showPreparation}>{showPreparation ? 'Ocultar preparação anterior' : 'Rever preparação'}</button>}
    {canEditPreparation && <section className="sale-fiscal-stage">
    {loadingEstablishments ? <p role="status">Consultando estabelecimentos…</p> : (!current || establishments.length !== 1 || type !== 'NFE') && <>
      <label>Estabelecimento<select value={selected} disabled={busy || preparingSale} onChange={e => void selectEstablishment(e.target.value)}>
        <option value="">Selecione</option>
        {establishments.map(est => <option key={est.id} value={est.id}>{est.nome} · {est.cnpj}</option>)}
      </select></label>
      <button className="sale-fiscal-secondary" type="button" disabled={busy} onClick={() => void run(async () => {
        const list = await listFiscalEstablishments()
        if (list.some(est => est.empresa_id !== preparation.empresa_id)) throw new Error('Estabelecimento incompatível com a empresa da venda.')
        setEstablishments(list)
        if (list.length === 1 && !selectedRef.current) await selectEstablishment(String(list[0].id))
        return 'Estabelecimentos consultados.'
      })}>Consultar estabelecimentos</button>
    </>}
    <details className="sale-fiscal-disclosure" open={!loadingEstablishments && !establishments.length ? true : undefined}>
      <summary>Configurações fiscais e certificado</summary>
      <p>Somente OWNER/ADMIN. Use estas configurações quando houver uma pendência. Certificado A3 e emissão NFS-e/NFC-e ainda dependem de adaptadores próprios.</p>
    <details className="sale-fiscal-disclosure"><summary>Dados do estabelecimento</summary>
    {selected && <button type="button" disabled={busy || preparingSale} onClick={() => void run(async () => {
      const dados = await prepareCentralFiscalEstablishment()
      const atual = establishments.find(est => String(est.id) === selected)

      if (!atual || dados.empresa_id !== preparation.empresa_id ||
          dados.estabelecimento_id !== Number(selected) ||
          dados.cnpj !== atual.cnpj) {
        throw new Error('Cadastro central incompatível com o estabelecimento.')
      }

      const cfg = structuredClone(atual.configuracao) as Record<string, unknown>
      const endereco = cfg.endereco as Record<string, unknown>
      const centralEndereco = dados.configuracao.endereco as Record<string, unknown>

      if (!endereco || !centralEndereco ||
          endereco.uf !== centralEndereco.uf ||
          endereco.cidade !== centralEndereco.cidade ||
          endereco.cep !== centralEndereco.cep) {
        throw new Error('Confira a correspondência dos endereços fiscais.')
      }

      if (!/^[0-9]{7}$/.test(String(centralEndereco.codigo_municipio ?? ''))) {
        throw new Error('Código IBGE ausente ou inválido.')
      }

      if (endereco.codigo_municipio) {
        if (endereco.codigo_municipio !== centralEndereco.codigo_municipio) {
          throw new Error('Códigos IBGE divergentes. Necessária revisão.')
        }
        return 'Código IBGE já atualizado.'
      }



      if (!window.confirm('Completar o código IBGE do estabelecimento com os dados do cadastro central?')) {
        return 'Atualização cancelada.'
      }

      await syncFiscalMunicipality(Number(selected))
      setEstablishments(await listFiscalEstablishments())
      await selectEstablishment(selected)
      return 'Código IBGE atualizado com sucesso.'
    })}>Atualizar dados da empresa</button>}
    {!selected && <>
      <button type="button" disabled={busy} onClick={() => void run(async () => {
        const dados = await prepareCentralFiscalEstablishment()
        if (dados.empresa_id !== preparation.empresa_id) {
          throw new Error('Empresa incompatível com a venda.')
        }
        if (dados.estabelecimento_id !== null) {
          setCentral(null)
          setEstablishments(await listFiscalEstablishments())
          await selectEstablishment(String(dados.estabelecimento_id))
          return 'Estabelecimento existente localizado e preservado.'
        }
        setCentral(dados)
        return 'Dados da empresa recuperados. Confira antes de salvar.'
      })}>Utilizar dados da empresa</button>

      {central && <form onSubmit={e => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        void run(async () => {
          const revisado = await prepareCentralFiscalEstablishment()
          if (JSON.stringify(revisado) !== JSON.stringify(central)) {
            throw new Error('Cadastro alterado. Consulte novamente os dados.')
          }
          const cfg = structuredClone(central.configuracao)
          cfg.indicador_ie = value(data, 'indicador_ie')
          const documentos = (cfg.documentos ?? {}) as Record<string, Record<string, unknown>>
          cfg.documentos = {
            ...documentos,
            NFE: {
              ...documentos.NFE,
              ambiente: value(data, 'ambiente'),
              serie: value(data, 'serie'),
              natureza_operacao: value(data, 'natureza'),
              provedor: 'sefaz_sp',
              proximo_numero: null,
            },
          }
          const est = await createFiscalEstablishment(central.cnpj, central.nome, cfg)
          setEstablishments(await listFiscalEstablishments())
          setCentral(null)
          await selectEstablishment(String(est.id))
          return 'Estabelecimento criado com dados do cadastro central.'
        })
      }}>
        <h4>Configuração fiscal integrada</h4>
        <p>{central.nome} · {central.cnpj}</p>
        <p>Regime: {String(central.configuracao.regime_tributario ?? 'Pendente')}</p>
        <p>IE: {String(central.configuracao.inscricao_estadual ?? 'Pendente')}</p>
        <label>Condição perante o ICMS
          <select name="indicador_ie" required defaultValue="">
            <option value="">Selecione após conferência</option>
            <option value="CONTRIBUINTE">Contribuinte</option>
            <option value="ISENTO">Isento</option>
          </select>
        </label>
        <label>Natureza da operação
          <input name="natureza" required maxLength={60} />
        </label>
        <label>Série NF-e
          <input name="serie" type="number" min={1} max={899}
            defaultValue={String((central.configuracao.documentos as Record<string, Record<string, unknown>>)?.NFE?.serie ?? '')}
            required />
        </label>
        <label>Ambiente fiscal<select name="ambiente" required defaultValue="HOMOLOGACAO">
          <option value="HOMOLOGACAO">Homologação — sem valor fiscal</option>
          <option value="PRODUCAO">Produção — valor fiscal real</option>
        </select></label>
        <label><input type="checkbox" required />Conferi os dados cadastrais e fiscais da empresa.</label>
        <button type="submit" disabled={busy}>Salvar configuração fiscal integrada</button>
      </form>}
    </>}
    <form key={selected} onSubmit={e => {
      e.preventDefault(); const data = new FormData(e.currentTarget)
      void run(async () => {
        const cfg: unknown = JSON.parse(value(data, 'configuracao'))
        if (!cfg || Array.isArray(cfg) || typeof cfg !== 'object') throw new Error('Configuração deve ser um objeto JSON.')
        const est = selected
          ? await updateFiscalEstablishment(Number(selected), value(data, 'cnpj'), value(data, 'nome'), cfg as Record<string, unknown>)
          : await createFiscalEstablishment(value(data, 'cnpj'), value(data, 'nome'), cfg as Record<string, unknown>)
        setEstablishments(await listFiscalEstablishments()); await selectEstablishment(String(est.id))
        return 'Estabelecimento configurado. Série/numeração exigem configuração específica e revisão.'
      })
    }}>
      <h4>{selected ? 'Configurar estabelecimento' : 'Novo estabelecimento'}</h4>
      <label>CNPJ<input name="cnpj" pattern="[0-9]{14}" maxLength={14} defaultValue={current?.cnpj} readOnly={!!selected} required /></label>
      <label>Razão social<input name="nome" defaultValue={current?.nome} required minLength={2} maxLength={255} /></label>
      <label>Configuração fiscal estruturada (JSON, sem senhas)<textarea name="configuracao" defaultValue={JSON.stringify(current?.configuracao ?? {}, null, 2)} required /></label>
      <button disabled={busy} type="submit">Salvar configuração</button>
    </form>
    </details>
    <details className="sale-fiscal-disclosure"><summary>Série e numeração</summary>
    <form onSubmit={e => {
      e.preventDefault(); const data = new FormData(e.currentTarget)
      void run(async () => {
        await configureFiscalNumbering(Number(selected), value(data, 'ambiente'), Number(value(data, 'serie')), Number(value(data, 'numero')))
        return 'Série configurada. Nenhum número reservado. Revisar histórico antes do uso real.'
      })
    }}>
      <h4>Nova série NF-e</h4>
      <label>Ambiente<select name="ambiente"><option value="HOMOLOGACAO">Homologação</option><option value="PRODUCAO">Produção (requer revisão e autorização)</option></select></label>
      <label>Série<input name="serie" type="number" min={0} max={999} required /></label>
      <label>Próximo número conferido<input name="numero" type="number" min={1} max={999999999} required /></label>
      <button type="submit" disabled={busy || !selected}>Configurar nova série</button>
    </form>
    </details>
    <details className="sale-fiscal-disclosure"><summary>Certificado A1</summary>
    <form onSubmit={e => {
      e.preventDefault(); const form = e.currentTarget; const data = new FormData(form)
      const file = data.get('arquivo'); const password = String(data.get('senha') ?? '')
      form.reset()
      void run(async () => {
        if (!(file instanceof File) || !selected) throw new Error('Selecione estabelecimento e arquivo A1.')
        await uploadFiscalCertificate(Number(selected), file, password)
        return 'Certificado validado e armazenado criptografado. Nenhuma nota transmitida.'
      })
    }}>
      <h4>Certificado A1</h4>
      <label>Arquivo .pfx/.p12<input name="arquivo" type="file" accept=".pfx,.p12" required disabled={busy} /></label>
      <label>Senha do A1<input name="senha" type="password" autoComplete="new-password" maxLength={1024} disabled={busy} /></label>
      <p>Arquivo e senha são usados somente no envio seguro; não são salvos no navegador nem devolvidos pela API.</p>
      <button type="submit" disabled={busy || !selected}>Importar A1 com segurança</button>
      <button type="button" disabled={busy || !selected} onClick={() => void run(async () => {
        const result = await getFiscalCertificate(Number(selected))
        return `Certificado: ${result.situacao}${result.valido_ate ? ` · Validade: ${result.valido_ate}` : ''}`
      })}>Verificar certificado</button>
    </form>
    </details>
    {classificationPanel}
    </details>
    {preparingSale && <p role="status">Conferindo a venda para o estabelecimento selecionado...</p>}
    {selected && (!scopedPreparation || showPreparation) && !preparingSale && <button className="sale-fiscal-secondary" type="button" disabled={busy} onClick={() => void run(async () => {
      const preparada = await prepareSaleFiscal(saleId, type, Number(selected), fiscalDestination ?? undefined, serviceReviews, fiscalComposition ?? undefined)
      setScopedPreparation(preparada)
      if (document && preparada.referencia_preparacao !== document.referencia_preparacao) {
        setDocument(null); setXmlDraft(null); setEmission(null); setShowPreparation(false)
      }
      return 'Dados da venda conferidos novamente.'
    })}>Atualizar dados da venda</button>}
    {scopedPreparation && <div className="sale-fiscal-items">
      <h4>Mercadorias</h4>
      {scopedPreparation.itens.map(item => <div key={item.item_id} className="sale-fiscal-item">
        <div><strong>{item.descricao || 'Sem descrição'}</strong><small>{item.quantidade_fiscal ?? item.quantidade ?? '—'} {item.unidade_fiscal ?? item.unidade ?? ''}</small></div>
        <strong>{item.subtotal_comercial === null ? '—' : formatCurrency(Number(item.subtotal_comercial))}</strong>
      </div>)}
    </div>}
    {scopedPreparation?.pendencias.some(item => item.codigo === 'DESTINATARIO_REQUER_ESCOLHA') &&
      scopedPreparation.estabelecimento_id === Number(selected) && <form onSubmit={e => {
        e.preventDefault(); const data = new FormData(e.currentTarget)
        void run(async () => {
          const destinatario: FiscalDestinationInput = {
            nome: value(data, 'dest_nome'), documento: value(data, 'dest_documento'),
            logradouro: value(data, 'dest_logradouro'), numero: value(data, 'dest_numero'),
            bairro: value(data, 'dest_bairro'), cidade: value(data, 'dest_cidade'),
            estado: value(data, 'dest_estado'), cep: value(data, 'dest_cep'),
            complemento: value(data, 'dest_complemento') || null,
            codigo_municipio: value(data, 'dest_codigo_municipio'),
            indicador_ie: value(data, 'dest_indicador_ie') as FiscalDestinationInput['indicador_ie'],
            inscricao_estadual: value(data, 'dest_ie') || null,
          }
          const preparada = await prepareSaleFiscal(
            saleId, type, Number(selected), destinatario, serviceReviews, fiscalComposition ?? undefined,
          )
          setFiscalDestination(destinatario); setScopedPreparation(preparada)
          setDocument(null); setXmlDraft(null); setEmission(null)
          return 'Destinatário fiscal revisado sem alterar cliente, comissão ou valores comerciais.'
        })
      }}>
        <h4>Destinatário fiscal da revenda</h4>
        <p>Informe e confira os dados fiscais do destinatário. Esta revisão não altera o cliente comercial, comissão, itens ou valores da venda.</p>
        <label>Razão social<input name="dest_nome" required maxLength={255} /></label>
        <label>CPF/CNPJ<input name="dest_documento" required minLength={11} maxLength={18} /></label>
        <label>Logradouro<input name="dest_logradouro" required maxLength={255} /></label>
        <label>Número<input name="dest_numero" required maxLength={30} /></label>
        <label>Complemento<input name="dest_complemento" maxLength={150} /></label>
        <label>Bairro<input name="dest_bairro" required maxLength={100} /></label>
        <label>Cidade<input name="dest_cidade" required maxLength={100} /></label>
        <label>UF<input name="dest_estado" required pattern="[A-Z]{2}" maxLength={2} /></label>
        <label>CEP<input name="dest_cep" required pattern="[0-9]{5}-?[0-9]{3}" /></label>
        <label>Código IBGE do município<input name="dest_codigo_municipio" required pattern="[0-9]{7}" maxLength={7} /></label>
        <label>Condição perante a IE<select name="dest_indicador_ie" required defaultValue="">
          <option value="" disabled>Selecione após conferência</option>
          <option value="1">Contribuinte ICMS</option><option value="2">Contribuinte isento</option>
          <option value="9">Não contribuinte</option>
        </select></label>
        <label>Inscrição estadual, quando aplicável<input name="dest_ie" maxLength={14} /></label>
        <label><input type="checkbox" required />Confirmei os dados do destinatário com a documentação fiscal.</label>
        <button type="submit" disabled={busy || preparingSale}>Revisar destinatário fiscal</button>
      </form>}
    {scopedPreparation && (scopedPreparation.itens_fora_escopo_detalhes.length > 0 || type === 'NFE') &&
      scopedPreparation.estabelecimento_id === Number(selected) && <details className="sale-fiscal-disclosure" open={needsComposition && !fiscalComposition && serviceReviews.length === 0}>
      <summary>{needsComposition ? 'Revisar instalação e composição fiscal' : 'Composição fiscal (se necessária)'}</summary>
      <form onSubmit={e => {
        e.preventDefault(); const data = new FormData(e.currentTarget)
        void run(async () => {
          const revisao = scopedPreparation.itens_fora_escopo_detalhes.map(item => ({
            item_id: item.item_id,
            encaminhamento: value(data, `instalacao_${item.item_id}`) as FiscalServiceReviewInput['encaminhamento'],
            fundamento: value(data, `fundamento_${item.item_id}`),
          }))
          const incluirComissao = data.get('incluir_comissao_revenda') === 'on'
          const itensServico = scopedPreparation.itens_fora_escopo_detalhes
            .filter(item => data.get(`ratear_instalacao_${item.item_id}`) === 'on')
            .map(item => item.item_id)
          const ratearDesconto = data.get('ratear_desconto_venda') === 'on'
          const compor = incluirComissao || itensServico.length > 0 || ratearDesconto
          const fundamento = value(data, 'fundamento_composicao')
          if (compor && data.get('confirmacao_composicao') !== 'on') {
            throw new Error('Confirme a aprovação expressa da composição fiscal.')
          }
          if (compor && fundamento.length < 20) {
            throw new Error('Fundamente a composição fiscal com pelo menos 20 caracteres.')
          }
          if (itensServico.length && data.get('confirmacao_sem_nfse') !== 'on') {
            throw new Error('Confirme que as instalações selecionadas não foram documentadas em NFS-e.')
          }
          const composicao: FiscalCompositionInput | undefined = compor ? {
            incluir_comissao_revenda: incluirComissao,
            itens_servico_para_rateio: itensServico,
            ratear_desconto_venda: ratearDesconto,
            confirmacao_responsavel_fiscal: true,
            confirmacao_sem_nfse: itensServico.length > 0,
            fundamento,
          } : undefined
          const preparada = await prepareSaleFiscal(
            saleId, type, Number(selected), fiscalDestination ?? undefined, revisao, composicao,
          )
          setServiceReviews(revisao); setFiscalComposition(composicao ?? null); setScopedPreparation(preparada)
          setDocument(null); setXmlDraft(null); setEmission(null)
          return compor
            ? 'Composição aprovada registrada apenas na preparação fiscal; os valores comerciais da venda permanecem inalterados.'
            : 'Revisão das instalações registrada sem presumir sua classificação ou tributação.'
        })
      }}>
        <p>Selecione o encaminhamento após análise responsável. A composição não define NCM, CFOP, ISS, retenção ou tributação.
          A confirmação de ausência de NFS-e é manual; esta versão não consulta prestadores externos.</p>
        {scopedPreparation.itens_fora_escopo_detalhes.map(item => {
          const antiga = serviceReviews.find(review => review.item_id === item.item_id)
          return <fieldset key={item.item_id}>
            <legend>Item #{item.item_id} · {item.descricao ?? 'Instalação'} · subtotal comercial {item.subtotal_comercial ?? 'não informado'}</legend>
            <label>Encaminhamento<select name={`instalacao_${item.item_id}`} required defaultValue={antiga?.encaminhamento ?? item.encaminhamento_revisado ?? ''}>
              <option value="" disabled>Selecione após revisão</option>
              <option value="PENDENTE">Aguardando decisão do responsável fiscal</option>
              <option value="MERCADORIA_NFE">Avaliar como mercadoria em NF-e</option>
              <option value="SERVICO_NFSE">Avaliar como serviço em NFS-e</option>
            </select></label>
            <label>Fundamento da revisão<input name={`fundamento_${item.item_id}`} required minLength={20} maxLength={2000}
              defaultValue={antiga?.fundamento ?? item.fundamento_revisao ?? ''} /></label>
            {type === 'NFE' && <label>
              <input type="checkbox" name={`ratear_instalacao_${item.item_id}`}
                defaultChecked={fiscalComposition?.itens_servico_para_rateio.includes(item.item_id) ?? item.incorporado_em_nfe} />
              Incluir este valor no rateio das mercadorias desta NF-e
            </label>}
          </fieldset>
        })}
        {type === 'NFE' && <fieldset>
          <legend>Composição fiscal explícita</legend>
          <details className="sale-fiscal-disclosure" open={fiscalComposition?.incluir_comissao_revenda || fiscalComposition?.ratear_desconto_venda || undefined}>
            <summary>Comissão da revenda e desconto (se houver)</summary>
          <label><input type="checkbox" name="incluir_comissao_revenda"
            defaultChecked={fiscalComposition?.incluir_comissao_revenda ?? false} />
            Incorporar a comissão de revenda salva na venda ao valor fiscal das mercadorias
          </label>
          <label><input type="checkbox" name="ratear_desconto_venda"
            defaultChecked={fiscalComposition?.ratear_desconto_venda ?? false} />
            Ratear explicitamente o desconto geral salvo na venda entre as mercadorias desta NF-e
          </label>
          </details>
          <label>Fundamento da composição
            <textarea name="fundamento_composicao" minLength={20} maxLength={2000}
              defaultValue={fiscalComposition?.fundamento ?? ''} />
          </label>
          <label><input type="checkbox" name="confirmacao_composicao"
            defaultChecked={!!fiscalComposition} />
            Aprovo expressamente esta composição como responsável fiscal (OWNER/ADMIN)
          </label>
          <label><input type="checkbox" name="confirmacao_sem_nfse"
            defaultChecked={!!fiscalComposition?.confirmacao_sem_nfse} />
            Confirmo que nenhuma instalação selecionada foi documentada separadamente em NFS-e
          </label>
        </fieldset>}
        <button type="submit" disabled={busy || preparingSale}>Salvar revisão</button>
      </form></details>}
    {scopedPreparation?.composicao_fiscal && <p role="status">
      Composição aprovada; valores comerciais preservados.
    </p>}
    {!document && (type !== 'NFSE' ? <button className="sale-fiscal-primary" type="button" disabled={busy || preparingSale || !selected || !scopedPreparation ||
      scopedPreparation.estabelecimento_id !== Number(selected) || scopedPreparation.pedido_id !== saleId ||
      scopedPreparation.tipo_documento !== type || preparation.pedido_id !== saleId ||
      preparation.tipo_documento !== type}
      onClick={() => void run(openDraft)}>Abrir conferência da nota</button>
      : <p role="status">Persistência de NFS-e ainda não está disponível nesta infraestrutura.</p>)}
    </section>}
    {document && <div className="sale-fiscal-document"><strong>{document.numero === null ? 'Numeração ainda não reservada' : `${documentLabel} nº ${document.numero} · Série ${document.serie}`}</strong><small>{document.ambiente === 'PRODUCAO' ? 'Produção — valor fiscal real' : 'Homologação — sem valor fiscal'}</small></div>}
    {document && presentation.showTaxReview && type === 'NFE' && scopedPreparation && document.ambiente !== scopedPreparation.ambiente_configurado &&
      <p className="api-message error" role="alert">O ambiente do documento diverge da preparação atual. Reveja a preparação antes de continuar.</p>}
    {document && document.status === 'PREPARADO' && !showPreparation && type === 'NFE' && scopedPreparation && document.ambiente === scopedPreparation.ambiente_configurado && <div hidden={!presentation.showTaxReview}>
      {current && <FiscalGuidedReview key={document.id} documentId={document.id} preparation={scopedPreparation} configuracao={current.configuracao} onReviewPreparation={item => {
          if (!item?.cadastro_id) { setShowPreparation(true); return }
          setAnalysis(null); setCharacteristics(null); setAnalyzedProduct(null)
          setClassificationTarget({ id: item.cadastro_id, description: item.descricao ?? '' })
        }}
        busy={busy} onGenerate={(input, fundamento, itens) => void run(async () => {
          setXmlDraft(null)
          const draft = await generateFiscalXml(document.id, input, String(scopedPreparation.empresa_id))
          setXmlDraft({ draft, fundamento, itens })
          return 'Nota pronta para conferência final. Nenhuma nota transmitida.'
        })} />}
      {presentation.showTaxReview && classificationTarget && classificationPanel}
      <details className="sale-fiscal-disclosure"><summary>Revisão fiscal avançada (JSON)</summary>
      <form onSubmit={e => {
        e.preventDefault(); const data = new FormData(e.currentTarget)
        const doc = document
        void run(async () => {
          setXmlDraft(null)
          const parsed: unknown = JSON.parse(value(data, 'revisao'))
          if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('Revisão fiscal deve ser um objeto JSON.')
          const input = parsed as Record<string, unknown>
          if (input.revisao_fiscal_confirmada !== true || typeof input.fundamento_revisao !== 'string' || !Array.isArray(input.itens)) {
            throw new Error('Informe confirmação, fundamento e tributação de todos os itens.')
          }
          const itens: FiscalTaxReview[] = input.itens.map((item: unknown) => {
            if (!item || typeof item !== 'object' || Array.isArray(item)) throw new Error('Revisão de item inválida.')
            const x = item as Record<string, unknown>
            if (typeof x.item_id !== 'number' || typeof x.cfop !== 'string' ||
                typeof x.cst_csosn !== 'string' || typeof x.origem !== 'string') {
              throw new Error('Informe item_id, CFOP, CST/CSOSN e origem de cada item.')
            }
            return { item_id: x.item_id, cfop: x.cfop, cst_csosn: x.cst_csosn, origem: x.origem }
          })
          const draft = await generateFiscalXml(doc.id, input, String(scopedPreparation.empresa_id))
          setXmlDraft({ draft, fundamento: input.fundamento_revisao, itens })
          return 'Rascunho gerado. Confira integralmente o XML e os tributos antes de validar.'
        })
      }}>
        <h4>Gerar XML NF-e para revisão</h4>
        <p>Informe a revisão fiscal estruturada, inclusive grupos de impostos, totais e pagamento. Não serão presumidos tributos.
          A operação com serviços ou destinatário de revenda permanece bloqueada para revisão.</p>
        <label>Revisão fiscal (JSON, sem senhas)<textarea name="revisao" required rows={10} /></label>
        <button type="submit" disabled={busy}>Gerar rascunho {producao ? 'de produção' : 'de homologação'}</button>
      </form></details></div>}
    {document && xmlDraft && presentation.showXmlReview && scopedPreparation &&
      <form onSubmit={e => {
        e.preventDefault()
        const confirmed = new FormData(e.currentTarget).get('autorizacao_envio') === 'on'
        const empresaId = String(scopedPreparation.empresa_id)
        void run(() => emitReviewedNfe(document, xmlDraft.draft, xmlDraft.fundamento, xmlDraft.itens,
          empresaId, confirmed, {
            validate: validateFiscalXml, sign: signFiscalXml, state: fiscalEmissionState,
            sendProduction: emitFiscalProduction, sendHomologation: emitFiscalHomologation,
          }, {
            onValidated: result => { setDocument(result); setXmlDraft(null) },
            onSigned: setDocument, onState: setEmission,
          }))
      }}>
        <FiscalNfePreview xml={xmlDraft.draft.xml} />
        <details className="sale-fiscal-disclosure">
          <summary>XML integral e identificação técnica</summary>
          <label>XML não assinado para conferência<textarea readOnly rows={12} value={xmlDraft.draft.xml} /></label>
          <p>SHA-256: <code>{xmlDraft.draft.xml_sha256}</code></p>
        </details>
        <label><input name="autorizacao_envio" type="checkbox" required />Conferi a nota e o XML, assumo a revisão tributária e {producao ? 'autorizo sua transmissão real à SEFAZ-SP, com efeitos fiscais.' : 'autorizo a transmissão exclusivamente em homologação.'}</label>
        <div className="sale-fiscal-actions">
          <button type="submit" disabled={busy}>{producao ? 'Emitir NF-e' : 'Emitir NF-e em homologação'}</button>
          <button className="sale-fiscal-secondary" type="button" disabled={busy} onClick={() => setXmlDraft(null)}>Editar dados da nota</button>
        </div>
      </form>}
    {document && !snapshotMatches && !authorized && !emission?.emissao && <p role="alert">Existe documento numerado associado a uma preparação anterior. Consulte a situação antes de qualquer nova emissão.</p>}
    {document && snapshotMatches && presentation.showSignature && scopedPreparation &&
      <button type="button" disabled={busy} onClick={() => void run(async () => {
        const result = await signFiscalXml(document.id, String(scopedPreparation.empresa_id))
        setDocument(result)
        const estado = await fiscalEmissionState(document.id, String(scopedPreparation.empresa_id))
        setEmission(estado)
        return 'XML assinado. A nota ainda não foi transmitida ou autorizada.'
      })}>Concluir assinatura</button>}
    {document && ['ASSINADO', 'AUTORIZADO', 'REJEITADO'].includes(document.status) && scopedPreparation && <>
      <button className={emission ? "sale-fiscal-secondary" : "sale-fiscal-primary"} type="button" disabled={busy} onClick={() => void run(async () => {
        const estado = await fiscalEmissionState(document.id, String(scopedPreparation.empresa_id))
        setEmission(estado); return estado.aviso
      })}>Atualizar situação da NF-e</button>
      {emission && <p role="status">{emission.aviso}
        {emission.emissao && ` Situação: ${emission.emissao.status} · ${emission.emissao.motivo_sefaz || 'sem resposta conclusiva'}.`}
      </p>}
      {producao && emission?.xml_assinado_sha256 && <details className="sale-fiscal-disclosure"><summary>Identificação do XML assinado</summary><code>{emission.xml_assinado_sha256}</code></details>}
      {emission && snapshotMatches && presentation.showTransmission && <form key={`${document.id}-${document.ambiente}`} onSubmit={e => {
        e.preventDefault()
        void run(async () => {
          setEmission(null)
          const resultado = producao
            ? await emitFiscalProduction(document.id, String(scopedPreparation.empresa_id), emission.xml_assinado_sha256 ?? '')
            : await emitFiscalHomologation(document.id, String(scopedPreparation.empresa_id))
          setEmission({ ...emission, emissao: resultado })
          return resultado.aviso || `Retorno SEFAZ: ${resultado.status}.`
        })
      }}>
        <label><input type="checkbox" required />{producao ? 'Autorizo a transmissão real desta NF-e à SEFAZ-SP, com valor fiscal e efeitos legais.' : 'Autorizo o envio desta NF-e exclusivamente à homologação da SEFAZ-SP.'}</label>
        <button type="submit" disabled={busy}>{producao ? 'Emitir NF-e real' : 'Emitir NF-e em homologação'}</button>
      </form>}
      {emission?.consulta_habilitada && emission.emissao?.status === 'INCONCLUSIVA' &&
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const resultado = await (producao ? consultFiscalProduction : consultFiscalHomologation)(document.id, String(scopedPreparation.empresa_id))
          setEmission({ ...emission, emissao: resultado })
          return resultado.aviso || `Consulta SEFAZ: ${resultado.status}.`
        })}>Consultar chave sem retransmitir</button>}
      {!producao && emission?.recuperacao_habilitada && emission.emissao?.status === 'INCONCLUSIVA' &&
        emission.emissao.codigo_sefaz === '217' && <form onSubmit={e => {
          e.preventDefault()
          void run(async () => {
            setEmission({ ...emission, recuperacao_habilitada: false })
            const resultado = await recoverFiscalHomologation217(document.id, String(scopedPreparation.empresa_id))
            const estado = await fiscalEmissionState(document.id, String(scopedPreparation.empresa_id))
            setEmission(estado)
            return resultado.aviso || `Retorno SEFAZ: ${resultado.status}.`
          })
        }}>
          <p>NF-e não localizada. Recuperação única, exclusivamente em homologação, após nova consulta da mesma chave.</p>
          <label><input type="checkbox" required />Autorizo uma nova tentativa do mesmo XML assinado, somente se a nova consulta confirmar o retorno 217.</label>
          <button type="submit" disabled={busy}>Recuperar emissão de homologação (217)</button>
        </form>}
      {!producao && emission?.consulta_habilitada && emission.emissao?.status === 'INCONCLUSIVA' &&
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const resultado = await diagnoseFiscalWsdl(document.id, String(scopedPreparation.empresa_id))
          return Object.entries(resultado).map(([nome, info]) =>
            `${nome}: HTTP ${info.http ?? '-'}; WSDL ${info.wsdl ? 'sim' : 'nao'}; SOAP12 ${info.soap12_acao ? 'sim' : 'nao'}; erro ${info.erro ?? '-'}; TLS ${info.codigo_tls ?? '-'}`
          ).join(' | ')
        })}>Diagnosticar acesso SEFAZ (sem envio)</button>}
      {emission?.emissao && presentation.showDownloads && <div className="sale-fiscal-authorized">
        <p><strong>NF-e autorizada pela SEFAZ.</strong>{emission.emissao.protocolo && <><br />Protocolo: {emission.emissao.protocolo}</>}</p>
        <div className="sale-fiscal-actions">
        <button className="sale-fiscal-secondary" type="button" disabled={busy} onClick={() => void run(async () => {
          await downloadFiscalAuthorizedXml(document.id, String(scopedPreparation.empresa_id))
          return 'XML autorizado baixado.'
        })}>Baixar XML autorizado</button>
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          await downloadFiscalDanfe(document.id, String(scopedPreparation.empresa_id))
          return 'DANFE baixado.'
        })}>Baixar DANFE</button>
        </div>
      </div>}
      {!authorized && !producao && emission?.emissao?.pode_reemitir && document && scopedPreparation && type !== 'NFSE' && <form onSubmit={e => {
        e.preventDefault(); const data = new FormData(e.currentTarget)
        const fundamento = value(data, 'fundamento_reemissao')
        void run(async () => {
          const reissueType = tipoComReemissaoNfe(type)
          const nova = await saveFiscalDraft(
            saleId, Number(selected), reissueType, scopedPreparation.referencia_preparacao,
            fiscalDestination ?? undefined, serviceReviews,
            { documentoId: document.id, fundamento }, fiscalComposition ?? undefined,
          )
          setDocument(nova); setRecoveredTotal(null); setXmlDraft(null); setEmission(null)
          return `Nova revisão fiscal preparada como documento #${nova.id}; o documento rejeitado foi preservado.`
        })
      }}>
        <label>Correção realizada para tratar a rejeição<input name="fundamento_reemissao" required minLength={20} maxLength={2000} /></label>
        <label><input type="checkbox" required />Confirmei a causa da rejeição e revisei a correção antes de preparar outra tentativa.</label>
        <button type="submit" disabled={busy}>Preparar reemissão após rejeição corrigível</button>
      </form>}
    </>}
  </div>
}


