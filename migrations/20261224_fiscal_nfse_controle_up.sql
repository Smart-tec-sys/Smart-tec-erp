-- Aditiva e exclusiva do controle local de homologação. Não altera NF-e ou vendas.
BEGIN;
CREATE TABLE IF NOT EXISTS fiscal_nfse_numeracoes (
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    ambiente VARCHAR(20) NOT NULL,
    cnpj VARCHAR(14) NOT NULL,
    municipio VARCHAR(7) NOT NULL,
    serie INTEGER NOT NULL,
    proximo_numero BIGINT NOT NULL,
    usuario_id INTEGER NOT NULL,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (empresa_id, ambiente),
    CONSTRAINT uq_nfse_numeracao_contexto UNIQUE (empresa_id, ambiente, cnpj, municipio, serie),
    CONSTRAINT uq_nfse_numeracao_emitente UNIQUE (ambiente, cnpj, municipio, serie),
    FOREIGN KEY (empresa_id, usuario_id) REFERENCES empresa_usuarios(empresa_id, usuario_id),
    CONSTRAINT ck_nfse_numeracao_ambiente CHECK (ambiente = 'HOMOLOGACAO'),
    CONSTRAINT ck_nfse_numeracao_serie CHECK (serie BETWEEN 1 AND 49999),
    CONSTRAINT ck_nfse_numeracao_proximo CHECK (proximo_numero BETWEEN 1 AND 1000000000000000)
);
CREATE TABLE IF NOT EXISTS fiscal_nfse_dps_locais (
    id SERIAL PRIMARY KEY,
    empresa_id INTEGER NOT NULL,
    pedido_id INTEGER NOT NULL,
    usuario_id INTEGER NOT NULL,
    ambiente VARCHAR(20) NOT NULL,
    cnpj VARCHAR(14) NOT NULL,
    municipio VARCHAR(7) NOT NULL,
    serie INTEGER NOT NULL,
    numero BIGINT NOT NULL,
    identificador VARCHAR(45) NOT NULL,
    referencia_preparacao VARCHAR(64) NOT NULL,
    requisicao_hash VARCHAR(64) NOT NULL,
    xml_sha256 VARCHAR(64) NOT NULL,
    xml BYTEA NOT NULL,
    total_servicos NUMERIC(15,2) NOT NULL,
    status VARCHAR(20) NOT NULL,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT fk_nfse_dps_numeracao FOREIGN KEY (empresa_id, ambiente, cnpj, municipio, serie)
        REFERENCES fiscal_nfse_numeracoes(empresa_id, ambiente, cnpj, municipio, serie),
    FOREIGN KEY (pedido_id, empresa_id) REFERENCES pedidos(id, empresa_id),
    FOREIGN KEY (empresa_id, usuario_id) REFERENCES empresa_usuarios(empresa_id, usuario_id),
    CONSTRAINT uq_nfse_dps_venda UNIQUE (empresa_id, pedido_id, ambiente),
    CONSTRAINT uq_nfse_dps_identificador UNIQUE (ambiente, identificador),
    CONSTRAINT ck_nfse_dps_ambiente CHECK (ambiente = 'HOMOLOGACAO'),
    CONSTRAINT ck_nfse_dps_status CHECK (status = 'PREPARADA_LOCAL'),
    CONSTRAINT ck_nfse_dps_numero CHECK (numero BETWEEN 1 AND 999999999999999),
    CONSTRAINT ck_nfse_dps_total CHECK (total_servicos > 0)
);
COMMIT;
