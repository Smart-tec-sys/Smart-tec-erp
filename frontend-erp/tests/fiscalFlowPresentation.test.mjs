import assert from 'node:assert/strict'
import test from 'node:test'
import { canAutoOpenNfeReview, fiscalFlowPresentation } from '../src/services/fiscalFlowPresentation.ts'

const doc = status => ({ status })
const emission = (status, habilitada = false) => ({ habilitada, emissao: status ? { status } : null })

test('preparação não exibe conferência, assinatura, transmissão ou downloads', () => {
  const p = fiscalFlowPresentation(null, null, false, false)
  assert.equal(p.stage, 'prepare')
  assert.equal(p.canEditPreparation, true)
  assert.equal(p.showTaxReview, false)
  assert.equal(p.showXmlReview, false)
  assert.equal(p.showSignature, false)
  assert.equal(p.showTransmission, false)
  assert.equal(p.showDownloads, false)
})

test('preparado exibe somente conferência ou confirmação do XML, com retorno explícito', () => {
  for (const hasDraft of [true, false]) {
    const p = fiscalFlowPresentation(doc('PREPARADO'), null, hasDraft, false)
    assert.equal(p.stage, 'review')
    assert.equal(p.showTaxReview, !hasDraft)
    assert.equal(p.showXmlReview, hasDraft)
    assert.equal(p.canEditPreparation, false)
    const edit = fiscalFlowPresentation(doc('PREPARADO'), null, hasDraft, true)
    assert.equal(edit.canEditPreparation, true)
    assert.equal(edit.showTaxReview, false)
    assert.equal(edit.showXmlReview, false)
  }
})

test('documento validado permite concluir assinatura, não transmissão', () => {
  const p = fiscalFlowPresentation(doc('VALIDADO'), emission(null, true), false, true)
  assert.equal(p.stage, 'emit')
  assert.equal(p.showSignature, true)
  assert.equal(p.canEditPreparation, false)
  assert.equal(p.showTransmission, false)
})

test('documento assinado somente oferece envio se estado do servidor permitir e não houver tentativa', () => {
  assert.equal(fiscalFlowPresentation(doc('ASSINADO'), null, false, false).showTransmission, false)
  assert.equal(fiscalFlowPresentation(doc('ASSINADO'), emission(null), false, false).showTransmission, false)
  assert.equal(fiscalFlowPresentation(doc('ASSINADO'), emission(null, true), false, false).showTransmission, true)
  for (const status of ['INCONCLUSIVA', 'REJEITADA', 'AUTORIZADA']) {
    assert.equal(fiscalFlowPresentation(doc('ASSINADO'), emission(status, true), false, false).showTransmission, false)
  }
})

test('retorno autorizado mostra downloads, e nunca oferece nova transmissão ou alteração da preparação', () => {
  for (const status of ['ASSINADO', 'AUTORIZADO']) {
    const p = fiscalFlowPresentation(doc(status), emission('AUTORIZADA', true), false, true)
    assert.equal(p.stage, 'done')
    assert.equal(p.showDownloads, true)
    assert.equal(p.canEditPreparation, false)
    assert.equal(p.showTransmission, false)
  }
  const pending = fiscalFlowPresentation(doc('AUTORIZADO'), null, false, false)
  assert.equal(pending.stage, 'done')
  assert.equal(pending.showDownloads, false)
})

test('documento transmitido, rejeitado ou cancelado não oferece preparar ou transmitir novamente', () => {
  for (const status of ['TRANSMITIDO', 'REJEITADO', 'CANCELADO']) {
    const p = fiscalFlowPresentation(doc(status), emission(null, true), true, true)
    assert.equal(p.showTransmission, false)
    assert.equal(p.canEditPreparation, false)
    assert.equal(p.showSignature, false)
    assert.equal(p.showXmlReview, false)
  }
})

test('abre o rascunho sem clique extra para pendências revisáveis; nunca amplia o escopo fiscal', () => {
  const prep = {tipo_documento:'NFE', itens:[{item_id:1}], itens_fora_escopo:[], pendencias:[]}
  assert.equal(canAutoOpenNfeReview(prep), true)
  for (const codigo of ['DESCRICAO_UNIDADE','NCM_AUSENTE_OU_INVALIDO','ORIGEM_MERCADORIA','CEST_FORMATO','CREDENCIAL_NAO_CONFIGURADA']) {
    assert.equal(canAutoOpenNfeReview({...prep, pendencias:[{codigo}]}), true)
  }
  for (const codigo of ['DESTINATARIO_REQUER_ESCOLHA','CADASTRO_FISCAL_ITEM','AREA_COMERCIAL_M2_INVALIDA','TOTAIS_REQUEREM_CONCILIACAO','SITUACAO_VENDA','OPERACAO_NAO_CONFIGURADA','DESCONHECIDO']) {
    assert.equal(canAutoOpenNfeReview({...prep, pendencias:[{codigo}]}), false)
  }
  assert.equal(canAutoOpenNfeReview({...prep, itens_fora_escopo:[2]}), false)
  assert.equal(canAutoOpenNfeReview({...prep, itens:[]}), false)
  assert.equal(canAutoOpenNfeReview({...prep, tipo_documento:'NFSE'}), false)
})
