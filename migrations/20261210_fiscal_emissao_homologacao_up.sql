-- Somente ensaio isolado. Revisar e autorizar antes de executar em qualquer banco.
BEGIN;
CREATE TABLE fiscal_emissoes (
 id SERIAL PRIMARY KEY,
 empresa_id INTEGER NOT NULL,
 documento_id INTEGER NOT NULL,
 pedido_id INTEGER NOT NULL,
 ambiente VARCHAR(20) NOT NULL,
 status VARCHAR(20) NOT NULL,
 codigo_sefaz VARCHAR(3),
 motivo_sefaz VARCHAR(255),
 protocolo VARCHAR(20),
 resposta_xml BYTEA,
 xml_autorizado BYTEA,
 criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY(documento_id, empresa_id) REFERENCES fiscal_documentos(id, empresa_id),
 FOREIGN KEY(pedido_id, empresa_id) REFERENCES pedidos(id, empresa_id),
 CONSTRAINT uq_fiscal_emissao_documento UNIQUE(empresa_id, documento_id),
 CONSTRAINT ck_fiscal_emissao_homologacao CHECK(ambiente = 'HOMOLOGACAO'),
 CONSTRAINT ck_fiscal_emissao_status CHECK(status IN ('INCONCLUSIVA','REJEITADA','AUTORIZADA'))
);
CREATE UNIQUE INDEX uq_fiscal_emissao_venda_ativa
 ON fiscal_emissoes(empresa_id,pedido_id,ambiente)
 WHERE status IN ('INCONCLUSIVA','AUTORIZADA');
CREATE FUNCTION fiscal_proteger_emissao() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN
  RAISE EXCEPTION 'Emissao fiscal nao pode ser excluida';
 END IF;
 IF TG_OP = 'INSERT' THEN
  IF NEW.status <> 'INCONCLUSIVA' OR NEW.protocolo IS NOT NULL OR NEW.xml_autorizado IS NOT NULL
     OR NOT EXISTS (SELECT 1 FROM fiscal_documentos d
        WHERE d.id = NEW.documento_id AND d.empresa_id = NEW.empresa_id
        AND d.pedido_id = NEW.pedido_id AND d.ambiente = NEW.ambiente AND d.status = 'ASSINADO') THEN
   RAISE EXCEPTION 'Emissao deve iniciar inconclusiva e vinculada a documento assinado';
  END IF;
 ELSE
  IF (NEW.empresa_id, NEW.documento_id, NEW.pedido_id, NEW.ambiente)
     IS DISTINCT FROM (OLD.empresa_id, OLD.documento_id, OLD.pedido_id, OLD.ambiente)
     OR OLD.status <> 'INCONCLUSIVA' THEN
   RAISE EXCEPTION 'Identidade e resultado fiscal definitivo sao imutaveis';
  END IF;
 END IF;
 IF NEW.status = 'AUTORIZADA' AND
    (NEW.codigo_sefaz IS DISTINCT FROM '100' OR NEW.protocolo IS NULL
     OR NEW.xml_autorizado IS NULL OR NEW.resposta_xml IS NULL) THEN
  RAISE EXCEPTION 'Autorizacao exige codigo, protocolo e XMLs';
 END IF;
 IF NEW.status = 'REJEITADA' AND
    (NEW.codigo_sefaz IS NULL OR NEW.codigo_sefaz NOT IN ('297','301','302')
     OR NEW.resposta_xml IS NULL) THEN
  RAISE EXCEPTION 'Rejeicao exige retorno comprovado da SEFAZ';
 END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER fiscal_emissoes_protegidas BEFORE INSERT OR UPDATE OR DELETE ON fiscal_emissoes
 FOR EACH ROW EXECUTE FUNCTION fiscal_proteger_emissao();
COMMIT;
