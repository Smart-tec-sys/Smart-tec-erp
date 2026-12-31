import { individualizarRolo, instalacaoRoloValida } from '../utils/roloInstallation'
import { montarItemTroca, trocaTecidoValida } from '../utils/technicalSimulation'
import { commercialSubtotal } from '../types/budget'
import { commercialNet } from '../utils/commercialDecimal'
import { localToday } from '../utils/civilDate'
import { decimalSum, commercialPercentage, commercialBankTotal, commercialDifference } from '../utils/commercialDecimal'
import { roundHalfUp } from '../types/budget'
import { commercialDisplayText } from '../utils/commercialDisplay'
import { curtainKey } from "../types/budget"
import { technicalItemData } from '../utils/technicalSimulation'
import { ZeroNumberInput } from '../components/ZeroNumberInput'
import { selectZeroOnFocus } from '../utils/selectZeroOnFocus'
import { CommercialRegistrationDialog, CREATE_COMMERCIAL_VALUE, type CommercialRegistration } from '../components/CommercialRegistrationDialog'
import { ArrowLeft, ChevronLeft, ChevronRight, FileText, PackagePlus, Plus, ReceiptText, Truck, WalletCards, X, Loader2, LayoutDashboard } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { lazy, Suspense } from 'react'
import { romanaKind, romanaKey, type RomanaState } from '../types/romana'
import { romanaTetoKind, romanaTetoKey, romanaTetoPrecoManualPendente, type RomanaTetoState } from '../types/romana_teto'
import { roloKind, roloKey, normalizeRoloDrive, type RoloState } from '../types/rolo'
import { doubleVisionKind, doubleVisionKey, type DoubleVisionState } from '../types/double_vision'
import { BudgetProductRow } from '../components/BudgetProductRow'
import { BudgetClientPicker } from '../components/BudgetClientPicker'
import { CadastroClienteDialog } from './CadastrosPage'
import { RoloAccessoriesPanel } from '../components/RoloAccessoriesPanel'
import { createRoloAccessoryProduct } from '../utils/roloAccessory'
import { BudgetServiceRow } from '../components/BudgetServiceRow'
import { BudgetSummary } from '../components/BudgetSummary'
import { saleAsBudget } from '../utils/saleEditAdapter'
import { BudgetPaymentSection, paymentPlanIsConsistent, type BudgetPaymentState } from '../components/BudgetPaymentSection'
import { createBudget, getAllProducts, getBudget, getOrder, editOrder, getClients, updateBudget, createProduct, getProductGroups, getProductUnits, convertBudgetToOrder, getCommercialPartners, getRepresentatives, getFuncionariosCadastro, getCurrentCompany, type ApiOrder, type ApiCommercialPartner, type ApiRepresentative, type CadastroRecord } from '../services/api'
import { listarServicos, precoServicoParaAltura, type Servico } from '../services/servicos'
import { acionamentoItemFornecedor, precoUnitarioFornecimento, applySuggestedProductPrice, commercialPrice, emptyProduct, parseDecimal, productLineSubtotal, profileLabel, formatClientCompletenessMessage, getClientCompleteness, formatProductCompletenessMessage, getProductCompleteness, type ApiBudget, type ApiClient, type ApiProduct, type BudgetPayload, type BudgetProduct, type BudgetService, type CommercialProfile } from '../types/budget'
import type { CurtainState } from '../types/budget'

const SaleEditDialog = lazy(() => import('../components/SaleEditDialog').then(module => ({default:module.SaleEditDialog})))

type Props={onBack:()=>void; budgetId?:number|null; saleId?:number; onSaved:(id:number,mode:'created'|'updated')=>void; onConverted?:()=>void}
const CREATE_CLIENT_VALUE = '__CREATE_CLIENT__'
const CREATE_PRODUCT_VALUE = '__CREATE_PRODUCT__'

export function NewBudgetPage({onBack,budgetId,saleId,onSaved,onConverted}:Props){
  const editingSale = saleId != null
  const editingExisting = editingSale || budgetId != null
  const [originalSale,setOriginalSale]=useState<ApiOrder|null>(null)
  const [limitedEdit,setLimitedEdit]=useState(false)
  const [saleDate,setSaleDate]=useState(''),[deadline,setDeadline]=useState(''),[saleChannel,setSaleChannel]=useState('')
  const [today] = useState(localToday())
  const [catalog,setCatalog]=useState<ApiProduct[]>([]),[clients,setClients]=useState<ApiClient[]>([])
  const [serviceCatalog,setServiceCatalog]=useState<Servico[]>([]),[serviceCatalogError,setServiceCatalogError]=useState('')
  const [productGroups,setProductGroups]=useState<string[]>([]),[productUnits,setProductUnits]=useState<string[]>([])

  const effectiveProductUnits = useMemo(() => {
    if (productUnits.length > 0) return productUnits
    const units = catalog
      .map(p => p.unidade_venda?.trim() || p.unidade?.trim() || '')
      .filter(u => u.length > 0)
      .filter((u, i, arr) => arr.indexOf(u) === i)
      .sort((a, b) => a.localeCompare(b, 'pt-BR'))
    return units
  }, [productUnits, catalog])
  const [clientId,setClientId]=useState(0),[profile,setProfile]=useState<CommercialProfile>('VAREJO'),[status,setStatus]=useState('EM_ABERTO'),[validity,setValidity]=useState(today),[observation,setObservation]=useState(''),[internalObservation,setInternalObservation]=useState('')
  const currentProfile = useRef(profile)
  currentProfile.current = profile
  const [products,setProducts]=useState<BudgetProduct[]>([emptyProduct(1)]),[services,setServices]=useState<BudgetService[]>([]),[discount,setDiscount]=useState(0),[freight]=useState(0)
  const [loading,setLoading]=useState(true),[saving,setSaving]=useState(false),[error,setError]=useState(''),[saved,setSaved]=useState<ApiBudget|null>(null)
  const [converting,setConverting]=useState(false)
  const [convertedOrder,setConvertedOrder]=useState<ApiOrder|null>(null)
  const [showClientModal,setShowClientModal]=useState(false)
  const [showProductModal,setShowProductModal]=useState(false)
  const [editingProductId,setEditingProductId]=useState<number|null>(null)
  const [productForm,setProductForm]=useState({nome:'',grupo_produto:'',unidade_venda:'',valor_custo:''})
  const [productModalError,setProductModalError]=useState('')
  const [productModalSaving,setProductModalSaving]=useState(false)
  const [isSummaryCollapsed,setIsSummaryCollapsed]=useState(false)
  const [validationAttempted,setValidationAttempted]=useState(false)
  const [profileConfirmed,setProfileConfirmed]=useState(false)

  const [partners,setPartners]=useState<ApiCommercialPartner[]>([])
  const [commercialRegistration, setCommercialRegistration] = useState<CommercialRegistration | null>(null)
  const [representatives,setRepresentatives]=useState<ApiRepresentative[]>([])
  const [sellers,setSellers]=useState<CadastroRecord[]>([])
  const [sellerId,setSellerId]=useState<number|null>(null)

  const [partnerId,setPartnerId]=useState<number|null>(null)
  const [partnerPercent,setPartnerPercent]=useState(0)

  // FASE 10I.2 - PROTOTIPO VISUAL
  // Estes dados ainda nao sao persistidos.
  const [showPartnerRepresentative,setShowPartnerRepresentative]=useState(false)
  const [partnerFinalClient,setPartnerFinalClient]=useState('')
  const [partnerFinalClientFull,setPartnerFinalClientFull]=useState(false)

  const [partnerFinalDocument,setPartnerFinalDocument]=useState('')
  const [partnerFinalPhone,setPartnerFinalPhone]=useState('')
  const [partnerFinalEmail,setPartnerFinalEmail]=useState('')
  const [partnerFinalAddress,setPartnerFinalAddress]=useState('')

  // Fase 10I.1 - visual para aprovação.
  // Estes campos ainda NÃO são persistidos no backend.
  const [partnerRepresentativeName,setPartnerRepresentativeName]=useState('')
  const [partnerRepresentativeRole,setPartnerRepresentativeRole]=useState('')
  const [partnerClientFinalName,setPartnerClientFinalName]=useState('')
  const [showPartnerClientFull,setShowPartnerClientFull]=useState(false)
  const [partnerClientDocument,setPartnerClientDocument]=useState('')
  const [partnerClientPhone,setPartnerClientPhone]=useState('')
  const [partnerClientEmail,setPartnerClientEmail]=useState('')
  const [partnerClientAddress,setPartnerClientAddress]=useState('')
  const [saleType,setSaleType]=useState<
    'DIRETA'|'PARCEIRO'
  >('DIRETA')

  const [includeRt,setIncludeRt]=useState(false)
  const [representativeId,setRepresentativeId]=useState<number|null>(null)
  const [showDirectRepresentative,setShowDirectRepresentative]=useState(false)
  const [rtType,setRtType]=useState<'VALOR_FIXO'|'PERCENTUAL'>('VALOR_FIXO')
  const [rtValue,setRtValue]=useState(0)
  const [rtPercent,setRtPercent]=useState(0)

  const [includeBankFee,setIncludeBankFee]=useState(false)
  const [bankFeePercent,setBankFeePercent]=useState(0)
  const [payment,setPayment]=useState<BudgetPaymentState>({mode:'',count:2,intervalDays:30,firstDueDate:today,defaultPaymentMethodId:0,installments:[]})
  const [paymentAlternative,setPaymentAlternative]=useState<NonNullable<ApiBudget['pagamento_alternativo']>|null>(null)
  const paymentAlternativeTouched=useRef(false)
  const paymentCompanyId=useRef<number|null>(null)
  const [companyDefaultsReady,setCompanyDefaultsReady]=useState(editingExisting)

  const selectedClient = clients.find(c => c.id === clientId)
  const completeness = selectedClient ? getClientCompleteness(selectedClient) : null
  useEffect(()=>{
    if(editingExisting)return
    let active=true
    void getCurrentCompany().then(company=>{
      if(active){
        paymentCompanyId.current=company.id
        if(!paymentAlternativeTouched.current && company.padrao_pagamento_smarttec) setPaymentAlternative({desconto_avista_percentual:5,parcelas_cartao:3})
        setCompanyDefaultsReady(true)
      }
    }).catch(error=>{
      if(active)setError(`Não foi possível carregar os padrões de pagamento da empresa: ${error instanceof Error?error.message:String(error)}`)
    })
    return ()=>{active=false}
  },[editingExisting])

  useEffect(()=>{
    void (async()=>{
      try{
        const [partnerRows,representativeRows,sellerRows]=await Promise.all([
          getCommercialPartners(),
          getRepresentatives(),
          getFuncionariosCadastro(),
        ])

        setPartners(partnerRows)
        setRepresentatives(representativeRows)
        setSellers(sellerRows)
      }catch(e){
        console.error(
          'Falha ao carregar parceiro/representante',
          e
        )
      }
    })()
  },[])

  const carregarCabecalho=(b:ApiBudget)=>{
        setPartnerFinalClient(b.cliente_final_nome ?? '')
        setPartnerFinalDocument(b.cliente_final_documento ?? '')
        setPartnerFinalPhone(b.cliente_final_telefone ?? '')
        setPartnerFinalEmail(b.cliente_final_email ?? '')
        setPartnerFinalAddress(b.cliente_final_endereco ?? '')
        setPartnerFinalClientFull(Boolean(b.cliente_final_documento || b.cliente_final_telefone || b.cliente_final_email || b.cliente_final_endereco))

        setPartnerId(
          b.parceiro_id ?? null
        )

        setSaleType(
          b.parceiro_id
            ? 'PARCEIRO'
            : 'DIRETA'
        )

        setPartnerPercent(
          Number(b.percentual_parceiro ?? 0)
        )

        setIncludeRt(
          Boolean(b.incluir_rt)
        )

        setRepresentativeId(b.representante_id ?? null)
        setShowDirectRepresentative(Boolean(b.representante_id && !b.parceiro_id))
        setShowPartnerRepresentative(Boolean(b.representante_id && b.parceiro_id))

        setSellerId(
          b.vendedor_id ?? null
        )

        setRtType(
          b.tipo_rt==='PERCENTUAL'
            ? 'PERCENTUAL'
            : 'VALOR_FIXO'
        )

        setRtValue(
          Number(b.valor_rt ?? 0)
        )

        setRtPercent(
          Number(b.percentual_rt ?? 0)
        )

        setIncludeBankFee(
          Boolean(b.incluir_taxa_bancaria)
        )

        setBankFeePercent(
          Number(b.taxa_bancaria_percentual ?? 0)
        )
  }
 useEffect(()=>{let cancelado=false;void listarServicos('',false).then(items=>{if(!cancelado)setServiceCatalog(items)}).catch(e=>{if(!cancelado)setServiceCatalogError(e instanceof Error?e.message:String(e))});return()=>{cancelado=true}},[])
 const carregarItens=(b:ApiBudget,p:ApiProduct[])=>{
if(b.itens.some(i=>!i.id))throw new Error('Documento contém item sem identidade persistida; não é possível editá-lo com segurança.');
const pp=b.itens.filter(i=>i.tipo_item==='PRODUTO').map((i,index)=>{const found=p.find(x=>x.id===i.produto_id);
return{...emptyProduct(index+1),historico:i,instalacaoRolo:i.dados_tecnicos?.instalacao_rolo,ofertaFornecedor:found?.oferta_fornecedor,substituicaoTecido:i.dados_tecnicos?.tipo_fornecimento==='SUBSTITUICAO_TECIDO',romanaKind:found?romanaKind(found):undefined,romanaTetoKind:found?romanaTetoKind(found):undefined,roloKind:found?roloKind(found):undefined,doubleVisionKind:found?doubleVisionKind(found):undefined,environment:i.ambiente??'',comandoManual:i.dados_tecnicos?.rolo?.comando_manual,motorProdutoId:i.dados_tecnicos?.rolo?.motor_produto_id??undefined,kitProdutoId:i.dados_tecnicos?.rolo?.kit_produto_id??undefined,incluirKitInstalacao:i.dados_tecnicos?.rolo?.incluir_kit_instalacao??true,motorPrice:i.dados_tecnicos?.comercial?.preco_unitario_motor_negociado??i.dados_tecnicos?.comercial?.preco_unitario_motor_sugerido,motorPriceManual:i.dados_tecnicos?.comercial?.preco_unitario_motor_manual??false,motorSuggestedPrice:i.dados_tecnicos?.comercial?.preco_unitario_motor_sugerido,acessorioRolo:i.dados_tecnicos?.acessorio_rolo?.vinculo==='AMBIENTE',productId:i.produto_id||null,product:found?.nome||i.descricao,code:i.codigo_interno||'',family:found?.familia_tecnica||'',groupTechnical:i.grupo_tecnico||'',modelTechnical:i.modelo_tecnico||'',unit:i.unidade||'',color:i.cor||'',details:i.observacao_item||'',quantity:Number(i.quantidade),width:String(i.largura).replace('.',','),height:String(i.altura).replace('.',','),price:Number(i.preco_unitario),priceManual:i.preco_unitario_manual??true,suggestedPrice:i.preco_unitario_sugerido??undefined,discount:Number(i.desconto),acionamento:found?.oferta_fornecedor || i.dados_tecnicos?.tipo_fornecimento === 'FORNECEDOR_SOB_MEDIDA' || i.dados_tecnicos?.tipo_fornecimento === 'FORNECEDOR_PRONTO' ? i.acionamento || undefined : found && roloKind(found) ? normalizeRoloDrive(i.acionamento ?? (roloKind(found)==='MOTORIZADA'?'motorizado':'manual')) : undefined,acao_acionamento:i.dados_tecnicos?.romana_teto?.acionamento,lado_comando:i.dados_tecnicos?.romana_teto?.lado_comando,comprimento_bastao:i.dados_tecnicos?.romana_teto?.comprimento_bastao_m?.toString(),comprimento_corrente_sem_fim:i.dados_tecnicos?.romana_teto?.comprimento_corrente_sem_fim_m?.toString(),curtain:i.dados_tecnicos?.cortina ? {...i.dados_tecnicos.cortina,simulationKey:undefined,result:undefined,error:undefined} : undefined}});
setProducts(pp.length?pp:[emptyProduct(1)]);
setServices(b.itens.filter(i=>i.tipo_item==='SERVICO').map((i,index)=>({id:index+1,historico:i,serviceId:i.servico_id??null,service:i.descricao,details:i.observacao_item||'',quantity:Number(i.quantidade),unit:i.unidade||'UN',heightCm:Number(i.altura||0)*100,value:Number(i.preco_unitario),priceManual:i.dados_tecnicos?.comercial?.preco_unitario_manual??!i.servico_id,discount:Number(i.desconto)})));
 }
 useEffect(()=>{let active=true;setLoading(true);void(async()=>{try{const [p,c,source,g,u]=await Promise.all([getAllProducts(),getClients(),editingSale?getOrder(saleId!):budgetId?getBudget(budgetId):Promise.resolve(null),getProductGroups(),getProductUnits()]);
if(!active)return;
const sale=editingSale?source as ApiOrder:null;
if(sale){
  if(sale.id!==saleId || !['ABERTO','EM_ABERTO'].includes(String(sale.status||'').toUpperCase()) || sale.producao_aprovado_em || sale.producao_liberado_em)throw new Error('A venda não permite edição completa neste estado.');
  setOriginalSale(sale);setSaleDate(sale.data_venda||'');setDeadline(sale.prazo_entrega||'');setSaleChannel(sale.canal_venda||'');
}
const b=sale?saleAsBudget(sale):source as ApiBudget|null;
setCatalog(p);
setClients(c);
setProductGroups(g);
setProductUnits(u);
setInternalObservation(b?.observacao_interna??'');
if(!editingExisting)setClientId(0);
if(b){carregarCabecalho(b);if(b.perfil_comercial){setProfile(b.perfil_comercial);
setProfileConfirmed(true)}else{setProfileConfirmed(false);
setError('Orçamento sem tabela comercial. Selecione a tabela antes de salvar.')}setClientId(b.cliente_id ?? 0);
setStatus(b.status);
setValidity(b.validade||today);
setObservation(b.observacao||'');
setDiscount(Number(b.desconto));
setPayment({mode:b.pagamento_modalidade??'',count:b.pagamento_numero_parcelas??2,intervalDays:b.pagamento_intervalo_dias??30,firstDueDate:b.pagamento_parcelas?.[0]?.vencimento??b.pagamento_primeiro_vencimento??today,defaultPaymentMethodId:b.pagamento_parcelas?.[0]?.forma_pagamento_id??0,saldoPaymentMethodId:b.pagamento_modalidade==='ENTRADA_SALDO'?b.pagamento_parcelas?.[1]?.forma_pagamento_id:undefined,saldoDueDate:b.pagamento_modalidade==='ENTRADA_SALDO'?b.pagamento_parcelas?.[1]?.vencimento:undefined,installments:b.pagamento_parcelas??[]});
setPaymentAlternative(b.pagamento_alternativo??null);
carregarItens(b,p);
setSaved(b)}}catch(e){if(active)setError(e instanceof Error?e.message:String(e))}finally{if(active)setLoading(false)}})();return()=>{active=false}},[budgetId,saleId])
  useEffect(()=>{
    setProducts(rows=>rows.map(row=>{
      const found=catalog.find(p=>p.id===row.productId)
      if(!found)return row
      const next={...row,romanaKind:romanaKind(found),romanaTetoKind:romanaTetoKind(found),roloKind:roloKind(found),doubleVisionKind:doubleVisionKind(found)}
      if (row.historico && !row.recalcular) return next
      return next.romanaKind || next.romanaTetoKind || next.roloKind || next.doubleVisionKind || next.curtain
        ? next : applySuggestedProductPrice(next,commercialPrice(found,profileLabel[profile]))
    }))
  },[profile,catalog])
  const onRomana = useCallback((id:number, state:RomanaState) => {
    setProducts(rows => rows.map(row => row.id === id && (!row.historico || row.recalcular) && state.key === romanaKey(row,profileLabel[currentProfile.current]) ? {...applySuggestedProductPrice(row,state.result?.preco_unitario), romana:state} : row))
  }, [])
  const onRomanaTeto = useCallback((id:number, state:RomanaTetoState) => {
    setProducts(rows => rows.map(row => row.id === id && (!row.historico || row.recalcular) && state.key === romanaTetoKey(row,profileLabel[currentProfile.current]) ? {...applySuggestedProductPrice(row,state.result?.preco_disponivel ? state.result.preco_unitario : undefined), romanaTeto:state} : row))
  }, [])
  const onRolo = useCallback((id:number, state:RoloState) => {
    setProducts(rows => rows.map(row => row.id === id && (!row.historico || row.recalcular) && state.key === roloKey(row,profileLabel[currentProfile.current]) ? {...applySuggestedProductPrice(row,state.result?.preco_disponivel ? state.result.preco_unitario : undefined), rolo:state} : row))
  }, [])
  const onDoubleVision = useCallback((id:number, state:DoubleVisionState) => {
    setProducts(rows => rows.map(row => row.id === id && (!row.historico || row.recalcular) && state.key === doubleVisionKey(row,profileLabel[currentProfile.current]) ? {...applySuggestedProductPrice(row,state.result?.preco_unitario), doubleVision:state} : row))
  }, [])

  const onCurtain = useCallback((id: number, state: CurtainState) => {
    setProducts(rows =>
      rows.map(row =>
        row.id === id && (!row.historico || row.recalcular) && row.modelTechnical === 'CORTINA' && (!state.simulationKey || state.simulationKey === curtainKey(row,profileLabel[currentProfile.current]))
          ? {
              ...applySuggestedProductPrice(row,state.result?.preco_disponivel ? state.result.preco_unitario : undefined),
              color: state.cor,
              curtain: {
                ...state,
                result: state.result,
              },
            }
          : row
      )
    )
  }, [])

  const recalcularServico=(row:BudgetService)=>{
    const h = row.historico
    if (h?.dados_tecnicos?.tipo_fornecimento === 'SUBSTITUICAO_TECIDO') {
      const dados = h.dados_tecnicos as unknown as Record<string, any>
      const troca = dados.troca_tecido
      const ref = troca?.referencia_calculo || {}
      const found = catalog.find(p => p.id === troca?.produto_referencia_id)

      if (!found) {
        setError('Persiana de referencia indisponivel no catalogo.')
        return
      }

      const produto: BudgetProduct = {
        ...emptyProduct(row.id),
        productId: found.id,
        product: found.nome,
        code: h.codigo_interno || '',
        family: found.familia_tecnica || '',
        groupTechnical: h.grupo_tecnico || '',
        modelTechnical: h.modelo_tecnico || '',
        unit: 'M2',
        color: h.cor || '',
        width: String(h.largura).replace('.', ','),
        height: String(h.altura).replace('.', ','),
        quantity: Number(h.quantidade),
        environment: h.ambiente || '',
        details: h.observacao_item || '',
        discount: Number(h.desconto || 0),
        price: 0,
        priceManual: false,
        substituicaoTecido: true,
        romanaKind: romanaKind(found),
        romanaTetoKind: romanaTetoKind(found),
        roloKind: roloKind(found),
        doubleVisionKind: doubleVisionKind(found),
        acionamento: found && roloKind(found)
          ? normalizeRoloDrive(h.acionamento || ref.rolo?.acionamento || 'manual')
          : undefined,
        lado_comando: ref.rolo?.lado_comando || ref.romana_teto?.lado_comando || undefined,
        motorProdutoId: ref.rolo?.motor_produto_id,
        kitProdutoId: ref.rolo?.kit_produto_id,
        incluirKitInstalacao: ref.rolo?.incluir_kit_instalacao ?? true
      }

      setServices(rows => rows.map(r => r.id === row.id
        ? {...r, recalcular:true, trocaPreview:produto, priceManual:false}
        : r
      ))

      return
    }

    const catalogado=serviceCatalog.find(item=>item.id===row.serviceId)
    if(row.serviceId && !catalogado){setError('Serviço indisponível no catálogo; não é possível recalcular.');return}
    let value=row.value
    try {
      if(catalogado) value=catalogado.tipo_calculo==='FAIXA_ALTURA'
        ? precoServicoParaAltura(catalogado,row.heightCm||0) : catalogado.preco_venda
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      return
    }
    setServices(rows=>rows.map(r=>r.id===row.id?{...r,recalcular:true,priceManual:!catalogado,value}:r))
  }
  const handleOpenClientModal=()=>{
    setShowClientModal(true)
  }

  const handleClientSelectChange=(value:string)=>{
    if(value===CREATE_CLIENT_VALUE){
      handleOpenClientModal()
      return
    }

    setClientId(
      Number(value)||0
    )
  }

  const changeRepresentative=(id:number|null)=>{
    setRepresentativeId(id)
    if(id===null){setIncludeRt(false);setRtType('VALOR_FIXO');setRtValue(0);setRtPercent(0)}
  }
  const handleRepresentativeSelect=(value:string)=>{
    if(value===CREATE_COMMERCIAL_VALUE){setCommercialRegistration('representante');return}
    changeRepresentative(value ? Number(value) : null)
  }

  const handleCloseClientModal=()=>{
    setShowClientModal(false)
  }

  const handleClientCreated=(created:CadastroRecord)=>{
    setShowClientModal(false)
    if (!Number.isInteger(created.id) || created.id <= 0) {
      setError('Cliente cadastrado, mas a resposta não contém um ID válido. Atualize a página e selecione o cliente; não o cadastre novamente.')
      return
    }
    const nome = typeof created.nome === 'string' ? created.nome : `Cliente #${created.id}`
    setClients(prev=>[{id:created.id,nome},...prev.filter(client=>client.id!==created.id)])
    setClientId(created.id)
    void getClients().then(rows=>{
      if (!rows.some(client=>client.id===created.id)) {
        setError('Cliente cadastrado e selecionado, mas não apareceu na lista atualizada. Confira o cadastro antes de salvar o orçamento.')
        return
      }
      setClients(rows)
    }).catch(err=>{
      setError(`Cliente cadastrado e selecionado, mas não foi possível atualizar a lista: ${err instanceof Error ? err.message : String(err)}`)
    })
  }

  const handleOpenProductModal=(productId:number)=>{
    setEditingProductId(productId)
    setProductForm({nome:'',grupo_produto:'',unidade_venda:'',valor_custo:''})
    setProductModalError('')
    setShowProductModal(true)
  }

  const handleCloseProductModal=()=>{
    setShowProductModal(false)
    setProductForm({nome:'',grupo_produto:'',unidade_venda:'',valor_custo:''})
    setProductModalError('')
    setEditingProductId(null)
  }

  const handleProductFormChange=(field:string,value:string)=>{
    setProductForm(prev=>({...prev,[field]:value}))
    if(productModalError)setProductModalError('')
  }

  const handleCreateProduct=async()=>{
    if(!productForm.nome.trim()||!productForm.grupo_produto.trim()||!productForm.unidade_venda.trim()||!productForm.valor_custo.trim()){
      setProductModalError('Nome, Grupo do produto, Unidade de venda e Valor de custo são obrigatórios')
      return
    }
    const custo = parseDecimal(productForm.valor_custo)
    if(custo <= 0){
      setProductModalError('Valor de custo deve ser maior que zero')
      return
    }
    setProductModalSaving(true)
    setProductModalError('')
    try{
      const newProduct=await createProduct({
        nome:productForm.nome.trim(),
        grupo_produto:productForm.grupo_produto.trim(),
        unidade_venda:productForm.unidade_venda.trim(),
        valor_custo:custo
      })
      setCatalog(prev=>[newProduct,...prev])
      setProducts(rows=>rows.map(r=>r.id===editingProductId?{...r,productId:newProduct.id,product:newProduct.nome,code:newProduct.codigo_interno||newProduct.codigo||'',family:newProduct.familia_tecnica||'',groupTechnical:newProduct.grupo_tecnico||'',modelTechnical:newProduct.modelo_tecnico||'',unit:newProduct.unidade_venda||newProduct.unidade||'',color:newProduct.cor_componente||newProduct.cor||newProduct.variacao_cor||'',romanaKind:romanaKind(newProduct),romanaTetoKind:romanaTetoKind(newProduct),roloKind:roloKind(newProduct),doubleVisionKind:doubleVisionKind(newProduct),romana:undefined,romanaTeto:undefined,rolo:undefined,doubleVision:undefined,price:(romanaKind(newProduct)||romanaTetoKind(newProduct)||roloKind(newProduct)||doubleVisionKind(newProduct))?0:commercialPrice(newProduct,profileLabel[profile])}:r))
      handleCloseProductModal()
    }catch(e){
      const msg=e instanceof Error?e.message:String(e)
      if(msg.includes('409')||msg.toLowerCase().includes('duplic')||msg.toLowerCase().includes('unique')){
        setProductModalError('Produto já cadastrado com este nome')
      }else{
        setProductModalError(msg)
      }
    }finally{
      setProductModalSaving(false)
    }
  }

const productTotal=decimalSum(products.map(i=>productLineSubtotal(i,profileLabel[profile])))
const serviceTotal=decimalSum(services.map(i=>i.trocaPreview
      ? productLineSubtotal(i.trocaPreview,profileLabel[profile])
      : i.historico&&!i.recalcular
        ? i.historico.subtotal
        : commercialSubtotal(i.quantity,i.value,i.discount)))
const linhasAtivas=products.filter(p=>p.historico || p.productId || p.curtain?.tecidoProdutoId)
const itensInalterados=Boolean(saved && linhasAtivas.length+services.length===saved.itens.length
  && [...linhasAtivas,...services].every(row=>row.historico?.id && !row.recalcular
    && saved.itens.some(item=>item.id===row.historico?.id)))
const total=itensInalterados && discount===Number(saved?.desconto)
  ? Number(saved?.total_final ?? commercialNet(decimalSum([productTotal,serviceTotal,freight]),discount))
  : commercialNet(decimalSum([productTotal,serviceTotal,freight]),discount)
const makeItem = (p:BudgetProduct) => p.historico && !p.recalcular
  ? { ...p.historico, recalcular:false }
  : ({
  id:p.historico?.id,
  recalcular:Boolean(p.recalcular),
  tipo_item:'PRODUTO' as const,
  produto_id:p.productId,
  descricao:p.product,
  codigo_interno:p.code||null,
  grupo_tecnico:p.groupTechnical||null,
  modelo_tecnico:p.modelTechnical||null,
  unidade:p.curtain?'UN':p.unit||null,
  material:p.curtain?.tecido||null,
  quantidade:p.quantity,
  largura:parseDecimal(p.width),
  altura:parseDecimal(p.height),
  area:(p.romanaKind||p.romanaTetoKind||p.roloKind||p.doubleVisionKind)?Number(p.romana?.result?.area_real_m2||p.romanaTeto?.result?.area_real_m2||p.rolo?.result?.area_real_m2||p.doubleVision?.result?.area_real_m2||0):parseDecimal(p.width)*parseDecimal(p.height)*p.quantity,
  preco_unitario:precoUnitarioFornecimento(p),
  preco_unitario_manual:Boolean(p.priceManual),
  desconto:p.discount,
  subtotal:productLineSubtotal(p,profileLabel[profile]),
  dados_tecnicos:technicalItemData(p),
  observacao_item:p.details||null,
  ambiente:p.environment.trim()||null,
  cor:p.curtain?.cor||p.color||null,
  acionamento:p.ofertaFornecedor ? acionamentoItemFornecedor(p.ofertaFornecedor) : p.roloKind ? normalizeRoloDrive(p.acionamento ?? (p.roloKind==='MOTORIZADA'?'motorizado':'manual')) : p.acao_acionamento||undefined,
  lado_comando:p.lado_comando||null,
  comprimento_bastao:p.comprimento_bastao||null,
  comprimento_corrente_sem_fim:p.comprimento_corrente_sem_fim||null,
})
const payload=useMemo<BudgetPayload>(()=>({
  itens_removidos_ids:(saved?.itens || []).flatMap(item =>
    item.id && !products.some(row=>row.historico?.id===item.id) && !services.some(row=>row.historico?.id===item.id)
      ? [item.id] : []),
  cliente_id:saleType==='DIRETA' ? clientId||null : null,
  ...(saleType==='PARCEIRO' ? {
    cliente_final_nome:partnerFinalClient.trim()||null,
    cliente_final_documento:partnerFinalDocument.trim()||null,
    cliente_final_telefone:partnerFinalPhone.trim()||null,
    cliente_final_email:partnerFinalEmail.trim()||null,
    cliente_final_endereco:partnerFinalAddress.trim()||null,
  } : {}),
  status,
  validade:validity||null,
  observacao:observation,
  observacao_interna:internalObservation,
  desconto:discount,
  total:productTotal+serviceTotal,
  total_final:total,

  parceiro_id:
    saleType==='DIRETA'
      ? null
      : partnerId,

  percentual_parceiro:
    saleType==='DIRETA'
      ? 0
      : partnerPercent,

  representante_id:
    representativeId,

  vendedor_id:
    sellerId,

  incluir_rt:
    includeRt,

  tipo_rt:
    includeRt
      ? rtType
      : null,

  percentual_rt:
    includeRt&&
    rtType==='PERCENTUAL'
      ? rtPercent
      : 0,

  valor_rt:
    includeRt&&
    rtType==='VALOR_FIXO'
      ? rtValue
      : 0,

  incluir_taxa_bancaria:includeBankFee,

  taxa_bancaria_percentual:includeBankFee
    ? bankFeePercent
    : 0,

  pagamento_modalidade:payment.mode||null,
  pagamento_numero_parcelas:payment.mode?(payment.mode==='AVISTA'?1:payment.mode==='ENTRADA_SALDO'?2:payment.count):null,
  pagamento_intervalo_dias:payment.mode?payment.intervalDays:null,
  pagamento_primeiro_vencimento:payment.mode?(payment.installments[0]?.vencimento||payment.firstDueDate):null,
  pagamento_parcelas:payment.mode?payment.installments.map(({numero,tipo,valor,vencimento,forma_pagamento_id})=>({numero,tipo,valor,vencimento,forma_pagamento_id})):[],
  pagamento_alternativo:paymentAlternative,

  itens:[
    ...products
      .filter(p=>p.historico && !p.recalcular || p.productId || p.curtain?.tecidoProdutoId)
      .map(makeItem),

    ...services.map(s=>s.historico && !s.recalcular
      ? {...s.historico,recalcular:false}
      : s.trocaPreview
        ? {...montarItemTroca(s,profileLabel[profile]),id:s.historico?.id,recalcular:Boolean(s.recalcular)}
        : ({
      id:s.historico?.id,
      recalcular:Boolean(s.recalcular),
      tipo_item:'SERVICO' as const,
      produto_id:null,
      servico_id:s.serviceId??null,
      descricao:s.service,
      unidade:s.unit||'UN',
      quantidade:s.quantity,
      largura:0,
      altura:(s.heightCm||0)/100,
      area:0,
      preco_unitario:s.value,
      preco_unitario_manual:s.priceManual??true,
      desconto:s.discount,
      subtotal:s.historico && !s.recalcular ? s.historico.subtotal : commercialSubtotal(s.quantity,s.value,s.discount),
      observacao_item:s.details||null,
      cor:null,
    }))
  ]
}),[
  clientId,
  status,
  validity,
  observation,
  internalObservation,
  discount,
  total,
  productTotal,
  serviceTotal,
  products,
  services,
  saved,
  partnerId,
  partnerFinalClient,
  partnerFinalDocument,
  partnerFinalPhone,
  partnerFinalEmail,
  partnerFinalAddress,
  partnerPercent,
  saleType,
  includeRt,
  representativeId,
  sellerId,
  rtType,
  rtValue,
  rtPercent,
  includeBankFee,
  bankFeePercent,
  payment,
  paymentAlternative,
])
const internalValuePreviewRaw=Math.max(
  0,
  total
)

const condicoesInalteradas=Boolean(saved && itensInalterados && discount===Number(saved.desconto)
  && (partnerId??null)===(saved.parceiro_id??null) && partnerPercent===Number(saved.percentual_parceiro??0)
  && includeRt===Boolean(saved.incluir_rt) && (!includeRt || (rtType===saved.tipo_rt
    && rtPercent===Number(saved.percentual_rt??0)
    && (rtType!=='VALOR_FIXO' || rtValue===Number(saved.valor_rt??0))))
  && includeBankFee===Boolean(saved.incluir_taxa_bancaria)
  && bankFeePercent===Number(saved.taxa_bancaria_percentual??0))

const partnerValuePreviewRaw=condicoesInalteradas && saved?.valor_parceiro!=null ? saved.valor_parceiro : partnerId
  ? commercialPercentage(
      roundHalfUp(internalValuePreviewRaw),
      Math.max(0, partnerPercent)
    )
  : 0

const rtValuePreviewRaw=condicoesInalteradas && saved?.valor_rt!=null ? saved.valor_rt : includeRt
  ? (
      rtType==='PERCENTUAL'
        ? commercialPercentage(roundHalfUp(internalValuePreviewRaw), Math.max(0,rtPercent))
        : Math.max(0,rtValue)
    )
  : 0

const protectedBasePreviewRaw=
  condicoesInalteradas && saved?.base_protegida!=null ? saved.base_protegida : decimalSum([
  roundHalfUp(internalValuePreviewRaw),
  roundHalfUp(partnerValuePreviewRaw),
  roundHalfUp(rtValuePreviewRaw)
])

const feeRatePreview=includeBankFee
  ? Math.max(
      0,
      Math.min(
        99.99,
        bankFeePercent
      )
    )
  : 0

const clientTotalPreviewRaw=
  condicoesInalteradas && saved?.total_cliente_final!=null ? saved.total_cliente_final : feeRatePreview>0
    ? commercialBankTotal(
      roundHalfUp(protectedBasePreviewRaw),
      feeRatePreview
    )
    : roundHalfUp(protectedBasePreviewRaw)

const bankFeeValuePreview=condicoesInalteradas && saved?.valor_taxa_bancaria!=null ? saved.valor_taxa_bancaria : Math.max(
  0,
  commercialDifference(
    roundHalfUp(clientTotalPreviewRaw),
    roundHalfUp(protectedBasePreviewRaw)
  )
)

const serverPayload={
  ...payload,
  perfil_comercial:profile
}
const romanaPending = products.some(p => (!p.historico || p.recalcular) && p.romanaKind && (p.romanaKind === 'MOTORIZADA' || p.romana?.key !== romanaKey(p,profileLabel[profile]) || p.romana?.error || !p.romana?.result?.preco_disponivel))
const romanaTetoPending = products.some(p => (!p.historico || p.recalcular) && p.romanaTetoKind && (p.romanaTetoKind === 'MOTORIZADA' || p.romanaTeto?.key !== romanaTetoKey(p,profileLabel[profile]) || p.romanaTeto?.error || !p.romanaTeto?.result || (!p.romanaTeto.result.preco_disponivel && !romanaTetoPrecoManualPendente(p))))
const roloPending = products.some(p => (!p.historico || p.recalcular) && p.roloKind && (p.rolo?.key !== roloKey(p,profileLabel[profile]) || p.rolo?.error || !p.rolo?.result?.preco_disponivel))
const doubleVisionPending = products.some(p => (!p.historico || p.recalcular) && p.doubleVisionKind && (p.doubleVisionKind === 'MOTORIZADA' || p.doubleVision?.key !== doubleVisionKey(p,profileLabel[profile]) || p.doubleVision?.error || !p.doubleVision?.result?.preco_disponivel || p.doubleVision?.result?.estado_validacao === 'requer_validacao' || p.doubleVision?.result?.estado_validacao === 'bloqueado'))

  const curtainPending = products.some((p) => {
    if (p.historico && !p.recalcular) return false
    const isFinalCurtain =
      String(p.modelTechnical ?? '').trim().toUpperCase() === 'CORTINA' &&
      String(p.groupTechnical ?? '').trim().toUpperCase() === 'TECIDOS_CORTINA'

    if (!isFinalCurtain) return false

    const c = p.curtain
    if (!c) return true

    const width = parseDecimal(p.width)
    const height = parseDecimal(p.height)

    const currentKey = curtainKey(p, profileLabel[profile])

    return (
      !c.tecidoProdutoId ||
      width <= 0 ||
      height <= 0 ||
      c.simulationKey !== currentKey ||
      Boolean(c.error) ||
      !c.result?.preco_disponivel
    )
  })


  useEffect(() => {
    const technicalPending =
      romanaPending ||
      romanaTetoPending ||
      roloPending ||
      doubleVisionPending ||
      curtainPending

    const isStaleTechnicalError =
      error.startsWith('Romana:') ||
      error.startsWith('Romana de teto:') ||
      error.startsWith('Rol?:') ||
      error.startsWith('Double Vision:') ||
      error.startsWith('Cortina:')

    if (!technicalPending && isStaleTechnicalError) {
      setError('')
    }
  }, [
    romanaPending,
    romanaTetoPending,
    roloPending,
    doubleVisionPending,
    curtainPending,
    error
  ])
const save=async()=>{
  if(saving)return;
  if(!editingExisting&&!companyDefaultsReady){setError('Aguarde ou recarregue os padrões de pagamento da empresa antes de salvar.');return}
  if(!editingExisting){
    try{
      if((await getCurrentCompany()).id!==paymentCompanyId.current){
        setError('A empresa ativa mudou. Reabra o orçamento antes de salvar.')
        return
      }
    }catch(error){
      setError(`Não foi possível confirmar a empresa ativa: ${error instanceof Error?error.message:String(error)}`)
      return
    }
  }
  if(services.some(s=>s.trocaPreview &&
      !trocaTecidoValida(s.trocaPreview,profileLabel[profile]))){
    setError('Troca de tecido: confirme modelo, cor, medidas e calculo tecnico.')
    return
  }

if(editingExisting && !saved){setError('Não foi possível carregar o documento existente; reabra antes de salvar.');return}
  setValidationAttempted(true)
  if(!profileConfirmed){
    setError('Selecione explicitamente a tabela comercial: Consumidor Final, Varejo ou Decorador.')
    return
  }

  const invalidRequiredProduct = serverPayload.itens.some(item =>
    item.tipo_item === 'PRODUTO' &&
    (
      !Number.isFinite(Number(item.quantidade)) ||
      Number(item.quantidade) <= 0 ||
      !Number.isFinite(Number(item.preco_unitario)) ||
      Number(item.preco_unitario) <= 0
    )
  )

  const invalidService = services.filter(s=>!s.trocaPreview).some(s =>
    !s.service.trim() || !Number.isFinite(s.quantity) || s.quantity <= 0 ||
    !Number.isFinite(s.value) || s.value < 0 || !Number.isFinite(s.discount) || s.discount < 0
  )
  const lavagemSemAltura = services.some(s => (!s.historico||s.recalcular) && serviceCatalog.find(item => item.id === s.serviceId)?.tipo_calculo === 'FAIXA_ALTURA' && (!Number.isFinite(s.heightCm) || Number(s.heightCm) <= 0))
  if (!profile || invalidRequiredProduct || invalidService || lavagemSemAltura) {
    setError(lavagemSemAltura ? 'Informe uma altura válida em centímetros para cada serviço de lavagem.' : invalidService ? 'Informe a descrição, quantidade, preço e desconto válidos para cada serviço.' : 'Preencha os campos obrigatórios destacados.')
    return
  }

  if(curtainPending){setError('Cortina: aguarde a simulação e revise o tecido/forro antes de salvar.');return}
  if (products.some(p=>p.pecasRoloDraft)) { setError('Aplique ou cancele o ajuste individual das peças antes de salvar.'); return }
    if(products.some(p=>(!p.historico || p.recalcular) && !instalacaoRoloValida(p))){setError('Revise as medidas da instalação transpassada.');return}if(romanaPending){setError('Romana: resolva os avisos técnicos ou aguarde a simulação antes de salvar. Totais não confirmados.');return}if(romanaTetoPending){setError('Romana de teto: verifique a simulação e o valor unitário. Quando indicado no item, informe o preço manual autorizado.');return}if(roloPending){setError('Rolô: resolva os avisos técnicos ou aguarde a simulação antes de salvar. Totais não confirmados.');return}if(doubleVisionPending){setError('Double Vision: resolva os avisos técnicos ou aguarde a simulação antes de salvar. Totais não confirmados.');return}if(serverPayload.itens.length===0){
  setError('Adicione ao menos um item.')
  return
}

if(saleType==='PARCEIRO'&&clientId){
  setError('Cliente direto e revenda não podem ser informados ao mesmo tempo. Altere o Tipo de venda para corrigir os vínculos.')
  return
}

if(saleType==='DIRETA'&&!clientId){
  setError('Selecione o cliente da venda direta.')
  return
}

if(saleType==='PARCEIRO'&&!partnerId){
  setError('Selecione a revenda.')
  return
}
if(!paymentPlanIsConsistent(roundHalfUp(clientTotalPreviewRaw),payment)){
  setError('Gere ou ajuste as parcelas para que a soma corresponda exatamente ao total comercial.')
  return
}
setSaving(true);setError('');try{
  if(editingSale){
    if(!originalSale||originalSale.id!==saleId||!originalSale.empresa_id)throw new Error('Venda não carregada. Reabra a edição.');
    if((await getCurrentCompany()).id!==originalSale.empresa_id)throw new Error('A empresa ativa mudou. Reabra a venda antes de salvar.');
    const result=await editOrder(saleId!,{...serverPayload,atualizado_em_esperado:originalSale.atualizado_em??null,
      data_venda:saleDate||null,prazo_entrega:deadline||null,canal_venda:saleChannel.trim()||null,pagamento_alternativo:null},originalSale.empresa_id);
    onSaved(result.id,'updated');return;
  }
  const editing=budgetId!=null;const result=editing?await updateBudget(budgetId,serverPayload):await createBudget(serverPayload,paymentCompanyId.current??undefined);carregarItens(result,catalog);setSaved(result);onSaved(result.id,editing?'updated':'created')
}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setSaving(false)}}
 const convertToSale=async()=>{
   const sourceBudgetId=budgetId||saved?.id

   if(!sourceBudgetId){
     setError('Salve o orçamento antes de converter em venda.')
     return
   }

   if(status!=='APROVADO'){
     setError('Apenas orçamentos aprovados podem ser convertidos em venda.')
     return
   }

   if(saved?.status!=='APROVADO'){
     setError('O status Aprovado ainda não foi salvo. Salve o orçamento e depois converta em venda.')
     return
   }

   if(converting)return

   const confirmed=window.confirm(
     'Converter este orçamento aprovado em venda? O cliente, itens, medidas, serviços, valores e dados técnicos serão copiados para o pedido comercial.'
   )

   if(!confirmed)return

   setConverting(true)
   setError('')

   try{
     const order=await convertBudgetToOrder(sourceBudgetId)
     setConvertedOrder(order)

     if(onConverted){
       onConverted()
     }
   }catch(e){
     setError(e instanceof Error?e.message:String(e))
   }finally{
     setConverting(false)
   }
 }

 const nextId=(items:{id:number}[])=>Math.max(0,...items.map(i=>i.id))+1
if(loading)return <div className="panel loading-state">Carregando documento, catálogo e clientes...</div>
if(editingExisting&&!saved)return <div className="panel"><button type="button" className="back-button" onClick={onBack}>Voltar</button><p role="alert" className="api-message error">{error||'Documento indisponível.'}</p></div>
const paymentSection=<BudgetSection icon={<WalletCards size={17}/>} title="Pagamento" subtitle={editingSale?"Atualize a condição contratada e os vencimentos. Nenhum recebimento é registrado ao salvar.":"Condição estruturada e parcelas do orçamento."}><BudgetPaymentSection total={roundHalfUp(clientTotalPreviewRaw)} value={payment} onChange={setPayment} alternative={editingSale?undefined:paymentAlternative} onAlternativeChange={editingSale?undefined:value=>{paymentAlternativeTouched.current=true;setPaymentAlternative(value)}}/></BudgetSection>
  return (
    <>
      <div className="new-budget-page budget-edit-page" onFocusCapture={selectZeroOnFocus}><section className="new-budget-heading page-heading"><div><button type="button" className="back-button page-back" onClick={onBack}><ArrowLeft size={15}/> {editingSale?"Voltar para vendas":"Voltar para orçamentos"}</button><p className="eyebrow">{editingSale?"VENDA":"PROPOSTA COMERCIAL"}</p><h1 className="commercial-title">{editingSale?'Editar venda':budgetId?'Editar orçamento':'Novo orçamento'} <span className="draft-badge">API real</span></h1><p className="heading-subtitle">Catálogo, clientes, itens, totais e reabertura conectados ao FastAPI.</p></div><div className="budget-number">
  <span>NÚMERO</span>
  <strong>{saved?`#${saved.numero}`:'Automático'}</strong>
  {!editingSale&&(budgetId||saved?.id)&&status==='APROVADO'&&(
    <button
      type="button"
      className="primary-button"
      onClick={convertToSale}
      disabled={converting||Boolean(convertedOrder)}
      style={{marginTop:12}}
    >
      {converting
        ? 'Convertendo...'
        : convertedOrder
          ? `Venda ${convertedOrder.numero||convertedOrder.id} criada`
          : 'Converter em venda'}
    </button>
  )}
</div></section>
      {error&&<div className="api-message error" role="alert" style={{position:"fixed",top:16,right:16,zIndex:9999,maxWidth:440,padding:16,boxShadow:"0 8px 32px rgba(0,0,0,.22)"}}>{error}{editingSale&&originalSale&&error.includes("vínculo financeiro, fiscal ou operacional")&&<button type="button" className="secondary-button" onClick={()=>{setError("");setLimitedEdit(true)}}>Editar apenas dados permitidos</button>}</div>}

      <div className={`new-budget-layout ${isSummaryCollapsed ? 'summary-collapsed' : ''}`}><div className="new-budget-main">
      {editingSale&&paymentSection}
      <BudgetSection icon={<FileText size={17}/>} title="Perfil comercial" subtitle="A tabela define os preços sugeridos. Valores negociados são exclusivos deste documento."><Field label="Tabela de preço"><select value={profileConfirmed?profile:''} onChange={e=>{
        const selected=e.target.value
        if(selected==='DECORADOR'||selected==='VAREJO'||selected==='CONSUMIDOR_FINAL'){
          if(selected!==profile && products.some(p=>p.priceManual && (!p.historico || p.recalcular)) && !window.confirm('Trocar a tabela restaura os preços sugeridos dos itens em cálculo. Deseja continuar?'))return
          if(selected!==profile){
            setProducts(rows=>rows.map(row=>{
              if(row.historico && !row.recalcular)return row
              const found=catalog.find(p=>p.id===row.productId)
              const technical=Boolean(row.romanaKind || row.romanaTetoKind || row.roloKind || row.doubleVisionKind || row.curtain)
              const suggested=!technical && found ? commercialPrice(found,profileLabel[selected]) : undefined
              return {...row,priceManual:false,suggestedPrice:suggested,price:suggested??0,romana:undefined,romanaTeto:undefined,rolo:undefined,doubleVision:undefined,curtain:row.curtain?{...row.curtain,simulationKey:undefined,result:undefined,error:undefined}:undefined}
            }))
          }
          setProfile(selected);setProfileConfirmed(true)
          if(error.startsWith('Selecione explicitamente a tabela comercial'))setError('')
        }
      }}><option value="" disabled>Selecione a tabela comercial</option><option value="CONSUMIDOR_FINAL">Consumidor Final</option><option value="VAREJO">Varejo</option><option value="DECORADOR">Decorador</option></select></Field>
      {!profileConfirmed&&<p role="status">Tabela ainda não selecionada. Valores exibidos são provisórios; selecione antes de calcular o orçamento definitivo.</p>}
      </BudgetSection>
      <BudgetSection
        icon={<WalletCards size={17}/>}
        title="Fluxo comercial"
        subtitle="Controle interno."
      >
        <div className="form-grid general-grid">

          <Field label="Vendedor Smart-tec">
            <select
              value={sellerId ?? ''}
              onChange={e=>
                setSellerId(
                  e.target.value
                    ? Number(e.target.value)
                    : null
                )
              }
            >
              <option value="">
                Sem vendedor definido
              </option>

              {sellers.map(s=>(
                <option
                  key={s.id}
                  value={s.id}
                >
                  {String(s.nome ?? `Funcionário ${s.id}`)}
                </option>
              ))}
            </select>
          </Field>

          <Field label="Tipo de venda">
            <select
              value={
                saleType==='DIRETA'
                  ? 'DIRETA'
                  : 'PARCEIRO'
              }
              onChange={e=>{
                const tipo=e.target.value

                setSaleType(
                  tipo==='DIRETA'
                    ? 'DIRETA'
                    : 'PARCEIRO'
                )

                if(tipo==='DIRETA'){
                  setPartnerId(null)
                  setPartnerPercent(0)

                  setShowPartnerRepresentative(false)
                  changeRepresentative(null)

                  setPartnerFinalClient('')
                  setPartnerFinalDocument('')
                  setPartnerFinalPhone('')
                  setPartnerFinalEmail('')
                  setPartnerFinalAddress('')
                  setPartnerFinalClientFull(false)

                  setIncludeRt(false)
                  setRtValue(0)
                  setRtPercent(0)
                }else{
                  setClientId(0)
                }
              }}
            >
              <option value="DIRETA">
                Venda direta
              </option>

              <option value="PARCEIRO">
                Venda por revenda
              </option>
            </select>
          </Field>

          {saleType==='DIRETA' ? (
            <>
              <Field label="Cliente">
                <BudgetClientPicker clients={clients} value={clientId}
                  onChange={id => handleClientSelectChange(String(id))}
                  onCreate={() => handleClientSelectChange(CREATE_CLIENT_VALUE)} />
              </Field>

              <Field label="Representante?">
                <select
                  value={
                    showDirectRepresentative
                      ? 'SIM'
                      : 'NAO'
                  }
                  onChange={e=>{
                    const ativo=
                      e.target.value==='SIM'

                    setShowDirectRepresentative(ativo)

                    if(!ativo){
                      changeRepresentative(null)
                      setIncludeRt(false)
                      setRtType('VALOR_FIXO')
                      setRtValue(0)
                      setRtPercent(0)
                    }
                  }}
                >
                  <option value="NAO">
                    Não
                  </option>

                  <option value="SIM">
                    Sim
                  </option>
                </select>
              </Field>

              {showDirectRepresentative && (
                <>
                  <Field label="Representante">
                    <select
                      value={representativeId ?? ''}
                      onChange={e=>handleRepresentativeSelect(e.target.value)}
                    >
                      <option value="">
                        Selecione o representante
                      </option>

                      {representatives.map(r=>(
                        <option
                          key={r.id}
                          value={r.id}
                        >
                          {commercialDisplayText(r.nome)}
                        </option>
                      ))}
                      <option value={CREATE_COMMERCIAL_VALUE}>+ Cadastrar novo representante</option>
                    </select>
                  </Field>

                  <Field label="RT">
                    <select disabled={representativeId===null}
                      value={
                        includeRt
                          ? 'SIM'
                          : 'NAO'
                      }
                      onChange={e=>{
                        const ativo=
                          e.target.value==='SIM'

                        setIncludeRt(ativo)

                        if(!ativo){
                          setRtType('VALOR_FIXO')
                          setRtValue(0)
                          setRtPercent(0)
                        }
                      }}
                    >
                      <option value="NAO">
                        Sem RT
                      </option>

                      <option value="SIM">
                        Incluir RT
                      </option>
                    </select>
                  </Field>

                  {includeRt && (
                    <>
                      <Field label="Tipo de RT">
                        <select
                          value={rtType}
                          onChange={e=>{
                            const tipo=e.target.value as
                              'VALOR_FIXO'|'PERCENTUAL'

                            setRtType(tipo)

                            if(tipo==='VALOR_FIXO'){
                              setRtPercent(0)
                            }else{
                              setRtValue(0)
                            }
                          }}
                        >
                          <option value="VALOR_FIXO">
                            Valor fixo
                          </option>

                          <option value="PERCENTUAL">
                            Percentual
                          </option>
                        </select>
                      </Field>

                      {rtType==='VALOR_FIXO' ? (
                        <Field label="Valor RT">
                          <ZeroNumberInput
                            min="0"
                            step="0.01"
                            value={rtValue === 0 ? '' : rtValue}
                            onValueChange={value =>
                              setRtValue(
                                value
                              )
                            }
                          />
                        </Field>
                      ) : (
                        <Field label="RT %">
                          <ZeroNumberInput
                            min="0"
                            max="100"
                            step="0.01"
                            value={rtPercent === 0 ? '' : rtPercent}
                            onValueChange={value =>
                              setRtPercent(
                                value
                              )
                            }
                          />
                        </Field>
                      )}
                    </>
                  )}
                </>
              )}
            </>
          ) : (
            <>
              <Field label="Revenda">
                <select
                  value={partnerId ?? ''}
                  onChange={e=>{
                    if(e.target.value===CREATE_COMMERCIAL_VALUE){setCommercialRegistration('revenda');return}
                    const id=
                      e.target.value
                        ? Number(e.target.value)
                        : null

                    setPartnerId(id)

                    if(!id){
                      setPartnerPercent(0)
                      return
                    }

                    const partner=
                      partners.find(
                        p=>p.id===id
                      )

                    setPartnerPercent(
                      Number(
                        partner?.percentual_padrao ?? 0
                      )
                    )
                  }}
                >
                  <option value="">
                    Selecione a revenda
                  </option>

                  {partners.map(p=>(
                    <option
                      key={p.id}
                      value={p.id}
                    >
                      {commercialDisplayText(p.nome)}
                    </option>
                  ))}
                  <option value={CREATE_COMMERCIAL_VALUE}>+ Cadastrar nova revenda</option>
                </select>
              </Field>

              <Field label="% revenda">
                <ZeroNumberInput
                  min="0"
                  step="0.01"
                  disabled={!partnerId}
                  value={partnerPercent === 0 ? '' : partnerPercent}
                  onValueChange={value =>
                    setPartnerPercent(
                      value
                    )
                  }
                />
              </Field>

              <Field label="Representante?">
                <select
                  value={
                    showPartnerRepresentative
                      ? 'SIM'
                      : 'NAO'
                  }
                  onChange={e=>{
                    const ativo=
                      e.target.value==='SIM'

                    setShowPartnerRepresentative(ativo)

                    if(!ativo){
                      changeRepresentative(null)
                      setIncludeRt(false)
                      setRtValue(0)
                      setRtPercent(0)
                    }
                  }}
                >
                  <option value="NAO">
                    Não
                  </option>

                  <option value="SIM">
                    Sim
                  </option>
                </select>
              </Field>

              {showPartnerRepresentative && (
                <>
                  <Field label="Representante">
                    <select value={representativeId ?? ''} onChange={e=>handleRepresentativeSelect(e.target.value)}>
                      <option value="">Selecione o representante</option>
                      {representatives.map(r=><option key={r.id} value={r.id}>{commercialDisplayText(r.nome)}</option>)}
                      <option value={CREATE_COMMERCIAL_VALUE}>+ Cadastrar novo representante</option>
                    </select>
                  </Field>

                  <Field label="RT">
                    <select disabled={representativeId===null}
                      value={
                        includeRt
                          ? 'SIM'
                          : 'NAO'
                      }
                      onChange={e=>{
                        const ativo=
                          e.target.value==='SIM'

                        setIncludeRt(ativo)

                        if(!ativo){
                          setRtValue(0)
                          setRtPercent(0)
                        }
                      }}
                    >
                      <option value="NAO">
                        Sem RT
                      </option>

                      <option value="SIM">
                        Incluir RT
                      </option>
                    </select>
                  </Field>

                  {includeRt && (
                    <>
                      <Field label="Tipo de RT">
                        <select
                          value={rtType}
                          onChange={e=>{
                            const tipo=e.target.value as
                              'VALOR_FIXO'|'PERCENTUAL'

                            setRtType(tipo)

                            if(tipo==='VALOR_FIXO'){
                              setRtPercent(0)
                            }else{
                              setRtValue(0)
                            }
                          }}
                        >
                          <option value="VALOR_FIXO">
                            Valor fixo
                          </option>

                          <option value="PERCENTUAL">
                            Percentual
                          </option>
                        </select>
                      </Field>

                      {rtType==='VALOR_FIXO' ? (
                        <Field label="Valor RT">
                          <ZeroNumberInput
                            min="0"
                            step="0.01"
                            value={rtValue === 0 ? '' : rtValue}
                            onValueChange={value =>
                              setRtValue(
                                value
                              )
                            }
                          />
                        </Field>
                      ) : (
                        <Field label="RT %">
                          <ZeroNumberInput
                            min="0"
                            max="100"
                            step="0.01"
                            value={rtPercent === 0 ? '' : rtPercent}
                            onValueChange={value =>
                              setRtPercent(
                                value
                              )
                            }
                          />
                        </Field>
                      )}
                    </>
                  )}
                </>
              )}

              <Field label="Cliente">
                <input
                  type="text"
                  placeholder="Nome ou referência"
                  className={commercialDisplayText(partnerFinalClient) === partnerFinalClient.toLocaleUpperCase('pt-BR') ? 'commercial-name' : undefined} value={partnerFinalClient}
                  onChange={e=>
                    setPartnerFinalClient(
                      e.target.value
                    )
                  }
                />
              </Field>

              <Field label="Dados completos?">
                <select
                  disabled={!partnerFinalClient.trim()}
                  value={
                    partnerFinalClientFull
                      ? 'SIM'
                      : 'NAO'
                  }
                  onChange={e=>
                    setPartnerFinalClientFull(
                      e.target.value==='SIM'
                    )
                  }
                >
                  <option value="NAO">
                    Não
                  </option>

                  <option value="SIM">
                    Sim
                  </option>
                </select>
              </Field>

              {partnerFinalClientFull &&
                partnerFinalClient.trim() && (
                  <>
                    <Field label="CPF / CNPJ">
                      <input
                        type="text"
                        value={partnerFinalDocument}
                        onChange={e=>
                          setPartnerFinalDocument(
                            e.target.value
                          )
                        }
                      />
                    </Field>

                    <Field label="Telefone">
                      <input
                        type="text"
                        value={partnerFinalPhone}
                        onChange={e=>
                          setPartnerFinalPhone(
                            e.target.value
                          )
                        }
                      />
                    </Field>

                    <Field label="E-mail">
                      <input
                        type="email"
                        value={partnerFinalEmail}
                        onChange={e=>
                          setPartnerFinalEmail(
                            e.target.value
                          )
                        }
                      />
                    </Field>

                    <Field label="Endereço">
                      <input
                        type="text"
                        value={partnerFinalAddress}
                        onChange={e=>
                          setPartnerFinalAddress(
                            e.target.value
                          )
                        }
                      />
                    </Field>
                  </>
                )}

              <div
                style={{
                  gridColumn:'1 / -1',
                  border:'1px solid #d9dee7',
                  borderRadius:12,
                  padding:'16px 18px',
                  background:'#fafafa',
                }}
              >
                <div
                  style={{
                    fontSize:12,
                    textTransform:'uppercase',
                    letterSpacing:'.08em',
                    marginBottom:10,
                    opacity:.65,
                  }}
                >
                  Prévia do cabeçalho do orçamento
                </div>

                {partnerFinalClient.trim() && (
                  <div style={{marginBottom:6}}>
                    <strong>Cliente:</strong>{' '}
                    {partnerFinalClient}
                  </div>
                )}

                {showPartnerRepresentative &&
                  representativeId && (
                    <div style={{marginBottom:6}}>
                      <strong>Representante:</strong>{' '}
                      {representatives.find(r=>r.id===representativeId)?.nome ?? `Representante #${representativeId}`}
                    </div>
                )}

                {sellerId && (
                  <div style={{marginBottom:6}}>
                    <strong>Vendedor Smart-tec:</strong>{' '}
                    {
                      String(sellers.find(
                        s=>s.id===sellerId
                      )?.nome ?? '')
                    }
                  </div>
                )}

                {partnerId && (
                  <div>
                    <strong>Revenda:</strong>{' '}
                    {
                      partners.find(
                        p=>p.id===partnerId
                      )?.nome ?? ''
                    }
                  </div>
                )}

                {!partnerFinalClient.trim() &&
                  !representativeId &&
                  !partnerId && (
                    <span style={{opacity:.6}}>
                      Selecione a revenda para visualizar.
                    </span>
                )}
              </div>
            </>
          )}

        </div>
      </BudgetSection>
      <BudgetSection
        icon={<FileText size={17}/>}
        title={editingSale?"Dados da venda":"Dados do orçamento"}
        subtitle={editingSale?"Situação, datas e canal de venda.":"Situação e validade deste orçamento."}
      >
        <div className="form-grid general-grid">

          <Field label="Status">
            <select
              value={status}
              onChange={e=>
                setStatus(
                  e.target.value
                )
              }
            >
              <option value={editingSale?(status==="EM_ABERTO"?"EM_ABERTO":"ABERTO"):"EM_ABERTO"}>Em aberto</option>

              <option value="APROVADO">
                Aprovado
              </option>

              <option value="CANCELADO">Cancelado</option>
              {editingSale&&<><option value="CONCLUIDO">Concluído</option><option value="FATURADO">Faturado</option></>}
            </select>
          </Field>

          {editingSale?<><Field label="Data da venda"><input type="date" value={saleDate} onChange={e=>setSaleDate(e.target.value)}/></Field>
          <Field label="Prazo de entrega"><input type="date" value={deadline} onChange={e=>setDeadline(e.target.value)}/></Field>
          <Field label="Canal de venda"><input value={saleChannel} onChange={e=>setSaleChannel(e.target.value)}/></Field></>:<Field label="Validade">
            <input
              type="date"
              value={validity}
              onChange={e=>
                setValidity(
                  e.target.value
                )
              }
            />
          </Field>}

        </div>
      </BudgetSection>
      <BudgetSection icon={<PackagePlus size={17}/>} title="Produtos" subtitle={`${catalog.length} produtos carregados; somente ativos aparecem na busca.`} count={`${products.length} itens`}>{romanaPending && <div className="api-message error">Romana com simulação pendente, inválida ou indisponível: os totais ainda não estão confirmados e o salvamento está bloqueado.</div>}{romanaTetoPending && <div className="api-message error">Romana de teto: verifique a simulação e o valor unitário. Quando indicado no item, informe o preço manual autorizado. Salvamento bloqueado até a regularização.</div>}{roloPending && <div className="api-message error">Rolô com simulação pendente, inválida ou indisponível: os totais ainda não estão confirmados e o salvamento está bloqueado.</div>}{doubleVisionPending && <div className="api-message error">Double Vision com simulação pendente, inválida ou indisponível: os totais ainda não estão confirmados e o salvamento está bloqueado.</div>}<div className="product-rows">{products.map(p=><BudgetProductRow key={p.id} product={p} catalog={catalog} commercialType={profileLabel[profile]} validationAttempted={validationAttempted} allowPackageConversion allowManualPrice compactMotorHelp onRomana={onRomana} onRomanaTeto={onRomanaTeto} onRolo={onRolo} onDoubleVision={onDoubleVision} onCurtain={onCurtain} onIndividualizar={pecas=>{const grupo=crypto.randomUUID();setProducts(rows=>individualizarRolo(rows,p.id,pecas,grupo))}} onChange={n=>setProducts(rows=>rows.map(r=>r.id===n.id?n:r))} onRemove={()=>setProducts(rows=>rows.filter(r=>r.id!==p.id))} onCreateProduct={handleOpenProductModal}/>)}</div><button type="button" className="secondary-button add-product" onClick={()=>setProducts(rows=>[...rows,emptyProduct(nextId(rows))])}><Plus size={16}/> Adicionar produto</button></BudgetSection>
      <RoloAccessoriesPanel products={products.filter(p=>!p.historico || p.recalcular)} profile={profile} onAdd={(item, ambiente)=>{
        try {
          const next=createRoloAccessoryProduct(item,catalog,profileLabel[profile],nextId(products),ambiente)
          setProducts(rows=>[...rows,next])
        } catch(e) { setError(e instanceof Error?e.message:String(e)) }
      }}/>

      <BudgetSection icon={<ReceiptText size={17}/>} title="Serviços" subtitle="Selecione um serviço do catálogo ou informe um serviço livre; preços e descontos podem ser negociados." count={`${services.length} itens`}>{serviceCatalogError&&<p className="api-message error" role="alert">Catálogo de serviços indisponível: {serviceCatalogError}. Ainda é possível salvar serviços livres.</p>}<div className="service-rows">{services.map(s=><div key={s.id}>{s.historico && !s.recalcular && <div><span>Serviço salvo: valores preservados.</span><button type="button" className="secondary-button" onClick={()=>recalcularServico(s)}>Recalcular este serviço</button><button type="button" className="secondary-button" onClick={()=>setServices(rows=>rows.filter(r=>r.id!==s.id))}>Remover serviço</button></div>}<fieldset disabled={Boolean(s.historico && !s.recalcular)} style={{border:0,padding:0,margin:0,minWidth:0}}><BudgetServiceRow service={s} catalogServices={serviceCatalog} catalogProducts={catalog} commercialType={profileLabel[profile]} onChange={n=>setServices(rows=>rows.map(r=>r.id===n.id?n:r))} onRemove={()=>setServices(rows=>rows.filter(r=>r.id!==s.id))}/></fieldset></div>)}</div><button type="button" className="secondary-button add-product" onClick={()=>setServices(rows=>[...rows,{id:nextId(rows),service:'',details:'',quantity:1,value:0,discount:0,unit:'UN',priceManual:true}])}><Plus size={16}/> Adicionar serviço</button></BudgetSection>
      <BudgetSection icon={<Truck size={17}/>} title="Transporte" subtitle="Ainda sem campos próprios no contrato."><div className="form-grid relationship-grid"><Field label="Frete"><input type="number" value={freight} disabled/><small>Não persistido nesta fase</small></Field><Field label="Transportadora"><input disabled placeholder="Não persistida nesta fase"/></Field></div></BudgetSection>
      {!editingSale&&paymentSection}
      <BudgetSection icon={<FileText size={17}/>} title="Observações" subtitle="Informações para o cliente e anotações internas da equipe."><div className="budget-observations-grid"><Field label="Observações para o cliente"><textarea value={observation} onChange={e=>setObservation(e.target.value)}/></Field><Field label="Observações internas"><textarea value={internalObservation} onChange={e=>setInternalObservation(e.target.value)}/></Field></div></BudgetSection>
      </div><BudgetSummary
        products={productTotal}
        services={serviceTotal}
        freight={freight}

        discount={discount}
        onDiscount={setDiscount}

        includeBankFee={includeBankFee}
        onIncludeBankFee={setIncludeBankFee}

        bankFeePercent={bankFeePercent}
        onBankFeePercent={setBankFeePercent}

        internalValue={roundHalfUp(internalValuePreviewRaw)}
        partnerValue={roundHalfUp(partnerValuePreviewRaw)}
        rtValue={roundHalfUp(rtValuePreviewRaw)}
        bankFeeValue={bankFeeValuePreview}
        clientTotal={roundHalfUp(clientTotalPreviewRaw)}

        onCancel={onBack}
        onSave={save}

        saving={saving}
        saveLabel={editingSale?'Salvar venda':budgetId != null ? 'Salvar alterações' : 'Salvar orçamento'}
        saveError={error}
        isCollapsed={isSummaryCollapsed}
        onToggle={()=>
          setIsSummaryCollapsed(
            prev=>!prev
          )
        }
      /></div></div>
      {isSummaryCollapsed && (
        <button
          type="button"
          className="summary-reopen-tab"
          onClick={() => setIsSummaryCollapsed(false)}
          aria-label="Mostrar resumo comercial"
          title="Mostrar resumo comercial"
        >
          <ChevronLeft size={16} />
          <span>Mostrar resumo</span>
        </button>
      )}

      {limitedEdit&&originalSale&&<Suspense fallback={<div role="status">Carregando edição...</div>}><SaleEditDialog order={originalSale} onClose={()=>setLimitedEdit(false)} onSaved={updated=>onSaved(updated.id,"updated")}/></Suspense>}
      {commercialRegistration && <CommercialRegistrationDialog entity={commercialRegistration} onClose={()=>setCommercialRegistration(null)} onCreated={record=>{
        if(commercialRegistration==='revenda'){setPartners(rows=>[record,...rows]);setPartnerId(record.id);setPartnerPercent(Number(record.percentual_padrao??0))}
        else {setRepresentatives(rows=>[record,...rows]);changeRepresentative(record.id)}
      }} />}
      {showClientModal&&<CadastroClienteDialog onClose={handleCloseClientModal} onSaved={handleClientCreated}/>}

      {showProductModal&&<div className="modal-overlay" onClick={handleCloseProductModal}><div className="modal-container" onClick={e=>e.stopPropagation()}><div className="modal-header"><h3 className="commercial-title"><PackagePlus size={16}/> Cadastrar novo produto</h3><button type="button" className="modal-close" onClick={handleCloseProductModal}><X size={16}/></button></div><form className="modal-form" onSubmit={e=>{e.preventDefault();handleCreateProduct()}}><div className="modal-field"><label>Nome *</label><input type="text" className={commercialDisplayText(productForm.nome) === productForm.nome.toLocaleUpperCase('pt-BR') ? 'commercial-name' : undefined} value={productForm.nome} onChange={e=>handleProductFormChange('nome',e.target.value)} placeholder="Nome do produto" autoFocus/></div><div className="modal-field"><label>Grupo do produto *</label><select value={productForm.grupo_produto} onChange={e=>handleProductFormChange('grupo_produto',e.target.value)}><option value="">Selecione</option>{productGroups.map(g=><option key={g} value={g}>{g}</option>)}</select></div><div className="modal-field"><label>Unidade de venda *</label><select value={productForm.unidade_venda} onChange={e=>handleProductFormChange('unidade_venda',e.target.value)}><option value="">Selecione</option>{effectiveProductUnits.map(u=><option key={u} value={u}>{u}</option>)}</select></div><div className="modal-field"><label>Valor de custo *</label><input type="text" inputMode="decimal" value={productForm.valor_custo} onChange={e=>handleProductFormChange('valor_custo',e.target.value)} placeholder="Ex: 150,00"/></div>{productModalError&&<div className="modal-error">{productModalError}</div>}<div className="modal-actions"><button type="button" className="secondary-button" onClick={handleCloseProductModal} disabled={productModalSaving}>Cancelar</button><button type="submit" className="primary-button" disabled={productModalSaving||!productForm.nome.trim()||!productForm.grupo_produto.trim()||!productForm.unidade_venda.trim()||!productForm.valor_custo.trim()}>{productModalSaving?<><Loader2 size={14} className="spinning"/> Salvando...</>:<><PackagePlus size={14}/> Salvar e selecionar</>}</button></div></form></div></div>}
    </>
  )
}
function BudgetSection({icon,title,subtitle,count,children}:{icon:React.ReactNode;title:string;subtitle:string;count?:string;children:React.ReactNode}){return <section className="form-section panel"><div className="section-title"><div className="section-icon">{icon}</div><div><h2 className="commercial-title">{title}</h2><p>{subtitle}</p></div>{count&&<span className="section-count">{count}</span>}</div>{children}</section>}
function Field({label,children}:{label:string;children:React.ReactNode}){return <label className="field"><span>{label}</span>{children}</label>}
