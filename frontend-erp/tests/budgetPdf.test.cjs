const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {pathToFileURL}=require('node:url')
const {registerHooks}=require('node:module')
const compiled=new Map()
const calls=[]
let mockBudget,mockAlternative,mockSale,mockCompany,mockClients=[],mockResellers=[],mockSellers=[{id:10,nome:'André'}],mockRepresentatives=[],queryFailure=false,activeCompanyId=1,switchCompanyDuringLoad=false
global.__budgetPdfMocks={
 getBudget:async()=>{calls.push('budget');if(queryFailure)throw new Error('simulated');return mockBudget},
 getOrder:async()=>{calls.push('sale');return mockSale},
 getClients:async()=>{calls.push('clients');if(queryFailure)throw new Error('simulated');return mockClients},
 getCommercialPartners:async()=>{calls.push('resellers');return mockResellers},
 getFuncionariosCadastro:async()=>{calls.push('sellers');return mockSellers},
 getRepresentatives:async()=>{calls.push('representatives');return mockRepresentatives},
 getAuthMe:async()=>{throw new Error('PDF deve consultar o perfil da empresa ativa, não /auth/me')},
 getCurrentCompany:async()=>{calls.push('company');if(queryFailure)throw new Error('simulated');if(switchCompanyDuringLoad)activeCompanyId=2;return mockCompany},
 getEmpresaId:()=>activeCompanyId,
 getApiAuthHeaders:async()=>({'X-Empresa-ID':String(activeCompanyId)}),
 request:async path=>{if(path==='/orcamentos/1004/alternativa-acionamento')return mockAlternative;assert.equal(path,'/empresa/atual');calls.push('local-company');if(queryFailure)throw new Error('simulated');return mockCompany},
}
registerHooks({
 resolve(spec,context,next){try{return next(spec,context)}catch(error){if(spec.startsWith('.')&&!path.extname(spec)){for(const extension of ['.ts','.tsx']){try{return next(spec+extension,context)}catch{}}}throw error}},
 load(url,context,next){if(url.endsWith('.css'))return {format:'module',source:'',shortCircuit:true};if(compiled.has(url))return {format:'module',source:compiled.get(url),shortCircuit:true};return next(url,context)}
})
;(async()=>{
 const {transformWithOxc}=await import('vite')
 const apiUrl=pathToFileURL(path.join(__dirname,'../src/services/api.ts')).href
 const authUrl=pathToFileURL(path.join(__dirname,'../src/services/auth.ts')).href
 compiled.set(apiUrl,`const m=globalThis.__budgetPdfMocks; export const apiConfig={baseUrl:'https://api.example.invalid'}; export const {getBudget,getOrder,getClients,getCommercialPartners,getFuncionariosCadastro,getRepresentatives,request,getCurrentCompany}=m;`)
 compiled.set(authUrl,`const m=globalThis.__budgetPdfMocks; export const {getAuthMe,getEmpresaId,getApiAuthHeaders}=m; export let authEnabled=true; export function setAuthEnabled(value){authEnabled=value}`)
 for(const file of ['src/utils/commercialDisplay.ts','src/services/budgetPdfVisibility.ts','src/services/budgetPdfData.ts','src/services/budgetPdf.ts','src/services/salePdf.ts','src/utils/commercialDecimal.ts','src/components/budgetPdf/BudgetPdfDocument.tsx','src/components/budgetPdf/budgetPdfStyles.ts']){
  const filename=path.join(__dirname,'..',file)
  compiled.set(pathToFileURL(filename).href,(await transformWithOxc(fs.readFileSync(filename,'utf8'),filename,{jsx:{runtime:'automatic'}})).code)
 }
 const {commercialDisplayText}=await import(pathToFileURL(path.join(__dirname,'../src/utils/commercialDisplay.ts')))
 const React=require('react'),{renderToStaticMarkup}=require('react-dom/server')
 const {prepareBudgetPdfData,budgetFinancialVisibility,budgetPdfFilename,commercialPdfFilename}=await import(pathToFileURL(path.join(__dirname,'../src/services/budgetPdfData.ts')))
 assert.equal(commercialPdfFilename({numero:'VEN-000027'},'direct',{client:{nome:'Émira / Teste'}},'sale'),'Venda-000027-Emira-Teste.pdf')
 assert.equal(commercialPdfFilename({numero:'1044',cliente_final_nome:'Cliente A'},'reseller_client',{resellerName:'Loja B',representativeName:'Parceiro C'}),'Orcamento-1044-Loja-B-Parceiro-C-Cliente-A-Cliente-Final.pdf')
 assert.equal(commercialPdfFilename({numero:'1044',cliente_final_nome:'Cliente A'},'reseller_internal',{resellerName:'Loja B'}),'Orcamento-1044-Loja-B-Cliente-A-Interno-Smart-tec.pdf')
 assert.equal(commercialPdfFilename({numero:'1'},'direct',{}),'Orcamento-1-Cliente.pdf')
 const {finalItemPrices}=await import(pathToFileURL(path.join(__dirname,'../src/services/budgetPdfVisibility.ts')))
 const {generateBudgetPdf,downloadBudgetPdf,loadBudgetPdfContext,prepareSavedBudgetPdf,prepareAlternativeBudgetPdf}=await import(pathToFileURL(path.join(__dirname,'../src/services/budgetPdf.ts')))
 const {BudgetPdfDocument}=await import(pathToFileURL(path.join(__dirname,'../src/components/budgetPdf/BudgetPdfDocument.tsx')))
 const {prepareSavedSalePdf,salePdfSource,downloadDirectSalePdf}=await import(pathToFileURL(path.join(__dirname,'../src/services/salePdf.ts')))

 const item={tipo_item:'PRODUTO',descricao:'Persiana Screen 1% ECO IMPORTADA',material:'Screen sintético',observacao_item:'Sala de estar',largura:2.5,altura:1.7,quantidade:2,unidade:'M²',preco_unitario:321.45,desconto:12.34,subtotal:987.65,cor:'Cinza',dados_tecnicos:{secret:'NAO EXPOR SIMULACAO'}}
 const budget={id:1004,numero:'1004',cliente_id:null,parceiro_id:1,vendedor_id:10,representante_id:3,cliente_final_nome:'Cliente Final Teste',cliente_final_documento:'Documento de teste',cliente_final_telefone:'Telefone de teste',cliente_final_email:'cliente@example.invalid',cliente_final_endereco:'Endereço de teste',criado_em:'2026-10-07T12:00:00',validade:'2026-10-20',total:1234.56,desconto:23.45,total_final:1211.11,valor_parceiro:234.56,percentual_parceiro:19.87,incluir_rt:true,tipo_rt:'PERCENTUAL',percentual_rt:4.56,valor_rt:67.89,incluir_taxa_bancaria:true,taxa_bancaria_percentual:3.21,valor_taxa_bancaria:45.67,total_cliente_final:1559.23,observacao:'Condições comerciais de teste. Instalação mediante agendamento.',observacao_interna:'SEGREDO INTERNO NÃO ENVIAR',itens:[item,{...item,tipo_item:'SERVICO',descricao:'Instalação',observacao_item:'Agendamento prévio',largura:0,altura:0,quantidade:1,unidade:'UN'}]}
 const tetoBudget={...budget,cliente_id:1,parceiro_id:null,total:7000,desconto:0,total_final:7000,total_cliente_final:7000,observacao:'',itens:[{...item,produto_id:4175,descricao:'ROMANA TETO SCREEN 0,8%',modelo_tecnico:'ROMANA_TETO',material:null,observacao_item:null,largura:.7,altura:5,quantidade:16,unidade:'M²',preco_unitario:125,desconto:0,subtotal:7000,cor:'BRANCO'}]}
 const tetoPdf=prepareBudgetPdfData(tetoBudget,'direct')
 assert.equal(tetoPdf.products[0].quantity,16)
 assert.equal(tetoPdf.products[0].unitPrice,125)
 assert.equal(tetoPdf.products[0].subtotal,7000)
 assert.equal(tetoPdf.products[0].color,'BRANCO')
 const individual={...tetoBudget,itens:[{...tetoBudget.itens[0],descricao:'Rolô Screen 3% Manual',modelo_tecnico:'ROLO',
   quantidade:1,largura:.64,altura:.95,preco_unitario:85,subtotal:85,acionamento:'manual',
   dados_tecnicos:{instalacao_rolo:{tipo:'TRANSPASSADA',modo:'INDIVIDUAL',grupo:'2add7229-925b-4761-a075-02bd01846350',peca:1,total_pecas:3,largura_vao_m:'5,22',transpasse_cm:'7'}}}]}
 const individualPdf=prepareBudgetPdfData(individual,'direct')
 assert.equal(individualPdf.products[0].quantity,1)
 assert.equal(individualPdf.products[0].measure,'0,64 x 0,95 m | Peça 1/3 · Transpassada (7 cm)')

 const logo='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aL1sAAAAASUVORK5CYII='
 const context={companyName:'Razão Social Teste',companyTradeName:'Empresa de teste',companyDocument:'Documento sintético da empresa',companyLogo:logo,companyAddress:'Rua Sintética, 123, Centro, Cidade Teste, SP, 01000-000',companyPhones:['(11) 3333-4444','(11) 99999-8888'],companyEmail:'vendas@example.invalid',companySite:'https://example.invalid',resellerName:'Revenda Teste',sellerName:'André',representativeName:'Representante Teste'}
 const text=node=>{if(node==null||typeof node==='boolean')return '';if(typeof node==='string'||typeof node==='number')return String(node);if(Array.isArray(node))return node.map(text).join(' ');if(typeof node.type==='function')return text(node.type(node.props));return text(node.props?.children)}
 const containsText=(source,value)=>source.toLocaleUpperCase('pt-BR').includes(value.toLocaleUpperCase('pt-BR'))
 assert.equal(commercialDisplayText('Razão social e João'),'RAZÃO SOCIAL E JOÃO')
 assert.equal(commercialDisplayText('Persiana rtS-100 e ab.Cd/42'),'PERSIANA rtS-100 E ab.Cd/42')
 assert.equal(commercialDisplayText('Cortina rt sob medida rt',['rt']),'CORTINA rt SOB MEDIDA rt')
 assert.equal(commercialDisplayText('Produto ab[Cd].(xy) especial',['ab[Cd].(xy)']),'PRODUTO ab[Cd].(xy) ESPECIAL')
 const longDescription='Descrição extensa de fabricação e uso. '.repeat(12)
 assert.equal(commercialDisplayText(longDescription),longDescription)
 assert.equal(commercialDisplayText('Observação longa.\nSegunda linha.'),'Observação longa.\nSegunda linha.')
 const mixedCaseBudget={...budget,cliente_final_nome:'Cliente João',cliente_final_email:'Cliente.Joao@Example.invalid',
  cliente_final_endereco:'Rua das Flores, 123',itens:[{...item,descricao:'Persiana rtS-100 sob medida',codigo_interno:'rtS-100'}]}
 const mixedCaseContext={...context,companyName:'Empresa São João Ltda',companyEmail:'Comercial@Example.invalid',companySite:'https://example.invalid/Catalogo/AbC'}
 const mixedCaseSource=JSON.stringify(mixedCaseBudget)
 const mixedCaseData=prepareBudgetPdfData(mixedCaseBudget,'reseller_client',mixedCaseContext)
 const mixedCaseProjection=JSON.stringify(mixedCaseData)
 const mixedCaseText=text(BudgetPdfDocument({data:mixedCaseData})).replace(/\s+/g,' ')
 for(const expected of ['EMPRESA SÃO JOÃO LTDA','CLIENTE JOÃO','RUA DAS FLORES, 123','PERSIANA rtS-100 SOB MEDIDA','Comercial@Example.invalid','Cliente.Joao@Example.invalid','https://example.invalid/Catalogo/AbC'])assert.ok(mixedCaseText.includes(expected),expected)
 assert.equal(mixedCaseData.products[0].description,'Persiana rtS-100 sob medida')
 assert.equal(mixedCaseData.products[0].internalCode,'rtS-100')
 assert.equal(JSON.stringify(mixedCaseData),mixedCaseProjection)
 assert.equal(JSON.stringify(mixedCaseBudget),mixedCaseSource)
 const unchangedLong=prepareBudgetPdfData({...mixedCaseBudget,itens:[{...item,descricao:longDescription}]},'reseller_client',mixedCaseContext)
 assert.ok(text(BudgetPdfDocument({data:unchangedLong})).includes(longDescription))
 // Validacao das novas alternativas comerciais
 const paymentFixture={
  ...budget,
  total_final:1000,
  valor_parceiro:500,
  percentual_parceiro:50,
  incluir_rt:true,
  tipo_rt:'PERCENTUAL',
  percentual_rt:10,
  valor_rt:100,
  base_protegida:1600,
  incluir_taxa_bancaria:true,
  taxa_bancaria_percentual:7.2,
  valor_taxa_bancaria:124.14,
  total_cliente_final:1724.14,
  observacao:'',
  pagamento_alternativo:{desconto_avista_percentual:5,parcelas_cartao:3},
  pagamento_modalidade:'PARCELADO',
  pagamento_parcelas:[574.71,574.71,574.72].map((valor,i)=>({
   numero:i+1,
   tipo:'PARCELA',
   valor,
   vencimento:'2026-12-03',
   forma_pagamento_nome:'Cartao'
  }))
 }

 for(const mode of [
  'reseller_client',
  'reseller_commercial',
  'reseller_internal'
 ]){
  const data=prepareBudgetPdfData(paymentFixture,mode,context)
  assert.match(data.paymentConditions,/1.520,00/)
  assert.match(data.paymentConditions,/1.724,14/)
  assert.match(data.paymentConditions,/574,72/)
  assert.doesNotMatch(data.notes,/1.520,00/)
  if(mode==='reseller_client'){
   assert.ok(!('rt' in data.finance))
   assert.ok(!('bankFee' in data.finance))
  }
  if(mode==='reseller_commercial'){
   assert.equal(data.finance.rt,100)
   assert.equal(data.finance.rtPercent,10)
   assert.ok(!('bankFee' in data.finance))
  }
 }

 const saleProjection=prepareBudgetPdfData(
  paymentFixture,'reseller_client',
  {...context,documentKind:'sale'}
 )
 assert.ok(!saleProjection.notes.includes('1.520,00'))
 assert.equal(saleProjection.paymentConditions,'')
 assert.match(saleProjection.notes,/03\/12\/2026/)
 const historical=prepareBudgetPdfData({...paymentFixture,pagamento_alternativo:null},'reseller_client',context)
 assert.equal(historical.paymentConditions,'')
 assert.match(historical.notes,/03\/12\/2026/)
 assert.doesNotMatch(historical.notes,/1\.520,00/)

 const regression1025={
  ...tetoBudget,numero:'1025-TESTE',total:2659.71,desconto:0,total_final:2659.71,
  total_cliente_final:2659.71,incluir_taxa_bancaria:false,valor_taxa_bancaria:0,
  pagamento_alternativo:{desconto_avista_percentual:5,parcelas_cartao:3},
  observacao:'',pagamento_modalidade:'PARCELADO',
  pagamento_parcelas:[886.57,886.57,886.57].map((valor,i)=>({
   numero:i+1,tipo:'PARCELA',valor,vencimento:'2026-12-03',forma_pagamento_nome:'Cartao'
  })),
 }
 const projection1025=prepareBudgetPdfData(regression1025,'direct',context)
 assert.match(projection1025.paymentConditions,/132,99/)
 assert.match(projection1025.paymentConditions,/2\.526,72/)
 assert.match(projection1025.paymentConditions,/2\.659,71/)
 assert.equal((projection1025.paymentConditions.match(/886,57/g)||[]).length,3)
 assert.doesNotMatch(projection1025.paymentConditions,/03\/12\/2026/)
 assert.doesNotMatch(projection1025.notes,/2\.526,72/)
 const rendered1025=text(React.createElement(BudgetPdfDocument,{data:projection1025}))
 assert.match(rendered1025,/CONDIÇÕES DE PAGAMENTO/)
 assert.doesNotMatch(rendered1025,/OBSERVAÇÕES/)
 assert.ok((await generateBudgetPdf(regression1025,'direct',context)).size>0)
 const editedAlternative=prepareBudgetPdfData({...regression1025,pagamento_alternativo:{desconto_avista_percentual:10,parcelas_cartao:4}},'direct',context)
 assert.match(editedAlternative.paymentConditions,/10%/)
 assert.match(editedAlternative.paymentConditions,/4x/)
 assert.match(editedAlternative.paymentConditions,/2\.393,74/)
 assert.throws(()=>prepareBudgetPdfData({...regression1025,pagamento_alternativo:{desconto_avista_percentual:101,parcelas_cartao:3}},'direct',context),/inválidas/)
 assert.throws(()=>prepareBudgetPdfData({...regression1025,observacao:'CONDICOES DE PAGAMENTO (alternativas, nao cumulativas):\nnegociado'},'direct',context),/Revise as condições alternativas antigas/)

 console.log('NOVOS TESTES: PIX, CARTAO, RT E SIGILO APROVADOS.')

 const frozen=JSON.stringify(budget)
 const customer=prepareBudgetPdfData(budget,'reseller_client',context),serialized=JSON.stringify(customer)
 for(const field of ['valor_parceiro','valor_rt','valor_taxa_bancaria','percentual_parceiro','percentual_rt','taxa_bancaria_percentual','smartTotal','representative','seller','base_protegida','dados_tecnicos','observacao_interna','internalNotes','technicalNotes'])assert.ok(!serialized.includes(`"${field}":`),field)
 assert.equal(customer.finance.customerTotal,1559.23)
 assert.equal(customer.company,'Empresa de teste');assert.equal(customer.companyDocument,context.companyDocument);assert.equal(customer.companyLogo,logo)
 assert.equal(customer.products[0].material,item.material)
 assert.equal(customer.companyLegalName,'Razão Social Teste')
 assert.equal(customer.companyAddress,context.companyAddress)
 assert.ok(text(BudgetPdfDocument({data:customer})).includes('VALOR TOTAL'))
 assert.ok(!text(BudgetPdfDocument({data:customer})).includes('TOTAL CLIENTE FINAL'))
 assert.deepEqual(customer.companyPhones,context.companyPhones)
 assert.equal(prepareBudgetPdfData(budget,'reseller_client').company,'')
 assert.equal(prepareBudgetPdfData(budget,'reseller_client').companyLegalName,'')
 assert.equal(prepareBudgetPdfData(budget,'reseller_client',{companyName:'Somente razão social'}).company,'Somente razão social')
 assert.equal(prepareBudgetPdfData(budget,'reseller_client').companyLogo,undefined)
 const customerText=text(React.createElement(BudgetPdfDocument,{data:customer}))
 for(const value of ['Valor-base Smart-tec','Acréscimo parceiro / revenda','Taxa bancária','Tabela comercial:','1.211,11','234,56','67,89','45,67','321,45','987,65','SEGREDO','NAO EXPOR'])assert.ok(!containsText(customerText,value),value)
 assert.doesNotMatch(customerText,/\bRT\b/)
 for(const expected of ['RAZÃO SOCIAL TESTE',context.companyAddress.toLocaleUpperCase('pt-BR'),...context.companyPhones,context.companyEmail,context.companySite,'VENDEDOR: ANDRÉ'])assert.ok(customerText.replace(/\s+/g,' ').includes(expected),expected)
 const headerTree=BudgetPdfDocument({data:customer}).props.children.props.children[0]
 assert.equal(headerTree.props.children.length,3)
 assert.equal(headerTree.props.children[0].props.children.type,'IMAGE')
 assert.ok(text(headerTree.props.children[1]).includes('RAZÃO SOCIAL TESTE'))
 assert.ok(text(headerTree.props.children[2]).replace(/\s+/g,' ').includes('VENDEDOR: ANDRÉ'))
 const noOptional=prepareBudgetPdfData(budget,'reseller_client',{companyName:'Empresa sem dados opcionais'})
 assert.equal(noOptional.companyDocument,'');assert.equal(noOptional.companyAddress,'');assert.deepEqual(noOptional.companyPhones,[])
 assert.equal(noOptional.companyEmail,'');assert.equal(noOptional.companySite,'');assert.equal(noOptional.companySeller,'')
 assert.match(customerText,/1.559,23/);assert.match(customerText,/Sala de estar/);assert.match(customerText,/2,5 x 1,7 m/);assert.match(customerText,/SERVIÇOS/)
 assert.equal(budgetFinancialVisibility('reseller_client').itemPrices,true)
 assert.equal(customer.products[0].subtotal+customer.services[0].subtotal,1559.23)
 assert.ok(customer.warnings.some(warning=>warning.includes('Observações livres')))
 const internal=prepareBudgetPdfData(budget,'reseller_internal',context),internalText=text(React.createElement(BudgetPdfDocument,{data:internal}))
 for(const label of ['REVENDA TESTE','ANDRÉ','REPRESENTANTE TESTE','VALOR-BASE SMART-TEC','ACRÉSCIMO PARCEIRO / REVENDA','RT','TAXA BANCÁRIA','TOTAL CLIENTE FINAL','SEGREDO INTERNO'])assert.ok(internalText.includes(label),label)
 const excluded=text(React.createElement(BudgetPdfDocument,{data:prepareBudgetPdfData({...budget,incluir_rt:false,incluir_taxa_bancaria:false},'reseller_internal')}))
 assert.doesNotMatch(excluded,/\bRT\b/);assert.ok(!excluded.includes('Taxa bancária'))
 const corrected={...budget,total:2854.21,total_final:2854.21,percentual_parceiro:50,valor_parceiro:1427.11,
  base_protegida:4281.32,total_cliente_final:4281.32,incluir_rt:false,incluir_taxa_bancaria:false,
  observacao:'Instrucao de fabricacao: fator 2,5, barra dupla 15 cm, entretela TNT.\nPRAZO DE ENTREGA: 12 dias uteis a partir da aprovacao do orcamento, confirmacao das medidas e confirmacao do pagamento inicial.\nGARANTIA: 2 anos contra defeitos de fabricacao.\n\nCONDICOES DE PAGAMENTO (alternativas, nao cumulativas):\nValor comercial: R$ 4.281,32.\nA vista via Pix: 5% de desconto (R$ 214,07); total R$ 4.067,25.\nEntrada e saldo na instalacao: 5% de desconto; total R$ 4.067,25; entrada de R$ 2.033,63 e saldo na instalacao de R$ 2.033,62.\nCartao ou link de pagamento em ate 3x: total R$ 4.589,58. Em 3x: R$ 1.529,86 + R$ 1.529,86 + R$ 1.529,86.',
  observacao_interna:'Costureira, rodizios, margem, lucro e SEGREDO FABRICA.\nBase Smart-tec R$ 2.854,21. Acrescimo Lidia 50% = R$ 1.427,11. Acrescimo cartao 7,2% = R$ 308,26, nao lucro.\nPix / entrada e saldo: desconto proporcional de 5% = R$ 214,07. Cliente paga R$ 4.067,25; Smart-tec recebe R$ 2.711,50; parceira recebe R$ 1.355,75.'}
 const correctedClient=prepareBudgetPdfData(corrected,'reseller_client',context)
 const correctedClientText=text(React.createElement(BudgetPdfDocument,{data:correctedClient}))
 for(const forbidden of ['50%','7,2%','1.427,11','2.854,21','308,26','2.711,50','1.355,75','Lidia','Smart-tec','Base Smart-tec','Tabela comercial:','internalNotes','resellerPercent']){
  assert.ok(!containsText(correctedClientText,forbidden),forbidden)
  assert.ok(!JSON.stringify(correctedClient).includes(forbidden),forbidden)
 }
 for(const expected of ['4.281,32','4.067,25','4.589,58','1.529,86','2.033,63','2.033,62','5%','12 dias úteis','2 anos'])assert.ok(correctedClientText.includes(expected),expected)
 const correctedInternalText=text(React.createElement(BudgetPdfDocument,{data:prepareBudgetPdfData(corrected,'reseller_internal',context)}))
 for(const expected of ['50%','7,2%','1.427,11','2.854,21','308,26','2.711,50','1.355,75','nao lucro'])assert.ok(correctedInternalText.includes(expected),expected)
 const reseller=prepareBudgetPdfData(corrected,'reseller_commercial',context)
 const resellerText=text(React.createElement(BudgetPdfDocument,{data:reseller}))
 for(const expected of ['REVENDA TESTE','50%','2.854,21','1.427,11','4.281,32','2.711,50','1.355,75','4.589,58'])assert.ok(resellerText.includes(expected),expected)
 assert.ok(!resellerText.includes('308,26'))
 for(const mode of ['reseller_client','reseller_commercial']){
  const projection=prepareBudgetPdfData(corrected,mode,context)
  const rendered=text(React.createElement(BudgetPdfDocument,{data:projection}))
  for(const forbidden of ['Costureira','rodizios','margem','lucro','SEGREDO FABRICA','fator 2,5','barra dupla','entretela','Instrucao de fabricacao','internalNotes','technicalNotes']){
   assert.ok(!containsText(rendered,forbidden),`${mode}: ${forbidden}`)
   assert.ok(!JSON.stringify(projection).includes(forbidden),`${mode} DTO: ${forbidden}`)
  }
 }
 const unsafeItem={...item,observacao_item:'Costureira R$ 140,00; margem privada'}
 for(const mode of ['reseller_client','reseller_commercial']){
  const projection=prepareBudgetPdfData({...corrected,itens:[unsafeItem]},mode,context)
  assert.equal(projection.products[0].observation,'')
  assert.ok(projection.warnings.some(warning=>warning.includes('ambiente')))
  assert.throws(()=>prepareBudgetPdfData({...corrected,observacao:corrected.observacao.replace('4.281,32','4.281,33')},mode,context),/divergentes/)
  assert.throws(()=>prepareBudgetPdfData({...corrected,observacao:corrected.observacao+'\nSEGREDO'},mode,context),/estrutura/)
  assert.throws(()=>prepareBudgetPdfData({...corrected,itens:[{...item,quantidade:0}]},mode,context),/insuficientes/)
 }
 assert.throws(()=>prepareBudgetPdfData({...corrected,observacao_interna:corrected.observacao_interna.replace('2.711,50','2.711,51')},'reseller_commercial',context),/Repasses/)
 assert.deepEqual(finalItemPrices({...corrected,total_cliente_final:4281.32,itens:[1111.97,809.66,553.23,379.35].map(subtotal=>({...item,quantidade:1,subtotal}))}),[1667.96,1214.49,829.85,569.02])
 for(const [subtotals,total] of [[[1,1,1],1],[[0,5,0],7.01],[[0.01,0.01],0.01],[[10.01,2.13,8.77],0],[[0.01,9999.99],12345.67]]){
  const prices=finalItemPrices({...corrected,total_cliente_final:total,itens:subtotals.map(subtotal=>({...item,subtotal}))})
  assert.equal(prices.reduce((sum,price)=>sum+Math.round(price*100),0),Math.round(total*100))
  assert.ok(prices.every(price=>price>=0))
 }
 const direct={...budget,parceiro_id:null,cliente_id:20,cliente_nome:'Cliente direto teste',itens:[item]}
 const directData=prepareBudgetPdfData(direct,'direct',context),directText=text(React.createElement(BudgetPdfDocument,{data:directData}))
 const saleFixture={...direct,id:27,empresa_id:1,numero:'VEN-000027',perfil_comercial:'DECORADOR',parceiro_id:null,
  representante_id:null,cliente_final_nome:null,incluir_rt:false,valor_rt:0,percentual_rt:0,percentual_parceiro:0,valor_parceiro:0,
  total:4819.28,desconto:550,total_final:4269.28,total_cliente_final:4600.52,incluir_taxa_bancaria:true,taxa_bancaria_percentual:7.2,valor_taxa_bancaria:331.24,
  itens:[{...item,area:0,subtotal:4479.28},{...item,tipo_item:'SERVICO',descricao:'Instalacao',area:0,largura:0,altura:0,quantidade:1,subtotal:340}],
  pagamento_modalidade:'ENTRADA_SALDO',pagamento_parcelas:[{numero:1,tipo:'ENTRADA',valor:2300.26,vencimento:'2026-12-14',forma_pagamento_nome:'PIX'},{numero:2,tipo:'SALDO',valor:2300.26,vencimento:'2026-12-21',forma_pagamento_nome:'PIX'}]}
 const saleContext={...context,documentKind:'sale'}
 const special=prepareBudgetPdfData(salePdfSource(saleFixture),'direct',saleContext)
 const lines=[...special.products,...special.services]
 assert.equal(special.finance.total,5150.52);assert.equal(special.finance.discount,550);assert.equal(special.finance.finalTotal,4600.52)
 assert.equal(Math.round(lines.reduce((s,l)=>s+l.subtotal,0)*100),460052)
 assert.equal(Math.round(lines.reduce((s,l)=>s+l.lineSubtotal,0)*100),515052)
 assert.equal(Math.round(lines.reduce((s,l)=>s+l.discount,0)*100),55000)
 assert.ok(lines.every(l=>Math.round((l.lineSubtotal-l.discount-l.subtotal)*100)===0))
 const specialText=text(React.createElement(BudgetPdfDocument,{data:special}))
 for(const expected of ['5.150,52','550,00','4.600,52','2.300,26'])assert.ok(specialText.includes(expected),expected)
 for(const forbidden of ['331,24','4.269,28','Taxa bancária','SEGREDO INTERNO'])assert.ok(!containsText(specialText,forbidden),forbidden)
 assert.throws(()=>prepareBudgetPdfData({...saleFixture,valor_taxa_bancaria:1},'direct',saleContext),/divergente/)
 assert.throws(()=>prepareBudgetPdfData({...saleFixture,total_cliente_final:4600.53},'direct',saleContext),/divergente/)
 const normal=prepareBudgetPdfData({...saleFixture,total_cliente_final:4269.28,incluir_taxa_bancaria:false,valor_taxa_bancaria:0,taxa_bancaria_percentual:0,pagamento_parcelas:[]},'direct',saleContext)
 assert.equal(normal.finance.finalTotal,4269.28);assert.equal(normal.finance.total,4819.28)
 for(const [perfil,label] of [['CONSUMIDOR_FINAL','Consumidor Final'],['VAREJO','Varejo'],['DECORADOR','Decorador']]){
  const data=prepareBudgetPdfData({...direct,perfil_comercial:perfil},'direct',context)
  assert.equal(data.commercialTable,label)
  assert.ok(text(React.createElement(BudgetPdfDocument,{data})).replace(/\s+/g,' ').includes(`TABELA COMERCIAL: ${label.toLocaleUpperCase('pt-BR')}`))
 }
 assert.equal(prepareBudgetPdfData(direct,'direct',context).commercialTable,'Não informada')
 assert.match(directText,/CLIENTE DIRETO TESTE/);assert.match(directText,/SUBTOTAL/);assert.ok(!containsText(directText,'Taxa bancária'));assert.ok(!containsText(directText,'SERVIÇOS'))
 assert.match(directText,/Screen sintético/);assert.match(directText,/NOME \/ ASSINATURA/)
 assert.match(directText,/DATA: ____ \/ ____ \/ ______/)
 assert.match(internalText,/DOCUMENTO INTERNO - NÃO ENVIAR AO CLIENTE/)
 assert.ok(!containsText(internalText,'DOCUMENTO INTERNO DA REVENDA'))
 assert.ok(!containsText(directText,'DOCUMENTO INTERNO - NÃO ENVIAR AO CLIENTE'))
 assert.ok(!containsText(customerText,'DOCUMENTO INTERNO - NÃO ENVIAR AO CLIENTE'))
 const tables=node=>{
  if(node==null||typeof node!=='object')return []
  if(Array.isArray(node))return node.flatMap(tables)
  if(typeof node.type==='function'&&node.type.name==='ItemTable')return [node]
  return tables(node.props?.children)
 }
 for(const mode of ['direct','reseller_internal','reseller_client']){
  const source={...(mode==='direct'?direct:budget),itens:[item,{...item,tipo_item:'SERVICO',descricao:'Serviço sintético',observacao_item:'Observação do serviço',material:'MATERIAL EXCLUSIVO DO SERVICO',cor:'COR EXCLUSIVA DO SERVICO',largura:9.123,altura:8.456,unidade:'UN'}]}
  const data=prepareBudgetPdfData(source,mode,context)
  const tree=BudgetPdfDocument({data})
  const productTable=tables(tree).find(node=>node.props.items===data.products)
  const serviceTable=tables(tree).find(node=>node.props.items===data.services)
  assert.ok(productTable&&serviceTable)
  const serviceText=text(serviceTable),productText=text(productTable)
  for(const forbidden of ['Material / tecido','Cor:','Medidas','MATERIAL EXCLUSIVO DO SERVICO','COR EXCLUSIVA DO SERVICO','9,123','8,456'])assert.ok(!containsText(serviceText,forbidden),`${mode}: ${forbidden}`)
  assert.match(serviceText,/SERVIÇO SINTÉTICO/);assert.equal(serviceText.includes('Observação do serviço'),mode!=='reseller_client');assert.match(serviceText,/2\s+UN/)
  assert.match(productText,/Material \/ tecido:\s+Screen sintético/);assert.match(productText,/Cor:\s+Cinza/);assert.match(productText,/2,5 x 1,7 m/)
  if(mode==='reseller_client'){
   for(const forbidden of ['VALOR UNIT.','DESCONTO','321,45','987,65'])assert.ok(!containsText(serviceText,forbidden))
  }else{
   assert.match(serviceText,/321,45/);assert.match(serviceText,/12,34/);assert.match(serviceText,/987,65/)
   const noServiceDiscount=prepareBudgetPdfData({...source,itens:source.itens.map(entry=>({...entry,desconto:0}))},mode,context)
   const withoutDiscount=tables(BudgetPdfDocument({data:noServiceDiscount})).find(node=>node.props.items===noServiceDiscount.services)
   assert.ok(!text(withoutDiscount).includes('DESCONTO'))
   assert.match(text(withoutDiscount),/321,45/);assert.match(text(withoutDiscount),/987,65/)
  }
 }
 const legitimateObservation='Instalação mediante agendamento. Pagamento via Pix. Garantia de dois anos.'
 const legitimate=prepareBudgetPdfData({...direct,observacao:legitimateObservation},'direct',context)
 assert.ok(legitimate.notes.includes(legitimateObservation))
 for(const note of ['Custos industriais: R$ 350,00','Comissão do vendedor: 5%','Margem de lucro: 30%','Taxa bancária: 3%','CUSTO_TOTAL=200','RT: R$ 40,00']){
  assert.throws(()=>prepareBudgetPdfData({...direct,observacao:note},'direct',context),/composição financeira interna/)
  assert.throws(()=>prepareBudgetPdfData({...direct,itens:[{...item,observacao_item:note}]},'direct',context),/composição financeira interna/)
 }
 const cnpjData=prepareBudgetPdfData(direct,'direct',{...context,companyDocument:'12.345.678/0001-95'})
 assert.match(text(BudgetPdfDocument({data:cnpjData})),/CNPJ\s*:\s*12\.345\.678\/0001-95/)
 assert.match(directText,/Documento sintético da empresa/);assert.ok(!containsText(directText,'Ambiente / obs.'))
 const noDiscount={...direct,desconto:0,itens:[{...item,desconto:0}]}
 const noDiscountText=text(React.createElement(BudgetPdfDocument,{data:prepareBudgetPdfData(noDiscount,'direct',context)}))
 assert.ok(!containsText(noDiscountText,'DESCONTO'))
 assert.ok(directText.includes('DESCONTO'))
 const missingData=prepareBudgetPdfData({...direct,itens:[{...item,material:null,cor:null}]},'direct')
 assert.equal(missingData.products[0].material,'');assert.equal(missingData.products[0].color,'')
 for(const mode of ['direct','reseller_internal','reseller_client']){
  const data=prepareBudgetPdfData(mode==='direct'?direct:budget,mode,context)
  assert.equal(JSON.stringify(data).includes('SEGREDO'),mode==='reseller_internal');assert.ok(!JSON.stringify(data).includes('NAO EXPOR'))
 }
 assert.throws(()=>prepareBudgetPdfData(budget,'direct'));assert.throws(()=>prepareBudgetPdfData(direct,'reseller_client'))
 assert.throws(()=>prepareBudgetPdfData({...budget,total_cliente_final:undefined},'reseller_client'),/insuficientes/)
 assert.equal(budgetPdfFilename('1004','direct'),'Orcamento-1004.pdf');assert.equal(budgetPdfFilename('1004','reseller_internal'),'Orcamento-1004-Interno-Smart-tec.pdf');assert.equal(budgetPdfFilename('1004','reseller_commercial'),'Orcamento-1004-Revenda.pdf');assert.equal(budgetPdfFilename('1004','reseller_client'),'Orcamento-1004-Cliente-Final.pdf')
 const samples=[['romana-teto-16',tetoBudget,'direct'],['direct',direct,'direct'],['reseller-internal',budget,'reseller_internal'],['reseller-client',budget,'reseller_client'],['corrected-reseller-internal',corrected,'reseller_internal'],['corrected-reseller-client',corrected,'reseller_client'],['corrected-reseller-commercial',corrected,'reseller_commercial'],['many-items',{...direct,itens:Array.from({length:90},(_,index)=>({...item,descricao:`Item ${index+1} - Persiana comercial`,observacao_item:`Ambiente ${index+1}`}))},'direct'],['long-text',{...direct,observacao:'Condição comercial longa. '.repeat(180),itens:[{...item,descricao:'Descrição comercial extensa e legível. '.repeat(160),observacao_item:'Observação do ambiente. '.repeat(40)}]},'direct']]
 for(const [name,value,mode] of samples){
  const sampleContext=name==='long-text'?{...context,companyName:'Empresa Sintética de Persianas e Cortinas Sob Medida Ltda',companyAddress:'Avenida Sintética de Testes de Layout, 12345, Sala 123, Bairro Industrial, Cidade de Nome Extenso, SP, 01000-000',companyEmail:'atendimento.comercial@example.invalid',companySite:'https://empresa-sintetica.example.invalid'}:name==='many-items'?{companyName:'Empresa sem opcionais'}:context
  const blob=await generateBudgetPdf(value,mode,sampleContext)
  assert.equal(blob.type,'application/pdf');assert.ok(blob.size>1000)
  const buffer=Buffer.from(await blob.arrayBuffer());assert.equal(buffer.subarray(0,5).toString(),'%PDF-')
  const raw=buffer.toString('latin1'),pages=(raw.match(/\/Type \/Page\b/g)||[]).length
  assert.ok(pages>=1)
  const boxes=[...raw.matchAll(/\/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]/g)]
  assert.equal(boxes.length,pages)
  for(const box of boxes){assert.ok(Math.abs(Number(box[1])-595.28)<0.01);assert.ok(Math.abs(Number(box[2])-841.89)<0.01)}
  if(['many-items','long-text'].includes(name))assert.ok(pages>1,`${name}: esperado multiplas paginas`)
  console.log(`${name}: ${pages} pagina(s) A4, ${blob.size} bytes`)
  if(process.env.BUDGET_PDF_OUTPUT){fs.mkdirSync(process.env.BUDGET_PDF_OUTPUT,{recursive:true});fs.writeFileSync(path.join(process.env.BUDGET_PDF_OUTPUT,`${name}.pdf`),buffer)}
 }
 if(process.env.CURTAIN_PDF_FIXTURE_OUTPUT){
  for(const [profile,price,total,label] of [['DECORADOR',259.5,519,'Decorador'],['VAREJO',346,692,'Varejo'],['CONSUMIDOR_FINAL',432.5,865,'Consumidor Final']]){
   const fixture=JSON.parse(fs.readFileSync(path.join(process.env.CURTAIN_PDF_FIXTURE_OUTPUT,`cortina-${profile}.json`),'utf8'))
   assert.equal(fixture.budget.perfil_comercial,profile)
   assert.equal(fixture.budget.total_final,total)
   assert.equal(fixture.budget.itens[0].preco_unitario,price)
   const data=prepareBudgetPdfData(fixture.budget,'direct',fixture.context)
   const rendered=text(React.createElement(BudgetPdfDocument,{data})).replace(/\s+/g,' ')
   for(const expected of ['TABELA COMERCIAL: '+label.toLocaleUpperCase('pt-BR'),'CORTINA WAVE','2 x 2 m','Branco','Sala','NAO COMERCIAL'])assert.ok(rendered.includes(expected),expected)
   assert.ok(!containsText(rendered,'CUSTOS INTERNOS'))
   const blob=await generateBudgetPdf(fixture.budget,'direct',fixture.context)
   const buffer=Buffer.from(await blob.arrayBuffer())
   assert.equal(buffer.subarray(0,5).toString(),'%PDF-')
   fs.writeFileSync(path.join(process.env.CURTAIN_PDF_FIXTURE_OUTPUT,`Cortina-TESTE-${profile}.pdf`),buffer)
   console.log(`Cortina salva/reaberta ${label}: unitario ${price}, total ${total}, PDF ${blob.size} bytes`)
  }
 }

 if(process.env.BUDGET_PDF_APPROVAL_FIXTURE){
  const fixture=JSON.parse(fs.readFileSync(process.env.BUDGET_PDF_APPROVAL_FIXTURE,'utf8'))
  assert.equal(fixture.budget.total_final,2854.21)
  assert.equal(fixture.budget.percentual_parceiro,50)
  assert.equal(fixture.budget.valor_parceiro,1427.11)
  assert.equal(fixture.budget.total_cliente_final,4281.32)
  for(const mode of ['reseller_internal','reseller_client','reseller_commercial']){
   const data=prepareBudgetPdfData(fixture.budget,mode,fixture.context)
   const rendered=text(React.createElement(BudgetPdfDocument,{data})).replace(/\s+/g,' ')
   for(const expected of ['4.281,32','4.067,25','4.589,58','1.529,86','2.033,63','2.033,62','2 anos'])assert.ok(rendered.includes(expected),expected)
   assert.ok(rendered.includes(mode==='reseller_internal'?'12 dias uteis':'12 dias úteis'))
   for(const privateText of ['7,2%','Costureira:','2.029,25','824,96','682,25','barra dupla de 15','entretela TNT']){
    assert.equal(rendered.includes(privateText),mode==='reseller_internal',`${mode}: ${privateText}`)
   }
   for(const commercialText of ['50%','1.427,11','2.711,50','1.355,75'])assert.equal(rendered.includes(commercialText),mode!=='reseller_client',`${mode}: ${commercialText}`)
   const externalItems=[...data.products,...data.services]
   if(mode!=='reseller_internal')assert.equal(externalItems.reduce((sum,item)=>sum+Math.round(item.subtotal*100),0),428132)
   const blob=await generateBudgetPdf(fixture.budget,mode,fixture.context)
   fs.writeFileSync(path.join(path.dirname(process.env.BUDGET_PDF_APPROVAL_FIXTURE),`prevalidado-${mode}.pdf`),Buffer.from(await blob.arrayBuffer()))
  }
  console.log('Pre-validacao do orcamento1006: valores aprovados, condicoes e sigilo dos tres PDFs OK; nenhum dado gravado no ERP.')
 }

 mockBudget={...direct,numero:'2001',total_final:700};mockCompany={id:1,nome:'Razão real',nome_fantasia:'Nome fantasia real',documento:'Documento real',logo_url:null,perfil_publico:{logradouro:'Rua Tenant 1',numero:'123',cidade:'Cidade A',estado:'SP',telefone_comercial:'1133334444',telefone_celular:'11999998888',email:'empresa1@example.invalid',site:'https://empresa1.example.invalid'}}
 mockClients=[{id:20,nome:'Cliente cadastro',documento:'Doc cliente',email:'email@example.invalid'}]
 calls.length=0
 const saved=await prepareSavedBudgetPdf(1004,'direct')
 assert.equal(saved.budget,mockBudget);assert.equal(saved.budget.total_final,700);assert.equal(saved.filename,'Orcamento-2001-Cliente-cadastro.pdf')
 assert.equal(calls[0],'budget');assert.deepEqual(calls.slice(1).sort(),['clients','company','sellers'])
 // Dois PDFs do mesmo orçamento, com valores e instalação correspondentes.
 const beforeDrive=mockBudget
 mockBudget={...direct,numero:'1048',itens:[{...item,descricao:'Rolô Screen',acionamento:'motorizado',subtotal:1000},
   {...item,tipo_item:'SERVICO',descricao:'INSTALAÇÃO DE PERSIANAS MOTORIZADAS',quantidade:4,preco_unitario:170,subtotal:680}],
   total:1680,total_final:1680,desconto:0,total_cliente_final:1680}
 const manual={...mockBudget,itens:[{...mockBudget.itens[0],acionamento:'manual',subtotal:400},
   {...mockBudget.itens[1],descricao:'Instalação de Persianas',preco_unitario:50,subtotal:200}],
   total:600,total_final:600,total_cliente_final:600}
 mockAlternative={vigente:true,revisao:'teste',acionamento:'manual',proposta:manual}
 const motorPdf=await prepareSavedBudgetPdf(1004,'direct'),manualPdf=await prepareAlternativeBudgetPdf(1004,'direct','teste')
 assert.match(motorPdf.filename,/-Motorizada.pdf$/)
 assert.match(manualPdf.filename,/-Manual.pdf$/)
 assert.notDeepEqual(Buffer.from(await motorPdf.blob.arrayBuffer()),Buffer.from(await manualPdf.blob.arrayBuffer()))
 const manualData=prepareBudgetPdfData(manualPdf.budget,'direct')
 assert.equal(manualData.products[0].description,'Rolô Screen — Manual')
 assert.equal(manualData.services[0].description,'Instalação de Persianas')
 assert.equal(manualData.services[0].subtotal,200)
 assert.equal(manualData.finance.finalTotal,600)
 const motorData=prepareBudgetPdfData(mockBudget,'direct')
 assert.equal(motorData.services[0].subtotal,680)
 assert.equal(motorData.finance.finalTotal,1680)
 assert.equal(mockBudget.numero,'1048')
 mockBudget=beforeDrive

 const companyContext=await loadBudgetPdfContext(direct,'direct')
 assert.equal(companyContext.companyTradeName,mockCompany.nome_fantasia);assert.equal(companyContext.companyDocument,mockCompany.documento)
 assert.equal(companyContext.companyLogo,undefined);assert.deepEqual(companyContext.warnings,[])
 assert.equal(companyContext.companyAddress,'Rua Tenant 1, 123, Cidade A, SP')
 assert.deepEqual(companyContext.companyPhones,['1133334444','11999998888'])
 const savedCompanyMobile=mockCompany.perfil_publico.telefone_celular
 mockCompany.perfil_publico.telefone_celular='11 3333-4444'
 assert.deepEqual((await loadBudgetPdfContext(direct,'direct')).companyPhones,['1133334444'])
 mockCompany.perfil_publico.telefone_celular=savedCompanyMobile
 assert.equal(companyContext.companyEmail,'empresa1@example.invalid')
 assert.equal(companyContext.companySite,'https://empresa1.example.invalid')
 assert.equal(companyContext.sellerName,'André')
 assert.equal((await loadBudgetPdfContext({...direct,vendedor_id:999},'direct')).sellerName,undefined)
 const firstCompany=mockCompany
 activeCompanyId=2;mockCompany={id:2,nome:'Razão do Tenant 2',documento:'98.765.432/0001-10',perfil_publico:{cidade:'Cidade B',email:'tenant2@example.invalid'}}
 const secondContext=await loadBudgetPdfContext(direct,'direct')
 const secondPdf=prepareBudgetPdfData(direct,'direct',secondContext)
 assert.equal(secondPdf.companyLegalName,'Razão do Tenant 2');assert.equal(secondPdf.companyAddress,'Cidade B')
 assert.ok(!JSON.stringify(secondPdf).includes('empresa1'));assert.ok(!JSON.stringify(secondPdf).includes('Tenant 1'))
 activeCompanyId=1;mockCompany=firstCompany
 switchCompanyDuringLoad=true
 await assert.rejects(loadBudgetPdfContext(direct,'direct'),/empresa ativa mudou/)
 switchCompanyDuringLoad=false;activeCompanyId=1
 const companyWithoutOptional={id:1,nome:'Empresa sem opcionais'}
 const completeCompany=mockCompany
 mockCompany=companyWithoutOptional
 const optional=await loadBudgetPdfContext(direct,'direct')
 assert.equal(optional.companyTradeName,undefined);assert.equal(optional.companyDocument,undefined);assert.equal(optional.companyLogo,undefined)
 mockCompany=completeCompany
 const originalFetch=global.fetch,originalBitmap=global.createImageBitmap,logoDocument=global.document,originalSignalTimeout=AbortSignal.timeout,originalCreateUrl=URL.createObjectURL,originalRevokeUrl=URL.revokeObjectURL
 try{
  mockCompany.logo_url='/media/empresas/empresa-1.png'
  global.fetch=async()=>({ok:false})
  const invalid=await loadBudgetPdfContext(direct,'direct')
  assert.equal(invalid.companyLogo,undefined);assert.equal(invalid.warnings.length,1)
  for(const response of [
   {ok:true,blob:async()=>new Blob(['invalid'],{type:'text/html'})},
   {ok:true,blob:async()=>new Blob([],{type:'image/png'})},
   {ok:true,blob:async()=>new Blob([new Uint8Array(5*1024*1024+1)],{type:'image/png'})},
  ]){
   global.fetch=async()=>response
   assert.equal((await loadBudgetPdfContext(direct,'direct')).warnings.length,1)
  }
  global.fetch=async()=>({ok:true,blob:async()=>new Blob(['png'],{type:'image/png'})})
  let closed=false
  global.createImageBitmap=async()=>({width:10,height:20,close(){closed=true}})
  global.document={createElement:()=>({getContext:()=>({drawImage(){}}),toDataURL:()=>logo})}
  const withLogo=await loadBudgetPdfContext(direct,'direct')
  assert.equal(withLogo.companyLogo,logo);assert.ok(closed);assert.deepEqual(withLogo.warnings,[])
  // Celular sem createImageBitmap e sem AbortSignal.timeout: o PNG
  // normalizado deve ser incorporado de fato ao PDF, não só à projeção.
  AbortSignal.timeout=undefined
  let revoked=0, decoded=0, removed=0
  URL.createObjectURL=()=>'blob:logo-teste'
  URL.revokeObjectURL=url=>{assert.equal(url,'blob:logo-teste');revoked++}
  global.document={createElement:tag=>tag==='img'?{
    naturalWidth:10,naturalHeight:20,removeAttribute(name){assert.equal(name,'src');removed++},
    set src(url){assert.equal(url,'blob:logo-teste');decoded++;queueMicrotask(()=>this.onload?.())}
   }:{getContext:()=>({drawImage(){}}),toDataURL:()=>logo}}
  global.createImageBitmap=undefined
  const mobileContext=await loadBudgetPdfContext(direct,'direct')
  assert.equal(mobileContext.companyLogo,logo);assert.deepEqual(mobileContext.warnings,[])
  const mobilePdf=await generateBudgetPdf(direct,'direct',mobileContext)
  assert.match(Buffer.from(await mobilePdf.arrayBuffer()).toString('latin1'),/\/Subtype\s*\/Image/)
  const mobileSalePdf=await generateBudgetPdf(salePdfSource(saleFixture),'direct',{...mobileContext,documentKind:'sale'})
  assert.match(Buffer.from(await mobileSalePdf.arrayBuffer()).toString('latin1'),/\/Subtype\s*\/Image/)
  global.createImageBitmap=async()=>{throw new Error('image decode failed')}
  const mobileFallback=await loadBudgetPdfContext(direct,'direct')
  assert.equal(mobileFallback.companyLogo,logo);assert.deepEqual(mobileFallback.warnings,[])
  assert.equal(decoded,2);assert.equal(revoked,2);assert.equal(removed,2)
  global.document={createElement:tag=>tag==='img'?{
    removeAttribute(){},
    set src(url){queueMicrotask(()=>this.onerror?.())}
   }:{getContext:()=>({drawImage(){}}),toDataURL:()=>logo}}
  assert.equal((await loadBudgetPdfContext(direct,'direct')).warnings.length,1)
  assert.equal(revoked,3)
 }finally{global.fetch=originalFetch;global.createImageBitmap=originalBitmap;global.document=logoDocument;AbortSignal.timeout=originalSignalTimeout;URL.createObjectURL=originalCreateUrl;URL.revokeObjectURL=originalRevokeUrl;mockCompany.logo_url=null}
 queryFailure=true
 await assert.rejects(loadBudgetPdfContext(direct,'direct'),/carregar os dados/)
 await assert.rejects(prepareSavedBudgetPdf(1004,'direct'),/recarregar o orçamento/)
 queryFailure=false
 mockClients=[]
 await assert.rejects(loadBudgetPdfContext(direct,'direct'),/Cadastro vinculado/)
 mockClients=[{id:20,nome:'Cliente'}];activeCompanyId=99
 await assert.rejects(loadBudgetPdfContext(direct,'direct'),/Empresa ativa/)
 activeCompanyId=1
 mockBudget=budget;mockResellers=[{id:1,nome:'Revenda Teste'}];mockSellers=[{id:10,nome:'André'}];mockRepresentatives=[{id:3,nome:'Representante Teste'}]
 const internalContext=await loadBudgetPdfContext(budget,'reseller_internal')
 assert.equal(internalContext.resellerName,'Revenda Teste');assert.equal(internalContext.sellerName,'André');assert.equal(internalContext.representativeName,'Representante Teste')
 calls.length=0;mockBudget=corrected
 const commercialPdf=await prepareSavedBudgetPdf(1004,'reseller_commercial')
 assert.deepEqual(calls,['budget','resellers','sellers','representatives','company'])
 assert.equal(commercialPdf.filename,commercialPdfFilename(corrected,'reseller_commercial',{resellerName:'Revenda Teste',representativeName:corrected.representante_id==null?undefined:'Representante Teste'}))
 assert.deepEqual(commercialPdf.warnings,[])
 calls.length=0;mockBudget=budget
 const finalPdf=await prepareSavedBudgetPdf(1004,'reseller_client')
 assert.deepEqual(calls,['budget','resellers','sellers','representatives','company'])
 assert.equal(finalPdf.filename,'Orcamento-1004-Revenda-Teste-Representante-Teste-Cliente-Final-Teste-Cliente-Final.pdf')
 const authModule=await import(authUrl)
 authModule.setAuthEnabled(false)
 mockBudget=direct
 calls.length=0
 const localPdf=await prepareSavedBudgetPdf(1004,'direct')
 assert.equal(localPdf.blob.type,'application/pdf')
 assert.deepEqual(calls,['budget','clients','sellers','company'])
 mockSale=saleFixture;calls.length=0
 const savedSale=await prepareSavedSalePdf(27,'direct')
 assert.equal(savedSale.filename,'Venda-000027-Cliente.pdf');assert.equal(savedSale.blob.type,'application/pdf')
 assert.ok(!calls.includes('budget'));assert.ok(calls.includes('sale'))
 // Atalho de venda: indisponibilidade da logo não deve passar silenciosamente.
 const prevWindow=global.window,prevDocument=global.document,prevFetch=global.fetch,prevTimer=global.setTimeout,prevCreate=URL.createObjectURL
 let logoAlert='',saleDownload=false
 try{
  mockCompany.logo_url='/media/empresas/empresa-1.png';global.fetch=async()=>({ok:false,status:404})
  global.window={alert(message){logoAlert=message}}
  global.document={createElement:()=>({click(){saleDownload=true},remove(){}}),body:{appendChild(){}}}
  URL.createObjectURL=()=>'blob:pdf-venda-teste'
  // Deixar o timer do fetch funcionar; não aguardar o timer de limpeza do download.
  global.setTimeout=(fn,delay)=>delay===60000?1:prevTimer(fn,delay)
  await downloadDirectSalePdf(27)
  assert.ok(saleDownload);assert.match(logoAlert,/logo da empresa não pôde ser carregada/)
 }finally{global.window=prevWindow;global.document=prevDocument;global.fetch=prevFetch;global.setTimeout=prevTimer;URL.createObjectURL=prevCreate;mockCompany.logo_url=null}
 mockSale={...saleFixture,empresa_id:2}
 await assert.rejects(prepareSavedSalePdf(27,'direct'),/Empresa ativa diferente/)
 queryFailure=true
 await assert.rejects(loadBudgetPdfContext(direct,'direct'),/carregar os dados/)
 queryFailure=false
 activeCompanyId=0
 await assert.rejects(loadBudgetPdfContext(direct,'direct'),/Empresa local/)
 activeCompanyId=1
 authModule.setAuthEnabled(true)
 const dialog=fs.readFileSync(path.join(__dirname,'../src/components/BudgetPreviewDialog.tsx'),'utf8')
 assert.match(dialog,/await prepareSavedBudgetPdf\(id, mode\)/)
 assert.ok(dialog.indexOf('await prepareSavedBudgetPdf(id, mode)') < dialog.indexOf('setPdfPreview({'))
 assert.match(dialog,/if \(!pdfPreview\) return/)
 assert.match(dialog,/downloadBudgetPdf\(pdfPreview.blob, pdfPreview.filename\)/)
 assert.match(dialog,/onClick=\{\(\) => void downloadPreview\(\)\}/)
 assert.match(dialog,/iframe src=\{previewUrl\}/)
 assert.ok(dialog.includes('Baixar PDF'))
 assert.match(dialog,/generating\.current/);assert.match(dialog,/Gerando PDF/)
 for(const label of ['PDF Revenda','PDF Interno Smart-tec','PDF Cliente Final'])assert.ok(dialog.includes(label),label)
 assert.ok(!dialog.includes('PDF interno da Revenda'))
 delete global.__budgetPdfMocks

 let clicked=false,removed=false,appended=false,revoked=false,revoke
 const originalDocument=global.document,originalTimeout=global.setTimeout,originalCreate=URL.createObjectURL,originalRevoke=URL.revokeObjectURL
 const link={href:'',download:'',click(){clicked=true},remove(){removed=true}}
 try{
  global.document={createElement:()=>link,body:{appendChild(){appended=true}}}
  URL.createObjectURL=()=> 'blob:budget-test';URL.revokeObjectURL=url=>{assert.equal(url,'blob:budget-test');revoked=true}
  global.setTimeout=callback=>{revoke=callback;return 1}
  downloadBudgetPdf(new Blob(['test'],{type:'application/pdf'}),'Orcamento-1004.pdf')
  assert.ok(clicked&&removed&&appended);assert.equal(link.download,'Orcamento-1004.pdf');assert.equal(link.href,'blob:budget-test');assert.equal(revoked,false);revoke();assert.equal(revoked,true)
 }finally{global.document=originalDocument;global.setTimeout=originalTimeout;URL.createObjectURL=originalCreate;URL.revokeObjectURL=originalRevoke}
 assert.equal(JSON.stringify(budget),frozen)
 console.log('PDF orçamento: 3 destinos separados e fluxo direto; preços finais, repasses, sigilo no DTO/renderização, erros e PDFs A4 aprovados.')
})().catch(error=>{console.error(error);process.exitCode=1})
