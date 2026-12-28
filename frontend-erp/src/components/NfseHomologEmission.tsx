import { useEffect, useRef, useState } from 'react'
import { nfseHomologEmission, type NfseEmissionStatus, type NfseLocalDps } from '../services/fiscalNfse'

const messages: Record<NfseEmissionStatus['status'], string> = {
  PREPARADA_LOCAL: 'DPS reservada. Pronta para conferência e tentativa em homologação.',
  ASSINADA_LOCAL: 'DPS assinada localmente. Nenhuma tentativa de envio registrada.',
  ENVIO_INICIADO: 'Tentativa registrada. Consulte o retorno; não reenvie.',
  CONSULTA_NECESSARIA: 'Resultado inconclusivo. Consulte o retorno; não reenvie.',
  REJEICAO_INFORMADA: 'Rejeição informada pela API de teste. Nenhum reenvio permitido.',
  RETORNO_COMPATIVEL: 'XML de retorno recebido e DPS correlacionada.',
  ROTA_PENDENTE: 'Rota de transmissão não confirmada. Nenhuma DPS enviada.',
  CONSULTA_PREVIA_PENDENTE: 'Consulta prévia inconclusiva ou possível documento existente. Nenhuma DPS enviada.',
}

export function NfseHomologEmission({ record }: { record: NfseLocalDps }) {
  const [status, setStatus] = useState<NfseEmissionStatus | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  const locked = useRef(false)
  const recordRef = useRef(record)
  recordRef.current = record
  useEffect(() => {
    let active = true
    setStatus(null); setError(''); setBusy(true)
    nfseHomologEmission(recordRef.current).then(r => { if (active) setStatus(r) })
      .catch(e => { if (active) setError(e instanceof Error ? e.message : 'Consulta indisponível.') })
      .finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [record.empresa_id, record.pedido_id, record.serie, record.numero])

  async function run(action?: 'ENVIAR' | 'CONSULTAR') {
    if (locked.current) return
    if (action === 'ENVIAR' && !window.confirm(
      'Enviar esta DPS exclusivamente ao ambiente de homologação, sem valor fiscal? A tentativa será única.')) return
    locked.current = true; setBusy(true); setError('')
    try { setStatus(await nfseHomologEmission(record, action)) }
    catch (e) {
      setStatus(null)
      setError(e instanceof Error ? e.message : 'Resultado indisponível. Consulte a situação.')
    } finally { locked.current = false; setBusy(false) }
  }

  const podeEnviar = status?.tentativas_envio === 0 &&
    (status.status === 'PREPARADA_LOCAL' || status.status === 'ASSINADA_LOCAL' || status.status === 'ROTA_PENDENTE')
  return <div style={{ display: 'grid', gap: 8, marginTop: 12 }}>
    <strong>Emissão de teste · sem valor fiscal</strong>
    {busy ? <p role="status">Verificando…</p> : status && <p role="status">{messages[status.status]}</p>}
    {status?.assinatura_retorno === 'VALIDADA' &&
      <strong role="status">NFS-e de teste nº {status.numero_nfse} — assinatura oficial validada (ICP-Brasil e revogação).</strong>}
    {status?.status === 'RETORNO_COMPATIVEL' && status.assinatura_retorno !== 'VALIDADA' &&
      <p role="status">{status.assinatura_retorno === 'NAO_CONFIRMADA'
        ? 'Assinatura oficial não confirmada. Preserve o XML; não reenvie.'
        : 'Cadeia oficial ou revogação pendente de validação. Preserve o XML; não reenvie.'}</p>}
    {status?.codigo_http != null && <small>HTTP {status.codigo_http}</small>}
    {!!status?.codigos_erro.length && <small>Códigos: {status.codigos_erro.join(', ')}</small>}
    {!!status?.sondagens.length && <small>{status.sondagens.map(s => s.base + ': ' + (s.codigo_http ?? 'sem resposta')).join(' · ')}</small>}
    {status?.xml_retorno_preservado && <small>XML de retorno original preservado na homologação.</small>}
    {status?.validacao_retorno === 'XSD_INTEGRAL' && <small>Estrutura XML conferida no XSD oficial.</small>}
    {status?.validacao_retorno === 'XSD_CEP_EMITENTE_SEM_ZERO' &&
      <small>O retorno oficial contém CEP do emitente sem o zero inicial. XSD conferido em cópia normalizada; XML original assinado preservado sem alterações.</small>}
    {error && <p role="alert" className="api-message error">{error}</p>}
    {podeEnviar ? <button type="button" className="fiscal-v1-save" disabled={busy} onClick={() => void run('ENVIAR')}>Enviar NFS-e de teste</button>
      : status?.tentativas_envio === 1 && status.status !== 'RETORNO_COMPATIVEL' ?
        <button type="button" className="fiscal-v1-add" disabled={busy} onClick={() => void run('CONSULTAR')}>Consultar retorno em homologação</button>
        : (status?.status !== 'RETORNO_COMPATIVEL' || status?.assinatura_retorno !== 'VALIDADA') &&
        <button type="button" className="fiscal-v1-add" disabled={busy} onClick={() => void run()}>Consultar situação</button>}
  </div>
}
