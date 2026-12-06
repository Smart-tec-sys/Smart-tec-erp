from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

spec = spec_from_file_location(
    "auditoria_orcamentos",
    Path(__file__).resolve().parents[1] / "scripts" / "auditar_orcamentos_sincronizacao.py",
)
modulo = module_from_spec(spec)
spec.loader.exec_module(modulo)
comparar = modulo.comparar


def test_comparacao_nao_presume_equivalencia_de_numero_ou_id():
    local = [
        {"id": 1, "numero": "1001", "empresa_id": 1},
        {"id": 2, "numero": "1002", "empresa_id": 1},
    ]
    remoto = [
        {"id": 2, "numero": "1001", "empresa_id": 1},
        {"id": 3, "numero": "1003", "empresa_id": 1},
        {"id": 4, "numero": "1002", "empresa_id": 2},
    ]
    resultado = comparar(local, remoto)
    assert resultado["somente_local_por_numero"] == [local[1]]
    assert resultado["somente_remoto_por_numero"] == [remoto[1], remoto[2]]
    assert resultado["numeros_em_ambos_exigem_conferencia"] == [
        {"local": local[0], "remoto": remoto[0]},
    ]
    assert resultado["ids_em_ambos_exigem_conferencia"] == [
        {"local": local[1], "remoto": remoto[0]},
    ]
