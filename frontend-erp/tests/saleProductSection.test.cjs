const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

// A venda renderizava o mesmo array products em dois blocos idênticos.
// A quantidade e o subtotal não duplicavam, mas os controles e efeitos sim.
const source = fs.readFileSync(path.join(__dirname, '../src/pages/NewSalePage.tsx'), 'utf8')
assert.equal((source.match(/<Section title="Produtos"/g) || []).length, 1)
assert.equal((source.match(/<BudgetProductRow key=\{p\.id\}/g) || []).length, 1)
assert.equal((source.match(/<RoloAccessoriesPanel\b/g) || []).length, 1)
assert.equal((source.match(/onClick=\{addProduct\}/g) || []).length, 1)
assert.equal((source.match(/products\.map\(p => productLineSubtotal\(/g) || []).length, 1)
console.log('Nova Venda: lista de produtos, acessórios, botão adicionar e cálculo únicos.')
