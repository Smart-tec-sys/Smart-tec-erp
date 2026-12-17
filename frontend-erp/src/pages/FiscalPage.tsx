import { getApiAuthHeaders } from '../services/auth'
import { indexProduct, normalizeProductSearch } from './productFilters'
import { useEffect, useRef, useState } from 'react'
import { getAllProducts } from '../services/api'
import type { ApiProduct } from '../types/budget'
import { useAuthSession } from '../components/AuthGate'
import { getFiscalEmpresa, getFiscalProduto, patchFiscalEmpresa, patchFiscalProduto } from '../services/fiscal'
import type { FiscalEmpresaDados, FiscalProdutoDados } from '../services/fiscal'
import './FiscalPage.css'
import { NfeGestaoClickPreview } from './NfeGestaoClickPreview'

type Secao = 'empresa' | 'produto' | 'nfe' | 'configuracoes' | 'confirmacao'

type Field = { id:string; label:string; placeholder?:string }
const companyFields:Field[] = [
  {id:'inscricao_estadual',label:'Inscrição Estadual (IE)'},
  {id:'inscricao_municipal',label:'Inscrição Municipal (IM)'},
  {id:'cnae_principal',label:'CNAE principal (7 dígitos)'},
  {id:'regime_especial_tributacao',label:'Regime especial de tributação'},
  {id:'crt',label:'CRT (1 a 4)'},
  {id:'uf',label:'UF',placeholder:'SP'},
  {id:'municipio_codigo_ibge',label:'Código IBGE do município',placeholder:'3550308'},
  {id:'cidade',label:'Cidade'},
  {id:'cep',label:'CEP (8 dígitos)'},
  {id:'logradouro',label:'Logradouro'},
  {id:'numero',label:'Número'},
  {id:'bairro',label:'Bairro'},
  {id:'complemento',label:'Complemento'},
]
const productFields:Field[] = [
  {id:'ncm',label:'NCM (8 dígitos)'},{id:'cfop_padrao_saida',label:'CFOP de saída (4 dígitos)'},
  {id:'cest',label:'CEST (7 dígitos)'},{id:'origem_mercadoria',label:'Origem (0 a 8)'},
  {id:'cst_icms',label:'CST ICMS'},{id:'csosn',label:'CSOSN'},
  {id:'cst_pis',label:'CST PIS'},{id:'cst_cofins',label:'CST COFINS'},
  {id:'cst_ibs_cbs',label:'CST IBS/CBS'},{id:'cclass_trib_ibs_cbs',label:'cClassTrib IBS/CBS'},
]
const emptyCompany: FiscalEmpresaDados = {
  inscricao_estadual:null,inscricao_municipal:null,cnae_principal:null,regime_especial_tributacao:null,
  informacoes_complementares:null,crt:null,uf:null,municipio_codigo_ibge:null,cidade:null,
  cep:null,logradouro:null,numero:null,bairro:null,complemento:null,serie_nfe:null,ambiente:'HOMOLOGACAO',
}
const emptyProduct: FiscalProdutoDados = {
  ncm:null,cfop_padrao_saida:null,cest:null,origem_mercadoria:null,cst_icms:null,csosn:null,
  cst_pis:null,cst_cofins:null,cst_ibs_cbs:null,cclass_trib_ibs_cbs:null,
}

type FiscalPageProps = {
  modoHomologacao?: boolean
  secaoInicial?: 'empresa' | 'nfe'
}

export function FiscalPage({ modoHomologacao = false, secaoInicial = 'empresa' }: FiscalPageProps = {}) {
  const session = useAuthSession()
  const canEdit = modoHomologacao || session?.empresa.papel === 'OWNER' || session?.empresa.papel === 'ADMIN'
  const companyId=modoHomologacao ? 999 : session?.empresa.id
  const [tab,setTab]=useState<Secao>(secaoInicial)
  const [company,setCompany]=useState<FiscalEmpresaDados>(emptyCompany)
  const [emitente,setEmitente]=useState({razao_social:'',nome_fantasia:'',documento:''})
  const [product,setProduct]=useState<FiscalProdutoDados>(emptyProduct)
  const [selectedId,setSelectedId]=useState<number|null>(null)
  const selectionVersion = useRef(0)
  useEffect(() => () => { selectionVersion.current += 1 }, [companyId])
  const [catalog,setCatalog]=useState<ApiProduct[]>([])
  const [query,setQuery]=useState('')
  const [catalogLoading,setCatalogLoading]=useState(false)
  const [productLoading,setProductLoading]=useState(false)
  const [catalogError,setCatalogError]=useState('')
  const [loading,setLoading]=useState(false)
  const [saving,setSaving]=useState(false)
  const [error,setError]=useState('')
  const [message,setMessage]=useState('')
  const [demoProductsSaved,setDemoProductsSaved]=useState<Record<number,FiscalProdutoDados>>({})

  useEffect(()=>{
    let active=true
    setCompany(emptyCompany)
    setEmitente({razao_social:'',nome_fantasia:'',documento:''})
    setProduct(emptyProduct)
    setSelectedId(null)
    setProductLoading(false)
    setCatalog([])
    setLoading(true)
    setError('')
    if (modoHomologacao) {
      setEmitente({razao_social:'Empresa de Demonstração Ltda.',nome_fantasia:'Smart-tec — Exemplo',documento:'11.222.333/0001-81'})
      setCompany({...emptyCompany,uf:'SP',cidade:'Cidade Fictícia',logradouro:'Rua Demonstração',numero:'10',bairro:'Centro',cep:'01001000',municipio_codigo_ibge:'3550308',serie_nfe:1})
      setLoading(false)
      return () => {active=false}
    }
    getFiscalEmpresa(companyId).then(r=>{if(active){setCompany(r.dados);setEmitente({razao_social:r.razao_social||'',nome_fantasia:r.nome_fantasia||'',documento:r.documento||''})}}).catch(e=>{if(active)setError(String(e.message||e))}).finally(()=>{if(active)setLoading(false)})
    return()=>{active=false}
  },[companyId,modoHomologacao])

  useEffect(()=>{
    if(tab!=='produto')return
    if(modoHomologacao){
      setCatalog([
        {id:101,nome:'Persiana Rolô de demonstração',codigo_interno:'DEMO-RL-101'},
        {id:202,nome:'Cortina Wave de demonstração',codigo_interno:'DEMO-CW-202'},
        {id:303,nome:'Persiana Romana de demonstração',codigo_interno:'DEMO-RM-303'},
      ] as ApiProduct[])
      return
    }
    let active=true
    setCatalogLoading(true)
    setCatalogError('')

    async function carregarCatalogo() {
      const empresa = (await getApiAuthHeaders())['X-Empresa-ID']
      if (!empresa || empresa !== String(companyId)) {
        throw new Error('Empresa ativa nao identificada.')
      }
      const produtos = await getAllProducts()
      if ((await getApiAuthHeaders())['X-Empresa-ID'] !== empresa) {
        throw new Error('Empresa ativa mudou. Reabra a pagina.')
      }
      return produtos
    }

    carregarCatalogo()
      .then(p=>{if(active)setCatalog(p)})
      .catch(e=>{if(active)setCatalogError(String(e.message||e))})
      .finally(()=>{if(active)setCatalogLoading(false)})

    return()=>{active=false}
  },[tab,companyId,modoHomologacao])

  function abrirSecao(secao: Secao) {
    setTab(secao)
    setError('')
    setMessage('')
  }

  async function selectProduct(id:number){
    const version = ++selectionVersion.current
    setError('');setMessage('');setSelectedId(null);setProduct(emptyProduct);setProductLoading(true)
    if(modoHomologacao){setProduct(demoProductsSaved[id]??emptyProduct);setSelectedId(id);setProductLoading(false);return}
    try{
      const result=await getFiscalProduto(id,companyId)
      if(selectionVersion.current===version){setProduct(result.dados);setSelectedId(id)}
    }
    catch(e){if(selectionVersion.current===version)setError(e instanceof Error?e.message:'Falha ao carregar produto.')}
    finally{if(selectionVersion.current===version)setProductLoading(false)}
  }
  async function saveCompany(){
    if(!canEdit)return
    setSaving(true);setError('');setMessage('')
    if(modoHomologacao){setMessage('Prévia: preenchimento simulado somente nesta tela. Nada foi enviado a um banco.');setSaving(false);return}
    try{const result=await patchFiscalEmpresa(company,companyId);setCompany(result.dados);setEmitente({razao_social:result.razao_social||'',nome_fantasia:result.nome_fantasia||'',documento:result.documento||''});setMessage('Cadastro fiscal da empresa salvo.')}
    catch(e){setError(e instanceof Error?e.message:'Erro ao salvar.')}
    finally{setSaving(false)}
  }
  async function saveProduct(){
    if(!canEdit||selectedId===null)return
    setSaving(true);setError('');setMessage('')
    if(modoHomologacao){setDemoProductsSaved(v=>({...v,[selectedId]:{...product}}));setMessage('Prévia: produto simulado apenas na memória desta página, sem banco.');setSaving(false);return}
    try{const result=await patchFiscalProduto(selectedId,product,companyId);setProduct(result.dados);setMessage('Classificação fiscal do produto salva.')}
    catch(e){setError(e instanceof Error?e.message:'Erro ao salvar.')}
    finally{setSaving(false)}
  }
  const selectedProduct = selectedId === null ? undefined : catalog.find(p => p.id === selectedId)
  const terms = normalizeProductSearch(query).split(' ').filter(Boolean)
  const matches = query.trim().length >= 2
    ? catalog.map(indexProduct).filter(({ product, text }) =>
        terms.every(term => `${text} ${product.id}`.includes(term))
      ).map(item => item.product).slice(0, 20)
    : []

  const secoes = [
    ['nfe', 'NF-e'],
    ['produto', 'Tributação dos produtos'],
    ['empresa', 'Dados da empresa'],
  ] as const
  const secaoAtiva = tab === 'configuracoes' || tab === 'confirmacao' ? 'nfe' : tab

  return <main className="fiscal-v1">
    <header className="fiscal-v1-head">
      <h1>NF-e e cadastros fiscais</h1>
    </header>
    {modoHomologacao && <p className="fiscal-v1-warning" role="status">Prévia com dados fictícios.</p>}
    <nav className="fiscal-v1-tabs" aria-label="Seções do Fiscal">
      {secoes.map(([value, label]) =>
        <button key={value} type="button" aria-pressed={secaoAtiva===value} onClick={()=>abrirSecao(value)}>
          {label}
        </button>
      )}
    </nav>
    {error&&<p className="fiscal-v1-error" role="alert">{error}</p>}
    {message&&<p className="fiscal-v1-success" role="status">{message}</p>}
    {tab==='nfe' ? <>
      <section className="fiscal-v1-panel">
        <h2>Emissão de NF-e</h2>
        {modoHomologacao ? <p>Prévia de homologação com dados fictícios.</p> : <>
          <p>Abra a venda e escolha a opção de NF-e para preparar, emitir ou consultar a nota.</p>
          <a className="fiscal-v1-save fiscal-v1-sales-link" href="#/vendas">Ir para vendas</a>
        </>}
        <details className="fiscal-v1-setup fiscal-v1-setup-compact">
          <summary>Configurações e conferência cadastral</summary>
          <button className="fiscal-v1-add" type="button" onClick={()=>abrirSecao('configuracoes')}>Configurações de homologação</button>
          <button className="fiscal-v1-add" type="button" onClick={()=>abrirSecao('confirmacao')}>Conferir dados fiscais</button>
        </details>
      </section>
      {modoHomologacao && <details className="fiscal-v1-setup">
        <summary>Prévia dos campos da NF-e</summary>
        <NfeGestaoClickPreview />
      </details>}
    </>
      : tab==='configuracoes' ? <section className="fiscal-v1-panel">
        <h2>Configurações de NF-e</h2>
        <div className="fiscal-v1-grid">
          <label><span>Ambiente</span><input readOnly value="Homologação (sem valor fiscal)" /></label>
          <label><span>Série de NF-e — homologação</span><input
            type="number" min={1} max={899} disabled={loading||saving||!canEdit}
            value={company.serie_nfe??''} placeholder="1"
            onChange={e=>setCompany(v=>({...v,serie_nfe:e.target.value?Number(e.target.value):null}))}/></label>

        </div>
        <label className="fiscal-v1-multiline"><span>Informações complementares padrão da NF-e</span>
          <textarea rows={4} maxLength={2000} disabled={loading||saving||!canEdit}
            value={company.informacoes_complementares??''}
            onChange={e=>setCompany(v=>({...v,informacoes_complementares:e.target.value||null}))}
            placeholder="Texto padrão, sujeito à revisão fiscal"/></label>
        <p className="fiscal-v1-muted">Dados salvos apenas como cadastro preparatório. Não reservam número nem calculam tributos.</p>
        <div className="fiscal-v1-tabs">
          <button type="button" className="fiscal-v1-save" disabled={loading||saving||!canEdit}
            onClick={saveCompany}>{saving?'Salvando...':'Salvar configurações'}</button>
          <button type="button" onClick={()=>abrirSecao('confirmacao')}>Conferir pendências</button>
        </div>
      </section>
      : tab==='confirmacao' ? <section className="fiscal-v1-panel">
        <h2>Confirmação e pendências</h2>
        <p>Conferência cadastral inicial. A situação de emissão é verificada no documento da venda.</p>
        <ul className="fiscal-v1-review">
          <li>{emitente.documento?'✓':'○'} CNPJ do emitente</li>
          <li>{emitente.razao_social?'✓':'○'} Razão social</li>
          <li>{company.inscricao_estadual?'✓':'○'} Inscrição Estadual ou situação a confirmar</li>
          <li>{company.cnae_principal?'✓':'○'} CNAE principal</li>
          <li>{company.crt?'✓':'○'} CRT confirmado pela contabilidade</li>
          <li>{company.cep&&company.logradouro&&company.numero&&company.bairro&&company.cidade&&company.uf?'✓':'○'} Endereço completo</li>
          <li>{company.serie_nfe?'✓':'○'} Série de homologação</li>
          <li>○ XML, tributação e autorização SEFAZ: conferência por documento</li>
        </ul>
        <button type="button" className="fiscal-v1-add" onClick={()=>abrirSecao('empresa')}>Revisar dados da empresa</button>
      </section>
      : tab==='empresa'?<section className="fiscal-v1-panel">
      <h2>Emitente</h2><p>Os dados são específicos da empresa ativa, sem alterar outras empresas.</p>
      <div className="fiscal-v1-grid fiscal-v1-company-identification">
        <label><span>CNPJ do emitente</span><input readOnly value={emitente.documento} placeholder="CNPJ do cadastro da empresa"/><small>Vinculado ao cadastro central da empresa.</small></label>
        <label><span>Razão social</span><input readOnly value={emitente.razao_social} placeholder="Razão social cadastrada"/><small>Edite no cadastro da empresa, não na NF-e.</small></label>
        <label><span>Nome fantasia</span><input readOnly value={emitente.nome_fantasia} placeholder="Nome fantasia cadastrado"/></label>
      </div>
      <div className="fiscal-v1-grid">{companyFields.map(field=><label key={field.id}>
        <span>{field.label}</span>
        <input disabled={loading||saving||!canEdit} placeholder={field.placeholder||''}
          inputMode={field.id==='serie_nfe'?'numeric':undefined}
          value={String(company[field.id as keyof FiscalEmpresaDados]??'')}
          onChange={e=>setCompany(v=>({...v,[field.id]:field.id==='serie_nfe'?(e.target.value?Number(e.target.value):null):(e.target.value||null)}))}/>
      </label>)}</div>
      <button type="button" className="fiscal-v1-save" disabled={loading||saving||!canEdit} onClick={saveCompany}>{saving?'Salvando...':'Salvar dados fiscais'}</button>
    </section>:<section className="fiscal-v1-panel">
      <h2>Classificação fiscal por produto</h2>
      {selectedId === null && <>
      {modoHomologacao && <div className="fiscal-v1-sample-products"><strong>Produtos de exemplo — clique para conferir a tributação</strong><div className="fiscal-v1-matches">{catalog.map(p=><button type="button" key={p.id} onClick={()=>{void selectProduct(p.id);setQuery(p.nome)}}>{p.nome} · #{p.id}</button>)}</div></div>}
      <label className="fiscal-v1-product-search"><span>Buscar pelo nome ou código</span>
        <input value={query} onChange={e=>{selectionVersion.current += 1;setQuery(e.target.value);setProductLoading(false);setError('')}} placeholder="Ex.: Rolô BK Nápoles" />
      </label>
      {catalogLoading && <p role="status">Carregando produtos...</p>}
      {productLoading && <p role="status">Consultando classificação fiscal…</p>}
      {catalogError && <p role="alert">{catalogError}</p>}
      {!productLoading && !catalogLoading && !catalogError && query.trim().length>=2 && matches.length===0 &&
        <p className="fiscal-v1-muted">Nenhum produto encontrado.</p>}
      {!productLoading && matches.length>0&&<div className="fiscal-v1-matches">{matches.map(p=><button type="button" key={p.id}
        onClick={()=>{void selectProduct(p.id);setQuery(p.nome)}}>{p.nome} · #{p.id}</button>)}</div>}
      </>}
      {selectedId!==null&&<>
        <div className="fiscal-v1-selected-product">
          <div><strong>{selectedProduct?.nome || `Produto #${selectedId}`}</strong><small>Código #{selectedId}</small></div>
          <button className="fiscal-v1-add" type="button" disabled={saving} onClick={()=>{selectionVersion.current += 1;setSelectedId(null);setProduct(emptyProduct);setQuery('');setMessage('');setError('')}}>Trocar produto</button>
        </div>
        <div className="fiscal-v1-grid">{productFields.filter(field => !['cst_ibs_cbs','cclass_trib_ibs_cbs','cest'].includes(field.id)).map(field=><label key={field.id}>
          <span>{field.label}</span><input disabled={loading||saving||!canEdit} value={product[field.id as keyof FiscalProdutoDados]??''}
            onChange={e=>setProduct(v=>({...v,[field.id]:e.target.value||null}))}/>
        </label>)}</div>
        <details className="fiscal-v1-setup fiscal-v1-setup-compact">
          <summary>CEST e IBS/CBS (quando aplicável)</summary>
          <div className="fiscal-v1-grid">{productFields.filter(field => ['cst_ibs_cbs','cclass_trib_ibs_cbs','cest'].includes(field.id)).map(field=><label key={field.id}>
            <span>{field.label}</span><input disabled={loading||saving||!canEdit} value={product[field.id as keyof FiscalProdutoDados]??''}
              onChange={e=>setProduct(v=>({...v,[field.id]:e.target.value||null}))}/>
          </label>)}</div>
        </details>
        <button type="button" className="fiscal-v1-save" disabled={loading||saving||!canEdit} onClick={saveProduct}>{saving?'Salvando...':'Salvar classificação fiscal'}</button>
      </>}
    </section>}
  </main>
}

