"""Calculo comercial de produtos adquiridos de fornecedores."""
from decimal import Decimal, ROUND_HALF_UP

CHAVE_CATALOGOS = "catalogos_fornecedores_v1"
ACIONAMENTOS = {"MANUAL", "MOTORIZADA", "NAO_SE_APLICA"}


def acionamento_oferta(oferta):
    """Nenhum acionamento é presumido para ofertas legadas."""
    valor = oferta.get("acionamento")
    if valor is None:
        return None
    if valor not in ACIONAMENTOS:
        raise ValueError("Acionamento inválido na tabela do fornecedor.")
    return valor


def acionamento_item(oferta):
    return {"MANUAL": "manual", "MOTORIZADA": "motorizado"}.get(acionamento_oferta(oferta))



class OfertaFornecedorIndisponivel(ValueError):
    """Existe vínculo comercial, mas não há uma oferta utilizável."""


def decimal_positivo(valor):
    n = Decimal(str(valor))
    if not n.is_finite() or n <= 0:
        raise ValueError("Valor deve ser positivo.")
    return n


def calcular_custo_liquido(preco_bruto, descontos):
    custo = decimal_positivo(preco_bruto)

    for desconto in descontos:
        d = Decimal(str(desconto))
        if not d.is_finite() or not 0 <= d < 100:
            raise ValueError("Desconto invalido.")
        custo *= 1 - d / 100

    return custo


def calcular_produto_fornecedor(
    produto, descontos, largura, altura,
    quantidade, multiplicador
):
    qtd = decimal_positivo(quantidade)

    if qtd != qtd.to_integral_value():
        raise ValueError("Quantidade deve ser inteira.")

    modalidade = produto["modalidade"]

    if modalidade == "FORNECEDOR_SOB_MEDIDA":
        if produto["unidade"] != "M2":
            raise ValueError("Unidade ainda nao suportada.")

        l = decimal_positivo(largura)
        a = decimal_positivo(altura)
        area = l * a

        minimo = Decimal(str(produto["area_minima_m2"]))
        if not minimo.is_finite() or minimo < 0:
            raise ValueError("Área mínima inválida.")

        base = max(area, minimo) * qtd

    elif modalidade == "FORNECEDOR_PRONTO":
        if produto["unidade"] != "UN":
            raise ValueError("Unidade ainda nao suportada.")

        area = Decimal("0")
        base = qtd

    else:
        raise ValueError("Modalidade invalida.")

    custo = calcular_custo_liquido(
        produto["preco_bruto"], descontos
    )

    preco = (
        custo * decimal_positivo(multiplicador)
    ).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    return {
        "area_real_m2": area * qtd,
        "base_faturavel": base,
        "custo_unitario": custo,
        "preco_unitario": preco,
        "subtotal": (base * preco).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        ),
    }


def localizar_catalogo_fornecedor(db, empresa_id, produto_id):
    """Resolve uma oferta ativa por produto, sem misturar empresas ou tabelas."""
    from app.models.empresa import EmpresaDB
    from app.models.fornecedor import FornecedorDB
    empresa = db.get(EmpresaDB, empresa_id)
    cfg = (empresa.configuracoes or {}) if empresa else {}
    encontrados = []
    vinculado = False
    for fid, catalogo in cfg.get(CHAVE_CATALOGOS, {}).items():
        for tabela_id, tabela in catalogo.get("tabelas", {}).items():
            produto = tabela.get("produtos", {}).get(str(produto_id))
            if not produto:
                continue
            vinculado = True
            if produto.get("status") != "ATIVO":
                continue
            fornecedor = db.query(FornecedorDB).filter_by(id=int(fid), empresa_id=empresa_id).one_or_none()
            if fornecedor is None or str(fornecedor.situacao).upper() != "ATIVO":
                raise OfertaFornecedorIndisponivel("Fornecedor da oferta indisponível.")
            if int(produto.get("produto_id", 0)) != int(produto_id):
                raise OfertaFornecedorIndisponivel("Vínculo de produto inconsistente.")
            condicao = catalogo["condicao_padrao"]
            descontos = catalogo["condicoes_pagamento"][condicao]
            try:
                acionamento = acionamento_oferta(produto)
            except ValueError as exc:
                raise OfertaFornecedorIndisponivel(str(exc)) from exc
            encontrados.append(dict(produto, acionamento=acionamento, fornecedor_id=fornecedor.id,
                fornecedor_nome=fornecedor.nome, tabela_id=tabela_id,
                condicao=condicao, descontos=descontos,
                custo_liquido=str(calcular_custo_liquido(produto["preco_bruto"], descontos))))
    if len(encontrados) > 1:
        raise OfertaFornecedorIndisponivel("Mais de uma oferta ativa para o produto; selecione uma tabela antes de liberar.")
    if vinculado and not encontrados:
        raise OfertaFornecedorIndisponivel("Oferta de fornecedor inativa.")
    return encontrados[0] if encontrados else None


def enriquecer_catalogo_fornecedores(db, empresa_id, produtos):
    from fastapi.encoders import jsonable_encoder
    resultado = jsonable_encoder(produtos)
    for p in resultado:
        try:
            oferta = localizar_catalogo_fornecedor(db, empresa_id, p["id"])
        except OfertaFornecedorIndisponivel:
            # Um fornecedor desativado não derruba todos os produtos da empresa.
            # A composição continua recusando o item, sem fallback industrial.
            p["oferta_fornecedor_indisponivel"] = True
            p["rolo_liberado_comercial"] = False
            continue
        if oferta:
            p["oferta_fornecedor"] = oferta
            p["rolo_liberado_comercial"] = True
    return resultado
