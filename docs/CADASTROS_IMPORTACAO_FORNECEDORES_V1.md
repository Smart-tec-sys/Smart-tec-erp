# Cadastros e catálogos por fornecedor — V1

## Objetivo
Simplificar cadastramento e importação sem misturar as tabelas comerciais de
fabricantes/fornecedores. Manter os motores técnicos existentes somente para
produtos próprios e impedir que itens comprados gerem peças de fabricação.

## Fluxo
- Clientes: baixar XLSX modelo na importação existente; ZIP GestãoClick e
  identificação automática de CSV/XLSX continuam disponíveis.
- Fornecedores: baixar modelo, preencher, selecionar, revisar a prévia e confirmar.
- Produtos: mesmo fluxo, com forma de fornecimento por produto. Primeiro cadastre
  os fornecedores. Catálogo próprio usa o cadastro e as classificações atuais.
  Compra sob medida usa preço por m² e área mínima explícita (0 se não houver
  mínimo); compra pronta usa preço por unidade. Preço da tabela é bruto, antes
  da condição padrão de compra configurada para aquele fornecedor.
- Cadastro individual de produtos: seleção da forma de fornecimento; na compra
  seleciona fornecedor ativo, tabela, SKU, preço e, se aplicável, medidas mínimas.
  Na edição da oferta, fornecedor/tabela/SKU são fixos; preço, nome, cor e área
  mínima podem ser revisados com histórico e situação ativo/inativo.
- Na busca de orçamento e venda, cada oferta é destacada com fornecedor/tabela/SKU.
- Salvar e cadastrar outro nas listas de cadastros, produtos, serviços e revendas.

## Identidade e persistência
Cada combinação fornecedor + tabela + SKU tem um produto próprio. A tabela
comercial é armazenada na estrutura existente `catalogos_fornecedores_v1`
da empresa, sem migração de banco. Um mesmo código em fornecedores/tabelas
diferentes não implica equivalência técnica. O servidor calcula custos e
preços comerciais com o motor de fornecedor existente; não há receita industrial
para compra. Itens comprados permanecem no orçamento/venda, mas são ignorados na
criação das peças de fabricação; vendas exclusivamente terceirizadas não
geram ordem de produção.

Importação aditiva e limitada a 2.000 linhas, 5 MB XLSX para fornecedores e
produtos. Cabeçalhos do modelo devem ser preservados. Fornecedores na planilha
de produtos são identificados pelo nome exato único dentro da empresa; no
cadastro individual seleciona-se o ID do fornecedor. Colisões de SKU legado
sem tabela exigem revisão. Existentes não são sobrescritos; lotes com erros
são bloqueados no fluxo novo. A prévia é recalculada na confirmação e a gravação
é atômica, com lock na empresa (PostgreSQL). O escopo de acesso segue o tenant
autenticado. Não há efeitos de estoque, geração de NF ou migração fiscal.
Alterações de preço de oferta registram histórico e não reprecificam
automaticamente documentos já salvos.

## Limites do escopo
- Não converte catálogo legado automaticamente, não presume equivalência de
  tecidos/componentes, não cria receitas técnicas, não altera parâmetros fiscais.
- Atualização em lote de preços de fornecedores, importação para demais tipos
  de cadastro e geração automática de pedido de compra ficam para etapa própria.
- A unidade de compra suportada para produto adquirido é M2 ou UN conforme modo;
  adicionais complexos e demais regras de tabela exigem evolução específica.
- O perfil de fabricação/revenda é efetivo por produto; não foi criado um
  assistente de perfil padrão da empresa. A produção continua sob a flag
  e autorizações existentes.
- Validar upload e orçamento em homologação antes de promover a produção.

## Acionamento da oferta (revisão da V1)

- Manual, Motorizada ou Não se aplica é obrigatório no cadastro e modelo XLSX
  de **produto comprado**. O catálogo próprio mantém as classificações e
  simulações industriais existentes. A versão motorizada comprada deve ter
  o preço completo da tabela, incluindo o motor; não há adicional automático.
- A identidade da oferta passa a ser fornecedor + tabela + SKU + acionamento.
  A mesma tabela pode ter as duas versões, cada uma com seu ID e custo;
  códigos internos, se usados, continuam únicos.
- Acionamento já registrado é imutável. Uma oferta antiga sem acionamento
  fica como Não informado, sem inferência pelo nome. A edição permite
  classificá-la explicitamente, sem sobrescrever outra versão. O importador
  sinaliza colisões com oferta antiga de acionamento indefinido.
- O servidor valida a versão, registra seu acionamento no item e no snapshot
  comercial e inclui Manual/Motorizada na descrição do documento novo ou
  recalculado. Não utiliza a receita industrial nem adiciona motor/kit.
  Documentos históricos não recalculados são preservados.
- A busca de produtos mostra as versões separadamente. Ao selecionar a oferta,
  o acionamento é informativo; a mudança de versão é feita pela seleção de
  outra oferta, não pela alteração do motor industrial.
- O modelo XLSX anterior desta V1 ainda não publicada não tem a coluna nova.
  Baixe o modelo atualizado antes de importar produtos.
