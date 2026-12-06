import { useRef, useState } from 'react'
import {
  analyzeNcm, approveNcm, createFiscalEstablishment, getFiscalCertificate, listFiscalEstablishments,
  saveFiscalDraft, updateOfficialNcm, uploadFiscalCertificate,
  updateFiscalEstablishment, configureFiscalNumbering,
  type FiscalEstablishment, type NcmAnalysis, type NcmCharacteristics,
} from '../services/fiscalInfrastructure'
import { prepareSaleFiscal, type FiscalDocumentType, type FiscalPreparation } from '../services/fiscal'

export function FiscalInfrastructurePanel({ saleId, type, preparation }: {
  saleId: number; type: FiscalDocumentType; preparation: FiscalPreparation
}) {
  const [establishments, setEstablishments] = useState<FiscalEstablishment[]>([])
  const [selected, setSelected] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [analysis, setAnalysis] = useState<NcmAnalysis | null>(null)
  const [analyzedProduct, setAnalyzedProduct] = useState<number | null>(null)
  const [characteristics, setCharacteristics] = useState<NcmCharacteristics | null>(null)
  const [scopedPreparation, setScopedPreparation] = useState<FiscalPreparation | null>(null)
  const [preparingSale, setPreparingSale] = useState(false)
  const [document, setDocument] = useState<{ id: number; status: string; numero: number | null } | null>(null)
  const selectionRequest = useRef(0)
  const selectedRef = useRef('')
  const current = establishments.find(est => String(est.id) === selected)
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
    setDocument(null)
    const requestId = ++selectionRequest.current
    if (!value) return
    setPreparingSale(true)
    setError('')
    try {
      const prepared = await prepareSaleFiscal(saleId, type, Number(value))
      if (requestId === selectionRequest.current && selectedRef.current === value) setScopedPreparation(prepared)
    } catch (e) {
      if (requestId === selectionRequest.current) setError(e instanceof Error ? e.message : String(e))
    } finally {
      if (requestId === selectionRequest.current) setPreparingSale(false)
    }
  }
  return <details>
    <summary>Infraestrutura fiscal — configuração autorizada</summary>
    <p>Somente OWNER/ADMIN. Requer instalação da migration aprovada. Não transmite notas.
      Certificado A3 e emissão NFS-e/NFC-e ainda dependem de adaptadores próprios.</p>
    <button type="button" disabled={busy} onClick={() => void run(async () => {
      setEstablishments(await listFiscalEstablishments()); return 'Estabelecimentos consultados.'
    })}>Consultar estabelecimentos</button>
    <label>Estabelecimento<select value={selected} disabled={busy || preparingSale} onChange={e => void selectEstablishment(e.target.value)}>
      <option value="">Selecione</option>
      {establishments.map(est => <option key={est.id} value={est.id}>{est.nome} · {est.cnpj}</option>)}
    </select></label>
    <form key={selected} onSubmit={e => {
      e.preventDefault(); const data = new FormData(e.currentTarget)
      void run(async () => {
        const cfg: unknown = JSON.parse(value(data, 'configuracao'))
        if (!cfg || Array.isArray(cfg) || typeof cfg !== 'object') throw new Error('Configuração deve ser um objeto JSON.')
        const est = selected
          ? await updateFiscalEstablishment(Number(selected), value(data, 'cnpj'), value(data, 'nome'), cfg as Record<string, unknown>)
          : await createFiscalEstablishment(value(data, 'cnpj'), value(data, 'nome'), cfg as Record<string, unknown>)
        setEstablishments(await listFiscalEstablishments()); setSelected(String(est.id))
        return 'Estabelecimento configurado. Série/numeração exigem configuração específica e revisão.'
      })
    }}>
      <h4>{selected ? 'Configurar estabelecimento' : 'Novo estabelecimento'}</h4>
      <label>CNPJ<input name="cnpj" pattern="[0-9]{14}" maxLength={14} defaultValue={current?.cnpj} readOnly={!!selected} required /></label>
      <label>Razão social<input name="nome" defaultValue={current?.nome} required minLength={2} maxLength={255} /></label>
      <label>Configuração fiscal estruturada (JSON, sem senhas)<textarea name="configuracao" defaultValue={JSON.stringify(current?.configuracao ?? {}, null, 2)} required /></label>
      <button disabled={busy} type="submit">Salvar configuração</button>
    </form>
    <form onSubmit={e => {
      e.preventDefault(); const data = new FormData(e.currentTarget)
      void run(async () => {
        await configureFiscalNumbering(Number(selected), value(data, 'ambiente'), Number(value(data, 'serie')), Number(value(data, 'numero')))
        return 'Série configurada. Nenhum número reservado. Revisar histórico antes do uso real.'
      })
    }}>
      <h4>Nova série NF-e</h4>
      <label>Ambiente<select name="ambiente"><option value="HOMOLOGACAO">Homologação</option><option value="PRODUCAO">Produção (transmissão bloqueada)</option></select></label>
      <label>Série<input name="serie" type="number" min={0} max={999} required /></label>
      <label>Próximo número conferido<input name="numero" type="number" min={1} max={999999999} required /></label>
      <button type="submit" disabled={busy || !selected}>Configurar nova série</button>
    </form>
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
    <h4>Classificação assistida de mercadorias</h4>
    <button type="button" disabled={busy} onClick={() => void run(async () => {
      const result = await updateOfficialNcm()
      return `Tabela oficial: ${result.versao} · ${result.codigos} códigos. Nenhum produto alterado.`
    })}>Atualizar tabela oficial NCM</button>
    <form onSubmit={e => {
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
      <label>ID do produto (não serviço)<input name="produto_id" type="number" min={1} required /></label>
      {(['descricao', 'composicao', 'finalidade', 'tipo', 'funcionamento'] as const).map(field =>
        <label key={field}>{field}<input name={field} required minLength={3} maxLength={1000} /></label>)}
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
          setAnalysis(null); return 'Aprovação registrada com responsável e versão. Cadastro original preservado.'
        })
      }}>
        <label>NCM conferido<input name="codigo" pattern="[0-9]{8}" required maxLength={8} /></label>
        <label>Fundamentação fiscal<textarea name="justificativa" minLength={10} required maxLength={2000} /></label>
        <label><input type="checkbox" required />Confirmo revisão técnica e responsabilidade pela classificação.</label>
        <button type="submit" disabled={busy}>Registrar aprovação fiscal</button>
      </form>}
    </>}
    {preparingSale && <p role="status">Conferindo a venda para o estabelecimento selecionado...</p>}
    {scopedPreparation && <p role="status">
      Preparação vinculada à venda #{scopedPreparation.pedido_id}, estabelecimento #{scopedPreparation.estabelecimento_id};
      referência {scopedPreparation.referencia_preparacao.slice(0, 12)}… · {scopedPreparation.pendencias.length} pendência(s).
      Nenhuma numeração foi reservada.
    </p>}
    {type !== 'NFSE' ? <button type="button" disabled={busy || preparingSale || !selected || !scopedPreparation ||
      scopedPreparation.estabelecimento_id !== Number(selected) || scopedPreparation.pedido_id !== saleId ||
      scopedPreparation.tipo_documento !== type || preparation.pedido_id !== saleId ||
      preparation.tipo_documento !== type}
      onClick={() => void run(async () => {
        if (!scopedPreparation || scopedPreparation.estabelecimento_id !== Number(selected)) {
          throw new Error('Atualize a preparação para o estabelecimento selecionado antes de salvar.')
        }
        const result = await saveFiscalDraft(saleId, Number(selected), type, scopedPreparation.referencia_preparacao)
        setDocument(result)
        return `Documento fiscal #${result.id} preparado e persistido (${result.status}). Sem XML, numeração reservada, assinatura ou autorização.`
      })}>{document ? `Documento #${document.id} preparado` : `Salvar preparação ${type === 'NFE' ? 'NF-e' : 'NFC-e'} auditável`}</button>
      : <p role="status">Persistência de NFS-e ainda não está disponível nesta infraestrutura.</p>}
    {document && <p>Documento #{document.id} · {document.status} · número não reservado · transmissão desabilitada.</p>}
    {busy && <p role="status">Processando operação fiscal...</p>}
    {message && <p role="status">{message}</p>}
    {error && <p role="alert" className="api-message error">{error}</p>}
  </details>
}
