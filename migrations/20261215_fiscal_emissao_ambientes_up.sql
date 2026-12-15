-- Executar somente apos migrations de emissao e reemissao, em destino revisado.
-- Nao libera transmissao, nao reserva numero, nao modifica documentos existentes.
BEGIN;
ALTER TABLE fiscal_emissoes
    DROP CONSTRAINT ck_fiscal_emissao_homologacao,
    ADD CONSTRAINT ck_fiscal_emissao_ambientes
        CHECK (ambiente IN ('HOMOLOGACAO','PRODUCAO')),
    ALTER COLUMN codigo_sefaz TYPE varchar(4);
-- Bloqueio adicional: reemissao em producao requer implementacao propria.
ALTER TABLE fiscal_documentos
    ADD CONSTRAINT ck_fiscal_reemissao_producao_bloqueada
    CHECK (ambiente <> 'PRODUCAO' OR reemitido_de_documento_id IS NULL);
COMMIT;
