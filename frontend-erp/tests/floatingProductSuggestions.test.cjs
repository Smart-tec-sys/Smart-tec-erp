const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { createRequire, registerHooks } = require('node:module')
const { pathToFileURL } = require('node:url')
const root = path.resolve(__dirname, '..')
const libraryRoot = process.env.SMARTTEC_TEST_VITE_ROOT || root
const dependencyRequire = createRequire(path.join(libraryRoot, 'package.json'))
const compiled = new Map()
registerHooks({
  resolve(spec, context, next) {
    try { return next(spec, context) } catch (error) {
      if (!spec.startsWith('.') && !spec.startsWith('file:') && !spec.startsWith('node:')) return { url: pathToFileURL(dependencyRequire.resolve(spec)).href, shortCircuit: true }
      throw error
    }
  },
  load(url, context, next) {
    if (compiled.has(url)) return { format: 'module', source: compiled.get(url), shortCircuit: true }
    return next(url, context)
  },
})
;(async () => {
  const { transformWithOxc } = await import(pathToFileURL(path.join(libraryRoot, 'node_modules/vite/dist/node/index.js')))
  const filename = path.join(root, 'src/components/FloatingProductSuggestions.tsx')
  const url = pathToFileURL(filename).href
  compiled.set(url, (await transformWithOxc(fs.readFileSync(filename, 'utf8'), filename, { jsx: { runtime: 'automatic' } })).code)
  const { productSuggestionsPosition } = await import(url)
  const field = { left: 80, right: 320, width: 240, top: 100, bottom: 136 }
  const normal = productSuggestionsPosition(field, { width: 1200, height: 800 }, 120)
  assert.equal(normal.left, 80); assert.equal(normal.top, 140); assert.equal(normal.width, 320)
  const bottom = productSuggestionsPosition({ ...field, top: 700, bottom: 736 }, { width: 1200, height: 800 }, 120)
  assert.equal(bottom.top, 576, 'menu curto fica junto ao input ao abrir acima')
  const right = productSuggestionsPosition({ ...field, left: 1100, right: 1340 }, { width: 1200, height: 800 })
  assert.equal(right.left + right.width, 1192, 'não sai da borda direita')
  const narrow = productSuggestionsPosition(field, { width: 280, height: 240 })
  assert.equal(narrow.width, 264); assert.ok(narrow.top >= 8)
  assert.ok(narrow.top + Math.min(300, narrow.maxHeight) <= 232)
  const wide = productSuggestionsPosition({ ...field, width: 800 }, { width: 1200, height: 800 })
  assert.equal(wide.width, 420, 'limita largura confortável')
  console.log('Sugestões flutuantes: largura confortável, viewport estreito, borda direita e abertura acima/abaixo aprovados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
