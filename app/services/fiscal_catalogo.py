"""Validações cadastrais consultivas: sem atribuir classificação ou gerar XML.

Formato e dígito verificador não comprovam existência, titularidade ou embalagem
de um GTIN. As evidências são entradas explícitas da revisão humana; este módulo
não as persiste e não consulta serviços externos.
"""
from collections.abc import Mapping
import re


FONTES_FISCAIS_CATALOGO = (
    "https://moc.sped.fazenda.pr.gov.br/NFe_NFCe/Leiaute.html",
    "https://legislacao.fazenda.sp.gov.br/Paginas/RC31831_2025.aspx",
    "https://www.gs1br.org/calculadora-de-digitos-de-verificacao",
    "https://www.gs1br.org/consultar-dados-de-produtos",
)


def _valor(produto, campo):
    return produto.get(campo) if isinstance(produto, Mapping) else getattr(produto, campo, None)


def _texto(valor):
    return "" if valor is None else str(valor).strip()


def gtin_digito_valido(codigo):
    """Confere somente comprimento, caracteres e módulo 10 do padrão GS1."""
    codigo = _texto(codigo)
    if not re.fullmatch(r"(?:[0-9]{8}|[0-9]{12}|[0-9]{13}|[0-9]{14})", codigo):
        return False
    soma = sum(int(numero) * (3 if posicao % 2 == 0 else 1)
               for posicao, numero in enumerate(reversed(codigo[:-1])))
    return int(codigo[-1]) == (-soma) % 10


def analisar_gtin(codigo, codigo_interno=None, *, correspondencia_confirmada=False,
                  sem_gtin_confirmado=False, fonte=None):
    """Nunca converte código interno, ausência ou dígito inválido em GTIN fiscal."""
    codigo, interno = _texto(codigo), _texto(codigo_interno)
    evidencia = isinstance(fonte, str) and bool(fonte.strip())
    confirmado = correspondencia_confirmada is True and evidencia
    sem_gtin = sem_gtin_confirmado is True and evidencia
    formato = bool(re.fullmatch(r"(?:[0-9]{8}|[0-9]{12}|[0-9]{13}|[0-9]{14})", codigo))
    digito = gtin_digito_valido(codigo) if formato else None
    igual_interno = bool(codigo and interno and codigo == interno)
    valor_nfe = None
    if sem_gtin and codigo not in {"", "SEM GTIN"}:
        situacao = "CONFLITO_DECLARACAO_SEM_GTIN"
    elif sem_gtin:
        situacao, valor_nfe = "SEM_GTIN_CONFIRMADO", "SEM GTIN"
    elif not codigo:
        situacao = "AUSENTE"
    elif codigo == "SEM GTIN":
        situacao = "SEM_GTIN_DECLARADO_PENDENTE_COMPROVACAO"
    elif not formato:
        situacao = "FORMATO_INVALIDO"
    elif not digito:
        situacao = "DIGITO_INVALIDO"
    elif len(set(codigo)) == 1:
        situacao = "PADRAO_REPETIDO_SUSPEITO"
    elif igual_interno and not confirmado:
        situacao = "CODIGO_INTERNO_SEM_COMPROVACAO"
    elif confirmado:
        situacao, valor_nfe = "CORRESPONDENCIA_CONFIRMADA", codigo
    else:
        situacao = "ESTRUTURA_VALIDA_PENDENTE_CORRESPONDENCIA"
    return {"codigo": codigo or None, "situacao": situacao, "formato_valido": formato,
            "digito_valido": digito, "igual_codigo_interno": igual_interno,
            "correspondencia_confirmada": situacao == "CORRESPONDENCIA_CONFIRMADA",
            "valor_nfe": valor_nfe}


def analisar_produto_fiscal(produto, *, ncm_confirmado=False, evidencias=None):
    """Inspeciona dict/objeto sem mudar o cadastro nem presumir tributação.

    ``evidencias`` é um contexto de revisão explícita, não uma nova coluna:
    fonte_fiscal e confirmações por campo; fonte_gtin/gtin_confirmado ou
    sem_gtin_confirmado; fonte_gtin_tributavel e confirmações correspondentes.
    Unidade tributável e descrição fiscal não são copiadas de outros campos.
    """
    evidencias = evidencias if isinstance(evidencias, Mapping) else {}
    pendencias = []
    campos = {}

    def pendencia(codigo, campo, mensagem):
        pendencias.append({"codigo": codigo, "campo": campo, "mensagem": mensagem})

    def campo(nome, valor, formato, codigo, mensagem, confirmado=False):
        texto = _texto(valor)
        situacao = "AUSENTE" if not texto else "FORMATO_INVALIDO" if not formato(texto) else (
            "CONFIRMADO" if confirmado else "FORMATO_VALIDO_PENDENTE_VALIDACAO")
        campos[nome] = {"valor": texto or None, "situacao": situacao}
        if situacao in {"AUSENTE", "FORMATO_INVALIDO"}:
            pendencia(codigo, nome, mensagem)
        elif not confirmado:
            pendencia(f"{nome.upper()}_VALIDACAO_PENDENTE", nome,
                      "Formato cadastral válido; enquadramento e correspondência exigem revisão fiscal.")

    fonte_fiscal = isinstance(evidencias.get("fonte_fiscal"), str) and bool(evidencias["fonte_fiscal"].strip())
    confirmado = lambda nome: evidencias.get(f"{nome}_confirmado") is True and fonte_fiscal
    campo("ncm", _valor(produto, "ncm"), lambda s: bool(re.fullmatch(r"[0-9]{8}", s)),
          "NCM_AUSENTE_OU_INVALIDO", "NCM ausente ou fora do formato; não inferir do tecido ou de outro produto.",
          ncm_confirmado is True)
    cest = _texto(_valor(produto, "cest"))
    if not cest:
        nao_aplicavel = evidencias.get("cest_nao_aplicavel") is True and fonte_fiscal
        campos["cest"] = {"valor": None, "situacao": "NAO_APLICAVEL_CONFIRMADO" if nao_aplicavel else "APLICABILIDADE_PENDENTE"}
        if not nao_aplicavel:
            pendencia("CEST_APLICABILIDADE_PENDENTE", "cest", "CEST não informado; validar se é aplicável, sem atribuir um código.")
    else:
        campo("cest", cest, lambda s: bool(re.fullmatch(r"[0-9]{7}", s)),
              "CEST_FORMATO", "CEST informado fora do formato; não corrigir automaticamente.", confirmado("cest"))
    campo("origem", _valor(produto, "origem"), lambda s: bool(re.fullmatch(r"[0-8]", s)),
          "ORIGEM_MERCADORIA", "Origem ausente ou fora dos códigos 0 a 8; não deduzir do nome ou fornecedor.", confirmado("origem"))
    unidade = _valor(produto, "unidade_venda") or _valor(produto, "unidade")
    unidade_valida = lambda s: 1 <= len(s) <= 6 and not any(ord(c) < 32 for c in s)
    campo("unidade_comercial", unidade, unidade_valida,
          "UNIDADE_COMERCIAL_AUSENTE_OU_INVALIDA", "Unidade comercial ausente ou fora do leiaute de 1 a 6 caracteres.", confirmado("unidade_comercial"))
    campo("unidade_tributavel", _valor(produto, "unidade_tributavel"), unidade_valida,
          "UNIDADE_TRIBUTAVEL_PENDENTE", "Unidade tributável não validada; não copiar a comercial sem confirmar a conversão.", confirmado("unidade_tributavel"))
    campo("descricao_fiscal", _valor(produto, "descricao_fiscal"),
          lambda s: 1 <= len(s) <= 120 and not any(ord(c) < 32 for c in s),
          "DESCRICAO_FISCAL_PENDENTE", "Descrição fiscal própria ausente ou fora do leiaute; revisar sem substituir descrições históricas.", confirmado("descricao_fiscal"))
    gtin = analisar_gtin(_valor(produto, "codigo_barras"), _valor(produto, "codigo_interno"),
                         correspondencia_confirmada=evidencias.get("gtin_confirmado"),
                         sem_gtin_confirmado=evidencias.get("sem_gtin_confirmado"), fonte=evidencias.get("fonte_gtin"))
    gtin_tributavel = analisar_gtin(_valor(produto, "gtin_tributavel"),
                                    correspondencia_confirmada=evidencias.get("gtin_tributavel_confirmado"),
                                    sem_gtin_confirmado=evidencias.get("sem_gtin_tributavel_confirmado"),
                                    fonte=evidencias.get("fonte_gtin_tributavel"))
    for nome, analise in (("gtin", gtin), ("gtin_tributavel", gtin_tributavel)):
        if analise["valor_nfe"] is None:
            pendencia(f"{nome.upper()}_{analise['situacao']}", nome,
                      "Conferir GTIN e sua correspondência com produto/embalagem. Código interno e ausência não comprovam GTIN nem autorizam declarar SEM GTIN.")
    return {"produto_id": _valor(produto, "id"), "campos": campos, "gtin": gtin,
            "gtin_tributavel": gtin_tributavel, "pendencias": pendencias,
            "somente_consulta": True, "apto_emissao": False}
