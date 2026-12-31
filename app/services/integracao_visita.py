"""Identidade de outro Supabase e concessões comerciais explícitas.

A identidade da Visita não é aceita pelos endpoints normais do ERP.
A autorização é exclusiva a este serviço e permanece revogável.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID
import os
import re

import jwt
import requests
from fastapi import HTTPException
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app.models.empresa import EmpresaDB
from app.models.empresa_usuario import EmpresaUsuarioDB
from app.models.usuario import UsuarioDB
from app.models.integracao_visita import VisitaEmpresaDB, VisitaAcessoDB, VisitaSolicitacaoDB
from app.tenant.context import TenantContext
from app.tenant.dependencies import get_auth_mode


def _erro(status, message):
    raise HTTPException(status, message)


def configuracao():
    if os.getenv("SMARTTEC_VISITA_INTEGRACAO", "0") != "1" or get_auth_mode() != "authenticated":
        _erro(503, "Integração comercial ainda não habilitada.")
    url = os.getenv("SMARTTEC_VISITA_SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SMARTTEC_VISITA_SUPABASE_PUBLISHABLE_KEY", "").strip()
    # Projeto fixado pelo operador; não se consulta um emissor/URL sugerido pelo cliente.
    if not re.fullmatch(r"https://[a-z0-9]{20}\.supabase\.co", url) or not key:
        _erro(503, "Integração comercial não configurada.")
    if not key.startswith("sb_publishable_"):
        try:
            if jwt.decode(key, options={"verify_signature": False}).get("role") != "anon":
                raise ValueError()
        except (jwt.PyJWTError, ValueError, TypeError):
            _erro(503, "Chave pública da Visita não configurada.")
    return url, key


def normalizar_documento(raw):
    if not isinstance(raw, str) or not raw.strip():
        return None
    if not re.fullmatch(r"[0-9.\-/\s]+", raw):
        _erro(409, "Documento empresarial inválido.")
    num = re.sub(r"\D", "", raw)
    if len(num) not in (11, 14) or len(set(num)) == 1:
        _erro(409, "Documento empresarial inválido.")
    return num


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        _erro(403, "Identidade da Visita Técnica inválida.")


@dataclass(frozen=True)
class IdentidadeVisita:
    issuer: str
    usuario: str
    empresa: str
    nome_empresa: str
    email: str
    documento: str | None


def _obj(obj):
    if not isinstance(obj, dict):
        _erro(503, "Resposta inválida da autenticação da Visita.")
    return obj


def verificar_visita(authorization, *, http=None):
    url, key = configuracao()
    if not isinstance(authorization, str) or not authorization.startswith("Bearer "):
        _erro(401, "Sessão da Visita Técnica ausente.")
    token = authorization.removeprefix("Bearer ").strip()
    if not token or len(token) > 16384:
        _erro(401, "Sessão da Visita Técnica inválida.")
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
        if claims.get("iss") != url + "/auth/v1" or claims.get("role") != "authenticated":
            _erro(401, "Sessão de outro sistema. Entre na Visita Técnica.")
    except jwt.PyJWTError:
        _erro(401, "Sessão da Visita Técnica inválida.")
    # As claims acima são apenas um filtro; jamais concedem acesso. O Auth do
    # projeto fixado valida a assinatura/sessão, inclusive chaves legadas.
    get = http or requests.get
    headers = {"apikey": key, "Authorization": "Bearer " + token, "Accept": "application/json"}
    def ler(path, params=None):
        try:
            res = get(url + path, headers=headers, params=params, timeout=(4, 7), allow_redirects=False)
            if res.status_code in (401, 403):
                _erro(401 if path == "/auth/v1/user" else 403, "Acesso da Visita Técnica recusado.")
            if res.status_code != 200:
                _erro(503, "Não foi possível validar a Visita Técnica.")
            return res.json()
        except (requests.RequestException, ValueError):
            _erro(503, "Autenticação da Visita Técnica indisponível.")
    user = _obj(ler("/auth/v1/user"))
    uid = _uuid(user.get("id"))
    if uid != _uuid(claims.get("sub")) or not user.get("email_confirmed_at"):
        _erro(403, "Conta da Visita Técnica não confirmada.")
    email = user.get("email")
    if not isinstance(email, str) or not 1 <= len(email) <= 320:
        _erro(403, "Conta da Visita Técnica sem e-mail confirmado.")
    def unico(path, params):
        rows = ler(path, params)
        if not isinstance(rows, list) or len(rows) != 1:
            _erro(403, "Vínculo da Visita Técnica não confirmado.")
        return _obj(rows[0])
    profile = unico("/rest/v1/user_profiles", {
        "select": "id,company_id,role,status", "id": "eq." + uid, "limit": 2})
    if _uuid(profile.get("id")) != uid or profile.get("status") != "active" or profile.get("role") not in ("owner", "admin"):
        _erro(403, "É necessário acesso administrativo ativo na Visita Técnica.")
    cid = _uuid(profile.get("company_id"))
    company = unico("/rest/v1/companies", {
        "select": "id,name,trade_name,document,status", "id": "eq." + cid, "limit": 2})
    if _uuid(company.get("id")) != cid or company.get("status") != "active":
        _erro(403, "Empresa da Visita Técnica inativa ou divergente.")
    name = company.get("trade_name") or company.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 255:
        _erro(403, "Empresa da Visita Técnica não identificada.")
    return IdentidadeVisita(url + "/auth/v1", uid, cid, name.strip(), email,
                           normalizar_documento(company.get("document")))


def exigir_tabelas(db):
    if not all(inspect(db.connection()).has_table(cls.__tablename__) for cls in
               (VisitaEmpresaDB, VisitaAcessoDB, VisitaSolicitacaoDB)):
        _erro(503, "Integração comercial aguardando instalação.")


def agora():
    return datetime.now(timezone.utc)


def _utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _erp_admin(db, empresa_id, user_id):
    if not isinstance(user_id, int) or user_id <= 0:
        _erro(403, "Administrador do ERP não confirmado.")
    empresa = db.get(EmpresaDB, empresa_id)
    usuario = db.get(UsuarioDB, user_id)
    vinculo = db.query(EmpresaUsuarioDB).filter_by(empresa_id=empresa_id, usuario_id=user_id, ativo=True).one_or_none()
    if not empresa or empresa.status != "ATIVA" or not usuario or usuario.status != "ATIVO" or not vinculo or vinculo.papel not in ("OWNER", "ADMIN"):
        _erro(403, "Permissão administrativa do ERP não confirmada.")
    return empresa


def _escopo(ident):
    return ident.issuer, ident.empresa, ident.usuario


def _documento_erp(empresa):
    doc = normalizar_documento(empresa.documento)
    if not doc:
        _erro(409, "A empresa do ERP ainda não possui CPF/CNPJ válido.")
    return doc


def _conferir_doc(origem, destino):
    if origem is not None and origem != destino:
        _erro(409, "CPF/CNPJ da Visita Técnica diverge da empresa do ERP.")


def _empresa_info(empresa):
    return {"id": empresa.id, "name": empresa.nome_fantasia or empresa.nome, "document": _documento_erp(empresa)}


def vinculo(db, ident):
    exigir_tabelas(db)
    access = db.get(VisitaAcessoDB, _escopo(ident))
    if not access:
        return None
    mapping = db.get(VisitaEmpresaDB, (ident.issuer, ident.empresa))
    if not mapping:
        _erro(403, "Vínculo empresarial indisponível.")
    empresa = _erp_admin(db, mapping.empresa_id, access.autorizado_por)
    doc = _documento_erp(empresa)
    if mapping.documento != doc:
        _erro(409, "Documento da empresa do ERP mudou. Revogue e solicite revisão do vínculo.")
    _conferir_doc(ident.documento, doc)
    return empresa, TenantContext(empresa_id=empresa.id, user_id=access.autorizado_por)


def criar_solicitacao(db, ident):
    exigir_tabelas(db)
    # Um pedido válido por conta; a geração de outro invalida o anterior.
    now = agora()
    db.query(VisitaSolicitacaoDB).filter(VisitaSolicitacaoDB.expira_em <= now).delete(synchronize_session=False)
    db.query(VisitaSolicitacaoDB).filter_by(issuer=ident.issuer, visita_empresa=ident.empresa,
                                          visita_usuario=ident.usuario).delete(synchronize_session=False)
    code = token_urlsafe(32)
    entry = VisitaSolicitacaoDB(codigo_hash=sha256(code.encode()).hexdigest(), issuer=ident.issuer,
        visita_empresa=ident.empresa, visita_usuario=ident.usuario, nome_empresa=ident.nome_empresa,
        email=ident.email, documento=ident.documento, expira_em=now + timedelta(minutes=10))
    db.add(entry)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        _erro(409, "Solicitação concorrente. Consulte novamente.")
    return {"codigo": code, "verificacao": code[-6:], "expira_em": entry.expira_em.isoformat()}


def _solicitacao(db, codigo, issuer, *, lock=False):
    if not isinstance(codigo, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", codigo):
        _erro(404, "Solicitação inválida ou expirada.")
    q = db.query(VisitaSolicitacaoDB).filter_by(codigo_hash=sha256(codigo.encode()).hexdigest(), issuer=issuer)
    row = (q.with_for_update() if lock else q).one_or_none()
    if not row or _utc(row.expira_em) <= agora():
        _erro(404, "Solicitação inválida ou expirada.")
    return row


def _mapping_compat(db, row, empresa):
    mapping = db.get(VisitaEmpresaDB, (row.issuer, row.visita_empresa))
    other = db.query(VisitaEmpresaDB).filter_by(empresa_id=empresa.id).one_or_none()
    doc = _documento_erp(empresa)
    _conferir_doc(row.documento, doc)
    if mapping and (mapping.empresa_id != empresa.id or mapping.documento != doc):
        _erro(409, "Esta empresa da Visita já está vinculada a outro cadastro. Solicite revisão ao suporte.")
    if other and (other.issuer, other.visita_empresa) != (row.issuer, row.visita_empresa):
        _erro(409, "Esta empresa do ERP já está vinculada a outra empresa da Visita.")
    return mapping, doc


def revisar_solicitacao(db, tenant, codigo, issuer):
    exigir_tabelas(db)
    empresa = _erp_admin(db, tenant.empresa_id, tenant.user_id)
    row = _solicitacao(db, codigo, issuer)
    _mapping_compat(db, row, empresa)
    return {"visita": {"empresa": row.nome_empresa, "email": row.email, "document": row.documento},
            "empresa": _empresa_info(empresa), "verificacao": codigo[-6:]}


def aprovar_solicitacao(db, tenant, codigo, issuer):
    exigir_tabelas(db)
    empresa = _erp_admin(db, tenant.empresa_id, tenant.user_id)
    # Serializa aprovações para a empresa ERP; constraints impedem competição
    # entre empresas diferentes tentando vincular a mesma empresa da Visita.
    db.query(EmpresaDB).filter_by(id=empresa.id).with_for_update().one()
    row = _solicitacao(db, codigo, issuer, lock=True)
    mapping, doc = _mapping_compat(db, row, empresa)
    if not mapping:
        db.add(VisitaEmpresaDB(issuer=row.issuer, visita_empresa=row.visita_empresa,
                              empresa_id=empresa.id, documento=doc))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        _erro(409, "Vínculo concorrente. Consulte novamente antes de autorizar.")
    key = (row.issuer, row.visita_empresa, row.visita_usuario)
    access = db.get(VisitaAcessoDB, key)
    if access:
        access.autorizado_por = tenant.user_id
        access.autorizado_em = agora()
    else:
        db.add(VisitaAcessoDB(issuer=row.issuer, visita_empresa=row.visita_empresa,
                            visita_usuario=row.visita_usuario, autorizado_por=tenant.user_id, autorizado_em=agora()))
    db.delete(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        _erro(409, "Vínculo concorrente. Consulte novamente antes de autorizar.")
    return {"empresa": _empresa_info(empresa)}


def revogar_visita(db, ident):
    exigir_tabelas(db)
    access = db.get(VisitaAcessoDB, _escopo(ident))
    if access:
        db.delete(access)
    db.query(VisitaSolicitacaoDB).filter_by(issuer=ident.issuer, visita_empresa=ident.empresa,
                                          visita_usuario=ident.usuario).delete(synchronize_session=False)
    db.commit()


def estado_erp(db, tenant):
    exigir_tabelas(db)
    empresa = _erp_admin(db, tenant.empresa_id, tenant.user_id)
    mapping = db.query(VisitaEmpresaDB).filter_by(empresa_id=empresa.id).one_or_none()
    if not mapping:
        return {"empresa": _empresa_info(empresa), "autorizacoes": 0}
    count = db.query(VisitaAcessoDB).filter_by(issuer=mapping.issuer, visita_empresa=mapping.visita_empresa).count()
    return {"empresa": _empresa_info(empresa), "autorizacoes": count}


def revogar_erp(db, tenant):
    exigir_tabelas(db)
    empresa = _erp_admin(db, tenant.empresa_id, tenant.user_id)
    db.query(EmpresaDB).filter_by(id=empresa.id).with_for_update().one()
    mapping = db.query(VisitaEmpresaDB).filter_by(empresa_id=empresa.id).with_for_update().one_or_none()
    if mapping:
        db.query(VisitaAcessoDB).filter_by(issuer=mapping.issuer, visita_empresa=mapping.visita_empresa).delete(synchronize_session=False)
        db.query(VisitaSolicitacaoDB).filter_by(issuer=mapping.issuer, visita_empresa=mapping.visita_empresa).delete(synchronize_session=False)
        db.delete(mapping)
    db.commit()
