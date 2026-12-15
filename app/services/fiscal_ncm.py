"""Classificação assistida: aprovação humana e evidências por empresa."""
import hashlib
import json
import re
import unicodedata
from datetime import date, datetime
from difflib import SequenceMatcher

import requests
from sqlalchemy import inspect

from app.models.fiscal import ClassificacaoNcmDB, VersaoNcmDB, ContextoNcmDB
from app.models.produto import ProdutoDB
from app.models.fiscal_produto import FiscalProdutoDB
from app.services.fiscal_infra import autorizar, auditar, exigir_instalacao, hash_json
from app.services.fiscal_crypto import InfraFiscalIndisponivel


URL_NCM = "https://portalunico.siscomex.gov.br/classif/api/publico/nomenclatura/download/json?perfil=PUBLICO"
MAX_NCM = 15000000


def normalizar(texto):
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", unicodedata.normalize("NFKD", texto).encode(
        "ascii", "ignore").decode().lower()).split())


def baixar_oficial():
    try:
        with requests.get(URL_NCM, timeout=(5, 40), stream=True, allow_redirects=False) as response:
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError("Resposta inesperada da fonte oficial.")
            partes, tamanho = [], 0
            for parte in response.iter_content(65536):
                tamanho += len(parte)
                if tamanho > MAX_NCM:
                    raise ValueError("Tabela NCM excede o limite.")
                partes.append(parte)
            return b"".join(partes)
    except requests.RequestException as exc:
        raise InfraFiscalIndisponivel("Download da tabela oficial NCM indisponível. Versão anterior preservada.") from exc


def importar_tabela(db, tenant, conteudo):
    empresa = autorizar(db, tenant)
    exigir_instalacao(db)
    if len(conteudo) > MAX_NCM:
        raise ValueError("Tabela NCM excede o limite.")
    try:
        dados = json.loads(conteudo)
        versao = dados["Data_Ultima_Atualizacao_NCM"]
        if not isinstance(versao, str) or not versao or len(versao) > 200:
            raise ValueError()
        hierarquia = {}
        for linha in dados["Nomenclaturas"]:
            codigo = linha["Codigo"].replace(".", "")
            if re.fullmatch(r"[0-9]{2,7}", codigo):
                if "Data_Inicio" not in linha and "Data_Fim" not in linha:
                    continue

                inicio = datetime.strptime(linha["Data_Inicio"], "%d/%m/%Y").date()
                fim = datetime.strptime(linha["Data_Fim"], "%d/%m/%Y").date()
                if inicio > fim or not linha["Descricao"]:
                    raise ValueError()
                hierarquia.setdefault(codigo, []).append({
                    "descricao": linha["Descricao"],
                    "inicio": inicio.isoformat(),
                    "fim": fim.isoformat(),
                })

        codigos = {}
        for linha in dados["Nomenclaturas"]:
            codigo = linha["Codigo"].replace(".", "")
            if not re.fullmatch(r"[0-9]{2,8}", codigo):
                raise ValueError()
            if len(codigo) != 8:
                continue
            inicio = datetime.strptime(linha["Data_Inicio"], "%d/%m/%Y").date()
            fim = datetime.strptime(linha["Data_Fim"], "%d/%m/%Y").date()
            if codigo in codigos or inicio > fim or not linha["Descricao"]:
                raise ValueError()
            contexto = []
            for tamanho in range(2, 8):
                for pai in hierarquia.get(codigo[:tamanho], []):
                    if pai["inicio"] <= inicio.isoformat() and pai["fim"] >= fim.isoformat():
                        contexto.append(pai["descricao"])

            codigos[codigo] = {
                "descricao": linha["Descricao"],
                "inicio": inicio.isoformat(),
                "fim": fim.isoformat(),
                "contexto": " > ".join(contexto),
            }
        if not codigos:
            raise ValueError()
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Tabela NCM oficial com estrutura ou vigência inválida.") from exc
    sha = hashlib.sha256(conteudo).hexdigest()
    row = db.query(VersaoNcmDB).filter_by(empresa_id=empresa, sha256=sha).one_or_none()
    if row is None:
        row = VersaoNcmDB(empresa_id=empresa, versao=versao, origem=URL_NCM, sha256=sha, conteudo={c: {k: v for k, v in item.items() if k != "contexto"} for c, item in codigos.items()})
        db.add(row)
        db.flush()
        auditar(db, tenant, "TABELA_NCM_IMPORTADA", {"versao_id": row.id, "sha256": sha, "codigos": len(codigos)})
    else:
        campos_oficiais = ("descricao", "inicio", "fim")

        def dados_originais(itens):
            return {
                codigo: {campo: item[campo] for campo in campos_oficiais}
                for codigo, item in itens.items()
            }

        if dados_originais(row.conteudo) != dados_originais(codigos):
            raise ValueError("Conteudo oficial divergente para o mesmo SHA256.")

    contextos = {
        codigo: item["contexto"]
        for codigo, item in codigos.items()
        if item.get("contexto")
    }

    complemento = db.query(ContextoNcmDB).filter_by(
        versao_id=row.id, empresa_id=empresa
    ).one_or_none()

    if complemento is None:
        db.add(ContextoNcmDB(
            versao_id=row.id,
            empresa_id=empresa,
            contexto=contextos,
        ))
        db.flush()
        auditar(db, tenant, "TABELA_NCM_CONTEXTO_REGISTRADO", {
            "versao_id": row.id,
            "sha256": sha,
            "codigos": len(contextos),
        })
    elif complemento.contexto != contextos:
        raise ValueError("Contexto NCM divergente para a mesma versao.")

    return {"id": row.id, "empresa_id": empresa, "versao": row.versao, "sha256": sha, "codigos": len(row.conteudo)}


def _produto(db, tenant, produto_id, bloquear=False):
    empresa = autorizar(db, tenant)
    exigir_instalacao(db)
    query = db.query(ProdutoDB).filter_by(
        id=produto_id, empresa_id=empresa
    )
    produto = (
        query.with_for_update() if bloquear else query
    ).one_or_none()
    if produto is None:
        raise LookupError("Produto não encontrado para a empresa ativa.")
    if normalizar(produto.tipo_produto or "") in {"servico", "servicos"}:
        raise ValueError("NCM não se aplica a cadastro de serviço.")
    return produto


def _vigente(versao, codigo):
    item = versao.conteudo.get(codigo)
    hoje = date.today().isoformat()
    return bool(item and item["inicio"] <= hoje <= item["fim"])


def _cadastro(produto):
    return hash_json({c: getattr(produto, c) for c in (
        "nome", "descricao", "tipo_produto", "material_tecido", "modelo_tecnico", "familia_tecnica",
        "grupo_tecnico", "ncm", "unidade", "produto_base", "variacao_tamanho", "variacao_lado",
        "linha", "modelo", "tipo_cortina_persiana", "largura", "altura", "comprimento", "peso",
        "unidade_compra", "unidade_controle", "unidade_venda",
    )})


def ncm_aprovado(db, empresa_id, produto):
    tabelas = inspect(db.connection()).get_table_names()
    if "fiscal_ncm_aprovacoes" not in tabelas or "fiscal_ncm_versoes" not in tabelas:
        return None
    versao = db.query(VersaoNcmDB).filter_by(empresa_id=empresa_id).order_by(VersaoNcmDB.id.desc()).first()
    row = db.query(ClassificacaoNcmDB).filter_by(
        empresa_id=empresa_id, produto_id=produto.id,
    ).order_by(ClassificacaoNcmDB.id.desc()).first()
    if not versao or not row or not _vigente(versao, row.codigo) or row.caracteristicas["cadastro_hash"] != _cadastro(produto):
        return None
    origem = db.query(VersaoNcmDB).filter_by(id=row.versao_id, empresa_id=empresa_id).one()
    anterior = origem.conteudo.get(row.codigo)
    atual = versao.conteudo.get(row.codigo)

    if not anterior or not atual:
        return None

    if any(anterior.get(campo) != atual.get(campo)
           for campo in ("descricao", "inicio", "fim")):
        return None

    if origem.id != versao.id:
        if "fiscal_ncm_contextos" not in tabelas:
            return None

        def contexto_oficial(versao_id):
            complemento = db.query(ContextoNcmDB).filter_by(
                versao_id=versao_id,
                empresa_id=empresa_id,
            ).one_or_none()

            if complemento is None:
                return None

            return complemento.contexto.get(row.codigo, "")

        contexto_anterior = contexto_oficial(origem.id)
        contexto_atual = contexto_oficial(versao.id)

        if contexto_anterior is None or contexto_atual is None:
            return None

        if contexto_anterior != contexto_atual:
            return None
    return {"codigo": row.codigo, "aprovacao_id": row.id, "versao_id": versao.id}


def aprovar(db, tenant, produto_id, dados):
    produto = _produto(db, tenant, produto_id, bloquear=True)
    versao = db.query(VersaoNcmDB).filter_by(id=dados.versao_id, empresa_id=tenant.empresa_id).one_or_none()
    if versao is None or not _vigente(versao, dados.codigo):
        raise ValueError("Código NCM não vigente na versão oficial selecionada.")
    ultima = db.query(VersaoNcmDB).filter_by(empresa_id=tenant.empresa_id).order_by(VersaoNcmDB.id.desc()).first()
    if ultima.id != versao.id:
        raise ValueError("Aprovação exige a última versão oficial instalada.")
    caracteristicas = dados.caracteristicas.model_dump()
    if normalizar(caracteristicas["descricao"]) != normalizar(produto.nome):
        raise ValueError("Descrição técnica deve identificar o produto selecionado.")
    ncm_anterior = produto.ncm

    fiscal = db.query(FiscalProdutoDB).filter_by(
        empresa_id=tenant.empresa_id,
        produto_id=produto.id
    ).one_or_none()

    if fiscal is None:
        fiscal = FiscalProdutoDB(
            empresa_id=tenant.empresa_id,
            produto_id=produto.id
        )
        db.add(fiscal)

    fiscal_anterior = fiscal.ncm

    produto.ncm = dados.codigo
    fiscal.ncm = dados.codigo

    db.flush()

    row = ClassificacaoNcmDB(
        empresa_id=tenant.empresa_id, produto_id=produto.id, versao_id=versao.id,
        codigo=dados.codigo, caracteristicas={**caracteristicas, "cadastro_hash": _cadastro(produto)},
        origem=dados.origem, justificativa=dados.justificativa, usuario_id=int(tenant.user_id),
    )
    db.add(row)
    db.flush()
    auditar(db, tenant, "NCM_APROVADO", {"aprovacao_id": row.id, "produto_id": produto.id,
                                       "versao_id": versao.id, "codigo": row.codigo,
                                        "ncm_anterior": ncm_anterior,
                                        "ncm_fiscal_anterior": fiscal_anterior})
    return {"id": row.id, "codigo": row.codigo, "produto_alterado": ncm_anterior != dados.codigo, "cadastro_fiscal_sincronizado": True, "aprovado_por": row.usuario_id}


def classificar(db, tenant, produto_id, caracteristicas):
    produto = _produto(db, tenant, produto_id)
    versao = db.query(VersaoNcmDB).filter_by(empresa_id=tenant.empresa_id).order_by(VersaoNcmDB.id.desc()).first()
    if versao is None:
        return {"situacao": "PENDENTE", "motivo": "Tabela oficial não instalada.", "sugestoes": []}
    criterios = caracteristicas.model_dump()
    perfil = {k: normalizar(v) for k, v in criterios.items()}
    if perfil["descricao"] != normalizar(produto.nome):
        raise ValueError("Descrição incompatível com o produto selecionado.")
    aprovacoes = db.query(ClassificacaoNcmDB).filter_by(empresa_id=tenant.empresa_id).order_by(
        ClassificacaoNcmDB.id.desc()).all()
    atuais = {}
    for row in aprovacoes:
        atuais.setdefault(row.produto_id, row)
    sugestoes = []
    for row in atuais.values():
        if not _vigente(versao, row.codigo):
            continue
        origem = db.query(ProdutoDB).filter_by(id=row.produto_id, empresa_id=tenant.empresa_id).one_or_none()
        if origem is None or row.caracteristicas["cadastro_hash"] != _cadastro(origem):
            continue
        anterior = {k: normalizar(row.caracteristicas[k]) for k in criterios}
        exato = perfil == anterior
        validado = ncm_aprovado(db, tenant.empresa_id, produto) if row.produto_id == produto_id else None
        if row.produto_id == produto_id and exato and validado:
            return {"situacao": "VALIDADO", "codigo": row.codigo, "aprovacao_id": row.id,
                    "versao_id": versao.id, "versao_aprovacao_id": row.versao_id, "origem": row.origem,
                    "aprovado_por": row.usuario_id, "aprovado_em": row.aprovado_em, "sugestoes": []}
        # Nome sozinho nunca gera sugestão técnica.
        tecnicos = ("composicao", "finalidade", "tipo", "funcionamento")
        score = sum(SequenceMatcher(None, perfil[k], anterior[k]).ratio() for k in tecnicos) / len(tecnicos)
        if score >= 0.75:
            sugestoes.append({"codigo": row.codigo, "aprovacao_origem_id": row.id,
                              "similaridade": round(score, 3), "exige_aprovacao": True})
    # NCM legado é candidato, nunca evidência de validação.
    if produto.ncm and _vigente(versao, produto.ncm):
        sugestoes.append({"codigo": produto.ncm, "origem": "CADASTRO_NAO_VALIDADO", "exige_aprovacao": True})
    return {"situacao": "SUGESTAO" if sugestoes else "PENDENTE", "versao_id": versao.id,
            "sugestoes": sorted(sugestoes, key=lambda x: x.get("similaridade", 0), reverse=True)[:10]}


def pesquisar_ncm(db, tenant, busca, limite=30):
    empresa = autorizar(db, tenant)
    exigir_instalacao(db)

    versao = db.query(VersaoNcmDB).filter_by(
        empresa_id=empresa
    ).order_by(VersaoNcmDB.id.desc()).first()

    if versao is None:
        raise ValueError("Tabela oficial NCM nao instalada.")

    termo = normalizar(str(busca or ""))
    numerico = re.sub(r"[.\s-]", "", str(busca or ""))

    if len(termo) < 2:
        return []

    limite = max(1, min(int(limite), 100))
    palavras = termo.split()
    resultados = []

    complemento = db.query(ContextoNcmDB).filter_by(
        versao_id=versao.id, empresa_id=empresa
    ).one_or_none()

    contextos = complemento.contexto if complemento else {}

    for ncm, item_original in versao.conteudo.items():
        item = {
            **item_original,
            "contexto": contextos.get(ncm, item_original.get("contexto", "")),
        }

        if not _vigente(versao, ncm):
            continue

        descricao = normalizar(item["descricao"])
        contexto = normalizar(item.get("contexto", ""))
        descricao_completa = f"{contexto} {descricao}".strip()

        equivalencias = {
            "persiana": "estores",
            "persianas": "estores",
        }

        palavras_busca = [
            equivalencias.get(p, p) for p in palavras
        ]
        score = 0

        if numerico.isdigit():

            if ncm == numerico:
                score = 100
            elif ncm.startswith(numerico):
                score = 80

        else:

            if descricao == termo:
                score = 100
            elif termo in descricao:
                score = 90
            elif all(p in descricao for p in palavras):
                score = 70
            elif all(p in descricao_completa for p in palavras):
                score = 60
            elif all(p in descricao_completa for p in palavras_busca):
                score = 40

        if score:
            resultados.append({
                "codigo": ncm,
                "descricao": " > ".join(filter(None, [item.get("contexto"), item["descricao"]])),
                "versao_id": versao.id,
                "vigente": True,
                "relevancia": score,
                "exige_aprovacao": True
            })

    resultados.sort(
        key=lambda item: (
            -item["relevancia"],
            item["codigo"]
        )
    )

    return resultados[:limite]
