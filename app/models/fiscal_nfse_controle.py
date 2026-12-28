"""Numeração e DPS local por ambiente; nenhuma tabela de NF-e é reutilizada."""
from sqlalchemy import (
    BigInteger, CheckConstraint, Column, DateTime, ForeignKey, ForeignKeyConstraint,
    Integer, LargeBinary, Numeric, String, UniqueConstraint, func,
)
from app.database import Base


class NumeracaoDpsDB(Base):
    __tablename__ = "fiscal_nfse_numeracoes"
    __table_args__ = (
        UniqueConstraint("empresa_id", "ambiente", "cnpj", "municipio", "serie",
                         name="uq_nfse_numeracao_contexto"),
        UniqueConstraint("ambiente", "cnpj", "municipio", "serie", name="uq_nfse_numeracao_emitente"),
        ForeignKeyConstraint(["empresa_id", "usuario_id"],
                             ["empresa_usuarios.empresa_id", "empresa_usuarios.usuario_id"]),
        CheckConstraint("ambiente IN ('HOMOLOGACAO', 'PRODUCAO')", name="ck_nfse_numeracao_ambiente"),
        CheckConstraint("serie BETWEEN 1 AND 49999", name="ck_nfse_numeracao_serie"),
        CheckConstraint("proximo_numero BETWEEN 1 AND 1000000000000000", name="ck_nfse_numeracao_proximo"),
    )
    empresa_id = Column(Integer, ForeignKey("empresas.id"), primary_key=True)
    ambiente = Column(String(20), primary_key=True)
    cnpj = Column(String(14), nullable=False)
    municipio = Column(String(7), nullable=False)
    serie = Column(Integer, nullable=False)
    proximo_numero = Column(BigInteger, nullable=False)
    usuario_id = Column(Integer, nullable=False)
    criado_em = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class DpsLocalDB(Base):
    __tablename__ = "fiscal_nfse_dps_locais"
    __table_args__ = (
        ForeignKeyConstraint(["empresa_id", "ambiente", "cnpj", "municipio", "serie"],
                             ["fiscal_nfse_numeracoes.empresa_id", "fiscal_nfse_numeracoes.ambiente",
                              "fiscal_nfse_numeracoes.cnpj", "fiscal_nfse_numeracoes.municipio",
                              "fiscal_nfse_numeracoes.serie"], name="fk_nfse_dps_numeracao"),
        ForeignKeyConstraint(["pedido_id", "empresa_id"], ["pedidos.id", "pedidos.empresa_id"]),
        ForeignKeyConstraint(["empresa_id", "usuario_id"],
                             ["empresa_usuarios.empresa_id", "empresa_usuarios.usuario_id"]),
        UniqueConstraint("empresa_id", "pedido_id", "ambiente", name="uq_nfse_dps_venda"),
        UniqueConstraint("ambiente", "identificador", name="uq_nfse_dps_identificador"),
        CheckConstraint("ambiente IN ('HOMOLOGACAO', 'PRODUCAO')", name="ck_nfse_dps_ambiente"),
        CheckConstraint("status = 'PREPARADA_LOCAL'", name="ck_nfse_dps_status"),
        CheckConstraint("numero BETWEEN 1 AND 999999999999999", name="ck_nfse_dps_numero"),
        CheckConstraint("total_servicos > 0", name="ck_nfse_dps_total"),
    )
    id = Column(Integer, primary_key=True)
    empresa_id = Column(Integer, nullable=False)
    pedido_id = Column(Integer, nullable=False)
    usuario_id = Column(Integer, nullable=False)
    ambiente = Column(String(20), nullable=False)
    cnpj = Column(String(14), nullable=False)
    municipio = Column(String(7), nullable=False)
    serie = Column(Integer, nullable=False)
    numero = Column(BigInteger, nullable=False)
    identificador = Column(String(45), nullable=False)
    referencia_preparacao = Column(String(64), nullable=False)
    requisicao_hash = Column(String(64), nullable=False)
    xml_sha256 = Column(String(64), nullable=False)
    xml = Column(LargeBinary, nullable=False)
    total_servicos = Column(Numeric(15, 2), nullable=False)
    status = Column(String(20), nullable=False)
    criado_em = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
