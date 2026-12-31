// Componente real de edição comercial, APIs simuladas, sem venda real.
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { join, basename } from 'node:path'
import { createRequire } from 'node:module'
import { createServer } from 'vite'
const require=createRequire(import.meta.url)
const {chromium}=require(process.env.FISCAL_PLAYWRIGHT_MODULE||'playwright')
const origin='http://127.0.0.1:4192'
process.env.VITE_API_URL=origin+'/mock'
process.env.VITE_AUTH_MODE='dev'
const dir=await mkdtemp(join(process.cwd(),'sale-edit-smoke-'))
const sale={id:35,empresa_id:1,numero:'VEN-000035',orcamento_id:1049,status:'ABERTO',cliente_id:4,perfil_comercial:'CONSUMIDOR_FINAL',data_venda:'2026-12-31',prazo_entrega:'2027-01-15',total:'7454.71',desconto:'0',total_final:'7454.71',total_cliente_final:'7454.71',atualizado_em:'2026-12-31T09:00:00',
 pagamento_modalidade:'PARCELADO',pagamento_numero_parcelas:3,pagamento_intervalo_dias:30,pagamento_primeiro_vencimento:'2026-12-31',
 pagamento_parcelas:[2484.9,2484.9,2484.91].map((v,i)=>({numero:i+1,tipo:'PARCELA',valor:v,vencimento:['2026-12-31','2027-01-30','2027-03-01'][i],forma_pagamento_id:2,forma_pagamento_nome:'Cartão crédito'})),
 itens:[{id:101,tipo_item:'PRODUTO',produto_id:10,servico_id:null,descricao:'Rolô Screen',quantidade:'1',largura:'2',altura:'2',area:'4',unidade:'UN',preco_unitario:'7000',desconto:'0',subtotal:'7000',cor:'BRANCO',acionamento:'manual',dados_tecnicos:{}},{id:102,tipo_item:'SERVICO',produto_id:null,servico_id:null,descricao:'Instalação',quantidade:'1',largura:'0',altura:'0',area:'0',unidade:'UN',preco_unitario:'454.71',desconto:'0',subtotal:'454.71',dados_tecnicos:{}}]}
let server,browser
try {
 await writeFile(join(dir,'index.html'),'<div id="root"></div><script type="module" src="./app.tsx"></script>')
 await writeFile(join(dir,'app.tsx'),`import React,{useState} from 'react';import{createRoot}from'react-dom/client';import{NewBudgetPage}from'../src/pages/NewBudgetPage';function App(){const [saved,setSaved]=useState('');return <><NewBudgetPage saleId={35} onBack={()=>{}} onSaved={(id,mode)=>setSaved(id+':'+mode)}/><output data-testid="saved">{saved}</output></>};createRoot(document.getElementById('root')).render(<App/>);`)
 server=await createServer({server:{host:'127.0.0.1',port:4192,strictPort:true,hmr:false}});await server.listen()
 browser=await chromium.launch({headless:true,...(process.env.FISCAL_CHROMIUM_EXECUTABLE?{executablePath:process.env.FISCAL_CHROMIUM_EXECUTABLE}:{}),args:['--no-sandbox']})
 const page=await browser.newPage({viewport:{width:1280,height:900}})
 let put;const errors=[]
 page.on('pageerror',error=>errors.push(error.message))
 await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url())
  if(url.origin!==origin)return route.abort()
  if(!url.pathname.startsWith('/mock/'))return route.continue()
  if(url.pathname==='/mock/pedidos/35'){
   if(req.method()==='PUT'){put=req.postDataJSON();return route.fulfill({json:sale})}
   return route.fulfill({json:sale})
  }
  if(url.pathname==='/mock/financeiro/formas-pagamento')return route.fulfill({json:[{id:1,nome:'PIX',ativo:true,disponivel_para:'AMBOS'},{id:2,nome:'Cartão crédito',ativo:true,disponivel_para:'RECEBER'}]})
  if(url.pathname==='/mock/empresa/atual')return route.fulfill({json:{id:1,nome:'Empresa de teste',perfil_publico:{}}})
  if(url.pathname==='/mock/clientes/')return route.fulfill({json:[{id:4,nome:'Cliente de teste',tipo:'Pessoa Física',cpf:'00000000000'}]})
  if(url.pathname==='/mock/produtos/')return route.fulfill({json:[{id:10,nome:'Rolô Screen',situacao:'ATIVO',modelo_tecnico:'ROLO',unidade_venda:'UN'}]})
  if(req.method()==='GET')return route.fulfill({json:[]})
  errors.push(req.method()+' '+url.pathname);return route.fulfill({status:404})
 })
 await page.goto(origin+'/'+basename(dir)+'/')
 await page.getByLabel('Condição',{exact:true}).waitFor()
 await page.waitForFunction(()=>document.querySelector('.payment-plan select')?.value==='PARCELADO')
 await page.getByLabel('Condição',{exact:true}).selectOption('ENTRADA_SALDO')
 await page.getByLabel('Forma da entrada').selectOption('1')
 await page.getByLabel('Forma do saldo').selectOption('2')
 await page.getByLabel('Vencimento do saldo (entrega)').fill('2027-01-15')
 await page.getByRole('button',{name:'Gerar parcelas'}).click()
 await page.getByRole('button',{name:'Salvar venda',exact:true}).click()
 try{await page.waitForFunction(()=>document.querySelector('[data-testid="saved"]')?.textContent==='35:updated',null,{timeout:7000})}
 catch(e){console.log(await page.getByRole('alert').allTextContents(),errors);throw e}
 assert.equal(put.pagamento_modalidade,'ENTRADA_SALDO')
 assert.deepEqual(put.pagamento_parcelas,[{numero:1,tipo:'ENTRADA',valor:3727.35,vencimento:'2026-12-31',forma_pagamento_id:1},{numero:2,tipo:'SALDO',valor:3727.36,vencimento:'2027-01-15',forma_pagamento_id:2}])
 assert.deepEqual(put.itens.map(i=>[i.id,i.recalcular]),[[101,false],[102,false]])
 assert.equal(put.atualizado_em_esperado,sale.atualizado_em)
 assert.deepEqual(errors,[])
 console.log('Edição completa: PIX + saldo cartão, total e itens históricos, PUT sem recriar venda: OK')
}finally{await browser?.close();await server?.close();await rm(dir,{recursive:true,force:true})}
