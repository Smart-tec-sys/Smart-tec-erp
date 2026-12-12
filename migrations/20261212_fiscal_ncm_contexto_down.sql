BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM fiscal_ncm_contextos) THEN
        RAISE EXCEPTION 'Contexto NCM existente. Remocao bloqueada.';
    END IF;
END;
$$;

DROP TABLE fiscal_ncm_contextos;

COMMIT;