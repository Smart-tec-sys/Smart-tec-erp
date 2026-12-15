# Composição fiscal explícita para NF-e

A composição fiscal é uma revisão opcional da preparação da NF-e. Ela não altera
os itens, descontos, totais, comissão, estoque ou financeiro da venda.

O responsável pode selecionar a comissão gravada em `valor_parceiro` e serviços
da própria venda. Um serviço só é rateado após revisão como `MERCADORIA_NFE`.
O rateio usa os subtotais comerciais líquidos dos itens de mercadoria como peso,
distribui centavos de forma determinística e conserva no snapshot os valores
comerciais, os valores fiscais, os componentes e a identidade do aprovador.

O desconto geral salvo na venda não é aplicado automaticamente. Quando a
composição o selecionar expressamente, o valor é distribuído pelos itens de
mercadoria, registrado como `vDesc` e incluído na conciliação do total fiscal.
Sem essa seleção, divergências entre desconto e itens continuam pendentes.

Para itens salvos com unidade `M²`, a área registrada determina a quantidade
fiscal e a unidade é normalizada para `M2`; a quantidade original de peças,
preço e unidade comercial continuam preservados separadamente. Quando a revisão
tributária usar `M2`, `qTrib` também deve coincidir com a área salva. Os valores
unitários comerciais e tributáveis devem conciliar com o valor bruto fiscal de
cada linha após os acréscimos rateados; a validação confere os dois produtos
quantidade × valor unitário e os arredondamentos em centavos.

A aprovação exige confirmação e fundamento, além de vínculo `OWNER` ou `ADMIN`
ativo. O projeto não possui um papel separado de responsável fiscal; a aprovação
deve ser realizada por alguém formalmente autorizado pela empresa.

Para instalações, a composição exige confirmação de que não houve emissão
separada de NFS-e. Preparações consultam snapshots fiscais locais não cancelados
para impedir que o mesmo serviço apareça nas duas modalidades. A infraestrutura
atual não consulta prestadores nem persiste NFS-e; portanto, a confirmação de
emissão externa é manual, não uma verificação de terceiros. Serviço encaminhado
como `SERVICO_NFSE` não pode ser incorporado à NF-e.

O rateio não classifica tributação e não remove as validações de NCM, CFOP,
CST/CSOSN, certificado, schema, numeração ou autorização. Este fluxo não
transmite documentos nem habilita emissão em produção.
