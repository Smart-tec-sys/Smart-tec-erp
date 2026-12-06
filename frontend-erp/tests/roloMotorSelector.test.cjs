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
  const file = path.join(root, 'components/RoloMotorSelector.tsx')

  let cells = [], index = 0, effects = [], requests = []
  let changed, product
  let timers = []

  globalThis.__motorHooks = {
    useState(value) {
      const n = index++
      if (!(n in cells)) cells[n] = value
      return [cells[n], next => { cells[n] = next }]
    },
    useEffect(fn, deps) {
      const n = index++
      if (!cells[n] || deps.some((v,i)=>v!==cells[n][i])) {
        cells[n] = deps
        effects.push(fn)
      }
    }
  }

  globalThis.__motorApi = async payload => {
    requests.push(payload)
    return [
      { produto_id:1255, kits:[{produto_id:356}] },
      { produto_id:1256, kits:[{produto_id:359}] },
      { produto_id:1257, kits:[] }
    ]
  }

  const source = fs.readFileSync(file,'utf8')
    .replace("import { useEffect, useState } from 'react'",
      'const {useEffect,useState}=globalThis.__motorHooks')
    .replace("import { getRoloMotors } from '../services/api'",
      'const getRoloMotors=globalThis.__motorApi')

  assert.ok(source.includes('const getRoloMotors=globalThis.__motorApi'))
  assert.ok(source.includes('globalThis.__motorHooks'))

  compiled.set(pathToFileURL(file).href,
    (await transformWithOxc(source,file,{
      jsx:{runtime:'automatic'}
    })).code)

  const {RoloMotorSelector} = await import(pathToFileURL(file))

  const catalog = [
    {id:1255,nome:'Motor A',nome_fornecedor:'EMTECO'},
    {id:1256,nome:'Motor B',nome_fornecedor:'ACAO'},
    {id:1257,nome:'Motor incompativel',nome_fornecedor:'EMTECO'},
    {id:356,nome:'Kit sintetico'}
  ]

  product = {
    id:1, productId:84, product:'Screen',
    width:'1,50', height:'2,00',
    quantity:1, color:'BRANCO',
    roloKind:'MANUAL', acionamento:'manual'
  }

  function render() {
    index=0
    return RoloMotorSelector({
      product,catalog,
      onChange:next=>{changed=next;product=next}
    })
  }

  function selects(tree) {
    return nodes(tree).filter(n=>n.type==='select')
  }

  function options(tree) {
    return nodes(tree)
      .filter(n=>n.type==='option')
      .map(n=>n.props.value)
  }

  assert.equal(render(),null)

  product={...product,acionamento:'motorizado'}
  render()

  const originalTimeout=globalThis.setTimeout

  try {
    globalThis.setTimeout=fn=>{timers.push(fn);return 1}
    effects.splice(0).forEach(fn=>fn())
  } finally {
    globalThis.setTimeout=originalTimeout
  }

  timers.forEach(fn=>fn())
  await new Promise(setImmediate)

  assert.equal(requests.length,1)
  assert.equal(requests[0].produto_id,84)
  assert.equal(requests[0].largura,1.5)
  assert.equal(requests[0].altura,2)

  let tree=render()

  assert.deepEqual(options(selects(tree)[0]),['','ACAO','EMTECO'])
  assert.deepEqual(options(selects(tree)[1]),['',1255,1256])

  selects(tree)[0].props.onChange({
    target:{value:'EMTECO'}
  })

  tree=render()

  assert.deepEqual(options(selects(tree)[1]),['',1255])

  selects(tree)[1].props.onChange({
    target:{value:'1255'}
  })

  assert.equal(changed.motorProdutoId,1255)
  assert.equal(changed.kitProdutoId,undefined)

  tree=render()

  const checkbox=nodes(tree).find(
    n=>n.type==='input'&&n.props.type==='checkbox'
  )

  assert.ok(checkbox)
  assert.equal(checkbox.props.checked,false)

  checkbox.props.onChange({target:{checked:true}})

  assert.equal(changed.incluirKitInstalacao,true)
  assert.equal(changed.motorProdutoId,1255)

  cells=[]; effects=[]
  tree=render()

  assert.equal(selects(tree)[1].props.value,1255)

  product={...product,acionamento:'manual'}
  assert.equal(render(),null)

  console.log('MOTORES: consulta, fornecedor, compatibilidade, selecao, instalacao e reabertura aprovados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
