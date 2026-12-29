"""NFS-e V1: recuperação e conferência local, reutilizando o fiscal consultivo.

Todas as consultas são por empresa. Não persiste revisão, não usa numeração
NF-e/NFC-e, não altera venda/cadastros e não acessa certificado ou provedor.
"""
from decimal import Decimal, InvalidOperation

from sqlalchemy import inspect

from app.models.cliente import ClienteDB
from app.models.fiscal import DocumentoFiscalDB
from app.models.pedido import PedidoDB
from app.schemas.fiscal_nfse import ParteNfse, PreparacaoNfse, RevisaoNfseInput
from app.services import fiscal_service, fiscal_servicos_nfse, fiscal_parametros_nfse
from app.services import fiscal_nfse_ambiente
from app.services.fiscal_nfe_preparacao import _valid_document

# Pendências da integração e da revisão oficial são mantidas na preparação
# original; não impedem o preenchimento local da tela. Nenhuma delas é
# considerada resolvida por uma entrada de dados ou por esta etapa.
_PENDENCIAS_INTEGRACAO = {
    "OPERACAO_NAO_CONFIGURADA", "CREDENCIAL_NAO_CONFIGURADA",
    "PRODUCAO_BLOQUEADA", "MODALIDADE_ESTRUTURAL",
    "TRIBUTACAO_ITEM_PENDENTE", "REVISAO_FISCAL_COMPLETA",
    "INTEGRACAO_INDISPONIVEL", "ITENS_FORA_ESCOPO",
}


def preparar_nfse(db, pedido_id: int, tenant, revisao: RevisaoNfseInput | None = None):
    empresa_id = fiscal_service.contexto_fiscal(tenant)
    with db.no_autoflush:
        # O serviço existente faz seleção exclusiva dos serviços, valida
        # vínculo por tenant e impede dupla documentação com rateio em NF-e.
        base = fiscal_service.preparar_venda(db, pedido_id, "NFSE", tenant)
        if base.empresa_id != empresa_id or base.pedido_id != pedido_id:
            raise PermissionError("Preparação incompatível com a venda e empresa ativas.")
        classificacao = fiscal_servicos_nfse.classificacao_venda(db, empresa_id, base.itens)
        empresa = fiscal_service._empresa(db, empresa_id)
        parametros = fiscal_parametros_nfse.parametros_empresa(empresa)

        cfg = fiscal_service._configuracao(empresa)
        endereco = cfg.endereco
        prestador = ParteNfse(
            nome=empresa.nome, documento=empresa.documento,
            inscricao_municipal=cfg.inscricao_municipal,
            logradouro=endereco.logradouro, numero=endereco.numero,
            complemento=endereco.complemento, bairro=endereco.bairro,
            cidade=endereco.cidade, uf=endereco.uf, cep=endereco.cep,
            municipio_codigo_ibge=endereco.codigo_municipio,
        )
        pedido = db.query(PedidoDB).filter(
            PedidoDB.id == pedido_id, PedidoDB.empresa_id == empresa_id,
        ).one_or_none()
        if pedido is None:
            raise LookupError("Venda não encontrada para a empresa ativa.")

        # Data da venda é uma sugestão editável, não data do fato gerador.
        # Alterá-la invalida a referência da revisão anterior.
        base.referencia_preparacao = fiscal_servicos_nfse._hash([
            base.referencia_preparacao, classificacao, fiscal_servicos_nfse.CATALOGO["sha256"],
            parametros.referencia, pedido.data_venda,
        ])
        if revisao and revisao.referencia_preparacao != base.referencia_preparacao:
            raise ValueError("A venda ou os cadastros fiscais mudaram. Reabra a preparação da NFS-e.")

        # Venda por revenda exige escolha expressa do tomador. Nesta primeira
        # entrega não presumimos cliente final, revendedor ou intermediário.
        tomador = None
        if pedido.parceiro_id is None and pedido.cliente_id:
            cliente = db.query(ClienteDB).filter(
                ClienteDB.id == pedido.cliente_id, ClienteDB.empresa_id == empresa_id,
            ).one_or_none()
            if cliente is not None:
                tomador = ParteNfse(
                    nome=cliente.nome, documento=cliente.documento,
                    logradouro=cliente.logradouro, numero=cliente.numero,
                    complemento=cliente.complemento, bairro=cliente.bairro,
                    cidade=cliente.cidade, uf=cliente.estado, cep=cliente.cep,
                )

        pendencias = [
            p for p in base.pendencias if p.codigo not in _PENDENCIAS_INTEGRACAO
        ]

        def pendencia(codigo, campo, mensagem):
            pendencias.append({"codigo": codigo, "campo": campo, "mensagem": mensagem})

        if tomador and not _valid_document(tomador.documento):
            if not any(p.codigo == "DESTINATARIO_DOCUMENTO" for p in base.pendencias):
                pendencia("TOMADOR_DOCUMENTO_INVALIDO", "tomador.documento",
                          "Confira CPF/CNPJ do tomador no cadastro do cliente.")
        if base.itens and (
            base.total_comercial_itens_selecionados is None or
            base.total_comercial_itens_selecionados <= 0
        ):
            pendencia("VALOR_SERVICOS_INVALIDO", "itens", "O total comercial dos serviços deve ser positivo.")
        # Na venda mista a preparação original não concilia todas as linhas.
        # Não atribuir desconto/acréscimo global a serviços por conta própria.
        try:
            subtotais = [Decimal(str(item.subtotal)) for item in pedido.itens]
            if any(not n.is_finite() or n < 0 for n in subtotais):
                raise ValueError()
            if base.total_comercial_venda is None or sum(subtotais, Decimal("0")) != base.total_comercial_venda:
                if not any(p.codigo == "TOTAIS_REQUEREM_CONCILIACAO" for p in base.pendencias):
                    pendencia("TOTAIS_REQUEREM_CONCILIACAO", "venda.total_final",
                              "A soma dos itens não coincide com o total da venda. Revise descontos/acréscimos antes de separar a NFS-e.")
        except (InvalidOperation, ValueError):
            pendencia("SUBTOTAIS_INVALIDOS", "venda.itens", "Confira os valores dos itens salvos da venda.")

        # Barreiras adicionais para documentos de serviço já existentes
        # localmente. Não substitui consulta ao emissor externo.
        if "fiscal_documentos" in inspect(db.connection()).get_table_names():
            existente = db.query(DocumentoFiscalDB.id).filter(
                DocumentoFiscalDB.empresa_id == empresa_id,
                DocumentoFiscalDB.pedido_id == pedido_id,
                DocumentoFiscalDB.tipo == "NFSE",
                DocumentoFiscalDB.ambiente == fiscal_nfse_ambiente.atual(),
                DocumentoFiscalDB.status != "CANCELADO",
            ).first()
            if existente:
                pendencia("NFSE_LOCAL_EXISTENTE", "venda", "Já existe registro local de NFS-e não cancelado para esta venda. Confira o documento existente.")

        # Alvo inicial, sem escolher provedor para regimes fora do escopo.
        nacional = cfg.regime_tributario in ("SIMPLES_NACIONAL", "MEI")
        if not nacional:
            pendencia("PROVEDOR_PENDENTE", "prestador.regime_tributario",
                      "O provedor deste regime precisa ser conferido antes de continuar.")

        if classificacao["estado"] == "DIVERGENTE":
            pendencia("CLASSIFICACOES_DIVERGENTES", "itens", "Os serviços têm classificações confirmadas diferentes. Separe-os antes de continuar.")
        pode_revisar = bool(base.itens and tomador and not pendencias)
        if revisao and not pode_revisar:
            raise ValueError("Resolva as pendências cadastrais da NFS-e antes de conferir a revisão.")
        if revisao:
            fiscal_servicos_nfse.validar_codigos(revisao.codigo_tributacao_nacional, revisao.codigo_nbs)
            # Não trocar por outro código um perfil confirmado na preparação.
            for perfil in classificacao["perfis"]:
                if perfil["estado"] == "CONFIRMADO" and (
                    perfil["codigo_tributacao_nacional"] != revisao.codigo_tributacao_nacional
                    or perfil["codigo_nbs"] != revisao.codigo_nbs
                ):
                    raise ValueError("A classificação informada difere do perfil confirmado. Confira o cadastro fiscal ou separe os serviços.")
        return PreparacaoNfse(
            preparacao=base, prestador=prestador, tomador=tomador, data_venda=pedido.data_venda,
            regime_tributario=cfg.regime_tributario,
            provedor_alvo="EMISSOR_NACIONAL" if nacional else None,
            leiaute_alvo="1.02" if nacional else None,
            pendencias_cadastrais=pendencias, pode_revisar=pode_revisar,
            classificacao=classificacao, parametros_nfse=parametros, revisao=revisao,
        )
