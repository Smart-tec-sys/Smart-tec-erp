const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { registerHooks } = require('node:module')
const compiled = new Map()
registerHooks({
  resolve(spec, context, next) {
    try { return next(spec, context) } catch (error) {
      if (spec.startsWith('.') && !path.extname(spec)) {
        try { return next(spec + '.ts', context) } catch {}
      }
      throw error
    }
  },
  load(url, context, next) {
    if (compiled.has(url)) return { format: 'module', source: compiled.get(url), shortCircuit: true }
    return next(url, context)
  },
})
;(async () => {
  const { transformWithOxc } = await import('vite')
  const file = path.join(__dirname, '..', 'src', 'services', 'companyCnpj.ts')
  const url = pathToFileURL(file).href
  compiled.set(url, (await transformWithOxc(fs.readFileSync(file, 'utf8'), file)).code)
  const { applyCompanyCnpj, changeCompanyField } = await import(url)
  const original = {
    id: 1, nome: 'Razão original', nome_fantasia: '', documento: '11222333000181',
    perfil_publico: { cidade: 'Cidade original', telefone_comercial: '1133334444' },
  }
  const result = applyCompanyCnpj(original, original, {
    razao_social: 'Razão consultada', nome_fantasia: 'Fantasia', cidade: 'Nova cidade',
    estado: 'SP', cep: '01001000', logradouro: 'Rua teste', numero: '5',
    bairro: 'Centro', cnae_principal: '4751201',
  })
  assert.equal(result.profile.nome, 'Razão consultada')
  assert.equal(result.profile.nome_fantasia, 'Fantasia')
  assert.equal(result.profile.perfil_publico.cidade, 'Nova cidade')
  assert.equal(result.profile.perfil_publico.cnae_principal, '4751201')
  assert.equal(result.profile.perfil_publico.telefone_comercial, '1133334444')
  assert.equal(changeCompanyField(result.profile, 'nome', 'Edição manual').nome, 'Edição manual')
  const edited = changeCompanyField(original, 'nome_fantasia', 'Editado durante consulta')
  const late = applyCompanyCnpj(original, edited, { nome_fantasia: 'Resposta tardia', complemento: 'x'.repeat(151) })
  assert.equal(late.profile.nome_fantasia, 'Editado durante consulta')
  assert.deepEqual(late.invalid, ['complemento'])
  const cleared = applyCompanyCnpj(original, original, { nome_fantasia: 'Resposta tardia' }, { nome_fantasia: true })
  assert.equal(cleared.profile.nome_fantasia, '')
  assert.deepEqual(applyCompanyCnpj(original, original, {}).profile, original)
  console.log('Consulta CNPJ da empresa: preenchimento automático, edição e concorrência aprovados')
})().catch(error => { console.error(error); process.exitCode = 1 })
