-- Instalação exclusivamente após backup e conferência do destino.
-- Tabelas novas: sem copiar dados, sem alterar as tabelas existentes.
BEGIN;
CREATE TABLE IF NOT EXISTS integracao_visita_empresas (
    issuer varchar(255) NOT NULL,
    visita_empresa varchar(36) NOT NULL,
    empresa_id integer NOT NULL REFERENCES empresas(id),
    documento varchar(14) NOT NULL,
    PRIMARY KEY (issuer, visita_empresa),
    CONSTRAINT uq_integracao_visita_empresa_erp UNIQUE (empresa_id)
);
CREATE TABLE IF NOT EXISTS integracao_visita_acessos (
    issuer varchar(255) NOT NULL,
    visita_empresa varchar(36) NOT NULL,
    visita_usuario varchar(36) NOT NULL,
    autorizado_por integer NOT NULL REFERENCES usuarios(id),
    autorizado_em timestamptz NOT NULL,
    PRIMARY KEY (issuer, visita_empresa, visita_usuario),
    FOREIGN KEY (issuer, visita_empresa)
        REFERENCES integracao_visita_empresas(issuer, visita_empresa) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS integracao_visita_solicitacoes (
    codigo_hash varchar(64) PRIMARY KEY,
    issuer varchar(255) NOT NULL,
    visita_empresa varchar(36) NOT NULL,
    visita_usuario varchar(36) NOT NULL,
    nome_empresa varchar(255) NOT NULL,
    email varchar(320) NOT NULL,
    documento varchar(14),
    expira_em timestamptz NOT NULL,
    CONSTRAINT uq_integracao_visita_solicitante UNIQUE (issuer, visita_empresa, visita_usuario)
);
CREATE INDEX IF NOT EXISTS ix_integracao_visita_solicitacoes_expira_em
    ON integracao_visita_solicitacoes(expira_em);
COMMIT;
