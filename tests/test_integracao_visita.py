from datetime import timedelta
from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.empresa import EmpresaDB
from app.models.empresa_portfolio import EmpresaPortfolioDB
from app.models.empresa_usuario import EmpresaUsuarioDB
from app.models.usuario import UsuarioDB
from app.models.integracao_visita import VisitaEmpresaDB, VisitaAcessoDB, VisitaSolicitacaoDB
from app.services import integracao_visita as s
from app.tenant.context import TenantContext

ISSUER = "https://abcdefghijklmnopqrst.supabase.co/auth/v1"
DOC = "12345678000190"
OTHER = "98765432000113"


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread":False}, poolclass=StaticPool)
    @event.listens_for(engine, "connect")
    def fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
    tables = [x.__table__ for x in (EmpresaDB, UsuarioDB, EmpresaUsuarioDB,
              VisitaEmpresaDB, VisitaAcessoDB, VisitaSolicitacaoDB)]
    EmpresaDB.metadata.create_all(engine, tables=tables)
    with Session(engine, autoflush=False) as db:
        db.add_all([EmpresaDB(id=1, nome="Empresa A", slug="a", documento=DOC, status="ATIVA"),
                    EmpresaDB(id=2, nome="Empresa B", slug="b", documento=OTHER, status="ATIVA"),
                    UsuarioDB(id=1, nome="ERP", email="erp@example.test", status="ATIVO"),
                    UsuarioDB(id=2, nome="Vendedor", email="vendedor@example.test", status="ATIVO")])
        db.flush()
        db.add_all([EmpresaUsuarioDB(empresa_id=1, usuario_id=1, papel="OWNER", ativo=True),
                    EmpresaUsuarioDB(empresa_id=1, usuario_id=2, papel="USUARIO", ativo=True),
                    EmpresaUsuarioDB(empresa_id=2, usuario_id=1, papel="OWNER", ativo=True)])
        db.commit()
        yield db
    engine.dispose()


def vis(document=None, company=None, user=None):
    return s.IdentidadeVisita(ISSUER, user or str(uuid4()), company or str(uuid4()),
                             "Visita", "diferente@example.test", document)


def permission(db, identity, empresa=1):
    code = s.criar_solicitacao(db, identity)["codigo"]
    tenant = TenantContext(empresa_id=empresa, user_id=1)
    result = s.revisar_solicitacao(db, tenant, code, ISSUER)
    assert result["visita"]["email"] != "erp@example.test"
    s.aprovar_solicitacao(db, tenant, code, ISSUER)
    return code


def error(code, func, *args):
    with pytest.raises(HTTPException) as exc:
        func(*args)
    assert exc.value.status_code == code


def test_emails_diferentes_conta_autorizada_sem_cnpj(db):
    a = vis()
    assert s.vinculo(db, a) is None
    code = permission(db, a)
    assert s.vinculo(db, a)[0].id == 1
    assert s.vinculo(db, a)[1].empresa_id == 1
    error(404, s.revisar_solicitacao, db, TenantContext(1, 1), code, ISSUER)
    assert s.vinculo(db, vis(company=a.empresa)) is None
    assert s.vinculo(db, vis(user=a.usuario)) is None


def test_cnpj_divergente_ou_vendedor_erp_bloqueado(db):
    a = vis(OTHER)
    code = s.criar_solicitacao(db, a)["codigo"]
    error(409, s.revisar_solicitacao, db, TenantContext(1, 1), code, ISSUER)
    error(403, s.aprovar_solicitacao, db, TenantContext(1, 2), code, ISSUER)
    assert s.vinculo(db, a) is None


def test_expirado_reutilizado_emissor_e_solicitacao_substituida(db):
    a = vis(DOC)
    code = s.criar_solicitacao(db, a)["codigo"]
    latest = s.criar_solicitacao(db, a)["codigo"]
    error(404, s.aprovar_solicitacao, db, TenantContext(1, 1), code, ISSUER)
    error(404, s.aprovar_solicitacao, db, TenantContext(1, 1), latest, "another")
    row = db.query(VisitaSolicitacaoDB).one()
    row.expira_em = s.agora() - timedelta(seconds=1)
    db.commit()
    error(404, s.aprovar_solicitacao, db, TenantContext(1, 1), latest, ISSUER)


def test_uma_empresa_sem_misturar_acessos_ou_outro_tenant(db):
    a = vis()
    permission(db, a)
    b = vis(company=a.empresa)
    code = s.criar_solicitacao(db, b)["codigo"]
    error(409, s.aprovar_solicitacao, db, TenantContext(2, 1), code, ISSUER)
    s.aprovar_solicitacao(db, TenantContext(1, 1), code, ISSUER)
    assert s.vinculo(db, b)[0].id == 1
    c = vis()
    code = s.criar_solicitacao(db, c)["codigo"]
    error(409, s.aprovar_solicitacao, db, TenantContext(1, 1), code, ISSUER)


def test_revogacao_individual_empresa_e_rebaixamento(db):
    a = vis(DOC)
    permission(db, a)
    b = vis(DOC, company=a.empresa)
    permission(db, b)
    assert s.estado_erp(db, TenantContext(1, 1))["autorizacoes"] == 2
    s.revogar_visita(db, a)
    assert s.vinculo(db, a) is None and s.vinculo(db, b)
    role = db.query(EmpresaUsuarioDB).filter_by(empresa_id=1, usuario_id=1).one()
    role.papel = "USUARIO"; db.commit()
    error(403, s.vinculo, db, b)
    role.papel = "ADMIN"; db.commit()
    s.revogar_erp(db, TenantContext(1, 1))
    assert s.vinculo(db, b) is None
    assert s.estado_erp(db, TenantContext(1, 1))["autorizacoes"] == 0


def test_cnpj_alterado_no_erp_ou_visita_bloqueia_consulta(db):
    a = vis(DOC)
    permission(db, a)
    error(409, s.vinculo, db, vis(OTHER, a.empresa, a.usuario))
    empresa = db.get(EmpresaDB, 1)
    empresa.documento = OTHER; db.commit()
    error(409, s.vinculo, db, a)


def _jwt(uid, issuer=ISSUER):
    return jwt.encode({"iss": issuer, "sub": uid, "role": "authenticated"}, "fake-test-key-not-a-real-signing-key-at-all", algorithm="HS256")


def _http(uid, cid, *, profile_role="owner", company_status="active", auth_status=200):
    calls = []
    class Response:
        def __init__(self, code, payload): self.status_code, self.payload = code, payload
        def json(self): return self.payload
    def get(url, **kwargs):
        calls.append((url, kwargs))
        assert kwargs["allow_redirects"] is False
        if url.endswith("/auth/v1/user"):
            return Response(auth_status, {"id": uid, "email": "visit@example.test", "email_confirmed_at": "2026-12-30"})
        if url.endswith("/rest/v1/user_profiles"):
            assert kwargs["params"]["id"] == "eq." + uid
            return Response(200, [{"id":uid,"company_id":cid,"role":profile_role,"status":"active"}])
        if url.endswith("/rest/v1/companies"):
            assert kwargs["params"]["id"] == "eq." + cid
            return Response(200, [{"id":cid,"name":"Visita","status":company_status,"document":None}])
        pytest.fail("Host ou rota não autorizada")
    return get, calls


def test_verifica_identidade_no_provedor_fixado_e_perfil(monkeypatch):
    monkeypatch.setattr(s, "configuracao", lambda: (ISSUER.removesuffix("/auth/v1"), "sb_publishable_test"))
    uid, cid = str(uuid4()), str(uuid4())
    http, calls = _http(uid, cid)
    ident = s.verificar_visita("Bearer " + _jwt(uid), http=http)
    assert ident.usuario == uid and ident.empresa == cid and ident.documento is None
    assert len(calls) == 3
    for kwargs in (call[1] for call in calls):
        assert kwargs["headers"]["apikey"] == "sb_publishable_test"
    http, calls = _http(uid, cid, auth_status=401)
    with pytest.raises(HTTPException) as exc:
        s.verificar_visita("Bearer " + _jwt(uid), http=http)
    assert exc.value.status_code == 401 and len(calls) == 1


@pytest.mark.parametrize("role,company_status", [("seller","active"),("owner","suspended")])
def test_perfil_ou_empresa_inativos(monkeypatch,role,company_status):
    monkeypatch.setattr(s, "configuracao", lambda: (ISSUER.removesuffix("/auth/v1"), "sb_publishable_test"))
    uid, cid = str(uuid4()), str(uuid4())
    http, _ = _http(uid,cid,profile_role=role,company_status=company_status)
    with pytest.raises(HTTPException) as exc:
        s.verificar_visita("Bearer " + _jwt(uid), http=http)
    assert exc.value.status_code == 403


def test_emissor_errado_e_flag_desligada(monkeypatch):
    monkeypatch.setenv("SMARTTEC_VISITA_INTEGRACAO", "0")
    error(503, s.configuracao)
    monkeypatch.setattr(s, "configuracao", lambda: (ISSUER.removesuffix("/auth/v1"), "sb_publishable_test"))
    uid, cid = str(uuid4()), str(uuid4())
    http, calls = _http(uid,cid)
    with pytest.raises(HTTPException) as exc:
        s.verificar_visita("Bearer " + _jwt(uid,"https://outro.example"), http=http)
    assert exc.value.status_code == 401 and not calls


def test_retorno_catalogo_sem_dados_privados_ou_outra_empresa():
    from app.routes.integracao_visita import _comercial
    raw = {"id":5,"empresa_id":1,"nome":"Rolo 3%","documento":DOC,"email":"private@example.test",
           "valor_custo":21,"oferta_fornecedor":{"preco_bruto":"50","custo_liquido":"21","acionamento":"MANUAL","tabela_id":"A","descontos":[10]}}
    assert _comercial(raw,"products",1) == {
        "id":5,"nome":"Rolo 3%","oferta_fornecedor":{"preco_bruto":"50","acionamento":"MANUAL","tabela_id":"A"}}
    error(503,_comercial,raw,"products",2)


def test_http_fluxo_solicitacao_autorizacao_catalogo_e_revogacao(db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routes import integracao_visita as routes
    from app.models.fornecedor import FornecedorDB
    FornecedorDB.__table__.create(db.connection())
    db.add_all([
        FornecedorDB(id=1,empresa_id=1,nome="Fornecedor A",tipo="FABRICA",email="privado@example.test"),
        FornecedorDB(id=2,empresa_id=2,nome="Fornecedor B",tipo="FABRICA"),
    ])
    db.commit()
    ident = vis(DOC)
    app = FastAPI()
    app.include_router(routes.router,prefix="/integracoes/visita")
    app.dependency_overrides[routes.identidade] = lambda: ident
    app.dependency_overrides[routes.issuer] = lambda: ISSUER
    app.dependency_overrides[routes.get_db] = lambda: db
    app.dependency_overrides[routes.get_current_tenant] = lambda: TenantContext(1,1)
    with TestClient(app) as c:
        path="/integracoes/visita"
        assert c.get(path+"/catalogo/suppliers").status_code == 403
        pending=c.post(path+"/solicitacao").json()
        assert pending["visita_usuario"] == ident.usuario
        codigo=pending["codigo"]
        assert c.post(path+"/revisar",json={"codigo":codigo}).status_code == 200
        assert c.post(path+"/autorizar",json={"codigo":codigo}).status_code == 200
        assert c.post(path+"/autorizar",json={"codigo":codigo}).status_code == 404
        response=c.get(path+"/catalogo/suppliers")
        assert response.status_code == 200, response.text
        assert response.json()["rows"] == [{"id":1,"nome":"Fornecedor A","tipo":"FABRICA","situacao":"Ativo"}]
        assert c.get(path+"/catalogo/financeiro").status_code == 422
        assert c.delete(path+"/vinculo").status_code == 200
        assert c.get(path+"/catalogo/suppliers").status_code == 403
