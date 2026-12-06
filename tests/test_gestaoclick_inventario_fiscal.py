from io import BytesIO
import importlib.util
from pathlib import Path
import zipfile

import openpyxl

spec = importlib.util.spec_from_file_location(
    "inventario_fiscal", Path(__file__).resolve().parents[1] / "scripts" / "inventariar_gestaoclick_fiscal.py",
)
modulo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(modulo)
inventariar = modulo.inventariar


def test_inventario_nao_extrai_nem_expoe_valores(tmp_path):
    livro = openpyxl.Workbook()
    aba = livro.active
    aba.append(["Nome", "NCM", "Valor"])
    aba.append(["DADO_PESSOAL_NAO_PUBLICAR", None, 0])
    aba.append([None, None, None])
    aba.append(["Outro", "TESTE", 10])
    excel = BytesIO()
    livro.save(excel)
    arquivo = tmp_path / "origem.zip"
    with zipfile.ZipFile(arquivo, "w") as z:
        z.writestr("produtos/produtos.xlsx", excel.getvalue())
        z.writestr("documentos/teste.xml", "<teste/>")
        z.writestr("../nao_extrair.txt", "não extrair")
    antes = arquivo.read_bytes()
    data = inventariar(arquivo)
    assert data["somente_leitura"]
    assert data["documentos_xml_pdf"] == 1
    assert data["tabelas"][0]["linhas"] == 2
    assert [c["preenchidos"] for c in data["tabelas"][0]["colunas"]] == [2, 1, 2]
    assert "DADO_PESSOAL_NAO_PUBLICAR" not in str(data)
    assert arquivo.read_bytes() == antes
    assert list(tmp_path.iterdir()) == [arquivo]
