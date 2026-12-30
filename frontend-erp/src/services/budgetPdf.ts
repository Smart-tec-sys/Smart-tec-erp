import { createElement } from 'react'
import { pdf } from '@react-pdf/renderer'
import type { ApiBudget } from '../types/budget'
import { BudgetPdfDocument } from '../components/budgetPdf/BudgetPdfDocument'
import { commercialPdfFilename, prepareBudgetPdfData } from './budgetPdfData'
import type { BudgetPdfMode,BudgetPdfContext } from './budgetPdfData'
export type { BudgetPdfMode,BudgetPdfContext } from './budgetPdfData'
export async function generateBudgetPdf(budget:ApiBudget,mode:BudgetPdfMode,context:BudgetPdfContext={}):Promise<Blob>{
 const data=prepareBudgetPdfData(budget,mode,context)
 const blob=await pdf(createElement(BudgetPdfDocument,{data})).toBlob()
 if(blob.type!=='application/pdf'||blob.size===0)throw new Error('Não foi possível gerar um PDF válido.')
 return blob
}
// O PDF precisa receber os bytes da logo (PNG incorporado), não uma URL remota.
// Safari/iOS e alguns WebViews Android não implementam AbortSignal.timeout
// ou não conseguem decodificar certos arquivos via createImageBitmap.
async function fetchLogo(url:URL):Promise<Blob>{
 const controller=typeof AbortController==='function'?new AbortController():undefined
 let timer:ReturnType<typeof setTimeout>|undefined
 try{
  return await Promise.race([
   (async()=>{
    // A <img> da tela pode ter armazenado a resposta pública sem os
    // cabeçalhos CORS. O PDF precisa de uma resposta legível pelo JS.
    const response=await fetch(url,{method:'GET',mode:'cors',credentials:'omit',cache:'no-store',...(controller?{signal:controller.signal}:{})})
    if(!response.ok)throw new Error(`Logo indisponível (HTTP ${response.status}).`)
    return await response.blob()
   })(),
   new Promise<never>((_,reject)=>{timer=setTimeout(()=>{controller?.abort();reject(new Error('Tempo limite ao carregar a logo.'))},20000)})
  ])
 }finally{if(timer!==undefined)clearTimeout(timer)}
}
function normalizeLogo(source:CanvasImageSource,width:number,height:number):string{
 if(!width||!height||width*height>25000000)throw new Error('Dimensões da logo inválidas.')
 const scale=Math.min(1,800/Math.max(width,height))
 const canvas=document.createElement('canvas')
 canvas.width=Math.max(1,Math.round(width*scale));canvas.height=Math.max(1,Math.round(height*scale))
 const context=canvas.getContext('2d')
 if(!context)throw new Error('Não foi possível preparar a logo.')
 context.drawImage(source,0,0,canvas.width,canvas.height)
 const png=canvas.toDataURL('image/png')
 if(!png.startsWith('data:image/png;base64,')||png.length<30)throw new Error('Não foi possível incorporar a logo.')
 return png
}
async function decodeLogoWithImage(blob:Blob):Promise<string>{
 const objectUrl=URL.createObjectURL(blob)
 let image:HTMLImageElement|undefined
 let timer:ReturnType<typeof setTimeout>|undefined
 try{
  image=document.createElement('img')
  const loaded=image
  await new Promise<void>((resolve,reject)=>{
   loaded.onload=()=>resolve()
   loaded.onerror=()=>reject(new Error('Não foi possível decodificar a logo.'))
   timer=setTimeout(()=>reject(new Error('Tempo limite ao decodificar a logo.')),10000)
   loaded.src=objectUrl
  })
  return normalizeLogo(loaded,loaded.naturalWidth,loaded.naturalHeight)
 }finally{
  if(timer!==undefined)clearTimeout(timer)
  if(image){image.onload=null;image.onerror=null;image.removeAttribute('src')}
  URL.revokeObjectURL(objectUrl)
 }
}
export async function loadCompanyLogo(path:string,apiUrl:string):Promise<string>{
 const url=new URL(path,apiUrl)
 if(!['http:','https:'].includes(url.protocol))throw new Error('Endereço de logo inválido.')
 // Separar a URL do PDF da URL exibida em Configurações/sidebar, mesmo
 // diante de caches intermediários. Não modificar URLs externas/assinadas.
 if(url.origin===new URL(apiUrl).origin&&url.pathname.startsWith('/media/')&&!url.search)url.searchParams.set('pdf-logo','1')
 const blob=await fetchLogo(url)
 if(!['image/png','image/jpeg','image/webp'].includes(blob.type)||blob.size===0||blob.size>5*1024*1024)throw new Error('Logo inválida.')
 // O caminho existente permanece disponível em desktop. Se a API não
 // existir ou falhar, decodificar a mesma imagem com o elemento HTML img.
 if(typeof createImageBitmap==='function'){
  let bitmap:ImageBitmap|undefined
  try{
   bitmap=await createImageBitmap(blob)
   return normalizeLogo(bitmap,bitmap.width,bitmap.height)
  }catch{/* fallback compatível com Safari/celular */}
  finally{bitmap?.close?.()}
 }
 return await decodeLogoWithImage(blob)
}
export async function loadBudgetPdfContext(budget:ApiBudget,mode:BudgetPdfMode):Promise<BudgetPdfContext>{
 const api=await import('./api')
 const empresaId=await budgetPdfCompanyId()
 const internal=mode==='reseller_internal'
 const resellerDocument=internal||mode==='reseller_commercial'
 let clients,resellers,sellers,representatives,company
 try{
  [clients,resellers,sellers,representatives,company]=await Promise.all([
   mode!=='direct'||budget.cliente_id==null?Promise.resolve([]):api.getClients(),
   mode==='direct'||budget.parceiro_id==null?Promise.resolve([]):resellerDocument?api.getCommercialPartners():api.getCommercialPartners().catch(()=>[]),
   budget.vendedor_id==null?Promise.resolve([]):api.getFuncionariosCadastro(),
   mode==='direct'||budget.representante_id==null?Promise.resolve([]):internal?api.getRepresentatives():api.getRepresentatives().catch(()=>[]),
   api.getCurrentCompany()
  ])
 }catch{throw new Error('Não foi possível carregar os dados da empresa ou dos cadastros para o PDF. Tente novamente.')}
 if(await budgetPdfCompanyId()!==empresaId)throw new Error('A empresa ativa mudou. Abra novamente o orçamento.')
 if(company.id!==empresaId)throw new Error('Empresa ativa não encontrada para gerar o PDF.')
 const client=clients.find(item=>item.id===budget.cliente_id)
 const reseller=resellers.find(item=>item.id===budget.parceiro_id)
 const seller=sellers.find(item=>item.id===budget.vendedor_id)
 const representative=representatives.find(item=>item.id===budget.representante_id)
 if((mode==='direct'&&budget.cliente_id!=null&&!client)||(resellerDocument&&budget.parceiro_id!=null&&!reseller)||(internal&&budget.vendedor_id!=null&&!seller)||(internal&&budget.representante_id!=null&&!representative))throw new Error('Cadastro vinculado ao orçamento não encontrado. Confira os dados antes de gerar o PDF.')
 const publicProfile=company.perfil_publico??{}
 const context:BudgetPdfContext={
  client,resellerName:reseller?.nome,sellerName:seller?String(seller.nome??''):undefined,
  representativeName:representative?.nome,companyName:company.nome,
  companyTradeName:company.nome_fantasia??undefined,
  companyDocument:company.documento??undefined,
  companyAddress:[publicProfile.logradouro,publicProfile.numero,publicProfile.complemento,publicProfile.bairro,publicProfile.cidade,publicProfile.estado,publicProfile.cep].filter(Boolean).join(', '),
  companyPhones:[publicProfile.telefone_comercial,publicProfile.telefone_celular].filter((phone,index,phones):phone is string=>{
    if(typeof phone!=='string'||!phone.trim())return false
    const key=phone.replace(/\D/g,'')||phone.trim().toLowerCase()
    return phones.findIndex(other=>typeof other==='string'&&(other.replace(/\D/g,'')||other.trim().toLowerCase())===key)===index
  }),
  companyEmail:publicProfile.email??undefined,companySite:publicProfile.site??undefined,
  warnings:[],
 }
 if(company.logo_url){
  try{context.companyLogo=await loadCompanyLogo(company.logo_url,api.apiConfig.baseUrl)}
  catch(error){
   const reason=error instanceof Error?error.message:'Falha desconhecida'
   context.warnings?.push(`A logo da empresa não pôde ser carregada (${reason}). Verifique a logo nas Configurações; o PDF foi gerado sem ela.`)
  }
 }
 return context
}
export async function budgetPdfCompanyId():Promise<number>{
 const auth=await import('./auth')
 if(auth.authEnabled){
  const empresaId=auth.getEmpresaId()
  if(empresaId==null)throw new Error('Empresa ativa não encontrada para gerar o PDF.')
  return empresaId
 }
 const headers=await auth.getApiAuthHeaders()
 const empresaId=Number(headers['X-Empresa-ID'])
 if(!Number.isInteger(empresaId)||empresaId<=0)throw new Error('Empresa local não configurada para gerar o PDF.')
 return empresaId
}
export async function prepareSavedBudgetPdf(id:number,mode:BudgetPdfMode){
 const api=await import('./api')
 const empresaId=await budgetPdfCompanyId()
 let budget:ApiBudget
 try{budget=await api.getBudget(id)}
 catch{throw new Error('Não foi possível recarregar o orçamento salvo. Tente novamente.')}
 if(await budgetPdfCompanyId()!==empresaId)throw new Error('A empresa ativa mudou. Abra novamente o orçamento.')
 // Validar o modo antes de consultas auxiliares ou geração.
 const {budgetDrive,driveLabel}=await import('./budgetDriveAlternative')
 const drive=budgetDrive(budget)
 const pdfBudget=drive?{...budget,numero:`${budget.numero} — ${driveLabel(drive)}`}:budget
 const projection=prepareBudgetPdfData(pdfBudget,mode)
 const context=await loadBudgetPdfContext(budget,mode)
 if(await budgetPdfCompanyId()!==empresaId)throw new Error('A empresa ativa mudou. Abra novamente o orçamento.')
 const blob=await generateBudgetPdf(pdfBudget,mode,context)
 if(await budgetPdfCompanyId()!==empresaId)throw new Error('A empresa ativa mudou. Abra novamente o orçamento.')
 return {budget,blob,warnings:[...(context.warnings??[]),...projection.warnings],filename:commercialPdfFilename(budget,mode,context).replace(/\.pdf$/i,drive?`-${driveLabel(drive)}.pdf`:".pdf")}
}
export async function prepareAlternativeBudgetPdf(id:number,mode:BudgetPdfMode,revisao:string){
 const empresaId=await budgetPdfCompanyId()
 const {getDriveAlternative,driveLabel}=await import('./budgetDriveAlternative')
 const alt=await getDriveAlternative(id)
 if(await budgetPdfCompanyId()!==empresaId || !alt?.vigente || alt.revisao!==revisao || alt.proposta.id!==id)
   throw new Error('A alternativa ou empresa ativa mudou. Reabra o orçamento.')
 // Diferenciar o PDF do mesmo número sem inventar outro orçamento.
 const budget={...alt.proposta, numero:`${alt.proposta.numero} — ${driveLabel(alt.acionamento)}`}
 const projection=prepareBudgetPdfData(budget,mode)
 const context=await loadBudgetPdfContext(budget,mode)
 if(await budgetPdfCompanyId()!==empresaId)throw new Error('A empresa ativa mudou. Reabra o orçamento.')
 const blob=await generateBudgetPdf(budget,mode,context)
 if(await budgetPdfCompanyId()!==empresaId)throw new Error('A empresa ativa mudou. Reabra o orçamento.')
 return {budget,blob,warnings:[...(context.warnings??[]),...projection.warnings],filename:commercialPdfFilename(alt.proposta,mode,context).replace(/\.pdf$/i,`-${driveLabel(alt.acionamento)}.pdf`)}
}
export function downloadBudgetPdf(blob:Blob,filename:string){
 const url=URL.createObjectURL(blob),link=document.createElement('a')
 link.href=url;link.download=filename;document.body.appendChild(link);link.click();link.remove()
 // Retain the URL until the browser has consumed the download request.
 setTimeout(()=>URL.revokeObjectURL(url),60000)
}
