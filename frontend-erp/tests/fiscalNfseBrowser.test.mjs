// Modal real em desktop/móvel; API de ensaio local e nenhuma emissão externa.
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { join, basename } from 'node:path'
import { createRequire } from 'node:module'
import { createServer } from 'vite'
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.FISCAL_PLAYWRIGHT_MODULE || 'playwright')
const dir = await mkdtemp(join(process.cwd(), 'nfse-smoke-'))
const origin = 'http://127.0.0.1:4177'
process.env.VITE_API_URL = origin + '/mock'
process.env.VITE_AUTH_MODE = 'dev'
const path = '/mock/fiscal/vendas/1/nfse/preparacao'
const dpsPath = '/mock/fiscal/vendas/1/nfse/dps-previa'
const localPath = '/mock/fiscal/vendas/1/nfse/dps-local'
const ref = 'a'.repeat(64)
const party = { nome:'Prestador de ensaio', documento:'11222333000181', inscricao_municipal:'12345678',
  logradouro:'Rua Sintética', numero:'1', complemento:null, bairro:'Centro', cidade:'São Paulo', uf:'SP', cep:'01001000', municipio_codigo_ibge:'3550308' }
const data = {
  tipo_documento:'NFSE', ambiente:'DESENVOLVIMENTO', emissao_habilitada:false, persistido:false, transmitido:false,
  preparacao: { empresa_id:1, pedido_id:1, estabelecimento_id:null, numero_venda:'VEN-ENSAIO',
    tipo_documento:'NFSE', modelo:null, ambiente_configurado:null,
    status:'PREPARACAO_CONSULTIVA', persistido:false, autorizado:false, apto_transmissao:false, numero_reservado:null,
    referencia_preparacao:ref, total_comercial_venda:'300.00', total_comercial_itens_selecionados:'100.00',
    total_fiscal_nfe:null, composicao_fiscal:null, itens:[{ item_id:2, tipo_item:'SERVICO', cadastro_id:2,
      descricao:'Manutenção de ensaio', quantidade:'1', unidade:'SERVICO', preco_unitario:'100.00', desconto:'0.00', subtotal_comercial:'100.00' }],
    itens_fora_escopo:[1], itens_fora_escopo_detalhes:[], pendencias:[], limites:[] },
  prestador:party, tomador:{...party,nome:'Cliente de ensaio'}, regime_tributario:'SIMPLES_NACIONAL',
  provedor_alvo:'EMISSOR_NACIONAL', leiaute_alvo:'1.02', pendencias_cadastrais:[], revisao:null, pode_revisar:true,
  classificacao:{estado:'PENDENTE',perfis:[],codigo_tributacao_nacional:null,codigo_nbs:null,descricao_tributacao:null},
  aviso:'Prévia sem valor fiscal. Não gera DPS, XML ou NFS-e.',
}
let server,browser
try {
  await writeFile(join(dir,'index.html'), '<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module" src="./app.tsx"></script></html>')
  await writeFile(join(dir,'app.tsx'), "import React,{useState} from 'react'; import {createRoot} from 'react-dom/client'; import {SaleFiscalDialog} from '../src/components/SaleFiscalDialog'; import '../src/theme/tokens.css'; import '../src/styles.css'; function App(){const [isOpen,setOpen]=useState(true); return isOpen ? <SaleFiscalDialog saleId={1} type='NFSE' onClose={()=>setOpen(false)}/> : <button onClick={()=>setOpen(true)}>Abrir</button>} createRoot(document.getElementById('root')!).render(<App/>);")
  server=await createServer({server:{host:'127.0.0.1',port:4177,strictPort:true,hmr:false}})
  await server.listen()
  browser=await chromium.launch({headless:true,...(process.env.FISCAL_CHROMIUM_EXECUTABLE?{executablePath:process.env.FISCAL_CHROMIUM_EXECUTABLE}:{})})
  for(const [label,width,height,scenario] of [['desktop',1280,900,'ok'],['mobile',390,844,'ok'],['pendencia',390,844,'blocked'],['tenant-incorreto',390,844,'tenant'],['parametro-outra-empresa',390,844,'params-tenant'],['perfil-recuperado',390,844,'profile'],['perfis-divergentes',390,844,'divergent'],['dps-desktop',1280,900,'dps'],['dps-mobile',390,844,'dps'],['reserva-desktop',1280,900,'local'],['reserva-mobile',390,844,'local'],['falha-previa',390,844,'local-preview-fail'],['competencia-alterada',390,844,'local-param-changed'],['reserva-incerta',390,844,'local-reserve-uncertain'],['total-divergente',390,844,'local-total-mismatch'],['sem-parametros',390,844,'local-missing-period'],['iss-retido',390,844,'local-retido']]){
    const page=await browser.newPage({viewport:{width,height},isMobile:width<500,hasTouch:width<500})
    const calls=[],errors=[],unexpected=[]
    const localScenario = scenario.startsWith('local')
    const dpsScenario = scenario==='dps'||localScenario
    const shortcutBlocked = scenario==='local-missing-period'||scenario==='local-retido'
    let localRecord=null
    const classified = {...data,data_venda:'2026-12-24',controle_homologacao:localScenario,pode_reservar_dps_local:localScenario,parametros_nfse:dpsScenario&&scenario!=='local-missing-period'?{empresa_id:1,regime_tributario:'SIMPLES_NACIONAL',referencia:'c'.repeat(64),periodos:[{competencia:'2026-12',estado:'CONFIRMADO',regime_tributario:'SIMPLES_NACIONAL',percentual_total_tributos_sn:'8.50'}],emissao_habilitada:false}:null,classificacao:{estado:'CONFIRMADO',perfis:[],codigo_tributacao_nacional:'010101',codigo_nbs:'101011100',descricao_tributacao:'Classificação de ensaio'}}
    const reviewPayload = {referencia_preparacao:ref,competencia:'2026-12-24',municipio_prestacao:'3550308',codigo_tributacao_nacional:'010101',codigo_tributacao_municipal:null,codigo_nbs:dpsScenario?'101011100':null,discriminacao:'Manutenção de ensaio',retencao_iss:'NAO_RETIDO',confirmacao_mesma_classificacao:true}
    page.on('pageerror',e=>errors.push(e.message))
    await page.route('**/*',async route=>{
      const req=route.request(),url=new URL(req.url())
      if(url.origin==='https://fonts.googleapis.com'&&req.resourceType()==='stylesheet')return route.fulfill({contentType:'text/css',body:''})
      if(url.origin!==origin){unexpected.push(url.origin);return route.abort()}
      if(!url.pathname.startsWith('/mock/'))return route.continue()
      calls.push(req.method()+' '+url.pathname)
      if(dpsScenario&&url.pathname===dpsPath&&req.method()==='POST'){
        assert.deepEqual(req.postDataJSON(),{revisao:reviewPayload,confirmacao_cenario:true})
        if(scenario==='local-preview-fail')return route.fulfill({status:409,json:{detail:'Revisão desatualizada.'}})
        const params = scenario!=='local-param-changed'
        return route.fulfill({json:{empresa_id:1,pedido_id:1,referencia_preparacao:ref,status:'ESTRUTURA_VALIDADA',leiaute:'1.02',ambiente:'DESENVOLVIMENTO',total_servicos:'100.00',xml_sha256:'b'.repeat(64),esquema_validado:true,parametros_recuperados:params,assinatura_laboratorio_verificada:params,pacote_api_laboratorio_validado:params,numero_reservado:null,assinado:false,persistido:false,transmitido:false,apto_transmissao:false,pendencias_fiscais:['Estimativa de tributos pendente.'],aviso:'Estrutura local validada.'}})
      }
      if(localScenario&&url.pathname===localPath){
        if(req.method()==='POST'){
          assert.deepEqual(req.postDataJSON(),{revisao:reviewPayload,confirmacao_cenario:true,confirmacao_reserva_homologacao:true})
          localRecord={empresa_id:1,pedido_id:1,ambiente:'HOMOLOGACAO',status:'PREPARADA_LOCAL',serie:12,numero:'7',total_servicos:'100.00',criado_em:'2026-12-24T12:00:00',assinado:false,transmitido:false,autorizado:false,aviso:'Sem emissão.'}
          if(scenario==='local-reserve-uncertain')return route.fulfill({status:503,json:{detail:'Resposta indisponível.'}})
          if(scenario==='local-total-mismatch')return route.fulfill({json:{...localRecord,total_servicos:'101.00'}})
        }else assert.equal(req.method(),'GET')
        return route.fulfill({json:localRecord})
      }
      if(url.pathname!==path){unexpected.push(url.pathname);return route.fulfill({status:404})}
      if(req.method()==='GET'){
        if(scenario==='blocked')return route.fulfill({json:{...data,pode_revisar:false,pendencias_cadastrais:[{codigo:'SEM_ITENS_COMPATIVEIS',campo:'itens',mensagem:'Não há itens compatíveis.'}],preparacao:{...data.preparacao,itens:[],total_comercial_itens_selecionados:'0.00'}}})
        if(scenario==='params-tenant')return route.fulfill({json:{...classified,parametros_nfse:{empresa_id:2,regime_tributario:'SIMPLES_NACIONAL',referencia:'c'.repeat(64),periodos:[],emissao_habilitada:false}}})
        if(scenario==='tenant')return route.fulfill({json:{...data,preparacao:{...data.preparacao,empresa_id:2}}})
        if(scenario==='profile'||dpsScenario)return route.fulfill({json:{...classified,dps_local:localRecord}})
        if(scenario==='divergent')return route.fulfill({json:{...data,pode_revisar:false,classificacao:{estado:'DIVERGENTE',perfis:[],codigo_tributacao_nacional:null,codigo_nbs:null,descricao_tributacao:null},pendencias_cadastrais:[{codigo:'CLASSIFICACOES_DIVERGENTES',campo:'itens',mensagem:'Separe os serviços antes de continuar.'}]}})
        return route.fulfill({json:data})
      }
      assert.equal(req.method(),'POST')
      const payload=req.postDataJSON()
      assert.deepEqual(payload,reviewPayload)
      return route.fulfill({json:{...(dpsScenario?classified:data),revisao:payload}})
    })
    try{
      await page.goto(origin+'/'+basename(dir)+'/')
      const dialog=page.getByRole('dialog')
      if(scenario==='tenant'||scenario==='params-tenant'){
        await dialog.getByText('Resposta incompatível com a preparação consultiva da NFS-e.').waitFor()
        assert.equal(await dialog.getByRole('button',{name:'Conferir revisão'}).count(),0)
      }else{
        await dialog.getByText('Prestador de ensaio',{exact:true}).waitFor()
        assert.equal(await dialog.getByText('Venda VEN-ENSAIO',{exact:true}).count(),1)
        assert.equal(await dialog.getByRole('button',{name:'Emitir NFS-e',exact:true}).count(),0)
        if(localScenario){
          assert.equal(await dialog.locator('input[name="codigo_tributacao_nacional"]').inputValue(),'010101')
          const dateInput=dialog.locator('input[name="competencia"]')
          assert.equal(await dateInput.inputValue(),'2026-12-24')
          assert.equal(await dialog.locator('input[name="municipio_prestacao"]').inputValue(),'')
          assert.equal(await dialog.locator('select[name="retencao_iss"]').inputValue(),'')
          await dialog.getByText('Data sugerida pela venda.',{exact:false}).waitFor()
          if(scenario!=='local-missing-period'){
            await dialog.getByText('Parâmetros fiscais confirmados · 12/2026',{exact:true}).waitFor()
            await dialog.getByText('Estimativa de tributos do Simples: 8,50%',{exact:false}).waitFor()
            await dateInput.fill('2026-11-30')
            await dialog.getByText('Parâmetros fiscais não confirmados · 11/2026',{exact:true}).waitFor()
            assert.equal(await dialog.getByText('Estimativa de tributos do Simples:',{exact:false}).count(),0)
            await dateInput.fill('2026-12-24')
            await dialog.getByText('Parâmetros fiscais confirmados · 12/2026',{exact:true}).waitFor()
          }
          await dialog.getByRole('button',{name:'Usar São Paulo/SP'}).click()
          await dialog.locator('select[name="retencao_iss"]').selectOption(scenario==='local-retido'?'RETIDO':'NAO_RETIDO')
          const fastButton=dialog.getByRole('button',{name:'Preparar NFS-e de teste',exact:true})
          if(shortcutBlocked){
            assert.equal(await fastButton.count(),0)
            assert.equal(await dialog.getByRole('button',{name:'Conferir revisão',exact:true}).count(),1)
            if(scenario==='local-missing-period')await dialog.getByText('Parâmetros fiscais não confirmados · 12/2026',{exact:true}).waitFor()
          }else{
            await fastButton.waitFor()
            assert.equal(await fastButton.isDisabled(),true)
            assert.equal(await dialog.getByRole('button',{name:'Conferir revisão',exact:true}).count(),0)
            assert.equal(await dialog.getByRole('button',{name:'Validar DPS de teste',exact:true}).count(),0)
            assert.equal(await dialog.getByRole('button',{name:'Reservar DPS local de homologação',exact:true}).count(),0)
            assert.deepEqual(calls,['GET '+path])
            const confirmation=dialog.locator('input[name="confirmacao_preparo"]')
            await confirmation.check()
            assert.equal(await fastButton.isEnabled(),true)
            await dialog.locator('textarea[name="discriminacao"]').fill('Descrição alterada')
            assert.equal(await confirmation.isChecked(),false)
            assert.equal(await fastButton.isDisabled(),true)
            await dialog.locator('textarea[name="discriminacao"]').fill('Manutenção de ensaio')
            await confirmation.check()
            if(scenario==='local'&&process.env.NFSE_SMOKE_SCREENSHOTS) {
              await fastButton.scrollIntoViewIfNeeded()
              await page.screenshot({path:join(process.env.NFSE_SMOKE_SCREENSHOTS,label+'-preparar.png')})
            }
            await fastButton.click()
            if(scenario==='local-preview-fail'||scenario==='local-param-changed'){
              await dialog.getByRole('alert').getByText(scenario==='local-preview-fail'?'Revisão desatualizada.':'Os parâmetros fiscais ou o ensaio da DPS não estão confirmados.',{exact:false}).waitFor()
              assert.equal(await fastButton.isDisabled(),true)
              assert.equal(localRecord,null)
            }else if(scenario==='local-reserve-uncertain'||scenario==='local-total-mismatch'){
              await dialog.getByText('Reabra a venda para consultar o registro local antes de repetir.',{exact:false}).waitFor()
              assert.equal(await fastButton.isDisabled(),true)
              assert.equal(await confirmation.isDisabled(),true)
              await page.reload()
              await dialog.getByText('Número 7 / Série 12').waitFor()
              assert.equal(await fastButton.count(),0)
            }else{
              await dialog.getByText('Número 7 / Série 12').waitFor()
              await dialog.getByText('Preparada localmente. Não assinada, não enviada e sem valor fiscal.',{exact:false}).waitFor()
              await dialog.getByText('Validações e pendências para emitir').click()
              await dialog.getByText('Estimativa de tributos pendente.').waitFor()
              const layout=await dialog.evaluate(el=>({dialog:el.clientWidth,scroll:el.scrollWidth,page:document.documentElement.clientWidth,rect:el.getBoundingClientRect().width}))
              assert(layout.scroll<=layout.dialog+2,JSON.stringify(layout)); assert(layout.rect<=layout.page+2,JSON.stringify(layout))
              await dialog.getByRole('button',{name:'Consultar registro local'}).click()
              await dialog.getByRole('button',{name:'Consultar registro local'}).waitFor()
              assert.equal(await fastButton.count(),0)
              await page.reload()
              await dialog.getByText('Número 7 / Série 12').waitFor()
              assert.equal(await fastButton.count(),0)
              assert.equal(await dialog.getByRole('button',{name:'Emitir NFS-e',exact:true}).count(),0)
            }
          }
        }else if(dpsScenario){
          assert.equal(await dialog.locator('input[name="codigo_tributacao_nacional"]').inputValue(),'010101')
          await dialog.locator('input[name="competencia"]').fill('2026-12-24')
          await dialog.getByRole('button',{name:'Usar São Paulo/SP'}).click()
          await dialog.locator('select[name="retencao_iss"]').selectOption('NAO_RETIDO')
          await dialog.locator('input[name="confirmacao"]').check()
          await dialog.getByRole('button',{name:'Conferir revisão',exact:true}).click()
          const validate=dialog.getByRole('button',{name:'Validar DPS de teste'})
          await validate.waitFor()
          assert.equal(await validate.isDisabled(),true)
          await dialog.getByLabel('O responsável fiscal confirmou', {exact:false}).check()
          await validate.click()
          await dialog.getByText('Estrutura da DPS validada · leiaute 1.02').waitFor()
          await dialog.getByText('Parâmetros da competência recuperados automaticamente.').waitFor()
          await dialog.getByText('Assinatura fictícia e pacote da API verificados em laboratório. Certificado real não utilizado.').waitFor()
          assert.equal(await dialog.getByRole('button',{name:'Emitir NFS-e',exact:true}).count(),0)
          await dialog.getByText('O que falta para emitir').click()
          await dialog.getByText('Estimativa de tributos pendente.').waitFor()
          const layout=await dialog.evaluate(el=>({dialog:el.clientWidth,scroll:el.scrollWidth,page:document.documentElement.clientWidth,rect:el.getBoundingClientRect().width}))
          assert(layout.scroll<=layout.dialog+2,JSON.stringify(layout)); assert(layout.rect<=layout.page+2,JSON.stringify(layout))
          await dialog.locator('textarea[name="discriminacao"]').fill('Descrição alterada')
          assert.equal(await validate.count(),0)
          assert.equal(await dialog.getByText('Estrutura da DPS validada · leiaute 1.02').count(),0)
        }else if(scenario==='profile'){
          assert.equal(await dialog.locator('input[name="codigo_tributacao_nacional"]').inputValue(),'010101')
          assert.equal(await dialog.locator('input[name="codigo_tributacao_nacional"]').getAttribute('readonly'),'')
          assert.equal(await dialog.locator('input[name="codigo_nbs"]').inputValue(),'101011100')
          assert.equal(await dialog.locator('select[name="retencao_iss"]').inputValue(),'')
          assert.equal(await dialog.locator('input[name="competencia"]').inputValue(),'2026-12-24')
          await dialog.getByText('Parâmetros fiscais não confirmados · 12/2026',{exact:true}).waitFor()
          assert.equal(await dialog.getByRole('button',{name:'Conferir revisão',exact:true}).isDisabled(),true)
        }else if(scenario==='divergent'){
          await dialog.getByText('Separe os serviços antes de continuar.').waitFor()
          assert.equal(await dialog.getByRole('button',{name:'Conferir revisão'}).count(),0)
        }else if(scenario==='blocked'){
          await dialog.getByText('Não há itens compatíveis.').waitFor()
          assert.equal(await dialog.getByRole('button',{name:'Conferir revisão'}).count(),0)
        }else{
          await dialog.locator('.sale-fiscal-items').getByText('Manutenção de ensaio',{exact:true}).waitFor()
          assert.equal(await dialog.locator('input[name="codigo_tributacao_nacional"]').inputValue(),'')
          assert.equal(await dialog.locator('input[name="competencia"]').inputValue(),'')
          await dialog.locator('input[name="competencia"]').fill('2026-12-24')
          await dialog.getByRole('button',{name:'Usar São Paulo/SP'}).click()
          await dialog.locator('input[name="codigo_tributacao_nacional"]').fill('010101')
          await dialog.locator('select[name="retencao_iss"]').selectOption('NAO_RETIDO')
          await dialog.locator('input[name="confirmacao"]').check()
          await dialog.getByRole('button',{name:'Conferir revisão',exact:true}).click()
          await dialog.getByText('Revisão local conferida quanto aos formatos, catálogo de códigos e dados da venda. Ainda não é uma nota fiscal nem validação oficial.').waitFor()
          assert.equal(await dialog.getByRole('button',{name:'Conferir novamente'}).count(),1)
          await dialog.locator('input[name="codigo_tributacao_nacional"]').fill('010201')
          assert.equal(await dialog.locator('input[name="confirmacao"]').isChecked(),false)
          assert.equal(await dialog.getByRole('button',{name:'Conferir revisão',exact:true}).isDisabled(),true)
          const layout=await dialog.evaluate(el=>({dialog:el.clientWidth,scroll:el.scrollWidth,page:document.documentElement.clientWidth,rect:el.getBoundingClientRect().width}))
          assert(layout.scroll<=layout.dialog+2,JSON.stringify(layout))
          assert(layout.rect<=layout.page+2,JSON.stringify(layout))
          if(process.env.NFSE_SMOKE_SCREENSHOTS)await page.screenshot({path:join(process.env.NFSE_SMOKE_SCREENSHOTS,label+'.png')})
        }
      }
      assert.deepEqual(calls,scenario==='local'?['GET '+path,'POST '+dpsPath,'POST '+localPath,'GET '+localPath,'GET '+path]:
        (scenario==='local-preview-fail'||scenario==='local-param-changed')?['GET '+path,'POST '+dpsPath]:
        (scenario==='local-reserve-uncertain'||scenario==='local-total-mismatch')?['GET '+path,'POST '+dpsPath,'POST '+localPath,'GET '+path]:
        scenario==='dps'?['GET '+path,'POST '+path,'POST '+dpsPath]:scenario==='ok'?['GET '+path,'POST '+path]:['GET '+path])
      assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[])
      console.log(label+': modal consultivo, dados, bloqueios e revisão verificados')
    }finally{await page.close()}
  }
}finally{await browser?.close();await server?.close();await rm(dir,{recursive:true,force:true})}
