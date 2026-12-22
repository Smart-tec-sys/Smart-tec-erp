"""Eventos NF-e SP, exclusivamente em homologação e com histórico durável.

A autorização original e a venda não são modificadas. Um retorno incerto
bloqueia novos eventos até reconciliação; não retransmitir automaticamente.
"""
import base64
import os
import re
import ssl
from datetime import datetime
from http.client import HTTPSConnection, HTTPException
from zoneinfo import ZoneInfo

from lxml import etree

from app.models.fiscal import EmissaoFiscalDB, EventoFiscalDB
from app.services import fiscal_documentos, fiscal_nfe_emissao
from app.services.fiscal_crypto import (
    AssinadorA1, InfraFiscalIndisponivel, NFE_NS, ler_xml, validar_xsd,
)
from app.services.fiscal_infra import abrir_certificado_kms_empresa, auditar, estabelecimento
from app.services.fiscal_sefaz_status_sp import _contexto_tls
from app.services.fiscal_nfe_autorizacao_sp import RetornoAutorizacaoInconclusivo

_N = "{" + NFE_NS + "}"
_SOAP = "http://www.w3.org/2003/05/soap-envelope"
_WSDL = NFE_NS + "/wsdl/NFeRecepcaoEvento4"
_HOST = "homologacao.nfe.fazenda.sp.gov.br"
_PATH = "/ws/nferecepcaoevento4.asmx"
_INICIO = "NFE_EVENTO_HOMOLOGACAO_INICIADO"
_RETORNO = "NFE_EVENTO_HOMOLOGACAO_RETORNO"
_TIPOS = {"CANCELAMENTO": "110111", "CCE": "110110"}
# Literal fiscal obrigatório, conforme NT 2011/003 (não é texto do usuário).
_CONDICOES = (
    "A Carta de Correção é disciplinada pelo § 1º-A do art. 7º do Convênio S/N, "
    "de 15 de dezembro de 1970 e pode ser utilizada para regularização de erro ocorrido "
    "na emissão de documento fiscal, desde que o erro não esteja relacionado com: "
    "I - as variáveis que determinam o valor do imposto tais como: base de cálculo, "
    "alíquota, diferença de preço, quantidade, valor da operação ou da prestação; "
    "II - a correção de dados cadastrais que implique mudança do remetente ou do destinatário; "
    "III - a data de emissão ou de saída."
)
# Somente rejeições inequívocas permitem nova tentativa com o mesmo número.
# Duplicidade, evento não vinculado, retorno desconhecido: reconciliação obrigatória.
_REJEICOES = {"501", "572", "574", "580", "594", "595", "596"}


def habilitado(tenant):
    return (os.getenv("SMARTTEC_ENV") == "staging"
            and os.getenv("SMARTTEC_FISCAL_HOMOLOGACAO_EVENTOS") == "1"
            and fiscal_nfe_emissao._disponivel(tenant)
            and bool(os.getenv("FISCAL_NFE_EVENTOS_SCHEMA_DIR"))
            and bool(re.fullmatch(r"[0-9a-f]{64}", os.getenv("FISCAL_NFE_EVENTOS_SCHEMA_MANIFEST_SHA256", ""))))


def _texto(tipo, texto):
    texto = texto.strip()
    if tipo not in _TIPOS or not 15 <= len(texto) <= (255 if tipo == "CANCELAMENTO" else 1000):
        raise ValueError("Informe o motivo (15 a 255 caracteres) ou a correção (15 a 1000).")
    if any(ord(c) < 32 for c in texto):
        raise ValueError("Informe o texto fiscal em uma única linha, sem caracteres de controle.")
    return texto


def _add(root, campo, valor):
    el = etree.SubElement(root, _N + campo)
    el.text = str(valor)
    return el


def montar_evento(tipo, texto, chave, cnpj, protocolo, sequencia, instante):
    texto = _texto(tipo, texto)
    if (not re.fullmatch(r"35[0-9]{42}", chave or "") or chave[6:20] != cnpj
            or chave[20:22] != "55" or not re.fullmatch(r"[0-9]{14}", cnpj)
            or not re.fullmatch(r"[0-9]{15}", protocolo or "")
            or not 1 <= sequencia <= (1 if tipo == "CANCELAMENTO" else 20)
            or instante.tzinfo is None):
        raise ValueError("Identificação fiscal inválida para o evento.")
    codigo = _TIPOS[tipo]
    ident = f"ID{codigo}{chave}{sequencia:02d}"
    evento = etree.Element(_N + "evento", nsmap={None: NFE_NS}, versao="1.00")
    info = etree.SubElement(evento, _N + "infEvento", Id=ident)
    for campo, valor in (
        ("cOrgao", "35"), ("tpAmb", "2"), ("CNPJ", cnpj), ("chNFe", chave),
        ("dhEvento", instante.astimezone(ZoneInfo("America/Sao_Paulo")).isoformat(timespec="seconds")),
        ("tpEvento", codigo), ("nSeqEvento", sequencia), ("verEvento", "1.00"),
    ):
        _add(info, campo, valor)
    detalhe = etree.SubElement(info, _N + "detEvento", versao="1.00")
    if tipo == "CANCELAMENTO":
        _add(detalhe, "descEvento", "Cancelamento")
        _add(detalhe, "nProt", protocolo)
        _add(detalhe, "xJust", texto)
    else:
        _add(detalhe, "descEvento", "Carta de Correcao")
        _add(detalhe, "xCorrecao", texto)
        _add(detalhe, "xCondUso", _CONDICOES)
    return etree.tostring(evento, encoding="utf-8"), ident


def _lote(assinado, lote):
    if not re.fullmatch(r"[1-9][0-9]{0,14}", str(lote)):
        raise ValueError("Lote fiscal inválido.")
    # Não serializar novamente o elemento assinado.
    dados = assinado.strip()
    if dados.startswith(b"<?xml"):
        dados = dados.partition(b"?>")[2].strip()
    return (f'<envEvento xmlns="{NFE_NS}" versao="1.00"><idLote>{lote}</idLote>'.encode()
            + dados + b"</envEvento>")


def interpretar_retorno(resposta, chave, tipo, sequencia, lote, assinado):
    """Só confirmar evento vinculado à chave, tipo, ambiente e sequência enviados."""
    try:
        if not 0 < len(resposta) <= 512 * 1024:
            raise ValueError()
        root = ler_xml(resposta)
        if root.tag == "{" + _SOAP + "}Envelope":
            body = root.findall("{" + _SOAP + "}Body")
            if len(body) != 1:
                raise ValueError()
            result = body[0].findall("{" + _WSDL + "}nfeResultMsg")
            if len(result) != 1 or len(result[0]) != 1:
                raise ValueError()
            root = result[0][0]
        if root.tag != _N + "retEnvEvento" or root.get("versao") != "1.00":
            raise ValueError()
        if (root.findtext(_N + "tpAmb") != "2" or root.findtext(_N + "cOrgao") != "35"
                or root.findtext(_N + "idLote") != str(lote) or root.findtext(_N + "cStat") != "128"):
            raise ValueError()
        retornos = root.findall(_N + "retEvento")
        if len(retornos) != 1:
            raise ValueError()
        infos = retornos[0].findall(_N + "infEvento")
        if len(infos) != 1:
            raise ValueError()
        info = infos[0]
        for campo, valor in (("tpAmb", "2"), ("cOrgao", "35"), ("chNFe", chave),
                            ("tpEvento", _TIPOS[tipo]), ("nSeqEvento", str(sequencia))):
            if info.findtext(_N + campo) != valor:
                raise ValueError()
        codigo = info.findtext(_N + "cStat", "")
        motivo = info.findtext(_N + "xMotivo", "").strip()
        protocolo = info.findtext(_N + "nProt")
        if not re.fullmatch(r"[0-9]{3}", codigo) or not 0 < len(motivo) <= 255:
            raise ValueError()
        confirmado = codigo == "135" or (tipo == "CANCELAMENTO" and codigo == "155")
        resultado = {"status": "INCONCLUSIVO", "codigo_sefaz": codigo, "motivo": motivo, "protocolo": None}
        if confirmado:
            if not re.fullmatch(r"[0-9]{15}", protocolo or ""):
                raise ValueError()
            resultado.update(status="REGISTRADO", protocolo=protocolo)
            # Mantém o evento enviado e seu retorno para obtenção do XML processado.
            raw = assinado.strip()
            if raw.startswith(b"<?xml"):
                raw = raw.partition(b"?>")[2].strip()
            proc = (f'<procEventoNFe xmlns="{NFE_NS}" versao="1.00">'.encode() + raw
                    + etree.tostring(retornos[0], encoding="utf-8", with_tail=False) + b"</procEventoNFe>")
            ler_xml(proc)
            resultado["xml_processado_b64"] = base64.b64encode(proc).decode("ascii")
        elif codigo in _REJEICOES and not protocolo:
            resultado["status"] = "REJEITADO"
        return resultado
    except (ValueError, etree.LxmlError) as exc:
        raise RetornoAutorizacaoInconclusivo("Retorno do evento inválido ou incompatível.") from exc


def _transmitir(lote_xml, contexto):
    if not contexto.check_hostname or contexto.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("Contexto TLS fiscal inválido.")
    corpo = (f'<Envelope xmlns="{_SOAP}"><Body><nfeDadosMsg xmlns="{_WSDL}">'.encode()
             + lote_xml + b"</nfeDadosMsg></Body></Envelope>")
    conexao = HTTPSConnection(_HOST, timeout=45, context=contexto)
    try:
        conexao.request("POST", _PATH, body=corpo, headers={
            "Content-Type": f'application/soap+xml; charset=utf-8; action="{_WSDL}/nfeRecepcaoEvento"',
        })
        resposta = conexao.getresponse()
        if resposta.status != 200:
            raise RetornoAutorizacaoInconclusivo("Falha HTTP ao registrar evento.")
        return resposta.read(512 * 1024 + 1)
    except (OSError, HTTPException) as exc:
        raise RetornoAutorizacaoInconclusivo("Comunicação fiscal inconclusiva.") from exc
    finally:
        conexao.close()


def _historico(db, row):
    registros = db.query(EventoFiscalDB).filter_by(empresa_id=row.empresa_id, documento_id=row.id).filter(
        EventoFiscalDB.acao.in_((_INICIO, _RETORNO))).order_by(EventoFiscalDB.id).all()
    eventos = {}
    for registro in registros:
        d = registro.detalhes
        if registro.acao == _INICIO:
            eventos[registro.id] = {
                "id": registro.id, "tipo": d["tipo"], "sequencia": d["sequencia"], "texto": d["texto"],
                "status": "INCONCLUSIVO", "codigo_sefaz": None, "motivo": None, "protocolo": None,
                "xml_disponivel": False,
            }
        elif d.get("inicio_id") in eventos:
            eventos[d["inicio_id"]].update({k: d.get(k) for k in ("status", "codigo_sefaz", "motivo", "protocolo")},
                                           xml_disponivel=bool(d.get("xml_processado_b64")))
    return list(eventos.values())


def _emissao(db, row):
    return db.query(EmissaoFiscalDB).filter_by(empresa_id=row.empresa_id, documento_id=row.id,
                    ambiente=row.ambiente, status="AUTORIZADA").one_or_none()


def _pode(row, emissao, eventos, tenant):
    return bool(habilitado(tenant) and row.ambiente == "HOMOLOGACAO" and row.tipo == "NFE" and row.modelo == "55"
                and row.status in {"ASSINADO", "AUTORIZADO"} and emissao and emissao.xml_autorizado
                and emissao.protocolo and not any(e["status"] == "INCONCLUSIVO" for e in eventos))


def consultar(db, tenant, documento_id):
    row = fiscal_documentos.documento(db, tenant, documento_id)
    fiscal_nfe_emissao._exigir_tabela(db)
    eventos = _historico(db, row)
    pode = _pode(row, _emissao(db, row), eventos, tenant)
    seq = 1 + max((e["sequencia"] for e in eventos if e["tipo"] == "CCE" and e["status"] == "REGISTRADO"), default=0)
    return {"empresa_id": row.empresa_id, "documento_id": row.id, "ambiente": row.ambiente,
            "cancelamento_habilitado": pode, "cce_habilitada": pode and seq <= 20, "eventos": eventos}


def _validar_original(row, emissao, est):
    original = bytes(emissao.xml_autorizado)
    if validar_xsd(original, processado=True) != row.schema_hash:
        raise ValueError("Schema da NF-e original divergente.")
    root = ler_xml(original)
    info = root.find(_N + "NFe/" + _N + "infNFe")
    prot = root.find(_N + "protNFe/" + _N + "infProt")
    if (root.tag != _N + "nfeProc" or info is None or prot is None
            or info.get("Id") != "NFe" + row.chave
            or info.findtext(_N + "emit/" + _N + "CNPJ") != est.cnpj
            or info.findtext(_N + "ide/" + _N + "tpAmb") != "2"
            or prot.findtext(_N + "tpAmb") != "2" or prot.findtext(_N + "cStat") != "100"
            or prot.findtext(_N + "chNFe") != row.chave or prot.findtext(_N + "nProt") != emissao.protocolo):
        raise ValueError("Autorização da NF-e original divergente.")


def registrar(db, tenant, documento_id, dados):
    row = fiscal_documentos.documento(db, tenant, documento_id, bloquear=True)
    fiscal_nfe_emissao._exigir_tabela(db)
    if row.ambiente != "HOMOLOGACAO" or not habilitado(tenant):
        raise InfraFiscalIndisponivel("Registro de eventos habilitado somente em homologação autorizada, com XSD oficial.")
    eventos = _historico(db, row)
    emissao = _emissao(db, row)
    if not _pode(row, emissao, eventos, tenant) or dados.chave != row.chave:
        raise ValueError("Nota não disponível para o evento. Consulte a situação antes de repetir.")
    texto = _texto(dados.tipo, dados.texto)
    sequencia = 1 if dados.tipo == "CANCELAMENTO" else 1 + max(
        (e["sequencia"] for e in eventos if e["tipo"] == "CCE" and e["status"] == "REGISTRADO"), default=0)
    est = estabelecimento(db, tenant, row.estabelecimento_id, bloquear=True)
    _validar_original(row, emissao, est)
    xml, ident = montar_evento(dados.tipo, texto, row.chave, est.cnpj, emissao.protocolo, sequencia,
                              datetime.now(ZoneInfo("America/Sao_Paulo")))
    pacote = abrir_certificado_kms_empresa(db, tenant, est)
    if pacote is None:
        raise ValueError("Certificado A1 da empresa ausente no cofre.")
    pfx, senha = pacote
    assinado = AssinadorA1(pfx, senha, est.cnpj).assinar_evento(xml, ident)
    contexto = _contexto_tls(pfx, senha.encode("utf-8"))
    inicio = EventoFiscalDB(empresa_id=row.empresa_id, documento_id=row.id, usuario_id=int(tenant.user_id),
        acao=_INICIO, detalhes={"tipo": dados.tipo, "sequencia": sequencia, "texto": texto,
                               "xml_enviado_b64": base64.b64encode(assinado).decode("ascii")})
    db.add(inicio)
    db.flush()
    lote_id, chave = inicio.id, row.chave
    lote = _lote(assinado, lote_id)
    validar_xsd(lote, evento=dados.tipo)
    db.commit()  # Marco durável antes da única tentativa. Nenhum reenvio automático.
    try:
        resposta = _transmitir(lote, contexto)
        resultado = interpretar_retorno(resposta, chave, dados.tipo, sequencia, lote_id, assinado)
    except RetornoAutorizacaoInconclusivo:
        return consultar(db, tenant, documento_id)
    row = fiscal_documentos.documento(db, tenant, documento_id, bloquear=True)
    auditar(db, tenant, _RETORNO, {"inicio_id": lote_id, **resultado,
            "xml_resposta_b64": base64.b64encode(resposta).decode("ascii")}, documento_id)
    if dados.tipo == "CANCELAMENTO" and resultado["status"] == "REGISTRADO":
        row.status = "CANCELADO"
    db.commit()
    return consultar(db, tenant, documento_id)


def xml_evento(db, tenant, documento_id, evento_id):
    row = fiscal_documentos.documento(db, tenant, documento_id)
    for ev in db.query(EventoFiscalDB).filter_by(empresa_id=row.empresa_id, documento_id=row.id, acao=_RETORNO):
        if ev.detalhes.get("inicio_id") == evento_id and ev.detalhes.get("status") == "REGISTRADO":
            return base64.b64decode(ev.detalhes["xml_processado_b64"], validate=True)
    raise LookupError("XML do evento registrado não encontrado.")
