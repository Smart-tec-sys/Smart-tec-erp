"""Catálogos de fornecedores, modelos e importação - somente SQLite descartável."""
from copy import deepcopy
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.models.empresa import EmpresaDB
from app.models.fornecedor import FornecedorDB
from app.models.produto import ProdutoDB
from app.models.classificacao_tecnica_produto import ClassificacaoTecnicaProdutoDB
from app.models.cliente import ClienteDB
from app.models.orcamento import OrcamentoDB  # noqa: F401
from app.schemas.cliente_importacao import ImportacaoConfiguracao
from app.schemas.orcamento import OrcamentoInput
from app.services import cadastro_importacao_service as s, cliente_importacao_service as clientes
from app.services.catalogo_fornecedor import CHAVE_CATALOGOS, localizar_catalogo_fornecedor
from app.services.composicao_comercial import calcular_itens
from app.tenant.context import TenantContext

TENANT = TenantContext(empresa_id=1)
OUTRA = TenantContext(empresa_id=2)


@pytest.fixture
def banco():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[k] for k in (
        "empresas", "fornecedores", "produtos", "classificacoes_tecnicas_produtos", "clientes",
    )])
    with Session(engine) as db:
        db.add_all([
            EmpresaDB(id=1, nome="Empresa teste", slug="teste", configuracoes={"receitas_rolo_v1": {"existente": {"preservar": True}}}),
            EmpresaDB(id=2, nome="Outra", slug="outra", configuracoes={"nao_alterar": True}),
            FornecedorDB(id=1, empresa_id=1, nome="Revenda A", tipo="Jurídica", situacao="Ativo"),
            FornecedorDB(id=2, empresa_id=1, nome="Revenda B", tipo="Jurídica", situacao="Ativo"),
            FornecedorDB(id=3, empresa_id=2, nome="Fornecedor exclusivo outro tenant", tipo="Jurídica", situacao="Ativo"),
        ])
        db.commit()
        yield db
    engine.dispose()


def arquivo(entidade, linhas):
    workbook = load_workbook(BytesIO(s.gerar_modelo(entidade)))
    sheet = workbook.active
    for dados in linhas:
        sheet.append([dados.get(k) for k, _ in s.COLUNAS[entidade]])
    f = BytesIO()
    workbook.save(f)
    workbook.close()
    return f.getvalue()


def produto(nome="Rolô 3% Elegance", fornecedor="Revenda A", tabela="2026", sku="001", preco="85", **extras):
    return dict(nome=nome, fornecedor=fornecedor, tabela=tabela, codigo_fornecedor=sku,
                preco=preco, modalidade="Comprado sob medida", area_minima="1", unidade="M2",
                cores="BRANCO;CINZA", acionamento="Manual") | extras


def importar(db, entidade, rows):
    content = arquivo(entidade, rows)
    prev = s.previa(db, entidade, content, "modelo.xlsx", TENANT)
    result = s.confirmar(db, entidade, content, "modelo.xlsx", TENANT, prev["previa_hash"], True)
    return result


def test_modelo_clientes_reconhece_colunas_e_zeros(banco):
    content = arquivo("clientes", [{"nome": "Cliente Sintético", "tipo": "Física", "documento": "52998224725",
                                   "cep": "01234567", "telefone_celular": "11999999999"}])
    inspecao = clientes.inspecionar(content, "modelo.xlsx", ImportacaoConfiguracao(), TENANT)
    config = inspecao.configuracao_detectada
    assert {"nome", "documento", "cep"} <= config.mapeamento.keys()
    prev = clientes.previa(banco, content, "modelo.xlsx", config, TENANT)
    assert prev.inserir == 1
    assert prev.linhas[0].dados["cep"] == "01234567"


def test_fornecedores_preservam_existentes_e_empresa(banco):
    rows = [
        {"nome": "Revenda A", "tipo": "Jurídica", "email": "alterar@example.test"},
        {"nome": "Revenda C", "tipo": "Jurídica", "documento": "11222333000181", "cep": "01234567"},
        {"nome": "Duplicado", "tipo": "Jurídica", "documento": "11222333000181"},
    ]
    result = importar(banco, "fornecedores", rows)
    assert (result["inseridos"], result["ignorados"]) == (1, 2)
    assert banco.get(FornecedorDB, 1).email is None
    novo = banco.query(FornecedorDB).filter_by(nome="Revenda C").one()
    assert novo.empresa_id == 1 and novo.cep == "01234567"
    assert importar(banco, "fornecedores", rows)["inseridos"] == 0
    assert banco.query(FornecedorDB).filter_by(empresa_id=2).count() == 1


def test_fornecedor_tabela_codigo_e_calculo_de_venda(banco):
    rows = [produto(), produto("Rolô 3% Tradição", "Revenda B", preco="92"),
            produto("Rolô 3% Elegance 2027", tabela="2027", preco="100"),
            produto("Rolô 3% Nome repetido", preco="500")]
    # Uma tabela diferente recebe ID próprio; mesmo fornecedor+tabela+SKU não duplica.
    assert importar(banco, "produtos", rows)["inseridos"] == 3
    ps = banco.query(ProdutoDB).filter_by(empresa_id=1).order_by(ProdutoDB.id).all()
    assert len(ps) == 3 and len({p.id for p in ps}) == 3
    assert ps[0].codigo_fornecedor == "001"
    assert ps[0].nome == "Rolô 3% Elegance" and ps[1].nome == "Rolô 3% Tradição"
    ofertas = [localizar_catalogo_fornecedor(banco, 1, p.id) for p in ps]
    assert [(o["fornecedor_id"], o["tabela_id"], o["preco_bruto"]) for o in ofertas] == [
        (1, "2026", "85"), (2, "2026", "92"), (1, "2027", "100")]
    assert banco.get(EmpresaDB, 1).configuracoes["receitas_rolo_v1"] == {"existente": {"preservar": True}}
    assert banco.get(EmpresaDB, 2).configuracoes == {"nao_alterar": True}
    assert localizar_catalogo_fornecedor(banco, 2, ps[0].id) is None
    assert importar(banco, "produtos", rows)["inseridos"] == 0
    doc = SimpleNamespace(itens=[])
    receita = OrcamentoInput(cliente_id=1, perfil_comercial="VAREJO", itens=[
        dict(tipo_item="PRODUTO", produto_id=p.id, descricao=p.nome, modelo_tecnico="ROLO",
             unidade="M²", quantidade=1, largura=2, altura=1.5, cor="BRANCO", preco_unitario=999)
        for p in ps[:2]
    ])
    with patch("app.services.romana_teto_simulacao.simular_romana_teto_catalogo", side_effect=AssertionError("motor indevido")), \
         patch("app.services.romana_simulacao.simular_romana", side_effect=AssertionError("motor indevido")):
        calcular_itens(banco, doc, receita, 1, SimpleNamespace)
    assert [item.subtotal for item in doc.itens] == [Decimal("510.00"), Decimal("552.00")]
    assert all(item.dados_tecnicos["tipo_fornecimento"] == "FORNECEDOR_SOB_MEDIDA" for item in doc.itens)
    assert doc.itens[0].dados_tecnicos["fornecedor"]["tabela_id"] == "2026"


def test_pronto_proprio_e_estoque_sem_movimentacao(banco):
    rows = [produto("Pronto", sku="002", modalidade="Comprado pronto", unidade="UN", area_minima="", cores=""),
            dict(nome="Componente próprio", modalidade="Catálogo próprio", grupo_produto="COMPONENTES", unidade="UN", preco="1", codigo_interno="0009")]
    assert importar(banco, "produtos", rows)["inseridos"] == 2
    pronto, proprio = banco.query(ProdutoDB).order_by(ProdutoDB.id).all()
    assert pronto.estoque_atual == proprio.estoque_atual == 0
    assert localizar_catalogo_fornecedor(banco, 1, pronto.id)["modalidade"] == "FORNECEDOR_PRONTO"
    assert localizar_catalogo_fornecedor(banco, 1, proprio.id) is None
    assert proprio.codigo_interno == "0009"


@pytest.mark.parametrize("row", [
    produto(fornecedor="Fornecedor exclusivo outro tenant"),
    produto(area_minima=""),
    produto(preco="nan"),
    produto(unidade="UN"),
    produto(modalidade=""),
    produto(acionamento=""),
    produto(acionamento="automático"),
])
def test_erro_bloqueia_lote_inteiro(banco, row):
    content = arquivo("produtos", [produto(sku="valido"), row])
    prev = s.previa(banco, "produtos", content, "modelo.xlsx", TENANT)
    assert prev["erros"] == 1 and prev["inserir"] == 1
    with pytest.raises(ValueError, match="Corrija"):
        s.confirmar(banco, "produtos", content, "modelo.xlsx", TENANT, prev["previa_hash"], True)
    assert banco.query(ProdutoDB).count() == 0
    assert CHAVE_CATALOGOS not in banco.get(EmpresaDB, 1).configuracoes


def test_previa_desatualizada_e_tenant(banco):
    content = arquivo("produtos", [produto()])
    prev = s.previa(banco, "produtos", content, "modelo.xlsx", TENANT)
    with pytest.raises(ValueError, match="prévia mudou"):
        s.confirmar(banco, "produtos", content, "modelo.xlsx", OUTRA, prev["previa_hash"], True)
    importar(banco, "produtos", [produto()])
    with pytest.raises(ValueError, match="prévia mudou"):
        s.confirmar(banco, "produtos", content, "modelo.xlsx", TENANT, prev["previa_hash"], True)
    assert banco.query(ProdutoDB).count() == 1


def test_falha_no_lote_reverte_produto_e_catalogo(banco):
    content = arquivo("produtos", [produto(sku="1"), produto(sku="2")])
    preview = s.previa(banco, "produtos", content, "modelo.xlsx", TENANT)
    original = s._cadastrar_oferta
    def failure(catalogos, pid, oferta):
        original(catalogos, pid, oferta)
        if oferta["codigo_fornecedor"] == "2":
            raise RuntimeError("falha simulada")
    with patch.object(s, "_cadastrar_oferta", side_effect=failure), pytest.raises(RuntimeError):
        s.confirmar(banco, "produtos", content, "modelo.xlsx", TENANT, preview["previa_hash"], True)
    assert banco.query(ProdutoDB).count() == 0
    assert CHAVE_CATALOGOS not in banco.get(EmpresaDB, 1).configuracoes


def test_cadastro_manual_e_isolamento(banco):
    dados = s.ProdutoFornecedorInput(nome="Rolô Elegance", modalidade="FORNECEDOR_SOB_MEDIDA",
        fornecedor_id=1, tabela="Tabela A", codigo_fornecedor="00001", unidade="M2", acionamento="MANUAL", preco="85,00", area_minima="1")
    result = s.cadastrar_produto_fornecedor(banco, TENANT, dados)
    assert result["oferta_fornecedor"]["fornecedor_id"] == 1
    assert result["codigo_fornecedor"] == "00001"
    with pytest.raises(ValueError, match="já cadastrado"):
        s.cadastrar_produto_fornecedor(banco, TENANT, dados)
    with pytest.raises(ValueError, match="empresa atual"):
        s.cadastrar_produto_fornecedor(banco, OUTRA, dados)


def test_preserva_desconto_de_tabela_existente(banco):
    empresa = banco.get(EmpresaDB, 1)
    cfg = deepcopy(empresa.configuracoes)
    cfg[CHAVE_CATALOGOS] = {"1": {"condicao_padrao":"A_VISTA", "condicoes_pagamento":{"A_VISTA":[20]}, "tabelas":{}}}
    empresa.configuracoes = cfg
    banco.commit()
    importar(banco, "produtos", [produto(preco="100")])
    p = banco.query(ProdutoDB).one()
    assert p.valor_custo == 80
    o = localizar_catalogo_fornecedor(banco, 1, p.id)
    assert o["descontos"] == [20] and o["custo_liquido"] == "80.0"


def test_oferta_indisponivel_nao_destrava_motor_nem_destrói_listagem(banco):
    from app.services.catalogo_fornecedor import enriquecer_catalogo_fornecedores, OfertaFornecedorIndisponivel
    importar(banco, "produtos", [produto()])
    p = banco.query(ProdutoDB).one()
    banco.get(FornecedorDB, 1).situacao = "Inativo"
    banco.commit()
    with pytest.raises(OfertaFornecedorIndisponivel):
        localizar_catalogo_fornecedor(banco, 1, p.id)
    r = enriquecer_catalogo_fornecedores(banco, 1, [p])[0]
    assert r["oferta_fornecedor_indisponivel"] and not r["rolo_liberado_comercial"]


def test_producao_nao_calcula_itens_comprados():
    from app.services import producao_service as p
    comprado = SimpleNamespace(tipo_item="PRODUTO", dados_tecnicos={"tipo_fornecimento":"FORNECEDOR_PRONTO"})
    proprio = SimpleNamespace(tipo_item="PRODUTO", dados_tecnicos={})
    assert p._produto_comprado(comprado) and not p._produto_comprado(proprio)
    with pytest.raises(ValueError, match="não há fabricação"):
        p._exigir_item_fabricavel(SimpleNamespace(itens=[comprado]))
    p._exigir_item_fabricavel(SimpleNamespace(itens=[comprado, proprio]))
    r, erros = p._calcular(None, vars(comprado), "VAREJO", 1)
    assert not r and "não possui fabricação" in erros[0]


def test_rotas_modelo_e_importacao_registradas():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routes.produto import router as produtos
    from app.routes.fornecedor import router as fornecedores
    from app.routes.cliente_importacao import router as clientes
    from app.tenant.dependencies import get_current_tenant
    api = FastAPI()
    api.include_router(produtos, prefix="/produtos")
    api.include_router(fornecedores, prefix="/fornecedores")
    api.include_router(clientes, prefix="/clientes")
    api.dependency_overrides[get_current_tenant] = lambda: TENANT
    with TestClient(api) as client:
        for entity in ("produtos", "fornecedores", "clientes"):
            response = client.get(f"/{entity}/importacao/modelo")
            assert response.status_code == 200
            assert response.content.startswith(b"PK")
            assert entity in response.headers["content-disposition"]
    paths = api.openapi()["paths"]
    assert "post" in paths["/produtos/fornecedor"]
    assert "put" in paths["/produtos/{produto_id}/oferta-fornecedor"]
    for ent in ("produtos", "fornecedores", "clientes"):
        assert "post" in paths[f"/{ent}/importacao/previa"]
        assert "post" in paths[f"/{ent}/importacao/confirmar"]


from test_produto_catalogo_edicao import catalogo  # noqa: E402,F401


def test_edicao_de_oferta_preserva_identidade_e_historico(catalogo):
    from app.models.produto_historico import ProdutoHistoricoAlteracaoDB
    db, _, _, _ = catalogo
    # fixture includes user 7 affiliated to tenant 1.
    tenant = TenantContext(empresa_id=1, user_id=7)
    novo = s.cadastrar_produto_fornecedor(db, tenant, s.ProdutoFornecedorInput(
        nome="Rolô Fornecedor teste", modalidade="FORNECEDOR_PRONTO", fornecedor_id=1, tabela="V1",
        codigo_fornecedor="SKU-TESTE", unidade="UN", preco="100", acionamento="MANUAL"))
    original = deepcopy(novo["oferta_fornecedor"])
    editado = s.atualizar_produto_fornecedor(db, tenant, novo["id"], s.ProdutoFornecedorUpdate(
        nome="Rolô comprado atualizado", preco="120", situacao="Ativo"))
    assert editado["oferta_fornecedor"]["preco_bruto"] == "120"
    assert editado["oferta_fornecedor"]["tabela_id"] == original["tabela_id"]
    assert editado["oferta_fornecedor"]["fornecedor_id"] == original["fornecedor_id"]
    historico = db.query(ProdutoHistoricoAlteracaoDB).filter_by(produto_id=novo["id"]).one()
    assert historico.alteracoes["oferta_fornecedor"]["antes"]["preco_bruto"] == "100"


def test_area_minima_zero_explicitamente_sem_minimo(banco):
    from app.services.catalogo_fornecedor import calcular_produto_fornecedor
    importar(banco, "produtos", [produto(area_minima="0")])
    p = banco.query(ProdutoDB).one()
    oferta = localizar_catalogo_fornecedor(banco, 1, p.id)
    resultado = calcular_produto_fornecedor(oferta, [], ".5", ".5", 1, 2)
    assert resultado["base_faturavel"] == Decimal(".25")
    assert resultado["subtotal"] == Decimal("42.50")


def test_versoes_manual_motorizada_mesmo_sku_precos_e_documento(banco):
    rows = [produto(nome="Rolô Screen", preco="85"),
            produto(nome="Rolô Screen", preco="180", acionamento="Motorizada"),
            produto(nome="Rolô Screen", preco="92", fornecedor="Revenda B")]
    assert importar(banco, "produtos", rows)["inseridos"] == 3
    assert importar(banco, "produtos", rows)["inseridos"] == 0
    ps = banco.query(ProdutoDB).order_by(ProdutoDB.id).all()
    ofertas = [localizar_catalogo_fornecedor(banco, 1, p.id) for p in ps]
    assert [o["acionamento"] for o in ofertas] == ["MANUAL", "MOTORIZADA", "MANUAL"]
    data = OrcamentoInput(cliente_id=1, perfil_comercial="VAREJO", itens=[
        dict(tipo_item="PRODUTO", produto_id=p.id, descricao="Rolô Screen", modelo_tecnico="ROLO",
             unidade="M²", quantidade=2, largura=1, altura=2, cor="BRANCO", preco_unitario=1)
        for p in ps])
    doc = SimpleNamespace(itens=[])
    with patch("app.services.rolo_simulacao.simular_rolo", side_effect=AssertionError("motor industrial indevido")):
        calcular_itens(banco, doc, data, 1, SimpleNamespace)
    assert [i.subtotal for i in doc.itens] == [Decimal("680.00"), Decimal("1440.00"), Decimal("736.00")]
    assert [i.acionamento for i in doc.itens] == ["manual", "motorizado", "manual"]
    assert [i.descricao for i in doc.itens] == ["Rolô Screen — Manual", "Rolô Screen — Motorizada", "Rolô Screen — Manual"]
    assert doc.itens[1].dados_tecnicos["fornecedor"]["acionamento"] == "MOTORIZADA"
    assert "rolo" not in doc.itens[1].dados_tecnicos

    data.itens[1].acionamento = "manual"
    with pytest.raises(ValueError, match="Acionamento diverge"):
        calcular_itens(banco, SimpleNamespace(itens=[]), data, 1, SimpleNamespace)
    data.itens[1].acionamento = "motorizado"
    data.itens[1].dados_tecnicos = {"rolo": {"motor_produto_id": 355}}
    with pytest.raises(ValueError, match="não aceita componentes"):
        calcular_itens(banco, SimpleNamespace(itens=[]), data, 1, SimpleNamespace)


def test_versao_legada_sem_acionamento_nao_inferida(banco):
    importar(banco, "produtos", [produto()])
    p = banco.query(ProdutoDB).one()
    empresa = banco.get(EmpresaDB, 1)
    config = deepcopy(empresa.configuracoes)
    del config[CHAVE_CATALOGOS]["1"]["tabelas"]["2026"]["produtos"][str(p.id)]["acionamento"]
    empresa.configuracoes = config
    banco.commit()
    assert localizar_catalogo_fornecedor(banco, 1, p.id)["acionamento"] is None
    prev = s.previa(banco, "produtos", arquivo("produtos", [produto(acionamento="Motorizada")]), "modelo.xlsx", TENANT)
    assert prev["erros"] == 1 and "Classifique" in prev["linhas"][0]["motivo"]


def test_acionamento_identidade_imutavel_edicao(catalogo):
    db, _, _, _ = catalogo
    tenant = TenantContext(empresa_id=1, user_id=7)
    novo = s.cadastrar_produto_fornecedor(db, tenant, s.ProdutoFornecedorInput(
        nome="Rolô fornecedor", modalidade="FORNECEDOR_PRONTO", fornecedor_id=1, tabela="V1",
        codigo_fornecedor="DRIVE", unidade="UN", preco="100", acionamento="MANUAL"))
    with pytest.raises(ValueError, match="faz parte da identidade"):
        s.atualizar_produto_fornecedor(db, tenant, novo["id"], s.ProdutoFornecedorUpdate(
            nome="Rolô fornecedor", preco="120", acionamento="MOTORIZADA"))
    cfg = deepcopy(db.get(EmpresaDB,1).configuracoes)
    del cfg[CHAVE_CATALOGOS]["1"]["tabelas"]["V1"]["produtos"][str(novo["id"])]["acionamento"]
    db.get(EmpresaDB,1).configuracoes=cfg
    db.commit()
    editado=s.atualizar_produto_fornecedor(db, tenant, novo["id"], s.ProdutoFornecedorUpdate(
        nome="Rolô fornecedor", preco="120", acionamento="MOTORIZADA"))
    assert editado["oferta_fornecedor"]["acionamento"] == "MOTORIZADA"


def test_produto_sem_acionamento_aplicavel(banco):
    importar(banco, "produtos", [produto(nome="Suporte pronto", unidade="UN", modalidade="Comprado pronto",
                                        area_minima="", acionamento="Não se aplica")])
    p=banco.query(ProdutoDB).one()
    assert localizar_catalogo_fornecedor(banco,1,p.id)["acionamento"] == "NAO_SE_APLICA"
