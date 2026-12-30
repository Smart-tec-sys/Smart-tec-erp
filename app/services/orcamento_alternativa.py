"""Uma alternativa comercial vinculada ao orçamento, sem novo pedido/numeração.

A proposta é calculada no servidor, usando as mesmas regras do orçamento.
Os itens não alterados mantêm o snapshot original. Nunca confiar em totais
enviados pelo cliente. Na escolha, verificar a versão e recalcular antes
de substituir o orçamento principal na mesma transação.
"""
from copy import deepcopy
from decimal import Decimal, ROUND_DOWN
from hashlib import sha256
import json
import re
import unicodedata
from types import SimpleNamespace

from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import selectinload

from app.models.orcamento import OrcamentoDB
from app.models.pedido import PedidoDB
from app.models.produto import ProdutoDB
from app.models.servico import ServicoDB
from app.schemas.orcamento import OrcamentoInput, OrcamentoItemInput, OrcamentoAlternativaInput
from app.services import orcamento_service as service
from app.services.catalogo_fornecedor import localizar_catalogo_fornecedor, acionamento_item
from app.services.composicao_comercial import calcular_itens, calcular_composicao, ITEM_PERSISTED_FIELDS, _dinheiro
from app.services.rolo_simulacao import _tipo_rolo
from app.tenant.isolation import require_tenant


def _hash(valor):
    return sha256(json.dumps(jsonable_encoder(valor), sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _base(doc):
    base = service._dict(doc)
    # Gravar somente a alternativa não altera a versão do conteúdo comercial.
    base.pop("atualizado_em", None)
    return base


def _doc(db, oid, tenant, lock=False):
    empresa = require_tenant(tenant)
    q = db.query(OrcamentoDB).options(selectinload(OrcamentoDB.itens), selectinload(OrcamentoDB.parcelas_pagamento)).filter_by(id=oid, empresa_id=empresa)
    if lock:
        q = q.with_for_update()
    doc = q.one_or_none()
    if doc is None:
        raise ValueError("Orçamento não encontrado na empresa ativa.")
    return doc


def _editavel(db, doc):
    if doc.status != "EM_ABERTO":
        raise ValueError("Somente orçamento em aberto pode receber uma alternativa.")
    if db.query(PedidoDB.id).filter_by(empresa_id=doc.empresa_id, orcamento_id=doc.id).first():
        raise ValueError("Este orçamento já foi convertido em venda.")


def _produto(db, tid, pid):
    p = db.query(ProdutoDB).filter_by(id=pid, empresa_id=tid).one_or_none()
    if p is None or str(p.situacao).upper() != "ATIVO" or str(p.status_comercial or "ATIVO").upper() in {"INATIVO", "INATIVA"}:
        raise ValueError("Produto ativo não encontrado na empresa atual.")
    return p


def _entrada_item(db, doc, original, escolha, drive):
    dados = deepcopy(original.dados_tecnicos or {})
    if original.tipo_item != "PRODUTO" or not original.produto_id or dados.get("tipo_fornecimento") == "SUBSTITUICAO_TECIDO" or dados.get("acessorio_rolo"):
        raise ValueError("Selecione somente persianas com versão de acionamento cadastrada.")
    p = _produto(db, doc.empresa_id, original.produto_id)
    oferta = localizar_catalogo_fornecedor(db, doc.empresa_id, p.id)
    valores = service._item_dict(original)
    valores.update(recalcular=True, preco_unitario_manual=False)
    # Preço negociado no acionamento anterior não se transfere para o novo.
    # Desconto comercial (valor fixo) é mantido; validar os totais na prévia.
    novo_dados = {k: deepcopy(dados[k]) for k in ("instalacao_rolo",) if k in dados}
    if oferta:
        if escolha.motor_produto_id or escolha.kit_produto_id or not escolha.produto_id:
            raise ValueError("Escolha a versão completa na tabela do fornecedor.")
        if acionamento_item(oferta) not in {"manual", "motorizado"}:
            raise ValueError("Classifique o acionamento da oferta original antes de gerar alternativa.")
        salvo = dados.get("fornecedor") or {}
        if any(salvo.get(k) != oferta.get(k) for k in ("fornecedor_id", "tabela_id", "acionamento")):
            raise ValueError("A oferta de origem diverge da versão salva. Revise o orçamento.")
        destino = _produto(db, doc.empresa_id, escolha.produto_id)
        nova = localizar_catalogo_fornecedor(db, doc.empresa_id, destino.id)
        if not nova or acionamento_item(nova) != drive or any(nova.get(k) != oferta.get(k) for k in ("fornecedor_id", "tabela_id", "modalidade", "unidade")):
            raise ValueError("A alternativa deve pertencer ao mesmo fornecedor, tabela, modalidade e acionamento solicitado.")
        if p.modelo_tecnico and destino.modelo_tecnico and p.modelo_tecnico.strip().casefold() != destino.modelo_tecnico.strip().casefold():
            raise ValueError("Modelo técnico da alternativa diferente do original.")
        if nova.get("cores") and original.cor not in nova["cores"]:
            raise ValueError("A cor selecionada não está disponível na versão alternativa.")
        valores.update(produto_id=destino.id, descricao=destino.nome, codigo_interno=destino.codigo_interno,
                       grupo_tecnico=destino.grupo_tecnico, modelo_tecnico=destino.modelo_tecnico, acionamento=drive)
    else:
        if dados.get("tipo_fornecimento") in {"FORNECEDOR_SOB_MEDIDA", "FORNECEDOR_PRONTO"}:
            raise ValueError("Oferta original indisponível; não é permitido trocar para fabricação.")
        if escolha.produto_id not in (None, p.id) or _tipo_rolo(p) not in {"MANUAL", "MOTORIZADA"}:
            raise ValueError("Conversão de fabricação disponível para Rolô com receita técnica.")
        if drive == "motorizado":
            if not escolha.motor_produto_id or not escolha.kit_produto_id:
                raise ValueError("Selecione um motor e conjunto técnico compatíveis.")
            novo_dados["rolo"] = {"motor_produto_id": escolha.motor_produto_id, "kit_produto_id": escolha.kit_produto_id, "incluir_kit_instalacao": True}
        else:
            if escolha.motor_produto_id or escolha.kit_produto_id:
                raise ValueError("Opção manual não utiliza motor.")
            novo_dados["rolo"] = {"comando_manual": "CONVENCIONAL"}
        # O nome técnico pode ser legado; o PDF identifica o acionamento real.
        nome = re.sub(r"\s*(?:[—–-]\s*)?\b(?:manual|motorizad[oa])\b\s*$", "", p.nome, flags=re.I).strip()
        valores.update(descricao=f"{nome} — {'Manual' if drive == 'manual' else 'Motorizada'}", acionamento=drive)
    valores["dados_tecnicos"] = novo_dados
    return OrcamentoItemInput(**valores)


VERSAO_ALTERNATIVA = 2


def _instalacao_drive(descricao, categoria=None):
    texto = " ".join("".join(c for c in unicodedata.normalize("NFD", descricao or "")
                              if not unicodedata.combining(c)).upper().split())
    cat = "".join(c for c in unicodedata.normalize("NFD", categoria or "")
                  if not unicodedata.combining(c)).upper()
    if "INSTALAC" in cat and re.fullmatch(r"PERSIANAS? ROLO", texto):
        return "manual"
    if re.fullmatch(r"INSTALACAO (?:DE )?PERSIANAS?(?: ROLO)? MOTORIZADAS?", texto):
        return "motorizado"
    if re.fullmatch(r"INSTALACAO (?:DE )?PERSIANAS?(?: ROLO)?(?: MANUA(?:L|IS))?", texto):
        return "manual"
    return None


def _drive_item(item):
    fornecedor = (item.dados_tecnicos or {}).get("fornecedor") or {}
    valor = str(fornecedor.get("acionamento") or item.acionamento or "").casefold()
    return "motorizado" if valor in {"motorizado", "motorizada"} else "manual" if valor == "manual" else None


def _entradas(db, doc, entrada):
    escolhas = {i.item_id: i for i in entrada.itens}
    servicos = {i.item_id: i.servico_id for i in entrada.servicos}
    if len(escolhas) != len(entrada.itens) or not escolhas.keys() <= {i.id for i in doc.itens}:
        raise ValueError("Itens da alternativa não pertencem ao orçamento.")
    if len(servicos) != len(entrada.servicos) or escolhas.keys() & servicos.keys():
        raise ValueError("Serviços da alternativa duplicados ou inválidos.")
    oposto = "manual" if entrada.acionamento == "motorizado" else "motorizado"
    convertidos = [i for i in doc.itens if i.id in escolhas and _drive_item(i) == oposto]
    # O catálogo legado possui "PERSIANA ROLÔ" na categoria Instalação.
    # Reconhecer esse nome somente quando a categoria confirma o serviço.
    catalogo = db.query(ServicoDB).filter_by(empresa_id=doc.empresa_id).all()
    por_id = {s.id: s for s in catalogo}
    def drive_servico(i):
        salvo = por_id.get(i.servico_id)
        return _instalacao_drive(i.descricao, salvo.categoria if salvo else None)
    instalacoes = [i for i in doc.itens if i.tipo_item == "SERVICO" and
                   drive_servico(i) == oposto]
    if not servicos.keys() <= {i.id for i in instalacoes}:
        raise ValueError("Somente a instalação do acionamento anterior pode ser substituída.")
    if instalacoes:
        if any(i.tipo_item == "PRODUTO" and _drive_item(i) == oposto and
               i.id not in escolhas for i in doc.itens):
            raise ValueError("Revise a instalação compartilhada: nem todas as peças do acionamento anterior foram convertidas.")
        if sum(Decimal(str(i.quantidade)) for i in instalacoes if i.unidade == "UN") > sum(
                Decimal(str(i.quantidade)) for i in convertidos):
            raise ValueError("Quantidade de instalações maior que as peças convertidas. Revise os serviços do orçamento.")
    substituicoes = {}
    for original in instalacoes:
        candidatos = [s for s in catalogo if s.situacao == "ATIVO"
                      and _instalacao_drive(s.descricao, s.categoria) == entrada.acionamento
                      and s.unidade == original.unidade and s.tipo_calculo == "POR_UNIDADE"]
        if original.id in servicos:
            candidatos = [s for s in candidatos if s.id == servicos[original.id]]
        if len(candidatos) != 1:
            raise ValueError("Selecione um serviço de instalação correspondente ativo na empresa, com a mesma unidade.")
        destino = candidatos[0]
        valores = service._item_dict(original)
        valores.update(servico_id=destino.id, descricao="Instalação de Persianas" if
                       entrada.acionamento == "manual" else "Instalação de Persianas Motorizadas",
                       codigo_interno=destino.codigo, recalcular=True, preco_unitario_manual=False,
                       dados_tecnicos=None)
        substituicoes[original.id] = OrcamentoItemInput(**valores)
    return [_entrada_item(db, doc, i, escolhas[i.id], entrada.acionamento) if i.id in escolhas
            else substituicoes[i.id] if i.id in substituicoes
            else OrcamentoItemInput(**service._item_dict(i)) for i in doc.itens]


def _parcelas(base, total):
    parcelas = deepcopy(base["pagamento_parcelas"])
    if not parcelas:
        return parcelas
    soma = sum((_dinheiro(p["valor"]) for p in parcelas), Decimal("0"))
    if soma <= 0 or soma != _dinheiro(base["total_cliente_final"]):
        raise ValueError("Revise as parcelas do orçamento principal.")
    centavos = int(_dinheiro(total) * 100)
    exatos = [Decimal(centavos) * _dinheiro(p["valor"]) / soma for p in parcelas]
    pisos = [int(v.to_integral_value(rounding=ROUND_DOWN)) for v in exatos]
    ordem = sorted(range(len(pisos)), key=lambda i: (-(exatos[i] - pisos[i]), i))
    for i in ordem[:centavos - sum(pisos)]:
        pisos[i] += 1
    if min(pisos) <= 0:
        raise ValueError("O total da alternativa não permite manter a quantidade de parcelas.")
    for p, valor in zip(parcelas, pisos):
        p["valor"] = float(Decimal(valor) / 100)
    return parcelas


def calcular(db, doc, entrada):
    base = _base(doc)
    # Acessórios compartilhados podem depender do acionamento anterior.
    if any((i.dados_tecnicos or {}).get("acessorio_rolo") for i in doc.itens):
        raise ValueError("Revise os acessórios de acionamento antes de criar a alternativa.")
    if "CONDICOES DE PAGAMENTO (alternativas" in (doc.observacao or ""):
        raise ValueError("Atualize as condições de pagamento antigas para os campos estruturados antes de gerar a alternativa.")
    itens = _entradas(db, doc, entrada)
    # Cópias não mapeadas, sem alterar a sessão/itens originais durante a simulação.
    copia = SimpleNamespace(itens=[SimpleNamespace(id=i.id, **{k: deepcopy(getattr(i, k)) for k in ITEM_PERSISTED_FIELDS}) for i in doc.itens])
    data = OrcamentoInput(**{**base, "itens": itens})
    calcular_itens(db, copia, data, doc.empresa_id, SimpleNamespace)
    calcular_composicao(copia, data)
    resultado = deepcopy(base)
    for campo in ("total", "total_final", "percentual_parceiro", "incluir_rt", "tipo_rt", "percentual_rt", "valor_rt",
                  "valor_parceiro", "base_protegida", "valor_taxa_bancaria", "total_cliente_final", "incluir_taxa_bancaria", "taxa_bancaria_percentual"):
        resultado[campo] = jsonable_encoder(getattr(copia, campo))
    resultado["itens"] = [service._item_dict(i) for i in copia.itens]
    resultado["pagamento_parcelas"] = _parcelas(base, copia.total_cliente_final)
    resultado["pagamento_total"] = float(sum((_dinheiro(p["valor"]) for p in resultado["pagamento_parcelas"]), Decimal("0")))
    return jsonable_encoder(resultado)


def consultar(db, oid, tenant):
    doc = _doc(db, oid, tenant)
    alt = doc.alternativa_acionamento
    if not alt:
        return None
    return {**deepcopy(alt), "vigente": alt.get("versao") == VERSAO_ALTERNATIVA and alt["base"] == _hash(_base(doc)), "editavel": doc.status == "EM_ABERTO"}


def gerar(db, oid, tenant, entrada):
    try:
        doc = _doc(db, oid, tenant, lock=True)
        _editavel(db, doc)
        proposta = calcular(db, doc, entrada)
        alt = {"versao": VERSAO_ALTERNATIVA, "base": _hash(_base(doc)), "acionamento": entrada.acionamento, "entrada": entrada.model_dump(), "proposta": proposta}
        alt["revisao"] = _hash(alt)
        doc.alternativa_acionamento = alt
        db.commit()
        return {**alt, "vigente": True, "editavel": True}
    except Exception:
        db.rollback()
        raise


def aplicar(db, oid, tenant, revisao):
    try:
        doc = _doc(db, oid, tenant, lock=True)
        _editavel(db, doc)
        alt = doc.alternativa_acionamento
        if not alt or alt.get("versao") != VERSAO_ALTERNATIVA or alt["revisao"] != revisao or alt["base"] != _hash(_base(doc)):
            raise ValueError("O orçamento principal ou a alternativa mudou. Gere uma nova alternativa.")
        entrada = OrcamentoAlternativaInput(**alt["entrada"])
        nova = calcular(db, doc, entrada)
        if _hash(nova) != _hash(alt["proposta"]):
            raise ValueError("Preço ou composição técnica mudou desde o PDF. Gere uma nova proposta antes de aplicar.")
        # _fill recalcula os itens alterados e valida o pagamento; os demais itens
        # preservam seus snapshots e IDs. Não cria outra venda nem aprova sozinho.
        itens = _entradas(db, doc, entrada)
        data = OrcamentoInput(**{**nova, "itens": itens})
        service._fill(db, doc, data, doc.empresa_id)
        doc.alternativa_acionamento = None
        db.flush()
        depois = _base(doc)
        # Não aceitar divergência monetária por concorrência durante a escolha.
        for campo in ("total", "total_final", "total_cliente_final"):
            if _dinheiro(depois[campo]) != _dinheiro(nova[campo]):
                raise ValueError("Valor final divergente da proposta. Nenhuma alteração aplicada.")
        db.commit()
        return service.obter(db, oid, tenant)
    except Exception:
        db.rollback()
        raise
