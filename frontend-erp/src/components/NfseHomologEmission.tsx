import { useEffect, useRef, useState } from 'react'
import { nfseEmission, downloadNfseXml, downloadNfsePdf, type NfseEmissionStatus, type NfseLocalDps } from '../services/fiscalNfse'

const messages: Record<NfseEmissionStatus['status'], string> = {
  PREPARADA_LOCAL: 'DPS reservada. Confira os dados antes de emitir.',
  ASSINADA_LOCAL: 'DPS assinada localmente. Nenhuma tentativa de envio registrada.',
  ENVIO_INICIADO: 'Tentativa registrada. Consulte o retorno; não reenvie.',
  CONSULTA_NECESSARIA: 'Resultado inconclusivo. Consulte o retorno; não reenvie.',
  REJEICAO_INFORMADA: 'Rejeição informada pela API. Nenhum reenvio permitido.',
  RETORNO_COMPATIVEL: 'XML de retorno recebido e DPS correlacionada.',
  ROTA_PENDENTE: 'Rota de transmissão não confirmada. Nenhuma DPS enviada.',
  CONSULTA_PREVIA_PENDENTE: 'Consulta prévia inconclusiva ou possível documento existente. Nenhuma DPS enviada.',
}

type Props = { record: NfseLocalDps; enabled?: boolean; initialStatus?: NfseEmissionStatus | null;
  parentBusy?: boolean; sendUncertain?: boolean }

export function NfseHomologEmission({ record, enabled = false, initialStatus = null,
  parentBusy = false, sendUncertain = false }: Props) {
  const [status, setStatus] = useState<NfseEmissionStatus | null>(initialStatus)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(!initialStatus)
  const [uncertain, setUncertain] = useState(sendUncertain)
  const locked = useRef(false)
  const production = record.ambiente === 'PRODUCAO'
  useEffect(() => {
    let active = true
    if (initialStatus) { setStatus(initialStatus); setBusy(false); return }
    setStatus(null); setError(''); setBusy(true)
    nfseEmission(record).then(r => { if (active) setStatus(r) })
      .catch(e => { if (active) setError(e instanceof Error ? e.message : 'Consulta indisponível.') })
      .finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [record.empresa_id, record.pedido_id, record.serie, record.numero, record.ambiente, initialStatus])

  const canSend = enabled && !uncertain && !sendUncertain && status?.tentativas_envio === 0 &&
    (status.status === 'PREPARADA_LOCAL' || status.status === 'ASSINADA_LOCAL' || status.status === 'ROTA_PENDENTE')


  const canDownload = status?.assinatura_retorno === 'VALIDADA' &&
    status.xml_retorno_preservado && !!status.numero_nfse


  async function baixarPdf(visualizar = false) {
    if (!status || !canDownload || locked.current || busy || parentBusy) return
    locked.current = true
    setBusy(true)
    setError('')
    try {
      await downloadNfsePdf(record, status, visualizar)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'DANFSe indisponivel.')
    } finally {
      locked.current = false
      setBusy(false)
    }
  }

  async function baixarXml() {
    if (!status || !canDownload || locked.current || busy || parentBusy) return
    locked.current = true
    setBusy(true)
    setError('')
    try {
      await downloadNfseXml(record, status)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Download indisponivel.')
    } finally {
      locked.current = false
      setBusy(false)
    }
  }

  async function run(action?: 'ENVIAR' | 'CONSULTAR') {
    if (locked.current || busy || parentBusy || (action === 'ENVIAR' && !canSend)) return
    if (action === 'ENVIAR' && !window.confirm(production
      ? 'Emitir esta NFS-e em PRODUÇÃO, com valor fiscal? A tentativa de envio será única.'
      : 'Emitir esta NFS-e exclusivamente em homologação, sem valor fiscal? A tentativa será única.')) return
    locked.current = true; setBusy(true); setError('')
    try { setStatus(await nfseEmission(record, action)) }
    catch (e) {
      if (action === 'ENVIAR') setUncertain(true)
      setError((e instanceof Error ? e.message : 'Resultado indisponível.') + ' Consulte a situação; não repita o envio.')
    } finally { locked.current = false; setBusy(false) }
  }

  return <div style={{ display: 'grid', gap: 8, marginTop: 12 }}>
    {production && !enabled && <strong role="status">Emissão em produção bloqueada</strong>}
    {busy ? <p role="status">Verificando…</p> : status && <p role="status">{messages[status.status]}</p>}
    {(uncertain || sendUncertain) && <p role="status">Resultado inconclusivo. Consulte o retorno; não reenvie.</p>}
    {status?.assinatura_retorno === 'VALIDADA' &&
      <strong role="status">NFS-e {production ? '' : 'de teste '}nº {status.numero_nfse} — assinatura oficial validada (ICP-Brasil e revogação).</strong>}
    {status?.status === 'RETORNO_COMPATIVEL' && status.assinatura_retorno !== 'VALIDADA' &&
      <p role="status">{status.assinatura_retorno === 'NAO_CONFIRMADA'
        ? 'Assinatura oficial não confirmada. Preserve o XML; não reenvie.'
        : 'Cadeia oficial ou revogação pendente de validação. Preserve o XML; não reenvie.'}</p>}

    {canDownload && <button
      type="button"
      className="fiscal-v1-add"
      disabled={busy || parentBusy}
      onClick={() => void baixarXml()}>
      Baixar XML
    </button>}

    {canDownload && <>
      <button type="button" className="fiscal-v1-add"
        disabled={busy || parentBusy}
        onClick={() => void baixarPdf()}>
        Baixar PDF
      </button>
      <button type="button" className="fiscal-v1-add"
        disabled={busy || parentBusy}
        onClick={() => void baixarPdf(true)}>
        Imprimir
      </button>
    </>}
    <details><summary>Detalhes do retorno</summary>
      {status?.codigo_http != null && <p>HTTP {status.codigo_http}</p>}
      {!!status?.codigos_erro.length && <p>Códigos: {status.codigos_erro.join(', ')}</p>}
      {!!status?.sondagens.length && <p>{status.sondagens.map(s => s.base + ': ' + (s.codigo_http ?? 'sem resposta')).join(' · ')}</p>}
      {status?.xml_retorno_preservado && <p>XML de retorno original preservado no ambiente {production ? 'de produção' : 'de homologação'}.</p>}
      {status?.validacao_retorno === 'XSD_INTEGRAL' && <p>Estrutura XML conferida no XSD oficial.</p>}
      {status?.validacao_retorno === 'XSD_CEP_EMITENTE_SEM_ZERO' && <p>CEP do emitente conferido em cópia normalizada de homologação. XML original preservado.</p>}
    </details>
    {error && <p role="alert" className="api-message error">{error}</p>}
    {canSend ? <button type="button" className="fiscal-v1-save" disabled={busy || parentBusy} onClick={() => void run('ENVIAR')}>Emitir</button>
      : (uncertain || sendUncertain || status?.tentativas_envio === 1 && (status.status !== 'RETORNO_COMPATIVEL' ||
          production && status.assinatura_retorno !== 'VALIDADA')) ?
        <button type="button" className="fiscal-v1-add" disabled={busy || parentBusy} onClick={() => void run('CONSULTAR')}>Consultar retorno</button>
        : (status?.status !== 'RETORNO_COMPATIVEL' || status?.assinatura_retorno !== 'VALIDADA') &&
        <button type="button" className="fiscal-v1-add" disabled={busy || parentBusy} onClick={() => void run()}>Consultar situação</button>}
  </div>
}
