from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
from sqlalchemy import inspect, text

from test_preparacao_sincronizacao_comercial import bases


spec = spec_from_file_location(
    "migrar_v1", Path(__file__).resolve().parents[1] / "scripts" / "migrar_comercial_v1.py"
)
migracao = module_from_spec(spec)
spec.loader.exec_module(migracao)


def _plano(plano):
    return {**deepcopy(plano), "origem_identificador": "base-sintetica-01"}


def test_dry_run_faz_inserts_e_rollback_integral(bases):
    origem, destino, plano = bases
    resultado = migracao.executar(origem.engine, destino.engine, _plano(plano))
    assert resultado["rollback"] and not resultado["aplicado"]
    assert resultado["dry_run"]["resultado"] == {"criados": 8, "verificados": 0}
    with destino.engine.connect() as verificacao:
        assert verificacao.execute(text("select count(*) from orcamentos")).scalar_one() == 0
        assert verificacao.execute(text("select count(*) from financeiro_baixas")).scalar_one() == 0
        assert not inspect(verificacao).has_table("sincronizacao_comercial_v1")


def test_aplicacao_preserva_snapshots_vinculos_e_repeticao(bases):
    origem, destino, plano = bases
    plano = _plano(plano)
    resultado = migracao.executar(origem.engine, destino.engine, plano, aplicar=True)
    assert resultado["dry_run"]["resultado"]["criados"] == 8
    assert resultado["aplicacao"]["resultado"]["criados"] == 8
    repeticao = migracao.executar(origem.engine, destino.engine, plano, aplicar=True)
    assert repeticao["aplicacao"]["resultado"] == {"criados": 0, "verificados": 8}
    with destino.engine.connect() as c:
        assert c.execute(text("select count(*) from orcamentos")).scalar_one() == 1
        assert c.execute(text("select count(*) from pedidos")).scalar_one() == 1
        assert c.execute(text("select count(*) from sincronizacao_comercial_v1")).scalar_one() == 8
        row = c.execute(text("""
            select o.empresa_id, o.numero, o.cliente_id, o.total_final, o.observacao,
                   i.largura, i.altura, i.total, p.orcamento_id, f.valor, b.valor
              from orcamentos o join orcamentos_itens i on i.orcamento_id=o.id
              join pedidos p on p.orcamento_id=o.id join financeiro f on f.pedido_id=p.id
              join financeiro_baixas b on b.financeiro_id=f.id
        """)).one()
        assert tuple(row) == (2, "1010", 20, 123.45, "histórico", .93, 2.47, 123.45, 1, 123.45, 20.25)


def test_colisao_bloqueia_sem_gravacao_e_numero_explicito_permite(bases):
    origem, destino, plano = bases
    destino.execute(text("insert into orcamentos values (44, 2, '1010', null, 999, 'outro')"))
    destino.commit()
    plano = _plano(plano)
    with pytest.raises(ValueError, match="número 1010 já existe"):
        migracao.executar(origem.engine, destino.engine, plano, aplicar=True)
    plano["numeros"] = {"orcamentos": {"4": "LOCAL-1010"}}
    assert migracao.executar(origem.engine, destino.engine, plano, aplicar=True)["aplicado"]
    with destino.engine.connect() as c:
        assert c.execute(text("select total_final from orcamentos where id=44")).scalar_one() == 999
        assert c.execute(text("select count(*) from orcamentos")).scalar_one() == 2


def test_falha_apos_insercao_causa_rollback(bases):
    origem, destino, plano = bases
    destino.execute(text("""
        create trigger recusar_parcela before insert on pedido_parcelas
        begin select raise(abort, 'falha sintetica'); end
    """))
    destino.commit()
    with pytest.raises(Exception, match="falha sintetica"):
        migracao.executar(origem.engine, destino.engine, _plano(plano), aplicar=True)
    with destino.engine.connect() as c:
        assert c.execute(text("select count(*) from orcamentos")).scalar_one() == 0
        assert not inspect(c).has_table("sincronizacao_comercial_v1")


def test_falha_na_fase_real_apos_dry_run_tambem_reverte(bases, monkeypatch):
    origem, destino, plano = bases
    executar_fase = migracao._migrar
    chamadas = 0

    def falhar_na_segunda(origem_conn, destino_conn, dados):
        nonlocal chamadas
        chamadas += 1
        resultado = executar_fase(origem_conn, destino_conn, dados)
        if chamadas == 2:
            raise RuntimeError("falha na fase de commit")
        return resultado

    monkeypatch.setattr(migracao, "_migrar", falhar_na_segunda)
    with pytest.raises(RuntimeError, match="fase de commit"):
        migracao.executar(origem.engine, destino.engine, _plano(plano), aplicar=True)
    assert chamadas == 2
    with destino.engine.connect() as c:
        assert c.execute(text("select count(*) from orcamentos")).scalar_one() == 0
        assert not inspect(c).has_table("sincronizacao_comercial_v1")


def test_mudanca_entre_dry_run_e_commit_reverte(bases, monkeypatch):
    origem, destino, plano = bases
    executar_fase = migracao._migrar
    chamadas = 0

    def alterar_antes_da_segunda(origem_conn, destino_conn, dados):
        nonlocal chamadas
        chamadas += 1
        if chamadas == 2:
            with origem.engine.begin() as outra:
                outra.execute(text("update orcamentos set total_final=140 where id=4"))
        return executar_fase(origem_conn, destino_conn, dados)

    monkeypatch.setattr(migracao, "_migrar", alterar_antes_da_segunda)
    with pytest.raises(ValueError, match="mudou depois do dry-run"):
        migracao.executar(origem.engine, destino.engine, _plano(plano), aplicar=True)
    with destino.engine.connect() as c:
        assert c.execute(text("select count(*) from orcamentos")).scalar_one() == 0


def test_tenant_incorreto_avulsa_e_alteracao_de_registro_sao_bloqueados(bases):
    origem, destino, plano = bases
    plano = _plano(plano)
    plano["vendas_avulsas_ids"] = [13]
    with pytest.raises(ValueError, match="fora do escopo"):
        migracao.executar(origem.engine, destino.engine, plano)
    plano.pop("vendas_avulsas_ids")
    migracao.executar(origem.engine, destino.engine, plano, aplicar=True)
    with destino.engine.begin() as c:
        c.execute(text("update orcamentos set total_final=1 where numero='1010'"))
    with pytest.raises(ValueError, match="alterado"):
        migracao.executar(origem.engine, destino.engine, plano, aplicar=True)


def test_vinculo_removido_depois_da_migracao_exige_revisao(bases):
    origem, destino, plano = bases
    plano = _plano(plano)
    migracao.executar(origem.engine, destino.engine, plano, aplicar=True)
    with origem.engine.begin() as c:
        c.execute(text("delete from financeiro_baixas where id=17"))
    with pytest.raises(ValueError, match="composicao de registros"):
        migracao.executar(origem.engine, destino.engine, plano, aplicar=True)


def test_referencia_tecnica_requer_mapeamento_e_preserva_demais_dados(bases):
    origem, destino, plano = bases
    plano = _plano(plano)
    for engine in (origem.engine, destino.engine):
        with engine.begin() as c:
            c.execute(text("alter table orcamentos_itens add column dados_tecnicos JSON"))
            c.execute(text("create table produtos (id integer primary key, empresa_id integer, nome text)"))
    with origem.engine.begin() as c:
        c.execute(text("insert into produtos values (31, 1, 'Produto origem')"))
        c.execute(text("update orcamentos_itens set dados_tecnicos=:dados where id=8"),
                  {"dados": '{"motor_produto_id":31,"largura":0.93}'})
    with destino.engine.begin() as c:
        c.execute(text("insert into produtos values (41, 2, 'Produto destino')"))
    with pytest.raises(ValueError, match="sem mapeamento aprovado"):
        migracao.executar(origem.engine, destino.engine, plano, aplicar=True)
    with origem.engine.connect() as a, destino.engine.connect() as b:
        produto_a = dict(a.execute(text("select * from produtos")).mappings().one())
        produto_b = dict(b.execute(text("select * from produtos")).mappings().one())
    plano["entidades"]["produtos"] = {"31": {
        "destino_id": 41,
        "origem_sha256": migracao.preparador._hash(produto_a),
        "destino_sha256": migracao.preparador._hash(produto_b),
    }}
    migracao.executar(origem.engine, destino.engine, plano, aplicar=True)
    with destino.engine.connect() as c:
        import json
        tecnico = json.loads(c.execute(text("select dados_tecnicos from orcamentos_itens")).scalar_one())
        assert tecnico == {"motor_produto_id": 41, "largura": 0.93}


def test_dependencia_externa_impede_migracao(bases):
    origem, destino, plano = bases
    with origem.engine.begin() as c:
        c.execute(text("create table dependencia_extra (id integer primary key, pedido_id integer references pedidos(id))"))
        c.execute(text("insert into dependencia_extra values (1,12)"))
    with pytest.raises(ValueError, match="Dependencia externa nao coberta"):
        migracao.executar(origem.engine, destino.engine, _plano(plano), aplicar=True)
    with destino.engine.connect() as c:
        assert c.execute(text("select count(*) from orcamentos")).scalar_one() == 0


def test_mapeamento_de_cliente_de_outra_empresa_nao_e_aceito(bases):
    origem, destino, plano = bases
    with destino.engine.begin() as c:
        c.execute(text("update clientes set empresa_id=3 where id=20"))
    with pytest.raises(ValueError, match="fora da empresa"):
        migracao.executar(origem.engine, destino.engine, _plano(plano), aplicar=True)
    with destino.engine.connect() as c:
        assert c.execute(text("select count(*) from orcamentos")).scalar_one() == 0
