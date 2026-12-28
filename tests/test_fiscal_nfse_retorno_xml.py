"""XMLs sintéticos, sem A1, rede, autorização fiscal ou banco de dados."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
import shutil

from lxml import etree

from app.services import fiscal_nfse_retorno_xml as retorno
from app.services.fiscal_nfse_xml import NS, DS, SCHEMAS, carregar_schema

# Os identificadores são deliberadamente fictícios, nunca consultados na API.
CNPJ = "00000000000000"
ID = "DPS" + "3550308" + "2" + CNPJ + "80000" + "0" * 14 + "1"
CHAVE = "0" * 50
DPS = f"""<DPS xmlns="{NS}" versao="1.02"><infDPS Id="{ID}">
<tpAmb>2</tpAmb><dhEmi>2026-12-26T10:00:00-03:00</dhEmi>
<verAplic>SmartTec-DEV</verAplic><serie>80000</serie><nDPS>1</nDPS>
<dCompet>2026-12-26</dCompet><tpEmit>1</tpEmit><finNFSe>0</finNFSe>
<cLocEmi>3550308</cLocEmi><prest><CNPJ>{CNPJ}</CNPJ>
<regTrib><opSimpNac>2</opSimpNac><regEspTrib>0</regEspTrib></regTrib></prest>
<toma><CPF>00000000000</CPF><xNome>LABORATORIO FICTICIO</xNome></toma>
<indDest>0</indDest><serv><locPrest><cLocPrestacao>3550308</cLocPrestacao></locPrest>
<cServ><cTribNac>010101</cTribNac><xDescServ>ENSAIO SEM VALOR FISCAL</xDescServ></cServ>
</serv><valores><vServPrest><vServ>1.00</vServ></vServPrest>
<trib><tribMun><tribISSQN>1</tribISSQN><tpRetISSQN>1</tpRetISSQN></tribMun>
<totTrib><indTotTrib>0</indTotTrib></totTrib></trib></valores></infDPS></DPS>""".encode()


def tag(nome):
    return f"{{{NS}}}{nome}"


def assinatura(id_xml):
    # Base64 sintaticamente válido, porém SEM assinatura criptográfica real.
    # O propósito é provar que XSD + identidade não equivalem à autorização.
    return etree.fromstring(f"""<ds:Signature xmlns:ds="{DS}">
<ds:SignedInfo><ds:CanonicalizationMethod Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315"/>
<ds:SignatureMethod Algorithm="{DS}rsa-sha1"/><ds:Reference URI="#{id_xml}">
<ds:DigestMethod Algorithm="{DS}sha1"/><ds:DigestValue>AA==</ds:DigestValue>
</ds:Reference></ds:SignedInfo><ds:SignatureValue>AA==</ds:SignatureValue>
</ds:Signature>""".encode())


def nfse(dps=DPS, chave=CHAVE, *, assinatura_dps=False):
    raiz = etree.fromstring(f"""<NFSe xmlns="{NS}" versao="1.02">
<infNFSe Id="NFS{chave}"><xLocEmi>LABORATORIO</xLocEmi>
<xLocPrestacao>LABORATORIO</xLocPrestacao><nNFSe>1</nNFSe>
<xTribNac>ENSAIO SEM VALOR FISCAL</xTribNac><verAplic>SmartTec-DEV</verAplic>
<ambGer>2</ambGer><tpEmis>1</tpEmis><cStat>100</cStat>
<dhProc>2026-12-26T10:00:00-03:00</dhProc><nDFSe>1</nDFSe>
<emit><CNPJ>{CNPJ}</CNPJ><xNome>LABORATORIO FICTICIO</xNome>
<enderNac><xLgr>RUA FICTICIA</xLgr><nro>1</nro><xBairro>LABORATORIO</xBairro>
<cMun>3550308</cMun><UF>SP</UF><CEP>00000000</CEP></enderNac></emit>
<valores><vLiq>1.00</vLiq></valores></infNFSe></NFSe>""".encode())
    embutida = etree.fromstring(dps)
    if assinatura_dps:
        embutida.append(assinatura(ID))
    raiz.find(tag("infNFSe")).append(embutida)
    raiz.append(assinatura("NFS" + chave))
    return raiz


class TestRetornoNfseXml(TestCase):
    def validar(self, raiz=None, **kwargs):
        args = dict(dps_original=DPS, chave_acesso=CHAVE, id_dps=ID)
        args.update(kwargs)
        xml = etree.tostring(nfse() if raiz is None else raiz)
        return retorno.validar_retorno_nfse_xml(xml, **args)

    def test_xsds_oficiais_e_retorno_integral_sintetico(self):
        self.assertTrue(carregar_schema("DPS_v1.02.xsd").validate(etree.fromstring(DPS)))
        schema = carregar_schema("NFSe_v1.02.xsd")
        raiz = nfse()
        self.assertTrue(schema.validate(raiz), str(schema.error_log))
        self.assertTrue(self.validar(raiz))

    def test_dps_assinada_embutida_estrutura_sem_autorizacao(self):
        self.assertTrue(self.validar(nfse(assinatura_dps=True)))

    def test_homologacao_cep_emitente_sem_zero_preserva_xml(self):
        raiz = nfse()
        cep = raiz.find(f"{tag('infNFSe')}/{tag('emit')}/{tag('enderNac')}/{tag('CEP')}")
        cep.text = "1234567"
        xml = etree.tostring(raiz)
        args = dict(dps_original=DPS, chave_acesso=CHAVE, id_dps=ID)
        self.assertFalse(retorno.validar_retorno_nfse_xml(xml, **args))
        self.assertEqual(retorno.conferir_retorno_nfse_homologacao(xml, **args),
                         retorno.XSD_CEP_EMITENTE)
        self.assertEqual(etree.tostring(raiz), xml)
        self.assertEqual(cep.text, "1234567")

    def test_excecao_cep_nao_relaxa_identidade_schema_ou_dps(self):
        args = dict(dps_original=DPS, chave_acesso=CHAVE, id_dps=ID)
        campos = (
            (("emit", "enderNac", "CEP"), "123456"),
            (("emit", "enderNac", "cMun"), "3304557"),
            (("emit", "CNPJ"), "11111111111111"),
            (("nNFSe",), None),
            (("DPS", "infDPS", "valores", "vServPrest", "vServ"), "2.00"),
        )
        for caminho, valor in campos:
            with self.subTest(campo=caminho):
                raiz = nfse()
                inf = raiz.find(tag("infNFSe"))
                inf.find(f"{tag('emit')}/{tag('enderNac')}/{tag('CEP')}").text = "1234567"
                no = inf.find("/".join(tag(campo) for campo in caminho))
                if valor is None:
                    no.getparent().remove(no)
                else:
                    no.text = valor
                self.assertIsNone(retorno.conferir_retorno_nfse_homologacao(etree.tostring(raiz), **args))

    def test_envelope_minimo_laboratorio_nao_e_nfse_integral(self):
        raiz = etree.Element(tag("NFSe"), nsmap={None: NS}, versao="1.02")
        etree.SubElement(raiz, tag("infNFSe"), Id="NFS" + CHAVE).append(etree.fromstring(DPS))
        self.assertFalse(self.validar(raiz))

    def test_sem_assinatura_externa(self):
        raiz = nfse()
        raiz.remove(raiz.find(f"{{{DS}}}Signature"))
        self.assertFalse(self.validar(raiz))

    def test_campo_obrigatorio_ausente(self):
        raiz = nfse()
        inf = raiz.find(tag("infNFSe"))
        inf.remove(inf.find(tag("nNFSe")))
        self.assertFalse(self.validar(raiz))

    def test_chave_divergente(self):
        self.assertFalse(self.validar(nfse(chave="1" * 50)))

    def test_mesmo_id_com_valor_modificado(self):
        raiz = nfse(DPS.replace(b"<vServ>1.00", b"<vServ>2.00"))
        self.assertTrue(carregar_schema("NFSe_v1.02.xsd").validate(raiz))
        self.assertFalse(self.validar(raiz))

    def test_mesmo_id_com_tomador_modificado(self):
        raiz = nfse(DPS.replace(b"LABORATORIO FICTICIO", b"OUTRO TOMADOR"))
        self.assertFalse(self.validar(raiz))

    def test_emitente_divergente(self):
        raiz = nfse()
        raiz.find(f"{tag('infNFSe')}/{tag('emit')}/{tag('CNPJ')}").text = "11111111111111"
        self.assertFalse(self.validar(raiz))

    def test_id_divergente(self):
        self.assertFalse(self.validar(id_dps="DPS" + "1" * 42))

    def test_producao_recusada(self):
        producao = DPS.replace(b"<tpAmb>2", b"<tpAmb>1")
        self.assertFalse(self.validar(nfse(producao), dps_original=producao))

    def test_gerador_municipal_ou_emissao_fora_do_cenario(self):
        for campo, valor in (("ambGer", "1"), ("tpEmis", "2")):
            with self.subTest(campo=campo):
                raiz = nfse()
                raiz.find(f"{tag('infNFSe')}/{tag(campo)}").text = valor
                self.assertTrue(carregar_schema("NFSe_v1.02.xsd").validate(raiz))
                self.assertFalse(self.validar(raiz))

    def test_versao_divergente(self):
        raiz = nfse()
        raiz.set("versao", "1.01")
        self.assertFalse(self.validar(raiz))

    def test_dps_duplicada_em_extensao_da_assinatura(self):
        for id_extra in (ID, "DPS" + "1" * 42):
            with self.subTest(id_extra=id_extra):
                raiz = nfse()
                objeto = etree.SubElement(raiz.find(f"{{{DS}}}Signature"), f"{{{DS}}}Object")
                extra = etree.fromstring(DPS)
                extra.find(tag("infDPS")).set("Id", id_extra)
                objeto.append(extra)
                self.assertFalse(self.validar(raiz))

    def test_dtd_xml_invalido_e_limites(self):
        xml = etree.tostring(nfse())
        for invalido in (b"", b"<", b"<!DOCTYPE NFSe>" + xml, b"x" * (retorno.MAX_NFSE + 1), "texto"):
            with self.subTest(tipo=type(invalido), tamanho=len(invalido)):
                self.assertFalse(retorno.validar_retorno_nfse_xml(
                    invalido, dps_original=DPS, chave_acesso=CHAVE, id_dps=ID))
        self.assertFalse(self.validar(dps_original=b"x" * (retorno.MAX_DPS + 1)))

    def test_arquivo_xsd_nfse_alterado_nao_invalida_dps(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp) / "schemas"
            shutil.copytree(SCHEMAS, d)
            path = d / "NFSe_v1.02.xsd"
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaises(RuntimeError):
                carregar_schema("NFSe_v1.02.xsd", diretorio=d)
            self.assertTrue(carregar_schema("DPS_v1.02.xsd", diretorio=d).validate(etree.fromstring(DPS)))

    def test_dependencia_comum_alterada_invalida_ambos(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp) / "schemas"
            shutil.copytree(SCHEMAS, d)
            path = d / "tiposComplexos_v1.02.xsd"
            path.write_bytes(path.read_bytes() + b" ")
            for principal in ("DPS_v1.02.xsd", "NFSe_v1.02.xsd"):
                with self.subTest(principal=principal), self.assertRaises(RuntimeError):
                    carregar_schema(principal, diretorio=d)

    def test_esquema_indisponivel_falha_fechado(self):
        with patch.object(retorno, "_schema_nfse", side_effect=RuntimeError("indisponível")):
            self.assertFalse(self.validar())

    def test_prefixos_nao_alteram_conteudo(self):
        raiz = nfse()
        # Mesmos nomes expandidos, prefixos diferentes na DPS original.
        original = etree.fromstring(DPS)
        def copiar(no, pai=None):
            if pai is None:
                novo = etree.Element(no.tag, nsmap={"n": NS}, attrib=dict(no.attrib))
            else:
                novo = etree.SubElement(pai, no.tag, attrib=dict(no.attrib))
            novo.text, novo.tail = no.text, no.tail
            for filho in no:
                copiar(filho, novo)
            return novo
        resultado = etree.tostring(copiar(original))
        self.assertIn(b"<n:DPS", resultado)
        self.assertTrue(self.validar(raiz, dps_original=resultado))


if __name__ == "__main__":
    main()
