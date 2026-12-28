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


# NFS-e V1: conferência consultiva de uma venda direta, sem transações fiscais.
def configurar_nfse_teste(fiscal):
    db, _, _, _, _ = fiscal
    db.get(EmpresaDB, 1).configuracoes = {
        "segredo_interno": "NAO_EXIBIR",
        "fiscal_nfe": {
            "crt": "1", "inscricao_municipal": "12345678", "cnae_principal": "9529199",
            "municipio_codigo_ibge": "3550308", "logradouro": "Rua de Ensaio",
            "numero": "1", "bairro": "Centro", "cidade": "São Paulo",
            "uf": "SP", "cep": "01001000",
        },
    }
    cliente = db.get(ClienteDB, 1)
    cliente.logradouro = "Rua Sintética"
    cliente.numero = "2"
    cliente.bairro = "Centro"
    cliente.cep = "01001000"
    cliente.cidade = "São Paulo"
    cliente.estado = "SP"
    db.commit()


def dados_revisao_nfse(data):
    # Código existente no catálogo, escolhido apenas para o ensaio sem enquadramento fiscal.
    return {
        "referencia_preparacao": data["preparacao"]["referencia_preparacao"],
        "competencia": "2026-12-24", "municipio_prestacao": "3550308",
        "codigo_tributacao_nacional": "010101",
        "codigo_tributacao_municipal": None, "codigo_nbs": None,
        "discriminacao": "Serviço de ensaio", "retencao_iss": "NAO_RETIDO",
        "confirmacao_mesma_classificacao": True,
    }


def test_nfse_conferencia_reutiliza_venda_mista_sem_efeito_fiscal(fiscal):
    configurar_nfse_teste(fiscal)
    db, venda, _, _, client = fiscal
    path = "/fiscal/vendas/1/nfse/preparacao"
    queries = []
    def sql(_conn, _cursor, statement, *_):
        queries.append(statement.lstrip().split()[0].upper())
    with patch.object(db, "commit", side_effect=AssertionError("commit proibido")), \
         patch.object(db, "flush", side_effect=AssertionError("flush proibido")), \
         patch("requests.sessions.Session.request", side_effect=AssertionError("rede proibida")):
        event.listen(db.bind, "before_cursor_execute", sql)
        try:
            response = client.get(path)
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "no-store"
            data = response.json()
            assert client.get(path).json() == data
            assert data["prestador"]["nome"] == "Comércio Teste"
            assert data["prestador"]["inscricao_municipal"] == "12345678"
            assert data["tomador"]["nome"] == "Cliente Local"
            assert data["provedor_alvo"] == "EMISSOR_NACIONAL"
            assert data["leiaute_alvo"] == "1.02"
            assert data["pode_revisar"] and data["revisao"] is None
            assert data["pendencias_cadastrais"] == []
            prep = data["preparacao"]
            assert prep["modelo"] is None and prep["numero_reservado"] is None
            assert prep["itens_fora_escopo"] == [1]
            assert [item["item_id"] for item in prep["itens"]] == [2]
            assert Decimal(prep["total_comercial_itens_selecionados"]) == 50
            assert Decimal(prep["total_comercial_venda"]) == 140
            assert "NAO_EXIBIR" not in response.text
            for key in ("emissao_habilitada", "persistido", "transmitido"):
                assert data[key] is False
            payload = dados_revisao_nfse(data)
            response = client.post(path, json=payload)
            assert response.status_code == 200, response.text
            reviewed = response.json()
            assert reviewed["revisao"] == payload
            assert reviewed["preparacao"] == prep
            assert reviewed["emissao_habilitada"] is False
            assert reviewed["persistido"] is False
            assert reviewed["transmitido"] is False
            assert client.get(path).json()["revisao"] is None
        finally:
            event.remove(db.bind, "before_cursor_execute", sql)
    assert all(q in {"SELECT", "PRAGMA"} for q in queries), queries
    assert venda.total_final == 140 and venda.itens[1].subtotal == 50


@pytest.mark.parametrize("field,value", [
    ("codigo_tributacao_nacional", "123"),
    ("codigo_tributacao_municipal", "12"),
    ("codigo_nbs", "123"),
    ("municipio_prestacao", "abc"),
    ("competencia", "31/12/2026"),
    ("retencao_iss", "NAO_SEI"),
    ("confirmacao_mesma_classificacao", False),
])
def test_nfse_revisao_rejeita_formato_invalidado(fiscal, field, value):
    configurar_nfse_teste(fiscal)
    path = "/fiscal/vendas/1/nfse/preparacao"
    client = fiscal[-1]
    payload = dados_revisao_nfse(client.get(path).json())
    payload[field] = value
    response = client.post(path, json=payload)
    assert response.status_code == 422
    assert response.json() == {"detail": "Dados fiscais inválidos. Revise os campos informados."}


def test_nfse_revisao_bloqueia_venda_alterada_e_total_nao_conciliado(fiscal):
    configurar_nfse_teste(fiscal)
    db, venda, _, _, client = fiscal
    path = "/fiscal/vendas/1/nfse/preparacao"
    payload = dados_revisao_nfse(client.get(path).json())
    venda.total_final = 135
    db.commit()
    assert client.post(path, json=payload).status_code == 409
    atual = client.get(path).json()
    assert not atual["pode_revisar"]
    assert "TOTAIS_REQUEREM_CONCILIACAO" in {p["codigo"] for p in atual["pendencias_cadastrais"]}
    assert client.post(path, json=dados_revisao_nfse(atual)).status_code == 409


def test_nfse_sem_servico_e_cliente_alheio_bloqueados(fiscal):
    configurar_nfse_teste(fiscal)
    db, venda, _, _, client = fiscal
    path = "/fiscal/vendas/1/nfse/preparacao"
    venda.cliente_id = 2
    db.delete(venda.itens[1])
    db.commit()
    response = client.get(path)
    assert response.status_code == 200
    data = response.json()
    assert data["tomador"] is None and not data["pode_revisar"]
    assert data["preparacao"]["itens"] == []
    assert "NAO_EXIBIR_CLIENTE_ALHEIO" not in response.text
    assert "SEM_ITENS_COMPATIVEIS" in {p["codigo"] for p in data["pendencias_cadastrais"]}


def test_nfse_data_venda_e_sugestao_e_invalida_revisao_anterior(fiscal):
    from datetime import date
    configurar_nfse_teste(fiscal)
    db, venda, _, _, client = fiscal
    path = "/fiscal/vendas/1/nfse/preparacao"
    venda.data_venda = None
    db.commit()
    assert client.get(path).json()["data_venda"] is None
    venda.data_venda = date(2026, 12, 20)
    db.commit()
    consulta = client.get(path).json()
    assert consulta["data_venda"] == "2026-12-20"
    assert consulta["revisao"] is None
    payload = {**dados_revisao_nfse(consulta), "competencia": "2026-12-24"}
    revisada = client.post(path, json=payload)
    assert revisada.status_code == 200, revisada.text
    assert revisada.json()["data_venda"] == "2026-12-20"
    assert revisada.json()["revisao"]["competencia"] == "2026-12-24"
    assert venda.data_venda == date(2026, 12, 20)
    venda.data_venda = date(2026, 12, 21)
    db.commit()
    assert client.post(path, json=payload).status_code == 409
    assert client.get(path).json()["data_venda"] == "2026-12-21"


def test_nfse_consulta_de_outra_empresa_bloqueada(fiscal):
    _, _, _, api, client = fiscal
    api.dependency_overrides[get_current_tenant] = lambda: TenantContext(empresa_id=2, user_id=2)
    assert client.get("/fiscal/vendas/1/nfse/preparacao").status_code == 404


@pytest.mark.parametrize("tipo,espera_conflito", [("NFE", True), ("NFSE", False)])
def test_nfse_bloqueia_documentos_locais_existentes(fiscal, tipo, espera_conflito):
    from app.models.fiscal import DocumentoFiscalDB
    configurar_nfse_teste(fiscal)
    db, _, _, _, client = fiscal
    DocumentoFiscalDB.__table__.create(db.bind)
    registro = DocumentoFiscalDB(
        id=10, empresa_id=1, pedido_id=1, estabelecimento_id=1, usuario_id=1,
        idempotencia="teste-nfse-conflito-local", requisicao_hash="a"*64,
        snapshot={"venda": {"composicao_fiscal": {"itens_servico_incorporados": [2]}}},
        tipo=tipo, modelo="55", ambiente="HOMOLOGACAO", serie=1, status="PREPARADO",
    )
    db.add(registro)
    db.commit()
    path = "/fiscal/vendas/1/nfse/preparacao"
    response = client.get(path)
    if espera_conflito:
        assert response.status_code == 409
        assert "simultaneamente em NF-e e NFS-e" in response.json()["detail"]
    else:
        assert response.status_code == 200
        assert not response.json()["pode_revisar"]
        assert "NFSE_LOCAL_EXISTENTE" in {p["codigo"] for p in response.json()["pendencias_cadastrais"]}
    registro.status = "CANCELADO"
    db.commit()
    assert client.get(path).json()["pode_revisar"]


def instalar_perfis_nfse(fiscal, papel="ADMIN"):
    from app.models.empresa_usuario import EmpresaUsuarioDB
    from app.models.fiscal_servico import FiscalServicoDB
    from app.models.usuario import UsuarioDB
    db, _, _, _, client = fiscal
    Base.metadata.create_all(db.bind, tables=[UsuarioDB.__table__, EmpresaUsuarioDB.__table__, FiscalServicoDB.__table__])
    db.add_all([
        UsuarioDB(id=1, nome="Ensaio", email="ensaio@example.invalid"),
        EmpresaUsuarioDB(empresa_id=1, usuario_id=1, papel=papel, ativo=True),
    ])
    db.commit()
    return client


def perfil_payload(perfil, codigo="010101", nbs=None):
    return {"referencia": perfil["referencia"], "codigo_tributacao_nacional": codigo,
            "codigo_nbs": nbs, "confirmacao_responsavel": True}


def test_nfse_catalogo_oficial_busca_e_sem_classificacao_automatica(fiscal):
    from app.services.fiscal_servicos_nfse import NACIONAL, NBS, CATALOGO
    client = instalar_perfis_nfse(fiscal)
    assert len(NACIONAL) == 338 and len(NBS) == 917
    assert CATALOGO["versao"] == "1.01-20260122"
    response = client.get("/fiscal/nfse/catalogo?busca=01.01")
    assert response.status_code == 200
    assert response.json()["resultados"][0]["codigo"] == "010101"
    assert client.get("/fiscal/nfse/catalogo?busca=manutencao").json()["total"] > 0
    profile = client.get("/fiscal/nfse/servicos/1").json()
    assert profile["estado"] == "NAO_CONFIGURADO"
    assert profile["codigo_tributacao_nacional"] is None
    assert client.get("/fiscal/nfse/servicos/1").headers["cache-control"] == "no-store"


def test_nfse_perfil_confirmado_reutiliza_e_bloqueia_revisao_desatualizada(fiscal):
    from app.services.fiscal_servicos_nfse import NBS
    configurar_nfse_teste(fiscal)
    client = instalar_perfis_nfse(fiscal)
    db, venda, _, _, _ = fiscal
    path = "/fiscal/nfse/servicos/1"
    sale_path = "/fiscal/vendas/1/nfse/preparacao"
    before = client.get(sale_path).json()
    assert before["classificacao"]["estado"] == "PENDENTE"
    profile = client.get(path).json()
    code_nbs = sorted(NBS)[0]
    saved = client.put(path, json=perfil_payload(profile, nbs=code_nbs))
    assert saved.status_code == 200, saved.text
    assert saved.json() == client.get(path).json()
    assert saved.json()["estado"] == "CONFIRMADO"
    assert client.put(path, json=perfil_payload(profile)).status_code == 409
    after = client.get(sale_path).json()
    assert after["classificacao"]["estado"] == "CONFIRMADO"
    assert after["classificacao"]["codigo_tributacao_nacional"] == "010101"
    assert after["classificacao"]["codigo_nbs"] == code_nbs
    assert after["revisao"] is None
    assert client.post(sale_path, json=dados_revisao_nfse(before)).status_code == 409
    payload = dados_revisao_nfse(after)
    assert client.post(sale_path, json=payload).status_code == 409  # divergiu NBS
    payload["codigo_nbs"] = code_nbs
    assert client.post(sale_path, json=payload).status_code == 200
    assert client.post(sale_path, json={**payload, "codigo_tributacao_nacional": "010201"}).status_code == 409
    assert venda.total_final == 140 and venda.itens[1].subtotal == 50
    # Preço não invalida tributação; alteração de descrição exige nova conferência.
    db.get(ServicoDB, 1).preco_venda = 80
    db.commit()
    assert client.get(path).json()["estado"] == "CONFIRMADO"
    db.get(ServicoDB, 1).descricao = "Outro serviço"
    db.commit()
    assert client.get(path).json()["estado"] == "REVISAR"
    assert client.get(sale_path).json()["classificacao"]["estado"] == "PENDENTE"
    assert client.post(sale_path, json=payload).status_code == 409


def test_nfse_perfil_rejeita_codigo_inexistente_e_confirmacao_ausente(fiscal):
    client = instalar_perfis_nfse(fiscal)
    path = "/fiscal/nfse/servicos/1"
    profile = client.get(path).json()
    for data, status in [
        (perfil_payload(profile, "999999"), 409),
        (perfil_payload(profile, nbs="999999999"), 409),
        ({**perfil_payload(profile), "confirmacao_responsavel": False}, 422),
        ({**perfil_payload(profile), "empresa_id": 2}, 422),
    ]:
        assert client.put(path, json=data).status_code == status
    assert client.get(path).json()["estado"] == "NAO_CONFIGURADO"


def test_nfse_perfil_isolamento_e_permissao(fiscal):
    client = instalar_perfis_nfse(fiscal, papel="USUARIO")
    db, _, _, api, _ = fiscal
    path = "/fiscal/nfse/servicos/1"
    profile = client.get(path).json()
    assert client.put(path, json=perfil_payload(profile)).status_code == 403
    api.dependency_overrides[get_current_tenant] = lambda: TenantContext(empresa_id=2, user_id=1)
    assert client.get(path).status_code == 404
    assert client.put(path, json=perfil_payload(profile)).status_code == 403
    api.dependency_overrides[get_current_tenant] = lambda: LEGACY_UNSCOPED
    assert client.get("/fiscal/nfse/catalogo?busca=manutencao").status_code == 403


def test_nfse_perfis_divergentes_na_mesma_venda_bloqueiam_revisao(fiscal):
    configurar_nfse_teste(fiscal)
    client = instalar_perfis_nfse(fiscal)
    db, venda, _, _, _ = fiscal
    db.add(ServicoDB(id=2, empresa_id=1, codigo="S2", descricao="Outro serviço sintético",
                    categoria="Outros", unidade="UN", custo=1, preco_venda=20))
    db.flush()
    venda.itens.append(PedidoItemDB(id=3, empresa_id=1, tipo_item="SERVICO", servico_id=2,
        descricao="Outro serviço", unidade="UN", quantidade=1, preco_unitario=20, desconto=0, subtotal=20))
    venda.total = 170
    venda.total_final = 160
    db.commit()
    for i, code in [(1, "010101"), (2, "010201")]:
        path = f"/fiscal/nfse/servicos/{i}"
        assert client.put(path, json=perfil_payload(client.get(path).json(), code)).status_code == 200
    path = "/fiscal/vendas/1/nfse/preparacao"
    data = client.get(path).json()
    assert data["classificacao"]["estado"] == "DIVERGENTE"
    assert data["classificacao"]["codigo_tributacao_nacional"] is None
    assert not data["pode_revisar"]
    assert client.post(path, json=dados_revisao_nfse(data)).status_code == 409


def test_nfse_sem_migracao_nao_simula_perfil_confirmado(fiscal):
    configurar_nfse_teste(fiscal)
    client = fiscal[-1]
    assert client.get("/fiscal/nfse/servicos/1").status_code == 503
    data = client.get("/fiscal/vendas/1/nfse/preparacao").json()
    assert data["classificacao"]["estado"] == "INDISPONIVEL"
    assert data["classificacao"]["codigo_tributacao_nacional"] is None


def preparar_dps_teste(fiscal):
    configurar_nfse_teste(fiscal)
    client = instalar_perfis_nfse(fiscal)
    profile_path = "/fiscal/nfse/servicos/1"
    perfil = client.get(profile_path).json()
    assert client.put(profile_path, json=perfil_payload(perfil)).status_code == 200
    prep = client.get("/fiscal/vendas/1/nfse/preparacao").json()
    return {"revisao": dados_revisao_nfse(prep), "confirmacao_cenario": True}


def test_dps_previa_valida_xsd_sem_efeitos_fiscais(fiscal):
    payload = preparar_dps_teste(fiscal)
    db, venda, _, _, client = fiscal
    queries = []
    def sql(_conn, _cursor, statement, *_):
        queries.append(statement.lstrip().split()[0].upper())
    with patch.object(db, "commit", side_effect=AssertionError("commit proibido")), \
         patch.object(db, "flush", side_effect=AssertionError("flush proibido")), \
         patch("requests.sessions.Session.request", side_effect=AssertionError("rede proibida")):
        event.listen(db.bind, "before_cursor_execute", sql)
        try:
            response = client.post("/fiscal/vendas/1/nfse/dps-previa", json=payload)
        finally:
            event.remove(db.bind, "before_cursor_execute", sql)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["status"] == "ESTRUTURA_VALIDADA"
    assert data["esquema_validado"] is True
    assert Decimal(data["total_servicos"]) == 50
    assert data["ambiente"] == "DESENVOLVIMENTO" and data["leiaute"] == "1.02"
    assert data["numero_reservado"] is None
    assert len(data["xml_sha256"]) == 64
    assert "xml" not in data
    assert any("grupo de tributação omitido" in p for p in data["pendencias_fiscais"])
    for key in ("assinado", "persistido", "transmitido", "apto_transmissao"):
        assert data[key] is False
    assert all(q in {"SELECT", "PRAGMA"} for q in queries), queries
    assert venda.total_final == 140


@pytest.mark.parametrize("mei,percentual", [(False, None), (False, "8.50"), (True, None)])
def test_dps_xml_conteudo_e_schema_oficial(fiscal, mei, percentual):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from lxml import etree
    from app.schemas.fiscal_nfse import DpsPreviaInput
    from app.services.fiscal_nfse_preparacao import preparar_nfse
    from app.services.fiscal_nfse_dps import montar_dps_ensaio, _schema, NS
    payload = preparar_dps_teste(fiscal)
    db, _, tenant, _, client = fiscal
    if mei:
        empresa = db.get(EmpresaDB, 1)
        cfg = deepcopy(empresa.configuracoes)
        cfg["fiscal_nfe"]["crt"] = "4"
        empresa.configuracoes = cfg
        db.commit()
        payload["revisao"] = dados_revisao_nfse(client.get("/fiscal/vendas/1/nfse/preparacao").json())
    payload["percentual_total_tributos_sn"] = percentual
    dados = DpsPreviaInput.model_validate(payload)
    prep = preparar_nfse(db, 1, tenant, dados.revisao)
    xml, pendencias = montar_dps_ensaio(prep, dados, datetime(2026, 12, 24, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo")))
    root = etree.fromstring(xml)
    assert _schema().validate(root)
    ns = {"n": NS}
    def field(path):
        return root.findtext(path, namespaces=ns)
    assert root.get("versao") == "1.02"
    assert field("n:infDPS/n:tpAmb") == "2"
    assert field("n:infDPS/n:finNFSe") == "0"
    assert field("n:infDPS/n:indDest") == "0"
    assert field("n:infDPS/n:valores/n:vServPrest/n:vServ") == "50.00"
    assert field("n:infDPS/n:serv/n:cServ/n:cTribNac") == "010101"
    assert field("n:infDPS/n:serv/n:cServ/n:xDescServ") == "Serviço de ensaio"
    assert root.find("n:infDPS", ns).get("Id") == "DPS355030821122233300018180000000000000000001"
    assert root.find("{http://www.w3.org/2000/09/xmldsig#}Signature") is None
    assert field("n:infDPS/n:prest/n:regTrib/n:opSimpNac") == ("2" if mei else "3")
    if mei:
        assert field("n:infDPS/n:prest/n:regTrib/n:regApTribSN") is None
        assert field("n:infDPS/n:valores/n:trib/n:totTrib/n:indTotTrib") == "0"
    elif percentual:
        assert field("n:infDPS/n:valores/n:trib/n:totTrib/n:pTotTribSN") == percentual
        assert field("n:infDPS/n:valores/n:trib/n:totTrib/n:indTotTrib") is None
    else:
        assert root.find("n:infDPS/n:valores/n:trib", ns) is None
        assert any("grupo de tributação omitido" in p for p in pendencias)
    # O XSD oficial rejeita a ausência de campo obrigatório de 1.02.
    root.find("n:infDPS", ns).remove(root.find("n:infDPS/n:indDest", ns))
    assert not _schema().validate(root)


def test_dps_bloqueia_perfil_pendente_e_confirmacao_incompleta(fiscal):
    configurar_nfse_teste(fiscal)
    client = instalar_perfis_nfse(fiscal)
    prep = client.get("/fiscal/vendas/1/nfse/preparacao").json()
    payload = {"revisao": dados_revisao_nfse(prep), "confirmacao_cenario": True}
    path = "/fiscal/vendas/1/nfse/dps-previa"
    assert client.post(path, json=payload).status_code == 409
    assert client.post(path, json={**payload, "confirmacao_cenario": False}).status_code == 422
    assert client.post(path, json={**payload, "tpAmb": 1}).status_code == 422


def test_dps_bloqueia_revisao_alterada_retencao_desconto_e_empresa_alheia(fiscal):
    payload = preparar_dps_teste(fiscal)
    db, venda, _, api, client = fiscal
    path = "/fiscal/vendas/1/nfse/dps-previa"
    retido = deepcopy(payload)
    retido["revisao"]["retencao_iss"] = "RETIDO"
    assert client.post(path, json=retido).status_code == 409
    venda.itens[1].desconto = 5
    venda.itens[1].subtotal = 45
    venda.total_final = 135
    db.commit()
    assert client.post(path, json=payload).status_code == 409
    payload["revisao"] = dados_revisao_nfse(client.get("/fiscal/vendas/1/nfse/preparacao").json())
    response = client.post(path, json=payload)
    assert response.status_code == 409 and "Descontos em serviços" in response.json()["detail"]
    api.dependency_overrides[get_current_tenant] = lambda: TenantContext(empresa_id=2, user_id=1)
    assert client.post(path, json=payload).status_code == 404


def test_dps_schema_indisponivel_nao_simula_validacao(fiscal):
    payload = preparar_dps_teste(fiscal)
    with patch("app.services.fiscal_nfse_dps._schema", side_effect=RuntimeError("schema ausente")):
        response = fiscal[-1].post("/fiscal/vendas/1/nfse/dps-previa", json=payload)
    assert response.status_code == 503
    assert response.json() == {"detail": "Validação local da DPS indisponível."}


def salvar_periodo_nfse_teste(client, competencia="2026-12", percentual="8.50"):
    path = "/fiscal/nfse/parametros"
    atual = client.get(path).json()
    response = client.put(path, json={
        "referencia": atual["referencia"], "competencia": competencia,
        "percentual_total_tributos_sn": percentual, "confirmacao_responsavel": True,
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_nfse_parametros_e_assinatura_lab_sem_a1_ou_rede(fiscal):
    preparar_dps_teste(fiscal)
    db, venda, _, _, client = fiscal
    periodo = salvar_periodo_nfse_teste(client)
    assert periodo["periodos"][0]["estado"] == "CONFIRMADO"
    assert periodo["periodos"][0]["percentual_total_tributos_sn"] == "8.50"
    assert db.get(EmpresaDB, 1).configuracoes["segredo_interno"] == "NAO_EXIBIR"
    assert db.get(EmpresaDB, 1).configuracoes["fiscal_nfe"]["crt"] == "1"
    assert client.get("/fiscal/nfse/parametros").json() == periodo
    payload = {"revisao": dados_revisao_nfse(client.get("/fiscal/vendas/1/nfse/preparacao").json()), "confirmacao_cenario": True}
    with patch.object(db, "commit", side_effect=AssertionError("commit proibido")), \
         patch.object(db, "flush", side_effect=AssertionError("flush proibido")), \
         patch("requests.sessions.Session.request", side_effect=AssertionError("rede proibida")), \
         patch("app.services.fiscal_crypto.validar_a1", side_effect=AssertionError("A1 real proibido")):
        r = client.post("/fiscal/vendas/1/nfse/dps-previa", json=payload)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["parametros_recuperados"]
    assert data["assinatura_laboratorio_verificada"] and data["pacote_api_laboratorio_validado"]
    assert not data["assinado"] and not data["transmitido"] and not data["apto_transmissao"]
    assert not any("grupo de tributação omitido" in p for p in data["pendencias_fiscais"])
    assert venda.total_final == 140
    assert client.post("/fiscal/vendas/1/nfse/dps-previa", json={**payload, "percentual_total_tributos_sn": "9.00"}).status_code == 409


def test_nfse_parametros_escopo_competencia_e_referencia(fiscal):
    old_payload = preparar_dps_teste(fiscal)
    db, _, _, _, client = fiscal
    params = salvar_periodo_nfse_teste(client, "2026-11")
    assert client.post("/fiscal/vendas/1/nfse/dps-previa", json=old_payload).status_code == 409
    payload = {**old_payload, "revisao": dados_revisao_nfse(client.get("/fiscal/vendas/1/nfse/preparacao").json())}
    r = client.post("/fiscal/vendas/1/nfse/dps-previa", json=payload)
    assert r.status_code == 200
    assert not r.json()["parametros_recuperados"] and not r.json()["assinatura_laboratorio_verificada"]
    salvar_periodo_nfse_teste(client, "2026-12")
    assert len(client.get("/fiscal/nfse/parametros").json()["periodos"]) == 2
    assert client.put("/fiscal/nfse/parametros", json={
        "referencia": params["referencia"], "competencia": "2026-12",
        "percentual_total_tributos_sn": "8.00", "confirmacao_responsavel": True,
    }).status_code == 409
    empresa = db.get(EmpresaDB, 1)
    cfg = deepcopy(empresa.configuracoes)
    cfg["fiscal_nfe"]["inscricao_municipal"] = "123456"
    empresa.configuracoes = cfg
    db.commit()
    assert all(p["estado"] == "REVISAR" for p in client.get("/fiscal/nfse/parametros").json()["periodos"])


def test_nfse_parametros_somente_admin_mes_valido_sem_percentual_inventado(fiscal):
    configurar_nfse_teste(fiscal)
    client = instalar_perfis_nfse(fiscal, papel="USUARIO")
    ref = client.get("/fiscal/nfse/parametros").json()["referencia"]
    payload = {"referencia": ref, "competencia": "2026-12", "percentual_total_tributos_sn": "8.50", "confirmacao_responsavel": True}
    assert client.put("/fiscal/nfse/parametros", json=payload).status_code == 403
    assert client.put("/fiscal/nfse/parametros", json={**payload, "competencia": "2026-13"}).status_code == 422
    api = fiscal[3]
    api.dependency_overrides[get_current_tenant] = lambda: TenantContext(empresa_id=2, user_id=1)
    other = client.get("/fiscal/nfse/parametros").json()
    assert other["empresa_id"] == 2 and not other["periodos"]
    assert client.put("/fiscal/nfse/parametros", json=payload).status_code == 403


def test_nfse_e0712_rejeita_sem_estimativa_e_exige_revisao_legada(fiscal, monkeypatch):
    from hashlib import sha256
    from types import SimpleNamespace
    from lxml import etree
    from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
    from app.services.fiscal_nfse_dps import _schema, NS
    from app.services.fiscal_nfse_assinatura import _validar_local
    from app.services.fiscal_nfse_assinatura_a1 import validar_dps_local

    instalar_controle_nfse(fiscal, monkeypatch)
    db, _, _, _, client = fiscal
    path = "/fiscal/nfse/parametros"
    atual = client.get(path).json()
    escolha = {"referencia": atual["referencia"], "competencia": "2026-12",
               "percentual_total_tributos_sn": None, "confirmacao_responsavel": True}
    assert client.put(path, json=escolha).status_code == 409
    for percentual in (None, "8.50"):
        r = client.put(path, json={**escolha, "sem_estimativa_tributos": True,
                                  "percentual_total_tributos_sn": percentual})
        assert r.status_code == 409 and "E0712" in r.text
    assert client.get(path).json() == atual

    # Simula uma competência já salva por versão anterior, sem apagar o histórico.
    empresa = db.get(EmpresaDB, 1)
    cfg = deepcopy(empresa.configuracoes)
    registro = cfg["fiscal_nfse_parametros_v1"]["2026-12"]
    registro.update(percentual_total_tributos_sn=None, sem_estimativa_tributos=True)
    empresa.configuracoes = cfg
    db.commit()
    legado = client.get(path).json()
    assert legado["periodos"][0]["estado"] == "REVISAR"
    assert legado["periodos"][0]["sem_estimativa_tributos"] is True
    assert db.get(EmpresaDB, 1).configuracoes["fiscal_nfse_parametros_v1"]["2026-12"] == registro
    assert numerar_nfse(client).status_code == 200
    prep = client.get("/fiscal/vendas/1/nfse/preparacao").json()
    local = "/fiscal/vendas/1/nfse/dps-local"
    payload = {"revisao": dados_revisao_nfse(prep), "confirmacao_cenario": True,
               "confirmacao_reserva_homologacao": True}
    assert client.post(local, json=payload).status_code == 409
    assert db.query(DpsLocalDB).count() == 0
    assert db.query(NumeracaoDpsDB).one().proximo_numero == 7

    # Percentual estritamente fictício, usado apenas na fixture de teste.
    r = client.put(path, json={**escolha, "referencia": legado["referencia"],
                               "percentual_total_tributos_sn": "8.50"})
    assert r.status_code == 200, r.text
    assert r.json()["periodos"][0]["estado"] == "CONFIRMADO"
    assert r.json()["periodos"][0]["sem_estimativa_tributos"] is False
    prep = client.get("/fiscal/vendas/1/nfse/preparacao").json()
    payload["revisao"] = dados_revisao_nfse(prep)
    resp = client.post(local, json=payload)
    assert resp.status_code == 200, resp.text
    assert client.post(local, json=payload).json() == resp.json()
    assert db.query(NumeracaoDpsDB).one().proximo_numero == 8
    row = db.query(DpsLocalDB).one()
    original = bytes(row.xml)
    root = etree.fromstring(original)
    assert _schema().validate(root)
    assert root.find(f".//{{{NS}}}indTotTrib") is None
    percentual = root.find(f".//{{{NS}}}pTotTribSN")
    assert percentual.text == "8.50"
    assert root.findtext(f".//{{{NS}}}tpAmb") == "2"
    assert resp.json()["transmitido"] is False
    _validar_local(row)

    # Uma DPS legada pode passar pelo XSD, mas não pode chegar à assinatura A1.
    percentual.tag = f"{{{NS}}}indTotTrib"
    percentual.text = "0"
    assert _schema().validate(root)
    xml = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
    identidade = {k: getattr(row, k) for k in ("identificador", "cnpj", "municipio", "serie", "numero")}
    copia = SimpleNamespace(**identidade, ambiente=row.ambiente, status=row.status,
                           xml=xml, xml_sha256=sha256(xml).hexdigest())
    with pytest.raises(ValueError, match="E0712"):
        _validar_local(copia)
    with pytest.raises(ValueError, match="DPS local incompatível"):
        validar_dps_local(xml, **identidade)
    assert bytes(db.query(DpsLocalDB).one().xml) == original
    assert db.query(NumeracaoDpsDB).one().proximo_numero == 8


def test_nfse_assinatura_laboratorio_recusa_xml_adulterado(fiscal):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from lxml import etree
    from app.schemas.fiscal_nfse import DpsPreviaInput
    from app.services.fiscal_nfse_preparacao import preparar_nfse
    from app.services.fiscal_nfse_assinatura_lab import assinar_xml_laboratorio, verificar_xml_laboratorio
    from app.services.fiscal_nfse_dps import montar_dps_ensaio, _schema, NS
    payload = preparar_dps_teste(fiscal)
    db, _, tenant, _, _ = fiscal
    req = DpsPreviaInput.model_validate(payload)
    prep = preparar_nfse(db, 1, tenant, req.revisao)
    xml, _ = montar_dps_ensaio(prep, req, datetime(2026, 12, 24, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo")))
    signed, cert = assinar_xml_laboratorio(xml)
    assert verificar_xml_laboratorio(signed, cert)
    root = etree.fromstring(signed)
    assert _schema().validate(root)
    root.find(f".//{{{NS}}}vServ").text = "900.00"
    with pytest.raises(ValueError):
        verificar_xml_laboratorio(etree.tostring(root), cert)
    with pytest.raises(ValueError):
        assinar_xml_laboratorio(xml.replace(b"<tpAmb>2</tpAmb>", b"<tpAmb>1</tpAmb>"))


def instalar_controle_nfse(fiscal, monkeypatch):
    from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
    preparar_dps_teste(fiscal)
    db, _, _, _, client = fiscal
    Base.metadata.create_all(db.bind, tables=[NumeracaoDpsDB.__table__, DpsLocalDB.__table__])
    monkeypatch.setenv("SMARTTEC_ENV", "staging")
    monkeypatch.setenv("SMARTTEC_NFSE_HOMOLOGACAO_CONTROLE", "1")
    salvar_periodo_nfse_teste(client)
    prep = client.get("/fiscal/vendas/1/nfse/preparacao").json()
    return {"revisao": dados_revisao_nfse(prep), "confirmacao_cenario": True,
            "confirmacao_reserva_homologacao": True}


def numerar_nfse(client, serie=12, proximo=7):
    return client.put("/fiscal/nfse/numeracao-homologacao", json={
        "serie": serie, "proximo_numero": proximo, "confirmacao_exclusiva_homologacao": True,
    })


def test_nfse_reserva_idempotente_transacional_sem_nfe_a1_ou_rede(fiscal, monkeypatch):
    from hashlib import sha256
    from lxml import etree
    from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
    from app.services.fiscal_nfse_dps import _schema, NS
    payload = instalar_controle_nfse(fiscal, monkeypatch)
    db, venda, _, _, client = fiscal
    assert numerar_nfse(client).status_code == 200
    assert numerar_nfse(client).status_code == 200  # inicialização idempotente
    assert numerar_nfse(client, proximo=8).status_code == 409
    path = "/fiscal/vendas/1/nfse/dps-local"
    with patch("requests.sessions.Session.request", side_effect=AssertionError("rede proibida")), \
         patch("app.services.fiscal_infra.abrir_certificado_kms_empresa", side_effect=AssertionError("A1 proibido")):
        response = client.post(path, json=payload)
        assert response.status_code == 200, response.text
        data = response.json()
        assert client.post(path, json=payload).json() == data
        assert client.get(path).json() == data
        assert client.get("/fiscal/vendas/1/nfse/preparacao").json()["dps_local"] == data
    assert data["numero"] == "7" and data["serie"] == 12 and data["status"] == "PREPARADA_LOCAL"
    assert not data["autorizado"] and not data["transmitido"] and not data["assinado"]
    assert "xml" not in data and "identificador" not in data
    seq = db.query(NumeracaoDpsDB).one()
    assert seq.proximo_numero == 8
    row = db.query(DpsLocalDB).one()
    assert row.xml_sha256 == sha256(row.xml).hexdigest()
    root = etree.fromstring(row.xml)
    assert _schema().validate(root)
    assert root.findtext(f".//{{{NS}}}tpAmb") == "2"
    assert root.findtext(f".//{{{NS}}}serie") == "12"
    assert row.identificador == "DPS355030821122233300018100012000000000000007"
    assert venda.total_final == 140
    config = client.get("/fiscal/nfse/controle-homologacao").json()
    assert config["registros"] == [data] and config["proximo_numero"] == "8"
    assert config["transmissao_habilitada"] is False
    assert numerar_nfse(client, proximo=7).status_code == 409
    altered = deepcopy(payload)
    altered["revisao"]["discriminacao"] = "Outro texto"
    assert client.post(path, json=altered).status_code == 409
    assert db.query(NumeracaoDpsDB).one().proximo_numero == 8
    assert db.query(DpsLocalDB).count() == 1


def test_nfse_controle_bloqueia_producao_sem_flag_migracao_ou_admin(fiscal, monkeypatch):
    from app.models.empresa_usuario import EmpresaUsuarioDB
    from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
    payload = instalar_controle_nfse(fiscal, monkeypatch)
    db, _, _, _, client = fiscal
    path = "/fiscal/vendas/1/nfse/dps-local"
    for ambiente, flag in (("production", "1"), ("staging", "0"), ("", "1")):
        monkeypatch.setenv("SMARTTEC_ENV", ambiente)
        monkeypatch.setenv("SMARTTEC_NFSE_HOMOLOGACAO_CONTROLE", flag)
        assert client.get("/fiscal/nfse/controle-homologacao").json()["disponivel"] is False
        assert numerar_nfse(client).status_code == 409
        assert client.post(path, json=payload).status_code == 409
    monkeypatch.setenv("SMARTTEC_ENV", "staging")
    assert numerar_nfse(client, serie=80000).status_code == 422
    assert numerar_nfse(client, proximo=1000000000000000).status_code == 422
    vinculo = db.query(EmpresaUsuarioDB).one()
    vinculo.papel = "USUARIO"
    db.commit()
    assert numerar_nfse(client).status_code == 403
    assert client.post(path, json=payload).status_code == 403
    assert db.query(NumeracaoDpsDB).count() == 0 and db.query(DpsLocalDB).count() == 0
    DpsLocalDB.__table__.drop(db.bind)
    NumeracaoDpsDB.__table__.drop(db.bind)
    assert not client.get("/fiscal/nfse/controle-homologacao").json()["disponivel"]


def test_nfse_reserva_falha_sem_consumir_numero_e_isolamento(fiscal, monkeypatch):
    from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
    from app.models.empresa_usuario import EmpresaUsuarioDB
    payload = instalar_controle_nfse(fiscal, monkeypatch)
    db, _, _, api, client = fiscal
    assert numerar_nfse(client).status_code == 200
    path = "/fiscal/vendas/1/nfse/dps-local"
    assert client.post(path, json={**payload, "confirmacao_reserva_homologacao": False}).status_code == 422
    with patch("app.services.fiscal_nfse_controle.montar_dps_local", side_effect=ValueError("Falha sintética")):
        assert client.post(path, json=payload).status_code == 409
    assert db.query(NumeracaoDpsDB).one().proximo_numero == 7
    assert db.query(DpsLocalDB).count() == 0
    assert client.post(path, json=payload).status_code == 200
    db.add(EmpresaUsuarioDB(empresa_id=2, usuario_id=1, papel="ADMIN", ativo=True))
    db.commit()
    api.dependency_overrides[get_current_tenant] = lambda: TenantContext(empresa_id=2, user_id=1)
    assert client.get(path).status_code == 404
    assert client.post(path, json=payload).status_code == 404
    other = client.get("/fiscal/nfse/controle-homologacao").json()
    assert other["empresa_id"] == 2 and other["registros"] == [] and other["serie"] is None


def test_nfse_reserva_endereco_incompleto_sem_consumir_numero(fiscal, monkeypatch):
    from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
    payload = instalar_controle_nfse(fiscal, monkeypatch)
    db, _, _, _, client = fiscal
    assert numerar_nfse(client).status_code == 200
    db.get(ClienteDB, 1).cidade = "Santos"
    db.commit()
    prep = client.get("/fiscal/vendas/1/nfse/preparacao").json()
    payload["revisao"] = dados_revisao_nfse(prep)
    resp = client.post("/fiscal/vendas/1/nfse/dps-local", json=payload)
    assert resp.status_code == 409
    assert db.query(NumeracaoDpsDB).one().proximo_numero == 7
    assert db.query(DpsLocalDB).count() == 0


def test_nfse_reserva_perda_de_resposta_retorna_original_e_integridade(fiscal, monkeypatch):
    from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
    payload = instalar_controle_nfse(fiscal, monkeypatch)
    db, _, _, _, client = fiscal
    assert numerar_nfse(client, proximo=999999999999999).status_code == 200
    path = "/fiscal/vendas/1/nfse/dps-local"
    first = client.post(path, json=payload)
    assert first.status_code == 200, first.text
    assert client.post(path, json=payload).json() == first.json()
    assert db.query(NumeracaoDpsDB).one().proximo_numero == 1000000000000000
    row = db.query(DpsLocalDB).one()
    row.xml = b"adulterado"
    db.commit()
    assert client.post(path, json=payload).status_code == 409
    assert db.query(DpsLocalDB).count() == 1


def test_nfse_dps_locais_vendas_distintas_numeros_distintos(fiscal, monkeypatch):
    from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
    payload = instalar_controle_nfse(fiscal, monkeypatch)
    db, _, _, _, client = fiscal
    assert numerar_nfse(client, proximo=100).status_code == 200
    segunda = PedidoDB(id=2, empresa_id=1, numero="TESTE-2", cliente_id=1, status="ABERTO",
                       total=50, desconto=0, total_final=50, perfil_comercial="VAREJO")
    segunda.itens = [PedidoItemDB(id=3, empresa_id=1, tipo_item="SERVICO", servico_id=1,
                                 descricao="Serviço 2", unidade="HORA", quantidade=1,
                                 preco_unitario=50, desconto=0, subtotal=50)]
    db.add(segunda)
    db.commit()
    assert client.post("/fiscal/vendas/1/nfse/dps-local", json=payload).json()["numero"] == "100"
    payload["revisao"] = dados_revisao_nfse(client.get("/fiscal/vendas/2/nfse/preparacao").json())
    resp = client.post("/fiscal/vendas/2/nfse/dps-local", json=payload)
    assert resp.status_code == 200, resp.text
    assert resp.json()["numero"] == "101"
    assert db.query(NumeracaoDpsDB).one().proximo_numero == 102
    assert db.query(DpsLocalDB).count() == 2
