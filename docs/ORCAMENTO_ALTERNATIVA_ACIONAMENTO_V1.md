# Orçamento — alternativas de acionamento e instalação de Rolô

## Fluxo
1. Para Rolô, após a cor, selecione Lado a lado ou Transpassada. No segundo caso, informe o vão, o transpasse por encontro (sugestão editável de 7 cm) e 2–13 peças. Larguras iguais são calculadas em metros, arredondadas para cima ao milímetro: (vão + transpasse × (peças − 1)) / peças. A área de compra/fabricação usa essas larguras físicas.
2. Salve o orçamento. Abra a visualização e escolha PDF Manual / Motorizado. A proposta principal permanece intacta. A alternativa preserva medidas, cor e demais itens. Produtos comprados usam uma oferta ativa da mesma tabela e fornecedor; seleção automática somente quando há correspondência única de SKU ou nome. Em fabricação própria, Rolô usa receita técnica existente e motor/conjunto compatível; não inventa preço ou compatibilidade.
3. Calcule e salve a alternativa. Gere o PDF correspondente ao destinatário comercial. Se o cliente escolher a alternativa, use esta proposta para atualizar o mesmo orçamento em aberto antes de aprovar/convertê-lo em venda. A alternativa é consumida. Não cria outro orçamento ou pedido.
4. Alterações na proposta principal invalidam a alternativa; preço ou composição alterados após a geração bloqueiam sua aplicação. Opções antigas de pagamento gravadas em texto e acessórios de acionamento compartilhados exigem revisão. Produtos sem opção correspondente e serviços não são convertidos automaticamente.

## Implantação
Aplicar previamente, com backup e destino conferido, `migrations/20261230_orcamento_alternativa_acionamento_up.sql`. A coluna JSONB é opcional e não altera valores anteriores. Sem alteração nas tabelas fiscais. Não publicar o backend novo antes da migração.

## Validação
447 testes do backend e 40 subtestes aprovados, incluindo seis testes novos com catálogo e receita sintéticos, SQLite isolado. Excluído um teste legado de Streamlit por dependência indisponível. Testes frontend de Rolô, itens da venda, PDF, liberdade comercial e acessórios aprovados; build TypeScript/Vite aprovado. Não houve validação visual em navegador real, transmissão fiscal, deploy ou operação no banco de produção.

## Atualização — medidas individuais
Em grupos de Rolô (lado a lado ou transpassada, 2–13 peças), **Ajustar peças individualmente** abre a lista compacta com dimensões sugeridas. Edite largura física e altura e clique em **Aplicar medidas**. A configuração substitui a linha agrupada por linhas de quantidade 1, identificadas por peça. O grupo original não é cobrado. Cada item tem medida, preço, consulta de motor, receita e área faturável próprias; um desconto fixo anterior é distribuído em centavos sem duplicação. Os dados do vão/transpasse anteriores são referências, sem obrigar a soma das peças a coincidir (vãos irregulares ou cantos). A montagem e os encontros devem ser conferidos pelo responsável pela medição. A alternativa Manual/Motorizada mantém as peças e as medidas. Os dados técnicos existentes armazenam a identificação individual; não há migração.
