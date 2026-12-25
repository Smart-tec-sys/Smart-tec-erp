"""Diagnóstico A1, TLS e consulta municipal da NFS-e em homologação.

Somente GET de convênio municipal com flag adicional. Não gera, assina,
envia DPS nem consulta documentos fiscais. Resposta HTTP/JSON não comprova
a habilitação individual do prestador nem a aceitação de uma DPS.
"""
import http.client
import json
import os
import socket
import ssl

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from fastapi import HTTPException
from sqlalchemy import inspect

from app.schemas.fiscal_nfse import ConsultaMunicipalNfse, DiagnosticoConexaoNfse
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
HOST_SEFIN_TESTE = "sefin.producaorestrita.nfse.gov.br"
TIMEOUT_TLS = 10
# Host do portal oficial de APIs de produção restrita e método GET do
# Manual dos Municípios API Emissor Público v1.2 (23/11/2026).
HOST_ADN_TESTE = "adn.producaorestrita.nfse.gov.br"
MAX_CONVENIO_BYTES = 128 * 1024
FLAG_CONSULTA_MUNICIPAL = "SMARTTEC_NFSE_HOMOLOGACAO_CONSULTA_MUNICIPAL"


def _banco_autorizado(db):
    """Conferência do bind efetivamente usado; não confiar em nome do ambiente."""
    bind = db.get_bind()
    url = getattr(bind, "url", None)
    if url is None:
        url = getattr(getattr(bind, "engine", None), "url", None)
    return bool(url and url.get_backend_name() == "postgresql"
                and url.host == HOST and url.database == BANCO)


def disponivel(db, tenant):
    """Flag separado, um tenant autorizado, cofre existente e destino exato."""
    return (
        os.getenv("SMARTTEC_ENV") == "staging"
        and os.getenv("SMARTTEC_NFSE_HOMOLOGACAO_CONTROLE") == "1"
        and os.getenv("SMARTTEC_NFSE_HOMOLOGACAO_CONEXAO") == "1"
        and tenant.origem is TenantOrigin.AUTHENTICATION
        and type(tenant.empresa_id) is int and tenant.empresa_id > 0
        and str(tenant.empresa_id) == os.getenv("SMARTTEC_NFSE_HOMOLOGACAO_EMPRESA_ID")
        and _banco_autorizado(db)
        and importacao_empresa_disponivel(tenant)
        and hasattr(os, "memfd_create")
        and inspect(db.connection()).has_table("fiscal_certificados_cofre")
    )


def _testar_tls(contexto):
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
    return os.getenv(FLAG_CONSULTA_MUNICIPAL) == "1"


def _consultar_municipio(contexto, municipio):
    """GET somente no destino documentado. Não segue redirects nem usa proxy."""
    municipio = _municipio(municipio)
    if not contexto.check_hostname or contexto.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("Contexto TLS sem verificação obrigatória.")
    # Nenhum CNPJ, documento, credencial em header, payload ou caminho dinâmico
    # além do código IBGE validado. A chave privada permanece no SSLContext.
    conexao = http.client.HTTPSConnection(
        HOST_ADN_TESTE, 443, context=contexto, timeout=TIMEOUT_TLS,
    )
    codigo = None
    try:
        conexao.connect()
        tls = conexao.sock
        if tls is None or tls.version() not in ("TLSv1.2", "TLSv1.3") or not tls.getpeercert():
            return ConsultaMunicipalNfse(status="SEM_RESPOSTA")
        conexao.request(
            "GET", f"/parametrizacao/{municipio}/convenio",
            headers={"Accept": "application/json", "Accept-Encoding": "identity", "Connection": "close"},
        )
        with conexao.getresponse() as resposta:
            codigo = resposta.status
            if type(codigo) is not int or not 100 <= codigo <= 599:
                return ConsultaMunicipalNfse(status="SEM_RESPOSTA")
            if codigo != 200:
                # Não interpretar 401/403/404 como erro cadastral e não ler
                # ou devolver o corpo de erro ou cabeçalhos de terceiros.
                return ConsultaMunicipalNfse(status="HTTP_NAO_OK", codigo_http=codigo)
            tipo = (resposta.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
            codificacao = (resposta.getheader("Content-Encoding") or "identity").strip().lower()
            if (tipo != "application/json" and not tipo.endswith("+json")) or codificacao != "identity":
                return ConsultaMunicipalNfse(status="RESPOSTA_INCOMPATIVEL", codigo_http=codigo)
            conteudo = resposta.read(MAX_CONVENIO_BYTES + 1)
            if not 0 < len(conteudo) <= MAX_CONVENIO_BYTES:
                return ConsultaMunicipalNfse(status="RESPOSTA_INCOMPATIVEL", codigo_http=codigo)
            try:
                dados = json.loads(conteudo)
            except (ValueError, UnicodeError, RecursionError):
                return ConsultaMunicipalNfse(status="RESPOSTA_INCOMPATIVEL", codigo_http=codigo)
            if not isinstance(dados, (dict, list)) or not dados:
                return ConsultaMunicipalNfse(status="RESPOSTA_INCOMPATIVEL", codigo_http=codigo)
            # Não se conhece ainda o schema oficial de resposta do Swagger.
            # Confirmar apenas que houve retorno HTTP 200 de JSON estruturado;
            # nunca persistir seu corpo, deduzir convênio ativo ou credenciamento.
            return ConsultaMunicipalNfse(status="JSON_RECEBIDO", codigo_http=codigo)
    except (OSError, http.client.HTTPException):
        # Erro de transporte sem detalhes de certificado ou resposta externa.
        return ConsultaMunicipalNfse(
            status="RESPOSTA_INCOMPATIVEL" if codigo == 200 else "SEM_RESPOSTA",
            codigo_http=200 if codigo == 200 else None,
        )
    finally:
        conexao.close()


def diagnosticar(db, tenant):
    if not disponivel(db, tenant):
        raise HTTPException(404, "Diagnóstico NFS-e de homologação indisponível.")
    autorizar(db, tenant)
    empresa = _empresa(db, tenant)
    cnpj = _documento(empresa.documento)
    if len(cnpj) != 14 or not cnpj.isascii() or not cnpj.isdigit():
        raise HTTPException(409, "Confira o CNPJ numérico da empresa.")
    try:
        envelope = consultar_envelope_interno(db, tenant)
        if envelope is None:
            raise HTTPException(409, "Certificado A1 não cadastrado no cofre.")
        pfx, senha = abrir_a1_interno(empresa.id, envelope, criar_provedor_kms_empresa(empresa.id))
        # Reutiliza a validação já usada pela NF-e: CNPJ integral, chave,
        # vigência, confiança ICP-Brasil e verificação de revogação (LCR).
        chave, certificado, cadeia = validar_a1(pfx, senha.decode("utf-8"), cnpj)
        validade = certificado.not_valid_after_utc.isoformat()
        contexto = _contexto_tls(pfx, senha)
    except (CofreIndisponivel, InfraFiscalIndisponivel):
        raise HTTPException(503, "Cofre, cadeia ICP-Brasil ou LCR indisponível. Nenhuma conexão fiscal realizada.") from None
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError, OSError):
        raise HTTPException(422, "Não foi possível validar o A1 da empresa ou preparar o TLS. Nenhuma conexão fiscal realizada.") from None
    finally:
        # Reduz o tempo de vida das referências; não promete zerar bytes
        # imutáveis do Python ou objetos internos do OpenSSL.
        pfx = senha = chave = certificado = cadeia = envelope = None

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
