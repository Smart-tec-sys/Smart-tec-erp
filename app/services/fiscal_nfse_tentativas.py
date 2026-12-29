"""Controle interno durável. Sem rota, sem adaptador HTTP e sem envio real.

A emissão efetiva permanece bloqueada. O transporte injetável abaixo é aceito
somente em SQLite local em memória para provar a regra de não reenvio.
"""
import base64
from datetime import datetime, timezone
import gzip
from hashlib import sha256
import json
import os

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models.fiscal_nfse_tentativa import TentativaNfseDB
from app.models.fiscal_nfse_controle import DpsLocalDB
from app.models.pedido import PedidoDB
from app.services import fiscal_cadastros, fiscal_nfse_conexao, fiscal_nfse_controle as controle
from app.services.fiscal_nfse_assinatura import (
    assinar_dps_local, verificar_assinada, _validar_local, conteudo, ler_xml,
)
from app.services.fiscal_nfse_dps import NS, montar_dps_local
from app.services.fiscal_nfse_preparacao import preparar_nfse
from app.services.fiscal_parametros_nfse import periodo_confirmado
from app.services.fiscal_servicos_nfse import _hash
from app.services import fiscal_nfse_retorno_lab as retorno
from app.services import fiscal_nfse_ambiente as ambiente

AMBIENTE = "HOMOLOGACAO"
ASSINADA = "ASSINADA_LOCAL"
INICIADA = "ENVIO_INICIADO"
CONSULTA = "CONSULTA_NECESSARIA"
REJEICAO = "REJEICAO_INFORMADA"
COMPATIVEL = "RETORNO_COMPATIVEL"
FLAG_ASSINATURA = "SMARTTEC_NFSE_HOMOLOGACAO_ASSINATURA"


def disponivel(db, tenant):
    return (os.getenv(ambiente.flag("ASSINATURA")) == "1"
            and fiscal_nfse_conexao.disponivel(db, tenant)
            and inspect(db.connection()).has_table(TentativaNfseDB.__tablename__))


def _filtro(empresa_id, pedido_id, *, ambiente_dps=None):
    return dict(empresa_id=empresa_id, pedido_id=pedido_id, ambiente=ambiente_dps or ambiente.atual())


def _abrir_assinar(db, tenant, row):
    # Reutiliza exatamente o cofre interno utilizado pela conexão NFSe,
    # sem criar contexto TLS nem fazer request fiscal.
    pfx = senha = None
    try:
        envelope = fiscal_nfse_conexao.consultar_envelope_interno(db, tenant)
        if envelope is None:
            raise ValueError("Certificado A1 não cadastrado no cofre.")
        pfx, senha = fiscal_nfse_conexao.abrir_a1_interno(
            tenant.empresa_id, envelope, fiscal_nfse_conexao.criar_provedor_kms_empresa(tenant.empresa_id))
        return assinar_dps_local(row, pfx, senha.decode("utf-8"))
    finally:
        pfx = senha = None


def _verificar_revisao(db, tenant, row, dados):
    _, inf = _validar_local(row)
    preparacao = preparar_nfse(db, row.pedido_id, tenant, dados.revisao)
    periodo = periodo_confirmado(preparacao.parametros_nfse, dados.revisao.competencia)
    if periodo is None:
        raise ValueError("Confirme os parâmetros fiscais da competência antes de assinar.")
    percentual = periodo.percentual_total_tributos_sn
    if dados.percentual_total_tributos_sn is not None and dados.percentual_total_tributos_sn != percentual:
        raise ValueError("Estimativa de tributos divergente.")
    dados = dados.model_copy(update={"percentual_total_tributos_sn": percentual})
    confirmacao = (getattr(dados, "confirmacao_reserva_producao", False) if row.ambiente == "PRODUCAO"
                   else getattr(dados, "confirmacao_reserva_homologacao", False))
    if not confirmacao or _hash(dados.model_dump(mode="json")) != row.requisicao_hash:
        raise ValueError("Revisão divergente da DPS reservada. Consulte o registro existente.")
    emissao = datetime.fromisoformat(inf.findtext(f"{{{NS}}}dhEmi"))
    reconstruido = montar_dps_local(preparacao, dados, emissao, serie=row.serie, numero=row.numero, ambiente=row.ambiente)
    if reconstruido != bytes(row.xml):
        raise ValueError("Cadastro, venda ou parâmetros mudaram desde a reserva.")


def _verificar_registro(row, tentativa):
    xml = bytes(tentativa.xml_assinado)
    if (tentativa.ambiente != row.ambiente
            or tentativa.empresa_id != row.empresa_id or tentativa.pedido_id != row.pedido_id
            or tentativa.xml_original_sha256 != row.xml_sha256
            or sha256(xml).hexdigest() != tentativa.xml_assinado_sha256):
        raise ValueError("Integridade do registro de assinatura inválida.")
    verificar_assinada(row, xml, tentativa.certificado_sha256)
    return xml


def preparar_assinatura(db, tenant, pedido_id, dados):
    """Assina uma reserva existente; NÃO reserva outra nem inicia transmissão."""
    try:
        fiscal_nfse_conexao.autorizar(db, tenant)
        if not disponivel(db, tenant):
            raise ValueError("Assinatura NFS-e ainda não habilitada.")
        empresa = fiscal_cadastros._empresa(db, tenant, bloquear=True)
        filtro = _filtro(empresa.id, pedido_id)
        venda = db.query(PedidoDB).filter_by(id=pedido_id, empresa_id=empresa.id).with_for_update().one_or_none()
        row = db.query(DpsLocalDB).filter_by(**filtro).with_for_update().one_or_none()
        if venda is None or row is None:
            raise LookupError("DPS local não encontrada na empresa ativa.")
        if (row.cnpj, row.municipio) != controle._contexto(empresa):
            raise ValueError("Contexto da empresa diferente da reserva.")
        _verificar_revisao(db, tenant, row, dados)
        anterior = db.query(TentativaNfseDB).filter_by(**filtro).one_or_none()
        if anterior is not None:
            _verificar_registro(row, anterior)
            status = anterior.status
            db.rollback()
            return status
        xml, fingerprint = _abrir_assinar(db, tenant, row)
        verificar_assinada(row, xml, fingerprint)
        db.add(TentativaNfseDB(**filtro, usuario_id=tenant.user_id,
            xml_original_sha256=row.xml_sha256, xml_assinado_sha256=sha256(xml).hexdigest(),
            certificado_sha256=fingerprint, xml_assinado=xml, status=ASSINADA, tentativas_envio=0))
        db.commit()
        return ASSINADA
    except Exception:
        db.rollback()
        raise


def _pacote_ensaio(xml):
    return json.dumps({"dpsXmlGZipB64": base64.b64encode(gzip.compress(xml, mtime=0)).decode("ascii")},
                      separators=(",", ":")).encode("ascii")


def _classificar(codigo, corpo, row):
    classe = retorno.classificar_retorno(codigo, corpo, row.identificador)
    if classe != retorno.COMPATIVEL:
        return classe
    # Mesmo Id não basta: compara o conteúdo de infDPS com a reserva imutável.
    # Ainda não verifica a assinatura da Sefin/NFSe nem declara autorização.
    try:
        obj = json.loads(corpo.decode("utf-8"), object_pairs_hook=retorno._json_unico)
        raiz = ler_xml(retorno._descompactar(obj["nfseXmlGZipB64"]))
        inf = raiz.find(f"{{{NS}}}infNFSe/{{{NS}}}DPS/{{{NS}}}infDPS")
        _, original = _validar_local(row)
        return COMPATIVEL if conteudo(inf) == conteudo(original) else CONSULTA
    except Exception:
        return CONSULTA


def processar_ensaio(db: Session, empresa_id, pedido_id, transporte):
    """Simula POST/consulta normalizados pelo adaptador fictício; sem rota.

    A interface futura precisará consultar GET /dps/{id} e GET NFSe conforme
    contrato oficial. Até lá, respostas simuladas usam o envelope do laboratório.
    """
    url = db.get_bind().url
    if (url.get_backend_name() != "sqlite" or url.database not in (None, "", ":memory:")
            or db.get_bind().dialect.name != "sqlite"):
        raise ValueError("Transporte de ensaio permitido somente em SQLite em memória.")
    filtro = _filtro(empresa_id, pedido_id, ambiente_dps="HOMOLOGACAO")
    try:
        row = db.query(DpsLocalDB).filter_by(**filtro).one()
        tentativa = db.query(TentativaNfseDB).filter_by(**filtro).one()
        xml = _verificar_registro(row, tentativa)
        ident = row.identificador
        # Snapshot do XML e metadados validados; nunca precisamos reenviar dados
        # da venda atual nem recompor a DPS depois de uma tentativa.
        pacote = _pacote_ensaio(xml)
        q = db.query(TentativaNfseDB).filter_by(**filtro)
        if tentativa.status == COMPATIVEL:
            db.rollback()
            return COMPATIVEL
        adquirida = q.filter_by(status=ASSINADA, tentativas_envio=0).update({
            "status": INICIADA, "tentativas_envio": 1,
            "atualizado_em": datetime.now(timezone.utc)}, synchronize_session=False)
        # A disputa pelo direito de POST é atômica e persiste ANTES de qualquer I/O.
        # Falha no commit ou processo interrompido: nunca repetir o POST.
        db.commit()
    except Exception:
        db.rollback()
        raise
    codigo = corpo = None
    try:
        if adquirida == 1:
            codigo, corpo = transporte.enviar(pacote)
        else:
            codigo, corpo = transporte.consultar(ident[3:])
        row = db.query(DpsLocalDB).filter_by(**filtro).one()
        classe = _classificar(codigo, corpo, row)
    except Exception:
        db.rollback()
        classe = CONSULTA
    try:
        # Nunca rebaixar um retorno já correlacionado, inclusive se uma consulta
        # concorrente voltar vazia. Rejeição informada não libera nova tentativa.
        db.query(TentativaNfseDB).filter_by(**filtro).filter(
            TentativaNfseDB.status != COMPATIVEL, TentativaNfseDB.tentativas_envio == 1
        ).update({
            "status": classe,
            "codigo_http": codigo if type(codigo) is int and 100 <= codigo <= 599 else None,
            "retorno_sha256": sha256(corpo).hexdigest() if isinstance(corpo, bytes) and len(corpo) <= retorno.MAX_BODY else None,
            "atualizado_em": datetime.now(timezone.utc),
        }, synchronize_session=False)
        db.commit()
        status = db.query(TentativaNfseDB.status).filter_by(**filtro).scalar()
        db.rollback()
        return status
    except Exception:
        db.rollback()
        raise
