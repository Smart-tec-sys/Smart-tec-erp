"""Sugestões de preenchimento da NF-e, somente leitura; não classifica ou transmite."""
from decimal import Decimal, InvalidOperation
import re
import unicodedata


def _texto(valor):
    return " ".join("".join(
        c for c in unicodedata.normalize("NFKD", str(valor or ""))
        if not unicodedata.combining(c)
    ).upper().split())


def municipio_cadastrado(destinatario, endereco_emitente):
    """Reutiliza código existente somente quando cidade e UF coincidem."""
    if not destinatario or not endereco_emitente:
        return None
    cidade = _texto(destinatario.get("cidade"))
    uf = _texto(destinatario.get("estado"))
    if not cidade or uf != "SP" or cidade != _texto(endereco_emitente.get("cidade")) or uf != _texto(endereco_emitente.get("uf")):
        return None
    codigo = str(endereco_emitente.get("codigo_municipio") or "")
    return codigo if re.fullmatch(r"35[0-9]{5}", codigo) else None


def pagamento_cadastrado(modalidade, parcelas, total):
    """Usa somente modalidade e parcelas salvas e conciliadas. Cartão genérico é ambíguo."""
    nomes = list(dict.fromkeys(str(p.get("nome") or "").strip() for p in parcelas if p.get("nome")))
    retorno = {"formas": nomes, "condicao": None, "tipo": None}
    try:
        valores = [Decimal(str(p["valor"])) for p in parcelas]
        esperado = Decimal(str(total))
    except (InvalidOperation, TypeError, ValueError, KeyError):
        return retorno
    if not valores or not esperado.is_finite() or esperado <= 0 or any(not v.is_finite() or v <= 0 for v in valores):
        return retorno
    if sum(valores) != esperado:
        return retorno
    forma = {_texto(p.get("nome")) for p in parcelas}
    if modalidade == "AVISTA" and len(parcelas) == 1:
        retorno["condicao"] = "0"
    elif modalidade == "PARCELADO" and len(parcelas) >= 2:
        retorno["condicao"] = "1"
    else:
        return retorno
    if forma == {"DINHEIRO"} and retorno["condicao"] == "0":
        retorno["tipo"] = "01"
    elif len(forma) == 1 and forma <= {"CARTAO DE CREDITO", "CARTAO CREDITO"}:
        retorno["tipo"] = "03"
    elif len(forma) == 1 and forma <= {"PIX ESTATICO", "PIX CHAVE", "PIX POR CHAVE", "PIX QR CODE ESTATICO", "PIX QRCODE ESTATICO"} and retorno["condicao"] == "0":
        retorno["tipo"] = "20"
    return retorno


def dados_para_conferencia(db, tenant, documento_id):
    # Importações locais deixam as regras puras testáveis sem conexão com o banco.
    from app.models.pedido import PedidoDB
    from app.models.produto import ProdutoDB
    from app.services import fiscal_documentos, fiscal_service, fiscal_cadastros
    from app.services.fiscal_infra import estabelecimento

    row = fiscal_documentos.documento(db, tenant, documento_id)
    if row.status != "PREPARADO" or row.tipo != "NFE":
        raise ValueError("A conferência editável exige NF-e preparada e não numerada.")
    est = estabelecimento(db, tenant, row.estabelecimento_id)
    atual = fiscal_service.preparar_venda_do_snapshot(db, row, tenant, est).model_dump(mode="json")
    if (not fiscal_service.preparacao_equivale_ao_snapshot(atual, row.snapshot["venda"])
            or est.configuracao != row.snapshot["estabelecimento"]["configuracao"]):
        raise ValueError("Venda ou configuração mudou. Atualize a preparação da nota.")
    pedido = db.query(PedidoDB).filter_by(id=row.pedido_id, empresa_id=row.empresa_id).one_or_none()
    if pedido is None:
        raise LookupError("Venda não encontrada.")
    destinatario = fiscal_service.destinatario_para_emissao(db, row.empresa_id, row.pedido_id, atual)
    parcelas = pedido.parcelas_pagamento
    if any(p.empresa_id != row.empresa_id or p.pedido_id != row.pedido_id for p in parcelas):
        raise PermissionError("Parcelas incompatíveis com a venda e empresa ativas.")
    pagamento = pagamento_cadastrado(
        pedido.pagamento_modalidade,
        [{"nome": p.forma_pagamento_nome, "valor": p.valor} for p in parcelas],
        atual.get("total_fiscal_nfe") or atual["total_comercial_venda"],
    )
    produtos = {}
    for item in atual["itens"]:
        produto_id = item["cadastro_id"]
        if produto_id is None or item["tipo_item"] != "PRODUTO" or produto_id in produtos:
            continue
        produto = db.query(ProdutoDB).filter_by(id=produto_id, empresa_id=row.empresa_id).one_or_none()
        if produto is None:
            continue
        fiscal = fiscal_cadastros.ler_produto(db, tenant, produto_id)
        produtos[produto_id] = {
            "perfil": fiscal["dados"],
            "codigo_barras": produto.codigo_barras,
        }
    endereco = est.configuracao.get("endereco") or {}
    # Não retorna senhas, credenciais, ou configuração integral.
    return {
        "empresa_id": row.empresa_id, "pedido_id": row.pedido_id, "documento_id": row.id,
        "referencia_preparacao": atual["referencia_preparacao"],
        "emitente": {"nome": est.nome, "documento": est.cnpj,
                     "cidade": endereco.get("cidade"), "uf": endereco.get("uf")},
        "destinatario": {campo: destinatario.get(campo) for campo in (
            "nome", "documento", "logradouro", "numero", "bairro", "cidade", "estado", "cep"
        )} if destinatario else None,
        "municipio": municipio_cadastrado(destinatario, endereco),
        "pagamento": pagamento, "produtos": produtos,
    }


def nota_existente_da_venda(db, tenant, pedido_id, estabelecimento_id):
    """Recupera a nota numerada antes de qualquer nova preparação, sem retransmitir."""
    from app.models.fiscal import DocumentoFiscalDB
    from app.models.pedido import PedidoDB
    from app.services import fiscal_documentos
    from app.services.fiscal_infra import estabelecimento

    est = estabelecimento(db, tenant, estabelecimento_id)
    if db.query(PedidoDB.id).filter_by(id=pedido_id, empresa_id=tenant.empresa_id).first() is None:
        raise LookupError("Venda não encontrada.")
    ambiente = ((est.configuracao.get("documentos") or {}).get("NFE") or {}).get("ambiente")
    if ambiente not in ("PRODUCAO", "HOMOLOGACAO"):
        return None
    rows = db.query(DocumentoFiscalDB).filter(
        DocumentoFiscalDB.empresa_id == tenant.empresa_id,
        DocumentoFiscalDB.pedido_id == pedido_id, DocumentoFiscalDB.tipo == "NFE",
        DocumentoFiscalDB.ambiente == ambiente,
        DocumentoFiscalDB.status.in_(("VALIDADO", "ASSINADO", "TRANSMITIDO", "AUTORIZADO", "REJEITADO", "CANCELADO")),
    ).order_by(DocumentoFiscalDB.id.desc()).all()
    if not rows:
        return None
    resumos = [(r, fiscal_documentos.resumo(r)) for r in rows]
    # Nunca esconder uma autorização existente atrás de uma tentativa posterior.
    row, resumo = next(((r, s) for r, s in resumos if s["status"] == "AUTORIZADO"), resumos[0])
    if row.estabelecimento_id != est.id:
        raise ValueError("Já existe NF-e numerada desta venda em outro estabelecimento. Consulte o estabelecimento original.")
    venda = row.snapshot["venda"]
    return {"documento": resumo, "total_fiscal": venda.get("total_fiscal_nfe") or venda.get("total_comercial_venda")}
