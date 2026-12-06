import { useState } from 'react'
import { BudgetProductRow } from './BudgetProductRow'
import { emptyProduct, applySuggestedProductPrice } from '../types/budget'
import type { ApiProduct, BudgetProduct, CommercialType } from '../types/budget'
import { FloatingProductSuggestions } from './FloatingProductSuggestions'
import { normalizeSearch } from '../types/budget'
import { commercialDisplayText } from '../utils/commercialDisplay'
import { ZeroNumberInput } from './ZeroNumberInput'
import { selectZeroOnFocus } from '../utils/selectZeroOnFocus'
import { Trash2 } from 'lucide-react'
import type { BudgetService } from '../types/budget'
import { formatCurrency } from '../types/budget'
import { precoServicoParaAltura, type Servico, type UnidadeServico } from '../services/servicos'

type Props = {
  service: BudgetService;
  onChange: (next: BudgetService) => void;
  onRemove: () => void;
  catalogServices?: Servico[];
  catalogProducts?: ApiProduct[];
  commercialType?: CommercialType;
}

const unidades: UnidadeServico[] = ['UN', 'ML', 'M2', 'HORA', 'SERVICO']

export function BudgetServiceRow({ service, onChange, onRemove, catalogServices = [], catalogProducts = [], commercialType = 'Varejo' }: Props) {
  const update = <K extends keyof BudgetService>(key: K, value: BudgetService[K]) => onChange({ ...service, [key]: value })
  const subtotal = service.historico && !service.recalcular
    ? service.historico.subtotal
    : Math.max(0, service.quantity * service.value - service.discount)
  const linkedService = catalogServices.find(item => item.id === service.serviceId)

  const [buscaServico, setBuscaServico] = useState('')
  const [buscaAberta, setBuscaAberta] = useState(false)

  const trocaPreview = service.trocaPreview ?? null

  const setTrocaPreview = (
    next: BudgetProduct | null | ((p: BudgetProduct | null) => BudgetProduct | null)
  ) => {
    const produto = typeof next === 'function' ? next(trocaPreview) : next
    onChange({
      ...service,
      trocaPreview: produto ?? undefined
    })
  }



  const termosServico = normalizeSearch(buscaServico)
    .split(/\s+/).filter(Boolean)

  const mostrarTrocaTecido = termosServico.every(
    termo => 'TROCA SUBSTITUICAO DE TECIDO PERSIANA REFORMA'.includes(termo)
  )

  const resultadosServico = catalogServices
    .filter(item => item.situacao === 'ATIVO')
    .filter(item => {
      const texto = normalizeSearch(
        `${item.codigo} ${item.descricao} ${item.categoria || ''}`
      )
      return termosServico.every(termo => texto.includes(termo))
    })
    .slice(0, 12)


  const marcadorDuplo = '[P\u00e9-direito duplo]'
  const peDireitoDuplo = (service.details || '').includes(marcadorDuplo)
  const categoria = (linkedService?.categoria || '')
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '').toUpperCase()
  const permiteDuplo = categoria === 'INSTALACAO' || categoria === 'LAVAGEM'
  const detalhesBase = (service.details || '').replace(marcadorDuplo, '').trim()
  const detalhesComDuplo = (detalhes: string, ativo: boolean) =>
    ativo ? `${detalhes} ${marcadorDuplo}`.trim() : detalhes
  const alterarDuplo = (ativo: boolean) => {
    if (!permiteDuplo || ativo === peDireitoDuplo) return
    onChange({
      ...service,
      details: detalhesComDuplo(detalhesBase, ativo),
      value: Number((service.value * (ativo ? 2 : 0.5)).toFixed(4)),
      priceManual: true,
    })
  }
  const updateHeight = (heightCm: number) => {
    let value = service.value
    if (linkedService?.tipo_calculo === 'FAIXA_ALTURA' && !service.priceManual) {
      try { value = precoServicoParaAltura(linkedService, heightCm) } catch { value = 0 }
    }
    onChange({ ...service, heightCm, value })
  }
  const selectCatalogService = (selectedId: string) => {
    const selected = catalogServices.find(item => item.id === Number(selectedId))
    if (!selected) {
      onChange({ ...service, serviceId: null, priceManual: true,
        details: detalhesBase,
        value: peDireitoDuplo ? service.value / 2 : service.value })
      return
    }
    let preco = selected.preco_venda
    if (selected.tipo_calculo === 'FAIXA_ALTURA' && service.heightCm) {
      try { preco = precoServicoParaAltura(selected, service.heightCm) } catch { preco = 0 }
    }
    onChange({
      ...service, serviceId: selected.id, service: selected.descricao, unit: selected.unidade,
      value: preco, priceManual: false, details: detalhesBase,
    })
  }

  const historicoTroca = service.historico?.dados_tecnicos?.tipo_fornecimento === 'SUBSTITUICAO_TECIDO'

  if (historicoTroca && !service.recalcular && service.historico) {
    const h = service.historico

    return (
      <article className="budget-service-row">
        <div className="service-row-title">
          <strong>{commercialDisplayText(service.service)}</strong>
        </div>

        <div className="service-fields">
          {[
            ['Modelo / tecido', h.descricao],
            ['Cor', h.cor],
            ['Largura (m)', h.largura],
            ['Altura (m)', h.altura],
            ['Ambiente', h.ambiente],
            ['Quantidade', h.quantidade],
            ['Acionamento', h.acionamento],
            ['Detalhes', h.observacao_item]
          ].map(([label, value]) => (
            <label className="field" key={String(label)}>
              <span>{label}</span>
              <input readOnly value={String(value ?? '')} />
            </label>
          ))}

          <div className="service-subtotal">
            <span>Valor preservado</span>
            <strong>{formatCurrency(Number(h.subtotal))}</strong>
          </div>
        </div>

        <small>80% do valor da peça nova. Mão de obra inclusa.</small>
      </article>
    )
  }

  if (trocaPreview) return (
    <div className="budget-service-row">
      <strong>TROCA DE TECIDO</strong>
      <p>Confira os dados e as medidas antes de salvar.</p>
      <BudgetProductRow
        product={trocaPreview}
        catalog={catalogProducts}
        commercialType={commercialType}
        modoTrocaTecido
        compactMotorHelp
        onChange={next => setTrocaPreview({
          ...next, substituicaoTecido:true, priceManual:false
        })}
        onRemove={() => setTrocaPreview(null)}
        onRomana={(_, state) => setTrocaPreview(p => p ? {
          ...applySuggestedProductPrice(p,state.result?.preco_unitario),
          romana:state
        } : p)}
        onRomanaTeto={(_, state) => setTrocaPreview(p => p ? {
          ...applySuggestedProductPrice(p,state.result?.preco_unitario),
          romanaTeto:state
        } : p)}
        onRolo={(_, state) => setTrocaPreview(p => p ? {
          ...applySuggestedProductPrice(p,state.result?.preco_unitario),
          rolo:state
        } : p)}
        onDoubleVision={(_, state) => setTrocaPreview(p => p ? {
          ...applySuggestedProductPrice(p,state.result?.preco_unitario),
          doubleVision:state
        } : p)}
        onCurtain={() => undefined}
      />
      <button type="button" className="secondary-button"
        onClick={() => setTrocaPreview(null)}>
        Voltar aos servicos
      </button>
    </div>
  )

  return <article className="budget-service-row" onFocusCapture={selectZeroOnFocus}>
    <div className="service-row-title"><span>{String(service.id).padStart(2, '0')}</span><strong>{commercialDisplayText(service.service)}</strong><button type="button" className="row-remove" aria-label={`Remover ${service.service}`} onClick={onRemove}><Trash2 size={15} /></button></div>
    <div className="service-fields">
      {catalogServices.length > 0 && (
        <label className="field product-search-box">
          <span>Catálogo de serviços</span>
          <input
            autoComplete="off"
            placeholder="Buscar serviço..."
            value={buscaAberta ? buscaServico : linkedService?.descricao || (service.serviceId ? service.service : '')}
            onFocus={() => {
              setBuscaServico('')
              setBuscaAberta(true)
            }}
            onChange={e => {
              setBuscaServico(e.target.value)
              setBuscaAberta(true)
            }}
            onKeyDown={e => {
              if (e.key === 'Escape') setBuscaAberta(false)
            }}
          />
          {buscaAberta && (
            <FloatingProductSuggestions enabled={true} onClose={() => setBuscaAberta(false)}>
              <div className="product-suggestions">
                {mostrarTrocaTecido && termosServico.length > 0 && (
                  <button type="button" onClick={() => {
                    setTrocaPreview({
                      ...emptyProduct(service.id),
                      substituicaoTecido: true
                    })
                    setBuscaAberta(false)
                  }}>
                    <strong>TROCA DE TECIDO</strong>
                    <small>Calculo automatico - 80% da peca nova</small>
                  </button>
                )}
                {resultadosServico.map(item => (
                  <button type="button" key={item.id}
                    onClick={() => {
                      selectCatalogService(String(item.id))
                      setBuscaAberta(false)
                    }}>
                    <strong>{commercialDisplayText(item.descricao)}</strong>
                    <small>
                      {item.codigo} - {item.categoria} - {item.tipo_calculo === 'FAIXA_ALTURA' ? 'Por altura' : formatCurrency(Number(item.preco_venda)) + '/' + item.unidade}
                    </small>
                  </button>
                ))}
                {!resultadosServico.length && (
                  <span className="no-matches">Nenhum serviço encontrado</span>
                )}
                <button type="button" onClick={() => {
                  selectCatalogService('')
                  setBuscaAberta(false)
                }}>+ Serviço livre</button>
              </div>
            </FloatingProductSuggestions>
          )}
        </label>
      )}
      <label className="field"><span>Serviço</span><input className={commercialDisplayText(service.service) === service.service.toLocaleUpperCase('pt-BR') ? 'commercial-name' : undefined} value={service.service} onChange={e => update('service', e.target.value)} placeholder="Descrição do serviço" /></label>
      <label className="field service-details"><span>Detalhes</span><input value={detalhesBase} onChange={(e) => update('details', detalhesComDuplo(e.target.value, peDireitoDuplo))} /></label>
      <label className="field"><span>Unidade</span><select value={service.unit || 'UN'} disabled={Boolean(linkedService)} onChange={e => update('unit', e.target.value)}>{unidades.map(unit => <option key={unit} value={unit}>{unit === 'M2' ? 'M²' : unit}</option>)}</select></label>
      <label className="field"><span>Quantidade ({service.unit === 'M2' ? 'M²' : service.unit || 'UN'})</span><ZeroNumberInput min="0.0001" step="0.01" value={service.quantity} onValueChange={value => update('quantity', Math.max(0.0001, value))} /></label>
      {linkedService?.tipo_calculo === 'FAIXA_ALTURA' && <label className="field"><span>Altura (cm)</span><ZeroNumberInput min="0" step="0.1" value={service.heightCm || ''} onValueChange={updateHeight} /></label>}
      <label className="field"><span>Preço unitário</span><ZeroNumberInput min="0" step="0.01" value={service.value === 0 ? '' : service.value} onValueChange={value => onChange({ ...service, value, priceManual: true })} /></label>
      <label className="field"><span>Desconto</span><ZeroNumberInput min="0" step="0.01" value={service.discount === 0 ? '' : service.discount} onValueChange={value => update('discount', value)} /></label>
      {permiteDuplo && <label className="field">
        <span>P&eacute;-direito duplo (+100%)</span>
        <input type="checkbox" style={{width:18,height:18,minHeight:18,accentColor:"#df3038"}} checked={peDireitoDuplo}
          onChange={e => alterarDuplo(e.target.checked)} />
      </label>}
      <div className="service-subtotal"><span>Subtotal</span><strong>{formatCurrency(subtotal)}</strong></div>
    </div>
  </article>
}
