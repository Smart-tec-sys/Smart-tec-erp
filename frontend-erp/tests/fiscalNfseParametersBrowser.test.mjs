// Tela real de configuração por competência; sem rede fiscal ou banco real.
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { join, basename, resolve, sep } from 'node:path'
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
  await writeFile(join(dir,'app.tsx'),"import React from 'react'; import {createRoot} from 'react-dom/client'; import {FiscalNfsePage} from '../src/pages/FiscalNfsePage'; import '../src/theme/tokens.css'; import '../src/styles.css'; createRoot(document.getElementById('root')!).render(<FiscalNfsePage companyId={1} canEdit={!location.search.includes('readonly')} technicalAdmin={!location.search.includes('assinante')}/>);")
  server=await createServer({server:{host:'127.0.0.1',port:4179,strictPort:true,hmr:false}})
  await server.listen()
  browser=await chromium.launch({headless:true,...(process.env.FISCAL_CHROMIUM_EXECUTABLE?{executablePath:process.env.FISCAL_CHROMIUM_EXECUTABLE}:{})})
  for(const [width,height,allowed,controlEnabled,diagnosticEnabled,municipalDenied=false,dpsCode=null,production=false,technicalAdmin=true] of [[1280,900,true,false,false],[390,844,true,false,false],[390,844,false,false,false],[1280,900,true,true,true],[390,844,true,true,true],[390,844,false,true,true],[390,844,true,true,false],[390,844,true,true,true,true],[1280,900,true,true,true,false,404],[390,844,true,true,true,false,200],[390,844,true,true,true,false,403],[390,844,false,true,true,false,404],[1280,900,true,true,false,false,null,true],[390,844,true,false,false,false,null,true],[390,844,true,true,true,false,404,true,false]]){
    const page=await browser.newPage({viewport:{width,height},isMobile:width<500,hasTouch:width<500})
    const environment=production?'PRODUCAO':'HOMOLOGACAO', controlKey=production?'controle_producao':'controle_homologacao'
    const numberLabel=production?'Próximo número da DPS de produção':'Próximo número da DPS de teste'
    const sequenceButton=production?'Verificar e configurar numeração':'Configurar numeração de teste'
    let params={ambiente:environment,empresa_id:1,regime_tributario:'SIMPLES_NACIONAL',referencia:'a'.repeat(64),periodos:[],emissao_habilitada:false}
    if(controlEnabled)params[controlKey]={ambiente:environment,empresa_id:1,disponivel:true,serie:null,proximo_numero:null,contexto_valido:false,cofre_a1_armazenado:true,diagnostico_conexao_disponivel:diagnosticEnabled,consulta_dps_disponivel:dpsCode!==null,registros:[],transmissao_habilitada:false,aviso:'Somente local.'}
    let puts=0,sequencePuts=0,diagnosticPosts=0,dpsPosts=0,labPosts=0
    const unexpected=[],errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    await page.route('**/*',async route=>{
      const req=route.request(),url=new URL(req.url())
      if(url.origin==='https://fonts.googleapis.com'&&req.resourceType()==='stylesheet')return route.fulfill({contentType:'text/css',body:''})
      if(url.origin!==origin){unexpected.push(url.origin);return route.abort()}
      if(!url.pathname.startsWith('/mock/'))return route.continue()
      if(url.pathname==='/mock/fiscal/nfse/ensaio-assinatura-retorno'){
        assert.equal(req.method(),'POST')
        assert.deepEqual(req.postDataJSON(),{confirmacao_ensaio_local:true})
        labPosts++
        return route.fulfill({json:{empresa_id:1,ambiente:'LABORATORIO',assinatura_sha1_lab:true,assinatura_sha256_lab:true,pacote_lab_validado:true,retorno_compativel:true,rejeicao_informada:true,retorno_inconclusivo_bloqueado:true,a1_real_utilizado:false,dps_enviada:false,nfse_autorizada:false,persistido:false}})
      }
      if(url.pathname==='/mock/fiscal/nfse/diagnostico-conexao'){
        assert.equal(req.method(),'POST')
        assert.deepEqual(req.postDataJSON(),{confirmacao_teste_conexao:true})
        diagnosticPosts++
        const tls=width>500||municipalDenied
        return route.fulfill({json:{empresa_id:1,ambiente:'HOMOLOGACAO',status:tls?'TLS_ESTABELECIDO':'TLS_INDISPONIVEL',a1_validado:true,validade_ate:'2027-01-01T12:00:00Z',tls_estabelecido:tls,consulta_municipal:municipalDenied?{status:'HTTP_NAO_OK',codigo_http:403}:{status:tls?'JSON_RECEBIDO':'TLS_PENDENTE',codigo_http:tls?200:null},credenciamento_verificado:false,transmissao_habilitada:false,dps_enviada:false}})
      }
      if(url.pathname==='/mock/fiscal/nfse/consultar-dps-homologacao'){
        assert.equal(req.method(),'POST')
        assert.deepEqual(req.postDataJSON(),{serie:12,numero:7,confirmacao_consulta_homologacao:true})
        dpsPosts++
        return route.fulfill({json:{empresa_id:1,ambiente:'HOMOLOGACAO',serie:12,numero:'7',status:'HTTP_RECEBIDO',codigo_http:dpsCode,disponibilidade_confirmada:false,dps_enviada:false,numero_reservado:false}})
      }
      if(url.pathname==='/mock/fiscal/nfse/'+(production?'numeracao-producao':'numeracao-homologacao')){
        assert.equal(req.method(),'PUT')
        assert.deepEqual(req.postDataJSON(),{serie:12,proximo_numero:7,...(production?{ambiente:'PRODUCAO',confirmacao_producao:true}:{confirmacao_exclusiva_homologacao:true})})
        sequencePuts++
        params[controlKey]={...params[controlKey],serie:12,proximo_numero:'7',contexto_valido:true}
        return route.fulfill({json:params[controlKey]})
      }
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
      await page.goto(origin+'/'+basename(dir)+'/'+('?'+(!allowed?'readonly&':'')+(!technicalAdmin?'assinante':'')))
      await page.getByText('Competência ainda não configurada.').waitFor()
      await page.getByLabel('Competência',{exact:true}).fill('2026-12')
      if(allowed){
        const save=page.getByRole('button',{name:'Salvar parâmetros'})
        assert(await save.isDisabled())
        await page.getByLabel('Estimativa aproximada dos tributos do Simples (%)').fill('8,50')
        await page.getByLabel('Confirmo que os parâmetros informados são aplicáveis',{exact:false}).check()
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
      if(controlEnabled){
        await page.getByText(technicalAdmin?'Envelope armazenado (não validado)':'Cadastrado (será validado na emissão)').waitFor()
        if(!technicalAdmin){
          await page.getByText('Configuração de emissão',{exact:true}).waitFor()
          assert.equal(await page.getByText('Controle de produção',{exact:true}).count(),0)
          assert.equal(await page.getByText('Contrato da API de produção',{exact:true}).count(),0)
          assert.equal(await page.getByText('Limites do desenvolvimento',{exact:true}).count(),0)
        }
        if(allowed){
          await page.getByLabel('Série da DPS (API)').fill('12')
          await page.getByLabel(numberLabel).fill('7')
          assert(await page.getByRole('button',{name:sequenceButton}).isDisabled())
          const query=page.getByRole('button',{name:'Consultar número de teste'})
          if(dpsCode!==null&&!production&&technicalAdmin){
            await query.click()
            await page.getByText('DPS 7 / 12: HTTP '+dpsCode,{exact:false}).waitFor()
            assert.equal(dpsPosts,1)
            assert.equal(sequencePuts,0)
            assert(await page.getByRole('button',{name:sequenceButton}).isDisabled())
            if(dpsCode===200)assert(await page.getByLabel('Confirmo que a série e o número estão livres',{exact:false}).isDisabled())
            await page.getByLabel(numberLabel).fill('8')
            assert.equal(await page.getByText('DPS 7 / 12:',{exact:false}).count(),0)
            await page.getByLabel(numberLabel).fill('7')
          }else assert.equal(await query.count(),0)
          if(dpsCode!==200){
            await page.getByLabel(production?'Autorizo o ERP a consultar e iniciar esta sequência própria':'Confirmo que a série e o número estão livres',{exact:false}).check()
            await page.getByRole('button',{name:sequenceButton}).click()
            await page.getByText('Próximo número local',{exact:false}).waitFor()
            assert.equal(await page.getByRole('button',{name:sequenceButton}).count(),0)
            assert.equal(sequencePuts,1)
            await page.reload()
            await page.getByText('Próximo número local',{exact:false}).waitFor()
          }else assert.equal(sequencePuts,0)
        }else{
          assert.equal(await page.getByRole('button',{name:sequenceButton}).count(),0)
          assert.equal(sequencePuts,0)
          assert.equal(await page.getByRole('button',{name:'Consultar número de teste'}).count(),0)
        }
      }else assert.equal(await page.getByText('Controle de homologação',{exact:true}).count(),0)
      assert.equal(diagnosticPosts,0)
      const verify=page.getByRole('button',{name:'Verificar conexão de teste'})
      if(allowed&&controlEnabled&&diagnosticEnabled&&!production&&technicalAdmin){
        await verify.click()
        await page.getByText((width>500||municipalDenied)?'A1 validado (ICP-Brasil e revogação). Conexão TLS estabelecida.':'A1 validado (ICP-Brasil e revogação). Conexão TLS indisponível.',{exact:true}).waitFor()
        await page.getByText('Este diagnóstico não envia DPS.',{exact:false}).waitFor()
        await page.getByText(municipalDenied?'Consulta municipal: resposta HTTP 403; parâmetros não confirmados.':width>500?'Consulta municipal: API respondeu com JSON (HTTP 200).':'Consulta municipal não realizada: conexão TLS indisponível.',{exact:true}).waitFor()
        await page.getByText('Credenciamento individual e autorização de emissão ainda não verificados.',{exact:false}).waitFor()
        assert.equal(diagnosticPosts,1)
        await page.reload()
        await verify.waitFor()
        assert.equal(await page.getByText('Este diagnóstico não envia DPS.',{exact:false}).count(),0)
        assert.equal(diagnosticPosts,1)
      }else assert.equal(await verify.count(),0)
      assert.equal(labPosts,0)
      const lab=page.getByText('Ensaio de assinatura e retorno',{exact:true})
      if(allowed&&controlEnabled&&diagnosticEnabled&&!production&&technicalAdmin){
        await lab.click()
        await page.getByRole('button',{name:'Executar ensaio local'}).click()
        await page.getByText('Ensaio concluído: assinaturas SHA-1 e SHA-256',{exact:false}).waitFor()
        await page.getByText('Resultado incerto exige consulta',{exact:false}).waitFor()
        await page.getByText('Este ensaio não autoriza NFS-e.',{exact:false}).waitFor()
        assert.equal(labPosts,1)
        assert.equal(diagnosticPosts,1)
      }else assert.equal(await lab.count(),0)
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+2))
      assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[])
      console.log(width+' '+(allowed?'admin':'leitura')+': competência, numeração e diagnóstico isolado verificados')
    }finally{await page.close()}
  }
}finally{await browser?.close();await server?.close();assert(resolve(dir).startsWith(resolve(process.cwd())+sep)&&basename(dir).startsWith('nfse-parametros-smoke-'));await rm(dir,{recursive:true,force:true})}
