"""Validação estrutural não é autorização fiscal nem consulta de registro GS1."""
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import event

from app.models.produto import ProdutoDB
from app.services.fiscal_catalogo import analisar_gtin, analisar_produto_fiscal, gtin_digito_valido
from test_fiscal_preparacao import fiscal, preparar, codigos  # noqa: F401


@pytest.mark.parametrize("codigo", ["96385074", "036000291452", "4006381333931", "10012345000017"])
def test_gtin_estrutura_nao_prova_correspondencia(codigo):
    assert gtin_digito_valido(codigo)
    analise = analisar_gtin(codigo)
    assert analise["situacao"] == "ESTRUTURA_VALIDA_PENDENTE_CORRESPONDENCIA"
    assert analise["valor_nfe"] is None
    assert not analise["correspondencia_confirmada"]


@pytest.mark.parametrize("codigo", ["96385075", "036000291453", "4006381333932", "10012345000018"])
def test_gtin_digito_invalido_nao_corrigido(codigo):
    analise = analisar_gtin(codigo, correspondencia_confirmada=True, fonte="Evidência sintética")
    assert analise["codigo"] == codigo
    assert not gtin_digito_valido(codigo)
    assert analise["situacao"] == "DIGITO_INVALIDO"
    assert analise["valor_nfe"] is None


@pytest.mark.parametrize("codigo", ["ABC12345", "03600029145", "4006 381333931", "٤٠٠٦٣٨١٣٣٣٩٣١"])
def test_codigo_interno_formato_proprio_nao_e_gtin(codigo):
    assert analisar_gtin(codigo)["situacao"] == "FORMATO_INVALIDO"
    assert analisar_gtin(codigo)["valor_nfe"] is None


def test_codigo_interno_igual_exige_comprovacao_e_sem_gtin_nao_e_fallback():
    codigo = "4006381333931"
    assert analisar_gtin(codigo, codigo)["situacao"] == "CODIGO_INTERNO_SEM_COMPROVACAO"
    assert analisar_gtin(codigo, codigo, correspondencia_confirmada=True)["valor_nfe"] is None
    assert analisar_gtin(codigo, codigo, correspondencia_confirmada=True, fonte="Revisão sintética GS1/produto")['valor_nfe'] == codigo
    for vazio in (None, "", "SEM GTIN"):
        assert analisar_gtin(vazio)["valor_nfe"] is None
        assert analisar_gtin(vazio, sem_gtin_confirmado=True)["valor_nfe"] is None
        assert analisar_gtin(vazio, sem_gtin_confirmado=True, fonte="Declaração sintética do fabricante")["valor_nfe"] == "SEM GTIN"
    assert analisar_gtin(codigo, sem_gtin_confirmado=True, fonte="Declaração conflitante")["situacao"] == "CONFLITO_DECLARACAO_SEM_GTIN"
    assert analisar_gtin("00000000")["situacao"] == "PADRAO_REPETIDO_SUSPEITO"


def test_cadastro_nao_inferido_nem_mutado():
    produto = {"id": 503, "nome": "Rolô Screen", "ncm": "63039200", "origem": "0",
               "unidade_venda": "M²", "codigo_interno": "4006381333931", "codigo_barras": None,
               "descricao": "Descrição comercial não confirmada", "cest": None}
    antes = deepcopy(produto)
    resultado = analisar_produto_fiscal(produto)
    assert produto == antes
    assert resultado["campos"]["ncm"]["situacao"] == "FORMATO_VALIDO_PENDENTE_VALIDACAO"
    assert resultado["campos"]["cest"]["situacao"] == "APLICABILIDADE_PENDENTE"
    assert resultado["campos"]["origem"]["situacao"] == "FORMATO_VALIDO_PENDENTE_VALIDACAO"
    assert resultado["campos"]["unidade_tributavel"]["valor"] is None
    assert resultado["campos"]["descricao_fiscal"]["valor"] is None
    assert resultado["gtin"]["situacao"] == "AUSENTE", "não aproveitar código interno automaticamente"
    assert resultado["gtin_tributavel"]["valor_nfe"] is None
    assert not resultado["apto_emissao"]
    assert resultado == analisar_produto_fiscal(SimpleNamespace(**produto))


@pytest.mark.parametrize("origem", ["9", "NACIONAL", "IMPORTADO", "00"])
def test_origem_invalida_nao_inferida(origem):
    analise = analisar_produto_fiscal({"origem": origem})
    assert analise["campos"]["origem"]["situacao"] == "FORMATO_INVALIDO"
    assert "ORIGEM_MERCADORIA" in {p["codigo"] for p in analise["pendencias"]}


def test_confirmacoes_explicitas_separadas_por_unidade():
    produto = {"ncm": "63039200", "cest": None, "origem": 0, "unidade": "M2",
               "unidade_tributavel": "UN", "descricao_fiscal": "Descrição sintética revisada"}
    evidencias = {"fonte_fiscal": "Revisão sintética", "cest_nao_aplicavel": True,
                  "origem_confirmado": True, "unidade_comercial_confirmado": True,
                  "unidade_tributavel_confirmado": True, "descricao_fiscal_confirmado": True,
                  "sem_gtin_confirmado": True, "fonte_gtin": "Declaração sintética"}
    analise = analisar_produto_fiscal(produto, ncm_confirmado=True, evidencias=evidencias)
    assert analise["campos"]["ncm"]["situacao"] == "CONFIRMADO"
    assert analise["campos"]["cest"]["situacao"] == "NAO_APLICAVEL_CONFIRMADO"
    assert analise["campos"]["origem"]["valor"] == "0"
    assert analise["gtin"]["valor_nfe"] == "SEM GTIN"
    assert analise["gtin_tributavel"]["valor_nfe"] is None, "não copiar cEAN em cEANTrib"
    assert not analise["apto_emissao"]


def test_integracao_fiscal_mostra_pendencias_sem_alterar_venda(fiscal):
    db, _, _, _, _ = fiscal
    produto = db.get(ProdutoDB, 1)
    produto.origem, produto.codigo_barras, produto.codigo_interno = "9", "4006381333931", "4006381333931"
    db.commit()
    consultas = []
    def sql(_conn, _cursor, statement, *_):
        consultas.append(statement.lstrip().split()[0].upper())
    with patch.object(db, "commit", side_effect=AssertionError("não gravar")), \
         patch.object(db, "flush", side_effect=AssertionError("não gravar")), \
         patch("urllib.request.urlopen", side_effect=AssertionError("sem rede")):
        event.listen(db.bind, "before_cursor_execute", sql)
        try:
            resposta = preparar(fiscal)
        finally:
            event.remove(db.bind, "before_cursor_execute", sql)
    assert resposta.status_code == 200
    data = resposta.json()
    assert {"ORIGEM_MERCADORIA", "GTIN_CODIGO_INTERNO_SEM_COMPROVACAO", "GTIN_TRIBUTAVEL_AUSENTE",
            "UNIDADE_TRIBUTAVEL_PENDENTE", "DESCRICAO_FISCAL_PENDENTE"} <= codigos(data)
    assert set(consultas) == {"SELECT"}
    assert data["itens"][0]["descricao"] == "Descrição congelada da venda"
    assert Decimal(data["itens"][0]["preco_unitario"]) == 100
    assert not data["apto_transmissao"]


def test_hash_consultivo_observa_mudanca_barcode(fiscal):
    db, _, _, _, _ = fiscal
    antes = preparar(fiscal).json()["referencia_preparacao"]
    db.get(ProdutoDB, 1).codigo_barras = "4006381333931"
    db.commit()
    depois = preparar(fiscal).json()["referencia_preparacao"]
    assert depois != antes
