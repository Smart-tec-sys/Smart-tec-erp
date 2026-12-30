"""Alternativa salva, um orçamento, sem rede ou banco real."""
from copy import deepcopy
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.database import Base
from app.models.empresa import EmpresaDB
from app.models.cliente import ClienteDB
from app.models.fornecedor import FornecedorDB
from app.models.produto import ProdutoDB
from app.models.servico import ServicoDB
from app.models.orcamento import OrcamentoDB
from app.models.pedido import PedidoDB
from app.models.financeiro_cadastros import FormaPagamentoDB
from app.schemas.orcamento import OrcamentoInput, OrcamentoAlternativaInput
from app.services import orcamento_alternativa as a, orcamento_service as s
from app.services.catalogo_fornecedor import CHAVE_CATALOGOS
from app.services.composicao_comercial import calcular_itens
from app.tenant.context import TenantContext
from test_orcamento_pagamentos import compile_jsonb_sqlite  # noqa: F401

TENANT = TenantContext(empresa_id=1)


@pytest.fixture
def banco():
    engine = create_engine("sqlite://")
    names = ("empresas", "clientes", "funcionarios", "produtos", "fornecedores",
             "formas_pagamento", "servicos", "orcamentos", "orcamentos_itens", "orcamento_parcelas", "pedidos")
    Base.metadata.create_all(engine,tables=[Base.metadata.tables[n] for n in names])
    def oferta(pid,drive,preco):
        return dict(produto_id=pid, modalidade="FORNECEDOR_SOB_MEDIDA", unidade="M2",
                    area_minima_m2="1", preco_bruto=str(preco), cores=["BRANCO"], status="ATIVO",
                    acionamento=drive, codigo_fornecedor="TESTE")
    def cat(produtos):
        return {"condicao_padrao":"A_VISTA","condicoes_pagamento":{"A_VISTA":[]},
                "tabelas":{"V1":{"produtos":produtos}}}
    cfg={CHAVE_CATALOGOS:{"1":cat({"1":oferta(1,"MANUAL",85),"2":oferta(2,"MOTORIZADA",180)}),
                          "2":cat({"3":oferta(3,"MOTORIZADA",90)})}}
    with Session(engine) as db:
        db.add_all([EmpresaDB(id=1,nome="Teste",slug="teste",configuracoes=cfg),
                    EmpresaDB(id=2,nome="Outra",slug="outra"),
                    ClienteDB(id=1,empresa_id=1,nome="Cliente",tipo="Pessoa Física"),
                    FornecedorDB(id=1,empresa_id=1,nome="A",tipo="Jurídica",situacao="Ativo"),
                    FornecedorDB(id=2,empresa_id=1,nome="B",tipo="Jurídica",situacao="Ativo"),
                    FormaPagamentoDB(id=1,empresa_id=1,nome="Pix",tipo="PIX",disponivel_para="AMBOS",ativo=True)])
        for pid, nome in [(1,"Rolô Screen Manual"),(2,"Rolô Screen Motorizada"),(3,"Rolô outro")]:
            db.add(ProdutoDB(id=pid,empresa_id=1,nome=nome,tipo_produto="Produto Final",
                             modelo_tecnico="ROLO",unidade_venda="M²",situacao="Ativo"))
        db.commit()
        yield db
    engine.dispose()


def principal(db, transpasse=False):
    medidas=dict(quantidade=2,largura=.785,altura=2,dados_tecnicos={"instalacao_rolo":{"tipo":"TRANSPASSADA","largura_vao_m":"1,50","transpasse_cm":"7"}}) if transpasse else dict(quantidade=2,largura=1,altura=2)
    with patch.object(s,"_numero",return_value="1001"):
        return s.criar(db,OrcamentoInput(cliente_id=1,perfil_comercial="VAREJO",itens=[
            dict(produto_id=1,descricao="Rolô",cor="BRANCO",unidade="M²",acionamento="manual",**medidas),
            dict(tipo_item="SERVICO",descricao="Instalação",quantidade=1,preco_unitario=100),
        ],pagamento_alternativo={"desconto_avista_percentual":5,"parcelas_cartao":3}),TENANT)


def escolha(doc,dest=2):
    return OrcamentoAlternativaInput(acionamento="motorizado",itens=[{"item_id":doc["itens"][0]["id"],"produto_id":dest}])


def test_fornecedor_gera_dois_pdfs_sem_duplicar_ou_reprecificar_principal(banco):
    p=principal(banco,True)
    assert p["itens"][0]["descricao"]=="Rolô Screen Manual"
    assert p["total"]==633.8
    assert p["itens"][0]["dados_tecnicos"]["instalacao_rolo"]["transpasse_cm"]=="7"
    with patch("app.services.rolo_receita.simular_rolo_catalogo",side_effect=AssertionError("Produto comprado não usa motor industrial")):
        alt=a.gerar(banco,p["id"],TENANT,escolha(p))
        assert alt["proposta"]["numero"]==p["numero"]
        assert alt["proposta"]["total"]==1230.4
        assert alt["proposta"]["itens"][0]["descricao"]=="Rolô Screen Motorizada"
        assert alt["proposta"]["itens"][0]["dados_tecnicos"]["instalacao_rolo"]==p["itens"][0]["dados_tecnicos"]["instalacao_rolo"]
        assert alt["proposta"]["itens"][1]==p["itens"][1]
        assert s.obter(banco,p["id"],TENANT)["total"]==p["total"]
        assert banco.query(OrcamentoDB).count()==1
        assert banco.query(PedidoDB).count()==0
        assert a.consultar(banco,p["id"],TENANT)["vigente"]
        novo=a.aplicar(banco,p["id"],TENANT,alt["revisao"])
    assert novo["id"]==p["id"] and novo["numero"]==p["numero"] and novo["status"]=="EM_ABERTO"
    assert novo["total"]==alt["proposta"]["total"]
    assert [i["id"] for i in novo["itens"]]==[i["id"] for i in p["itens"]]
    assert banco.query(PedidoDB).count()==0 and banco.query(OrcamentoDB).count()==1
    assert a.consultar(banco,p["id"],TENANT) is None


def test_bloqueia_oferta_de_outro_fornecedor_e_preco_alterado(banco):
    p=principal(banco)
    with pytest.raises(ValueError,match="mesmo fornecedor"):
        a.gerar(banco,p["id"],TENANT,escolha(p,3))
    with pytest.raises(ValueError,match="empresa ativa"):
        a.gerar(banco,p["id"],TenantContext(empresa_id=2),escolha(p))
    alt=a.gerar(banco,p["id"],TENANT,escolha(p))
    emp=banco.get(EmpresaDB,1)
    cfg=deepcopy(emp.configuracoes)
    cfg[CHAVE_CATALOGOS]["1"]["tabelas"]["V1"]["produtos"]["2"]["preco_bruto"]="200"
    emp.configuracoes=cfg;banco.commit()
    with pytest.raises(ValueError,match="Preço ou composição"):
        a.aplicar(banco,p["id"],TENANT,alt["revisao"])
    assert s.obter(banco,p["id"],TENANT)["total"]==p["total"]


def test_invalida_alternativa_apos_edicao(banco):
    p=principal(banco)
    alt=a.gerar(banco,p["id"],TENANT,escolha(p))
    o=banco.get(OrcamentoDB,p["id"])
    o.observacao="Nova instrução";banco.commit()
    assert not a.consultar(banco,p["id"],TENANT)["vigente"]
    with pytest.raises(ValueError,match="mudou"):
        a.aplicar(banco,p["id"],TENANT,alt["revisao"])


def test_transpasse_rejeita_largura_incorreta(banco):
    entrada=OrcamentoInput(cliente_id=1,itens=[dict(produto_id=1,descricao="Rolô",cor="BRANCO",quantidade=2,largura=.75,altura=2,
                  dados_tecnicos={"instalacao_rolo":{"tipo":"TRANSPASSADA","largura_vao_m":"1.5","transpasse_cm":"7"}})])
    with pytest.raises(ValueError,match="Largura física"):
        calcular_itens(banco,SimpleNamespace(itens=[]),entrada,1,SimpleNamespace)


def test_parcelas_recalculadas_exatamente():
    base={"pagamento_parcelas":[{"valor":50},{"valor":50},{"valor":50}],"total_cliente_final":150}
    assert [p["valor"] for p in a._parcelas(base,Decimal("200.01"))]==[66.67]*3
    assert sum(Decimal(str(p["valor"])) for p in a._parcelas(base,Decimal("200.02")))==Decimal("200.02")

from test_rolo_acionamento import configurada, picasso  # noqa: E402,F401


def test_fabricacao_propria_simulacao_com_motor_e_kit_reais_da_fixture(configurada):
    db, p, _, _ = configurada
    Base.metadata.create_all(db.get_bind(), tables=[Base.metadata.tables[n] for n in ("fornecedores", "formas_pagamento", "orcamento_parcelas", "servicos")])
    db.add(ClienteDB(id=1, empresa_id=1, nome="Cliente", tipo="Pessoa Física"))
    db.commit()
    with patch.object(s, "_numero", return_value="1002"):
        original = s.criar(db, OrcamentoInput(cliente_id=1, perfil_comercial="VAREJO", itens=[
            dict(produto_id=p.id, descricao=p.nome, cor="AMENDOA", largura=1.3, altura=2,
                 quantidade=2, acionamento="manual", unidade="M2",
                 dados_tecnicos={"instalacao_rolo":{"tipo":"TRANSPASSADA","largura_vao_m":"2.53","transpasse_cm":"7"}})
        ]), TENANT)
    entrada = OrcamentoAlternativaInput(acionamento="motorizado", itens=[dict(
        item_id=original["itens"][0]["id"], produto_id=p.id,
        motor_produto_id=p._motores_teste["56mm"], kit_produto_id=p._kits_teste["56mm"])])
    alt = a.gerar(db, original["id"], TENANT, entrada)
    item = alt["proposta"]["itens"][0]
    assert item["produto_id"] == p.id and item["acionamento"] == "motorizado"
    assert item["dados_tecnicos"]["instalacao_rolo"] == original["itens"][0]["dados_tecnicos"]["instalacao_rolo"]
    assert alt["proposta"]["total"] > original["total"] > 0
    assert a.aplicar(db, original["id"], TENANT, alt["revisao"])["total"] == alt["proposta"]["total"]
    assert db.query(PedidoDB).count() == 0


GRUPO_PECAS = "2add7229-925b-4761-a075-02bd01846350"


def _individual(index, total=3, tipo="TRANSPASSADA"):
    return {"tipo": tipo, "modo": "INDIVIDUAL", "grupo": GRUPO_PECAS,
            "peca": index, "total_pecas": total, "largura_vao_m": "5.22",
            "transpasse_cm": "7" if tipo == "TRANSPASSADA" else "0"}


def test_pecas_individuais_compra_alternativa_preservam_medidas(banco):
    medidas = [(0.64, .95), (2.2, 2.1), (2.52, 2.35)]
    with patch.object(s, "_numero", return_value="1003"):
        doc = s.criar(banco, OrcamentoInput(cliente_id=1, perfil_comercial="VAREJO", itens=[
            dict(produto_id=1, descricao="Rolô Screen Manual", cor="BRANCO", unidade="M²", acionamento="manual",
                quantidade=1, largura=l, altura=h, dados_tecnicos={"instalacao_rolo":_individual(i)})
            for i,(l,h) in enumerate(medidas,1)]), TENANT)
    assert [(i["largura"], i["altura"]) for i in doc["itens"]] == medidas
    assert len(doc["itens"]) == 3 and all(i["quantidade"] == 1 for i in doc["itens"])
    # Preço mínimo individual por peça, não média da área do grupo.
    assert doc["total"] == pytest.approx(sum(max(1, l*h)*85*2 for l,h in medidas),abs=.02)
    alt = a.gerar(banco,doc["id"],TENANT,OrcamentoAlternativaInput(acionamento="motorizado",itens=[
        {"item_id":i["id"],"produto_id":2} for i in doc["itens"]]))
    assert [(i["largura"], i["altura"]) for i in alt["proposta"]["itens"]] == medidas
    assert [i["dados_tecnicos"]["instalacao_rolo"]["peca"] for i in alt["proposta"]["itens"]] == [1,2,3]
    atual = a.aplicar(banco,doc["id"],TENANT,alt["revisao"])
    assert atual["total"] == pytest.approx(sum(max(1,l*h)*180*2 for l,h in medidas),abs=.02)
    assert banco.query(OrcamentoDB).count() == 1 and banco.query(PedidoDB).count() == 0


@pytest.mark.parametrize("quantidade,largura,altura",[(2,1.0,2.0),(1,.07,2.0),(1,1.0,0),(1,1.0001,2)])
def test_peca_individual_invalida(banco, quantidade, largura, altura):
    entrada=OrcamentoInput(cliente_id=1,itens=[
        dict(produto_id=1,descricao="Rolô",cor="BRANCO",quantidade=quantidade,largura=largura,altura=altura,
             dados_tecnicos={"instalacao_rolo":_individual(1)})])
    with pytest.raises(ValueError,match="peça individual"):
        calcular_itens(banco,SimpleNamespace(itens=[]),entrada,1,SimpleNamespace)


def test_fabricacao_individual_sem_motor_compartilhado(configurada):
    db, p, _, _ = configurada
    Base.metadata.create_all(db.get_bind(), tables=[Base.metadata.tables[n] for n in ("fornecedores", "formas_pagamento", "orcamento_parcelas", "servicos")])
    db.add(ClienteDB(id=1, empresa_id=1, nome="Cliente", tipo="Pessoa Física"))
    db.commit()
    medidas=[(.9,.95),(1.3,2),(1.9,2.2)]
    with patch.object(s, "_numero", return_value="1004"):
        doc=s.criar(db,OrcamentoInput(cliente_id=1,perfil_comercial="VAREJO",itens=[
            dict(produto_id=p.id,descricao=p.nome,cor="AMENDOA",largura=l,altura=h,quantidade=1,acionamento="manual",
                 unidade="M2",dados_tecnicos={"instalacao_rolo":_individual(i)})
            for i,(l,h) in enumerate(medidas,1)]),TENANT)
    alt=a.gerar(db,doc["id"],TENANT,OrcamentoAlternativaInput(acionamento="motorizado",itens=[
        dict(item_id=item["id"],produto_id=p.id,motor_produto_id=p._motores_teste[bitola],kit_produto_id=p._kits_teste[bitola])
        for item,bitola in zip(doc["itens"],["41mm","56mm","70mm"])]))
    assert [i["dados_tecnicos"]["rolo"]["bitola"] for i in alt["proposta"]["itens"]] == ["41mm","56mm","70mm"]
    assert [(i["largura"],i["altura"]) for i in alt["proposta"]["itens"]] == medidas
    assert a.aplicar(db,doc["id"],TENANT,alt["revisao"])["total"] == alt["proposta"]["total"]


@pytest.mark.parametrize("origem,destino,drive,preco,descricao",[
    (2,1,"manual",70,"Instalação de Persianas"),
    (1,2,"motorizado",170,"Instalação de Persianas Motorizadas"),
])
def test_instalacao_alternativa_usa_cadastro_sem_alterar_principal(banco,origem,destino,drive,preco,descricao):
    for sid,nome,valor in [(1,"PERSIANA ROLÔ",70),(2,"INSTALAÇÃO DE PERSIANAS MOTORIZADAS",170)]:
        banco.add(ServicoDB(id=sid,empresa_id=1,codigo=f"INST{sid}",descricao=nome,categoria="Instalação",
                            unidade="UN",tipo_calculo="POR_UNIDADE",preco_venda=valor,custo=0,situacao="ATIVO"))
    banco.commit()
    source=banco.get(ServicoDB,origem)
    with patch.object(s,"_numero",return_value="1050"):
        original=s.criar(banco,OrcamentoInput(cliente_id=1,perfil_comercial="VAREJO",itens=[
            dict(produto_id=origem,descricao="Rolô",cor="BRANCO",unidade="M²",quantidade=4,largura=1,altura=2,
                 acionamento="motorizado" if origem==2 else "manual"),
            dict(tipo_item="SERVICO",servico_id=origem,descricao=source.descricao,quantidade=4,unidade="UN"),
            dict(tipo_item="SERVICO",descricao="Frete",quantidade=1,unidade="UN",preco_unitario=80),
        ]),TENANT)
    entrada=OrcamentoAlternativaInput(acionamento=drive,itens=[{
        "item_id":original["itens"][0]["id"],"produto_id":destino}])
    proposta=a.gerar(banco,original["id"],TENANT,entrada)
    i=proposta["proposta"]["itens"][1]
    assert i["servico_id"]==destino and i["descricao"]==descricao
    assert i["quantidade"]==4 and i["preco_unitario"]==preco and i["subtotal"]==preco*4
    assert proposta["proposta"]["itens"][2]==original["itens"][2]
    assert s.obter(banco,original["id"],TENANT)["itens"]==original["itens"]
    assert banco.query(OrcamentoDB).count()==1
    salvo=a.aplicar(banco,original["id"],TENANT,proposta["revisao"])
    assert salvo["itens"][1]["servico_id"]==destino and salvo["itens"][1]["subtotal"]==preco*4


def test_instalacao_faltante_ou_de_outra_empresa_nao_copia_preco(banco):
    banco.add(ServicoDB(id=1,empresa_id=1,codigo="MOT",descricao="INSTALAÇÃO DE PERSIANAS MOTORIZADAS",
                         categoria="Instalação",unidade="UN",tipo_calculo="POR_UNIDADE",preco_venda=170,custo=0,situacao="ATIVO"))
    banco.add(ServicoDB(id=2,empresa_id=2,codigo="MAN",descricao="INSTALAÇÃO DE PERSIANAS",
                         categoria="Instalação",unidade="UN",tipo_calculo="POR_UNIDADE",preco_venda=1,custo=0,situacao="ATIVO"))
    banco.commit()
    with patch.object(s,"_numero",return_value="1051"):
        original=s.criar(banco,OrcamentoInput(cliente_id=1,perfil_comercial="VAREJO",itens=[
            dict(produto_id=2,descricao="Rolô",cor="BRANCO",unidade="M²",quantidade=1,largura=1,altura=2,acionamento="motorizado"),
            dict(tipo_item="SERVICO",servico_id=1,descricao="INSTALAÇÃO DE PERSIANAS MOTORIZADAS",quantidade=1,unidade="UN"),
        ]),TENANT)
    for servicos in ([],[{"item_id":original["itens"][1]["id"],"servico_id":2}]):
        entrada=OrcamentoAlternativaInput(acionamento="manual",itens=[{"item_id":original["itens"][0]["id"],"produto_id":1}],servicos=servicos)
        with pytest.raises(ValueError,match="serviço de instalação correspondente"):
            a.gerar(banco,original["id"],TENANT,entrada)
    assert a.consultar(banco,original["id"],TENANT) is None
