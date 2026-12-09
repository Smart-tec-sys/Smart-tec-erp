"""Regras Smart-tec verificadas em SQLite isolado, sem dados reais."""
import copy
from types import SimpleNamespace

import pytest

from app.models.empresa import EmpresaDB
from app.models.equivalencia_tecnica import EmpresaEquivalenciaTecnicaDB
from app.models.orcamento import OrcamentoDB, OrcamentoItemDB
from app.models.produto import ProdutoDB
from app.schemas.orcamento import OrcamentoInput
from app.services.composicao_comercial import calcular_itens
from app.services.rolo_receita import _perfil_motor_rolo, simular_rolo_catalogo
from app.services.rolo_simulacao import RoloSimulacaoInput
from app.services.rolo_smarttec_ativacao import ativar_regra_rolo_smarttec
from app.tenant.context import TenantContext
from test_rolo_picasso import picasso  # noqa: F401
from test_rolo_screen_importado_comercial import motor_screen, screen  # noqa: F401


@pytest.fixture
def regra(screen):
    db, produto = screen
    empresa = db.get(EmpresaDB, 1)
    cfg = copy.deepcopy(empresa.configuracoes)
    receita = cfg["receitas_rolo_v1"]["84:manual:BRANCO"]
    receita["acabamento"] = "BRANCO"
    for bitola, pid in (("32mm", 4120), ("38mm", 2673)):
        especificacao = receita["tubos"][bitola]
        especificacao["produto_id"] = pid
        db.add(ProdutoDB(id=pid, empresa_id=1, nome=f"TUBO {bitola}",
                         codigo_interno=especificacao["codigo_interno"], unidade_venda="ML",
                         tipo_produto="Componente", situacao="Ativo", custo_final=10))
    db.add_all([
        ProdutoDB(id=2724, empresa_id=1, nome="TUBO 41MM", codigo_interno="T41",
                  unidade_venda="ML", tipo_produto="Componente", situacao="Ativo", custo_final=18.65),
        ProdutoDB(id=2261, empresa_id=1, nome="ADAPTADOR ADEK", codigo_interno="02110900170",
                  unidade_venda="UN", tipo_produto="Componente", situacao="Ativo", custo_final=2.27),
    ])
    for cor, pid in (("BRANCO", 551), ("BEGE", 2277), ("CINZA", 2278), ("MARROM", 2279), ("PRETO", 560)):
        db.add(ProdutoDB(id=pid, empresa_id=1, nome=f"COMANDO JETTA {cor}",
                         codigo_interno=f"JETTA-{cor}", variacao_cor=cor, unidade_venda="KIT",
                         tipo_produto="Componente", situacao="Ativo", custo_final=34.73))
    empresa.configuracoes = cfg
    db.flush()
    resultado = ativar_regra_rolo_smarttec(db, 1)
    db.commit()
    return db, produto, resultado["adaptador_id"]


def simular(regra, largura, comando="CONVENCIONAL", quantidade=1):
    db, produto, _ = regra
    return simular_rolo_catalogo(db, produto, RoloSimulacaoInput(
        produto_id=84, largura=largura, altura=2, quantidade=quantidade,
        cor="BRANCO", acionamento="manual", comando_manual=comando,
    ), 1)


@pytest.mark.parametrize("largura,bitola", [
    (1.80, "32mm"), (1.81, "38mm"), (1.90, "38mm"), (1.91, "38mm"),
    (2.60, "38mm"), (2.61, "41mm"), (2.90, "41mm"),
])
def test_faixas_e_componentes(regra, largura, bitola):
    resultado = simular(regra, largura, quantidade=3)
    assert resultado["bitola_tecnica"] == bitola
    componentes = resultado["fabricacao_por_peca"]["componentes"]
    comandos = [c for c in componentes if c["categoria"] == "Comando"]
    adaptadores = [c for c in componentes if c["categoria"] == "Adaptador comando"]
    assert len(comandos) == 1 and comandos[0]["quantidade"] == 3
    assert len(adaptadores) == (1 if bitola == "41mm" else 0)
    if adaptadores:
        assert adaptadores[0]["quantidade"] == 6
        assert resultado["componentes_tecnicos"]["comando"]["bitola"] == "38mm"
        assert resultado["componentes_tecnicos"]["adaptador_comando"]["produto_id"] == regra[2]
        assert adaptadores[0]["custo_total"] == pytest.approx(6 * 3.34 * 1.0325, abs=.0001)


@pytest.mark.parametrize("largura", [2.91, 2.96])
def test_manual_exige_motor_acima_de_290(regra, largura):
    with pytest.raises(ValueError, match="motorização"):
        simular(regra, largura)


@pytest.mark.parametrize("cor,pid", [("BRANCO", 551), ("BEGE", 2277), ("CINZA", 2278),
                                     ("MARROM", 2279), ("PRETO", 560)])
def test_jetta_por_cor_sem_comando_duplicado(regra, cor, pid):
    db, _, _ = regra
    empresa = db.get(EmpresaDB, 1)
    cfg = copy.deepcopy(empresa.configuracoes)
    cfg["receitas_rolo_v1"]["84:manual:BRANCO"]["acabamento"] = cor
    empresa.configuracoes = cfg
    resultado = simular(regra, 2.61, "JETTA", 2)
    comandos = [c for c in resultado["fabricacao_por_peca"]["componentes"] if c["categoria"] == "Comando"]
    assert len(comandos) == 1 and comandos[0]["codigo"] == f"JETTA-{cor}"
    assert sum(c["produto_id"] == pid for c in resultado["receita"]["custos"]) == 1
    assert resultado["componentes_tecnicos"]["comando"]["bitola"] == "38mm"


def test_jetta_limite_acionamento_e_cor(regra):
    with pytest.raises(ValueError, match="somente acima"):
        simular(regra, 1.90, "JETTA")
    assert "JETTA" not in simular(regra, 1.90)["opcoes_comando_manual"]
    assert "JETTA" in simular(regra, 1.91)["opcoes_comando_manual"]
    with pytest.raises(ValueError, match="exclusivo"):
        db, produto, _ = regra
        simular_rolo_catalogo(db, produto, RoloSimulacaoInput(
            produto_id=84, largura=2, altura=2, quantidade=1, acionamento="motorizado",
            motor_produto_id=554, comando_manual="JETTA"), 1)


def test_persistencia_comando_e_preservacao_adek(regra):
    db, produto, adaptador_id = regra
    documento = SimpleNamespace(itens=[])
    calcular_itens(db, documento, OrcamentoInput(cliente_id=9100, itens=[{
        "produto_id": 84, "descricao": produto.nome, "unidade": "M2", "cor": "BRANCO",
        "largura": 2.61, "altura": 2, "quantidade": 2, "acionamento": "manual",
        "dados_tecnicos": {"rolo": {"comando_manual": "JETTA"}},
    }]), 1, OrcamentoItemDB)
    dados = documento.itens[0].dados_tecnicos["rolo"]
    assert dados["comando_manual"] == "JETTA"
    assert sum(c["codigo"] == "JETTA-BRANCO" for c in dados["fabricacao"]["componentes"]) == 1
    assert adaptador_id != 2261
    assert db.get(ProdutoDB, 2261).codigo_interno == "02110900170"
    assert ativar_regra_rolo_smarttec(db, 1)["adaptador_id"] == adaptador_id
    from app.models.pedido import PedidoParcelaDB
    from app.services import orcamento_service, pedido_service
    PedidoParcelaDB.__table__.create(db.get_bind(), checkfirst=True)
    orcamento = db.get(OrcamentoDB, 9100)
    orcamento.status = "APROVADO"
    orcamento.itens.append(documento.itens[0])
    db.commit()
    reaberto = orcamento_service.obter(db, 9100, TenantContext(empresa_id=1))
    linha = next(i for i in reaberto["itens"] if i["dados_tecnicos"].get("rolo"))
    assert linha["dados_tecnicos"]["rolo"]["comando_manual"] == "JETTA"
    venda = pedido_service.converter_orcamento(db, 9100, TenantContext(empresa_id=1))
    vendido = next(i for i in venda["itens"] if i["dados_tecnicos"].get("rolo"))
    assert vendido["dados_tecnicos"]["rolo"]["comando_manual"] == "JETTA"


def test_faixas_motor_nao_se_sobrepoem():
    base = {"torque_nm": 6, "tecnologia": "RF", "perfis_rolo": []}
    for bitola, minimo, maximo in [(41, 0, 2.9), (56, 2.9, 3.2)]:
        base["perfis_rolo"].append({
            "diametro_mm": bitola, "largura_min_m": minimo, "largura_max_m": maximo,
            "altura_max_m": 6, "capacidade_kg": 20, "peso_barra_kg": 1,
            "peso_estimado_kg_m2": .5, "familia_instalacao": "ROLO",
            "perfil_tubo": f"PERFIL{bitola}", "codigos_kit": ["KIT"],
            "origem": "Fonte técnica sintética para teste",
        })
    for largura, esperado in [(1.8, 41), (2.6, 41), (2.9, 41), (2.91, 56), (2.96, 56)]:
        assert _perfil_motor_rolo(base, largura, 2)["diametro"] == esperado


def test_motor_legado_sem_41mm_nao_e_oferecido_com_regra_smarttec(motor_screen):
    db, produto, motor = motor_screen
    empresa = db.get(EmpresaDB, 1)
    cfg = copy.deepcopy(empresa.configuracoes)
    cfg["regras_rolo_manual_v2"] = {"ativo": True}
    empresa.configuracoes = cfg
    entrada = RoloSimulacaoInput(
        produto_id=84, largura=1.2, altura=2, quantidade=1, cor="BRANCO",
        acionamento="motorizado", motor_produto_id=motor["produto_id"],
        kit_produto_id=produto._kit_teste,
    )
    with pytest.raises(ValueError, match="tubo 41 mm"):
        simular_rolo_catalogo(db, produto, entrada, 1)


def test_producao_respeita_comando_salvo_e_bloqueia_nao_homologado(regra):
    from app.services.producao_service import _calcular

    db, _, _ = regra
    empresa = db.get(EmpresaDB, 1)
    config = copy.deepcopy(empresa.configuracoes)
    config["etiquetas_resinadas_v1"] = {"ativo": True, "modelos": {"ROLO": 900001}}
    empresa.configuracoes = config
    db.add(ProdutoDB(id=900001, empresa_id=1, nome="Etiqueta de teste",
                     codigo_interno="ST-ETQ-RES-001", unidade_venda="UN", custo_final=1,
                     tipo_produto="Componente", situacao="Ativo"))
    db.flush()
    resultado, pendencias = _calcular(db, {
        "produto_id": 84, "modelo_tecnico": "ROLO", "acionamento": "MANUAL",
        "largura": 2.61, "altura": 2, "cor": "BRANCO",
        "dados_tecnicos": {"rolo": {"comando_manual": "JETTA"}},
    }, "VAREJO", 1)
    assert any(c["codigo"] == "JETTA-BRANCO" for c in resultado["fabricacao_por_peca"]["componentes"])
    assert any("homologacao" in p for p in pendencias)
