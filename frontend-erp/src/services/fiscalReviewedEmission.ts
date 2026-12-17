import type { FiscalDocumentSummary, FiscalEmission, FiscalEmissionState, FiscalTaxReview, FiscalXmlDraft } from './fiscalInfrastructure'

type EmissionDeps = {
  validate: (id: number, draft: FiscalXmlDraft, fundamento: string, itens: FiscalTaxReview[], company: string) => Promise<FiscalDocumentSummary>
  sign: (id: number, company: string) => Promise<FiscalDocumentSummary>
  state: (id: number, company: string) => Promise<FiscalEmissionState>
  sendProduction: (id: number, company: string, hash: string) => Promise<FiscalEmission>
  sendHomologation: (id: number, company: string) => Promise<FiscalEmission>
}
type Hooks = {
  onValidated: (doc: FiscalDocumentSummary) => void
  onSigned: (doc: FiscalDocumentSummary) => void
  onState: (state: FiscalEmissionState | null) => void
}

/** Executada somente por ação explícita no formulário com o XML já exibido. */
export async function emitReviewedNfe(
  doc: FiscalDocumentSummary, draft: FiscalXmlDraft, fundamento: string, itens: FiscalTaxReview[],
  company: string, confirmed: boolean, deps: EmissionDeps, hooks: Hooks,
): Promise<string> {
  if (!confirmed || doc.status !== 'PREPARADO' || doc.tipo !== 'NFE' || String(doc.empresa_id) !== company) {
    throw new Error('Confirme a nota e a autorização de envio.')
  }
  const validated = await deps.validate(doc.id, draft, fundamento, itens, company)
  if (validated.id !== doc.id || validated.status !== 'VALIDADO' || validated.ambiente !== doc.ambiente ||
      String(validated.empresa_id) !== company) throw new Error('Validação retornou documento incompatível.')
  hooks.onValidated(validated)
  const signed = await deps.sign(doc.id, company)
  if (signed.id !== doc.id || signed.status !== 'ASSINADO' || signed.ambiente !== doc.ambiente ||
      String(signed.empresa_id) !== company) throw new Error('Assinatura retornou documento incompatível.')
  hooks.onSigned(signed)
  const state = await deps.state(doc.id, company)
  hooks.onState(state)
  if (!state.habilitada || state.emissao) return state.aviso
  if (doc.ambiente === 'PRODUCAO' && !/^[a-f0-9]{64}$/.test(state.xml_assinado_sha256 ?? '')) {
    throw new Error('Identificação do XML assinado indisponível; consulte a situação.')
  }
  // Se a chamada falhar, exige nova consulta em vez de oferecer novo envio.
  hooks.onState(null)
  const result = doc.ambiente === 'PRODUCAO'
    ? await deps.sendProduction(doc.id, company, state.xml_assinado_sha256!)
    : await deps.sendHomologation(doc.id, company)
  if (result.documento_id !== doc.id) throw new Error('Retorno fiscal incompatível; consulte a situação.')
  hooks.onState({ ...state, emissao: result })
  return result.aviso || `Retorno SEFAZ: ${result.status}.`
}
