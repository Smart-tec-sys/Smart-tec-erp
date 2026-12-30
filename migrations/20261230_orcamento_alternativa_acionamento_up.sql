-- Aplicar após backup, antes do deploy. Não altera nenhum orçamento existente.
BEGIN;
ALTER TABLE orcamentos ADD COLUMN IF NOT EXISTS alternativa_acionamento JSONB;
COMMIT;
