const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { registerHooks } = require('node:module')

const filename = path.join(__dirname, '../src/components/ProductCommercialForm.tsx')
const url = pathToFileURL(filename).href
let compiled
registerHooks({
  load(moduleUrl, context, next) {
    if (moduleUrl === url) return { format: 'module', source: compiled, shortCircuit: true }
    return next(moduleUrl, context)
  },
})

const walk = node => !node || typeof node !== 'object' ? []
  : Array.isArray(node) ? node.flatMap(walk) : [node, ...walk(node.props?.children)]
const field = (tree, label) => walk(tree).find(node => node.type === 'label' && node.props.children?.[0] === label)
const select = (tree, label) => walk(field(tree, label)).find(node => node.type === 'select')
const wait = () => new Promise(resolve => setImmediate(resolve))

;(async () => {
  const { transformWithOxc } = await import('vite')
  let source = fs.readFileSync(filename, 'utf8')
    .replace("import { ProductFiscalPanel } from './ProductFiscalPanel'", 'const ProductFiscalPanel=()=>null')
    .replace("import { useAuthSession } from './AuthGate'", 'const useAuthSession=()=>null')
    .replace("import { commercialDisplayText } from '../utils/commercialDisplay'", 'const commercialDisplayText=value=>value')
    .replace("import { useEffect, useRef, useState } from 'react'", 'const {useEffect,useRef,useState}=globalThis.productTestHooks')
    .replace(/import \{\s*createProduct,[\s\S]*?\} from '\.\.\/services\/api'/,
      'const {createProduct,createProductGroup,getProductGroups,getProductTechnicalClassifications,getProductUnits,updateProductCommercial}=globalThis.productTestApi')
    .replace("import { formatCurrency, type ApiProduct } from '../types/budget'", 'const formatCurrency=value=>String(value)')
  compiled = (await transformWithOxc(source, filename, { jsx: { runtime: 'automatic' } })).code

  let slots, index, effects, mounted
  globalThis.productTestHooks = {
    useState(initial) {
      const current = index++
      if (!(current in slots)) slots[current] = typeof initial === 'function' ? initial() : initial
      return [slots[current], value => { slots[current] = typeof value === 'function' ? value(slots[current]) : value }]
    },
    useRef(initial) {
      const current = index++
      if (!(current in slots)) slots[current] = { current: initial }
      return slots[current]
    },
    useEffect(callback) { if (!mounted) effects.push(callback) },
  }
  let implementations = {}
  globalThis.productTestApi = Object.fromEntries([
    'createProduct', 'createProductGroup', 'getProductGroups',
    'getProductTechnicalClassifications', 'getProductUnits', 'updateProductCommercial',
  ].map(name => [name, (...args) => implementations[name](...args)]))
  const { ProductCommercialForm } = await import(url)
  const props = { catalog: [], onCancel() {}, onSaved() {}, onBusy() {} }
  function render() { index = 0; const tree = ProductCommercialForm(props); mounted = true; return tree }
  async function setup(api) {
    implementations = api
    slots = []; effects = []; mounted = false
    render()
    effects.forEach(effect => effect())
    await wait()
    return render()
  }
  const technical = { grupo_tecnico: [], familia_tecnica: [], modelo_tecnico: [] }
  const good = {
    getProductGroups: async () => [],
    getProductUnits: async () => ['UN', 'M²'],
    getProductTechnicalClassifications: async () => technical,
    createProductGroup: async nome => ({ nome }),
  }
  let tree = await setup({ ...good, getProductTechnicalClassifications: () => new Promise(() => {}) })
  assert.equal(select(tree, 'Unidade de venda').props.disabled, false)
  assert.equal(select(tree, 'Grupo do produto').props.disabled, false)
  assert.equal(select(tree, 'Grupo técnico').props.disabled, true)

  let createdProduct
  tree = await setup({
    ...good,
    createProduct: async payload => { createdProduct = payload; return { id: 1, ...payload } },
    getProductTechnicalClassifications: async () => { throw Error('erro') },
  })
  assert.equal(select(tree, 'Unidade de venda').props.disabled, false)
  assert.equal(select(tree, 'Grupo técnico').props.disabled, true)
  assert.ok(walk(tree).some(node => node.props?.role === 'alert' && String(node.props.children).includes('classificações técnicas')))
  assert.ok(walk(tree).some(node => node.type === 'p' && String(node.props.children).includes('Nenhum grupo')))

  let groupInput = walk(tree).find(node => node.type === 'input' && node.props.maxLength === 150)
  groupInput.props.onChange({ target: { value: 'Grupo novo' } })
  tree = render()
  walk(tree).find(node => node.type === 'button' && node.props.children === 'Cadastrar e selecionar grupo').props.onClick()
  await wait()
  tree = render()
  assert.equal(select(tree, 'Grupo do produto').props.value, 'Grupo novo')
  walk(tree).find(node => node.type === 'input' && node.props.autoFocus).props.onChange({ target: { value: 'Produto teste' } })
  tree = render()
  select(tree, 'Unidade de venda').props.onChange({ target: { value: 'UN' } })
  tree = render()
  walk(field(tree, 'Valor de custo (R$)')).find(node => node.type === 'input').props.onChange({ target: { value: '10' } })
  tree = render()
  walk(tree).find(node => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await wait()
  assert.equal(createdProduct.grupo_produto, 'Grupo novo')
  assert.equal(createdProduct.unidade_venda, 'UN')

  tree = await setup({ ...good, getProductGroups: async () => { throw Error('erro') } })
  assert.equal(select(tree, 'Grupo do produto').props.disabled, true)
  assert.equal(select(tree, 'Unidade de venda').props.disabled, false)
  assert.equal(select(tree, 'Grupo técnico').props.disabled, false)
  assert.ok(walk(tree).some(node => node.props?.role === 'alert' && String(node.props.children).includes('grupos de produto')))

  tree = await setup({ ...good, getProductUnits: async () => { throw Error('erro') } })
  assert.equal(select(tree, 'Unidade de venda').props.disabled, true)
  assert.equal(select(tree, 'Grupo do produto').props.disabled, false)
  assert.equal(select(tree, 'Grupo técnico').props.disabled, false)
  assert.ok(walk(tree).some(node => node.props?.role === 'alert' && String(node.props.children).includes('unidades')))
  console.log('Carregamentos independentes e cadastro de grupo vazio aprovados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
