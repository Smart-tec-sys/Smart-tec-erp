"""Romana Teto comercial: dados sintéticos, sem banco, rede ou aprovação de insumos reais."""
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.models.empresa import EmpresaDB
from app.schemas.orcamento import OrcamentoInput, RomanaTetoSimulacaoInput
from app.services.composicao_comercial import calcular_itens
from app.services.romana_teto_receita import CHAVE_RECEITAS, COMPONENTES_MANUAL_BASTAO
from app.services.romana_teto_simulacao import simular_romana_teto_catalogo


CHAVE = "4175:manual_bastao:BRANCO"


def dinheiro(valor):
    return Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def produto(**alteracoes):
    dados = dict(
        id=4175, empresa_id=1, nome="ROMANA TETO TESTE SINTETICO",
        modelo_tecnico="ROMANA_TETO", modelo="", grupo_tecnico="PERSIANA",
        familia_tecnica="ROMANA_TETO_TESTE", cor="BRANCO",
        unidade_venda="M²", situacao="ATIVO", status_comercial="ATIVO",
        custo_final=999, valor_custo=999, valor_venda=999,
    )
    return SimpleNamespace(**(dados | alteracoes))


def receita():
    # IDs fictícios, exceto a guia 667 exigida pelo contrato do motor.
    componentes = {
        nome: dict(produto_id=10000 + indice, origem="TESTE_SINTETICO",
                   unidade_tecnica=unidade, validado=True,
                   preco_compra="1.00", unidades_por_compra="1",
                   ipi_percentual="0")
        for indice, (nome, unidade) in enumerate(COMPONENTES_MANUAL_BASTAO.items())
    }
    componentes["guia_corda"]["produto_id"] = 667
    return {
        "status": "APROVADA", "componentes": componentes,
        "custos_industriais_complementares": {
            "homologado": True, "origem": "TESTE_SINTETICO_SEM_APROVACAO_REAL",
            "itens": [{"nome": "mao_de_obra_sintetica", "valor": "10.00",
                       "base": "POR_MODULO"}],
        },
    }


def banco(receita_configurada=None, **produto_campos):
    p = produto(**produto_campos)
    empresa = SimpleNamespace(
        id=1, status="ATIVA",
        configuracoes={CHAVE_RECEITAS: {
            CHAVE: deepcopy(receita_configurada if receita_configurada is not None else receita())
        }},
    )
    db = MagicMock()
    consulta_empresa, consulta_produto = MagicMock(), MagicMock()
    consulta_empresa.filter_by.return_value.one_or_none.return_value = empresa
    consulta_produto.filter.return_value.first.return_value = p
    consulta_produto.filter_by.return_value.one_or_none.return_value = p
    db.query.side_effect = lambda modelo: consulta_empresa if modelo is EmpresaDB else consulta_produto
    db.get.return_value = empresa
    for operacao in (db.commit, db.flush, db.add):
        operacao.side_effect = AssertionError("Teste comercial não deve persistir em banco.")
    return db, empresa, p


def entrada(**alteracoes):
    return RomanaTetoSimulacaoInput(**(
        dict(produto_id=4175, largura_modulo_m=.70, comprimento_avanco_m=5,
             quantidade_modulos=1, acionamento="MANUAL_BASTAO",
             comprimento_bastao_m=1.50, cor="BRANCO", perfil_comercial="VAREJO")
        | alteracoes
    ))


def dados_item(**alteracoes):
    return dict(
        tipo_item="PRODUTO", produto_id=4175, descricao="Romana Teto sintética",
        modelo_tecnico="ROMANA_TETO", unidade="M²", quantidade=16,
        largura=.70, altura=5, area=999, preco_unitario=999, subtotal=999,
        preco_unitario_manual=False, cor="BRANCO", acionamento="MANUAL_BASTAO",
        ambiente="Sala sintética", observacao_item="Preservar observação",
        dados_tecnicos={"marca_teste": "preservar", "romana_teto": {
            "acionamento": "MANUAL_BASTAO", "comprimento_bastao_m": 1.75,
        }},
    ) | alteracoes


def calcular_documento(db, item, documento=None, oferta=None):
    documento = documento or SimpleNamespace(itens=[])
    dados = OrcamentoInput(cliente_id=1, perfil_comercial="VAREJO", itens=[item])
    with patch("app.services.catalogo_fornecedor.localizar_catalogo_fornecedor", return_value=oferta):
        calcular_itens(db, documento, dados, 1, SimpleNamespace)
    return documento


@pytest.mark.parametrize("perfil,multiplicador", [
    ("DECORADOR", Decimal("1.5")), ("VAREJO", Decimal("2")),
    ("CONSUMIDOR_FINAL", Decimal("2.5")),
])
def test_receita_completa_precifica_custo_industrial_sem_fallback(perfil, multiplicador):
    db, empresa, p = banco()
    antes = deepcopy(empresa.configuracoes), deepcopy(vars(p))
    r = simular_romana_teto_catalogo(db, p, entrada(perfil_comercial=perfil), 1)
    composicao = r["receita_romana_teto"]["composicao"]
    assert r["preco_disponivel"]
    assert composicao["status"] == "CUSTO_INDUSTRIAL_CALCULADO"
    assert not r["receita_romana_teto"]["pendencias"]
    assert dinheiro(composicao["custo_complementar"]) == Decimal("10.00")
    assert dinheiro(composicao["custo_industrial"]) == dinheiro(
        Decimal(str(composicao["custo_materiais"])) + Decimal("10")
    )
    industrial = Decimal(str(composicao["custo_industrial"]))
    assert r["subtotal"] == dinheiro(industrial * multiplicador)
    assert Decimal(str(r["preco_unitario"])) == (
        industrial / Decimal("3.5") * multiplicador
    ).quantize(Decimal(".0001"), rounding=ROUND_HALF_UP)
    assert (empresa.configuracoes, vars(p)) == antes
    db.commit.assert_not_called()
    db.flush.assert_not_called()


@pytest.mark.parametrize("quantidade,custo,subtotal", [
    (1, Decimal("248.28"), Decimal("372.42")),
    (2, Decimal("496.56"), Decimal("744.84")),
])
def test_composicao_branca_bastao_preco_automatico(quantidade, custo, subtotal):
    config = receita()
    valores = {
        "tecido": (137.02, 3, 3.25), "trilho": (5.7583, 1, 0),
        "vareta": (2.4333, 1, 0), "deslizante": (.17, 1, 0),
        "tampa_vareta": (.41, 1, 0), "base_conica": (13.5133, 1, 0),
        "tampa_base": (.58, 1, 0), "guia_corda": (.30, 1, 9.75),
        "argola": (21.50, 100, 0), "puxador": (10.52, 1, 0),
        "espaguete_25": (262.83, 620, 0), "espaguete_30": (292.90, 485, 0),
        "rolete_bastao": (72.35, 6, 0), "tampa_rolete": (.92, 1, 3.25),
        "gancho_acionamento": (.70, 1, 0),
    }
    for nome, (preco, unidades, ipi) in valores.items():
        config["componentes"][nome].update(
            preco_compra=preco, unidades_por_compra=unidades, ipi_percentual=ipi,
        )
    config["componentes"]["argola"]["referencia"] = "1121"
    config["componentes"]["rolete_bastao"].update(referencia="AC635", cor="BRANCO")
    config["componentes"]["tampa_rolete"]["referencia_rolete"] = "AC635"
    config["custos_industriais_complementares"]["itens"][0]["valor"] = "0"
    db, _, p = banco(config)
    resultado = simular_romana_teto_catalogo(db, p, entrada(
        largura_modulo_m=.93, comprimento_avanco_m=2.47,
        quantidade_modulos=quantidade, perfil_comercial="DECORADOR",
    ), 1)
    assert resultado["preco_disponivel"]
    assert resultado["custo_tecnico"] == custo
    assert resultado["preco_unitario"] == Decimal("162.1262")
    assert resultado["subtotal"] == subtotal
    itens = {i["componente"]: i for i in resultado["receita_romana_teto"]["composicao"]["itens"]}
    assert itens["guia_corda"]["quantidade"] == 16 * quantidade
    assert itens["rolete_bastao"]["quantidade"] == 1.5 * quantidade
    assert itens["tampa_rolete"]["quantidade"] == quantidade


@pytest.mark.parametrize("avanco,area_real,area_faturavel", [(5, "56", "56"), (.70, "7.84", "24")])
def test_dezesseis_modulos_escalam_custos_uma_vez_e_aplicam_minimo_por_peca(avanco, area_real, area_faturavel):
    db, _, p = banco()
    um = simular_romana_teto_catalogo(db, p, entrada(comprimento_avanco_m=avanco), 1)
    muitos = simular_romana_teto_catalogo(db, p, entrada(
        comprimento_avanco_m=avanco, quantidade_modulos=16, desconto=7.35,
    ), 1)
    assert Decimal(str(muitos["area_real_m2"])) == Decimal(area_real)
    assert Decimal(str(muitos["area_faturavel_m2"])) == Decimal(area_faturavel)
    a, b = (r["receita_romana_teto"]["composicao"] for r in (um, muitos))
    materiais_sem_arredondamento = sum(
        Decimal(str(item["quantidade"])) * Decimal(str(item["custo_unitario"]))
        for item in b["itens"]
    )
    industrial_esperado = dinheiro(materiais_sem_arredondamento + Decimal("160"))
    assert dinheiro(b["custo_industrial"]) == industrial_esperado
    assert muitos["subtotal"] == dinheiro(industrial_esperado * 2 - Decimal("7.35"))
    if avanco == .70:
        assert industrial_esperado != dinheiro(Decimal(str(a["custo_industrial"])) * 16), (
            "O custo de um módulo arredondado antes da escala perde centavos."
        )
    for componente_um, componente_muitos in zip(a["itens"], b["itens"], strict=True):
        assert componente_um["produto_id"] == componente_muitos["produto_id"]
        assert componente_muitos["quantidade"] == pytest.approx(componente_um["quantidade"] * 16)


def test_cor_sem_receita_nao_reutiliza_branco_nem_custo_cadastrado():
    db, _, p = banco()
    r = simular_romana_teto_catalogo(db, p, entrada(cor="CINZA"), 1)
    assert not r["preco_disponivel"]
    assert r["preco_unitario"] == 0
    assert r["subtotal"] == 0
    assert r["receita_romana_teto"]["chave"] == "4175:manual_bastao:CINZA"
    assert "receita_nao_configurada_para_cor_e_acionamento" in r["receita_romana_teto"]["pendencias"]


@pytest.mark.parametrize("mudanca", ["sem_complemento", "sem_aprovacao", "componente_ausente"])
def test_receita_incompleta_permite_apenas_preco_comercial_manual(mudanca):
    config = receita()
    if mudanca == "sem_complemento":
        config.pop("custos_industriais_complementares")
    elif mudanca == "sem_aprovacao":
        config["status"] = "PENDENTE"
    else:
        config["componentes"].pop("vareta")
    db, _, p = banco(config)
    r = simular_romana_teto_catalogo(db, p, entrada(), 1)
    assert not r["preco_disponivel"]
    with pytest.raises(ValueError, match="Romana Teto"):
        calcular_documento(db, dados_item(preco_unitario_manual=False))
    item = calcular_documento(db, dados_item(preco_unitario_manual=True, preco_unitario=125)).itens[0]
    assert item.preco_unitario == Decimal("125")
    assert item.subtotal == Decimal("7000")
    esperado = simular_romana_teto_catalogo(db, p, entrada(quantidade_modulos=16, comprimento_bastao_m=1.75), 1)
    assert item.dados_tecnicos["romana_teto"]["resultado"]["composicao"] == esperado["receita_romana_teto"]["composicao"]
    assert item.dados_tecnicos["comercial"]["preco_unitario_manual"] is True
    with pytest.raises(ValueError, match="Romana Teto"):
        calcular_documento(db, dados_item(preco_unitario_manual=True, preco_unitario=0))


def test_duas_pecas_decorador_preco_manual_com_receita_parcial():
    config = receita()
    faltantes = {"tampa_base", "guia_corda", "argola", "puxador",
                 "rolete_bastao", "tampa_rolete", "gancho_acionamento"}
    for nome in faltantes:
        config["componentes"].pop(nome)
    config["status"] = "PENDENTE"
    config["acionamento_tecnico"] = {"validado": False}
    config.pop("custos_industriais_complementares")
    db, _, p = banco(config)
    simulacao = simular_romana_teto_catalogo(db, p, entrada(
        largura_modulo_m=.93, comprimento_avanco_m=2.47,
        quantidade_modulos=2, perfil_comercial="DECORADOR",
    ), 1)
    assert simulacao["area_faturavel_m2"] == pytest.approx(4.5942)
    assert not simulacao["preco_disponivel"]
    assert set(simulacao["receita_romana_teto"]["composicao"]["pendencias"]) == faltantes
    item = dados_item(quantidade=2, largura=.93, altura=2.47,
                      preco_unitario=100, preco_unitario_manual=True,
                      dados_tecnicos={"romana_teto": {
                          "acionamento": "MANUAL_BASTAO", "comprimento_bastao_m": 1.5,
                      }})
    documento = SimpleNamespace(itens=[])
    dados = OrcamentoInput(cliente_id=1, perfil_comercial="DECORADOR", itens=[item])
    with patch("app.services.catalogo_fornecedor.localizar_catalogo_fornecedor", return_value=None):
        calcular_itens(db, documento, dados, 1, SimpleNamespace)
    assert documento.itens[0].preco_unitario == Decimal("100")
    assert documento.itens[0].subtotal == Decimal("459.42")
    assert documento.itens[0].dados_tecnicos["comercial"]["preco_unitario_manual"] is True
    db.commit.assert_not_called()
    db.flush.assert_not_called()


def test_preco_manual_nao_substitui_receita_de_outra_cor():
    db, _, _ = banco()
    with pytest.raises(ValueError, match="Romana Teto"):
        calcular_documento(db, dados_item(cor="CINZA", preco_unitario_manual=True))


def test_fabricacao_manual_supervisionada_nao_contorna_homologacao():
    from app.services import producao_service
    peca = SimpleNamespace(id=1, pedido_item_id=10, modo_fabricacao="MANUAL_SUPERVISIONADA")
    ordem = SimpleNamespace(empresa_id=1, pecas=[peca], snapshot={
        "itens": [{"id": 10, "produto_id": 4175}], "perfil_comercial": "VAREJO",
    })
    with patch.object(producao_service, "_validar_composicao_manual", return_value=({}, [])):
        _, pendencias = producao_service.avaliar(None, ordem)
    assert any("bloqueada para fabricação" in p for p in pendencias)


def test_largura_com_trilho_central_pendente_continua_bloqueada():
    db, _, p = banco()
    r = simular_romana_teto_catalogo(db, p, entrada(largura_modulo_m=1.21), 1)
    assert not r["preco_disponivel"]
    assert "avaliacao_trilho_central" in r["receita_romana_teto"]["pendencias"]


@pytest.mark.parametrize("produto_campos,payload", [
    ({"empresa_id": 2}, {}), ({}, {"produto_id": 9999}),
])
def test_isolamento_de_empresa_e_identidade_do_produto(produto_campos, payload):
    db, _, p = banco(**produto_campos)
    with pytest.raises(ValueError, match="incompativel"):
        simular_romana_teto_catalogo(db, p, entrada(**payload), 1)
    db.commit.assert_not_called()


def test_salvamento_recalcula_e_preserva_snapshot_e_entradas():
    db, _, p = banco()
    origem = dados_item()
    esperado = simular_romana_teto_catalogo(db, p, entrada(
        quantidade_modulos=16, comprimento_bastao_m=1.75,
    ), 1)
    item = calcular_documento(db, origem).itens[0]
    assert item.area == pytest.approx(56)
    assert item.preco_unitario == esperado["preco_unitario"]
    assert item.subtotal == esperado["subtotal"]
    assert item.cor == "BRANCO"
    assert item.ambiente == "Sala sintética"
    assert item.observacao_item == "Preservar observação"
    assert item.dados_tecnicos["marca_teste"] == "preservar"
    tecnico = item.dados_tecnicos["romana_teto"]
    assert tecnico["comprimento_bastao_m"] == 1.75
    resultado = tecnico["resultado"]
    assert resultado["receita_chave"] == CHAVE
    assert resultado["composicao"] == esperado["receita_romana_teto"]["composicao"]
    assert resultado["fabricacao_por_modulo"] == esperado["fabricacao_por_modulo"]
    assert resultado["origem_preco"] == esperado["origem_preco"]
    assert origem["dados_tecnicos"]["romana_teto"].get("resultado") is None


def test_historico_sem_recalculo_preserva_preco_e_snapshot():
    db, _, _ = banco()
    documento = calcular_documento(db, dados_item())
    anterior = documento.itens[0]
    anterior.id = 42
    antes = deepcopy(vars(anterior))
    payload = dados_item(id=42, recalcular=False, area=anterior.area,
                         preco_unitario=float(anterior.preco_unitario),
                         subtotal=float(anterior.subtotal))
    with patch("app.services.romana_teto_simulacao.simular_romana_teto_catalogo",
               side_effect=AssertionError("Histórico não pode recalcular.")):
        calcular_documento(db, payload, documento)
    assert documento.itens[0] is anterior
    assert vars(anterior) == antes


def test_oferta_fornecedor_preserva_precedencia_sobre_receita_industrial():
    db, _, _ = banco()
    oferta = dict(
        fornecedor_id=42, tabela_id="TABELA_SINTETICA", condicao="A_VISTA",
        descontos=[20], preco_bruto="200", unidade="M2", area_minima_m2="1.5",
        modalidade="FORNECEDOR_SOB_MEDIDA", cores=["BRANCO"],
    )
    with patch("app.services.romana_teto_simulacao.simular_romana_teto_catalogo",
               side_effect=AssertionError("Oferta de fornecedor não usa receita industrial.")):
        item = calcular_documento(db, dados_item(), oferta=oferta).itens[0]
    assert item.preco_unitario == Decimal("320.00")
    assert item.subtotal == Decimal("17920.00")
    assert item.calculo_producao_status == "FORNECEDOR_PRONTO"
    assert item.dados_tecnicos["tipo_fornecimento"] == "FORNECEDOR_SOB_MEDIDA"
    assert item.dados_tecnicos["fornecedor"]["tabela_id"] == "TABELA_SINTETICA"
    assert "romana_teto" not in item.dados_tecnicos


def test_catalogo_expoe_cores_da_receita_sem_inventar_variantes_ou_alterar_cor():
    from app.routes.produto import _catalogo_romana_teto_comercial
    from app.tenant.context import TenantContext
    db, empresa, p = banco(cor=None)
    empresa.configuracoes[CHAVE_RECEITAS]["4175:manual_bastao:CINZA"] = receita()
    empresa.configuracoes[CHAVE_RECEITAS]["4176:manual_bastao:BEGE"] = receita()
    empresa.configuracoes[CHAVE_RECEITAS]["invalida"] = receita()
    antes = deepcopy(empresa.configuracoes), deepcopy(vars(p))
    catalogo = _catalogo_romana_teto_comercial(db, TenantContext(empresa_id=1), [p])
    assert len(catalogo) == 1
    assert catalogo[0]["id"] == 4175
    assert catalogo[0]["cor"] is None
    assert catalogo[0]["romana_teto_cores_disponiveis"] == ["BRANCO", "CINZA"]
    assert (empresa.configuracoes, vars(p)) == antes


@pytest.mark.parametrize("detalhe", [False, True])
def test_listagem_e_detalhe_preservam_enriquecimento_romana_e_fornecedor(detalhe):
    from app.routes import produto as rotas
    from app.tenant.context import TenantContext
    db, _, p = banco(cor=None)
    oferta = {"fornecedor_nome": "FORNECEDOR SINTETICO", "cores": ["VERDE"]}

    def enriquecer_fornecedor(db_atual, empresa_id, produtos):
        assert db_atual is db and empresa_id == 1
        return [dict(item, oferta_fornecedor=oferta) for item in produtos]

    with patch.object(rotas, "get_all", return_value=[p]), \
         patch.object(rotas, "get_by_id", return_value=p), \
         patch("app.services.catalogo_fornecedor.enriquecer_catalogo_fornecedores",
               side_effect=enriquecer_fornecedor):
        tenant = TenantContext(empresa_id=1)
        r = (rotas.buscar_por_id(4175, db, tenant) if detalhe
             else rotas.listar(0, 100, db, tenant)[0])
    assert r["romana_teto_cores_disponiveis"] == ["BRANCO"]
    assert r["oferta_fornecedor"] == oferta


@pytest.mark.parametrize("manual", [False, True])
def test_snapshot_reabre_em_orm_sqlite_em_memoria_com_dezesseis_pecas(manual):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.ext.compiler import compiles
    from app.database import Base
    from app.models.cliente import ClienteDB  # noqa: F401
    from app.models.produto import ProdutoDB
    from app.models.orcamento import OrcamentoDB, OrcamentoItemDB

    @compiles(JSONB, "sqlite")
    def sqlite_jsonb(tipo, compiler, **kwargs):
        return "JSON"

    motor = create_engine("sqlite://", poolclass=StaticPool)
    nomes = ["empresas", "funcionarios", "clientes", "produtos", "servicos",
             "orcamentos", "orcamentos_itens", "parceiros_comerciais", "representantes"]
    Base.metadata.create_all(motor, tables=[Base.metadata.tables[n] for n in nomes])
    try:
        with Session(motor) as db:
            config = receita()
            if manual:
                config.pop("custos_industriais_complementares")
            db.add(EmpresaDB(id=1, nome="Empresa sintética", slug="romana-teto-teste",
                            configuracoes={CHAVE_RECEITAS: {CHAVE: config}}))
            p = ProdutoDB(id=4175, empresa_id=1, nome="ROMANA TETO TESTE SINTETICO",
                          modelo_tecnico="ROMANA_TETO", unidade_venda="M²",
                          situacao="ATIVO", status_comercial="ATIVO",
                          custo_final=999, valor_custo=999, valor_venda=999)
            db.add(p)
            db.commit()
            configuracao_antes = deepcopy(db.get(EmpresaDB, 1).configuracoes)
            dados = OrcamentoInput(cliente_id=None, perfil_comercial="VAREJO",
                                   itens=[dados_item(preco_unitario_manual=manual, preco_unitario=125)])
            documento = OrcamentoDB(numero="SINTETICO-ROMANA-TETO-16", empresa_id=1)
            calcular_itens(db, documento, dados, 1, OrcamentoItemDB)
            db.add(documento)
            db.commit()
            item_id = documento.itens[0].id
            snapshot = deepcopy(documento.itens[0].dados_tecnicos)
            subtotal = documento.itens[0].subtotal
            db.expunge_all()
            reaberto = db.get(OrcamentoItemDB, item_id)
            assert reaberto.produto_id == 4175
            assert reaberto.quantidade == 16
            assert reaberto.cor == "BRANCO"
            assert float(reaberto.largura) == pytest.approx(.70)
            assert reaberto.altura == 5
            assert reaberto.area == 56
            assert reaberto.subtotal == subtotal
            assert reaberto.dados_tecnicos == snapshot
            assert snapshot["romana_teto"]["resultado"]["receita_chave"] == CHAVE
            industrial = snapshot["romana_teto"]["resultado"]["composicao"]["custo_industrial"]
            if manual:
                assert industrial is None
                assert reaberto.preco_unitario == 125
                assert reaberto.subtotal == 7000
                editado = dados_item(id=item_id, recalcular=True, largura=1, altura=1,
                                     preco_unitario_manual=True, preco_unitario=125)
                documento = db.get(OrcamentoDB, documento.id)
                calcular_itens(db, documento, OrcamentoInput(itens=[editado]), 1, OrcamentoItemDB)
                db.commit()
                db.expire_all()
                item_editado = db.get(OrcamentoItemDB, item_id)
                assert item_editado.preco_unitario == 125
                assert item_editado.subtotal == 3000
            else:
                assert industrial > 0
            assert db.get(EmpresaDB, 1).configuracoes == configuracao_antes
    finally:
        motor.dispose()
