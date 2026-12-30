// Chromium: editor real compartilhado, sem rede fiscal, banco ou login.
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { join, basename } from 'node:path'
import { createRequire } from 'node:module'
import { createServer } from 'vite'
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.FISCAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = 'http://127.0.0.1:4189'
process.env.VITE_API_URL = origin + '/mock'
process.env.VITE_AUTH_MODE = 'dev'
const dir = await mkdtemp(join(process.cwd(), 'rolo-distribuicao-smoke-'))
let browser,server
try {
  await writeFile(join(dir,'index.html'), '<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module" src="./app.tsx"></script></html>')
  await writeFile(join(dir,'app.tsx'), `
import React,{useState} from 'react'; import {createRoot} from 'react-dom/client';
import {BudgetProductRow} from '../src/components/BudgetProductRow';
import {emptyProduct} from '../src/types/budget';
import {individualizarRolo} from '../src/utils/roloInstallation';
import '../src/styles.css';
const drive=new URLSearchParams(location.search).get('drive')==='manual'?'MANUAL':'MOTORIZADA';
const produto={id:1,nome:'Rolô Screen 3% Elegance',situacao:'Ativo',tipo_produto:'Produto Final',modelo_tecnico:'ROLO',oferta_fornecedor:{modalidade:'FORNECEDOR_SOB_MEDIDA',unidade:'M2',fornecedor_id:1,fornecedor_nome:'Revenda A',tabela_id:'2027',condicao:'A_VISTA',preco_bruto:'180',custo_liquido:'180',acionamento:drive,area_minima_m2:1,cores:[]}};
function App(){
 const [rows,setRows]=useState([{...emptyProduct(1),productId:1,product:produto.nome,color:'BRANCO',width:'1,787',height:'2,35',quantity:3,unit:'M²',price:360,instalacaoRolo:{tipo:'TRANSPASSADA',largura_vao_m:'5,22',transpasse_cm:'7'}}]);
 return <main className="budget-edit-page" style={{padding:10}}>{rows.map(p=><BudgetProductRow key={p.id} product={p} catalog={[produto]} commercialType="Varejo" compactMotorHelp onChange={n=>setRows(old=>old.map(r=>r.id===n.id?n:r))} onRemove={()=>{}} onRomana={()=>{}} onRomanaTeto={()=>{}} onRolo={()=>{}} onDoubleVision={()=>{}} onCurtain={()=>{}} onIndividualizar={pieces=>setRows(old=>individualizarRolo(old,p.id,pieces,'2add7229-925b-4761-a075-02bd01846350'))}/>)}
 <output data-testid="state">{JSON.stringify(rows)}</output></main>};
createRoot(document.getElementById('root')!).render(<App/>);`)
  server=await createServer({server:{host:'127.0.0.1',port:4189,strictPort:true,hmr:false}})
  await server.listen()
  browser=await chromium.launch({headless:true,...(process.env.FISCAL_CHROMIUM_EXECUTABLE?{executablePath:process.env.FISCAL_CHROMIUM_EXECUTABLE}:{})})
  for(const [width,drive] of [[1280,'manual'],[390,'motorizado']]) {
    const page=await browser.newPage({viewport:{width,height:900}})
    const errors=[],unexpected=[]
    page.on('pageerror',e=>errors.push(e.message))
    await page.route('**/*',route=>{
      const url=new URL(route.request().url())
      if(url.origin==='https://fonts.googleapis.com')return route.fulfill({contentType:'text/css',body:''})
      if(url.origin===origin&&!url.pathname.startsWith('/mock/'))return route.continue()
      unexpected.push(url.pathname);return route.abort()
    })
    try {
      await page.goto(origin+'/'+basename(dir)+'/?drive='+drive)
      await page.getByRole('button',{name:'Ajustar peças individualmente'}).click()
      const w=i=>page.getByLabel('Largura peça '+i,{exact:true})
      const h=i=>page.getByLabel('Altura peça '+i,{exact:true})
      const apply=page.getByRole('button',{name:'Aplicar medidas'})
      const auto=page.getByLabel('Distribuir automaticamente a largura restante')
      assert.equal(await w(1).inputValue(),'1,785')
      await w(1).fill('0,72')
      assert.equal(await w(2).inputValue(),'2,32')
      assert.equal(await w(3).inputValue(),'2,32')
      await w(2).fill('2,30')
      assert.equal(await w(3).inputValue(),'2,34')
      await h(1).fill('1,8745')
      await h(2).click()
      assert.equal(await h(1).inputValue(),'1,875')
      assert.equal(await h(2).inputValue(),'2,35')
      await w(1).fill('5,35')
      assert.ok(await apply.isDisabled())
      await w(1).fill('0,72')
      assert.ok(await apply.isEnabled())
      await auto.uncheck()
      await w(1).fill('0,80')
      assert.equal(await w(3).inputValue(),'2,34')
      assert.ok(await apply.isEnabled())
      await auto.check()
      assert.equal(await w(3).inputValue(),'2,26')
      await page.getByRole('button',{name:'Redistribuir todas'}).click()
      assert.equal(await w(1).inputValue(),'1,785')
      await w(1).fill('0,72')
      await w(2).fill('2,30')
      await apply.click()
      const rows=JSON.parse(await page.getByTestId('state').innerText())
      assert.deepEqual(rows.map(p=>[p.width,p.height,p.quantity,p.acionamento]),[
        ['0,72','1,875',1,drive],['2,30','2,35',1,drive],['2,34','2,35',1,drive]])
      assert.ok(rows.every(p=>p.instalacaoRolo.modo==='INDIVIDUAL'&&!p.pecasRoloDraft))
      assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[])
      console.log('Redistribuição, arredondamento, modo livre e aplicação:',width,'px',drive,'OK')
    } finally {await page.close()}
  }
} finally {await browser?.close();await server?.close();await rm(dir,{recursive:true,force:true})}
