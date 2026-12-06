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
  globalThis.fetch = () => { throw new Error('Teste sem acesso à rede ou banco') }
  const { transformWithOxc } = await import('vite')

  const testEnv = JSON.stringify({
    VITE_AUTH_MODE: 'dev',
    VITE_API_URL: 'http://127.0.0.1:1',
    DEV: true,
    PROD: false,
    MODE: 'test',
    BASE_URL: '/'
  })

  globalThis.fetch = async () => {
    throw new Error('HTTP externo bloqueado neste teste')
  }

  async function prepareModules(directory) {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const filename = path.join(directory, entry.name)

      if (entry.isDirectory()) {
        await prepareModules(filename)
        continue
      }

      if (!/\.tsx?$/.test(filename) || filename.endsWith('.d.ts')) continue

      const moduleUrl = pathToFileURL(filename).href

      if (compiled.has(moduleUrl)) continue

      const source = fs.readFileSync(filename, 'utf8')
        .replaceAll('import.meta.env', '(' + testEnv + ')')

      const result = await transformWithOxc(
        source,
        filename,
        { jsx: { runtime: 'automatic' } }
      )

      compiled.set(moduleUrl, result.code)
    }
  }


  await prepareModules(path.join(__dirname, '../src'))

  const root = path.join(__dirname, '../src')
  const rowFile = path.join(root, 'components/BudgetProductRow.tsx')
  const rowSource = fs.readFileSync(process.argv[2] || rowFile, 'utf8')
    .replace("import { CurtainColorField } from './CurtainColorField'", 'const CurtainColorField = () => null')
    .replace("import { RoloMotorSelector } from './RoloMotorSelector'", 'const RoloMotorSelector = () => null')
    .replace("import { useEffect, useMemo, useState } from 'react'", 'const useMemo=f=>f(); const useEffect=f=>globalThis.__effects.push(f); const useState=initial=>[globalThis.__query ?? initial, value=>{globalThis.__query=value}]')
    .replace(/import \{ ZeroNumberInput, zeroInputValue \} from '[^']+'/g, 'const ZeroNumberInput=()=>null; const zeroInputValue=v=>v')
    .replace(/import \{ (\w+Simulation) \} from '[^']+'/g, 'const $1=()=>null')
  compiled.set(pathToFileURL(rowFile).href, (await transformWithOxc(rowSource, rowFile, { jsx: { runtime: 'automatic' } })).code)
  const { BudgetProductRow } = await import(pathToFileURL(rowFile))
  const { emptyProduct, applySuggestedProductPrice, suggestedProductPrice, productLineSubtotal } = await import(pathToFileURL(path.join(root, 'types/budget.ts')))
  // Forma e valores observados por leitura local; o teste nunca consulta o cadastro.
  const standard = { id: 503, nome: 'ROL? SCREEN 3% STANDARD', produto_base: 'ROL? SCREEN 3% STANDARD', modelo_tecnico: 'ROLO', grupo_tecnico: 'PERSIANA_ROLO', grupo_produto: 'Motorização', tipo_produto: 'Produto fabricado', unidade_venda: 'M²', cor: null, varia_cor: false, custo_final: 66.08, valor_custo: 66.08, valor_venda: 116.8, situacao: 'Ativo', status_comercial: 'ATIVO', codigo_interno: '2083696077844' }
  const legacy = { ...standard, id: 523, nome: 'ROLÈ SCREEN 3% STANDARD 32MM CINZA', produto_base: null, tipo_produto: 'Componente', grupo_tecnico: 'TECIDOS_PERSIANAS_ROLO_ROMANA_PAINEL' }
  const imported = { ...standard, id: 7, nome: 'ROLO SCREEN 3% IMPORTADO', produto_base: null }
  const importedFabric = { id: 2000, nome: 'SCREEN 3% IMPORTADA - PRETO', cor: 'PRETO', grupo_produto: 'Tecidos', tipo_produto: 'Componente' }
  const catalog = [legacy, standard, imported, importedFabric]
  const before = JSON.stringify(catalog)
  const nodes = tree => !tree || typeof tree !== 'object' ? [] : Array.isArray(tree) ? tree.flatMap(nodes) : [tree, ...nodes(tree.props?.children)]
  let changed
  const render = (product, query) => {
    globalThis.__query = query; globalThis.__effects = []
    const props = { product, catalog, commercialType: 'Varejo', allowManualPrice: true, onChange: p => { changed = p }, onRemove() {}, onRomana() {}, onRomanaTeto() {}, onRolo() {}, onDoubleVision() {}, onCurtain() {} }
    let tree = BudgetProductRow(props)
    if (query === undefined) { globalThis.__effects.splice(0).forEach(f => f()); tree = BudgetProductRow(props) }
    return tree
  }
  const suggestions = nodes(render(emptyProduct(1), 'screen standard')).filter(n => n.type === 'div' && n.props.className === 'product-suggestions').flatMap(n => nodes(n).filter(c => c.type === 'button'))
  assert.deepEqual(suggestions.map(n => Number(n.key)), [503], 'apenas o acabado consolidado aparece')
  suggestions[0].props.onClick()
  assert.equal(changed.productId, 503)
  assert.equal(changed.roloKind, 'MANUAL')
  assert.equal(changed.price, 0, 'aguarda o cálculo existente')
  const selected = { ...changed, width: '1,50', height: '2,00' }
  for (const cor of ['BRANCO', 'CINZA']) {
    const tree = render(selected)
    const select = nodes(tree).find(n => n.type === 'select')
    const options = nodes(select).filter(n => n.type === 'option' && n.props.value)
    assert.deepEqual(options.map(n => n.props.value), ['BRANCO', 'CINZA'])
    assert.ok(!select.props.disabled)
    assert.equal(nodes(tree).find(n => n.type === 'input' && n.props.autoComplete === 'off').props.value, 'ROLÔ SCREEN 3% STANDARD')
    select.props.onChange({ target: { value: cor } })
    assert.deepEqual(changed, { ...selected, color: cor, rolo: undefined })
    assert.equal(nodes(render(changed)).find(n => n.type === 'select').props.value, cor)
  }
  const motorized = { ...selected, acionamento: 'motorizado', priceManual: true, price: 200, rolo: { key: 'anterior' } }
  nodes(render(motorized)).find(n => n.type === 'select').props.onChange({ target: { value: 'CINZA' } })
  assert.deepEqual(changed, { ...motorized, color: 'CINZA', rolo: undefined })
  assert.equal(JSON.stringify(catalog), before, 'nenhum registro ou custo alterado')

  // Componente real: envia ID/cor ao mesmo motor e aplica seu resultado ao preço sugerido.
  const simulationFile = path.join(root, 'components/RoloSimulation.tsx')
  const simulationSource = fs.readFileSync(simulationFile, 'utf8')
    .replace("import { useEffect } from 'react'", 'const useEffect=f=>globalThis.__effects.push(f)')
    .replace("import { simulateRolo } from '../services/api'", 'const simulateRolo=data=>globalThis.__simulateRolo(data)')
    .replace("import { technicalSimulationError } from '../utils/technicalSimulation'", 'const technicalSimulationError=e=>e.message')
  compiled.set(pathToFileURL(simulationFile).href, (await transformWithOxc(simulationSource, simulationFile, { jsx: { runtime: 'automatic' } })).code)
  const { RoloSimulation } = await import(pathToFileURL(simulationFile))
  let request, state, product = { ...selected, color: 'CINZA' }
  globalThis.__simulateRolo = async data => {
    request = data
    return { preco_unitario: 132.16, subtotal: 396.48, preco_disponivel: true, area_faturavel_m2: 3 }
  }
  globalThis.__effects = []
  RoloSimulation({ product, profile: 'Varejo', onResult: (id, result) => {
    assert.equal(id, product.id); state = result
    product = { ...applySuggestedProductPrice(product, result.result.preco_unitario), rolo: result }
  } })
  const originalTimeout = globalThis.setTimeout
  const timers = []
  try {
    globalThis.setTimeout = fn => { timers.push(fn); return 1 }
    globalThis.__effects.splice(0).forEach(f => f())
  } finally { globalThis.setTimeout = originalTimeout }
  timers.forEach(f => f())
  await new Promise(setImmediate)
  assert.deepEqual(request, { produto_id: 503, largura: 1.5, altura: 2, quantidade: 1, desconto: 0, perfil_comercial: 'VAREJO', cor: 'CINZA', acionamento: 'manual', incluir_kit_instalacao: false })
  assert.ok(state.result.preco_disponivel)
  assert.equal(product.price, 132.16)
  assert.equal(suggestedProductPrice(product, 'Varejo'), 132.16)
  assert.equal(productLineSubtotal(product, 'Varejo'), 396.48)
  console.log('Screen Standard: nome único, BRANCO/CINZA, ID 503, motor existente e preço sugerido aprovados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
