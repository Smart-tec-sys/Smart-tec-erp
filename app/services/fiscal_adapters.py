"""Portas para integrações futuras; esta etapa não possui cliente externo."""
from typing import Protocol

from app.schemas.fiscal import TipoDocumentoFiscal


class IntegracaoFiscalIndisponivel(RuntimeError):
    pass


class AdaptadorFiscal(Protocol):
    def transmitir(self, empresa_id: int, documento_id: int, idempotencia: str) -> dict: ...

    def consultar(self, empresa_id: int, referencia: str) -> dict: ...

    def obter_documentos(self, empresa_id: int, referencia: str) -> dict: ...

    def consultar_eventos(self, empresa_id: int, referencia: str) -> list[dict]: ...


def obter_adaptador(tipo: TipoDocumentoFiscal, provedor: str | None) -> AdaptadorFiscal:
    raise IntegracaoFiscalIndisponivel(
        "Integração fiscal não implantada. Preparação não transmite nem autoriza documentos."
    )
