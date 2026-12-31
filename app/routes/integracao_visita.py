"""Porta exclusiva da Visita Técnica; não altera a autenticação normal do ERP."""
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.fornecedor import FornecedorDB
from app.routes import produto
from app.services import integracao_visita as service, representante_service, servico_service
from app.tenant.context import TenantContext
from app.tenant.dependencies import get_current_tenant

router = APIRouter()


class Codigo(BaseModel):
    codigo: str = Field(min_length=43, max_length=43)


def identidade(authorization: str | None = Header(None)):
    return service.verificar_visita(authorization)


def issuer():
    return service.configuracao()[0] + "/auth/v1"


@router.get("/vinculo")
def consultar_vinculo(response: Response, ident=Depends(identidade), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    found = service.vinculo(db, ident)
    return {"visita_empresa": ident.empresa, "visita_usuario": ident.usuario,
            "empresa": service._empresa_info(found[0]) if found else None}


@router.post("/solicitacao")
def solicitar(response: Response, ident=Depends(identidade), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return {"visita_empresa": ident.empresa, "visita_usuario": ident.usuario, **service.criar_solicitacao(db, ident)}


@router.post("/revisar")
def revisar(body: Codigo, response: Response, emissor=Depends(issuer),
            tenant: TenantContext = Depends(get_current_tenant), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return service.revisar_solicitacao(db, tenant, body.codigo, emissor)


@router.post("/autorizar")
def autorizar(body: Codigo, response: Response, emissor=Depends(issuer),
              tenant: TenantContext = Depends(get_current_tenant), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return service.aprovar_solicitacao(db, tenant, body.codigo, emissor)


@router.delete("/vinculo")
def revogar(ident=Depends(identidade), db: Session = Depends(get_db)):
    service.revogar_visita(db, ident)
    return {"visita_empresa": ident.empresa, "visita_usuario": ident.usuario, "revogado": True}


@router.get("/administracao")
def estado(response: Response, emissor=Depends(issuer), tenant: TenantContext = Depends(get_current_tenant),
           db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return service.estado_erp(db, tenant)


@router.delete("/administracao")
def revogar_empresa(emissor=Depends(issuer), tenant: TenantContext = Depends(get_current_tenant),
                    db: Session = Depends(get_db)):
    service.revogar_erp(db, tenant)
    return {"revogado": True}


def _comercial(row, section, empresa_id):
    # Allowlist: nunca devolve custos líquidos, contatos privados, RT, dados
    # financeiros, credenciais ou o JSON integral de configuração da empresa.
    data = jsonable_encoder(row)
    if not isinstance(data, dict) or data.get("empresa_id") != empresa_id:
        raise HTTPException(503, "Cadastro comercial divergente da empresa autorizada.")
    campos = ("id", "nome", "nome_fantasia", "descricao", "tipo", "situacao", "unidade")
    out = {k: data[k] for k in campos if k in data}
    if section == "products":
        for k in ("nome_fornecedor", "fornecedores", "codigo_fornecedor", "cor", "oferta_fornecedor_indisponivel"):
            if isinstance(data.get(k), (str, bool)):
                out[k] = data[k]
        oferta = data.get("oferta_fornecedor")
        if isinstance(oferta, dict):
            out["oferta_fornecedor"] = {k: oferta[k] for k in
                ("fornecedor_nome", "tabela_id", "acionamento", "unidade", "preco_bruto")
                if k in oferta and isinstance(oferta[k], (str, int, float, type(None)))}
    if section == "representatives" and isinstance(data.get("parceiro_nome"), str):
        out["parceiro_nome"] = data["parceiro_nome"]
    return out


@router.get("/catalogo/{section}")
def catalogo(section: Literal["products", "suppliers", "services", "resellers", "representatives"],
             response: Response, pagina: int = Query(0, ge=0, le=1000),
             ident=Depends(identidade), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    found = service.vinculo(db, ident)
    if found is None:
        raise HTTPException(403, "Vincule esta conta à empresa no ERP.")
    empresa, tenant = found
    try:
        if section == "products":
            rows = produto.listar(skip=pagina * 100, limit=100, db=db, tenant=tenant)
        elif section == "suppliers":
            rows = db.query(FornecedorDB).filter_by(empresa_id=empresa.id).order_by(FornecedorDB.nome, FornecedorDB.id).all()
        elif section == "services":
            rows = servico_service.listar(db, tenant, None, False)
        elif section == "resellers":
            rows = representante_service.listar_parceiros(db, tenant, True)
        else:
            rows = representante_service.listar_representantes(db, tenant, True)
    except Exception:
        db.rollback()
        raise HTTPException(503, "Não foi possível consultar o catálogo comercial.") from None
    return {"visita_empresa": ident.empresa, "visita_usuario": ident.usuario, "empresa": service._empresa_info(empresa), "rows": [_comercial(row, section, empresa.id) for row in rows],
            "hasNext": section == "products" and len(rows) == 100}
