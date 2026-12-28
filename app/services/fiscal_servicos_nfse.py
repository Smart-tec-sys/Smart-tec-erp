"""Classificação confirmada por administrador, sem inferência pelo nome do serviço."""
import hashlib
import json
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError

from app.models.fiscal_servico import FiscalServicoDB
from app.models.servico import ServicoDB
from app.services.fiscal_cadastros import exigir_admin
from app.tenant.isolation import require_tenant

CATALOGO = json.loads((Path(__file__).resolve().parents[1] / "data" / "nfse_anexo_b.json").read_text(encoding="utf-8"))
NACIONAL = CATALOGO["nacional"]
NBS = frozenset(CATALOGO["nbs"])


def _hash(dados):
    return hashlib.sha256(json.dumps(dados, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _ref_servico(servico):
    # Preço, custo e comissão não alteram a classificação.
    return _hash([servico.empresa_id, servico.id, servico.codigo, servico.descricao,
                  servico.categoria, servico.unidade, servico.observacoes])


def _normalizar(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto.casefold())
                   if not unicodedata.combining(c))


def buscar_catalogo(tenant, busca):
    require_tenant(tenant)
    termo = _normalizar(busca.strip())
    termos = termo.split()
    numero = termo.replace(".", "")
    achados = [{"codigo": c, "descricao": d} for c, d in NACIONAL.items()
               if (numero.isdigit() and c.startswith(numero))
               or (termos and all(t in _normalizar(d) for t in termos))]
    return {"versao": CATALOGO["versao"], "fonte": CATALOGO["fonte"],
            "resultados": achados[:50], "total": len(achados)}


def estrutura_disponivel(db):
    return inspect(db.connection()).has_table(FiscalServicoDB.__tablename__)


def validar_codigos(nacional, nbs):
    if nacional not in NACIONAL:
        raise ValueError("Código de tributação nacional não encontrado no Anexo B oficial disponível.")
    if nbs is not None and nbs not in NBS:
        raise ValueError("Código NBS não encontrado no Anexo B oficial disponível.")


def _servico(db, empresa_id, servico_id, bloquear=False):
    q = db.query(ServicoDB).filter(ServicoDB.empresa_id == empresa_id, ServicoDB.id == servico_id)
    return (q.with_for_update() if bloquear else q).one_or_none()


def _perfil(db, empresa_id, servico_id):
    return db.get(FiscalServicoDB, (empresa_id, servico_id))


def _dados(servico, perfil):
    referencia_servico = _ref_servico(servico)
    estado = "NAO_CONFIGURADO"
    if perfil:
        estado = "CONFIRMADO" if (
            perfil.cadastro_referencia == referencia_servico
            and perfil.catalogo_referencia == CATALOGO["sha256"]
            and perfil.codigo_tributacao_nacional in NACIONAL
            and (perfil.codigo_nbs is None or perfil.codigo_nbs in NBS)
        ) else "REVISAR"
    nacional = perfil.codigo_tributacao_nacional if perfil else None
    return {
        "empresa_id": servico.empresa_id, "servico_id": servico.id,
        "descricao_servico": servico.descricao, "estado": estado,
        "codigo_tributacao_nacional": nacional,
        "descricao_tributacao": NACIONAL.get(nacional),
        "codigo_nbs": perfil.codigo_nbs if perfil else None,
        "versao_catalogo": CATALOGO["versao"],
        "referencia": _hash([referencia_servico, CATALOGO["sha256"], estado, nacional,
                            perfil.codigo_nbs if perfil else None,
                            perfil.confirmado_em if perfil else None,
                            perfil.confirmado_por if perfil else None]),
    }


def ler_perfil(db, tenant, servico_id):
    empresa_id = require_tenant(tenant)
    servico = _servico(db, empresa_id, servico_id)
    if servico is None:
        raise LookupError("Serviço não encontrado na empresa ativa.")
    if not estrutura_disponivel(db):
        raise HTTPException(503, "Cadastro fiscal de serviços ainda não instalado.")
    return _dados(servico, _perfil(db, empresa_id, servico_id))


def salvar_perfil(db, tenant, servico_id, dados):
    empresa_id = require_tenant(tenant)
    exigir_admin(db, tenant)
    if not estrutura_disponivel(db):
        raise HTTPException(503, "Cadastro fiscal de serviços ainda não instalado.")
    validar_codigos(dados.codigo_tributacao_nacional, dados.codigo_nbs)
    try:
        # Serializa edições do perfil pelo serviço pai; não altera serviço comercial.
        servico = _servico(db, empresa_id, servico_id, bloquear=True)
        if servico is None:
            raise LookupError("Serviço não encontrado na empresa ativa.")
        perfil = _perfil(db, empresa_id, servico_id)
        if dados.referencia != _dados(servico, perfil)["referencia"]:
            raise ValueError("O serviço ou perfil fiscal mudou. Reabra e confira antes de salvar.")
        if perfil is None:
            perfil = FiscalServicoDB(empresa_id=empresa_id, servico_id=servico_id)
            db.add(perfil)
        perfil.codigo_tributacao_nacional = dados.codigo_tributacao_nacional
        perfil.codigo_nbs = dados.codigo_nbs
        perfil.cadastro_referencia = _ref_servico(servico)
        perfil.catalogo_referencia = CATALOGO["sha256"]
        perfil.confirmado_por = tenant.user_id
        perfil.confirmado_em = datetime.now(timezone.utc)
        db.flush()
        db.refresh(perfil)
        result = _dados(servico, perfil)
        db.commit()
        return result
    except (SQLAlchemyError, ValueError, LookupError):
        db.rollback()
        raise


def classificacao_venda(db, empresa_id, itens):
    # Inclui cada estado na referência, inclusive perfil ausente/revisão pendente.
    if not estrutura_disponivel(db):
        return {"estado": "INDISPONIVEL", "perfis": [], "codigo_tributacao_nacional": None,
                "codigo_nbs": None, "descricao_tributacao": None}
    perfis = []
    for item in itens:
        servico = _servico(db, empresa_id, item.cadastro_id) if item.cadastro_id else None
        if servico is None:
            continue
        dados = _dados(servico, _perfil(db, empresa_id, servico.id))
        perfis.append({**dados, "item_id": item.item_id})
    confirmados = {(p["codigo_tributacao_nacional"], p["codigo_nbs"])
                   for p in perfis if p["estado"] == "CONFIRMADO"}
    estado = "PENDENTE"
    nacional = nbs = None
    if len(confirmados) > 1:
        estado = "DIVERGENTE"
    elif itens and len(perfis) == len(itens) and all(p["estado"] == "CONFIRMADO" for p in perfis):
        estado = "CONFIRMADO"
        nacional, nbs = next(iter(confirmados))
    return {"estado": estado, "perfis": perfis, "codigo_tributacao_nacional": nacional,
            "codigo_nbs": nbs, "descricao_tributacao": NACIONAL.get(nacional)}
