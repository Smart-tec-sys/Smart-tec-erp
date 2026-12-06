"""Identificação automática: somente arquivos sintéticos e SQLite em memória."""
from io import BytesIO
from unittest.mock import Mock, patch

import pytest
from fastapi import UploadFile
from openpyxl import Workbook

from test_orcamento_cortina_pdf_local import db  # noqa: F401
from app.models.cliente import ClienteDB
from app.routes.cliente_importacao import inspecionar as inspecionar_rota
from app.schemas.cliente_importacao import ImportacaoConfiguracao, ImportacaoTabela
from app.services import cliente_importacao_service as service
from app.tenant.context import TenantContext

TENANT = TenantContext(empresa_id=1)


def csv(text):
    return text.encode("utf-8-sig"), "clientes.csv"


def xlsx(rows):
    workbook = Workbook()
    workbook.active.title = "Clientes"
    for row in rows:
        workbook.active.append(row)
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue(), "clientes.xlsx"


def test_contract_additions_have_compatible_defaults():
    result = ImportacaoTabela(colunas=["Nome"], abas=[], aba=None, separador=";", total=1, amostra=[["Teste"]])
    assert result.configuracao_detectada is None
    assert result.campos_obrigatorios_pendentes == result.avisos_identificacao == []


@pytest.mark.parametrize("source", ["csv", "xlsx"])
def test_aliases_accents_whitespace_and_numeric_documents(source, db):
    headers = ["  NÓME   DO Cliente  ", "CPF / CNPJ", "E-mail", "WHATSAPP", "Código Postal", "Endereço", "Município", "UF"]
    values = ["Pessoa Sintética", "529.982.247-25", "teste@example.test", "(11) 99999-8888",
              "01001-000", "Rua Sintética", "São Paulo", "SP"]
    data = csv(";".join(headers) + "\n" + ";".join(values) + "\n") if source == "csv" else xlsx([headers, values])
    config = ImportacaoConfiguracao(complementar_vazios=False, ignorar_inconsistencias=True)
    result = service.inspecionar(*data, config, TENANT)
    detected = result.configuracao_detectada
    assert detected.mapeamento == {
        "nome": 0, "documento": 1, "email": 2, "telefone_celular": 3, "cep": 4,
        "logradouro": 5, "cidade": 6, "estado": 7,
    }
    assert detected.ignorar_inconsistencias is True
    assert detected.complementar_vazios is False
    assert result.campos_obrigatorios_pendentes == []
    preview = service.previa(db, *data, config, TENANT)
    assert preview.inserir == 1 and preview.erros == 0
    assert preview.linhas[0].dados["documento"] == "52998224725"
    assert preview.linhas[0].dados["cep"] == "01001000"
    assert db.query(ClienteDB).count() == 1


def test_xlsx_numeric_cnpj_is_recognized_without_changing_digits(db):
    data = xlsx([["Nome", "CNPJ"], ["Empresa Sintética", 11222333000181]])
    preview = service.previa(db, *data, ImportacaoConfiguracao(), TENANT)
    assert preview.erros == 0
    assert preview.linhas[0].dados["documento"] == "11222333000181"
    assert preview.linhas[0].dados["tipo"] == "Jurídica"


def test_duplicate_name_headers_are_disambiguated_only_by_safe_content():
    safe = csv("Nome;Nome;Email\n1001;Pessoa Sintética;teste@example.test\n")
    result = service.inspecionar(*safe, ImportacaoConfiguracao(), TENANT)
    assert result.configuracao_detectada.mapeamento["nome"] == 1
    ambiguous = csv("Nome;Nome;Email\nPessoa A;Pessoa B;teste@example.test\n")
    result = service.inspecionar(*ambiguous, ImportacaoConfiguracao(), TENANT)
    assert result.campos_obrigatorios_pendentes == ["nome"]
    assert "nome" not in result.configuracao_detectada.mapeamento
    database = Mock()
    with pytest.raises(ValueError, match="Nome com segurança"):
        service.previa(database, *ambiguous, ImportacaoConfiguracao(), TENANT)
    database.query.assert_not_called()


def test_ambiguous_optional_columns_are_skipped_without_requesting_mapping():
    data = csv("Nome;E-mail;Email;Telefone;CEP;Código\nPessoa Sintética;a@example.test;b@example.test;11222333000181;11999998888;52998224725\n")
    result = service.inspecionar(*data, ImportacaoConfiguracao(), TENANT)
    mapping = result.configuracao_detectada.mapeamento
    assert mapping == {"nome": 0, "telefone_comercial": 3, "cep": 4}
    assert result.configuracao_detectada.codigo_cliente == 5
    assert result.campos_obrigatorios_pendentes == []
    assert any("email" in warning and "ambíguas" in warning for warning in result.avisos_identificacao)
    assert any("Telefone" in warning for warning in result.avisos_identificacao)
    assert any("CEP" in warning for warning in result.avisos_identificacao)


@pytest.mark.parametrize("name_header", ["ID", "Código", "Cliente"])
def test_numeric_identifiers_are_never_assumed_to_be_names(name_header):
    result = service.inspecionar(*csv(f"{name_header};Email\n12345678;teste@example.test\n"), ImportacaoConfiguracao(), TENANT)
    assert result.campos_obrigatorios_pendentes == ["nome"]
    assert "nome" not in result.configuracao_detectada.mapeamento


def test_content_recognizes_email_and_valid_document_but_never_external_id():
    data = csv("Nome;Campo A;Campo B;ID\nPessoa Sintética;a@example.test;52998224725;11222333000181\n")
    result = service.inspecionar(*data, ImportacaoConfiguracao(), TENANT)
    assert result.configuracao_detectada.mapeamento == {"nome": 0, "email": 1, "documento": 2}
    assert result.configuracao_detectada.codigo_cliente == 3


def test_invalid_document_stays_a_row_error_and_does_not_infer_legal_person(db):
    data = csv("Nome;CNPJ\nPessoa Sintética;12345678901234\n")
    config = ImportacaoConfiguracao(ignorar_inconsistencias=True)
    preview = service.previa(db, *data, config, TENANT)
    assert preview.erros == 1
    assert preview.linhas[0].dados["tipo"] == "Física"
    assert preview.linhas[0].dados_originais["cnpj"] == "12345678901234"
    assert any("CPF/CNPJ inválido" in reason for reason in preview.linhas[0].motivos)
    report = service.confirmar(db, *data, config, TENANT, preview.previa_hash, True)
    assert report.concluido and report.inseridos == 0 and report.erros == 1
    assert db.query(ClienteDB).count() == 1


def test_document_digits_are_not_padded_to_compensate_for_missing_xlsx_zeros(db):
    data = xlsx([["Nome", "CPF"], ["Pessoa Sintética", 1234]])
    result = service.inspecionar(*data, ImportacaoConfiguracao(), TENANT)
    assert result.amostra[0][1] == "1234"
    assert result.configuracao_detectada.mapeamento["cpf"] == 1
    assert any("CPF" in warning for warning in result.avisos_identificacao)
    preview = service.previa(db, *data, result.configuracao_detectada, TENANT)
    assert preview.erros == 1 and preview.inserir == 0
    assert preview.linhas[0].dados_originais["cpf"] == "1234"


def test_duplicate_document_columns_cannot_silently_weaken_deduplication(db):
    data = csv("Nome;CPF/CNPJ;Documento\nPessoa Sintética;52998224725;11144477735\n")
    config = ImportacaoConfiguracao(ignorar_inconsistencias=True)
    result = service.inspecionar(*data, config, TENANT)
    assert result.campos_obrigatorios_pendentes == []
    assert "documento" not in result.configuracao_detectada.mapeamento
    for effective in (config, result.configuracao_detectada):
        preview = service.previa(db, *data, effective, TENANT)
        assert preview.erros == 1 and preview.inserir == 0
        assert preview.linhas[0].dados_originais["documento_coluna_2"] == "52998224725"
        assert preview.linhas[0].dados_originais["documento_coluna_3"] == "11144477735"
    report = service.confirmar(db, *data, result.configuracao_detectada, TENANT, preview.previa_hash, True)
    assert report.concluido and report.inseridos == 0


@pytest.mark.parametrize("header,value", [
    ("CPF/CNPJ", "123"), ("E-mail", "invalido"), ("Telefone", "abc"),
    ("CEP", "123"), ("UF", "XX"),
])
def test_clear_optional_header_retains_invalid_values_for_row_validation(db, header, value):
    data = csv(f"Nome;{header}\nPessoa Sintética;{value}\n")
    config = ImportacaoConfiguracao(ignorar_inconsistencias=True)
    result = service.inspecionar(*data, config, TENANT)
    assert len(result.configuracao_detectada.mapeamento) == 2
    preview = service.previa(db, *data, result.configuracao_detectada, TENANT)
    assert preview.erros == 1 and preview.inserir == 0
    assert value in preview.linhas[0].dados_originais.values()


def test_document_in_telephone_column_is_not_imported_as_a_phone(db):
    data = csv("Nome;Telefone\nPessoa Sintética;11222333000181\n")
    preview = service.previa(db, *data, ImportacaoConfiguracao(), TENANT)
    assert preview.erros == 1 and preview.inserir == 0
    assert any("CPF/CNPJ em campo de telefone" in reason for reason in preview.linhas[0].motivos)


def test_auto_plan_matches_detected_config_and_hash_revalidation_preserves_ids(db):
    data = csv("ID;Nome;CPF;Email\n999;Pessoa Sintética;52998224725;teste@example.test\n")
    config = ImportacaoConfiguracao(ignorar_inconsistencias=True)
    detected = service.inspecionar(*data, config, TENANT).configuracao_detectada
    preview = service.previa(db, *data, config, TENANT)
    assert service.previa(db, *data, detected, TENANT).previa_hash == preview.previa_hash
    changed = detected.model_copy(update={"tipo_padrao": "Jurídica"})
    with pytest.raises(ValueError, match="Confirmação inválida"):
        service.confirmar(db, *data, changed, TENANT, preview.previa_hash, True)
    report = service.confirmar(db, *data, detected, TENANT, preview.previa_hash, True)
    assert report.concluido and report.inseridos == 1
    imported = db.query(ClienteDB).filter(ClienteDB.nome == "Pessoa Sintética").one()
    assert imported.id != 999
    assert imported.empresa_id == 1
    assert service.previa(db, *data, config, TENANT).ignorados == 1


def test_explicit_mapping_remains_authoritative_and_inspection_is_read_only():
    data = csv("Nome;Email\nPessoa A;a@example.test\n")
    config = ImportacaoConfiguracao(mapeamento={"nome": 0}, tipo_padrao="Jurídica")
    result = service.inspecionar(*data, config, TENANT)
    assert result.configuracao_detectada.mapeamento == {"nome": 0}
    assert result.configuracao_detectada.tipo_padrao == "Jurídica"
    assert result.campos_obrigatorios_pendentes == []


def test_unified_inspection_of_existing_gestaoclick_zip_preserves_options():
    from test_cliente_importacao_zip import arquivos, zip_bytes
    content = zip_bytes(arquivos())
    upload = UploadFile(filename="backup.zip", file=BytesIO(content))
    result = inspecionar_rota(file=upload, configuracao='{"ignorar_inconsistencias":true}', tenant=TENANT)
    detected = result.configuracao_detectada
    assert detected.mapeamento["nome"] == 2
    assert detected.codigo_cliente == 0
    assert detected.enderecos.codigo_cliente == detected.contatos.codigo_cliente == 0
    assert detected.ignorar_inconsistencias is True and detected.complementar_vazios is False
    assert result.campos_obrigatorios_pendentes == []


def test_formula_and_duplicate_mapping_safety_are_not_bypassed():
    with pytest.raises(ValueError, match="fórmulas"):
        service.inspecionar(*xlsx([["Nome", "Email"], ["Pessoa Sintética", '=1+1']]), ImportacaoConfiguracao(), TENANT)
    with pytest.raises(ValueError, match="único campo"):
        ImportacaoConfiguracao(mapeamento={"nome": 0, "email": 0})
