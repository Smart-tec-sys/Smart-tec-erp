from datetime import date, datetime, timezone
from app.services.origem_comercial import CLIENTE_FINAL_CAMPOS, validar_origem_comercial
from decimal import Decimal

from sqlalchemy.orm import Session, selectinload

from app.models.orcamento import OrcamentoDB
from app.models.financeiro import FinanceiroDB
from app.models.pedido import PedidoDB, PedidoItemDB


def _empresa_id(tenant) -> int:
    empresa_id = getattr(tenant, "empresa_id", None)

    if empresa_id is None:
        empresa = getattr(tenant, "empresa", None)
        empresa_id = getattr(empresa, "id", None)

    if empresa_id is None:
        empresa_id = getattr(tenant, "id", None)

    if empresa_id is None:
        raise RuntimeError("Tenant atual sem empresa_id.")

    return int(empresa_id)


def _decimal(valor, padrao="0.00"):
    if valor is None:
        return Decimal(padrao)

    return Decimal(str(valor))


def _item_dict(item: PedidoItemDB) -> dict:
    return {
        "id": item.id,
        "tipo_item": item.tipo_item or "PRODUTO",
        "produto_id": item.produto_id,
        "servico_id": item.servico_id,
        "descricao": item.descricao,
        "codigo_interno": item.codigo_interno,
        "grupo_tecnico": item.grupo_tecnico,
        "modelo_tecnico": item.modelo_tecnico,
        "unidade": item.unidade,
        "quantidade": _decimal(item.quantidade, "0.0000"),
        "largura": _decimal(item.largura, "0.000"),
        "altura": _decimal(item.altura, "0.000"),
        "area": _decimal(item.area, "0.0000"),
        "preco_unitario": _decimal(item.preco_unitario, "0.0000"),
        "desconto": _decimal(item.desconto),
        "subtotal": _decimal(item.subtotal),
        "observacao_item": item.observacao_item,
        "material": item.material,
        "cor": item.cor,
        "acionamento": item.acionamento,
        "lado_comando": item.lado_comando,
        "ambiente": item.ambiente,
        "calculo_producao_status": item.calculo_producao_status,
        "dados_tecnicos": item.dados_tecnicos,
    }


def _pedido_dict(pedido: PedidoDB) -> dict:
    return {
        "id": pedido.id,
        "numero": pedido.numero,
        "empresa_id": pedido.empresa_id,
        "cliente_id": pedido.cliente_id,
        "cliente_final_nome": pedido.cliente_final_nome,
        "cliente_final_documento": pedido.cliente_final_documento,
        "cliente_final_telefone": pedido.cliente_final_telefone,
        "cliente_final_email": pedido.cliente_final_email,
        "cliente_final_endereco": pedido.cliente_final_endereco,

        "orcamento_id": pedido.orcamento_id,
        "vendedor_id": pedido.vendedor_id,
        "parceiro_id": pedido.parceiro_id,
        "representante_id": pedido.representante_id,
        "orcamento_numero": (
            pedido.orcamento.numero
            if pedido.orcamento is not None
            else None
        ),
        "status": pedido.status,
        "producao_aprovado_por": pedido.producao_aprovado_por,
        "producao_aprovado_em": pedido.producao_aprovado_em,
        "producao_liberado_por": pedido.producao_liberado_por,
        "producao_liberado_em": pedido.producao_liberado_em,
        "producao_historico": pedido.producao_historico or [],
        "perfil_comercial": pedido.perfil_comercial or "VAREJO",
        "data_venda": pedido.data_venda,
        "prazo_entrega": pedido.prazo_entrega,
        "canal_venda": pedido.canal_venda,
        "total": _decimal(pedido.total),
        "desconto": _decimal(pedido.desconto),
        "total_final": _decimal(pedido.total_final),
        "percentual_parceiro": pedido.percentual_parceiro,
        "incluir_rt": pedido.incluir_rt,
        "tipo_rt": pedido.tipo_rt,
        "percentual_rt": pedido.percentual_rt,
        "valor_rt": pedido.valor_rt,
        "incluir_taxa_bancaria": pedido.incluir_taxa_bancaria,
        "taxa_bancaria_percentual": pedido.taxa_bancaria_percentual,
        "valor_parceiro": pedido.valor_parceiro,
        "valor_taxa_bancaria": pedido.valor_taxa_bancaria,
        "total_cliente_final": pedido.total_cliente_final,
        "pagamento_modalidade": pedido.pagamento_modalidade,
        "pagamento_numero_parcelas": pedido.pagamento_numero_parcelas,
        "pagamento_intervalo_dias": pedido.pagamento_intervalo_dias,
        "pagamento_primeiro_vencimento": pedido.pagamento_primeiro_vencimento,
        "pagamento_parcelas": [
            {
                "id": parcela.id,
                "numero": parcela.numero,
                "tipo": parcela.tipo,
                "valor": parcela.valor,
                "vencimento": parcela.vencimento,
                "forma_pagamento_id": parcela.forma_pagamento_id,
                "forma_pagamento_nome": parcela.forma_pagamento_nome,
            }
            for parcela in pedido.parcelas_pagamento
        ],
        "observacao": pedido.observacao,
        "observacao_interna": pedido.observacao_interna,
        "criado_em": pedido.criado_em,
        "atualizado_em": pedido.atualizado_em,
        "itens": [
            _item_dict(item)
            for item in pedido.itens
        ],
    }


def listar(db: Session, tenant):
    empresa_id = _empresa_id(tenant)

    pedidos = (
        db.query(PedidoDB)
        .options(
            selectinload(PedidoDB.itens),
            selectinload(PedidoDB.orcamento),
            selectinload(PedidoDB.parcelas_pagamento),
        )
        .filter(
            PedidoDB.empresa_id == empresa_id
        )
        .order_by(
            PedidoDB.id.desc()
        )
        .all()
    )

    return [
        _pedido_dict(pedido)
        for pedido in pedidos
    ]


def obter(
    db: Session,
    pedido_id: int,
    tenant,
):
    empresa_id = _empresa_id(tenant)

    pedido = (
        db.query(PedidoDB)
        .options(
            selectinload(PedidoDB.itens),
            selectinload(PedidoDB.orcamento),
            selectinload(PedidoDB.parcelas_pagamento),
        )
        .filter(
            PedidoDB.id == pedido_id,
            PedidoDB.empresa_id == empresa_id,
        )
        .first()
    )

    if pedido is None:
        return None

    return _pedido_dict(pedido)


def converter_orcamento(
    db: Session,
    orcamento_id: int,
    tenant,
    prazo_entrega=None,
    canal_venda=None,
):
    empresa_id = _empresa_id(tenant)

    orcamento = (
        db.query(OrcamentoDB)
        .options(
            selectinload(OrcamentoDB.itens),
            selectinload(OrcamentoDB.parcelas_pagamento)
        )
        .filter(
            OrcamentoDB.id == orcamento_id,
            OrcamentoDB.empresa_id == empresa_id,
        )
        .with_for_update()
        .first()
    )

    if orcamento is None:
        raise ValueError(
            "Orçamento não encontrado para a empresa atual."
        )

    status_orcamento = str(
        orcamento.status or ""
    ).strip().upper()

    if status_orcamento != "APROVADO":
        raise ValueError(
            "O orçamento precisa estar salvo com status APROVADO antes de ser convertido em venda."
        )

    existente = (
        db.query(PedidoDB)
        .filter(
            PedidoDB.empresa_id == empresa_id,
            PedidoDB.orcamento_id == orcamento_id,
        )
        .first()
    )

    if existente is not None:
        referencia = existente.numero or existente.id

        raise ValueError(
            f"O orçamento já foi convertido "
            f"na venda/pedido {referencia}."
        )

    if not orcamento.itens:
        raise ValueError(
            "O orçamento não possui itens para converter."
        )

    validar_origem_comercial(
        orcamento.cliente_id, orcamento.parceiro_id,
        {key: getattr(orcamento, key) for key in CLIENTE_FINAL_CAMPOS},
    )

    from app.models.pedido import PedidoParcelaDB
    from app.services.orcamento_service import _validar_pagamento_existente

    _validar_pagamento_existente(orcamento)

    pedido = PedidoDB(
        empresa_id=empresa_id,
        numero=None,
        cliente_id=orcamento.cliente_id,
        cliente_final_nome=orcamento.cliente_final_nome,
        cliente_final_documento=orcamento.cliente_final_documento,
        cliente_final_telefone=orcamento.cliente_final_telefone,
        cliente_final_email=orcamento.cliente_final_email,
        cliente_final_endereco=orcamento.cliente_final_endereco,

        orcamento_id=orcamento.id,
        vendedor_id=orcamento.vendedor_id,
        parceiro_id=orcamento.parceiro_id,
        representante_id=orcamento.representante_id,
        status="ABERTO",
        perfil_comercial=(
            orcamento.perfil_comercial or "VAREJO"
        ),
        data_venda=date.today(),
        prazo_entrega=prazo_entrega,
        canal_venda=(
            (canal_venda or "").strip()
            or None
        ),
        total=orcamento.total or 0,
        desconto=orcamento.desconto or 0,
        total_final=orcamento.total_final or 0,
        percentual_parceiro=orcamento.percentual_parceiro,
        incluir_rt=orcamento.incluir_rt,
        tipo_rt=orcamento.tipo_rt,
        percentual_rt=orcamento.percentual_rt,
        valor_rt=orcamento.valor_rt,
        incluir_taxa_bancaria=orcamento.incluir_taxa_bancaria,
        taxa_bancaria_percentual=orcamento.taxa_bancaria_percentual,
        valor_parceiro=orcamento.valor_parceiro,
        valor_taxa_bancaria=orcamento.valor_taxa_bancaria,
        total_cliente_final=orcamento.total_cliente_final,
        pagamento_modalidade=orcamento.pagamento_modalidade,
        pagamento_numero_parcelas=orcamento.pagamento_numero_parcelas,
        pagamento_intervalo_dias=orcamento.pagamento_intervalo_dias,
        pagamento_primeiro_vencimento=orcamento.pagamento_primeiro_vencimento,
        observacao=orcamento.observacao,
        observacao_interna=orcamento.observacao_interna,
    )

    db.add(pedido)
    db.flush()

    pedido.numero = f"VEN-{pedido.id:06d}"

    for parcela in orcamento.parcelas_pagamento:
        if parcela.empresa_id != empresa_id:
            raise ValueError("Parcela de outra empresa.")

        pedido.parcelas_pagamento.append(PedidoParcelaDB(
            empresa_id=empresa_id,
            numero=parcela.numero,
            tipo=parcela.tipo,
            valor=parcela.valor,
            vencimento=parcela.vencimento,
            forma_pagamento_id=parcela.forma_pagamento_id,
            forma_pagamento_nome=parcela.forma_pagamento_nome,
        ))

    for origem in orcamento.itens:
        item = PedidoItemDB(
            pedido_id=pedido.id,
            empresa_id=empresa_id,
            tipo_item=origem.tipo_item or "PRODUTO",
            produto_id=origem.produto_id,
            servico_id=origem.servico_id,
            descricao=origem.descricao,
            codigo_interno=origem.codigo_interno,
            grupo_tecnico=origem.grupo_tecnico,
            modelo_tecnico=origem.modelo_tecnico,
            unidade=origem.unidade,
            quantidade=origem.quantidade,
            largura=origem.largura or 0,
            altura=origem.altura or 0,
            area=origem.area or 0,
            preco_unitario=origem.preco_unitario,
            desconto=origem.desconto or 0,
            subtotal=origem.subtotal or 0,
            observacao_item=origem.observacao_item,
            material=origem.material,
            cor=origem.cor,
            acionamento=origem.acionamento,
            lado_comando=origem.lado_comando,
            ambiente=origem.ambiente,
            calculo_producao_status=(
                origem.calculo_producao_status
            ),
            dados_tecnicos=origem.dados_tecnicos,
        )

        db.add(item)

    db.commit()

    pedido = (
        db.query(PedidoDB)
        .options(
            selectinload(PedidoDB.itens),
            selectinload(PedidoDB.orcamento),
            selectinload(PedidoDB.parcelas_pagamento),
        )
        .filter(
            PedidoDB.id == pedido.id,
            PedidoDB.empresa_id == empresa_id,
        )
        .first()
    )

    return _pedido_dict(pedido)

def gerar_conta_receber(
    db: Session,
    pedido_id: int,
    tenant,
    vencimento,
    categoria="VENDAS",
    observacao=None,
):
    empresa_id = _empresa_id(tenant)

    pedido = (
        db.query(PedidoDB)
        .filter(
            PedidoDB.id == pedido_id,
            PedidoDB.empresa_id == empresa_id,
        )
        .with_for_update()
        .first()
    )

    if pedido is None:
        raise ValueError(
            "Venda/pedido não encontrado para a empresa atual."
        )

    existente = (
        db.query(FinanceiroDB)
        .filter(
            FinanceiroDB.empresa_id == empresa_id,
            FinanceiroDB.pedido_id == pedido_id,
            FinanceiroDB.tipo == "R",
        )
        .first()
    )

    if existente is not None:
        raise ValueError(
            f"A venda {pedido.numero or pedido.id} já possui conta a receber vinculada."
        )

    valor = _decimal(pedido.total_final)

    if valor <= 0:
        raise ValueError(
            "A venda não possui valor final positivo para gerar conta a receber."
        )

    titulo = FinanceiroDB(
        empresa_id=empresa_id,
        tipo="R",
        descricao=f"Venda {pedido.numero or pedido.id}",
        valor=valor,
        vencimento=vencimento,
        pagamento=None,
        status="ABERTO",
        cliente_id=pedido.cliente_id,
        fornecedor_id=None,
        pedido_id=pedido.id,
        categoria=(categoria or "VENDAS").strip() or "VENDAS",
        observacao=(observacao or "").strip() or None,
    )

    db.add(titulo)
    db.commit()
    db.refresh(titulo)

    return {
        "id": titulo.id,
        "pedido_id": pedido.id,
        "cliente_id": titulo.cliente_id,
        "descricao": titulo.descricao,
        "valor": _decimal(titulo.valor),
        "vencimento": titulo.vencimento,
        "status": titulo.status or "ABERTO",
        "categoria": titulo.categoria,
        "observacao": titulo.observacao,
    }

def _pedido_para_alteracao(db, pedido_id, tenant):
    return (db.query(PedidoDB)
            .filter(PedidoDB.id == pedido_id, PedidoDB.empresa_id == _empresa_id(tenant))
            .with_for_update().first())


def _editar_servicos(db, pedido, tenant, edicao):
    """Altera serviços comuns em venda aberta, preservando itens e vínculos alheios."""
    from app.services.composicao_comercial import calcular_composicao, _dinheiro
    from types import SimpleNamespace
    if str(pedido.status or "").upper() not in {"ABERTO", "EM_ABERTO"}:
        raise ValueError("Somente vendas em aberto permitem edição dos serviços.")
    if edicao.atualizado_em != pedido.atualizado_em:
        raise ValueError("A venda foi alterada. Feche e abra a edição novamente.")
    if pedido.producao_aprovado_em or pedido.producao_liberado_em:
        raise ValueError("Venda com produção aprovada/liberada não permite alterar serviços.")
    try:
        _verificar_vinculos_exclusao(db, pedido.id)
    except ValueError as exc:
        raise ValueError("Não é possível alterar serviços: a venda possui vínculo financeiro, fiscal ou operacional. " + str(exc)) from exc

    existentes = {item.id: item for item in pedido.itens}
    ids = [item.id for item in edicao.itens if item.id is not None]
    if len(ids) != len(set(ids)) or not set(ids).issubset(existentes):
        raise ValueError("Serviço inválido, duplicado ou pertencente a outra venda.")
    for item_id in ids:
        atual = existentes[item_id]
        if (atual.empresa_id != _empresa_id(tenant) or atual.tipo_item != "SERVICO"
                or atual.produto_id is not None
                or (atual.dados_tecnicos or {}).get("tipo_fornecimento") == "SUBSTITUICAO_TECIDO"
                or (atual.dados_tecnicos or {}).get("troca_tecido")):
            raise ValueError("Este item exige edição técnica específica; os dados foram preservados.")

    # Preparar antes de aplicar: não reprecificar itens históricos não alterados.
    remocoes = set()
    alteracoes = {}
    novos = []
    for entrada in edicao.itens:
        if entrada.excluir:
            remocoes.add(entrada.id)
            continue
        atual = existentes.get(entrada.id)
        unidade = entrada.unidade.strip()
        if atual is not None and atual.servico_id is not None and unidade != (atual.unidade or ""):
            raise ValueError("A unidade de um serviço de catálogo não pode ser alterada.")
        bruto = entrada.quantidade * entrada.preco_unitario
        if entrada.desconto > _dinheiro(bruto):
            raise ValueError("O desconto do serviço não pode exceder o valor do item.")
        subtotal = _dinheiro(max(Decimal("0"), bruto - entrada.desconto))
        dados = dict((atual.dados_tecnicos if atual is not None else None) or {})
        comercial = dict(dados.get("comercial") or {})
        comercial["preco_unitario_manual"] = True
        dados["comercial"] = comercial
        valores = dict(descricao=entrada.descricao.strip(),
                       observacao_item=(entrada.observacao_item or "").strip() or None,
                       unidade=unidade, quantidade=entrada.quantidade,
                       preco_unitario=entrada.preco_unitario, desconto=entrada.desconto,
                       subtotal=subtotal, dados_tecnicos=dados)
        if atual is not None:
            alteracoes[entrada.id] = valores
        else:
            novos.append(valores)

    if len(existentes) - len(remocoes) + len(novos) < 1:
        raise ValueError("A venda precisa ter pelo menos um item.")
    total = _dinheiro(sum(
        (alteracoes[item.id]["subtotal"] if item.id in alteracoes else _decimal(item.subtotal)
         for item in pedido.itens if item.id not in remocoes), Decimal("0")
    ) + sum((item["subtotal"] for item in novos), Decimal("0")))
    composicao = SimpleNamespace(total=total)
    calcular_composicao(composicao, pedido)
    parcelas = pedido.parcelas_pagamento
    if parcelas or pedido.pagamento_modalidade:
        total_anterior = _dinheiro(pedido.total_cliente_final if pedido.total_cliente_final is not None else pedido.total_final)
        if composicao.total_cliente_final != total_anterior:
            if (pedido.pagamento_modalidade != "AVISTA" or len(parcelas) != 1
                    or composicao.total_cliente_final <= 0):
                raise ValueError("Revise as parcelas: alteração do total permitida apenas para venda à vista com uma parcela.")
            if _dinheiro(parcelas[0].valor) != total_anterior:
                raise ValueError("Parcela atual não confere com o total da venda. Revise o pagamento.")
            parcelas[0].valor = composicao.total_cliente_final

    pedido.itens[:] = [item for item in pedido.itens if item.id not in remocoes]
    for item_id, valores in alteracoes.items():
        for campo, valor in valores.items():
            setattr(existentes[item_id], campo, valor)
    for valores in novos:
        pedido.itens.append(PedidoItemDB(empresa_id=_empresa_id(tenant),
                                         tipo_item="SERVICO", largura=0, altura=0, area=0,
                                         **valores))
    for campo in ("total", "total_final", "percentual_parceiro", "incluir_rt", "tipo_rt",
                  "percentual_rt", "valor_rt", "incluir_taxa_bancaria", "taxa_bancaria_percentual",
                  "valor_parceiro", "valor_taxa_bancaria", "total_cliente_final"):
        setattr(pedido, campo, getattr(composicao, campo))
    pedido.atualizado_em = datetime.now(timezone.utc).replace(tzinfo=None)


def _mesmo_pagamento(pedido, data):
    return (
        pedido.pagamento_modalidade == data.pagamento_modalidade
        and pedido.pagamento_numero_parcelas == data.pagamento_numero_parcelas
        and pedido.pagamento_intervalo_dias == data.pagamento_intervalo_dias
        and pedido.pagamento_primeiro_vencimento == data.pagamento_primeiro_vencimento
        and [(p.numero, p.tipo, _decimal(p.valor), p.vencimento, p.forma_pagamento_id)
             for p in pedido.parcelas_pagamento]
        == [(p.numero, p.tipo, _decimal(p.valor), p.vencimento, p.forma_pagamento_id)
            for p in (data.pagamento_parcelas or [])]
    )


def editar_completo(db, pedido_id, tenant, data):
    """Reusa a precificação do orçamento, preservando a identidade da venda e de itens históricos."""
    from sqlalchemy import text
    from app.models.produto import ProdutoDB
    from app.models.pedido import PedidoParcelaDB
    from app.services.composicao_comercial import calcular_itens, calcular_composicao, MODELOS_POR_AREA, _dinheiro
    from app.services.orcamento_service import _preencher_pagamento, _validar_pagamento_existente
    empresa_id = _empresa_id(tenant)
    try:
        pedido = _pedido_para_alteracao(db, pedido_id, tenant)
        if pedido is None:
            return None
        if pedido.atualizado_em != data.atualizado_em_esperado:
            raise ValueError("A venda foi alterada. Reabra a edição antes de salvar.")
        if str(pedido.status or "").upper() not in {"ABERTO", "EM_ABERTO"}:
            raise ValueError("A edição completa está disponível para vendas em aberto.")
        if pedido.producao_aprovado_em or pedido.producao_liberado_em:
            raise ValueError("Venda com produção aprovada/liberada. Preserve os dados e revise a autorização.")
        try:
            _verificar_vinculos_exclusao(db, pedido.id)
        except ValueError as exc:
            raise ValueError("A venda possui vínculo financeiro, fiscal ou operacional. Não é possível reprogramar itens ou pagamento por esta tela. " + str(exc)) from exc
        existentes = {i.id: i for i in pedido.itens}
        ids = [i.id for i in data.itens if i.id is not None]
        removidos = data.itens_removidos_ids
        if (len(ids) != len(set(ids)) or len(removidos) != len(set(removidos)) or
                set(ids) & set(removidos) or (set(ids) | set(removidos)) != set(existentes)
                or any(i.empresa_id != empresa_id for i in pedido.itens)):
            raise ValueError("Identidade de item divergente. Reabra a venda; todos os itens anteriores devem ser mantidos ou removidos explicitamente.")
        if not data.itens or len(data.itens) > 500:
            raise ValueError("Inclua de 1 a 500 itens na venda.")
        cliente_final = {key: getattr(data, key) for key in CLIENTE_FINAL_CAMPOS}
        validar_origem_comercial(data.cliente_id, data.parceiro_id, cliente_final)
        if (pedido.representante_id != data.representante_id
                or bool(pedido.incluir_rt) != bool(data.incluir_rt)
                or (pedido.tipo_rt or None) != (data.tipo_rt or None)
                or _decimal(pedido.percentual_rt) != _decimal(data.percentual_rt)
                or (data.tipo_rt == "VALOR_FIXO" and _decimal(pedido.valor_rt) != _decimal(data.valor_rt))):
            _validar_rt_representante(data.representante_id, data.incluir_rt, data.percentual_rt, data.valor_rt)
        for campo, tabela in (("cliente_id", "clientes"), ("vendedor_id", "funcionarios"),
                              ("parceiro_id", "parceiros_comerciais"), ("representante_id", "representantes")):
            value = getattr(data, campo)
            if value is not None and value != getattr(pedido, campo):
                if not db.execute(text(f"SELECT id FROM {tabela} WHERE id = :id AND empresa_id = :empresa_id FOR SHARE"),
                                  {"id": value, "empresa_id": empresa_id}).first():
                    raise ValueError(f"{campo}: vínculo não encontrado na empresa atual.")
        for item in data.itens:
            if item.id is not None and not item.recalcular:
                continue
            if item.tipo_item == "PRODUTO":
                if item.produto_id is None:
                    cortina = (item.dados_tecnicos or {}).get("cortina") or {}
                    if not (item.modelo_tecnico == "CORTINA" and type(cortina.get("tecidoProdutoId")) is int and cortina["tecidoProdutoId"] > 0):
                        raise ValueError("Selecione o produto.")
                else:
                    produto = db.query(ProdutoDB).filter(ProdutoDB.id == item.produto_id, ProdutoDB.empresa_id == empresa_id).first()
                    if produto is None:
                        raise ValueError("Produto não encontrado para a empresa ativa.")
                    modelo = str(produto.modelo_tecnico or "").strip().upper()
                    if modelo in MODELOS_POR_AREA:
                        if item.largura <= 0 or item.altura <= 0 or item.quantidade != int(item.quantidade):
                            raise ValueError("Confirme as medidas e quantidade inteira do produto por área.")
                    item.modelo_tecnico = produto.modelo_tecnico or item.modelo_tecnico
        itens_inalterados = not removidos and all(i.id is not None and not i.recalcular for i in data.itens)
        mesmas_condicoes = (itens_inalterados and pedido.parceiro_id == data.parceiro_id
            and all(_decimal(getattr(pedido, c)) == _decimal(getattr(data, c))
                    for c in ("desconto", "percentual_parceiro", "percentual_rt", "taxa_bancaria_percentual"))
            and bool(pedido.incluir_rt) == bool(data.incluir_rt)
            and (pedido.tipo_rt or None) == (data.tipo_rt or None)
            and bool(pedido.incluir_taxa_bancaria) == bool(data.incluir_taxa_bancaria)
            and (data.tipo_rt != "VALOR_FIXO" or _decimal(pedido.valor_rt) == _decimal(data.valor_rt)))
        total_anterior = pedido.total
        calcular_itens(db, pedido, data, empresa_id, PedidoItemDB)
        if itens_inalterados:
            pedido.total = total_anterior
        if not mesmas_condicoes:
            calcular_composicao(pedido, data)
        elif pedido.total_cliente_final is None and data.pagamento_modalidade:
            # Vendas legadas sem composição conhecida não podem receber uma soma presumida.
            raise ValueError("Total comercial histórico indisponível. Revise os valores antes de configurar o pagamento.")
        pedido.desconto = data.desconto
        for campo in ("cliente_id", "vendedor_id", "parceiro_id", "representante_id", "perfil_comercial",
                      "status", "data_venda", "prazo_entrega", "canal_venda", "observacao", "observacao_interna", *CLIENTE_FINAL_CAMPOS):
            setattr(pedido, campo, getattr(data, campo))
        if _mesmo_pagamento(pedido, data):
            _validar_pagamento_existente(pedido)
        else:
            _preencher_pagamento(db, pedido, data, empresa_id, parcela_model=PedidoParcelaDB)
        pedido.atualizado_em = datetime.now(timezone.utc).replace(tzinfo=None)
        db.flush()
        result = _pedido_dict(pedido)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def atualizar(db, pedido_id, tenant, data):
    from sqlalchemy import text
    pedido = _pedido_para_alteracao(db, pedido_id, tenant)
    if pedido is None:
        return None
    changes = data.dict(exclude_unset=True)
    edicao = changes.pop("servicos_edicao", None)
    if edicao is not None:
        if changes:
            raise ValueError("Salve os serviços separadamente das alterações cadastrais.")
        _editar_servicos(db, pedido, tenant, data.servicos_edicao)
        db.flush()
        result = _pedido_dict(pedido)
        db.commit()
        return result
    rt_fields = {"representante_id", "incluir_rt", "tipo_rt", "percentual_rt", "valor_rt"}
    if rt_fields.intersection(changes):
        _validar_rt_representante(
            changes.get("representante_id", pedido.representante_id),
            changes.get("incluir_rt", getattr(pedido, "incluir_rt", None)),
            changes.get("percentual_rt", getattr(pedido, "percentual_rt", None)),
            changes.get("valor_rt", getattr(pedido, "valor_rt", None)),
        )
    cliente_final = {key: changes.get(key, getattr(pedido, key, None)) for key in CLIENTE_FINAL_CAMPOS}
    validar_origem_comercial(
        changes.get("cliente_id", pedido.cliente_id),
        changes.get("parceiro_id", pedido.parceiro_id), cliente_final,
    )
    tables = {"cliente_id": "clientes", "vendedor_id": "funcionarios",
              "parceiro_id": "parceiros_comerciais", "representante_id": "representantes"}
    for field, table in tables.items():
        if changes.get(field) is not None:
            found = db.execute(text(f"SELECT id FROM {table} WHERE id = :id AND empresa_id = :empresa_id FOR SHARE"),
                               {"id": changes[field], "empresa_id": _empresa_id(tenant)}).first()
            if not found:
                raise ValueError(f"{field}: vínculo não encontrado na empresa atual.")
    if "status" in changes:
        value = (changes["status"] or "").strip().upper()
        if value not in {"ABERTO", "APROVADO", "CONCLUIDO", "CANCELADO", "FATURADO"}:
            raise ValueError("Status inválido. Use ABERTO, APROVADO, CONCLUIDO, CANCELADO ou FATURADO.")
        changes["status"] = value
    if "perfil_comercial" in changes:
        value = (changes["perfil_comercial"] or "").strip().upper()
        if value not in {"VAREJO", "DECORADOR", "CONSUMIDOR_FINAL"}:
            raise ValueError("Perfil comercial inválido.")
        changes["perfil_comercial"] = value
    invalidar_autorizacao = (
        any(campo != "status" for campo in changes)
        or changes.get("status") in {"ABERTO", "CANCELADO"}
    )
    if invalidar_autorizacao and (
        getattr(pedido, "producao_aprovado_em", None) is not None
        or getattr(pedido, "producao_liberado_em", None) is not None
    ):
        usuario = getattr(tenant, "user_id", None)
        pedido.producao_historico = [
            *(pedido.producao_historico or []),
            {
                "acao": "AUTORIZACAO_INVALIDADA_POR_ALTERACAO",
                "usuario": str(usuario) if usuario is not None else None,
                "em": datetime.now(timezone.utc).isoformat(),
            },
        ]
        pedido.producao_aprovado_por = None
        pedido.producao_aprovado_em = None
        pedido.producao_liberado_por = None
        pedido.producao_liberado_em = None
    for field, value in changes.items():
        setattr(pedido, field, value)
    db.flush()
    result = _pedido_dict(pedido)
    db.commit()
    return result


def _verificar_vinculos_exclusao(db, pedido_id):
    from sqlalchemy import inspect, text
    inspector = inspect(db.connection())
    # Inspeção do esquema real: inclui vínculos com e sem FK, inclusive RT/OS.
    for schema in inspector.get_schema_names():
        if schema == "information_schema" or schema.startswith("pg_"):
            continue
        for table in inspector.get_table_names(schema=schema):
            if table in {"pedidos", "pedidos_itens", "pedido_parcelas"} and schema == "public":
                continue
            columns = {c["name"] for c in inspector.get_columns(table, schema=schema)}
            references = {"pedido_id"} if "pedido_id" in columns else set()
            item_references = {name for name in ("pedido_item_id", "pedido_itens_id") if name in columns}
            parcela_references = {name for name in ("pedido_parcela_id", "pedido_parcelas_id") if name in columns}
            for fk in inspector.get_foreign_keys(table, schema=schema):
                if fk.get("referred_table") == "pedidos":
                    references.update(fk["constrained_columns"])
                elif fk.get("referred_table") == "pedidos_itens":
                    item_references.update(fk["constrained_columns"])
                elif fk.get("referred_table") == "pedido_parcelas":
                    parcela_references.update(fk["constrained_columns"])
            quote = db.get_bind().dialect.identifier_preparer.quote
            for column in references:
                sql = f"SELECT 1 FROM {quote(schema)}.{quote(table)} WHERE {quote(column)} = :id LIMIT 1"
                if db.execute(text(sql), {"id": pedido_id}).first():
                    kind = "lançamento financeiro" if table == "financeiro" else f"registro em {schema}.{table}"
                    raise ValueError(f"Venda não pode ser excluída porque possui {kind} vinculado.")
            for column in parcela_references:
                sql = f"SELECT 1 FROM {quote(schema)}.{quote(table)} WHERE {quote(column)} IN (SELECT id FROM pedido_parcelas WHERE pedido_id = :id) LIMIT 1"
                if db.execute(text(sql), {"id": pedido_id}).first():
                    raise ValueError(f"Venda possui parcela com registro em {schema}.{table} vinculado.")
            for column in item_references:
                sql = f"SELECT 1 FROM {quote(schema)}.{quote(table)} WHERE {quote(column)} IN (SELECT id FROM pedidos_itens WHERE pedido_id = :id) LIMIT 1"
                if db.execute(text(sql), {"id": pedido_id}).first():
                    raise ValueError(f"Venda não pode ser excluída porque seus itens possuem registro em {schema}.{table} vinculado.")


def remover(db, pedido_id, tenant):
    pedido = _pedido_para_alteracao(db, pedido_id, tenant)
    if pedido is None:
        return False
    if str(pedido.status or "").upper() not in {"ABERTO", "EM_ABERTO"}:
        raise ValueError(
            "Somente vendas em aberto podem ser excluidas. "
            "Vendas efetivadas exigem cancelamento controlado."
        )

    _verificar_vinculos_exclusao(db, pedido.id)
    if pedido.orcamento_id is not None:
        raise ValueError("Venda não pode ser excluída porque possui orçamento de origem. A exclusão liberaria uma segunda conversão; é necessário definir uma regra de histórico antes.")
    try:
        db.delete(pedido)  # Itens e parcelas programadas acompanham a venda.
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def criar(db: Session, data, tenant):
    """Cria venda manual em uma única transação, sem orçamento ou financeiro."""
    from sqlalchemy import text
    from types import SimpleNamespace
    from app.services.composicao_comercial import calcular_itens, calcular_composicao
    try:
        empresa_id = _empresa_id(tenant)
        _validar_rt_representante(data.representante_id, data.incluir_rt,
                                 data.percentual_rt, data.valor_rt)
        cliente_final = {key: getattr(data, key) for key in CLIENTE_FINAL_CAMPOS}
        validar_origem_comercial(data.cliente_id, data.parceiro_id, cliente_final)
        for campo, tabela, ativo in (
            ("cliente_id", "clientes", False),
            ("vendedor_id", "funcionarios", False),
            ("parceiro_id", "parceiros_comerciais", True),
            ("representante_id", "representantes", True),
        ):
            value = getattr(data, campo)
            if value is not None:
                condition = " AND ativo = TRUE" if ativo else ""
                row = db.execute(text(f"SELECT id FROM {tabela} WHERE id = :id AND empresa_id = :empresa_id{condition}"),
                                 {"id": value, "empresa_id": empresa_id}).first()
                if row is None:
                    raise ValueError(f"{campo}: registro não encontrado ou inativo para esta empresa.")
        if not data.itens:
            raise ValueError("Inclua pelo menos um item válido.")
        from app.models.produto import ProdutoDB
        from app.services.composicao_comercial import MODELOS_POR_AREA
        for item in data.itens:
            if item.produto_id is None:
                continue
            product = db.query(ProdutoDB).filter(ProdutoDB.id == item.produto_id,
                                                ProdutoDB.empresa_id == empresa_id).first()
            if product is None:
                raise ValueError(f"Produto {item.produto_id} não encontrado para a empresa ativa")
            # Modelo de catálogo define a cobrança; não permite driblar medidas pelo payload.
            model = str(product.modelo_tecnico or "").strip().upper()
            if model in MODELOS_POR_AREA:
                if item.largura <= 0 or item.altura <= 0:
                    raise ValueError("Informe largura e altura maiores que zero para o produto.")
                if item.quantidade != int(item.quantidade):
                    raise ValueError("Produtos por medida exigem quantidade inteira de peças.")
            item.modelo_tecnico = product.modelo_tecnico or item.modelo_tecnico
        calculated = SimpleNamespace(itens=[])
        calcular_itens(db, calculated, data, empresa_id, PedidoItemDB)
        calcular_composicao(calculated, data)
        fields = ("total", "total_final", "percentual_parceiro", "incluir_rt", "tipo_rt",
                  "percentual_rt", "valor_rt", "incluir_taxa_bancaria", "taxa_bancaria_percentual",
                  "valor_parceiro", "valor_taxa_bancaria", "total_cliente_final")
        header = data.dict(exclude=set(fields) | {
            "itens",
            "pagamento_modalidade",
            "pagamento_numero_parcelas",
            "pagamento_intervalo_dias",
            "pagamento_primeiro_vencimento",
            "pagamento_parcelas",
        })
        # Parâmetros calculados explicitamente, inclusive zero/false quando desligados.
        pedido = PedidoDB(empresa_id=empresa_id, orcamento_id=None, numero=None,
                          **header, **{key: getattr(calculated, key) for key in fields})
        pedido.data_venda = data.data_venda or date.today()
        pedido.itens = calculated.itens

        from app.models.pedido import PedidoParcelaDB
        from app.services.orcamento_service import _preencher_pagamento

        _preencher_pagamento(
            db, pedido, data, empresa_id,
            parcela_model=PedidoParcelaDB,
        )

        db.add(pedido)
        db.flush()
        # A PK é alocada pela sequência do banco: segura também entre conversões e criações concorrentes.
        pedido.numero = f"VEN-{pedido.id:06d}"
        db.flush()
        result = _pedido_dict(pedido)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def _validar_rt_representante(representante_id, incluir_rt, percentual_rt, valor_rt):
    if representante_id is None and (
        incluir_rt or _decimal(percentual_rt) != 0 or _decimal(valor_rt) != 0
    ):
        raise ValueError("Selecione um representante para informar RT.")
