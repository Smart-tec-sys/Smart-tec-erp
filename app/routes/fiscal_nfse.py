"""Preparação, controle e transmissão controlada de homologação da NFS-e."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from pydantic import ValidationError

from app.database import get_db
from app.admin.dependencies import get_current_platform_member
from app.admin.service import PlatformMemberContext
from app.routes.fiscal_infra import RotaFiscalProtegida
from app.schemas.fiscal_nfse import PreparacaoNfse, RevisaoNfseInput, PerfilServicoInput, PerfilServicoNfse, DpsPrevia, DpsPreviaInput, ParametrosNfseEmpresa, ParametrosNfsePeriodoInput, ControleNfse, NumeracaoDpsInput, DpsLocal, DpsLocalInput, DiagnosticoConexaoNfse, DiagnosticoConexaoNfseInput, ConsultaDpsNfse, ConsultaDpsNfseInput, ConsultaAliquotaNfse, ConsultaAliquotaNfseInput
from app.schemas.fiscal_nfse import EnsaioNfse, EnsaioNfseInput, EnsaioAssinaturaA1Nfse, EnsaioAssinaturaA1NfseInput
from app.schemas.fiscal_nfse import ContratoApiNfse, ContratoApiNfseInput
from app.services.fiscal_nfse_retorno_lab import executar_ensaio
from app.services.fiscal_nfse_preparacao import preparar_nfse
from app.services.fiscal_infra import autorizar
from app.services.fiscal_nfse_dps import validar_dps_venda
from app.services import fiscal_servicos_nfse, fiscal_parametros_nfse, fiscal_nfse_controle, fiscal_nfse_conexao
from app.services import fiscal_nfse_contrato, fiscal_nfse_emissao
from app.schemas.fiscal_nfse import EmissaoNfseHomolog, EmissaoNfseHomologInput
from app.schemas.fiscal_nfse import NumeracaoDpsProducaoInput, DpsLocalProducaoInput, EmissaoNfseProducaoInput
from app.services import fiscal_nfse_ambiente as ambiente
from app.tenant.context import TenantContext
from app.tenant.dependencies import get_current_tenant
from app.tenant.isolation import TenantContextRequiredError

router = APIRouter(route_class=RotaFiscalProtegida)
Db = Annotated[Session, Depends(get_db)]
Tenant = Annotated[TenantContext, Depends(get_current_tenant)]
Venda = Annotated[int, Path(gt=0)]


def _consultar(db, pedido_id, tenant, revisao=None):
    try:
        preparacao = preparar_nfse(db, pedido_id, tenant, revisao)
        preparacao.ambiente = ambiente.atual()
        if fiscal_nfse_controle.disponivel(db):
            producao = ambiente.atual() == "PRODUCAO"
            preparacao.controle_homologacao = not producao
            preparacao.controle_producao = producao
            envio = fiscal_nfse_emissao.disponivel(db, tenant)
            preparacao.envio_teste_disponivel = envio and not producao
            preparacao.emissao_habilitada = envio and producao
            preparacao.dps_local = fiscal_nfse_controle.consultar_venda(db, tenant, pedido_id)
            preparacao.pode_reservar_dps_local = fiscal_nfse_controle.pode_reservar(db, tenant) and preparacao.dps_local is None
        return preparacao
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(503, "Consulta fiscal indisponível.") from exc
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


def _consulta_aliquota_permitida(db, tenant):
    if fiscal_nfse_conexao.consulta_aliquota_disponivel(db, tenant):
        try:
            autorizar(db, tenant)
        except PermissionError:
            pass
        else:
            return True
    return False


@router.get("/nfse/servicos/{servico_id}", response_model=PerfilServicoNfse)
def consultar_perfil_servico(servico_id: Venda, db: Db, tenant: Tenant):
    def acao():
        perfil = fiscal_servicos_nfse.ler_perfil(db, tenant, servico_id)
        return {**perfil, "consulta_aliquota_disponivel": _consulta_aliquota_permitida(db, tenant)}
    return _cadastro(db, acao)


@router.put("/nfse/servicos/{servico_id}", response_model=PerfilServicoNfse)
def salvar_perfil_servico(servico_id: Venda, dados: PerfilServicoInput, db: Db, tenant: Tenant):
    def acao():
        consulta = _consulta_aliquota_permitida(db, tenant)
        perfil = fiscal_servicos_nfse.salvar_perfil(db, tenant, servico_id, dados)
        return {**perfil, "consulta_aliquota_disponivel": consulta}
    return _cadastro(db, acao)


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
    def acao():
        params = fiscal_parametros_nfse.ler_parametros(db, tenant)
        controle = fiscal_nfse_controle.controle(db, tenant)
        if ambiente.atual() == "PRODUCAO":
            params.controle_producao = controle
        else:
            params.controle_homologacao = controle
        params.emissao_habilitada = controle.emissao_habilitada
        return params
    return _cadastro(db, acao)


@router.put("/nfse/parametros", response_model=ParametrosNfseEmpresa)
def salvar_parametros_nfse(dados: ParametrosNfsePeriodoInput, db: Db, tenant: Tenant):
    def acao():
        params = fiscal_parametros_nfse.salvar_parametros(db, tenant, dados)
        controle = fiscal_nfse_controle.controle(db, tenant)
        if ambiente.atual() == "PRODUCAO":
            params.controle_producao = controle
        else:
            params.controle_homologacao = controle
        params.emissao_habilitada = controle.emissao_habilitada
        return params
    return _cadastro(db, acao)


def _controle_local(db, acao):
    # Não devolver detalhes do banco, XML, CNPJ, parâmetros ou segredos em erros.
    try:
        return acao()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(503, "Controle local indisponível ou sequência em conflito. Consulte o registro novamente.") from exc
    except (PermissionError, TenantContextRequiredError) as exc:
        db.rollback()
        raise HTTPException(403, str(exc)) from exc
    except LookupError as exc:
        db.rollback()
        raise HTTPException(404, str(exc)) from exc
    except ValidationError as exc:
        db.rollback()
        raise HTTPException(409, "Cadastro fiscal inválido.") from exc
    except (ValueError, RuntimeError) as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc


@router.get("/nfse/controle-homologacao", response_model=ControleNfse)
def consultar_controle_nfse(db: Db, tenant: Tenant):
    _exigir_ambiente("HOMOLOGACAO")
    return _controle_local(db, lambda: fiscal_nfse_controle.controle(db, tenant))


@router.put("/nfse/numeracao-homologacao", response_model=ControleNfse)
def configurar_numeracao_nfse(dados: NumeracaoDpsInput, db: Db, tenant: Tenant):
    _exigir_ambiente("HOMOLOGACAO")
    return _controle_local(db, lambda: fiscal_nfse_controle.configurar_numeracao(db, tenant, dados))


@router.post("/vendas/{pedido_id}/nfse/dps-local", response_model=DpsLocal)
def reservar_dps_local(pedido_id: Venda, dados: DpsLocalInput, db: Db, tenant: Tenant):
    _exigir_ambiente("HOMOLOGACAO")
    return _controle_local(db, lambda: fiscal_nfse_controle.reservar(db, tenant, pedido_id, dados))


@router.get("/vendas/{pedido_id}/nfse/dps-local", response_model=DpsLocal | None)
def consultar_dps_local(pedido_id: Venda, db: Db, tenant: Tenant):
    _exigir_ambiente("HOMOLOGACAO")
    return _controle_local(db, lambda: fiscal_nfse_controle.consultar_venda(db, tenant, pedido_id))


@router.post("/vendas/{pedido_id}/nfse/dps-local/ensaio-assinatura-a1", response_model=EnsaioAssinaturaA1Nfse)
def ensaiar_assinatura_a1_nfse(pedido_id: Venda, dados: EnsaioAssinaturaA1NfseInput, db: Db, tenant: Tenant):
    return _controle_local(db, lambda: fiscal_nfse_controle.ensaiar_assinatura_a1(db, tenant, pedido_id))


@router.post("/nfse/diagnostico-conexao", response_model=DiagnosticoConexaoNfse)
def diagnosticar_conexao_nfse(dados: DiagnosticoConexaoNfseInput, db: Db, tenant: Tenant):
    return _controle_local(db, lambda: fiscal_nfse_conexao.diagnosticar(db, tenant))


@router.post("/nfse/diagnostico-contrato-homologacao", response_model=ContratoApiNfse)
def diagnosticar_contrato_nfse(dados: ContratoApiNfseInput, db: Db, tenant: Tenant):
    return _controle_local(db, lambda: fiscal_nfse_contrato.consultar_contrato(db, tenant))


@router.post("/nfse/ensaio-assinatura-retorno", response_model=EnsaioNfse)
def ensaiar_assinatura_retorno_nfse(dados: EnsaioNfseInput, db: Db, tenant: Tenant):
    def acao():
        empresa_id = autorizar(db, tenant)
        if not fiscal_nfse_conexao.disponivel(db, tenant):
            raise LookupError("Ensaio local indisponível neste ambiente.")
        # Não abre o cofre, não usa vendas, não reserva numeração nem chama rede.
        if not executar_ensaio():
            raise RuntimeError("Ensaio local não concluído.")
        return EnsaioNfse(empresa_id=empresa_id)
    return _controle_local(db, acao)


@router.post("/nfse/consultar-dps-homologacao", response_model=ConsultaDpsNfse)
def consultar_dps_homologacao(dados: ConsultaDpsNfseInput, db: Db, tenant: Tenant):
    return _controle_local(db, lambda: fiscal_nfse_conexao.consultar_dps(db, tenant, dados))


@router.post("/nfse/servicos/{servico_id}/consultar-aliquota-homologacao", response_model=ConsultaAliquotaNfse)
def consultar_aliquota_nfse(servico_id: Venda, dados: ConsultaAliquotaNfseInput, db: Db, tenant: Tenant):
    return _controle_local(db, lambda: fiscal_nfse_conexao.consultar_aliquota(db, tenant, servico_id, dados))


@router.get("/vendas/{pedido_id}/nfse/emissao-homologacao", response_model=EmissaoNfseHomolog)
def consultar_emissao_homologacao(pedido_id: Venda, db: Db, tenant: Tenant):
    _exigir_ambiente("HOMOLOGACAO")
    return _controle_local(db, lambda: fiscal_nfse_emissao.status(db, tenant, pedido_id))


@router.post("/vendas/{pedido_id}/nfse/emissao-homologacao", response_model=EmissaoNfseHomolog)
def processar_emissao_homologacao(pedido_id: Venda, dados: EmissaoNfseHomologInput, db: Db, tenant: Tenant):
    _exigir_ambiente("HOMOLOGACAO")
    return _controle_local(db, lambda: fiscal_nfse_emissao.processar(db, tenant, pedido_id, dados))



def _exigir_ambiente(nome):
    try:
        ativo = ambiente.atual()
    except ValueError as exc:
        raise HTTPException(409, "Configuração do ambiente da NFS-e inválida.") from exc
    if ativo != nome:
        raise HTTPException(404, "Operação indisponível neste ambiente da NFS-e.")


@router.get("/nfse/controle-producao", response_model=ControleNfse)
def consultar_controle_producao(db: Db, tenant: Tenant):
    _exigir_ambiente("PRODUCAO")
    return _controle_local(db, lambda: fiscal_nfse_controle.controle(db, tenant))


@router.put("/nfse/numeracao-producao", response_model=ControleNfse)
def configurar_numeracao_producao(dados: NumeracaoDpsProducaoInput, db: Db, tenant: Tenant):
    _exigir_ambiente("PRODUCAO")
    return _controle_local(db, lambda: fiscal_nfse_controle.configurar_numeracao(db, tenant, dados))


@router.get("/vendas/{pedido_id}/nfse/dps-local-producao", response_model=DpsLocal | None)
def consultar_dps_local_producao(pedido_id: Venda, db: Db, tenant: Tenant):
    _exigir_ambiente("PRODUCAO")
    return _controle_local(db, lambda: fiscal_nfse_controle.consultar_venda(db, tenant, pedido_id))


@router.post("/vendas/{pedido_id}/nfse/dps-local-producao", response_model=DpsLocal)
def reservar_dps_local_producao(pedido_id: Venda, dados: DpsLocalProducaoInput, db: Db, tenant: Tenant):
    _exigir_ambiente("PRODUCAO")
    return _controle_local(db, lambda: fiscal_nfse_controle.reservar(db, tenant, pedido_id, dados))


@router.get("/vendas/{pedido_id}/nfse/emissao-producao", response_model=EmissaoNfseHomolog)
def consultar_emissao_producao(pedido_id: Venda, db: Db, tenant: Tenant):
    _exigir_ambiente("PRODUCAO")
    return _controle_local(db, lambda: fiscal_nfse_emissao.status(db, tenant, pedido_id))


@router.post("/vendas/{pedido_id}/nfse/emissao-producao", response_model=EmissaoNfseHomolog)
def processar_emissao_producao(pedido_id: Venda, dados: EmissaoNfseProducaoInput, db: Db, tenant: Tenant):
    _exigir_ambiente("PRODUCAO")
    return _controle_local(db, lambda: fiscal_nfse_emissao.processar(db, tenant, pedido_id, dados))


@router.post("/nfse/diagnostico-contrato-producao", response_model=ContratoApiNfse)
def diagnosticar_contrato_producao(
    dados: ContratoApiNfseInput, db: Db, tenant: Tenant,
    member: Annotated[PlatformMemberContext, Depends(get_current_platform_member)],
):
    _exigir_ambiente("PRODUCAO")
    if not (member.is_platform_owner or member.is_platform_administrator):
        raise HTTPException(403, "Diagnóstico reservado à administração da plataforma.")
    return _controle_local(db, lambda: fiscal_nfse_contrato.consultar_contrato_ambiente(db, tenant))



def _xml_nfse_validado(pedido_id: Venda, db: Db, tenant: Tenant):
    from fastapi.responses import Response
    from hashlib import sha256
    from app.models.fiscal_nfse_tentativa import ResultadoNfseDB
    from app.services import fiscal_nfse_tentativas as tentativas

    def acao():
        resumo = fiscal_nfse_emissao.status(db, tenant, pedido_id)

        if (
            resumo.assinatura_retorno != "VALIDADA"
            or not resumo.numero_nfse
            or not resumo.xml_retorno_preservado
        ):
            raise ValueError(
                "Autoriza??o oficial da NFS-e ainda n?o confirmada."
            )

        filtro = tentativas._filtro(tenant.empresa_id, pedido_id)
        resultado = db.query(ResultadoNfseDB).filter_by(
            **filtro
        ).one_or_none()

        if resultado is None or not resultado.xml_retorno:
            raise LookupError("XML da NFS-e indispon?vel.")

        xml = bytes(resultado.xml_retorno)

        if sha256(xml).hexdigest() != resultado.xml_sha256:
            raise ValueError("Integridade do XML inv?lida.")

        nome = (
            f"nfse-{resumo.numero_nfse}-"
            f"{resumo.ambiente.lower()}.xml"
        )

        return Response(
            content=xml,
            media_type="application/xml",
            headers={
                "Content-Disposition":
                    f'attachment; filename="{nome}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    return _controle_local(db, acao)


@router.get("/vendas/{pedido_id}/nfse/xml")
def baixar_xml_nfse(pedido_id: Venda, db: Db, tenant: Tenant):
    return _xml_nfse_validado(pedido_id, db, tenant)


@router.get("/vendas/{pedido_id}/nfse/pdf")
def baixar_pdf_nfse(pedido_id: Venda, db: Db, tenant: Tenant):
    from fastapi.responses import Response
    from brazilfiscalreport.danfse import Danfse

    xml = _xml_nfse_validado(pedido_id, db, tenant)

    try:
        pdf = bytes(Danfse(xml=xml.body.decode("utf-8")).output())

        if not pdf.startswith(b"%PDF-"):
            raise ValueError("PDF invalido.")

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Nao foi possivel gerar o DANFSe."
        ) from None

    nome = xml.headers["content-disposition"].replace(
        ".xml", ".pdf"
    )

    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": nome,
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
