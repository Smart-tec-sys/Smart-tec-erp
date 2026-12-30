from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from app.database import get_db
from app.schemas.fornecedor import Fornecedor, FornecedorCreate, FornecedorUpdate
from app.services.fornecedor_service import get_all, get_by_id, create, update, delete
from app.tenant.context import TenantContext
from app.tenant.dependencies import get_current_tenant

from app.routes.cadastro_importacao import criar_router

router = APIRouter()
router.include_router(criar_router("fornecedores"))


@router.get("/", response_model=List[Fornecedor])
def listar(db: Session=Depends(get_db), tenant: TenantContext=Depends(get_current_tenant)):
    try:
        fornecedores = get_all(db, tenant)
        if fornecedores is None:
            return []
        return fornecedores

    except Exception as e:
        print(f"Erro na rota listar fornecedores: {e}")
        return []


@router.get("/{fornecedor_id}", response_model=Fornecedor)
def buscar_por_id(fornecedor_id: int, db: Session=Depends(get_db), tenant: TenantContext=Depends(get_current_tenant)):
    fornecedor = get_by_id(db, fornecedor_id, tenant)

    if not fornecedor:
        raise HTTPException(status_code=404, detail="Fornecedor não encontrado")

    return fornecedor


@router.post("/", response_model=Fornecedor)
def criar(data: FornecedorCreate, db: Session=Depends(get_db), tenant: TenantContext=Depends(get_current_tenant)):
    try:
        return create(db, data, tenant)

    except Exception as e:
        print(f"Erro na rota criar fornecedor: {e}")
        raise HTTPException(status_code=500, detail="Erro ao salvar fornecedor no banco.")


@router.put("/{fornecedor_id}", response_model=Fornecedor)
def atualizar(fornecedor_id: int, data: FornecedorUpdate, db: Session=Depends(get_db), tenant: TenantContext=Depends(get_current_tenant)):
    try:
        fornecedor = update(db, fornecedor_id, data, tenant)

        if not fornecedor:
            raise HTTPException(status_code=404, detail="Fornecedor não encontrado")

        return fornecedor

    except HTTPException:
        raise

    except Exception as e:
        print(f"Erro na rota atualizar fornecedor: {e}")
        raise HTTPException(status_code=500, detail="Erro ao atualizar fornecedor no banco.")


@router.delete("/{fornecedor_id}")
def deletar(fornecedor_id: int, db: Session=Depends(get_db), tenant: TenantContext=Depends(get_current_tenant)):
    fornecedor = delete(db, fornecedor_id, tenant)

    if not fornecedor:
        raise HTTPException(status_code=404, detail="Fornecedor não encontrado")

    return {"mensagem": "Fornecedor deletado"}
