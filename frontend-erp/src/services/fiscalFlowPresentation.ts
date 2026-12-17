import type { FiscalDocumentSummary, FiscalEmissionState } from './fiscalInfrastructure'

type DocumentStatus = Pick<FiscalDocumentSummary, 'status'>
type EmissionStatus = Pick<FiscalEmissionState, 'emissao' | 'habilitada'>

/** Presentation only. The server remains responsible for all fiscal authorization. */
export function fiscalFlowPresentation(document: DocumentStatus | null, emission: EmissionStatus | null,
  hasDraft: boolean, showPreparation: boolean) {
  const authorized = emission?.emissao?.status === 'AUTORIZADA' || document?.status === 'AUTORIZADO'
  const stage = authorized ? 'done' : !document ? 'prepare' : document.status === 'PREPARADO' ? 'review' : 'emit'
  const prepared = document?.status === 'PREPARADO' && !authorized
  return {
    authorized,
    stage,
    canEditPreparation: !document || (prepared && showPreparation),
    showTaxReview: prepared && !hasDraft && !showPreparation,
    showXmlReview: prepared && hasDraft && !showPreparation,
    showSignature: document?.status === 'VALIDADO' && !authorized,
    showTransmission: document?.status === 'ASSINADO' && !!emission?.habilitada && !emission.emissao && !authorized,
    showDownloads: emission?.emissao?.status === 'AUTORIZADA',
  }
}
