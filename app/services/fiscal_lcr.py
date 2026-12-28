"""Atualizacao segura das LCRs ICP-Brasil para a cadeia SAFEWEB."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from threading import RLock
from urllib.request import (
    build_opener, HTTPRedirectHandler, Request
)

from cryptography import x509
from cryptography.hazmat.primitives import hashes

PASTA = Path(__file__).resolve().parent / "certs"

FONTES = {
    "Autoridade Certificadora SERPRO v4": (
        "https://repositorio.serpro.gov.br/lcr/acserprov4.crl",
        "https://certificados2.serpro.gov.br/lcr/acserprov4.crl",
    ),
    "Autoridade Certificadora do SERPRO Final SSL": (
        "https://repositorio.serpro.gov.br/lcr/acserproacfssl.crl",
        "https://certificados2.serpro.gov.br/lcr/acserproacfssl.crl",
    ),
    "Autoridade Certificadora Raiz Brasileira v5": (
        "http://acraiz.icpbrasil.gov.br/LCRacraizv5.crl",
    ),
    "AC Secretaria da Receita Federal do Brasil v4": (
        "http://www.receita.fazenda.gov.br/acrfb/acrfbv4.crl",
    ),
    "AC SAFEWEB RFB v5": (
        "http://repositorio.acsafeweb.com.br/ac-safewebrfb/lcr-ac-safewebrfbv5.crl",
        "http://repositorio2.acsafeweb.com.br/ac-safewebrfb/lcr-ac-safewebrfbv5.crl",
    ),
}

CACHE = {}
LOCK = RLock()
LIMITE = 10 * 1024 * 1024
ANTECEDENCIA = timedelta(hours=1)


class SemRedirecionamento(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def autoridades():
    raiz = x509.load_pem_x509_certificate(
        (PASTA / "icp-brasil-v5.pem").read_bytes()
    )
    esperado = "caa53fc6091c6951887c976e378f6ef89aa6377c55d97b6475422b71ed7e9b17"

    if raiz.fingerprint(hashes.SHA256()).hex() != esperado:
        raise ValueError("Raiz ICP-Brasil divergente.")

    raiz.verify_directly_issued_by(raiz)

    intermediarias = x509.load_pem_x509_certificates(
        (PASTA / "safeweb-rfb-v5-intermediarias.pem").read_bytes()
    )

    certificados = [raiz, *intermediarias]
    agora = datetime.now(timezone.utc)

    for cert in certificados:
        emissor = next(
            c for c in certificados if c.subject == cert.issuer
        )
        cert.verify_directly_issued_by(emissor)

        if not cert.not_valid_before_utc <= agora < cert.not_valid_after_utc:
            raise ValueError("Autoridade fora da vigencia.")

    return raiz, intermediarias


def validar_lcr(crl, emissor, agora):
    return (
        crl.issuer == emissor.subject
        and crl.is_signature_valid(emissor.public_key())
        and crl.next_update_utc is not None
        and crl.last_update_utc <= agora < crl.next_update_utc
    )


def obter_lcr(emissor, *, timeout=15, https_raiz=False):
    nome = emissor.subject.get_attributes_for_oid(
        x509.NameOID.COMMON_NAME
    )[0].value

    if nome not in FONTES:
        raise ValueError("Autoridade sem fonte LCR autorizada.")

    with LOCK:
        agora = datetime.now(timezone.utc)
        anterior = CACHE.get(nome)

        if (
            anterior is not None
            and validar_lcr(anterior, emissor, agora)
            and anterior.next_update_utc > agora + ANTECEDENCIA
        ):
            return anterior

        opener = build_opener(SemRedirecionamento())

        fontes = FONTES[nome]
        if https_raiz and nome == "Autoridade Certificadora Raiz Brasileira v5":
            fontes = ("https://acraiz.icpbrasil.gov.br/LCRacraizv5.crl", *fontes)

        for url in fontes:
            try:
                req = Request(url, headers={
                    "User-Agent": "SmartTec-Fiscal/1.0"
                })

                with opener.open(req, timeout=timeout) as resposta:
                    dados = resposta.read(LIMITE + 1)

                if len(dados) > LIMITE:
                    raise ValueError("LCR acima do limite.")

                if dados.startswith(b"-----BEGIN"):
                    crl = x509.load_pem_x509_crl(dados)
                else:
                    crl = x509.load_der_x509_crl(dados)

                if not validar_lcr(
                    crl, emissor, datetime.now(timezone.utc)
                ):
                    raise ValueError("LCR invalida.")

                if anterior is not None:
                    if crl.last_update_utc < anterior.last_update_utc:
                        raise ValueError("LCR anterior a armazenada.")

                CACHE[nome] = crl
                return crl

            except (OSError, ValueError):
                continue

        if anterior is not None and validar_lcr(
            anterior, emissor, datetime.now(timezone.utc)
        ):
            return anterior

        arquivos_contingencia = {
            "Autoridade Certificadora Raiz Brasileira v5": "raiz-v5.crl",
            "AC Secretaria da Receita Federal do Brasil v4": "receita-v4.crl",
        }

        arquivo = arquivos_contingencia.get(nome)

        if arquivo:
            try:
                dados = (PASTA / arquivo).read_bytes()

                if len(dados) > LIMITE:
                    raise ValueError("LCR local acima do limite.")

                if dados.startswith(b"-----BEGIN"):
                    crl = x509.load_pem_x509_crl(dados)
                else:
                    crl = x509.load_der_x509_crl(dados)

                if not validar_lcr(
                    crl, emissor, datetime.now(timezone.utc)
                ):
                    raise ValueError("LCR local invalida ou vencida.")

                if anterior is not None:
                    if crl.last_update_utc < anterior.last_update_utc:
                        raise ValueError("LCR local anterior ao cache.")

                CACHE[nome] = crl

                print("LCR_CONTINGENCIA_VALIDADA:", nome, flush=True)

                return crl

            except (OSError, ValueError) as exc:
                print(
                    "LCR_CONTINGENCIA_FALHA:",
                    nome, type(exc).__name__, flush=True
                )

        raise ValueError("LCR vigente indisponivel: " + nome)


def preparar_cadeia_safeweb():
    raiz, intermediarias = autoridades()
    listas = [
        obter_lcr(cert)
        for cert in [raiz, *intermediarias]
    ]
    return raiz, intermediarias, listas