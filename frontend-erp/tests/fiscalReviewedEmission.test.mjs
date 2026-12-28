import { test } from 'node:test'
import assert from 'node:assert/strict'
import { emitReviewedNfe } from '../src/services/fiscalReviewedEmission.ts'

const create = (ambiente = 'PRODUCAO') => {
  const calls = []
  const doc = {id: 7, empresa_id: 1, ambiente, tipo:'NFE', status:'PREPARADO'}
  const ret = {documento_id: 7, status: 'AUTORIZADA'}
  const deps = {
    validate: async () => { calls.push('validate'); return {...doc, status:'VALIDADO'} },
    sign: async () => { calls.push('sign'); return {...doc, status:'ASSINADO'} },
    state: async () => { calls.push('state'); return {habilitada:true, emissao:null, xml_assinado_sha256:'a'.repeat(64), aviso:'ok'} },
    sendProduction: async (...args) => { calls.push(['prod', ...args]); return ret },
    sendHomologation: async (...args) => { calls.push(['hml', ...args]); return ret },
  }
  const hooks = {onValidated: () => calls.push('validated'), onSigned:() => calls.push('signed'),
    onState: state => calls.push(state ? 'state available' : 'refresh required')}
  const run = (confirmed = true) => emitReviewedNfe(doc, {}, 'teste', [], '1', confirmed, deps, hooks)
  return {calls, doc, deps, run}
}
test('emite a nota revisada com uma confirmação, sem emitir antes da assinatura e consulta', async () => {
  const x = create()
  await x.run()
  assert.deepEqual(x.calls, ['validate','validated','sign','signed','state','state available','refresh required',
    ['prod',7,'1','a'.repeat(64)], 'state available'])
})
test('sem confirmação não executa nenhuma operação fiscal', async () => {
  const x = create()
  await assert.rejects(x.run(false))
  assert.deepEqual(x.calls, [])
})
test('falha na assinatura preserva validação e não realiza envio', async () => {
  const x = create()
  x.deps.sign = async () => { throw Error('falha sintética') }
  await assert.rejects(x.run())
  assert.deepEqual(x.calls, ['validate','validated'])
})
test('gate fechado ou registro existente bloqueia envio', async () => {
  for (const state of [{habilitada:false,emissao:null,aviso:'bloqueado'},{habilitada:true,emissao:{status:'AUTORIZADA'},aviso:'existente'}]) {
    const x = create()
    x.deps.state = async () => state
    assert.equal(await x.run(),state.aviso)
    assert.equal(x.calls.some(Array.isArray),false)
  }
})
test('envio em homologação não chama produção; falha ambígua exige atualizar estado', async () => {
  const x = create('HOMOLOGACAO')
  await x.run()
  assert(x.calls.some(c => Array.isArray(c) && c[0] === 'hml'))
  const y = create()
  y.deps.sendProduction = async () => {throw Error('conexão interrompida')}
  await assert.rejects(y.run())
  assert.equal(y.calls.at(-1),'refresh required')
})
