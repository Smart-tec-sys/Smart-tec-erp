import { test } from 'node:test'
import assert from 'node:assert/strict'
import { buildGuidedNfeReview, guidedPaymentOptions, supportedProfile } from '../src/services/fiscalGuidedReview.ts'

const make = () => ({
  preparation: {
    tipo_documento: 'NFE', itens_fora_escopo: [], total_fiscal_nfe: '3367.21',
    itens: [{
      item_id: 83, cadastro_id: 84, tipo_item: 'PRODUTO', descricao: 'Produto sintético',
      ncm: '63039200', origem: '0', unidade_fiscal: 'M2', quantidade_fiscal: '15.3640',
      preco_unitario_fiscal: '219.1623275189', valor_bruto_fiscal: '3367.21',
      desconto_fiscal: null, desconto: '0.00', subtotal_fiscal: '3367.21',
    }],
  },
  profiles: {84: {ncm: '63039200', origem_mercadoria: '0', cfop_padrao_saida: '5101', csosn: '102', cst_pis: '99', cst_cofins: '99'}},
  input: {municipio: '3550308', frete: '3', pagamento: '03', pagamentoPrazo: '1',
    confirmado: true, fundamento: 'Revisão sintética com o perfil fiscal conferido.',
    tributos: {83: '1058.99'}, semGtin: {83: true}},
})
test('monta revisão conciliada, sem JSON manual, usando área e desconto nulo', () => {
  const {preparation, profiles, input} = make()
  const r = buildGuidedNfeReview(preparation, profiles, input, 'SIMPLES_NACIONAL')
  assert.equal(r.modalidade_frete, '3')
  assert.equal(r.itens[0].quantidade_tributavel, '15.3640')
  assert.equal(r.itens[0].valor_unitario_tributavel, '219.1623275189')
  assert.match(r.total_xml, /<vNF>3367.21<\/vNF>/)
  assert.match(r.total_xml, /<vTotTrib>1058.99<\/vTotTrib>/)
  assert.match(r.pagamento_xml, /<tPag>03<\/tPag>/)
  assert.match(r.pagamento_xml, /<tpIntegra>2<\/tpIntegra>/)
})
test('recusa perfil divergente, operação fora do escopo, confirmação ou GTIN ausentes', () => {
  for (const alter of [
    x => {x.profiles[84].csosn = '500'},
    x => {x.profiles[84].origem_mercadoria = '2'},
    x => {x.preparation.itens_fora_escopo = [84]},
    x => {x.input.confirmado = false},
    x => {x.input.semGtin[83] = false},
    x => {delete x.input.tributos[83]},
    x => {x.preparation.total_fiscal_nfe = '3368.21'},
  ]) {
    const x = make(); alter(x)
    assert.throws(() => buildGuidedNfeReview(x.preparation, x.profiles, x.input, 'SIMPLES_NACIONAL'))
  }
})
test('não confunde desconto fiscal explícito zero e desconto comercial', () => {
  const x = make(); x.preparation.itens[0].desconto_fiscal = '0.00'; x.preparation.itens[0].desconto = '15.00'
  assert.match(buildGuidedNfeReview(x.preparation, x.profiles, x.input, 'SIMPLES_NACIONAL').total_xml, /<vDesc>0.00<\/vDesc>/)
})
test('dinheiro à vista e total de vários itens com arredondamento exato', () => {
  const x = make()
  x.input.pagamento = '01'; x.input.pagamentoPrazo = '0'
  x.preparation.itens.push({...x.preparation.itens[0], item_id: 85, cadastro_id: 84, quantidade_fiscal: '1.0000',
    preco_unitario_fiscal: '10.005', valor_bruto_fiscal: '10.01', subtotal_fiscal: '9.01', desconto_fiscal: '1.00'})
  x.preparation.total_fiscal_nfe = '3376.22'; x.input.semGtin[85] = true; x.input.tributos[85] = '0.00'
  const r = buildGuidedNfeReview(x.preparation, x.profiles, x.input, 'SIMPLES_NACIONAL')
  assert.match(r.total_xml, /<vProd>3377.22<\/vProd>/)
  assert.match(r.total_xml, /<vDesc>1.00<\/vDesc>/)
  assert.match(r.pagamento_xml, /<vPag>3376.22<\/vPag>/)
  assert.doesNotMatch(r.pagamento_xml, /<card>/)
})


test('reutiliza GTIN explícito e recusa dígito inválido', () => {
  const x = make()
  x.input.semGtin[83] = false
  x.input.codigosGtin = {83: '7891234567895'}
  const r = buildGuidedNfeReview(x.preparation, x.profiles, x.input, 'SIMPLES_NACIONAL')
  assert.equal(r.itens[0].gtin, '7891234567895')
  assert.equal(r.itens[0].gtin_tributavel, '7891234567895')
  x.input.codigosGtin[83] = '7891234567894'
  assert.throws(() => buildGuidedNfeReview(x.preparation, x.profiles, x.input, 'SIMPLES_NACIONAL'))
  x.input.codigosGtin[83] = 'SEM GTIN'
  assert.throws(() => buildGuidedNfeReview(x.preparation, x.profiles, x.input, 'SIMPLES_NACIONAL'))
})

test('Pix genérico permite confirmar somente chave/QR estático e nunca presume código', () => {
  assert.deepEqual(guidedPaymentOptions({formas:['Pix'], condicao:'0', tipo:null}), ['20'])
  assert.deepEqual(guidedPaymentOptions({formas:['Pix estático'], condicao:'0', tipo:'20'}), ['20'])
  assert.deepEqual(guidedPaymentOptions({formas:['Pix dinâmico'], condicao:'0', tipo:null}), [])
  assert.deepEqual(guidedPaymentOptions({formas:['Pix'], condicao:null, tipo:null}), [])
  assert.deepEqual(guidedPaymentOptions({formas:['Pix','Dinheiro'], condicao:'0', tipo:null}), [])
  assert.deepEqual(guidedPaymentOptions({formas:['Cartão de crédito'], condicao:'1', tipo:'03'}), ['03'])
})

test('Pix estático 20 gera pagamento conciliado sem grupo card e bloqueia prazo', () => {
  const x = make()
  x.input.pagamento = '20'; x.input.pagamentoPrazo = '0'
  const xml = buildGuidedNfeReview(x.preparation,x.profiles,x.input,'SIMPLES_NACIONAL').pagamento_xml
  assert.match(xml, /<tPag>20<\/tPag><vPag>3367.21<\/vPag>/)
  assert.doesNotMatch(xml, /<card>/)
  x.input.pagamentoPrazo = '1'
  assert.throws(() => buildGuidedNfeReview(x.preparation,x.profiles,x.input,'SIMPLES_NACIONAL'), /à vista/)
  x.input.pagamento = '17'; x.input.pagamentoPrazo = '0'
  assert.throws(() => buildGuidedNfeReview(x.preparation,x.profiles,x.input,'SIMPLES_NACIONAL'))
})

test('permite revisar o CFOP da própria nota sem alterar o cadastro e limita o escopo', () => {
  const x = make()
  x.input.cfopPorItem = {83: '5102'}
  const r = buildGuidedNfeReview(x.preparation,x.profiles,x.input,'SIMPLES_NACIONAL')
  assert.equal(r.itens[0].cfop,'5102')
  assert.equal(x.profiles[84].cfop_padrao_saida,'5101')
  x.input.cfopPorItem = {83: '6102'}
  assert.throws(() => buildGuidedNfeReview(x.preparation,x.profiles,x.input,'SIMPLES_NACIONAL'), /CFOP/)
})


test('preserva o par CST cadastrado no XML: 49/49 homologado ou 99/99', () => {
  for (const cst of ['49','99']) {
    const x = make()
    x.profiles[84].cst_pis = cst; x.profiles[84].cst_cofins = cst
    assert(supportedProfile(x.preparation.itens[0], x.profiles[84]))
    const r = buildGuidedNfeReview(x.preparation, x.profiles, x.input, 'SIMPLES_NACIONAL')
    assert(r.itens[0].imposto_xml.includes('<PIS><PISOutr><CST>'+cst+'</CST><vBC>0.00</vBC><pPIS>0.00</pPIS><vPIS>0.00</vPIS>'))
    assert(r.itens[0].imposto_xml.includes('<COFINS><COFINSOutr><CST>'+cst+'</CST><vBC>0.00</vBC><pCOFINS>0.00</pCOFINS><vCOFINS>0.00</vCOFINS>'))
    assert.equal(x.profiles[84].cst_pis,cst)
    assert.equal(x.profiles[84].cst_cofins,cst)
  }
})

test('não presume CST ausente, diferente ou fora do escopo guiado', () => {
  for (const [pis,cofins] of [['49','99'],['99','49'],['01','01'],[null,'99'],['49',null]]) {
    const x = make()
    x.profiles[84].cst_pis = pis; x.profiles[84].cst_cofins = cofins
    assert(!supportedProfile(x.preparation.itens[0],x.profiles[84]))
    assert.throws(() => buildGuidedNfeReview(x.preparation,x.profiles,x.input,'SIMPLES_NACIONAL'), /Classificação fiscal/)
  }
})
