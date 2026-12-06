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
        for (const extension of ['.ts', '.tsx']) {
          try { return next(spec + extension, context) } catch {}
        }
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
  globalThis.fetch = () => { throw new Error('Este teste não pode consultar rede ou banco') }
  const { transformWithOxc } = await import('vite')
  const file = path.join(__dirname, '../src/components/BudgetProductRow.tsx')
  const source = fs.readFileSync(process.argv[2] || file, 'utf8')
    .replace("import { FloatingProductSuggestions } from './FloatingProductSuggestions'", 'const FloatingProductSuggestions = ({ children }) => children')
    .replace("import { CurtainColorField } from './CurtainColorField'", 'const CurtainColorField = () => null')
    .replace("import { useEffect, useMemo, useState } from 'react'", `const useMemo = f => f(); const useEffect = f => { globalThis.__effects.push(f) }; const useState = initial => [globalThis.__query ?? initial, value => { globalThis.__query = value }]`)
    .replace(/import \{ ZeroNumberInput, zeroInputValue \} from '[^']+'/g, 'const ZeroNumberInput = () => null; const zeroInputValue = v => v')
    .replace("import { RoloMotorSelector } from './RoloMotorSelector'", 'const RoloMotorSelector = () => null')
    .replace("import { MotorHelp } from './MotorHelp'", 'const MotorHelp = () => null')
    .replace(/import \{ (\w+Simulation) \} from '[^']+'/g, 'const $1 = () => null')
  compiled.set(pathToFileURL(file).href, (await transformWithOxc(source, file, { jsx: { runtime: 'automatic' } })).code)
  const { BudgetProductRow } = await import(pathToFileURL(file))
  const { emptyProduct } = await import(pathToFileURL(path.join(__dirname, '../src/types/budget.ts')))
  const { roloKey } = await import(pathToFileURL(path.join(__dirname, '../src/types/rolo.ts')))
  const nodes = tree => !tree || typeof tree !== 'object' ? [] : Array.isArray(tree) ? tree.flatMap(nodes) : [tree, ...nodes(tree.props?.children)]
  const rolo = (id, nome, extra = {}) => ({ id, nome, modelo_tecnico: 'ROLO', grupo_tecnico: 'PERSIANA_ROLO', tipo_produto: 'Produto fabricado', unidade_venda: 'M²', valor_custo: 100, status_comercial: 'ATIVO', ...extra })
  const item = (p, extra = {}) => ({ ...emptyProduct(1), productId: p.id, product: p.nome, code: p.codigo_interno || '', color: p.cor || '', roloKind: 'MANUAL', acionamento: 'manual', width: '1,50', height: '2,00', price: 210, ...extra })
  let changed
  const render = (catalog, product = emptyProduct(1), query) => {
    globalThis.__query = query; globalThis.__effects = []
    const props = { product, catalog, commercialType: 'Varejo', onChange: p => { changed = p }, onRemove() {}, onRomana() {}, onRomanaTeto() {}, onRolo() {}, onDoubleVision() {}, onCurtain() {} }
    let tree = BudgetProductRow(props)
    if (query === undefined) {
      globalThis.__effects.splice(0).forEach(f => f())
      tree = BudgetProductRow(props)
    }
    return tree
  }
  const colorSelect = tree => nodes(tree).find(n => n.type === 'select')
  const colors = tree => nodes(colorSelect(tree)).filter(n => n.type === 'option' && n.props.value !== '').map(n => n.props.children)
  const selectColor = (tree, value) => colorSelect(tree).props.onChange({ target: { value: String(value) } })
  const name = tree => nodes(tree).find(n => n.type === 'input' && n.props.autoComplete === 'off').props.value
  const suggestions = tree => nodes(tree).filter(n => n.type === 'div' && n.props.className === 'product-suggestions').flatMap(n => nodes(n).filter(c => c.type === 'button'))

  // Consolidação documentada: antigas cores inativas; MARROM existe só no tecido.
  const napoles = rolo(3530, 'ROLÔ BK NAPOLES', { familia_tecnica: 'ROLO_BK_NAPOLES', varia_cor: true, codigo_interno: 'NAP-BASE', custo_final: 80.0521 })
  const inactive = ['BEGE', 'BRANCO', 'CINZA', 'CREME'].map((cor, i) => rolo(3358 + i, `ROLÔ BK.NÁPOLES (${cor})`, { cor, status_comercial: 'INATIVO' }))
  const fabric = { id: 1003, nome: 'BK. NÁPOLES (MARROM)', cor: 'MARROM', grupo_produto: 'Tecidos', tipo_produto: 'Componente', valor_custo: 41.39 }
  const napolesCatalog = [napoles, ...inactive, fabric]
  for (const acionamento of ['manual', 'motorizado']) {
    const product = item(napoles, { acionamento, rolo: { key: 'anterior', result: { subtotal: 630 } } })
    let tree = render(napolesCatalog, product)
    assert.deepEqual(colors(tree), ['BEGE', 'BRANCO', 'CINZA', 'CREME'])
    assert.ok(!colorSelect(tree).props.disabled)
    selectColor(tree, 'CINZA')
    assert.deepEqual(changed, { ...product, color: 'CINZA', rolo: undefined }, 'cor consolidada preserva acabado, preço e acionamento')
    tree = render(napolesCatalog, changed)
    assert.equal(colorSelect(tree).props.value, 'CINZA')
    assert.equal(name(tree), 'ROLÔ BK NAPOLES')
  }
  const denver = rolo(3531, 'ROLÔ BK.DENVER', { familia_tecnica: 'ROLO_BK_DENVER', varia_cor: true })
  assert.deepEqual(colors(render([denver, ...napolesCatalog], item(denver))), ['BEGE', 'BRANCO', 'CINZA'])
  assert.deepEqual(colors(render([{ ...napoles, varia_cor: false }], item(napoles))), [], 'fallback restrito às bases que variam cor')

  // Formato Brisk observado + alias Brisck e ordens legadas de cor/bitola.
  const brisk = [
    rolo(1290, 'ROLÔ BK.BRISK 32MM BEGE', { fornecedor_id: 4 }),
    rolo(1291, 'ROLÔ BK BRISCK (BRANCO) 32MM', { fornecedor_id: 4, produto_base: 'ROLÔ BK BRISCK BRANCO 32MM' }),
    rolo(1292, 'ROLÔ BK. BRISK LIGHT GREY 32MM', { fornecedor_id: 4 }),
    rolo(1293, 'ROLÔ BK BRISCK 32 MM - PEACH', { fornecedor_id: 4 }),
  ]
  const excluded = [
    rolo(1300, 'ROLÔ BK BRISK 38MM PRETO', { fornecedor_id: 4 }),
    rolo(1301, 'ROLÔ BK BRISK 32MM MARROM', { fornecedor_id: 5 }),
    rolo(1302, 'ROLÔ BK BRISK 32MM NAVY', { fornecedor_id: 4, colecao: 'PREMIUM' }),
    rolo(1303, 'ROLÔ BK BRISK 32MM BLACK', { fornecedor_id: 4, modelo: 'MOTORIZADA' }),
    rolo(1304, 'ROLÔ BK NAPOLES 32MM CREME', { fornecedor_id: 4 }),
    rolo(1305, 'ROLÔ BK BRISK 32MM GELO', { fornecedor_id: 4, status_comercial: 'INATIVO' }),
  ]
  const briskCatalog = [...brisk, ...excluded]
  const before = JSON.stringify(briskCatalog)
  let tree = render(briskCatalog, item(brisk[0], { acionamento: 'motorizado' }))
  assert.deepEqual(colors(tree), ['BEGE', 'BRANCO', 'LIGHT GREY', 'PEACH'])
  selectColor(tree, 1291)
  assert.equal(changed.productId, 1291)
  assert.equal(changed.color, 'BRANCO')
  assert.equal(changed.roloKind, 'MANUAL')
  assert.equal(changed.acionamento, 'motorizado')
  assert.equal(changed.price, 0, 'continua aguardando preço do motor')
  assert.equal(changed.rolo, undefined)
  assert.equal(JSON.parse(roloKey(changed, 'Varejo'))[6], 'BRANCO')
  assert.equal(name(render(briskCatalog, changed)), 'ROLÔ BK BRISCK 32MM')
  const groupedSuggestions = suggestions(render(briskCatalog, emptyProduct(1), 'rolô bk'))
  assert.equal(groupedSuggestions.filter(n => brisk.some(p => p.id === Number(n.key))).length, 1, 'uma sugestão para as cores da mesma bitola')
  assert.ok(groupedSuggestions.some(n => Number(n.key) === 1300), 'bitola distinta continua disponível')
  assert.equal(JSON.stringify(briskCatalog), before, 'nenhum custo ou cadastro alterado')

  const lugano = [rolo(548, 'ROLÔ BK.LUGANO (BEGE)'), rolo(549, 'ROLÔ BK LUGANO (BRANCO)'), rolo(550, 'ROLÔ BK. LUGANO (MARROM)')]
  assert.deepEqual(colors(render([...lugano, ...napolesCatalog], item(lugano[0]))), ['BEGE', 'BRANCO', 'MARROM'])
  const otherBk = rolo(1400, 'ROLÔ BK VENEZA (CHAMPAGNE) 38MM')
  assert.deepEqual(colors(render([otherBk], item(otherBk))), ['CHAMPAGNE'], 'preserva cores legadas fora da lista de sufixos')
  const motorized = brisk.slice(0, 2).map(p => ({ ...p, modelo: 'MOTORIZADA' }))
  tree = render(motorized, item(motorized[0], { roloKind: 'MOTORIZADA', acionamento: undefined }))
  selectColor(tree, 1291)
  assert.equal(changed.acionamento, 'motorizado', 'orçamento legado sem acionamento usa o padrão do modelo')

  // Preserva exatamente a rota de cores já existente da Screen 3% Importada.
  const screen = rolo(7, 'ROLO SCREEN 3% IMPORTADO')
  const screenFabrics = ['BEGE', 'BRANCO', 'CINZA', 'PRETO'].map((cor, i) => ({ id: 2000 + i, nome: `SCREEN 3% IMPORTADA - ${cor} - 2,50M`, cor, grupo_produto: 'Tecidos', tipo_produto: 'Componente' }))
  const screenCatalog = [screen, ...screenFabrics, { ...screenFabrics[0], id: 3000, nome: 'SCREEN 3% STANDARD - MARROM', cor: 'MARROM' }, { ...screenFabrics[0], id: 3001, nome: 'SCREEN 3% IMPORTADA - AZUL', cor: 'AZUL' }, ...briskCatalog]
  const screenProduct = item(screen, { acionamento: 'motorizado', rolo: { key: 'anterior' } })
  tree = render(screenCatalog, screenProduct)
  assert.deepEqual(colors(tree), ['BEGE', 'BRANCO', 'CINZA', 'PRETO'])
  selectColor(tree, 'PRETO')
  assert.deepEqual(changed, { ...screenProduct, color: 'PRETO', rolo: undefined })
  assert.equal(colorSelect(render(screenCatalog, changed)).props.value, 'PRETO')

  const fortaleza = [
    rolo(123, 'ROLÔ FORTALEZA (WHITE / 2,50)', { familia_tecnica: 'ROLO_FORTALEZA_2_50M' }),
    rolo(124, 'ROLÔ FORTALEZA (BEGE / 2,50)', { familia_tecnica: 'ROLO_FORTALEZA_2_50M' }),
  ]
  const fortalezaCatalog = [...fortaleza]
  const fortalezaProduct = item(fortaleza[0], { acionamento: 'manual' })
  tree = render(fortalezaCatalog, fortalezaProduct)
  assert.deepEqual(colors(tree), ['WHITE', 'BEGE'])
  selectColor(tree, 124)
  assert.equal(changed.productId, 124, 'cor BEGE seleciona seu acabado real')
  assert.equal(changed.color, 'BEGE')
  assert.equal(changed.acionamento, 'manual')
  assert.equal(changed.rolo, undefined)
  tree = render(fortalezaCatalog, changed)
  assert.equal(colorSelect(tree).props.value, '124')
  assert.equal(name(tree), 'ROLÔ FORTALEZA')
  assert.deepEqual(
    colors(render([fortaleza[0], { ...fortaleza[1], familia_tecnica: 'OUTRA_FAMILIA' }], fortalezaProduct)),
    ['WHITE'],
    'não agrupa produtos de outra família técnica'
  )

  console.log('BK Nápoles, Denver, Brisk/Brisck, Lugano, Screen 3% Importada e Fortaleza: cores, agrupamento, bitola, fornecedor, acionamento e custos preservados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
