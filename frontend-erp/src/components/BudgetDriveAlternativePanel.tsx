import { useEffect, useRef, useState } from 'react'
import { getAllProducts, getRoloMotors } from '../services/api'
import { budgetPdfCompanyId } from '../services/budgetPdf'
import { applyDriveAlternative, automaticSupplierAlternative, driveEligible, driveLabel, driveOf, generateDriveAlternative, getDriveAlternative, supplierAlternatives, type Drive, type DriveAlternative, type DriveChoice } from '../services/budgetDriveAlternative'
import { formatCurrency, type ApiBudget, type ApiProduct } from '../types/budget'
import type { RoloMotor } from '../types/rolo'
import type { BudgetPdfMode } from '../services/budgetPdfData'

type Props = { budget:ApiBudget; disabled:boolean; onBudget:(b:ApiBudget)=>void; onPdf:(mode:BudgetPdfMode, alternative:DriveAlternative)=>void }

export function BudgetDriveAlternativePanel({budget,disabled,onBudget,onPdf}:Props) {
  const [open,setOpen]=useState(false)
  const [catalog,setCatalog]=useState<ApiProduct[]>([])
  const [alternative,setAlternative]=useState<DriveAlternative|null>(null)
  const [drive,setDrive]=useState<Drive>('motorizado')
  const [choices,setChoices]=useState<Record<number,DriveChoice>>({})
  const [motors,setMotors]=useState<Record<number,RoloMotor[]>>({})
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const lock=useRef(false)
  const company=useRef<number|undefined>(undefined)
  const alive=useRef(true)
  useEffect(()=>{alive.current=true;return ()=>{alive.current=false}},[])
  const run=async (fn:()=>Promise<void>)=>{
    if(lock.current||disabled)return
    lock.current=true;setBusy(true);setError('')
    try{
      const id=await budgetPdfCompanyId()
      if(company.current!==undefined&&company.current!==id)throw new Error('A empresa ativa mudou. Reabra o orçamento.')
      company.current=id
      await fn()
      if(await budgetPdfCompanyId()!==id)throw new Error('A empresa ativa mudou. Reabra o orçamento.')
    }catch(e){if(alive.current)setError(e instanceof Error?e.message:String(e))}
    finally{lock.current=false;if(alive.current)setBusy(false)}
  }
  const eligible=budget.itens.filter(i=>driveEligible(i,catalog.find(p=>p.id===i.produto_id)))
  const targets=eligible.filter(i=>driveOf(i)!==drive)
  const start=()=>void run(async()=>{
    const [list,alt]=await Promise.all([getAllProducts(),getDriveAlternative(budget.id)])
    if(await budgetPdfCompanyId()!==company.current)return
    setCatalog(list);setAlternative(alt);setOpen(true)
    const items=budget.itens.filter(i=>driveEligible(i,list.find(p=>p.id===i.produto_id)))
    const target=items.some(i=>driveOf(i)==='manual')?'motorizado':'manual'
    setDrive(target)
    await prepare(target,list)
  })
  const prepare=async(target:Drive,list=catalog)=>{
    setDrive(target);setChoices({});setMotors({})
    const rows=budget.itens.filter(i=>driveEligible(i,list.find(p=>p.id===i.produto_id))&&driveOf(i)!==target)
    const next:Record<number,DriveChoice>={}
    const options:Record<number,RoloMotor[]>={}
    for(const row of rows){
      const p=list.find(p=>p.id===row.produto_id)!
      const item_id=row.id!
      next[item_id]={item_id}
      if(p.oferta_fornecedor){
        next[item_id].produto_id=automaticSupplierAlternative(p,supplierAlternatives(p,row,list,target))
      }else if(target==='motorizado'){
        try{
          const available=await getRoloMotors({produto_id:p.id,largura:Number(row.largura),altura:Number(row.altura),quantidade:Number(row.quantidade),cor:row.cor||undefined,perfil_comercial:budget.perfil_comercial??'VAREJO',desconto:0,acionamento:'motorizado'})
          const compatible=available.filter(m=>m.kits.length>0 && !m.carga_pendente)
          options[item_id]=compatible
          if(compatible.length===1&&compatible[0].kits.length===1){next[item_id].motor_produto_id=compatible[0].produto_id;next[item_id].kit_produto_id=compatible[0].kits[0].produto_id}
        }catch{options[item_id]=[]}
      }
    }
    if(await budgetPdfCompanyId()!==company.current)throw new Error('A empresa ativa mudou. Reabra o orçamento.')
    setChoices(next);setMotors(options)
  }
  const missing=targets.some(row=>{
    const p=catalog.find(p=>p.id===row.produto_id)
    const c=choices[row.id!]
    return !c||(p?.oferta_fornecedor?!c.produto_id:drive==='motorizado'&&(!c.motor_produto_id||!c.kit_produto_id))
  })
  const generate=()=>void run(async()=>{
    if(missing||!targets.length)return
    if(alternative&& !window.confirm('Substituir a alternativa salva por uma nova proposta? O orçamento principal não muda.'))return
    const a=await generateDriveAlternative(budget.id,{acionamento:drive,itens:targets.map(row=>choices[row.id!])})
    if(await budgetPdfCompanyId()===company.current)setAlternative(a)
  })
  const apply=()=>void run(async()=>{
    if(!alternative?.vigente||!alternative.editavel)return
    if(!window.confirm('Usar esta proposta no orçamento principal? Nenhuma venda será gerada. Confira o desconto, as parcelas e o PDF antes de aprovar.'))return
    const saved=await applyDriveAlternative(budget.id,alternative.revisao)
    if(await budgetPdfCompanyId()===company.current){onBudget(saved);setAlternative(null);setOpen(false)}
  })
  const allowed=budget.status==='EM_ABERTO'
  return <section aria-label="Alternativas de acionamento" style={{display:'grid',gap:10,marginBottom:16,padding:12,border:'1px solid #ddd',borderRadius:8}}>
    {!open?<button type="button" className="secondary-button" disabled={disabled||busy} onClick={start}>{busy?'Carregando…':'PDF Manual / Motorizado'}</button>:<>
      {alternative&&<div style={{display:'grid',gap:8}}>
        <strong>Proposta alternativa {driveLabel(alternative.acionamento)} — {formatCurrency(Number(alternative.proposta.total_cliente_final??alternative.proposta.total_final))}</strong>
        {!alternative.vigente?<p role="status">O orçamento principal mudou. Gere uma nova alternativa.</p>:<>
          <div style={{display:'flex',flexWrap:'wrap',gap:8}}>
            {budget.parceiro_id==null?<button type="button" className="secondary-button" disabled={busy||disabled} onClick={()=>onPdf('direct',alternative)}>PDF alternativa {driveLabel(alternative.acionamento)}</button>:<>
              <button type="button" className="secondary-button" disabled={busy||disabled} onClick={()=>onPdf('reseller_client',alternative)}>PDF alternativa Cliente Final</button>
              <button type="button" className="secondary-button" disabled={busy||disabled} onClick={()=>onPdf('reseller_commercial',alternative)}>PDF alternativa Revenda</button>
              <button type="button" className="secondary-button" disabled={busy||disabled} onClick={()=>onPdf('reseller_internal',alternative)}>PDF alternativa Interno</button>
            </>}
            {allowed&&alternative.editavel&&<button type="button" className="primary-button" disabled={busy||disabled} onClick={apply}>Usar esta proposta</button>}
          </div>
        </>}
      </div>}
      {allowed&&<>
        <label className="field"><span>Gerar alternativa</span><select value={drive} disabled={busy||disabled} onChange={e=>void run(()=>prepare(e.target.value as Drive))}><option value="manual">Manual</option><option value="motorizado">Motorizada</option></select></label>
        {targets.map(row=>{
          const p=catalog.find(p=>p.id===row.produto_id)!
          const id=row.id!, choice=choices[id]
          const available=p.oferta_fornecedor?supplierAlternatives(p,row,catalog,drive):[]
          return <div key={id} style={{display:'grid',gap:6}}><strong>{row.descricao}{row.ambiente?' · '+row.ambiente:''}</strong>
            {p.oferta_fornecedor?<label className="field"><span>Versão na tabela {p.oferta_fornecedor.fornecedor_nome} · {p.oferta_fornecedor.tabela_id}</span><select disabled={busy||disabled} value={choice?.produto_id||''} onChange={e=>setChoices(c=>({...c,[id]:{item_id:id,produto_id:Number(e.target.value)||undefined}}))}>
              <option value="">{available.length?'Selecione o produto correspondente':'Nenhuma versão cadastrada'}</option>{available.map(a=><option key={a.id} value={a.id}>{a.nome}{a.codigo_fornecedor?' — '+a.codigo_fornecedor:''}</option>)}</select></label>:
              drive==='motorizado'?<label className="field"><span>Motor e conjunto compatíveis</span><select value={choice?.motor_produto_id&&choice?.kit_produto_id?`${choice.motor_produto_id}:${choice.kit_produto_id}`:''} disabled={busy||disabled} onChange={e=>{
                const [motorId,kitId]=e.target.value.split(':').map(Number)
                const m=motors[id]?.find(m=>m.produto_id===motorId)
                const kit=m?.kits.find(k=>k.produto_id===kitId)
                setChoices(c=>({...c,[id]:{item_id:id,motor_produto_id:kit?m?.produto_id:undefined,kit_produto_id:kit?.produto_id}}))
              }}><option value="">{motors[id]?.length?'Selecione':'Nenhum motor compatível disponível'}</option>{(motors[id]||[]).flatMap(m=>m.kits.map(k=><option value={`${m.produto_id}:${k.produto_id}`} key={`${m.produto_id}:${k.produto_id}`}>{m.nome} — {k.nome}</option>))}</select></label>:<small>Recalcular fabricação manual.</small>}
          </div>
        })}
        {!targets.length&&<small>Nenhum produto com versão de acionamento diferente disponível para esta opção.</small>}
        <small>Outros produtos e serviços permanecem iguais. Os preços negociados dos itens alterados são recalculados; os descontos fixos são preservados. Confira as observações e condições de pagamento no PDF.</small>
        <button type="button" className="secondary-button" disabled={busy||disabled||missing||!targets.length} onClick={generate}>{busy?'Processando…':'Calcular e salvar alternativa'}</button>
      </>}
      <button type="button" className="secondary-button" disabled={busy||disabled} onClick={()=>setOpen(false)}>Fechar alternativas</button>
    </>}
    {error&&<p role="alert" className="api-message error">{error}</p>}
  </section>
}
