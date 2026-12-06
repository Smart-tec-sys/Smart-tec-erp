"""Inventario somente de leitura; nao executa migracao nem resolve identidades."""
import argparse
import json
import os
from pathlib import Path
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def comparar(local, remoto):
    por_numero_local = {(x["empresa_id"], x["numero"]): x for x in local}
    por_numero_remoto = {(x["empresa_id"], x["numero"]): x for x in remoto}
    por_id_remoto = {x["id"]: x for x in remoto}
    return {
        "somente_local_por_numero": [
            x for chave, x in por_numero_local.items() if chave not in por_numero_remoto
        ],
        "somente_remoto_por_numero": [
            x for chave, x in por_numero_remoto.items() if chave not in por_numero_local
        ],
        "numeros_em_ambos_exigem_conferencia": [
            {"local": x, "remoto": por_numero_remoto[chave]}
            for chave, x in por_numero_local.items() if chave in por_numero_remoto
        ],
        "ids_em_ambos_exigem_conferencia": [
            {"local": x, "remoto": por_id_remoto[x["id"]]}
            for x in local if x["id"] in por_id_remoto
        ],
    }


def inventariar(engine, empresa_id, nome_banco):
    with engine.connect() as conexao:
        conexao.execute(text("SET TRANSACTION READ ONLY"))
        atual = conexao.execute(text("SELECT current_database()")).scalar_one()
        if atual != nome_banco:
            raise RuntimeError("Nome do banco conectado difere do nome autorizado.")
        orcamentos = [dict(x) for x in conexao.execute(text("""
            SELECT id, numero, empresa_id, status, cliente_id, parceiro_id,
                   representante_id, vendedor_id
              FROM orcamentos WHERE empresa_id = :empresa ORDER BY id
        """), {"empresa": empresa_id}).mappings()]
        itens = [dict(x) for x in conexao.execute(text("""
            SELECT DISTINCT orcamento_id, produto_id, servico_id
              FROM orcamentos_itens WHERE empresa_id = :empresa
             ORDER BY orcamento_id, produto_id, servico_id
        """), {"empresa": empresa_id}).mappings()]
        parcelas = [dict(x) for x in conexao.execute(text("""
            SELECT DISTINCT orcamento_id, forma_pagamento_id
              FROM orcamento_parcelas WHERE empresa_id = :empresa
             ORDER BY orcamento_id, forma_pagamento_id
        """), {"empresa": empresa_id}).mappings()]
        vendas = [dict(x) for x in conexao.execute(text("""
            SELECT id, numero, orcamento_id, status
              FROM pedidos WHERE empresa_id = :empresa ORDER BY id
        """), {"empresa": empresa_id}).mappings()]
    return {"orcamentos": orcamentos, "itens": itens, "parcelas": parcelas, "vendas": vendas}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--empresa", type=int, required=True)
    parser.add_argument("--banco-producao", help="Nome do banco remoto explicitamente autorizado")
    args = parser.parse_args()
    if args.empresa <= 0:
        parser.error("Empresa deve ser positiva.")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.database import engine

    url = engine.url
    if url.host not in ("127.0.0.1", "localhost", "::1") or url.database != "smarttec_erp_dev":
        raise RuntimeError("Origem precisa ser smarttec_erp_dev local.")
    local = inventariar(engine, args.empresa, "smarttec_erp_dev")
    resultado = {"empresa_id": args.empresa, "local": local, "comparacao": None}
    destino = os.environ.get("PRODUCTION_AUDIT_DATABASE_URL")
    if destino:
        remoto_url = make_url(destino)
        if (not args.banco_producao or remoto_url.database != args.banco_producao
                or remoto_url.host in (None, "127.0.0.1", "localhost", "::1")
                or remoto_url.query.get("sslmode") != "verify-full"):
            raise RuntimeError("Destino remoto deve ser autorizado por nome e usar sslmode=verify-full.")
        remoto_engine = create_engine(remoto_url)
        try:
            remoto = inventariar(remoto_engine, args.empresa, args.banco_producao)
        finally:
            remoto_engine.dispose()
        resultado["remoto"] = remoto
        resultado["comparacao"] = comparar(local["orcamentos"], remoto["orcamentos"])
    print(json.dumps(resultado, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
