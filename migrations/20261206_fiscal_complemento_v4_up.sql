-- Complemento fiscal V4

-- Estruturas derivadas dos modelos existentes

BEGIN;

CREATE TABLE fiscal_certificados_cofre (
	empresa_id INTEGER NOT NULL,
	versao SMALLINT NOT NULL,
	key_id VARCHAR(160) NOT NULL,
	chave_envelopada BYTEA NOT NULL,
	nonce BYTEA NOT NULL,
	conteudo_cifrado BYTEA NOT NULL,
	criado_em TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	atualizado_em TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (empresa_id),
	CONSTRAINT ck_fiscal_cofre_versao CHECK (versao = 1),
	CONSTRAINT ck_fiscal_cofre_nonce CHECK (octet_length(nonce) = 12),
	CONSTRAINT ck_fiscal_cofre_chave CHECK (octet_length(chave_envelopada) BETWEEN 32 AND 4096),
	CONSTRAINT ck_fiscal_cofre_ciphertext CHECK (octet_length(conteudo_cifrado) BETWEEN 20 AND 135000),
	FOREIGN KEY(empresa_id) REFERENCES empresas (id) ON DELETE CASCADE
);

CREATE TABLE fiscal_produtos (
	empresa_id INTEGER NOT NULL,
	produto_id INTEGER NOT NULL,
	ncm VARCHAR(8),
	cfop_padrao_saida VARCHAR(4),
	cest VARCHAR(7),
	origem_mercadoria VARCHAR(1),
	cst_icms VARCHAR(2),
	csosn VARCHAR(3),
	cst_pis VARCHAR(2),
	cst_cofins VARCHAR(2),
	cst_ibs_cbs VARCHAR(3),
	cclass_trib_ibs_cbs VARCHAR(6),
	atualizado_em TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (empresa_id, produto_id),
	CONSTRAINT fk_fiscal_produto_tenant FOREIGN KEY(produto_id, empresa_id) REFERENCES produtos (id, empresa_id) ON DELETE CASCADE,
	FOREIGN KEY(empresa_id) REFERENCES empresas (id) ON DELETE CASCADE
);

COMMIT;
