"""Estruturas fiscais aditivas. Nunca criar tabelas durante o startup."""
from sqlalchemy import (
    JSON, CheckConstraint, Column, DateTime, ForeignKey, ForeignKeyConstraint,
    Integer, LargeBinary, String, Text, UniqueConstraint, func,
)

from app.database import Base


class EstabelecimentoFiscalDB(Base):
    __tablename__ = "fiscal_estabelecimentos"
    __table_args__ = (
        UniqueConstraint("id", "empresa_id", name="uq_fiscal_est_empresa"),
        UniqueConstraint("empresa_id", "cnpj", name="uq_fiscal_est_cnpj"),
    )
    id = Column(Integer, primary_key=True)
    empresa_id = Column(Integer, ForeignKey("empresas.id"), nullable=False)
    cnpj = Column(String(14), nullable=False)
    nome = Column(String(255), nullable=False)
    configuracao = Column(JSON, nullable=False)


class CertificadoFiscalDB(Base):
    __tablename__ = "fiscal_certificados"
    __table_args__ = (
        ForeignKeyConstraint(["estabelecimento_id", "empresa_id"],
                             ["fiscal_estabelecimentos.id", "fiscal_estabelecimentos.empresa_id"]),
        UniqueConstraint("estabelecimento_id", "empresa_id", name="uq_fiscal_cert_est"),
    )
    id = Column(Integer, primary_key=True)
    empresa_id = Column(Integer, ForeignKey("empresas.id"), nullable=False)
    estabelecimento_id = Column(Integer, nullable=False)
    envelope = Column(JSON, nullable=False)
    fingerprint = Column(String(64), nullable=False)
    valido_ate = Column(DateTime(timezone=True), nullable=False)


class VersaoNcmDB(Base):
    __tablename__ = "fiscal_ncm_versoes"
    __table_args__ = (
        UniqueConstraint("id", "empresa_id", name="uq_fiscal_ncm_versao_empresa"),
        UniqueConstraint("empresa_id", "sha256", name="uq_fiscal_ncm_hash"),
    )
    id = Column(Integer, primary_key=True)
    empresa_id = Column(Integer, ForeignKey("empresas.id"), nullable=False)
    versao = Column(String(200), nullable=False)
    origem = Column(String(500), nullable=False)
    sha256 = Column(String(64), nullable=False)
    conteudo = Column(JSON, nullable=False)
    importado_em = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ClassificacaoNcmDB(Base):
    __tablename__ = "fiscal_ncm_aprovacoes"
    __table_args__ = (
        ForeignKeyConstraint(["produto_id", "empresa_id"], ["produtos.id", "produtos.empresa_id"]),
        ForeignKeyConstraint(["versao_id", "empresa_id"], ["fiscal_ncm_versoes.id", "fiscal_ncm_versoes.empresa_id"]),
        ForeignKeyConstraint(["empresa_id", "usuario_id"], ["empresa_usuarios.empresa_id", "empresa_usuarios.usuario_id"]),
    )
    id = Column(Integer, primary_key=True)
    empresa_id = Column(Integer, ForeignKey("empresas.id"), nullable=False)
    produto_id = Column(Integer, nullable=False)
    versao_id = Column(Integer, nullable=False)
    codigo = Column(String(8), nullable=False)
    caracteristicas = Column(JSON, nullable=False)
    origem = Column(String(500), nullable=False)
    justificativa = Column(Text, nullable=False)
    usuario_id = Column(Integer, nullable=False)
    aprovado_em = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class NumeracaoFiscalDB(Base):
    __tablename__ = "fiscal_numeracoes"
    __table_args__ = (
        ForeignKeyConstraint(["estabelecimento_id", "empresa_id"],
                             ["fiscal_estabelecimentos.id", "fiscal_estabelecimentos.empresa_id"]),
        UniqueConstraint("estabelecimento_id", "empresa_id", "ambiente", "modelo", "serie", name="uq_fiscal_numeracao"),
        CheckConstraint("proximo_numero BETWEEN 1 AND 1000000000", name="ck_fiscal_proximo"),
        CheckConstraint("serie BETWEEN 0 AND 999", name="ck_fiscal_serie"),
        CheckConstraint("modelo IN ('55','65')", name="ck_fiscal_modelo"),
        CheckConstraint("ambiente IN ('HOMOLOGACAO','PRODUCAO')", name="ck_fiscal_ambiente"),
    )
    id = Column(Integer, primary_key=True)
    empresa_id = Column(Integer, ForeignKey("empresas.id"), nullable=False)
    estabelecimento_id = Column(Integer, nullable=False)
    ambiente = Column(String(20), nullable=False)
    modelo = Column(String(2), nullable=False)
    serie = Column(Integer, nullable=False)
    proximo_numero = Column(Integer, nullable=False)


class DocumentoFiscalDB(Base):
    __tablename__ = "fiscal_documentos"
    __table_args__ = (
        UniqueConstraint("id", "empresa_id", name="uq_fiscal_doc_empresa"),
        ForeignKeyConstraint(["pedido_id", "empresa_id"], ["pedidos.id", "pedidos.empresa_id"]),
        ForeignKeyConstraint(["estabelecimento_id", "empresa_id"],
                             ["fiscal_estabelecimentos.id", "fiscal_estabelecimentos.empresa_id"]),
        ForeignKeyConstraint(["empresa_id", "usuario_id"], ["empresa_usuarios.empresa_id", "empresa_usuarios.usuario_id"]),
        UniqueConstraint("empresa_id", "idempotencia", name="uq_fiscal_doc_idempotencia"),
        UniqueConstraint("estabelecimento_id", "empresa_id", "ambiente", "modelo", "serie", "numero", name="uq_fiscal_doc_numero"),
        CheckConstraint("status IN ('PREPARADO','VALIDADO','ASSINADO','TRANSMITIDO','AUTORIZADO','REJEITADO','CANCELADO')",
                        name="ck_fiscal_doc_status"),
    )
    id = Column(Integer, primary_key=True)
    empresa_id = Column(Integer, ForeignKey("empresas.id"), nullable=False)
    estabelecimento_id = Column(Integer, nullable=False)
    pedido_id = Column(Integer, nullable=False)
    usuario_id = Column(Integer, nullable=False)
    idempotencia = Column(String(100), nullable=False)
    requisicao_hash = Column(String(64), nullable=False)
    snapshot = Column(JSON, nullable=False)
    tipo = Column(String(4), nullable=False)
    modelo = Column(String(2), nullable=False)
    ambiente = Column(String(20), nullable=False)
    serie = Column(Integer, nullable=False)
    numero = Column(Integer, nullable=True)
    status = Column(String(20), nullable=False, default="PREPARADO")
    xml = Column(LargeBinary, nullable=True)
    xml_assinado = Column(LargeBinary, nullable=True)
    chave = Column(String(44), nullable=True)
    schema_hash = Column(String(64), nullable=True)
    certificado_fingerprint = Column(String(64), nullable=True)
    criado_em = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class EventoFiscalDB(Base):
    __tablename__ = "fiscal_eventos"
    __table_args__ = (
        ForeignKeyConstraint(["documento_id", "empresa_id"], ["fiscal_documentos.id", "fiscal_documentos.empresa_id"]),
        ForeignKeyConstraint(["empresa_id", "usuario_id"], ["empresa_usuarios.empresa_id", "empresa_usuarios.usuario_id"]),
    )
    id = Column(Integer, primary_key=True)
    empresa_id = Column(Integer, ForeignKey("empresas.id"), nullable=False)
    documento_id = Column(Integer, nullable=True)
    usuario_id = Column(Integer, nullable=False)
    acao = Column(String(80), nullable=False)
    detalhes = Column(JSON, nullable=False)
    criado_em = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
