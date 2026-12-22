// Ensaio local da Central NF-e; rede e documentos reais nunca são usados.
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { basename, join } from 'node:path'
import { createRequire } from 'node:module'
import { createServer } from 'vite'
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.FISCAL_PLAYWRIGHT_MODULE || 'playwright')
const root = await mkdtemp(join(process.cwd(), 'fiscal-central-smoke-'))
const origin = 'http://127.0.0.1:4174'
process.env.VITE_API_URL = origin + '/__fiscal_mock'
process.env.VITE_AUTH_MODE = 'dev'
const authorized = { id: 7, empresa_id: 1, numero: 7, serie: 1, ambiente: 'HOMOLOGACAO', pedido_id: 7,
  numero_venda: 'VEN-000007', cliente: 'Cliente de ensaio', total_fiscal: '160.00', data_registro: '2026-12-18',
  situacao: 'AUTORIZADO', chave: '1'.repeat(44), protocolo: '123456789012345', codigo_sefaz: '100',
  motivo_sefaz: 'Autorização simulada', arquivos_disponiveis: true }
const pending = { ...authorized, id: 8, numero: 8, ambiente: 'PRODUCAO', situacao: 'INCONCLUSIVO',
  protocolo: null, codigo_sefaz: null, motivo_sefaz: null, arquivos_disponiveis: false, cliente: 'Outro cliente' }
let browser, server
try {
  await writeFile(join(root, 'index.html'), '<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module" src="./app.tsx"></script></html>')
  await writeFile(join(root, 'app.tsx'), "import React from 'react'; import {createRoot} from 'react-dom/client'; import {FiscalNfeCentral} from '../src/components/FiscalNfeCentral'; import '../src/theme/tokens.css'; import '../src/styles.css'; import '../src/pages/FiscalPage.css'; createRoot(document.getElementById('root')!).render(<main className='fiscal-v1'><section className='fiscal-v1-panel'><FiscalNfeCentral companyId='1'/></section></main>);")
  server = await createServer({ server: { host: '127.0.0.1', port: 4174, strictPort: true, hmr: false } })
  await server.listen()
  browser = await chromium.launch({ headless: true, ...(process.env.FISCAL_CHROMIUM_EXECUTABLE ? { executablePath: process.env.FISCAL_CHROMIUM_EXECUTABLE } : {}) })
  for (const [width, height] of [[1366, 900], [390, 844]]) {
    const page = await browser.newPage({ viewport: { width, height } })
    const unexpected = [], errors = [], queries = [], events = []
    page.on('pageerror', error => errors.push(error.message))
    await page.route('**/*', async route => {
      const req = route.request(), url = new URL(req.url())
      if (url.origin === 'https://fonts.googleapis.com' && req.resourceType() === 'stylesheet') return route.fulfill({ contentType: 'text/css', body: '' })
      if (url.origin !== origin) { unexpected.push(req.url()); return route.abort() }
      if (!url.pathname.startsWith('/__fiscal_mock/')) return route.continue()
      const path = url.pathname.replace('/__fiscal_mock', '')
      if (req.headers()['x-empresa-id'] !== '1' || (req.method() !== 'GET' && path !== '/fiscal/infra/documentos/7/eventos-nfe')) { unexpected.push(req.method() + ' ' + path); return route.abort() }
      if (path === '/fiscal/infra/documentos') {
        queries.push(Object.fromEntries(url.searchParams))
        if (url.searchParams.get('busca') === 'alheio') return route.fulfill({ json: { empresa_id: 2, total: 1, pagina: 1, limite: 25, itens: [{ ...authorized, empresa_id: 2 }] } })
        const items = [authorized, pending].filter(n => (!url.searchParams.get('ambiente') || n.ambiente === url.searchParams.get('ambiente')) && (!url.searchParams.get('busca') || String(n.numero) === url.searchParams.get('busca')))
        return route.fulfill({ json: { empresa_id: 1, total: items.length, pagina: Number(url.searchParams.get('pagina')), limite: 25, itens: items } })
      }
      if (path === '/fiscal/infra/documentos/7/eventos-nfe') {
        if (req.method() === 'POST') {
          const data = req.postDataJSON()
          assert.equal(data.tipo, 'CCE'); assert.equal(data.chave, authorized.chave); assert.equal(data.confirmacao, true)
          events.push({ id: 1, tipo: 'CCE', sequencia: 1, texto: data.texto, status: 'REGISTRADO',
                        codigo_sefaz: '135', motivo: 'Evento registrado simulado', protocolo: '135260000000001', xml_disponivel: true })
        }
        return route.fulfill({ json: { empresa_id: 1, documento_id: 7, ambiente: 'HOMOLOGACAO',
          cancelamento_habilitado: true, cce_habilitada: true, eventos: events } })
      }
      if (path === '/fiscal/infra/documentos/7/eventos-nfe/1/xml') return route.fulfill({ contentType: 'application/xml', body: '<procEventoNFe>simulado</procEventoNFe>' })
      if (path === '/fiscal/infra/documentos/7/xml-autorizado') return route.fulfill({ contentType: 'application/xml', body: '<nfeProc>simulado</nfeProc>' })
      if (path === '/fiscal/infra/documentos/7/danfe') return route.fulfill({ contentType: 'application/pdf', body: '%PDF-1.4 simulado' })
      unexpected.push(path); return route.abort()
    })
    try {
      await page.goto(origin + '/' + basename(root) + '/')
      await page.getByText('2 notas encontradas', { exact: true }).waitFor()
      assert(await page.getByText('Homologação · sem valor fiscal', { exact: true }).isVisible())
      assert(await page.getByText('Produção', { exact: true }).last().isVisible())
      assert.equal(await page.getByRole('button', { name: /Baixar XML/ }).count(), 1)
      await page.getByRole('button', { name: '7 / 1', exact: true }).click()
      await page.getByRole('region', { name: 'Detalhes da NF-e 7' }).waitFor()
      assert(await page.getByText('123456789012345', { exact: true }).isVisible())
      const [xml] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Baixar XML da NF-e 7' }).click()])
      assert.equal(xml.suggestedFilename(), 'nfe-7-serie-1-homologacao-autorizada.xml')
      const [pdf] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Baixar DANFE da NF-e 7' }).click()])
      assert.equal(pdf.suggestedFilename(), 'danfe-7-serie-1-homologacao.pdf')
      await page.getByRole('button', { name: 'Cancelar NF-e', exact: true }).click()
      assert(await page.getByRole('button', { name: 'Confirmar cancelamento' }).isDisabled())
      await page.getByLabel('Motivo do cancelamento').fill('Motivo sintético de homologação')
      assert(await page.getByRole('button', { name: 'Confirmar cancelamento' }).isDisabled())
      await page.getByRole('button', { name: 'Voltar', exact: true }).click()
      await page.getByRole('button', { name: 'Carta de correção', exact: true }).click()
      await page.getByLabel('Texto da correção').fill('Correção sintética para homologação')
      assert(await page.getByRole('button', { name: 'Transmitir correção' }).isDisabled())
      await page.getByRole('checkbox').check()
      await page.getByRole('button', { name: 'Transmitir correção' }).click()
      await page.getByText('Evento registrado pela SEFAZ.', { exact: true }).waitFor()
      const [eventXml] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'XML do evento' }).click()])
      assert.equal(eventXml.suggestedFilename(), 'nfe-7-evento-1-homologacao.xml')
      assert.equal(events.length, 1)
      await page.getByLabel('Ambiente').selectOption('HOMOLOGACAO')
      await page.getByLabel('Buscar nota ou cliente').fill('7')
      await page.getByLabel('Registro de').fill('2026-12-17')
      await page.getByLabel('Até', { exact: true }).fill('2026-12-18')
      await page.getByRole('button', { name: 'Buscar', exact: true }).click()
      await page.getByText('1 nota encontrada', { exact: true }).waitFor()
      assert.deepEqual(queries.at(-1), { pagina: '1', limite: '25', busca: '7', ambiente: 'HOMOLOGACAO', inicio: '2026-12-17', fim: '2026-12-18' })
      assert.equal(await page.getByRole('button', { name: '8 / 1', exact: true }).count(), 0)
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'Layout sem overflow horizontal')
      await page.getByRole('button', { name: 'Limpar', exact: true }).click()
      await page.getByText('2 notas encontradas', { exact: true }).waitFor()
      await page.getByLabel('Buscar nota ou cliente').fill('alheio')
      await page.getByRole('button', { name: 'Buscar', exact: true }).click()
      await page.getByRole('alert').filter({ hasText: 'Lista fiscal incompatível' }).waitFor()
      assert.equal(await page.getByRole('button', { name: '7 / 1', exact: true }).count(), 0)
      assert.deepEqual(unexpected, []); assert.deepEqual(errors, [])
      console.log(`${width}px: lista, ambiente, consulta inline, filtros, downloads e bloqueio de empresa divergente OK`)
    } finally { await page.close() }
  }
} finally {
  await browser?.close(); await server?.close(); await rm(root, { recursive: true, force: true })
}
