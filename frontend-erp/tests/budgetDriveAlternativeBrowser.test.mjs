// Fluxo de PDFs independentes com catálogo simulado, sem banco real.
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { join, basename } from 'node:path'
import { createRequire } from 'node:module'
import { createServer } from 'vite'
const require=createRequire(import.meta.url)
const {chromium}=require(process.env.FISCAL_PLAYWRIGHT_MODULE||'playwright')
const origin='http://127.0.0.1:4190'
process.env.VITE_API_URL=origin+'/mock'
process.env.VITE_AUTH_MODE='dev'
const dir=await mkdtemp(join(process.cwd(),'drive-pdf-smoke-'))
let server,browser
const catalog=['MANUAL','MOTORIZADA'].map((acionamento,i)=>({id:i+1,nome:'Rolô Screen '+acionamento,situacao:'ATIVO',modelo_tecnico:'ROLO',oferta_fornecedor:{fornecedor_id:1,tabela_id:'V1',modalidade:'FORNECEDOR_SOB_MEDIDA',unidade:'M2',acionamento,cores:['BRANCO'],fornecedor_nome:'Fornecedor'}}))
const services=[{id:1,descricao:'PERSIANA ROLÔ',categoria:'INSTALAÇÃO',codigo:'01',unidade:'UN',tipo_calculo:'POR_UNIDADE',preco_venda:50,situacao:'ATIVO'},{id:2,descricao:'INSTALAÇÃO DE PERSIANAS MOTORIZADAS',categoria:'INSTALAÇÃO',codigo:'02',unidade:'UN',tipo_calculo:'POR_UNIDADE',preco_venda:170,situacao:'ATIVO'}]
try{
 await writeFile(join(dir,'index.html'),'<div id="root"></div><script type="module" src="./app.tsx"></script>')
 await writeFile(join(dir,'app.tsx'),`
import React,{useState} from 'react';import{createRoot}from'react-dom/client';import{BudgetDriveAlternativePanel}from'../src/components/BudgetDriveAlternativePanel';
const manual=new URLSearchParams(location.search).get('manual')==='1';
const budget={id:1048,numero:'1048',status:'EM_ABERTO',parceiro_id:null,itens:[{id:10,tipo_item:'PRODUTO',produto_id:manual?1:2,descricao:'Rolô Screen',acionamento:manual?'manual':'motorizado',quantidade:4,largura:1,altura:2,cor:'BRANCO'},{id:11,tipo_item:'SERVICO',servico_id:manual?1:2,descricao:manual?'PERSIANA ROLÔ':'INSTALAÇÃO DE PERSIANAS MOTORIZADAS',unidade:'UN',quantidade:4}]};
function App(){const [pdf,setPdf]=useState(null);return <><BudgetDriveAlternativePanel budget={budget} disabled={false} onBudget={()=>{throw Error('Principal alterado')}} onPdf={(mode,alt)=>setPdf({mode,alt})}/><output data-testid="pdf">{JSON.stringify(pdf)}</output></>};createRoot(document.getElementById('root')).render(<App/>);`)
 server=await createServer({server:{host:'127.0.0.1',port:4190,strictPort:true,hmr:false}});await server.listen()
 browser=await chromium.launch({headless:true,...(process.env.FISCAL_CHROMIUM_EXECUTABLE?{executablePath:process.env.FISCAL_CHROMIUM_EXECUTABLE}:{})})
 for(const manual of [false,true]){
  const page=await browser.newPage({viewport:{width:manual?390:1280,height:800}})
  const writes=[],errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url())
   if(url.origin!==origin)return route.abort()
   if(!url.pathname.startsWith('/mock/'))return route.continue()
   if(url.pathname==='/mock/produtos/')return route.fulfill({json:catalog})
   if(/^\/mock\/produtos\/[12]$/.test(url.pathname))return route.fulfill({json:catalog[Number(url.pathname.at(-1))-1]})
   if(url.pathname==='/mock/servicos/')return route.fulfill({json:services})
   if(url.pathname==='/mock/orcamentos/1048/alternativa-acionamento'){
    if(req.method()==='GET')return route.fulfill({json:null})
    const input=req.postDataJSON();writes.push(input)
    return route.fulfill({json:{revisao:'teste',vigente:true,editavel:true,acionamento:input.acionamento,proposta:{id:1048,total_cliente_final:1000}}})
   }
   errors.push(url.pathname);return route.fulfill({status:404})
  })
  try{
   await page.goto(origin+'/'+basename(dir)+'/?manual='+(manual?'1':'0'))
   await page.getByRole('button',{name:manual?'PDF Rolô Motorizada':'PDF Rolô Manual',exact:true}).click()
   await page.waitForFunction(()=>document.querySelector('[data-testid="pdf"]')?.textContent!=='null')
   assert.deepEqual(writes,[{acionamento:manual?'motorizado':'manual',itens:[{item_id:10,produto_id:manual?2:1}],servicos:[{item_id:11,servico_id:manual?2:1}]}])
   assert.equal(JSON.parse(await page.getByTestId('pdf').innerText()).alt.acionamento,manual?'motorizado':'manual')
   assert.deepEqual(errors,[])
   console.log('PDF alternativo em um clique, instalação correspondente:',manual?'motorizada':'manual','OK')
  }finally{await page.close()}
 }
}finally{await browser?.close();await server?.close();await rm(dir,{recursive:true,force:true})}
