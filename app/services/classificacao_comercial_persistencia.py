"""Persistencia opt-in de atuacoes comerciais, ainda NAO ligada a API.

Exige tabela previamente homologada. Nao cria schema, nao altera clientes,
nao altera comissoes/representantes e nao faz commit: transacao pertence a quem chama.
"""
from sqlalchemy import text
from app.services.classificacao_comercial import normalizar_atuacoes


def listar_atuacoes(db, empresa_id: int, cliente_id: int):
    """Retorna especialidades ativas do cliente estritamente dentro da empresa."""
    if empresa_id <= 0 or cliente_id <= 0:
        raise ValueError("Empresa e cliente devem ser positivos.")
    rows = db.execute(text("""
        SELECT atuacao, especialidade FROM cliente_atuacoes_comerciais
        WHERE empresa_id = :empresa_id AND cliente_id = :cliente_id AND ativo = TRUE
        ORDER BY atuacao, especialidade
    """), {"empresa_id": empresa_id, "cliente_id": cliente_id}).mappings()
    return [{"atuacao": r["atuacao"], "especialidade": r["especialidade"]} for r in rows]


def substituir_atuacoes(db, empresa_id: int, cliente_id: int, atuacoes):
    """Substitui o conjunto de atuacoes com atomicidade da transacao externa.

    Usa bloqueio pessimista no cliente para impedir gravacoes concorrentes.
    Nao executa commit: chamar em `with db.begin()` no futuro endpoint.
    A estrutura proposta impõe FK de (empresa_id, cliente_id) -> clientes.
    """
    if not isinstance(empresa_id, int) or empresa_id <= 0 or not isinstance(cliente_id, int) or cliente_id <= 0:
        raise ValueError("Empresa e cliente devem ser positivos.")
    normalizadas = normalizar_atuacoes(atuacoes)
    row = db.execute(text("""
        SELECT id FROM clientes
        WHERE id = :cliente_id AND empresa_id = :empresa_id
        FOR UPDATE
    """), {"cliente_id": cliente_id, "empresa_id": empresa_id}).first()
    if row is None:
        raise ValueError("Cliente inexistente nesta empresa.")
    # A aplicacao da lista ocorre no mesmo contexto transacional do caller.
    db.execute(text("""
        DELETE FROM cliente_atuacoes_comerciais
        WHERE empresa_id = :empresa_id AND cliente_id = :cliente_id
    """), {"empresa_id": empresa_id, "cliente_id": cliente_id})
    for item in normalizadas:
        db.execute(text("""
            INSERT INTO cliente_atuacoes_comerciais
                (empresa_id, cliente_id, atuacao, especialidade, ativo)
            VALUES (:empresa_id, :cliente_id, :atuacao, :especialidade, TRUE)
        """), {
            "empresa_id": empresa_id, "cliente_id": cliente_id,
            "atuacao": item.atuacao, "especialidade": item.especialidade
        })
    return len(normalizadas)
