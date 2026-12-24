// Geração real de PDF em Chromium, com APIs modernas ausentes/falhando como em
// navegadores móveis antigos. Imagens sintéticas; nenhuma chamada ao ERP.
import assert from 'node:assert/strict'
import { createServer as createHttpServer } from 'node:http'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { basename, join } from 'node:path'
import { createRequire } from 'node:module'
import { createServer } from 'vite'
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.FISCAL_PLAYWRIGHT_MODULE || 'playwright')
const root = await mkdtemp(join(process.cwd(), 'pdf-logo-smoke-'))
const origin = 'http://127.0.0.1:4175'
const apiOrigin = 'http://127.0.0.1:4176'
let browser, server
try {
  await writeFile(join(root, 'index.html'), '<!doctype html><html lang="pt-BR"><meta charset="utf-8"><title>Teste PDF</title><body>Teste isolado</body></html>')
  server = await createServer({ server: { host: '127.0.0.1', port: 4175, strictPort: true, hmr: false } })
  await server.listen()
  browser = await chromium.launch({ headless: true, ...(process.env.FISCAL_CHROMIUM_EXECUTABLE ? { executablePath: process.env.FISCAL_CHROMIUM_EXECUTABLE } : {}) })
  const fixtures = {}
  for (const scenario of ['desktop', 'celular-api-ausente', 'celular-decodificacao-falha']) {
    const mobile = scenario !== 'desktop'
    const page = await browser.newPage(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1366, height: 900 } })
    const failures = []
    page.on('pageerror', error => failures.push(error.message))
    await page.route('**/*', async route => {
      const url = new URL(route.request().url())
      if (url.origin === origin) return route.continue()
      if (url.origin === apiOrigin && fixtures[url.pathname]) return route.fulfill({
        body: fixtures[url.pathname].body, contentType: fixtures[url.pathname].type,
        headers: { 'Access-Control-Allow-Origin': origin, 'Cache-Control': 'no-store' }
      })
      failures.push('URL externa não permitida: ' + url.origin)
      return route.abort()
    })
    try {
      if (mobile) await page.addInitScript(mode => {
        AbortSignal.timeout = undefined
        window.createImageBitmap = mode === 'celular-api-ausente' ? undefined : async () => { throw new Error('Decodificador indisponível') }
      }, scenario)
      await page.goto(origin + '/' + basename(root) + '/')
      if (!Object.keys(fixtures).length) {
        const encoded = await page.evaluate(() => {
          const canvas = document.createElement('canvas')
          canvas.width = 100; canvas.height = 50
          const ctx = canvas.getContext('2d')
          ctx.fillStyle = '#163c68'; ctx.fillRect(0, 0, 100, 50)
          ctx.fillStyle = '#e85642'; ctx.fillRect(10, 10, 80, 30)
          return Object.fromEntries(['png','jpeg','webp'].map(extension => [extension, canvas.toDataURL('image/' + extension)]))
        })
        for (const [extension, data] of Object.entries(encoded)) {
          assert.ok(data.startsWith('data:image/' + extension + ';base64,'))
          fixtures['/logo.' + extension] = { body: Buffer.from(data.split(',')[1], 'base64'), type: 'image/' + extension }
        }
      }
      const outcomes = await page.evaluate(async apiUrl => {
        const { loadCompanyLogo, generateBudgetPdf } = await import('/src/services/budgetPdf.ts')
        const budget = { id: 1, numero: 'TESTE', cliente_id: 1, perfil_comercial: 'CONSUMIDOR_FINAL', criado_em: '2026-12-24T12:00:00',
          validade: '2026-12-31', total: 160, desconto: 0, total_final: 160, total_cliente_final: 160,
          itens: [{ tipo_item: 'PRODUTO', descricao: 'Produto sintetico', quantidade: 1, unidade: 'UN', largura: 1, altura: 1, preco_unitario: 160, desconto: 0, subtotal: 160 }] }
        const result = []
        for (const extension of ['png','jpeg','webp']) {
          const companyLogo = await loadCompanyLogo('/logo.' + extension, apiUrl)
          const png = new Image()
          png.src = companyLogo
          await new Promise((resolve, reject) => { if (png.complete && png.naturalWidth) resolve(); else { png.onload = resolve; png.onerror = reject } })
          for (const kind of ['budget','sale']) {
            const blob = await generateBudgetPdf(budget, 'direct', { companyName: 'Empresa teste', companyLogo, documentKind: kind })
            const pdfText = new TextDecoder('latin1').decode(await blob.arrayBuffer())
            result.push({ extension, kind, image: /\/Subtype\s*\/Image/.test(pdfText), embeddedDimensions: /\/Width\s+100\b/.test(pdfText) && /\/Height\s+50\b/.test(pdfText), width: png.naturalWidth, height: png.naturalHeight, pdf: pdfText.startsWith('%PDF-') })
          }
        }
        return result
      }, apiOrigin)
      assert.equal(outcomes.length, 6)
      for (const outcome of outcomes) {
        assert.ok(outcome.pdf && outcome.image && outcome.embeddedDimensions, JSON.stringify(outcome))
        assert.equal(outcome.width, 100); assert.equal(outcome.height, 50)
      }
      assert.deepEqual(failures, [])
      console.log(scenario + ': PNG/JPEG/WebP incorporados em 6 PDFs reais (venda e orçamento).')
    } finally { await page.close() }
  }
  // Reprodução do incidente real: a imagem exibida em Configurações usa
  // uma requisição no-cors cacheável. Só as respostas com Origin recebem
  // os cabeçalhos CORS na API. Não usar page.route aqui: desabilita o cache.
  const mediaPath = '/media/empresas/1/logo-teste.jpg'
  const hits = []
  const mediaServer = createHttpServer((req, res) => {
    if (new URL(req.url, apiOrigin).pathname !== mediaPath) { res.writeHead(404).end(); return }
    hits.push({ url: req.url, origin: req.headers.origin })
    res.setHeader('Content-Type', 'image/jpeg')
    res.setHeader('Cache-Control', 'public, max-age=86400')
    if (req.headers.origin === origin) {
      res.setHeader('Access-Control-Allow-Origin', origin)
      res.setHeader('Vary', 'Origin')
    }
    res.end(fixtures['/logo.jpeg'].body)
  })
  await new Promise((resolve, reject) => { mediaServer.once('error', reject); mediaServer.listen(4176, '127.0.0.1', resolve) })
  const cachePage = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
  try {
    await cachePage.goto(origin + '/' + basename(root) + '/')
    const cached = await cachePage.evaluate(async ({ apiOrigin, mediaPath }) => {
      const path = apiOrigin + mediaPath
      const image = new Image()
      document.body.append(image)
      await new Promise((ok, fail) => { image.onload = ok; image.onerror = fail; image.src = path })
      let originalFailed = false
      try { await fetch(path, { mode: 'cors', credentials: 'omit' }) }
      catch (error) { originalFailed = error instanceof TypeError }
      const { loadCompanyLogo, generateBudgetPdf } = await import('/src/services/budgetPdf.ts')
      const logo = await loadCompanyLogo(mediaPath, apiOrigin)
      const budget = { id: 1, numero: 'TESTE', cliente_id: 1, perfil_comercial: 'CONSUMIDOR_FINAL', criado_em: '2026-12-24T12:00:00',
        validade: '2026-12-31', total: 160, desconto: 0, total_final: 160, total_cliente_final: 160,
        itens: [{ tipo_item: 'PRODUTO', descricao: 'Produto sintetico', quantidade: 1, unidade: 'UN', largura: 1, altura: 1, preco_unitario: 160, desconto: 0, subtotal: 160 }] }
      const pdfs = []
      for (const documentKind of ['budget','sale']) {
        const blob = await generateBudgetPdf(budget, 'direct', { companyName: 'Empresa teste', companyLogo: logo, documentKind })
        const pdfText = new TextDecoder('latin1').decode(await blob.arrayBuffer())
        pdfs.push(pdfText.startsWith('%PDF-') && /\/Subtype\s*\/Image/.test(pdfText) && /\/Width\s+100\b/.test(pdfText) && /\/Height\s+50\b/.test(pdfText))
      }
      return { originalFailed, logoOnScreen: image.naturalWidth === 100, pdfs }
    }, { apiOrigin, mediaPath })
    assert.deepEqual(cached, { originalFailed: true, logoOnScreen: true, pdfs: [true, true] })
    assert.deepEqual(hits, [{ url: mediaPath, origin: undefined }, { url: mediaPath + '?pdf-logo=1', origin }])
    console.log('Cache móvel: logo na tela, Failed to fetch reproduzido; PDF de venda e orçamento corrigidos.')
  } finally { await cachePage.close(); await new Promise(resolve => mediaServer.close(resolve)) }
} finally {
  await browser?.close(); await server?.close(); await rm(root, { recursive: true, force: true })
}
