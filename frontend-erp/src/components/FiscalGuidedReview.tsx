import { useEffect, useState } from 'react'
import type { FiscalPreparation } from '../services/fiscal'
import { getFiscalConferenceData, type FiscalConferenceData, type FiscalTaxReview } from '../services/fiscalInfrastructure'
import { buildGuidedNfeReview, fiscalGtin, guidedPaymentOptions, supportedProfile, type GuidedReview } from '../services/fiscalGuidedReview'
import { formatCurrency } from '../types/budget'

export function FiscalGuidedReview({ documentId, preparation, configuracao, busy, onGenerate, onReviewPreparation }: {
  documentId: number
  preparation: FiscalPreparation
  configuracao: Record<string, unknown>
  busy: boolean
  onGenerate: (input: Record<string, unknown>, fundamento: string, itens: FiscalTaxReview[]) => void
  onReviewPreparation: (item?: FiscalPreparation['itens'][number]) => void
}) {
  const [dados, setDados] = useState<FiscalConferenceData | null>(null)
  const [error, setError] = useState('')
  const regime = configuracao.regime_tributario
  const supported = regime === 'SIMPLES_NACIONAL' && preparation.itens.length > 0 && !preparation.itens_fora_escopo.length
  useEffect(() => {
    let cancelled = false
    setDados(null); setError('')
    if (!supported) return
    getFiscalConferenceData(documentId, String(preparation.empresa_id), preparation.pedido_id, preparation.referencia_preparacao)
      .then(result => { if (!cancelled) setDados(result) })
      .catch(err => { if (!cancelled) setError(err instanceof Error ? err.message : String(err)) })
    return () => { cancelled = true }
  }, [documentId, preparation, supported])

  if (!supported) return <p>Esta operação exige revisão fiscal específica. Use a revisão avançada.</p>
  if (!dados) return <p role={error ? 'alert' : 'status'}>{error || 'Recuperando os dados da nota…'}</p>
  const profiles = Object.fromEntries(Object.entries(dados.produtos).map(([id, p]) => [id, p.perfil]))
  const unsupported = preparation.itens.filter(item => !supportedProfile(item, profiles[item.cadastro_id ?? 0]))
  const local = dados.destinatario?.estado?.trim().toUpperCase() === 'SP' && dados.emitente.uf === 'SP'
  const paymentOptions = guidedPaymentOptions(dados.pagamento)
  const paymentSupported = paymentOptions.length > 0
  const pixConfirmation = paymentOptions.length === 1 && paymentOptions[0] === '20' && dados.pagamento.tipo !== '20'
  const money = (value: string | null | undefined) => value == null ? '—' : formatCurrency(Number(value))
  const address = dados.destinatario
  return <form className="sale-fiscal-note" onSubmit={e => {
    e.preventDefault()
    setError('')
    const data = new FormData(e.currentTarget)
    const value = (name: string) => String(data.get(name) ?? '').trim()
    try {
      if (unsupported.length || !local || !address || !paymentSupported || !paymentOptions.includes(value('pagamento') as GuidedReview['pagamento'])) throw new Error('Revise os dados fiscais e o destinatário antes de continuar.')
      const codigosGtin = Object.fromEntries(preparation.itens.map(item => [item.item_id, value('gtin_' + item.item_id).toUpperCase()]))
      const input: GuidedReview = {
        municipio: value('municipio'), frete: value('frete') as GuidedReview['frete'],
        pagamento: value('pagamento') as GuidedReview['pagamento'],
        pagamentoPrazo: value('prazo') as GuidedReview['pagamentoPrazo'], fundamento: value('fundamento'),
        confirmado: data.get('confirmacao') === 'on',
        tributos: Object.fromEntries(preparation.itens.map(item => [item.item_id, value('tributos_' + item.item_id)])),
        semGtin: Object.fromEntries(preparation.itens.map(item => [item.item_id, codigosGtin[item.item_id] === 'SEM GTIN'])),
        codigosGtin,
        cfopPorItem: Object.fromEntries(preparation.itens.map(item => [item.item_id, value('cfop_' + item.item_id)])),
      }
      const revisao = buildGuidedNfeReview(preparation, profiles, input, regime)
      const itens = revisao.itens as FiscalTaxReview[]
      onGenerate(revisao, input.fundamento, itens.map(({ item_id, cfop, cst_csosn, origem }) => ({ item_id, cfop, cst_csosn, origem })))
    } catch (err) { setError(err instanceof Error ? err.message : String(err)) }
  }}>
    <div className="sale-fiscal-note-heading"><div><h4>Nota fiscal eletrônica</h4><small>Venda {preparation.numero_venda ?? '#' + preparation.pedido_id} · Dados recuperados do ERP</small></div><span>Prévia sem valor fiscal</span></div>
    <fieldset>
      <legend>Emitente</legend>
      <div className="sale-fiscal-party"><strong>{dados.emitente.nome}</strong><span>CNPJ {dados.emitente.documento} · {dados.emitente.cidade}/{dados.emitente.uf}</span></div>
    </fieldset>
    <fieldset>
      <legend>Destinatário</legend>
      <div className="sale-fiscal-party">
        <strong>{address?.nome || 'Destinatário não informado'}</strong>
        {address && <><span>CPF/CNPJ: {address.documento || 'Não informado'}</span>
          <span>{address.logradouro}, {address.numero} · {address.bairro}</span>
          <span>{address.cidade}/{address.estado} · CEP {address.cep}</span></>}
      </div>
      {dados.municipio ? <label>Código do município<input name="municipio" value={dados.municipio} readOnly /></label> :
        <label>Município IBGE do destinatário<input name="municipio" pattern="[0-9]{7}" maxLength={7} placeholder="Código não disponível no cadastro" required /></label>}
      {!local && <p role="alert">O preenchimento guiado está restrito à operação interna de SP. Revise o destinatário ou use a revisão avançada.</p>}
    </fieldset>
    <fieldset>
      <legend>Produtos</legend>
      {preparation.itens.map(item => {
        const produto = dados.produtos[item.cadastro_id ?? 0]
        const perfil = produto?.perfil
        const gtin = fiscalGtin(produto?.codigo_barras)
        return <div className="sale-fiscal-note-product" key={item.item_id}>
          <div className="sale-fiscal-note-product-head">
            <div><strong>{item.descricao}</strong><small>{item.quantidade_fiscal ?? item.quantidade} {item.unidade_fiscal ?? item.unidade} · {money(item.preco_unitario_fiscal ?? item.preco_unitario)}/unidade fiscal</small></div>
            <strong>{money(item.subtotal_fiscal ?? item.subtotal_comercial)}</strong>
          </div>
          <div className="sale-fiscal-note-fields">
            <label>NCM<input readOnly value={item.ncm ?? ''} placeholder="A classificar" /></label>
            <label>CFOP desta nota
              {supportedProfile(item, perfil) ? <select name={'cfop_' + item.item_id} defaultValue={perfil?.cfop_padrao_saida ?? ''} required>
                <option value="5101">5101 · Produção própria</option>
                <option value="5102">5102 · Mercadoria de terceiros</option>
              </select> : <input readOnly value={perfil?.cfop_padrao_saida ?? ''} placeholder="A configurar" />}
              {supportedProfile(item, perfil) && <small>Confirme conforme a operação real. Não altera o cadastro.</small>}
            </label>
            <label>GTIN / código de barras
              <input name={'gtin_' + item.item_id} defaultValue={gtin ?? ''} placeholder="GTIN ou SEM GTIN" maxLength={14} required />
              {!gtin && <small>Informe SEM GTIN somente se o produto realmente não possuir GTIN.</small>}
            </label>
            <label>Tributos aproximados (R$)
              <input name={'tributos_' + item.item_id} inputMode="decimal" type="number" min="0" step="0.01" placeholder="Valor da fonte conferida" required />
            </label>
          </div>
          {unsupported.includes(item) && <button type="button" className="sale-fiscal-secondary" onClick={() => onReviewPreparation(item)} disabled={busy}>
            {item.cadastro_id ? 'Revisar classificação deste produto' : 'Revisar vínculo do produto'}
          </button>}
          <details className="sale-fiscal-disclosure">
            <summary>Tributação cadastrada</summary>
            <small>Origem {item.origem ?? '—'} · CSOSN {perfil?.csosn ?? '—'} · PIS/COFINS {perfil?.cst_pis ?? '—'}/{perfil?.cst_cofins ?? '—'}</small>
          </details>
        </div>
      })}
      {unsupported.length > 0 && <p role="alert">Classificação fiscal pendente ou fora do escopo: {unsupported.map(item => item.descricao).join(', ')}.</p>}
      {unsupported.length > 0 && <small>CFOP, CSOSN e demais tributos devem estar conferidos no cadastro fiscal do produto. Não serão presumidos.</small>}
    </fieldset>
    <fieldset>
      <legend>Pagamento e transporte</legend>
      {dados.pagamento.formas.length > 0 && <small>Pagamento na venda: {dados.pagamento.formas.join(' / ')}</small>}
      {!paymentSupported && <p role="alert">Forma de pagamento salva não coberta pelo preenchimento guiado. Use a revisão avançada, sem substituir por outra forma.</p>}
      {pixConfirmation && <p>Confirme se foi Pix por chave ou QR estático. Para Pix dinâmico/integrado, use a revisão avançada.</p>}
      <label>Pagamento<select name="pagamento" required defaultValue={dados.pagamento.tipo && paymentOptions.includes(dados.pagamento.tipo) ? dados.pagamento.tipo : ''}>
        <option value="" disabled>Selecione</option>
        {paymentOptions.includes('03') && <option value="03">Cartão de crédito não integrado</option>}
        {paymentOptions.includes('01') && <option value="01">Dinheiro</option>}
        {paymentOptions.includes('20') && <option value="20">Pix por chave / QR estático</option>}
      </select></label>
      <label>Condição<select name="prazo" defaultValue={dados.pagamento.condicao ?? ''} required>
        <option value="" disabled>Selecione</option><option value="0">À vista</option><option value="1">A prazo</option>
      </select></label>
      <label>Transporte<select name="frete" required defaultValue="">
        <option value="" disabled>Selecione a modalidade real</option>
        <option value="3">Veículo próprio da empresa</option>
        <option value="4">Veículo próprio do cliente</option>
        <option value="9">Sem ocorrência de transporte</option>
      </select></label>
    </fieldset>
    <div className="sale-fiscal-total"><span>Total da NF-e em preparação</span><strong>{money(preparation.total_fiscal_nfe ?? preparation.total_comercial_venda)}</strong></div>
    <details className="sale-fiscal-disclosure">
      <summary>Revisão fiscal</summary>
      <p>Simples Nacional · Venda interna presencial · Consumidor final não contribuinte. Sem frete cobrado ou outros encargos.</p>
      <label>Fundamento da revisão<input name="fundamento" required minLength={20} maxLength={2000}
        defaultValue="Revisão fiscal conforme classificação cadastrada e operação conferida." /></label>
    </details>
    <label><input type="checkbox" name="confirmacao" required />Confirmei os dados, os GTIN comercial e tributável (ou ausência), a origem, a operação, o pagamento, o transporte e a estimativa dos tributos. Revisei ICMS 102 e PIS/COFINS conforme os CST cadastrados (49/49 ou 99/99), com PIS/COFINS a zero nesta operação e confirmo que não há outros encargos.</label>
    {error && <p role="alert">{error}</p>}
    <button type="submit" disabled={busy || !!unsupported.length || !local || !address || !paymentSupported}>Conferir NF-e</button>
  </form>
}
