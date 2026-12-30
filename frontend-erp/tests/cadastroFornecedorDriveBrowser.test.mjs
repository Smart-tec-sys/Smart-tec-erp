// Ensaio Chromium: formulário e orçamento reais; todos os endpoints são simulados.
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { join, basename } from 'node:path'
import { createRequire } from 'node:module'
import { createServer } from 'vite'
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.FISCAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = 'http://127.0.0.1:4188'
process.env.VITE_API_URL = origin + '/mock'
process.env.VITE_AUTH_MODE = 'dev'
const dir = await mkdtemp(join(process.cwd(), 'cadastro-drive-smoke-'))
let server, browser
const fixture = (id, fornecedor, acionamento, preco) => ({
  id, nome:'Rolô Screen 3% Elegance', situacao:'Ativo', tipo_produto:'Produto Final', modelo_tecnico:'ROLO', codigo_fornecedor:'001',
  oferta_fornecedor:{ modalidade:'FORNECEDOR_SOB_MEDIDA', unidade:'M2', fornecedor_id:fornecedor==='Revenda A'?1:2,
    fornecedor_nome:fornecedor, tabela_id:'2027', condicao:'A_VISTA', preco_bruto:String(preco), custo_liquido:String(preco),
    acionamento, area_minima_m2:1, cores:[] }
})
const catalog = [fixture(1,'Revenda A','MANUAL',85), fixture(2,'Revenda A','MOTORIZADA',180), fixture(3,'Revenda B','MANUAL',92)]
try {
  await writeFile(join(dir,'index.html'), '<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module" src="./app.tsx"></script></html>')
  await writeFile(join(dir,'app.tsx'), `
import React,{useState} from 'react'; import {createRoot} from 'react-dom/client';
import {SupplierProductForm} from '../src/components/SupplierProductForm';
import {BudgetProductRow} from '../src/components/BudgetProductRow';
import {emptyProduct} from '../src/types/budget'; import '../src/styles.css';
const catalog = ${JSON.stringify(catalog)};
function App(){const [p,setP]=useState(emptyProduct(1));const [saved,setSaved]=useState(false);
return <main style={{padding:10}}><section aria-label="Cadastro">{!saved?<SupplierProductForm modalidade="FORNECEDOR_SOB_MEDIDA" onCancel={()=>{}} onSaved={()=>setSaved(true)} onBusy={()=>{}}/>:<p>Produto gravado no ensaio</p>}</section>
<BudgetProductRow product={p} catalog={catalog} commercialType="Varejo" onChange={setP} onRemove={()=>{}} onRomana={()=>{}} onRomanaTeto={()=>{}} onRolo={()=>{}} onDoubleVision={()=>{}} onCurtain={()=>{}} />
<output data-testid="state">{JSON.stringify(p)}</output></main>};createRoot(document.getElementById('root')!).render(<App/>);`)
  server=await createServer({server:{host:'127.0.0.1',port:4188,strictPort:true,hmr:false}})
  await server.listen()
  browser=await chromium.launch({headless:true,...(process.env.FISCAL_CHROMIUM_EXECUTABLE?{executablePath:process.env.FISCAL_CHROMIUM_EXECUTABLE}:{})})
  for(const width of [1280,390]){
    const page=await browser.newPage({viewport:{width,height:900}})
    const errors=[],unexpected=[],writes=[]
    page.on('pageerror',e=>errors.push(e.message))
    await page.route('**/*',async route=>{
      const req=route.request(),url=new URL(req.url())
      if(url.origin==='https://fonts.googleapis.com')return route.fulfill({contentType:'text/css',body:''})
      if(url.origin!==origin){unexpected.push(url.origin);return route.abort()}
      if(!url.pathname.startsWith('/mock/'))return route.continue()
      if(url.pathname==='/mock/fornecedores/'&&req.method()==='GET')return route.fulfill({json:[{id:1,nome:'Revenda A',situacao:'Ativo'}]})
      if(url.pathname==='/mock/produtos/fornecedor'&&req.method()==='POST'){
        writes.push(req.postDataJSON());return route.fulfill({json:catalog[1]})
      }
      unexpected.push(url.pathname);return route.fulfill({status:404})
    })
    try{
      await page.goto(origin+'/'+basename(dir)+'/')
      const form=page.getByRole('region',{name:'Cadastro'})
      await form.getByLabel('Fornecedor',{exact:true}).selectOption('1')
      await form.getByLabel('Nome comercial na tabela').fill('Rolô Screen')
      await form.getByLabel('Tabela do fornecedor',{exact:true}).fill('2027')
      await form.getByLabel('Código na tabela (SKU)').fill('001')
      await form.getByLabel('Acionamento',{exact:true}).selectOption('MOTORIZADA')
      await form.getByLabel('Preço bruto da tabela (R$ / m²)',{exact:true}).fill('180')
      await form.getByLabel('Área mínima da tabela por peça (m²)').fill('1')
      await form.getByRole('button',{name:'Salvar produto'}).click()
      await form.getByText('Produto gravado no ensaio').waitFor()
      assert.equal(writes.length,1)
      assert.equal(writes[0].acionamento,'MOTORIZADA')
      assert.equal(writes[0].preco,'180')

      const search=page.getByPlaceholder('Ex.: rolo bk denver')
      await search.fill('Rolô Screen 3%')
      await page.getByRole('button',{name:/MOTORIZADA.*Revenda A/i}).click()
      await page.getByLabel('Largura',{exact:true}).fill('1')
      await page.getByLabel('Altura',{exact:true}).fill('2')
      let state=JSON.parse(await page.getByTestId('state').innerText())
      assert.equal(state.productId,2);assert.equal(state.acionamento,'motorizado');assert.equal(state.price,360)
      assert.equal(await page.getByText('Simulação técnica',{exact:true}).count(),0)
      assert.match(await page.locator('.product-subtotal').innerText(),/720,00/)
      await search.fill('Rolô Screen 3%')
      await page.getByRole('button',{name:/MANUAL.*Revenda A/i}).click()
      state=JSON.parse(await page.getByTestId('state').innerText())
      assert.equal(state.productId,1);assert.equal(state.acionamento,'manual');assert.equal(state.price,170)
      assert.match(await page.locator('.product-subtotal').innerText(),/340,00/)
      assert.equal(await page.getByText('Simulação técnica',{exact:true}).count(),0)
      assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[])
      console.log('Cadastro e orçamento de fornecedor, manual/motorizada, sem simulação industrial:',width,'px OK')
    } finally {await page.close()}
  }
} finally {await browser?.close();await server?.close();await rm(dir,{recursive:true,force:true})}
