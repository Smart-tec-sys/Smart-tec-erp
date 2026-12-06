"""Composicao industrial da Romana Teto V1."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
import unicodedata


CHAVE_RECEITAS = "receitas_romana_teto_v1"

COMPONENTES_MANUAL_BASTAO = {
    "tecido": "M2",
    "trilho": "ML",
    "vareta": "ML",
    "deslizante": "UN",
    "tampa_vareta": "UN",
    "base_conica": "ML",
    "tampa_base": "UN",
    "guia_corda": "UN",
    "argola": "UN",
    "puxador": "UN",
    "espaguete_25": "ML",
    "espaguete_30": "ML",
    "rolete_bastao": "ML",
    "tampa_rolete": "UN", "gancho_acionamento": "UN",
}


def decimal_valido(valor, minimo=0):
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Valor numerico invalido.") from exc
    if not numero.is_finite() or numero < minimo:
        raise ValueError("Valor numerico invalido.")
    return numero


def custo_unitario(preco_compra, unidades_por_compra,
                   ipi_percentual=0):
    preco = decimal_valido(preco_compra)
    unidades = decimal_valido(unidades_por_compra)
    ipi = decimal_valido(ipi_percentual)

    if preco <= 0 or unidades <= 0 or ipi > 100:
        raise ValueError("Custo ou conversao invalida.")

    return preco * (1 + ipi / 100) / unidades


def _normalizar_referencia(valor):
    texto = unicodedata.normalize("NFKD", str(valor))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^A-Z0-9]", "", texto.upper())


def _referencias(item):
    return [
        _normalizar_referencia(item[campo])
        for campo in ("referencia", "referencia_fabricante", "referencia_fornecedor")
        if item.get(campo) not in (None, "")
    ]


def _identidade_compativel(nome, item, unitario):
    if nome == "rolete_bastao":
        if any(ref not in ("635", "AC635") for ref in _referencias(item)):
            return False
        cor = item.get("cor") or item.get("variacao_cor")
        if cor and _normalizar_referencia(cor) != "BRANCO":
            return False
        descricao = " ".join(str(item.get(campo) or "")
                             for campo in ("descricao", "nome", "material"))
        if "ACRILIC" in _normalizar_referencia(descricao):
            return False
    if nome == "tampa_rolete":
        # O codigo da tampa nao e o do rolete. So verificar vinculos explicitos.
        for campo in ("referencia_rolete", "referencia_bastao", "referencia_compativel"):
            if item.get(campo) not in (None, ""):
                if _normalizar_referencia(item[campo]) not in ("635", "AC635"):
                    return False
    if nome == "argola":
        referencias = _referencias(item)
        if referencias:
            return (
                all(ref in ("1121", "AC1121") for ref in referencias)
                and unitario == Decimal("0.215")
            )
    return True


def validar_componentes(componentes):
    if not isinstance(componentes, dict):
        return list(COMPONENTES_MANUAL_BASTAO)
    pendencias = []

    for nome, unidade in COMPONENTES_MANUAL_BASTAO.items():
        item = componentes.get(nome)

        if not isinstance(item, dict):
            pendencias.append(nome)
            continue

        try:
            produto_id = decimal_valido(item.get("produto_id"))
            unitario = custo_unitario(
                item.get("preco_compra"),
                item.get("unidades_por_compra"),
                item.get("ipi_percentual"),
            )
            valido = (
                produto_id > 0
                and produto_id == produto_id.to_integral_value()
                and isinstance(item.get("origem"), str)
                and bool(item["origem"].strip())
                and item.get("unidade_tecnica") == unidade
                and item.get("validado") is True
                and _identidade_compativel(nome, item, unitario)
            )
        except (ValueError, InvalidOperation):
            valido = False
        if not valido:
            pendencias.append(nome)

    return pendencias


def calcular_quantidades(f):
    if f.acionamento != "MANUAL_BASTAO":
        raise ValueError("Receita exclusiva para manual bastao.")

    return {
        "tecido": f.area_tecido_m2,
        "trilho": f.quantidade_trilhos_base * f.comprimento_trilho_m,
        "vareta": f.quantidade_varetas * f.comprimento_vareta_m,
        "deslizante": f.quantidade_deslizantes,
        "tampa_vareta": f.quantidade_tampas_vareta,
        "base_conica": f.quantidade_bases_conicas * f.comprimento_base_conica_m,
        "tampa_base": f.quantidade_tampas_base,
        "guia_corda": f.quantidade_guias_corda,
        "argola": f.quantidade_argolas,
        "puxador": f.quantidade_puxadores,
        "espaguete_25": f.metragem_total_espaguete_2_5,
        "espaguete_30": f.metragem_total_espaguete_3,
        "rolete_bastao": f.quantidade_bastoes * f.comprimento_bastao_m,
        "tampa_rolete": f.quantidade_bastoes, "gancho_acionamento": f.quantidade_bastoes,
    }


def _calcular_complementares(configuracao, modulos):
    if not isinstance(configuracao, dict):
        raise ValueError("Custos complementares invalidos.")
    origem = configuracao.get("origem")
    linhas = configuracao.get("itens")
    if (configuracao.get("homologado") is not True
            or not isinstance(origem, str) or not origem.strip()
            or not isinstance(linhas, list) or not linhas):
        raise ValueError("Custos complementares sem homologacao ou evidencia.")

    itens = []
    total = Decimal("0")
    for linha in linhas:
        if not isinstance(linha, dict):
            raise ValueError("Custo complementar invalido.")
        nome = linha.get("nome")
        base = linha.get("base")
        if not isinstance(nome, str) or not nome.strip() or base not in ("POR_MODULO", "TOTAL"):
            raise ValueError("Nome ou base de custo complementar invalido.")
        valor = decimal_valido(linha.get("valor"))
        subtotal = valor * modulos if base == "POR_MODULO" else valor
        total += subtotal
        itens.append({
            "nome": nome.strip(),
            "valor": float(valor),
            "base": base,
            "origem": origem.strip(),
            "subtotal": float(subtotal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        })
    return total, itens


def calcular_custo_industrial(fabricacao, componentes,
                             custos_industriais_complementares=None):
    """Mantem materiais separados e soma apenas complementos explicitos homologados.

    Complementos opcionais: homologado=True, origem e itens nao vazios,
    cada item com nome, valor >= 0 e base POR_MODULO ou TOTAL.
    Sem esse contrato, custo_industrial permanece pendente.
    """
    pendencias = validar_componentes(componentes)

    if fabricacao.avaliacao_trilho_central:
        pendencias.append("avaliacao_trilho_central")

    if pendencias:
        return {
            "status": "PENDENTE",
            "pendencias": pendencias,
            "custo_industrial": None,
            "itens": [],
        }

    quantidades = calcular_quantidades(fabricacao)
    modulos = decimal_valido(fabricacao.quantidade_modulos)
    if modulos <= 0 or modulos != modulos.to_integral_value():
        raise ValueError("Quantidade de modulos deve ser inteira e positiva.")

    itens = []
    total = Decimal("0")

    for nome, quantidade in quantidades.items():
        item = componentes[nome]

        unitario = custo_unitario(
            item["preco_compra"],
            item["unidades_por_compra"],
            item["ipi_percentual"],
        )

        qtd = decimal_valido(quantidade) * modulos
        subtotal = qtd * unitario
        total += subtotal

        itens.append({
            "componente": nome,
            "produto_id": item["produto_id"],
            "unidade": item["unidade_tecnica"],
            "quantidade": float(qtd),
            "custo_unitario": float(unitario),
            "subtotal": float(subtotal.quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )),
        })

    resultado = {
        "status": "MATERIAIS_CALCULADOS",
        "pendencias": [],
        "custo_industrial": None,
        "custo_materiais": float(total.quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )),
        "itens": itens,
    }
    if custos_industriais_complementares is not None:
        try:
            complementar, detalhes = _calcular_complementares(
                custos_industriais_complementares, modulos
            )
        except (ValueError, InvalidOperation):
            resultado["pendencias"].append(
                "custos_industriais_complementares_nao_homologados_ou_invalidos"
            )
        else:
            resultado.update(
                status="CUSTO_INDUSTRIAL_CALCULADO",
                custo_complementar=float(complementar.quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )),
                custos_complementares=detalhes,
                custo_industrial=float((total + complementar).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )),
            )
    return resultado
