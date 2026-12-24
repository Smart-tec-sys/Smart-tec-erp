"""Rotas exclusivamente consultivas de preparação da NFS-e."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from pydantic import ValidationError

from app.database import get_db
from app.routes.fiscal_infra import RotaFiscalProtegida
from app.schemas.fiscal_nfse import PreparacaoNfse, RevisaoNfseInput, PerfilServicoInput, PerfilServicoNfse, DpsPrevia, DpsPreviaInput, ParametrosNfseEmpresa, ParametrosNfsePeriodoInput
from app.services.fiscal_nfse_preparacao import preparar_nfse
from app.services.fiscal_nfse_dps import validar_dps_venda
from app.services import fiscal_servicos_nfse, fiscal_parametros_nfse
from app.tenant.context import TenantContext
from app.tenant.dependencies import get_current_tenant
from app.tenant.isolation import TenantContextRequiredError

router = APIRouter(route_class=RotaFiscalProtegida)
Db = Annotated[Session, Depends(get_db)]
Tenant = Annotated[TenantContext, Depends(get_current_tenant)]
Venda = Annotated[int, Path(gt=0)]


def _consultar(db, pedido_id, tenant, revisao=None):
    try:
        return preparar_nfse(db, pedido_id, tenant, revisao)
    except (PermissionError, TenantContextRequiredError) as exc:
        raise HTTPException(403, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(409, "Cadastro fiscal inválido. Confira os dados da empresa.") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/vendas/{pedido_id}/nfse/preparacao", response_model=PreparacaoNfse)
def consultar_nfse(pedido_id: Venda, db: Db, tenant: Tenant):
    return _consultar(db, pedido_id, tenant)


@router.post("/vendas/{pedido_id}/nfse/preparacao", response_model=PreparacaoNfse)
def revisar_nfse(pedido_id: Venda, dados: RevisaoNfseInput, db: Db, tenant: Tenant):
    return _consultar(db, pedido_id, tenant, dados)

 
def _cadastro(db, acao):
    try:
        return acao()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(503, "Cadastro fiscal de serviços indisponível.") from exc
    except TenantContextRequiredError as exc:
        raise HTTPException(403, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/nfse/catalogo")
def catalogo_nfse(tenant: Tenant, db: Db, busca: Annotated[str, Query(min_length=2, max_length=100)]):
    return _cadastro(db, lambda: fiscal_servicos_nfse.buscar_catalogo(tenant, busca))


@router.get("/nfse/servicos/{servico_id}", response_model=PerfilServicoNfse)
def consultar_perfil_servico(servico_id: Venda, db: Db, tenant: Tenant):
    return _cadastro(db, lambda: fiscal_servicos_nfse.ler_perfil(db, tenant, servico_id))


@router.put("/nfse/servicos/{servico_id}", response_model=PerfilServicoNfse)
def salvar_perfil_servico(servico_id: Venda, dados: PerfilServicoInput, db: Db, tenant: Tenant):
    return _cadastro(db, lambda: fiscal_servicos_nfse.salvar_perfil(db, tenant, servico_id, dados))


@router.post("/vendas/{pedido_id}/nfse/dps-previa", response_model=DpsPrevia)
def previa_dps(pedido_id: Venda, dados: DpsPreviaInput, db: Db, tenant: Tenant):
    try:
        return validar_dps_venda(db, pedido_id, tenant, dados)
    except (PermissionError, TenantContextRequiredError) as exc:
        raise HTTPException(403, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(409, "Cadastro fiscal inválido. Confira os dados da empresa.") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, "Validação local da DPS indisponível.") from exc


@router.get("/nfse/parametros", response_model=ParametrosNfseEmpresa)
def consultar_parametros_nfse(db: Db, tenant: Tenant):
    return _cadastro(db, lambda: fiscal_parametros_nfse.ler_parametros(db, tenant))


@router.put("/nfse/parametros", response_model=ParametrosNfseEmpresa)
def salvar_parametros_nfse(dados: ParametrosNfsePeriodoInput, db: Db, tenant: Tenant):
    return _cadastro(db, lambda: fiscal_parametros_nfse.salvar_parametros(db, tenant, dados))
