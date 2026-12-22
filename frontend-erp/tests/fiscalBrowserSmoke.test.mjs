// Smoke test do modal real; API inteiramente simulada e conexoes externas bloqueadas.
import assert from 'node:assert/strict'
import { mkdtemp, mkdir, writeFile, rm } from 'node:fs/promises'
import { join, basename } from 'node:path'
import { createRequire } from 'node:module'
import { createServer } from 'vite'

const require = createRequire(import.meta.url)
const { chromium } = require(process.env.FISCAL_PLAYWRIGHT_MODULE || 'playwright')
const cwd = process.cwd()
const fixture = await mkdtemp(join(cwd, 'fiscal-smoke-'))
const output = join(cwd, 'fiscal-smoke-artifacts')
const origin = 'http://127.0.0.1:4173'
process.env.VITE_API_URL = origin + '/__fiscal_mock'
process.env.VITE_AUTH_MODE = 'dev'
const ref = 'a'.repeat(64)
const prep = {
  empresa_id: 1, pedido_id: 1, estabelecimento_id: 1, numero_venda: 'VEN-ENSAIO',
  tipo_documento: 'NFE', modelo: '55', ambiente_configurado: 'HOMOLOGACAO',
  status: 'PREPARACAO_CONSULTIVA', persistido: false, autorizado: false, apto_transmissao: false,
  numero_reservado: null, referencia_preparacao: ref, total_comercial_venda: '100.00',
  total_comercial_itens_selecionados: '100.00', total_fiscal_nfe: '100.00', composicao_fiscal: null,
  itens: [{ item_id: 1, tipo_item: 'PRODUTO', cadastro_id: 1, descricao: 'Persiana de ensaio',
    unidade: 'UN', quantidade: '1', preco_unitario: '100.00', desconto: '0.00',
    quantidade_fiscal: '1.0000', unidade_fiscal: 'UN', desconto_fiscal: '0.00',
    subtotal_comercial: '100.00', preco_unitario_fiscal: '100.00', valor_bruto_fiscal: '100.00',
    subtotal_fiscal: '100.00', rateio_fiscal: {}, ncm: '63039200', cest: null, origem: '0' }],
  itens_fora_escopo: [], itens_fora_escopo_detalhes: [], pendencias: [], limites: [],
}
const emitente = { nome: 'Empresa de ensaio', documento: '11222333000181', cidade: 'São Paulo', uf: 'SP' }
const conferencia = {
  empresa_id: 1, pedido_id: 1, documento_id: 1, referencia_preparacao: ref, emitente,
  destinatario: { nome: 'Cliente de ensaio', documento: '00000000000', logradouro: 'Rua de ensaio',
    numero: '1', bairro: 'Centro', cidade: 'São Paulo', estado: 'SP', cep: '01001000' },
  municipio: '3550308', pagamento: { formas: ['Cartão de crédito'], condicao: '1', tipo: '03' },
  produtos: { 1: { codigo_barras: 'SEM GTIN', perfil: { ncm:'63039200', cfop_padrao_saida:'5101',
    origem_mercadoria:'0', csosn:'102', cst_pis:'99', cst_cofins:'99' } } },
}
const summary = status => ({ id:1, empresa_id:1, estabelecimento_id:1, pedido_id:1,
  tipo:'NFE', referencia_preparacao:ref, status, numero: status === 'PREPARADO' ? null : 1,
  serie:1, ambiente:'HOMOLOGACAO', modelo:'55', autorizado:status === 'AUTORIZADO', persistido:true,
  transmissao_disponivel:false, reemitido_de_documento_id:null, pendencias:[], pendencias_preparacao:[] })
const ret = { documento_id:1, status:'AUTORIZADA', codigo_sefaz:'100', motivo_sefaz:'Retorno simulado',
  protocolo:'000000000000000', autorizado:true, pode_reemitir:false, aviso:'Autorização simulada.' }
const xml = '<NFe xmlns="http://www.portalfiscal.inf.br/nfe"><infNFe><ide><nNF>1</nNF><serie>1</serie><natOp>Venda de ensaio</natOp></ide>' +
  '<emit><xNome>Empresa de ensaio</xNome><CNPJ>11222333000181</CNPJ><enderEmit><xMun>São Paulo</xMun><UF>SP</UF></enderEmit></emit>' +
  '<dest><xNome>Cliente de ensaio</xNome><CPF>00000000000</CPF><enderDest><xMun>São Paulo</xMun><UF>SP</UF></enderDest></dest>' +
  '<det nItem="1"><prod><xProd>Persiana de ensaio</xProd><qCom>1</qCom><uCom>UN</uCom><vUnCom>100</vUnCom><vProd>100.00</vProd><NCM>63039200</NCM><CFOP>5101</CFOP><cEAN>SEM GTIN</cEAN></prod><imposto><vTotTrib>10.00</vTotTrib></imposto></det>' +
  '<total><ICMSTot><vNF>100.00</vNF></ICMSTot></total><transp><modFrete>3</modFrete></transp><pag><detPag><tPag>03</tPag><indPag>1</indPag><vPag>100.00</vPag></detPag></pag></infNFe></NFe>'
let server, browser
try {
  await mkdir(output, { recursive:true })
  await writeFile(join(fixture,'index.html'), '<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module" src="./app.tsx"></script></html>')
  await writeFile(join(fixture,'app.tsx'), "import React, {useState} from 'react'; import {createRoot} from 'react-dom/client'; import {SaleFiscalDialog} from '../src/components/SaleFiscalDialog'; import '../src/theme/tokens.css'; import '../src/styles.css'; function Test(){const [open,setOpen]=useState(true); return open ? <SaleFiscalDialog saleId={1} type='NFE' onClose={()=>setOpen(false)}/> : <button onClick={()=>setOpen(true)}>Abrir venda de ensaio</button>} createRoot(document.getElementById('root')!).render(<Test/>);")
  server = await createServer({server:{host:'127.0.0.1',port:4173,strictPort:true,hmr:false}})
  await server.listen()
  browser = await chromium.launch({headless:true, ...(process.env.FISCAL_CHROMIUM_EXECUTABLE ? {executablePath:process.env.FISCAL_CHROMIUM_EXECUTABLE} : {})})
  for (const [label, width, height, scenario] of [['desktop',1280,900,'card'],['mobile',390,844,'card'],['pix-mobile',390,844,'pix'],['pix-cst49-desktop',1280,900,'pix49'],['classificacao-desktop',1280,900,'legacy']]) {
    const scenarioPrep = scenario === 'legacy' ? {...prep, itens:[{...prep.itens[0],ncm:null}], pendencias:[{codigo:'NCM_AUSENTE_OU_INVALIDO',campo:'itens.1.ncm',mensagem:'NCM ausente'}]} : prep
    const pix = scenario === 'pix' || scenario === 'pix49'
    const scenarioConference = pix ? {...conferencia,pagamento:{formas:['Pix'], condicao:'0',tipo:null},
      produtos: scenario === 'pix49' ? {1:{...conferencia.produtos[1],perfil:{...conferencia.produtos[1].perfil,cst_pis:'49',cst_cofins:'49'}}} : conferencia.produtos} : conferencia
    const page = await browser.newPage({viewport:{width,height}})
    const calls = [], errors = [], unexpected = []
    let status = 'PREPARADO', reserved = false
    page.on('pageerror', e => errors.push(e.message))
    await page.route('**/*', async route => {
      const req = route.request(), url = new URL(req.url()), method = req.method()
      // Fontes decorativas remotas também são simuladas; nunca abrem conexão externa.
      if (url.origin === 'https://fonts.googleapis.com' && url.pathname === '/css2' && req.resourceType() === 'stylesheet')
        return route.fulfill({contentType:'text/css',body:''})
      if (url.origin !== origin) { unexpected.push(req.url()); return route.abort() }
      if (!url.pathname.startsWith('/__fiscal_mock/')) return route.continue()
      const path = url.pathname.replace('/__fiscal_mock','')
      calls.push(method + ' ' + path)
      let body
      if (path === '/fiscal/vendas/1/preparacao' && method === 'GET')
        body = {...scenarioPrep, estabelecimento_id: url.searchParams.has('estabelecimento_id') ? 1 : null}
      else if (path === '/fiscal/infra/estabelecimentos' && method === 'GET')
        body = [{id:1, empresa_id:1, cnpj:emitente.documento, nome:emitente.nome, configuracao:{regime_tributario:'SIMPLES_NACIONAL'}}]
      else if (path === '/fiscal/infra/vendas/1/nota-existente' && method === 'GET')
        body = reserved ? {documento:summary(status), total_fiscal:'100.00'} : null
      else if (path === '/fiscal/infra/documentos' && method === 'POST') body = summary(status)
      else if (path === '/fiscal/infra/documentos/1/dados-conferencia' && method === 'GET') body = scenarioConference
      else if (path === '/fiscal/infra/documentos/1/gerar-xml' && method === 'POST') {
        if (pix) {
          assert.match(req.postDataJSON().pagamento_xml, /<tPag>20<\/tPag>/)
          assert.doesNotMatch(req.postDataJSON().pagamento_xml, /<card>/)
        }
        const expectedCst = scenario === 'pix49' ? '49' : '99'
        assert.deepEqual([...req.postDataJSON().itens[0].imposto_xml.matchAll(/<CST>([0-9]+)<\/CST>/g)].map(m=>m[1]),[expectedCst,expectedCst])
        body = {xml: pix ? xml.replace('<tPag>03</tPag><indPag>1</indPag>', '<tPag>20</tPag><indPag>0</indPag>') : xml,xml_sha256:'b'.repeat(64),numero_sugerido:1,chave:'1'.repeat(44),aviso:'Rascunho simulado'}
      } else if (path === '/fiscal/infra/documentos/1/validar' && method === 'POST') { status='VALIDADO'; reserved=true; body=summary(status) }
      else if (path === '/fiscal/infra/documentos/1/assinar' && method === 'POST') { status='ASSINADO'; body=summary(status) }
      else if (path === '/fiscal/infra/documentos/1/emissao' && method === 'GET')
        body = {habilitada:status==='ASSINADO',consulta_habilitada:true,emissao:status==='AUTORIZADO'?ret:null,aviso:'Situação simulada'}
      else if (path === '/fiscal/infra/documentos/1/emitir-homologacao' && method === 'POST') { status='AUTORIZADO'; body=ret }
      else { unexpected.push(method + ' ' + path); return route.fulfill({status:404,body:'Rota não prevista no ensaio'}) }
      return route.fulfill({json:body})
    })
    const dialog = page.getByRole('dialog')
    try {
      await page.goto(origin + '/' + basename(fixture) + '/')
      const conference = dialog.getByRole('button',{name:'Conferir NF-e',exact:true})
      await conference.waitFor()
      assert.equal(await dialog.locator('input[name="gtin_1"]').inputValue(),'SEM GTIN')
      assert.equal(await dialog.getByRole('button',{name:'Abrir conferência da nota',exact:true}).count(),0)
      if (scenario === 'legacy') {
        assert(await conference.isDisabled())
        await dialog.getByRole('button',{name:'Revisar classificação deste produto'}).click()
        assert.equal(await dialog.locator('input[name="produto_id"]').inputValue(),'1')
        assert.equal(await dialog.locator('input[name="descricao"]').inputValue(),'Persiana de ensaio')
        assert(await conference.isVisible(), 'a conferência deve continuar na mesma tela')
        assert(!calls.some(c=>c.endsWith('/validar')||c.endsWith('/assinar')||c.includes('/emitir-')))
        assert.deepEqual(unexpected,[]); assert.deepEqual(errors,[])
        await page.screenshot({path:join(output,label+'-classificacao.png')})
        console.log(label+': classificação no mesmo modal e emissão bloqueada OK')
        continue
      }
      assert.equal(await dialog.locator('select[name="pagamento"]').inputValue(),pix ? '' : '03')
      assert.equal(await dialog.locator('select[name="prazo"]').inputValue(),pix ? '0' : '1')
      if (pix) await dialog.locator('select[name="pagamento"]').selectOption('20')
      const fit = await dialog.evaluate(el => {const b=el.getBoundingClientRect();return b.left>=-1 && b.right<=innerWidth+1 && el.scrollWidth <= el.clientWidth+2})
      assert(fit, label + ': modal possui overflow horizontal')
      assert(!calls.some(c=>c.endsWith('/validar')||c.endsWith('/assinar')||c.includes('/emitir-')))
      await page.screenshot({path:join(output,label+'-conferencia.png')})
      await dialog.locator('input[name="tributos_1"]').fill('10.00')
      await dialog.locator('select[name="frete"]').selectOption('3')
      await dialog.locator('input[name="confirmacao"]').check()
      await conference.click()
      const button = dialog.getByRole('button',{name:'Emitir NF-e em homologação',exact:true})
      await button.waitFor()
      assert(!calls.some(c=>c.endsWith('/validar')||c.includes('/emitir-')))
      await button.scrollIntoViewIfNeeded()
      await page.screenshot({path:join(output,label+'-previa.png')})
      await dialog.locator('input[name="autorizacao_envio"]').check()
      await button.click()
      await dialog.getByRole('button',{name:'Baixar DANFE',exact:true}).waitFor()
      assert.equal(calls.filter(c=>c.includes('/emitir-homologacao')).length,1)
      assert.equal(calls.filter(c=>c.includes('/emitir-producao')).length,0)
      await page.screenshot({path:join(output,label+'-autorizada.png')})
      await dialog.getByRole('button',{name:'Fechar',exact:true}).click()
      await page.getByRole('button',{name:'Abrir venda de ensaio'}).click()
      await dialog.getByRole('button',{name:'Baixar DANFE',exact:true}).waitFor()
      assert.equal(calls.filter(c=>c==='POST /fiscal/infra/documentos').length,1)
      assert.equal(calls.filter(c=>c.includes('/emitir-homologacao')).length,1)
      assert.equal(await dialog.getByRole('button',{name:/^Emitir NF-e/}).count(),0)
      assert.deepEqual(unexpected,[])
      assert.deepEqual(errors,[])
      console.log(label+': abertura, conferência, emissão simulada e reabertura OK')
    } catch (e) {
      await page.screenshot({path:join(output,label+'-falha.png')}).catch(()=>{})
      console.error({label,calls,errors,unexpected})
      throw e
    } finally { await page.close() }
  }
} finally {
  await browser?.close()
  await server?.close()
  await rm(fixture,{recursive:true,force:true})
}
