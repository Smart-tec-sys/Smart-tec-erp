-- Somente ensaio isolado. Recusa remover tentativas ou resultados fiscais.
BEGIN;
DO $$
BEGIN
 IF EXISTS (SELECT 1 FROM fiscal_emissoes) THEN
  RAISE EXCEPTION 'Emissoes fiscais existentes impedem rollback';
 END IF;
END;
$$;
DROP TRIGGER fiscal_emissoes_protegidas ON fiscal_emissoes;
DROP FUNCTION fiscal_proteger_emissao();
DROP TABLE fiscal_emissoes;
COMMIT;
