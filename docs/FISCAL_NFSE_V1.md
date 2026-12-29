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


## Entrega 3 — validação estrutural da DPS 1.02 (24/12/2026)

- A revisão segue consultiva. Após revisão e classificação fiscal confirmada,
  o botão **Validar DPS de teste** reutiliza os dados da venda.
- POST /fiscal/vendas/{pedido_id}/nfse/dps-previa recalcula a preparação por
  empresa e confere sua referência. Não recebe XML, série ou número do cliente.
- Escopo explícito: CNPJ numérico, Simples Nacional/MEI, operação nacional
  normal tributável de ISS, sem retenção, regime especial, deduções ou
  descontos de serviço, destinatário igual ao tomador. O responsável fiscal
  precisa confirmar esse cenário. Outros cenários ficam bloqueados.
- Série e número exclusivamente fictícios, tpAmb=2. O XML unsigned é criado
  e descartado em memória após validar o XSD oficial de produção restrita
  20261208 (leiaute 1.02); resposta sem XML/Id, apenas SHA-256, total e
  pendências. XSD não equivale a validação de regras de negócio.
- Para ME/EPP, sem estimativa percentual confirmada, o grupo tributário é
  omitido e marcado como pendente. Nenhuma alíquota estimada automaticamente.
  A API aceita o percentual confirmado apenas para o ensaio, sem persistir.
  Para MEI, o grupo traz o indicador de não informação de estimativa.
  IBS/CBS, eventual incidência especial, alíquotas, regras municipais e
  validações do provedor permanecem pendentes de integração.
- O município do tomador ainda não está no cadastro de clientes; só se
  reutiliza o código do prestador quando cidade e UF correspondem, ou se
  usa o código próprio se estiver disponível. Caso contrário, endereço
  omitido e pendência explícita. Não se confunde local da prestação com
  domicílio do cliente.
- Pacote XSD oficial preservado em `app/services/schemas/nfse-v102-20261208`
  com manifesto de SHA-256; validação offline e sem modificações dos XSDs.
  Fonte: [Documentação de produção restrita do Portal NFS-e](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/producao-restrita).
- Nenhum novo script de migração, gravação de revisão ou documento fiscal.
  A entrega anterior do cadastro fiscal de serviços requer sua própria
  migração em ambiente de desenvolvimento antes do uso.
- Próxima fase: parametrizar tributação, municípios e sequências de DPS,
  assinatura apenas com certificado autorizado, validação de regras de
  negócio e integração explícita com o ambiente de homologação. Não enviar
  a prévia de teste a nenhum provedor.

## Entrega 4 — parâmetros por competência e assinatura de laboratório (24/12/2026)

- Fiscal > NFS-e passa a abrir uma tela própria, com atalhos para vendas e
  serviços. Os parâmetros fiscais confirmados são recuperados por empresa e
  competência; somente administradores podem gravá-los.
- O percentual de estimativa de tributos do Simples Nacional é fornecido e
  confirmado pelo responsável fiscal, não calculado ou presumido pelo ERP.
  MEI mantém a indicação de ausência de estimativa. O percentual não é
  confundido com alíquota do ISS. Mudanças no contexto fiscal invalidam a
  confirmação anterior, e alterações concorrentes exigem nova revisão.
- Os parâmetros ficam em chave versionada própria em Empresa.configuracoes,
  preservando outros dados já existentes. Não há nova migração nesta etapa.
- A DPS consultiva reaproveita a configuração da competência. Com parâmetros
  confirmados, ensaia assinatura XMLDSig de laboratório com RSA e certificado
  PFX fictício efêmero; valida a referência, o XSD e a integridade da
  compactação GZip/Base64 em memória. Não acessa o certificado real, não
  persiste o XML, não reserva números e não comunica com o provedor.
- O perfil legado RSA-SHA1/SHA1/C14N enveloped foi adotado exclusivamente
  para o laboratório. A especificação de assinatura e o contrato JSON da
  API do leiaute atual devem ser confirmados antes de integração externa;
  o Swagger de produção restrita não pôde ser consultado no ambiente de teste.
  O ensaio não certifica aceitação pelo provedor nem equivale a autorização
  fiscal. O indicador de assinatura oficial permanece falso.
- Próxima etapa obrigatória: sequência própria por empresa/ambiente para
  DPS, persistência idempotente de solicitações e estados, regras tributárias
  e municipais aplicáveis, validação do certificado A1 e contrato oficial
  vigente, transmissão/consulta exclusivamente em homologação primeiro.
  O fluxo de NF-e e o ambiente de produção permanecem intocados.

## Entrega 5 — controle local da DPS em homologação (24/12/2026)

- Implementação aditiva: `fiscal_nfse_numeracoes` e `fiscal_nfse_dps_locais`;
  nenhuma alteração nas tabelas, sequências ou envios da NF-e.
- Aplicar **somente no banco de homologação isolado**, depois de conferir
  o destino e fazer backup, as migrações `20261224_fiscal_servicos_nfse_up.sql`
  e `20261224_fiscal_nfse_controle_up.sql`. Não criar tabelas durante startup.
  O controle exige simultaneamente SMARTTEC_ENV=staging,
  SMARTTEC_NFSE_HOMOLOGACAO_CONTROLE=1 e as duas tabelas novas existentes.
  Default desabilitado. Produção não pode reservar DPS.
- Administração configura uma única série própria de API (1–49999) e o
  próximo número livre, confirmado explicitamente no ambiente de teste.
  Não se presume série 1 livre; não há troca/retrocesso pela interface.
  A numeração da prévia de laboratório (80000) não é reutilizada.
- Reserva: bloqueio da empresa/venda no PostgreSQL; unicidade por
  identificador no ambiente e por empresa/venda/ambiente; mesma revisão
  retorna o registro existente, revisão divergente é bloqueada. XML
  unsigned e SHA-256, número, usuário, total e status PREPARADA_LOCAL
  gravados atomicamente; erro na preparação ou commit não consome outro
  número. Sem exclusão/reset, sem cópia automática de numeração para produção.
- O XML local é gerado em ambiente 2 e validado estruturalmente. O número
  reservado é **da DPS, não da NFS-e**, e não confirma disponibilidade
  externa, assinatura, incidência, IBS/CBS ou autorização. Não transmitir
  o XML armazenado enquanto a revisão oficial e a assinatura não estiverem
  implementadas. Consultas e lista das últimas 50 DPS por empresa retornam
  apenas resumo; sem download do XML ou chave de acesso.
- A tela Fiscal > NFS-e mostra a série, o próximo número local, a lista
  recente e a presença de envelope cifrado no cofre A1 existente. Presença
  não significa certificado validado; não abrir PFX/senha, não chamar KMS.
  Consultar e reabrir a DPS na venda não realiza novo envio/reserva.
- Documentação oficial revisada: [FAQ — séries da DPS](https://www.gov.br/nfse/pt-br/perguntas-frequentes);
  [manual API contribuinte](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual)
  descreve POST da NFS-e e recuperação por GET da DPS.
  Ainda não foi possível ler o Swagger oficial de homologação: contrato
  JSON/respostas, perfil atual de assinatura, validações de parâmetros
  municipais e IBS/CBS precisam de confirmação antes de habilitar o A1
  e a autorização/consulta externas. Nenhuma rota de envio implementada.
- PostgreSQL: teste de migração e restrições opt-in em
  `tests/test_fiscal_infra_postgres.py` (somente banco local descartável);
  não executado nesta sessão, que não dispõe de PostgreSQL. Testes do
  fluxo transacional em SQLite e interface Chromium com API simulada.
- Render (consulta somente leitura): serviços fiscal homolog web/API
  na branch `homologacao/fiscal-v1-20261210`, deploy manual. A branch
  de desenvolvimento NFS-e ainda não foi publicada nesses serviços.

## Preparação de publicação fiscal (25/12/2026)

A release de homologação incorpora o commit de desenvolvimento NFS-e
`c54351ec` sobre o commit efetivamente publicado da NF-e `77b543f3`.
Os arquivos exclusivos da central NF-e são preservados. A branch antiga
configurada no Render estava divergente do deploy em execução; não deve
ser sobrescrita nem utilizada como fonte de deploy automático.

O migrador explícito `app.services.fiscal_nfse_homolog_migracao` reutiliza
o host e o nome de banco restritos já usados pelo migrador NCM, exige
`SMARTTEC_ENV=staging` e, para aplicar, exige
`SMARTTEC_NFSE_HOMOLOGACAO_MIGRAR=1` e confirmação de backup. Antes de
aplicar, conferir a disponibilidade do ponto de recuperação ou backup no
Render. O modo `--check` apenas consulta o catálogo. As duas migrações
são executadas em uma única transação, com advisory lock, timeout e
validação de colunas, defaults, restrições e ausência de triggers externos.
Não altera tabelas comerciais, certificado, NFe ou registros existentes.

Comando de conferência no ambiente fiscal de homologação:

```sh
python -m app.services.fiscal_nfse_homolog_migracao --check
```

Após backup verificado, no serviço fiscal de teste correto, comando
explícito de execução antes do servidor (o FastAPI não cria tabelas
durante inicialização):

```sh
python -m app.services.fiscal_ncm_migracao && python -m app.services.fiscal_nfse_homolog_migracao --apply --backup-confirmado && uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

O controle segue desabilitado por padrão, sem assinatura real e sem
rota de emissão. Ativar o controle local somente após validação da
migração no banco de homologação e conferência do serviço.
Não é necessário abrir acesso externo ao banco nem alterar produção.

## Etapa 6 — diagnóstico de conexão (desenvolvimento)

- Reusa o cofre por empresa, o KMS e a validação A1 da NF-e (CNPJ
  completo, chave, vigência, cadeia ICP-Brasil e LCR). A chave usada
  pelo TLS é carregada por descritor em memória no Linux.
- Operação explícita pelo administrador autorizado, nunca automática.
  Exige usuário, vínculo e empresa ativos, contexto autenticado,
  `SMARTTEC_ENV=staging`, flags de controle e conexão em 1,
  `SMARTTEC_NFSE_HOMOLOGACAO_EMPRESA_ID` igual ao tenant permitido,
  cofre habilitado e bind PostgreSQL fiscal de homologação exato.
- O host fixo é `sefin.producaorestrita.nfse.gov.br:443`, conforme
  [portal oficial das APIs NFS-e](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/apis).
  Verifica TLS 1.2/1.3 com validação de nome e certificado do servidor.
  Não executa request HTTP, não gera DPS e não reserva número.
  A eventual negociação TLS **não comprova** que o servidor solicitou
  ou aceitou o certificado do cliente, nem prova credenciamento na API.
- A nova flag `SMARTTEC_NFSE_HOMOLOGACAO_CONEXAO` começa em 0, e a
  empresa autorizada começa vazia. Habilitação somente após autorização
  de publicação e teste real, sem alterar a configuração de produção.
  Nenhuma migração adicional.
- Fluxo visual: Fiscal > NFS-e > Controle de homologação > Verificar
  conexão de teste (somente administrador, cofre armazenado e flag ativa).
  Exibe somente resultado A1/TLS, sem segredos; nenhum resultado implica
  autorização fiscal. Os ensaios usam A1 sintético, KMS em memória e
  TLS simulado. A comunicação real permanece pendente de validação.
- A integração HTTP, a assinatura final e a autorização pela API
  continuam bloqueadas até conferência dos contratos oficiais.

## Etapa 7 — consulta municipal autenticada, sem emissão

O botão existente de verificação executa, quando habilitado por flag
separada, apenas GET do convênio municipal em produção restrita. Usa o
mesmo SSLContext com A1 já validado, em HTTPS com host fixo, sem proxy,
redirecionamentos, corpo de pedido ou identificadores fiscais na URL.
Código IBGE vem do cadastro fiscal efetivo da empresa; nunca do usuário
ou de URL arbitrária. Nenhuma consulta inicia sem clique e TLS aprovado.

Fontes: [portal oficial dos ambientes](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/apis-prod-restrita-e-producao)
e [Manual dos Municípios — API Emissor Público — produção restrita v1.2,
23/11/2026](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/producao-restrita).
Destino fixo: `GET https://adn.producaorestrita.nfse.gov.br/parametrizacao/{codigoMunicipio}/convenio`.
A interface interativa (Swagger) não ficou disponível para conferência do
schema; portanto HTTP 200 com JSON estruturado é apenas confirmação de
resposta da API. Não interpretar conteúdo, inferir credenciamento
individual, convênio ativo, autorização de emissão ou calcular tributos.
Corpo limitado, não registrado, não apresentado e não persistido;
erros exibem somente status/código HTTP, sem redirecionamento.

Flag `SMARTTEC_NFSE_HOMOLOGACAO_CONSULTA_MUNICIPAL=0` por padrão; demais
guardas da Etapa 6 preservadas. Nenhuma migração, numeração, emissão ou
registro comercial alterado. O número da última NFS-e não é número de DPS;
a sequência de teste depende de série/número de DPS livres, e o número
oficial da nota é atribuído pelo Emissor Nacional quando autorizada.

## Etapa 8 — preparação em uma etapa (interface de homologação)

Na venda, quando a classificação está confirmada, o período selecionado
tem parâmetros confirmados, a retenção foi conferida como não retida e
o backend permite reserva local, o botão **Preparar NFS-e de teste**
substitui os três comandos de revisão, prévia e reserva. Uma confirmação
explícita reúne a revisão fiscal, o cenário limitado e a reserva de
homologação. Alterar campos invalida essa confirmação. Não presumir
município de prestação, data de competência, retenção ou código fiscal.

A interface reaproveita POST dps-previa (revisão, XSD e assinatura de
laboratório) e POST dps-local (nova revisão, XSD e reserva transacional).
Se faltar confirmação dos parâmetros ou se a prévia falhar, não chama
a reserva. Se o retorno da reserva for incerto ou incompatível, bloqueia
novo clique e orienta reabrir a venda para consultar o registro existente;
não tenta novamente automaticamente. Confere também total, tenant e
identidade da venda. Os fluxos consultivos e cenários bloqueados continuam
disponíveis. Não há alteração de API, banco, flags, A1, numeração fiscal
ou transmissão. Os testes visuais usam exclusivamente dados sintéticos.

### Consulta da DPS em produção restrita

O botão **Consultar número de teste** usa a série e o número digitados
para enviar exclusivamente HEAD ao host oficial da SEFIN de produção
restrita, com o A1 já validado, sem corpo, redirecionamento ou leitura de
documentos. Flag independente `SMARTTEC_NFSE_HOMOLOGACAO_CONSULTA_DPS=1`
somente no staging autorizado; mantém as restrições de tenant, banco,
admin ativo, cofre e TLS. A resposta não inclui CNPJ, identificador, XML
nem chave de acesso. Não grava, não reserva e não modifica sequência.

O manual nacional documenta HEAD /dps/{id}; o prefixo /SefinNacional foi
corroborado por referências públicas de integração. Sem confirmação do
Swagger atual, 404 é ambíguo (rota ou registro ausente), e 200 é tratado
como possível NFS-e existente, bloqueando a configuração pela interface
enquanto o resultado estiver associado à entrada. Nenhum retorno
confirma automaticamente disponibilidade, credenciamento ou emissão.
Configuração manual exige confirmação separada; a consulta não a marca.
A numeração da NFS-e municipal anterior não define a série/número da DPS.


Correção após consulta real de homologação (série 1, número 1): o HEAD
com o literal DPS (45 caracteres do atributo XML) retornou HTTP 400.
Segundo o manual nacional de consulta e relatos de integração da SEFIN
atual, o parâmetro da URL é composto pelos 42 dígitos do identificador,
sem o literal DPS. Corrigir exclusivamente o HEAD; conservar o Id XML
intacto. O resultado HTTP permanece informativo e sem reserva.

Referências desta correção:
- [Manual nacional de API ADN, seção DPS](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/manual-municipios-api-adn-snnfse-v2.0-20251125.pdf)
- [Relato de integração open-nfse, consulta em produção restrita de 09/12/2026](https://github.com/Fm-s/open-nfse/blob/main/CHANGELOG.md)

### Consulta de ISS por serviço e data (homologação)

No perfil de um serviço, somente após selecionar o código nacional, a
consulta apresenta o desdobramento de três dígitos (000 para o código geral)
e a data da competência. O botão faz somente uma chamada GET
`/parametrizacao/{municipio}/{codigoServico}/{competencia}/aliquota` no ADN
de produção restrita, usando o município cadastrado do prestador, código
completo pontuado e data ISO. O retorno é verificado pelo contrato público
`ResultadoConsultaAliquotas` e somente o código e a única vigência
compatíveis são exibidos. Respostas ambíguas, códigos diferentes, timeout
e HTTP não-200 não geram alíquota; nulo não é zero.

Flag `SMARTTEC_NFSE_HOMOLOGACAO_CONSULTA_ALIQUOTA=1` exclusivamente no
staging autorizado. Reutiliza escopo de banco, tenant, admin ativo, A1
ICP-Brasil/cofre e TLS, transporte limitado sem redirects e sem expor corpo
ou mensagem externa. Não grava perfil, alíquota, tributação, numeração ou
DPS. Não confunde alíquota municipal com estimativa do Simples; não verifica
o município de incidência de uma futura venda. O responsável fiscal precisa
confirmar a classificação; nenhum resultado assinala essa confirmação.
O campo municipal continua a ser conferido por venda. Não altera o layout
XML nem habilita emissão. Fonte: Manual dos Municípios API Emissor Público
v1.2 (23/11/2026) e cópia pública do OpenAPI ADN Parâmetros Municipais.

### Preparação pela venda: dados recuperados antecipadamente

A consulta retorna a data comercial já registrada na venda (ou nulo). Ela
é uma sugestão editável de competência, **não** a confirmação da data
efetiva da prestação. Alterar a data comercial invalida referências de
revisão anteriores. Sem data registrada, o campo continua em branco.
O município da prestação e a retenção nunca são presumidos.

Assim que a competência é exibida/alterada, a prévia mostra se existe um
período confirmado com o mesmo regime e mês, e separa a estimativa do
Simples do ISS. Não usa valores de outra competência, não grava parâmetros,
não cria perfil fiscal e não consulta/transmite documentos. Sem período
confirmado, o atalho de reserva permanece indisponível, com acesso à
configuração fiscal. Alterações nos campos desmarcam ambas as confirmações
de revisão/preparação. A validação e a reserva continuam separadamente
protegidas no backend, sem alteração de numeração ou banco de dados nesta
etapa. A emissão continua indisponível.


## Adaptação de produção V1 (28/12/2026)

Ver [alterações, verificações e pendências de produção](FISCAL_NFSE_PRODUCAO_V1.md).
SEFIN Nacional V2 / XML 1.02 preparada com emissão real bloqueada por padrão,
parâmetros e numeração por ambiente, tentativa única e conciliação sem reenvio.
Migração somente em arquivo; nenhuma aplicação em banco real ou emissão.
