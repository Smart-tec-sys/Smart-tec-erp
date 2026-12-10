# Schemas NF-e PL_010i v1.02

Arquivos NF-e originais do pacote publicado em 07/12/2026 no
[Portal Nacional da NF-e](https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=DPdtd5rxWgs=).
O SHA-256 do ZIP e dos cinco XSDs consta no manifesto. `procNFe_v4.00.xsd`
é um adaptador local para o tipo oficial `TNfeProc`, não um arquivo do ZIP.
O pacote deve ser
conferido novamente antes de cada homologação ou liberação, pois pode ser atualizado.

Para ensaio isolado, configure `FISCAL_NFE_SCHEMA_DIR` com o caminho absoluto
deste diretório e `FISCAL_NFE_SCHEMA_MANIFEST_SHA256` com o SHA-256 de
`manifest.json`. O validador verifica o manifesto, cada arquivo e todas as
dependências locais; não busca schemas na rede.

O schema oficial exige assinatura. Antes da assinatura real, o validador
acrescenta apenas a uma cópia em memória uma assinatura estrutural sintética;
ela não é persistida nem transmitida e não representa assinatura válida. Depois,
o XML efetivamente assinado é validado novamente pelo schema oficial.

Validação XSD não comprova regras tributárias, autorização da SEFAZ ou validade
de operação. Emissão e transmissão pela interface continuam indisponíveis.
