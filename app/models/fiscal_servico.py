"""Perfil NFS-e confirmado, isolado por empresa e serviço."""
from sqlalchemy import Column, DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, func
from app.database import Base


class FiscalServicoDB(Base):
    __tablename__ = "fiscal_servicos_nfse"
    __table_args__ = (
        ForeignKeyConstraint(
            ["servico_id", "empresa_id"], ["servicos.id", "servicos.empresa_id"],
            name="fk_fiscal_servicos_nfse_tenant", ondelete="CASCADE",
        ),
    )
    empresa_id = Column(Integer, ForeignKey("empresas.id", ondelete="CASCADE"), primary_key=True)
    servico_id = Column(Integer, primary_key=True)
    codigo_tributacao_nacional = Column(String(6), nullable=False)
    codigo_nbs = Column(String(9), nullable=True)
    cadastro_referencia = Column(String(64), nullable=False)
    catalogo_referencia = Column(String(64), nullable=False)
    confirmado_por = Column(Integer, nullable=False)
    confirmado_em = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
