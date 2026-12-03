const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { registerHooks } = require('node:module')

const compiled = new Map()
registerHooks({
  load(url, context, next) {
    if (compiled.has(url)) return { format: 'module', source: compiled.get(url), shortCircuit: true }
    return next(url, context)
  },
})

;(async () => {
  const { transformWithOxc } = await import('vite')
  const inputPath = path.join(__dirname, '../src/components/ZeroNumberInput.tsx')
  compiled.set(pathToFileURL(inputPath).href, (await transformWithOxc(
    fs.readFileSync(inputPath, 'utf8'), inputPath, { jsx: { runtime: 'automatic' } },
  )).code)
  const { completeDecimalValue, zeroInputValue, validDecimalText } = await import(pathToFileURL(inputPath))
  const { localToday, addCivilDays } = await import(pathToFileURL(path.join(__dirname, '../src/utils/civilDate.ts')))
  for (const [text, expected] of [['0', 0], ['0,70', .7], ['0.70', .7], ['-0,70', -.7], ['12', 12]]) {
    assert.equal(completeDecimalValue(text), expected)
  }
  for (const text of ['', '0,', '0.', '-', '+', '1,2,3']) assert.equal(completeDecimalValue(text), undefined)
  assert.equal(zeroInputValue('0'), '0')
  assert.equal(zeroInputValue('0,'), '0,')
  assert.equal(zeroInputValue(0), '')
  assert.equal(validDecimalText('0,70', 0, 100, 2), true)
  assert.equal(validDecimalText('0.70', 0, 100, 2), true)
  assert.equal(validDecimalText('', 0, 100, 2, true), true)
  assert.equal(validDecimalText('', 0, 100, 2), false)
  assert.equal(validDecimalText('0,', 0, 100, 2), false)
  assert.equal(validDecimalText('100,01', 0, 100, 2), false)
  assert.equal(validDecimalText('0,001', 0, 100, 2), false)
  assert.equal(validDecimalText('0,0100', 0, 100, 2), true)
  assert.equal(validDecimalText('-0,70', -1, 100, 2), true)
  assert.equal(localToday(new Date(2026, 11, 2, 23, 45)), '2026-12-02')
  assert.equal(addCivilDays('2026-12-02', 30), '2027-01-01')
  assert.equal(addCivilDays('2024-02-28', 1), '2024-02-29')
  assert.throws(() => addCivilDays('2026-02-30', 1), /inválida/)
  console.log('Datas civis e estados decimais aprovados.')
})().catch(error => { console.error(error); process.exitCode = 1 })
