const assert=require('node:assert/strict')
const test=require('node:test')
const fs=require('node:fs')
const path=require('node:path')
const {registerHooks}=require('node:module')
const {pathToFileURL}=require('node:url')
const base=path.join(__dirname,'../src')
const compiled=new Map()
registerHooks({
 resolve(spec,ctx,next){try{return next(spec,ctx)}catch(e){if(spec.startsWith('.')&&!path.extname(spec)){try{return next(spec+'.ts',ctx)}catch{return next(spec+'.tsx',ctx)}}throw e}},
 load(url,ctx,next){if(compiled.has(url))return {format:'module',source:compiled.get(url),shortCircuit:true};return next(url,ctx)}
})
const loadPayment=(async()=>{
 const {transformWithOxc}=await import('vite')
 const file=path.join(base,'components/BudgetPaymentSection.tsx')
 const source=fs.readFileSync(file,'utf8')
  .replace("import { useEffect, useMemo, useState } from 'react'","const useEffect=()=>{}, useMemo=fn=>fn(), useState=initial=>[Array.isArray(initial)?[{id:1,nome:'PIX'},{id:2,nome:'Cartão crédito'}]:initial,()=>{}]")
  .replace("import { listFinanceRecords, type FinanceRecord } from '../services/api'","const listFinanceRecords=()=>Promise.resolve([]); type FinanceRecord={id:number;nome:string}")
  .replace("import { ZeroNumberInput } from './ZeroNumberInput'","const ZeroNumberInput=()=>null")
 const url=pathToFileURL(file).href
 compiled.set(url,(await transformWithOxc(source,file,{jsx:{runtime:'automatic'}})).code)
 return import(url)
})()
function traverse(node,match){
 if(Array.isArray(node))return node.flatMap(n=>traverse(n,match))
 if(!node || typeof node!=='object')return []
 return [...(match(node)?[node]:[]),...traverse(node.props?.children,match)]
}
test('gera PIX de entrada e cartão no saldo, inclusive centavo ímpar e data da entrega',async()=>{
 const {BudgetPaymentSection,paymentPlanIsConsistent}=await loadPayment
 const total=7454.71
 let state={mode:'ENTRADA_SALDO',count:3,intervalDays:30,firstDueDate:'2026-12-31',saldoDueDate:'2027-01-15',defaultPaymentMethodId:1,saldoPaymentMethodId:2,installments:[]}
 const render=()=>BudgetPaymentSection({total,value:state,onChange:next=>{state=next}})
 const generate=traverse(render(),x=>x.type==='button'&&x.props.children==='Gerar parcelas')[0]
 assert.equal(generate.props.disabled,false)
 generate.props.onClick()
 assert.deepEqual(state.installments,[{numero:1,tipo:'ENTRADA',valor:3727.35,vencimento:'2026-12-31',forma_pagamento_id:1},{numero:2,tipo:'SALDO',valor:3727.36,vencimento:'2027-01-15',forma_pagamento_id:2}])
 assert.equal(paymentPlanIsConsistent(total,state),true)
 const valueInput=traverse(render(),x=>typeof x.props?.onValueChange==='function'&&x.props.step==='0.01'&&x.props.min==='0.01')[0]
 valueInput.props.onValueChange(3000)
 assert.equal(state.installments[1].valor,4454.71)
 assert.equal(paymentPlanIsConsistent(total,state),true)
 state.installments[0].vencimento='2027-01-16'
 assert.equal(paymentPlanIsConsistent(total,state),false)
 state.firstDueDate='';state.saldoDueDate=''
 assert.equal(traverse(render(),x=>x.type==='button'&&x.props.children==='Gerar parcelas')[0].props.disabled,true)
})
test('hidratação da venda mantém identidade e valores sem recalcular',async()=>{
 const {saleAsBudget}=await import(pathToFileURL(path.join(base,'utils/saleEditAdapter.ts')).href)
 const sale={id:35,numero:'VEN-000035',perfil_comercial:'VAREJO',total:'6865.79',desconto:'0',total_final:'6865.79',total_cliente_final:'7454.71',pagamento_modalidade:'PARCELADO',pagamento_parcelas:[{valor:'2484.90'}],itens:[{id:12,descricao:'Rolô',quantidade:'1',largura:'2',altura:'3',area:'6',preco_unitario:'6865.79',desconto:'0',subtotal:'6865.79',dados_tecnicos:{comercial:{origem:'FABRICACAO'}}}]}
 const adapted=saleAsBudget(sale)
 assert.equal(adapted.total_cliente_final,7454.71)
 assert.equal(adapted.itens[0].id,12)
 assert.equal(adapted.itens[0].subtotal,6865.79)
 assert.deepEqual(adapted.itens[0].dados_tecnicos,sale.itens[0].dados_tecnicos)
 assert.equal(adapted.pagamento_parcelas[0].valor,2484.90)
})
