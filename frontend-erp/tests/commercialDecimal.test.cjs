const assert = require('node:assert/strict')
const { registerHooks } = require('node:module')

registerHooks({
  resolve(s,c,n) {
    try { return n(s,c) }
    catch(e) {
      if(s.startsWith('.')) {
        for(const ext of ['.ts','.tsx']) {
          try { return n(s+ext,c) } catch {}
        }
      }
      throw e
    }
  }
})

;(async()=>{
  const b = await import('../src/types/budget.ts')
  const d = await import('../src/utils/commercialDecimal.ts')

  const tests = [
    ['Arredondamento 1.005', b.roundHalfUp(1.005), 1.01],
    ['Arredondamento 2.675', b.roundHalfUp(2.675), 2.68],
    ['Arredondamento 10.125', b.roundHalfUp(10.125), 10.13],
    ['Arredondamento 27.945', b.roundHalfUp(27.945), 27.95],
    ['Arredondamento negativo', b.roundHalfUp(-1.005), -1.01],
    ['Quatro casas decimais', b.roundHalfUp(18.64565,4), 18.6457],
    ['Subtotal fracionado', b.commercialSubtotal(3,5.7583), 17.27],
    ['Subtotal metragem', b.commercialSubtotal(2.8,5.7583), 16.12],
    ['Subtotal com desconto', b.commercialSubtotal(3,10.125,0.01), 30.37],
    ['Subtotal minimo zero', b.commercialSubtotal(1,10,20), 0],
    ['Soma decimal', d.decimalSum([0.1,0.2]), 0.30],
    ['Desconto comercial', d.commercialNet(1000,50), 950],
    ['Comissao revenda', d.commercialPercentage(1000,50), 500],
    ['Comissao fracionada', d.commercialPercentage(10.05,10), 1.01],
    ['RT percentual', d.commercialPercentage(1000,10), 100],
    ['Taxa bancaria por dentro', d.commercialBankTotal(1500,7.2), 1616.38],
    ['Valor da taxa', d.commercialDifference(1616.38,1500), 116.38],
    ['Centavos fracionados', d.moneyToCents(1.005), 101],
    ['Total Eugenio', d.moneyToCents(7943.83), 794383],
    ['Parcelas Eugenio', d.decimalSum([2647.94,2647.94,2647.95]), 7943.83]
  ]

  for(const [name,actual,expected] of tests){
    assert.equal(actual,expected,name)
    console.log('PASS:',name,actual)
  }

  console.log('TOTAL:',tests.length,'TESTES APROVADOS')
})().catch(e=>{
  console.error(e)
  process.exitCode=1
})
