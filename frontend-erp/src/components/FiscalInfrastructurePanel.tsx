import { prepareCentralFiscalEstablishment, type FiscalCentralEstablishment } from '../services/fiscalInfrastructure'
import { useEffect, useRef, useState } from 'react'
import { FiscalGuidedReview } from './FiscalGuidedReview'
import {
  analyzeNcm, approveNcm, createFiscalEstablishment, getFiscalCertificate, listFiscalEstablishments,
  saveFiscalDraft, updateOfficialNcm, uploadFiscalCertificate,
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
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [analysis, setAnalysis] = useState<NcmAnalysis | null>(null)
  const [analyzedProduct, setAnalyzedProduct] = useState<number | null>(null)
  const [characteristics, setCharacteristics] = useState<NcmCharacteristics | null>(null)
  const [scopedPreparation, setScopedPreparation] = useState<FiscalPreparation | null>(null)
  const [preparingSale, setPreparingSale] = useState(false)
  const [document, setDocument] = useState<FiscalDocumentSummary | null>(null)
  const [xmlDraft, setXmlDraft] = useState<{ draft: FiscalXmlDraft; fundamento: string; itens: FiscalTaxReview[] } | null>(null)
  const [emission, setEmission] = useState<FiscalEmissionState | null>(null)
  const [fiscalDestination, setFiscalDestination] = useState<FiscalDestinationInput | null>(null)
  const [serviceReviews, setServiceReviews] = useState<FiscalServiceReviewInput[]>([])
  const [fiscalComposition, setFiscalComposition] = useState<FiscalCompositionInput | null>(null)
  const selectionRequest = useRef(0)
  const selectedRef = useRef('')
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
    setDocument(null)
    setXmlDraft(null)
    setEmission(null)
    setFiscalDestination(null)
    setServiceReviews([])
    setFiscalComposition(null)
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
  useEffect(() => {
    let active = true
    if (type !== 'NFE') return
    listFiscalEstablishments().then(list => {
      if (!active) return
      if (list.some(est => est.empresa_id !== preparation.empresa_id)) throw new Error('Estabelecimento incompatível com a empresa da venda.')
      setEstablishments(list)
      if (list.length === 1 && !selectedRef.current) void selectEstablishment(String(list[0].id))
    }).catch(err => { if (active) setError(err instanceof Error ? err.message : String(err)) })
    return () => { active = false }
  }, [saleId, type, preparation.empresa_id])
  return <details open>
    <summary>Preparação e emissão fiscal</summary>
    <button type="button" disabled={busy} onClick={() => void run(async () => {
      setEstablishments(await listFiscalEstablishments()); return 'Estabelecimentos consultados.'
    })}>Consultar estabelecimentos</button>
    <label>Estabelecimento<select value={selected} disabled={busy || preparingSale} onChange={e => void selectEstablishment(e.target.value)}>
      <option value="">Selecione</option>
      {establishments.map(est => <option key={est.id} value={est.id}>{est.nome} · {est.cnpj}</option>)}
    </select></label>
    <details>
      <summary>Configurações fiscais, certificado e classificação NCM</summary>
      <p>Somente OWNER/ADMIN. Use estas configurações quando houver uma pendência. Certificado A3 e emissão NFS-e/NFC-e ainda dependem de adaptadores próprios.</p>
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
    </details>
    {preparingSale && <p role="status">Conferindo a venda para o estabelecimento selecionado...</p>}
    {scopedPreparation && <p role="status">
      Preparação vinculada à venda #{scopedPreparation.pedido_id}, estabelecimento #{scopedPreparation.estabelecimento_id};
      referência {scopedPreparation.referencia_preparacao.slice(0, 12)}… · {scopedPreparation.pendencias.length} pendência(s).
      Nenhuma numeração foi reservada.
    </p>}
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
      scopedPreparation.estabelecimento_id === Number(selected) && <form onSubmit={e => {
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
        <h4>Revisão fiscal e composição</h4>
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
          <label><input type="checkbox" name="incluir_comissao_revenda"
            defaultChecked={fiscalComposition?.incluir_comissao_revenda ?? false} />
            Incorporar a comissão de revenda salva na venda ao valor fiscal das mercadorias
          </label>
          <label><input type="checkbox" name="ratear_desconto_venda"
            defaultChecked={fiscalComposition?.ratear_desconto_venda ?? false} />
            Ratear explicitamente o desconto geral salvo na venda entre as mercadorias desta NF-e
          </label>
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
        <button type="submit" disabled={busy || preparingSale}>Salvar revisão sem alterar valores da venda</button>
      </form>}
    {scopedPreparation?.composicao_fiscal && <p role="status">
      Total fiscal conciliado: R$ {scopedPreparation.composicao_fiscal.total_fiscal_nfe}.
      Aprovação registrada pelo usuário #{scopedPreparation.composicao_fiscal.aprovacao.usuario_id}
      ({scopedPreparation.composicao_fiscal.aprovacao.papel}). Valores comerciais não foram alterados.
    </p>}
    {type !== 'NFSE' ? <button type="button" disabled={busy || preparingSale || !selected || !scopedPreparation ||
      scopedPreparation.estabelecimento_id !== Number(selected) || scopedPreparation.pedido_id !== saleId ||
      scopedPreparation.tipo_documento !== type || preparation.pedido_id !== saleId ||
      preparation.tipo_documento !== type}
      onClick={() => void run(async () => {
        if (!scopedPreparation || scopedPreparation.estabelecimento_id !== Number(selected)) {
          throw new Error('Atualize a preparação para o estabelecimento selecionado antes de salvar.')
        }
        const result = await saveFiscalDraft(
          saleId, Number(selected), type, scopedPreparation.referencia_preparacao,
          fiscalDestination ?? undefined, serviceReviews, undefined, fiscalComposition ?? undefined,
        )
        setDocument(result)
        return `Documento fiscal #${result.id} consultado (${result.status}).`
      })}>{document ? `Documento #${document.id} preparado` : `Salvar preparação ${type === 'NFE' ? 'NF-e' : 'NFC-e'} auditável`}</button>
      : <p role="status">Persistência de NFS-e ainda não está disponível nesta infraestrutura.</p>}
    {document && <p>Documento #{document.id} · {document.status} · {document.numero === null ? 'número não reservado' : `número ${document.numero}`} · {document.ambiente === 'PRODUCAO' ? 'Produção — valor fiscal real' : 'Homologação — sem valor fiscal'}.</p>}
    {document && document.status === 'PREPARADO' && type === 'NFE' && scopedPreparation && document.ambiente === scopedPreparation.ambiente_configurado && <>
      {current && <FiscalGuidedReview key={document.id} preparation={scopedPreparation} configuracao={current.configuracao}
        busy={busy} onGenerate={(input, fundamento, itens) => void run(async () => {
          setXmlDraft(null)
          const draft = await generateFiscalXml(document.id, input, String(scopedPreparation.empresa_id))
          setXmlDraft({ draft, fundamento, itens })
          return 'Rascunho gerado. Confira o XML e os tributos antes de validar.'
        })} />}
      <details><summary>Revisão fiscal avançada (JSON)</summary>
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
      </form></details></>}
    {document && xmlDraft && document.status === 'PREPARADO' && scopedPreparation &&
      <form onSubmit={e => {
        e.preventDefault(); const doc = document
        void run(async () => {
          const result = await validateFiscalXml(doc.id, xmlDraft.draft, xmlDraft.fundamento, xmlDraft.itens, String(scopedPreparation.empresa_id))
          setDocument(result); setXmlDraft(null)
          // Se a assinatura falhar, o estado VALIDADO preserva a numeração e permite retomar.
          const assinado = await signFiscalXml(doc.id, String(scopedPreparation.empresa_id))
          setDocument(assinado)
          const estado = await fiscalEmissionState(doc.id, String(scopedPreparation.empresa_id))
          setEmission(estado)
          return 'XML validado e assinado. Revise o resumo antes de autorizar o envio.'
        })
      }}>
        <p>Número sugerido: {xmlDraft.draft.numero_sugerido} · Total fiscal: R$ {scopedPreparation.total_fiscal_nfe ?? scopedPreparation.total_comercial_venda}.</p>
        <details>
          <summary>Conferir XML completo e hash</summary>
          <label>XML não assinado para conferência<textarea readOnly rows={12} value={xmlDraft.draft.xml} /></label>
          <p>SHA-256: <code>{xmlDraft.draft.xml_sha256}</code></p>
        </details>
        <label><input type="checkbox" required />Conferi o XML completo e assumo a revisão tributária da operação.</label>
        <button type="submit" disabled={busy}>Validar e assinar NF-e</button>
      </form>}
    {document && document.status === 'VALIDADO' && scopedPreparation &&
      <button type="button" disabled={busy} onClick={() => void run(async () => {
        const result = await signFiscalXml(document.id, String(scopedPreparation.empresa_id))
        setDocument(result)
        const estado = await fiscalEmissionState(document.id, String(scopedPreparation.empresa_id))
        setEmission(estado)
        return 'XML assinado. A nota ainda não foi transmitida ou autorizada.'
      })}>Assinar XML {producao ? 'de produção' : 'de homologação'}</button>}
    {document && ['ASSINADO', 'AUTORIZADO', 'REJEITADO'].includes(document.status) && scopedPreparation && <>
      <button type="button" disabled={busy} onClick={() => void run(async () => {
        const estado = await fiscalEmissionState(document.id, String(scopedPreparation.empresa_id))
        setEmission(estado); return estado.aviso
      })}>Verificar emissão {producao ? 'em produção' : 'em homologação'}</button>
      {emission && <p role="status">{emission.aviso}
        {emission.emissao && ` Situação: ${emission.emissao.status} · ${emission.emissao.motivo_sefaz || 'sem resposta conclusiva'}.`}
      </p>}
      {producao && emission?.xml_assinado_sha256 && <p>SHA-256 do XML assinado: <code>{emission.xml_assinado_sha256}</code></p>}
      {emission?.habilitada && !emission.emissao && <form key={`${document.id}-${document.ambiente}`} onSubmit={e => {
        e.preventDefault()
        void run(async () => {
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
      {emission?.emissao?.status === 'AUTORIZADA' && <>
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          await downloadFiscalAuthorizedXml(document.id, String(scopedPreparation.empresa_id))
          return 'XML autorizado baixado.'
        })}>Baixar XML autorizado</button>
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          await downloadFiscalDanfe(document.id, String(scopedPreparation.empresa_id))
          return 'DANFE baixado.'
        })}>Baixar DANFE</button>
      </>}
      {!producao && emission?.emissao?.pode_reemitir && document && scopedPreparation && type !== 'NFSE' && <form onSubmit={e => {
        e.preventDefault(); const data = new FormData(e.currentTarget)
        const fundamento = value(data, 'fundamento_reemissao')
        void run(async () => {
          const reissueType = tipoComReemissaoNfe(type)
          const nova = await saveFiscalDraft(
            saleId, Number(selected), reissueType, scopedPreparation.referencia_preparacao,
            fiscalDestination ?? undefined, serviceReviews,
            { documentoId: document.id, fundamento }, fiscalComposition ?? undefined,
          )
          setDocument(nova); setXmlDraft(null); setEmission(null)
          return `Nova revisão fiscal preparada como documento #${nova.id}; o documento rejeitado foi preservado.`
        })
      }}>
        <label>Correção realizada para tratar a rejeição<input name="fundamento_reemissao" required minLength={20} maxLength={2000} /></label>
        <label><input type="checkbox" required />Confirmei a causa da rejeição e revisei a correção antes de preparar outra tentativa.</label>
        <button type="submit" disabled={busy}>Preparar reemissão após rejeição corrigível</button>
      </form>}
    </>}
    {busy && <p role="status">Processando operação fiscal...</p>}
    {message && <p role="status">{message}</p>}
    {error && <p role="alert" className="api-message error">{error}</p>}
  </details>
}
