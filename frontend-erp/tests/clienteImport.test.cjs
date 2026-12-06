const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { registerHooks } = require('node:module')
const root = path.join(__dirname, '../src')
const url = file => pathToFileURL(path.join(root, file)).href
const compiled = new Map()
registerHooks({
  resolve(spec, context, next) {
    try { return next(spec, context) } catch (error) {
      if (spec.startsWith('.') && !path.extname(spec)) return next(spec + '.ts', context)
      throw error
    }
  },
  load(location, context, next) {
    return compiled.has(location) ? { format: 'module', source: compiled.get(location), shortCircuit: true } : next(location, context)
  },
})
;(async () => {
  const { transformWithOxc } = await import('vite')
  compiled.set(url('services/api.ts'), "export const apiConfig={baseUrl:'http://mock.invalid'}")
  compiled.set(url('services/auth.ts'), "export const getApiAuthHeaders=async()=>({'X-Empresa-ID':'1',Authorization:'Bearer SINTETICO'})")
  const filename = path.join(root, 'services/clienteImport.ts')
  compiled.set(url('services/clienteImport.ts'), (await transformWithOxc(fs.readFileSync(filename, 'utf8'), filename)).code)
  const service = await import(url('services/clienteImport.ts'))
  const calls = []
  let status = 200
  global.fetch = async (...args) => {
    calls.push(args)
    return { ok: status === 200, status, json: async () => status === 200
      ? { configuracao_detectada: { mapeamento: { nome: 0, email: 1 } }, campos_obrigatorios_pendentes: [], avisos_identificacao: [] }
      : { detail: 'Prévia desatualizada; analise novamente.' } }
  }
  const config = { mapeamento: {}, linha_cabecalho: 1, aba: null, separador: 'auto', encoding: 'auto', tipo_padrao: 'Física', complementar_vazios: false, ignorar_inconsistencias: true }
  for (const name of ['backup.zip', 'clientes.xlsx', 'clientes.csv']) {
    const file = new File(['arquivo sintético'], name)
    const inspection = await service.inspectClientImport(file, config)
    const [endpoint, options] = calls.at(-1)
    assert.equal(endpoint, 'http://mock.invalid/clientes/importacao/inspecionar')
    assert.equal(options.method, 'POST')
    assert.equal(options.headers['X-Empresa-ID'], '1')
    assert.equal(options.headers['Content-Type'], undefined, 'boundary de FormData fica a cargo do navegador')
    assert.equal(options.body.get('file').name, name)
    assert.equal(options.body.has('confirmado'), false)
    assert.equal(options.body.has('previa_hash'), false)
    const detected = { ...config, ...inspection.configuracao_detectada }
    await service.previewClientImport(file, detected)
    assert.ok(calls.at(-1)[0].endsWith('/previa'))
    assert.deepEqual(JSON.parse(calls.at(-1)[1].body.get('configuracao')).mapeamento, { nome: 0, email: 1 })
    assert.equal(calls.at(-1)[1].body.has('confirmado'), false, 'analisar/prévia não confirma importação')
    await service.confirmClientImport(file, detected, 'snapshot-seguro')
    assert.ok(calls.at(-1)[0].endsWith('/confirmar'))
    assert.equal(calls.at(-1)[1].body.get('confirmado'), 'true')
    assert.equal(calls.at(-1)[1].body.get('previa_hash'), 'snapshot-seguro')
  }
  status = 422
  await assert.rejects(service.previewClientImport(new File(['x'], 'clientes.csv'), config), /Prévia desatualizada/)
  console.log('Contrato da importação: três formatos, detecção transportada, tenant, FormData e confirmação vinculada à prévia aprovados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
