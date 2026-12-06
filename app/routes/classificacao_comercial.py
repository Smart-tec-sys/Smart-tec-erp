"""Rotas opt-in para múltiplas atuações comerciais.

NÃO incluir este router em app.main antes da migration e da homologação.
SMARTTEC_CLASSIFICACAO_MULTIPLA_ENABLED permanece falso por padrão.
"""
import logging
import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_db
from app.tenant.context import TenantContext
from app.tenant.dependencies import get_current_tenant
from app.services.classificacao_comercial_persistencia import (
    listar_atuacoes, substituir_atuacoes,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/clientes", tags=["Classificação comercial"])


class AtuacaoEntrada(BaseModel):
    atuacao: str
    especialidade: str | None = None


class ClassificacaoEntrada(BaseModel):
    atuacoes: list[AtuacaoEntrada] = Field(min_length=1, max_length=12)


def verificar_liberacao():
    if os.getenv("SMARTTEC_CLASSIFICACAO_MULTIPLA_ENABLED", "false").strip().lower() != "true":
        raise HTTPException(status_code=503, detail="Classificação comercial múltipla ainda não habilitada.")


def _empresa_id(tenant: TenantContext) -> int:
    empresa_id = getattr(tenant, "empresa_id", None)
    if not isinstance(empresa_id, int) or empresa_id <= 0:
        raise HTTPException(status_code=403, detail="Empresa autenticada inválida.")
    return empresa_id


@router.get("/{cliente_id}/atuacoes-comerciais", dependencies=[Depends(verificar_liberacao)])
def buscar_atuacoes(cliente_id: int, db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    empresa_id = _empresa_id(tenant)
    if cliente_id <= 0:
        raise HTTPException(status_code=422, detail="Cliente inválido.")
    try:
        return {"atuacoes": listar_atuacoes(db, empresa_id, cliente_id)}
    except SQLAlchemyError as exc:
        logger.exception("Erro ao consultar classificação comercial.")
        raise HTTPException(status_code=503, detail="Classificação comercial indisponível.") from exc


@router.put("/{cliente_id}/atuacoes-comerciais", dependencies=[Depends(verificar_liberacao)])
def salvar_atuacoes(cliente_id: int, data: ClassificacaoEntrada, db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    empresa_id = _empresa_id(tenant)
    if cliente_id <= 0:
        raise HTTPException(status_code=422, detail="Cliente inválido.")
    try:
        # O serviço bloqueia a linha do cliente da própria empresa e não faz commit.
        quantidade = substituir_atuacoes(
            db, empresa_id, cliente_id,
            [item.model_dump() if hasattr(item, "model_dump") else item.dict() for item in data.atuacoes],
        )
        db.commit()
        return {"salvo": True, "quantidade": quantidade}
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Erro ao salvar classificação comercial.")
        raise HTTPException(status_code=503, detail="Não foi possível salvar a classificação.") from exc
