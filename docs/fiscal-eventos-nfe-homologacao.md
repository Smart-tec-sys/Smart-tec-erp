# Eventos de NF-e — homologação SP

## Escopo
Cancelamento (110111) e Carta de Correção Eletrônica (110110), no detalhe de
NF-e modelo 55 autorizada. Utiliza o A1 do cofre KMS da empresa, a autorização
original, o isolamento por empresa e a tabela existente fiscal_eventos. Não
alterar a venda ou a autorização original; registrar o cancelamento no documento
somente depois de retorno vinculado da SEFAZ. DANFE bloqueado quando há pedido de
cancelamento em consulta ou confirmado. O XML original e o XML processado do
evento permanecem distintos.

## Travas e requisitos antes da publicação com envio habilitado
- Exclusivamente SMARTTEC_ENV=staging, com as permissões e as flags existentes
  de homologação SEFAZ-SP.
- Instalar o pacote oficial versionado de eventos, com as dependências XSD
  específicas para CC-e e cancelamento. Não substituir por esquema artesanal.
- Manifesto separado do pacote já usado para NF-e: origem oficial, versão,
  arquivos/hashes SHA-256 e chaves principal_cancelamento e principal_cce com
  os nomes dos XSD de entrada. Configurar FISCAL_NFE_EVENTOS_SCHEMA_DIR e
  FISCAL_NFE_EVENTOS_SCHEMA_MANIFEST_SHA256. A integridade e o leiaute do lote
  são conferidos antes de confirmar o início da tentativa.
- SMARTTEC_FISCAL_HOMOLOGACAO_EVENTOS=1 só após conferir o XSD oficial, testar
  assinatura/lote/retorno e autorizar explicitamente a ativação do laboratório.
- Não configurar essas variáveis em produção. Nenhum endpoint de evento aponta
  para o host de produção.
- Após retorno inconclusivo/duplicidade não há reenvio automático. A rotina
  de reconciliação autenticada de eventos ainda precisa ser implementada e
  ensaiada antes de liberar o piloto para uso operacional.
- A CC-e seguinte precisa consolidar as correções anteriores e respeitar os
  limites legais. Não altera tributos, valores, quantidade, pessoas da
  operação nem datas. O usuário confirma o texto antes do envio.

## Referências
- SEFAZ-SP: https://portal.fazenda.sp.gov.br/servicos/nfe/Paginas/URL-WEBSERVICES.aspx
- MOC 7.0, seções 5.8, 5.9 e 5.10 (eventos): https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=LrBx7WT9PuA=
- NT 2011/003 (CC-e): https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=hNJXbmu%2Bl8Q=

## Ensaio
Testes automatizados em SQLite com A1 sintético, rede bloqueada e resposta
simulada: não transmitem documento real e não exigem migration. O ambiente de
homologação publicado deve permanecer na versão anterior até obter e validar
o pacote oficial de eventos e completar a reconciliação.
