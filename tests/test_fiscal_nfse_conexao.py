"""Exclusivamente A1 sintético, banco descartável e comunicação TLS simulada."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
import ssl
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from sqlalchemy.engine import make_url

from app.models.empresa import EmpresaDB
from app.models.empresa_usuario import EmpresaUsuarioDB
from app.models.usuario import UsuarioDB
from app.models.fiscal_nfse_controle import DpsLocalDB, NumeracaoDpsDB
from app.models.pedido import PedidoDB
from app.services import fiscal_nfse_conexao as conexao
from app.services.fiscal_cofre_a1 import proteger_a1
from app.services.fiscal_cofre_a1_repository import guardar_envelope_cifrado
from app.tenant.context import TenantContext, TenantOrigin
from test_fiscal_infra import infra, a1  # noqa: F401
from test_fiscal_preparacao import fiscal  # noqa: F401

ROTA = "/fiscal/nfse/diagnostico-conexao"
CONFIRMACAO = {"confirmacao_teste_conexao": True}


class KmsSintetico:
    """DEK em memória, somente para exercitar a cifragem do envelope de teste."""
    def envelopar(self, dek, *, contexto):
        self.dek = dek
        self.contexto = contexto
        return "kms-sintetico", b"x" * 32

    def desenvelopar(self, key_id, wrapped, *, contexto):
        assert key_id == "kms-sintetico" and wrapped == b"x" * 32
        assert contexto == self.contexto
        return self.dek


@pytest.fixture
def diagnostico(infra, a1, monkeypatch):
    db, _, tenant, _, _ = infra
    pfx, *_ = a1
    kms = KmsSintetico()
    guardar_envelope_cifrado(db, tenant, proteger_a1(tenant.empresa_id, pfx, b"senha-sintetica", kms))
    monkeypatch.setenv("SMARTTEC_ENV", "staging")
    monkeypatch.setenv("SMARTTEC_NFSE_HOMOLOGACAO_CONTROLE", "1")
    monkeypatch.setenv("SMARTTEC_NFSE_HOMOLOGACAO_CONEXAO", "1")
    monkeypatch.setenv("SMARTTEC_NFSE_HOMOLOGACAO_EMPRESA_ID", "1")
    monkeypatch.delenv(conexao.FLAG_CONSULTA_MUNICIPAL, raising=False)
    monkeypatch.setattr(conexao, "_banco_autorizado", lambda db: True)
    monkeypatch.setattr(conexao, "importacao_empresa_disponivel", lambda tenant: True)
    if not hasattr(conexao.os, "memfd_create"):
        monkeypatch.setattr(
            conexao.os, "memfd_create",
            Mock(side_effect=AssertionError("Memfd real proibido no teste")),
            raising=False,
        )
        monkeypatch.setattr(
            conexao, "_contexto_tls",
            Mock(side_effect=lambda pfx, senha: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)),
        )
    abertura = Mock(return_value=kms)
    monkeypatch.setattr(conexao, "criar_provedor_kms_empresa", abertura)
    tls = Mock()
    monkeypatch.setattr(conexao, "_testar_tls", tls)
    # Qualquer tentativa de rede fiscal real deve falhar o teste.
    monkeypatch.setattr(conexao.socket, "create_connection", Mock(side_effect=AssertionError("Rede proibida")))
    return infra, abertura, tls


@pytest.mark.parametrize("tls_ok", [True, False])
def test_diagnostico_real_cofre_sintetico_sem_dps(diagnostico, tls_ok):
    (db, _, _, _, client), abertura, tls = diagnostico
    if not tls_ok:
        tls.side_effect = TimeoutError("detalhe não deve aparecer")
    counts = [db.query(c).count() for c in (DpsLocalDB, NumeracaoDpsDB, PedidoDB)]
    resposta = client.post(ROTA, json=CONFIRMACAO)
    assert resposta.status_code == 200, resposta.text
    assert resposta.headers["cache-control"] == "no-store"
    dados = resposta.json()
    assert dados["empresa_id"] == 1 and dados["ambiente"] == "HOMOLOGACAO"
    assert dados["a1_validado"] is True and dados["tls_estabelecido"] is tls_ok
    assert dados["status"] == ("TLS_ESTABELECIDO" if tls_ok else "TLS_INDISPONIVEL")
    assert not any(dados[c] for c in ("credenciamento_verificado", "transmissao_habilitada", "dps_enviada"))
    assert dados["consulta_municipal"] == {"status": "DESABILITADA", "codigo_http": None}
    assert "senha" not in resposta.text and "detalhe" not in resposta.text
    assert counts == [db.query(c).count() for c in (DpsLocalDB, NumeracaoDpsDB, PedidoDB)]
    abertura.assert_called_once_with(1)
    tls.assert_called_once()
    assert tls.call_args.args[0].verify_mode == ssl.CERT_REQUIRED


@pytest.mark.parametrize("nome,valor", [
    ("SMARTTEC_ENV", "production"),
    ("SMARTTEC_NFSE_HOMOLOGACAO_CONTROLE", "0"),
    ("SMARTTEC_NFSE_HOMOLOGACAO_CONEXAO", "0"),
    ("SMARTTEC_NFSE_HOMOLOGACAO_EMPRESA_ID", "2"),
    ("SMARTTEC_NFSE_HOMOLOGACAO_EMPRESA_ID", ""),
])
def test_flags_bloqueiam_antes_cofre(diagnostico, monkeypatch, nome, valor):
    (db, _, _, _, client), abertura, tls = diagnostico
    monkeypatch.setenv(nome, valor)
    assert client.post(ROTA, json=CONFIRMACAO).status_code == 404
    abertura.assert_not_called()
    tls.assert_not_called()


@pytest.mark.parametrize("papel,ativo,status", [("USUARIO", True, "ATIVO"), ("ADMIN", False, "ATIVO"), ("OWNER", True, "INATIVO")])
def test_exige_admin_ativo(diagnostico, papel, ativo, status):
    (db, _, _, _, client), abertura, tls = diagnostico
    db.query(EmpresaUsuarioDB).update({"papel": papel, "ativo": ativo})
    db.get(UsuarioDB, 1).status = status
    db.commit()
    assert client.post(ROTA, json=CONFIRMACAO).status_code == 403
    abertura.assert_not_called()
    tls.assert_not_called()


@pytest.mark.parametrize("payload", [{}, {"confirmacao_teste_conexao": False}, {"confirmacao_teste_conexao": True, "url": "https://example.invalid"}])
def test_requer_confirmacao_sem_destino_arbitrario(diagnostico, payload):
    (*_, client), abertura, tls = diagnostico
    assert client.post(ROTA, json=payload).status_code == 422
    abertura.assert_not_called()
    tls.assert_not_called()


def test_cnpj_divergente_bloqueia_tls(diagnostico):
    (db, _, _, _, client), abertura, tls = diagnostico
    db.get(EmpresaDB, 1).documento = "11444777000161"
    db.commit()
    resposta = client.post(ROTA, json=CONFIRMACAO)
    assert resposta.status_code == 422
    assert "11444777" not in resposta.text
    tls.assert_not_called()


def test_revogacao_bloqueia_tls(diagnostico, a1):
    (*_, client), abertura, tls = diagnostico
    _, leaf, root_key, root, crl_path = a1
    now = datetime.now(timezone.utc)
    revogado = x509.RevokedCertificateBuilder().serial_number(leaf.serial_number).revocation_date(now-timedelta(minutes=5)).build()
    crl = (x509.CertificateRevocationListBuilder().issuer_name(root.subject)
           .last_update(now-timedelta(minutes=10)).next_update(now+timedelta(days=1))
           .add_revoked_certificate(revogado).sign(root_key, hashes.SHA256()))
    crl_path.write_bytes(crl.public_bytes(serialization.Encoding.PEM))
    assert client.post(ROTA, json=CONFIRMACAO).status_code in (422, 503)
    tls.assert_not_called()


def test_origem_e_empresa_bloqueadas(diagnostico):
    (db, _, _, _, _), abertura, tls = diagnostico
    assert not conexao.disponivel(db, TenantContext(1, 1, TenantOrigin.EXPLICIT_TEST))
    assert not conexao.disponivel(db, TenantContext(2, 1))
    abertura.assert_not_called()
    tls.assert_not_called()


@pytest.mark.parametrize("url,esperado", [
    (f"postgresql://user@{conexao.HOST}/{conexao.BANCO}", True),
    (f"postgresql://user@outro/{conexao.BANCO}", False),
    (f"postgresql://user@{conexao.HOST}/producao", False),
    ("sqlite://", False),
])
def test_bind_exato(url, esperado):
    db = SimpleNamespace(get_bind=lambda: SimpleNamespace(url=make_url(url)))
    assert conexao._banco_autorizado(db) is esperado


def test_tls_host_fixo_sem_http(monkeypatch):
    socket = MagicMock()
    contexto = MagicMock(check_hostname=True, verify_mode=ssl.CERT_REQUIRED)
    tls = contexto.wrap_socket.return_value.__enter__.return_value
    tls.version.return_value = "TLSv1.3"
    tls.getpeercert.return_value = {"subject": "servidor sintético"}
    connect = Mock(return_value=socket)
    monkeypatch.setattr(conexao.socket, "create_connection", connect)
    conexao._testar_tls(contexto)
    connect.assert_called_once_with((conexao.HOST_SEFIN_TESTE, 443), timeout=conexao.TIMEOUT_TLS)
    contexto.wrap_socket.assert_called_once_with(socket.__enter__.return_value, server_hostname=conexao.HOST_SEFIN_TESTE)
    assert not tls.send.called and not tls.sendall.called and not tls.write.called
    socket.__exit__.assert_called_once()
    contexto.check_hostname = False
    with pytest.raises(ValueError):
        conexao._testar_tls(contexto)
    assert connect.call_count == 1


@pytest.fixture
def consulta(diagnostico, monkeypatch):
    (db, _, _, _, _), abertura, tls = diagnostico
    db.get(EmpresaDB, 1).configuracoes = {"fiscal_v1": {
        "endereco": {"codigo_municipio": "3550308"},
    }}
    db.commit()
    monkeypatch.setenv(conexao.FLAG_CONSULTA_MUNICIPAL, "1")
    http = MagicMock()
    cliente = http.return_value
    cliente.sock.version.return_value = "TLSv1.3"
    cliente.sock.getpeercert.return_value = {"subject": "Servidor sintético"}
    resposta = cliente.getresponse.return_value.__enter__.return_value
    resposta.status = 200
    resposta.getheader.side_effect = lambda chave: {
        "Content-Type": "application/json",
        "Content-Encoding": "identity",
    }.get(chave)
    resposta.read.return_value = b'{"parametrosSinteticos":"NAO_EXIBIR"}'
    monkeypatch.setattr(conexao.http.client, "HTTPSConnection", http)
    return diagnostico, http, resposta


def test_consulta_get_apenas_municipio_com_mesmo_a1_sem_gravacao(consulta):
    ((db, _, _, _, client), abertura, tls), http, externa = consulta
    counts = [db.query(c).count() for c in (DpsLocalDB, NumeracaoDpsDB, PedidoDB)]
    r = client.post(ROTA, json=CONFIRMACAO)
    assert r.status_code == 200, r.text
    dados = r.json()
    assert dados["consulta_municipal"] == {"status": "JSON_RECEBIDO", "codigo_http": 200}
    assert dados["tls_estabelecido"] is True
    assert dados["credenciamento_verificado"] is False
    assert dados["transmissao_habilitada"] is False and dados["dps_enviada"] is False
    assert "NAO_EXIBIR" not in r.text and "parametrosSinteticos" not in r.text
    assert counts == [db.query(c).count() for c in (DpsLocalDB, NumeracaoDpsDB, PedidoDB)]
    http.assert_called_once_with(conexao.HOST_ADN_TESTE, 443,
                                 context=tls.call_args.args[0], timeout=conexao.TIMEOUT_TLS)
    http.return_value.request.assert_called_once_with(
        "GET", "/parametrizacao/3550308/convenio",
        headers={"Accept": "application/json", "Accept-Encoding": "identity", "Connection": "close"},
    )
    externa.read.assert_called_once_with(conexao.MAX_CONVENIO_BYTES + 1)
    http.return_value.close.assert_called_once()
    abertura.assert_called_once_with(1)


@pytest.mark.parametrize("status", [301, 401, 403, 404, 429, 500])
def test_http_nao_ok_nao_le_corpo_nem_segue_redirecionamento(consulta, status):
    ((_, _, _, _, client), _, _), http, externa = consulta
    externa.status = status
    r = client.post(ROTA, json=CONFIRMACAO)
    assert r.status_code == 200, r.text
    assert r.json()["consulta_municipal"] == {"status": "HTTP_NAO_OK", "codigo_http": status}
    externa.read.assert_not_called()
    http.return_value.request.assert_called_once()
    http.return_value.close.assert_called_once()
    assert not r.json()["credenciamento_verificado"]


@pytest.mark.parametrize("conteudo,tipo", [
    (b"<html></html>", "text/html"), (b"{}", "application/json"),
    (b"[]", "application/json"), (b"null", "application/json"),
    (b"{malformado", "application/json"), pytest.param(b"x" * (conexao.MAX_CONVENIO_BYTES + 1), "application/json", id="acima-do-limite"),
])
def test_resposta_nao_comprovada(consulta, conteudo, tipo):
    ((_, _, _, _, client), _, _), http, externa = consulta
    externa.read.return_value = conteudo
    externa.getheader.side_effect = lambda chave: tipo if chave == "Content-Type" else "identity"
    r = client.post(ROTA, json=CONFIRMACAO)
    assert r.json()["consulta_municipal"] == {"status": "RESPOSTA_INCOMPATIVEL", "codigo_http": 200}
    assert not r.json()["credenciamento_verificado"]
    http.return_value.close.assert_called_once()


def test_falha_transporte_sem_expor_detalhe(consulta):
    ((_, _, _, _, client), _, _), http, _ = consulta
    http.return_value.connect.side_effect = TimeoutError("NAO_EXIBIR")
    r = client.post(ROTA, json=CONFIRMACAO)
    assert r.json()["consulta_municipal"] == {"status": "SEM_RESPOSTA", "codigo_http": None}
    assert "NAO_EXIBIR" not in r.text
    http.return_value.request.assert_not_called()
    http.return_value.close.assert_called_once()


@pytest.mark.parametrize("condicao,esperado", [
    ("flag", "DESABILITADA"), ("municipio", "MUNICIPIO_PENDENTE"), ("tls", "TLS_PENDENTE"),
])
def test_nao_consulta_sem_habilitacao_municipio_tls(consulta, monkeypatch, condicao, esperado):
    ((db, _, _, _, client), _, tls), http, _ = consulta
    if condicao == "flag":
        monkeypatch.delenv(conexao.FLAG_CONSULTA_MUNICIPAL)
    elif condicao == "municipio":
        db.get(EmpresaDB, 1).configuracoes = {}
        db.commit()
    else:
        tls.side_effect = OSError()
    r = client.post(ROTA, json=CONFIRMACAO)
    assert r.status_code == 200, r.text
    assert r.json()["consulta_municipal"] == {"status": esperado, "codigo_http": None}
    http.assert_not_called()


def test_consulta_proibida_em_producao(consulta, monkeypatch):
    ((_, _, _, _, client), abertura, tls), http, _ = consulta
    monkeypatch.setenv("SMARTTEC_ENV", "production")
    assert client.post(ROTA, json=CONFIRMACAO).status_code == 404
    abertura.assert_not_called()
    tls.assert_not_called()
    http.assert_not_called()


def test_municipio_injetado_e_contexto_inseguro_nao_abrem_conexao(monkeypatch):
    http = Mock()
    monkeypatch.setattr(conexao.http.client, "HTTPSConnection", http)
    ssl_contexto = MagicMock(check_hostname=False, verify_mode=ssl.CERT_NONE)
    for municipio in ("3550308", "3550308/../../nfse", "0000000"):
        with pytest.raises(ValueError):
            conexao._consultar_municipio(ssl_contexto, municipio)
    http.assert_not_called()


ROTA_DPS = "/fiscal/nfse/consultar-dps-homologacao"
CONSULTA_DPS = {"serie": 1, "numero": 1, "confirmacao_consulta_homologacao": True}


@pytest.mark.parametrize("codigo", [200, 301, 400, 401, 403, 404, 405, 429, 500])
def test_head_dps_sem_envio_reserva_ou_confirmacao_de_disponibilidade(consulta, monkeypatch, codigo):
    ((db, _, _, _, client), abertura, tls), http, externa = consulta
    monkeypatch.setenv(conexao.FLAG_CONSULTA_DPS, "1")
    externa.status = codigo
    counts = [db.query(c).count() for c in (DpsLocalDB, NumeracaoDpsDB, PedidoDB)]
    r = client.post(ROTA_DPS, json=CONSULTA_DPS)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    assert r.json() == {"empresa_id": 1, "ambiente": "HOMOLOGACAO", "serie": 1, "numero": "1",
                        "status": "HTTP_RECEBIDO", "codigo_http": codigo,
                        "disponibilidade_confirmada": False, "dps_enviada": False, "numero_reservado": False,
                         "sondagens_rotas": []}
    assert counts == [db.query(c).count() for c in (DpsLocalDB, NumeracaoDpsDB, PedidoDB)]
    http.assert_called_once()
    host, port = http.call_args.args
    assert (host, port) == (conexao.HOST_SEFIN_TESTE, 443)
    assert http.call_args.kwargs["context"].check_hostname
    cnpj = conexao._documento(db.get(EmpresaDB, 1).documento)
    http.return_value.request.assert_called_once_with(
        "HEAD", "/SefinNacional/dps/35503082" + cnpj + "00001" + "000000000000001",
        headers={"Connection": "close"},
    )
    externa.read.assert_not_called()
    http.return_value.close.assert_called_once()
    abertura.assert_called_once_with(1)
    tls.assert_not_called()
    assert cnpj not in r.text


@pytest.mark.parametrize("flag,valor", [(conexao.FLAG_CONSULTA_DPS, "0"),
                                        ("SMARTTEC_ENV", "production"),
                                        ("SMARTTEC_NFSE_HOMOLOGACAO_EMPRESA_ID", "2")])
def test_head_dps_bloqueado_fora_escopo(consulta, monkeypatch, flag, valor):
    ((_, _, _, _, client), abertura, tls), http, _ = consulta
    monkeypatch.setenv(conexao.FLAG_CONSULTA_DPS, "1")
    monkeypatch.setenv(flag, valor)
    assert client.post(ROTA_DPS, json=CONSULTA_DPS).status_code == 404
    abertura.assert_not_called()
    http.assert_not_called()


@pytest.mark.parametrize("payload", [
    {"serie": 0}, {"serie": 50000}, {"numero": 0}, {"numero": 10**15},
    {"numero": "1"}, {"confirmacao_consulta_homologacao": False}, {"url": "https://example.invalid"},
    {"cnpj": "11222333000181"},
])
def test_head_dps_rejeita_entradas_invalidas(consulta, monkeypatch, payload):
    ((_, _, _, _, client), abertura, _), http, _ = consulta
    monkeypatch.setenv(conexao.FLAG_CONSULTA_DPS, "1")
    assert client.post(ROTA_DPS, json={**CONSULTA_DPS, **payload}).status_code == 422
    abertura.assert_not_called()
    http.assert_not_called()


def test_head_dps_exige_admin(consulta, monkeypatch):
    ((db, _, _, _, client), abertura, _), http, _ = consulta
    monkeypatch.setenv(conexao.FLAG_CONSULTA_DPS, "1")
    db.query(EmpresaUsuarioDB).update({"papel": "USUARIO"})
    db.commit()
    assert client.post(ROTA_DPS, json=CONSULTA_DPS).status_code == 403
    abertura.assert_not_called()
    http.assert_not_called()


def test_head_dps_timeout_sem_detalhes(consulta, monkeypatch):
    ((_, _, _, _, client), _, _), http, _ = consulta
    monkeypatch.setenv(conexao.FLAG_CONSULTA_DPS, "1")
    http.return_value.connect.side_effect = TimeoutError("NAO_EXIBIR")
    r = client.post(ROTA_DPS, json=CONSULTA_DPS)
    assert r.status_code == 200
    assert r.json()["status"] == "SEM_RESPOSTA" and r.json()["codigo_http"] is None
    assert r.json()["disponibilidade_confirmada"] is False
    assert "NAO_EXIBIR" not in r.text
    http.return_value.request.assert_not_called()
    http.return_value.close.assert_called_once()


ROTA_ALIQUOTA = "/fiscal/nfse/servicos/1/consultar-aliquota-homologacao"
CONSULTA_ALIQUOTA = {
    "codigo_tributacao_nacional": "140101", "desdobramento_municipal": "009",
    "competencia": "2026-12-25", "confirmacao_consulta_homologacao": True,
}


@pytest.fixture
def aliquota(consulta, monkeypatch):
    import json
    monkeypatch.setenv(conexao.FLAG_CONSULTA_ALIQUOTA, "1")
    diagnostico, http, resposta = consulta
    resposta.read.return_value = json.dumps({"mensagem": "NAO_EXIBIR_MENSAGEM", "aliquotas": {
        "14.01.01.009": [{"Incidencia": "SIM", "Aliq": 4.321, "DtIni": "2026-01-01T00:00:00", "DtFim": None}],
        "14.01.01.005": [{"Incidencia": "SIM", "Aliq": 2, "DtIni": "2026-01-01", "DtFim": None}],
    }}).encode()
    return consulta


def test_consulta_aliquota_reutiliza_cofre_adn_e_nao_grava(aliquota):
    from app.models.fiscal_servico import FiscalServicoDB
    ((db, _, _, _, client), abertura, tls), http, externa = aliquota
    counts = [db.query(c).count() for c in (FiscalServicoDB, DpsLocalDB, NumeracaoDpsDB, PedidoDB)]
    perfil = client.get("/fiscal/nfse/servicos/1").json()
    assert perfil["consulta_aliquota_disponivel"] is True
    assert perfil["estado"] == "NAO_CONFIGURADO"
    abertura.assert_not_called()
    http.assert_not_called()
    r = client.post(ROTA_ALIQUOTA, json=CONSULTA_ALIQUOTA)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    dados = r.json()
    assert dados["empresa_id"] == 1 and dados["servico_id"] == 1 and dados["ambiente"] == "HOMOLOGACAO"
    assert dados["municipio"] == "3550308" and dados["codigo_completo"] == "14.01.01.009"
    assert dados["competencia"] == "2026-12-25" and dados["codigo_http"] == 200
    assert dados["status"] == "PARAMETRO_ENCONTRADO"
    assert dados["parametro"] == {"incidencia":"SIM","aliquota_parametrizada":"4.321","vigencia_inicio":"2026-01-01","vigencia_fim":None}
    assert not any(dados[k] for k in ("classificacao_confirmada", "persistido", "dps_enviada"))
    assert counts == [db.query(c).count() for c in (FiscalServicoDB, DpsLocalDB, NumeracaoDpsDB, PedidoDB)]
    assert client.get("/fiscal/nfse/servicos/1").json()["estado"] == "NAO_CONFIGURADO"
    assert "NAO_EXIBIR_MENSAGEM" not in r.text
    http.assert_called_once()
    assert http.call_args.args == (conexao.HOST_ADN_TESTE, 443)
    assert http.call_args.kwargs["context"].check_hostname
    http.return_value.request.assert_called_once_with(
        "GET", "/parametrizacao/3550308/14.01.01.009/2026-12-25/aliquota",
        headers={"Accept": "application/json", "Accept-Encoding": "identity", "Connection": "close"},
    )
    externa.read.assert_called_once_with(conexao.MAX_CONVENIO_BYTES + 1)
    abertura.assert_called_once_with(1)
    tls.assert_not_called()


@pytest.mark.parametrize("codigo", [301, 400, 401, 403, 404, 429, 500])
def test_aliquota_sem_retorno_http_valido_nao_inventa_parametro(aliquota, codigo):
    ((_, _, _, _, client), _, _), http, externa = aliquota
    externa.status = codigo
    r = client.post(ROTA_ALIQUOTA, json=CONSULTA_ALIQUOTA)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "HTTP_NAO_OK" and r.json()["codigo_http"] == codigo
    assert r.json()["parametro"] is None
    externa.read.assert_not_called()
    http.return_value.request.assert_called_once()
    http.return_value.close.assert_called_once()


@pytest.mark.parametrize("body, status", [
    (b'{"aliquotas":{"14.01.01.005":[{"Aliq":5,"DtIni":"2026-01-01"}]}}', "SEM_PARAMETRO"),
    (b'{"aliquotas":{"14.01.01.009":[{"Aliq":5,"DtIni":"2027-01-01"}]}}', "SEM_PARAMETRO"),
    (b'{"aliquotas":{}}', "SEM_PARAMETRO"),
    (b'{"aliquotas":null}', "SEM_PARAMETRO"),
    (b'{"aliquotas":{"14.01.01.009":[{"Aliq":5,"DtIni":"2026-01-01","DtFim":"2026-12-24"}]}}', "SEM_PARAMETRO"),
    (b'{"aliquotas":{"14.01.01.009":[{"Aliq":-1,"DtIni":"2026-01-01"}]}}', "RESPOSTA_INCOMPATIVEL"),
    (b'{"aliquotas":{"14.01.01.009":[{"Aliq":101,"DtIni":"2026-01-01"}]}}', "RESPOSTA_INCOMPATIVEL"),
    (b'{"aliquotas":{"14.01.01.009":[{"Aliq":true,"DtIni":"2026-01-01"}]}}', "RESPOSTA_INCOMPATIVEL"),
    (b'{"aliquotas":{"14.01.01.009":[{"Aliq":5,"DtIni":"2026-01-01"},{"Aliq":4,"DtIni":"2026-06-01"}]}}', "RESPOSTA_INCOMPATIVEL"),
    (b'{"aliquotas":{"14.01.01.009":[{"Aliq":5,"DtIni":"2026-02-30"}]}}', "RESPOSTA_INCOMPATIVEL"),
    (b'{"aliquotas":{"14.01.01.009":[{"DtIni":"2026-01-01"}]}}', "RESPOSTA_INCOMPATIVEL"),
    (b'{"mensagem":"ok"}', "RESPOSTA_INCOMPATIVEL"),
])
def test_aliquota_apenas_codigo_e_vigencia_exatos(aliquota, body, status):
    ((_, _, _, _, client), _, _), _, externa = aliquota
    externa.read.return_value = body
    r = client.post(ROTA_ALIQUOTA, json=CONSULTA_ALIQUOTA)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == status
    assert r.json()["parametro"] is None


@pytest.mark.parametrize("aliq,esperado", [("null", None), ("0", "0")])
def test_aliquota_nao_converte_ausencia_em_zero(aliquota, aliq, esperado):
    ((_, _, _, _, client), _, _), _, externa = aliquota
    externa.read.return_value = ('{"aliquotas":{"14.01.01.009":[{"Incidencia":"NAO","Aliq":'+aliq+',"DtIni":"2026-01-01"}]}}').encode()
    r = client.post(ROTA_ALIQUOTA, json=CONSULTA_ALIQUOTA)
    assert r.status_code == 200, r.text
    assert r.json()["parametro"]["aliquota_parametrizada"] == esperado
    assert r.json()["parametro"]["incidencia"] == "NAO"
    assert not r.json()["classificacao_confirmada"]


@pytest.mark.parametrize("flag,valor", [(conexao.FLAG_CONSULTA_ALIQUOTA, "0"),
                                        ("SMARTTEC_ENV", "production"),
                                        ("SMARTTEC_NFSE_HOMOLOGACAO_EMPRESA_ID", "2")])
def test_aliquota_restrita_ao_ambiente_autorizado(aliquota, monkeypatch, flag, valor):
    ((_, _, _, _, client), abertura, _), http, _ = aliquota
    monkeypatch.setenv(flag, valor)
    assert client.get("/fiscal/nfse/servicos/1").json()["consulta_aliquota_disponivel"] is False
    assert client.post(ROTA_ALIQUOTA, json=CONSULTA_ALIQUOTA).status_code == 404
    abertura.assert_not_called()
    http.assert_not_called()


@pytest.mark.parametrize("payload,status", [
    ({"codigo_tributacao_nacional":"999999"},409),
    ({"desdobramento_municipal":"../"},422),
    ({"competencia":"2026-02-30"},409),
    ({"competencia":"2026-12"},422),
    ({"confirmacao_consulta_homologacao":False},422),
    ({"municipio":"1234567"},422),
])
def test_aliquota_nao_abre_cofre_com_dados_invalidos(aliquota, payload, status):
    ((_, _, _, _, client), abertura, _), http, _ = aliquota
    assert client.post(ROTA_ALIQUOTA, json={**CONSULTA_ALIQUOTA, **payload}).status_code == status
    abertura.assert_not_called()
    http.assert_not_called()


def test_aliquota_servico_inexistente_e_nao_admin_bloqueados(aliquota):
    ((db, _, _, _, client), abertura, _), http, _ = aliquota
    assert client.post(ROTA_ALIQUOTA.replace("/1/", "/999/"), json=CONSULTA_ALIQUOTA).status_code == 404
    db.query(EmpresaUsuarioDB).update({"papel": "USUARIO"})
    db.commit()
    assert client.get("/fiscal/nfse/servicos/1").json()["consulta_aliquota_disponivel"] is False
    assert client.post(ROTA_ALIQUOTA, json=CONSULTA_ALIQUOTA).status_code == 403
    abertura.assert_not_called()
    http.assert_not_called()


ROTA_LAB = "/fiscal/nfse/ensaio-assinatura-retorno"


def test_ensaio_local_sem_cofre_sem_rede_sem_reserva(diagnostico):
    (db, _, _, _, client), abertura, tls = diagnostico
    counts = [db.query(c).count() for c in (DpsLocalDB, NumeracaoDpsDB, PedidoDB)]
    resposta = client.post(ROTA_LAB, json={"confirmacao_ensaio_local": True})
    assert resposta.status_code == 200, resposta.text
    assert resposta.headers["cache-control"] == "no-store"
    dados = resposta.json()
    assert dados["empresa_id"] == 1 and dados["ambiente"] == "LABORATORIO"
    assert all(dados[k] is True for k in ("assinatura_sha1_lab", "assinatura_sha256_lab",
               "pacote_lab_validado", "retorno_compativel", "rejeicao_informada", "retorno_inconclusivo_bloqueado"))
    assert all(dados[k] is False for k in ("a1_real_utilizado", "dps_enviada", "nfse_autorizada", "persistido"))
    assert counts == [db.query(c).count() for c in (DpsLocalDB, NumeracaoDpsDB, PedidoDB)]
    abertura.assert_not_called()
    tls.assert_not_called()


def test_ensaio_local_protegido(diagnostico, monkeypatch):
    (db, _, _, _, client), abertura, tls = diagnostico
    assert client.post(ROTA_LAB, json={"confirmacao_ensaio_local": False}).status_code == 422
    assert client.post(ROTA_LAB, json={"confirmacao_ensaio_local": True, "xml": "externo"}).status_code == 422
    monkeypatch.setenv("SMARTTEC_ENV", "production")
    assert client.post(ROTA_LAB, json={"confirmacao_ensaio_local": True}).status_code == 404
    monkeypatch.setenv("SMARTTEC_ENV", "staging")
    db.query(EmpresaUsuarioDB).update({"papel": "USUARIO"})
    db.commit()
    assert client.post(ROTA_LAB, json={"confirmacao_ensaio_local": True}).status_code == 403
    abertura.assert_not_called()
    tls.assert_not_called()


def test_sondagem_get_requer_registro_local_antes_do_cofre(consulta, monkeypatch):
    ((_, _, _, _, client), abertura, _), http, _ = consulta
    monkeypatch.setenv(conexao.FLAG_CONSULTA_DPS, "1")
    r = client.post(ROTA_DPS, json={**CONSULTA_DPS, "sondar_rotas": True})
    assert r.status_code == 404
    abertura.assert_not_called()
    http.assert_not_called()


def test_sondagem_get_apenas_dps_local_e_mostra_metadados(consulta, monkeypatch):
    ((db, _, _, _, client), abertura, tls), http, externa = consulta
    from hashlib import sha256
    monkeypatch.setenv(conexao.FLAG_CONSULTA_DPS, "1")
    cnpj = conexao._documento(db.get(EmpresaDB, 1).documento)
    ident = "35503082" + cnpj + "00001" + "000000000000001"
    db.add(NumeracaoDpsDB(empresa_id=1, ambiente="HOMOLOGACAO", cnpj=cnpj,
                          municipio="3550308", serie=1, proximo_numero=2, usuario_id=1))
    db.flush()
    pedido = db.query(PedidoDB).filter_by(empresa_id=1).first()
    assert pedido is not None
    xml = b"FICTICIO-NAO-TRANSMITIR"
    db.add(DpsLocalDB(empresa_id=1, pedido_id=pedido.id, usuario_id=1, ambiente="HOMOLOGACAO",
                     cnpj=cnpj, municipio="3550308", serie=1, numero=1, identificador="DPS"+ident,
                     referencia_preparacao="a"*64, requisicao_hash="b"*64,
                     xml_sha256=sha256(xml).hexdigest(), xml=xml, total_servicos=1,
                     status="PREPARADA_LOCAL"))
    db.commit()
    externa.status = 404
    externa.read.return_value = b'{"tipoAmbiente":2,"erros":[{"codigo":"E0001","descricao":"NAO_EXIBIR"}]}'
    r = client.post(ROTA_DPS, json={**CONSULTA_DPS, "sondar_rotas": True})
    assert r.status_code == 200, r.text
    assert r.json()["sondagens_rotas"] == [
        {"base": base, "codigo_http": 404, "estado": "ERRO_FISCAL", "codigos_erro": ["E0001"]}
        for base in ("/SefinNacional", "/API/SefinNacional")
    ]
    assert r.json()["disponibilidade_confirmada"] is False
    assert r.json()["dps_enviada"] is False
    assert r.json()["numero_reservado"] is False
    assert "NAO_EXIBIR" not in r.text and ident not in r.text and cnpj not in r.text
    assert [c.args for c in http.return_value.request.call_args_list] == [
        ("GET", base + "/dps/" + ident) for base in ("/SefinNacional", "/API/SefinNacional")
    ]
    assert db.query(NumeracaoDpsDB).one().proximo_numero == 2
    assert bytes(db.query(DpsLocalDB).one().xml) == xml
    abertura.assert_called_once_with(1)
    tls.assert_not_called()
