"""XMLDSig de saída da DPS 1.02, sem prefixos (RN de recepção E1228).

Não altera o verificador da NF-e nem o perfil de assinatura do retorno.
A escolha de algoritmo continua limitada aos perfis de ensaio existentes.
"""
from lxml import etree
from signxml import XMLVerifier

from app.services.fiscal_nfse_xml import NS, DS


def validar_namespaces_dps(raiz):
    """Exige namespaces padrão e nenhum prefixo, inclusive não utilizado."""
    if raiz.tag != f"{{{NS}}}DPS":
        raise ValueError("Raiz DPS inválida.")
    for no in raiz.iter():
        if not isinstance(no.tag, str):
            raise ValueError("Conteúdo XML não permitido.")
        namespace = etree.QName(no).namespace
        if (namespace not in {NS, DS} or no.prefix is not None
                or no.nsmap != {None: namespace}
                or any(etree.QName(nome).namespace is not None for nome in no.attrib)):
            raise ValueError("Regra E1228: DPS com namespace/prefixo incompatível.")


class VerificadorDpsSemPrefixos(XMLVerifier):
    """C14N do SignedInfo em árvore isolada, preservando seu namespace padrão.

    SignXML 4.5.1/lxml pode introduzir xmlns="" espúrio ao canonicalizar o
    SignedInfo aninhado sob dois namespaces padrão. Serializar e reler somente
    esse nó conserva os nomes expandidos e o namespace no escopo. Não remove
    declarações por substituição textual nem desativa a verificação de digest.
    Uso exclusivo após validar_namespaces_dps e a estrutura da DPS de saída.
    """

    def _c14n(self, nodes, algorithm, inclusive_ns_prefixes=None):
        if isinstance(nodes, etree._Element) and nodes.tag == f"{{{DS}}}SignedInfo":
            nodes = etree.fromstring(
                etree.tostring(nodes, with_tail=False),
                parser=etree.XMLParser(
                    no_network=True, resolve_entities=False, load_dtd=False, huge_tree=False,
                ),
            )
        return super()._c14n(nodes, algorithm, inclusive_ns_prefixes)
