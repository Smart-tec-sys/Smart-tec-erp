"""Rotas de importação por modelo, sempre no tenant autenticado."""
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import cadastro_importacao_service as service
from app.services.cliente_importacao_service import MAX_BYTES
from app.tenant.context import TenantContext
from app.tenant.dependencies import get_current_tenant

logger = logging.getLogger(__name__)


def modelo_response(entidade):
    return Response(
        service.gerar_modelo(entidade),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="modelo-{entidade}-smarttec.xlsx"',
                 "Cache-Control": "no-store"},
    )


def _arquivo(file):
    content = file.file.read(MAX_BYTES + 1)
    filename = file.filename or ""
    if not filename.lower().endswith(".xlsx") or not content or len(content) > MAX_BYTES:
        raise HTTPException(422, "Envie o modelo Excel (.xlsx) preenchido de até 5 MB.")
    return content, filename


def criar_router(entidade):
    if entidade not in {"fornecedores", "produtos"}:
        raise ValueError("Entidade não suportada.")
    router = APIRouter(prefix="/importacao")

    @router.get("/modelo")
    def modelo(tenant: TenantContext = Depends(get_current_tenant)):
        return modelo_response(entidade)

    @router.post("/previa")
    def previa(file: UploadFile = File(...), db: Session = Depends(get_db),
               tenant: TenantContext = Depends(get_current_tenant)):
        content, filename = _arquivo(file)
        try:
            return service.previa(db, entidade, content, filename, tenant)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            db.rollback()
            logger.warning("Prévia de %s indisponível: %s", entidade, type(exc).__name__)
            raise HTTPException(503, "Não foi possível conferir o arquivo. Nenhum cadastro foi gravado.") from exc

    @router.post("/confirmar")
    def confirmar(file: UploadFile = File(...), previa_hash: str = Form(...),
                  confirmado: bool = Form(False), db: Session = Depends(get_db),
                  tenant: TenantContext = Depends(get_current_tenant)):
        content, filename = _arquivo(file)
        try:
            return service.confirmar(db, entidade, content, filename, tenant, previa_hash, confirmado)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            db.rollback()
            logger.warning("Importação de %s revertida: %s", entidade, type(exc).__name__)
            raise HTTPException(503, "Falha na importação. O lote não foi confirmado; confira a lista antes de tentar novamente.") from exc

    return router
