"""Emissão exclusivamente de homologação, sem retransmissão automática."""
import base64
import json
import os
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from cryptography.hazmat.primitives import hashes, serialization
from cryptography import x509
from signxml import DigestAlgorithm, SignatureConfiguration, SignatureMethod
from signxml.exceptions import InvalidInput, InvalidSignature
from sqlalchemy import inspect

from app.models.fiscal import CertificadoFiscalDB, EmissaoFiscalDB, EventoFiscalDB
from app.services import fiscal_documentos, fiscal_service
from app.services.fiscal_crypto import CofreFiscal, DS_NS, InfraFiscalIndisponivel, VerificadorNfe, ler_xml, validar_a1, validar_xsd
from app.services.fiscal_infra import (
    abrir_certificado_kms_empresa, auditar, contexto_certificado, estabelecimento,
)
from app.services.fiscal_nfe_autorizacao_sp import (
    RetornoAutorizacaoInconclusivo, autorizar_homologacao_sp, consultar_homologacao_sp,
    montar_nfe_proc, montar_nfe_proc_consulta, _montar_requisicao, interpretar_consulta, interpretar_retorno,
    _autorizar_sp, _consultar_sp,
)
from app.services.fiscal_sefaz_status_sp import _contexto_tls, consulta_status_disponivel

_REJEICOES_FINAIS = {"297", "301", "302"}
_REJEICOES_REEMITIR = {"297", "391"}
_RECUPERACAO = "RECUPERACAO_HOMOLOGACAO_217_INICIADA"
_INTERVALO_RECUPERACAO = timedelta(minutes=5)


def _disponivel(tenant):
    return os.getenv("SMARTTEC_FISCAL_HOMOLOGACAO_ENVIO") == "1" and consulta_status_disponivel(tenant)


def _exigir_tabela(db):
    if "fiscal_emissoes" not in inspect(db.connection()).get_table_names():
        raise InfraFiscalIndisponivel("Migration da emissão de homologação não instalada.")


def _resumo(emissao):
    resumo = {"documento_id": emissao.documento_id, "status": emissao.status,
              "codigo_sefaz": emissao.codigo_sefaz, "motivo_sefaz": emissao.motivo_sefaz,
              "protocolo": emissao.protocolo,
              "autorizado": emissao.status == "AUTORIZADA",
              "pode_reemitir": (
                  emissao.ambiente == "HOMOLOGACAO"
                  and emissao.status == "REJEITADA"
                  and emissao.codigo_sefaz in _REJEICOES_REEMITIR
              )}
    if emissao.status == "INCONCLUSIVA":
        duplicidade = emissao.codigo_sefaz in {"204", "539"}
        resumo["aviso"] = (
            "SEFAZ informou duplicidade; consulte a chave e não retransmita."
            if duplicidade else "Resultado inconclusivo; consulte a chave e não retransmita."
        )
    elif emissao.status == "REJEITADA":
        resumo["aviso"] = (
            "Rejeição registrada. Uma nova revisão corrigida pode ser preparada."
            if resumo["pode_reemitir"] else
            "Rejeição/denegação registrada; reemissão automática não está habilitada."
        )
    return resumo


def _contexto(db, tenant, row, est):
    cert = db.query(CertificadoFiscalDB).filter_by(
        empresa_id=row.empresa_id, estabelecimento_id=est.id,
    ).one_or_none()
    if cert is None:
        pacote = abrir_certificado_kms_empresa(db, tenant, est)
        if pacote is None:
            raise ValueError("Certificado A1 ausente.")
        pfx, senha = pacote
    else:
        pacote = json.loads(CofreFiscal().abrir(cert.envelope, contexto_certificado(est)))
        pfx, senha = base64.b64decode(pacote["pfx"], validate=True), pacote["senha"]
    validar_a1(pfx, senha, est.cnpj)
    if validar_xsd(row.xml_assinado, assinado=True) != row.schema_hash:
        raise ValueError("Schema mudou após a assinatura. A transmissão está bloqueada.")
    root = ler_xml(row.xml_assinado)
    certificados = root.findall(f".//{{{DS_NS}}}X509Certificate")
    if len(certificados) != 1 or not certificados[0].text:
        raise ValueError("Certificado da assinatura ausente ou ambíguo.")
    try:
        dados_certificado = "".join(certificados[0].text.split())
        certificado_assinatura = x509.load_der_x509_certificate(base64.b64decode(dados_certificado, validate=True))
    except ValueError as exc:
        raise ValueError("Certificado da assinatura inválido.") from exc
    if certificado_assinatura.fingerprint(hashes.SHA256()).hex() != row.certificado_fingerprint:
        raise ValueError("Certificado da assinatura diverge do registro fiscal.")
    config = SignatureConfiguration(
        signature_methods=frozenset([SignatureMethod.RSA_SHA1]),
        digest_algorithms=frozenset([DigestAlgorithm.SHA1]), expect_references=1, location="./",
    )
    try:
        verificado = VerificadorNfe().verify(
            row.xml_assinado, x509_cert=certificado_assinatura.public_bytes(serialization.Encoding.PEM),
            expect_config=config, id_attribute="Id",
        )
    except (InvalidInput, InvalidSignature) as exc:
        raise ValueError("Assinatura fiscal inválida.") from exc
    if verificado.signed_xml.get("Id") != "NFe" + row.chave:
        raise ValueError("Assinatura não corresponde à chave do documento.")
    return _contexto_tls(pfx, senha.encode("utf-8"))


def _preparar(db, tenant, documento_id, consulta=False):
    if not (consulta_status_disponivel(tenant) if consulta else _disponivel(tenant)):
        raise InfraFiscalIndisponivel("Operação SEFAZ-SP de homologação não habilitada.")
    _exigir_tabela(db)
    row = fiscal_documentos.documento(db, tenant, documento_id, bloquear=True)
    if row.tipo != "NFE" or row.ambiente != "HOMOLOGACAO" or row.status != "ASSINADO":
        raise ValueError("Operação exige NF-e assinada em homologação.")
    est = estabelecimento(db, tenant, row.estabelecimento_id, bloquear=True)
    if not consulta:
        if est.configuracao != row.snapshot["estabelecimento"]["configuracao"]:
            raise ValueError("Configuração fiscal alterada após a assinatura.")
        atual = fiscal_service.preparar_venda_do_snapshot(db, row, tenant, est).model_dump(mode="json")
        if not fiscal_service.preparacao_equivale_ao_snapshot(atual, row.snapshot["venda"]):
            raise ValueError("Venda ou cadastros alterados após a assinatura.")
        _montar_requisicao(row.xml_assinado, str(row.id))
    return row, est


def _recuperacao_permitida(db, tenant, row, emissao):
    # Restrita ao laboratorio de homologacao. Nao abre caminho em producao.
    if (os.getenv("SMARTTEC_ENV") != "staging" or not _disponivel(tenant)
            or row.ambiente != "HOMOLOGACAO" or row.status != "ASSINADO"
            or emissao is None or emissao.status != "INCONCLUSIVA"
            or emissao.codigo_sefaz != "217" or not emissao.resposta_xml
            or emissao.protocolo or emissao.xml_autorizado or not emissao.criado_em):
        return False
    inicio = emissao.criado_em
    if inicio.tzinfo is None:
        inicio = inicio.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - inicio < _INTERVALO_RECUPERACAO:
        return False
    # Exige resposta de CONSULTA autenticada, da mesma chave e ambiente.
    try:
        anterior = interpretar_consulta(bytes(emissao.resposta_xml), row.chave)
    except (ValueError, RetornoAutorizacaoInconclusivo):
        return False
    if anterior.status != "217" or anterior.autorizada:
        return False
    eventos = db.query(EventoFiscalDB).filter_by(
        empresa_id=row.empresa_id, documento_id=row.id,
    ).filter(EventoFiscalDB.acao.in_((
        "EMISSAO_HOMOLOGACAO_INICIADA", "RETORNO_HOMOLOGACAO", _RECUPERACAO,
    ))).all()
    # Sem duplicidade, recibo pendente, autorizacao ou retorno anterior ambiguo.
    # Uma recuperacao manual por documento, registrada ANTES do envio.
    return (sum(e.acao == "EMISSAO_HOMOLOGACAO_INICIADA" for e in eventos) == 1
            and any(e.acao == "RETORNO_HOMOLOGACAO" for e in eventos)
            and not any(e.acao == _RECUPERACAO or
                        (e.acao == "RETORNO_HOMOLOGACAO" and
                         e.detalhes.get("codigo") != "217") for e in eventos))


def recuperar_217(db, tenant, documento_id):
    """Uma unica recuperacao manual do MESMO XML/chave em homologacao."""
    # _preparar bloqueia a linha do documento, valida a venda congelada,
    # o ambiente e o XML original, como na primeira transmissao.
    row, est = _preparar(db, tenant, documento_id)
    emissao = db.query(EmissaoFiscalDB).filter_by(
        empresa_id=row.empresa_id, documento_id=row.id,
    ).with_for_update().one_or_none()
    if not _recuperacao_permitida(db, tenant, row, emissao):
        raise ValueError("Recuperacao 217 nao permitida. Consulte a situacao; nao retransmita.")
    contexto = _contexto(db, tenant, row, est)
    try:
        retorno = consultar_homologacao_sp(row.chave, contexto)
    except RetornoAutorizacaoInconclusivo:
        return {**_resumo(emissao), "aviso": "Nova consulta inconclusiva. Nenhum envio realizado."}
    if retorno.status != "217" or retorno.autorizada:
        # Se a primeira tentativa foi autorizada, recupera o protocolo.
        # Qualquer resposta diferente de 217 impede o reenvio.
        return _registrar(db, tenant, emissao.id, row, retorno, consulta=True)
    # Persiste o segundo 217 e a autorizacao de recuperacao antes da rede.
    # O bloqueio do documento/linha serializa cliques concorrentes.
    xml_assinado, lote = bytes(row.xml_assinado), str(row.id)
    auditar(db, tenant, _RECUPERACAO, {
        "codigo": "217", "consulta_sha256": sha256(retorno.xml_resposta).hexdigest(),
        "xml_sha256": sha256(xml_assinado).hexdigest(),
    }, row.id)
    emissao.codigo_sefaz = None
    emissao.motivo_sefaz = None
    emissao.resposta_xml = retorno.xml_resposta
    emissao_id = emissao.id
    db.commit()
    try:
        resposta = autorizar_homologacao_sp(xml_assinado, lote, contexto)
    except RetornoAutorizacaoInconclusivo:
        return {**_resumo(emissao), "aviso": "Recuperacao sem resposta conclusiva. Consulte a chave; nao retransmita."}
    return _registrar(db, tenant, emissao_id, row, resposta, consulta=False)


def diagnosticar_wsdl(db, tenant, documento_id):
    # _preparar(consulta=True) exige ambiente de homologacao e empresa autorizada.
    # Reutiliza o A1 protegido, sem expor PFX, senha, chave ou XML.
    from app.services.fiscal_nfe_autorizacao_sp import diagnosticar_wsdl_homologacao_sp
    row, est = _preparar(db, tenant, documento_id, consulta=True)
    return diagnosticar_wsdl_homologacao_sp(_contexto(db, tenant, row, est))


def consultar_estado(db, tenant, documento_id):
    row = fiscal_documentos.documento(db, tenant, documento_id)
    if "fiscal_emissoes" not in inspect(db.connection()).get_table_names():
        return {"habilitada": False, "consulta_habilitada": False, "emissao": None,
                "aviso": "Migration de emissão não instalada."}
    emissao = db.query(EmissaoFiscalDB).filter_by(empresa_id=row.empresa_id, documento_id=row.id).one_or_none()
    if row.status == "CANCELADO":
        return {"habilitada": False, "consulta_habilitada": False, "recuperacao_habilitada": False,
                "emissao": {**_resumo(emissao), "status": "CANCELADA", "autorizado": False,
                            "aviso": "NF-e cancelada."} if emissao else None,
                "aviso": "NF-e cancelada; consulte o histórico fiscal."}
    if row.ambiente == "PRODUCAO":
        adequado = (row.tipo == "NFE" and row.modelo == "55" and row.status == "ASSINADO"
                    and bool(row.xml_assinado) and bool(row.xml))
        digest = sha256(bytes(row.xml_assinado)).hexdigest() if row.xml_assinado else None
        autorizado = False
        if adequado and emissao is None and _producao_disponivel(tenant):
            try:
                fiscal_documentos._exigir_validacao_producao(tenant, row, bytes(row.xml), db=db)
                fiscal_documentos.exigir_xml_assinado_producao(db, row)
                autorizado = True
            except ValueError:
                pass
        return {"habilitada": autorizado,
                "consulta_habilitada": bool(adequado and emissao and emissao.status == "INCONCLUSIVA"
                                              and _producao_disponivel(tenant, consulta=True)),
                "emissao": _resumo(emissao) if emissao else None,
                "recuperacao_habilitada": False,
                "xml_assinado_sha256": digest,
                "aviso": ("Produção SEFAZ-SP: envio fiscal real autorizado para este XML."
                          if autorizado else "Produção SEFAZ-SP: envio bloqueado ou tentativa já registrada. Consulte antes de qualquer ação.")}
    adequado = row.ambiente == "HOMOLOGACAO" and row.status == "ASSINADO"
    return {"habilitada": _disponivel(tenant) and adequado,
            "consulta_habilitada": consulta_status_disponivel(tenant) and adequado,
            "emissao": _resumo(emissao) if emissao else None,
            "recuperacao_habilitada": _recuperacao_permitida(db, tenant, row, emissao),
            "aviso": "Somente homologação SEFAZ-SP; produção bloqueada."}


def transmitir(db, tenant, documento_id):
    row, est = _preparar(db, tenant, documento_id)
    anterior = db.query(EmissaoFiscalDB).filter_by(empresa_id=row.empresa_id, documento_id=row.id).one_or_none()
    if anterior:
        return {**_resumo(anterior), "aviso": "Tentativa já registrada; consulte a chave antes de qualquer ação."}
    contexto = _contexto(db, tenant, row, est)
    emissao = EmissaoFiscalDB(empresa_id=row.empresa_id, documento_id=row.id, pedido_id=row.pedido_id,
                              ambiente=row.ambiente, status="INCONCLUSIVA")
    db.add(emissao)
    db.flush()
    auditar(db, tenant, "EMISSAO_HOMOLOGACAO_INICIADA", {"chave": row.chave}, row.id)
    xml_assinado, lote = bytes(row.xml_assinado), str(row.id)
    db.commit()
    try:
        retorno = autorizar_homologacao_sp(xml_assinado, lote, contexto)
    except RetornoAutorizacaoInconclusivo:
        return {**_resumo(emissao), "aviso": "Retorno inconclusivo. Consulte a chave; não retransmita."}
    return _registrar(db, tenant, emissao.id, row, retorno, consulta=False)


def _confirmar_rejeicao_391(db, tenant, row, emissao, consulta):
    # Apenas a resposta de autorizacao persistida, com chave/ambiente
    # conferidos pelo parser, e uma consulta autenticada 217 permitem
    # reclassificar. Nunca substituir o retorno original pelo 217.
    if (os.getenv("SMARTTEC_ENV") != "staging" or row.ambiente != "HOMOLOGACAO"
            or row.status != "ASSINADO" or emissao.ambiente != "HOMOLOGACAO"
            or emissao.status != "INCONCLUSIVA" or emissao.codigo_sefaz != "391"
            or emissao.protocolo or emissao.xml_autorizado or not emissao.resposta_xml
            or consulta.status != "217" or consulta.autorizada):
        return False
    try:
        original = interpretar_retorno(bytes(emissao.resposta_xml), row.chave)
        conferida = interpretar_consulta(consulta.xml_resposta, row.chave)
    except (ValueError, RetornoAutorizacaoInconclusivo):
        return False
    if (original.status_lote != "104" or original.status_nfe != "391"
            or original.protocolo or original.recibo or original.autorizada
            or conferida.status != "217" or conferida.autorizada):
        return False
    # O PostgreSQL exige a evidencia auditada antes de mudar o estado.
    auditar(db, tenant, "REJEICAO_391_CONFIRMADA", {
        "codigo": "391", "consulta_codigo": "217",
        "retorno_sha256": sha256(original.xml_resposta).hexdigest(),
        "consulta_sha256": sha256(conferida.xml_resposta).hexdigest(),
    }, row.id)
    db.flush()  # grava evidencia na mesma transacao, antes do UPDATE protegido
    emissao.status = "REJEITADA"
    db.commit()
    return True


def consultar(db, tenant, documento_id):
    row, est = _preparar(db, tenant, documento_id, consulta=True)
    emissao = db.query(EmissaoFiscalDB).filter_by(empresa_id=row.empresa_id, documento_id=row.id).with_for_update().one_or_none()
    if emissao is None:
        raise ValueError("Não existe tentativa de emissão para este documento.")
    if emissao.status in ("AUTORIZADA", "REJEITADA"):
        return _resumo(emissao)
    contexto = _contexto(db, tenant, row, est)
    try:
        retorno = consultar_homologacao_sp(row.chave, contexto)
    except RetornoAutorizacaoInconclusivo as exc:
        # Diagnostico restrito a homologacao, sem XML, chave ou dados do cliente.
        if os.getenv("SMARTTEC_ENV") == "staging":
            import logging
            causa = exc.__cause__
            logging.getLogger(__name__).warning(
                "SEFAZ_CONSULTA_DIAGNOSTICO tipo=%s causa=%s codigo_tls=%s",
                type(exc).__name__, type(causa).__name__,
                getattr(causa, "verify_code", None),
            )
        return {**_resumo(emissao), "aviso": "Consulta inconclusiva. Não retransmita."}
    if emissao.codigo_sefaz == "391" and not retorno.autorizada and retorno.status not in {"301", "302"}:
        if _confirmar_rejeicao_391(db, tenant, row, emissao, retorno):
            return _resumo(emissao)
        return {**_resumo(emissao), "aviso": "Rejeicao 391 ainda nao reconciliada; retorno original preservado. Nao retransmita."}
    return _registrar(db, tenant, emissao.id, row, retorno, consulta=True)


def _registrar(db, tenant, emissao_id, row, retorno, consulta):
    emissao = db.query(EmissaoFiscalDB).filter_by(id=emissao_id, empresa_id=row.empresa_id).with_for_update().one()
    if emissao.ambiente != row.ambiente:
        raise ValueError("Ambiente da emissão diverge do documento.")
    if emissao.status != "INCONCLUSIVA":
        return _resumo(emissao)
    codigo = retorno.status if consulta else retorno.status_nfe or retorno.status_lote
    motivo = retorno.motivo if consulta else retorno.motivo_nfe or retorno.motivo_lote
    if retorno.autorizada:
        montar = montar_nfe_proc_consulta if consulta else montar_nfe_proc
        proc = (montar(row.xml_assinado, retorno.xml_resposta, tp_amb="1")
                if row.ambiente == "PRODUCAO" else montar(row.xml_assinado, retorno.xml_resposta))
        if validar_xsd(proc, processado=True) != row.schema_hash:
            raise ValueError("Schema mudou após assinatura. Resultado não pode ser confirmado.")
        emissao.status, emissao.protocolo, emissao.xml_autorizado = "AUTORIZADA", retorno.protocolo, proc
    elif (
        not consulta and retorno.status_lote == "104"
        and retorno.status_nfe in _REJEICOES_FINAIS
    ) or (consulta and retorno.status in {"301", "302"}):
        emissao.status = "REJEITADA"
    emissao.codigo_sefaz, emissao.motivo_sefaz, emissao.resposta_xml = codigo, motivo, retorno.xml_resposta
    auditar(db, tenant, "RETORNO_PRODUCAO" if row.ambiente == "PRODUCAO" else "RETORNO_HOMOLOGACAO", {"codigo": codigo, "status": emissao.status}, row.id)
    db.commit()
    return _resumo(emissao)



def _producao_disponivel(tenant, *, consulta=False):
    from app.tenant.context import TenantOrigin
    from app.services.fiscal_kms_lambda import lambda_configurado
    return (os.getenv("SMARTTEC_ENV") == "production"
            and os.getenv("SMARTTEC_AUTH_MODE") == "authenticated"
            and tenant.origem is TenantOrigin.AUTHENTICATION
            and os.getenv("SMARTTEC_FISCAL_A1_PRODUCAO_EMPRESA_ID") == str(tenant.empresa_id)
            and lambda_configurado(tenant.empresa_id)
            and os.getenv("SMARTTEC_FISCAL_PRODUCAO_CONSULTA" if consulta else "SMARTTEC_FISCAL_PRODUCAO_ENVIO") == "1")


def _preparar_producao(db, tenant, documento_id, *, consulta=False):
    from lxml import etree
    # Consulta continua acessivel apos desligar o envio, sem liberar reenvio.
    if not _producao_disponivel(tenant, consulta=consulta):
        raise InfraFiscalIndisponivel("Operação fiscal de produção não habilitada.")
    _exigir_tabela(db)
    row = fiscal_documentos.documento(db, tenant, documento_id, bloquear=True)
    if (row.tipo != "NFE" or row.modelo != "55" or row.ambiente != "PRODUCAO"
            or row.status != "ASSINADO" or not row.xml_assinado or not row.xml):
        raise ValueError("Operação exige NF-e assinada em produção.")
    est = estabelecimento(db, tenant, row.estabelecimento_id, bloquear=True)
    fiscal_documentos._exigir_cofre_producao(db, row, est)
    _, chave = _montar_requisicao(bytes(row.xml_assinado), str(row.id), tp_amb="1")
    if chave != row.chave:
        raise ValueError("Chave do XML assinado diverge do documento.")
    # A consulta nao requer nova aprovacao nem venda inalterada: deve permitir
    # reconciliar o resultado de uma tentativa ja registrada.
    if not consulta:
        fiscal_documentos._exigir_validacao_producao(tenant, row, bytes(row.xml), db=db)
        fiscal_documentos.exigir_xml_assinado_producao(db, row)
        original = ler_xml(bytes(row.xml))[0]
        assinado = ler_xml(bytes(row.xml_assinado))[0]
        if etree.tostring(original, method="c14n", exclusive=True) != etree.tostring(assinado, method="c14n", exclusive=True):
            raise ValueError("Conteúdo assinado diverge do XML revisado.")
        if est.configuracao != row.snapshot["estabelecimento"]["configuracao"]:
            raise ValueError("Configuração fiscal alterada após a assinatura.")
        atual = fiscal_service.preparar_venda_do_snapshot(db, row, tenant, est).model_dump(mode="json")
        if not fiscal_service.preparacao_equivale_ao_snapshot(atual, row.snapshot["venda"]):
            raise ValueError("Venda ou cadastros alterados após a assinatura.")
    return row, est


def transmitir_producao(db, tenant, documento_id, *, confirmacao=None):
    row, est = _preparar_producao(db, tenant, documento_id)
    if fiscal_documentos.modo_aprovacao_documento():
        if (confirmacao is None or confirmacao.autorizo_transmissao is not True
                or confirmacao.xml_assinado_sha256 != sha256(bytes(row.xml_assinado)).hexdigest()):
            raise ValueError("Confirme expressamente a transmissão do XML assinado deste documento.")
    anterior = db.query(EmissaoFiscalDB).filter_by(
        empresa_id=row.empresa_id, documento_id=row.id).one_or_none()
    if anterior:
        return {**_resumo(anterior), "aviso": "Tentativa já registrada; consulte a chave. Não retransmita."}
    if db.query(EmissaoFiscalDB.id).filter_by(
            empresa_id=row.empresa_id, pedido_id=row.pedido_id, ambiente="PRODUCAO").first():
        raise ValueError("Venda já possui tentativa fiscal de produção. Não retransmita.")
    contexto = _contexto(db, tenant, row, est)
    emissao = EmissaoFiscalDB(empresa_id=row.empresa_id, documento_id=row.id,
                              pedido_id=row.pedido_id, ambiente="PRODUCAO", status="INCONCLUSIVA")
    db.add(emissao)
    db.flush()
    auditar(db, tenant, "EMISSAO_PRODUCAO_INICIADA", {
        "chave": row.chave, "xml_sha256": sha256(bytes(row.xml_assinado)).hexdigest(),
        "confirmacao_explicita": fiscal_documentos.modo_aprovacao_documento(),
    }, row.id)
    xml_assinado, lote, emissao_id = bytes(row.xml_assinado), str(row.id), emissao.id
    db.commit()  # tentativa imutavel persistida antes da rede
    try:
        retorno = _autorizar_sp(xml_assinado, lote, contexto, tp_amb="1")
    except RetornoAutorizacaoInconclusivo:
        return {**_resumo(emissao), "aviso": "Retorno inconclusivo. Consulte a chave; não retransmita."}
    return _registrar(db, tenant, emissao_id, row, retorno, consulta=False)


def consultar_producao(db, tenant, documento_id):
    row, est = _preparar_producao(db, tenant, documento_id, consulta=True)
    emissao = db.query(EmissaoFiscalDB).filter_by(
        empresa_id=row.empresa_id, documento_id=row.id, ambiente="PRODUCAO").with_for_update().one_or_none()
    if emissao is None:
        raise ValueError("Não existe tentativa de emissão de produção para este documento.")
    if emissao.status != "INCONCLUSIVA":
        return _resumo(emissao)
    contexto = _contexto(db, tenant, row, est)
    try:
        retorno = _consultar_sp(row.chave, contexto, tp_amb="1")
    except RetornoAutorizacaoInconclusivo:
        return {**_resumo(emissao), "aviso": "Consulta inconclusiva. Não retransmita."}
    # Nunca reclassificar uma rejeicao nem reenviar por causa de 217.
    if not retorno.autorizada and retorno.status not in {"301", "302"} and emissao.codigo_sefaz:
        auditar(db, tenant, "CONSULTA_PRODUCAO_SEM_CONCLUSAO", {
            "codigo": retorno.status, "resposta_sha256": sha256(retorno.xml_resposta).hexdigest(),
        }, row.id)
        db.commit()
        return {**_resumo(emissao), "aviso": "Consulta não conclusiva. Retorno anterior preservado. Não retransmita."}
    return _registrar(db, tenant, emissao.id, row, retorno, consulta=True)
