# NFS-e V1 — preparação consultiva da venda

## Escopo (24/12/2026)

Primeira entrega de desenvolvimento: **Vendas → ações → Emitir → NFS-e**.
O modal mostra a nota em preparação, com prestador e tomador recuperados do
cadastro da empresa/venda, descrição, quantidades e valores comerciais dos
serviços. Mercadorias ficam fora da nota de serviço.

* GET /fiscal/vendas/{pedido_id}/nfse/preparacao e POST no mesmo caminho para
  conferência local da revisão, com resposta não armazenável (no-store).
* Reutiliza fiscal_service.preparar_venda: tenant, venda, itens, classificação
  e exclusividade de serviços já incorporados à NF-e. Também bloqueia um
  registro local de NFS-e não cancelado da mesma venda.
* Usa a referência da preparação para detectar alterações de venda ou cadastro
  antes da revisão. Não faz desconto/rateio fiscal automático.
* Exige competência, município da prestação, código nacional, discriminação,
  retenção do ISS e confirmação explícita de classificação comum aos serviços.
  O código municipal e NBS podem ser preenchidos se aplicáveis. Não presume
  código, competência, município, retenção, alíquotas nem enquadramento.
* Para o cenário inicial do Simples Nacional/MEI, indica o Emissor Nacional
  (leiaute alvo 1.02), sem fazer qualquer chamada externa. Outros regimes e
  vendas via revenda ficam pendentes de revisão específica. Um único grupo de
  serviços da mesma classificação por prévia; grupos distintos serão tratados
  antes de implementar emissão.
* A conferência é **somente local**, transitória. Não há validação oficial de
  códigos, ISS, NBS, IBS/CBS, persistência, numeração/DPS, autorização, assinatura,
  transmissão, XML, PDF fiscal ou lançamento financeiro. Nenhuma alteração de
  tabela, certificado ou configuração fiscal de produção.

## Documentação oficial para as próximas fases

- Portal NFS-e — [Documentação atual (produção)](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual).
- [Documentação técnica de homologação](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/producao-restrita).
- [Endereços oficiais das APIs](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/apis-prod-restrita-e-producao).
- [Migração do Simples Nacional de São Paulo](https://notadomilhao.sf.prefeitura.sp.gov.br/noticias/migracao-de-contribuintes-do-simples-nacional-para-o-ambiente-nacional/).

Reconfirmar versão, endpoints de teste e tabelas vigentes antes de implementar
DPS/assinatura/transmissão. Nunca usar código fiscal de fixture em operação real.

## Validação

- tests/test_fiscal_preparacao.py: testes em SQLite, sem conexão fiscal e sem
  writes na preparação; empresa isolada, venda mista, alteração de referência,
  dados inválidos e duplicidade local.
- frontend-erp/tests/fiscalNfseBrowser.test.mjs: modal em Chromium desktop e
  mobile, com API simulada; nenhuma rota de emissão ou numeração é usada.
- frontend-erp: npm run build.

## Próxima entrega

Cadastrar/validar classificação fiscal dos serviços (tabelas oficiais e
aprovação fiscal por empresa), permitir recuperação de revisão persistida,
tratar a escolha explícita de tomador de revendas e grupos distintos; integrar
DPS em produção restrita antes de qualquer nota de produção.
