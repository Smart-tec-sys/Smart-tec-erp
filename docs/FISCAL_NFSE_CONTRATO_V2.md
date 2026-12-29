# Contrato SEFIN Nacional V2 — adaptação de produção

Verificação documental em 28/12/2026, sem certificado real, chamadas fiscais ou emissão.

## Fontes oficiais

- [Endereços das APIs de produção e produção restrita](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/apis-prod-restrita-e-producao).
- [Releases 1, 2 e 3 da NT009 em produção](https://www.gov.br/nfse/pt-br/noticias/releases-1-2-e-3-em-producao/).
- [Documentação atual e componentes comuns aos layouts](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual).
- [Manual oficial do contribuinte — Emissor Público API, seções 1.3 e 1.4](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/manual-contribuintes-emissor-publico-api-snnfse-v1.0-20250317.pdf/@@display-file/file).

O portal publica o Swagger de produção V2 em `https://sefin.nfse.gov.br/v2/docs/index`, exclusivo para XML 1.02 / NT009. A produção 1.01 continua em `/SefinNacional`. O manual do contribuinte é indicado pelo portal como comum aos dois layouts e documenta `POST /nfse`, `GET /nfse/{chaveAcesso}`, `GET /dps/{id}` e `HEAD /dps/{id}`.

Composição preparada, ainda bloqueada para liberação operacional: host `sefin.nfse.gov.br`, base `/v2`, emissão `/v2/nfse`, conciliação `/v2/dps/{id}` e `/v2/nfse/{chaveAcesso}`. Produção não sonda rotas, não tenta bases alternativas e não segue redirecionamentos.

A produção restrita permanece isolada no host `sefin.producaorestrita.nfse.gov.br`; o endereço de documentação publicado é `/API/SefinNacional/docs/index`. Não foi inventado um `/v2` nesse host. Os diagnósticos legados de homologação são bloqueados quando o ambiente ativo é produção.

## Limite da verificação

O Swagger V2 ao vivo e seu JSON não ficaram acessíveis pelas ferramentas de consulta (incluindo falha de DNS local). As rotas relativas acima têm confirmação no manual oficial; o prefixo operacional e os envelopes precisam ser conferidos no OpenAPI V2 ao vivo. Não se considera o endereço da documentação suficiente para liberar emissão. O leitor de contrato aceita apenas documentos e referências explicitamente anunciados, no host e base do ambiente ativo, sem executar JavaScript ou operações fiscais.

O transporte mantém o identificador DPS de consulta com 42 posições, sem o literal `DPS`, como a integração de homologação aprovada. O formato preciso do parâmetro e os schemas JSON continuam sujeitos à conferência do Swagger autenticado antes da liberação operacional. HTTP 404, falha de leitura ou consulta inconclusiva não autoriza reenvio nem libera número.

## Proteções preservadas

Assinatura A1, cofre, identidade do emitente, cadeia ICP-Brasil, revogação/LCR e preparação do contexto TLS reutilizam os serviços existentes, sem relaxamento. Produção exige flags próprias, empresa explicitamente autorizada e bind PostgreSQL com host e database iguais à configuração de produção, distintos da homologação. A emissão real permanece dependente das barreiras do orquestrador e desabilitada por padrão.
