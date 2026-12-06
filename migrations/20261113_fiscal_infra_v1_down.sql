-- Reversao de ensaio. Recusa remover infraestrutura que ja possua registros.
BEGIN;
DO $$
BEGIN
 IF EXISTS(SELECT 1 FROM fiscal_documentos) OR EXISTS(SELECT 1 FROM fiscal_certificados)
    OR EXISTS(SELECT 1 FROM fiscal_eventos) OR EXISTS(SELECT 1 FROM fiscal_ncm_aprovacoes)
    OR EXISTS(SELECT 1 FROM fiscal_ncm_versoes) OR EXISTS(SELECT 1 FROM fiscal_numeracoes)
    OR EXISTS(SELECT 1 FROM fiscal_estabelecimentos) THEN
  RAISE EXCEPTION 'DOWN bloqueado: existem registros fiscais a preservar';
 END IF;
END;
$$;
DROP TABLE fiscal_eventos, fiscal_documentos, fiscal_numeracoes, fiscal_ncm_aprovacoes,
 fiscal_ncm_versoes, fiscal_certificados, fiscal_estabelecimentos;
DROP FUNCTION fiscal_proteger_documento();
DROP FUNCTION fiscal_proteger_numeracao();
DROP FUNCTION fiscal_proteger_append_only();
COMMIT;
