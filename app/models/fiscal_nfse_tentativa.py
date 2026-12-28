"""Registro durável de uma única tentativa por DPS e ambiente."""
from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKeyConstraint, Integer, LargeBinary, String, func
from app.database import Base


class TentativaNfseDB(Base):
    __tablename__ = "fiscal_nfse_tentativas"
    __table_args__ = (
        ForeignKeyConstraint(
            ["empresa_id", "pedido_id", "ambiente"],
            ["fiscal_nfse_dps_locais.empresa_id", "fiscal_nfse_dps_locais.pedido_id", "fiscal_nfse_dps_locais.ambiente"],
            name="fk_nfse_tentativa_dps"),
        ForeignKeyConstraint(["empresa_id", "usuario_id"],
                             ["empresa_usuarios.empresa_id", "empresa_usuarios.usuario_id"],
                             name="fk_nfse_tentativa_usuario"),
        CheckConstraint("ambiente IN ('HOMOLOGACAO', 'PRODUCAO')", name="ck_nfse_tentativa_ambiente"),
        CheckConstraint(
            "status = 'ASSINADA_LOCAL' OR status = 'ENVIO_INICIADO' OR status = 'CONSULTA_NECESSARIA' OR "
            "status = 'REJEICAO_INFORMADA' OR status = 'RETORNO_COMPATIVEL'",
            name="ck_nfse_tentativa_estado"),
        CheckConstraint("tentativas_envio = CASE WHEN status = 'ASSINADA_LOCAL' THEN 0 ELSE 1 END",
                        name="ck_nfse_tentativa_contagem"),
        CheckConstraint("codigo_http >= 100 AND codigo_http <= 599", name="ck_nfse_tentativa_http"),
    )
    empresa_id = Column(Integer, primary_key=True)
    pedido_id = Column(Integer, primary_key=True)
    ambiente = Column(String(20), primary_key=True)
    usuario_id = Column(Integer, nullable=False)
    xml_original_sha256 = Column(String(64), nullable=False)
    xml_assinado_sha256 = Column(String(64), nullable=False)
    certificado_sha256 = Column(String(64), nullable=False)
    xml_assinado = Column(LargeBinary, nullable=False)
    status = Column(String(24), nullable=False)
    tentativas_envio = Column(Integer, nullable=False)
    codigo_http = Column(Integer)
    retorno_sha256 = Column(String(64))
    criado_em = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    atualizado_em = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ResultadoNfseDB(Base):
    """Rota fixada antes do POST e retorno correlacionado, sem autorização presumida."""
    __tablename__ = "fiscal_nfse_resultados_homolog"
    __table_args__ = (
        ForeignKeyConstraint(["empresa_id", "pedido_id", "ambiente"],
                             ["fiscal_nfse_tentativas.empresa_id", "fiscal_nfse_tentativas.pedido_id",
                              "fiscal_nfse_tentativas.ambiente"], name="fk_nfse_resultado_tentativa"),
        CheckConstraint("ambiente IN ('HOMOLOGACAO', 'PRODUCAO')", name="ck_nfse_resultado_ambiente"),
        CheckConstraint("(ambiente = 'HOMOLOGACAO' AND base IN ('/SefinNacional', '/API/SefinNacional')) OR "
                        "(ambiente = 'PRODUCAO' AND base = '/v2')", name="ck_nfse_resultado_base"),
        CheckConstraint("(chave_acesso IS NULL AND xml_retorno IS NULL AND xml_sha256 IS NULL) OR "
                        "(chave_acesso IS NOT NULL AND xml_retorno IS NOT NULL AND xml_sha256 IS NOT NULL)",
                        name="ck_nfse_resultado_xml"),
    )
    empresa_id = Column(Integer, primary_key=True)
    pedido_id = Column(Integer, primary_key=True)
    ambiente = Column(String(20), primary_key=True)
    base = Column(String(32), nullable=False)
    chave_acesso = Column(String(50))
    xml_retorno = Column(LargeBinary)
    xml_sha256 = Column(String(64))
    codigos_erro = Column(String(80))
    criado_em = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
