"""Regras puras para atuacoes comerciais multiplas.

Modulo aditivo: nao altera a regra legada de parceiro/representante,
nao acessa o banco e nao deve ser usado como endpoint antes da migracao.
"""
from dataclasses import dataclass
from typing import Iterable

ATUACOES = frozenset({"CLIENTE", "REVENDA", "REPRESENTANTE"})
ESPECIALIDADES = frozenset({"COMERCIAL", "ENGENHEIRO", "DECORADOR", "ARQUITETO"})


@dataclass(frozen=True)
class AtuacaoComercial:
    atuacao: str
    especialidade: str | None = None


def normalizar_atuacoes(atuacoes: Iterable[dict]) -> tuple[AtuacaoComercial, ...]:
    """Valida e normaliza uma selecao; nao decide comissao nem preco.

    CLIENTE e REVENDA nao aceitam especialidade; REPRESENTANTE exige uma.
    Uma pessoa pode ter varias atuacoes e especialidades distintas.
    Nenhuma selecao pode ser vazia ou duplicada.
    """
    if isinstance(atuacoes, (str, bytes, dict)):
        raise ValueError("Atuacoes devem ser uma lista de objetos.")
    try:
        itens = list(atuacoes)
    except TypeError as exc:
        raise ValueError("Atuacoes devem ser uma lista de objetos.") from exc
    if not itens or len(itens) > 12:
        raise ValueError("Informe de 1 a 12 atuacoes comerciais.")

    resposta = []
    chaves = set()
    for item in itens:
        if not isinstance(item, dict):
            raise ValueError("Cada atuacao deve ser um objeto.")
        if set(item) - {"atuacao", "especialidade"}:
            raise ValueError("Campos desconhecidos na atuacao comercial.")
        categoria = item.get("atuacao")
        especialidade = item.get("especialidade")
        if not isinstance(categoria, str) or categoria.strip().upper() not in ATUACOES:
            raise ValueError("Atuacao comercial invalida.")
        categoria = categoria.strip().upper()
        if especialidade is not None:
            if not isinstance(especialidade, str):
                raise ValueError("Especialidade invalida.")
            especialidade = especialidade.strip().upper() or None
        if categoria == "REPRESENTANTE":
            if especialidade not in ESPECIALIDADES:
                raise ValueError("Informe uma especialidade valida para representante.")
        elif especialidade is not None:
            raise ValueError("Somente representante pode ter especialidade.")
        chave = (categoria, especialidade)
        if chave in chaves:
            raise ValueError("Atuacao comercial duplicada.")
        chaves.add(chave)
        resposta.append(AtuacaoComercial(*chave))
    return tuple(resposta)
