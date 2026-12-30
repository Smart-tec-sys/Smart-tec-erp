import { installationDrive, installationLabel } from '../utils/installationDrive'
import { moneyToCents, commercialPercentage, commercialBankTotal } from '../utils/commercialDecimal'
import type { ApiBudget,ApiBudgetItem,ApiClient } from '../types/budget'
import { externalBudgetNotes, externalItemObservation, finalItemPrices, structuredPaymentNotes, assertCustomerTextSafe, splitSaleCustomerNotes, assertSaleCustomerNotesSafe } from './budgetPdfVisibility'
export type BudgetPdfMode='direct'|'reseller_internal'|'reseller_client'|'reseller_commercial'
export type BudgetPdfContext={documentKind?:'budget'|'sale';companyName?:string;companyTradeName?:string;companyDocument?:string;companyLogo?:string;companyAddress?:string;companyPhones?:string[];companyEmail?:string;companySite?:string;warnings?:string[];client?:ApiClient;resellerName?:string;sellerName?:string;representativeName?:string}
type Item={description:string;internalCode:string;material:string;observation:string;measure:string;quantity:number;unit:string;color:string}
type PricedItem=Item&{unitPrice:number|null;discount:number|null;subtotal:number|null;lineSubtotal?:number}
type Common={documentKind?:'budget'|'sale';number:string;date:string;validity:string;commercialTable:string;company:string;companyDocument:string;companyLegalName:string;companyLogo?:string;companyAddress:string;companyPhones:string[];companyEmail:string;companySite:string;companySeller:string;customer:{name:string;document:string;phone:string;email:string;address:string};notes:string;saleCustomerNotes?:string;paymentConditions:string;warnings:string[]}
export type BudgetPdfData=Common&(
 |{mode:'reseller_client';products:PricedItem[];services:PricedItem[];finance:{kind:'customer';customerTotal:number|null}}
 |{mode:'reseller_commercial';products:PricedItem[];services:PricedItem[];reseller:string;finance:{kind:'reseller';smartTotal:number|null;resellerValue:number|null;resellerPercent:number|null;rt:number|null;rtPercent:number|null;customerTotal:number|null}}
 |{mode:'direct';products:PricedItem[];services:PricedItem[];finance:{kind:'direct';total:number|null;discount:number|null;finalTotal:number|null;linePriceBreakdown?:boolean}}
 |{mode:'reseller_internal';products:PricedItem[];services:PricedItem[];reseller:string;seller:string;representative:string;internalNotes:string;technicalNotes:string;finance:{kind:'internal';smartTotal:number|null;resellerValue:number|null;resellerPercent:number|null;rt:number|null;bankFee:number|null;customerTotal:number|null}}
)
const numeric=(value:unknown)=>value==null||value===''||!Number.isFinite(Number(value))?null:Number(value)
const date=(value?:string|null)=>value?value.slice(0,10).split('-').reverse().join('/'):'—'
const quantity=(value:unknown)=>numeric(value)??0
const formatNumber=(value:number)=>value.toLocaleString('pt-BR',{maximumFractionDigits:4})
const money=(value:number)=>value.toLocaleString('pt-BR',{style:'currency',currency:'BRL'})
const measure=(item:ApiBudgetItem)=>{
 const base=[numeric(item.largura),numeric(item.altura)].some(value=>value!=null&&value>0)?`${numeric(item.largura)?.toLocaleString('pt-BR')??'—'} x ${numeric(item.altura)?.toLocaleString('pt-BR')??'—'} m`:''
 const t=item.dados_tecnicos?.instalacao_rolo
 if(t?.modo==='INDIVIDUAL') return `${base} | Peça ${t.peca}/${t.total_pecas} · ${t.tipo==='TRANSPASSADA'?`Transpassada (${t.transpasse_cm} cm)`:'Lado a lado'}`
 return t?.tipo==='TRANSPASSADA'?`${base} por peça | Transpassada (vão ${t.largura_vao_m} m, transpasse ${t.transpasse_cm} cm)`:base
}
export function budgetFinancialVisibility(mode:BudgetPdfMode){return {itemPrices:true,internalComposition:mode==='reseller_internal',customerTotal:mode!=='direct'}}
export function prepareBudgetPdfData(budget:ApiBudget,mode:BudgetPdfMode,context:BudgetPdfContext={}):BudgetPdfData{
 if(!['direct','reseller_internal','reseller_client','reseller_commercial'].includes(mode))throw new Error('Modo de PDF inválido.')
 if((mode==='direct')!==(budget.parceiro_id==null))throw new Error('Modo de PDF incompatível com a origem do orçamento.')
 const customer=mode==='direct'?{name:budget.cliente_nome||context.client?.nome||(budget.cliente_id==null?'—':`Cliente #${budget.cliente_id}`),document:context.client?.documento||'',phone:context.client?.telefone_celular||context.client?.telefone_comercial||'',email:context.client?.email||'',address:[context.client?.logradouro,context.client?.numero,context.client?.complemento,context.client?.bairro,context.client?.cidade,context.client?.estado,context.client?.cep].filter(Boolean).join(', ')}:{name:budget.cliente_final_nome||'—',document:budget.cliente_final_documento||'',phone:budget.cliente_final_telefone||'',email:budget.cliente_final_email||'',address:budget.cliente_final_endereco||''}
 const commercialTables={CONSUMIDOR_FINAL:'Consumidor Final',VAREJO:'Varejo',DECORADOR:'Decorador'}
 const commercialTable=budget.perfil_comercial?commercialTables[budget.perfil_comercial]:'Não informada'
 const external=mode==='reseller_client'||mode==='reseller_commercial'
 if(mode==='direct')assertCustomerTextSafe([budget.observacao,...budget.itens.map(item=>item.observacao_item)])
 const paymentNotes=structuredPaymentNotes(budget)
 const alternative=(context.documentKind??'budget')==='budget'?budget.pagamento_alternativo:null
 if(alternative && (budget.observacao||'').includes('CONDICOES DE PAGAMENTO (alternativas, nao cumulativas):'))
  throw new Error('Revise as condições alternativas antigas nas observações antes de gerar o PDF.')
 if(alternative && (
  !Number.isFinite(alternative.desconto_avista_percentual) ||
  alternative.desconto_avista_percentual<0 || alternative.desconto_avista_percentual>=100 ||
  !Number.isInteger(alternative.parcelas_cartao) || alternative.parcelas_cartao<1 ||
  alternative.parcelas_cartao>24
 )) throw new Error('Condições alternativas de pagamento inválidas.')

 const cardTotal=numeric(
  budget.total_cliente_final??budget.total_final
 )
 const bankFee=budget.incluir_taxa_bancaria===true
  ? numeric(budget.valor_taxa_bancaria)
  : 0
 const base=cardTotal==null||bankFee==null
  ? null
  : moneyToCents(cardTotal)-moneyToCents(bankFee)

 const cashTotal=base==null||base<0||!alternative
  ? null
  : commercialPercentage(base/100,100-alternative.desconto_avista_percentual)
 const cashDiscount=base==null||cashTotal==null
  ? null
  : (base-moneyToCents(cashTotal))/100

 if(alternative&&(cardTotal==null||cardTotal<0||cashTotal==null||cashDiscount==null))
  throw new Error('Base das condições alternativas de pagamento inválida.')
 const cardCents=cardTotal==null?0:moneyToCents(cardTotal)
 const installmentCount=alternative?.parcelas_cartao??1
 const installmentBase=Math.floor(cardCents/installmentCount)
 const alternativeNotes=alternative&&cardTotal!=null&&cashTotal!=null&&cashDiscount!=null
  ? [
     `À vista via Pix (${alternative.desconto_avista_percentual.toLocaleString('pt-BR')}% de desconto: ${money(cashDiscount)}): ${money(cashTotal)}.`,
     `Cartão de crédito em ${installmentCount}x: ${Array.from({length:installmentCount},(_,index)=>money((index===installmentCount-1?cardCents-installmentBase*(installmentCount-1):installmentBase)/100)).join(' + ')}.`,
     `Total no cartão: ${money(cardTotal)}.`,
     'Condições alternativas, não cumulativas.'
    ].join('\n')
  : paymentNotes
 const saleNotes=context.documentKind==='sale'?splitSaleCustomerNotes(budget.observacao):null
 if(saleNotes&&mode!=='reseller_internal')assertSaleCustomerNotesSafe(saleNotes.customerNotes)
 const directNotes=[saleNotes?saleNotes.legacyPaymentNotes:budget.observacao||'',alternativeNotes].filter(Boolean).join('\n\n')
 const projection=external?externalBudgetNotes(budget,mode==='reseller_commercial',saleNotes!==null):{notes:directNotes,warnings:[]}
 if(external && alternative && paymentNotes){
  projection.notes=projection.notes.replace(
   paymentNotes,alternativeNotes
  )
 }
 const paymentConditions=alternative&&alternativeNotes!==paymentNotes?alternativeNotes:''
 if(paymentConditions)projection.notes=projection.notes.replace(paymentConditions,'').trim()
 if(external&&budget.itens.some(item=>item.observacao_item&&item.tipo_item!=='SERVICO'&&!externalItemObservation(item)))projection.warnings.push('Observações de itens sem ambiente reconhecido foram omitidas do PDF externo. Confira os ambientes antes de enviar.')
 const common:Common={documentKind:context.documentKind??'budget',number:String(budget.numero||budget.id),date:date(budget.criado_em),validity:date(budget.validade),commercialTable:external?'':commercialTable,company:context.companyTradeName?.trim()||context.companyName?.trim()||'',companyLegalName:context.companyName?.trim()||context.companyTradeName?.trim()||'',companyDocument:context.companyDocument?.trim()||'',companyLogo:context.companyLogo,companyAddress:context.companyAddress?.trim()||'',companyPhones:(context.companyPhones??[]).map(phone=>phone.trim()).filter(Boolean),companyEmail:context.companyEmail?.trim()||'',companySite:context.companySite?.trim()||'',companySeller:context.sellerName?.trim()||'',customer,notes:projection.notes,saleCustomerNotes:saleNotes?.customerNotes,paymentConditions,warnings:projection.warnings}
 const itemData=(item:ApiBudgetItem):Item=>{
  const curtain=item.modelo_tecnico?.trim().toUpperCase()==='CORTINA'?item.dados_tecnicos?.cortina:undefined
  const models:Record<string,string>={WAVE:'Wave',FRANZIDO:'Franzido',PREGA_MACHO:'Prega macho',PREGA_FEMEA:'Prega fêmea'}
  const model=curtain?.modeloPrega?models[curtain.modeloPrega]:undefined
  let description=model&&!item.descricao.toLocaleLowerCase('pt-BR').includes(model.toLocaleLowerCase('pt-BR'))?`${item.descricao} — ${model}`:item.descricao
  const install=item.tipo_item==='SERVICO'?installationDrive(item.descricao):undefined
  if(install)description=installationLabel(install)
  const drive=(item.dados_tecnicos?.fornecedor?.acionamento??item.acionamento)?.toLowerCase()
  if(item.tipo_item!=='SERVICO' && (drive==='manual'||drive==='motorizado'||drive==='motorizada')) {
    const motor=drive!=='manual'
    description=description.replace(motor?/\s*(?:[—–-]\s*)?\bmanual\b\s*$/i:/\s*(?:[—–-]\s*)?\bmotorizad[oa]\b\s*$/i,'').trim()
    if(!(motor?/\bmotorizad[oa]\b/i:/\bmanual\b/i).test(description))
      description+=motor?' — Motorizada':' — Manual'
  }
  return {internalCode:item.codigo_interno??'',description,
   material:('material' in item&&typeof item.material==='string'?item.material.trim():'')||curtain?.tecido||'',
   observation:external?externalItemObservation(item):item.observacao_item||'',measure:measure(item),quantity:quantity(item.quantidade),
   unit:curtain?'UN':item.unidade||'—',color:item.cor||curtain?.cor||''}
 }
 const products=budget.itens.filter(item=>item.tipo_item!=='SERVICO'),services=budget.itens.filter(item=>item.tipo_item==='SERVICO')
 if(mode==='reseller_client'||mode==='reseller_commercial'){
  const prices=finalItemPrices(budget)
  const projected=budget.itens.map((item,index):PricedItem=>({...itemData(item),unitPrice:prices[index]/item.quantidade,discount:null,subtotal:prices[index]}))
  const externalProducts=projected.filter((_,index)=>budget.itens[index].tipo_item!=='SERVICO')
  const externalServices=projected.filter((_,index)=>budget.itens[index].tipo_item==='SERVICO')
  if(mode==='reseller_client')return {...common,mode,products:externalProducts,services:externalServices,finance:{kind:'customer',customerTotal:numeric(budget.total_cliente_final)}}
  return {...common,mode,products:externalProducts,services:externalServices,reseller:context.resellerName||`Revenda #${budget.parceiro_id}`,finance:{kind:'reseller',smartTotal:numeric(budget.total_final),resellerValue:numeric(budget.valor_parceiro),resellerPercent:numeric(budget.percentual_parceiro),rt:budget.incluir_rt===true?numeric(budget.valor_rt):null,rtPercent:budget.incluir_rt===true&&budget.tipo_rt==='PERCENTUAL'?numeric(budget.percentual_rt):null,customerTotal:numeric(budget.total_cliente_final)}}
 }
 const priced=(item:ApiBudgetItem):PricedItem=>({...itemData(item),unitPrice:numeric(item.preco_unitario),discount:numeric(item.desconto),subtotal:numeric(item.subtotal)})
 if(mode==='direct'){
  // Orcamentos e vendas sem composicao especial mantem os valores historicos.
  if(context.documentKind==='sale'){
   const internal=numeric(budget.total_final), customer=numeric(budget.total_cliente_final)??internal
   const fee=numeric(budget.valor_taxa_bancaria)??0, rate=numeric(budget.taxa_bancaria_percentual)??0
   if(internal==null||customer==null||internal<0||customer<0)throw new Error('Total comercial da venda invalido.')
   const net=moneyToCents(internal), agreed=moneyToCents(customer), feeCents=moneyToCents(fee)
   if(agreed!==net||feeCents!==0||rate!==0){
    // Apenas a composicao direta com reserva bancaria reconciliada e aceita.
    const gross=numeric(budget.total), discount=numeric(budget.desconto)
    if(budget.incluir_taxa_bancaria!==true||budget.incluir_rt||budget.representante_id!=null||
       (numeric(budget.valor_rt)??0)!==0||(numeric(budget.valor_parceiro)??0)!==0||
       (numeric(budget.percentual_parceiro)??0)!==0||feeCents<=0||rate<=0||rate>=100||
       gross==null||discount==null||discount<0||gross<discount||
       moneyToCents(gross)-moneyToCents(discount)!==net||net+feeCents!==agreed||
       moneyToCents(commercialBankTotal(internal,rate))!==agreed||
       budget.itens.some(item=>!Number.isFinite(item.subtotal)||item.subtotal<0)||
       budget.itens.reduce((sum,item)=>sum+moneyToCents(item.subtotal),0)!==moneyToCents(gross)){
     throw new Error('Total comercial divergente da composicao salva. Revise a venda antes de gerar o PDF.')
    }
    const netShares=finalItemPrices({...budget,total_cliente_final:customer})
    const discountShares=finalItemPrices({...budget,total_cliente_final:discount})
    const projected=budget.itens.map((item,index):PricedItem=>({...itemData(item),unitPrice:null,
     discount:discountShares[index],lineSubtotal:(moneyToCents(netShares[index])+moneyToCents(discountShares[index]))/100,subtotal:netShares[index]}))
    return {...common,mode,products:projected.filter((_,i)=>budget.itens[i].tipo_item!=='SERVICO'),services:projected.filter((_,i)=>budget.itens[i].tipo_item==='SERVICO'),
     finance:{kind:'direct',total:(agreed+moneyToCents(discount))/100,discount,finalTotal:customer,linePriceBreakdown:true}}
   }
  }
  return {...common,mode,products:products.map(priced),services:services.map(priced),finance:{kind:'direct',total:numeric(budget.total),discount:numeric(budget.desconto),finalTotal:numeric(budget.total_final)}}
 }
 const technicalNotes=products.map(item=>{
  const c=item.dados_tecnicos?.cortina
  if(!c)return ''
  const r=c.result
  const opening={CENTRAL:'central, duas folhas',LATERAL_ESQUERDA:'lateral esquerda',LATERAL_DIREITA:'lateral direita',DUAS_LATERAIS:'duas laterais'}
  return [
   `${item.observacao_item||item.descricao} — ESPECIFICAÇÕES DE FABRICAÇÃO`,
   `Tecido: ${c.tecido}; cor ${c.cor}; largura do tecido ${formatNumber(c.larguraTecido)} m; ${c.possuiForro?'com forro':'sem forro'}.`,
   `Modelo ${c.modeloPrega}; fator ${formatNumber(c.fator)}; sistema ${c.sistemaWave}; abertura ${opening[c.aberturaCortina]}.`,
   `Cabeça ${c.cabecaCm} cm; barra ${c.barraCm} cm ${c.barraDupla?'dupla':'simples'}; entretela ${c.usaEntretela?c.tipoEntretela:'não utiliza'}; fixação ${c.fixacaoCortina}; trilho ${c.trilhoComCordas?'com cordas':'sem cordas'}.`,
   ...(r?[
    `Tecido: ${r.tecido.quantidade_alturas} alturas, ${formatNumber(r.tecido.consumo_por_altura_m)} m por altura; consumo ${formatNumber(r.tecido.consumo_total_ml)} ML. Entretela ${formatNumber(r.entretela.quantidade_ml)} ML.`,
    `Costureira: ${r.mao_de_obra.quantidade_alturas} alturas × ${money(r.mao_de_obra.valor_por_altura)} = ${money(r.mao_de_obra.total)}.`,
    `Rodízios: ${r.rodizios.quantidade_total_un} unidades. Wave: ${r.wave.quantidade_folhas} folhas, ${r.wave.quantidade_pontos_total} pontos, espaçamento ${r.wave.espacamento_cm??'não informado'} cm.`,
    ...(r.composicao||[]).map(component=>`${component.componente}: ${formatNumber(component.quantidade)} × R$ ${component.custo_unitario.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:4})} = ${money(component.custo_total)}${component.unidades_por_embalagem?`; embalagem ${component.unidades_por_embalagem} por ${component.custo_embalagem==null?'não informado':money(component.custo_embalagem)}`:''}.`),
   ]:[]),
   ...(c.observacaoTecnica?[c.observacaoTecnica]:[]),
  ].join('\n')
 }).filter(Boolean).join('\n\n')
 return {...common,mode,products:products.map(priced),services:services.map(priced),reseller:context.resellerName||`Revenda #${budget.parceiro_id}`,seller:context.sellerName||(budget.vendedor_id==null?'':`Funcionário #${budget.vendedor_id}`),representative:context.representativeName||(budget.representante_id==null?'':`Representante #${budget.representante_id}`),internalNotes:budget.observacao_interna||'',technicalNotes,finance:{kind:'internal',smartTotal:numeric(budget.total_final),resellerValue:numeric(budget.valor_parceiro),resellerPercent:numeric(budget.percentual_parceiro),rt:budget.incluir_rt===true?numeric(budget.valor_rt):null,bankFee:budget.incluir_taxa_bancaria===true?numeric(budget.valor_taxa_bancaria):null,customerTotal:numeric(budget.total_cliente_final)}}
}
export function budgetPdfFilename(number:string,mode:BudgetPdfMode){const safe=number.replace(/[^a-zA-Z0-9_-]/g,'-')||'sem-numero';return `Orcamento-${safe}${mode==='reseller_internal'?'-Interno-Smart-tec':mode==='reseller_commercial'?'-Revenda':mode==='reseller_client'?'-Cliente-Final':''}.pdf`}

// O nome do arquivo e independente da composicao financeira e do documento impresso.
export function commercialPdfFilename(budget:ApiBudget,mode:BudgetPdfMode,context:BudgetPdfContext,kind:'budget'|'sale'='budget'){
 const part=(value:unknown,max=48)=>String(value??'').normalize('NFKD').replace(/[\u0300-\u036f]/g,'').replace(/[^a-zA-Z0-9_-]+/g,'-').replace(/-+/g,'-').replace(/^[-_]+|[-_]+$/g,'').slice(0,max).replace(/[-_]+$/g,'')
 const number=part(String(budget.numero||budget.id).replace(kind==='sale'?/^VEN-/i:/^ORC-/i,''),32)||'sem-numero'
 const customer=part(mode==='direct'?(context.client?.nome||budget.cliente_nome):budget.cliente_final_nome)||'Cliente'
 const prefix=kind==='sale'?'Venda':'Orcamento'
 if(mode==='direct')return [prefix,number,customer].join('-')+'.pdf'
 const reseller=part(context.resellerName)||'Revenda'
 const partner=part(context.representativeName)
 const suffix=mode==='reseller_internal'?'Interno-Smart-tec':mode==='reseller_client'?'Cliente-Final':'Comercial-Revenda'
 return [prefix,number,reseller,partner,customer,suffix].filter(Boolean).join('-')+'.pdf'
}
