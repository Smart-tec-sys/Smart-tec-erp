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
        for (const ext of ['.ts', '.tsx']) { try { return next(spec + ext, context) } catch {} }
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
  globalThis.fetch = () => { throw new Error('Teste de acionamento sem rede ou banco') }
  const { transformWithOxc } = await import('vite')
  const src = path.join(__dirname, '../src')
  const file = path.join(src, 'components/RoloSimulation.tsx')
  const source = fs.readFileSync(process.argv[2] || file, 'utf8')
    .replace("import { useEffect } from 'react'", 'const useEffect=f=>globalThis.__driveEffects.push(f)')
    .replace("import { simulateRolo } from '../services/api'", 'const simulateRolo=data=>globalThis.__driveApi(data)')
    .replace("import { compactTechnicalReason, technicalSimulationError } from '../utils/technicalSimulation'", "const technicalSimulationError=e=>e.message;const compactTechnicalReason=s=>s.split(/(?<=[.!?])\\s+/u)[0]")
  compiled.set(pathToFileURL(file).href, (await transformWithOxc(source, file, { jsx: { runtime: 'automatic' } })).code)
  const { RoloSimulation } = await import(pathToFileURL(file))
  const { emptyProduct } = await import(pathToFileURL(path.join(src, 'types/budget.ts')))
  const { roloKey } = await import(pathToFileURL(path.join(src, 'types/rolo.ts')))
  const calls = [], accepted = []
  globalThis.__driveApi = request => new Promise((resolve, reject) => calls.push({ request, resolve, reject }))
  const originalTimeout = globalThis.setTimeout, originalClear = globalThis.clearTimeout
  const timers = new Map()
  let sequence = 0, cleanup
  globalThis.setTimeout = (fn, ms) => { assert.equal(ms, 350); timers.set(++sequence, fn); return sequence }
  globalThis.clearTimeout = id => timers.delete(id)
  const text = tree => tree == null ? '' : Array.isArray(tree) ? tree.map(text).join(' ') :
    typeof tree === 'object' ? text(tree.props?.children) : String(tree)
  const render = product => {
    globalThis.__driveEffects = []
    return RoloSimulation({ product, profile: 'Varejo', onResult: (id, state) => accepted.push({ id, state }) })
  }
  const commit = () => {
    cleanup?.()
    cleanup = globalThis.__driveEffects[0]?.()
    const scheduled = [...timers.values()]
    timers.clear()
    scheduled.forEach(fn => fn())
  }
  const tick = () => new Promise(setImmediate)
  const manual = { ...emptyProduct(1), productId: 503, product: 'ROLÔ SCREEN 3% STANDARD',
    color: 'CINZA', width: '1,80', height: '2,00', roloKind: 'MANUAL', acionamento: 'manual' }
  const motorized = { ...manual, acionamento: 'motorizado', motorProdutoId: 355 }
  const result = {
    modelo: 'ROLÔ', tipo_acionamento: 'MOTORIZADO', quantidade_pecas: 1,
    area_real_m2: 3.6, area_faturavel_m2: 3.6, minimo_faturavel_aplicado: false,
    bitola_tecnica: '56mm', acionamento_permitido: 'motorizado', requer_confirmacao_vendedor: false,
    observacao_tecnica: null, fabricacao_por_peca: {}, custo_tecnico: 100, custo_cadastrado: null,
    preco_unitario: 180, subtotal: 648, preco_disponivel: true, origem_preco: 'RECEITA_TECNICA_EMPRESA',
    componentes_tecnicos: { tubo: { codigo: 'T56-TESTE', diametro: '56mm', quantidade_ml: 1.775 },
      motor: { nome: 'Motor vinculado de teste', codigo: 'MOTOR-TESTE' },
      acessorios: [{ nome: 'Adaptador vinculado de teste', codigo: 'ADAPTADOR-TESTE' }] },
    alertas: [], aviso: 'Composição sintética de teste',
  }
  try {
    render(manual); commit()
    assert.equal(calls.length, 1)
    assert.equal(calls[0].request.acionamento, 'manual')
    render(motorized); commit()
    assert.equal(calls.length, 2)
    assert.deepEqual(calls[1].request, { ...calls[0].request, acionamento: 'motorizado', motor_produto_id: 355 },
      'envia o ID do motor selecionado e preserva produto, cor e medidas')
    calls[0].resolve({ ...result, preco_unitario: 999, subtotal: 999 })
    await tick()
    assert.deepEqual(accepted, [], 'resposta manual anterior não substitui a nova configuração')
    calls[1].resolve(result)
    await tick()
    assert.equal(accepted.length, 1)
    assert.equal(accepted[0].state.key, roloKey(motorized, 'Varejo'))
    assert.equal(accepted[0].state.result.preco_unitario, 180)
    const rendered = text(render({ ...motorized, rolo: accepted[0].state }))
    assert.match(rendered, /Motor vinculado de teste/)
    assert.match(rendered, /Adaptador vinculado de teste/)
    assert.match(rendered, /56mm/)
    assert.doesNotMatch(rendered, /Emenda corrente:/, 'não apresenta acessórios manuais como composição motorizada')
    assert.doesNotMatch(rendered, /cálculo técnico indisponível/)

    const classifiedMotorized = { ...motorized, roloKind: 'MOTORIZADA', acionamento: undefined }
    const legacyRendered = text(render({ ...classifiedMotorized, rolo: { key: roloKey(classifiedMotorized, 'Varejo'), result } }))
    assert.match(legacyRendered, /Motor vinculado de teste/)
    assert.doesNotMatch(legacyRendered, /Comando:|Corrente:|Emenda corrente:/, 'legado motorizado sem acionamento não apresenta componentes manuais')
    render(classifiedMotorized); commit()
    assert.equal(calls.length, 3, 'produtos legados classificados MOTORIZADA também consultam a própria receita')
    assert.equal(calls[2].request.acionamento, 'motorizado')
    calls[2].reject(new Error('Motor 56 mm sem custo cadastrado.'))
    await tick()
    assert.equal(accepted.length, 2)
    const failed = accepted[1].state
    assert.match(text(render({ ...classifiedMotorized, rolo: failed })), /Motor 56 mm sem custo cadastrado/)
    const compactError = RoloSimulation({ product: { ...classifiedMotorized, rolo: { ...failed, error: 'Motor sem custo. Consulte o cadastro.' } }, profile: 'Varejo', onResult() {}, compactMotorHelp: true })
    assert.match(text(compactError), /Salvamento bloqueado:.*Motor sem custo\./)
    assert.doesNotMatch(text(compactError), /Consulte o cadastro/)
    assert.doesNotMatch(text(render({ ...manual, rolo: failed })), /Motor 56 mm sem custo cadastrado/, 'erro vale somente para a configuração que o gerou')
    assert.match(text(render({ ...manual, rolo: failed })), /Calculando/)

    render(manual); commit()
    calls[3].resolve({ ...result, bitola_tecnica: '32mm', acionamento_permitido: 'manual', preco_unitario: 132.16 })
    await tick()
    assert.equal(accepted[2].state.result.preco_unitario, 132.16, 'volta ao cálculo manual sem reaproveitar o erro motorizado')
    assert.equal(accepted[2].state.key, roloKey(manual, 'Varejo'))
    console.log('Rolô: Manual/Motorizada, recálculo, descarte de resposta antiga, composição real e bloqueio específico aprovados.')
  } finally {
    cleanup?.()
    globalThis.setTimeout = originalTimeout
    globalThis.clearTimeout = originalClear
  }
})().catch(error => { console.error(error); process.exitCode = 1 })
