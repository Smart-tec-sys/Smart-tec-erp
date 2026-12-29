-- Fiscal NFS-e: apenas cadastro de classificação; sem número, certificado ou emissão.
BEGIN;
CREATE TABLE IF NOT EXISTS fiscal_servicos_nfse (
    empresa_id INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    servico_id INTEGER NOT NULL,
    codigo_tributacao_nacional VARCHAR(6) NOT NULL,
    codigo_nbs VARCHAR(9),
    cadastro_referencia VARCHAR(64) NOT NULL,
    catalogo_referencia VARCHAR(64) NOT NULL,
    confirmado_por INTEGER NOT NULL,
    confirmado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (empresa_id, servico_id),
    CONSTRAINT fk_fiscal_servicos_nfse_tenant FOREIGN KEY (servico_id, empresa_id)
        REFERENCES servicos(id, empresa_id) ON DELETE CASCADE
);
COMMIT;
