"""Instalação explícita, aditiva e transacional, exclusivamente na homologação fiscal.

Não é chamada no startup do FastAPI. Usa a mesma identidade de banco e host
do migrador fiscal de homologação existente. Sem DML de vendas, NF-e ou A1.
"""
import argparse
import os
from pathlib import Path
import re

import psycopg2
from sqlalchemy.engine import make_url

from app.settings import get_database_url

HOST = "dpg-dbst1l6i0phs73e2goc0-a"
BANCO = "smart_tec_fiscal_v1_homolog_db"
SQL_DIR = Path(__file__).resolve().parents[2] / "migrations"
ARQUIVOS = ("20261224_fiscal_servicos_nfse_up.sql", "20261224_fiscal_nfse_controle_up.sql",
            "20261225_fiscal_nfse_tentativas_up.sql", "20261227_fiscal_nfse_resultados_up.sql")
# Nome, tipo e nulabilidade esperados. O código nunca corrige tabelas
# preexistentes divergentes de forma implícita.
COLUNAS = {
    "fiscal_servicos_nfse": {
        "empresa_id": "integer", "servico_id": "integer",
        "codigo_tributacao_nacional": "character varying(6)",
        "codigo_nbs": "character varying(9)?",
        "cadastro_referencia": "character varying(64)",
        "catalogo_referencia": "character varying(64)",
        "confirmado_por": "integer", "confirmado_em": "timestamp with time zone",
    },
    "fiscal_nfse_numeracoes": {
        "empresa_id": "integer", "ambiente": "character varying(20)",
        "cnpj": "character varying(14)", "municipio": "character varying(7)",
        "serie": "integer", "proximo_numero": "bigint", "usuario_id": "integer",
        "criado_em": "timestamp with time zone",
    },
    "fiscal_nfse_dps_locais": {
        "id": "integer", "empresa_id": "integer", "pedido_id": "integer", "usuario_id": "integer",
        "ambiente": "character varying(20)", "cnpj": "character varying(14)",
        "municipio": "character varying(7)", "serie": "integer", "numero": "bigint",
        "identificador": "character varying(45)", "referencia_preparacao": "character varying(64)",
        "requisicao_hash": "character varying(64)", "xml_sha256": "character varying(64)",
        "xml": "bytea", "total_servicos": "numeric(15,2)",
        "status": "character varying(20)", "criado_em": "timestamp with time zone",
    },
    "fiscal_nfse_tentativas": {
        "empresa_id": "integer", "pedido_id": "integer", "ambiente": "character varying(20)",
        "usuario_id": "integer", "xml_original_sha256": "character varying(64)",
        "xml_assinado_sha256": "character varying(64)", "certificado_sha256": "character varying(64)",
        "xml_assinado": "bytea", "status": "character varying(24)", "tentativas_envio": "integer",
        "codigo_http": "integer?", "retorno_sha256": "character varying(64)?",
        "criado_em": "timestamp with time zone", "atualizado_em": "timestamp with time zone",
    },
    "fiscal_nfse_resultados_homolog": {
        "empresa_id": "integer", "pedido_id": "integer", "ambiente": "character varying(20)",
        "base": "character varying(32)", "chave_acesso": "character varying(50)?",
        "xml_retorno": "bytea?", "xml_sha256": "character varying(64)?", "codigos_erro": "character varying(80)?",
        "criado_em": "timestamp with time zone",
    },
}
RESTRICOES = {
    "fiscal_servicos_nfse": {
        "fiscal_servicos_nfse_pkey": "PRIMARY KEY (empresa_id, servico_id)",
        "fiscal_servicos_nfse_empresa_id_fkey": "FOREIGN KEY (empresa_id) REFERENCES empresas(id) ON DELETE CASCADE",
        "fk_fiscal_servicos_nfse_tenant": "FOREIGN KEY (servico_id, empresa_id) REFERENCES servicos(id, empresa_id) ON DELETE CASCADE",
    },
    "fiscal_nfse_numeracoes": {
        "fiscal_nfse_numeracoes_pkey": "PRIMARY KEY (empresa_id, ambiente)",
        "fiscal_nfse_numeracoes_empresa_id_fkey": "FOREIGN KEY (empresa_id) REFERENCES empresas(id)",
        "fiscal_nfse_numeracoes_empresa_id_usuario_id_fkey": "FOREIGN KEY (empresa_id, usuario_id) REFERENCES empresa_usuarios(empresa_id, usuario_id)",
        "uq_nfse_numeracao_contexto": "UNIQUE (empresa_id, ambiente, cnpj, municipio, serie)",
        "uq_nfse_numeracao_emitente": "UNIQUE (ambiente, cnpj, municipio, serie)",
        "ck_nfse_numeracao_ambiente": "CHECK (ambiente = 'HOMOLOGACAO')",
        "ck_nfse_numeracao_serie": "CHECK (serie >= 1 AND serie <= 49999)",
        "ck_nfse_numeracao_proximo": "CHECK (proximo_numero >= 1 AND proximo_numero <= 1000000000000000)",
    },
    "fiscal_nfse_dps_locais": {
        "fiscal_nfse_dps_locais_pkey": "PRIMARY KEY (id)",
        "fk_nfse_dps_numeracao": "FOREIGN KEY (empresa_id, ambiente, cnpj, municipio, serie) REFERENCES fiscal_nfse_numeracoes(empresa_id, ambiente, cnpj, municipio, serie)",
        "fiscal_nfse_dps_locais_pedido_id_empresa_id_fkey": "FOREIGN KEY (pedido_id, empresa_id) REFERENCES pedidos(id, empresa_id)",
        "fiscal_nfse_dps_locais_empresa_id_usuario_id_fkey": "FOREIGN KEY (empresa_id, usuario_id) REFERENCES empresa_usuarios(empresa_id, usuario_id)",
        "uq_nfse_dps_venda": "UNIQUE (empresa_id, pedido_id, ambiente)",
        "uq_nfse_dps_identificador": "UNIQUE (ambiente, identificador)",
        "ck_nfse_dps_ambiente": "CHECK (ambiente = 'HOMOLOGACAO')",
        "ck_nfse_dps_status": "CHECK (status = 'PREPARADA_LOCAL')",
        "ck_nfse_dps_numero": "CHECK (numero >= 1 AND numero <= 999999999999999)",
        "ck_nfse_dps_total": "CHECK (total_servicos > 0)",
    },
    "fiscal_nfse_tentativas": {
        "fiscal_nfse_tentativas_pkey": "PRIMARY KEY (empresa_id, pedido_id, ambiente)",
        "fk_nfse_tentativa_dps": "FOREIGN KEY (empresa_id, pedido_id, ambiente) REFERENCES fiscal_nfse_dps_locais(empresa_id, pedido_id, ambiente)",
        "fk_nfse_tentativa_usuario": "FOREIGN KEY (empresa_id, usuario_id) REFERENCES empresa_usuarios(empresa_id, usuario_id)",
        "ck_nfse_tentativa_ambiente": "CHECK (ambiente = 'HOMOLOGACAO')",
        "ck_nfse_tentativa_estado": "CHECK (status = 'ASSINADA_LOCAL' OR status = 'ENVIO_INICIADO' OR status = 'CONSULTA_NECESSARIA' OR status = 'REJEICAO_INFORMADA' OR status = 'RETORNO_COMPATIVEL')",
        "ck_nfse_tentativa_contagem": "CHECK (tentativas_envio = CASE WHEN status = 'ASSINADA_LOCAL' THEN 0 ELSE 1 END)",
        "ck_nfse_tentativa_http": "CHECK (codigo_http >= 100 AND codigo_http <= 599)",
    },
    "fiscal_nfse_resultados_homolog": {
        "fiscal_nfse_resultados_homolog_pkey": "PRIMARY KEY (empresa_id, pedido_id, ambiente)",
        "fk_nfse_resultado_tentativa": "FOREIGN KEY (empresa_id, pedido_id, ambiente) REFERENCES fiscal_nfse_tentativas(empresa_id, pedido_id, ambiente)",
        "ck_nfse_resultado_ambiente": "CHECK (ambiente = 'HOMOLOGACAO')",
        "ck_nfse_resultado_base": "CHECK (base = '/SefinNacional' OR base = '/API/SefinNacional')",
        "ck_nfse_resultado_xml": "CHECK ((chave_acesso IS NULL AND xml_retorno IS NULL AND xml_sha256 IS NULL) OR (chave_acesso IS NOT NULL AND xml_retorno IS NOT NULL AND xml_sha256 IS NOT NULL))",
    },
}


def _normalizar_definicao(definicao):
    # PG expande BETWEEN e adiciona casts/parênteses aos CHECKs simples.
    # Todos os CHECKs esperados são comparações únicas ou conjunções simples;
    # qualquer operador, literal ou coluna adicional continua divergente.
    partes = re.split(r"('(?:''|[^'])*')", definicao)
    for i in range(len(partes)):
        if i % 2:
            # Preserve literais de texto exatamente; PG pode imprimir bigint
            # como uma constante numérica entre aspas com cast.
            if re.fullmatch(r"'[0-9]+'", partes[i]):
                partes[i] = partes[i][1:-1]
        else:
            p = re.sub(r"::(?:text|bigint|numeric|integer|character varying)\b", "", partes[i])
            partes[i] = re.sub(r"[\s()]+", "", p).replace("public.", "")
    return "".join(partes)


def _destino(aplicar):
    if os.getenv("SMARTTEC_ENV") != "staging":
        raise RuntimeError("Ambiente diferente de staging. Operação recusada.")
    if aplicar and os.getenv("SMARTTEC_NFSE_HOMOLOGACAO_MIGRAR") != "1":
        raise RuntimeError("Migração NFS-e não habilitada explicitamente.")
    url = make_url(get_database_url())
    if url.get_backend_name() != "postgresql" or url.host != HOST or url.database != BANCO:
        raise RuntimeError("Destino diferente do banco fiscal de homologação. Operação recusada.")
    return url


def _estado(cur, tabela):
    cur.execute(
        "SELECT c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='public' AND c.relname=%s", (tabela,),
    )
    row = cur.fetchone()
    if row is None:
        return False
    if row != ("r",):
        raise RuntimeError("Objeto NFS-e existente não é uma tabela ordinária.")
    cur.execute(
        "SELECT a.attname, pg_catalog.format_type(a.atttypid,a.atttypmod), a.attnotnull, pg_get_expr(d.adbin,d.adrelid) "
        "FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid "
        "JOIN pg_namespace n ON n.oid=c.relnamespace LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
        "WHERE n.nspname='public' AND c.relname=%s AND a.attnum>0 AND NOT a.attisdropped",
        (tabela,),
    )
    linhas = cur.fetchall()
    atuais = {nome: tipo + ("" if notnull else "?") for nome, tipo, notnull, _ in linhas}
    defaults = {nome: valor for nome, _, _, valor in linhas if valor is not None}
    esperado = {"confirmado_em" if tabela == "fiscal_servicos_nfse" else "criado_em": "now()"}
    if tabela == "fiscal_nfse_tentativas":
        esperado["atualizado_em"] = "now()"
    if tabela == "fiscal_nfse_dps_locais":
        esperado["id"] = "nextval('fiscal_nfse_dps_locais_id_seq'::regclass)"
    if atuais != COLUNAS[tabela] or defaults != esperado:
        raise RuntimeError("Colunas NFS-e preexistentes divergentes; nenhuma alteração aplicada.")
    cur.execute(
        "SELECT r.conname, pg_get_constraintdef(r.oid), r.convalidated, r.condeferrable "
        "FROM pg_constraint r JOIN pg_class c ON c.oid=r.conrelid "
        "JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='public' AND c.relname=%s AND r.contype <> 'n'", (tabela,),
    )
    linhas = cur.fetchall()
    if any(not validada or diferivel for _, _, validada, diferivel in linhas):
        raise RuntimeError("Restrições NFS-e inválidas ou diferíveis; nenhuma alteração aplicada.")
    restricoes = {nome: _normalizar_definicao(definicao) for nome, definicao, _, _ in linhas}
    esperadas = {nome: _normalizar_definicao(definicao) for nome, definicao in RESTRICOES[tabela].items()}
    if restricoes != esperadas:
        raise RuntimeError("Restrições NFS-e preexistentes divergentes; nenhuma alteração aplicada.")
    cur.execute(
        "SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
        "JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='public' AND c.relname=%s AND NOT t.tgisinternal", (tabela,),
    )
    if cur.fetchone()[0] != 0:
        raise RuntimeError("Trigger externo inesperado na NFS-e; nenhuma alteração aplicada.")
    return True


def _migrar(cur, aplicar):
    cur.execute("SET LOCAL search_path TO public")
    cur.execute("SET LOCAL lock_timeout = '10s'")
    cur.execute("SET LOCAL statement_timeout = '60s'")
    if aplicar:
        cur.execute("SELECT pg_advisory_xact_lock(20261224, 502)")
    for tabela in ("empresas", "servicos", "pedidos", "empresa_usuarios"):
        cur.execute("SELECT to_regclass(%s)", ("public." + tabela,))
        if cur.fetchone()[0] is None:
            raise RuntimeError("Tabelas base ausentes. Migração recusada.")
    estados = {nome: _estado(cur, nome) for nome in COLUNAS}
    if not aplicar:
        return estados
    # Todos os arquivos, uma só transação do cliente. Nenhuma linha de cadastro
    # ou documento existente é editada. Qualquer erro reverte toda a migração.
    if not all(estados.values()):
        for arquivo in ARQUIVOS:
            sql = "\n".join(linha for linha in (SQL_DIR / arquivo).read_text(encoding="utf-8").splitlines()
                            if linha.strip() not in ("BEGIN;", "COMMIT;"))
            cur.execute(sql)
        if not all(_estado(cur, nome) for nome in COLUNAS):
            raise RuntimeError("Validação final da estrutura NFS-e falhou.")
    return {nome: True for nome in COLUNAS}


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--backup-confirmado", action="store_true")
    args = parser.parse_args()
    if args.apply and not args.backup_confirmado:
        raise RuntimeError("Confirme o ponto de recuperação/backup antes de aplicar.")
    url = _destino(args.apply)
    conn = None
    try:
        conn = psycopg2.connect(host=url.host, port=url.port or 5432, dbname=url.database,
                                user=url.username, password=url.password, connect_timeout=10)
        with conn:
            with conn.cursor() as cur:
                if not args.apply:
                    cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SELECT current_database()")
                if cur.fetchone()[0] != BANCO:
                    raise RuntimeError("Banco conectado diferente do autorizado.")
                estados = _migrar(cur, args.apply)
        for tabela, instalada in estados.items():
            print("NFSE", tabela, "INSTALADA" if instalada else "PENDENTE", flush=True)
    except psycopg2.Error as exc:
        # Não registrar URL, senha, SQL de cadastro ou detalhes de linhas.
        raise RuntimeError("Falha PostgreSQL na migração NFS-e. SQLSTATE " + (exc.pgcode or "indisponível")) from None
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    main()
