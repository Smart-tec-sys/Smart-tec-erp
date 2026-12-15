BEGIN;

CREATE TABLE fiscal_ncm_contextos (
    versao_id INTEGER NOT NULL,
    empresa_id INTEGER NOT NULL,
    contexto JSON NOT NULL,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),

    PRIMARY KEY (versao_id, empresa_id),

    FOREIGN KEY (versao_id, empresa_id)
        REFERENCES fiscal_ncm_versoes(id, empresa_id),

    CHECK (json_typeof(contexto) = 'object')
);

CREATE TRIGGER fiscal_ncm_contextos_append_only
    BEFORE UPDATE OR DELETE ON fiscal_ncm_contextos
    FOR EACH ROW
    EXECUTE FUNCTION fiscal_proteger_append_only();

COMMIT;