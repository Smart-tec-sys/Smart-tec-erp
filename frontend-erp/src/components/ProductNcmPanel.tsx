import { useState } from 'react'
import {
  searchOfficialNcm, approveNcm,
  type OfficialNcm
} from '../services/fiscalInfrastructure'
import type { ApiProduct } from '../types/budget'

type Props = {
  product: ApiProduct
  companyId: string
  onApproved: (codigo: string) => void
  onBusy: (busy: boolean) => void
}

export function ProductNcmPanel({
  product, companyId, onApproved, onBusy
}: Props) {
  const [busca, setBusca] = useState('')
  const [resultados, setResultados] = useState<OfficialNcm[]>([])
  const [escolhido, setEscolhido] = useState<OfficialNcm | null>(null)
  const [composicao, setComposicao] = useState('')
  const [finalidade, setFinalidade] = useState('')
  const [tipo, setTipo] = useState('')
  const [funcionamento, setFuncionamento] = useState('')
  const [justificativa, setJustificativa] = useState('')
  const [confirmado, setConfirmado] = useState(false)
  const [busy, setBusy] = useState(false)
  const [mensagem, setMensagem] = useState('')
  const [erro, setErro] = useState('')

  const pesquisar = async () => {
    if (busca.trim().length < 2 || busy) return
    setBusy(true)
    onBusy(true)
    setErro('')
    setMensagem('')
    setEscolhido(null)
    setConfirmado(false)
    setResultados([])
    try {
      const dados = await searchOfficialNcm(busca.trim(), companyId)
      setResultados(dados)
      if (!dados.length) setMensagem('Nenhum NCM vigente encontrado.')
    } catch (e) {
      setErro(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
      onBusy(false)
    }
  }

  const podeAprovar = Boolean(
    escolhido?.vigente && confirmado && !busy &&
    composicao.trim().length >= 3 &&
    finalidade.trim().length >= 3 &&
    tipo.trim().length >= 2 &&
    funcionamento.trim().length >= 3 &&
    justificativa.trim().length >= 10
  )

  const aprovar = async () => {
    if (!escolhido || !podeAprovar) return
    setBusy(true)
    onBusy(true)
    setErro('')
    setMensagem('')
    try {
      const resposta = await approveNcm(
        product.id,
        escolhido.versao_id,
        escolhido.codigo,
        {
          descricao: product.nome,
          composicao: composicao.trim(),
          finalidade: finalidade.trim(),
          tipo: tipo.trim(),
          funcionamento: funcionamento.trim(),
        },
        justificativa.trim(),
        companyId
      )
      onApproved(resposta.codigo)
      setMensagem('NCM aprovado e sincronizado: ' + resposta.codigo)
      setEscolhido(null)
      setConfirmado(false)
    } catch (e) {
      setErro(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
      onBusy(false)
    }
  }

  return (
    <div style={{ display: 'grid', gap: 12, marginTop: 20 }}>
      <h4>CLASSIFICAÇÃO OFICIAL NCM</h4>
      <p>Consulte a tabela oficial vigente. A existência do código não comprova sua aplicação ao produto.</p>

      <fieldset disabled={busy} style={{ border: 0, padding: 0, minWidth: 0 }}>
        <div className="modal-field">
          <label>Pesquisar NCM</label>
          <input
            value={busca}
            maxLength={200}
            placeholder="Código ou descri??o"
            onChange={e => {
              setBusca(e.target.value)
              setEscolhido(null)
              setConfirmado(false)
              setResultados([])
            }}
            onKeyDown={e => {
              if (e.key === 'Enter') {
                e.preventDefault()
                void pesquisar()
              }
            }}
          />
        </div>

        <button type="button" className="secondary-button"
          disabled={busca.trim().length < 2 || busy}
          onClick={() => void pesquisar()}>
          {busy ? 'Processando...' : 'Pesquisar tabela oficial'}
        </button>

        <div style={{ maxHeight: 240, overflow: 'auto', marginTop: 12 }}>
          {resultados.map(item => (
            <button type="button" className="secondary-button"
              key={item.codigo}
              aria-pressed={escolhido?.codigo === item.codigo}
              style={{ display: 'block', width: '100%', marginBottom: 6, textAlign: 'left', whiteSpace: 'normal' }}
              onClick={() => {
                setEscolhido(item)
                setConfirmado(false)
              }}>
              {item.codigo} — {item.descricao.replace(/<[^>]*>/g, '')}
            </button>
          ))}
        </div>

        {escolhido && (
          <div style={{ display: 'grid', gap: 12, marginTop: 12 }}>
            <strong>NCM selecionado: {escolhido.codigo}</strong>
            <div className="modal-field">
              <label>Composição comprovada</label>
              <input value={composicao} maxLength={1000}
                onChange={e => { setComposicao(e.target.value); setConfirmado(false) }} />
            </div>
            <div className="modal-field">
              <label>Finalidade</label>
              <input value={finalidade} maxLength={1000}
                onChange={e => { setFinalidade(e.target.value); setConfirmado(false) }} />
            </div>
            <div className="modal-field">
              <label>Tipo de produto</label>
              <input value={tipo} maxLength={200}
                onChange={e => { setTipo(e.target.value); setConfirmado(false) }} />
            </div>
            <div className="modal-field">
              <label>Funcionamento</label>
              <input value={funcionamento} maxLength={1000}
                onChange={e => { setFuncionamento(e.target.value); setConfirmado(false) }} />
            </div>
            <div className="modal-field">
              <label>Justificativa e fonte da classificação</label>
              <textarea value={justificativa} maxLength={2000}
                placeholder="Ficha técnica, documento do fabricante ou fundamento fiscal."
                onChange={e => { setJustificativa(e.target.value); setConfirmado(false) }} />
            </div>
            <label>
              <input type="checkbox" checked={confirmado}
                onChange={e => setConfirmado(e.target.checked)} />
              {' '}Confirmo que revisei as caracter?sticas e a classificação fiscal deste produto.
            </label>
            <button type="button" className="primary-button"
              disabled={!podeAprovar}
              onClick={() => void aprovar()}>
              Aprovar e salvar NCM
            </button>
          </div>
        )}
      </fieldset>
      {erro && <p className="api-message error" role="alert">{erro}</p>}
      {mensagem && <p role="status">{mensagem}</p>}
    </div>
  )
}
