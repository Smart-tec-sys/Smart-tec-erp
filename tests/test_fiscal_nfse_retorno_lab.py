import base64
import gzip
import json

import pytest
from lxml import etree

from app.services.fiscal_nfse_assinatura_lab import assinar_xml_laboratorio, verificar_xml_laboratorio
from app.services.fiscal_nfse_retorno_lab import (
    COMPATIVEL, REJEICAO, CONSULTA, MAX_XML, MAX_BODY, NS,
    classificar_retorno, dps_sintetica, executar_ensaio, retorno_sintetico,
)


@pytest.fixture(scope="module")
def resposta():
    xml, id_dps = dps_sintetica()
    assinado, _ = assinar_xml_laboratorio(xml, algoritmo="RSA_SHA256")
    return retorno_sintetico(assinado, id_dps), id_dps


def test_ensaio_completo():
    assert executar_ensaio() is True


@pytest.mark.parametrize("alg,errado", [("RSA_SHA1", "RSA_SHA256"), ("RSA_SHA256", "RSA_SHA1")])
def test_perfis_separados_e_adulteracao(alg, errado):
    xml, _ = dps_sintetica()
    assinado, cert = assinar_xml_laboratorio(xml, algoritmo=alg)
    assert verificar_xml_laboratorio(assinado, cert, algoritmo=alg)
    with pytest.raises(ValueError):
        verificar_xml_laboratorio(assinado, cert, algoritmo=errado)
    with pytest.raises(ValueError):
        verificar_xml_laboratorio(assinado.replace(b"1.00", b"2.00", 1), cert, algoritmo=alg)


def _body(obj):
    return json.dumps(obj).encode()


def test_identidade_rejeicao_e_sem_reenvio(resposta):
    obj, ident = resposta
    assert classificar_retorno(201, _body(obj), ident) == COMPATIVEL
    rej = {"tipoAmbiente": 2, "idDPS": ident, "erros": [{"codigo": "LAB_ERRO"}]}
    assert classificar_retorno(400, _body(rej), ident) == REJEICAO
    for alteracao in ({"tipoAmbiente": 1}, {"tipoAmbiente": True}, {"idDps": "outro"},
                     {"idDPS": "outro"}, {"chaveAcesso": "1"*50}, {"erros": [{}]},
                     {"nfseXmlGZipB64": "%%%%"}, {"nfseXmlGZipB64": ""}):
        assert classificar_retorno(201, _body({**obj, **alteracao}), ident) == CONSULTA
    for code in (None, 200, 401, 403, 404, 409, 429, 500, 503):
        assert classificar_retorno(code, _body(obj), ident) == CONSULTA
    assert classificar_retorno(400, _body({**rej, "idDPS": "outro"}), ident) == CONSULTA
    assert classificar_retorno(400, _body({**rej, "erros": []}), ident) == CONSULTA


def test_pacote_limitado_e_xml_invalido(resposta):
    obj, ident = resposta
    xml = gzip.decompress(base64.b64decode(obj["nfseXmlGZipB64"]))
    root = etree.fromstring(xml)
    data = root.find(".//{%s}infDPS" % NS)
    data.find("{%s}tpAmb" % NS).text = "1"
    for payload in (gzip.compress(b"x" * (MAX_XML+1)),
                    gzip.compress(xml) + gzip.compress(xml),
                    gzip.compress(xml)[:-1],
                    gzip.compress(b'<!DOCTYPE NFSe [<!ENTITY x SYSTEM "file:///dev/null">]>' + xml),
                    gzip.compress(etree.tostring(root)),
                    gzip.compress(xml.replace(b'versao="1.02"', b'versao="1.01"', 1))):
        assert classificar_retorno(201, _body({**obj, "nfseXmlGZipB64": base64.b64encode(payload).decode()}), ident) == CONSULTA
    assert classificar_retorno(201, b"x" * (MAX_BODY+1), ident) == CONSULTA
    assert classificar_retorno(201, b"not json", ident) == CONSULTA
    assert classificar_retorno(201, b'{"tipoAmbiente":1,' + _body(obj)[1:], ident) == CONSULTA
