-- Somente banco isolado de homologacao. A reemissao exige rejeicao definitiva elegivel.
BEGIN;
ALTER TABLE fiscal_documentos
 ADD COLUMN reemitido_de_documento_id INTEGER;
ALTER TABLE fiscal_documentos
 ADD CONSTRAINT fk_fiscal_doc_reemissao_empresa
 FOREIGN KEY(reemitido_de_documento_id, empresa_id)
 REFERENCES fiscal_documentos(id, empresa_id);
CREATE UNIQUE INDEX uq_fiscal_doc_reemissao
 ON fiscal_documentos(empresa_id, reemitido_de_documento_id)
 WHERE reemitido_de_documento_id IS NOT NULL;
CREATE FUNCTION fiscal_proteger_reemissao() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'UPDATE' THEN
  IF NEW.reemitido_de_documento_id IS DISTINCT FROM OLD.reemitido_de_documento_id THEN
   RAISE EXCEPTION 'Vinculo de reemissao e imutavel';
  END IF;
  RETURN NEW;
 END IF;
 IF NEW.reemitido_de_documento_id IS NOT NULL AND (
    length(btrim(coalesce(NEW.snapshot->'reemissao'->>'fundamento', ''))) < 20
    OR NOT EXISTS (
     SELECT 1 FROM fiscal_documentos anterior
     JOIN fiscal_emissoes emissao
       ON emissao.documento_id = anterior.id AND emissao.empresa_id = anterior.empresa_id
     WHERE anterior.id = NEW.reemitido_de_documento_id
       AND anterior.empresa_id = NEW.empresa_id
       AND anterior.pedido_id = NEW.pedido_id
       AND anterior.estabelecimento_id = NEW.estabelecimento_id
       AND anterior.tipo = NEW.tipo
       AND anterior.ambiente = 'HOMOLOGACAO'
       AND anterior.status = 'ASSINADO'
       AND emissao.status = 'REJEITADA'
       AND emissao.codigo_sefaz = '297'
    )
 ) THEN
  RAISE EXCEPTION 'Reemissao exige rejeicao corrigivel, fundamento e mesma venda';
 END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER fiscal_documento_reemissao_imutavel
 BEFORE INSERT OR UPDATE ON fiscal_documentos
 FOR EACH ROW EXECUTE FUNCTION fiscal_proteger_reemissao();
COMMIT;
