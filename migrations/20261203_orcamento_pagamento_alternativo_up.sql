BEGIN;
ALTER TABLE orcamentos ADD COLUMN IF NOT EXISTS pagamento_alternativo JSONB;
COMMIT;
