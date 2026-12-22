"""DANFE a partir do XML autorizado persistido, com ambiente conferido."""
from brazilfiscalreport.danfe import Danfe
from lxml import etree

from app.models.fiscal import EmissaoFiscalDB
from app.services import fiscal_documentos, fiscal_nfe_emissao
from app.services.fiscal_crypto import NFE_NS, ler_xml, validar_xsd


def gerar(db, tenant, documento_id):
    row = fiscal_documentos.documento(db, tenant, documento_id)
    fiscal_nfe_emissao._exigir_tabela(db)
    from app.services.fiscal_nfe_eventos import _historico
    if row.status == "CANCELADO" or any(e["tipo"] == "CANCELAMENTO" and e["status"] == "INCONCLUSIVO"
                                        for e in _historico(db, row)):
        raise ValueError("DANFE indisponível: NF-e cancelada ou cancelamento em consulta.")
    emissao = db.query(EmissaoFiscalDB).filter_by(
        empresa_id=row.empresa_id, documento_id=row.id, status="AUTORIZADA",
    ).one_or_none()
    if emissao is None or not emissao.xml_autorizado or not emissao.protocolo:
        raise ValueError("Não há XML autorizado para gerar o DANFE.")
    ambientes = {"HOMOLOGACAO": "2", "PRODUCAO": "1"}
    tp_amb = ambientes.get(row.ambiente)
    if tp_amb is None or emissao.ambiente != row.ambiente:
        raise ValueError("Ambiente do DANFE diverge da emissão registrada.")
    xml = bytes(emissao.xml_autorizado)
    if validar_xsd(xml, processado=True) != row.schema_hash:
        raise ValueError("Schema mudou após a autorização; DANFE bloqueado.")
    root = ler_xml(xml)
    ns = {"n": NFE_NS}
    nota = root.find("n:NFe", ns)
    info = root.find("n:NFe/n:infNFe", ns)
    protocolo = root.find("n:protNFe/n:infProt", ns)
    if (nota is None or info is None or protocolo is None or not row.xml_assinado
            or etree.tostring(nota, method="c14n", exclusive=True)
            != etree.tostring(ler_xml(row.xml_assinado), method="c14n", exclusive=True)
            or info.get("Id") != "NFe" + row.chave
            or protocolo.findtext("n:chNFe", namespaces=ns) != row.chave
            or protocolo.findtext("n:nProt", namespaces=ns) != emissao.protocolo
            or protocolo.findtext("n:cStat", namespaces=ns) != "100"
            or info.findtext("n:ide/n:tpAmb", namespaces=ns) != tp_amb
            or protocolo.findtext("n:tpAmb", namespaces=ns) != tp_amb):
        raise ValueError("XML autorizado diverge da emissão registrada.")
    return bytes(Danfe(xml=xml.decode("utf-8")).output())
