"""Modelos Smart-tec e importação aditiva. Nenhum cadastro é atualizado pelo lote.

Produtos comprados têm ID próprio por fornecedor/tabela/SKU e usam o catálogo
comercial já consumido pela composição de orçamento. Não inferimos fabricação
pelo nome, não criamos receitas e não movimentamos estoque nesta importação.
"""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
import json
import re
import unicodedata

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.models.empresa import EmpresaDB
from app.models.fornecedor import FornecedorDB
from app.models.produto import ProdutoDB
from app.models.produto_historico import ProdutoHistoricoAlteracaoDB
from app.schemas.cliente_importacao import ImportacaoConfiguracao
from app.schemas.consultas_cadastro import cnpj_valido
from app.schemas.fornecedor import FornecedorCreate
from app.schemas.produto import ProdutoCreate
from app.services import cliente_importacao_service as leitor, produto_service
from app.services.catalogo_fornecedor import (
    CHAVE_CATALOGOS, acionamento_oferta, calcular_custo_liquido, enriquecer_catalogo_fornecedores, localizar_catalogo_fornecedor,
)
from app.tenant.isolation import require_tenant

PESSOAS = [
    ("nome", "Nome"), ("tipo", "Tipo de pessoa"), ("documento", "CPF / CNPJ"),
    ("email", "E-mail"), ("telefone_comercial", "Telefone comercial"),
    ("telefone_celular", "Telefone celular"), ("site", "Site"), ("cep", "CEP"),
    ("logradouro", "Logradouro"), ("numero", "Número"), ("complemento", "Complemento"),
    ("bairro", "Bairro"), ("cidade", "Cidade"), ("estado", "UF"),
    ("observacoes", "Observações"),
]
PRODUTOS = [
    ("nome", "Nome"), ("modalidade", "Forma de fornecimento"),
    ("fornecedor", "Fornecedor"), ("tabela", "Tabela do fornecedor"),
    ("acionamento", "Acionamento"),
    ("codigo_fornecedor", "Código no fornecedor"),
    ("codigo_interno", "Código interno"), ("grupo_produto", "Grupo do produto"),
    ("unidade", "Unidade de venda"), ("preco", "Preço de custo / tabela (R$)"),
    ("area_minima", "Área mínima (m²)"), ("cores", "Cores disponíveis"),
    ("grupo_tecnico", "Grupo técnico"), ("familia_tecnica", "Família técnica"),
    ("modelo_tecnico", "Modelo técnico"), ("descricao", "Descrição"),
]
COLUNAS = {
    "clientes": [*PESSOAS, ("vendedor_responsavel", "Vendedor responsável")],
    "fornecedores": PESSOAS,
    "produtos": PRODUTOS,
}
MODOS = {
    "CATALOGO PROPRIO": "PROPRIO",
    "FABRICACAO PROPRIA": "PROPRIO",
    "COMPRADO SOB MEDIDA": "FORNECEDOR_SOB_MEDIDA",
    "COMPRADO PRONTO": "FORNECEDOR_PRONTO",
    "FORNECEDOR_SOB_MEDIDA": "FORNECEDOR_SOB_MEDIDA",
    "FORNECEDOR_PRONTO": "FORNECEDOR_PRONTO",
    "PROPRIO": "PROPRIO",
}
INSTRUCOES = {
    "clientes": ["Preencha Nome e Tipo de pessoa (Física ou Jurídica).",
                 "Use CPF/CNPJ válido, se informado. Não altere os cabeçalhos.",
                 "Cadastros existentes serão preservados."],
    "fornecedores": ["Preencha Nome e Tipo de pessoa (Física ou Jurídica).",
                     "CPF/CNPJ é opcional; se informado, deve ser válido.",
                     "Fornecedores existentes nunca são alterados pela importação."],
    "produtos": [
        "Preencha Nome, Forma de fornecimento, Unidade de venda e Preço de custo / tabela.",
        "Forma de fornecimento: Catálogo próprio, Comprado sob medida ou Comprado pronto.",
        "Catálogo próprio: grupo técnico/família/modelo devem existir no cadastro se informados.",
        "Para produto comprado: cadastre primeiro o fornecedor. Informe seu nome exato, tabela e código.",
        "Sob medida: unidade M2 e área mínima por peça da tabela (0 somente quando não houver mínimo).",
        "Pronto: unidade UN. Deixe a área mínima vazia. Cores separam-se por ponto e vírgula.",
        "Acionamento do produto comprado: Manual, Motorizada ou Não se aplica. Informe explicitamente.",
        "Motorizada: o preço da tabela inclui o motor e os componentes fornecidos; não some o motor outra vez.",
        "Preço de tabela é bruto, antes dos descontos de compra existentes no ERP para o fornecedor.",
        "O mesmo código pode existir em fornecedores/tabelas e acionamentos diferentes. Cada versão tem seu preço.",
        "Para catálogo próprio, deixe acionamento da oferta, tabela, área mínima e código de oferta vazios. Use classificação técnica e código interno.",
        "Nenhum saldo de estoque, receita técnica ou cadastro fiscal é criado.",
        "Não altere os cabeçalhos; preencha apenas a primeira aba. Até 2.000 linhas por lote.",
    ],
}


def normalizar(valor):
    return " ".join("".join(c for c in unicodedata.normalize("NFKD", str(valor or ""))
                             if not unicodedata.combining(c)).upper().split())


def gerar_modelo(entidade):
    wb = Workbook()
    ws = wb.active
    ws.title = entidade.capitalize()
    colunas = COLUNAS[entidade]
    ws.append([label for _, label in colunas])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for i, (campo, label) in enumerate(colunas, 1):
        cell = ws.cell(1, i)
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="B52228")
        dim = ws.column_dimensions[get_column_letter(i)]
        dim.width = max(19, min(38, len(label) + 5))
        if campo not in {"preco", "area_minima"}:
            # CPF/CNPJ, CEP, códigos e telefones permanecem texto no Excel.
            dim.number_format = "@"
    guide = wb.create_sheet("Como preencher")
    guide.column_dimensions["A"].width = 110
    for line in INSTRUCOES[entidade]:
        guide.append([line])
    output = BytesIO()
    wb.save(output)
    wb.close()
    return output.getvalue()


def _acionamento(valor):
    modo = normalizar(valor).replace("_", " ")
    resultado = {"MANUAL":"MANUAL", "MOTORIZADA":"MOTORIZADA", "MOTORIZADO":"MOTORIZADA",
                 "NAO SE APLICA":"NAO_SE_APLICA"}.get(modo)
    if not resultado:
        raise ValueError("Informe o acionamento: Manual, Motorizada ou Não se aplica.")
    return resultado


def _texto(valor, campo, limite=255, obrigatorio=False):
    value = str(valor or "").strip()
    if not value and obrigatorio:
        raise ValueError(f"{campo} é obrigatório.")
    if len(value) > limite or any(ord(c) < 32 for c in value if c not in "\n\t"):
        raise ValueError(f"{campo} excede o limite ou contém caracteres inválidos.")
    return value or None


def _numero(valor, campo, *, permite_zero=False):
    raw = str(valor or "").strip()
    # XLSX numérico chega com ponto decimal; texto brasileiro admite vírgula.
    if "," in raw:
        if not re.fullmatch(r"(?:\d+|\d{1,3}(?:\.\d{3})+),\d+", raw):
            raise ValueError(f"{campo}: número inválido.")
        raw = raw.replace(".", "").replace(",", ".")
    if not re.fullmatch(r"\d+(?:\.\d+)?", raw):
        raise ValueError(f"{campo}: informe número sem sinal.")
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"{campo}: número inválido.") from exc
    if not value.is_finite() or value < 0 or (not permite_zero and value == 0) or value > 999999999:
        raise ValueError(f"{campo}: valor fora do limite permitido.")
    return str(value.normalize()) if value == 0 else format(value.normalize(), "f")


def _empresa(db, tenant, bloquear=False):
    query = db.query(EmpresaDB).filter(EmpresaDB.id == require_tenant(tenant)).populate_existing()
    if bloquear:
        query = query.with_for_update()
    empresa = query.one_or_none()
    if empresa is None:
        raise ValueError("Empresa ativa não encontrada.")
    return empresa


def _catalogos(empresa):
    config = empresa.configuracoes or {}
    catalogos = config.get(CHAVE_CATALOGOS, {})
    if not isinstance(catalogos, dict):
        raise ValueError("Catálogo de fornecedores inválido. Consulte o suporte.")
    return catalogos


def _ofertas(catalogos):
    for fid, catalogo in catalogos.items():
        for tid, tabela in catalogo.get("tabelas", {}).items():
            for pid, oferta in tabela.get("produtos", {}).items():
                yield int(fid), tid, int(pid), oferta


def _encontrar_fornecedor(fornecedores, nome):
    matches = [f for f in fornecedores if normalizar(f.nome) == normalizar(nome)]
    if len(matches) != 1 or normalizar(matches[0].situacao) != "ATIVO":
        raise ValueError("Fornecedor deve existir, estar ativo e ter nome único. Confira seu cadastro.")
    return matches[0]


def _tabela_condicao(catalogos, fornecedor_id, tabela):
    catalogo = catalogos.get(str(fornecedor_id))
    if catalogo is None:
        return tabela, "SEM_DESCONTO", []
    tabelas = catalogo.get("tabelas", {})
    matches = [key for key in tabelas if normalizar(key) == normalizar(tabela)]
    if len(matches) > 1:
        raise ValueError("Há tabelas ambíguas para este fornecedor.")
    try:
        condicao = catalogo["condicao_padrao"]
        descontos = catalogo["condicoes_pagamento"][condicao]
        if not isinstance(descontos, list):
            raise ValueError()
        calcular_custo_liquido("1", descontos)
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise ValueError("Condição de compra do fornecedor inválida. Confira a tabela.") from exc
    return matches[0] if matches else tabela, condicao, descontos


def _dados_fornecedor(d):
    nome = _texto(d.get("nome"), "Nome", obrigatorio=True)
    tipo = {"FISICA": "Física", "JURIDICA": "Jurídica"}.get(normalizar(d.get("tipo")))
    if not tipo:
        raise ValueError("Tipo de pessoa deve ser Física ou Jurídica.")
    result = {"nome": nome, "tipo": tipo}
    for campo, label in PESSOAS[2:]:
        value = _texto(d.get(campo), label, 4000 if campo == "observacoes" else 255)
        if value:
            result[campo] = value
    documento = result.get("documento")
    if documento:
        digitos = re.sub(r"[. /-]", "", documento)
        valid = leitor._cpf_valido(digitos) if tipo == "Física" else cnpj_valido(digitos)
        if not valid:
            raise ValueError("CPF/CNPJ inválido ou incompatível com o tipo de pessoa.")
        result["documento"] = digitos
    if result.get("email") and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", result["email"]):
        raise ValueError("E-mail inválido.")
    if result.get("cep"):
        cep = result["cep"].replace("-", "")
        if not re.fullmatch(r"[0-9]{8}", cep):
            raise ValueError("CEP inválido; use oito dígitos.")
        result["cep"] = cep
    if result.get("estado"):
        result["estado"] = result["estado"].upper()
        if result["estado"] not in leitor.UFS:
            raise ValueError("UF inválida.")
    return FornecedorCreate(**result).model_dump()


def _dados_produto(db, tenant, empresa, fornecedores, d):
    modo = MODOS.get(normalizar(d.get("modalidade")))
    if not modo:
        raise ValueError("Escolha Catálogo próprio, Comprado sob medida ou Comprado pronto.")
    nome = _texto(d.get("nome"), "Nome", obrigatorio=True)
    unidade = _texto(d.get("unidade"), "Unidade de venda", 50, True)
    custo = _numero(d.get("preco"), "Preço de custo / tabela", permite_zero=modo == "PROPRIO")
    codigo = _texto(d.get("codigo_interno"), "Código interno", 100)
    grupo = _texto(d.get("grupo_produto"), "Grupo do produto", 150)
    dados = dict(nome=nome, codigo_interno=codigo, grupo_produto=grupo,
                 unidade=unidade, unidade_venda=unidade,
                 valor_custo=float(custo), descricao=_texto(d.get("descricao"), "Descrição", 4000))
    for campo in ("grupo_tecnico", "familia_tecnica", "modelo_tecnico"):
        dados[campo] = _texto(d.get(campo), campo, 150 if campo == "grupo_tecnico" else 100)
    oferta = None
    if modo == "PROPRIO":
        if not grupo:
            raise ValueError("Grupo do produto é obrigatório no catálogo próprio.")
        if any(d.get(k) for k in ("tabela", "codigo_fornecedor", "area_minima", "cores", "acionamento")):
            raise ValueError("Campos de tabela/código de oferta, área mínima e cores são exclusivos de produto comprado.")
        dados["nome_fornecedor"] = _texto(d.get("fornecedor"), "Fornecedor")
    else:
        if d.get("fornecedor_id") is not None:
            f = next((f for f in fornecedores if f.id == d["fornecedor_id"] and normalizar(f.situacao) == "ATIVO"), None)
            if f is None:
                raise ValueError("Fornecedor não está ativo na empresa atual.")
        else:
            f = _encontrar_fornecedor(fornecedores, _texto(d.get("fornecedor"), "Fornecedor", obrigatorio=True))
        sku = _texto(d.get("codigo_fornecedor"), "Código no fornecedor", 100, True)
        tabela = _texto(d.get("tabela"), "Tabela do fornecedor", 100, True)
        tabela, condicao, descontos = _tabela_condicao(_catalogos(empresa), f.id, tabela)
        unidade = normalizar(unidade).replace("²", "2")
        if modo == "FORNECEDOR_SOB_MEDIDA":
            if unidade != "M2":
                raise ValueError("Produto comprado sob medida usa unidade M2.")
            minima = _numero(d.get("area_minima"), "Área mínima por peça", permite_zero=True)
        else:
            if unidade != "UN" or d.get("area_minima"):
                raise ValueError("Produto pronto usa unidade UN e não informa área mínima.")
            minima = None
        cores = list(dict.fromkeys(c.strip() for c in str(d.get("cores") or "").split(";") if c.strip()))
        if len(cores) > 100 or any(len(c) > 100 for c in cores):
            raise ValueError("Informe até 100 cores de até 100 caracteres, separadas por ;.")
        dados.update(nome_fornecedor=f.nome, codigo_fornecedor=sku,
                     tipo_produto="Produto Final", unidade="M²" if unidade == "M2" else "UN",
                     unidade_venda="M²" if unidade == "M2" else "UN",
                     grupo_produto=grupo or "Produto acabado", possui_composicao="Não",
                     movimenta_estoque="Não" if modo == "FORNECEDOR_SOB_MEDIDA" else "Sim",
                     valor_custo=float(calcular_custo_liquido(custo, descontos)),
                     varia_cor=bool(cores))
        oferta = dict(fornecedor_id=f.id, tabela_id=tabela, modalidade=modo,
                      acionamento=_acionamento(d.get("acionamento")),
                      unidade=unidade, preco_bruto=custo, codigo_fornecedor=sku,
                      area_minima_m2=minima, cores=cores, status="ATIVO",
                      condicao=condicao, descontos=descontos)
    # Reutiliza a validação canônica do serviço atual.
    produto = produto_service.preparar_novo(db, ProdutoCreate(**dados), tenant)
    # Persiste apenas os campos explicitamente definidos nesta importação.
    data = {k: getattr(produto, k) for k in dados}
    data["custo_final"] = produto.custo_final
    return data, oferta


def _doc(valor):
    return re.sub(r"\D", "", str(valor or ""))


def _chaves_fornecedor(data):
    chaves = [("nome", normalizar(data["nome"]))]
    if data.get("documento"):
        chaves.append(("doc", _doc(data["documento"])))
    return chaves


def _identidade_produto(data, oferta):
    if oferta:
        return ("oferta", oferta["fornecedor_id"], normalizar(oferta["tabela_id"]),
                normalizar(oferta["codigo_fornecedor"]), oferta["acionamento"])
    return ("proprio", normalizar(data["nome"]), normalizar(data.get("unidade_venda")))


def _chaves_produto(data, oferta):
    ident = _identidade_produto(data, oferta)
    return [ident, ("interno", normalizar(data["codigo_interno"]))] if data.get("codigo_interno") else [ident]


def _existentes_produtos(produtos, catalogos):
    by_id = {p.id: p for p in produtos}
    keys, associados, legados = set(), set(), set()
    for fid, tid, pid, oferta in _ofertas(catalogos):
        p = by_id.get(pid)
        if p is None:
            continue
        sku = oferta.get("codigo_fornecedor") or p.codigo_fornecedor
        if sku:
            keys.add(("oferta", fid, normalizar(tid), normalizar(sku), acionamento_oferta(oferta)))
        associados.add(pid)
    for p in produtos:
        if p.codigo_interno:
            keys.add(("interno", normalizar(p.codigo_interno)))
        if p.id not in associados:
            keys.add(("proprio", normalizar(p.nome), normalizar(p.unidade_venda or p.unidade)))
            if p.nome_fornecedor and p.codigo_fornecedor:
                legados.add((normalizar(p.nome_fornecedor), normalizar(p.codigo_fornecedor)))
    return keys, legados


def _exigir_identidade_oferta(keys, oferta):
    if oferta and ("oferta", oferta["fornecedor_id"], normalizar(oferta["tabela_id"]),
                    normalizar(oferta["codigo_fornecedor"]), None) in keys:
        raise ValueError("SKU existente sem acionamento informado. Classifique a oferta antiga antes de incluir versões.")


def _cadastrar_oferta(catalogos, produto_id, oferta):
    fid, tid = str(oferta["fornecedor_id"]), oferta["tabela_id"]
    catalogo = catalogos.setdefault(fid, {
        "condicao_padrao": "SEM_DESCONTO",
        "condicoes_pagamento": {"SEM_DESCONTO": []},
        "tabelas": {},
    })
    tabela = catalogo["tabelas"].setdefault(tid, {"produtos": {}})
    tabela["produtos"][str(produto_id)] = {
        k: v for k, v in oferta.items()
        if k not in {"fornecedor_id", "tabela_id", "condicao", "descontos"}
    }
    tabela["produtos"][str(produto_id)]["produto_id"] = produto_id


def _plano(db, entidade, content, filename, tenant, bloquear=False):
    empresa = _empresa(db, tenant, bloquear)
    eid = empresa.id
    tabela = leitor.ler_tabela(content, filename, ImportacaoConfiguracao())
    headers = [label for _, label in COLUNAS[entidade]]
    if tabela.colunas != headers:
        raise ValueError("Cabeçalhos diferentes do modelo Smart-tec. Baixe o modelo desta tela e mantenha as colunas.")
    fornecedores = db.query(FornecedorDB).filter_by(empresa_id=eid).all()
    catalogos = _catalogos(empresa) if entidade == "produtos" else {}
    if entidade == "produtos":
        existing, legados = _existentes_produtos(db.query(ProdutoDB).filter_by(empresa_id=eid).all(), catalogos)
    else:
        existing = {key for f in fornecedores for key in _chaves_fornecedor({"nome":f.nome, "documento":f.documento})}
        legados = set()
    rows, pendentes = [], []
    seen = set()
    for nr, values in tabela.linhas:
        raw = dict(zip((k for k, _ in COLUNAS[entidade]), values))
        row = {"linha": nr, "nome": raw.get("nome", ""), "status": "inserir", "motivo": "", "fornecedor": raw.get("fornecedor", ""), "tabela": raw.get("tabela", ""), "acionamento": raw.get("acionamento", "")}
        try:
            if entidade == "fornecedores":
                data, oferta = _dados_fornecedor(raw), None
                keys = _chaves_fornecedor(data)
            else:
                data, oferta = _dados_produto(db, tenant, empresa, fornecedores, raw)
                keys = _chaves_produto(data, oferta)
                _exigir_identidade_oferta(existing, oferta)
                if oferta and (normalizar(data["nome_fornecedor"]), normalizar(data["codigo_fornecedor"])) in legados:
                    raise ValueError("Existe SKU legado deste fornecedor sem tabela identificada. Revise o cadastro existente.")
            row["nome"] = data["nome"]
            if oferta:
                row["acionamento"] = oferta["acionamento"]
            if set(keys) & (existing | seen):
                row.update(status="ignorado", motivo="Identificação existente ou repetida; nenhum cadastro será sobrescrito.")
            else:
                pendentes.append((data, oferta))
                seen.update(keys)
        except (ValueError, ValidationError, InvalidOperation) as exc:
            row.update(status="erro", motivo=str(exc) if not isinstance(exc, ValidationError) else "Confira os dados e campos obrigatórios.")
        rows.append(row)
    result = dict(total=len(rows), inserir=sum(r["status"] == "inserir" for r in rows),
                  ignorados=sum(r["status"] == "ignorado" for r in rows),
                  erros=sum(r["status"] == "erro" for r in rows), linhas=rows)
    # Inclui dados normalizados, fornecedor/condição e resultado do cotejo;
    # sempre reprocessa arquivo original, nunca recebe plano do navegador.
    digest = sha256(json.dumps([eid, entidade, sha256(content).hexdigest(), result, pendentes],
                               ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return empresa, dict(result, previa_hash=digest), pendentes


def previa(db, entidade, content, filename, tenant):
    return _plano(db, entidade, content, filename, tenant)[1]


def confirmar(db, entidade, content, filename, tenant, previa_hash, confirmado):
    if not confirmado:
        raise ValueError("Confirme a prévia antes de importar.")
    try:
        empresa, relatorio, pendentes = _plano(db, entidade, content, filename, tenant, True)
        if relatorio["previa_hash"] != previa_hash:
            raise ValueError("A prévia mudou. Analise o arquivo novamente.")
        if relatorio["erros"]:
            raise ValueError("Corrija as linhas com erro antes de importar. Nada foi gravado.")
        config = deepcopy(empresa.configuracoes or {})
        catalogos = config.setdefault(CHAVE_CATALOGOS, {}) if entidade == "produtos" else None
        for data, oferta in pendentes:
            if entidade == "fornecedores":
                db.add(FornecedorDB(**data, empresa_id=empresa.id))
            else:
                produto = ProdutoDB(**data, empresa_id=empresa.id)
                db.add(produto)
                if oferta:
                    db.flush()
                    _cadastrar_oferta(catalogos, produto.id, oferta)
        if entidade == "produtos" and any(oferta for _, oferta in pendentes):
            empresa.configuracoes = config
        db.flush()
        db.commit()
        return dict(relatorio, inseridos=len(pendentes), concluido=True,
                    mensagem=f"{len(pendentes)} novos cadastros importados. Registros existentes preservados.")
    except Exception:
        db.rollback()
        raise


class ProdutoFornecedorInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nome: str = Field(min_length=1, max_length=255)
    modalidade: str = Field(max_length=32)
    acionamento: str = Field(min_length=1, max_length=32)
    fornecedor: str = Field(default="", max_length=255)
    fornecedor_id: int = Field(gt=0)
    tabela: str = Field(min_length=1, max_length=100)
    codigo_fornecedor: str = Field(min_length=1, max_length=100)
    codigo_interno: str = Field(default="", max_length=100)
    unidade: str = Field(max_length=10)
    preco: str = Field(max_length=30)
    area_minima: str = Field(default="", max_length=30)
    cores: str = Field(default="", max_length=4000)
    descricao: str = Field(default="", max_length=4000)


def cadastrar_produto_fornecedor(db, tenant, entrada: ProdutoFornecedorInput):
    """Cadastro individual usa as mesmas regras e transação do importador."""
    try:
        empresa = _empresa(db, tenant, True)
        fornecedores = db.query(FornecedorDB).filter_by(empresa_id=empresa.id).all()
        data, oferta = _dados_produto(db, tenant, empresa, fornecedores, entrada.model_dump())
        if not oferta:
            raise ValueError("Selecione uma forma de compra de fornecedor.")
        catalogos = _catalogos(empresa)
        keys, legados = _existentes_produtos(db.query(ProdutoDB).filter_by(empresa_id=empresa.id).all(), catalogos)
        _exigir_identidade_oferta(keys, oferta)
        if set(_chaves_produto(data, oferta)) & keys:
            raise ValueError("Produto já cadastrado nesta tabela ou código interno em uso.")
        if (normalizar(data["nome_fornecedor"]), normalizar(data["codigo_fornecedor"])) in legados:
            raise ValueError("SKU legado encontrado; confira o cadastro existente antes de continuar.")
        produto = ProdutoDB(**data, empresa_id=empresa.id)
        db.add(produto)
        db.flush()
        config = deepcopy(empresa.configuracoes or {})
        _cadastrar_oferta(config.setdefault(CHAVE_CATALOGOS, {}), produto.id, oferta)
        empresa.configuracoes = config
        db.flush()
        resultado = enriquecer_catalogo_fornecedores(db, empresa.id, [produto])[0]
        db.commit()
        return resultado
    except Exception:
        db.rollback()
        raise


class ProdutoFornecedorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    acionamento: str | None = Field(default=None, max_length=32)
    nome: str = Field(min_length=1, max_length=255)
    preco: str = Field(max_length=30)
    area_minima: str = Field(default="", max_length=30)
    cores: str = Field(default="", max_length=4000)
    descricao: str = Field(default="", max_length=4000)
    situacao: str = Field(default="Ativo", pattern="^(Ativo|Inativo)$")


def atualizar_produto_fornecedor(db, tenant, produto_id, entrada: ProdutoFornecedorUpdate):
    """Atualiza uma oferta identificada, nunca muda o fornecedor/tabela/SKU."""
    try:
        empresa = _empresa(db, tenant, True)
        produto = db.query(ProdutoDB).filter_by(id=produto_id, empresa_id=empresa.id).with_for_update().one_or_none()
        if produto is None:
            raise ValueError("Produto não encontrado na empresa atual.")
        oferta = localizar_catalogo_fornecedor(db, empresa.id, produto.id)
        if oferta is None:
            raise ValueError("O produto não é uma oferta de fornecedor.")
        usuario_id = getattr(tenant, "user_id", None)
        if not usuario_id or not str(usuario_id).isdigit() or int(usuario_id) <= 0:
            raise ValueError("Edição de tabela exige usuário identificado para registrar histórico.")
        preco = _numero(entrada.preco, "Preço bruto da tabela")
        if oferta["modalidade"] == "FORNECEDOR_SOB_MEDIDA":
            minima = _numero(entrada.area_minima, "Área mínima por peça", permite_zero=True)
        elif entrada.area_minima:
            raise ValueError("Produto pronto não informa área mínima.")
        else:
            minima = None
        cores = list(dict.fromkeys(c.strip() for c in entrada.cores.split(";") if c.strip()))
        if len(cores) > 100 or any(len(c) > 100 for c in cores):
            raise ValueError("Informe até 100 cores de até 100 caracteres.")
        nome = _texto(entrada.nome, "Nome", obrigatorio=True)
        descricao = _texto(entrada.descricao, "Descrição", 4000)
        config = deepcopy(empresa.configuracoes or {})
        row = config[CHAVE_CATALOGOS][str(oferta["fornecedor_id"])]["tabelas"][oferta["tabela_id"]]["produtos"][str(produto.id)]
        antes = deepcopy(row)
        if entrada.acionamento is not None:
            drive = _acionamento(entrada.acionamento)
            if oferta["acionamento"] is not None and drive != oferta["acionamento"]:
                raise ValueError("Acionamento faz parte da identidade da oferta. Cadastre a outra versão separadamente.")
            if oferta["acionamento"] is None:
                keys, _ = _existentes_produtos(db.query(ProdutoDB).filter_by(empresa_id=empresa.id).all(), _catalogos(empresa))
                ident = ("oferta", oferta["fornecedor_id"], normalizar(oferta["tabela_id"]),
                         normalizar(row.get("codigo_fornecedor") or produto.codigo_fornecedor), drive)
                if ident in keys:
                    raise ValueError("Já existe oferta com o acionamento selecionado.")
                row["acionamento"] = drive
        row.update(preco_bruto=preco, area_minima_m2=minima, cores=cores)
        custo = float(calcular_custo_liquido(preco, oferta["descontos"]))
        changes = {}
        for k, v in dict(nome=nome, descricao=descricao, valor_custo=custo,
                         custo_final=custo + float(produto.despesas_acessorias or 0) + float(produto.outras_despesas or 0),
                         varia_cor=bool(cores), situacao=entrada.situacao, status_comercial=entrada.situacao).items():
            if getattr(produto, k) != v:
                changes[k] = {"antes": getattr(produto, k), "depois": v}
                setattr(produto, k, v)
        if antes != row:
            changes["oferta_fornecedor"] = {"antes": antes, "depois": deepcopy(row)}
            empresa.configuracoes = config
        if changes:
            db.add(ProdutoHistoricoAlteracaoDB(empresa_id=empresa.id, produto_id=produto.id,
                                             usuario_id=int(usuario_id), alteracoes=changes))
        db.flush()
        resultado = enriquecer_catalogo_fornecedores(db, empresa.id, [produto])[0]
        db.commit()
        return resultado
    except Exception:
        db.rollback()
        raise
