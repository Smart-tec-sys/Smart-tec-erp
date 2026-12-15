"""Migracoes exclusivas do banco fiscal de homologacao."""
import os
from pathlib import Path

import psycopg2
from sqlalchemy.engine import make_url
from app.settings import get_database_url


def main():
    if os.getenv("SMARTTEC_ENV") != "staging":
        raise RuntimeError("Ambiente nao autorizado.")

    url = make_url(get_database_url())

    banco = "smart_tec_fiscal_v1_homolog_db"

    if url.database != banco:
        raise RuntimeError("Banco nao autorizado.")

    if url.host != "dpg-dbst1l6i0phs73e2goc0-a":
        raise RuntimeError("Host nao autorizado.")

    pasta = Path(__file__).resolve().parents[2] / "migrations"
    arquivos = (
        "20261212_fiscal_ncm_contexto_up.sql",
        "20261107_produtos_classificacoes_tecnicas_up.sql",
    )
    sql_ncm, sql_classificacoes = (
        "\n".join(
            linha for linha in (pasta / arquivo).read_text(encoding="utf-8").splitlines()
            if linha.strip() not in {"BEGIN;", "COMMIT;"}
        )
        for arquivo in arquivos
    )

    # Comparacao exata do corpo da funcao instalada: nunca sobrescrever uma
    # protecao desconhecida. A migracao original permanece imutavel.
    def corpo_funcao(arquivo):
        return arquivo.read_text(encoding="utf-8").split("AS $$", 1)[1].split("$$;", 1)[0].strip()

    def normalizar_corpo(corpo):
        return tuple(linha.strip() for linha in corpo.strip().splitlines())

    original_emissao = pasta / "20261210_fiscal_emissao_homologacao_up.sql"
    migracao_391 = pasta / "20261214_fiscal_rejeicao_391_up.sql"
    corpo_original = corpo_funcao(original_emissao)
    corpo_391 = corpo_funcao(migracao_391)

    conn = psycopg2.connect(
        host=url.host,
        port=url.port or 5432,
        dbname=url.database,
        user=url.username,
        password=url.password,
        connect_timeout=10,
    )

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT current_database()")

                if cur.fetchone()[0] != banco:
                    raise RuntimeError("Destino incorreto.")

                cur.execute("SET LOCAL search_path TO public")
                cur.execute("SET LOCAL lock_timeout = '10s'")
                cur.execute("SET LOCAL statement_timeout = '60s'")
                cur.execute("SELECT pg_advisory_xact_lock(20261212, 6303)")

                cur.execute(
                    "SELECT to_regclass('public.fiscal_ncm_contextos')"
                )

                if cur.fetchone()[0] is None:
                    cur.execute(sql_ncm)
                    print("MIGRACAO NCM APLICADA", flush=True)
                else:
                    print("MIGRACAO NCM JA INSTALADA", flush=True)

                cur.execute("""
                    SELECT count(*) FROM pg_trigger
                    WHERE tgrelid = 'public.fiscal_ncm_contextos'::regclass
                      AND tgname = 'fiscal_ncm_contextos_append_only'
                      AND tgenabled IN ('O', 'A')
                """)

                if cur.fetchone()[0] != 1:
                    raise RuntimeError("Protecao NCM ausente.")

                cur.execute("SELECT to_regclass('public.classificacoes_tecnicas_produtos')")
                if cur.fetchone()[0] is None:
                    cur.execute(sql_classificacoes)
                    print("MIGRACAO CLASSIFICACOES APLICADA", flush=True)
                else:
                    print("MIGRACAO CLASSIFICACOES JA INSTALADA", flush=True)

                cur.execute("""
                    SELECT data_type, character_maximum_length
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'fiscal_emissoes'
                      AND column_name = 'codigo_sefaz'
                """)
                coluna = cur.fetchone()
                if coluna == ("character varying", 3):
                    cur.execute("ALTER TABLE public.fiscal_emissoes ALTER COLUMN codigo_sefaz TYPE varchar(4)")
                    print("MIGRACAO CSTAT 4 APLICADA", flush=True)
                elif coluna is None or coluna[0] != "character varying" or coluna[1] is None or coluna[1] < 4:
                    raise RuntimeError("Coluna fiscal codigo_sefaz inesperada.")
                else:
                    print("MIGRACAO CSTAT 4 JA INSTALADA", flush=True)

                # Mesma transacao, ambiente, host e advisory lock acima.
                cur.execute("""
                    SELECT p.prosrc FROM pg_proc p
                    JOIN pg_namespace n ON n.oid = p.pronamespace
                    WHERE n.nspname = 'public' AND p.proname = 'fiscal_proteger_emissao'
                      AND p.pronargs = 0 AND p.prorettype = 'trigger'::regtype
                """)
                funcoes = cur.fetchall()
                if len(funcoes) != 1:
                    raise RuntimeError("Funcao de protecao fiscal ausente ou ambigua.")
                instalado = funcoes[0][0].strip()
                if normalizar_corpo(instalado) == normalizar_corpo(corpo_original):
                    cur.execute(migracao_391.read_text(encoding="utf-8"))
                    print("MIGRACAO PROTECAO 391 APLICADA", flush=True)
                elif normalizar_corpo(instalado) == normalizar_corpo(corpo_391):
                    print("MIGRACAO PROTECAO 391 JA INSTALADA", flush=True)
                else:
                    # Diagnostico somente do codigo da funcao, nao de registros fiscais.
                    import difflib
                    import hashlib
                    print("PROTECAO 391 DIAGNOSTICO sha256=" + hashlib.sha256(instalado.encode()).hexdigest(), flush=True)
                    for linha in list(difflib.unified_diff(
                        corpo_original.splitlines(), instalado.splitlines(),
                        fromfile="repositorio", tofile="instalado", n=2, lineterm="",
                    ))[:100]:
                        print("PROTECAO 391 DIFF " + linha[:400], flush=True)
                    raise RuntimeError("Protecao fiscal inesperada. Migracao 391 bloqueada.")
                cur.execute("""
                    SELECT count(*) FROM pg_trigger
                    WHERE tgrelid = 'public.fiscal_emissoes'::regclass
                      AND tgname = 'fiscal_emissoes_protegidas'
                      AND tgenabled IN ('O', 'A') AND tgtype = 31
                      AND tgfoid = 'public.fiscal_proteger_emissao()'::regprocedure
                """)
                if cur.fetchone()[0] != 1:
                    raise RuntimeError("Trigger de protecao fiscal ausente ou alterado.")

                # Segunda protecao: criacao da revisao vinculada. Mesma transacao.
                original_reemissao = pasta / "20261211_fiscal_nfe_reemissao_up.sql"
                migracao_reemissao = pasta / "20261214_fiscal_reemissao_391_up.sql"
                corpo_reemissao_original = corpo_funcao(original_reemissao)
                corpo_reemissao_novo = corpo_funcao(migracao_reemissao)
                cur.execute("""
                    SELECT p.prosrc FROM pg_proc p
                    JOIN pg_namespace n ON n.oid = p.pronamespace
                    WHERE n.nspname = 'public' AND p.proname = 'fiscal_proteger_reemissao'
                      AND p.pronargs = 0 AND p.prorettype = 'trigger'::regtype
                """)
                funcoes = cur.fetchall()
                if len(funcoes) != 1:
                    raise RuntimeError("Funcao de protecao de reemissao ausente ou ambigua.")
                instalado = funcoes[0][0].strip()
                if normalizar_corpo(instalado) == normalizar_corpo(corpo_reemissao_original):
                    cur.execute(migracao_reemissao.read_text(encoding="utf-8"))
                    print("MIGRACAO REEMISSAO 391 APLICADA", flush=True)
                elif normalizar_corpo(instalado) == normalizar_corpo(corpo_reemissao_novo):
                    print("MIGRACAO REEMISSAO 391 JA INSTALADA", flush=True)
                else:
                    import difflib
                    for linha in list(difflib.unified_diff(
                        corpo_reemissao_original.splitlines(), instalado.splitlines(),
                        fromfile="repositorio", tofile="instalado", n=2, lineterm="",
                    ))[:100]:
                        print("REEMISSAO 391 DIFF " + linha[:400], flush=True)
                    raise RuntimeError("Protecao de reemissao inesperada. Migracao bloqueada.")
                cur.execute("""
                    SELECT count(*) FROM pg_trigger
                    WHERE tgrelid = 'public.fiscal_documentos'::regclass
                      AND tgname = 'fiscal_documento_reemissao_imutavel'
                      AND tgenabled IN ('O', 'A') AND tgtype = 23
                      AND tgfoid = 'public.fiscal_proteger_reemissao()'::regprocedure
                """)
                if cur.fetchone()[0] != 1:
                    raise RuntimeError("Trigger de reemissao ausente ou alterado.")
                cur.execute("""
                    SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
                    WHERE i.indrelid = 'public.fiscal_documentos'::regclass
                      AND c.relname = 'uq_fiscal_doc_reemissao'
                      AND i.indisunique AND i.indisvalid AND i.indisready
                      AND pg_get_expr(i.indpred, i.indrelid) = '(reemitido_de_documento_id IS NOT NULL)'
                """)
                if cur.fetchone()[0] != 1:
                    raise RuntimeError("Indice unico de reemissao ausente ou alterado.")

        print("MIGRACAO REEMISSAO 391 CONFIRMADA", flush=True)
        print("MIGRACAO PROTECAO 391 CONFIRMADA", flush=True)
        print("MIGRACAO NCM CONFIRMADA", flush=True)
        print("MIGRACAO CLASSIFICACOES CONFIRMADA", flush=True)

    finally:
        conn.close()


if __name__ == "__main__":
    main()