// Tela real de configuração por competência; sem rede fiscal ou banco real.
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { join, basename } from 'node:path'
import { createRequire } from 'node:module'
import { createServer } from 'vite'
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.FISCAL_PLAYWRIGHT_MODULE || 'playwright')
const dir = await mkdtemp(join(process.cwd(), 'nfse-parametros-smoke-'))
const origin = 'http://127.0.0.1:4179'
process.env.VITE_API_URL = origin + '/mock'
process.env.VITE_AUTH_MODE = 'dev'
let server,browser
try{
  await writeFile(join(dir,'index.html'),'<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module" src="./app.tsx"></script></html>')
  await writeFile(join(dir,'app.tsx'),"import React from 'react'; import {createRoot} from 'react-dom/client'; import {FiscalNfsePage} from '../src/pages/FiscalNfsePage'; import '../src/theme/tokens.css'; import '../src/styles.css'; createRoot(document.getElementById('root')!).render(<FiscalNfsePage companyId={1} canEdit={!location.search.includes('readonly')}/>);")
  server=await createServer({server:{host:'127.0.0.1',port:4179,strictPort:true,hmr:false}})
  await server.listen()
  browser=await chromium.launch({headless:true,...(process.env.FISCAL_CHROMIUM_EXECUTABLE?{executablePath:process.env.FISCAL_CHROMIUM_EXECUTABLE}:{})})
  for(const [width,height,allowed] of [[1280,900,true],[390,844,true],[390,844,false]]){
    const page=await browser.newPage({viewport:{width,height},isMobile:width<500,hasTouch:width<500})
    let params={empresa_id:1,regime_tributario:'SIMPLES_NACIONAL',referencia:'a'.repeat(64),periodos:[],emissao_habilitada:false}
    let puts=0
    const unexpected=[],errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    await page.route('**/*',async route=>{
      const req=route.request(),url=new URL(req.url())
      if(url.origin==='https://fonts.googleapis.com'&&req.resourceType()==='stylesheet')return route.fulfill({contentType:'text/css',body:''})
      if(url.origin!==origin){unexpected.push(url.origin);return route.abort()}
      if(!url.pathname.startsWith('/mock/'))return route.continue()
      if(url.pathname==='/mock/fiscal/nfse/parametros'){
        if(req.method()==='GET')return route.fulfill({json:params})
        assert.equal(req.method(),'PUT')
        assert.deepEqual(req.postDataJSON(),{referencia:params.referencia,competencia:'2026-12',percentual_total_tributos_sn:'8.50',confirmacao_responsavel:true})
        puts++; params={...params,referencia:'b'.repeat(64),periodos:[{competencia:'2026-12',estado:'CONFIRMADO',regime_tributario:'SIMPLES_NACIONAL',percentual_total_tributos_sn:'8.50'}]}
        return route.fulfill({json:params})
      }
      unexpected.push(req.method()+' '+url.pathname);return route.fulfill({status:404})
    })
    try{
      await page.goto(origin+'/'+basename(dir)+'/'+(allowed?'':'?readonly'))
      await page.getByText('Competência ainda não configurada.').waitFor()
      await page.getByLabel('Competência',{exact:true}).fill('2026-12')
      if(allowed){
        const save=page.getByRole('button',{name:'Salvar parâmetros'})
        assert(await save.isDisabled())
        await page.getByLabel('Estimativa aproximada dos tributos do Simples (%)').fill('8,50')
        await page.getByRole('checkbox').check()
        await save.click()
        await page.getByText('Parâmetros salvos para esta competência.',{exact:false}).waitFor()
        await page.getByText('Parâmetros confirmados nesta competência.').waitFor()
        await page.reload()
        await page.getByLabel('Competência',{exact:true}).fill('2026-12')
        await page.getByText('Parâmetros confirmados nesta competência.').waitFor()
        assert.equal(await page.getByLabel('Estimativa aproximada dos tributos do Simples (%)').inputValue(),'8,50')
        assert.equal(puts,1)
      }else{
        assert.equal(await page.getByRole('button',{name:'Salvar parâmetros'}).count(),0)
        assert.equal(puts,0)
      }
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+2))
      assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[])
      console.log(width+' '+(allowed?'admin':'leitura')+': competência, confirmação e isolamento da gravação verificados')
    }finally{await page.close()}
  }
}finally{await browser?.close();await server?.close();await rm(dir,{recursive:true,force:true})}
