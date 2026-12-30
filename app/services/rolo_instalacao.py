"""Validação da instalação transpassada: largura física por peça, em milímetros."""
from decimal import Decimal, InvalidOperation, ROUND_CEILING
import re
import unicodedata


def _decimal(valor):
    texto = str(valor).strip().replace(",", ".")
    if not re.fullmatch(r"\d+(\.\d+)?", texto) or len(texto) > 30:
        raise ValueError("Medida de transpasse inválida.")
    try:
        return Decimal(texto)
    except InvalidOperation as exc:
        raise ValueError("Medida de transpasse inválida.") from exc


def validar_instalacao(item, produto, oferta=None):
    config = (item.dados_tecnicos or {}).get("instalacao_rolo")
    if config is None:
        return None
    def norm(value):
        return "".join(c for c in unicodedata.normalize("NFD", str(value or "")) if not unicodedata.combining(c)).upper()
    if oferta:
        permitido = oferta["modalidade"] == "FORNECEDOR_SOB_MEDIDA" and (
            re.match(r"^ROLO(?:\s|_|$)", norm(produto.modelo_tecnico)) or
            re.match(r"^(?:PERSIANA\s+)?ROLO(?:\s|$)", norm(produto.nome)))
    else:
        from app.services.rolo_simulacao import _tipo_rolo
        permitido = _tipo_rolo(produto) in {"MANUAL", "MOTORIZADA"}
    if not permitido or not isinstance(config, dict):
        raise ValueError("Instalação disponível somente para Rolô sob medida.")
    if config.get("modo") == "INDIVIDUAL":
        if set(config) != {"tipo", "largura_vao_m", "transpasse_cm", "modo", "grupo", "peca", "total_pecas"}:
            raise ValueError("Configuração da peça individual inválida.")
        vao = _decimal(config["largura_vao_m"])
        transpasse = _decimal(config["transpasse_cm"]) / 100
        peca, total = config["peca"], config["total_pecas"]
        largura, altura = Decimal(str(item.largura)), Decimal(str(item.altura))
        if (config["tipo"] not in {"TRANSPASSADA", "LADO_A_LADO"}
                or not isinstance(config["grupo"], str)
                or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", config["grupo"])
                or type(peca) is not int or type(total) is not int
                or not 2 <= total <= 13 or not 1 <= peca <= total
                or Decimal(str(item.quantidade)) != 1
                or not 0 <= transpasse < vao
                or (config["tipo"] == "TRANSPASSADA") != (transpasse > 0)
                or largura <= transpasse or altura <= 0
                or largura != largura.quantize(Decimal(".001"))
                or altura != altura.quantize(Decimal(".001"))):
            raise ValueError("Medidas ou quantidade da peça individual inválidas.")
        # Vão inicial e transpasse são referências, não a largura da peça.
        # O motor técnico/comercial recebe exatamente largura × altura (qtd=1).
        return config
    if set(config) != {"tipo", "largura_vao_m", "transpasse_cm"} or config["tipo"] != "TRANSPASSADA":
        raise ValueError("Configuração de instalação transpassada inválida.")
    vao = _decimal(config["largura_vao_m"])
    transpasse = _decimal(config["transpasse_cm"]) / 100
    qtd = Decimal(str(item.quantidade))
    if not (2 <= qtd <= 13 and qtd == qtd.to_integral_value() and 0 < transpasse < vao and item.altura > 0):
        raise ValueError("Informe vão, transpasse positivo e 2 a 13 peças.")
    largura = ((vao + transpasse * (qtd - 1)) / qtd).quantize(Decimal(".001"), rounding=ROUND_CEILING)
    if largura <= transpasse or Decimal(str(item.largura)) != largura:
        raise ValueError("Largura física da peça divergente da instalação transpassada.")
    return config
