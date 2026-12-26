"""DPS nacional 1.02: validação XSD, exclusivamente de teste.

Prévia descartável e montagem local separadas. A persistência da DPS local
com numeração de homologação é responsabilidade de fiscal_nfse_controle.
Nenhum parâmetro tributário de produção é presumido; não há envio.
"""
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata
from zoneinfo import ZoneInfo

from lxml import etree

from app.schemas.fiscal_nfse import DpsPrevia, DpsPreviaInput, PreparacaoNfse
from app.services.fiscal_nfse_preparacao import preparar_nfse
from app.services.fiscal_parametros_nfse import periodo_confirmado
from app.services.fiscal_nfse_assinatura_lab import ensaiar_pacote_api
from app.services.fiscal_nfe_preparacao import _valid_document

NS = "http://www.sped.fazenda.gov.br/nfse"
SCHEMAS = Path(__file__).resolve().parent / "schemas" / "nfse-v102-20261208"
ARQUIVOS = frozenset({
    "DPS_v1.02.xsd", "tiposComplexos_v1.02.xsd",
    "tiposSimples_v1.02.xsd", "xmldsig-core-schema.xsd",
})
# Estes valores nunca entram em fiscal_documentos nem nas sequências fiscais.
SERIE_ENSAIO = "80000"
NUMERO_ENSAIO = "1"


@lru_cache(maxsize=1)
def _schema():
    try:
        manifesto = json.loads((SCHEMAS / "manifest.json").read_text(encoding="utf-8"))
        if manifesto["versao"] != "1.02" or set(manifesto["arquivos"]) != ARQUIVOS:
            raise ValueError()
        for nome, esperado in manifesto["arquivos"].items():
            if sha256((SCHEMAS / nome).read_bytes()).hexdigest() != esperado:
                raise ValueError()
        parser = etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
        return etree.XMLSchema(etree.parse(str(SCHEMAS / "DPS_v1.02.xsd"), parser))
    except (OSError, ValueError, KeyError, TypeError, etree.XMLSyntaxError, etree.XMLSchemaParseError) as exc:
        raise RuntimeError("Pacote local de validação da DPS indisponível ou alterado.") from exc


def _tag(pai, nome, valor=None):
    elem = etree.SubElement(pai, etree.QName(NS, nome))
    if valor is not None:
        elem.text = str(valor)
    return elem


def _documento(valor):
    original = valor or ""
    if not re.fullmatch(r"[0-9./\- ]+", original):
        raise ValueError("Confira o CPF/CNPJ no cadastro da empresa ou do tomador.")
    numero = re.sub(r"\D", "", original)
    if not _valid_document(numero):
        raise ValueError("Confira o CPF/CNPJ no cadastro da empresa ou do tomador.")
    return numero


def _municipio(valor):
    if not re.fullmatch(r"[0-9]{7}", valor or "") or valor == "0000000":
        raise ValueError("Confira o código IBGE do município.")
    return valor


def _dinheiro(valor):
    if valor is None or not valor.is_finite() or valor <= 0 or valor != valor.quantize(Decimal("0.01")):
        raise ValueError("Confira o total dos serviços antes de validar a DPS.")
    return format(valor, ".2f")


def _endereco_tomador(toma, tomador, prestador, pendencias):
    # O cliente ainda não possui IBGE próprio armazenado. Só reaproveitamos
    # o código do prestador quando cidade e UF coincidem expressamente.
    def chave_cidade(valor):
        texto = unicodedata.normalize("NFD", (valor or "").strip().casefold())
        return "".join(c for c in texto if not unicodedata.combining(c))

    cidade_tomador = chave_cidade(tomador.cidade)
    cidade_prestador = chave_cidade(prestador.cidade)
    uf_tomador = (tomador.uf or "").strip().casefold()
    uf_prestador = (prestador.uf or "").strip().casefold()
    municipio = tomador.municipio_codigo_ibge
    if (not municipio and cidade_tomador and cidade_tomador == cidade_prestador
            and uf_tomador and uf_tomador == uf_prestador):
        municipio = prestador.municipio_codigo_ibge
    cep = re.sub(r"[^0-9]", "", tomador.cep or "")
    if not municipio or len(cep) != 8 or not all([tomador.logradouro, tomador.numero, tomador.bairro]):
        pendencias.append("Confirme o endereço e o código IBGE do tomador antes da transmissão.")
        return
    end = _tag(toma, "end")
    nac = _tag(end, "endNac")
    _tag(nac, "cMun", _municipio(municipio))
    _tag(nac, "CEP", cep)
    _tag(end, "xLgr", tomador.logradouro)
    _tag(end, "nro", tomador.numero)
    if tomador.complemento:
        _tag(end, "xCpl", tomador.complemento)
    _tag(end, "xBairro", tomador.bairro)


def _montar_dps(preparacao: PreparacaoNfse, dados: DpsPreviaInput, agora: datetime, *, serie, numero, aplicativo):
    """Converte a revisão validada em XML; sem efeitos externos."""
    base = preparacao.preparacao
    rev = preparacao.revisao
    if rev is None or rev != dados.revisao or not preparacao.pode_revisar:
        raise ValueError("Conclua a revisão dos serviços antes de validar a DPS.")
    if preparacao.classificacao.estado != "CONFIRMADO":
        raise ValueError("Confirme a classificação no cadastro de todos os serviços antes de validar a DPS.")
    if (preparacao.provedor_alvo != "EMISSOR_NACIONAL" or preparacao.leiaute_alvo != "1.02"
            or preparacao.regime_tributario not in ("SIMPLES_NACIONAL", "MEI")):
        raise ValueError("A prévia está limitada ao Simples Nacional ou MEI no Emissor Nacional.")
    if rev.retencao_iss != "NAO_RETIDO":
        raise ValueError("ISS retido exige conferência específica. Esta prévia não o calcula.")
    if not dados.confirmacao_cenario:
        raise ValueError("Confirme o cenário fiscal do teste.")
    if rev.competencia > agora.date():
        raise ValueError("A competência não pode ser posterior à data atual.")
    if any(i.tipo_item != "SERVICO" or i.desconto not in (None, Decimal("0")) for i in base.itens):
        raise ValueError("Descontos em serviços exigem classificação fiscal antes de validar a DPS.")
    total = base.total_comercial_itens_selecionados
    valor = _dinheiro(total)
    if not base.itens or any(i.subtotal_comercial is None or i.subtotal_comercial < 0 for i in base.itens):
        raise ValueError("Confira os valores dos serviços.")
    if sum((i.subtotal_comercial for i in base.itens), Decimal("0")) != total:
        raise ValueError("O total dos serviços não coincide com os itens selecionados.")

    prestador, tomador = preparacao.prestador, preparacao.tomador
    if tomador is None or not tomador.nome:
        raise ValueError("Confira o cadastro do tomador.")
    cnpj = _documento(prestador.documento)
    if len(cnpj) != 14:
        raise ValueError("A prévia está limitada a prestador com CNPJ numérico válido.")
    doc_tomador = _documento(tomador.documento)
    c_loc = _municipio(prestador.municipio_codigo_ibge)
    local_prest = _municipio(rev.municipio_prestacao)
    mei = preparacao.regime_tributario == "MEI"
    if mei and dados.percentual_total_tributos_sn is not None:
        raise ValueError("Não informe percentual de Simples nesta prévia de MEI.")

    raiz = etree.Element(etree.QName(NS, "DPS"), nsmap={None: NS}, versao="1.02")
    inf = _tag(raiz, "infDPS")
    inf.set("Id", f"DPS{c_loc}2{cnpj}{serie:0>5}{numero:0>15}")
    for campo, value in (
        ("tpAmb", "2"), ("dhEmi", agora.isoformat(timespec="seconds")),
        ("verAplic", aplicativo), ("serie", serie), ("nDPS", numero),
        ("dCompet", rev.competencia.isoformat()), ("tpEmit", "1"),
        ("finNFSe", "0"), ("cLocEmi", c_loc),
    ):
        _tag(inf, campo, value)
    prest = _tag(inf, "prest")
    _tag(prest, "CNPJ", cnpj)
    if prestador.inscricao_municipal:
        _tag(prest, "IM", prestador.inscricao_municipal)
    regime = _tag(prest, "regTrib")
    _tag(regime, "opSimpNac", "2" if mei else "3")
    if not mei:
        _tag(regime, "regApTribSN", "1")
    _tag(regime, "regEspTrib", "0")
    toma = _tag(inf, "toma")
    _tag(toma, "CPF" if len(doc_tomador) == 11 else "CNPJ", doc_tomador)
    _tag(toma, "xNome", tomador.nome)
    pendencias = []
    _endereco_tomador(toma, tomador, prestador, pendencias)
    _tag(inf, "indDest", "0")
    serv = _tag(inf, "serv")
    _tag(_tag(serv, "locPrest"), "cLocPrestacao", local_prest)
    codigo = _tag(serv, "cServ")
    _tag(codigo, "cTribNac", rev.codigo_tributacao_nacional)
    if rev.codigo_tributacao_municipal:
        _tag(codigo, "cTribMun", rev.codigo_tributacao_municipal)
    if rev.codigo_nbs:
        _tag(codigo, "cNBS", rev.codigo_nbs)
    _tag(codigo, "xDescServ", rev.discriminacao)
    valores = _tag(inf, "valores")
    _tag(_tag(valores, "vServPrest"), "vServ", valor)
    # Para SN, indTotTrib=0 exige escolha explícita no cadastro da competência,
    # recuperada no servidor. Ausência de configuração continua sendo pendência.
    periodo = periodo_confirmado(preparacao.parametros_nfse, rev.competencia)
    sem_estimativa = (not mei and periodo is not None and periodo.sem_estimativa_tributos)
    if sem_estimativa and dados.percentual_total_tributos_sn is not None:
        raise ValueError("Percentual incompatível com a modalidade sem estimativa.")
    if mei or sem_estimativa or dados.percentual_total_tributos_sn is not None:
        trib = _tag(valores, "trib")
        mun = _tag(trib, "tribMun")
        _tag(mun, "tribISSQN", "1")
        _tag(mun, "tpRetISSQN", "1")
        tot = _tag(trib, "totTrib")
        if mei or sem_estimativa:
            _tag(tot, "indTotTrib", "0")
        else:
            _tag(tot, "pTotTribSN", format(dados.percentual_total_tributos_sn, ".2f"))
    else:
        pendencias.append("Estimativa de tributos do Simples Nacional não informada; grupo de tributação omitido nesta prévia.")
    impeditivas = list(pendencias)
    if sem_estimativa:
        pendencias.append("Modalidade sem estimativa selecionada para esta competência; observe as obrigações de transparência tributária.")
    pendencias.extend([
        "Conferência fiscal de incidência, alíquotas, código municipal, retenções e IBS/CBS antes da emissão.",
        "Validar regras de negócio no Emissor Nacional em ambiente de homologação.",
        "Numeração definitiva da DPS, assinatura e autorização ainda não implementadas.",
    ])
    if not _schema().validate(raiz):
        # Não revelar dados fiscais ou erros contendo trechos do XML.
        raise ValueError("O XML de teste não passou no XSD oficial. Confira os formatos e tamanhos dos dados fiscais.")
    xml = etree.tostring(raiz, encoding="UTF-8", xml_declaration=True)
    return xml, pendencias, impeditivas


def montar_dps_ensaio(preparacao: PreparacaoNfse, dados: DpsPreviaInput, agora: datetime):
    """Prévia descartável; série fictícia nunca utilizável pela API."""
    xml, pendencias, _ = _montar_dps(
        preparacao, dados, agora, serie=SERIE_ENSAIO, numero=NUMERO_ENSAIO, aplicativo="SmartTec-DEV",
    )
    return xml, pendencias


def montar_dps_local(preparacao, dados, agora, *, serie: int, numero: int):
    """DPS local com faixa de aplicativo próprio; ainda sem assinatura ou envio."""
    if not (1 <= serie <= 49999 and 1 <= numero <= 999999999999999):
        raise ValueError("Sequência de homologação inválida ou esgotada.")
    xml, _, impeditivas = _montar_dps(
        preparacao, dados, agora, serie=str(serie), numero=str(numero), aplicativo="SmartTec-ERP",
    )
    if impeditivas:
        raise ValueError(" ".join(impeditivas))
    return xml


def validar_dps_venda(db, pedido_id, tenant, dados: DpsPreviaInput):
    with db.no_autoflush:
        # Recalcula os dados e o hash por empresa; nunca aceita XML do cliente.
        preparacao = preparar_nfse(db, pedido_id, tenant, dados.revisao)
        periodo = periodo_confirmado(preparacao.parametros_nfse, dados.revisao.competencia)
        if periodo is not None:
            percentual = periodo.percentual_total_tributos_sn
            if dados.percentual_total_tributos_sn is not None and dados.percentual_total_tributos_sn != percentual:
                raise ValueError("A estimativa informada diverge dos parâmetros confirmados da competência.")
            dados = dados.model_copy(update={"percentual_total_tributos_sn": percentual})
        xml, pendencias = montar_dps_ensaio(
            preparacao, dados, datetime.now(ZoneInfo("America/Sao_Paulo")),
        )
        ensaio = False
        if periodo is not None:
            # Assinatura fictícia do XML descartável; não usa o A1 da empresa.
            ensaio = ensaiar_pacote_api(xml, _schema())
        else:
            pendencias.insert(0, "Confirme os parâmetros fiscais da competência no menu Fiscal → NFS-e para o ensaio de assinatura.")
        base = preparacao.preparacao
        return DpsPrevia(
            empresa_id=base.empresa_id, pedido_id=base.pedido_id,
            referencia_preparacao=base.referencia_preparacao,
            total_servicos=base.total_comercial_itens_selecionados,
            xml_sha256=sha256(xml).hexdigest(), pendencias_fiscais=pendencias,
            parametros_recuperados=periodo is not None,
            assinatura_laboratorio_verificada=ensaio, pacote_api_laboratorio_validado=ensaio,
        )
