from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.fiscal import PreparacaoFiscal, TipoDocumentoFiscal
from app.schemas.fiscal_infra import PrepararVendaFiscalInput
from app.services import fiscal_infra, fiscal_service
from app.tenant.context import TenantContext
from app.tenant.dependencies import get_current_tenant
from app.tenant.isolation import TenantContextRequiredError
from app.routes.fiscal_infra import router as infra_router
from app.routes.fiscal_cadastros import router as cadastros_router
from app.routes.fiscal_nfse import router as nfse_router
from app.services.fiscal_crypto import InfraFiscalIndisponivel


router = APIRouter()
router.include_router(infra_router)
router.include_router(cadastros_router, prefix="/cadastros")
router.include_router(nfse_router)


def _consultar(acao):
    try:
        return acao()
    except (PermissionError, TenantContextRequiredError) as exc:
        raise HTTPException(403, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except InfraFiscalIndisponivel as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/configuracao")
def configuracao(db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    return _consultar(lambda: fiscal_service.obter_configuracao(db, tenant))


@router.get("/vendas/{pedido_id}/preparacao", response_model=PreparacaoFiscal)
def preparar(
    pedido_id: Annotated[int, Path(gt=0)],
    tipo_documento: TipoDocumentoFiscal = "NFE",
    estabelecimento_id: Annotated[int | None, Query(gt=0)] = None,
    db: Session = Depends(get_db),
    tenant: TenantContext = Depends(get_current_tenant),
):
    return _consultar(lambda: fiscal_service.preparar_venda(
        db, pedido_id, tipo_documento, tenant,
        estabelecimento_fiscal=fiscal_infra.estabelecimento(db, tenant, estabelecimento_id)
        if estabelecimento_id is not None else None,
    ))


@router.post("/vendas/{pedido_id}/preparacao", response_model=PreparacaoFiscal)
def preparar_com_revisao(
    pedido_id: Annotated[int, Path(gt=0)],
    dados: PrepararVendaFiscalInput,
    db: Session = Depends(get_db),
    tenant: TenantContext = Depends(get_current_tenant),
):
    return _consultar(lambda: fiscal_service.preparar_venda(
        db, pedido_id, dados.tipo_documento, tenant,
        estabelecimento_fiscal=fiscal_infra.estabelecimento(
            db, tenant, dados.estabelecimento_id,
        ),
        destinatario_fiscal=dados.destinatario_fiscal,
        revisao_itens_servico=dados.revisao_itens_servico,
        composicao_fiscal=dados.composicao_fiscal,
    ))
