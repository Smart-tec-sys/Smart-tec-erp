"""Vínculos comerciais da Visita Técnica. Não guarda senhas nem tokens."""
from sqlalchemy import Column, DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, UniqueConstraint
from app.database import Base


class VisitaEmpresaDB(Base):
    __tablename__ = "integracao_visita_empresas"
    __table_args__ = (UniqueConstraint("empresa_id", name="uq_integracao_visita_empresa_erp"),)
    issuer = Column(String(255), primary_key=True)
    visita_empresa = Column(String(36), primary_key=True)
    empresa_id = Column(Integer, ForeignKey("empresas.id"), nullable=False)
    documento = Column(String(14), nullable=False)


class VisitaAcessoDB(Base):
    __tablename__ = "integracao_visita_acessos"
    __table_args__ = (ForeignKeyConstraint(
        ["issuer", "visita_empresa"],
        ["integracao_visita_empresas.issuer", "integracao_visita_empresas.visita_empresa"],
        ondelete="CASCADE",
    ),)
    issuer = Column(String(255), primary_key=True)
    visita_empresa = Column(String(36), primary_key=True)
    visita_usuario = Column(String(36), primary_key=True)
    autorizado_por = Column(Integer, ForeignKey("usuarios.id"), nullable=False)
    autorizado_em = Column(DateTime(timezone=True), nullable=False)


class VisitaSolicitacaoDB(Base):
    __tablename__ = "integracao_visita_solicitacoes"
    __table_args__ = (UniqueConstraint(
        "issuer", "visita_empresa", "visita_usuario", name="uq_integracao_visita_solicitante"),)
    codigo_hash = Column(String(64), primary_key=True)
    issuer = Column(String(255), nullable=False)
    visita_empresa = Column(String(36), nullable=False)
    visita_usuario = Column(String(36), nullable=False)
    nome_empresa = Column(String(255), nullable=False)
    email = Column(String(320), nullable=False)
    documento = Column(String(14), nullable=True)
    expira_em = Column(DateTime(timezone=True), nullable=False, index=True)
