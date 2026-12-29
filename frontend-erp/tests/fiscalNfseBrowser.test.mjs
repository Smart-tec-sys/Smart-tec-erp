// Fluxo NFS-e real em desktop/móvel, com todos os endpoints fiscais simulados.
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { join, basename, resolve, sep } from 'node:path'
import { createRequire } from 'node:module'
import { createServer } from 'vite'
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.FISCAL_PLAYWRIGHT_MODULE || 'playwright')
const dir = await mkdtemp(join(process.cwd(), 'nfse-smoke-'))
const origin = 'http://127.0.0.1:4177'
process.env.VITE_API_URL = origin + '/mock'
process.env.VITE_AUTH_MODE = 'dev'
const path = '/mock/fiscal/vendas/1/nfse/preparacao'
const ref = 'a'.repeat(64)
const party = { nome:'Prestador de ensaio', documento:'11222333000181', inscricao_municipal:'12345678',
  logradouro:'Rua Sintética', numero:'1', complemento:null, bairro:'Centro', cidade:'São Paulo', uf:'SP', cep:'01001000', municipio_codigo_ibge:'3550308' }
const base = {
  tipo_documento:'NFSE', ambiente:'HOMOLOGACAO', emissao_habilitada:false, persistido:false, transmitido:false,
  data_venda:'2026-12-24',controle_homologacao:true,pode_reservar_dps_local:true,envio_teste_disponivel:true,
  preparacao: { empresa_id:1, pedido_id:1, estabelecimento_id:null, numero_venda:'VEN-ENSAIO',
    tipo_documento:'NFSE', modelo:null, ambiente_configurado:null,
    status:'PREPARACAO_CONSULTIVA', persistido:false, autorizado:false, apto_transmissao:false, numero_reservado:null,
    referencia_preparacao:ref, total_comercial_venda:'300.00', total_comercial_itens_selecionados:'100.00',
    total_fiscal_nfe:null, composicao_fiscal:null, itens:[{ item_id:2, tipo_item:'SERVICO', cadastro_id:2,
      descricao:'Manutenção de ensaio', quantidade:'1', unidade:'SERVICO', preco_unitario:'100.00', desconto:'0.00', subtotal_comercial:'100.00' }],
    itens_fora_escopo:[1], itens_fora_escopo_detalhes:[], pendencias:[], limites:[] },
  prestador:party, tomador:{...party,nome:'Cliente de ensaio'}, regime_tributario:'SIMPLES_NACIONAL',
  provedor_alvo:'EMISSOR_NACIONAL', leiaute_alvo:'1.02', pendencias_cadastrais:[], revisao:null, pode_revisar:true,
  classificacao:{estado:'CONFIRMADO',perfis:[],codigo_tributacao_nacional:'010101',codigo_nbs:'101011100',descricao_tributacao:'Ensaio'},
  parametros_nfse:{empresa_id:1,ambiente:'HOMOLOGACAO',regime_tributario:'SIMPLES_NACIONAL',referencia:'c'.repeat(64),
    periodos:[{competencia:'2026-12',estado:'CONFIRMADO',regime_tributario:'SIMPLES_NACIONAL',percentual_total_tributos_sn:'8.50'}],emissao_habilitada:false},
  aviso:'Conferência sem reserva nem emissão.',
}
let server,browser
try {
  await writeFile(join(dir,'index.html'), '<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module" src="./app.tsx"></script></html>')
  await writeFile(join(dir,'app.tsx'), "import React,{useState} from 'react'; import {createRoot} from 'react-dom/client'; import {SaleFiscalDialog} from '../src/components/SaleFiscalDialog'; import '../src/theme/tokens.css'; import '../src/styles.css'; function App(){const [open,setOpen]=useState(true);return open?<SaleFiscalDialog saleId={1} type='NFSE' onClose={()=>setOpen(false)}/>:<button onClick={()=>setOpen(true)}>Abrir</button>}createRoot(document.getElementById('root')!).render(<App/>);")
  server=await createServer({server:{host:'127.0.0.1',port:4177,strictPort:true,hmr:false}})
  await server.listen()
  browser=await chromium.launch({headless:true,...(process.env.FISCAL_CHROMIUM_EXECUTABLE?{executablePath:process.env.FISCAL_CHROMIUM_EXECUTABLE}:{})})
  const scenarios=[['homolog-desktop',1280,'HOMOLOGACAO','ok'],['homolog-mobile',390,'HOMOLOGACAO','ok'],
    ['producao-bloqueada',390,'PRODUCAO','blocked'],['producao-desktop',1280,'PRODUCAO','ok'],
    ['producao-mobile-timeout',390,'PRODUCAO','timeout'],['reserva-incerta',390,'PRODUCAO','reserve-timeout'],
    ['ambiente-divergente',390,'PRODUCAO','cross'],['empresa-divergente',390,'PRODUCAO','tenant'],
    ['parametros-ausentes',390,'PRODUCAO','missing-period'],['iss-retido',390,'PRODUCAO','retido']]
  for(const [label,width,environment,scenario] of scenarios){
    const page=await browser.newPage({viewport:{width,height:900},isMobile:width<500,hasTouch:width<500})
    const data=structuredClone(base),calls=[],errors=[],unexpected=[]
    data.ambiente=environment;data.parametros_nfse.ambiente=environment
    data.controle_homologacao=environment==='HOMOLOGACAO'
    data.emissao_habilitada=environment==='PRODUCAO'&&scenario!=='blocked'
    data.envio_teste_disponivel=environment==='HOMOLOGACAO'
    if(scenario==='missing-period')data.parametros_nfse.periodos=[]
    if(scenario==='tenant')data.preparacao.empresa_id=2
    const localPath='/mock/fiscal/vendas/1/nfse/'+(environment==='PRODUCAO'?'dps-local-producao':'dps-local')
    const emissionPath='/mock/fiscal/vendas/1/nfse/'+(environment==='PRODUCAO'?'emissao-producao':'emissao-homologacao')
    let record=null,attempted=false
    const status=()=>({empresa_id:1,pedido_id:1,serie:12,numero:'7',ambiente:environment,autorizado:false,
      tentativas_envio:attempted?1:0,status:attempted?'CONSULTA_NECESSARIA':'PREPARADA_LOCAL',codigo_http:null,
      codigos_erro:[],xml_retorno_preservado:false,validacao_retorno:null,assinatura_retorno:null,numero_nfse:null,sondagens:[]})
    page.on('pageerror',e=>errors.push(e.message))
    page.on('dialog',d=>d.accept())
    await page.route('**/*',async route=>{
      const req=route.request(),url=new URL(req.url())
      if(url.origin==='https://fonts.googleapis.com'&&req.resourceType()==='stylesheet')return route.fulfill({contentType:'text/css',body:''})
      if(url.origin!==origin){unexpected.push(url.origin);return route.abort()}
      if(!url.pathname.startsWith('/mock/'))return route.continue()
      calls.push([req.method(),url.pathname,req.method()==='POST'?req.postDataJSON():null])
      if(url.pathname===path){
        if(req.method()==='GET')return route.fulfill({json:{...data,dps_local:record,pode_reservar_dps_local:!record}})
        assert.equal(req.method(),'POST')
        return route.fulfill({json:{...data,revisao:req.postDataJSON(),...(scenario==='cross'?{ambiente:'HOMOLOGACAO'}:{})}})
      }
      if(url.pathname.endsWith('/dps-previa'))return route.fulfill({json:{empresa_id:1,pedido_id:1,referencia_preparacao:ref,
        status:'ESTRUTURA_VALIDADA',leiaute:'1.02',ambiente:'DESENVOLVIMENTO',total_servicos:'100.00',xml_sha256:'d'.repeat(64),
        esquema_validado:true,parametros_recuperados:true,assinatura_laboratorio_verificada:true,pacote_api_laboratorio_validado:true,
        numero_reservado:null,assinado:false,persistido:false,transmitido:false,apto_transmissao:false,pendencias_fiscais:[],aviso:'Ensaio local.'}})
      if(url.pathname===localPath){
        if(req.method()==='POST'){
          const payload=req.postDataJSON()
          assert.equal(payload.confirmacao_cenario,true)
          assert.equal(payload[environment==='PRODUCAO'?'confirmacao_reserva_producao':'confirmacao_reserva_homologacao'],true)
          if(environment==='PRODUCAO'){assert.equal(payload.ambiente,'PRODUCAO');assert.equal(payload.confirmacao_reserva_homologacao,undefined)}
          record={empresa_id:1,pedido_id:1,ambiente:environment,status:'PREPARADA_LOCAL',serie:12,numero:'7',total_servicos:'100.00',criado_em:'2026-12-28T10:00:00Z',assinado:false,transmitido:false,autorizado:false,aviso:'DPS local.'}
          if(scenario==='reserve-timeout')return route.abort('timedout')
        }
        return route.fulfill({json:record})
      }
      if(url.pathname===emissionPath){
        if(req.method()==='POST'){
          const payload=req.postDataJSON()
          assert.equal(payload.numero,'7');assert.equal(payload.serie,12)
          if(environment==='PRODUCAO'){assert.equal(payload.ambiente,'PRODUCAO');assert.equal(payload.confirmacao_emissao_producao,true);assert.equal(payload.confirmacao_exclusiva_homologacao,undefined)}
          if(payload.acao==='ENVIAR'){
            assert.equal(attempted,false,'POST fiscal repetido')
            attempted=true
            if(scenario==='timeout')return route.abort('timedout')
          }else assert.equal(payload.acao,'CONSULTAR')
        }
        return route.fulfill({json:status()})
      }
      unexpected.push(url.pathname);return route.fulfill({status:404})
    })
    try{
      await page.goto(origin+'/'+basename(dir)+'/')
      const dialog=page.getByRole('dialog')
      if(scenario==='tenant'){
        await dialog.getByRole('alert').waitFor()
        assert.equal(await dialog.getByRole('button',{name:'Conferir',exact:true}).count(),0)
      }else{
        await dialog.getByText('Prestador de ensaio',{exact:true}).waitFor()
        await dialog.locator('input[name="municipio_prestacao"]').fill('3550308')
        await dialog.locator('select[name="retencao_iss"]').selectOption(scenario==='retido'?'RETIDO':'NAO_RETIDO')
        await dialog.locator('input[name="confirmacao"]').check()
        await dialog.getByRole('button',{name:'Conferir',exact:true}).click()
        if(scenario==='cross')await dialog.getByRole('alert').waitFor()
        else{
          await dialog.getByText('Dados conferidos. Revise o resumo antes de emitir.',{exact:true}).waitFor()
          assert.equal(calls.filter(c=>c[0]==='POST'&&c[1]===localPath).length,0,'Conferir reservou DPS')
          assert.equal(calls.filter(c=>c[0]==='POST'&&c[1]===emissionPath).length,0,'Conferir transmitiu')
          const emit=dialog.getByRole('button',{name:'Emitir',exact:true})
          if(['blocked','missing-period','retido'].includes(scenario)){
            assert(await emit.isDisabled())
            if(scenario==='blocked')await dialog.getByText('Emissão em produção bloqueada',{exact:false}).waitFor()
          }else{
            assert(await emit.isEnabled())
            await emit.click()
            if(scenario==='reserve-timeout'){
              await dialog.getByRole('alert').waitFor()
              assert.equal(calls.filter(c=>c[1]===emissionPath).length,0)
              await dialog.getByRole('button',{name:'Consultar situação',exact:true}).click()
              await dialog.getByRole('button',{name:'Emitir',exact:true}).click()
            }else if(scenario==='timeout')await dialog.getByRole('alert').waitFor()
            await dialog.getByRole('button',{name:'Consultar retorno',exact:true}).waitFor()
            await dialog.getByRole('button',{name:'Consultar retorno',exact:true}).click()
            await dialog.getByText('Resultado inconclusivo. Consulte o retorno; não reenvie.',{exact:true}).first().waitFor()
            const sends=()=>calls.filter(c=>c[1]===emissionPath&&c[2]?.acao==='ENVIAR').length
            assert.equal(sends(),1)
            assert.equal(calls.filter(c=>c[0]==='POST'&&c[1]===localPath).length,1)
            if(scenario!=='reserve-timeout'){
              await page.reload()
              await dialog.getByRole('button',{name:'Consultar retorno',exact:true}).waitFor()
              assert.equal(await dialog.getByRole('button',{name:'Emitir',exact:true}).count(),0)
              assert.equal(sends(),1)
            }
          }
        }
      }
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+2))
      assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[])
      console.log(label+': conferência sem reserva, ambiente e tentativa única verificados')
    }finally{await page.close()}
  }
}finally{
  await browser?.close();await server?.close()
  assert(resolve(dir).startsWith(resolve(process.cwd())+sep)&&basename(dir).startsWith('nfse-smoke-'))
  await rm(dir,{recursive:true,force:true})
}
