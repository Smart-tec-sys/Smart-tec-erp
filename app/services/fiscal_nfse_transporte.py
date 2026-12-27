"""Transporte de leitura Sefin Nacional (somente produção restrita).

Manual do Contribuinte v1.2: GET /dps/{id} e GET /nfse/{chaveAcesso}.
As duas bases são candidatas a verificar; não pressupõem contrato confirmado.
Nenhum POST, redirecionamento, proxy, log de payload ou autorização fiscal.
"""
from dataclasses import dataclass
import http.client
import json
import re
import ssl

HOST_SEFIN_TESTE = "sefin.producaorestrita.nfse.gov.br"
TIMEOUT_TLS = 10
BASES_TESTE = ("/SefinNacional", "/API/SefinNacional")
MAX_BODY = 512 * 1024
ID = re.compile(r"[0-9]{42}")
CHAVE = re.compile(r"[0-9]{9}[0-9A-Z]{14}[0-9]{22}[0-9A-Z]{4}[0-9]")
ERRO = re.compile(r"E[0-9]{3,5}")


@dataclass(frozen=True)
class RespostaLeitura:
    codigo_http: int | None
    dados: dict | None = None


def _json_unico(pares):
    resultado = {}
    for k, v in pares:
        if k in resultado:
            raise ValueError("Resposta JSON ambígua.")
        resultado[k] = v
    return resultado


def _get(contexto, base, recurso, valor):
    if (base not in BASES_TESTE or recurso not in ("dps", "nfse")
            or not isinstance(valor, str)
            or not (ID if recurso == "dps" else CHAVE).fullmatch(valor)):
        raise ValueError("Caminho de consulta inválido.")
    if not contexto.check_hostname or contexto.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("Contexto TLS sem verificação obrigatória.")
    sessao = http.client.HTTPSConnection(
        HOST_SEFIN_TESTE, 443, context=contexto, timeout=TIMEOUT_TLS,
    )
    codigo = None
    try:
        sessao.connect()
        tls = sessao.sock
        if tls is None or tls.version() not in ("TLSv1.2", "TLSv1.3") or not tls.getpeercert():
            return RespostaLeitura(None)
        sessao.request("GET", f"{base}/{recurso}/{valor}", headers={
            "Accept": "application/json", "Accept-Encoding": "identity", "Connection": "close",
        })
        with sessao.getresponse() as resposta:
            status = resposta.status
            if type(status) is not int or not 100 <= status <= 599:
                return RespostaLeitura(None)
            codigo = status
            if 300 <= codigo <= 399:
                return RespostaLeitura(codigo)
            tipo = (resposta.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
            codificacao = (resposta.getheader("Content-Encoding") or "identity").strip().lower()
            if codificacao != "identity" or (tipo != "application/json" and not tipo.endswith("+json")):
                return RespostaLeitura(codigo)
            corpo = resposta.read(MAX_BODY + 1)
            if not 0 < len(corpo) <= MAX_BODY:
                return RespostaLeitura(codigo)
            obj = json.loads(corpo.decode("utf-8"), object_pairs_hook=_json_unico)
            return RespostaLeitura(codigo, obj if isinstance(obj, dict) else None)
    except (OSError, http.client.HTTPException, ValueError, UnicodeError, RecursionError):
        return RespostaLeitura(codigo)
    finally:
        sessao.close()


def consultar_dps(contexto, base, identificador):
    """Recebe o identificador de 42 dígitos, sem o literal DPS do XML."""
    return _get(contexto, base, "dps", identificador)


def consultar_nfse(contexto, base, chave):
    """Preparação da futura conciliação por chave (sem qualquer emissão)."""
    return _get(contexto, base, "nfse", chave)


def resumo_sondagem(base, identificador, resposta):
    """Somente metadados seguros; nunca devolve IDs, chaves ou XML ao navegador."""
    if base not in BASES_TESTE or not ID.fullmatch(identificador):
        raise ValueError("Sondagem incompatível.")
    codigo, obj = resposta.codigo_http, resposta.dados
    estado = "SEM_RESPOSTA" if codigo is None else "HTTP_SEM_JSON"
    erros = []
    if obj is not None:
        estado = "JSON_RECEBIDO"
        ids = [obj[k] for k in ("idDps", "idDPS") if k in obj]
        identidade_compativel = all(v in (identificador, "DPS" + identificador) for v in ids)
        if type(obj.get("tipoAmbiente")) is int and obj["tipoAmbiente"] == 2 and identidade_compativel:
            # Aceitar somente códigos de erro fiscais, não descrições arbitrárias.
            candidatos = obj.get("erros", obj.get("erro"))
            if isinstance(candidatos, dict):
                candidatos = [candidatos]
            if isinstance(candidatos, list):
                erros = sorted({v for e in candidatos[:100] if isinstance(e, dict)
                                for v in [e.get("codigo", e.get("Codigo"))]
                                if isinstance(v, str) and ERRO.fullmatch(v)})[:8]
            chave = obj.get("chaveAcesso")
            if codigo == 200 and isinstance(chave, str) and CHAVE.fullmatch(chave) and not erros:
                estado = "POSSIVEL_NFSE"
            elif erros:
                estado = "ERRO_FISCAL"
    return dict(base=base, codigo_http=codigo, estado=estado, codigos_erro=erros)
