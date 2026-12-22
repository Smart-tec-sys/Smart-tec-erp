"""Central de NF-e: consulta paginada, sem preparar ou transmitir documentos."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, or_

from app.models.cliente import ClienteDB
from app.models.fiscal import DocumentoFiscalDB, EmissaoFiscalDB, EventoFiscalDB
from app.models.pedido import PedidoDB
from app.services import fiscal_nfe_emissao, fiscal_nfe_eventos


FUSO_FISCAL = ZoneInfo("America/Sao_Paulo")


def _inicio_utc(dia: date):
    return datetime.combine(dia, time.min, FUSO_FISCAL).astimezone(timezone.utc)


def listar(db, tenant, busca, ambiente, inicio, fim, pagina, limite):
    if inicio and fim and inicio > fim:
        raise ValueError("A data inicial não pode ser posterior à final.")
    fiscal_nfe_emissao._exigir_tabela(db)
    doc, emissao, pedido, cliente = DocumentoFiscalDB, EmissaoFiscalDB, PedidoDB, ClienteDB
    venda = doc.snapshot["venda"]
    # A revisão explícita do destinatário, quando registrada, tem precedência.
    # Para notas antigas, identificar o cliente comercial vinculado à venda.
    nome = func.coalesce(func.nullif(venda["destinatario_fiscal"]["nome"].as_string(), ""),
                         func.nullif(pedido.cliente_final_nome, ""), cliente.nome)
    numero_venda = func.coalesce(venda["numero_venda"].as_string(), pedido.numero)
    total = func.coalesce(venda["total_fiscal_nfe"].as_string(), venda["total_comercial_venda"].as_string())
    data = func.coalesce(emissao.criado_em, doc.criado_em)
    situacao = case(
        (doc.status == "CANCELADO", "CANCELADO"),
        (emissao.status == "AUTORIZADA", "AUTORIZADO"),
        (emissao.status == "REJEITADA", "REJEITADO"),
        (emissao.status == "INCONCLUSIVA", "INCONCLUSIVO"),
        else_=doc.status,
    )
    original = and_(emissao.status == "AUTORIZADA",
                    emissao.xml_autorizado.is_not(None), emissao.protocolo.is_not(None))
    arquivos = and_(situacao == "AUTORIZADO", original)
    # Projetar apenas metadados: nunca transferir snapshots, XMLs ou certificados na lista.
    query = db.query(doc.id, doc.empresa_id, doc.numero, doc.serie, doc.ambiente,
                     doc.pedido_id, numero_venda.label("numero_venda"), nome.label("cliente"),
                     total.label("total_fiscal"), data.label("data_registro"),
                     situacao.label("situacao"), doc.chave, emissao.protocolo,
                     emissao.codigo_sefaz, emissao.motivo_sefaz, arquivos.label("arquivos_disponiveis"),
                     original.label("xml_original_disponivel"))
    query = query.outerjoin(emissao, and_(emissao.documento_id == doc.id,
                                         emissao.empresa_id == doc.empresa_id,
                                         emissao.ambiente == doc.ambiente))
    query = query.join(pedido, and_(pedido.id == doc.pedido_id, pedido.empresa_id == doc.empresa_id))
    query = query.outerjoin(cliente, and_(cliente.id == pedido.cliente_id, cliente.empresa_id == doc.empresa_id))
    query = query.filter(doc.empresa_id == tenant.empresa_id, doc.tipo == "NFE",
                         doc.modelo == "55", doc.numero.is_not(None))
    if ambiente:
        query = query.filter(doc.ambiente == ambiente)
    if inicio:
        query = query.filter(data >= _inicio_utc(inicio))
    if fim:
        # Evitar transbordamento na data máxima suportada pela API.
        if fim < date.max:
            query = query.filter(data < _inicio_utc(fim + timedelta(days=1)))
    if busca and (termo := busca.strip()):
        termo_escapado = termo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        padrao = "%" + termo_escapado + "%"
        criterios = [nome.ilike(padrao, escape="\\"), numero_venda.ilike(padrao, escape="\\"),
                     doc.chave.ilike(padrao, escape="\\")]
        if termo.isascii() and termo.isdecimal() and len(termo) <= 9:
            criterios.append(doc.numero == int(termo))
        query = query.filter(or_(*criterios))
    quantidade = query.count()
    resultados = query.order_by(data.desc(), doc.id.desc()).offset((pagina - 1) * limite).limit(limite).all()
    # Agrupa somente eventos das notas da página, preservando uma consulta
    # paginada. Não expõe XML nem texto fiscal do motivo na listagem.
    ids = [r.id for r in resultados]
    pendentes = {}
    if ids:
        historico = db.query(EventoFiscalDB.id, EventoFiscalDB.documento_id,
                             EventoFiscalDB.acao, EventoFiscalDB.detalhes["tipo"].as_string(),
                             EventoFiscalDB.detalhes["status"].as_string(),
                             EventoFiscalDB.detalhes["inicio_id"].as_integer()).filter(
            EventoFiscalDB.empresa_id == tenant.empresa_id,
            EventoFiscalDB.documento_id.in_(ids),
            EventoFiscalDB.acao.in_((fiscal_nfe_eventos._INICIO, fiscal_nfe_eventos._RETORNO)),
        ).order_by(EventoFiscalDB.id).all()
        for evento_id, doc_id, acao, tipo, status, inicio_id in historico:
            if acao == fiscal_nfe_eventos._INICIO and tipo == "CANCELAMENTO":
                pendentes[evento_id] = doc_id
            elif acao == fiscal_nfe_eventos._RETORNO and status in ("REGISTRADO", "REJEITADO"):
                pendentes.pop(inicio_id, None)
    docs_pendentes = set(pendentes.values())
    itens = []
    for row in resultados:
        item = dict(row._mapping)
        instante = item["data_registro"]
        if instante.tzinfo is None:  # SQLite armazena datas UTC sem offset.
            instante = instante.replace(tzinfo=timezone.utc)
        item["data_registro"] = instante.astimezone(FUSO_FISCAL).date().isoformat()
        item["cancelamento_em_consulta"] = item["id"] in docs_pendentes
        item["xml_original_disponivel"] = bool(item["xml_original_disponivel"])
        item["arquivos_disponiveis"] = bool(item["arquivos_disponiveis"] and not item["cancelamento_em_consulta"])
        itens.append(item)
    return {"empresa_id": tenant.empresa_id, "pagina": pagina, "limite": limite,
            "total": quantidade, "itens": itens}
