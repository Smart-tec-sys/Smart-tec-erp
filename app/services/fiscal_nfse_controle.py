"""Reserva transacional e consulta local da DPS, sem assinatura de documento.

Produção consulta a existência da DPS inicial via mTLS antes de gravar a sequência.
Controle separado por ambiente; flags não autorizam transmissão. A reserva
não corresponde a uma NFS-e emitida, nem altera os vínculos fiscais da venda.
"""
from datetime import datetime
from hashlib import sha256
import os
import re
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from lxml import etree
from sqlalchemy import inspect
from sqlalchemy.orm import defer

from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
from app.models.fiscal_certificado_cofre import FiscalCertificadoCofreDB
from app.models.pedido import PedidoDB
from app.schemas.fiscal_nfse import ControleNfse, DpsLocal, EnsaioAssinaturaA1Nfse
from app.services.fiscal_nfse_assinatura_a1 import ensaiar_xml_a1, validar_dps_local
from app.services import fiscal_cadastros, fiscal_nfse_conexao, fiscal_nfse_transporte, fiscal_service
from app.services import fiscal_nfse_ambiente as ambiente
from app.services.fiscal_nfse_dps import NS, _documento, _municipio, montar_dps_local
from app.services.fiscal_nfse_preparacao import preparar_nfse
from app.services.fiscal_parametros_nfse import periodo_confirmado
from app.services.fiscal_servicos_nfse import _hash

MAX_NUMERO = 999999999999999
TABELAS = {"fiscal_nfse_numeracoes", "fiscal_nfse_dps_locais"}


def disponivel(db):
    return (ambiente.controle_habilitado()
            and (ambiente.atual() != "PRODUCAO" or ambiente.banco_producao_autorizado(db))
            and TABELAS.issubset(set(inspect(db.connection()).get_table_names())))


def _exigir(db, tenant):
    fiscal_cadastros.exigir_admin(db, tenant)
    if not disponivel(db):
        raise ValueError("Controle local da NFS-e não habilitado neste ambiente.")


def _contexto(empresa):
    cnpj = _documento(empresa.documento)
    if len(cnpj) != 14:
        raise ValueError("Configure CNPJ numérico válido para o prestador.")
    cfg = fiscal_service._configuracao(empresa)
    if cfg.regime_tributario not in ("SIMPLES_NACIONAL", "MEI"):
        raise ValueError("Configure o regime do Simples Nacional ou MEI.")
    return cnpj, _municipio(cfg.endereco.codigo_municipio)


def _sequencia(db, empresa_id):
    return db.query(NumeracaoDpsDB).filter_by(empresa_id=empresa_id, ambiente=ambiente.atual()).one_or_none()


def _registro(db, empresa_id, pedido_id, *, verificar_xml=False):
    query = db.query(DpsLocalDB)
    if not verificar_xml:
        query = query.options(defer(DpsLocalDB.xml))
    return query.filter_by(empresa_id=empresa_id, pedido_id=pedido_id, ambiente=ambiente.atual()).one_or_none()


def _resumo(row):
    return DpsLocal(empresa_id=row.empresa_id, pedido_id=row.pedido_id, ambiente=row.ambiente, serie=row.serie,
                    numero=str(row.numero), total_servicos=row.total_servicos,
                    aviso=("DPS de produção reservada. Consulte a situação de envio; não reserve outro número."
                           if row.ambiente == "PRODUCAO" else
                           "Reserva local de homologação, sem valor fiscal. Consulte a situação de envio separadamente."),
                    criado_em=row.criado_em.isoformat())


def controle(db, tenant):
    empresa = fiscal_cadastros._empresa(db, tenant)
    if not disponivel(db):
        return ControleNfse(empresa_id=empresa.id, ambiente=ambiente.atual(), disponivel=False,
                            aviso="Controle local da NFS-e bloqueado neste ambiente.")
    seq = _sequencia(db, empresa.id)
    try:
        contexto_valido = seq is not None and (seq.cnpj, seq.municipio) == _contexto(empresa)
    except ValueError:
        contexto_valido = False
    # Consulta apenas a existência do envelope, jamais o PFX, senha, KMS ou XML.
    cofre = None
    if "fiscal_certificados_cofre" in inspect(db.connection()).get_table_names():
        cofre = db.query(FiscalCertificadoCofreDB.empresa_id).filter_by(empresa_id=empresa.id).first() is not None
    rows = db.query(DpsLocalDB).options(defer(DpsLocalDB.xml)).filter_by(empresa_id=empresa.id, ambiente=ambiente.atual()).order_by(DpsLocalDB.id.desc()).limit(50).all()
    from app.services import fiscal_nfse_emissao
    envio = fiscal_nfse_emissao.disponivel(db, tenant)
    return ControleNfse(empresa_id=empresa.id, ambiente=ambiente.atual(), disponivel=True,
                        emissao_habilitada=envio if ambiente.atual() == "PRODUCAO" else False,
                        envio_teste_disponivel=envio if ambiente.atual() == "HOMOLOGACAO" else False,
                        serie=seq.serie if seq else None, proximo_numero=str(seq.proximo_numero) if seq else None,
                        contexto_valido=contexto_valido, cofre_a1_armazenado=cofre,
                        diagnostico_conexao_disponivel=fiscal_nfse_conexao.disponivel(db, tenant),
                        consulta_dps_disponivel=fiscal_nfse_conexao.consulta_dps_disponivel(db, tenant), registros=[_resumo(r) for r in rows],
                        aviso=(("Produção SEFIN Nacional V2. Emissão habilitada explicitamente." if envio else
                                "Emissão em produção bloqueada.") if ambiente.atual() == "PRODUCAO" else
                               "Somente homologação; envio de teste habilitado." if envio else
                               "Somente controle local de homologação; transmissão indisponível."))


def pode_reservar(db, tenant):
    if not disponivel(db):
        return False
    try:
        fiscal_cadastros.exigir_admin(db, tenant)
    except HTTPException as exc:
        if exc.status_code == 403:
            return False
        raise
    empresa = fiscal_cadastros._empresa(db, tenant)
    seq = _sequencia(db, empresa.id)
    try:
        return bool(seq and seq.proximo_numero <= MAX_NUMERO and
                    (seq.cnpj, seq.municipio) == _contexto(empresa))
    except ValueError:
        return False


def _confirmar_ambiente(dados, confirmacao):
    if ambiente.atual() == "PRODUCAO":
        if getattr(dados, "ambiente", None) != "PRODUCAO" or getattr(dados, confirmacao, False) is not True:
            raise ValueError("Confirme explicitamente a operação da NFS-e em produção.")
    elif getattr(dados, "ambiente", "HOMOLOGACAO") != "HOMOLOGACAO":
        raise ValueError("Operação de outro ambiente bloqueada.")


def _verificar_numero_nacional(db, tenant, empresa, cnpj, municipio, serie, numero):
    """Consulta somente leitura, antes de gravar a sequência de produção."""
    if not fiscal_nfse_conexao.consulta_dps_disponivel(db, tenant):
        raise ValueError("Consulta nacional indisponível. Nenhuma sequência foi gravada.")
    titular, cnpj_a1, _, contexto = fiscal_nfse_conexao._preparar_contexto(db, tenant)
    if titular.id != empresa.id or cnpj_a1 != cnpj:
        raise ValueError("Certificado não pertence à empresa ativa.")
    ident = f"{municipio}2{cnpj}{serie:05d}{numero:015d}"
    sem_nfse, resposta, head = fiscal_nfse_transporte.verificar_ausencia_dps_producao(contexto, "/v2", ident)
    if not sem_nfse:
        if resposta.codigo_http == 200 or (head is not None and head.codigo_http == 200):
            raise ValueError("Já existe NFS-e para esta DPS. Nenhuma sequência foi gravada; escolha uma série própria diferente.")
        diagnostico = fiscal_nfse_transporte.resumo_consulta_ausencia(resposta, head)
        raise ValueError("A SEFIN não confirmou a inexistência da NFS-e para esta DPS. Nenhuma sequência foi gravada. " + diagnostico)


def configurar_numeracao(db, tenant, dados):
    _exigir(db, tenant)
    _confirmar_ambiente(dados, "confirmacao_producao")
    empresa = fiscal_cadastros._empresa(db, tenant, bloquear=True)
    try:
        cnpj, municipio = _contexto(empresa)
        seq = _sequencia(db, empresa.id)
        if seq:
            # Não permitir reinicialização, retrocesso ou troca de identidade, nem se a venda foi alterada.
            if ((seq.cnpj, seq.municipio, seq.serie, seq.proximo_numero)
                    != (cnpj, municipio, dados.serie, dados.proximo_numero)):
                raise ValueError("Numeração já configurada. Não é permitido reinicializar ou alterar a sequência.")
        else:
            if ambiente.atual() == "PRODUCAO":
                _verificar_numero_nacional(db, tenant, empresa, cnpj, municipio, dados.serie, dados.proximo_numero)
            db.add(NumeracaoDpsDB(empresa_id=empresa.id, ambiente=ambiente.atual(), cnpj=cnpj, municipio=municipio,
                                 serie=dados.serie, proximo_numero=dados.proximo_numero, usuario_id=tenant.user_id))
        db.commit()
        return controle(db, tenant)
    except Exception:
        db.rollback()
        raise


def consultar_venda(db, tenant, pedido_id):
    empresa = fiscal_cadastros._empresa(db, tenant)
    if not disponivel(db):
        return None
    if not db.query(PedidoDB.id).filter_by(id=pedido_id, empresa_id=empresa.id).first():
        raise LookupError("Venda não encontrada na empresa ativa.")
    row = _registro(db, empresa.id, pedido_id)
    return _resumo(row) if row else None


def ensaiar_assinatura_a1(db, tenant, pedido_id):
    # Mesmo isolamento de banco, tenant, ambiente e flags do diagnostico A1.
    if not fiscal_nfse_conexao.disponivel(db, tenant) or not disponivel(db):
        raise LookupError("Ensaio A1 indisponível neste ambiente.")
    _exigir(db, tenant)
    empresa = fiscal_cadastros._empresa(db, tenant)
    row = _registro(db, empresa.id, pedido_id, verificar_xml=True)
    if row is None:
        raise LookupError("DPS local não encontrada na empresa ativa.")
    seq = _sequencia(db, empresa.id)
    if (row.status != "PREPARADA_LOCAL" or seq is None
            or (row.cnpj, row.municipio) != _contexto(empresa)
            or (seq.cnpj, seq.municipio, seq.serie) != (row.cnpj, row.municipio, row.serie)
            or not 1 <= row.numero < seq.proximo_numero):
        raise ValueError("Contexto da DPS local divergente. Consulte o suporte.")
    xml = bytes(row.xml)
    if sha256(xml).hexdigest() != row.xml_sha256:
        raise ValueError("Integridade do registro local inválida. Consulte o suporte.")
    argumentos = dict(identificador=row.identificador, cnpj=row.cnpj, municipio=row.municipio,
                      serie=row.serie, numero=row.numero, ambiente=row.ambiente)
    validar_dps_local(xml, **argumentos)
    # Apenas leitura. A chave e o certificado nunca sao devolvidos ao cliente;
    # a assinatura de ensaio nao substitui o XML original nem vira documento fiscal.
    with fiscal_nfse_conexao._a1_validado(db, tenant) as (titular, cnpj, pfx, senha, chave, certificado):
        if titular.id != empresa.id or cnpj != row.cnpj:
            raise ValueError("Identidade do A1 incompatível com a DPS local.")
        if not ensaiar_xml_a1(xml, **argumentos, chave=chave, certificado=certificado):
            raise ValueError("Ensaio de assinatura A1 não concluído.")
    return EnsaioAssinaturaA1Nfse(empresa_id=empresa.id, pedido_id=row.pedido_id,
                                serie=row.serie, numero=str(row.numero), ambiente=row.ambiente)


def reservar(db, tenant, pedido_id, dados):
    _exigir(db, tenant)
    _confirmar_ambiente(dados, "confirmacao_reserva_producao")
    # Serializa configuração/reserva pelo mesmo registro de empresa no PostgreSQL.
    empresa = fiscal_cadastros._empresa(db, tenant, bloquear=True)
    try:
        venda = db.query(PedidoDB).filter_by(id=pedido_id, empresa_id=empresa.id).with_for_update().one_or_none()
        if venda is None:
            raise LookupError("Venda não encontrada na empresa ativa.")
        seq = _sequencia(db, empresa.id)
        if seq is None:
            raise ValueError("Configure a numeração deste ambiente em Fiscal → NFS-e.")
        if (seq.cnpj, seq.municipio) != _contexto(empresa):
            raise ValueError("O CNPJ ou município da sequência mudou. Revisão administrativa necessária.")
        preparacao = preparar_nfse(db, pedido_id, tenant, dados.revisao)
        periodo = periodo_confirmado(preparacao.parametros_nfse, dados.revisao.competencia)
        if periodo is None:
            raise ValueError("Confirme os parâmetros fiscais da competência antes de reservar uma DPS.")
        percentual = periodo.percentual_total_tributos_sn
        if dados.percentual_total_tributos_sn is not None and dados.percentual_total_tributos_sn != percentual:
            raise ValueError("Estimativa de tributos divergente dos parâmetros confirmados.")
        dados = dados.model_copy(update={"percentual_total_tributos_sn": percentual})
        req_hash = _hash(dados.model_dump(mode="json"))
        anterior = _registro(db, empresa.id, venda.id, verificar_xml=True)
        if anterior is not None:
            if anterior.requisicao_hash != req_hash:
                raise ValueError("A venda já possui DPS local com outra revisão. Consulte o registro existente; não gere outra.")
            # O hash do XML imutável também protege reabertura contra corrupção do banco.
            if sha256(bytes(anterior.xml)).hexdigest() != anterior.xml_sha256:
                raise ValueError("Integridade do registro local inválida. Consulte o suporte.")
            resumo = _resumo(anterior)
            db.rollback()
            return resumo
        if seq.proximo_numero > MAX_NUMERO:
            raise ValueError("Sequência de DPS esgotada.")
        xml = montar_dps_local(preparacao, dados, datetime.now(ZoneInfo("America/Sao_Paulo")),
                               serie=seq.serie, numero=seq.proximo_numero, ambiente=ambiente.atual())
        root = etree.fromstring(xml, parser=etree.XMLParser(no_network=True, resolve_entities=False))
        inf = root.find(f"{{{NS}}}infDPS")
        identificador = inf.get("Id")
        esperado = f"DPS{seq.municipio}2{seq.cnpj}{seq.serie:05d}{seq.proximo_numero:015d}"
        if identificador != esperado or not re.fullmatch(r"DPS[0-9]{42}", identificador):
            raise ValueError("Identidade da DPS incompatível com a sequência.")
        row = DpsLocalDB(empresa_id=empresa.id, pedido_id=venda.id, usuario_id=tenant.user_id,
                         ambiente=ambiente.atual(), cnpj=seq.cnpj, municipio=seq.municipio, serie=seq.serie,
                         numero=seq.proximo_numero, identificador=identificador,
                         referencia_preparacao=dados.revisao.referencia_preparacao, requisicao_hash=req_hash,
                         xml_sha256=sha256(xml).hexdigest(), xml=xml,
                         total_servicos=preparacao.preparacao.total_comercial_itens_selecionados,
                         status="PREPARADA_LOCAL")
        db.add(row)
        seq.proximo_numero += 1
        db.flush()
        db.refresh(row)
        resumo = _resumo(row)
        db.commit()
        return resumo
    except Exception:
        db.rollback()
        raise
