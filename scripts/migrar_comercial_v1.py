"""Migracao comercial V1: por enquanto somente bancos descartaveis locais."""
import argparse
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

from sqlalchemy import (
    Column, Integer, MetaData, String, Table, UniqueConstraint, create_engine,
    inspect, or_, select, text,
)
from sqlalchemy.engine import make_url

spec = importlib.util.spec_from_file_location(
    "preparador_comercial", Path(__file__).with_name("sincronizar_comercial.py")
)
preparador = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preparador)

PRIORITARIOS = frozenset(str(n) for n in (
    1005, 1006, 1007, 1008, 1009, 1010, 1011, 1013, 1014, 1015, 1016, 1017, 1018
))
PARENTES = {
    "orcamentos_itens": ("orcamento_id", "orcamentos"),
    "orcamento_parcelas": ("orcamento_id", "orcamentos"),
    "pedidos": ("orcamento_id", "orcamentos"),
    "pedidos_itens": ("pedido_id", "pedidos"),
    "pedido_parcelas": ("pedido_id", "pedidos"),
    "financeiro": ("pedido_id", "pedidos"),
    "financeiro_baixas": ("financeiro_id", "financeiro"),
    "ordens_producao": ("pedido_id", "pedidos"),
    "producao_pecas": ("ordem_id", "ordens_producao"),
    "producao_componentes": ("ordem_id", "ordens_producao"),
    "producao_revisoes_ficha": ("ordem_id", "ordens_producao"),
}
PARENTES_ADICIONAIS = {
    "producao_pecas": {
        "pedido_item_id": "pedidos_itens"
    },
    "producao_componentes": {
        "peca_id": "producao_pecas"
    },
    "producao_revisoes_ficha": {
        "peca_id": "producao_pecas"
    },
}

ID_TECNICO = {
    "produto_referencia_id": "produtos",
    "fornecedor_id": "fornecedores",
    "produto_id": "produtos", "motor_produto_id": "produtos",
    "kit_produto_id": "produtos", "tecido_produto_id": "produtos",
    "tecidoProdutoId": "produtos", "forroProdutoId": "produtos",
    "trilhoProdutoId": "produtos", "rodizioProdutoId": "produtos",
    "ganchoProdutoId": "produtos", "botaoProdutoId": "produtos",
    "entretelaProdutoId": "produtos",
}


def _rastreamento():
    return Table(
        "sincronizacao_comercial_v1", MetaData(),
        Column("origem", String(128), primary_key=True),
        Column("empresa_origem", Integer, primary_key=True),
        Column("empresa_destino", Integer, nullable=False),
        Column("tabela", String(80), primary_key=True),
        Column("origem_id", Integer, primary_key=True),
        Column("orcamento_origem_id", Integer, nullable=False),
        Column("destino_id", Integer, nullable=False),
        Column("origem_hash", String(64), nullable=False),
        Column("destino_hash", String(64), nullable=False),
        UniqueConstraint("tabela", "destino_id"),
    )


def _referencias_tecnicas(objeto, origem, destino, plano):
    if isinstance(objeto, list):
        return [_referencias_tecnicas(item, origem, destino, plano) for item in objeto]
    if not isinstance(objeto, dict):
        return objeto
    resultado = {}
    for chave, valor in objeto.items():
        if valor is None:
            resultado[chave] = None
        elif chave == "tabela_id":
            if objeto.get("fornecedor_id") != 8 or valor != "2025-11":
                raise ValueError("Tabela comercial nao classificada.")
            resultado[chave] = valor
        elif chave in ID_TECNICO:
            entidade = ID_TECNICO[chave]
            mapa = plano.get("entidades", {}).get(entidade, {}).get(str(valor))
            if not mapa:
                raise ValueError(f"Referencia tecnica {chave}={valor} sem mapeamento aprovado.")
            a = preparador._identidade(origem, preparador._tabela(origem, entidade), valor, plano["empresa_origem"])
            b = preparador._identidade(destino, preparador._tabela(destino, entidade), mapa["destino_id"], plano["empresa_destino"])
            if (a is None or b is None or mapa.get("origem_sha256") != preparador._hash(dict(a))
                    or mapa.get("destino_sha256") != preparador._hash(dict(b))):
                raise ValueError(f"Referencia tecnica {chave}={valor} nao aprovada ou alterada.")
            resultado[chave] = mapa["destino_id"]
        elif re.search(r"(?:_ids?$|Ids?$)", chave) or chave == "id":
            raise ValueError(f"Referencia tecnica nao classificada: {chave}.")
        else:
            resultado[chave] = _referencias_tecnicas(valor, origem, destino, plano)
    return resultado


def _remapear_json_producao(
    objeto, origem, destino, plano, ids, itens_permitidos
):
    if isinstance(objeto, list):
        return [
            _remapear_json_producao(
                item, origem, destino, plano, ids, itens_permitidos
            )
            for item in objeto
        ]

    if not isinstance(objeto, dict):
        return objeto

    resultado = {}

    for chave, valor in objeto.items():
        if valor is None:
            resultado[chave] = None

        elif chave in ID_TECNICO:
            resultado[chave] = _referencias_tecnicas(
                {chave: valor}, origem, destino, plano
            )[chave]

        elif chave == "id":
            campos_item = {
                "produto_id", "largura", "altura",
                "quantidade", "descricao"
            }

            if (
                not campos_item.issubset(objeto)
                or type(valor) is not int
                or valor not in itens_permitidos
                or ("pedidos_itens", valor) not in ids
            ):
                raise ValueError(
                    "ID historico de producao nao classificado."
                )

            resultado[chave] = ids[("pedidos_itens", valor)]

        elif re.search(r"(?:_ids?$|Ids?$)", chave):
            raise ValueError(
                "Referencia de producao nao classificada: " + chave
            )

        else:
            resultado[chave] = _remapear_json_producao(
                valor, origem, destino, plano, ids,
                itens_permitidos
            )

    return resultado


def _verificar_dependencias_externas(origem, dados, empresa):
    insp = inspect(origem)
    ids = {nome: [linha["id"] for linha in linhas] for nome, linhas in dados.items()}
    for nome, (campo, pai) in PARENTES.items():
        relacoes = {campo: pai}
        relacoes.update(PARENTES_ADICIONAIS.get(nome, {}))

        for campo_fk, pai_fk in relacoes.items():
            if not ids[pai_fk]:
                continue

            tabela = preparador._tabela(origem, nome)

            criterio = [
                tabela.c[campo_fk].in_(ids[pai_fk])
            ]

            if "empresa_id" in tabela.c:
                invalido = or_(
                    tabela.c.empresa_id != empresa,
                    tabela.c.empresa_id.is_(None),
                    ~tabela.c.id.in_(ids[nome])
                )
            elif nome == "producao_pecas":
                invalido = ~tabela.c.id.in_(ids[nome])
            else:
                raise ValueError("Tabela sem isolamento: " + nome)

            if origem.execute(
                select(tabela.c.id).where(
                    *criterio, invalido
                ).limit(1)
            ).first():
                raise ValueError(
                    f"Dependencia inconsistente: {nome}.{campo_fk}."
                )

    for nome in insp.get_table_names():
        if nome in dados:
            continue
        for fk in insp.get_foreign_keys(nome):
            referida = fk["referred_table"]
            colunas = fk["constrained_columns"]
            referidas = fk["referred_columns"]
            if referida not in ids or not ids[referida] or "id" not in referidas:
                continue
            coluna_id = colunas[referidas.index("id")]
            tabela = preparador._tabela(origem, nome)
            encontrado = origem.execute(select(tabela.c[coluna_id]).where(
                tabela.c[coluna_id].in_(ids[referida])
            ).limit(1)).first()
            if encontrado:
                raise ValueError(f"Dependencia externa nao coberta: {nome}.{coluna_id}.")


def _migrar(origem, destino, plano):
    origem_nome = plano.get("origem_identificador")
    if not isinstance(origem_nome, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{8,128}", origem_nome):
        raise ValueError("Identificador de origem estavel e obrigatorio.")
    if plano.get("vendas_avulsas_ids"):
        raise ValueError("Vendas avulsas estao fora do escopo V1.")
    analise = preparador.preparar(origem, destino, plano, incluir_dados=True)
    dados = analise.pop("_dados")
    if any(str(row["numero"]) not in PRIORITARIOS for row in dados["orcamentos"]):
        raise ValueError("Orcamento fora da selecao autorizada.")
    for nome, linhas in dados.items():
        permitidos = {"id", "empresa_id"} | set(preparador.REFERENCIAS)
        if nome in PARENTES:
            permitidos.add(PARENTES[nome][0])
        permitidos.update(PARENTES_ADICIONAIS.get(nome, {}))
        for linha in linhas:
            for campo, valor in linha.items():
                if campo.endswith("_id") and campo not in permitidos and valor is not None:
                    raise ValueError(f"Referencia nao classificada: {nome}.{campo}.")
    _verificar_dependencias_externas(origem, dados, plano["empresa_origem"])
    rastreio = _rastreamento()
    rastreio.create(destino, checkfirst=True)
    donos = {}
    for nome, linhas in dados.items():
        for linha in linhas:
            chave = (nome, linha["id"])
            if nome == "orcamentos":
                donos[chave] = linha["id"]
            else:
                campo, pai = PARENTES[nome]
                try:
                    donos[chave] = donos[(pai, linha[campo])]
                except KeyError as exc:
                    raise ValueError(f"Pai {pai} ausente da selecao.") from exc
    existentes = {}
    for tabela_nome, linhas in dados.items():
        for linha in linhas:
            chave = (tabela_nome, linha["id"])
            registro = destino.execute(select(rastreio).where(
                rastreio.c.origem == origem_nome,
                rastreio.c.empresa_origem == plano["empresa_origem"],
                rastreio.c.tabela == tabela_nome,
                rastreio.c.origem_id == linha["id"],
            )).mappings().one_or_none()
            if registro:
                if registro["empresa_destino"] != plano["empresa_destino"]:
                    raise ValueError("Rastreamento aponta para outra empresa.")
                existentes[chave] = dict(registro)
    todos = destino.execute(select(rastreio).where(
        rastreio.c.origem == origem_nome,
        rastreio.c.empresa_origem == plano["empresa_origem"],
        rastreio.c.orcamento_origem_id.in_([r["id"] for r in dados["orcamentos"]]),
    )).mappings().all()
    raizes_rastreadas = {r["orcamento_origem_id"] for r in todos}
    esperados = {chave for chave, dono in donos.items() if dono in raizes_rastreadas}
    observados = {(r["tabela"], r["origem_id"]) for r in todos}
    if esperados != observados:
        raise ValueError("A composicao de registros vinculados mudou desde a migracao.")
    tabela_financeiro = preparador._tabela(destino, "financeiro")
    ids_financeiro_existentes = {
        r["destino_id"] for r in todos if r["tabela"] == "financeiro"
    }
    for campo in ("parcelamento_grupo", "recorrencia_grupo"):
        if campo not in tabela_financeiro.c:
            continue
        grupos = {linha[campo] for linha in dados["financeiro"] if linha.get(campo)}
        if grupos:
            registros_grupo = destino.execute(select(tabela_financeiro.c.id).where(
                tabela_financeiro.c[campo].in_(grupos)
            )).scalars()
            if any(identificador not in ids_financeiro_existentes for identificador in registros_grupo):
                raise ValueError(f"Grupo financeiro em conflito: {campo}.")
    pendencias = []
    for pendencia in analise["pendencias"]:
        ignorada = False
        for nome in ("orcamentos", "pedidos"):
            for linha in dados[nome]:
                registro = existentes.get((nome, linha["id"]))
                prefixo = f"{nome} #{linha['id']}: número "
                if registro and pendencia.startswith(prefixo) and " já existe;" in pendencia:
                    tabela = preparador._tabela(destino, nome)
                    numero = plano.get("numeros", {}).get(nome, {}).get(str(linha["id"]), linha["numero"])
                    matches = destino.execute(select(tabela.c.id).where(tabela.c.numero == numero)).scalars().all()
                    ignorada = matches == [registro["destino_id"]]
        if not ignorada:
            pendencias.append(pendencia)
    if pendencias:
        raise ValueError("Conflitos: " + "; ".join(pendencias))

    ids = {}
    contagem = {"criados": 0, "verificados": 0}
    for nome, linhas in dados.items():
        tabela = preparador._tabela(destino, nome)
        for linha in linhas:
            chave = (nome, linha["id"])
            valores = dict(linha)
            valores.pop("id")
            if nome == "producao_pecas":
                assert "empresa_id" not in valores
            else:
                valores["empresa_id"] = plano["empresa_destino"]
            for campo, entidade in preparador.REFERENCIAS.items():
                if valores.get(campo) is not None:
                    valores[campo] = plano["entidades"][entidade][str(valores[campo])]["destino_id"]
            if nome in PARENTES:
                campo, pai = PARENTES[nome]
                if valores.get(campo) is not None:
                    try:
                        valores[campo] = ids[(pai, valores[campo])]
                    except KeyError as exc:
                        raise ValueError(f"Pai {pai} ausente da selecao.") from exc
            for campo, pai in PARENTES_ADICIONAIS.get(nome, {}).items():
                if (pai, valores[campo]) not in ids:
                    raise ValueError(f"Dependencia ausente: {nome}.{campo}.")
                valores[campo] = ids[(pai, valores[campo])]

            if nome in ("orcamentos", "pedidos"):
                valores["numero"] = plano.get("numeros", {}).get(nome, {}).get(str(linha["id"]), linha["numero"])
            if valores.get("dados_tecnicos") is not None:
                valores["dados_tecnicos"] = _referencias_tecnicas(valores["dados_tecnicos"], origem, destino, plano)
            campos_json = {
                "ordens_producao": ("snapshot",),
                "producao_pecas": (
                    "historico", "especificacoes_fabricacao"
                ),
                "producao_revisoes_ficha": ("antes", "depois"),
            }

            if nome in campos_json:
                ordem_origem = (
                    linha["id"] if nome == "ordens_producao"
                    else linha["ordem_id"]
                )

                pedidos_ordem = [
                    r["pedido_id"]
                    for r in dados["ordens_producao"]
                    if r["id"] == ordem_origem
                ]

                if len(pedidos_ordem) != 1:
                    raise ValueError("Ordem de origem inconsistente.")

                itens_permitidos = {
                    r["id"] for r in dados["pedidos_itens"]
                    if r["pedido_id"] == pedidos_ordem[0]
                }

                for campo_json in campos_json[nome]:
                    valores[campo_json] = _remapear_json_producao(
                        valores[campo_json],
                        origem, destino, plano, ids,
                        itens_permitidos
                    )

            registro = existentes.get(chave)
            if registro:
                identificador = registro["destino_id"]
                criterio = [tabela.c.id == identificador]

                if nome == "producao_pecas":
                    ordens = preparador._tabela(destino, "ordens_producao")
                    criterio.append(tabela.c.ordem_id.in_(
                        select(ordens.c.id).where(
                            ordens.c.empresa_id == plano["empresa_destino"]
                        )
                    ))
                else:
                    criterio.append(
                        tabela.c.empresa_id == plano["empresa_destino"]
                    )

                atual = destino.execute(
                    select(tabela).where(*criterio)
                ).mappings().one_or_none()
                if atual is None or registro["origem_hash"] != preparador._hash(linha) or registro["destino_hash"] != preparador._hash(dict(atual)):
                    raise ValueError(f"Registro rastreado alterado: {nome} #{linha['id']}.")
                esperado = dict(atual)
                esperado.pop("id")
                if preparador._hash(esperado) != preparador._hash(valores):
                    raise ValueError(f"Mapeamento divergente para {nome} #{linha['id']}.")
                contagem["verificados"] += 1
            else:
                identificador = destino.execute(tabela.insert().values(**valores).returning(tabela.c.id)).scalar_one()
                atual = destino.execute(select(tabela).where(tabela.c.id == identificador)).mappings().one()
                copia = dict(atual)
                copia.pop("id")
                if preparador._hash(copia) != preparador._hash(valores):
                    raise ValueError(f"Conferencia de valores falhou: {nome} #{linha['id']}.")
                destino.execute(rastreio.insert().values(
                    origem=origem_nome, empresa_origem=plano["empresa_origem"],
                    empresa_destino=plano["empresa_destino"], tabela=nome,
                    origem_id=linha["id"], destino_id=identificador,
                    orcamento_origem_id=donos[chave],
                    origem_hash=preparador._hash(linha), destino_hash=preparador._hash(dict(atual)),
                ))
                contagem["criados"] += 1
            ids[chave] = identificador
    return {"contagens": analise["contagens"], "resultado": contagem,
            "snapshot_sha256": analise["snapshot_sha256"]}


def executar(origem_engine, destino_engine, plano, *, aplicar=False):
    a, b = origem_engine.url, destino_engine.url
    loopback = {"localhost", "127.0.0.1", "::1"}
    mesmo_host = a.host == b.host or (a.host in loopback and b.host in loopback)
    if a == b or (a.get_backend_name() == b.get_backend_name() == "postgresql"
                  and mesmo_host and (a.port or 5432) == (b.port or 5432) and a.database == b.database):
        raise ValueError("Origem e destino devem ser distintos.")

    def fase(confirmar, hash_esperado=None):
        with origem_engine.connect() as origem, destino_engine.connect() as destino:
            if origem.dialect.name == "postgresql":
                origem.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
                destino.execute(text("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE"))
            elif destino.dialect.name == "sqlite":
                destino.exec_driver_sql("BEGIN")
            try:
                resultado = _migrar(origem, destino, plano)
                if hash_esperado is not None and resultado["snapshot_sha256"] != hash_esperado:
                    raise ValueError("Origem ou mapeamento mudou depois do dry-run.")
                if confirmar:
                    destino.commit()
                else:
                    destino.rollback()
                return resultado
            except Exception:
                destino.rollback()
                raise

    simulacao = fase(False)
    if not aplicar:
        return {"dry_run": simulacao, "rollback": True, "aplicado": False}
    resultado = fase(True, simulacao["snapshot_sha256"])
    return {"dry_run": simulacao, "rollback": True, "aplicado": True, "aplicacao": resultado}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plano", required=True)
    parser.add_argument("--aplicar", action="store_true", help="Somente em banco descartavel local.")
    args = parser.parse_args()
    plano = json.loads(Path(args.plano).read_text(encoding="utf-8"))
    urls = [make_url(os.environ[name]) for name in ("SYNC_ORIGEM_DATABASE_URL", "SYNC_DESTINO_DATABASE_URL")]
    for url in urls:
        if (url.get_backend_name() != "postgresql" or url.host not in ("127.0.0.1", "localhost", "::1")
                or not (url.database or "").startswith("smarttec_sync_test_")):
            raise ValueError("V1 aceita somente bancos PostgreSQL descartaveis locais smarttec_sync_test_*.")
    a, b = [create_engine(url) for url in urls]
    try:
        print(preparador._json(executar(a, b, plano, aplicar=args.aplicar)))
    finally:
        a.dispose()
        b.dispose()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError) as exc:
        print(f"Migracao bloqueada: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
