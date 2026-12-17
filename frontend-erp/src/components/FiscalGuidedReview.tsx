import { useEffect, useState } from 'react'
import type { FiscalPreparation } from '../services/fiscal'
import { getFiscalProductProfile, type FiscalTaxReview } from '../services/fiscalInfrastructure'
import { buildGuidedNfeReview, supportedProfile, type FiscalProductProfile, type GuidedReview } from '../services/fiscalGuidedReview'

export function FiscalGuidedReview({ preparation, configuracao, busy, onGenerate }: {
  preparation: FiscalPreparation
  configuracao: Record<string, unknown>
  busy: boolean
  onGenerate: (input: Record<string, unknown>, fundamento: string, itens: FiscalTaxReview[]) => void
}) {
  const [profiles, setProfiles] = useState<Record<number, FiscalProductProfile> | null>(null)
  const [error, setError] = useState('')
  const regime = configuracao.regime_tributario
  const supported = regime === 'SIMPLES_NACIONAL' && preparation.itens.length > 0 && !preparation.itens_fora_escopo.length
  useEffect(() => {
    let cancelled = false
    setProfiles(null); setError('')
    if (!supported) return
    const products = [...new Set(preparation.itens.map(item => item.cadastro_id ?? 0))]
    Promise.all(products.map(async id => [id, await getFiscalProductProfile(id, String(preparation.empresa_id))] as const))
      .then(entries => { if (!cancelled) setProfiles(Object.fromEntries(entries)) })
      .catch(err => { if (!cancelled) setError(err instanceof Error ? err.message : String(err)) })
    return () => { cancelled = true }
  }, [preparation, supported])
  if (!supported) return <p>Revisão guiada ainda não cobre esta operação. Use a revisão avançada.</p>
  if (!profiles) return <p role="status">{error || 'Consultando classificação fiscal cadastrada dos produtos…'}</p>
  const unsupported = preparation.itens.filter(item => !supportedProfile(item, profiles[item.cadastro_id ?? 0]))
  if (unsupported.length) return <p role="alert">Revise o cadastro fiscal ou use a revisão avançada: {unsupported.map(item => item.descricao).join(', ')}.</p>
  return <form onSubmit={e => {
    e.preventDefault()
    setError('')
    const data = new FormData(e.currentTarget)
    const value = (name: string) => String(data.get(name) ?? '').trim()
    try {
      const input: GuidedReview = {
        municipio: value('municipio'), frete: value('frete') as GuidedReview['frete'],
        pagamento: value('pagamento') as GuidedReview['pagamento'],
        pagamentoPrazo: value('prazo') as GuidedReview['pagamentoPrazo'], fundamento: value('fundamento'),
        confirmado: data.get('confirmacao') === 'on',
        tributos: Object.fromEntries(preparation.itens.map(item => [item.item_id, value('tributos_' + item.item_id)])),
        semGtin: Object.fromEntries(preparation.itens.map(item => [item.item_id, data.get('sem_gtin') === 'on'])),
      }
      const revisao = buildGuidedNfeReview(preparation, profiles, input, regime)
      const itens = revisao.itens as FiscalTaxReview[]
      onGenerate(revisao, input.fundamento, itens.map(({ item_id, cfop, cst_csosn, origem }) => ({ item_id, cfop, cst_csosn, origem })))
    } catch (err) { setError(err instanceof Error ? err.message : String(err)) }
  }}>
    <h4>Conferência da NF-e</h4>
    <p>Venda interna presencial a consumidor final não contribuinte, Simples Nacional. Os códigos abaixo vêm do cadastro fiscal do produto.</p>
    <fieldset>
      <legend>Mercadorias</legend>
      {preparation.itens.map(item => {
        const perfil = profiles[item.cadastro_id ?? 0]
        return <div key={item.item_id}>
          <strong>{item.descricao}</strong>
          <p>NCM {item.ncm} · CFOP {perfil.cfop_padrao_saida} · Origem {item.origem} · CSOSN {perfil.csosn} · PIS/COFINS {perfil.cst_pis}/{perfil.cst_cofins}</p>
          <label>Valor aproximado dos tributos (R$), conforme fonte fiscal conferida
            <input name={'tributos_' + item.item_id} inputMode="decimal" type="number" min="0" step="0.01" required />
          </label>
        </div>
      })}
      <label><input type="checkbox" name="sem_gtin" required />Confirmei que todos os produtos estão sem GTIN.</label>
    </fieldset>
    <label>Município IBGE do destinatário<input name="municipio" pattern="[0-9]{7}" maxLength={7}
      placeholder="Código IBGE conferido" required /></label>
    <label>Transporte<select name="frete" required defaultValue="">
      <option value="" disabled>Selecione a modalidade real</option>
      <option value="3">Veículo próprio da empresa</option>
      <option value="4">Veículo próprio do cliente</option>
      <option value="9">Sem ocorrência de transporte</option>
    </select></label>
    <label>Pagamento<select name="pagamento" required defaultValue="">
      <option value="" disabled>Selecione</option>
      <option value="03">Cartão de crédito não integrado</option>
      <option value="01">Dinheiro</option>
    </select></label>
    <label>Condição<select name="prazo" defaultValue="" required>
      <option value="" disabled>Selecione</option><option value="0">À vista</option><option value="1">A prazo</option>
    </select></label>
    <label>Fundamento da revisão<input name="fundamento" required minLength={20} maxLength={2000}
      defaultValue="Revisão fiscal conforme classificação cadastrada e operação conferida." /></label>
    <p>Total fiscal: R$ {preparation.total_fiscal_nfe ?? preparation.total_comercial_venda}.</p>
    <label><input type="checkbox" name="confirmacao" required />Confirmei dados do destinatário, operação presencial interna, códigos, estimativa, ausência de frete cobrado e demais encargos. Revisei ICMS 102, PIS e COFINS 99 com valores a zero nesta operação. Assumo a responsabilidade fiscal pela revisão.</label>
    {error && <p role="alert">{error}</p>}
    <button type="submit" disabled={busy}>Conferir rascunho da NF-e</button>
  </form>
}
