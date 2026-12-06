"""Preparação somente leitura para sincronização comercial seletiva.

Esta versão não executa migração. Ela recusa qualquer comando de escrita.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path

from sqlalchemy import MetaData, Table, create_engine, select, text
from sqlalchemy.engine import make_url


TABELAS = (
    "orcamentos", "orcamentos_itens", "orcamento_parcelas",
    "pedidos", "pedidos_itens", "pedido_parcelas", "financeiro",
    "financeiro_baixas",
    "ordens_producao",
    "producao_pecas",
    "producao_componentes",
    "producao_revisoes_ficha",
)
REFERENCIAS = {
    "cliente_id": "clientes", "parceiro_id": "parceiros_comerciais",
    "representante_id": "representantes", "vendedor_id": "funcionarios",
    "produto_id": "produtos", "servico_id": "servicos",
    "forma_pagamento_id": "formas_pagamento", "fornecedor_id": "fornecedores",
    "conta_financeira_id": "contas_financeiras", "plano_conta_id": "plano_contas",
    "centro_custo_id": "centros_custo", "situacao_financeira_id": "situacoes_financeiras",
}


def _json(valor):
    return json.dumps(valor, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _hash(valor):
    return hashlib.sha256(_json(valor).encode("utf-8")).hexdigest()


def _tabela(conexao, nome):
    return Table(nome, MetaData(), autoload_with=conexao)


def _linhas(conexao, tabela, empresa, campo, valores):
    if not valores:
        return []
    if "empresa_id" not in tabela.c:
        raise ValueError(f"Tabela {tabela.name} sem empresa_id.")
    return [dict(row) for row in conexao.execute(
        select(tabela).where(tabela.c.empresa_id == empresa, tabela.c[campo].in_(valores))
    ).mappings()]


def _identidade(conexao, tabela, identificador, empresa):
    colunas = tabela.c
    criterio = [colunas.id == identificador]
    if "empresa_id" in colunas:
        criterio.append(colunas.empresa_id == empresa)
    elif tabela.name != "empresas":
        raise ValueError(f"Entidade {tabela.name} sem isolamento por empresa.")
    return conexao.execute(select(tabela).where(*criterio)).mappings().one_or_none()


def preparar(origem, destino, plano, *, incluir_dados=False):
    """Compara snapshots sem escrita; IDs e números não comprovam equivalência."""
    if plano["empresa_origem"] <= 0 or plano["empresa_destino"] <= 0:
        raise ValueError("Empresas devem ser positivas.")
    empresa_origem, empresa_destino = plano["empresa_origem"], plano["empresa_destino"]
    empresa_a = _identidade(origem, _tabela(origem, "empresas"), empresa_origem, empresa_origem)
    empresa_b = _identidade(destino, _tabela(destino, "empresas"), empresa_destino, empresa_destino)
    if empresa_a is None or empresa_b is None:
        raise ValueError("Empresa de origem ou destino inexistente.")
    empresa_mapa = plano.get("empresa_aprovada", {})
    if empresa_mapa.get("origem_sha256") != _hash(dict(empresa_a)) or empresa_mapa.get("destino_sha256") != _hash(dict(empresa_b)):
        raise ValueError("Mapeamento de empresas não aprovado ou alterado.")
    registros = plano.get("orcamentos_ids", [])
    vendas_avulsas = plano.get("vendas_avulsas_ids", [])
    if not registros and not vendas_avulsas:
        raise ValueError("Selecione ao menos um orçamento ou uma venda avulsa.")
    if any(not isinstance(identificador, int) or isinstance(identificador, bool) or identificador <= 0
           for identificador in registros + vendas_avulsas):
        raise ValueError("IDs selecionados devem ser inteiros positivos.")
    if len(set(registros)) != len(registros) or len(set(vendas_avulsas)) != len(vendas_avulsas):
        raise ValueError("Seleção contém IDs duplicados.")
    if vendas_avulsas and plano.get("vendas_avulsas_aprovadas") is not True:
        raise ValueError("Vendas sem orçamento exigem aprovação explícita.")

    tabelas_origem = {nome: _tabela(origem, nome) for nome in TABELAS}
    tabelas_destino = {nome: _tabela(destino, nome) for nome in TABELAS}
    for nome in TABELAS:
        if set(tabelas_origem[nome].c.keys()) != set(tabelas_destino[nome].c.keys()):
            raise ValueError(f"Esquemas divergentes em {nome}; nenhuma coluna será descartada.")

    dados = {}
    dados["orcamentos"] = _linhas(origem, tabelas_origem["orcamentos"], empresa_origem, "id", registros)
    if {r["id"] for r in dados["orcamentos"]} != set(registros):
        raise ValueError("Orçamento ausente ou pertencente a outra empresa.")
    dados["orcamentos_itens"] = _linhas(origem, tabelas_origem["orcamentos_itens"], empresa_origem, "orcamento_id", registros)
    dados["orcamento_parcelas"] = _linhas(origem, tabelas_origem["orcamento_parcelas"], empresa_origem, "orcamento_id", registros)
    vinculadas = _linhas(origem, tabelas_origem["pedidos"], empresa_origem, "orcamento_id", registros)
    avulsas = _linhas(origem, tabelas_origem["pedidos"], empresa_origem, "id", vendas_avulsas)
    if {r["id"] for r in avulsas} != set(vendas_avulsas) or any(r["orcamento_id"] is not None for r in avulsas):
        raise ValueError("Venda avulsa inválida, vinculada ou de outra empresa.")
    dados["pedidos"] = vinculadas + avulsas
    pedidos = [r["id"] for r in dados["pedidos"]]
    dados["pedidos_itens"] = _linhas(origem, tabelas_origem["pedidos_itens"], empresa_origem, "pedido_id", pedidos)
    dados["pedido_parcelas"] = _linhas(origem, tabelas_origem["pedido_parcelas"], empresa_origem, "pedido_id", pedidos)
    dados["financeiro"] = _linhas(origem, tabelas_origem["financeiro"], empresa_origem, "pedido_id", pedidos)
    titulos = [r["id"] for r in dados["financeiro"]]
    dados["financeiro_baixas"] = _linhas(origem, tabelas_origem["financeiro_baixas"], empresa_origem, "financeiro_id", titulos)

    dados["ordens_producao"] = _linhas(
        origem, tabelas_origem["ordens_producao"],
        empresa_origem, "pedido_id", pedidos
    )

    ordens = [r["id"] for r in dados["ordens_producao"]]

    dados["producao_pecas"] = []

    if ordens:
        tabela_pecas = tabelas_origem["producao_pecas"]

        dados["producao_pecas"] = [
            dict(row) for row in origem.execute(
                select(tabela_pecas).where(
                    tabela_pecas.c.ordem_id.in_(ordens)
                )
            ).mappings()
        ]

    itens_vinculados = {
        r["id"]: r["pedido_id"]
        for r in dados["pedidos_itens"]
    }

    pedidos_por_ordem = {
        r["id"]: r["pedido_id"]
        for r in dados["ordens_producao"]
    }

    for peca in dados["producao_pecas"]:
        if (
            peca["pedido_item_id"] not in itens_vinculados
            or itens_vinculados[peca["pedido_item_id"]]
            != pedidos_por_ordem[peca["ordem_id"]]
        ):
            raise ValueError("Peca vinculada a item de outra venda.")

    dados["producao_componentes"] = _linhas(
        origem, tabelas_origem["producao_componentes"],
        empresa_origem, "ordem_id", ordens
    )

    dados["producao_revisoes_ficha"] = _linhas(
        origem, tabelas_origem["producao_revisoes_ficha"],
        empresa_origem, "ordem_id", ordens
    )

    ordem_por_peca = {
        r["id"]: r["ordem_id"]
        for r in dados["producao_pecas"]
    }

    for nome in (
        "producao_componentes",
        "producao_revisoes_ficha"
    ):
        for linha in dados[nome]:
            if ordem_por_peca.get(linha["peca_id"]) != linha["ordem_id"]:
                raise ValueError("Dependencia de producao inconsistente.")

    mapeamentos = plano.get("entidades", {})
    for entidade, linhas in mapeamentos.items():
        ids = [m["destino_id"] for m in linhas.values()]
        if len(set(ids)) != len(ids):
            raise ValueError(f"{entidade}: mapeamento de destino não é injetivo.")
    pendencias = []
    comprovantes = []
    for tabela_nome, linhas in dados.items():
        for linha in linhas:
            for campo, entidade in REFERENCIAS.items():
                valor = linha.get(campo)
                if valor is None:
                    continue
                chave = str(valor)
                mapa = mapeamentos.get(entidade, {}).get(chave)
                if not mapa:
                    pendencias.append(f"{tabela_nome} #{linha['id']}: {entidade} #{chave} sem mapeamento.")
                    continue
                tabela_a, tabela_b = _tabela(origem, entidade), _tabela(destino, entidade)
                a = _identidade(origem, tabela_a, valor, empresa_origem)
                b = _identidade(destino, tabela_b, mapa["destino_id"], empresa_destino)
                if a is None or b is None:
                    pendencias.append(f"{entidade} #{chave}: entidade ausente ou fora da empresa.")
                    continue
                ha, hb = _hash(dict(a)), _hash(dict(b))
                if mapa.get("origem_sha256") != ha or mapa.get("destino_sha256") != hb:
                    pendencias.append(f"{entidade} #{chave}: identidade não aprovada ou snapshot alterado.")
                comprovantes.append((entidade, chave, mapa["destino_id"], ha, hb))

    numeros = {}
    for tabela_nome in ("orcamentos", "pedidos"):
        tabela = tabelas_destino[tabela_nome]
        usados = set()
        for linha in dados[tabela_nome]:
            numero = plano.get("numeros", {}).get(tabela_nome, {}).get(str(linha["id"]), linha["numero"])
            if numero is None:
                continue
            if not isinstance(numero, str) or not numero.strip():
                raise ValueError(f"Número comercial inválido em {tabela_nome}.")
            if numero in usados:
                pendencias.append(f"{tabela_nome}: número {numero} proposto mais de uma vez.")
            usados.add(numero)
            conflito = destino.execute(select(tabela.c.id, tabela.c.empresa_id).where(tabela.c.numero == numero)).mappings().all()
            numeros[f"{tabela_nome}:{linha['id']}"] = numero
            if conflito:
                pendencias.append(f"{tabela_nome} #{linha['id']}: número {numero} já existe; mapear outro número ou equivalência.")

    caminho_auditor = Path(__file__).with_name("auditar_orcamentos_sincronizacao.py")
    spec = importlib.util.spec_from_file_location("auditor_sync_comercial", caminho_auditor)
    auditor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(auditor)
    destino_orcamentos = [dict(row) for row in destino.execute(
        select(tabelas_destino["orcamentos"].c.id, tabelas_destino["orcamentos"].c.numero,
               tabelas_destino["orcamentos"].c.empresa_id).where(
                   tabelas_destino["orcamentos"].c.empresa_id == empresa_destino)
    ).mappings()]
    # O auditor usa empresa na chave; normalização não presume identidade do tenant.
    origem_resumo = [{"id": r["id"], "numero": r["numero"], "empresa_id": empresa_destino} for r in dados["orcamentos"]]
    comparacao = auditor.comparar(origem_resumo, destino_orcamentos)
    for linhas in dados.values():
        linhas.sort(key=lambda linha: linha["id"])
    snapshot = {"plano": plano, "dados": dados, "comprovantes": sorted(comprovantes), "numeros": numeros}
    resultado = {
        "modo": "somente_leitura", "gravacao_implementada": False,
        "validacao_completa": False, "apto_para_migracao": False,
        "contagens": {nome: len(linhas) for nome, linhas in dados.items()},
        "pendencias": sorted(set(pendencias)), "numeros_propostos": numeros,
        "comparacao_auditor": comparacao, "snapshot_sha256": _hash(snapshot),
    }
    if incluir_dados:
        resultado["_dados"] = dados
    return resultado


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plano", required=True, help="JSON de seleção e mapeamentos explícitos")
    args = parser.parse_args()
    plano = json.loads(Path(args.plano).read_text(encoding="utf-8"))
    origem_url = make_url(os.environ["SYNC_ORIGEM_DATABASE_URL"])
    destino_url = make_url(os.environ["SYNC_DESTINO_DATABASE_URL"])
    for url in (origem_url, destino_url):
        if url.get_backend_name() != "postgresql" or url.host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("Somente PostgreSQL local é permitido nesta versão de preparação.")
    if origem_url.database == destino_url.database and origem_url.host == destino_url.host and origem_url.port == destino_url.port:
        raise ValueError("Origem e destino devem ser bancos distintos.")
    origem_engine, destino_engine = create_engine(origem_url), create_engine(destino_url)
    try:
        with origem_engine.connect() as origem, destino_engine.connect() as destino:
            origem.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            destino.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            resultado = preparar(origem, destino, plano)
        print(_json(resultado))
        raise SystemExit(2)
    finally:
        origem_engine.dispose()
        destino_engine.dispose()


if __name__ == "__main__":
    main()
