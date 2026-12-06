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
const nodes = tree => !tree || typeof tree !== 'object' ? [] : Array.isArray(tree) ? tree.flatMap(nodes) : [tree, ...nodes(tree.props?.children)]
;(async () => {
  const { transformWithOxc } = await import('vite')
  const root = path.join(__dirname, '../src')
  const file = path.join(root, 'components/RoloAccessoriesPanel.tsx')
  const source = fs.readFileSync(file, 'utf8')
    .replace("import { useEffect, useState } from 'react'", 'const useEffect=f=>globalThis.__effects.push(f);const useState=v=>[globalThis.__state??v,s=>{globalThis.__state=s}]')
    .replace("import { getRoloAccessories, type RoloAccessory, type RoloRequest } from '../services/api'", 'const getRoloAccessories=v=>globalThis.__getAccessories(v);type RoloAccessory=any;type RoloRequest=any')
  compiled.set(pathToFileURL(file).href, (await transformWithOxc(source, file, { jsx: { runtime: 'automatic' } })).code)
  const { RoloAccessoriesPanel } = await import(pathToFileURL(file))
  const { createRoloAccessoryProduct } = await import(pathToFileURL(path.join(root, 'utils/roloAccessory.ts')))
  const { technicalItemData } = await import(pathToFileURL(path.join(root, 'utils/technicalSimulation.ts')))
  const { productLineSubtotal } = await import(pathToFileURL(path.join(root, 'types/budget.ts')))
  globalThis.__effects = []
  const requests = []
  const accessory = { produto_id: 888, nome: 'Controle sintético', codigo: 'CTRL', tipo: 'CONTROLE_RF', canais: 6 }
  globalThis.__getAccessories = async inputs => { requests.push(inputs); return [accessory] }
  const rolo = { id: 1, productId: 503, color: 'BRANCO', width: '1,90', height: '2', quantity: 1,
    discount: 0, environment: 'Sala', roloKind: 'MANUAL', acionamento: 'motorizado', motorProdutoId: 355 }
  let added
  const props = { products: [rolo, { ...rolo, id: 2, environment: ' sala ' }], profile: 'VAREJO',
    onAdd: (item, ambiente) => { added = { item, ambiente } } }
  RoloAccessoriesPanel(props)
  await globalThis.__effects.shift()()
  await new Promise(setImmediate)
  const tree = RoloAccessoriesPanel(props)
  assert.equal(requests.length, 1)
  assert.equal(requests[0].length, 2, 'o ambiente reúne as duas persianas')
  nodes(tree).find(node => node.type === 'select').props.onChange({ target: { value: '888' } })
  assert.deepEqual(added, { item: accessory, ambiente: 'Sala' })
  const row = createRoloAccessoryProduct(accessory, [{ id: 888, nome: accessory.nome, codigo_interno: 'CTRL', valor_custo: 20 }], 'Varejo', 3, added.ambiente)
  assert.equal(row.quantity, 1)
  assert.equal(productLineSubtotal(row, 'Varejo'), 40)
  assert.equal(productLineSubtotal({ ...row, quantity: 2 }, 'Varejo'), 80)
  assert.deepEqual(technicalItemData(row), { acessorio_rolo: { vinculo: 'AMBIENTE' } })
  console.log('Acessório Rolô: ambiente compartilhado, item opcional e cobrança por unidade aprovados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
