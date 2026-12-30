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
  globalThis.fetch = () => { throw new Error('Teste de orçamento sem rede ou banco') }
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
    compiled.set(pathToFileURL(file).href, (await transformWithOxc(rewrite(fs.readFileSync(file, 'utf8')), file, { jsx: { runtime: 'automatic' } })).code)
    return import(pathToFileURL(file))
  }
  const { emptyProduct } = await import(pathToFileURL(path.join(root, 'types/budget.ts')))
  const { roloKey } = await import(pathToFileURL(path.join(root, 'types/rolo.ts')))
  const catalog = [{ id: 503, nome: 'ROLÔ SCREEN 3% STANDARD', modelo_tecnico: 'ROLO', grupo_tecnico: 'PERSIANA_ROLO', tipo_produto: 'Produto fabricado', unidade_venda: 'M²', custo_final: 66.08 }]
  const { BudgetProductRow } = await compile('components/BudgetProductRow.tsx', source => source
    .replace("import { useEffect, useMemo, useState } from 'react'", 'const useEffect=()=>{};const useMemo=f=>f();const useState=v=>[v,()=>{}]')
    .replace("import { CurtainColorField } from './CurtainColorField'", 'const CurtainColorField=()=>null')
    .replace("import { FloatingProductSuggestions } from './FloatingProductSuggestions'", 'function FloatingProductSuggestions(){}')
    .replace("import { RoloMotorSelector } from './RoloMotorSelector'", 'const RoloMotorSelector=()=>null')
    .replace("import { MotorHelp } from './MotorHelp'", 'function MotorHelp(){}')
    .replace(/import \{ ZeroNumberInput, zeroInputValue \} from '[^']+'/, 'const ZeroNumberInput=()=>null;const zeroInputValue=v=>v')
    .replace(/import \{ (\w+Simulation) \} from '[^']+'/g, 'const $1=()=>null'))
  let changed
  const rowProps = product => ({ product, catalog, commercialType: 'Varejo', allowManualPrice: true,
    onChange: p => { changed = p }, onRemove() {}, onRomana() {}, onRomanaTeto() {}, onRolo() {}, onDoubleVision() {}, onCurtain() {} })
  const drive = tree => nodes(tree).find(n => n.type === 'select' && n.props['aria-label']?.startsWith('Motor? de '))
  const initial = { ...emptyProduct(1), productId: 503, product: catalog[0].nome, color: 'CINZA',
    width: '1,50', height: '2,00', price: 77.5, suggestedPrice: 132.16,
    roloKind: 'MANUAL', acionamento: 'manual', rolo: { key: 'anterior' } }
  const installation = tree => nodes(tree).find(n => n.type === 'div' && n.props.className === 'product-field-installation')
  const selectInstallation = nodes(installation(BudgetProductRow(rowProps(initial)))).find(n => n.type === 'select')
  assert.ok(selectInstallation, 'instalação disponível após selecionar a cor')
  selectInstallation.props.onChange({ target: { value: 'TRANSPASSADA' } })
  assert.equal(changed.quantity, 2)
  assert.equal(Number(changed.width.replace(',', '.')), 0.785)
  assert.equal(changed.instalacaoRolo.transpasse_cm, '7')
  const { larguraTranspassada } = await import(pathToFileURL(path.join(root, 'utils/roloInstallation.ts')))
  assert.equal(Number(larguraTranspassada({ ...changed.instalacaoRolo, transpasse_cm: '5' }, 2).replace(',', '.')), 0.775)
  assert.equal(larguraTranspassada(changed.instalacaoRolo, 1), '')
  const { individualizarRolo, instalacaoRoloValida, normalizarMedidaPeca, medidasIniciaisPecas, editarMedidaPeca, prepararMedidasPecas, conferirLargurasPecas, redistribuirLargurasPecas } = await import(pathToFileURL(path.join(root,'utils/roloInstallation.ts')))
  const trans = {...changed, discount:10.01, quantity:3, width:'1,787', height:'2,35',
    instalacaoRolo:{tipo:'TRANSPASSADA',largura_vao_m:'5,22',transpasse_cm:'7'}}
  let split
  const splitProps=p=>({...rowProps(p),onIndividualizar:pieces=>{split=individualizarRolo([trans,{...emptyProduct(7),product:'Outro'}],trans.id,pieces,'2add7229-925b-4761-a075-02bd01846350')}})
  const button=(tree,text)=>nodes(tree).find(n=>n.type==='button'&&n.props.children===text)
  button(BudgetProductRow(splitProps(trans)),'Ajustar peças individualmente').props.onClick()
  assert.equal(changed.pecasRoloDraft.length,3)
  assert.deepEqual(changed.pecasRoloDraft.map(p=>p.width),['1,785','1,785','1,79'])
  for(const [entrada,saida] of [['1,8755','1,875'],['1,8745','1,875'],['1,8729','1,87'],['1,7867','1,785'],['0,0099','0,01']]) {
    assert.equal(normalizarMedidaPeca(entrada),saida)
  }
  const widths=pieces=>prepararMedidasPecas(pieces).map(p=>p.width)
  let video=medidasIniciaisPecas(trans)
  video=editarMedidaPeca(trans,video,0,'width','0,72')
  assert.deepEqual(widths(video),['0,72','2,32','2,32'])
  video=editarMedidaPeca(trans,video,1,'width','2,30')
  assert.deepEqual(widths(video),['0,72','2,30','2,34'])
  video=editarMedidaPeca(trans,video,0,'height','1,8745')
  assert.deepEqual(prepararMedidasPecas(video).map(p=>p.height),['1,875','2,35','2,35'])
  assert.ok(conferirLargurasPecas(trans,video).corresponde)
  // Alterar uma peça fixa novamente preserva as outras fixas.
  video=editarMedidaPeca(trans,video,0,'width','0,70')
  assert.deepEqual(widths(video),['0,70','2,30','2,36'])
  const impossivel=editarMedidaPeca(trans,video,0,'width','5,35')
  assert.equal(conferirLargurasPecas(trans,impossivel).corresponde,false)
  assert.deepEqual(widths(editarMedidaPeca(trans,video,0,'width','0,80',false)),['0,80','2,30','2,36'])
  assert.deepEqual(widths(redistribuirLargurasPecas(trans,video.map(p=>({...p,larguraFixada:false})))),['1,785','1,785','1,79'])
  // Resíduo em mm preservado, sem perder a cobertura ou arredondar o vão.
  const residual={...trans,instalacaoRolo:{...trans.instalacaoRolo,largura_vao_m:'5,221'}}
  const pecasResiduo=medidasIniciaisPecas(residual)
  assert.deepEqual(widths(pecasResiduo),['1,785','1,785','1,791'])
  assert.ok(conferirLargurasPecas(residual,pecasResiduo).corresponde)
  // Lado a lado (sem transpasse): manter quantidade x largura original.
  const lado={...trans,instalacaoRolo:undefined,width:'1,875',quantity:4}
  let ladoPecas=medidasIniciaisPecas(lado)
  ladoPecas=editarMedidaPeca(lado,ladoPecas,0,'width','1,50')
  assert.deepEqual(widths(ladoPecas),['1,50','2,00','2,00','2,00'])
  assert.ok(conferirLargurasPecas(lado,ladoPecas).corresponde)
  for(let quantity=2;quantity<=13;quantity++){
    const grupo={...trans,quantity,instalacaoRolo:{...trans.instalacaoRolo,largura_vao_m:'6,513'}}
    const pecas=medidasIniciaisPecas(grupo)
    assert.equal(pecas.length,quantity)
    assert.ok(conferirLargurasPecas(grupo,pecas).corresponde)
  }
  const edit=(label,value)=>{
    const input=nodes(BudgetProductRow(splitProps(changed))).find(n=>n.type==='input'&&n.props['aria-label']===label)
    assert.ok(input,label)
    input.props.onChange({target:{value}})
  }
  edit('Largura peça 1','0,64');edit('Altura peça 1','0,95')
  assert.deepEqual(widths(changed.pecasRoloDraft),['0,64','2,36','2,36'])
  edit('Largura peça 2','2,20');edit('Altura peça 2','2,11')
  assert.deepEqual(widths(changed.pecasRoloDraft),['0,64','2,20','2,52'])
  edit('Largura peça 1','5,35')
  assert.ok(button(BudgetProductRow(splitProps(changed)),'Aplicar medidas').props.disabled)
  edit('Largura peça 1','0,64')
  edit('Largura peça 3','2,52');edit('Altura peça 3','2,35')
  button(BudgetProductRow(splitProps(changed)),'Aplicar medidas').props.onClick()
  assert.equal(split.length,4)
  assert.deepEqual(split.slice(0,3).map(p=>[p.width,p.height,p.quantity,p.id,p.instalacaoRolo.peca]),[['0,64','0,95',1,1,1],['2,20','2,11',1,8,2],['2,52','2,35',1,9,3]])
  assert.equal(split.slice(0,3).reduce((c,p)=>c+Math.round(p.discount*100),0),1001)
  assert.ok(split.slice(0,3).every(p=>!p.rolo&&instalacaoRoloValida(p)&&!p.pecasRoloDraft))
  assert.equal(instalacaoRoloValida({...split[0],width:'0'}),false)
  assert.equal(instalacaoRoloValida({...split[0],quantity:2}),false)
  assert.equal(split[3].product,'Outro')
  const {technicalItemData}=await import(pathToFileURL(path.join(root,'utils/technicalSimulation.ts')))
  assert.equal(technicalItemData(split[0]).instalacao_rolo.peca,1)

  for (const priceManual of [false, true]) {
    const product = { ...initial, priceManual }
    const select = drive(BudgetProductRow(rowProps(product)))
    assert.ok(select, 'a opção de motorização é configurável no próprio item')
    assert.deepEqual(nodes(select).filter(n => n.type === 'option').map(n => [n.props.value, n.props.children]), [['manual', 'Manual'], ['motorizado', 'Motorizado']])
    select.props.onChange({ target: { value: 'motorizado' } })
    assert.deepEqual(changed, { ...product, acionamento: 'motorizado', comandoManual: undefined, motorProdutoId: undefined, kitProdutoId: undefined, rolo: undefined, suggestedPrice: undefined, motorPrice: undefined, motorPriceManual: false, motorSuggestedPrice: undefined }, 'troca preserva identidade, cor, medidas e preço existente')
    assert.equal(drive(BudgetProductRow(rowProps(changed))).props.value, 'motorizado')
  }
  assert.equal(drive(BudgetProductRow(rowProps({ ...initial, roloKind: 'MOTORIZADA', acionamento: undefined }))).props.value, 'motorizado', 'produto legado motorizado mantém o padrão')
  const motorized = { ...initial, acionamento: 'motorizado' }
  const failed = { ...motorized, rolo: { key: roloKey(motorized, 'Varejo'), error: 'Tubo incompatível.' } }
  const help = nodes(BudgetProductRow({ ...rowProps(failed), compactMotorHelp: true })).find(n => n.type?.name === 'MotorHelp')
  assert.match(help.props.message, /salvamento bloqueado.*Tubo incompatível/)
  assert.ok(!nodes(BudgetProductRow({ ...rowProps({ ...failed, acionamento: 'manual' }), compactMotorHelp: true })).some(n => n.type?.name === 'MotorHelp'))
  assert.ok(!nodes(BudgetProductRow({ ...rowProps({ ...failed, rolo: { key: 'anterior', error: 'Antigo' } }), compactMotorHelp: true })).some(n => n.type?.name === 'MotorHelp'))

  const measures = nodes(BudgetProductRow({ ...rowProps(initial), compactMotorHelp: true })).find(n => n.props?.className === 'product-field-measures')
  assert.ok(!nodes(measures).some(n => n.type?.name === 'RoloMotorSelector'), 'Motor? Não não abre a lista')
  const motorizedRow = nodes(BudgetProductRow({
    ...rowProps({ ...initial, acionamento: 'motorizado' }), compactMotorHelp: true,
  }))
  assert.ok(motorizedRow.some(n => n.type?.name === 'RoloMotorSelector'), 'Motorizado abre a lista de motores no item')
  const missingMeasures = nodes(BudgetProductRow({ ...rowProps({ ...initial, width: '0', height: '' }), compactMotorHelp: true, validationAttempted: true }))
  const invalidInputs = missingMeasures.filter(n => n.type === 'input' && n.props['aria-invalid'])
  assert.equal(invalidInputs.length, 2, 'erros apontam largura e altura afetadas')
  assert.ok(invalidInputs.every(n => n.props['aria-describedby'] === 'product-measures-1'))
  const width = nodes(measures).find(n => n.type === 'input' && n.props.value === '1,50')
  width.props.onChange({ target: { value: '1,75' } })
  assert.equal(changed.width, '1,75')
  assert.equal(changed.acionamento, initial.acionamento)
  assert.equal(changed.price, initial.price, 'editar medidas preserva preço e acionamento no handler')
  const regularRow = nodes(BudgetProductRow(rowProps(initial)))
  assert.ok(!regularRow.some(n => n.props?.className === 'product-field-measures'), 'layout de Nova Venda permanece separado')
  assert.ok(!regularRow.some(n => n.props?.className === 'product-field-motor'), 'Motor? Não mantém a lista fechada')
  const regularMotorRow = nodes(BudgetProductRow(rowProps({ ...initial, acionamento: 'motorizado' })))
  assert.ok(regularMotorRow.some(n => n.props?.className === 'product-field-motor'), 'Motor? Sim mostra a lista no formulário')

  // Página real: reabre acionamento salvo e envia a mesma configuração ao atualizar.
  let cells = [], index = 0, pending = [], dirty = false, sourceBudget, page, apiCalls = [], saved = []
  globalThis.__roloBudgetHooks = {
    useState(initialValue) {
      const slot = index++
      if (!(slot in cells)) cells[slot] = typeof initialValue === 'function' ? initialValue() : initialValue
      return [cells[slot], value => { cells[slot] = typeof value === 'function' ? value(cells[slot]) : value; dirty = true }]
    },
    useRef(initialValue) { const slot = index++; return cells[slot] ?? (cells[slot] = { current: initialValue }) },
    useMemo: fn => fn(), useCallback: fn => fn,
    useEffect(fn, deps) { const slot = index++; const old = cells[slot]; if (!old || deps.some((v, i) => v !== old[i])) { cells[slot] = deps; pending.push(fn) } },
  }
  globalThis.__roloBudgetApi = {
    getAllProducts: async () => catalog,
    getClients: async () => [{ id: 1, nome: 'Cliente de teste', tipo: 'Pessoa Física', documento: '52998224725', email: 'teste@example.test', telefone_celular: '11999998888', cep: '01001000', logradouro: 'Rua A', numero: '1', bairro: 'Centro', cidade: 'São Paulo', estado: 'SP' }],
    getBudget: async () => sourceBudget, getProductGroups: async () => [], getProductUnits: async () => ['M²'],
    getCommercialPartners: async () => [], getRepresentatives: async () => [], getFuncionariosCadastro: async () => [],
    createBudget: async () => { throw new Error('Edição não pode criar outro orçamento') },
    updateBudget: async (id, payload) => { apiCalls.push({ id, payload }); return { ...payload, id, numero: 'TESTE' } },
  }
  await compile('components/BudgetPaymentSection.tsx', source => source.replace("import { listFinanceRecords, type FinanceRecord } from '../services/api'", 'const listFinanceRecords=async()=>[];type FinanceRecord=any'))
  const { NewBudgetPage } = await compile('pages/NewBudgetPage.tsx', source => source
    .replace("import { useCallback, useEffect, useMemo, useRef, useState } from 'react'", 'const {useCallback,useEffect,useMemo,useRef,useState}=globalThis.__roloBudgetHooks')
    .replace("import { CadastroClienteDialog } from './CadastrosPage'", 'function CadastroClienteDialog(){}')
    .replace("import { RoloAccessoriesPanel } from '../components/RoloAccessoriesPanel'", 'function RoloAccessoriesPanel(){return null}')
    .replace(/^import \{.*\} from '..\/services\/api'$/m, 'const {createBudget,getAllProducts,getBudget,getClients,updateBudget,createClient,createProduct,getProductGroups,getProductUnits,convertBudgetToOrder,getCommercialPartners,getRepresentatives,getFuncionariosCadastro}=globalThis.__roloBudgetApi')
    .replace(/^import \{ listarServicos,.*$/m, 'const listarServicos=async()=>[];type Servico=any')
    .replace(/^import \{ (BudgetProductRow|BudgetClientPicker|BudgetServiceRow|BudgetSummary|ZeroNumberInput) \} from '[^']+'$/gm, 'function $1(){return null}')
    .replace(/^import \{ CommercialRegistrationDialog,.*$/m, "function CommercialRegistrationDialog(){return null};const CREATE_COMMERCIAL_VALUE='__CREATE__'"))
  const pageProps = { budgetId: 50, onBack() {}, onSaved: (...args) => saved.push(args) }
  function renderPage() { index = 0; dirty = false; page = NewBudgetPage(pageProps); return page }
  async function settle() {
    for (let step = 0; step < 10; step++) {
      renderPage(); pending.splice(0).forEach(fn => fn()); await new Promise(setImmediate)
      if (!dirty && !pending.length) break
    }
    return renderPage()
  }
  const component = name => nodes(page).find(n => n.type?.name === name).props
  const fixture = priceManual => ({ id: 50, numero: 'TESTE', cliente_id: 1, perfil_comercial: 'VAREJO', status: 'EM_ABERTO', desconto: 0, total_final: 232.5,
    itens: [{ id: 501, tipo_item: 'PRODUTO', produto_id: 503, descricao: catalog[0].nome, unidade: 'M²', modelo_tecnico: 'ROLO', grupo_tecnico: 'PERSIANA_ROLO',
      cor: 'CINZA', acionamento: 'motorizado', dados_tecnicos: { rolo: { motor_produto_id: 355 } }, quantidade: 1, largura: 1.5, altura: 2, preco_unitario: 77.5, preco_unitario_manual: priceManual, desconto: 0, subtotal: 232.5 }] })
  for (const priceManual of [false, true]) {
    catalog[0].modelo = priceManual ? 'MOTORIZADA' : 'MANUAL'
    cells = []; pending = []; apiCalls = []; saved = []; sourceBudget = fixture(priceManual)
    await settle()
    let row = component('BudgetProductRow')
    assert.equal(row.product.roloKind, priceManual ? 'MOTORIZADA' : 'MANUAL', 'classificação legada não impede usar uma configuração validada')
    assert.equal(row.product.acionamento, 'motorizado', 'reabertura restaura a escolha salva')
    assert.equal(row.product.motorProdutoId, 355, 'reabertura recupera o motor selecionado')
    assert.equal(row.product.productId, 503)
    assert.equal(row.product.color, 'CINZA')
    const key = roloKey(row.product, 'Varejo')
    const result = { preco_disponivel: true, preco_unitario: 200, subtotal: 600, area_real_m2: 3, area_faturavel_m2: 3 }
    row.onRolo(row.product.id, { key, result })
    await settle()
    row = component('BudgetProductRow')
    assert.equal(row.product.price, 77.5, 'resposta de simulação não altera item histórico')
    assert.equal(row.product.historico.id, 501)
    await component('BudgetSummary').onSave()
    await settle()
    assert.equal(apiCalls.length, 1, 'configuração calculada pode ser salva')
    assert.equal(apiCalls[0].id, 50)
    const item = apiCalls[0].payload.itens[0]
    assert.equal(item.produto_id, 503)
    assert.equal(item.acionamento, 'motorizado', 'payload não perde o acionamento na edição')
    assert.equal(item.dados_tecnicos.rolo.motor_produto_id, 355, 'payload inclui o motor a ser revalidado no backend')
    assert.equal(item.cor, 'CINZA')
    assert.equal(item.largura, 1.5)
    assert.equal(item.altura, 2)
    assert.equal(item.preco_unitario_manual, priceManual)
    assert.equal(item.preco_unitario, 77.5)
    assert.equal(item.subtotal, 232.5)
    assert.equal(item.recalcular, false)
    assert.deepEqual(saved, [[50, 'updated']])

    row = component('BudgetProductRow')
    const recalculate = nodes(BudgetProductRow({ ...row, catalog })).find(n => n.type === 'button' && n.props.children === 'Recalcular este item')
    assert.ok(recalculate, 'histórico exige ação explícita antes da alteração')
    recalculate.props.onClick()
    await settle()
    row = component('BudgetProductRow')
    drive(BudgetProductRow({ ...row, catalog })).props.onChange({ target: { value: 'manual' } })
    await settle()
    row = component('BudgetProductRow')
    assert.equal(row.product.acionamento, 'manual')
    assert.equal(row.product.motorProdutoId, undefined)
    assert.equal(row.product.rolo, undefined)
    const previousCalls = apiCalls.length
    await component('BudgetSummary').onSave(); await settle()
    assert.equal(apiCalls.length, previousCalls, 'mudança pendente não envia total antigo')
    row = component('BudgetProductRow')
    row.onRolo(row.product.id, { key: roloKey(row.product, 'Varejo'), result: { ...result, preco_unitario: 132.16, subtotal: 396.48 } })
    await settle()
    await component('BudgetSummary').onSave(); await settle()
    assert.equal(apiCalls.at(-1).payload.itens[0].acionamento, 'manual', 'volta à manual persiste no mesmo item')
  }
  catalog.push({ id: 888, nome: 'Controle RF', tipo_produto: 'Componente', unidade_venda: 'UN', custo_final: 20 })
  sourceBudget = fixture(false)
  sourceBudget.itens[0].ambiente = 'Sala'
  sourceBudget.itens.push({ id: 502, tipo_item: 'PRODUTO', produto_id: 888, descricao: 'Controle RF', unidade: 'UN',
    ambiente: 'Sala', dados_tecnicos: { acessorio_rolo: { vinculo: 'AMBIENTE' } },
    quantidade: 1, largura: 0, altura: 0, preco_unitario: 40, desconto: 0, subtotal: 40 })
  cells = []; pending = []; apiCalls = []; saved = []
  await settle()
  let rows = nodes(page).filter(n => n.type?.name === 'BudgetProductRow').map(n => n.props)
  assert.equal(rows[1].product.acessorioRolo, true, 'reabertura reconhece o acessório compartilhado')
  assert.equal(rows[1].product.environment, 'Sala')
  rows[0].onRolo(rows[0].product.id, { key: roloKey(rows[0].product, 'Varejo'),
    result: { preco_disponivel: true, preco_unitario: 200, subtotal: 600, area_real_m2: 3, area_faturavel_m2: 3 } })
  await settle()
  await component('BudgetSummary').onSave(); await settle()
  assert.equal(apiCalls.at(-1).payload.itens[1].dados_tecnicos.acessorio_rolo.vinculo, 'AMBIENTE')
  assert.equal(apiCalls.at(-1).payload.itens[1].quantidade, 1)
  console.log('Orçamento Rolô: seletor real, preços preservados, reabertura e payload Manual/Motorizada aprovados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
