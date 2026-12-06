-- Somente revisao/ensaio isolado. Nao executar em banco existente sem autorizacao.
BEGIN;

CREATE TABLE fiscal_estabelecimentos (
 id SERIAL PRIMARY KEY,
 empresa_id INTEGER NOT NULL REFERENCES empresas(id),
 cnpj VARCHAR(14) NOT NULL,
 nome VARCHAR(255) NOT NULL,
 configuracao JSON NOT NULL,
 CONSTRAINT uq_fiscal_est_empresa UNIQUE(id, empresa_id),
 CONSTRAINT uq_fiscal_est_cnpj UNIQUE(empresa_id, cnpj)
);
CREATE TABLE fiscal_certificados (
 id SERIAL PRIMARY KEY,
 empresa_id INTEGER NOT NULL REFERENCES empresas(id),
 estabelecimento_id INTEGER NOT NULL,
 envelope JSON NOT NULL,
 fingerprint VARCHAR(64) NOT NULL,
 valido_ate TIMESTAMPTZ NOT NULL,
 FOREIGN KEY(estabelecimento_id, empresa_id) REFERENCES fiscal_estabelecimentos(id, empresa_id),
 CONSTRAINT uq_fiscal_cert_est UNIQUE(estabelecimento_id, empresa_id)
);
CREATE TABLE fiscal_ncm_versoes (
 id SERIAL PRIMARY KEY,
 empresa_id INTEGER NOT NULL REFERENCES empresas(id),
 versao VARCHAR(200) NOT NULL,
 origem VARCHAR(500) NOT NULL,
 sha256 VARCHAR(64) NOT NULL,
 conteudo JSON NOT NULL,
 importado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
 CONSTRAINT uq_fiscal_ncm_versao_empresa UNIQUE(id, empresa_id),
 CONSTRAINT uq_fiscal_ncm_hash UNIQUE(empresa_id, sha256)
);
CREATE TABLE fiscal_ncm_aprovacoes (
 id SERIAL PRIMARY KEY,
 empresa_id INTEGER NOT NULL REFERENCES empresas(id),
 produto_id INTEGER NOT NULL,
 versao_id INTEGER NOT NULL,
 codigo VARCHAR(8) NOT NULL,
 caracteristicas JSON NOT NULL,
 origem VARCHAR(500) NOT NULL,
 justificativa TEXT NOT NULL,
 usuario_id INTEGER NOT NULL,
 aprovado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY(produto_id, empresa_id) REFERENCES produtos(id, empresa_id),
 FOREIGN KEY(versao_id, empresa_id) REFERENCES fiscal_ncm_versoes(id, empresa_id),
 FOREIGN KEY(empresa_id, usuario_id) REFERENCES empresa_usuarios(empresa_id, usuario_id)
);
CREATE TABLE fiscal_numeracoes (
 id SERIAL PRIMARY KEY,
 empresa_id INTEGER NOT NULL REFERENCES empresas(id),
 estabelecimento_id INTEGER NOT NULL,
 ambiente VARCHAR(20) NOT NULL,
 modelo VARCHAR(2) NOT NULL,
 serie INTEGER NOT NULL,
 proximo_numero INTEGER NOT NULL,
 FOREIGN KEY(estabelecimento_id, empresa_id) REFERENCES fiscal_estabelecimentos(id, empresa_id),
 CONSTRAINT uq_fiscal_numeracao UNIQUE(estabelecimento_id, empresa_id, ambiente, modelo, serie),
 CONSTRAINT ck_fiscal_proximo CHECK(proximo_numero BETWEEN 1 AND 1000000000),
 CONSTRAINT ck_fiscal_serie CHECK(serie BETWEEN 0 AND 999),
 CONSTRAINT ck_fiscal_modelo CHECK(modelo IN ('55','65')),
 CONSTRAINT ck_fiscal_ambiente CHECK(ambiente IN ('HOMOLOGACAO','PRODUCAO'))
);
CREATE TABLE fiscal_documentos (
 id SERIAL PRIMARY KEY,
 empresa_id INTEGER NOT NULL REFERENCES empresas(id),
 estabelecimento_id INTEGER NOT NULL,
 pedido_id INTEGER NOT NULL,
 usuario_id INTEGER NOT NULL,
 idempotencia VARCHAR(100) NOT NULL,
 requisicao_hash VARCHAR(64) NOT NULL,
 snapshot JSON NOT NULL,
 tipo VARCHAR(4) NOT NULL,
 modelo VARCHAR(2) NOT NULL,
 ambiente VARCHAR(20) NOT NULL,
 serie INTEGER NOT NULL,
 numero INTEGER,
 status VARCHAR(20) NOT NULL DEFAULT 'PREPARADO',
 xml BYTEA,
 xml_assinado BYTEA,
 chave VARCHAR(44),
 schema_hash VARCHAR(64),
 certificado_fingerprint VARCHAR(64),
 criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
 CONSTRAINT uq_fiscal_doc_empresa UNIQUE(id, empresa_id),
 FOREIGN KEY(pedido_id, empresa_id) REFERENCES pedidos(id, empresa_id),
 FOREIGN KEY(estabelecimento_id, empresa_id) REFERENCES fiscal_estabelecimentos(id, empresa_id),
 FOREIGN KEY(empresa_id, usuario_id) REFERENCES empresa_usuarios(empresa_id, usuario_id),
 CONSTRAINT uq_fiscal_doc_idempotencia UNIQUE(empresa_id, idempotencia),
 CONSTRAINT uq_fiscal_doc_numero UNIQUE(estabelecimento_id, empresa_id, ambiente, modelo, serie, numero),
 CONSTRAINT ck_fiscal_doc_status CHECK(status IN ('PREPARADO','VALIDADO','ASSINADO','TRANSMITIDO','AUTORIZADO','REJEITADO','CANCELADO'))
);
CREATE TABLE fiscal_eventos (
 id SERIAL PRIMARY KEY,
 empresa_id INTEGER NOT NULL REFERENCES empresas(id),
 documento_id INTEGER,
 usuario_id INTEGER NOT NULL,
 acao VARCHAR(80) NOT NULL,
 detalhes JSON NOT NULL,
 criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY(documento_id, empresa_id) REFERENCES fiscal_documentos(id, empresa_id),
 FOREIGN KEY(empresa_id, usuario_id) REFERENCES empresa_usuarios(empresa_id, usuario_id)
);
CREATE INDEX ix_fiscal_eventos_documento ON fiscal_eventos(empresa_id, documento_id, id);

CREATE FUNCTION fiscal_proteger_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'Historico fiscal append-only: alteracao/exclusao bloqueada';
END;
$$;
CREATE TRIGGER fiscal_eventos_append_only BEFORE UPDATE OR DELETE ON fiscal_eventos
 FOR EACH ROW EXECUTE FUNCTION fiscal_proteger_append_only();
CREATE TRIGGER fiscal_ncm_aprovacoes_append_only BEFORE UPDATE OR DELETE ON fiscal_ncm_aprovacoes
 FOR EACH ROW EXECUTE FUNCTION fiscal_proteger_append_only();
CREATE TRIGGER fiscal_ncm_versoes_append_only BEFORE UPDATE OR DELETE ON fiscal_ncm_versoes
 FOR EACH ROW EXECUTE FUNCTION fiscal_proteger_append_only();

CREATE FUNCTION fiscal_proteger_documento() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'INSERT' THEN
  IF NEW.status <> 'PREPARADO' OR NEW.numero IS NOT NULL OR NEW.xml IS NOT NULL
     OR NEW.xml_assinado IS NOT NULL OR NEW.chave IS NOT NULL THEN
   RAISE EXCEPTION 'Documento deve iniciar preparado, sem numero, XML ou autorizacao';
  END IF;
  RETURN NEW;
 END IF;
 IF TG_OP = 'DELETE' THEN
  RAISE EXCEPTION 'Documento fiscal nao pode ser excluido';
 END IF;
 IF (NEW.empresa_id, NEW.estabelecimento_id, NEW.pedido_id, NEW.usuario_id,
     NEW.idempotencia, NEW.requisicao_hash, NEW.snapshot::text,
     NEW.tipo, NEW.modelo, NEW.ambiente, NEW.serie)
    IS DISTINCT FROM
    (OLD.empresa_id, OLD.estabelecimento_id, OLD.pedido_id, OLD.usuario_id,
     OLD.idempotencia, OLD.requisicao_hash, OLD.snapshot::text,
     OLD.tipo, OLD.modelo, OLD.ambiente, OLD.serie) THEN
  RAISE EXCEPTION 'Snapshot fiscal imutavel';
 END IF;
 IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
    (OLD.status = 'PREPARADO' AND NEW.status = 'VALIDADO') OR
    (OLD.status = 'VALIDADO' AND NEW.status = 'ASSINADO')) THEN
  RAISE EXCEPTION 'Transicao fiscal indisponivel: transmissao/autorizacao nao implementadas';
 END IF;
 IF NEW.status IN ('VALIDADO','ASSINADO') AND
    (NEW.numero IS NULL OR NEW.xml IS NULL OR NEW.chave IS NULL OR NEW.schema_hash IS NULL) THEN
  RAISE EXCEPTION 'Documento validado exige numero, chave e XML conferido';
 END IF;
 IF NEW.status = 'ASSINADO' AND
    (NEW.xml_assinado IS NULL OR NEW.certificado_fingerprint IS NULL) THEN
  RAISE EXCEPTION 'Documento assinado exige XML assinado e certificado identificado';
 END IF;
 IF OLD.numero IS NOT NULL AND
    (NEW.numero, NEW.chave, NEW.xml, NEW.schema_hash)
    IS DISTINCT FROM (OLD.numero, OLD.chave, OLD.xml, OLD.schema_hash) THEN
  RAISE EXCEPTION 'Numero/XML validado imutavel';
 END IF;
 IF OLD.xml_assinado IS NOT NULL AND
    (NEW.xml_assinado, NEW.certificado_fingerprint)
    IS DISTINCT FROM (OLD.xml_assinado, OLD.certificado_fingerprint) THEN
  RAISE EXCEPTION 'Assinatura fiscal imutavel';
 END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER fiscal_documentos_protegidos BEFORE INSERT OR UPDATE OR DELETE ON fiscal_documentos
 FOR EACH ROW EXECUTE FUNCTION fiscal_proteger_documento();

CREATE FUNCTION fiscal_proteger_numeracao() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN
  RAISE EXCEPTION 'Numeracao fiscal nao pode ser excluida';
 END IF;
 IF (NEW.empresa_id, NEW.estabelecimento_id, NEW.ambiente, NEW.modelo, NEW.serie)
    IS DISTINCT FROM
    (OLD.empresa_id, OLD.estabelecimento_id, OLD.ambiente, OLD.modelo, OLD.serie)
    OR NEW.proximo_numero <> OLD.proximo_numero + 1 THEN
  RAISE EXCEPTION 'Numeracao so pode avancar uma unidade por reserva';
 END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER fiscal_numeracoes_protegidas BEFORE UPDATE OR DELETE ON fiscal_numeracoes
 FOR EACH ROW EXECUTE FUNCTION fiscal_proteger_numeracao();
COMMIT;
