const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { registerHooks } = require('node:module')
const file = path.join(__dirname, '../src/components/ClienteImportPanel.tsx')
let compiled
registerHooks({
  resolve(spec, context, next) {
    try { return next(spec, context) } catch (error) {
      if (spec.startsWith('.') && !path.extname(spec)) return next(spec + '.ts', context)
      throw error
    }
  },
  load(url, context, next) {
    return url === pathToFileURL(file).href ? { format: 'module', source: compiled, shortCircuit: true } : next(url, context)
  },
})
const nodes = tree => !tree || typeof tree !== 'object' ? [] : Array.isArray(tree) ? tree.flatMap(nodes) : [tree, ...nodes(tree.props?.children)]
const text = tree => tree == null || typeof tree === 'boolean' ? '' : Array.isArray(tree) ? tree.map(text).join(' ') : typeof tree === 'object' ? text(tree.props?.children) : String(tree)

;(async () => {
  const { transformWithOxc } = await import('vite')
  let cells = [], slot = 0, company = 1, calls = [], completed = 0, tree, busyEvents = []
  let ambiguous = false, inspectWait = null, confirmWait = null, failInspect = false, unexpectedComplement = false
  const effects = []
  const baseConfig = { mapeamento: {}, codigo_cliente: null, linha_cabecalho: 1, aba: null, separador: 'auto', encoding: 'auto', tipo_padrao: 'Física', complementar_vazios: false, ignorar_inconsistencias: true }
  const sample = [
    { linha: 2, dados: { nome: 'Rubens', documento: '52998224725' }, status: 'ignorado', cliente_existente_id: 101, motivos: ['Documento existente.'], avisos: [] },
    { linha: 3, dados: { nome: 'Rosy', email: 'rosy@example.test' }, status: 'ignorado', cliente_existente_id: 202, motivos: ['Contato existente.'], avisos: [] },
    { linha: 4, dados: { nome: 'Cliente novo', email: 'novo@example.test' }, status: 'inserir', motivos: [], avisos: [] },
    { linha: 5, dados: { nome: 'Documento inválido' }, status: 'erro', motivos: ['Documento inválido.'], avisos: [] },
    { linha: 6, dados: { nome: 'Homônimo' }, status: 'revisar', motivos: ['Sem correspondência segura.'], avisos: [] },
  ]
  const table = options => ({ colunas: ['Identificação', 'Documento', 'E-mail'], abas: [], aba: null, separador: ';', total: 5, amostra: [['Rubens', '52998224725', 'rubens@example.test']],
    configuracao_detectada: { ...baseConfig, ...options, mapeamento: { documento: 1, email: 2, ...(!ambiguous || options.mapeamento.nome != null ? { nome: options.mapeamento.nome ?? 0 } : {}) } },
    campos_obrigatorios_pendentes: ambiguous && options.mapeamento.nome == null ? ['nome'] : [], avisos_identificacao: [],
  })
  globalThis.importFlow = {
    useState(initial) { const index = slot++; if (!(index in cells)) cells[index] = typeof initial === 'function' ? initial() : initial; return [cells[index], value => { cells[index] = typeof value === 'function' ? value(cells[index]) : value }] },
    useRef(initial) { const index = slot++; return cells[index] ?? (cells[index] = { current: initial }) },
    useEffect(fn) { const index = slot++; if (!(index in cells)) { cells[index] = true; effects.push(fn()) } },
    getEmpresaId: () => company,
    async downloadCadastroModel(entity, expectedCompany) { calls.push({action: "modelo", entity, expectedCompany}) },
    async inspectClientImport(file, config) { calls.push({ action: 'inspect', file, config }); if (failInspect) throw Error('Falha de leitura sintética'); return inspectWait ?? table(config) },
    async previewClientImport(file, config) { calls.push({ action: 'preview', file, config }); return { ...table(config), previa_hash: 'hash-do-plano', inserir: 1, complementar: unexpectedComplement ? 1 : 0, ignorados: 2, erros: 1, inconsistencias: 2, linhas: sample, ocorrencias: [] } },
    async confirmClientImport(file, config, hash) { calls.push({ action: 'confirm', file, config, hash }); return confirmWait ?? { concluido: true, mensagem: 'Clientes existentes preservados.', total: 5, inseridos: 1, complementados: 0, ignorados: 2, erros: 1, inconsistencias: 2, nao_importados: 2, linhas: sample, ocorrencias: [] } },
  }
  global.fetch = () => { throw Error('Rede real proibida neste teste') }
  const source = fs.readFileSync(file, 'utf8')
    .replace("import { useEffect, useRef, useState } from 'react'", 'const {useEffect,useRef,useState}=globalThis.importFlow')
    .replace(/import \{\r?\n[\s\S]*?\} from '\.\.\/services\/clienteImport'/, 'const {inspectClientImport,previewClientImport,confirmClientImport}=globalThis.importFlow')
    .replace("import { getEmpresaId } from '../services/auth'", 'const {getEmpresaId}=globalThis.importFlow')
    .replace("import { downloadCadastroModel } from '../services/cadastroImport'", 'const {downloadCadastroModel}=globalThis.importFlow')
    .replace("import './clienteImport.css'", '')
  compiled = (await transformWithOxc(source, file, { jsx: { runtime: 'automatic' } })).code
  const { ClienteImportPanel } = await import(pathToFileURL(file))
  const render = () => { slot = 0; return tree = ClienteImportPanel({ onComplete: async () => { completed++ }, onClose() {}, onBusyChange(value) { busyEvents.push(value) } }) }
  const flush = async () => { await new Promise(setImmediate); render() }
  const button = match => nodes(tree).find(node => node.type === 'button' && (typeof match === 'string' ? text(node).trim() === match : match.test(text(node))))
  const input = () => nodes(tree).find(node => node.type === 'input' && node.props.type === 'file')
  const reset = () => { effects.splice(0).forEach(cleanup => cleanup?.()); cells = []; calls = []; completed = 0; company = 1; ambiguous = false; failInspect = false; inspectWait = null; confirmWait = null; unexpectedComplement = false; busyEvents = []; render() }
  const choose = async selected => { input().props.onChange({ target: { files: [selected] } }); await flush() }

  reset()
  await button(/Baixar planilha modelo/).props.onClick()
  await flush()
  assert.deepEqual(calls, [{action:'modelo', entity:'clientes', expectedCompany:1}])
  assert.equal(completed, 0)

  for (const name of ['backup.zip', 'clientes.xlsx', 'clientes.csv']) {
    reset()
    assert.equal(nodes(tree).filter(node => node.type === 'input' && node.props.type === 'file').length, 1)
    assert.equal(input().props.accept, '.zip,.xlsx,.csv')
    const selected = new File(['arquivo sintético'], name)
    await choose(selected)
    assert.deepEqual(calls.map(call => call.action), ['inspect', 'preview'])
    assert.equal(calls[1].file, selected)
    assert.deepEqual(calls[1].config.mapeamento, { documento: 1, email: 2, nome: 0 })
    assert.equal(calls[1].config.complementar_vazios, false)
    assert.equal(calls[1].config.ignorar_inconsistencias, true)
    assert.equal(nodes(tree).filter(node => node.type === 'select').length, 0, 'nenhum mapeamento manual normal')
    assert.equal(nodes(tree).filter(node => node.type === 'input' && node.props.type === 'checkbox').length, 0)
    assert.equal(nodes(tree).filter(node => node.type === 'button' && /Confirmar importação/.test(text(node))).length, 1)
    assert.match(text(tree), /2\s+registro\(s\) pendente\(s\), que não serão importados/)
    assert.match(text(tree), /IDs e vínculos com orçamentos serão preservados/)
    assert.match(text(tree), /ID ERP preservado:\s*101/)
    assert.match(text(tree), /ID ERP preservado:\s*202/)
    assert.equal(calls.filter(call => call.action === 'confirm').length, 0, 'análise não confirma')
    let finish
    confirmWait = new Promise(resolve => { finish = resolve })
    const confirm = button(/Confirmar importação de 1 cliente/)
    confirm.props.onClick(); confirm.props.onClick()
    assert.equal(calls.filter(call => call.action === 'confirm').length, 1, 'duplo clique não duplica lote')
    assert.equal(calls.at(-1).hash, 'hash-do-plano')
    finish({ concluido: true, mensagem: 'Lote sintético confirmado', total: 5, inseridos: 1, ignorados: 2, nao_importados: 2, erros: 1, linhas: sample })
    await flush()
    assert.equal(completed, 1)
    assert.ok(!button(/Confirmar importação/))
    assert.deepEqual(busyEvents.slice(-2), [true, false])
  }

  reset(); ambiguous = true
  await choose(new File(['sintético'], 'ambiguo.csv'))
  assert.deepEqual(calls.map(call => call.action), ['inspect'])
  const selects = nodes(tree).filter(node => node.type === 'select')
  assert.equal(selects.length, 1, 'somente Nome obrigatório inseguro pede intervenção')
  assert.match(text(tree), /Não foi possível identificar com segurança/)
  selects[0].props.onChange({ target: { value: '0' } }); await flush()
  assert.deepEqual(calls.map(call => call.action), ['inspect', 'inspect', 'preview'])
  assert.equal(calls.at(-1).config.mapeamento.email, 2, 'campos automáticos preservados')

  reset(); await choose(new File(['sintético'], 'clientes.csv'))
  company = 2; button(/Confirmar importação/).props.onClick(); await flush()
  assert.equal(calls.filter(call => call.action === 'confirm').length, 0)
  assert.match(text(tree), /empresa ativa mudou/)

  reset(); let finishInspect
  inspectWait = new Promise(resolve => { finishInspect = resolve })
  input().props.onChange({ target: { files: [new File(['sintético'], 'clientes.csv')] } })
  company = 2; finishInspect(table(baseConfig)); await flush()
  assert.equal(calls.filter(call => call.action === 'preview').length, 0)
  assert.match(text(tree), /empresa ativa mudou/)

  reset(); failInspect = true
  await choose(new File(['sintético'], 'clientes.csv'))
  assert.match(text(tree), /Falha de leitura sintética/)
  failInspect = false; button('Analisar novamente').props.onClick(); await flush()
  assert.ok(button(/Confirmar importação/))

  reset(); unexpectedComplement = true
  await choose(new File(['sintético'], 'clientes.csv'))
  assert.ok(!button(/Confirmar importação/))
  assert.match(text(tree), /propôs alterar clientes existentes/)

  reset()
  for (const invalid of [new File(['x'], 'clientes.xls'), new File([], 'vazio.csv')]) {
    await choose(invalid); assert.equal(calls.length, 0)
  }
  for (const [name, limit] of [['grande.zip', 10], ['grande.csv', 5], ['grande.xlsx', 5]]) {
    const oversized = new File(['x'], name); Object.defineProperty(oversized, 'size', { value: limit * 1024 * 1024 + 1 })
    await choose(oversized); assert.equal(calls.length, 0)
  }
  console.log('Importação: seletor único ZIP/XLSX/CSV, detecção→prévia, intervenção só Nome, confirmação única explícita, IDs preservados, tenant, limites e duplo clique aprovados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
