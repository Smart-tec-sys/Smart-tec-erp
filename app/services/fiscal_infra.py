"""Persistência fiscal isolada; transação pertence à rota/chamador."""
import hashlib
import json
import re
from datetime import datetime, timezone

from sqlalchemy import inspect

from app.schemas.fiscal import ConfiguracaoFiscal
from app.models.empresa import EmpresaDB
from app.models.empresa_usuario import EmpresaUsuarioDB
from app.models.usuario import UsuarioDB
from app.models.fiscal import (
    CertificadoFiscalDB, EstabelecimentoFiscalDB, EventoFiscalDB,
)
from app.schemas.consultas_cadastro import cnpj_valido
from app.services.fiscal_crypto import CofreFiscal, InfraFiscalIndisponivel, validar_a1
from app.services.fiscal_service import contexto_fiscal


def hash_json(dado):
    return hashlib.sha256(json.dumps(dado, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":"), default=str).encode()).hexdigest()


def autorizar(db, tenant):
    empresa = contexto_fiscal(tenant)
    vinculo = db.query(EmpresaUsuarioDB).join(
        UsuarioDB, UsuarioDB.id == EmpresaUsuarioDB.usuario_id,
    ).join(EmpresaDB, EmpresaDB.id == EmpresaUsuarioDB.empresa_id).filter(
        EmpresaUsuarioDB.empresa_id == empresa, EmpresaUsuarioDB.usuario_id == int(tenant.user_id),
        EmpresaUsuarioDB.ativo.is_(True), EmpresaUsuarioDB.papel.in_(["OWNER", "ADMIN"]),
        UsuarioDB.status == "ATIVO", EmpresaDB.status == "ATIVA",
    ).one_or_none()
    if vinculo is None:
        raise PermissionError("Infraestrutura fiscal exige vínculo ativo OWNER/ADMIN.")
    return empresa


def exigir_instalacao(db):
    nomes = set(inspect(db.connection()).get_table_names())
    from app.models.fiscal import DocumentoFiscalDB, VersaoNcmDB, ClassificacaoNcmDB, NumeracaoFiscalDB, ContextoNcmDB
    classes = [EstabelecimentoFiscalDB, CertificadoFiscalDB, EventoFiscalDB,
               DocumentoFiscalDB, VersaoNcmDB, ClassificacaoNcmDB, NumeracaoFiscalDB, ContextoNcmDB]
    if any(c.__tablename__ not in nomes for c in classes):
        raise InfraFiscalIndisponivel("Infraestrutura fiscal não instalada. Migration pendente de ensaio/autorização.")


def estabelecimento(db, tenant, identificador, bloquear=False):
    empresa = autorizar(db, tenant)
    exigir_instalacao(db)
    query = db.query(EstabelecimentoFiscalDB).filter_by(id=identificador, empresa_id=empresa)
    if bloquear:
        query = query.with_for_update()
    resultado = query.one_or_none()
    if resultado is None:
        raise LookupError("Estabelecimento não encontrado para a empresa ativa.")
    return resultado


def auditar(db, tenant, acao, detalhes, documento_id=None):
    db.add(EventoFiscalDB(empresa_id=tenant.empresa_id, usuario_id=int(tenant.user_id),
                         documento_id=documento_id, acao=acao, detalhes=detalhes))


def criar_estabelecimento(db, tenant, dados):
    empresa = autorizar(db, tenant)
    exigir_instalacao(db)
    if not cnpj_valido(dados.cnpj):
        raise ValueError("CNPJ do estabelecimento inválido.")
    if dados.configuracao.certificado_referencia:
        raise ValueError("Certificado deve ser importado pela operação segura própria.")
    cfg = dados.configuracao.model_dump(mode="json")
    cfg["documentos"] = {k: {**v, "proximo_numero": None} for k, v in cfg["documentos"].items()}
    row = EstabelecimentoFiscalDB(empresa_id=empresa, cnpj=dados.cnpj, nome=dados.nome, configuracao=cfg)
    db.add(row)
    db.flush()
    auditar(db, tenant, "ESTABELECIMENTO_CRIADO", {"estabelecimento_id": row.id})
    return resumo_estabelecimento(row)


def atualizar_estabelecimento(db, tenant, identificador, dados):
    row = estabelecimento(db, tenant, identificador, bloquear=True)
    if dados.cnpj != row.cnpj:
        raise ValueError("CNPJ do estabelecimento é imutável. Cadastre outro estabelecimento.")
    if dados.configuracao.certificado_referencia:
        raise ValueError("Use a operação segura de certificado.")
    antes = hash_json({"nome": row.nome, "configuracao": row.configuracao})
    row.nome = dados.nome
    row.configuracao = dados.configuracao.model_dump(mode="json")
    auditar(db, tenant, "ESTABELECIMENTO_ATUALIZADO", {
        "estabelecimento_id": row.id, "antes": antes,
        "depois": hash_json({"nome": row.nome, "configuracao": row.configuracao}),
    })
    return resumo_estabelecimento(row)


def sincronizar_municipio_central(db, tenant, identificador):
    est = estabelecimento(db, tenant, identificador, bloquear=True)
    central = preparar_estabelecimento_central(db, tenant)

    if (central["empresa_id"] != est.empresa_id
            or central["estabelecimento_id"] != est.id
            or central["cnpj"] != est.cnpj):
        raise ValueError("Cadastro central incompatível.")

    cfg = ConfiguracaoFiscal.model_validate(est.configuracao)
    endereco = cfg.endereco
    origem = ConfiguracaoFiscal.model_validate(
        central["configuracao"]
    ).endereco

    if any(getattr(endereco, campo) != getattr(origem, campo)
           for campo in ("uf", "cidade", "cep")):
        raise ValueError("Endereços fiscais divergentes.")

    codigo = origem.codigo_municipio
    if not re.fullmatch(r"[0-9]{7}", codigo or ""):
        raise ValueError("Código IBGE ausente ou inválido.")

    if endereco.codigo_municipio:
        if endereco.codigo_municipio != codigo:
            raise ValueError("Código IBGE divergente.")
        return resumo_estabelecimento(est)

    antes = hash_json(est.configuracao)
    endereco.codigo_municipio = codigo
    est.configuracao = cfg.model_dump(mode="json")

    auditar(db, tenant, "MUNICIPIO_FISCAL_SINCRONIZADO", {
        "estabelecimento_id": est.id,
        "antes": antes,
        "depois": hash_json(est.configuracao),
    })

    return resumo_estabelecimento(est)


def resumo_estabelecimento(row):
    return {"id": row.id, "empresa_id": row.empresa_id, "cnpj": row.cnpj,
            "nome": row.nome, "configuracao": row.configuracao}


def contexto_certificado(est):
    return f"smarttec:fiscal:a1:{est.empresa_id}:{est.id}:{est.cnpj}"


def importar_certificado(db, tenant, identificador, conteudo, senha):
    est = estabelecimento(db, tenant, identificador, bloquear=True)
    cofre = CofreFiscal()
    _, cert, _ = validar_a1(conteudo, senha, est.cnpj)
    from cryptography.hazmat.primitives import hashes
    row = db.query(CertificadoFiscalDB).filter_by(empresa_id=est.empresa_id,
                                                 estabelecimento_id=est.id).one_or_none()
    if row is None:
        row = CertificadoFiscalDB(empresa_id=est.empresa_id, estabelecimento_id=est.id)
        db.add(row)
    import base64
    pacote = json.dumps({"pfx": base64.b64encode(conteudo).decode(), "senha": senha}).encode()
    row.envelope = cofre.selar(pacote, contexto_certificado(est))
    row.fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    row.valido_ate = cert.not_valid_after_utc
    auditar(db, tenant, "CERTIFICADO_IMPORTADO", {"estabelecimento_id": est.id, "fingerprint": row.fingerprint})
    return {"situacao": "VALIDO", "valido_ate": row.valido_ate, "fingerprint": row.fingerprint}


def status_certificado(db, tenant, identificador):
    est = estabelecimento(db, tenant, identificador)
    row = db.query(CertificadoFiscalDB).filter_by(empresa_id=est.empresa_id,
                                                 estabelecimento_id=est.id).one_or_none()
    if row is None:
        pacote = abrir_certificado_kms_empresa(db, tenant, est)
        if pacote is None:
            return {"situacao": "AUSENTE"}
        pfx, senha = pacote
        _, cert, _ = validar_a1(pfx, senha, est.cnpj)
        from cryptography.hazmat.primitives import hashes
        return {"situacao": "VALIDO", "valido_ate": cert.not_valid_after_utc,
                "fingerprint": cert.fingerprint(hashes.SHA256()).hex()}
    validade = row.valido_ate.replace(tzinfo=timezone.utc) if row.valido_ate.tzinfo is None else row.valido_ate
    if validade <= datetime.now(timezone.utc):
        return {"situacao": "EXPIRADO", "valido_ate": validade}
    cofre = CofreFiscal()
    import base64
    pacote = json.loads(cofre.abrir(row.envelope, contexto_certificado(est)))
    validar_a1(base64.b64decode(pacote["pfx"], validate=True), pacote["senha"], est.cnpj)
    return {"situacao": "VALIDO", "valido_ate": validade, "fingerprint": row.fingerprint}


def abrir_certificado_kms_empresa(db, tenant, est):
    from app.services.fiscal_cofre_a1 import CofreIndisponivel, abrir_a1_interno
    from app.services.fiscal_cofre_a1_repository import consultar_envelope_interno
    from app.services.fiscal_importacao_a1_empresa import criar_provedor_kms_empresa, importacao_empresa_disponivel

    if not importacao_empresa_disponivel(tenant):
        return None
    empresa = db.query(EmpresaDB).filter_by(id=est.empresa_id, status="ATIVA").one()
    if re.sub(r"\D", "", empresa.documento or "") != est.cnpj:
        raise ValueError("Certificado da empresa não corresponde ao CNPJ do estabelecimento.")
    envelope = consultar_envelope_interno(db, tenant)
    if envelope is None:
        return None
    try:
        pfx, senha = abrir_a1_interno(est.empresa_id, envelope, criar_provedor_kms_empresa(est.empresa_id))
        return pfx, senha.decode("utf-8")
    except (CofreIndisponivel, UnicodeDecodeError) as exc:
        raise InfraFiscalIndisponivel("Não foi possível abrir o certificado no cofre KMS.") from exc


def preparar_estabelecimento_central(db, tenant):
    from app.services.fiscal_service import _empresa, _configuracao
    from app.services.fiscal_cadastros import ler_empresa

    empresa_id = autorizar(db, tenant)
    exigir_instalacao(db)

    empresa = _empresa(db, empresa_id)
    central = ler_empresa(db, tenant)["dados"]
    cnpj = re.sub(r"\D", "", empresa.documento or "")

    if not cnpj_valido(cnpj):
        raise ValueError("Revise o CNPJ no cadastro central da empresa.")

    cfg = _configuracao(empresa).model_dump(mode="json")
    cfg["certificado_referencia"] = None

    operacao = cfg["documentos"].get("NFE", {})
    cfg["documentos"]["NFE"] = {
        **operacao,
        "ambiente": "HOMOLOGACAO",
        "serie": str(central["serie_nfe"]) if central.get("serie_nfe") else operacao.get("serie"),
        "proximo_numero": None,
    }

    existente = db.query(EstabelecimentoFiscalDB).filter_by(
        empresa_id=empresa_id, cnpj=cnpj,
    ).one_or_none()

    return {
        "empresa_id": empresa_id,
        "cnpj": cnpj,
        "nome": empresa.nome,
        "configuracao": cfg,
        "estabelecimento_id": existente.id if existente else None,
    }
