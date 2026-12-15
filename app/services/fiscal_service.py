"""Análise consultiva multitenant, sem gravações, numeração ou emissão."""
import hashlib
import json
import re
from copy import deepcopy
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP

from pydantic import ValidationError
from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from app.models.cliente import ClienteDB
from app.models.empresa import EmpresaDB
from app.models.pedido import PedidoDB, PedidoItemDB
from app.models.produto import ProdutoDB
from app.models.servico import ServicoDB
from app.schemas.consultas_cadastro import cnpj_valido
from app.schemas.fiscal import ConfiguracaoFiscal, PreparacaoFiscal, TipoDocumentoFiscal
from app.schemas.fiscal_cadastros import FiscalEmpresaDados
from app.services.fiscal_cadastros import dados_fiscais_efetivos
from app.services.fiscal_catalogo import analisar_produto_fiscal
from app.tenant.isolation import require_tenant


LIMITES = [
    "Análise cadastral preliminar: não substitui revisão fiscal/contábil nem validação oficial.",
    "Não salva nota, não reserva numeração, não transmite e não gera XML ou DANFE.",
    "Valores são comerciais da venda; tributos, frete e rateios fiscais não foram calculados.",
]

_CENTAVO = Decimal("0.01")


def _quantidade_fiscal(item):
    quantidade = item.get("quantidade_fiscal")
    if quantidade is None:
        if item.get("unidade_fiscal") == "M2":
            raise ValueError("Área fiscal M2 ausente no item da venda.")
        quantidade = item["quantidade"]
    quantidade = Decimal(str(quantidade))
    if not quantidade.is_finite() or quantidade <= 0:
        raise ValueError("Quantidade fiscal deve ser positiva e válida.")
    return quantidade


def _unidade_eh_m2(unidade):
    return str(unidade or "").strip().upper().replace("²", "2") == "M2"


def _ratear_centavos(valor, itens):
    """Rateia um componente por subtotal comercial e distribui sobras determinísticamente."""
    base = sum((item["subtotal_comercial"] for item in itens), Decimal("0"))
    if base <= 0 or valor < 0:
        raise ValueError("Rateio fiscal exige valor e base comercial válidos.")
    partes = []
    for item in itens:
        exato = valor * item["subtotal_comercial"] / base
        piso = exato.quantize(_CENTAVO, rounding=ROUND_DOWN)
        partes.append({
            "item_id": item["item_id"], "valor": piso,
            "resto": exato - piso,
        })
    centavos_restantes = int((valor - sum((parte["valor"] for parte in partes), Decimal("0"))) / _CENTAVO)
    ordem = sorted(partes, key=lambda parte: (-parte["resto"], parte["item_id"]))
    for parte in ordem[:centavos_restantes]:
        parte["valor"] += _CENTAVO
    return {parte["item_id"]: parte["valor"] for parte in partes}


def _usuario_aprovador(db, tenant, empresa_id, usuario_id=None):
    from app.models.empresa_usuario import EmpresaUsuarioDB
    from app.models.usuario import UsuarioDB
    from app.services.fiscal_infra import autorizar

    autorizar(db, tenant)
    identificador = int(usuario_id or tenant.user_id)
    membro = db.query(EmpresaUsuarioDB.papel).join(
        UsuarioDB, UsuarioDB.id == EmpresaUsuarioDB.usuario_id,
    ).filter(
        EmpresaUsuarioDB.empresa_id == empresa_id,
        EmpresaUsuarioDB.usuario_id == identificador,
        EmpresaUsuarioDB.ativo.is_(True),
        EmpresaUsuarioDB.papel.in_(("OWNER", "ADMIN")),
        UsuarioDB.status == "ATIVO",
    ).one_or_none()
    if membro is None:
        raise PermissionError("Composição fiscal exige aprovação de usuário OWNER/ADMIN ativo da empresa.")
    return {"usuario_id": identificador, "papel": membro.papel}


def _validar_exclusividade_instalacao(
    db, empresa_id, pedido_id, tipo_documento, servicos_selecionados, documento_id_ignorar=None,
):
    if not servicos_selecionados:
        return
    from sqlalchemy import inspect

    if "fiscal_documentos" not in set(inspect(db.connection()).get_table_names()):
        return
    from app.models.fiscal import DocumentoFiscalDB

    documentos = db.query(
        DocumentoFiscalDB.id, DocumentoFiscalDB.tipo, DocumentoFiscalDB.status,
        DocumentoFiscalDB.snapshot,
    ).filter(
        DocumentoFiscalDB.empresa_id == empresa_id,
        DocumentoFiscalDB.pedido_id == pedido_id,
        DocumentoFiscalDB.status != "CANCELADO",
        DocumentoFiscalDB.id != (documento_id_ignorar or -1),
    ).all()
    for documento in documentos:
        venda = (documento.snapshot or {}).get("venda") or {}
        if tipo_documento == "NFE" and documento.tipo == "NFSE":
            incluidos = {
                item.get("item_id") for item in venda.get("itens", [])
                if item.get("tipo_item") == "SERVICO"
            }
        elif tipo_documento == "NFSE" and documento.tipo == "NFE":
            composicao = venda.get("composicao_fiscal") or {}
            incluidos = set(composicao.get("itens_servico_incorporados") or [])
        else:
            continue
        conflito = set(servicos_selecionados) & incluidos
        if conflito:
            raise ValueError(
                f"Instalação já vinculada a documento fiscal {documento.tipo} #{documento.id}; "
                "não é permitido documentá-la simultaneamente em NF-e e NFS-e."
            )


def contexto_fiscal(tenant):
    empresa_id = require_tenant(tenant)
    if empresa_id <= 0 or not tenant.user_id or not str(tenant.user_id).isdigit() or int(tenant.user_id) <= 0:
        raise PermissionError("Preparação fiscal exige empresa e usuário identificados.")
    return empresa_id


def _empresa(db, empresa_id):
    empresa = db.query(EmpresaDB).filter(
        EmpresaDB.id == empresa_id, EmpresaDB.status == "ATIVA",
    ).one_or_none()
    if empresa is None:
        raise LookupError("Empresa ativa não encontrada.")
    return empresa


def _configuracao(empresa):
    dados = empresa.configuracoes
    if not isinstance(dados, dict):
        raise ValueError("Configurações da empresa inválidas. Nenhum dado foi alterado.")
    try:
        cfg = ConfiguracaoFiscal.model_validate(dados.get("fiscal_v1", {}))
    except ValidationError as exc:
        # Não devolver inputs/valores internos do JSON em mensagens de erro.
        raise ValueError("Configuração fiscal inválida. Revise o contrato fiscal_v1 da empresa.") from exc
    fiscal = dados.get("fiscal_nfe", {})
    if not isinstance(fiscal, dict):
        raise ValueError("Cadastro fiscal central invalido.")

    central = dados_fiscais_efetivos(
        empresa,
        FiscalEmpresaDados.model_validate({
            k: v for k, v in fiscal.items()
            if k in FiscalEmpresaDados.model_fields
        }),
    )

    endereco = cfg.endereco.model_dump()
    for campo in ("logradouro", "numero", "bairro", "complemento",
                  "cidade", "uf", "cep"):
        if not endereco[campo]:
            endereco[campo] = getattr(central, campo)

    if not endereco["codigo_municipio"]:
        endereco["codigo_municipio"] = central.municipio_codigo_ibge

    if not cfg.cnaes and central.cnae_principal:
        cfg.cnaes = [central.cnae_principal]

    if not cfg.inscricao_estadual:
        cfg.inscricao_estadual = central.inscricao_estadual

    if not cfg.inscricao_municipal:
        cfg.inscricao_municipal = central.inscricao_municipal

    regimes = {
        "1": "SIMPLES_NACIONAL",
        "2": "SIMPLES_EXCESSO_SUBLIMITE",
        "3": "REGIME_NORMAL",
        "4": "MEI",
    }

    if not cfg.regime_tributario:
        cfg.regime_tributario = regimes.get(central.crt)

    return ConfiguracaoFiscal.model_validate({
        **cfg.model_dump(),
        "endereco": endereco,
    })



def obter_configuracao(db, tenant):
    empresa_id = contexto_fiscal(tenant)
    with db.no_autoflush:
        cfg = _configuracao(_empresa(db, empresa_id))
    return {
        "empresa_id": empresa_id,
        "somente_consulta": True,
        "regime_informado": bool(cfg.regime_tributario),
        "certificado_referenciado": bool(cfg.certificado_referencia),
        "documentos_configurados": sorted(cfg.documentos),
        "transmissao_disponivel": False,
    }


def preparar_venda(
    db, pedido_id, tipo: TipoDocumentoFiscal, tenant, *,
    estabelecimento_fiscal=None, destinatario_fiscal=None, revisao_itens_servico=None,
    composicao_fiscal=None, aprovacao_fiscal_usuario_id=None, documento_id_ignorar=None,
):
    empresa_id = contexto_fiscal(tenant)
    pendencias = []
    tabelas_fiscais = None

    def pendencia(codigo, campo, mensagem):
        pendencias.append({"codigo": codigo, "campo": campo, "mensagem": mensagem})

    def valor(dado, campo, positivo=False):
        try:
            numero = Decimal(str(dado))
        except (InvalidOperation, ValueError):
            numero = None
        if numero is None or not numero.is_finite() or (numero <= 0 if positivo else numero < 0):
            pendencia("VALOR_COMERCIAL_INVALIDO", campo, "Valor ausente, negativo ou inválido na venda salva.")
            return None
        return numero

    with db.no_autoflush:
        pedido = db.query(PedidoDB).options(selectinload(PedidoDB.itens)).filter(
            PedidoDB.id == pedido_id, PedidoDB.empresa_id == empresa_id,
        ).one_or_none()
        if pedido is None:
            raise LookupError("Venda não encontrada para a empresa ativa.")
        from app.schemas.fiscal_infra import ComposicaoFiscalInput
        composicao_solicitada = (
            ComposicaoFiscalInput.model_validate(composicao_fiscal)
            if composicao_fiscal is not None else None
        )
        aprovacao = None
        servicos_para_rateio = set()
        if composicao_solicitada is not None:
            if tipo != "NFE":
                raise ValueError("Composição fiscal com rateio está disponível somente para NF-e.")
            aprovacao = _usuario_aprovador(
                db, tenant, empresa_id, aprovacao_fiscal_usuario_id,
            )
            servicos_para_rateio = set(composicao_solicitada.itens_servico_para_rateio)
        if db.query(PedidoItemDB.id).filter(
            PedidoItemDB.pedido_id == pedido_id,
            or_(PedidoItemDB.empresa_id != empresa_id, PedidoItemDB.empresa_id.is_(None)),
        ).first() is not None:
            raise PermissionError("Item de venda incompatível com a empresa ativa.")
        empresa = _empresa(db, empresa_id)
        if estabelecimento_fiscal is not None:
            if estabelecimento_fiscal.empresa_id != empresa_id:
                raise PermissionError("Estabelecimento incompatível com a empresa ativa.")
            cfg = ConfiguracaoFiscal.model_validate(estabelecimento_fiscal.configuracao)
            nome_emitente, documento_emitente = estabelecimento_fiscal.nome, estabelecimento_fiscal.cnpj
        else:
            cfg = _configuracao(empresa)
            nome_emitente, documento_emitente = empresa.nome, empresa.documento
        if pedido.status not in {"ABERTO", "FATURADO", "CONCLUIDO"}:
            pendencia("SITUACAO_VENDA", "venda.status", "Venda cancelada ou com situação não suportada.")
        if not (nome_emitente or "").strip():
            pendencia("EMITENTE_NOME", "emitente.nome", "Informe a razão social fiscal do emitente.")
        if not cnpj_valido(documento_emitente or ""):
            pendencia("EMITENTE_CNPJ", "emitente.documento", "CNPJ do emitente ausente ou inválido.")
        if not cfg.regime_tributario:
            pendencia("REGIME_TRIBUTARIO", "configuracao.regime_tributario", "Regime tributário não informado; não será presumido.")
        if not cfg.cnaes or any(not re.fullmatch(r"[0-9]{7}", cnae) for cnae in cfg.cnaes):
            pendencia("CNAE", "configuracao.cnaes", "Informe e valide os CNAEs da empresa.")
        for campo in ("logradouro", "numero", "bairro", "cidade", "uf", "cep", "codigo_municipio"):
            if not getattr(cfg.endereco, campo):
                pendencia("ENDERECO_EMITENTE", f"configuracao.endereco.{campo}", f"Endereço fiscal: {campo} não informado.")
        if tipo == "NFSE":
            if not cfg.inscricao_municipal:
                pendencia("INSCRICAO_MUNICIPAL", "configuracao.inscricao_municipal", "Inscrição municipal não informada; validar exigências do município/provedor.")
        elif not cfg.indicador_ie or (cfg.indicador_ie == "CONTRIBUINTE" and not cfg.inscricao_estadual):
            pendencia("INSCRICAO_ESTADUAL", "configuracao.inscricao_estadual", "Valide a condição de contribuinte e a inscrição estadual da empresa.")
        operacao = cfg.documentos.get(tipo)
        campos_operacao = ("ambiente", "serie", "natureza_operacao", "provedor")
        if estabelecimento_fiscal is None:
            campos_operacao += ("proximo_numero",)
        for campo in campos_operacao:
            if operacao is None or not getattr(operacao, campo):
                pendencia("OPERACAO_NAO_CONFIGURADA", f"configuracao.documentos.{tipo}.{campo}", f"{tipo}: {campo} não configurado.")
        if operacao and operacao.ambiente == "PRODUCAO":
            pendencia("PRODUCAO_BLOQUEADA", "configuracao.ambiente", "Transmissão em produção indisponível nesta etapa.")
        if not cfg.certificado_referencia:
            pendencia("CREDENCIAL_NAO_CONFIGURADA", "configuracao.certificado", "Certificado/credencial não configurado. Exigências dependem da modalidade e do adaptador.")

        destinatario = None
        destinatario_fiscal_dados = None
        if destinatario_fiscal is not None:
            destinatario_fiscal_dados = (
                destinatario_fiscal.model_dump(mode="json")
                if hasattr(destinatario_fiscal, "model_dump") else dict(destinatario_fiscal)
            )
        if pedido.parceiro_id is not None:
            if destinatario_fiscal_dados is None:
                pendencia("DESTINATARIO_REQUER_ESCOLHA", "destinatario", "Venda por revenda: informe explicitamente os dados do destinatário fiscal.")
            else:
                from app.services.fiscal_nfe_preparacao import _valid_document
                documento = re.sub(r"\D", "", destinatario_fiscal_dados.get("documento") or "")
                if not _valid_document(documento):
                    pendencia("DESTINATARIO_DOCUMENTO", "destinatario.documento", "CPF/CNPJ fiscal inválido.")
                else:
                    destinatario = {
                        **destinatario_fiscal_dados,
                        "documento": documento,
                        "cep": re.sub(r"\D", "", destinatario_fiscal_dados["cep"]),
                        "origem": "REVISAO_FISCAL_EXPLICITA",
                    }
                    if (destinatario["indicador_ie"] == "1") != bool(destinatario["inscricao_estadual"]):
                        pendencia("DESTINATARIO_IE", "destinatario.inscricao_estadual",
                                  "Informe IE somente quando a condição de contribuinte foi confirmada.")
        elif pedido.cliente_id:
            if destinatario_fiscal_dados is not None:
                raise ValueError("Destinatário alternativo só pode ser informado após confirmação de venda por revenda.")
            cliente = db.query(ClienteDB).filter(
                ClienteDB.id == pedido.cliente_id, ClienteDB.empresa_id == empresa_id,
            ).one_or_none()
            if cliente:
                destinatario = {
                    campo: getattr(cliente, campo) for campo in
                    ("id", "nome", "documento", "cep", "logradouro", "numero", "bairro", "cidade", "estado")
                }
                for campo, conteudo in destinatario.items():
                    if not conteudo:
                        pendencia("DESTINATARIO_INCOMPLETO", f"destinatario.{campo}", f"Cadastro fiscal do destinatário: {campo} ausente.")
                documento = re.sub(r"[./\-\s]", "", cliente.documento or "")
                if not (re.fullmatch(r"[0-9]{11}", documento) or cnpj_valido(documento)):
                    pendencia("DESTINATARIO_DOCUMENTO", "destinatario.documento", "CPF/CNPJ do destinatário ausente ou com formato incompatível para análise cadastral.")
            else:
                pendencia("DESTINATARIO_INDISPONIVEL", "destinatario", "Cliente não encontrado para a empresa ativa.")
        else:
            pendencia("DESTINATARIO_AUSENTE", "destinatario", "Destinatário fiscal não definido.")

        itens, fora, analises_catalogo = [], [], {}
        servicos_venda = [item for item in pedido.itens if item.tipo_item == "SERVICO"]
        revisoes_servico = [
            item.model_dump(mode="json") if hasattr(item, "model_dump") else dict(item)
            for item in (revisao_itens_servico or [])
        ]
        if len({item["item_id"] for item in revisoes_servico}) != len(revisoes_servico):
            raise ValueError("Revisão de instalação contém itens duplicados.")
        if {item["item_id"] for item in revisoes_servico} - {item.id for item in servicos_venda}:
            raise ValueError("Revisão de instalação referencia item que não é serviço desta venda.")
        revisoes_servico_por_id = {item["item_id"]: item for item in revisoes_servico}
        _validar_exclusividade_instalacao(
            db, empresa_id, pedido.id, tipo,
            servicos_para_rateio if tipo == "NFE" else {item.id for item in servicos_venda},
            documento_id_ignorar,
        )
        fora_detalhes = []
        for item in sorted(pedido.itens, key=lambda linha: linha.id):
            campo = f"itens.{item.id}"
            if item.empresa_id != empresa_id:
                raise PermissionError("Item de venda incompatível com a empresa ativa.")
            if item.tipo_item not in {"PRODUTO", "SERVICO"}:
                pendencia("TIPO_ITEM_INVALIDO", campo, "Tipo de item desconhecido; não será convertido em mercadoria.")
                fora.append(item.id)
                continue
            if (tipo == "NFSE") != (item.tipo_item == "SERVICO"):
                fora.append(item.id)
                if item.tipo_item == "SERVICO":
                    revisao = revisoes_servico_por_id.get(item.id)
                    fora_detalhes.append({
                        "item_id": item.id, "tipo_item": item.tipo_item,
                        "descricao": item.descricao,
                        "quantidade": valor(item.quantidade, f"{campo}.quantidade", positivo=True),
                        "preco_unitario": valor(item.preco_unitario, f"{campo}.preco_unitario"),
                        "subtotal_comercial": valor(item.subtotal, f"{campo}.subtotal"),
                        "encaminhamento_revisado": revisao["encaminhamento"] if revisao else None,
                        "fundamento_revisao": revisao["fundamento"] if revisao else None,
                        "incorporado_em_nfe": item.id in servicos_para_rateio,
                    })
                    if tipo == "NFE" and (
                        revisao is None or revisao["encaminhamento"] == "PENDENTE"
                    ):
                        pendencia(
                            "CLASSIFICACAO_INSTALACAO_PENDENTE", campo,
                            "Confirme com o responsável fiscal se a instalação é serviço sujeito a NFS-e ou mercadoria sujeita a NF-e; não será presumido.",
                        )
                continue
            produto = None
            cadastro_id = item.servico_id if tipo == "NFSE" else item.produto_id
            if cadastro_id is not None:
                modelo = ServicoDB if tipo == "NFSE" else ProdutoDB
                cadastro = db.query(modelo).filter(
                    modelo.id == cadastro_id, modelo.empresa_id == empresa_id,
                ).one_or_none()
                if cadastro is None:
                    pendencia("CADASTRO_ITEM_INDISPONIVEL", campo, "Cadastro do item não encontrado para a empresa ativa.")
                elif tipo != "NFSE":
                    produto = cadastro
            else:
                pendencia("CADASTRO_FISCAL_ITEM", campo, "Item livre/legado: vincular cadastro fiscal após revisão, sem alterar a venda automaticamente.")
            if not (item.descricao or "").strip() or not (item.unidade or "").strip():
                pendencia("DESCRICAO_UNIDADE", campo, "Descrição/unidade ausente no item salvo; não será substituída pelo catálogo.")
            from app.services.fiscal_ncm import ncm_aprovado
            classificacao = ncm_aprovado(db, empresa_id, produto) if produto is not None else None
            dados_fiscais = {}
            if produto is not None:
                from sqlalchemy import inspect
                if tabelas_fiscais is None:
                    tabelas_fiscais = set(inspect(db.connection()).get_table_names())
                if "fiscal_produtos" in tabelas_fiscais:
                    from app.services.fiscal_cadastros import ler_produto
                    dados_fiscais = ler_produto(db, tenant, produto.id)["dados"]

            origem_fiscal = dados_fiscais.get("origem_mercadoria")
            if origem_fiscal in (None, ""):
                origem_fiscal = produto.origem if produto is not None else None

            unidade_m2 = tipo != "NFSE" and _unidade_eh_m2(item.unidade)
            area = valor(item.area, f"{campo}.area", positivo=unidade_m2) if item.area is not None else None
            linha = {
                "item_id": item.id, "tipo_item": item.tipo_item, "cadastro_id": cadastro_id,
                "descricao": item.descricao, "unidade": item.unidade,
                "quantidade": valor(item.quantidade, f"{campo}.quantidade", positivo=True),
                "area": area,
                "preco_unitario": valor(item.preco_unitario, f"{campo}.preco_unitario"),
                "desconto": valor(item.desconto, f"{campo}.desconto"),
                "subtotal_comercial": valor(item.subtotal, f"{campo}.subtotal"),
                "ncm": classificacao["codigo"] if classificacao else produto.ncm if produto else None,
                "ncm_aprovacao_id": classificacao["aprovacao_id"] if classificacao else None,
                "ncm_versao_id": classificacao["versao_id"] if classificacao else None,
                "cest": produto.cest if produto else None,
                "origem": origem_fiscal,
            }
            if unidade_m2:
                linha["quantidade_fiscal"] = area
                linha["unidade_fiscal"] = "M2"
                if area is None:
                    pendencia(
                        "AREA_COMERCIAL_M2_INVALIDA", f"{campo}.area",
                        "Item comercializado em M² exige área positiva salva na venda.",
                    )
            if tipo != "NFSE":
                if not re.fullmatch(r"[0-9]{8}", linha["ncm"] or ""):
                    pendencia("NCM_AUSENTE_OU_INVALIDO", f"{campo}.ncm", "NCM ausente ou fora do formato; validar com responsável fiscal.")
                if linha["cest"] and not re.fullmatch(r"[0-9]{7}", linha["cest"]):
                    pendencia("CEST_FORMATO", f"{campo}.cest", "CEST informado fora do formato; não será corrigido automaticamente.")
                if not re.fullmatch(r"[0-8]", str(linha["origem"])):
                    pendencia("ORIGEM_MERCADORIA", f"{campo}.origem", "Origem da mercadoria ausente ou fora dos códigos 0 a 8.")
                if produto is not None and estabelecimento_fiscal is None:
                    # O saneamento consultivo não reabre o fluxo estruturado de
                    # estabelecimento/XML já revisado na infraestrutura fiscal.
                    analise = analisar_produto_fiscal(produto, ncm_confirmado=bool(classificacao))
                    analises_catalogo[item.id] = analise
                    for aviso in analise["pendencias"]:
                        # NCM/CEST/origem ausentes já foram relacionados acima.
                        if aviso["codigo"] in {"NCM_AUSENTE_OU_INVALIDO", "CEST_FORMATO"}:
                            continue
                        if aviso["codigo"] == "ORIGEM_MERCADORIA":
                            continue
                        pendencia(aviso["codigo"], f"{campo}.{aviso['campo']}", aviso["mensagem"])
                mensagem = "CFOP, CST/CSOSN e tributação da operação precisam de cadastro e revisão fiscal; não serão inferidos do NCM."
            else:
                mensagem = "Código de serviço, tributação municipal/nacional, incidência, retenções e alíquotas precisam de revisão fiscal."
            pendencia("TRIBUTACAO_ITEM_PENDENTE", campo, mensagem)
            itens.append(linha)
        if not itens:
            pendencia("SEM_ITENS_COMPATIVEIS", "itens", "Não há itens compatíveis com o tipo de documento selecionado.")
        if servicos_para_rateio:
            ids_servicos = {item.id for item in servicos_venda}
            if servicos_para_rateio - ids_servicos:
                raise ValueError("Composição fiscal referencia instalação que não pertence a esta venda.")
            for item_id in servicos_para_rateio:
                revisao = revisoes_servico_por_id.get(item_id)
                if revisao is None or revisao["encaminhamento"] != "MERCADORIA_NFE":
                    raise ValueError("Instalação só pode ser incorporada após revisão explícita como mercadoria em NF-e.")
            fora = [item_id for item_id in fora if item_id not in servicos_para_rateio]

        composicao_resultado = None
        total_fiscal_nfe = None
        if composicao_solicitada is not None:
            if not itens:
                raise ValueError("Rateio fiscal exige ao menos um item de mercadoria na NF-e.")
            if any(
                item.get(campo) is None
                for item in itens
                for campo in ("quantidade", "preco_unitario", "desconto", "subtotal_comercial")
            ):
                raise ValueError("Rateio fiscal exige itens comerciais completos e conciliáveis.")
            componentes = []
            if composicao_solicitada.incluir_comissao_revenda:
                try:
                    comissao = Decimal(str(pedido.valor_parceiro))
                except (InvalidOperation, TypeError, ValueError) as exc:
                    raise ValueError("Comissão da revenda ausente ou inválida na venda salva.") from exc
                if not comissao.is_finite() or comissao <= 0:
                    raise ValueError("Comissão da revenda deve ser positiva e estar salva na venda.")
                componentes.append(("comissao_revenda", comissao.quantize(_CENTAVO, rounding=ROUND_HALF_UP)))
            servicos_por_id = {item.id: item for item in servicos_venda}
            for item_id in sorted(servicos_para_rateio):
                servico = servicos_por_id[item_id]
                try:
                    quantidade_servico = Decimal(str(servico.quantidade))
                    preco_servico = Decimal(str(servico.preco_unitario))
                    desconto_servico = Decimal(str(servico.desconto or 0))
                    subtotal_servico = Decimal(str(servico.subtotal))
                except (InvalidOperation, TypeError, ValueError) as exc:
                    raise ValueError("Subtotal da instalação ausente ou inválido na venda salva.") from exc
                if (
                    not all(valor.is_finite() for valor in (
                        quantidade_servico, preco_servico, desconto_servico, subtotal_servico,
                    ))
                    or quantidade_servico <= 0 or preco_servico < 0 or desconto_servico < 0
                    or subtotal_servico <= 0
                ):
                    raise ValueError("Subtotal da instalação deve ser positivo e estar salvo na venda.")
                bruto_servico = (quantidade_servico * preco_servico).quantize(
                    _CENTAVO, rounding=ROUND_HALF_UP,
                )
                if bruto_servico - desconto_servico != subtotal_servico:
                    raise ValueError("Subtotal da instalação diverge dos valores comerciais salvos.")
                componentes.append((f"instalacao_item_{item_id}", subtotal_servico.quantize(_CENTAVO)))

            for item in itens:
                quantidade = _quantidade_fiscal(item)
                bruto_original = (quantidade * Decimal(item["preco_unitario"])).quantize(
                    _CENTAVO, rounding=ROUND_HALF_UP,
                )
                if bruto_original - Decimal(item["desconto"]) != Decimal(item["subtotal_comercial"]):
                    raise ValueError("Item comercial não concilia; rateio fiscal não pode corrigir o valor salvo.")
                item["rateio_fiscal"] = {}
            rateio_componentes = {}
            for nome, valor_componente in componentes:
                rateio = _ratear_centavos(valor_componente, itens)
                rateio_componentes[nome] = {
                    "valor": valor_componente,
                    "rateio_itens": {str(item_id): valor for item_id, valor in rateio.items()},
                }
                for item in itens:
                    item["rateio_fiscal"][nome] = rateio[item["item_id"]]

            descontos_rateados = {}
            desconto_venda_rateado = None
            if composicao_solicitada.ratear_desconto_venda:
                try:
                    desconto_venda = Decimal(str(pedido.desconto))
                except (InvalidOperation, TypeError, ValueError) as exc:
                    raise ValueError("Desconto geral ausente ou inválido na venda salva.") from exc
                base_mercadorias = sum(
                    (Decimal(item["subtotal_comercial"]) for item in itens), Decimal("0"),
                )
                if (
                    not desconto_venda.is_finite() or desconto_venda < 0
                    or desconto_venda > base_mercadorias
                ):
                    raise ValueError("Desconto geral excede a base comercial das mercadorias.")
                desconto_venda_rateado = desconto_venda.quantize(_CENTAVO, rounding=ROUND_HALF_UP)
                descontos_rateados = _ratear_centavos(desconto_venda_rateado, itens) if desconto_venda_rateado else {
                    item["item_id"]: Decimal("0.00") for item in itens
                }
                rateio_componentes["desconto_venda"] = {
                    "valor": desconto_venda_rateado,
                    "rateio_itens": {str(item_id): valor for item_id, valor in descontos_rateados.items()},
                }

            for item in itens:
                quantidade = _quantidade_fiscal(item)
                bruto_original = (quantidade * Decimal(item["preco_unitario"])).quantize(
                    _CENTAVO, rounding=ROUND_HALF_UP,
                )
                adicional = sum(item["rateio_fiscal"].values(), Decimal("0"))
                desconto_fiscal = Decimal(item["desconto"]) + descontos_rateados.get(
                    item["item_id"], Decimal("0"),
                )
                bruto_fiscal = bruto_original + adicional
                subtotal_fiscal = bruto_fiscal - desconto_fiscal
                preco_fiscal = (bruto_fiscal / quantidade).quantize(
                    Decimal("0.0000000001"), rounding=ROUND_HALF_UP,
                )
                if (quantidade * preco_fiscal).quantize(_CENTAVO, rounding=ROUND_HALF_UP) != bruto_fiscal:
                    raise ValueError("Rateio fiscal não é representável no preço unitário do leiaute NF-e.")
                item.update({
                    "preco_unitario_fiscal": preco_fiscal,
                    "valor_bruto_fiscal": bruto_fiscal,
                    "subtotal_fiscal": subtotal_fiscal,
                })
                if composicao_solicitada.ratear_desconto_venda:
                    item["desconto_fiscal"] = desconto_fiscal
            total_fiscal_nfe = sum(
                (item["subtotal_fiscal"] for item in itens), Decimal("0"),
            ).quantize(_CENTAVO)
            composicao_resultado = {
                "solicitacao": composicao_solicitada.model_dump(mode="json"),
                "aprovacao": aprovacao,
                "componentes": rateio_componentes,
                "itens_servico_incorporados": sorted(servicos_para_rateio),
                "total_rateado": sum((valor for _, valor in componentes), Decimal("0")).quantize(_CENTAVO),
                "total_fiscal_nfe": total_fiscal_nfe,
            }
            if desconto_venda_rateado is not None:
                composicao_resultado["desconto_venda_rateado"] = desconto_venda_rateado

        if fora:
            pendencia("ITENS_FORA_ESCOPO", "itens", "Há itens fora do escopo deste documento. Revisar a operação e os rateios antes de separar mercadorias/serviços.")
        if tipo != "NFE":
            pendencia("MODALIDADE_ESTRUTURAL", "tipo_documento", "Modalidade preparada estruturalmente; implementação e homologação próprias pendentes.")
        pendencia("REVISAO_FISCAL_COMPLETA", "validacao", "Validação legal completa e revisão do responsável fiscal ainda necessárias, inclusive destinatário e enquadramento.")
        pendencia("INTEGRACAO_INDISPONIVEL", "integracao", "Emissão externa indisponível: transporte, retornos fiscais e homologação ainda pendentes.")
        total = valor(pedido.total_final, "venda.total_final")
        soma = None if any(i["subtotal_comercial"] is None for i in itens) else sum(
            (i["subtotal_comercial"] for i in itens), Decimal("0"),
        )
        soma_servicos_incorporados = sum(
            (Decimal(str(servicos_por_id[item_id].subtotal)) for item_id in servicos_para_rateio),
            Decimal("0"),
        ) if composicao_solicitada is not None else Decimal("0")
        soma_itens_venda = soma + soma_servicos_incorporados if soma is not None else None
        if (
            soma_itens_venda is not None and composicao_solicitada is not None
            and composicao_solicitada.ratear_desconto_venda
        ):
            soma_itens_venda -= Decimal(str(pedido.desconto))
        if not fora and total is not None and soma_itens_venda is not None and total != soma_itens_venda:
            pendencia("TOTAIS_REQUEREM_CONCILIACAO", "venda.total_final", "Total comercial da venda difere da soma dos itens conciliados; nenhum valor foi recalculado.")
        referencia = {
            "empresa_id": empresa_id, "pedido_id": pedido.id, "tipo": tipo,
            "parceiro_id": pedido.parceiro_id,
            "estabelecimento_id": estabelecimento_fiscal.id if estabelecimento_fiscal else None,
            "configuracao": cfg.model_dump(mode="json"), "emitente": [nome_emitente, documento_emitente],
            "destinatario": destinatario, "status_venda": pedido.status, "itens": itens,
            "destinatario_fiscal": destinatario_fiscal_dados,
            "fora_escopo": fora, "total": total, "desconto_venda": pedido.desconto,
            "revisao_itens_servico": revisoes_servico,
        }
        if composicao_resultado is not None:
            referencia["composicao_fiscal"] = composicao_resultado
        if analises_catalogo:
            referencia["analises_catalogo"] = analises_catalogo
        digest = hashlib.sha256(json.dumps(
            referencia, sort_keys=True, ensure_ascii=True, default=str,
        ).encode("utf-8")).hexdigest()
        limites = LIMITES if composicao_resultado is None else [
            LIMITES[0], LIMITES[1],
            "Valores comerciais imutáveis; rateios aprovados foram calculados. Tributos e frete não foram calculados.",
        ]
        return PreparacaoFiscal(
            empresa_id=empresa_id, pedido_id=pedido.id, numero_venda=pedido.numero,
            estabelecimento_id=estabelecimento_fiscal.id if estabelecimento_fiscal else None,
            tipo_documento=tipo, modelo={"NFE": "55", "NFCE": "65"}.get(tipo),
            ambiente_configurado=operacao.ambiente if operacao else None,
            referencia_preparacao=digest, total_comercial_venda=total,
            total_comercial_itens_selecionados=soma, total_fiscal_nfe=total_fiscal_nfe,
            composicao_fiscal=composicao_resultado, itens=itens,
            itens_fora_escopo=fora, itens_fora_escopo_detalhes=fora_detalhes,
            destinatario_fiscal=destinatario_fiscal_dados,
            revisao_itens_servico=revisoes_servico,
            pendencias=pendencias, limites=limites,
        )


def preparar_venda_do_snapshot(db, documento, tenant, estabelecimento_fiscal):
    venda = documento.snapshot["venda"]
    composicao = venda.get("composicao_fiscal")
    aprovador_id = None
    solicitacao = None
    if composicao:
        solicitacao = composicao.get("solicitacao")
        aprovador_id = (composicao.get("aprovacao") or {}).get("usuario_id")
        if not solicitacao or not aprovador_id:
            raise ValueError("Snapshot fiscal de composição sem aprovação auditável.")
    return preparar_venda(
        db, documento.pedido_id, documento.tipo, tenant,
        estabelecimento_fiscal=estabelecimento_fiscal,
        destinatario_fiscal=venda.get("destinatario_fiscal"),
        revisao_itens_servico=venda.get("revisao_itens_servico"),
        composicao_fiscal=solicitacao,
        aprovacao_fiscal_usuario_id=aprovador_id,
        documento_id_ignorar=documento.id,
    )


def preparacao_equivale_ao_snapshot(atual, snapshot):
    atual = deepcopy(atual)
    snapshot = deepcopy(snapshot)
    for item_atual, item_snapshot in zip(atual.get("itens", []), snapshot.get("itens", [])):
        if "area" not in item_snapshot:
            item_atual.pop("area", None)
        if item_atual.get("quantidade_fiscal") is None:
            item_atual.pop("quantidade_fiscal", None)
        if item_atual.get("unidade_fiscal") is None:
            item_atual.pop("unidade_fiscal", None)
        if item_snapshot.get("quantidade_fiscal") is None:
            item_snapshot.pop("quantidade_fiscal", None)
        if item_snapshot.get("unidade_fiscal") is None:
            item_snapshot.pop("unidade_fiscal", None)
        if item_atual.get("desconto_fiscal") is None:
            item_atual.pop("desconto_fiscal", None)
        if item_snapshot.get("desconto_fiscal") is None:
            item_snapshot.pop("desconto_fiscal", None)
    for preparacao in (atual, snapshot):
        composicao = preparacao.get("composicao_fiscal")
        if composicao:
            solicitacao = composicao.get("solicitacao") or {}
            solicitacao.setdefault("ratear_desconto_venda", False)
            if not solicitacao["ratear_desconto_venda"]:
                composicao.pop("desconto_venda_rateado", None)
    if atual.get("composicao_fiscal") is None and snapshot.get("composicao_fiscal") is None:
        for preparacao in (atual, snapshot):
            preparacao.pop("composicao_fiscal", None)
            if preparacao.get("total_fiscal_nfe") is None:
                preparacao.pop("total_fiscal_nfe", None)
            for item in preparacao.get("itens", []):
                for campo in (
                    "area", "desconto_fiscal", "preco_unitario_fiscal",
                    "valor_bruto_fiscal", "subtotal_fiscal",
                ):
                    if item.get(campo) is None:
                        item.pop(campo, None)
                if item.get("rateio_fiscal") == {}:
                    item.pop("rateio_fiscal", None)
            for item in preparacao.get("itens_fora_escopo_detalhes", []):
                if item.get("incorporado_em_nfe") is False:
                    item.pop("incorporado_em_nfe", None)
    return atual == snapshot


def destinatario_para_emissao(db, empresa_id, pedido_id, preparacao):
    revisado = preparacao.get("destinatario_fiscal")
    if revisado is not None:
        return revisado
    pedido = db.query(PedidoDB).filter_by(id=pedido_id, empresa_id=empresa_id).one_or_none()
    if pedido is None or pedido.parceiro_id is not None or pedido.cliente_id is None:
        return None
    cliente = db.query(ClienteDB).filter_by(
        id=pedido.cliente_id, empresa_id=empresa_id,
    ).one_or_none()
    if cliente is None:
        return None
    return {
        campo: getattr(cliente, campo) for campo in
        ("id", "nome", "documento", "cep", "logradouro", "numero", "bairro", "cidade", "estado")
    }
