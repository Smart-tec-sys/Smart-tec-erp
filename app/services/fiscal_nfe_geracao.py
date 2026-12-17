"""Geração para revisão humana; não reserva número nem transmite."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import os
import re
import secrets

from lxml import etree

from app.models.fiscal import NumeracaoFiscalDB
from app.schemas.fiscal import ConfiguracaoFiscal
from app.services import fiscal_documentos, fiscal_service
from app.services.fiscal_crypto import DS_NS, NFE_NS, ler_xml, validar_xsd
from app.services.fiscal_infra import estabelecimento
from app.services.fiscal_nfe_preparacao import _valid_document

_NS = {"n": NFE_NS}
_CRT = {"SIMPLES_NACIONAL": "1", "SIMPLES_EXCESSO_SUBLIMITE": "2",
        "REGIME_NORMAL": "3", "MEI": "4"}
_COBERTAS = {"TRIBUTACAO_ITEM_PENDENTE", "REVISAO_FISCAL_COMPLETA", "INTEGRACAO_INDISPONIVEL",
             "CREDENCIAL_NAO_CONFIGURADA"}


def _tag(nome):
    return f"{{{NFE_NS}}}{nome}"


def _campo(pai, nome, valor):
    if valor is None or not str(valor).strip():
        raise ValueError(f"Campo obrigatório ausente: {nome}.")
    etree.SubElement(pai, _tag(nome)).text = str(valor)


def _fragmento(xml, nome):
    raiz = ler_xml(xml.encode("utf-8"))
    if (raiz.tag != _tag(nome) or raiz.findall(f".//{{{DS_NS}}}Signature")
            or raiz.xpath("//*[@Id or @ID or @id]")):
        raise ValueError(f"Grupo fiscal {nome} inválido.")
    return raiz


def _chave(cnpj, serie, numero, emissao, codigo):
    base = f"35{emissao:%y%m}{cnpj}55{serie:03d}{numero:09d}1{codigo}"
    resto = sum(int(digito) * (2 + i % 8) for i, digito in enumerate(reversed(base))) % 11
    return base + str(0 if resto in (0, 1) else 11 - resto)


def gerar_xml(db, tenant, documento_id, dados):
    row = fiscal_documentos.documento(db, tenant, documento_id, bloquear=fiscal_documentos.modo_aprovacao_documento())
    if row.status != "PREPARADO" or row.tipo != "NFE" or row.ambiente not in ("HOMOLOGACAO", "PRODUCAO"):
        raise ValueError("Geração exige NF-e preparada em ambiente reconhecido.")
    producao = row.ambiente == "PRODUCAO"
    if producao and os.getenv("SMARTTEC_FISCAL_PRODUCAO_RASCUNHO") != "1":
        raise ValueError("Rascunho de produção não habilitado.")
    tp_amb = "1" if producao else "2"
    est = estabelecimento(db, tenant, row.estabelecimento_id)
    cfg = ConfiguracaoFiscal.model_validate(est.configuracao)
    atual = fiscal_service.preparar_venda_do_snapshot(db, row, tenant, est).model_dump(mode="json")
    if (not fiscal_service.preparacao_equivale_ao_snapshot(atual, row.snapshot["venda"])
            or est.configuracao != row.snapshot["estabelecimento"]["configuracao"]):
        raise ValueError("Venda ou configuração mudou. Prepare novamente o documento.")
    operacao = cfg.documentos.get("NFE")
    if operacao is None or operacao.ambiente != row.ambiente or not operacao.serie or not operacao.serie.isdigit() or int(operacao.serie) != row.serie:
        raise ValueError("Ambiente ou série diverge da configuração fiscal.")
    cobertas = _COBERTAS | ({"PRODUCAO_BLOQUEADA"} if producao else set())
    if cfg.endereco.uf != "SP" or any(p["codigo"] not in cobertas for p in atual["pendencias"]) or atual["itens_fora_escopo"]:
        raise ValueError("Preparação possui pendências ou operação não suportada para geração.")
    destinatario = fiscal_service.destinatario_para_emissao(
        db, row.empresa_id, row.pedido_id, atual,
    )
    if destinatario is None:
        raise ValueError("Destinatário da venda exige definição fiscal explícita.")
    if (destinatario.get("origem") == "REVISAO_FISCAL_EXPLICITA" and
            (dados.codigo_municipio_destinatario != destinatario["codigo_municipio"]
             or dados.indicador_ie_destinatario != destinatario["indicador_ie"]
             or dados.ie_destinatario != destinatario["inscricao_estadual"])):
        raise ValueError("Dados do XML divergem do destinatário fiscal confirmado na preparação.")
    if dados.destino_operacao != ("1" if destinatario["estado"] == cfg.endereco.uf else "2"):
        raise ValueError("Destino da operação diverge das UFs cadastradas.")
    if (dados.indicador_ie_destinatario == "1") != bool(dados.ie_destinatario):
        raise ValueError("Informe IE somente para destinatário contribuinte.")
    if dados.presenca in ("2", "3", "4", "9") and dados.intermediador is None:
        raise ValueError("Informe o indicador de intermediador da operação.")
    tributacao = {item.item_id: item for item in dados.itens}
    if len(tributacao) != len(dados.itens) or set(tributacao) != {item["item_id"] for item in atual["itens"]}:
        raise ValueError("Revisão fiscal deve identificar todos os itens, sem duplicação.")
    contador = db.query(NumeracaoFiscalDB).filter_by(
        empresa_id=row.empresa_id, estabelecimento_id=est.id, modelo=row.modelo,
        serie=row.serie, ambiente=row.ambiente,
    ).one_or_none()
    if contador is None or not 1 <= contador.proximo_numero <= 999999999:
        raise ValueError("Série ou numeração indisponível.")
    if cfg.indicador_ie not in ("CONTRIBUINTE", "ISENTO"):
        raise ValueError("Condição de inscrição estadual do emitente não suportada.")

    emissao = datetime.now(timezone(timedelta(hours=-3))).replace(microsecond=0)
    codigo = f"{secrets.randbelow(100000000):08d}"
    chave = _chave(est.cnpj, row.serie, contador.proximo_numero, emissao, codigo)
    root = etree.Element(_tag("NFe"), nsmap={None: NFE_NS})
    info = etree.SubElement(root, _tag("infNFe"), Id="NFe" + chave, versao="4.00")
    ide = etree.SubElement(info, _tag("ide"))
    campos_ide = [
        ("cUF", "35"), ("cNF", codigo), ("natOp", cfg.documentos["NFE"].natureza_operacao),
        ("mod", "55"), ("serie", row.serie), ("nNF", contador.proximo_numero),
        ("dhEmi", emissao.isoformat()), ("tpNF", dados.tipo_operacao), ("idDest", dados.destino_operacao),
        ("cMunFG", cfg.endereco.codigo_municipio), ("tpImp", dados.formato_danfe),
        ("tpEmis", "1"), ("cDV", chave[-1]), ("tpAmb", tp_amb), ("finNFe", dados.finalidade),
        ("indFinal", dados.consumidor_final), ("indPres", dados.presenca),
    ]
    if dados.intermediador is not None:
        campos_ide.append(("indIntermed", dados.intermediador))
    campos_ide.extend([("procEmi", "0"), ("verProc", "Smart-tec ERP")])
    for nome, valor in campos_ide:
        _campo(ide, nome, valor)

    emit = etree.SubElement(info, _tag("emit"))
    _campo(emit, "CNPJ", est.cnpj)
    _campo(emit, "xNome", est.nome)
    endereco = etree.SubElement(emit, _tag("enderEmit"))
    for nome, valor in (("xLgr", cfg.endereco.logradouro), ("nro", cfg.endereco.numero)):
        _campo(endereco, nome, valor)
    if cfg.endereco.complemento:
        _campo(endereco, "xCpl", cfg.endereco.complemento)
    for nome, valor in (("xBairro", cfg.endereco.bairro), ("cMun", cfg.endereco.codigo_municipio),
                        ("xMun", cfg.endereco.cidade), ("UF", cfg.endereco.uf), ("CEP", cfg.endereco.cep)):
        _campo(endereco, nome, valor)
    _campo(emit, "IE", "ISENTO" if cfg.indicador_ie == "ISENTO" else cfg.inscricao_estadual)
    _campo(emit, "CRT", _CRT.get(cfg.regime_tributario))

    dest = etree.SubElement(info, _tag("dest"))
    documento = re.sub(r"\D", "", destinatario.get("documento") or "")
    if not _valid_document(documento):
        raise ValueError("Documento do destinatário inválido.")
    _campo(dest, "CNPJ" if len(documento) == 14 else "CPF", documento)
    nome_homologacao = "NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
    nome_destinatario = str(destinatario.get("nome") or "").strip() if producao else nome_homologacao
    if producao and (not nome_destinatario or nome_destinatario.upper() == nome_homologacao):
        raise ValueError("Nome real do destinatário obrigatório em produção.")
    _campo(dest, "xNome", nome_destinatario)
    endereco = etree.SubElement(dest, _tag("enderDest"))
    for nome, valor in (("xLgr", destinatario.get("logradouro")), ("nro", destinatario.get("numero"))):
        _campo(endereco, nome, valor)
    complemento = destinatario.get("complemento")
    if complemento:
        _campo(endereco, "xCpl", complemento)
    for nome, valor in (("xBairro", destinatario.get("bairro")),
                        ("cMun", dados.codigo_municipio_destinatario), ("xMun", destinatario.get("cidade")),
                        ("UF", destinatario.get("estado")), ("CEP", re.sub(r"\D", "", destinatario.get("cep") or ""))):
        _campo(endereco, nome, valor)
    _campo(dest, "indIEDest", dados.indicador_ie_destinatario)
    if dados.ie_destinatario:
        _campo(dest, "IE", dados.ie_destinatario)

    soma_bruta = Decimal("0")
    soma_descontos = Decimal("0")
    for posicao, item in enumerate(atual["itens"], 1):
        revisao = tributacao[item["item_id"]]
        if not item["ncm_aprovacao_id"] or item["origem"] != revisao.origem:
            raise ValueError("NCM aprovado e origem cadastrada são obrigatórios.")
        if (cfg.regime_tributario in ("SIMPLES_NACIONAL", "MEI")) != (len(revisao.cst_csosn) == 3):
            raise ValueError("CST/CSOSN incompatível com o regime cadastrado.")
        imposto = _fragmento(revisao.imposto_xml, "imposto")
        icms = imposto.xpath("n:ICMS/*", namespaces=_NS)
        campo_cst = "CSOSN" if len(revisao.cst_csosn) == 3 else "CST"
        if (len(icms) != 1 or icms[0].findtext(_tag("orig")) != revisao.origem
                or icms[0].findtext(_tag(campo_cst)) != revisao.cst_csosn):
            raise ValueError("ICMS informado diverge da revisão fiscal do item.")
        quantidade = fiscal_service._quantidade_fiscal(item)
        unidade_comercial = item.get("unidade_fiscal") or item["unidade"]
        preco = Decimal(item.get("preco_unitario_fiscal") or item["preco_unitario"])
        desconto = fiscal_documentos._desconto_fiscal_item(item)
        bruto_calculado = (quantidade * preco).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        bruto = Decimal(item.get("valor_bruto_fiscal") or bruto_calculado)
        subtotal_esperado = Decimal(item.get("subtotal_fiscal") or item["subtotal_comercial"])
        qtd_tributavel = Decimal(revisao.quantidade_tributavel)
        if revisao.unidade_tributavel == "M2":
            area = Decimal(item.get("area") or 0)
            if area <= 0 or qtd_tributavel != area:
                raise ValueError("Quantidade tributável M2 deve corresponder à área salva no item da venda.")
        bruto_tributavel = (qtd_tributavel * Decimal(revisao.valor_unitario_tributavel)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP,
        )
        if (bruto_calculado != bruto or bruto - desconto != subtotal_esperado
                or qtd_tributavel <= 0 or bruto_tributavel != bruto):
            raise ValueError("Valores do item exigem conciliação fiscal.")
        soma_bruta += bruto
        soma_descontos += desconto
        det = etree.SubElement(info, _tag("det"), nItem=str(posicao))
        prod = etree.SubElement(det, _tag("prod"))
        for nome, valor in (("cProd", item["cadastro_id"]), ("cEAN", revisao.gtin),
                            ("xProd", fiscal_documentos.descricao_xml(item["descricao"])), ("NCM", item["ncm"])):
            _campo(prod, nome, valor)
        if item["cest"]:
            _campo(prod, "CEST", item["cest"])
        for nome, valor in (
            ("CFOP", revisao.cfop), ("uCom", unidade_comercial),
            ("qCom", quantidade), ("vUnCom", preco), ("vProd", f"{bruto:.2f}"),
            ("cEANTrib", revisao.gtin_tributavel), ("uTrib", revisao.unidade_tributavel),
            ("qTrib", revisao.quantidade_tributavel), ("vUnTrib", revisao.valor_unitario_tributavel),
        ):
            _campo(prod, nome, valor)
        if desconto:
            _campo(prod, "vDesc", f"{desconto:.2f}")
        _campo(prod, "indTot", "1")
        det.append(imposto)

    total = _fragmento(dados.total_xml, "total")
    total_nfe = total.findtext("n:ICMSTot/n:vNF", namespaces=_NS)
    total_esperado = Decimal(atual.get("total_fiscal_nfe") or atual["total_comercial_venda"])
    if fiscal_documentos._valor_xml(total_nfe) != total_esperado:
        raise ValueError("Total fiscal diverge da composição aprovada.")
    if (fiscal_documentos._valor_xml(total.findtext("n:ICMSTot/n:vProd", namespaces=_NS)) != soma_bruta
            or fiscal_documentos._valor_xml(total.findtext("n:ICMSTot/n:vDesc", namespaces=_NS)) != soma_descontos):
        raise ValueError("Totais fiscais de produtos ou descontos divergem dos itens.")
    info.append(total)
    transp = etree.SubElement(info, _tag("transp"))
    _campo(transp, "modFrete", dados.modalidade_frete)
    info.append(_fragmento(dados.pagamento_xml, "pag"))
    xml = etree.tostring(root, encoding="utf-8", xml_declaration=True)
    validar_xsd(xml)
    digest = hashlib.sha256(xml).hexdigest()
    if producao and fiscal_documentos.modo_aprovacao_documento():
        fiscal_documentos.auditar(db, tenant, "RASCUNHO_PRODUCAO_GERADO", {
            "modo_aprovacao": "DOCUMENTO", "xml_sha256": digest,
            "numero_sugerido": contador.proximo_numero,
        }, row.id)
        db.flush()
    return {"xml": xml.decode("utf-8"), "xml_sha256": digest,
            "numero_sugerido": contador.proximo_numero, "chave": chave,
            "aviso": "Rascunho não assinado. Número não reservado; revisão fiscal obrigatória."}
