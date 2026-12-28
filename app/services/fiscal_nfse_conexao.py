"""Diagnóstico A1, TLS e consulta municipal da NFS-e em homologação.

GET de convênio municipal, HEAD de DPS e sondagem GET de rotas em homologação.
Não gera, assina ou envia DPS. Resposta HTTP/JSON não comprova
a habilitação individual do prestador nem a aceitação de uma DPS.
"""
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
import http.client
import json
import os
import re
import socket
import ssl

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from fastapi import HTTPException
from sqlalchemy import inspect

from app.schemas.fiscal_nfse import (ConsultaAliquotaNfse, ConsultaDpsNfse, ConsultaMunicipalNfse,
                                    DiagnosticoConexaoNfse, ParametroAliquotaNfse)
from app.models.fiscal_nfse_controle import DpsLocalDB
from app.services import fiscal_servicos_nfse, fiscal_nfse_transporte
from app.services import fiscal_nfse_ambiente as ambiente
from app.services.fiscal_nfse_transporte import HOST_SEFIN_TESTE, TIMEOUT_TLS
from app.services.fiscal_cadastros import _empresa
from app.services.fiscal_infra import autorizar
from app.services.fiscal_cofre_a1 import CofreIndisponivel, abrir_a1_interno
from app.services.fiscal_cofre_a1_repository import consultar_envelope_interno
from app.services.fiscal_crypto import InfraFiscalIndisponivel, validar_a1
from app.services.fiscal_importacao_a1_empresa import (
    criar_provedor_kms_empresa, importacao_empresa_disponivel,
)
from app.services.fiscal_nfse_dps import _documento, _municipio
from app.services.fiscal_service import _configuracao
from app.services.fiscal_nfse_homolog_migracao import BANCO, HOST
from app.services.fiscal_sefaz_status_sp import _contexto_tls
from app.tenant.context import TenantOrigin

# Fonte: portal oficial de APIs, produção restrita; sem URL configurável.
# Não inferir rotas HTTP a partir do endereço da documentação interativa.
# Host do portal oficial de APIs de produção restrita e método GET do
# Manual dos Municípios API Emissor Público v1.2 (23/11/2026).
HOST_ADN_TESTE = "adn.producaorestrita.nfse.gov.br"
MAX_CONVENIO_BYTES = 128 * 1024
FLAG_CONSULTA_MUNICIPAL = "SMARTTEC_NFSE_HOMOLOGACAO_CONSULTA_MUNICIPAL"
FLAG_CONSULTA_ALIQUOTA = "SMARTTEC_NFSE_HOMOLOGACAO_CONSULTA_ALIQUOTA"
FLAG_CONSULTA_DPS = "SMARTTEC_NFSE_HOMOLOGACAO_CONSULTA_DPS"
# Manual oficial HEAD /dps/{id}; prefixo corroborado pela referência pública
# do cliente nfse-php e documentação fiscalapi (produção restrita).
# Sem confirmação do Swagger ao vivo, nenhum HTTP 404 prova número livre.
PREFIXO_DPS_TESTE = "/SefinNacional/dps/"


def _banco_autorizado(db):
    """Conferência do bind efetivamente usado; não confiar em nome do ambiente."""
    bind = db.get_bind()
    url = getattr(bind, "url", None)
    if url is None:
        url = getattr(getattr(bind, "engine", None), "url", None)
    if not url or url.get_backend_name() != "postgresql":
        return False
    if ambiente.atual() == "HOMOLOGACAO":
        return url.host == HOST and url.database == BANCO
    return ambiente.banco_producao_autorizado(db)


def disponivel(db, tenant):
    """Flag separado, um tenant autorizado, cofre existente e destino exato."""
    return (
        ambiente.controle_habilitado()
        and os.getenv(ambiente.flag("CONEXAO")) == "1"
        and tenant.origem is TenantOrigin.AUTHENTICATION
        and type(tenant.empresa_id) is int and tenant.empresa_id > 0
        and str(tenant.empresa_id) == os.getenv(ambiente.flag("EMPRESA_ID"))
        and _banco_autorizado(db)
        and importacao_empresa_disponivel(tenant)
        and hasattr(os, "memfd_create")
        and inspect(db.connection()).has_table("fiscal_certificados_cofre")
    )


def _homologacao():
    return ambiente.atual() == "HOMOLOGACAO"


def _exigir_homologacao():
    if not _homologacao():
        raise ValueError("Operação legada disponível somente em homologação.")


def _testar_tls(contexto):
    _exigir_homologacao()
    # Nenhum request HTTP, URL de terceiro, proxy, redirecionamento, DPS ou
    # identificador fiscal. A verificação do servidor permanece obrigatória.
    if not contexto.check_hostname or contexto.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("Contexto TLS sem verificação obrigatória.")
    with socket.create_connection((HOST_SEFIN_TESTE, 443), timeout=TIMEOUT_TLS) as conexao:
        conexao.settimeout(TIMEOUT_TLS)
        with contexto.wrap_socket(conexao, server_hostname=HOST_SEFIN_TESTE) as tls:
            if tls.version() not in ("TLSv1.2", "TLSv1.3") or not tls.getpeercert():
                raise ValueError("Sessão TLS incompatível.")
    # Não interpretar handshake bem-sucedido como aceitação do A1: o servidor
    # pode não solicitar certificado de cliente neste primeiro contato.


def _consulta_habilitada():
    return _homologacao() and os.getenv(FLAG_CONSULTA_MUNICIPAL) == "1"


def _get_json_adn(contexto, municipio, *, codigo_servico=None, competencia=None):
    """GET de convênio ou alíquota; destino fixo, sem proxy ou redirect."""
    _exigir_homologacao()
    if codigo_servico is None and competencia is None:
        sufixo = "convenio"
    elif (isinstance(codigo_servico, str)
          and re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{2}\.[0-9]{3}", codigo_servico)
          and type(competencia) is date and 2000 <= competencia.year <= 2099):
        sufixo = f"{codigo_servico}/{competencia.isoformat()}/aliquota"
    else:
        raise ValueError("Código de serviço ou competência incompatível.")
    municipio = _municipio(municipio)
    if not contexto.check_hostname or contexto.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("Contexto TLS sem verificação obrigatória.")
    # Nenhum CNPJ, documento, credencial em header, payload ou caminho dinâmico
    # além do código IBGE, do serviço e da data validados. A chave privada fica no SSLContext.
    conexao = http.client.HTTPSConnection(
        HOST_ADN_TESTE, 443, context=contexto, timeout=TIMEOUT_TLS,
    )
    codigo = None
    try:
        conexao.connect()
        tls = conexao.sock
        if tls is None or tls.version() not in ("TLSv1.2", "TLSv1.3") or not tls.getpeercert():
            return ConsultaMunicipalNfse(status="SEM_RESPOSTA"), None
        conexao.request(
            "GET", f"/parametrizacao/{municipio}/{sufixo}",
            headers={"Accept": "application/json", "Accept-Encoding": "identity", "Connection": "close"},
        )
        with conexao.getresponse() as resposta:
            codigo = resposta.status
            if type(codigo) is not int or not 100 <= codigo <= 599:
                return ConsultaMunicipalNfse(status="SEM_RESPOSTA"), None
            if codigo != 200:
                # Não interpretar 401/403/404 como erro cadastral e não ler
                # ou devolver o corpo de erro ou cabeçalhos de terceiros.
                return ConsultaMunicipalNfse(status="HTTP_NAO_OK", codigo_http=codigo), None
            tipo = (resposta.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
            codificacao = (resposta.getheader("Content-Encoding") or "identity").strip().lower()
            if (tipo != "application/json" and not tipo.endswith("+json")) or codificacao != "identity":
                return ConsultaMunicipalNfse(status="RESPOSTA_INCOMPATIVEL", codigo_http=codigo), None
            conteudo = resposta.read(MAX_CONVENIO_BYTES + 1)
            if not 0 < len(conteudo) <= MAX_CONVENIO_BYTES:
                return ConsultaMunicipalNfse(status="RESPOSTA_INCOMPATIVEL", codigo_http=codigo), None
            try:
                dados = json.loads(conteudo, parse_float=Decimal)
            except (ValueError, UnicodeError, RecursionError, ArithmeticError):
                return ConsultaMunicipalNfse(status="RESPOSTA_INCOMPATIVEL", codigo_http=codigo), None
            if not isinstance(dados, (dict, list)) or not dados:
                return ConsultaMunicipalNfse(status="RESPOSTA_INCOMPATIVEL", codigo_http=codigo), None
            return ConsultaMunicipalNfse(status="JSON_RECEBIDO", codigo_http=codigo), dados
    except (OSError, http.client.HTTPException):
        # Erro de transporte sem detalhes de certificado ou resposta externa.
        return ConsultaMunicipalNfse(
            status="RESPOSTA_INCOMPATIVEL" if codigo == 200 else "SEM_RESPOSTA",
            codigo_http=200 if codigo == 200 else None,
        ), None
    finally:
        conexao.close()


def _consultar_municipio(contexto, municipio):
    # Preserva o contrato anterior: nunca expor o corpo de convênio.
    status, _ = _get_json_adn(contexto, municipio)
    return status


def consulta_dps_disponivel(db, tenant):
    return os.getenv(ambiente.flag("CONSULTA_DPS")) == "1" and disponivel(db, tenant)


@contextmanager
def _a1_validado(db, tenant):
    """Reutiliza o cofre e a validacao ICP-Brasil; nao abre conexao fiscal."""
    autorizar(db, tenant)
    empresa = _empresa(db, tenant)
    cnpj = _documento(empresa.documento)
    if len(cnpj) != 14 or not cnpj.isascii() or not cnpj.isdigit():
        raise HTTPException(409, "Confira o CNPJ numérico da empresa.")
    try:
        try:
            envelope = consultar_envelope_interno(db, tenant)
            if envelope is None:
                raise HTTPException(409, "Certificado A1 não cadastrado no cofre.")
            pfx, senha = abrir_a1_interno(empresa.id, envelope, criar_provedor_kms_empresa(empresa.id))
            chave, certificado, cadeia = validar_a1(pfx, senha.decode("utf-8"), cnpj)
        except (CofreIndisponivel, InfraFiscalIndisponivel):
            raise HTTPException(503, "Cofre, cadeia ICP-Brasil ou LCR indisponível. Nenhuma conexão fiscal realizada.") from None
        except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError, OSError):
            raise HTTPException(422, "Não foi possível validar o A1 da empresa. Nenhuma conexão fiscal realizada.") from None
        yield empresa, cnpj, pfx, senha, chave, certificado
    finally:
        # Reduz o tempo de vida das referencias; nao promete zerar memoria.
        pfx = senha = chave = certificado = cadeia = envelope = None


def _preparar_contexto(db, tenant):
    with _a1_validado(db, tenant) as (empresa, cnpj, pfx, senha, chave, certificado):
        try:
            validade = certificado.not_valid_after_utc.isoformat()
            contexto = _contexto_tls(pfx, senha)
        except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError, OSError):
            raise HTTPException(422, "Não foi possível preparar o TLS. Nenhuma conexão fiscal realizada.") from None
    return empresa, cnpj, validade, contexto

def diagnosticar(db, tenant):
    if not _homologacao() or not disponivel(db, tenant):
        raise HTTPException(404, "Diagnóstico NFS-e de homologação indisponível.")
    empresa, _, validade, contexto = _preparar_contexto(db, tenant)
    try:
        _testar_tls(contexto)
    except (OSError, ValueError):
        return DiagnosticoConexaoNfse(
            empresa_id=empresa.id, validade_ate=validade,
            status="TLS_INDISPONIVEL", tls_estabelecido=False,
            consulta_municipal=ConsultaMunicipalNfse(
                status="TLS_PENDENTE" if _consulta_habilitada() else "DESABILITADA",
            ),
        )
    consulta = ConsultaMunicipalNfse()
    if _consulta_habilitada():
        try:
            municipio = _municipio(_configuracao(empresa).endereco.codigo_municipio)
        except (ValueError, TypeError):
            consulta = ConsultaMunicipalNfse(status="MUNICIPIO_PENDENTE")
        else:
            consulta = _consultar_municipio(contexto, municipio)
    return DiagnosticoConexaoNfse(
        empresa_id=empresa.id, validade_ate=validade,
        status="TLS_ESTABELECIDO", tls_estabelecido=True,
        consulta_municipal=consulta,
    )


def _head_dps(contexto, municipio, cnpj, serie, numero):
    """Uma única consulta HEAD; sem payload, corpo de resposta ou redirects."""
    _exigir_homologacao()
    municipio, cnpj = _municipio(municipio), _documento(cnpj)
    if (len(cnpj) != 14 or not cnpj.isascii() or not cnpj.isdigit()
            or type(serie) is not int or not 1 <= serie <= 49999
            or type(numero) is not int or not 1 <= numero <= 999999999999999
            or not contexto.check_hostname or contexto.verify_mode != ssl.CERT_REQUIRED):
        raise ValueError("Dados da consulta DPS incompatíveis.")
    # O parâmetro da consulta recebe 42 dígitos, sem o literal DPS do
    # atributo Id do XML (45 caracteres). Não alterar a montagem do XML.
    identificador = f"{municipio}2{cnpj}{serie:05d}{numero:015d}"
    conexao = http.client.HTTPSConnection(
        HOST_SEFIN_TESTE, 443, context=contexto, timeout=TIMEOUT_TLS,
    )
    try:
        conexao.connect()
        tls = conexao.sock
        if tls is None or tls.version() not in ("TLSv1.2", "TLSv1.3") or not tls.getpeercert():
            return None
        conexao.request("HEAD", PREFIXO_DPS_TESTE + identificador,
                        headers={"Connection": "close"})
        with conexao.getresponse() as resposta:
            codigo = resposta.status
            return codigo if type(codigo) is int and 100 <= codigo <= 599 else None
    except (OSError, http.client.HTTPException):
        return None
    finally:
        conexao.close()


def consultar_dps(db, tenant, dados):
    if not _homologacao() or not consulta_dps_disponivel(db, tenant):
        raise HTTPException(404, "Consulta de DPS de homologação indisponível.")
    registro = None
    if dados.sondar_rotas:
        # Sondar GET somente para uma DPS já reservada nesta empresa, jamais
        # para números arbitrários ou para configurar a sequência.
        autorizar(db, tenant)
        registro = db.query(DpsLocalDB).filter_by(
            empresa_id=tenant.empresa_id, ambiente="HOMOLOGACAO",
            serie=dados.serie, numero=dados.numero,
        ).one_or_none()
        if registro is None:
            raise HTTPException(404, "DPS local não encontrada nesta empresa.")
    empresa, cnpj, _, contexto = _preparar_contexto(db, tenant)
    municipio = _municipio(_configuracao(empresa).endereco.codigo_municipio)
    sondagens = []
    if registro is not None:
        ident = f"{municipio}2{cnpj}{dados.serie:05d}{dados.numero:015d}"
        if (registro.identificador != "DPS" + ident or registro.cnpj != cnpj
                or registro.municipio != municipio):
            raise HTTPException(409, "Contexto da DPS local divergente.")
        for base in fiscal_nfse_transporte.BASES_TESTE:
            resposta = fiscal_nfse_transporte.consultar_dps(contexto, base, ident)
            sondagens.append(fiscal_nfse_transporte.resumo_sondagem(base, ident, resposta))
        codigos = [s["codigo_http"] for s in sondagens if s["codigo_http"] is not None]
        codigo = 200 if 200 in codigos else next(iter(codigos), None)
    else:
        codigo = _head_dps(contexto, municipio, cnpj, dados.serie, dados.numero)
    # Nenhum código confirma número livre ou autorização de emissão.
    # Não concluir disponibilidade, não reservar, não atualizar a sequência.
    return ConsultaDpsNfse(
        empresa_id=empresa.id, serie=dados.serie, numero=str(dados.numero),
        status="HTTP_RECEBIDO" if codigo is not None else "SEM_RESPOSTA",
        codigo_http=codigo, sondagens_rotas=sondagens,
    )


def consulta_aliquota_disponivel(db, tenant):
    return _homologacao() and os.getenv(FLAG_CONSULTA_ALIQUOTA) == "1" and disponivel(db, tenant)


def _data_adn(valor):
    if not isinstance(valor, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,7})?(?:Z|[+-][0-9]{2}:[0-9]{2})?)?", valor
    ):
        raise ValueError("Data municipal incompatível.")
    return datetime.fromisoformat(valor.replace("Z", "+00:00")).date() if "T" in valor else date.fromisoformat(valor)


def _parametro_aliquota(dados, codigo, competencia):
    """Interpretar somente o código exato e uma única vigência aplicável.
    Não usar alíquota de outro código nem inferir zero a partir de campo ausente.
    """
    if not isinstance(dados, dict) or "aliquotas" not in dados:
        raise ValueError("Resposta de alíquota incompatível.")
    mapa = dados["aliquotas"]
    if mapa is None:
        return None
    if not isinstance(mapa, dict):
        raise ValueError("Resposta de alíquota incompatível.")
    if codigo not in mapa:
        return None
    itens = mapa[codigo]
    if not isinstance(itens, list):
        raise ValueError("Resposta de alíquota incompatível.")
    aplicaveis = []
    for item in itens:
        if not isinstance(item, dict) or "DtIni" not in item:
            raise ValueError("Resposta de alíquota incompatível.")
        inicio = _data_adn(item["DtIni"])
        fim = _data_adn(item["DtFim"]) if item.get("DtFim") is not None else None
        if fim is not None and fim < inicio:
            raise ValueError("Vigência municipal incompatível.")
        if not inicio <= competencia or (fim is not None and competencia > fim):
            continue
        incidencia = item.get("Incidencia")
        if incidencia not in (None, "SIM", "NAO", "NÃO", "1", "2"):
            raise ValueError("Incidência municipal incompatível.")
        incidencia = {"SIM": "SIM", "1": "SIM", "NAO": "NAO", "NÃO": "NAO", "2": "NAO"}.get(incidencia)
        valor = item.get("Aliq")
        if valor is not None and (type(valor) not in (int, Decimal)
                                   or not Decimal(valor).is_finite()
                                   or not 0 <= Decimal(valor) <= 100):
            raise ValueError("Alíquota municipal incompatível.")
        # Mesmo um 0 explícito é apenas parâmetro municipal, não taxa do Simples.
        if valor is None and incidencia is None:
            raise ValueError("Resposta municipal sem parâmetro utilizável.")
        aplicaveis.append(ParametroAliquotaNfse(incidencia=incidencia,
                                               aliquota_parametrizada=valor,
                                               vigencia_inicio=inicio, vigencia_fim=fim))
    if len(aplicaveis) > 1:
        raise ValueError("Vigências municipais conflitantes.")
    return aplicaveis[0] if aplicaveis else None


def consultar_aliquota(db, tenant, servico_id, dados):
    if not consulta_aliquota_disponivel(db, tenant):
        raise HTTPException(404, "Consulta de alíquota de homologação indisponível.")
    autorizar(db, tenant)
    # Serviço deve pertencer à empresa; validar antes de abrir o cofre.
    fiscal_servicos_nfse.ler_perfil(db, tenant, servico_id)
    fiscal_servicos_nfse.validar_codigos(dados.codigo_tributacao_nacional, None)
    competencia = date.fromisoformat(dados.competencia)
    nacional = dados.codigo_tributacao_nacional
    codigo = f"{nacional[:2]}.{nacional[2:4]}.{nacional[4:6]}.{dados.desdobramento_municipal}"
    empresa, _, _, contexto = _preparar_contexto(db, tenant)
    municipio = _municipio(_configuracao(empresa).endereco.codigo_municipio)
    consulta, resposta = _get_json_adn(contexto, municipio, codigo_servico=codigo, competencia=competencia)
    parametro = None
    status = consulta.status
    if status == "JSON_RECEBIDO":
        try:
            parametro = _parametro_aliquota(resposta, codigo, competencia)
        except (ValueError, TypeError, ArithmeticError):
            status = "RESPOSTA_INCOMPATIVEL"
        else:
            status = "PARAMETRO_ENCONTRADO" if parametro is not None else "SEM_PARAMETRO"
    return ConsultaAliquotaNfse(
        empresa_id=empresa.id, servico_id=servico_id, municipio=municipio,
        codigo_completo=codigo, competencia=competencia, status=status,
        codigo_http=consulta.codigo_http, parametro=parametro,
    )
