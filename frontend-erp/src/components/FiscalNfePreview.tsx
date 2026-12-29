import { formatCurrency } from '../types/budget'

const NS = 'http://www.portalfiscal.inf.br/nfe'
const text = (node: Element | undefined, name: string) => node?.getElementsByTagNameNS(NS, name)[0]?.textContent?.trim() ?? ''
const child = (node: Element | undefined, name: string) => node?.getElementsByTagNameNS(NS, name)[0]
const money = (value: string) => value && Number.isFinite(Number(value)) ? formatCurrency(Number(value)) : '—'
const formPayment: Record<string, string> = { '01': 'Dinheiro', '03': 'Cartão de crédito', '04': 'Cartão de débito', '17': 'Pix QR dinâmico', '20': 'Pix por chave / QR estático' }
const freight: Record<string, string> = { '0': 'Emitente', '1': 'Destinatário', '2': 'Terceiros', '3': 'Veículo próprio do emitente', '4': 'Veículo próprio do destinatário', '9': 'Sem ocorrência de transporte' }

/** Exibe os campos do XML exato que será submetido à validação; não é DANFE. */
export function FiscalNfePreview({ xml }: { xml: string }) {
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  const info = doc.getElementsByTagNameNS(NS, 'infNFe')[0]
  if (!info || doc.getElementsByTagName('parsererror').length) return <p role="alert">Não foi possível exibir a prévia. Confira o XML antes de prosseguir.</p>
  const ide = child(info, 'ide'), emit = child(info, 'emit'), dest = child(info, 'dest')
  const total = child(info, 'ICMSTot'), transp = child(info, 'transp')
  const items = Array.from(info.getElementsByTagNameNS(NS, 'det'))
  const payments = Array.from(info.getElementsByTagNameNS(NS, 'detPag'))
  const address = (party: Element | undefined, name: string) => {
    const a = child(party, name)
    return [text(a, 'xLgr'), text(a, 'nro'), text(a, 'xCpl'), text(a, 'xBairro'), text(a, 'xMun') + '/' + text(a, 'UF'), text(a, 'CEP')].filter(Boolean).join(' · ')
  }
  return <div className="sale-fiscal-note">
    <div className="sale-fiscal-note-heading"><div><h4>Nota fiscal eletrônica</h4><small>Número sugerido {text(ide, 'nNF')} · Série {text(ide, 'serie')}</small></div><span>Prévia sem autorização fiscal</span></div>
    <div className="sale-fiscal-preview-parties">
      <section><small>Emitente</small><strong>{text(emit, 'xNome')}</strong><span>CNPJ {text(emit, 'CNPJ')}</span><span>{address(emit, 'enderEmit')}</span></section>
      <section><small>Destinatário</small><strong>{text(dest, 'xNome')}</strong><span>{text(dest, 'CPF') || text(dest, 'CNPJ')}</span><span>{address(dest, 'enderDest')}</span></section>
    </div>
    <section><h4>Natureza da operação</h4><p>{text(ide, 'natOp')}</p></section>
    <section><h4>Produtos</h4>
      {items.map((item, index) => {
        const prod = child(item, 'prod')
        return <div key={item.getAttribute('nItem') || index} className="sale-fiscal-note-product">
          <div className="sale-fiscal-note-product-head"><div><strong>{text(prod, 'xProd')}</strong><small>{text(prod, 'qCom')} {text(prod, 'uCom')} · {money(text(prod, 'vUnCom'))}/unidade</small></div><strong>{money(text(prod, 'vProd'))}</strong></div>
          <small>NCM {text(prod, 'NCM')} · CFOP {text(prod, 'CFOP')} · GTIN {text(prod, 'cEAN')} · Desconto {money(text(prod, 'vDesc') || '0')}</small>
          <small>Tributos aproximados: {money(text(child(item, 'imposto'), 'vTotTrib'))}</small>
        </div>
      })}
    </section>
    <section><h4>Pagamento e transporte</h4>
      {payments.map((p, i) => <p key={i}>{formPayment[text(p, 'tPag')] ?? 'Forma ' + text(p, 'tPag')} · {text(p, 'indPag') === '0' ? 'À vista' : text(p, 'indPag') === '1' ? 'A prazo' : ''} · {money(text(p, 'vPag'))}</p>)}
      <p>{freight[text(transp, 'modFrete')] ?? 'Modalidade ' + text(transp, 'modFrete')}</p>
    </section>
    <div className="sale-fiscal-total"><span>Total da nota</span><strong>{money(text(total, 'vNF'))}</strong></div>
  </div>
}
