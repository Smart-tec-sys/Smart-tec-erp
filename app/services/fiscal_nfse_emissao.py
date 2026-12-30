"""Transmissão controlada da DPS 1.02 no ambiente explicitamente selecionado.

A reserva é imutável. Uma única tentativa é gravada antes do POST real.
Consultas e retornos jamais autorizam um novo POST; produção é opt-in e bloqueada por padrão.
"""
from datetime import datetime, timezone
from hashlib import sha256
import os

from cryptography.hazmat.primitives import hashes
from sqlalchemy import inspect
from sqlalchemy.orm import defer

from app.models.fiscal_nfse_controle import DpsLocalDB
from app.models.fiscal_nfse_tentativa import TentativaNfseDB, ResultadoNfseDB
from app.models.pedido import PedidoDB
from app.schemas.fiscal_nfse import DpsLocalInput, DpsLocalProducaoInput, EmissaoNfseHomolog
from app.services import fiscal_cadastros, fiscal_nfse_conexao as conexao
from app.services import fiscal_nfse_controle as controle, fiscal_nfse_tentativas as t
from app.services import fiscal_nfse_transporte as transporte
from app.services import fiscal_nfse_ambiente as ambiente
from app.services.fiscal_nfse_assinatura import _validar_local, assinar_dps_local, verificar_assinada
from app.services.fiscal_nfse_dps import NS
from app.services.fiscal_nfse_retorno_lab import _descompactar
from app.services.fiscal_nfse_retorno_xml import conferir_retorno_nfse_xml
from app.services.fiscal_nfse_retorno_oficial import verificar_retorno_oficial

FLAG = "SMARTTEC_NFSE_HOMOLOGACAO_ENVIO"


def disponivel(db, tenant):
    return (os.getenv(ambiente.flag("ENVIO")) == "1"
            and (ambiente.atual() != "PRODUCAO" or os.getenv(ambiente.flag("CONTRATO_CONFIRMADO")) == "1")
            and conexao.consulta_dps_disponivel(db, tenant)
            and controle.disponivel(db)
            and {TentativaNfseDB.__tablename__, ResultadoNfseDB.__tablename__}.issubset(
                inspect(db.connection()).get_table_names()))


def _exigir(db, tenant, *, enviar=False, remoto=False):
    conexao.autorizar(db, tenant)
    if enviar:
        habilitado = disponivel(db, tenant)
    else:
        habilitado = (controle.disponivel(db)
            and {TentativaNfseDB.__tablename__, ResultadoNfseDB.__tablename__}.issubset(
                inspect(db.connection()).get_table_names())
            and (not remoto or conexao.consulta_dps_disponivel(db, tenant)))
    if not habilitado:
        raise ValueError("Envio ou consulta NFS-e não habilitado no ambiente ativo.")


def _revisao_reservada(row):
    _, inf = _validar_local(row)
    def ler(caminho):
        return inf.findtext("/".join("{" + NS + "}" + parte for parte in caminho.split("/")))
    schema = DpsLocalProducaoInput if row.ambiente == "PRODUCAO" else DpsLocalInput
    confirmacao = (dict(confirmacao_reserva_producao=True, ambiente="PRODUCAO") if row.ambiente == "PRODUCAO"
                   else dict(confirmacao_reserva_homologacao=True))
    return schema.model_validate(dict(
        revisao=dict(referencia_preparacao=row.referencia_preparacao,
                     competencia=ler("dCompet"), municipio_prestacao=ler("serv/locPrest/cLocPrestacao"),
                     codigo_tributacao_nacional=ler("serv/cServ/cTribNac"),
                     codigo_tributacao_municipal=ler("serv/cServ/cTribMun"),
                     codigo_nbs=ler("serv/cServ/cNBS"), discriminacao=ler("serv/cServ/xDescServ"),
                     retencao_iss="NAO_RETIDO", confirmacao_mesma_classificacao=True),
        percentual_total_tributos_sn=ler("valores/trib/totTrib/pTotTribSN"),
        confirmacao_cenario=True, **confirmacao))


def _resumo(db, filtro, *, sondagens=None, estado=None):
    row = db.query(DpsLocalDB).options(defer(DpsLocalDB.xml)).filter_by(**filtro).one_or_none()
    if row is None:
        raise LookupError("DPS local não encontrada na empresa ativa.")
    tentativa = db.query(TentativaNfseDB).options(defer(TentativaNfseDB.xml_assinado)).filter_by(**filtro).one_or_none()
    resultado = db.query(ResultadoNfseDB).options(defer(ResultadoNfseDB.xml_retorno)).filter_by(**filtro).one_or_none()
    perfil = assinatura = numero_nfse = None
    if tentativa is not None and tentativa.status == t.COMPATIVEL:
        if (resultado is None or not resultado.xml_retorno or not resultado.chave_acesso
                or sha256(bytes(resultado.xml_retorno)).hexdigest() != resultado.xml_sha256
                or sha256(bytes(row.xml)).hexdigest() != row.xml_sha256):
            raise ValueError("Integridade do retorno armazenado inválida.")
        perfil = conferir_retorno_nfse_xml(
            bytes(resultado.xml_retorno), dps_original=bytes(row.xml),
            chave_acesso=resultado.chave_acesso, id_dps=row.identificador, ambiente=row.ambiente)
        if perfil is None:
            raise ValueError("Integridade do retorno armazenado inválida.")
        assinatura, numero_nfse = verificar_retorno_oficial(
            bytes(resultado.xml_retorno), dps_original=bytes(row.xml),
            chave_acesso=resultado.chave_acesso, id_dps=row.identificador, ambiente=row.ambiente,
            **({"origem_confirmada": tentativa.retorno_sha256 == resultado.xml_sha256}
               if row.ambiente == "PRODUCAO" else {}))
    return EmissaoNfseHomolog(
        empresa_id=row.empresa_id, pedido_id=row.pedido_id, ambiente=row.ambiente, serie=row.serie, numero=str(row.numero),
        status=estado or (tentativa.status if tentativa is not None else "PREPARADA_LOCAL"),
        tentativas_envio=tentativa.tentativas_envio if tentativa is not None else 0,
        codigo_http=tentativa.codigo_http if tentativa is not None else None,
        codigos_erro=resultado.codigos_erro.split(",") if resultado is not None and resultado.codigos_erro else [],
        xml_retorno_preservado=perfil is not None, validacao_retorno=perfil,
        assinatura_retorno=assinatura, numero_nfse=numero_nfse,
        sondagens=sondagens or [])


def status(db, tenant, pedido_id):
    _exigir(db, tenant)
    return _resumo(db, t._filtro(tenant.empresa_id, pedido_id))


def _identidade(obj, ident, *, exigir_ambiente, ambiente_dps="HOMOLOGACAO"):
    if not isinstance(obj, dict):
        return False
    if exigir_ambiente or "tipoAmbiente" in obj:
        if type(obj.get("tipoAmbiente")) is not int or obj["tipoAmbiente"] != int(ambiente.tp_amb(ambiente_dps)):
            return False
    return all(obj[k] in (ident, ident[3:]) for k in ("idDps", "idDPS") if k in obj)


def _classificar(resposta, original, ident, *, consulta=False, chave_esperada=None, ambiente_dps="HOMOLOGACAO"):
    """Validação estrutural, não criptográfica. Nenhum dado bruto em erros."""
    codigo, obj = resposta.codigo_http, resposta.dados
    if not _identidade(obj, ident, exigir_ambiente=not consulta, ambiente_dps=ambiente_dps):
        return t.CONSULTA, None, None, []
    erros = transporte.codigos_fiscais(obj)
    chave = obj.get("chaveAcesso", chave_esperada)
    if codigo in (200, 201) and not erros and isinstance(chave, str) and transporte.CHAVE.fullmatch(chave):
        if chave_esperada is not None and chave != chave_esperada:
            return t.CONSULTA, None, None, []
        try:
            xml = _descompactar(obj.get("nfseXmlGZipB64"))
            if conferir_retorno_nfse_xml(xml, dps_original=original, chave_acesso=chave, id_dps=ident, ambiente=ambiente_dps):
                return t.COMPATIVEL, chave, xml, []
        except Exception:
            pass
    if not consulta and codigo in (400, 422) and erros and not chave and not obj.get("nfseXmlGZipB64"):
        return t.REJEICAO, None, None, erros
    return t.CONSULTA, None, None, erros


def _consultar(contexto, base, ident, original, *, ambiente_dps="HOMOLOGACAO"):
    resposta = transporte.consultar_dps(contexto, base, ident[3:])
    obj = resposta.dados
    if resposta.codigo_http == 200 and _identidade(obj, ident, exigir_ambiente=False, ambiente_dps=ambiente_dps):
        chave = obj.get("chaveAcesso")
        if isinstance(chave, str) and transporte.CHAVE.fullmatch(chave) and not transporte.codigos_fiscais(obj):
            resposta = transporte.consultar_nfse(contexto, base, chave)
            return resposta.codigo_http, _classificar(resposta, original, ident, consulta=True, chave_esperada=chave, ambiente_dps=ambiente_dps)
    return resposta.codigo_http, (t.CONSULTA, None, None, [])


def _salvar_resultado(db, filtro, codigo, classificacao, *, consulta_confirmada=False):
    estado, chave, xml, erros = classificacao
    try:
        tentativa = db.query(TentativaNfseDB).filter_by(**filtro).with_for_update().one()
        resultado = db.query(ResultadoNfseDB).filter_by(**filtro).with_for_update().one()
        if tentativa.tentativas_envio != 1:
            raise ValueError("Tentativa NFS-e inconsistente.")
        if tentativa.status != t.COMPATIVEL:
            # Uma consulta sem resultado não apaga uma rejeição fiscal conhecida.
            if not (tentativa.status == t.REJEICAO and estado == t.CONSULTA):
                tentativa.status = estado
                tentativa.codigo_http = codigo if type(codigo) is int and 100 <= codigo <= 599 else None
                resultado.codigos_erro = ",".join(erros) or None
                if estado == t.COMPATIVEL:
                    resultado.chave_acesso = chave
                    resultado.xml_retorno = xml
                    resultado.xml_sha256 = sha256(xml).hexdigest()
            tentativa.atualizado_em = datetime.now(timezone.utc)
        # Na produção, este hash (coluna existente, sem migração) registra
        # somente o XML confirmado por consulta ao mesmo serviço oficial.
        # Uma resposta POST correlacionada é preservada antes de consultar.
        if (filtro["ambiente"] == "PRODUCAO" and consulta_confirmada is True
                and estado == t.COMPATIVEL and tentativa.status == t.COMPATIVEL
                and resultado.chave_acesso == chave and resultado.xml_retorno
                and bytes(resultado.xml_retorno) == xml
                and resultado.xml_sha256 == sha256(xml).hexdigest()):
            tentativa.retorno_sha256 = resultado.xml_sha256
            tentativa.atualizado_em = datetime.now(timezone.utc)
        db.commit()
        return _resumo(db, filtro)
    except Exception:
        db.rollback()
        raise


def processar(db, tenant, pedido_id, dados):
    """Somente ENVIAR pode adquirir o direito ao POST; CONSULTAR é GET remoto."""
    try:
        _exigir(db, tenant)
        ambiente_dps = ambiente.atual()
        if ambiente_dps == "PRODUCAO" and (getattr(dados, "ambiente", None) != "PRODUCAO"
                or getattr(dados, "confirmacao_emissao_producao", False) is not True):
            raise ValueError("Confirme explicitamente a emissão ou consulta em produção.")
        if ambiente_dps == "HOMOLOGACAO" and getattr(dados, "ambiente", "HOMOLOGACAO") != "HOMOLOGACAO":
            raise ValueError("Ambiente da solicitação diferente do ambiente ativo.")
        empresa = fiscal_cadastros._empresa(db, tenant, bloquear=True)
        filtro = t._filtro(empresa.id, pedido_id)
        venda = db.query(PedidoDB).filter_by(id=pedido_id, empresa_id=empresa.id).with_for_update().one_or_none()
        row = db.query(DpsLocalDB).filter_by(**filtro).with_for_update().one_or_none()
        if venda is None or row is None:
            raise LookupError("DPS local não encontrada na empresa ativa.")
        if (row.serie, str(row.numero)) != (dados.serie, dados.numero):
            raise ValueError("DPS diferente do registro exibido. Reabra a venda.")
        if (row.cnpj, row.municipio) != controle._contexto(empresa):
            raise ValueError("Contexto da empresa diferente da reserva.")
        tentativa = db.query(TentativaNfseDB).filter_by(**filtro).with_for_update().one_or_none()
        resultado = db.query(ResultadoNfseDB).filter_by(**filtro).one_or_none()
        original = bytes(row.xml)
        ident = row.identificador
        if tentativa is not None and tentativa.tentativas_envio == 1:
            if resultado is None or resultado.base not in transporte.bases():
                raise ValueError("Tentativa anterior sem rota registrada. Não será reenviada.")
            t._verificar_registro(row, tentativa)
            if tentativa.status == t.COMPATIVEL:
                if (not resultado.xml_retorno or sha256(bytes(resultado.xml_retorno)).hexdigest() != resultado.xml_sha256
                        or not conferir_retorno_nfse_xml(bytes(resultado.xml_retorno), dps_original=original,
                                                       chave_acesso=resultado.chave_acesso, id_dps=ident, ambiente=row.ambiente)):
                    raise ValueError("Integridade do retorno armazenado inválida.")
                # Retorno POST preservado mas ainda não confirmado por GET:
                # permitir exclusivamente conciliação, nunca outro POST.
                if not (ambiente_dps == "PRODUCAO" and dados.acao == "CONSULTAR"
                        and tentativa.retorno_sha256 != resultado.xml_sha256):
                    resumo = _resumo(db, filtro)
                    db.rollback()
                    return resumo
            base = resultado.base
            if dados.acao != "CONSULTAR":
                resumo = _resumo(db, filtro)
                db.rollback()
                return resumo
            _exigir(db, tenant, remoto=True)
            _, cnpj, _, contexto = conexao._preparar_contexto(db, tenant)
            if cnpj != row.cnpj:
                raise ValueError("Certificado de empresa diferente da reserva.")
            db.rollback()
            enviar = False
        else:
            if dados.acao != "ENVIAR":
                resumo = _resumo(db, filtro)
                db.rollback()
                return resumo
            _exigir(db, tenant, enviar=True)
            if resultado is not None:
                raise ValueError("Registro de envio anterior incompatível. Nenhum POST permitido.")
            t._verificar_revisao(db, tenant, row, _revisao_reservada(row))
            with conexao._a1_validado(db, tenant) as (_, cnpj, pfx, senha, _, cert):
                if cnpj != row.cnpj:
                    raise ValueError("Certificado de empresa diferente da reserva.")
                contexto = conexao._contexto_tls(pfx, senha)
                if tentativa is None:
                    xml, fingerprint = assinar_dps_local(row, pfx, senha.decode("utf-8"))
                    verificar_assinada(row, xml, fingerprint)
                else:
                    xml = t._verificar_registro(row, tentativa)
                    fingerprint = tentativa.certificado_sha256
                if cert.fingerprint(hashes.SHA256()).hex() != fingerprint:
                    raise ValueError("A1 atual não corresponde à assinatura da DPS.")
            # Produção usa exclusivamente a rota fixada pelo contrato. Nunca
            # sonda POST, tenta rotas candidatas nem faz fallback de ambiente.
            sondagens = []
            base = None
            if ambiente_dps == "PRODUCAO":
                bases = transporte.bases()
                if bases != ("/v2",):
                    raise ValueError("Contrato de produção incompatível. Nenhum envio permitido.")
                base = bases[0]
            else:
                for candidata in transporte.bases():
                    sonda = transporte.sondar_emissao(contexto, candidata)
                    sondagens.append(dict(base=candidata, codigo_http=sonda.codigo_http))
                    if transporte.rota_reconhecida(sonda):
                        base = candidata
                        break
            if base is None:
                resumo = _resumo(db, filtro, sondagens=sondagens, estado="ROTA_PENDENTE")
                db.rollback()
                return resumo
            # 404 não prova número livre. Impede envio caso haja evidência
            # de documento anterior ou a consulta esteja indisponível.
            anterior = transporte.consultar_dps(contexto, base, ident[3:])
            if ambiente_dps == "PRODUCAO":
                sem_nfse, _, _ = transporte.verificar_ausencia_dps_producao(
                    contexto, base, ident[3:], resposta=anterior)
            else:
                sem_nfse = (anterior.codigo_http == 404 and not
                            (isinstance(anterior.dados, dict) and anterior.dados.get("chaveAcesso")))
            if not sem_nfse:
                resumo = _resumo(db, filtro, sondagens=sondagens, estado="CONSULTA_PREVIA_PENDENTE")
                db.rollback()
                return resumo
            if tentativa is None:
                db.add(TentativaNfseDB(**filtro, usuario_id=tenant.user_id,
                    xml_original_sha256=row.xml_sha256, xml_assinado_sha256=sha256(xml).hexdigest(),
                    certificado_sha256=fingerprint, xml_assinado=xml, status=t.ASSINADA, tentativas_envio=0))
                db.flush()
            db.add(ResultadoNfseDB(**filtro, base=base))
            db.flush()
            adquirida = db.query(TentativaNfseDB).filter_by(**filtro, status=t.ASSINADA, tentativas_envio=0).update({
                "status": t.INICIADA, "tentativas_envio": 1, "atualizado_em": datetime.now(timezone.utc)},
                synchronize_session=False)
            if adquirida != 1:
                raise ValueError("Tentativa já adquirida. Consulte a situação.")
            # Nunca chamar o POST antes deste commit; inclusive em falha de processo.
            db.commit()
            enviar = True
    except Exception:
        db.rollback()
        raise
    codigo = None
    try:
        if enviar:
            resposta = transporte.enviar_dps(contexto, base, xml)
            codigo = resposta.codigo_http
            classificacao = _classificar(resposta, original, ident, ambiente_dps=ambiente_dps)
        else:
            codigo, classificacao = _consultar(contexto, base, ident, original, ambiente_dps=ambiente_dps)
    except Exception:
        classificacao = (t.CONSULTA, None, None, [])
    if ambiente_dps == "PRODUCAO" and enviar and classificacao[0] == t.COMPATIVEL:
        # Primeiro preserva o XML original e a tentativa única. Depois
        # consulta DPS e NFS-e por mTLS, sem nova transmissão.
        resumo = _salvar_resultado(db, filtro, codigo, classificacao)
        try:
            codigo_get, confirmacao = _consultar(contexto, base, ident, original, ambiente_dps=ambiente_dps)
        except Exception:
            return resumo
        return _salvar_resultado(db, filtro, codigo_get, confirmacao, consulta_confirmada=True)
    return _salvar_resultado(db, filtro, codigo, classificacao,
                             consulta_confirmada=not enviar)
