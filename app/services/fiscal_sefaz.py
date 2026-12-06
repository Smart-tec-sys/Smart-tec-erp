"""Mensagens SEFAZ desacopladas; transporte permanece bloqueado nesta etapa."""
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from lxml import etree

from app.services.fiscal_crypto import DS_NS, NFE_NS, InfraFiscalIndisponivel, ler_xml


@dataclass(frozen=True)
class DestinoSefaz:
    uf: str
    ambiente: Literal["HOMOLOGACAO", "PRODUCAO"]
    autorizacao_url: str
    consulta_url: str
    versao: str = "4.00"

    def __post_init__(self):
        for url in (self.autorizacao_url, self.consulta_url):
            parsed = urlparse(url)
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or
                    not parsed.hostname.endswith((".gov.br", ".rs.gov.br"))):
                raise ValueError("Endpoint SEFAZ exige HTTPS em domínio governamental revisado.")
        if self.ambiente not in {"HOMOLOGACAO", "PRODUCAO"} or self.versao != "4.00":
            raise ValueError("Ambiente/versão SEFAZ não suportado.")


def preparar_lote(xml_assinado: bytes, id_lote: str):
    if not id_lote.isdigit() or not 1 <= len(id_lote) <= 15:
        raise ValueError("Identificador de lote inválido.")
    nota = ler_xml(xml_assinado)
    if nota.tag != f"{{{NFE_NS}}}NFe" or len(nota.findall(f"{{{DS_NS}}}Signature")) != 1:
        raise ValueError("Lote exige NF-e assinada. Não implica autorização.")
    root = etree.Element(f"{{{NFE_NS}}}enviNFe", nsmap={None: NFE_NS}, versao="4.00")
    etree.SubElement(root, f"{{{NFE_NS}}}idLote").text = id_lote
    etree.SubElement(root, f"{{{NFE_NS}}}indSinc").text = "1"
    root.append(nota)
    return etree.tostring(root, encoding="utf-8", xml_declaration=True)


def consultar_protocolo_xml(chave: str, ambiente: Literal["HOMOLOGACAO", "PRODUCAO"]):
    if len(chave) != 44 or not chave.isdigit() or ambiente not in {"HOMOLOGACAO", "PRODUCAO"}:
        raise ValueError("Chave/ambiente de consulta inválidos.")
    root = etree.Element(f"{{{NFE_NS}}}consSitNFe", nsmap={None: NFE_NS}, versao="4.00")
    for campo, valor in [("tpAmb", "2" if ambiente == "HOMOLOGACAO" else "1"),
                         ("xServ", "CONSULTAR"), ("chNFe", chave)]:
        etree.SubElement(root, f"{{{NFE_NS}}}{campo}").text = valor
    return etree.tostring(root, encoding="utf-8", xml_declaration=True)


class TransporteSefazBloqueado:
    def transmitir(self, *args, **kwargs):
        raise InfraFiscalIndisponivel("Transporte SEFAZ bloqueado: nenhum documento foi transmitido.")

    def consultar(self, *args, **kwargs):
        raise InfraFiscalIndisponivel("Consulta externa SEFAZ indisponível nesta etapa.")
