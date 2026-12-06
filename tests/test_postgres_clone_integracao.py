"""Functional tests for the disposable PostgreSQL migration clone.

Run only after explicitly setting SMARTTEC_PG_CLONE_INTEGRATION=1.
Every test runs inside an externally owned transaction that is rolled back.
"""

import os
from uuid import uuid4

import pytest

if os.getenv("SMARTTEC_PG_CLONE_INTEGRATION") != "1":
    pytest.skip(
        "Requires explicit authorization to write temporary rows to the PostgreSQL clone.",
        allow_module_level=True,
    )

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

_DATABASE_URL = (
    "postgresql+psycopg2://teste_restauracao@127.0.0.1:55432/"
    "teste_restore_smarttec_migrations_20261107"
)
if os.getenv("SMARTTEC_PG_CLONE_INTEGRATION") == "1":
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["DATABASE_URL"] = _DATABASE_URL

from app.models.classificacao_tecnica_produto import ClassificacaoTecnicaProdutoDB
from app.models.cliente import ClienteDB
from app.models.empresa import EmpresaDB
from app.models.equivalencia_tecnica import EmpresaEquivalenciaTecnicaDB
from app.models.orcamento import OrcamentoDB, OrcamentoItemDB
from app.models.pedido import PedidoDB, PedidoItemDB
from app.models.produto import ProdutoDB
from app.models.produto_historico import ProdutoHistoricoAlteracaoDB
from app.models.producao import ComponenteProducaoDB, OrdemProducaoDB, PecaProducaoDB, RevisaoFichaProducaoDB
from app.models.servico import ServicoDB
from app.schemas.cliente import ClienteReclassificarRevenda
from app.schemas.produto import ProdutoCreate, ProdutoUpdate
from app.schemas.servico import ServicoInput
from app.services import cliente_service, produto_service, producao_service, servico_service
from app.services.producao_documentos import etiqueta_da_peca, etiquetas_lote_html
from app.tenant.context import TenantContext
from app.settings import producao_v1_habilitada


_TARGET = {
    "database": "teste_restore_smarttec_migrations_20261107",
    "host": "127.0.0.1",
    "port": 55432,
    "role": "teste_restauracao",
    "oid": 24576,
}
_TABLES = (
    "produtos",
    "clientes",
    "servicos",
    "parceiros_comerciais",
    "cliente_reclassificacoes",
    "orcamentos",
    "orcamentos_itens",
    "pedidos",
    "pedidos_itens",
    "ordens_producao",
    "producao_pecas",
    "producao_componentes",
    "producao_revisoes_ficha",
    "produtos_historico_alteracoes",
    "empresa_equivalencias_tecnicas",
)

def _assert_target(connection):
    row = connection.execute(
        text(
            """
            SELECT current_database(), host(inet_server_addr()), inet_server_port(),
                   current_user, (SELECT oid FROM pg_database
                                  WHERE datname = current_database())
            """
        )
    ).one()
    actual = {
        "database": row[0],
        "host": row[1],
        "port": row[2],
        "role": row[3],
        "oid": row[4],
    }
    assert actual == _TARGET, f"Refusing non-target PostgreSQL database: {actual!r}"


def _snapshot(engine):
    snapshot = {}
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN TRANSACTION READ ONLY")
        try:
            _assert_target(connection)
            for table in _TABLES:
                count, digest = connection.execute(
                    text(
                        f"""
                        SELECT count(*),
                               md5(COALESCE(string_agg(
                                   to_jsonb(row_data)::text, E'\\n'
                                   ORDER BY to_jsonb(row_data)::text
                               ), ''))
                        FROM public.{table} AS row_data
                        """
                    )
                ).one()
                snapshot[table] = (count, digest)
        finally:
            connection.rollback()
    return snapshot


@pytest.fixture
def pg_clone():
    if producao_v1_habilitada():
        pytest.fail("Production V1 must remain disabled during PostgreSQL clone tests.")

    engine = create_engine(_DATABASE_URL, pool_pre_ping=True)
    before = _snapshot(engine)
    connection = engine.connect()
    session = None
    outer = None
    try:
        connection.exec_driver_sql("BEGIN TRANSACTION READ ONLY")
        _assert_target(connection)
        connection.rollback()

        outer = connection.begin()
        session = Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )
        membership = session.execute(
            text(
                """
                SELECT eu.empresa_id, eu.usuario_id
                FROM empresa_usuarios eu
                JOIN empresas e ON e.id = eu.empresa_id
                WHERE eu.ativo AND e.status = 'ATIVA'
                ORDER BY eu.empresa_id, eu.usuario_id
                LIMIT 1
                """
            )
        ).one()
        tenant = TenantContext(empresa_id=membership.empresa_id, user_id=membership.usuario_id)
        yield session, tenant
    finally:
        if session is not None:
            session.close()
        if outer is not None and outer.is_active:
            outer.rollback()
        connection.close()
        after = _snapshot(engine)
        engine.dispose()
        assert after == before, (
            "PostgreSQL clone differs after external ROLLBACK; "
            f"before={before!r}, after={after!r}"
        )


def _new_company(db):
    token = uuid4().hex[:12]
    company = EmpresaDB(
        nome=f"Empresa temporária de integração {token}",
        slug=f"pgint-{token}",
        status="ATIVA",
        configuracoes={},
    )
    db.add(company)
    db.flush()
    return company.id


def _new_document_number(prefix):
    return f"{prefix}{uuid4().hex[:12]}"


def _service_input(code, **changes):
    values = {
        "codigo": code,
        "descricao": "Serviço temporário de integração",
        "categoria": "Instalação",
        "unidade": "UN",
        "tipo_calculo": "POR_UNIDADE",
        "custo": 3,
        "preco_venda": 12,
        "comissao": None,
        "observacoes": "Somente teste",
        "situacao": "ATIVO",
        "faixas_altura": [],
    }
    values.update(changes)
    return ServicoInput(**values)


def test_schema_migrations_and_orm_contract(pg_clone):
    db, _ = pg_clone
    inspector = inspect(db.connection())
    expected_tables = {
        "classificacoes_tecnicas_produtos",
        "produtos_historico_alteracoes",
        "servicos",
        "cliente_reclassificacoes",
        "producao_componentes",
        "producao_revisoes_ficha",
    }
    assert expected_tables <= set(inspector.get_table_names(schema="public"))
    mapped_tables = (
        ClassificacaoTecnicaProdutoDB.__table__,
        ProdutoHistoricoAlteracaoDB.__table__,
        ServicoDB.__table__,
        OrdemProducaoDB.__table__,
        PecaProducaoDB.__table__,
        ComponenteProducaoDB.__table__,
        RevisaoFichaProducaoDB.__table__,
        OrcamentoItemDB.__table__,
        PedidoItemDB.__table__,
    )
    for model_table in mapped_tables:
        actual_columns = {
            column["name"]
            for column in inspector.get_columns(model_table.name, schema="public")
        }
        assert set(model_table.columns.keys()) <= actual_columns, model_table.name

    trigger_names = {
        row[0]
        for row in db.execute(
            text(
                """
                SELECT tgname FROM pg_trigger
                WHERE NOT tgisinternal
                  AND tgrelid IN (
                    'public.orcamentos_itens'::regclass,
                    'public.pedidos_itens'::regclass,
                    'public.producao_componentes'::regclass,
                    'public.producao_revisoes_ficha'::regclass
                  )
                """
            )
        )
    }
    assert {
        "definir_empresa_orcamento_item_servico",
        "definir_empresa_pedido_item_servico",
        "validar_componente_producao_empresa",
        "validar_revisao_producao_empresa",
    } <= trigger_names


def test_product_create_update_history_isolation_and_snapshots(pg_clone):
    db, tenant = pg_clone
    company_id = tenant.empresa_id
    classifications = {}
    for category in ("grupo_tecnico", "familia_tecnica", "modelo_tecnico"):
        names = [
            row[0]
            for row in db.query(ClassificacaoTecnicaProdutoDB.nome)
            .filter_by(empresa_id=company_id, tipo=category)
            .order_by(ClassificacaoTecnicaProdutoDB.nome_normalizado)
            .limit(2)
            .all()
        ]
        assert names, f"No canonical {category} values available in the clone."
        classifications[category] = names

    new_unit = db.query(ProdutoDB.unidade).filter(
        ProdutoDB.empresa_id == company_id,
        ProdutoDB.unidade.is_not(None),
        ProdutoDB.unidade != "",
    ).order_by(ProdutoDB.id).first()
    assert new_unit is not None, "No existing product unit available for the product update test."
    new_unit = new_unit[0]

    document_hashes_before = _snapshot(db.get_bind().engine)
    product = produto_service.create(
        db,
        ProdutoCreate(
            nome="Produto PostgreSQL temporário",
            grupo_tecnico=classifications["grupo_tecnico"][0],
            familia_tecnica=classifications["familia_tecnica"][0],
            modelo_tecnico=classifications["modelo_tecnico"][0],
            unidade_venda="UN",
            unidade_compra="UN",
            unidade_controle="UN",
            valor_custo=10,
            valor_venda=20,
            situacao="Ativo",
        ),
        tenant,
    )
    product_id = product.id
    equivalence = EmpresaEquivalenciaTecnicaDB(
        empresa_id=company_id,
        funcao_tecnica=f"PGINT_{uuid4().hex[:16]}",
        produto_id=product_id,
        prioridade=1,
        preferencial=True,
        ativo=True,
        configuracoes_locais={},
    )
    db.add(equivalence)
    db.flush()

    updated = produto_service.update(
        db,
        product_id,
        ProdutoUpdate(
            nome="Produto PostgreSQL temporário editado",
            descricao="Descrição atualizada para integração",
            grupo_tecnico=classifications["grupo_tecnico"][-1],
            familia_tecnica=classifications["familia_tecnica"][-1],
            modelo_tecnico=classifications["modelo_tecnico"][-1],
            unidade=new_unit,
            nome_fornecedor="Fornecedor fictício de integração",
            valor_custo=17.25,
        ),
        tenant,
    )
    assert updated.id == product_id
    assert updated.nome == "Produto PostgreSQL temporário editado"
    assert updated.valor_custo == 17.25
    assert db.query(ProdutoHistoricoAlteracaoDB).filter_by(
        empresa_id=company_id, produto_id=product_id, usuario_id=tenant.user_id,
    ).count() == 1
    assert db.query(EmpresaEquivalenciaTecnicaDB).filter_by(
        id=equivalence.id, empresa_id=company_id, produto_id=product_id,
    ).one()

    other_company_id = _new_company(db)
    assert produto_service.get_by_id(
        db, product_id, TenantContext(empresa_id=other_company_id, user_id=tenant.user_id),
    ) is None
    assert produto_service.update(
        db,
        product_id,
        ProdutoUpdate(nome="Tentativa interempresa"),
        TenantContext(empresa_id=other_company_id, user_id=tenant.user_id),
    ) is None

    document_tables = ("orcamentos", "orcamentos_itens", "pedidos", "pedidos_itens")
    after = _snapshot(db.get_bind().engine)
    assert all(
        document_hashes_before[table] == after[table]
        for table in document_tables
    ), "Product edit unexpectedly changed existing commercial snapshots."


def test_reseller_reclassification_and_composite_tenant_foreign_keys(pg_clone):
    db, tenant = pg_clone
    company_id = tenant.empresa_id
    suffix = uuid4().hex[:10].upper()
    cnpj = f"98{suffix[:6]}000155"
    customer = ClienteDB(
        empresa_id=company_id,
        tipo="JURÍDICA",
        situacao="Ativo",
        nome=f"Cliente de integração {suffix}",
        documento=cnpj,
        email="integracao@example.invalid",
    )
    db.add(customer)
    db.flush()
    budget = OrcamentoDB(
        empresa_id=company_id,
        numero=_new_document_number("ORC"),
        cliente_id=customer.id,
        perfil_comercial="VAREJO",
        status="EM_ABERTO",
        total=0,
        desconto=0,
        total_final=0,
    )
    order = PedidoDB(
        empresa_id=company_id,
        numero=_new_document_number("PED"),
        cliente_id=customer.id,
        perfil_comercial="VAREJO",
        status="ABERTO",
        total=0,
        desconto=0,
        total_final=0,
    )
    db.add_all((budget, order))
    db.flush()

    partner = cliente_service.reclassificar_como_revenda(
        db,
        customer.id,
        ClienteReclassificarRevenda(
            nome=customer.nome,
            documento=cnpj,
            percentual_padrao=0,
            isento_ie=False,
            permitir_exceder_limite=False,
        ),
        tenant,
    )
    partner_id = partner["id"]
    assert db.execute(
        text(
            "SELECT cliente_origem_id FROM parceiros_comerciais "
            "WHERE id=:partner_id AND empresa_id=:empresa_id"
        ),
        {"partner_id": partner_id, "empresa_id": company_id},
    ).scalar_one() == customer.id
    assert db.query(ClienteDB).filter_by(id=customer.id, empresa_id=company_id).one()
    assert db.get(OrcamentoDB, budget.id).cliente_id == customer.id
    assert db.get(PedidoDB, order.id).cliente_id == customer.id
    assert db.execute(
        text(
            """
            SELECT count(*) FROM cliente_reclassificacoes
            WHERE empresa_id=:empresa_id AND cliente_id=:cliente_id
              AND parceiro_id=:parceiro_id AND usuario_id=:usuario_id
            """
        ),
        {
            "empresa_id": company_id,
            "cliente_id": customer.id,
            "parceiro_id": partner_id,
            "usuario_id": str(tenant.user_id),
        },
    ).scalar_one() == 1

    other_company_id = _new_company(db)
    other_customer = ClienteDB(
        empresa_id=other_company_id,
        tipo="JURÍDICA",
        nome=f"Cliente interempresa {suffix}",
        documento=f"97{suffix[:6]}000155",
    )
    db.add(other_customer)
    db.flush()
    with pytest.raises(IntegrityError):
        db.execute(
            text(
                """
                INSERT INTO cliente_reclassificacoes
                    (empresa_id, cliente_id, parceiro_id,
                     categoria_anterior, categoria_nova, usuario_id)
                VALUES (:empresa_id, :cliente_id, :parceiro_id,
                        'CLIENTE', 'REVENDA', :usuario_id)
                """
            ),
            {
                "empresa_id": other_company_id,
                "cliente_id": other_customer.id,
                "parceiro_id": partner_id,
                "usuario_id": str(tenant.user_id),
            },
        )
        db.flush()
    db.rollback()


def test_service_crud_document_triggers_and_cross_tenant_rejection(pg_clone):
    db, tenant = pg_clone
    other_company_id = _new_company(db)
    service_data = _service_input(f"PGINT-{uuid4().hex[:12]}")
    service = servico_service.criar(db, tenant, service_data)
    other_service = ServicoDB(
        empresa_id=other_company_id,
        codigo=f"PGINT-{uuid4().hex[:12]}",
        descricao="Serviço interempresa",
        categoria="Instalação",
        unidade="UN",
        tipo_calculo="POR_UNIDADE",
        custo=1,
        preco_venda=2,
        situacao="ATIVO",
        faixas_altura=[],
    )
    db.add(other_service)
    db.flush()

    budget = OrcamentoDB(
        empresa_id=tenant.empresa_id,
        numero=_new_document_number("ORC"),
        perfil_comercial="VAREJO",
        status="EM_ABERTO",
        total=20,
        desconto=0,
        total_final=20,
    )
    order = PedidoDB(
        empresa_id=tenant.empresa_id,
        numero=_new_document_number("PED"),
        perfil_comercial="VAREJO",
        status="ABERTO",
        total=20,
        desconto=0,
        total_final=20,
    )
    db.add_all((budget, order))
    db.flush()

    budget_item = OrcamentoItemDB(
        orcamento_id=budget.id,
        empresa_id=other_company_id,
        tipo_item="SERVICO",
        servico_id=service["id"],
        descricao="Serviço catalogado com preço negociado",
        unidade="UN",
        quantidade=1,
        largura=0,
        altura=0,
        area=0,
        preco_unitario=9,
        desconto=0,
        subtotal=9,
    )
    free_item = OrcamentoItemDB(
        orcamento_id=budget.id,
        empresa_id=tenant.empresa_id,
        tipo_item="SERVICO",
        descricao="Serviço livre legado",
        unidade="HORA",
        quantidade=1,
        largura=0,
        altura=0,
        area=0,
        preco_unitario=5,
        desconto=0,
        subtotal=5,
    )
    order_item = PedidoItemDB(
        pedido_id=order.id,
        empresa_id=other_company_id,
        tipo_item="SERVICO",
        servico_id=service["id"],
        descricao="Serviço migrado para pedido",
        unidade="UN",
        quantidade=1,
        largura=0,
        altura=0,
        area=0,
        preco_unitario=9,
        desconto=0,
        subtotal=9,
    )
    db.add_all((budget_item, free_item, order_item))
    db.flush()
    persisted_budget_company = db.execute(
        text("SELECT empresa_id FROM orcamentos_itens WHERE id=:id"),
        {"id": budget_item.id},
    ).scalar_one()
    persisted_order_company = db.execute(
        text("SELECT empresa_id FROM pedidos_itens WHERE id=:id"),
        {"id": order_item.id},
    ).scalar_one()
    assert persisted_budget_company == tenant.empresa_id
    assert free_item.servico_id is None and free_item.descricao == "Serviço livre legado"
    assert persisted_order_company == tenant.empresa_id

    updated = servico_service.atualizar(
        db,
        service["id"],
        tenant,
        _service_input(service["codigo"], descricao="Serviço atualizado", preco_venda=14),
    )
    assert updated["descricao"] == "Serviço atualizado"
    assert budget_item.preco_unitario == 9
    assert order_item.preco_unitario == 9

    bad_budget_item = OrcamentoItemDB(
        orcamento_id=budget.id,
        empresa_id=tenant.empresa_id,
        tipo_item="SERVICO",
        servico_id=other_service.id,
        descricao="Tentativa de vínculo interempresa",
        unidade="UN",
        quantidade=1,
        largura=0,
        altura=0,
        area=0,
        preco_unitario=1,
        desconto=0,
        subtotal=1,
    )
    db.add(bad_budget_item)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


@pytest.mark.parametrize("model", ("ROLO", "ROMANA", "DOUBLE VISION"))
def test_manual_production_workflow_and_automatic_block(pg_clone, model):
    db, tenant = pg_clone
    customer = ClienteDB(
        empresa_id=tenant.empresa_id,
        tipo="JURÍDICA",
        nome=f"Cliente OP temporário {model} {uuid4().hex[:8]}",
    )
    product = ProdutoDB(
        empresa_id=tenant.empresa_id,
        nome=f"Produto OP temporário {model} {uuid4().hex[:8]}",
        descricao="Produto de teste para OP",
        unidade="UN",
        unidade_venda="UN",
        unidade_compra="UN",
        unidade_controle="UN",
        situacao="Ativo",
        valor_custo=10,
        custo_final=10,
        valor_venda=20,
    )
    db.add_all((customer, product))
    db.flush()
    order = PedidoDB(
        empresa_id=tenant.empresa_id,
        numero=_new_document_number("PED"),
        cliente_id=customer.id,
        status="ABERTO",
        perfil_comercial="VAREJO",
        total=20,
        desconto=0,
        total_final=20,
        itens=[
            PedidoItemDB(
                empresa_id=tenant.empresa_id,
                tipo_item="PRODUTO",
                produto_id=product.id,
                descricao=f"Persiana de teste {model}",
                modelo_tecnico=model,
                material="Tecido de teste",
                cor="Branco",
                acionamento="Manual",
                quantidade=1,
                largura=2,
                altura=2,
                area=4,
                preco_unitario=20,
                desconto=0,
                subtotal=20,
                ambiente="Ambiente de teste",
                dados_tecnicos={},
            )
        ],
    )
    db.add(order)
    db.flush()

    producao_service.aprovar_fabricacao(db, order.id, tenant)
    producao_service.liberar_pedido_fabricacao(db, order.id, tenant)
    work_order = producao_service.criar(db, order.id, tenant, True)
    assert len(work_order.pecas) == 1
    piece = work_order.pecas[0]

    with pytest.raises(ValueError, match="Liberação bloqueada"):
        producao_service.liberar(db, work_order.id, tenant, True)
    assert work_order.liberado_em is None

    other_company_id = _new_company(db)
    other_product = ProdutoDB(
        empresa_id=other_company_id,
        nome=f"Produto interempresa {uuid4().hex[:8]}",
        unidade="UN",
        situacao="Ativo",
        custo_final=1,
    )
    db.add(other_product)
    db.flush()
    db.commit()
    with pytest.raises(DBAPIError):
        db.add(
            ComponenteProducaoDB(
                empresa_id=other_company_id,
                ordem_id=work_order.id,
                peca_id=piece.id,
                produto_id=other_product.id,
                descricao="Componente interempresa",
                quantidade=1,
                unidade="UN",
                custo_unitario=1,
                origem_custo="CADASTRO",
                observacoes="",
            )
        )
        db.flush()
    db.rollback()

    producao_service.alterar_peca(
        db,
        work_order.id,
        piece.id,
        tenant,
        {
            "modo_fabricacao": "MANUAL_SUPERVISIONADA",
            "ambiente": "Ambiente de teste",
            "largura": 2,
            "altura": 2,
            "quantidade": 1,
            "especificacoes_fabricacao": {"acabamento": "Conferência manual"},
            "justificativa": "Ficha manual de integração",
        },
    )
    producao_service.adicionar_componente(
        db,
        work_order.id,
        piece.id,
        tenant,
        {
            "produto_id": product.id,
            "quantidade": 1,
            "unidade": "UN",
            "comprimento_corte": 2,
            "custo_unitario": None,
            "observacoes": "Componente de teste",
            "justificativa": "Inclusão para teste de integração",
        },
    )
    producao_service.conferir_peca(
        db, work_order.id, piece.id, tenant, True, "Conferência técnica de teste",
    )
    producao_service.liberar(db, work_order.id, tenant, True)

    result = producao_service.serializar(db, work_order)
    assert result["pendencias"] == []
    assert result["calculos_por_peca"][f"peca:{piece.id}"]["status_composicao"] == (
        "MANUAL_NAO_HOMOLOGADA"
    )
    assert piece.conferido_por == str(tenant.user_id)
    assert db.query(ComponenteProducaoDB).filter_by(
        empresa_id=tenant.empresa_id,
        ordem_id=work_order.id,
        peca_id=piece.id,
        produto_id=product.id,
    ).count() == 1
    assert db.query(RevisaoFichaProducaoDB).filter_by(
        empresa_id=tenant.empresa_id, ordem_id=work_order.id, peca_id=piece.id,
    ).count() >= 3
    assert "NÃO HOMOLOGADA" in etiqueta_da_peca(work_order, piece)
    assert "NÃO HOMOLOGADA" in etiquetas_lote_html(work_order)
