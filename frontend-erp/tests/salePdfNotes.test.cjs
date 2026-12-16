const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { fileURLToPath, pathToFileURL } = require('node:url')
const { registerHooks } = require('node:module')
// Resolve imports TS sem extensao como no Vite; Node 22.18+/24 suporta TS.
registerHooks({resolve(specifier, context, next) {
 if (specifier.startsWith('.') && context.parentURL?.startsWith('file:')) {
  const p=fileURLToPath(new URL(specifier,context.parentURL))
  if(!path.extname(p)&&fs.existsSync(p+'.ts'))return {url:pathToFileURL(p+'.ts').href,shortCircuit:true}
 }
 return next(specifier,context)
}})
;(async()=>{
 const {prepareBudgetPdfData}=await import('../src/services/budgetPdfData.ts')
 const note='Instalar no período da manhã.\nConfirmar as medidas com o cliente.'
 const secret='ANOTACAO INTERNA RESERVADA'
 const source={id:1,numero:'ENSAIO-PDF',cliente_id:1,parceiro_id:null,perfil_comercial:'CONSUMIDOR_FINAL',total:100,desconto:0,total_final:100,total_cliente_final:100,observacao:note,observacao_interna:secret,itens:[{descricao:'Persiana fictícia',quantidade:1,preco_unitario:100,subtotal:100,desconto:0,largura:1,altura:1,unidade:'UN'}]}
 const partner={...source,cliente_id:null,parceiro_id:2,perfil_comercial:'DECORADOR',cliente_final_nome:'Cliente fictício',total_cliente_final:120,valor_parceiro:20,percentual_parceiro:20}
 const fixtures=[['direct',source],['reseller_client',partner],['reseller_commercial',partner],['reseller_internal',partner]]
 for(const [mode,order] of fixtures){
  const pdf=prepareBudgetPdfData(order,mode,{documentKind:'sale'})
  assert.equal(pdf.saleCustomerNotes,note,mode)
  assert.ok(!pdf.notes.includes(note),mode+' nota duplicada')
  assert.equal(JSON.stringify(pdf).includes(secret),mode==='reseller_internal',mode+' segredo interno')
  assert.ok(!pdf.warnings.some(w=>w.includes('Observações livres')),mode)
  const empty=prepareBudgetPdfData({...order,observacao:'  '},mode,{documentKind:'sale'})
  assert.equal(empty.saleCustomerNotes,'')
  const long=note.repeat(200)
  assert.equal(prepareBudgetPdfData({...order,observacao:long},mode,{documentKind:'sale'}).saleCustomerNotes,long)
 }
 for(const [mode,order] of fixtures.slice(0,3)){
  assert.throws(()=>prepareBudgetPdfData({...order,observacao:'Comissão: R$ 25,00'},mode,{documentKind:'sale'}),/intern/)
 }
 const structured={...partner,pagamento_modalidade:'AVISTA',pagamento_parcelas:[{numero:1,tipo:'PARCELA',valor:120,vencimento:'2026-12-16',forma_pagamento_nome:'PIX'}]}
 const projected=prepareBudgetPdfData(structured,'reseller_client',{documentKind:'sale'})
 assert.equal(projected.saleCustomerNotes,note)
 assert.match(projected.notes,/PIX/)
 const budget=prepareBudgetPdfData(partner,'reseller_client')
 assert.equal(budget.saleCustomerNotes,undefined)
 assert.ok(!budget.notes.includes(note),'comportamento protegido de orcamento mudou')
 assert.ok(budget.warnings.some(w=>w.includes('Observações livres')))
 console.log('PDF VENDA: notas diretas, revenda, privacidade, texto longo, pagamento e orcamento aprovados.')
})().catch(e=>{console.error(e);process.exitCode=1})
