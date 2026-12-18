from app.services.fiscal_nfe_preenchimento import municipio_cadastrado, pagamento_cadastrado


def test_municipio_somente_se_cidade_uf_e_codigo_coincidem():
    endereco = {"cidade": "São Paulo", "uf": "SP", "codigo_municipio": "3550308"}
    assert municipio_cadastrado({"cidade": "SAO PAULO", "estado": "SP"}, endereco) == "3550308"
    assert municipio_cadastrado({"cidade": "Santo André", "estado": "SP"}, endereco) is None
    assert municipio_cadastrado({"cidade": "São Paulo", "estado": "RJ"}, endereco) is None
    assert municipio_cadastrado({"cidade": "São Paulo", "estado": "SP"}, {**endereco, "codigo_municipio": "1234567"}) is None


def test_pagamento_dinheiro_salvo_conciliado():
    r = pagamento_cadastrado("AVISTA", [{"nome": "Dinheiro", "valor": "3367.21"}], "3367.21")
    assert r["tipo"] == "01" and r["condicao"] == "0"


def test_cartao_generico_nao_presume_credito():
    parcelas = [{"nome": "Cartão", "valor": "1122.40"}, {"nome": "Cartão", "valor": "1122.40"},
                {"nome": "Cartão", "valor": "1122.41"}]
    r = pagamento_cadastrado("PARCELADO", parcelas, "3367.21")
    assert r["tipo"] is None and r["condicao"] == "1"
    assert r["formas"] == ["Cartão"]
    for p in parcelas:
        p["nome"] = "Cartão de crédito"
    assert pagamento_cadastrado("PARCELADO", parcelas, "3367.21")["tipo"] == "03"


def test_parcelas_divergentes_mistas_ou_ausentes_nao_inferem_pagamento():
    assert pagamento_cadastrado("AVISTA", [{"nome": "Dinheiro", "valor": "10"}], "11")["condicao"] is None
    assert pagamento_cadastrado("AVISTA", [], "10")["tipo"] is None
    assert pagamento_cadastrado("PARCELADO", [{"nome": "Dinheiro", "valor": "5"},
          {"nome": "Cartão de crédito", "valor": "5"}], "10")["tipo"] is None
    assert pagamento_cadastrado("AVISTA", [{"nome": "Dinheiro", "valor": "NaN"}], "10")["tipo"] is None


def test_pix_generico_nao_presume_tipo_e_pix_estatico_explicito_conciliado():
    for nome in ("Pix", "Pix dinâmico", "Pix QR Code dinâmico"):
        r = pagamento_cadastrado("AVISTA", [{"nome": nome, "valor": "100"}], "100")
        assert r["tipo"] is None and r["condicao"] == "0" and r["formas"] == [nome]
    for nome in ("Pix estático", "Pix por chave", "Pix QR Code estático"):
        r = pagamento_cadastrado("AVISTA", [{"nome": nome, "valor": "100"}], "100")
        assert r["tipo"] == "20" and r["condicao"] == "0"
    assert pagamento_cadastrado("AVISTA", [{"nome": "Pix estático", "valor": "99"}], "100")["tipo"] is None
    assert pagamento_cadastrado("PARCELADO", [{"nome": "Pix estático", "valor": "50"}] * 2, "100")["tipo"] is None
