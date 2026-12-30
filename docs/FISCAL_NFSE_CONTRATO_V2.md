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


## Evidência documental recebida em 29/12/2026

O operador abriu a documentação oficial de produção V2 (ReDoc) e utilizou
"Download OpenAPI specification". O JSON fornecido, extraído do bloco de
texto sem a formatação Markdown, tem SHA-256
`edac1d1ccdfeeef0e16c64a181ca7ef610c2652b7809283a6272b401d22a1dfd`.
A análise local desta cópia, sem emissão, confirmou:

- Swagger 2.0, host `sefin.nfse.gov.br`, base `/v2/` (normalizada para `/v2`).
- `POST /nfse`: JSON com `dpsXmlGZipB64` obrigatório (string Base64 de GZip);
  HTTP 201 documenta `tipoAmbiente`, `versaoAplicativo`,
  `dataHoraProcessamento`, `idDps`, `chaveAcesso` e `nfseXmlGZipB64`.
  Erros HTTP 400/403/500 documentam `erros` e `idDPS` opcional.
- `GET /dps/{id}`, `HEAD /dps/{id}` e `GET /nfse/{chaveAcesso}`.
  A consulta de chave declara 50 posições; o parâmetro de ID de DPS é string,
  sem expressar comprimento/padrão no Swagger. Preserva-se a validação existente.
- O contrato inclui uma operação distinta `/decisao-judicial/nfse`; esta não
  é a emissão normal do ERP e não foi habilitada.
- A descrição exige autenticação mútua ICP-Brasil, XMLDSIG e GZip/Base64.
  O campo `schemes` declara `http`, divergente da descrição e do endereço
  HTTPS oficial. O transporte permanece exclusivamente HTTPS/TLS seguro,
  sem downgrade nem redirecionamento.

A base e os envelopes essenciais foram comparados com a implementação atual.
O leitor de documentação aceita agora referências literais ReDoc, a barra
final em `basePath` e distingue a rota judicial. O resultado foi conferido
na cópia fornecida e em cenários isolados; a releitura remota depende da
referência documental efetivamente publicada.

**Limites restantes:** o JSON não comprova algoritmo/perfil XMLDSIG aceito
nem identidade/cadeia do assinante dos retornos de produção. Não confirma
credenciamento individual, dados fiscais, nem disponibilidade de numeração.
As flags de contrato integral e envio continuam bloqueadas; nenhuma emissão
fiscal foi efetuada nesta revisão.
