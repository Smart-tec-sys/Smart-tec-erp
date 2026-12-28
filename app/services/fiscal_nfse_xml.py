"""Esquemas oficiais 1.02 e comparação estrutural XML, sem rede ou banco."""
from hashlib import sha256
import json
from pathlib import Path

from lxml import etree

NS = "http://www.sped.fazenda.gov.br/nfse"
DS = "http://www.w3.org/2000/09/xmldsig#"
SCHEMAS = Path(__file__).resolve().parent / "schemas" / "nfse-v102-20261208"
COMUNS = frozenset({
    "tiposComplexos_v1.02.xsd", "tiposSimples_v1.02.xsd",
    "xmldsig-core-schema.xsd",
})
RAIZES = frozenset({"DPS_v1.02.xsd", "NFSe_v1.02.xsd"})
ARQUIVOS = COMUNS | RAIZES


def carregar_schema(principal, *, diretorio=SCHEMAS):
    """Verifica os hashes do XSD selecionado e suas dependências locais."""
    if principal not in RAIZES:
        raise ValueError("Esquema fiscal não permitido.")
    try:
        manifesto = json.loads((diretorio / "manifest.json").read_text(encoding="utf-8"))
        if manifesto["versao"] != "1.02" or set(manifesto["arquivos"]) != ARQUIVOS:
            raise ValueError()
        # O novo XSD NFSe não se torna dependência da validação da DPS.
        for nome in COMUNS | {principal}:
            if sha256((diretorio / nome).read_bytes()).hexdigest() != manifesto["arquivos"][nome]:
                raise ValueError()
        parser = etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
        return etree.XMLSchema(etree.parse(str(diretorio / principal), parser))
    except (OSError, ValueError, KeyError, TypeError, etree.XMLSyntaxError, etree.XMLSchemaParseError) as exc:
        documento = "DPS" if principal == "DPS_v1.02.xsd" else "NFS-e"
        raise RuntimeError(f"Pacote local de validação da {documento} indisponível ou alterado.") from exc


def conteudo(no):
    """Compara dados XML pelos nomes expandidos, não pelos prefixos/namespace herdado."""
    if not isinstance(no.tag, str):
        raise ValueError("Elemento XML não permitido.")
    return (no.tag, tuple(sorted(no.attrib.items())), no.text or "",
            tuple((conteudo(filho), filho.tail or "") for filho in no))
