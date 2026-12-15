"""Instalacao fiscal operacional: preflight por padrao, DDL somente mediante autorizacao explicita."""
import argparse
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
BANCO = "smarttec_persianas_prod"
HOST = "dpg-dbl3mj6tlv9c73cpgao0-a"
ARQUIVOS = (
    "20261210_fiscal_emissao_homologacao_up.sql",
    "20261211_fiscal_nfe_reemissao_up.sql",
    "20261212_fiscal_ncm_contexto_up.sql",
    "20261214_fiscal_rejeicao_391_up.sql",
    "20261214_fiscal_reemissao_391_up.sql",
    "20261215_fiscal_emissao_ambientes_up.sql",
)


def _schema(schema):
    if schema != "public" and not re.fullmatch(r"ensaio_fiscal_[0-9a-f]{32}", schema):
        raise RuntimeError("Schema nao autorizado.")
    return schema


def _sql(nome, schema):
    schema = _schema(schema)
    texto = (ROOT / "migrations" / nome).read_text(encoding="utf-8")
    texto = "\n".join(l for l in texto.splitlines() if l.strip() not in {"BEGIN;", "COMMIT;"})
    return texto.replace("public.", schema + ".")


def _um(cur, sql, args):
    cur.execute(sql, args)
    return cur.fetchone()[0]


def _tabela(cur, schema, nome):
    return _um(cur, "SELECT to_regclass(%s) IS NOT NULL", (schema + "." + nome,))


def _coluna(cur, schema, tabela, coluna):
    return _um(cur, """SELECT EXISTS(SELECT 1 FROM information_schema.columns
        WHERE table_schema=%s AND table_name=%s AND column_name=%s)""", (schema, tabela, coluna))


def _trigger(cur, schema, tabela, trigger, funcao, tipo):
    if not _um(cur, """SELECT EXISTS(SELECT 1 FROM pg_trigger t
        JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace pn ON pn.oid=p.pronamespace
        WHERE n.nspname=%s AND c.relname=%s AND t.tgname=%s AND pn.nspname=%s
          AND p.proname=%s AND p.pronargs=0 AND t.tgenabled IN ('O','A') AND t.tgtype=%s)""",
        (schema, tabela, trigger, schema, funcao, tipo)):
        raise RuntimeError("Protecao fiscal ausente ou divergente: " + trigger)


def _constraint(cur, schema, tabela, nome, tipo):
    if not _um(cur, """SELECT EXISTS(SELECT 1 FROM pg_constraint k
        JOIN pg_class c ON c.oid=k.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname=%s AND c.relname=%s AND k.conname=%s AND k.contype=%s AND k.convalidated)""",
        (schema,tabela,nome,tipo)):
        raise RuntimeError("Restricao fiscal ausente: " + nome)


def _indice(cur, schema, tabela, nome):
    if not _um(cur, """SELECT EXISTS(SELECT 1 FROM pg_index i
        JOIN pg_class c ON c.oid=i.indrelid JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_class idx ON idx.oid=i.indexrelid
        WHERE n.nspname=%s AND c.relname=%s AND idx.relname=%s
          AND i.indisunique AND i.indisvalid AND i.indisready AND i.indpred IS NOT NULL)""", (schema,tabela,nome)):
        raise RuntimeError("Indice fiscal ausente: " + nome)


def _corpo(cur, schema, funcao, arquivo):
    cur.execute("""SELECT p.prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname=%s AND p.proname=%s AND p.pronargs=0 AND p.prorettype='trigger'::regtype""", (schema, funcao))
    rows=cur.fetchall()
    esperado=_sql(arquivo,schema).split("AS $$",1)[1].split("$$;",1)[0]
    norm=lambda s: tuple(l.strip() for l in s.strip().splitlines())
    if len(rows)!=1 or norm(rows[0][0])!=norm(esperado):
        raise RuntimeError("Corpo da protecao divergente: " + funcao)


def inspecionar(cur, schema="public"):
    schema=_schema(schema)
    for tabela in ("fiscal_documentos","fiscal_numeracoes","fiscal_eventos","fiscal_ncm_versoes","fiscal_estabelecimentos","pedidos"):
        if not _tabela(cur,schema,tabela):
            raise RuntimeError("Estrutura fiscal base ausente: " + tabela)
    _trigger(cur,schema,"fiscal_documentos","fiscal_documentos_protegidos","fiscal_proteger_documento",31)
    _trigger(cur,schema,"fiscal_numeracoes","fiscal_numeracoes_protegidas","fiscal_proteger_numeracao",27)
    _trigger(cur,schema,"fiscal_eventos","fiscal_eventos_append_only","fiscal_proteger_append_only",27)
    _constraint(cur,schema,"fiscal_documentos","uq_fiscal_doc_empresa","u")
    _constraint(cur,schema,"fiscal_documentos","uq_fiscal_doc_numero","u")
    _constraint(cur,schema,"pedidos","uq_pedidos_id_empresa","u") if schema=="public" else None
    _constraint(cur,schema,"fiscal_ncm_versoes","uq_fiscal_ncm_versao_empresa","u")
    sinais=(
        _tabela(cur,schema,"fiscal_emissoes"),
        _tabela(cur,schema,"fiscal_ncm_contextos"),
        _coluna(cur,schema,"fiscal_documentos","reemitido_de_documento_id"),
    )
    if not any(sinais):
        return "PENDENTE"
    if not all(sinais):
        raise RuntimeError("Migracao parcial detectada. Nenhum DDL automatico autorizado.")
    _trigger(cur,schema,"fiscal_emissoes","fiscal_emissoes_protegidas","fiscal_proteger_emissao",31)
    _trigger(cur,schema,"fiscal_documentos","fiscal_documento_reemissao_imutavel","fiscal_proteger_reemissao",23)
    _trigger(cur,schema,"fiscal_ncm_contextos","fiscal_ncm_contextos_append_only","fiscal_proteger_append_only",27)
    _constraint(cur,schema,"fiscal_emissoes","ck_fiscal_emissao_ambientes","c")
    _constraint(cur,schema,"fiscal_documentos","ck_fiscal_reemissao_producao_bloqueada","c")
    _constraint(cur,schema,"fiscal_documentos","fk_fiscal_doc_reemissao_empresa","f")
    _indice(cur,schema,"fiscal_emissoes","uq_fiscal_emissao_venda_ativa")
    _indice(cur,schema,"fiscal_documentos","uq_fiscal_doc_reemissao")
    _corpo(cur,schema,"fiscal_proteger_emissao",ARQUIVOS[3])
    _corpo(cur,schema,"fiscal_proteger_reemissao",ARQUIVOS[4])
    if not _um(cur,"""SELECT EXISTS(SELECT 1 FROM information_schema.columns
        WHERE table_schema=%s AND table_name='fiscal_emissoes' AND column_name='codigo_sefaz'
        AND data_type='character varying' AND character_maximum_length=4)""",(schema,)):
        raise RuntimeError("Coluna codigo_sefaz divergente.")
    return "INSTALADA"


def instalar(cur, schema="public"):
    # O chamador e dono da transacao. Nenhum commit intermediario.
    schema=_schema(schema)
    if inspecionar(cur,schema)=="INSTALADA":
        return "JA_INSTALADA"
    for arquivo in ARQUIVOS:
        cur.execute(_sql(arquivo,schema))
    if inspecionar(cur,schema)!="INSTALADA":
        raise RuntimeError("Instalacao incompleta. Rollback obrigatorio.")
    return "APLICADA"


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    if os.getenv("SMARTTEC_ENV")!="production" or os.getenv("SMARTTEC_AUTH_MODE")!="authenticated":
        raise RuntimeError("Somente ambiente operacional autenticado autorizado.")
    if args.apply and os.getenv("SMARTTEC_FISCAL_MIGRACAO_PRODUCAO")!="1":
        raise RuntimeError("DDL requer autorizacao explicita.")
    from sqlalchemy.engine import make_url
    from app.settings import get_database_url
    import psycopg2
    url=make_url(get_database_url())
    if url.host!=HOST or url.database!=BANCO or (url.port or 5432)!=5432:
        raise RuntimeError("Destino diferente do banco operacional autorizado.")
    conn=psycopg2.connect(host=url.host,port=url.port or 5432,dbname=url.database,
                           user=url.username,password=url.password,connect_timeout=10)
    try:
        conn.set_session(readonly=not args.apply)
        with conn:
            with conn.cursor() as cur:
                if _um(cur,"SELECT current_database()",())!=BANCO:
                    raise RuntimeError("Banco divergente.")
                cur.execute("SET LOCAL search_path TO public")
                cur.execute("SET LOCAL lock_timeout='10s'")
                cur.execute("SET LOCAL statement_timeout='60s'")
                if args.apply:
                    cur.execute("SELECT pg_advisory_xact_lock(20261215,6303)")
                    estado=instalar(cur)
                else:
                    estado=inspecionar(cur)
        print("FISCAL MIGRACAO " + estado,flush=True)
    finally:
        conn.close()


if __name__=="__main__":
    main()
