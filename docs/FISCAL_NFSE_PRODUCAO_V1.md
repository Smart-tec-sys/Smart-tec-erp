# NFS-e V1 — preparação de produção SEFIN Nacional V2

Base: `acf18d467756a0deeecd1b78c4a06c8bbb789e94`.
Checkout: `C:\Users\valmi\Smart-tec ERP NFSe Producao`.
Branch: `preparacao/nfse-producao-v1-20261228`.

## Resultado

Adaptação do fluxo de homologação para produção, XML 1.02, com emissão real
bloqueada por padrão. Não foram aplicadas migrações, acessados bancos reais,
usados certificados reais, emitidos documentos, publicados arquivos ou feitos deploys.
O diretório antigo aberto no início da tarefa foi preservado.

## Alterações e motivos

| Arquivos | Alteração |
| --- | --- |
| `app/services/fiscal_nfse_ambiente.py`, `.env.example` | Seleção explícita da NFS-e, flags próprias e conferência do bind de produção. |
| `app/models/fiscal_nfse_controle.py`, `fiscal_nfse_tentativa.py` | Mesmas tabelas e chaves por empresa/venda/ambiente; aceitam produção sem misturar documentos ou sequências. |
| `app/services/fiscal_nfse_controle.py`, `fiscal_parametros_nfse.py`, `fiscal_nfse_dps.py`, `fiscal_nfse_preparacao.py` | Numeração, revisão e parâmetros isolados; geração real com tpAmb=1, laboratório sempre tpAmb=2. Referências antigas de homologação preservadas. |
| `app/services/fiscal_nfse_assinatura*.py`, `fiscal_nfse_emissao.py`, `fiscal_nfse_tentativas.py`, `fiscal_nfse_retorno*.py` | Reuso da assinatura A1, validação do XML, tentativa única durável, leitura local e conciliação; nenhuma nova tentativa após resultado inconclusivo ou rejeição. |
| `app/services/fiscal_nfse_transporte.py`, `fiscal_nfse_conexao.py`, `fiscal_nfse_contrato.py` | Host fechado por ambiente; produção preparada exclusivamente para /v2, sem sondagem/fallback/redirect. Diagnósticos legados limitados à homologação. |
| `app/routes/fiscal_nfse.py`, `app/schemas/fiscal_nfse.py` | Rotas e confirmações de produção distintas; chamada de homologação não opera em produção. |
| `frontend-erp/src/components/FiscalNfseReview.tsx`, `NfseHomologEmission.tsx`, `SaleFiscalDialog.tsx`, `RowActionsMenu.tsx`; `src/pages/FiscalNfsePage.tsx`; `src/services/fiscalNfse.ts` | Venda → Emitir NFS-e → Conferir → Emitir. Conferir não reserva nem transmite; Emitir é separado e depende da disponibilidade do servidor. Respostas de outra empresa/ambiente são recusadas. |
| `migrations/20261228_fiscal_nfse_producao_up.sql` | Apenas arquivo para futura revisão. Estende constraints das tabelas NFS-e existentes; não copia dados, parâmetros ou números. Não executado. |
| Testes NFS-e afetados | SQLite em memória, certificados sintéticos, HTTP simulado e Chromium headless com APIs simuladas. |

A tabela de resultados mantém o nome legado `fiscal_nfse_resultados_homolog`
para compatibilidade. A chave inclui ambiente e a constraint de rota exige
`/v2` para produção. Não se renomeiam tabelas nem se alteram tabelas comerciais.
Os serviços, sequências e arquivos específicos da NF-e não foram alterados;
a proteção contra dupla documentação dos mesmos serviços foi mantida.

## Isolamento e bloqueios

`SMARTTEC_NFSE_AMBIENTE` aceita somente `HOMOLOGACAO` ou `PRODUCAO`; o padrão
é homologação. Produção exige `SMARTTEC_ENV=production`, `CONTROLE=1`, bind
PostgreSQL com host/database explicitamente configurados em
`SMARTTEC_NFSE_PRODUCAO_DB_HOST`/`DB_NAME`, distintos do destino de homologação.
O exemplo mantém todas as flags reais em zero e os destinos/empresa vazios.

A emissão exige também flags próprias `CONEXAO`, `CONSULTA_DPS`, `ENVIO` e
`CONTRATO_CONFIRMADO`, empresa autenticada explicitamente autorizada,
permissão OWNER/ADMIN, cofre A1 existente e disponibilidade das tabelas.
São reutilizados os serviços existentes de KMS/cofre, identidade do CNPJ,
validade e cadeia ICP-Brasil, revogação/LCR e TLS obrigatório. O requisito
seguro de TLS com certificado em memória do serviço existente foi mantido.

Antes do POST da DPS, a aplicação grava a tentativa e a rota e faz commit.
Timeout, resposta inválida, erro de processo ou rejeição não liberam outro POST.
A consulta do registro local não exige ENVIO. A conciliação remota depende de
seus próprios bloqueios de conexão/consulta e continua disponível com ENVIO=0.

Os parâmetros antigos `fiscal_nfse_parametros_v1` pertencem à homologação.
Produção usa `fiscal_nfse_parametros_v1_producao`, sem cópia automática.
Séries e números são configurados por ambiente, nunca herdados da NF-e.
O dígito `2` do identificador DPS indica inscrição CNPJ e permanece igual;
a distinção de ambiente está em `tpAmb` e nas chaves do armazenamento.

## Contrato oficial e pendências

Ver fontes e limites em [Contrato V2](FISCAL_NFSE_CONTRATO_V2.md).
O manual oficial confirma POST `/nfse`, GET `/nfse/{chaveAcesso}` e
GET/HEAD `/dps/{id}`. O comunicado oficial identifica o serviço V2 e o uso
exclusivo do XML 1.02. O Swagger V2 não ficou acessível; não se afirma
confirmação integral do OpenAPI nem liberação do prefixo efetivo por sua URL de documentação.

Pendências antes de qualquer liberação operacional, fora desta tarefa:

1. Conferir o OpenAPI V2 oficial completo, base operacional, schemas JSON,
   formato do parâmetro DPS e perfil de assinatura aceito. Manter
   `SMARTTEC_NFSE_PRODUCAO_CONTRATO_CONFIRMADO=0` até essa revisão.
2. A identidade institucional de assinatura está documentada no Manual Integrado
   NFS-e, seção 6.1.4 (SERPRO, CNPJ 33.683.111/0001-07). Não se presume o CN
   exato de produção: exige-se certificado de aplicação no domínio nacional,
   excluídos nomes restritos, CNPJ institucional, política ICP-Brasil, chave
   RSA >= 2048, validade, cadeia fixada e LCR. O XML 1.02 original só recebe
   assinatura VALIDADA depois de confirmação independente por GET autenticado
   de DPS e NFS-e, com XML idêntico preservado (SHA-256 na coluna existente
   retorno_sha256). Divergência, perfil não reconhecido ou consulta indisponível
   não autoriza nem permite reenvio. O primeiro retorno nacional real ainda
   precisa ser observado; a prova de homologação não equivale à de produção.
   A homologação permanece com seu perfil anterior.
3. Revisar a instalação das tabelas fiscais e o SQL de produção em ambiente
   descartável, com backup e destino conferido antes de futura aplicação
   autorizada. Não há migração automática no startup e nenhuma foi aplicada.
4. Confirmar parâmetros fiscais reais por competência, classificação dos
   serviços, cadastro municipal/prestador e numeração própria de produção.
   O escopo aprovado de Simples Nacional/MEI sem retenção foi mantido.

## Verificação executada

Somente testes afetados, sem suíte integral e sem banco/rede fiscais reais.
O backend foi carregado com URL PostgreSQL fictícia inacessível; os testes
usam sessões SQLite em memória e mocks, sem conexão ao endereço configurado.

- Transporte, conexão e contrato (incluindo produção): **155 testes aprovados**.
- Seleção NFS-e/DPS de produção, emissão e preparação: **53 testes aprovados**.
- Última verificação dirigida de produção, emissão, duplicidade e reserva:
  **15 testes aprovados**. Seleções se sobrepõem; não somar contagens.
- Assinatura A1/XMLDSig, tentativas e retorno/XML/oficial: seleção afetada
  aprovada; mocks das consultas foram ajustados à separação dos bloqueios.
- `fiscalNfseBrowser.test.mjs`: **10 cenários aprovados**, desktop e celular,
  incluindo produção bloqueada, timeout, reserva incerta, outro ambiente,
  outra empresa, parâmetros ausentes e ISS retido.
- `fiscalNfseParametersBrowser.test.mjs`: **14 cenários aprovados**, parâmetros,
  numeração, permissão e diagnósticos, incluindo configuração de produção.
- `fiscalReviewedEmission.test.mjs` e `fiscalFlowPresentation.test.mjs`:
  **12 testes aprovados** de regressão curta do fluxo fiscal compartilhado.
- `npm run build`: **aprovado**, TypeScript + Vite **8.4.0**; dependências locais
  da homologação, cujo lockfile é idêntico ao desta base. Avisos de tamanho de
  chunk/importação dinâmica sem falha de compilação.
- `git diff --check`: aprovado.

Não houve commit, push, publicação, deploy, acesso ao banco real, migração real
nem emissão fiscal nesta entrega. As alterações permanecem locais para revisão.
