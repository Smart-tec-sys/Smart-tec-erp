BEGIN;
CREATE TABLE IF NOT EXISTS fiscal_nfse_resultados_homolog (
    empresa_id integer NOT NULL,
    pedido_id integer NOT NULL,
    ambiente varchar(20) NOT NULL,
    base varchar(32) NOT NULL,
    chave_acesso varchar(50),
    xml_retorno bytea,
    xml_sha256 varchar(64),
    codigos_erro varchar(80),
    criado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (empresa_id, pedido_id, ambiente),
    CONSTRAINT fk_nfse_resultado_tentativa FOREIGN KEY (empresa_id, pedido_id, ambiente)
        REFERENCES fiscal_nfse_tentativas(empresa_id, pedido_id, ambiente),
    CONSTRAINT ck_nfse_resultado_ambiente CHECK (ambiente = 'HOMOLOGACAO'),
    CONSTRAINT ck_nfse_resultado_base CHECK (base = '/SefinNacional' OR base = '/API/SefinNacional'),
    CONSTRAINT ck_nfse_resultado_xml CHECK ((chave_acesso IS NULL AND xml_retorno IS NULL AND xml_sha256 IS NULL)
        OR (chave_acesso IS NOT NULL AND xml_retorno IS NOT NULL AND xml_sha256 IS NOT NULL))
);
COMMIT;
