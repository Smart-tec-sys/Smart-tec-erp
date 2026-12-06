from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text


spec = spec_from_file_location(
    "sync_comercial",
    Path(__file__).resolve().parents[1] / "scripts" / "sincronizar_comercial.py",
)
sync = module_from_spec(spec)
spec.loader.exec_module(sync)


@pytest.fixture
def bases(tmp_path):
    a = create_engine(f"sqlite:///{tmp_path / 'origem.db'}")
    b = create_engine(f"sqlite:///{tmp_path / 'destino.db'}")
    ddl = [
        "create table empresas (id integer primary key, nome text not null)",
        "create table clientes (id integer primary key, empresa_id integer not null, nome text)",
        "create table orcamentos (id integer primary key, empresa_id integer not null, numero text, cliente_id integer, total_final numeric, observacao text)",
        "create table orcamentos_itens (id integer primary key, empresa_id integer not null, orcamento_id integer, largura numeric, altura numeric, total numeric)",
        "create table orcamento_parcelas (id integer primary key, empresa_id integer not null, orcamento_id integer, valor numeric)",
        "create table pedidos (id integer primary key, empresa_id integer not null, numero text, orcamento_id integer, cliente_id integer)",
        "create table pedidos_itens (id integer primary key, empresa_id integer not null, pedido_id integer, total numeric)",
        "create table pedido_parcelas (id integer primary key, empresa_id integer not null, pedido_id integer, valor numeric)",
        "create table financeiro (id integer primary key, empresa_id integer not null, pedido_id integer, valor numeric)",
        "create table financeiro_baixas (id integer primary key, empresa_id integer not null, financeiro_id integer, valor numeric)",
    ]
    for engine in (a, b):
        with engine.begin() as conn:
            for statement in ddl:
                conn.execute(text(statement))
    with a.begin() as conn:
        for statement in [
            "insert into empresas values (1, 'Origem')",
            "insert into clientes values (10, 1, 'Cliente origem')",
            "insert into orcamentos values (4, 1, '1010', 10, 123.45, 'histórico')",
            "insert into orcamentos_itens values (8, 1, 4, .93, 2.47, 123.45)",
            "insert into orcamento_parcelas values (9, 1, 4, 123.45)",
            "insert into pedidos values (12, 1, 'VEN-1', 4, 10)",
            "insert into pedidos values (13, 1, 'VEN-2', null, 10)",
            "insert into pedidos_itens values (14, 1, 12, 123.45)",
            "insert into pedido_parcelas values (15, 1, 12, 123.45)",
            "insert into financeiro values (16, 1, 12, 123.45)",
            "insert into financeiro_baixas values (17, 1, 16, 20.25)",
        ]:
            conn.execute(text(statement))
    with b.begin() as conn:
        conn.execute(text("insert into empresas values (2, 'Destino')"))
        conn.execute(text("insert into clientes values (20, 2, 'Cliente destino')"))
    with a.connect() as origem, b.connect() as destino:
        empresa_a = dict(origem.execute(text("select * from empresas")).mappings().one())
        empresa_b = dict(destino.execute(text("select * from empresas")).mappings().one())
        cliente_a = dict(origem.execute(text("select * from clientes")).mappings().one())
        cliente_b = dict(destino.execute(text("select * from clientes")).mappings().one())
        plano = {
            "empresa_origem": 1, "empresa_destino": 2, "orcamentos_ids": [4],
            "empresa_aprovada": {"origem_sha256": sync._hash(empresa_a), "destino_sha256": sync._hash(empresa_b)},
            "entidades": {"clientes": {"10": {
                "destino_id": 20, "origem_sha256": sync._hash(cliente_a),
                "destino_sha256": sync._hash(cliente_b),
            }}},
        }
        yield origem, destino, plano
    a.dispose()
    b.dispose()


def test_preparacao_inclui_venda_parcelas_e_baixas_sem_escrever(bases):
    origem, destino, plano = bases
    resultado = sync.preparar(origem, destino, plano)
    assert resultado["pendencias"] == []
    assert resultado["gravacao_implementada"] is False
    assert resultado["validacao_completa"] is False
    assert resultado["apto_para_migracao"] is False
    assert resultado["contagens"] == {
        "orcamentos": 1, "orcamentos_itens": 1, "orcamento_parcelas": 1,
        "pedidos": 1, "pedidos_itens": 1, "pedido_parcelas": 1,
        "financeiro": 1, "financeiro_baixas": 1,
    }
    assert sync.preparar(origem, destino, plano)["snapshot_sha256"] == resultado["snapshot_sha256"]
    assert destino.execute(text("select count(*) from orcamentos")).scalar_one() == 0


def test_snapshot_muda_se_valor_historico_ou_medida_mudar(bases):
    origem, destino, plano = bases
    anterior = sync.preparar(origem, destino, plano)["snapshot_sha256"]
    origem.execute(text("update orcamentos_itens set largura=1.12 where id=8"))
    assert sync.preparar(origem, destino, plano)["snapshot_sha256"] != anterior
    assert destino.execute(text("select count(*) from orcamentos_itens")).scalar_one() == 0


def test_colisao_numero_nao_presume_equivalencia(bases):
    origem, destino, plano = bases
    destino.execute(text("insert into orcamentos values (4, 2, '1010', null, 999, 'outro')"))
    resultado = sync.preparar(origem, destino, plano)
    assert any("número 1010 já existe" in x for x in resultado["pendencias"])
    assert resultado["comparacao_auditor"]["numeros_em_ambos_exigem_conferencia"]
    plano["numeros"] = {"orcamentos": {"4": "LOCAL-1010"}}
    assert sync.preparar(origem, destino, plano)["pendencias"] == []


def test_mapeamento_de_outro_tenant_e_alteracao_de_snapshot_sao_recusados(bases):
    origem, destino, plano = bases
    destino.execute(text("update clientes set empresa_id=3 where id=20"))
    assert any("fora da empresa" in x for x in sync.preparar(origem, destino, plano)["pendencias"])
    destino.execute(text("update clientes set empresa_id=2,nome='Alterado' where id=20"))
    assert any("snapshot alterado" in x for x in sync.preparar(origem, destino, plano)["pendencias"])


def test_selecao_ou_empresa_invalida_e_venda_avulsa_exigem_aprovacao(bases):
    origem, destino, plano = bases
    plano["orcamentos_ids"] = [999]
    with pytest.raises(ValueError, match="outra empresa"):
        sync.preparar(origem, destino, plano)
    plano["orcamentos_ids"] = [4]
    plano["vendas_avulsas_ids"] = [13]
    with pytest.raises(ValueError, match="aprovação explícita"):
        sync.preparar(origem, destino, plano)
    plano["vendas_avulsas_aprovadas"] = True
    assert sync.preparar(origem, destino, plano)["contagens"]["pedidos"] == 2
    plano["empresa_aprovada"] = {}
    with pytest.raises(ValueError, match="empresas não aprovado"):
        sync.preparar(origem, destino, plano)


def test_selecao_e_mapeamento_ambiguos_sao_rejeitados(bases):
    origem, destino, plano = bases
    plano["orcamentos_ids"] = [True]
    with pytest.raises(ValueError, match="inteiros positivos"):
        sync.preparar(origem, destino, plano)
    plano["orcamentos_ids"] = [4]
    plano["entidades"]["clientes"]["11"] = {"destino_id": 20}
    with pytest.raises(ValueError, match="não é injetivo"):
        sync.preparar(origem, destino, plano)
