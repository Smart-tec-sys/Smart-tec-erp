"""Parâmetros NFS-e por empresa e competência, fora da configuração NF-e.

Salva somente dados fiscais não sigilosos confirmados pelo administrador.
A estimativa de tributos não é uma alíquota de ISS nem é inferida pelo ERP.
"""
from datetime import datetime, timezone
from decimal import Decimal
import re

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.schemas.fiscal_nfse import ParametrosNfseEmpresa, ParametrosNfsePeriodo
from app.services import fiscal_cadastros, fiscal_service, fiscal_servicos_nfse
from app.services import fiscal_nfse_ambiente as ambiente

_CHAVE = "fiscal_nfse_parametros_v1"
_REGIMES = ("SIMPLES_NACIONAL", "MEI")


def _chave():
    return _CHAVE + "_producao" if ambiente.atual() == "PRODUCAO" else _CHAVE


def _contexto(empresa):
    cfg = fiscal_service._configuracao(empresa)
    central = fiscal_cadastros._config_empresa(empresa)
    ref = fiscal_servicos_nfse._hash([
        empresa.id, empresa.documento, cfg.regime_tributario,
        cfg.inscricao_municipal, cfg.endereco.codigo_municipio,
        central.regime_especial_tributacao,
    ])
    return cfg.regime_tributario, ref


def _registros(empresa):
    raw = (empresa.configuracoes or {}).get(_chave(), {})
    if not isinstance(raw, dict) or len(raw) > 120:
        raise ValueError("Configuração de parâmetros da NFS-e inválida. Confira o cadastro fiscal.")
    return raw


def parametros_empresa(empresa):
    regime, cadastro_ref = _contexto(empresa)
    registros = _registros(empresa)
    periodos = []
    try:
        for mes, registro in sorted(registros.items(), reverse=True):
            if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", mes) or not isinstance(registro, dict):
                raise ValueError()
            percentual = registro.get("percentual_total_tributos_sn")
            sem_estimativa = registro.get("sem_estimativa_tributos", False)
            if not isinstance(sem_estimativa, bool):
                raise ValueError()
            if percentual is not None:
                percentual = Decimal(str(percentual))
                if (not percentual.is_finite() or not 0 <= percentual <= Decimal("99.99")
                        or percentual != percentual.quantize(Decimal("0.01"))):
                    raise ValueError()
            confirmado = (registro.get("cadastro_referencia") == cadastro_ref
                          and registro.get("regime_tributario") == regime
                          and registro.get("confirmacao_responsavel") is True
                          and ((regime == "MEI" and percentual is None and not sem_estimativa)
                               or (regime == "SIMPLES_NACIONAL"
                                   and percentual is not None and not sem_estimativa)))
            periodos.append(ParametrosNfsePeriodo(
                competencia=mes, estado="CONFIRMADO" if confirmado else "REVISAR",
                regime_tributario=registro.get("regime_tributario"),
                percentual_total_tributos_sn=percentual,
                sem_estimativa_tributos=sem_estimativa,
            ))
    except (ValueError, TypeError, ArithmeticError, ValidationError) as exc:
        raise ValueError("Parâmetros NFS-e inválidos. Confira o cadastro fiscal.") from exc
    return ParametrosNfseEmpresa(
        empresa_id=empresa.id, ambiente=ambiente.atual(), regime_tributario=regime,
        referencia=fiscal_servicos_nfse._hash(
            ["PRODUCAO", cadastro_ref, registros] if ambiente.atual() == "PRODUCAO" else [cadastro_ref, registros]),
        periodos=periodos,
    )


def ler_parametros(db, tenant):
    return parametros_empresa(fiscal_cadastros._empresa(db, tenant))


def salvar_parametros(db, tenant, dados):
    fiscal_cadastros.exigir_admin(db, tenant)
    empresa = fiscal_cadastros._empresa(db, tenant, bloquear=True)
    try:
        atual = parametros_empresa(empresa)
        if atual.referencia != dados.referencia:
            raise ValueError("Parâmetros fiscais mudaram. Reabra a configuração da NFS-e.")
        regime, cadastro_ref = _contexto(empresa)
        if regime not in _REGIMES:
            raise ValueError("Configure o regime do Simples Nacional ou MEI no cadastro fiscal da empresa.")
        percentual = dados.percentual_total_tributos_sn
        sem_estimativa = dados.sem_estimativa_tributos
        if regime == "SIMPLES_NACIONAL":
            # Anexo I SEFIN/ADN prodrestrita 1.02 (10/12/2026), RN E0712.
            if sem_estimativa:
                raise ValueError("Regra E0712: ME/EPP do Simples Nacional não pode usar a modalidade sem estimativa.")
            if percentual is None:
                raise ValueError("Informe a estimativa percentual de tributos do Simples Nacional para a competência.")
        if regime == "MEI" and (percentual is not None or sem_estimativa):
            raise ValueError("Não informe percentual ou modalidade adicional de tributos do Simples para o perfil de MEI.")
        registros = dict(_registros(empresa))
        if dados.competencia not in registros and len(registros) >= 120:
            raise ValueError("Limite de competências cadastradas atingido.")
        registros[dados.competencia] = {
            "regime_tributario": regime, "cadastro_referencia": cadastro_ref,
            "percentual_total_tributos_sn": None if percentual is None else format(percentual, ".2f"),
            "confirmacao_responsavel": True, "confirmado_por": tenant.user_id,
            "confirmado_em": datetime.now(timezone.utc).isoformat(),
        }
        configuracoes = dict(empresa.configuracoes or {})
        configuracoes[_chave()] = registros
        empresa.configuracoes = configuracoes
        db.flush()
        resultado = parametros_empresa(empresa)
        db.commit()
        return resultado
    except (SQLAlchemyError, ValueError):
        db.rollback()
        raise


def periodo_confirmado(parametros, competencia):
    if parametros is None:
        return None
    mes = competencia.strftime("%Y-%m")
    return next((p for p in parametros.periodos
                 if p.competencia == mes and p.estado == "CONFIRMADO"), None)
