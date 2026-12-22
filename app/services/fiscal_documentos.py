"""Ciclo local auditável. Nenhuma operação de rede/transmissão."""
import base64
import hashlib
import json
import os
import re
import unicodedata
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from sqlalchemy import inspect, update
from sqlalchemy.orm import object_session

from app.models.fiscal import (
    CertificadoFiscalDB, DocumentoFiscalDB, EmissaoFiscalDB, EstabelecimentoFiscalDB, EventoFiscalDB, NumeracaoFiscalDB,
)
from app.models.pedido import PedidoDB
from app.schemas.fiscal import ConfiguracaoFiscal
from app.services import fiscal_service
from app.services.fiscal_crypto import (
    AssinadorA1, CofreFiscal, InfraFiscalIndisponivel, NFE_NS, ler_xml, validar_xsd,
)
from app.services.fiscal_infra import (
    auditar, autorizar, contexto_certificado, estabelecimento, exigir_instalacao, hash_json,
)


def descricao_xml(texto):
    """Normaliza tipografia para xProd sem alterar o snapshot comercial."""
    if not isinstance(texto, str):
        raise ValueError("Descrição fiscal ausente.")
    descricao = unicodedata.normalize("NFC", texto).translate(str.maketrans({
        "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
        "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    }))
    descricao = re.sub(r"\s+", " ", descricao).strip()
    if not 1 <= len(descricao) <= 120 or not re.fullmatch(r"[!-ÿ](?:[ -ÿ]*[!-ÿ])?", descricao):
        raise ValueError("Descrição fiscal incompatível com o leiaute NF-e; revise o item da venda.")
    return descricao


def _valor_xml(texto):
    try:
        valor = Decimal(texto)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Valor numérico inválido no XML fiscal.") from exc
    if not valor.is_finite() or valor < 0:
        raise ValueError("Valor numérico inválido no XML fiscal.")
    return valor


def _desconto_fiscal_item(item):
    """Usa o desconto comercial apenas quando o rateado é ausente ou nulo."""
    desconto_fiscal = item.get("desconto_fiscal")
    return Decimal(item["desconto"] if desconto_fiscal is None else desconto_fiscal)


def configurar_numeracao(db, tenant, est_id, dados):
    est = estabelecimento(db, tenant, est_id, bloquear=True)
    if db.query(NumeracaoFiscalDB.id).filter_by(
        empresa_id=est.empresa_id, estabelecimento_id=est.id, modelo=dados.modelo,
        ambiente=dados.ambiente, serie=dados.serie,
    ).first():
        raise ValueError("Série já configurada. Alterar numeração exige procedimento fiscal específico.")
    row = NumeracaoFiscalDB(empresa_id=est.empresa_id, estabelecimento_id=est.id, **dados.model_dump())
    db.add(row)
    auditar(db, tenant, "SERIE_CONFIGURADA", {"estabelecimento_id": est.id, **dados.model_dump()})
    return {"configurada": True, "numero_reservado": None}


def preparar(db, tenant, dados):
    colunas_documento = {coluna["name"] for coluna in inspect(db.connection()).get_columns("fiscal_documentos")}
    if "reemitido_de_documento_id" not in colunas_documento:
        raise InfraFiscalIndisponivel("Migration de reemissão fiscal não instalada.")
    tabelas = set(inspect(db.connection()).get_table_names())
    if dados.reemitir_documento_id is not None and "fiscal_emissoes" not in tabelas:
        raise InfraFiscalIndisponivel("Migration de emissão fiscal não instalada; reemissão bloqueada.")
    est = estabelecimento(db, tenant, dados.estabelecimento_id, bloquear=True)
    cfg = ConfiguracaoFiscal.model_validate(est.configuracao)
    operacao = cfg.documentos.get(dados.tipo)
    if operacao is None or operacao.ambiente is None or operacao.serie is None or not operacao.serie.isdigit():
        raise ValueError("Configure ambiente e série numérica no estabelecimento.")
    serie = int(operacao.serie)
    if serie > 999:
        raise ValueError("Série fora do intervalo permitido.")
    modelo = "55" if dados.tipo == "NFE" else "65"
    requisicao = dados.model_dump(exclude={"idempotencia", "referencia_preparacao"})
    if requisicao.get("composicao_fiscal") is None:
        requisicao.pop("composicao_fiscal", None)
    elif not requisicao["composicao_fiscal"].get("ratear_desconto_venda", False):
        requisicao["composicao_fiscal"].pop("ratear_desconto_venda", None)
    if dados.referencia_preparacao is not None:
        requisicao["referencia_preparacao"] = dados.referencia_preparacao
    hash_req = hash_json(requisicao)
    anterior = db.query(DocumentoFiscalDB).filter_by(empresa_id=tenant.empresa_id,
                                                   idempotencia=dados.idempotencia).one_or_none()
    if anterior:
        if anterior.requisicao_hash != hash_req:
            raise ValueError("Chave de idempotência já utilizada para outra requisição.")
        if dados.referencia_preparacao:
            composicao_anterior = anterior.snapshot["venda"].get("composicao_fiscal")
            consulta_atual = fiscal_service.preparar_venda(
                db, dados.pedido_id, dados.tipo, tenant, estabelecimento_fiscal=est,
                destinatario_fiscal=dados.destinatario_fiscal,
                revisao_itens_servico=dados.revisao_itens_servico,
                composicao_fiscal=dados.composicao_fiscal,
                aprovacao_fiscal_usuario_id=(
                    (composicao_anterior.get("aprovacao") or {}).get("usuario_id")
                    if composicao_anterior else None
                ),
                documento_id_ignorar=anterior.id,
            )
            if consulta_atual.referencia_preparacao != dados.referencia_preparacao:
                raise ValueError("A preparação consultiva mudou. Atualize a análise antes de salvar o documento.")
        return resumo(anterior)
    pedido = db.query(PedidoDB).filter_by(
        id=dados.pedido_id, empresa_id=tenant.empresa_id,
    ).one_or_none()
    if pedido is None:
        raise LookupError("Venda não encontrada para a empresa ativa.")
    reemissao_origem = None
    if dados.reemitir_documento_id is not None:
        if not dados.fundamento_reemissao:
            raise ValueError("Reemissão exige fundamentação da correção realizada.")
        reemissao_origem = db.query(DocumentoFiscalDB).filter_by(
            id=dados.reemitir_documento_id, empresa_id=tenant.empresa_id,
        ).with_for_update().one_or_none()
        if (reemissao_origem is None or reemissao_origem.pedido_id != dados.pedido_id
                or reemissao_origem.estabelecimento_id != est.id
                or reemissao_origem.tipo != dados.tipo
                or reemissao_origem.ambiente != "HOMOLOGACAO"
                or reemissao_origem.status != "ASSINADO"):
            raise ValueError("Documento anterior não é compatível com esta reemissão.")
        emissao_anterior = db.query(EmissaoFiscalDB).filter_by(
            empresa_id=tenant.empresa_id, documento_id=reemissao_origem.id,
        ).one_or_none()
        if (emissao_anterior is None or emissao_anterior.status != "REJEITADA"
                or emissao_anterior.codigo_sefaz not in {"297", "391"}
                or emissao_anterior.protocolo or emissao_anterior.xml_autorizado):
            raise ValueError("Somente rejeição corrigível confirmada (297 ou 391) pode iniciar reemissão nesta etapa.")
        if emissao_anterior.codigo_sefaz == "391":
            evento = db.query(EventoFiscalDB.id).filter_by(
                empresa_id=tenant.empresa_id, documento_id=reemissao_origem.id,
                acao="REJEICAO_391_CONFIRMADA",
            ).first()
            if evento is None:
                raise ValueError("Rejeição 391 exige confirmação da consulta antes de reemitir.")
        if db.query(DocumentoFiscalDB.id).filter_by(
            empresa_id=tenant.empresa_id, reemitido_de_documento_id=reemissao_origem.id,
        ).first():
            raise ValueError("Já existe documento de reemissão para esta rejeição.")
        pendente_ou_autorizada = db.query(EmissaoFiscalDB.id).filter(
            EmissaoFiscalDB.empresa_id == tenant.empresa_id,
            EmissaoFiscalDB.pedido_id == dados.pedido_id,
            EmissaoFiscalDB.ambiente == "HOMOLOGACAO",
            EmissaoFiscalDB.status.in_(("INCONCLUSIVA", "AUTORIZADA")),
        ).first()
        if pendente_ou_autorizada:
            raise ValueError("Há emissão inconclusiva ou autorizada para a venda; consulte antes de reemitir.")
    elif dados.fundamento_reemissao is not None:
        raise ValueError("Fundamento de reemissão exige documento anterior.")
    elif "fiscal_emissoes" in tabelas:
        rejeicao_anterior = db.query(EmissaoFiscalDB.id).filter(
            EmissaoFiscalDB.empresa_id == tenant.empresa_id,
            EmissaoFiscalDB.pedido_id == dados.pedido_id,
            EmissaoFiscalDB.ambiente == "HOMOLOGACAO",
            EmissaoFiscalDB.status == "REJEITADA",
        ).first()
        if rejeicao_anterior:
            raise ValueError("Venda rejeitada exige reemissão explícita vinculada ao documento anterior.")
    consulta = fiscal_service.preparar_venda(
        db, dados.pedido_id, dados.tipo, tenant, estabelecimento_fiscal=est,
        destinatario_fiscal=dados.destinatario_fiscal,
        revisao_itens_servico=dados.revisao_itens_servico,
        composicao_fiscal=dados.composicao_fiscal,
    ).model_dump(mode="json")
    if dados.referencia_preparacao and consulta["referencia_preparacao"] != dados.referencia_preparacao:
        raise ValueError("A preparação consultiva mudou. Atualize a análise antes de salvar o documento.")
    row = DocumentoFiscalDB(
        empresa_id=tenant.empresa_id, estabelecimento_id=est.id, pedido_id=dados.pedido_id,
        usuario_id=int(tenant.user_id), idempotencia=dados.idempotencia, requisicao_hash=hash_req,
        reemitido_de_documento_id=reemissao_origem.id if reemissao_origem else None,
        snapshot={"venda": consulta, "estabelecimento": {
            "cnpj": est.cnpj, "nome": est.nome, "configuracao": est.configuracao,
        }, "reemissao": ({
            "documento_anterior_id": reemissao_origem.id,
            "fundamento": dados.fundamento_reemissao,
        } if reemissao_origem else None)},
        tipo=dados.tipo, modelo=modelo, ambiente=operacao.ambiente, serie=serie, status="PREPARADO",
    )
    db.add(row)
    db.flush()
    auditar(db, tenant, "DOCUMENTO_PREPARADO", {
        "snapshot_hash": hash_json(row.snapshot),
        "reemitido_de_documento_id": row.reemitido_de_documento_id,
        "fundamento_reemissao": dados.fundamento_reemissao,
        "composicao_fiscal_hash": (
            hash_json(consulta["composicao_fiscal"]) if consulta.get("composicao_fiscal") else None
        ),
        "composicao_aprovada_por": (
            consulta["composicao_fiscal"]["aprovacao"]
            if consulta.get("composicao_fiscal") else None
        ),
        "total_fiscal_nfe": str(consulta["total_fiscal_nfe"])
        if consulta.get("total_fiscal_nfe") is not None else None,
    }, row.id)
    return resumo(row)


def documento(db, tenant, documento_id, bloquear=False):
    autorizar(db, tenant)
    exigir_instalacao(db)
    query = db.query(DocumentoFiscalDB).filter_by(id=documento_id, empresa_id=tenant.empresa_id)
    if bloquear:
        query = query.with_for_update()
    row = query.one_or_none()
    if row is None:
        raise LookupError("Documento fiscal não encontrado para a empresa ativa.")
    return row


def resumo(row):
    status = row.status
    db = object_session(row)
    if status == "ASSINADO" and db is not None and "fiscal_emissoes" in inspect(db.connection()).get_table_names():
        emissao = db.query(EmissaoFiscalDB).filter_by(empresa_id=row.empresa_id, documento_id=row.id).one_or_none()
        if emissao and emissao.status in ("AUTORIZADA", "REJEITADA"):
            status = "AUTORIZADO" if emissao.status == "AUTORIZADA" else "REJEITADO"
    return {"id": row.id, "empresa_id": row.empresa_id, "estabelecimento_id": row.estabelecimento_id,
            "pedido_id": row.pedido_id, "tipo": row.tipo,
            "referencia_preparacao": row.snapshot["venda"]["referencia_preparacao"],
            "reemitido_de_documento_id": row.reemitido_de_documento_id,
            "status": status, "numero": row.numero, "serie": row.serie,
            "ambiente": row.ambiente, "modelo": row.modelo, "autorizado": status == "AUTORIZADO",
            "persistido": True, "transmissao_disponivel": False,
            "pendencias": row.snapshot["venda"]["pendencias"] if row.status == "PREPARADO" else [],
            "pendencias_preparacao": row.snapshot["venda"]["pendencias"]}


def modo_aprovacao_documento():
    """Piloto opt-in: sem a flag, preserva a autorização por hash do servidor."""
    return os.getenv("SMARTTEC_FISCAL_PRODUCAO_APROVACAO_DOCUMENTO") == "1"


def _ultimo_evento_aprovacao(db, row, acao):
    if db is None:
        raise ValueError("Aprovação por documento exige contexto fiscal auditável.")
    evento = db.query(EventoFiscalDB).filter_by(
        empresa_id=row.empresa_id, documento_id=row.id, acao=acao,
    ).order_by(EventoFiscalDB.id.desc()).first()
    if evento is None or not isinstance(evento.detalhes, dict):
        raise ValueError("Aprovação fiscal por documento ainda não registrada.")
    return evento.detalhes


def _exigir_validacao_producao(tenant, row, xml, *, db=None):
    # Habilitacao explicita, restrita ao XML revisado e ao cofre da empresa.
    # Este controle nao habilita nenhuma operacao de rede SEFAZ.
    from app.tenant.context import TenantOrigin
    from app.services.fiscal_kms_lambda import lambda_configurado

    if (os.getenv("SMARTTEC_ENV") != "production"
            or os.getenv("SMARTTEC_AUTH_MODE") != "authenticated"
            or os.getenv("SMARTTEC_FISCAL_PRODUCAO_VALIDACAO") != "1"
            or tenant.origem is not TenantOrigin.AUTHENTICATION
            or row.tipo != "NFE" or row.empresa_id != tenant.empresa_id
            or os.getenv("SMARTTEC_FISCAL_A1_PRODUCAO_EMPRESA_ID") != str(row.empresa_id)
            or not lambda_configurado(row.empresa_id)):
        raise ValueError("Validação/assinatura em produção permanece bloqueada.")
    if modo_aprovacao_documento():
        # Antes da reserva, somente o último rascunho do servidor é válido.
        # Depois, a revisão persistida é a autorização.
        acao = ("RASCUNHO_PRODUCAO_GERADO" if row.status == "PREPARADO"
                else "XML_VALIDADO_NUMERO_RESERVADO")
        evento = _ultimo_evento_aprovacao(db, row, acao)
        if evento.get("modo_aprovacao") != "DOCUMENTO":
            raise ValueError("Aprovação fiscal por documento ainda não registrada.")
        aprovado = evento.get("xml_sha256", "")
    else:
        aprovado = os.getenv("SMARTTEC_FISCAL_PRODUCAO_XML_SHA256", "")
    if not xml or not isinstance(aprovado, str) or not re.fullmatch(r"[a-f0-9]{64}", aprovado) or hashlib.sha256(xml).hexdigest() != aprovado:
        raise ValueError("XML de produção não corresponde ao hash autorizado para revisão.")


def exigir_xml_assinado_producao(db, row):
    if modo_aprovacao_documento():
        evento = _ultimo_evento_aprovacao(db, row, "XML_ASSINADO")
        if (evento.get("modo_aprovacao") != "DOCUMENTO" or not row.xml
                or evento.get("xml_sha256") != hashlib.sha256(bytes(row.xml)).hexdigest()):
            raise ValueError("Assinatura fiscal não corresponde ao documento revisado.")
        aprovado = evento.get("xml_assinado_sha256", "")
    else:
        aprovado = os.getenv("SMARTTEC_FISCAL_PRODUCAO_XML_ASSINADO_SHA256", "")
    if not row.xml_assinado or hashlib.sha256(bytes(row.xml_assinado)).hexdigest() != aprovado:
        raise ValueError("XML assinado de produção não autorizado para envio.")


def _exigir_cofre_producao(db, row, est):
    if db.query(CertificadoFiscalDB.id).filter_by(
            empresa_id=row.empresa_id, estabelecimento_id=est.id).first():
        raise ValueError("Produção exige certificado do cofre KMS da empresa, sem cofre legado.")


def validar(db, tenant, documento_id, revisao):
    xml = revisao.xml.encode("utf-8")
    row = documento(db, tenant, documento_id, bloquear=True)
    if row.status != "PREPARADO":
        raise ValueError("Somente documento preparado pode receber XML para validação.")
    if row.ambiente == "PRODUCAO":
        _exigir_validacao_producao(tenant, row, xml, db=db)
    if row.tipo != "NFE":
        raise InfraFiscalIndisponivel("Validação/assinatura NFC-e e NFS-e dependem de adaptadores próprios.")
    est = estabelecimento(db, tenant, row.estabelecimento_id, bloquear=True)
    if row.ambiente == "PRODUCAO":
        _exigir_cofre_producao(db, row, est)
        # Serializa reservas da mesma venda; documentos assinados/reservados
        # de producao exigem tratamento explicito antes de nova tentativa.
        db.query(PedidoDB).filter_by(id=row.pedido_id, empresa_id=row.empresa_id).with_for_update().one()
        if db.query(DocumentoFiscalDB.id).filter(
                DocumentoFiscalDB.empresa_id == row.empresa_id,
                DocumentoFiscalDB.pedido_id == row.pedido_id,
                DocumentoFiscalDB.ambiente == "PRODUCAO",
                DocumentoFiscalDB.id != row.id,
                DocumentoFiscalDB.numero.is_not(None)).first():
            raise ValueError("Venda já possui numeração fiscal de produção reservada.")
    atual = fiscal_service.preparar_venda_do_snapshot(db, row, tenant, est).model_dump(mode="json")
    if (not fiscal_service.preparacao_equivale_ao_snapshot(atual, row.snapshot["venda"])
            or est.configuracao != row.snapshot["estabelecimento"]["configuracao"]):
        raise ValueError("Venda ou configuração mudou. Prepare novo documento com outra chave idempotente.")
    # Apenas pendências expressamente cobertas pela revisão estruturada e pelo
    # XML validado podem avançar; cadastro incompleto continua bloqueado.
    cobertas = {"TRIBUTACAO_ITEM_PENDENTE", "REVISAO_FISCAL_COMPLETA", "INTEGRACAO_INDISPONIVEL",
                "CREDENCIAL_NAO_CONFIGURADA", "PRODUCAO_BLOQUEADA"}
    if any(p["codigo"] not in cobertas for p in atual["pendencias"]) or atual["itens_fora_escopo"]:
        raise ValueError("Preparação possui pendências fiscais. XML e confirmação não substituem sua resolução.")
    if hashlib.sha256(xml).hexdigest() != revisao.xml_sha256_conferido:
        raise ValueError("Revisão não corresponde ao hash do XML enviado.")
    from app.services.fiscal_infra import status_certificado
    if status_certificado(db, tenant, est.id)["situacao"] != "VALIDO":
        raise ValueError("Validação exige certificado válido do estabelecimento.")
    schema_hash = validar_xsd(xml)
    root = ler_xml(xml)
    if root.tag != f"{{{NFE_NS}}}NFe" or root.findall(".//{http://www.w3.org/2000/09/xmldsig#}Signature"):
        raise ValueError("Esperado XML NFe sem assinatura.")
    infos = root.findall(f"{{{NFE_NS}}}infNFe")
    if len(infos) != 1:
        raise ValueError("XML deve conter um único infNFe.")
    info = infos[0]
    if info.get("versao") != "4.00" or len(root.xpath("//*[@Id or @ID or @id]")) != 1:
        raise ValueError("Versão/identificadores do XML incompatíveis.")
    ns = {"n": NFE_NS}

    def texto(path):
        linhas = info.xpath(path, namespaces=ns)
        if len(linhas) != 1 or not linhas[0].text:
            raise ValueError("Campo fiscal obrigatório ausente ou ambíguo.")
        return linhas[0].text

    numero_texto = texto("n:ide/n:nNF")
    if not re.fullmatch(r"[1-9][0-9]{0,8}", numero_texto):
        raise ValueError("Número de NF-e inválido.")
    numero = int(numero_texto)
    ambiente = "2" if row.ambiente == "HOMOLOGACAO" else "1"
    if (texto("n:emit/n:CNPJ") != est.cnpj or texto("n:ide/n:mod") != row.modelo or
            texto("n:ide/n:serie") != str(row.serie) or texto("n:ide/n:tpAmb") != ambiente):
        raise ValueError("XML incompatível com emitente, modelo, série ou ambiente.")
    ident = info.get("Id", "")
    if not re.fullmatch(r"NFe[0-9]{44}", ident):
        raise ValueError("Chave de acesso inválida.")
    chave = ident[3:]
    pesos = [2 + i % 8 for i in range(43)]
    resto = sum(int(d) * p for d, p in zip(reversed(chave[:43]), pesos)) % 11
    dv = 0 if resto in (0, 1) else 11 - resto
    if (chave[6:20] != est.cnpj or chave[20:22] != row.modelo or
            chave[22:25] != f"{row.serie:03d}" or chave[25:34] != f"{numero:09d}" or int(chave[-1]) != dv):
        raise ValueError("Chave não corresponde ao documento ou tem dígito verificador inválido.")
    emissao = datetime.fromisoformat(texto("n:ide/n:dhEmi"))
    if (emissao.tzinfo is None or emissao.strftime("%y%m") != chave[2:6] or
            texto("n:ide/n:cUF") != chave[:2] or texto("n:ide/n:tpEmis") != chave[34] or
            texto("n:ide/n:cNF") != chave[35:43] or texto("n:ide/n:cDV") != chave[-1]):
        raise ValueError("Campos de emissão divergem da chave de acesso.")
    total_esperado = Decimal(atual.get("total_fiscal_nfe") or atual["total_comercial_venda"])
    if _valor_xml(texto("n:total/n:ICMSTot/n:vNF")) != total_esperado:
        raise ValueError("Total fiscal diverge da composição aprovada.")
    destinatario_atual = fiscal_service.destinatario_para_emissao(
        db, row.empresa_id, row.pedido_id, atual,
    )
    if destinatario_atual is None:
        raise ValueError("Destinatário fiscal exige definição explícita.")
    destinatario = info.xpath("n:dest/n:CNPJ|n:dest/n:CPF", namespaces=ns)
    if (len(destinatario) != 1 or
            destinatario[0].text != re.sub(r"\D", "", destinatario_atual.get("documento") or "")):
        raise ValueError("XML diverge do destinatário fiscal da venda.")
    detalhes = info.findall(f"{{{NFE_NS}}}det")
    if len(detalhes) != len(atual["itens"]):
        raise ValueError("Itens fiscais divergem da preparação.")
    tributos = {t.item_id: t for t in revisao.tributacao_itens}
    if len(tributos) != len(revisao.tributacao_itens) or set(tributos) != {i["item_id"] for i in atual["itens"]}:
        raise ValueError("Revisão tributária deve identificar todos os itens sem duplicações.")
    for posicao, (det, item) in enumerate(zip(detalhes, atual["itens"]), 1):
        if det.get("nItem") != str(posicao) or not item["ncm_aprovacao_id"]:
            raise ValueError("Itens devem estar ordenados e possuir NCM aprovado.")
        produto_xml = det.find(f"{{{NFE_NS}}}prod")
        if produto_xml is None:
            raise ValueError("Produto fiscal ausente.")
        unidade_comercial = item.get("unidade_fiscal") or item["unidade"]
        for campo, esperado in [("xProd", descricao_xml(item["descricao"])), ("uCom", unidade_comercial), ("NCM", item["ncm"])]:
            if produto_xml.findtext(f"{{{NFE_NS}}}{campo}") != esperado:
                raise ValueError("Descrição/unidade/NCM fiscal divergem da preparação.")
        tributo = tributos[item["item_id"]]
        icms = det.xpath("n:imposto/n:ICMS/*", namespaces=ns)
        if (len(icms) != 1 or produto_xml.findtext(f"{{{NFE_NS}}}CFOP") != tributo.cfop or
                icms[0].findtext(f"{{{NFE_NS}}}orig") != tributo.origem or
                icms[0].findtext(f"{{{NFE_NS}}}{'CSOSN' if len(tributo.cst_csosn) == 3 else 'CST'}") != tributo.cst_csosn):
            raise ValueError("Tributação do XML diverge da revisão aprovada.")
        preco_esperado = item.get("preco_unitario_fiscal") or item["preco_unitario"]
        quantidade_comercial = item.get("quantidade_fiscal")
        if quantidade_comercial is None:
            if item.get("unidade_fiscal") == "M2":
                raise ValueError("Área fiscal M2 ausente no item da venda.")
            quantidade_comercial = item["quantidade"]
        for campo, esperado in [("qCom", quantidade_comercial), ("vUnCom", preco_esperado)]:
            valor = produto_xml.findtext(f"{{{NFE_NS}}}{campo}")
            if valor is None or _valor_xml(valor) != Decimal(esperado):
                raise ValueError("Quantidade/preço fiscal divergem da venda.")
        desconto_xml = produto_xml.findtext(f"{{{NFE_NS}}}vDesc")
        # vDesc é opcional no leiaute; ausência representa desconto zero.
        desconto = _valor_xml(desconto_xml) if desconto_xml is not None else Decimal(0)
        if desconto != _desconto_fiscal_item(item):
            raise ValueError("Desconto fiscal diverge da venda.")
        bruto_xml = produto_xml.findtext(f"{{{NFE_NS}}}vProd")
        bruto_calculado = (Decimal(quantidade_comercial) * Decimal(preco_esperado)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP,
        )
        bruto = Decimal(item.get("valor_bruto_fiscal") or bruto_calculado)
        subtotal_esperado = Decimal(item.get("subtotal_fiscal") or item["subtotal_comercial"])
        if (bruto_xml is None or _valor_xml(bruto_xml) != bruto or bruto_calculado != bruto
                or bruto - desconto != subtotal_esperado):
            raise ValueError("Valor bruto/líquido do item diverge da venda.")
        q_tributavel = produto_xml.findtext(f"{{{NFE_NS}}}qTrib")
        v_un_tributavel = produto_xml.findtext(f"{{{NFE_NS}}}vUnTrib")
        if (
            not produto_xml.findtext(f"{{{NFE_NS}}}uTrib")
            or q_tributavel is None or v_un_tributavel is None
            or Decimal(q_tributavel) <= 0
            or (Decimal(q_tributavel) * Decimal(v_un_tributavel)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP,
            ) != bruto
        ):
            raise ValueError("Quantidade/preço tributáveis não conciliam com o valor bruto fiscal.")
        if produto_xml.findtext(f"{{{NFE_NS}}}uTrib") == "M2":
            area = item.get("area")
            if area is None or Decimal(q_tributavel) != Decimal(area) or Decimal(area) <= 0:
                raise ValueError("Quantidade tributável M2 diverge da área salva no item da venda.")
    contador = db.query(NumeracaoFiscalDB).filter_by(
        empresa_id=row.empresa_id, estabelecimento_id=est.id, modelo=row.modelo,
        serie=row.serie, ambiente=row.ambiente,
    ).one_or_none()
    if contador is None:
        raise ValueError("Série/numeração não configurada.")
    reservado = db.execute(update(NumeracaoFiscalDB).where(
        NumeracaoFiscalDB.id == contador.id, NumeracaoFiscalDB.proximo_numero == numero,
        NumeracaoFiscalDB.proximo_numero <= 999999999,
    ).values(proximo_numero=NumeracaoFiscalDB.proximo_numero + 1).returning(NumeracaoFiscalDB.id)).scalar_one_or_none()
    if reservado is None:
        raise ValueError("Número indisponível. Não reutilize número já reservado.")
    row.numero, row.chave, row.xml, row.schema_hash, row.status = numero, chave, xml, schema_hash, "VALIDADO"
    auditar(db, tenant, "XML_VALIDADO_NUMERO_RESERVADO", {
        "numero": numero, "schema_hash": schema_hash,
        "xml_sha256": hashlib.sha256(xml).hexdigest(),
        "modo_aprovacao": "DOCUMENTO" if row.ambiente == "PRODUCAO" and modo_aprovacao_documento() else "LEGADO",
        "revisao": revisao.model_dump(mode="json", exclude={"xml"}),
    }, row.id)
    db.flush()
    return resumo(row)


def assinar(db, tenant, documento_id):
    row = documento(db, tenant, documento_id, bloquear=True)
    if row.status != "VALIDADO":
        raise ValueError("Assinatura exige documento validado e numerado.")
    if row.ambiente == "PRODUCAO":
        _exigir_validacao_producao(tenant, row, bytes(row.xml) if row.xml else None, db=db)
    est = estabelecimento(db, tenant, row.estabelecimento_id, bloquear=True)
    if est.configuracao != row.snapshot["estabelecimento"]["configuracao"]:
        raise ValueError("Configuração alterada depois da validação.")
    if row.ambiente == "PRODUCAO":
        _exigir_cofre_producao(db, row, est)
        atual = fiscal_service.preparar_venda_do_snapshot(db, row, tenant, est).model_dump(mode="json")
        if not fiscal_service.preparacao_equivale_ao_snapshot(atual, row.snapshot["venda"]):
            raise ValueError("Venda alterada depois da validação.")
    cert = db.query(CertificadoFiscalDB).filter_by(empresa_id=row.empresa_id,
                                                  estabelecimento_id=est.id).one_or_none()
    if cert is None:
        from app.services.fiscal_infra import abrir_certificado_kms_empresa
        pacote = abrir_certificado_kms_empresa(db, tenant, est)
        if pacote is None:
            raise ValueError("Certificado A1 ausente.")
        pfx, senha = pacote
        assinador = AssinadorA1(pfx, senha, est.cnpj)
        from cryptography.hazmat.primitives import hashes
        fingerprint = assinador.certificado.fingerprint(hashes.SHA256()).hex()
    else:
        pacote = json.loads(CofreFiscal().abrir(cert.envelope, contexto_certificado(est)))
        assinador = AssinadorA1(base64.b64decode(pacote["pfx"], validate=True), pacote["senha"], est.cnpj)
        fingerprint = cert.fingerprint
    if validar_xsd(row.xml) != row.schema_hash:
        raise ValueError("Pacote XSD mudou após a validação. Revisão necessária.")
    xml = assinador.assinar(row.xml, "NFe" + row.chave)
    validar_xsd(xml, assinado=True)
    row.xml_assinado, row.certificado_fingerprint, row.status = xml, fingerprint, "ASSINADO"
    auditar(db, tenant, "XML_ASSINADO", {
        "fingerprint": fingerprint,
        "xml_sha256": hashlib.sha256(bytes(row.xml)).hexdigest(),
        "xml_assinado_sha256": hashlib.sha256(xml).hexdigest(),
        "modo_aprovacao": "DOCUMENTO" if row.ambiente == "PRODUCAO" and modo_aprovacao_documento() else "LEGADO",
    }, row.id)
    return resumo(row)


def historico(db, tenant, documento_id):
    documento(db, tenant, documento_id)
    rows = db.query(EventoFiscalDB).filter_by(empresa_id=tenant.empresa_id,
                                            documento_id=documento_id).order_by(EventoFiscalDB.id).all()
    return [{"acao": r.acao, "usuario_id": r.usuario_id, "criado_em": r.criado_em, "detalhes": {k: v for k, v in r.detalhes.items() if not k.endswith("_b64")}} for r in rows]
