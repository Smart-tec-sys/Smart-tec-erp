"""Fiscal consultivo universal: apenas SQLite em memória, sem emissão."""
from copy import deepcopy
from decimal import Decimal
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models.cliente import ClienteDB
from app.models.empresa import EmpresaDB
from app.models.funcionario import FuncionarioDB  # noqa: F401
from app.models.fiscal_produto import FiscalProdutoDB
from app.models.pedido import PedidoDB, PedidoItemDB
from app.models.produto import ProdutoDB
from app.models.servico import ServicoDB
from app.routes.fiscal import router
from app.services import fiscal_service
from app.services.fiscal_adapters import IntegracaoFiscalIndisponivel, obter_adaptador
from app.tenant.context import LEGACY_UNSCOPED, TenantContext
from app.tenant.dependencies import get_current_tenant
from app.models.financeiro_cadastros import FormaPagamentoDB  # noqa: F401


@compiles(JSONB, "sqlite")
def _sqlite_jsonb(tipo, compiler, **kwargs):
    return "JSON"


@pytest.fixture
def fiscal():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    nomes = ("empresas", "clientes", "funcionarios", "produtos", "orcamentos", "orcamentos_itens",
             "parceiros_comerciais", "representantes", "servicos", "pedidos", "pedidos_itens")
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[n] for n in nomes])
    with Session(engine) as db:
        db.add_all([
            EmpresaDB(id=1, nome="Comércio Teste", slug="comercio", documento="11222333000181",
                      configuracoes={"segredo_interno": "NAO_EXIBIR"}),
            EmpresaDB(id=2, nome="Serviços Teste", slug="servicos", configuracoes={}),
            ClienteDB(id=1, empresa_id=1, nome="Cliente Local", tipo="Jurídica", documento="11222333000181"),
            ClienteDB(id=2, empresa_id=2, nome="NAO_EXIBIR_CLIENTE_ALHEIO", tipo="Física"),
            ProdutoDB(id=1, empresa_id=1, nome="Mercadoria genérica", unidade="UN", ncm=None),
            ProdutoDB(id=2, empresa_id=2, nome="Produto Alheio", unidade="UN", ncm="99999999"),
            ServicoDB(id=1, empresa_id=1, codigo="S1", descricao="Serviço genérico",
                      categoria="Manutenção", unidade="HORA", custo=10, preco_venda=50),
        ])
        db.flush()
        venda = PedidoDB(id=1, empresa_id=1, numero="TESTE-1", cliente_id=1, status="ABERTO",
                         total=150, desconto=10, total_final=140, perfil_comercial="VAREJO")
        venda.itens = [
            PedidoItemDB(id=1, empresa_id=1, tipo_item="PRODUTO", produto_id=1,
                         descricao="Descrição congelada da venda", unidade="UN", quantidade=1,
                         preco_unitario=100, desconto=10, subtotal=90),
            PedidoItemDB(id=2, empresa_id=1, tipo_item="SERVICO", servico_id=1,
                         descricao="Serviço negociado", unidade="HORA", quantidade=1,
                         preco_unitario=50, desconto=0, subtotal=50),
        ]
        db.add(venda)
        db.commit()
        api = FastAPI()
        api.include_router(router, prefix="/fiscal")
        tenant = TenantContext(empresa_id=1, user_id=1)
        api.dependency_overrides[get_db] = lambda: db
        api.dependency_overrides[get_current_tenant] = lambda: tenant
        with TestClient(api) as client:
            yield db, venda, tenant, api, client
    engine.dispose()


def preparar(fiscal, tipo="NFE"):
    return fiscal[-1].get(f"/fiscal/vendas/1/preparacao?tipo_documento={tipo}")


def codigos(data):
    return {p["codigo"] for p in data["pendencias"]}


@pytest.mark.parametrize("tipo,modelo,selecionados,fora,total", [
    ("NFE", "55", [1], [2], "90.00"),
    ("NFCE", "65", [1], [2], "90.00"),
    ("NFSE", None, [2], [1], "50.00"),
])
def test_separacao_modalidade_preserva_comercial(fiscal, tipo, modelo, selecionados, fora, total):
    data = preparar(fiscal, tipo).json()
    assert data["status"] == "PREPARACAO_CONSULTIVA"
    assert not data["persistido"] and not data["autorizado"] and not data["apto_transmissao"]
    assert data["numero_reservado"] is None
    assert data["modelo"] == modelo
    assert [i["item_id"] for i in data["itens"]] == selecionados
    assert data["itens_fora_escopo"] == fora
    assert Decimal(data["total_comercial_itens_selecionados"]) == Decimal(total)
    assert Decimal(data["total_comercial_venda"]) == Decimal("140")
    assert "ITENS_FORA_ESCOPO" in codigos(data)
    assert "INTEGRACAO_INDISPONIVEL" in codigos(data)
    assert "REVISAO_FISCAL_COMPLETA" in codigos(data)
    assert ("MODALIDADE_ESTRUTURAL" in codigos(data)) == (tipo != "NFE")


def test_ncm_nao_inventado_e_preco_descricao_negociados(fiscal):
    db, _, _, _, _ = fiscal
    produto = db.get(ProdutoDB, 1)
    produto.nome = "Novo nome do catálogo"
    produto.valor_venda = 900
    db.commit()
    data = preparar(fiscal).json()
    item = data["itens"][0]
    assert item["descricao"] == "Descrição congelada da venda"
    assert Decimal(item["preco_unitario"]) == 100
    assert Decimal(item["desconto"]) == 10
    assert item["ncm"] is None
    assert "NCM_AUSENTE_OU_INVALIDO" in codigos(data)
    assert "TRIBUTACAO_ITEM_PENDENTE" in codigos(data)


@pytest.mark.parametrize("origem_fiscal,origem_antiga,esperada", [
    ("3", "1", "3"),
    ("0", "1", "0"),
    ("0", None, "0"),
    (None, "2", "2"),
    ("", "2", "2"),
])
def test_origem_efetiva_do_produto(fiscal, origem_fiscal, origem_antiga, esperada):
    db, _, _, _, _ = fiscal
    FiscalProdutoDB.__table__.create(db.bind)
    db.get(ProdutoDB, 1).origem = origem_antiga
    db.add(FiscalProdutoDB(empresa_id=1, produto_id=1, origem_mercadoria=origem_fiscal))
    db.commit()

    resposta = preparar(fiscal)
    assert resposta.status_code == 200, resposta.text
    dados = resposta.json()
    assert dados["itens"][0]["origem"] == esperada
    assert "ORIGEM_MERCADORIA" not in codigos(dados)


def test_origem_antiga_usada_sem_cadastro_fiscal(fiscal):
    db, _, _, _, _ = fiscal
    FiscalProdutoDB.__table__.create(db.bind)
    db.get(ProdutoDB, 1).origem = "0"
    db.commit()

    dados = preparar(fiscal).json()
    assert dados["itens"][0]["origem"] == "0"
    assert "ORIGEM_MERCADORIA" not in codigos(dados)


def test_origem_fiscal_invalida_nao_e_mascarada_pelo_cadastro_antigo(fiscal):
    db, _, _, _, _ = fiscal
    FiscalProdutoDB.__table__.create(db.bind)
    db.get(ProdutoDB, 1).origem = "1"
    db.add(FiscalProdutoDB(empresa_id=1, produto_id=1, origem_mercadoria="9"))
    db.commit()

    resposta = preparar(fiscal)
    assert resposta.status_code == 409
    assert "origem_mercadoria" in resposta.json()["detail"]


def test_perfil_central_complementa_fiscal_consultivo_sem_substituir_configuracao(fiscal):
    db, _, _, _, _ = fiscal
    empresa = db.get(EmpresaDB, 1)
    empresa.configuracoes = {
        "perfil_publico": {"cnae_principal": "4751201", "estado": "SP", "cidade": "Cidade central",
                           "cep": "01001-000", "logradouro": "Rua", "numero": "10", "bairro": "Centro"},
        "fiscal_v1": {"endereco": {"cidade": "Cidade fiscal", "codigo_municipio": "3550308"}},
    }
    db.commit()
    cfg = fiscal_service._configuracao(empresa)
    assert cfg.cnaes == ["4751201"]
    assert cfg.endereco.cidade == "Cidade fiscal" and cfg.endereco.cep == "01001000"
    data = preparar(fiscal).json()
    assert "CNAE" not in codigos(data)
    assert "ENDERECO_EMITENTE" not in codigos(data)
    assert empresa.configuracoes["fiscal_v1"] == {"endereco": {"cidade": "Cidade fiscal", "codigo_municipio": "3550308"}}


def test_repeticao_deterministica_sem_writes_nem_http(fiscal):
    db, _, _, _, _ = fiscal
    consultas = []

    def sql(_conn, _cursor, statement, *_):
        consultas.append(statement.lstrip().split()[0].upper())

    with patch.object(db, "commit", side_effect=AssertionError("commit proibido")), \
         patch.object(db, "flush", side_effect=AssertionError("flush proibido")), \
         patch("urllib.request.urlopen", side_effect=AssertionError("rede proibida")):
        event.listen(db.bind, "before_cursor_execute", sql)
        try:
            a, b = preparar(fiscal).json(), preparar(fiscal).json()
        finally:
            event.remove(db.bind, "before_cursor_execute", sql)
    assert a == b
    assert len(a["referencia_preparacao"]) == 64
    assert set(consultas) == {"SELECT"}
    assert "NAO_EXIBIR" not in str(a)


def test_snapshot_sem_rateio_permanece_compativel_com_formato_legado(fiscal):
    db, _, tenant, _, _ = fiscal
    atual = fiscal_service.preparar_venda(db, 1, "NFE", tenant).model_dump(mode="json")
    legado = deepcopy(atual)
    legado.pop("composicao_fiscal", None)
    legado.pop("total_fiscal_nfe", None)
    for item in legado["itens"]:
        for campo in ("preco_unitario_fiscal", "valor_bruto_fiscal", "subtotal_fiscal", "rateio_fiscal"):
            item.pop(campo, None)
    for item in legado["itens_fora_escopo_detalhes"]:
        item.pop("incorporado_em_nfe", None)

    assert fiscal_service.preparacao_equivale_ao_snapshot(atual, legado)
    legado["itens"][0]["preco_unitario"] = "101.0000"
    assert not fiscal_service.preparacao_equivale_ao_snapshot(atual, legado)


def test_hash_muda_com_dados_sem_reservar_numero(fiscal):
    db, venda, _, _, _ = fiscal
    antes = preparar(fiscal).json()["referencia_preparacao"]
    venda.itens[0].subtotal = 80
    db.commit()
    assert preparar(fiscal).json()["referencia_preparacao"] != antes


@pytest.mark.parametrize("tenant,status", [
    (TenantContext(empresa_id=2, user_id=1), 404),
    (TenantContext(empresa_id=1), 403),
    (LEGACY_UNSCOPED, 403),
])
def test_isolamento_identidade_empresa(fiscal, tenant, status):
    _, _, _, api, _ = fiscal
    api.dependency_overrides[get_current_tenant] = lambda: tenant
    assert preparar(fiscal).status_code == status


def test_cliente_alheio_nao_vaza(fiscal):
    db, venda, _, _, _ = fiscal
    venda.cliente_id = 2
    db.commit()
    data = preparar(fiscal).json()
    assert "DESTINATARIO_INDISPONIVEL" in codigos(data)
    assert "NAO_EXIBIR_CLIENTE_ALHEIO" not in str(data)


def test_produto_alheio_nao_vaza_ncm(fiscal):
    db, venda, _, _, _ = fiscal
    venda.itens[0].produto_id = 2
    db.commit()
    data = preparar(fiscal).json()
    assert "CADASTRO_ITEM_INDISPONIVEL" in codigos(data)
    assert data["itens"][0]["ncm"] is None
    assert "99999999" not in str(data)


def test_item_de_outra_empresa_bloqueado(fiscal):
    db, venda, _, _, _ = fiscal
    venda.itens[0].empresa_id = 2
    db.commit()
    assert preparar(fiscal).status_code == 403


def test_servico_alheio_nao_aceito(fiscal):
    db, _, _, _, _ = fiscal
    db.get(ServicoDB, 1).empresa_id = 2
    db.commit()
    assert "CADASTRO_ITEM_INDISPONIVEL" in codigos(preparar(fiscal, "NFSE").json())


def test_revenda_nao_presume_tomador(fiscal):
    db, venda, _, _, _ = fiscal
    venda.cliente_id = None
    venda.parceiro_id = 999
    db.commit()
    assert "DESTINATARIO_REQUER_ESCOLHA" in codigos(preparar(fiscal).json())


@pytest.mark.parametrize("situacao", ["CANCELADO", "DESCONHECIDO"])
def test_venda_inelegivel_bloqueada_com_pendencia(fiscal, situacao):
    db, venda, _, _, _ = fiscal
    venda.status = situacao
    db.commit()
    assert "SITUACAO_VENDA" in codigos(preparar(fiscal).json())


def test_item_livre_e_tipo_desconhecido_sem_conversao_silenciosa(fiscal):
    db, venda, _, _, _ = fiscal
    venda.itens[0].produto_id = None
    venda.itens[1].tipo_item = "DESCONHECIDO"
    db.commit()
    data = preparar(fiscal).json()
    assert {"TIPO_ITEM_INVALIDO", "CADASTRO_FISCAL_ITEM"} <= codigos(data)
    assert "SEM_ITENS_COMPATIVEIS" in codigos(preparar(fiscal, "NFSE").json())


def test_configuracao_ausente_e_segredos_nao_expostos(fiscal):
    client = fiscal[-1]
    data = client.get("/fiscal/configuracao").json()
    assert data == {
        "empresa_id": 1, "somente_consulta": True, "regime_informado": False,
        "certificado_referenciado": False, "documentos_configurados": [],
        "transmissao_disponivel": False,
    }


@pytest.mark.parametrize("config", [
    None, {"documentos": {"OUTRO": {}}}, {"senha": "NAO_EXIBIR"},
    {"documentos": {"NFE": {"proximo_numero": -1}}},
    {"endereco": {"uf": "ZZZ"}}, {"documentos": {"NFE": {"ambiente": "errado"}}},
])
def test_configuracao_invalida_falha_explicita_sem_expor_input(fiscal, config):
    db, _, _, _, client = fiscal
    db.get(EmpresaDB, 1).configuracoes = {"fiscal_v1": config}
    db.commit()
    for resposta in [preparar(fiscal), client.get("/fiscal/configuracao")]:
        assert resposta.status_code == 409
        assert "NAO_EXIBIR" not in resposta.text
        assert "inválida" in resposta.json()["detail"]


@pytest.mark.parametrize("tipo", ["NFE", "NFSE", "NFCE"])
def test_configuracao_por_empresa_nao_habilita_emissao(fiscal, tipo):
    db, _, _, _, client = fiscal
    cfg = {
        "regime_tributario": "REGIME_NORMAL", "inscricao_estadual": "TESTE",
        "indicador_ie": "CONTRIBUINTE", "inscricao_municipal": "TESTE",
        "cnaes": ["0000000"], "certificado_referencia": "cofre/teste",
        "endereco": {"logradouro": "Rua Teste", "numero": "1", "bairro": "Teste",
                     "cidade": "Teste", "uf": "SP", "cep": "00000000", "codigo_municipio": "0000000"},
        "documentos": {tipo: {"ambiente": "PRODUCAO", "serie": "1", "proximo_numero": 1,
                               "natureza_operacao": "Operação de teste", "provedor": "teste"}},
    }
    db.get(EmpresaDB, 1).configuracoes = {"fiscal_v1": deepcopy(cfg)}
    db.commit()
    data = preparar(fiscal, tipo).json()
    assert data["ambiente_configurado"] == "PRODUCAO"
    assert "PRODUCAO_BLOQUEADA" in codigos(data)
    assert not data["apto_transmissao"]
    assert "cofre/teste" not in str(data)
    assert client.get("/fiscal/configuracao").json()["certificado_referenciado"]
    assert db.get(EmpresaDB, 1).configuracoes["fiscal_v1"] == cfg


def test_nao_ha_endpoints_de_gravacao_ou_transmissao(fiscal):
    client = fiscal[-1]
    assert client.post("/fiscal/vendas/1/preparacao", json={}).status_code == 422
    for caminho in ["/transmitir", "/autorizar", "/numeracao", "/importar"]:
        assert client.post("/fiscal" + caminho, json={}).status_code == 404
    assert client.get("/fiscal/vendas/0/preparacao").status_code == 422
    assert client.get("/fiscal/vendas/1/preparacao?tipo_documento=OUTRO").status_code == 422
    assert client.get("/fiscal/vendas/999/preparacao").status_code == 404


@pytest.mark.parametrize("tipo", ["NFE", "NFSE", "NFCE"])
def test_adaptador_sem_provedor_operacional_falha_fechado(tipo):
    with pytest.raises(IntegracaoFiscalIndisponivel, match="não implantada"):
        obter_adaptador(tipo, "qualquer")


def test_valor_ausente_nao_virou_zero(fiscal):
    db, venda, _, _, _ = fiscal
    venda.total_final = None
    db.commit()
    # O default do modelo SQL pode preencher valores; simular legado realmente nulo.
    db.execute(text("update pedidos set total_final = null where id = 1"))
    db.commit()
    data = preparar(fiscal).json()
    assert data["total_comercial_venda"] is None
    assert "VALOR_COMERCIAL_INVALIDO" in codigos(data)


def test_desconto_geral_nao_rateado_silenciosamente(fiscal):
    db, venda, _, _, _ = fiscal
    venda.itens.pop()
    venda.total_final = 80
    db.commit()
    data = preparar(fiscal).json()
    assert "TOTAIS_REQUEREM_CONCILIACAO" in codigos(data)
    assert Decimal(data["total_comercial_venda"]) == 80
    assert Decimal(data["total_comercial_itens_selecionados"]) == 90
    assert Decimal(data["itens"][0]["desconto"]) == 10


def test_segunda_empresa_de_servicos_usa_mesmo_nucleo(fiscal):
    db, _, _, api, client = fiscal
    venda = PedidoDB(id=2, empresa_id=2, numero="SERVICO-2", cliente_id=2,
                     status="CONCLUIDO", total=75, total_final=75, perfil_comercial="VAREJO")
    venda.itens = [PedidoItemDB(
        id=3, empresa_id=2, tipo_item="SERVICO", descricao="Consultoria de teste",
        unidade="HORA", quantidade=1, preco_unitario=75, desconto=0, subtotal=75,
    )]
    db.add(venda)
    db.commit()
    api.dependency_overrides[get_current_tenant] = lambda: TenantContext(empresa_id=2, user_id=2)
    data = client.get("/fiscal/vendas/2/preparacao?tipo_documento=NFSE").json()
    assert data["empresa_id"] == 2
    assert data["pedido_id"] == 2
    assert data["itens"][0]["descricao"] == "Consultoria de teste"
    assert "NCM_AUSENTE_OU_INVALIDO" not in codigos(data)
    assert not data["autorizado"]
    assert client.get("/fiscal/vendas/1/preparacao").status_code == 404
