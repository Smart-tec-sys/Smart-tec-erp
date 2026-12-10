# NF-e: ensaio isolado em homologação

O fluxo é restrito a NF-e modelo 55, emitente SP, operação normal e venda
de produtos com NCM aprovado. Para venda por revenda, o destinatário fiscal
deve ser informado explicitamente e fica vinculado ao digest e ao snapshot da
preparação; isso não altera o cliente comercial, comissão ou total da venda.
Serviços, rateios divergentes e dados fiscais incompletos permanecem fora da
emissão. O destinatário recebe a razão de homologação exigida pela SEFAZ; os
demais dados são obtidos da venda e dos cadastros, sem usar o XML fictício do
laboratório.

Na infraestrutura fiscal da venda, selecione o estabelecimento e salve a
preparação. A revisão fiscal estruturada para gerar XML deve informar:

- `revisao_fiscal_confirmada`, `fundamento_revisao`,
  `codigo_municipio_destinatario`, `indicador_ie_destinatario` e,
  quando contribuinte, `ie_destinatario`;
- `tipo_operacao`, `destino_operacao`, `finalidade`, `consumidor_final`,
  `presenca`, `intermediador` quando aplicável, `formato_danfe` e
  `modalidade_frete`;
- `itens`, cada um com `item_id`, `cfop`, `cst_csosn`, `origem`,
  `gtin`, `gtin_tributavel`, `unidade_tributavel`,
  `quantidade_tributavel`, `valor_unitario_tributavel` e `imposto_xml`;
- `total_xml` e `pagamento_xml`. Os grupos XML devem usar o namespace
  `http://www.portalfiscal.inf.br/nfe` e conter os valores revisados pelo
  responsável fiscal. Não há cálculo automático de tributos.

O rascunho é validado estruturalmente pelo XSD e não reserva numeração. A
confirmação posterior vincula o hash do XML à revisão, reserva o número e
permite a assinatura A1. XSD não substitui conferência fiscal nem garante
aceitação na SEFAZ.

A revisão das instalações registra somente o encaminhamento (pendente,
avaliar como mercadoria em NF-e ou avaliar como serviço em NFS-e) e uma
justificativa; não classifica tributos nem libera o serviço para emissão.
NFS-e não está implementada.

A emissão e a consulta usam tabela adicional definida na migration de
homologação. Não execute migrations em produção sem autorização. O envio
exige, além da configuração autenticada de cofre e SEFAZ-SP já existente,
`SMARTTEC_ENV=staging` e `SMARTTEC_FISCAL_HOMOLOGACAO_ENVIO=1`; o envio
é bloqueado por padrão. O contexto mTLS atual requer Linux com `memfd_create`.

Antes do envio é persistida uma tentativa inconclusiva, única por venda e
ambiente. Timeout ou resultado ambíguo exige consulta por chave e nunca
provoca retransmissão automática. Os códigos 204/539 permanecem inconclusivos
e exigem consulta. Os códigos 301/302 são terminais, mas não permitem
reemissão. Somente a rejeição 297 permite preparar outro documento, mediante
fundamento obrigatório e vínculo imutável ao documento rejeitado; o documento
anterior permanece preservado. Uma autorização só é registrada após conferir
chave, digest e XSD do `nfeProc`.

O DANFE é gerado localmente apenas para emissão registrada como autorizada,
após conferência do schema, chave e protocolo do `nfeProc`. Utilize o botão
de download na venda. A renderização usa BrazilFiscalReport 1.5.0, licenciado
sob LGPL-3.0; antes de distribuir a aplicação, verificar as obrigações dessa
licença e disponibilizar os respectivos avisos e textos de licença.

## Roteiro para futura homologação real

1. Criar/autorizar o banco local isolado `smarttec_fiscal_homologacao` e
   validar nele migrations, numeração, concorrência e idempotência. A role
   local disponível não tem `CREATEDB`; nenhuma migration foi executada.
   Depois, instalar as migrations no ambiente de homologação autorizado.
2. Em ambiente Linux isolado, configurar tenant, estabelecimento, numeração,
   schemas oficiais e cofre A1 existente. Conferir certificado, cadeia, LCR,
   validade, CNPJ e acesso autorizado a KMS/Lambda, sem expor PFX ou senha.
3. Com responsável fiscal, validar destinatário explícito da revenda,
   operação, itens, NCM, CFOP, CST/CSOSN, impostos, pagamentos e totais.
   Revisar as instalações como itens fora do escopo de NF-e; encaminhamento
   não substitui classificação tributária nem permite emissão.
4. Gerar e revisar o XML, confirmar seu hash e assinar. Somente após aprovação
   específica do ensaio, habilitar as flags de homologação documentadas acima.
5. Enviar uma vez para homologação SP. Em timeout, duplicidade ou retorno
   ambíguo, consultar a chave sem retransmitir. Reemissão é permitida somente
   para rejeição 297 após registrar fundamento e preparar novo documento;
   rejeições 301/302 não são reemitíveis por este fluxo.
6. Após autorização, conferir protocolo, XML e DANFE, inclusive leitura do
   código de barras, e registrar o resultado da homologação.

O fluxo foi exercitado com respostas e certificados sintéticos, sem conexão
SEFAZ, AWS ou PostgreSQL de produção. A migration e concorrência ainda exigem
ensaio no banco PostgreSQL local isolado; a SEFAZ e o mTLS exigem homologação
efetiva. Produção permanece bloqueada.
