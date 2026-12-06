"""Identificação conservadora de colunas, sem banco e sem inferir dados ausentes."""
import re
import unicodedata


def chave_cabecalho(value):
    text = unicodedata.normalize("NFKD", str(value or "").lstrip("\ufeff"))
    text = "".join(char for char in text if not unicodedata.combining(char)).casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


ALIASES = {
    "nome": {"nome", "nome completo", "nome cliente", "nome do cliente", "cliente", "razao social",
             "nome razao social", "nome ou razao social", "name", "full name", "customer name", "client name"},
    "documento": {"documento", "cpf cnpj", "cpf ou cnpj", "cnpj cpf", "doc", "documento cliente"},
    "cpf": {"cpf", "cpf cliente", "cpf do cliente"},
    "cnpj": {"cnpj", "cnpj cliente", "cnpj do cliente"},
    "tipo": {"tipo", "tipo pessoa", "tipo de pessoa", "tipo cliente", "tipo de cliente", "pessoa"},
    "email": {"email", "e mail", "email cliente", "e mail cliente", "correio eletronico"},
    "telefone_comercial": {"telefone", "fone", "tel", "telefone comercial", "fone comercial",
                           "telefone fixo", "fixo", "phone", "phone number"},
    "telefone_celular": {"celular", "telefone celular", "fone celular", "whatsapp", "whats app",
                         "whats", "telefone whatsapp", "mobile", "mobile phone"},
    "site": {"site", "website", "web site", "url"},
    "cep": {"cep", "codigo postal", "postal code", "zip code"},
    "logradouro": {"logradouro", "endereco", "endereco cliente", "endereco do cliente", "rua", "avenida", "address"},
    "numero": {"numero", "numero endereco", "numero do endereco", "nro", "num", "n"},
    "complemento": {"complemento", "complemento endereco", "complemento do endereco"},
    "bairro": {"bairro", "district"},
    "cidade": {"cidade", "municipio", "city"},
    "estado": {"estado", "uf", "sigla estado", "state"},
    "vendedor_responsavel": {"vendedor", "vendedor responsavel", "responsavel comercial"},
    "observacoes": {"observacoes", "observacao", "obs", "notas", "notes"},
    "codigo_cliente": {"codigo", "cod", "id", "codigo cliente", "codigo do cliente", "cod cliente",
                       "id cliente", "cliente id", "codigo externo", "id externo", "customer id", "client id"},
}
POR_CABECALHO = {alias: field for field, aliases in ALIASES.items() for alias in aliases}
UFS = set("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())
TIPOS = {"pf", "fisica", "pessoa fisica", "pj", "juridica", "pessoa juridica"}
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _nome(value):
    return (2 <= len(value) <= 255 and any(char.isalpha() for char in value)
            and not any(char in value for char in ("@", "/", "\\", "=", "<", ">"))
            and not re.match(r"(?:https?:|www\.)", value, re.I)
            and re.fullmatch(r"(?:id|gc|cli|cod|codigo)[-_ ]*[0-9]+", value, re.I) is None)


def identificar_colunas(colunas, linhas, config, cpf_valido, cnpj_valido):
    """Escolhe somente identidades inequívocas; índices nunca viram IDs do ERP."""
    if config.mapeamento:
        pending = [] if "nome" in config.mapeamento else ["nome"]
        return config.model_copy(deep=True), pending, []

    def digitos(value):
        return re.sub(r"\D", "", value)

    def documento(value):
        return (re.fullmatch(r"[0-9./\-\s]+", value) is not None
                and (cpf_valido(digitos(value)) or cnpj_valido(digitos(value))))

    def telefone(value):
        return (re.fullmatch(r"[0-9+().\-\s]+", value) is not None
                and 10 <= len(digitos(value)) <= 15 and not documento(value))

    def valido(field, value):
        if field == "nome":
            return _nome(value)
        if field in {"documento", "cpf", "cnpj"}:
            # O cabeçalho documental inequívoco preserva documentos malformados
            # para o validador de linhas; não os converte silenciosamente em vazio.
            digits = digitos(value)
            if field == "cpf":
                return cpf_valido(digits)
            if field == "cnpj":
                return cnpj_valido(digits)
            return documento(value)
        if field == "email":
            return EMAIL.fullmatch(value) is not None
        if field.startswith("telefone_"):
            return telefone(value)
        if field == "cep":
            return re.fullmatch(r"[0-9.\-\s]+", value) is not None and len(digitos(value)) == 8
        if field == "estado":
            return value.upper() in UFS
        if field == "tipo":
            return chave_cabecalho(value) in TIPOS
        if field == "site":
            return re.fullmatch(r"(?:https?://)?(?:www\.)?[^\s/@]+\.[^\s/]+(?:/\S*)?", value, re.I) is not None
        if field in {"logradouro", "bairro", "cidade", "vendedor_responsavel"}:
            return any(char.isalpha() for char in value) and "@" not in value
        if field == "numero":
            return len(value) <= 30 and re.fullmatch(r"[0-9A-Za-z /.-]+", value) is not None
        return not any(ord(char) < 32 for char in value)

    candidates, avisos = {}, []
    for index, header in enumerate(colunas):
        key = chave_cabecalho(header)
        values = [row[index].strip() for _, row in linhas if row[index].strip()]
        if not values:
            continue
        field = POR_CABECALHO.get(key)
        if field:
            ratio = sum(valido(field, value) for value in values) / len(values)
            if field == "nome" and ratio < 0.6:
                avisos.append(f"Coluna {index + 1} ({header}): conteúdo incompatível; identificação automática não aplicada.")
            else:
                # Cabeçalho único identifica o campo mesmo se seus valores estão
                # errados: mantê-los permite ao validador impedir a importação.
                candidates.setdefault(field, []).append((3, index, ratio >= 0.8))
                if ratio < 1:
                    avisos.append(f"Coluna {index + 1} ({header}): há valores a validar na prévia; o conteúdo original foi preservado.")
            continue
        # Conteúdo sozinho não distingue nomes de cidades nem CEPs de códigos.
        # E-mail e documento com dígitos verificadores são mais específicos.
        inferred = []
        if all(EMAIL.fullmatch(value) for value in values):
            inferred.append("email")
        if all(documento(value) for value in values):
            inferred.append("documento")
        if all(telefone(value) and re.search(r"[+(). -]", value) for value in values):
            inferred.append("telefone_comercial")
        if len(inferred) == 1:
            candidates.setdefault(inferred[0], []).append((2, index, True))

    mapping, code = {}, config.codigo_cliente
    for field, options in candidates.items():
        score = max(option[0] for option in options)
        best = [index for confidence, index, _ in options if confidence == score]
        compatible = [index for confidence, index, safe in options if confidence == score and safe]
        if len(best) > 1 and len(compatible) == 1:
            best = compatible
        if len(best) != 1:
            indexes = ", ".join(str(index + 1) for index in best)
            avisos.append(f"Campo {field}: colunas {indexes} ambíguas; nenhuma foi selecionada automaticamente.")
            continue
        if field == "codigo_cliente":
            if code is None:
                code = best[0]
        else:
            mapping[field] = best[0]

    # CPF/CNPJ explícitos têm prioridade sobre uma segunda coluna documental
    # inferida apenas pelo conteúdo (ex.: código numérico coincidente).
    if "documento" in mapping and any(field in mapping for field in ("cpf", "cnpj")):
        index = mapping["documento"]
        if POR_CABECALHO.get(chave_cabecalho(colunas[index])) != "documento":
            mapping.pop("documento")
            avisos.append("Documento inferido pelo conteúdo não utilizado: há coluna CPF/CNPJ identificada pelo cabeçalho.")
    if code in mapping.values():
        for field in [field for field, index in mapping.items() if index == code]:
            mapping.pop(field)
            avisos.append(f"Campo {field} não utilizado: a coluna está reservada ao código do cliente.")
    pending = [] if "nome" in mapping else ["nome"]
    if pending:
        avisos.append("Não foi possível identificar o Nome com segurança. Selecione apenas a coluna de Nome para continuar.")
    detected = config.model_copy(deep=True, update={"mapeamento": mapping, "codigo_cliente": code})
    return detected, pending, avisos


def conferir_identidade_declarada(colunas, values, config, cpf_valido, cnpj_valido):
    """Uma coluna documental declarada não pode sumir da validação/deduplicação."""
    mapped_documents = {index for field, index in config.mapeamento.items()
                        if field in {"documento", "cpf", "cnpj"}}
    mapped_phones = {index for field, index in config.mapeamento.items() if field.startswith("telefone_")}
    erros, originais = [], {}
    for index, header in enumerate(colunas):
        value = values[index].strip()
        if not value:
            continue
        field = POR_CABECALHO.get(chave_cabecalho(header))
        digits = re.sub(r"\D", "", value)
        if field in {"documento", "cpf", "cnpj"}:
            if index not in mapped_documents:
                originais[f"{field}_coluna_{index + 1}"] = value
                erros.append(f"Coluna {index + 1} ({header}): documento sem identificação segura; revise esta linha no arquivo.")
            elif ((field == "cpf" and not cpf_valido(digits))
                  or (field == "cnpj" and not cnpj_valido(digits))):
                erros.append(f"Coluna {index + 1} ({header}): {field.upper()} inválido; confira os dígitos e o tipo de documento.")
        if (index in mapped_phones and re.fullmatch(r"[0-9./\-\s]+", value)
                and (cpf_valido(digits) or cnpj_valido(digits))):
            erros.append(f"Coluna {index + 1} ({header}): conteúdo compatível com CPF/CNPJ em campo de telefone; revise esta linha.")
    return erros, originais
