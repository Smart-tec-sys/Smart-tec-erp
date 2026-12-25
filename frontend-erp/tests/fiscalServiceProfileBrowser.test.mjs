// Cadastro real + busca oficial simulada, sem API externa ou alteração em ambiente real.
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { join, basename } from 'node:path'
import { createRequire } from 'node:module'
import { createServer } from 'vite'
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.FISCAL_PLAYWRIGHT_MODULE || 'playwright')
const dir = await mkdtemp(join(process.cwd(), 'nfse-profile-smoke-'))
const origin = 'http://127.0.0.1:4178'
process.env.VITE_API_URL = origin + '/mock'
process.env.VITE_AUTH_MODE = 'dev'
const service = {id:1,empresa_id:1,codigo:'TESTE',descricao:'Serviço de ensaio',categoria:'Manutenção',unidade:'UN',tipo_calculo:'POR_UNIDADE',custo:5,preco_venda:10,comissao:null,observacoes:null,situacao:'ATIVO',faixas_altura:[]}
const empty = {empresa_id:1,servico_id:1,descricao_servico:service.descricao,estado:'NAO_CONFIGURADO',codigo_tributacao_nacional:null,descricao_tributacao:null,codigo_nbs:null,versao_catalogo:'1.01-20260122',referencia:'a'.repeat(64)}
let server,browser
try {
  await writeFile(join(dir,'index.html'), '<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module" src="./app.tsx"></script></html>')
  await writeFile(join(dir,'app.tsx'), "import React from 'react'; import {createRoot} from 'react-dom/client'; import {ServicosPage} from '../src/pages/ServicosPage'; import '../src/theme/tokens.css'; import '../src/styles.css'; createRoot(document.getElementById('root')!).render(<ServicosPage/>);")
  server=await createServer({server:{host:'127.0.0.1',port:4178,strictPort:true,hmr:false}})
  await server.listen()
  browser=await chromium.launch({headless:true,...(process.env.FISCAL_CHROMIUM_EXECUTABLE?{executablePath:process.env.FISCAL_CHROMIUM_EXECUTABLE}:{})})
  for(const [width,height] of [[1280,900],[390,844]]){
    const page=await browser.newPage({viewport:{width,height},isMobile:width<500,hasTouch:width<500})
    let profile={...empty}, saves=0
    const errors=[],unexpected=[]
    page.on('pageerror',e=>errors.push(e.message))
    await page.route('**/*',async route=>{
      const req=route.request(),url=new URL(req.url())
      if(url.origin==='https://fonts.googleapis.com'&&req.resourceType()==='stylesheet')return route.fulfill({contentType:'text/css',body:''})
      if(url.origin!==origin){unexpected.push(url.origin);return route.abort()}
      if(!url.pathname.startsWith('/mock/'))return route.continue()
      if(url.pathname==='/mock/servicos/' && req.method()==='GET')return route.fulfill({json:[service]})
      if(url.pathname==='/mock/fiscal/nfse/catalogo' && req.method()==='GET'){
        assert.equal(url.searchParams.get('busca'),'010101')
        return route.fulfill({json:{versao:'1.01-20260122',fonte:'https://www.gov.br/nfse',total:1,resultados:[{codigo:'010101',descricao:'Análise e desenvolvimento de sistemas.'}]}})
      }
      if(url.pathname==='/mock/fiscal/nfse/servicos/1'){
        if(req.method()==='GET')return route.fulfill({json:profile})
        if(req.method()==='PUT'){
          assert.deepEqual(req.postDataJSON(),{referencia:profile.referencia,codigo_tributacao_nacional:'010101',codigo_nbs:null,confirmacao_responsavel:true})
          saves++
          profile={...profile,estado:'CONFIRMADO',codigo_tributacao_nacional:'010101',descricao_tributacao:'Análise e desenvolvimento de sistemas.',referencia:'b'.repeat(64)}
          return route.fulfill({json:profile})
        }
      }
      unexpected.push(req.method()+' '+url.pathname);return route.fulfill({status:404})
    })
    try{
      await page.goto(origin+'/'+basename(dir)+'/')
      await page.getByRole('button',{name:'Dados fiscais de Serviço de ensaio'}).click()
      const dialog=page.getByRole('dialog',{name:'Dados fiscais do serviço'})
      await dialog.getByText('Classificação ainda não configurada').waitFor()
      const save=dialog.getByRole('button',{name:'Salvar classificação'})
      assert.equal(await save.isDisabled(),true)
      await dialog.getByLabel('Buscar tributação nacional').fill('010101')
      await dialog.getByRole('button',{name:'Buscar na tabela oficial'}).click()
      await dialog.getByRole('button',{name:'010101 · Análise e desenvolvimento de sistemas.'}).click()
      assert.equal(await dialog.getByLabel('Código selecionado').inputValue(),'010101')
      assert.equal(await save.isDisabled(),true)
      await dialog.getByRole('checkbox').check()
      await save.click()
      await dialog.getByText('Classificação fiscal salva.',{exact:false}).waitFor()
      const layout=await dialog.evaluate(el=>({dialog:el.clientWidth,scroll:el.scrollWidth,page:document.documentElement.clientWidth,rect:el.getBoundingClientRect().width}))
      assert(layout.scroll<=layout.dialog+2,JSON.stringify(layout))
      assert(layout.rect<=layout.page+2,JSON.stringify(layout))
      await dialog.getByRole('button',{name:'Fechar',exact:true}).last().click()
      await page.getByRole('button',{name:'Dados fiscais de Serviço de ensaio'}).click()
      await dialog.getByText('Classificação confirmada no cadastro').waitFor()
      assert.equal(await dialog.getByLabel('Código selecionado').inputValue(),'010101')
      assert.equal(saves,1);assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[])
      console.log(width+': busca, confirmação, gravação e reabertura verificadas')
    }finally{await page.close()}
  }
}finally{await browser?.close();await server?.close();await rm(dir,{recursive:true,force:true})}
