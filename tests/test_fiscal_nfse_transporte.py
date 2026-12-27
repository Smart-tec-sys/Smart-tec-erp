"""Transporte HTTP SEFIN: somente GET, conexão TLS simulada, sem banco."""
import json
import ssl
import unittest
from unittest.mock import MagicMock, patch

from app.services import fiscal_nfse_transporte as t

IDENT = "1" * 42
CHAVE = "2" * 50


class TestTransporteRestrito(unittest.TestCase):
    def setUp(self):
        self.contexto = MagicMock(check_hostname=True, verify_mode=ssl.CERT_REQUIRED)
        self.http = MagicMock()
        self.cliente = self.http.return_value
        self.cliente.sock.version.return_value = "TLSv1.3"
        self.cliente.sock.getpeercert.return_value = {"subject": "servidor sintético"}
        self.resposta = self.cliente.getresponse.return_value.__enter__.return_value
        self.resposta.status = 404
        self.resposta.getheader.side_effect = {
            "Content-Type": "application/json", "Content-Encoding": "identity",
        }.get
        self.resposta.read.return_value = b'{"tipoAmbiente":2,"erros":[{"codigo":"E0001","descricao":"NAO_EXIBIR"}]}'
        p = patch.object(t.http.client, "HTTPSConnection", self.http)
        p.start()
        self.addCleanup(p.stop)

    def test_sondagem_sem_documento_e_reconhecimento_da_rota(self):
        self.resposta.status = 400
        self.resposta.read.return_value = b'{"errors":{"dpsXmlGZipB64":["required"]}}'
        r = t.sondar_emissao(self.contexto, t.BASES_TESTE[1])
        self.assertTrue(t.rota_reconhecida(r))
        self.cliente.request.assert_called_once_with(
            "POST", t.BASES_TESTE[1] + "/nfse", body=b"{}",
            headers={"Accept": "application/json", "Accept-Encoding": "identity",
                     "Connection": "close", "Content-Type": "application/json"})
        self.assertFalse(t.rota_reconhecida(t.RespostaLeitura(404, r.dados)))
        self.assertFalse(t.rota_reconhecida(t.RespostaLeitura(400, {"error": "generic"})))
        with self.assertRaises(ValueError):
            t.sondar_emissao(self.contexto, "https://example.invalid")

    def test_sondagem_rejeita_redirect_e_nao_reenvia(self):
        self.resposta.status = 302
        r = t.sondar_emissao(self.contexto, t.BASES_TESTE[0])
        self.assertFalse(t.rota_reconhecida(r))
        self.cliente.request.assert_called_once()
        self.resposta.read.assert_not_called()

    def test_get_dps_duas_bases_sem_post(self):
        for base in t.BASES_TESTE:
            resposta = t.consultar_dps(self.contexto, base, IDENT)
            resumo = t.resumo_sondagem(base, IDENT, resposta)
            self.assertEqual(resumo, dict(base=base, codigo_http=404,
                                          estado="ERRO_FISCAL", codigos_erro=["E0001"]))
        self.assertEqual(self.http.call_count, 2)
        for call, base in zip(self.cliente.request.call_args_list, t.BASES_TESTE):
            self.assertEqual(call.args, ("GET", f"{base}/dps/{IDENT}"))
            self.assertNotIn("body", call.kwargs)
        self.assertEqual(self.cliente.close.call_count, 2)
        self.http.assert_called_with(t.HOST_SEFIN_TESTE, 443, context=self.contexto, timeout=t.TIMEOUT_TLS)

    def test_get_nfse_por_chave_sem_expor_documento(self):
        self.resposta.status = 200
        self.resposta.read.return_value = b'{"nfseXmlGZipB64":"FICTICIO"}'
        r = t.consultar_nfse(self.contexto, t.BASES_TESTE[0], CHAVE)
        self.assertEqual(r.codigo_http, 200)
        self.cliente.request.assert_called_once_with(
            "GET", t.BASES_TESTE[0] + "/nfse/" + CHAVE,
            headers={"Accept": "application/json", "Accept-Encoding": "identity", "Connection": "close"})
        self.assertEqual(r.dados, {"nfseXmlGZipB64": "FICTICIO"})

    def test_bloqueia_destino_e_contexto_arbitrarios(self):
        for base, ident in (("/v2", IDENT), ("https://example.invalid", IDENT),
                            (t.BASES_TESTE[0], "../nfse"), (t.BASES_TESTE[0], "DPS" + IDENT)):
            with self.assertRaises(ValueError):
                t.consultar_dps(self.contexto, base, ident)
        self.contexto.check_hostname = False
        with self.assertRaises(ValueError):
            t.consultar_dps(self.contexto, t.BASES_TESTE[0], IDENT)
        self.http.assert_not_called()

    def test_redirect_sem_seguir_e_timeout_sem_repetir(self):
        self.resposta.status = 302
        r = t.consultar_dps(self.contexto, t.BASES_TESTE[0], IDENT)
        self.assertEqual(r.codigo_http, 302)
        self.assertIsNone(r.dados)
        self.resposta.read.assert_not_called()
        self.cliente.request.assert_called_once()
        self.cliente.connect.side_effect = TimeoutError("NAO_EXIBIR")
        r = t.consultar_dps(self.contexto, t.BASES_TESTE[0], IDENT)
        self.assertIsNone(r.codigo_http)
        self.assertEqual(self.cliente.request.call_count, 1)

    def test_json_invalido_duplicado_e_limites(self):
        for corpo in (b"html", b'{"a":1,"a":2}', b"a" * (t.MAX_BODY + 1), b"[]"):
            with self.subTest(corpo=corpo[:20]):
                self.resposta.read.return_value = corpo
                r = t.consultar_dps(self.contexto, t.BASES_TESTE[0], IDENT)
                self.assertEqual(r.codigo_http, 404)
                self.assertIsNone(r.dados)
        self.resposta.read.assert_called_with(t.MAX_BODY + 1)

    def test_json_sem_identidade_nao_confirma_ambiente_e_rejeicao(self):
        base = t.BASES_TESTE[0]
        for obj in ({"tipoAmbiente": 1, "erros": [{"codigo": "E0001"}]},
                    {"tipoAmbiente": 2, "idDps": "DPS" + "3" * 42, "erros": [{"codigo": "E0001"}]},
                    {"tipoAmbiente": 2, "erros": [{"codigo": "texto sensível"}]}):
            r = t.resumo_sondagem(base, IDENT, t.RespostaLeitura(404, obj))
            self.assertEqual(r["estado"], "JSON_RECEBIDO")
            self.assertEqual(r["codigos_erro"], [])
        r = t.resumo_sondagem(base, IDENT, t.RespostaLeitura(200, {
            "tipoAmbiente": 2, "idDps": "DPS" + IDENT, "chaveAcesso": CHAVE}))
        self.assertEqual(r["estado"], "POSSIVEL_NFSE")
        self.assertNotIn(CHAVE, json.dumps(r))
        self.assertNotIn(IDENT, json.dumps(r))
