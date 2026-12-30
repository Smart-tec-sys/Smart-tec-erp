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
    return compiled.has(url)
      ? { format: 'module', source: compiled.get(url), shortCircuit: true }
      : next(url, context)
  },
})
const nodes = tree => !tree || typeof tree !== 'object' ? []
  : Array.isArray(tree) ? tree.flatMap(nodes) : [tree, ...nodes(tree.props?.children)]
const text = tree => tree == null || typeof tree === 'boolean' ? ''
  : Array.isArray(tree) ? tree.map(text).join(' ') : typeof tree === 'object' ? text(tree.props?.children) : String(tree)

;(async () => {
  globalThis.fetch = () => { throw new Error('Screen 84 uses synthetic drafts without network or database') }
  globalThis.window = { confirm: () => true }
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
  async function compile(name, rewrite) {
    const file = path.join(root, name)
    compiled.set(pathToFileURL(file).href,
      (await transformWithOxc(rewrite(fs.readFileSync(file, 'utf8')), file, { jsx: { runtime: 'automatic' } })).code)
    return import(pathToFileURL(file))
  }
  const { roloKey } = await import(pathToFileURL(path.join(root, 'types/rolo.ts')))
  const { formatCurrency, productLineSubtotal } = await import(pathToFileURL(path.join(root, 'types/budget.ts')))
  const finished = {
    id: 84, nome: 'ROLÔ SCREEN 3% IMPORTADO', modelo_tecnico: 'ROLO', grupo_tecnico: 'PERSIANA_ROLO',
    tipo_produto: 'Produto fabricado', unidade_venda: 'M²', custo_final: 60, situacao: 'Ativo',
  }
  const duplicateScreen = { ...finished, id: 7, codigo_interno: null }
  const screenStandard = { ...finished, id: 503, nome: 'ROLÔ SCREEN 3% STANDARD' }
  const screen1 = { ...finished, id: 10, nome: 'ROLÔ SCREEN 1%' }
  const catalog = [duplicateScreen, finished, screenStandard, screen1, ...['BEGE', 'BRANCO', 'CINZA', 'PRETO'].map((color, index) => ({
    id: 184 + index, nome: `TECIDO SCREEN 3% IMPORTADO ${color}`, cor_componente: color,
    tipo_produto: 'Matéria-prima', grupo_tecnico: 'TECIDOS', unidade_venda: 'ML', situacao: 'Ativo',
  }))]
  const { BudgetProductRow } = await compile('components/BudgetProductRow.tsx', source => source
    .replace("import { useEffect, useMemo, useState } from 'react'", 'const useEffect=()=>{};const useMemo=fn=>fn();const useState=value=>[globalThis.__screen84RowState??value,next=>{globalThis.__screen84RowState=typeof next==="function"?next(globalThis.__screen84RowState??value):next}]')
    .replace("import { CurtainColorField } from './CurtainColorField'", 'function CurtainColorField(){}')
    .replace("import { FloatingProductSuggestions } from './FloatingProductSuggestions'", 'function FloatingProductSuggestions(){}')
    .replace("import { RoloMotorSelector } from './RoloMotorSelector'", 'function RoloMotorSelector(){}')
    .replace("import { MotorHelp } from './MotorHelp'", 'function MotorHelp(){}')
    .replace(/import \{ ZeroNumberInput, zeroInputValue \} from '[^']+'/, 'function ZeroNumberInput(){};const zeroInputValue=value=>value')
    .replace(/import \{ (\w+Simulation) \} from '[^']+'/g, 'function $1(){}'))

  let cells = [], cursor = 0, effects = [], dirty = false, page
  const writes = []
  let budgetOverride, reverseResponse = false
  globalThis.__screen84Hooks = {
    useState(initial) {
      const slot = cursor++
      if (!(slot in cells)) cells[slot] = typeof initial === 'function' ? initial() : initial
      return [cells[slot], value => { cells[slot] = typeof value === 'function' ? value(cells[slot]) : value; dirty = true }]
    },
    useRef(initial) { const slot = cursor++; return cells[slot] ?? (cells[slot] = { current: initial }) },
    useMemo: fn => fn(), useCallback: fn => fn,
    useEffect(fn, deps) {
      const slot = cursor++, previous = cells[slot]
      if (!previous || deps.some((value, index) => !Object.is(value, previous[index]))) {
        cells[slot] = deps; effects.push(fn)
      }
    },
  }
  globalThis.__screen84Api = {
    getAllProducts: async () => catalog,
    getClients: async () => [{ id: 1, nome: 'Cliente sintético Screen 84', tipo: 'Pessoa Física', documento: '52998224725',
      email: 'screen84@example.invalid', telefone_celular: '11999998888', cep: '01001000',
      logradouro: 'Rua Sintética', numero: '1', bairro: 'Centro', cidade: 'São Paulo', estado: 'SP' }],
    getBudget: async () => budgetOverride ?? ({ id: 50, numero: 'SINTETICO-SCREEN84', cliente_id: 1,
      perfil_comercial: 'DECORADOR', status: 'EM_ABERTO', desconto: 0, total_final: 880.08,
      itens: [{ id: 501, tipo_item: 'PRODUTO', produto_id: 84, descricao: finished.nome,
        unidade: 'M²', modelo_tecnico: 'ROLO', grupo_tecnico: 'PERSIANA_ROLO', cor: 'BRANCO',
        acionamento: 'manual', quantidade: 2, largura: 1.9, altura: 2,
        preco_unitario: 115.8, preco_unitario_manual: false, desconto: 0, subtotal: 880.08 }] }),
    getProductGroups: async () => [], getProductUnits: async () => ['M²'],
    getCommercialPartners: async () => [], getRepresentatives: async () => [], getFuncionariosCadastro: async () => [],
    createBudget: async () => { throw new Error('A synthetic reopened draft must not create a second budget') },
    updateBudget: async (id, payload) => { writes.push({ id, payload }); const itens=payload.itens.map(item=>({...item,id:item.id??504})); return { ...payload, id, numero: 'SINTETICO-SCREEN84',
      itens: reverseResponse ? itens.reverse() : itens } },
  }
  await compile('components/BudgetPaymentSection.tsx', source => source
    .replace("import { listFinanceRecords, type FinanceRecord } from '../services/api'", 'const listFinanceRecords=async()=>[];type FinanceRecord=any'))
  const { NewBudgetPage } = await compile('pages/NewBudgetPage.tsx', source => source
    .replace("import { useCallback, useEffect, useMemo, useRef, useState } from 'react'", 'const {useCallback,useEffect,useMemo,useRef,useState}=globalThis.__screen84Hooks')
    .replace("import { CadastroClienteDialog } from './CadastrosPage'", 'function CadastroClienteDialog(){}')
    .replace("import { RoloAccessoriesPanel } from '../components/RoloAccessoriesPanel'", 'function RoloAccessoriesPanel(){}')
    .replace(/^import \{.*\} from '..\/services\/api'$/m, 'const {createBudget,getAllProducts,getBudget,getClients,updateBudget,createProduct,getProductGroups,getProductUnits,convertBudgetToOrder,getCommercialPartners,getRepresentatives,getFuncionariosCadastro}=globalThis.__screen84Api')
    .replace(/^import \{ listarServicos,.*$/m, 'const listarServicos=async()=>[];type Servico=any')
    .replace(/^import \{ (BudgetProductRow|BudgetClientPicker|BudgetServiceRow|BudgetSummary|ZeroNumberInput) \} from '[^']+'$/gm, 'function $1(){}')
    .replace(/^import \{ CommercialRegistrationDialog,.*$/m, "function CommercialRegistrationDialog(){};const CREATE_COMMERCIAL_VALUE='__CREATE__'"))
  const render = () => { cursor = 0; dirty = false; return page = NewBudgetPage({ budgetId: 50, onBack() {}, onSaved() {} }) }
  async function settle() {
    for (let turn = 0; turn < 12; turn++) {
      render(); effects.splice(0).forEach(effect => effect()); await new Promise(setImmediate)
      if (!dirty && effects.length === 0) break
    }
    return render()
  }
  const component = name => nodes(page).find(node => node.type?.name === name).props
  const row = () => component('BudgetProductRow')
  const summary = () => component('BudgetSummary')
  const rowTree = () => BudgetProductRow(row())
  const drive = () => nodes(rowTree()).find(node => node.type === 'select' && node.props['aria-label']?.startsWith('Motor? de '))
  const profileSelect = () => nodes(page).find(node => node.type === 'select' &&
    nodes(node).some(option => option.type === 'option' && option.props.value === 'DECORADOR'))
  const identity = product => ({ productId: product.productId, color: product.color, width: product.width,
    height: product.height, quantity: product.quantity })
  globalThis.__screen84RowState = undefined
  await settle()
  const expectedIdentity = identity(row().product)
  assert.deepEqual(expectedIdentity, { productId: 84, color: 'BRANCO', width: '1,9', height: '2', quantity: 2 })
  assert.equal(row().product.historico.id, 501)
  assert.equal(productLineSubtotal(row().product, 'Decorador'), 880.08)
  assert.ok(!nodes(rowTree()).some(node => node.type?.name === 'RoloSimulation' || node.type?.name === 'RoloMotorSelector'))
  await summary().onSave(); await settle()
  assert.equal(writes.at(-1).payload.itens[0].id, 501)
  assert.equal(writes.at(-1).payload.itens[0].subtotal, 880.08)
  const enableRecalculation = async () => {
    if (row().product.historico && !row().product.recalcular) {
      const button = nodes(rowTree()).find(node => node.type === 'button' && text(node) === 'Recalcular este item')
      button.props.onClick()
      await settle()
    }
  }
  await enableRecalculation()
  const productSearch = nodes(rowTree()).find(node => node.type === 'input' && node.props.placeholder === 'Ex.: rolo bk denver')
  productSearch.props.onChange({ target: { value: 'ROLO SCREEN' } })
  const screenCollections = nodes(rowTree()).filter(node => node.type === 'button' && text(node).includes('ROLÔ SCREEN'))
  assert.deepEqual(screenCollections.map(text).filter(label => /Screen \d+%/.test(label))
    .map(label => label.match(/Screen \d+%[^ ]*(?: [A-Za-z]+)?/)?.[0]).sort(),
  ['Screen 1%', 'Screen 3% Importado', 'Screen 3% Standard'].sort(),
  'one commercial Screen selection keeps distinct active collections selectable')
  productSearch.props.onChange({ target: { value: 'ROLO SCREEN 3% IMPORTADO' } })
  const screenChoices = nodes(rowTree()).filter(node => node.type === 'button' && text(node).includes('ROLÔ SCREEN'))
  assert.equal(screenChoices.length, 1, 'duplicate commercial Screen records collapse to the confirmed finished ID')
  screenChoices[0].props.onClick()
  await settle()
  assert.equal(row().product.productId, 84, 'commercial Screen selection retains the working finished-product ID')
  const colorField = nodes(rowTree()).find(node => node.props?.className === 'field product-field-color')
  assert.deepEqual(nodes(colorField).filter(node => node.type === 'option' && node.props.value).map(node => node.props.value),
    ['BEGE', 'BRANCO', 'CINZA', 'PRETO'], 'manual colors remain dynamic from synthetic fabric catalog')
  assert.deepEqual(nodes(drive()).filter(option => option.type === 'option').map(option => [option.props.value, option.props.children]),
    [['manual', 'Manual'], ['motorizado', 'Motorizado']], 'orçamento diferencia acionamento manual e motorizado')

  const profiles = [
    { code: 'DECORADOR', label: 'Decorador', manual: 115.8, motor: 157.89, motorSubtotal: 1200 },
    { code: 'VAREJO', label: 'Varejo', manual: 120, motor: 210.53, motorSubtotal: 1600 },
    { code: 'CONSUMIDOR_FINAL', label: 'Consumidor final', manual: 150, motor: 263.16, motorSubtotal: 2000 },
  ]
  const result = (unitPrice, subtotal, motorized) => ({
    modelo: 'ROLÔ', tipo_acionamento: motorized ? 'MOTORIZADO' : 'MANUAL', quantidade_pecas: 2,
    area_real_m2: 7.6, area_faturavel_m2: 7.6, minimo_faturavel_aplicado: false,
    bitola_tecnica: '38mm', acionamento_permitido: motorized ? 'motorizado' : 'manual',
    requer_confirmacao_vendedor: false, observacao_tecnica: null, fabricacao_por_peca: {},
    componentes_tecnicos: {}, custo_tecnico: motorized ? 400 : 60, custo_cadastrado: 60,
    preco_unitario: unitPrice, subtotal, preco_disponivel: true,
    origem_preco: motorized ? 'RECEITA_TECNICA_EMPRESA' : 'TABELA_COMERCIAL', alertas: [], aviso: 'Fixture sintética',
  })
  let stale
  async function checkProfile(profile, motorized) {
    await enableRecalculation()
    profileSelect().props.onChange({ target: { value: profile.code } })
    await settle()
    assert.deepEqual(identity(row().product), expectedIdentity)
    // RoloMotorSelector é simulado; reproduz o preço sugerido que o seletor real grava.
    if (motorized) {
      row().onChange({...row().product, motorSuggestedPrice: 300, motorPrice: 300, motorPriceManual:false})
      await settle()
    }
    const key = roloKey(row().product, profile.label)
    assert.equal(row().product.rolo, undefined, 'changing commercial profile invalidates its prior simulation')
    assert.equal(productLineSubtotal(row().product, profile.label), 0, 'pending profile must not expose an old subtotal')
    if (stale) {
      assert.notEqual(key, stale.key)
      row().onRolo(row().product.id, stale)
      await settle()
      assert.equal(row().product.rolo, undefined, 'a delayed simulation from another profile/drive must be ignored')
    }
    const unitPrice = motorized ? profile.motor : profile.manual
    const subtotal = Math.round(unitPrice * 7.6 * 100) / 100
    const state = { key, result: result(unitPrice, subtotal, motorized) }
    row().onRolo(row().product.id, state)
    await settle()
    assert.equal(row().product.price, unitPrice, 'simulation already supplies the final commercial unit price')
    assert.equal(row().product.suggestedPrice, unitPrice)
    assert.equal(productLineSubtotal(row().product, profile.label), subtotal, 'final server subtotal is not marked up again')
    assert.equal(summary().clientTotal, subtotal)
    const priceInput = nodes(rowTree()).find(node => node.type?.name === 'ZeroNumberInput' && node.props['aria-label']?.startsWith('Valor unitário de '))
    assert.equal(priceInput.props.value, unitPrice)
    const total = nodes(rowTree()).find(node => node.props?.className === 'product-subtotal')
    assert.ok(text(total).includes(formatCurrency(subtotal)))
    const count = writes.length
    await summary().onSave(); await settle()
    assert.equal(writes.length, count + 1)
    const saved = writes.at(-1)
    assert.equal(saved.id, 50)
    assert.equal(saved.payload.perfil_comercial, profile.code)
    const item = saved.payload.itens[0]
    assert.equal(item.produto_id, 84); assert.equal(item.cor, 'BRANCO')
    assert.equal(item.quantidade, 2); assert.equal(item.largura, 1.9); assert.equal(item.altura, 2)
    assert.equal(item.preco_unitario, unitPrice); assert.equal(item.subtotal, subtotal)
    assert.equal(item.preco_unitario_manual, false)
    assert.equal(item.acionamento, motorized ? 'motorizado' : 'manual')
    stale = state
  }
  for (const profile of profiles) await checkProfile(profile, false)

  await enableRecalculation()
  drive().props.onChange({ target: { value: 'motorizado' } })
  await settle()
  assert.deepEqual(identity(row().product), expectedIdentity)
  assert.equal(row().product.rolo, undefined)
  assert.equal(row().product.suggestedPrice, undefined)
  const beforePendingSave = writes.length
  await summary().onSave(); await settle()
  assert.equal(writes.length, beforePendingSave, 'an unresolved motor simulation cannot save the old manual total')
  assert.match(text(page), /Rolô.*salvamento.*bloqueado|Rolô:.*aguarde/)
  row().onChange({ ...row().product, motorProdutoId: 355 })
  await settle()
  for (const profile of profiles) await checkProfile(profile, true)
  assert.equal(writes.at(-1).payload.itens[0].dados_tecnicos.rolo.motor_produto_id, 355)

  await enableRecalculation()
  drive().props.onChange({ target: { value: 'manual' } })
  await settle()
  assert.deepEqual(identity(row().product), expectedIdentity)
  assert.equal(row().product.motorProdutoId, undefined)
  assert.equal(row().product.rolo, undefined)
  const back = row(), profile = profiles[2]
  back.onRolo(back.product.id, { key: roloKey(back.product, profile.label), result: result(150, 1140, false) })
  await settle()
  assert.equal(row().product.price, 150, 'returning to manual restores its final table price after recalculation')
  assert.equal(summary().clientTotal, 1140)

  const firstBudget = await globalThis.__screen84Api.getBudget()
  budgetOverride = { ...firstBudget, total_final: 1100.08,
    itens: [
      firstBudget.itens[0],
      { ...firstBudget.itens[0], id: 502, cor: 'PRETO', preco_unitario: 100, subtotal: 200 },
      { id: 503, tipo_item: 'SERVICO', descricao: 'Instalação', unidade: 'UN', quantidade: 1,
        largura: 0, altura: 0, preco_unitario: 20, desconto: 0, subtotal: 20 },
    ],
  }
  reverseResponse = true
  cells = []; cursor = 0; effects = []; dirty = false
  await settle()
  const rows = () => nodes(page).filter(node => node.type?.name === 'BudgetProductRow').map(node => node.props)
  assert.deepEqual(rows().map(r => r.product.historico.id), [501, 502])
  rows()[0].onRemove()
  await settle()
  await summary().onSave(); await settle()
  assert.deepEqual(writes.at(-1).payload.itens_removidos_ids, [501])
  assert.deepEqual(writes.at(-1).payload.itens.map(item => item.id), [502, 503])
  assert.equal(row().product.historico.id, 502)
  assert.equal(row().product.historico.subtotal, 200)
  assert.equal(component('BudgetServiceRow').service.historico.id, 503)
  await summary().onSave(); await settle()
  assert.deepEqual(writes.at(-1).payload.itens_removidos_ids, [])
  assert.deepEqual(writes.at(-1).payload.itens.map(item => item.id), [502, 503])
  nodes(page).find(node => node.type === 'button' && text(node).includes('Adicionar produto')).props.onClick()
  await settle()
  let newRow = rows().find(r => !r.product.historico)
  newRow.onChange({...newRow.product,productId:84,product:finished.nome,unit:'M2',color:'BEGE',
    width:'1,9',height:'2',quantity:2,roloKind:'MANUAL',acionamento:'manual'})
  await settle()
  newRow = rows().find(r => !r.product.historico)
  newRow.onRolo(newRow.product.id, {key:roloKey(newRow.product,'Decorador'),result:result(100,760,false)})
  await settle()
  await summary().onSave(); await settle()
  assert.equal(writes.at(-1).payload.itens.find(item=>item.id===502).subtotal, 200)
  assert.equal(writes.at(-1).payload.itens.find(item=>item.id===503).subtotal, 20)
  assert.ok(writes.at(-1).payload.itens.some(item=>!item.id && item.cor==='BEGE'))
  assert.deepEqual(rows().map(r=>r.product.historico.id).sort(),[502,504])
  assert.equal(component('BudgetServiceRow').service.historico.id,503)
  console.log('Screen 84: real row preserves id/color/measures/quantity; all profiles and drives invalidate stale results; final prices stay final; pending motor cannot save. Synthetic draft only.')
})().catch(error => { console.error(error); process.exitCode = 1 })
