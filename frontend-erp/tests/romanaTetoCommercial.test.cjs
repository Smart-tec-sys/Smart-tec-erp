const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { registerHooks } = require('node:module')
const compiled = new Map()
registerHooks({
  resolve(spec, context, next) {
    try { return next(spec, context) } catch (error) {
      if (spec.startsWith('.') && !path.extname(spec)) return next(spec + '.ts', context)
      throw error
    }
  },
  load(url, context, next) {
    if (compiled.has(url)) return { format: 'module', source: compiled.get(url), shortCircuit: true }
    return next(url, context)
  },
})
;(async () => {
  const { transformWithOxc } = await import('vite')
  const rowFile = path.join(__dirname, '../src/components/BudgetProductRow.tsx')
  const rowSource = fs.readFileSync(rowFile, 'utf8')
    .replace("import { useEffect, useMemo, useState } from 'react'", 'const useMemo=f=>f(); const useEffect=()=>{}; const useState=initial=>[globalThis.supplierSearchQuery??initial,()=>{}]')
    .replace(/import \{ (FloatingProductSuggestions|CurtainColorField|RoloMotorSelector|MotorHelp) \} from '[^']+'/g, 'const $1=()=>null')
    .replace(/import \{ ZeroNumberInput, zeroInputValue \} from '[^']+'/g, 'const ZeroNumberInput=()=>null; const zeroInputValue=v=>v')
    .replace(/import \{ (\w+Simulation) \} from '[^']+'/g, 'const $1=()=>null')
  compiled.set(pathToFileURL(rowFile).href, (await transformWithOxc(rowSource, rowFile, { jsx: { runtime: 'automatic' } })).code)
  const simulationFile = path.join(__dirname, '../src/components/RomanaTetoSimulation.tsx')
  const simulationSource = fs.readFileSync(simulationFile, 'utf8')
    .replace("import { useEffect } from 'react'", 'const useEffect=()=>{}')
    .replace("import { simulateRomanaTeto } from '../services/api'", 'const simulateRomanaTeto=()=>{throw Error("unexpected network")}')
  compiled.set(pathToFileURL(simulationFile).href, (await transformWithOxc(simulationSource, simulationFile, { jsx: { runtime: 'automatic' } })).code)
  const { BudgetProductRow } = await import(pathToFileURL(rowFile))
  const { RomanaTetoSimulation } = await import(pathToFileURL(simulationFile))
  const { emptyProduct, productLineSubtotal, formatCurrency } = await import(pathToFileURL(path.join(__dirname, '../src/types/budget.ts')))
  const { romanaTetoKey } = await import(pathToFileURL(path.join(__dirname, '../src/types/romana_teto.ts')))
  const { technicalItemData } = await import(pathToFileURL(path.join(__dirname, '../src/utils/technicalSimulation.ts')))
  const { prepareBudgetPdfData } = await import(pathToFileURL(path.join(__dirname, '../src/services/budgetPdfData.ts')))
  const nodes = tree => !tree || typeof tree !== 'object' ? [] : Array.isArray(tree) ? tree.flatMap(nodes) : [tree, ...nodes(tree.props?.children)]
  const text = tree => tree == null || typeof tree === 'boolean' ? '' : typeof tree !== 'object' ? String(tree) : Array.isArray(tree) ? tree.map(text).join(' ') : text(tree.props?.children)
  const catalogProduct = { id: 4175, empresa_id: 1, nome: 'ROMANA TETO TESTE SINTETICO', modelo_tecnico: 'ROMANA_TETO', grupo_tecnico: 'PERSIANA', tipo_produto: 'Produto fabricado', situacao: 'ATIVO', unidade_venda: 'M²', romana_teto_cores_disponiveis: ['BRANCO', 'CINZA'] }
  let changed
  const row = { ...emptyProduct(1), productId: 4175, product: catalogProduct.nome, modelTechnical: 'ROMANA_TETO', unit: 'M²', romanaTetoKind: 'MANUAL_BASTAO', quantity: 16, width: '0,70', height: '5,00', acao_acionamento: 'MANUAL_BASTAO', comprimento_bastao: '1.75' }
  const render = (product, selected = catalogProduct, profile = 'Varejo') => BudgetProductRow({ product, catalog: [selected], commercialType: profile, allowManualPrice: true, onChange: p => { changed = p }, onRemove() {}, onRomana() {}, onRomanaTeto() {}, onRolo() {}, onDoubleVision() {}, onCurtain() {} })
  const colorSelect = tree => nodes(nodes(tree).find(node => node.type === 'label' && node.props.className === 'field product-field-color')).find(node => node.type === 'select')
  const colorField = colorSelect(render(row))
  assert.equal(colorField.props.value, '', 'a receita não seleciona uma cor automaticamente')
  assert.deepEqual(nodes(colorField).filter(node => node.type === 'option').map(node => node.props.value), ['', 'BRANCO', 'CINZA'])
  colorField.props.onChange({ target: { value: 'BRANCO' } })
  assert.equal(changed.productId, 4175)
  assert.equal(changed.color, 'BRANCO')
  assert.equal(changed.comprimento_bastao, '1.75')
  assert.equal(technicalItemData(changed).romana_teto.comprimento_bastao_m, 1.75)
  const result = { modelo: 'ROMANA_TETO', quantidade_modulos: 16, area_real_m2: 56, area_faturavel_m2: 56, minimo_faturavel_aplicado: false, fabricacao_por_modulo: {}, custo_tecnico: 1234.56, custo_cadastrado: null, preco_unitario: 44.0914, subtotal: 2469.12, preco_disponivel: true, alertas: [], origem_preco: 'TESTE_SINTETICO', aviso: 'Dados sintéticos.', receita_romana_teto: { chave: '4175:manual_bastao:BRANCO', pendencias: [], composicao: { status: 'CUSTO_INDUSTRIAL_CALCULADO', custo_materiais: 1074.56, custo_complementar: 160, custo_industrial: 1234.56, itens: [] } } }
  const valid = { ...changed, price: 44.0914 }
  valid.romanaTeto = { key: romanaTetoKey(valid, 'Varejo'), result }
  assert.equal(productLineSubtotal(valid, 'Varejo'), 2469.12)
  for (const alteration of [{ width: '0,80' }, { height: '5,10' }, { color: 'CINZA' }, { quantity: 15 }, { comprimento_bastao: '2.00' }]) {
    const stale = { ...valid, ...alteration }
    assert.notEqual(romanaTetoKey(stale, 'Varejo'), valid.romanaTeto.key)
    assert.equal(productLineSubtotal(stale, 'Varejo'), 0, JSON.stringify(alteration))
  }
  colorSelect(render(valid)).props.onChange({ target: { value: 'CINZA' } })
  assert.equal(changed.romanaTeto, undefined)
  assert.equal(changed.productId, 4175)
  const simulationText = text(RomanaTetoSimulation({ product: valid, profile: 'Varejo', onResult() {}, onChange() {} }))
  assert.ok(simulationText.includes('Custo industrial total:'))
  assert.ok(simulationText.includes(formatCurrency(1234.56)))
  assert.ok(simulationText.includes('Custo de materiais:'))
  assert.ok(!simulationText.includes('indisponível nesta fase'))
  const pendingResult = { ...result, custo_tecnico: null, preco_disponivel: false, preco_unitario: 0, subtotal: 0, receita_romana_teto: { ...result.receita_romana_teto, pendencias: ['custo_industrial_integral_nao_homologado'], composicao: { ...result.receita_romana_teto.composicao, custo_industrial: null } } }
  const pendingText = text(RomanaTetoSimulation({ product: { ...valid, romanaTeto: { key: valid.romanaTeto.key, result: pendingResult } }, profile: 'Varejo', onResult() {}, onChange() {} }))
  assert.ok(pendingText.includes('Custo industrial total:  indisponível'))
  assert.ok(pendingText.includes('Pendências da receita:'))
  const casoReal = { ...row, color: 'BRANCO', width: '0,93', height: '2,47', quantity: 2, price: 0 }
  const resultadoReal = { ...pendingResult, quantidade_modulos: 2, area_real_m2: 4.5942, area_faturavel_m2: 4.5942 }
  casoReal.romanaTeto = { key: romanaTetoKey(casoReal, 'Decorador'), result: resultadoReal }
  assert.ok(text(render(casoReal, catalogProduct, 'Decorador')).includes('Informe o preço manual autorizado por m².'))
  assert.ok(text(render({ ...casoReal, priceManual: true }, catalogProduct, 'Decorador')).includes('Informe o preço manual autorizado por m².'))
  assert.ok(!text(render({ ...casoReal, width: '1,00' }, catalogProduct, 'Decorador')).includes('Informe o preço manual autorizado'))
  const precoManual = { ...casoReal, price: 100, priceManual: true }
  assert.equal(productLineSubtotal(precoManual, 'Decorador'), 459.42)
  assert.ok(text(render(precoManual, catalogProduct, 'Decorador')).includes('Preço negociado neste orçamento.'))
  const oferta = { modalidade: 'FORNECEDOR_SOB_MEDIDA', unidade: 'M2', fornecedor_id: 42, fornecedor_nome: 'FORNECEDOR SINTETICO', tabela_id: 'TESTE', condicao: 'A_VISTA', custo_liquido: '100', cores: ['VERDE'] }
  const supplierSelected = { ...catalogProduct, oferta_fornecedor: oferta }
  const supplierField = colorSelect(render({ ...row, ofertaFornecedor: oferta, romanaTetoKind: undefined, color: 'VERDE' }, supplierSelected))
  assert.deepEqual(nodes(supplierField).filter(node => node.type === 'option').map(node => node.props.value), ['', 'VERDE'], 'a oferta mantém prioridade sobre as cores industriais')
  const purchased = [
    { ...catalogProduct, id: 9001, nome: 'ROLÔ 3% ELEGANCE', modelo_tecnico: 'ROLO', tipo_produto: 'Produto Final', codigo_fornecedor: '001', oferta_fornecedor: { ...oferta, fornecedor_id: 42, fornecedor_nome: 'Revenda A', tabela_id:'Tabela 1', acionamento:'MANUAL', custo_liquido:'85', area_minima_m2:1 } },
    { ...catalogProduct, id: 9002, nome: 'ROLÔ 3% TRADIÇÃO', modelo_tecnico: 'ROLO', tipo_produto: 'Produto Final', codigo_fornecedor: '001', oferta_fornecedor: { ...oferta, fornecedor_id: 43, fornecedor_nome: 'Revenda B', tabela_id:'Tabela 1', acionamento:'MANUAL', custo_liquido:'92', area_minima_m2:1 } },
  ]
  purchased.push({...purchased[0], id:9003, oferta_fornecedor:{...purchased[0].oferta_fornecedor, acionamento:'MOTORIZADA', custo_liquido:'180'}})
  const { roloKind } = await import(pathToFileURL(path.join(__dirname, '../src/types/rolo.ts')))
  const { romanaTetoKind } = await import(pathToFileURL(path.join(__dirname, '../src/types/romana_teto.ts')))
  const { doubleVisionKind } = await import(pathToFileURL(path.join(__dirname, '../src/types/double_vision.ts')))
  const { romanaKind } = await import(pathToFileURL(path.join(__dirname, '../src/types/romana.ts')))
  assert.equal(roloKind(purchased[2]), null, 'reabrir uma oferta não reativa motor técnico')
  assert.equal(romanaTetoKind({...purchased[2], nome:'ROMANA TETO MOTORIZADA'}), null)
  assert.equal(doubleVisionKind({...purchased[2], nome:'DOUBLE VISION MOTORIZADA'}), null)
  assert.equal(romanaKind({...purchased[2], nome:'ROMANA MOTORIZADA'}), null)
  const findSuppliers = query => {
    globalThis.supplierSearchQuery = query
    const tree = BudgetProductRow({ product:emptyProduct(1), catalog:purchased, commercialType:'Varejo', allowManualPrice:true, onChange:p=>{changed=p}, onRemove(){}, onRolo(){}, onCurtain(){}, onRomana(){}, onRomanaTeto(){}, onDoubleVision(){} })
    return nodes(tree).filter(node=>node.type==='button' && /Revenda [AB]/.test(text(node)))
  }
  const choices = findSuppliers('rolô 3%')
  assert.equal(choices.length, 3)
  for (const [index, supplier] of purchased.entries()) {
    const option = choices.find(node=>String(node.key)===String(supplier.id))
    assert.ok(option)
    option.props.onClick()
    assert.equal(changed.productId,supplier.id)
    assert.equal(changed.ofertaFornecedor.fornecedor_id,supplier.oferta_fornecedor.fornecedor_id)
    assert.equal(changed.roloKind,undefined)
    assert.equal(changed.acionamento,supplier.oferta_fornecedor.acionamento==='MOTORIZADA'?'motorizado':'manual')
    assert.equal(technicalItemData(changed),null)
    const configured = {...changed, width:'1', height:'2', quantity:2, color:'VERDE'}
    assert.equal(productLineSubtotal(configured,'Varejo'),Number(supplier.oferta_fornecedor.custo_liquido)*8)
    const form = render(configured,supplier)
    assert.equal(nodes(form).filter(node=>node.type?.name==='RoloMotorSelector').length,0)
    assert.equal(changed.price,Number(supplier.oferta_fornecedor.custo_liquido)*2)
  }
  assert.equal(findSuppliers('Revenda A').length,2)
  assert.equal(findSuppliers('rolô 3% motorizada').length,1)
  assert.equal(findSuppliers('Revenda B').length,1)
  assert.ok(text(findSuppliers('Revenda B')[0]).includes('TRADIÇÃO'))
  delete globalThis.supplierSearchQuery
  const item = { tipo_item: 'PRODUTO', produto_id: 4175, descricao: catalogProduct.nome, modelo_tecnico: 'ROMANA_TETO', quantidade: 16, largura: .70, altura: 5, unidade: 'M²', cor: 'BRANCO', preco_unitario: 44.0914, subtotal: 2469.12, desconto: 0, dados_tecnicos: { romana_teto: { ...technicalItemData(valid).romana_teto, resultado: { composicao: result.receita_romana_teto.composicao } } } }
  const budget = { id: 1, numero: 'TESTE-SINTETICO', parceiro_id: null, cliente_id: null, perfil_comercial: 'VAREJO', total: 2469.12, desconto: 0, total_final: 2469.12, itens: [item] }
  const pdf = prepareBudgetPdfData(budget, 'direct')
  assert.equal(pdf.products[0].color, 'BRANCO')
  assert.equal(pdf.products[0].measure, '0,7 x 5 m')
  assert.equal(pdf.products[0].quantity, 16)
  assert.equal(pdf.products[0].unitPrice, 44.0914)
  assert.equal(pdf.products[0].subtotal, 2469.12)
  assert.ok(!JSON.stringify(pdf).includes('custo_industrial'), 'o PDF comercial preserva a projeção de dados do cliente')
  console.log('Romana Teto: cor por receita, identidade, invalidação, custo industrial, fornecedor e dados PDF aprovados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
