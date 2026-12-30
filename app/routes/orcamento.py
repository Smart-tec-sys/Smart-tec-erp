from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.schemas.orcamento import OrcamentoInput, OrcamentoUpdate, RomanaTetoSimulacaoInput, OrcamentoCondicoesRevendaInput
from app.services import orcamento_service
from app.tenant.context import TenantContext
from app.tenant.dependencies import get_current_tenant
from app.services.romana_simulacao import RomanaSimulacaoInput
from app.services.romana_teto_simulacao import RomanaTetoSimulacaoInput, simular_romana_teto
from app.services.rolo_simulacao import RoloSimulacaoInput
from app.services.double_vision_simulacao import DoubleVisionSimulacaoInput

from app.services.cortina_simulacao import CortinaSimulacaoInput, simular_cortina
router = APIRouter()


@router.post('/simulacao-romana')
def simular_romana_item(data: RomanaSimulacaoInput,
                        db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    from app.models.produto import ProdutoDB
    from app.tenant.isolation import require_tenant
    from app.services.romana_simulacao import simular_romana
    produto = db.query(ProdutoDB).filter(ProdutoDB.id == data.produto_id, ProdutoDB.empresa_id == require_tenant(tenant)).first()
    if produto is None:
        raise HTTPException(404, 'Produto não encontrado para a empresa ativa')
    try:
        return simular_romana(produto, data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/simulacao-rolo')
def simular_rolo_item(data: RoloSimulacaoInput,
                      db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    from app.models.produto import ProdutoDB
    from app.tenant.isolation import require_tenant
    from app.services.rolo_receita import simular_rolo_catalogo
    produto = db.query(ProdutoDB).filter(ProdutoDB.id == data.produto_id, ProdutoDB.empresa_id == require_tenant(tenant)).first()
    if produto is None:
        raise HTTPException(404, 'Produto não encontrado para a empresa ativa')
    try:
        return simular_rolo_catalogo(db, produto, data, require_tenant(tenant))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/motores-rolo')
def motores_rolo_item(data: RoloSimulacaoInput,
                      db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    from app.models.produto import ProdutoDB
    from app.tenant.isolation import require_tenant
    from app.services.rolo_receita import listar_motores_rolo
    empresa_id = require_tenant(tenant)
    produto = db.query(ProdutoDB).filter_by(id=data.produto_id, empresa_id=empresa_id).first()
    if produto is None:
        raise HTTPException(404, 'Produto não encontrado para a empresa ativa')
    try:
        return listar_motores_rolo(db, produto, data, empresa_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/acessorios-comando-rolo')
def acessorios_comando_rolo(data: list[RoloSimulacaoInput],
                            db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    from app.tenant.isolation import require_tenant
    from app.services.rolo_receita import listar_acessorios_comando_rolo
    try:
        return listar_acessorios_comando_rolo(db, data, require_tenant(tenant))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/simulacao-double-vision')
def simular_double_vision_item(data: DoubleVisionSimulacaoInput,
                                db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    from app.models.produto import ProdutoDB
    from app.tenant.isolation import require_tenant
    from app.services.double_vision_simulacao import simular_double_vision
    produto = db.query(ProdutoDB).filter(ProdutoDB.id == data.produto_id, ProdutoDB.empresa_id == require_tenant(tenant)).first()
    if produto is None:
        raise HTTPException(404, 'Produto não encontrado para a empresa ativa')
    try:
        return simular_double_vision(produto, data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/simulacao-romana-teto')
def simular_romana_teto_item(data: RomanaTetoSimulacaoInput,
                              db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    from app.models.produto import ProdutoDB
    from app.tenant.isolation import require_tenant
    produto = db.query(ProdutoDB).filter(ProdutoDB.id == data.produto_id, ProdutoDB.empresa_id == require_tenant(tenant)).first()
    if produto is None:
        raise HTTPException(404, 'Produto não encontrado para a empresa ativa')
    try:
        from app.services.romana_teto_simulacao import simular_romana_teto_catalogo
        return simular_romana_teto_catalogo(db, produto, data, require_tenant(tenant))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

@router.post("/simulacao-cortina")
def simular_cortina_endpoint(
    data: CortinaSimulacaoInput,
    db: Session = Depends(get_db),
    tenant: TenantContext = Depends(get_current_tenant),
):
    from app.models.produto import ProdutoDB
    from app.tenant.isolation import require_tenant

    from app.services.cortina_simulacao import simular_cortina_catalogo
    try:
        return simular_cortina_catalogo(db, data, require_tenant(tenant))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/")
def listar(db:Session=Depends(get_db),tenant:TenantContext=Depends(get_current_tenant)):return orcamento_service.listar(db,tenant)
@router.get("/{oid}")
def obter(oid:int,db:Session=Depends(get_db),tenant:TenantContext=Depends(get_current_tenant)):
    r=orcamento_service.obter(db,oid,tenant)
    if not r:raise HTTPException(404,"Orçamento não encontrado")
    return r
@router.post("/",status_code=201)
def criar(data:OrcamentoInput,db:Session=Depends(get_db),tenant:TenantContext=Depends(get_current_tenant)):
    try:return orcamento_service.criar(db,data,tenant)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
@router.put("/{oid}")
def atualizar(oid:int,data:OrcamentoUpdate,db:Session=Depends(get_db),tenant:TenantContext=Depends(get_current_tenant)):
    try:r=orcamento_service.atualizar(db,oid,data,tenant)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
    if not r:raise HTTPException(404,"Orçamento não encontrado")
    return r

@router.post("/{oid}/duplicar", status_code=201)
def duplicar(oid: int, db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    try:
        resultado = orcamento_service.duplicar(db, oid, tenant)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if resultado is None:
        raise HTTPException(404, "Orçamento não encontrado")
    return resultado

@router.delete("/{oid}",status_code=204)
def remover(oid:int,db:Session=Depends(get_db),tenant:TenantContext=Depends(get_current_tenant)):
    if not orcamento_service.remover(db,oid,tenant):raise HTTPException(404,"Orçamento não encontrado")


@router.patch("/{oid}/condicoes-revenda")
def atualizar_condicoes_revenda(oid: int, data: OrcamentoCondicoesRevendaInput,
                                db: Session = Depends(get_db),
                                tenant: TenantContext = Depends(get_current_tenant)):
    try:
        r = orcamento_service.atualizar_condicoes_revenda(db, oid, data, tenant)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if r is None:
        raise HTTPException(404, "Orcamento nao encontrado")
    return r


from app.schemas.orcamento import OrcamentoStatusInput

@router.patch("/{oid}/status")
def alterar_status_orcamento(
    oid: int,
    data: OrcamentoStatusInput,
    db: Session = Depends(get_db),
    tenant: TenantContext = Depends(get_current_tenant),
):
    try:
        resultado = orcamento_service.atualizar_status(
            db, oid, data, tenant
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    if resultado is None:
        raise HTTPException(404, "Orcamento nao encontrado")

    return resultado


from app.schemas.orcamento import OrcamentoAlternativaInput, OrcamentoAlternativaAplicarInput
from app.services import orcamento_alternativa


@router.get("/{oid}/alternativa-acionamento")
def obter_alternativa_acionamento(oid: int, db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    try:
        return orcamento_alternativa.consultar(db, oid, tenant)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/{oid}/alternativa-acionamento")
def gerar_alternativa_acionamento(oid: int, data: OrcamentoAlternativaInput, db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    try:
        return orcamento_alternativa.gerar(db, oid, tenant, data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/{oid}/alternativa-acionamento/aplicar")
def aplicar_alternativa_acionamento(oid: int, data: OrcamentoAlternativaAplicarInput, db: Session = Depends(get_db), tenant: TenantContext = Depends(get_current_tenant)):
    try:
        return orcamento_alternativa.aplicar(db, oid, tenant, data.revisao)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
