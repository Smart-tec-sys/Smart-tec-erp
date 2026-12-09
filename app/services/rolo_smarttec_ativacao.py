"""Ativação transacional da regra Rolô da empresa Smart-tec."""
import copy
from decimal import Decimal

from app.models.empresa import EmpresaDB
from app.models.equivalencia_tecnica import EmpresaEquivalenciaTecnicaDB
from app.models.produto import ProdutoDB
from app.schemas.rolo_receita import InsumoReceitaRolo


CODIGO_ADAPTADOR = "ST-ALPEX-1740-ACAO-02110900170"
COMANDOS_JETTA = {"BRANCO": 551, "BEGE": 2277, "CINZA": 2278, "MARROM": 2279, "PRETO": 560}


def ativar_regra_rolo_smarttec(db, empresa_id):
    if empresa_id != 1:
        raise ValueError("A ativação foi autorizada somente para a empresa 1.")
    empresa = db.query(EmpresaDB).filter_by(id=empresa_id, status="ATIVA").with_for_update().one()
    if "SMART-TEC" not in empresa.nome.upper():
        raise ValueError("Empresa de destino não corresponde à Smart-tec.")
    config = copy.deepcopy(empresa.configuracoes)
    if not isinstance(config, dict):
        raise ValueError("Configuração da empresa inválida.")
    referencia = config.get("receitas_rolo_v1", {}).get("84:manual:BRANCO")
    if not isinstance(referencia, dict):
        raise ValueError("Receita de referência dos tubos Ação não encontrada.")
    tubos = {}
    for bitola, produto_id in (("32mm", 4120), ("38mm", 2673)):
        especificacao = InsumoReceitaRolo.model_validate(referencia["tubos"][bitola])
        produto = db.query(ProdutoDB).filter_by(id=produto_id, empresa_id=empresa_id).one()
        if (
            especificacao.produto_id != produto.id
            or especificacao.codigo_interno != produto.codigo_interno
            or especificacao.base_preco != "TABELA_2"
            or especificacao.diametro_mm != int(bitola.removesuffix("mm"))
            or str(produto.situacao).casefold() != "ativo"
        ):
            raise ValueError(f"Tubo {bitola} não corresponde à referência da empresa.")
        tubos[bitola] = especificacao.model_dump(mode="json")
    tubo41 = db.query(ProdutoDB).filter_by(id=2724, empresa_id=empresa_id).one()
    custo41 = tubo41.custo_final or tubo41.valor_custo
    if (
        "41MM" not in tubo41.nome.upper() or str(tubo41.unidade_venda).upper() != "ML"
        or str(tubo41.situacao).casefold() != "ativo" or not custo41 or custo41 <= 0
    ):
        raise ValueError("Tubo 41 mm sem cadastro e custo válidos.")
    tubos["41mm"] = InsumoReceitaRolo.model_validate({
        "produto_id": tubo41.id, "codigo_interno": tubo41.codigo_interno,
        "unidade_tecnica": "ML", "preco_compra": custo41,
        "ipi_percentual": None, "unidades_por_compra": 1,
        "origem": "Custo cadastrado; Tabela 2 do tubo 41 mm pendente de conferência.",
        "base_preco": "CUSTO_CADASTRADO", "diametro_mm": 41,
    }).model_dump(mode="json")
    for cor, produto_id in COMANDOS_JETTA.items():
        produto = db.query(ProdutoDB).filter_by(id=produto_id, empresa_id=empresa_id).one()
        if (
            "JETTA" not in produto.nome.upper()
            or (produto.variacao_cor or produto.cor or "").strip().upper() != cor
            or str(produto.unidade_venda).upper() != "KIT"
            or str(produto.situacao).casefold() != "ativo"
        ):
            raise ValueError(f"Comando Jetta {cor} não corresponde ao cadastro esperado.")
    adaptadores = db.query(ProdutoDB).filter_by(empresa_id=empresa_id, codigo_interno=CODIGO_ADAPTADOR).all()
    if len(adaptadores) > 1:
        raise ValueError("Identidade interna do adaptador duplicada.")
    if adaptadores:
        adaptador = adaptadores[0]
        if adaptador.codigo_fornecedor != "02110900170" or "ALPEX 1740" not in adaptador.nome.upper():
            raise ValueError("Identidade do adaptador existente não corresponde ao ALPEX 1740.")
    else:
        custo = float(Decimal("3.34") * Decimal("1.0325"))
        adaptador = ProdutoDB(
            empresa_id=empresa_id, nome="ADAPTADOR ALPEX 1740",
            codigo_interno=CODIGO_ADAPTADOR, codigo_fornecedor="02110900170",
            nome_fornecedor="Ação Distribuidora", tipo_produto="Componente",
            grupo_produto="Componentes", grupo_tecnico="ADAPTADOR", familia_tecnica="ROLO",
            unidade="UN", unidade_venda="UN", unidade_compra="UN", unidade_controle="UN",
            situacao="Ativo", valor_custo=custo, custo_final=custo,
            observacoes="Tabela 2: R$ 3,34 por peça; IPI 3,25%.",
        )
        db.add(adaptador)
        db.flush()
    if str(adaptador.situacao).casefold() != "ativo" or str(adaptador.unidade_venda).upper() != "UN":
        raise ValueError("Adaptador ALPEX inativo ou com unidade incompatível.")
    regra = {
        "ativo": True, "tubos": tubos, "comandos_jetta": COMANDOS_JETTA,
        "adaptador_41mm": InsumoReceitaRolo.model_validate({
            "produto_id": adaptador.id, "codigo_interno": CODIGO_ADAPTADOR,
            "unidade_tecnica": "UN", "preco_compra": 3.34, "ipi_percentual": 3.25,
            "unidades_por_compra": 1, "origem": "Ação: Tabela 2 e IPI informados pela Smart-tec.",
            "base_preco": "TABELA_2",
        }).model_dump(mode="json"),
    }
    anterior = config.get("regras_rolo_manual_v2")
    if anterior is not None and anterior != regra:
        raise ValueError("Regra manual existente difere da ativação; revisão necessária.")
    config["regras_rolo_manual_v2"] = regra
    empresa.configuracoes = config
    alterados = []
    motores = db.query(EmpresaEquivalenciaTecnicaDB).filter_by(
        empresa_id=empresa_id, funcao_tecnica="MOTOR_PERSIANA", ativo=True,
    ).all()
    for motor in motores:
        dados = copy.deepcopy(motor.configuracoes_locais or {})
        perfis = dados.get("perfis_rolo")
        if not isinstance(perfis, list):
            continue
        faixa41 = [p for p in perfis if isinstance(p, dict) and p.get("perfil_tubo") == "SMARTTEC_ACAO_41MM"]
        faixa56 = [p for p in perfis if isinstance(p, dict) and p.get("perfil_tubo") == "SMARTTEC_ACAO_56MM"]
        if not faixa41 and not faixa56:
            continue
        if len(faixa41) != 1 or len(faixa56) != 1:
            raise ValueError("Perfis de motor Smart-tec incompletos ou duplicados.")
        if (faixa41[0].get("largura_max_m"), faixa56[0].get("largura_min_m")) not in ((2.6, 2.6), (2.9, 2.9)):
            raise ValueError("Faixas de motor divergentes; revisão técnica necessária.")
        faixa41[0]["largura_max_m"] = 2.9
        faixa56[0]["largura_min_m"] = 2.9
        motor.configuracoes_locais = dados
        alterados.append(motor.id)
    db.flush()
    return {"adaptador_id": adaptador.id, "motores_ajustados": alterados}
