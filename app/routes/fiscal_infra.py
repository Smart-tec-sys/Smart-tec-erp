from datetime import date
from typing import Annotated, Callable, Literal, TypeVar

from fastapi import APIRouter, Query, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.fiscal import EmissaoFiscalDB, EstabelecimentoFiscalDB
from app.schemas.fiscal_infra import (
    AprovarNcmInput, CaracteristicasNcm, ConfirmarEmissaoProducaoInput, EstabelecimentoInput, GerarXmlNfeInput, NumeracaoInput,
    PrepararDocumentoInput, RegistrarEventoNfeInput, ValidarXmlInput,
)
from app.services import fiscal_documentos, fiscal_infra, fiscal_ncm, fiscal_nfe_central, fiscal_nfe_danfe, fiscal_nfe_emissao, fiscal_nfe_eventos, fiscal_nfe_geracao, fiscal_nfe_preenchimento
from app.services.fiscal_crypto import InfraFiscalIndisponivel
from app.services.fiscal_nfe_autorizacao_sp import RetornoAutorizacaoInconclusivo
from app.tenant.context import TenantContext
from app.tenant.dependencies import get_current_tenant


class RotaFiscalProtegida(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def protegido(request: Request):
            try:
                if (request.method == "POST" and request.url.path.endswith("/certificado") and
                        request.url.scheme != "https" and
                        (request.client is None or request.client.host not in {"127.0.0.1", "::1"})):
                    return JSONResponse(status_code=426, content={"detail": "Upload de certificado exige HTTPS."})
                if request.method in {"POST", "PUT"}:
                    limite = 1024 * 1024 if request.url.path.endswith("/certificado") else 3000000
                    corpo = bytearray()
                    async for parte in request.stream():
                        corpo.extend(parte)
                        if len(corpo) > limite:
                            return JSONResponse(status_code=413, content={"detail": "Requisição fiscal excede o limite."})

                    async def receber():
                        return {"type": "http.request", "body": bytes(corpo), "more_body": False}
                    # Multipart cabe inteiro em memória, abaixo do limiar de
                    # spool; PFX/senha nunca passam por arquivo temporário.
                    request = Request(request.scope, receber)
                response = await handler(request)
                response.headers["Cache-Control"] = "no-store"
                return response
            except RequestValidationError:
                # O handler global padrão inclui inputs. Nunca ecoar senha,
                # certificado, configuração ou XML em erros de validação.
                return JSONResponse(status_code=422, content={"detail": "Dados fiscais inválidos. Revise os campos informados."})
        return protegido


router = APIRouter(route_class=RotaFiscalProtegida)
Db = Annotated[Session, Depends(get_db)]
Tenant = Annotated[TenantContext, Depends(get_current_tenant)]
T = TypeVar("T")


def executar(db: Session, tenant: TenantContext, acao: Callable[[], T], escrita=False) -> T:
    try:
        fiscal_infra.autorizar(db, tenant)
        fiscal_infra.exigir_instalacao(db)
        resultado = acao()
        if escrita:
            db.commit()
        return resultado
    except PermissionError as exc:
        db.rollback()
        raise HTTPException(403, str(exc)) from exc
    except LookupError as exc:
        db.rollback()
        raise HTTPException(404, str(exc)) from exc
    except InfraFiscalIndisponivel as exc:
        db.rollback()
        raise HTTPException(503, str(exc)) from exc
    except RetornoAutorizacaoInconclusivo as exc:
        db.rollback()
        raise HTTPException(502, "Retorno SEFAZ inconclusivo. Consulte a chave; não retransmita.") from exc
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        # Erros SQL contêm parâmetros; não devolver detalhes ao navegador.
        mensagem = "Conflito fiscal de integridade/idempotência." if isinstance(exc, IntegrityError) else str(exc)
        raise HTTPException(409, mensagem) from exc


@router.get("/infra/estabelecimentos")
def listar(db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: [fiscal_infra.resumo_estabelecimento(r) for r in db.query(
        EstabelecimentoFiscalDB).filter_by(empresa_id=tenant.empresa_id).order_by(EstabelecimentoFiscalDB.id).all()])


@router.get("/infra/estabelecimentos/preparar-central")
def preparar_cadastro_central(db: Db, tenant: Tenant):
    return executar(
        db, tenant,
        lambda: fiscal_infra.preparar_estabelecimento_central(db, tenant),
    )


@router.post("/infra/estabelecimentos", status_code=201)
def criar(dados: EstabelecimentoInput, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_infra.criar_estabelecimento(db, tenant, dados), True)


@router.put("/infra/estabelecimentos/{est_id}")
def atualizar(est_id: int, dados: EstabelecimentoInput, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_infra.atualizar_estabelecimento(db, tenant, est_id, dados), True)


@router.post("/infra/estabelecimentos/{est_id}/sincronizar-municipio")
def sincronizar_municipio(est_id: int, db: Db, tenant: Tenant):
    return executar(
        db, tenant,
        lambda: fiscal_infra.sincronizar_municipio_central(
            db, tenant, est_id
        ), True,
    )


@router.get("/infra/estabelecimentos/{est_id}/certificado")
def certificado_status(est_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_infra.status_certificado(db, tenant, est_id))


@router.post("/infra/estabelecimentos/{est_id}/certificado")
async def certificado_upload(est_id: int, db: Db, tenant: Tenant,
                             arquivo: Annotated[UploadFile, File()], senha: Annotated[str, Form(max_length=1024)]):
    if not (arquivo.filename or "").lower().endswith((".pfx", ".p12")):
        await arquivo.close()
        raise HTTPException(422, "Selecione um certificado .pfx ou .p12.")
    try:
        conteudo = await arquivo.read(1024 * 1024 + 1)
        return executar(db, tenant, lambda: fiscal_infra.importar_certificado(db, tenant, est_id, conteudo, senha), True)
    finally:
        await arquivo.close()


@router.post("/infra/estabelecimentos/{est_id}/numeracao")
def numeracao(est_id: int, dados: NumeracaoInput, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_documentos.configurar_numeracao(db, tenant, est_id, dados), True)


@router.get("/infra/ncm/pesquisar")
def pesquisar_ncm(db: Db, tenant: Tenant,
                  busca: str = Query(min_length=2, max_length=200),
                  limite: int = Query(default=30, ge=1, le=100)):
    return executar(
        db, tenant,
        lambda: fiscal_ncm.pesquisar_ncm(
            db, tenant, busca, limite
        )
    )


@router.post("/infra/ncm/atualizar")
def atualizar_ncm(db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_ncm.importar_tabela(db, tenant, fiscal_ncm.baixar_oficial()), True)


@router.post("/infra/ncm/produtos/{produto_id}/analisar")
def analisar_ncm(produto_id: int, dados: CaracteristicasNcm, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_ncm.classificar(db, tenant, produto_id, dados))


@router.post("/infra/ncm/produtos/{produto_id}/aprovar", status_code=201)
def aprovar_ncm(produto_id: int, dados: AprovarNcmInput, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_ncm.aprovar(db, tenant, produto_id, dados), True)


@router.post("/infra/documentos", status_code=201)
def preparar_documento(dados: PrepararDocumentoInput, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_documentos.preparar(db, tenant, dados), True)


@router.get("/infra/documentos")
def listar_nfe(db: Db, tenant: Tenant,
               busca: str | None = Query(default=None, max_length=200),
               ambiente: Literal["HOMOLOGACAO", "PRODUCAO"] | None = None,
               inicio: date | None = None, fim: date | None = None,
               pagina: int = Query(default=1, ge=1, le=100000),
               limite: int = Query(default=25, ge=1, le=100)):
    return executar(db, tenant, lambda: fiscal_nfe_central.listar(
        db, tenant, busca, ambiente, inicio, fim, pagina, limite))


@router.get("/infra/documentos/{documento_id}")
def consultar_documento(documento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_documentos.resumo(fiscal_documentos.documento(db, tenant, documento_id)))


@router.get("/infra/vendas/{pedido_id}/nota-existente")
def nota_existente(pedido_id: int, estabelecimento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_nfe_preenchimento.nota_existente_da_venda(
        db, tenant, pedido_id, estabelecimento_id))


@router.get("/infra/documentos/{documento_id}/dados-conferencia")
def dados_conferencia(documento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_nfe_preenchimento.dados_para_conferencia(db, tenant, documento_id))


@router.get("/infra/documentos/{documento_id}/eventos")
def eventos(documento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_documentos.historico(db, tenant, documento_id))


@router.get("/infra/documentos/{documento_id}/eventos-nfe")
def consultar_eventos_nfe(documento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_nfe_eventos.consultar(db, tenant, documento_id))


@router.post("/infra/documentos/{documento_id}/eventos-nfe")
def registrar_evento_nfe(documento_id: int, dados: RegistrarEventoNfeInput, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_nfe_eventos.registrar(db, tenant, documento_id, dados))


@router.get("/infra/documentos/{documento_id}/eventos-nfe/{evento_id}/xml")
def xml_evento_nfe(documento_id: int, evento_id: int, db: Db, tenant: Tenant):
    def obter():
        xml = fiscal_nfe_eventos.xml_evento(db, tenant, documento_id, evento_id)
        return Response(xml, media_type="application/xml", headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="nfe-{documento_id}-evento-{evento_id}.xml"',
        })
    return executar(db, tenant, obter)


@router.post("/infra/documentos/{documento_id}/validar")
def validar(documento_id: int, dados: ValidarXmlInput, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_documentos.validar(db, tenant, documento_id, dados), True)


@router.post("/infra/documentos/{documento_id}/gerar-xml")
def gerar_xml(documento_id: int, dados: GerarXmlNfeInput, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_nfe_geracao.gerar_xml(db, tenant, documento_id, dados),
                    escrita=fiscal_documentos.modo_aprovacao_documento())


@router.post("/infra/documentos/{documento_id}/assinar")
def assinar(documento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_documentos.assinar(db, tenant, documento_id), True)


@router.get("/infra/documentos/{documento_id}/diagnostico-wsdl-homologacao")
def diagnostico_wsdl(documento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_nfe_emissao.diagnosticar_wsdl(db, tenant, documento_id))


@router.get("/infra/documentos/{documento_id}/emissao")
def estado_emissao(documento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_nfe_emissao.consultar_estado(db, tenant, documento_id))


@router.post("/infra/documentos/{documento_id}/emitir-homologacao")
def emitir_homologacao(documento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_nfe_emissao.transmitir(db, tenant, documento_id))


@router.post("/infra/documentos/{documento_id}/consultar-homologacao")
def consultar_homologacao(documento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_nfe_emissao.consultar(db, tenant, documento_id))


@router.post("/infra/documentos/{documento_id}/recuperar-217-homologacao")
def recuperar_217_homologacao(documento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_nfe_emissao.recuperar_217(db, tenant, documento_id))


@router.post("/infra/documentos/{documento_id}/emitir-producao")
def emitir_producao(documento_id: int, db: Db, tenant: Tenant,
                     dados: ConfirmarEmissaoProducaoInput | None = None):
    return executar(db, tenant, lambda: fiscal_nfe_emissao.transmitir_producao(
        db, tenant, documento_id, confirmacao=dados))


@router.post("/infra/documentos/{documento_id}/consultar-producao")
def consultar_producao(documento_id: int, db: Db, tenant: Tenant):
    return executar(db, tenant, lambda: fiscal_nfe_emissao.consultar_producao(db, tenant, documento_id))


@router.get("/infra/documentos/{documento_id}/xml-autorizado")
def xml_autorizado(documento_id: int, db: Db, tenant: Tenant):
    def obter():
        row = fiscal_documentos.documento(db, tenant, documento_id)
        fiscal_nfe_emissao._exigir_tabela(db)
        emissao = db.query(EmissaoFiscalDB).filter_by(
            empresa_id=row.empresa_id, documento_id=row.id, status="AUTORIZADA",
        ).one_or_none()
        if emissao is None or not emissao.xml_autorizado:
            raise ValueError("Não há XML autorizado para este documento.")
        return Response(emissao.xml_autorizado, media_type="application/xml", headers={
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="nfe-{row.id}-{row.ambiente.lower()}-{"original" if row.status == "CANCELADO" else "autorizada"}.xml"',
        })
    return executar(db, tenant, obter)


@router.get("/infra/documentos/{documento_id}/xml")
def xml(documento_id: int, db: Db, tenant: Tenant):
    def obter():
        row = fiscal_documentos.documento(db, tenant, documento_id)
        if not row.xml_assinado:
            raise ValueError("Documento ainda não possui XML assinado.")
        return Response(row.xml_assinado, media_type="application/xml",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "Content-Disposition": f'attachment; filename="nfe-{row.id}-assinado-nao-autorizado.xml"'})
    return executar(db, tenant, obter)


@router.get("/infra/documentos/{documento_id}/danfe")
def danfe(documento_id: int, db: Db, tenant: Tenant):
    def obter():
        row = fiscal_documentos.documento(db, tenant, documento_id)
        pdf = fiscal_nfe_danfe.gerar(db, tenant, documento_id)
        return Response(pdf, media_type="application/pdf", headers={
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="danfe-{documento_id}-{row.ambiente.lower()}.pdf"',
        })
    return executar(db, tenant, obter)

