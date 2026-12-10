-- Recusa rollback que descartaria a relacao auditavel de uma reemissao.
BEGIN;
DO $$
BEGIN
 IF EXISTS (SELECT 1 FROM fiscal_documentos WHERE reemitido_de_documento_id IS NOT NULL) THEN
  RAISE EXCEPTION 'Reemissoes fiscais existentes impedem rollback';
 END IF;
END;
$$;
DROP INDEX uq_fiscal_doc_reemissao;
DROP TRIGGER fiscal_documento_reemissao_imutavel ON fiscal_documentos;
DROP FUNCTION fiscal_proteger_reemissao();
ALTER TABLE fiscal_documentos DROP CONSTRAINT fk_fiscal_doc_reemissao_empresa;
ALTER TABLE fiscal_documentos DROP COLUMN reemitido_de_documento_id;
COMMIT;
