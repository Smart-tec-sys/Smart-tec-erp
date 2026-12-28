BEGIN;
CREATE TABLE IF NOT EXISTS fiscal_nfse_tentativas (
    empresa_id integer NOT NULL,
    pedido_id integer NOT NULL,
    ambiente varchar(20) NOT NULL,
    usuario_id integer NOT NULL,
    xml_original_sha256 varchar(64) NOT NULL,
    xml_assinado_sha256 varchar(64) NOT NULL,
    certificado_sha256 varchar(64) NOT NULL,
    xml_assinado bytea NOT NULL,
    status varchar(24) NOT NULL,
    tentativas_envio integer NOT NULL,
    codigo_http integer,
    retorno_sha256 varchar(64),
    criado_em timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (empresa_id, pedido_id, ambiente),
    CONSTRAINT fk_nfse_tentativa_dps FOREIGN KEY (empresa_id, pedido_id, ambiente)
        REFERENCES fiscal_nfse_dps_locais (empresa_id, pedido_id, ambiente),
    CONSTRAINT fk_nfse_tentativa_usuario FOREIGN KEY (empresa_id, usuario_id)
        REFERENCES empresa_usuarios (empresa_id, usuario_id),
    CONSTRAINT ck_nfse_tentativa_ambiente CHECK (ambiente = 'HOMOLOGACAO'),
    CONSTRAINT ck_nfse_tentativa_estado CHECK (
        status = 'ASSINADA_LOCAL' OR status = 'ENVIO_INICIADO' OR status = 'CONSULTA_NECESSARIA' OR
        status = 'REJEICAO_INFORMADA' OR status = 'RETORNO_COMPATIVEL'
    ),
    CONSTRAINT ck_nfse_tentativa_contagem CHECK (
        tentativas_envio = CASE WHEN status = 'ASSINADA_LOCAL' THEN 0 ELSE 1 END
    ),
    CONSTRAINT ck_nfse_tentativa_http CHECK (codigo_http >= 100 AND codigo_http <= 599)
);
COMMIT;
