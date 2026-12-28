"""Seleção explícita da NFS-e; independente da configuração/numeração de NF-e."""
import os


def atual():
    valor = os.getenv("SMARTTEC_NFSE_AMBIENTE", "HOMOLOGACAO")
    if valor not in ("HOMOLOGACAO", "PRODUCAO"):
        raise ValueError("Ambiente da NFS-e inválido. Configure HOMOLOGACAO ou PRODUCAO.")
    return valor


def tp_amb(ambiente=None):
    valor = atual() if ambiente is None else ambiente
    if valor not in ("HOMOLOGACAO", "PRODUCAO"):
        raise ValueError("Ambiente da DPS inválido.")
    return "1" if valor == "PRODUCAO" else "2"


def flag(sufixo):
    return f"SMARTTEC_NFSE_{atual()}_{sufixo}"


def controle_habilitado():
    esperado = "production" if atual() == "PRODUCAO" else "staging"
    return os.getenv("SMARTTEC_ENV") == esperado and os.getenv(flag("CONTROLE")) == "1"


def banco_producao_autorizado(db):
    # Identidade do bind efetivamente usado, nunca apenas DATABASE_URL/configuração.
    from app.services.fiscal_nfse_homolog_migracao import HOST, BANCO
    host = os.getenv("SMARTTEC_NFSE_PRODUCAO_DB_HOST", "")
    banco = os.getenv("SMARTTEC_NFSE_PRODUCAO_DB_NAME", "")
    bind = db.get_bind()
    url = getattr(bind, "url", None)
    if url is None:
        url = getattr(getattr(bind, "engine", None), "url", None)
    return bool(host and banco and host != HOST and banco != BANCO and url
                and url.get_backend_name() == "postgresql"
                and url.host == host and url.database == banco)
