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
        try { return next(`${spec}.ts`, context) } catch { return next(`${spec}.tsx`, context) }
      }
      throw error
    }
  },
  load(url, context, next) {
    if (compiled.has(url)) return { format: 'module', source: compiled.get(url), shortCircuit: true }
    return next(url, context)
  },
})

const nodes = tree => !tree || typeof tree !== 'object' ? [] : Array.isArray(tree) ? tree.flatMap(nodes) : [tree, ...nodes(tree.props?.children)]
const text = tree => tree == null || typeof tree === 'boolean' ? '' : Array.isArray(tree) ? tree.map(text).join('') : typeof tree === 'object' ? text(tree.props?.children) : String(tree)

;(async () => {
  const { transformWithOxc } = await import('vite')
  const root = path.join(__dirname, '../src')
  let state = [], index = 0, saved = []
  globalThis.serviceTestHooks = {
    useState(initial) {
      const slot = index++
      if (!(slot in state)) state[slot] = initial
      return [state[slot], value => { state[slot] = typeof value === 'function' ? value(state[slot]) : value }]
    },
    useEffect() {},
  }
  globalThis.serviceTestApi = {
    criarServico: async payload => { saved.push(payload) },
    atualizarServico: async () => { throw new Error('Atualização inesperada') },
    listarServicos: async () => [],
  }
  async function compile(relative, transform = x => x) {
    const file = path.join(root, relative)
    compiled.set(pathToFileURL(file).href, (await transformWithOxc(transform(fs.readFileSync(file, 'utf8')), file, { jsx: { runtime: 'automatic' } })).code)
    return import(pathToFileURL(file))
  }
  await compile('components/ZeroNumberInput.tsx')
  const { ServicosPage } = await compile('pages/ServicosPage.tsx', source => source
    .replace("import { useEffect, useState } from 'react'", 'const {useEffect,useState}=globalThis.serviceTestHooks')
    .replace(/^import \{ atualizarServico, criarServico, listarServicos,.*$/m, 'const {atualizarServico,criarServico,listarServicos}=globalThis.serviceTestApi'))
  let page
  const render = () => { index = 0; page = ServicosPage(); return page }
  const label = name => nodes(page).find(n => n.type === 'label' && text(n).startsWith(name))
  const field = name => nodes(label(name)).find(n => n.type?.name === 'ZeroNumberInput')
  render()
  nodes(page).find(n => n.type === 'button' && text(n).includes('Novo serviço')).props.onClick()
  render()
  field('Custo').props.onTextChange('0,')
  render()
  assert.equal(field('Custo').props.value, '0,')
  field('Custo').props.onTextChange('0,70')
  render()
  field('Preço de venda').props.onTextChange('0.70')
  render()
  field('Comissão (%)').props.onTextChange('100,0001')
  render()
  nodes(page).find(n => n.type === 'form').props.onSubmit({ preventDefault() {} })
  await new Promise(setImmediate)
  assert.equal(saved.length, 0)
  render()
  assert.match(text(page), /limites e da precisão/)
  field('Comissão (%)').props.onTextChange('')
  render()
  nodes(page).find(n => n.type === 'form').props.onSubmit({ preventDefault() {} })
  await new Promise(setImmediate)
  assert.equal(saved.length, 1)
  assert.equal(saved[0].custo, 0.7)
  assert.equal(saved[0].preco_venda, 0.7)
  assert.equal(saved[0].comissao, null)
  console.log('Serviços: decimal com vírgula e ponto, estados intermediários, limites e comissão vazia aprovados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
