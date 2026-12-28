-- Revisão manual pendente. NÃO executado automaticamente nem nesta entrega.
-- Aplicar somente após backup e validação explícita do banco de destino.
-- Não copia parâmetros, reservas, tentativas ou numeração de homologação.
BEGIN;
ALTER TABLE fiscal_nfse_numeracoes DROP CONSTRAINT ck_nfse_numeracao_ambiente;
ALTER TABLE fiscal_nfse_numeracoes ADD CONSTRAINT ck_nfse_numeracao_ambiente CHECK (ambiente IN ('HOMOLOGACAO', 'PRODUCAO'));
ALTER TABLE fiscal_nfse_dps_locais DROP CONSTRAINT ck_nfse_dps_ambiente;
ALTER TABLE fiscal_nfse_dps_locais ADD CONSTRAINT ck_nfse_dps_ambiente CHECK (ambiente IN ('HOMOLOGACAO', 'PRODUCAO'));
ALTER TABLE fiscal_nfse_tentativas DROP CONSTRAINT ck_nfse_tentativa_ambiente;
ALTER TABLE fiscal_nfse_tentativas ADD CONSTRAINT ck_nfse_tentativa_ambiente CHECK (ambiente IN ('HOMOLOGACAO', 'PRODUCAO'));
ALTER TABLE fiscal_nfse_resultados_homolog DROP CONSTRAINT ck_nfse_resultado_ambiente;
ALTER TABLE fiscal_nfse_resultados_homolog ADD CONSTRAINT ck_nfse_resultado_ambiente CHECK (ambiente IN ('HOMOLOGACAO', 'PRODUCAO'));
ALTER TABLE fiscal_nfse_resultados_homolog DROP CONSTRAINT ck_nfse_resultado_base;
ALTER TABLE fiscal_nfse_resultados_homolog ADD CONSTRAINT ck_nfse_resultado_base CHECK (
    (ambiente = 'HOMOLOGACAO' AND base IN ('/SefinNacional', '/API/SefinNacional')) OR
    (ambiente = 'PRODUCAO' AND base = '/v2')
);
COMMIT;
