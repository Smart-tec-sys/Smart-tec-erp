"""Regressoes da identificacao municipal do tomador da NFS-e."""
import pytest
from lxml import etree

from app.schemas.fiscal_nfse import ParteNfse
from app.services.fiscal_nfse_dps import NS, _endereco_tomador


def _endereco(**dados):
    prestador = ParteNfse(cidade="SAO PAULO", uf="SP", municipio_codigo_ibge="3550308")
    campos = dict(cidade="São Paulo", uf="SP", cep="01001-000",
                  logradouro="Rua de Ensaio", numero="1", bairro="Centro")
    campos.update(dados)
    tomador = ParteNfse(**campos)
    elemento = etree.Element(etree.QName(NS, "toma"))
    pendencias = []
    _endereco_tomador(elemento, tomador, prestador, pendencias)
    codigo = elemento.findtext("n:end/n:endNac/n:cMun", namespaces={"n": NS})
    return codigo, pendencias


@pytest.mark.parametrize("cidade,uf", [
    ("São Paulo", "SP"),
    ("são paulo", "sp"),
    ("  SAO PAULO  ", "SP"),
])
def test_municipio_equivalente_sem_acentos(cidade, uf):
    assert _endereco(cidade=cidade, uf=uf) == ("3550308", [])


@pytest.mark.parametrize("dados", [
    {"cidade": "Campinas"},
    {"uf": "RJ"},
    {"uf": " "},
    {"cidade": None},
    {"cep": "123"},
    {"logradouro": None},
    {"numero": None},
    {"bairro": None},
])
def test_municipio_ou_endereco_nao_confirmado_bloqueia(dados):
    codigo, pendencias = _endereco(**dados)
    assert codigo is None
    assert pendencias


def test_ibge_proprio_do_tomador_tem_precedencia():
    assert _endereco(cidade="Campinas", municipio_codigo_ibge="3509502") == ("3509502", [])
