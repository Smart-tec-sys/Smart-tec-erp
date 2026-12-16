import { Document, Image, Page, Text, View } from '@react-pdf/renderer'
import type { DocumentProps } from '@react-pdf/renderer'
import type { BudgetPdfData } from '../../services/budgetPdfData'
import { budgetFinancialVisibility } from '../../services/budgetPdfData'
import { styles as s } from './budgetPdfStyles'
import { commercialDisplayText as display } from '../../utils/commercialDisplay'

const money = (value: number | null) => value == null ? '—' : new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(value)

function ItemTable({ items, prices, services = false, finalPrices = false, linePriceBreakdown = false }: { items: BudgetPdfData['products']; prices: boolean; services?: boolean; finalPrices?: boolean; linePriceBreakdown?: boolean }) {
  const discounts = prices && !finalPrices && items.some(item => 'discount' in item && typeof item.discount === 'number' && item.discount > 0)
  const widths = services
    ? !prices ? ['83%', '17%'] : finalPrices ? ['66%', '17%', '17%'] : linePriceBreakdown ? ['46%', '10%', '15%', '14%', '15%'] : discounts ? ['51%', '10%', '13%', '12%', '14%'] : ['59%', '11%', '15%', '15%']
    : !prices ? ['60%', '23%', '17%'] : finalPrices ? ['43%', '23%', '17%', '17%'] : linePriceBreakdown ? ['31%', '16%', '9%', '14%', '14%', '16%'] : discounts ? ['34%', '17%', '10%', '13%', '12%', '14%'] : ['42%', '17%', '11%', '15%', '15%']
  const quantityColumn = services ? 1 : 2
  const priceColumn = quantityColumn + 1
  const headers = ['Descrição', ...(!services ? ['Medidas'] : []), 'Qtd. / un.', ...(prices ? finalPrices ? ['Preço final'] : linePriceBreakdown ? ['Subtotal item','Desconto','Total'] : ['Valor unit.', ...(discounts ? ['Desconto'] : []), 'Total'] : [])]
  return <View>
    <View style={s.tableHead} minPresenceAhead={45}>
      {headers.map((header, column) => <Text key={header} style={[s.cell, s.headText, column >= quantityColumn ? s.numeric : {}, { width: widths[column] }]}>{display(header)}</Text>)}
    </View>
    {items.map((item, index) => <View key={index} style={s.row}>
          <View style={[s.cell, { width: widths[0] }]}>
            <Text style={s.itemName}>{display(item.description, [item.internalCode])}</Text>
            {!services && item.material && <Text style={s.secondary}>Material / tecido: {item.material}</Text>}
            {!services && item.color && <Text style={s.secondary}>Cor: {item.color}</Text>}
            {item.observation && <Text style={s.secondary}>{item.observation}</Text>}
          </View>
          {!services && <Text style={[s.cell, { width: widths[1] }]}>{item.measure || '—'}</Text>}
          <Text style={[s.cell, s.numeric, { width: widths[quantityColumn] }]}>{item.quantity.toLocaleString('pt-BR')} {item.unit}</Text>
          {prices && 'unitPrice' in item && <>
            {!finalPrices && !linePriceBreakdown && <Text style={[s.cell, s.numeric, { width: widths[priceColumn] }]}>{money(item.unitPrice)}</Text>}
            {linePriceBreakdown && <Text style={[s.cell, s.numeric, { width: widths[priceColumn] }]}>{money(item.lineSubtotal??null)}</Text>}
            {(discounts || linePriceBreakdown) && <Text style={[s.cell, s.numeric, { width: widths[priceColumn + 1] }]}>{item.discount != null && item.discount > 0 ? money(item.discount) : '—'}</Text>}
            <Text style={[s.cell, s.numeric, { width: widths[priceColumn + (finalPrices ? 0 : (discounts || linePriceBreakdown) ? 2 : 1)] }]}>{money(item.subtotal)}</Text>
          </>}
    </View>)}
    {!items.length && <Text style={s.empty}>Nenhum item informado.</Text>}
  </View>
}

function Summary({ data }: { data: BudgetPdfData }) {
  const f = data.finance
  const rows: Array<[string, number | null]> = f.kind === 'customer'
    ? [['VALOR TOTAL', f.customerTotal]]
    : f.kind === 'direct'
      ? [['Subtotal', f.total], ...(f.discount != null && f.discount > 0 ? [['Desconto', f.discount] as [string, number | null]] : []), ['Total', f.finalTotal]]
      : [['Valor-base Smart-tec', f.smartTotal], [`Acréscimo parceiro / revenda${f.resellerPercent != null ? ` (${f.resellerPercent.toLocaleString('pt-BR')}%)` : ''}`, f.resellerValue], ...(f.rt != null ? [[f.kind==='reseller' && f.rtPercent!=null ? 'RT do representante ('+f.rtPercent.toLocaleString('pt-BR')+'%)' : 'RT', f.rt] as [string, number | null]] : []), ...(f.kind==='internal'&&f.bankFee !== null ? [['Taxa bancária', f.bankFee] as [string, number | null]] : []), ['Total cliente final', f.customerTotal]]
  return <View style={s.summary} wrap={false}>
    {rows.map(([label, value], index) => <View key={label} style={index === rows.length - 1 ? [s.summaryRow, s.final] : s.summaryRow}>
      <Text style={s.summaryLabel}>{display(label)}</Text>
      <Text style={index === rows.length - 1 ? s.finalValue : s.summaryValue}>{money(value)}</Text>
    </View>)}
  </View>
}

export function BudgetPdfDocument({ data }: DocumentProps & { data: BudgetPdfData }) {
  const visibility = budgetFinancialVisibility(data.mode)
  const isSale = data.documentKind === 'sale'
  const documentTitle = isSale ? 'VENDA' : 'ORÇAMENTO'
  return <Document title={`${documentTitle} ${data.number}`} author={display(data.company)} subject={data.mode === 'reseller_internal' ? 'Interno Smart-tec' : data.mode==='reseller_commercial'?'Comercial da revenda':'Proposta comercial'}>
    <Page size="A4" style={s.page} wrap>
      <View style={s.header} wrap={false}>
        <View style={s.logoBlock}>
          {data.companyLogo && <Image src={data.companyLogo} style={s.logo} />}
        </View>
        <View style={s.companyBlock}>
          {data.companyLegalName && <Text style={s.brand}>{display(data.companyLegalName)}</Text>}
          {data.companyDocument && <Text style={s.companyLine}>{data.companyDocument.replace(/\D/g, '').length === 14 ? 'CNPJ' : 'DOCUMENTO'}: {data.companyDocument}</Text>}
          {data.companyAddress && <Text style={s.companyLine}>{display(data.companyAddress)}</Text>}
        </View>
        <View style={s.contacts}>
          {data.companyPhones.map((phone, index) => <Text key={index}>{phone}</Text>)}
          {data.companyEmail && <Text>{data.companyEmail}</Text>}
          {data.companySite && <Text>{data.companySite}</Text>}
          {data.companySeller && <Text>VENDEDOR: {display(data.companySeller)}</Text>}
        </View>
      </View>
      <View style={s.documentMeta} wrap={false}>
        <Text style={s.title}>{documentTitle} Nº {data.number}</Text>
        <View style={s.meta}>
          <Text>DATA: {data.date}</Text>
          {!isSale && <Text>VALIDADE: {data.validity}</Text>}
          {(data.mode === 'direct'||data.mode === 'reseller_internal') && <Text>TABELA COMERCIAL: {display(data.commercialTable)}</Text>}
        </View>
      </View>
      {data.mode === 'reseller_internal' && <Text style={s.internal}>DOCUMENTO INTERNO - NÃO ENVIAR AO CLIENTE</Text>}
      {data.mode === 'reseller_commercial' && <Text style={s.internal}>DEMONSTRATIVO COMERCIAL DA REVENDA - NÃO ENVIAR AO CLIENTE FINAL</Text>}
      <Text style={s.section} minPresenceAhead={45}>CLIENTE</Text>
      <View style={s.customer}>
        <Text style={s.customerName}>{display(data.customer.name)}</Text>
        {data.customer.document && <Text style={s.line}>DOCUMENTO: {data.customer.document}</Text>}
        {(data.customer.phone || data.customer.email) && <Text style={s.line}>{[data.customer.phone ? `TELEFONE: ${data.customer.phone}` : '', data.customer.email ? `E-MAIL: ${data.customer.email}` : ''].filter(Boolean).join('   •   ')}</Text>}
        {data.customer.address && <Text style={s.line}>{display(data.customer.address)}</Text>}
        {data.mode === 'reseller_internal' && <View style={s.commercial}>
          <Text>REVENDA: {display(data.reseller)}</Text>
          {data.seller && <Text>VENDEDOR: {display(data.seller)}</Text>}
          {data.representative && <Text>REPRESENTANTE: {display(data.representative)}</Text>}
        </View>}
        {data.mode === 'reseller_commercial' && <Text style={s.line}>REVENDA: {display(data.reseller)}</Text>}
      </View>
      <Text style={s.section} minPresenceAhead={65}>ITENS</Text>
      <ItemTable items={data.products} prices={visibility.itemPrices} finalPrices={data.mode==='reseller_client'||data.mode==='reseller_commercial'} linePriceBreakdown={data.mode==='direct'&&data.finance.linePriceBreakdown===true} />
      {data.services.length > 0 && <>
        <Text style={s.section} minPresenceAhead={65}>SERVIÇOS</Text>
        <ItemTable items={data.services} prices={visibility.itemPrices} services finalPrices={data.mode==='reseller_client'||data.mode==='reseller_commercial'} linePriceBreakdown={data.mode==='direct'&&data.finance.linePriceBreakdown===true} />
      </>}
      <Summary data={data} />
      {data.paymentConditions && <>
        <Text style={s.section} minPresenceAhead={35}>CONDIÇÕES DE PAGAMENTO</Text>
        <Text style={s.notes}>{data.paymentConditions}</Text>
      </>}
      {(data.saleCustomerNotes || data.notes.trim()) && <>
        <Text style={s.section} minPresenceAhead={35}>OBSERVAÇÕES</Text>
        {data.saleCustomerNotes && <Text style={s.notes}>{data.saleCustomerNotes}</Text>}
        {data.notes.trim() && (isSale
          ? <Text style={[s.notes, data.saleCustomerNotes ? {marginTop: 5} : {}]}>{data.notes.trim()}</Text>
          : data.mode==='reseller_client'||data.mode==='reseller_commercial'
            ? data.notes.split('\n\n').map((paragraph,index)=><View key={index} wrap={false}><Text style={s.notes}>{paragraph}</Text></View>)
            : <Text style={s.notes}>{data.notes}</Text>)}
      </>}
      {data.mode === 'reseller_internal' && data.internalNotes && <>
        <Text style={s.section} minPresenceAhead={35}>DEMONSTRATIVO E OBSERVAÇÕES INTERNAS — NÃO ENVIAR AO CLIENTE</Text>
        <Text style={s.notes}>{data.internalNotes}</Text>
      </>}
      {data.mode === 'reseller_internal' && data.technicalNotes && <>
        <Text style={s.section} minPresenceAhead={35}>FICHA TÉCNICA INTERNA SMART-TEC</Text>
        {data.technicalNotes.split('\n\n').map((paragraph,index)=><View key={index} wrap={false}><Text style={s.notes}>{paragraph}</Text></View>)}
      </>}
      <View style={s.acceptance} wrap={false}>
        <View style={s.acceptanceFields}>
          <View>
            <View style={s.signature} />
            <Text style={s.acceptanceText}>NOME / ASSINATURA</Text>
          </View>
          <View>
            <View style={s.acceptanceDate} />
            <Text style={s.acceptanceText}>DATA: ____ / ____ / ______</Text>
          </View>
        </View>
        {!isSale && data.validity !== '—' && <Text style={s.acceptanceText}>Proposta válida até {data.validity}.</Text>}
      </View>
      <View style={s.footer} fixed>
        <Text>{[display(data.company), `${documentTitle} ${data.number}`].filter(Boolean).join(' · ')}</Text>
        <Text render={({ pageNumber, totalPages }) => `${pageNumber} / ${totalPages}`} />
      </View>
    </Page>
  </Document>
}
