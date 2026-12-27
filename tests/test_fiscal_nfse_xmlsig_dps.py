"""E1228: validação local sem dependência de banco, A1 real ou rede."""
from base64 import b64decode
from datetime import datetime, timezone
from hashlib import sha1, sha256
import unittest

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from app.services.fiscal_nfse_assinatura_lab import assinar_xml_laboratorio, verificar_xml_laboratorio, ensaiar_pacote_api
from app.services.fiscal_nfse_xml import NS, DS, carregar_schema
from app.services.fiscal_nfse_xmlsig_dps import validar_namespaces_dps


def _dps():
    agora = datetime.now(timezone.utc)
    ident = "DPS" + "3550308" + "2" + "0" * 14 + "80000" + "0" * 14 + "1"
    return f"""<DPS xmlns="{NS}" versao="1.02"><infDPS Id="{ident}">
    <tpAmb>2</tpAmb><dhEmi>{agora.isoformat(timespec='seconds')}</dhEmi>
    <verAplic>SmartTec-DEV</verAplic><serie>80000</serie><nDPS>1</nDPS>
    <dCompet>{agora.date().isoformat()}</dCompet><tpEmit>1</tpEmit><finNFSe>0</finNFSe>
    <cLocEmi>3550308</cLocEmi><prest><CNPJ>00000000000000</CNPJ>
    <regTrib><opSimpNac>2</opSimpNac><regEspTrib>0</regEspTrib></regTrib></prest>
    <toma><CPF>00000000000</CPF><xNome>LABORATORIO FICTICIO</xNome></toma>
    <indDest>0</indDest><serv><locPrest><cLocPrestacao>3550308</cLocPrestacao></locPrest>
    <cServ><cTribNac>010101</cTribNac><xDescServ>ENSAIO SEM VALOR FISCAL</xDescServ></cServ>
    </serv><valores><vServPrest><vServ>1.00</vServ></vServPrest>
    <trib><tribMun><tribISSQN>1</tribISSQN><tpRetISSQN>1</tpRetISSQN></tribMun>
    <totTrib><indTotTrib>0</indTotTrib></totTrib></trib></valores></infDPS></DPS>""".encode()


def _c14n_isolada(no):
    return etree.tostring(etree.fromstring(etree.tostring(no, with_tail=False)), method="c14n")


class TestDpsE1228(unittest.TestCase):
    def test_dois_algoritmos_sem_prefixos_e_verificacao_independente(self):
        schema = carregar_schema("DPS_v1.02.xsd")
        for perfil, md, hash_cls in (("RSA_SHA1", sha1, hashes.SHA1), ("RSA_SHA256", sha256, hashes.SHA256)):
            with self.subTest(perfil=perfil):
                unsigned = _dps()
                signed, cert = assinar_xml_laboratorio(unsigned, algoritmo=perfil)
                root = etree.fromstring(signed)
                validar_namespaces_dps(root)
                self.assertTrue(schema.validate(root), str(schema.error_log))
                self.assertIn(f'<Signature xmlns="{DS}">'.encode(), signed)
                self.assertNotIn(b'ds:', signed)
                self.assertTrue(verificar_xml_laboratorio(signed, cert, algoritmo=perfil))
                sig = root.find(f"{{{DS}}}Signature")
                info = sig.find(f"{{{DS}}}SignedInfo")
                digest = info.findtext(f"{{{DS}}}Reference/{{{DS}}}DigestValue")
                self.assertEqual(b64decode(digest), md(_c14n_isolada(root[0])).digest())
                assinatura = b64decode(sig.findtext(f"{{{DS}}}SignatureValue"))
                cert.public_key().verify(assinatura, _c14n_isolada(info), padding.PKCS1v15(), hash_cls())
                self.assertTrue(ensaiar_pacote_api(unsigned, schema, algoritmo=perfil))

                root.find(f".//{{{NS}}}vServ").text = "2.00"
                with self.assertRaises(ValueError):
                    verificar_xml_laboratorio(etree.tostring(root), cert, algoritmo=perfil)

    def test_prefixo_nao_utilizado_e_prefixo_explicito_rejeitados(self):
        unsigned = _dps()
        validar_namespaces_dps(etree.fromstring(unsigned))
        with self.assertRaisesRegex(ValueError, "E1228"):
            validar_namespaces_dps(etree.fromstring(unsigned.replace(b"<DPS ", b'<DPS xmlns:x="urn:teste" ', 1)))
        prefixed = unsigned.replace(b"<DPS ", b'<n:DPS xmlns:n="' + NS.encode() + b'" ', 1).replace(b"</DPS>", b"</n:DPS>", 1)
        with self.assertRaisesRegex(ValueError, "E1228"):
            validar_namespaces_dps(etree.fromstring(prefixed))
        signed, cert = assinar_xml_laboratorio(unsigned, algoritmo="RSA_SHA256")
        with self.assertRaisesRegex(ValueError, "E1228"):
            verificar_xml_laboratorio(
                signed.replace(b"<Signature ", b'<Signature xmlns:ds="' + DS.encode() + b'" ', 1),
                cert, algoritmo="RSA_SHA256",
            )


if __name__ == "__main__":
    unittest.main()
