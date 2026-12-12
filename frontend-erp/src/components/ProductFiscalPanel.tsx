import { ProductNcmPanel } from './ProductNcmPanel'
import { useEffect, useRef, useState } from 'react'
import { useAuthSession } from './AuthGate'
import {
    getFiscalProduto,
    patchFiscalProduto,
    type FiscalProdutoDados
} from '../services/fiscal'
import type { ApiProduct } from '../types/budget'

const campos: {
    id: keyof FiscalProdutoDados
    label: string
    max: number
}[] = [
    { id: 'cest', label: 'CEST', max: 7 },
    { id: 'origem_mercadoria', label: 'Origem (0 a 8)', max: 1 },
    { id: 'cfop_padrao_saida', label: 'CFOP de saida', max: 4 },
    { id: 'cst_icms', label: 'CST ICMS', max: 2 },
    { id: 'csosn', label: 'CSOSN', max: 3 },
    { id: 'cst_pis', label: 'CST PIS', max: 2 },
    { id: 'cst_cofins', label: 'CST COFINS', max: 2 },
    { id: 'cst_ibs_cbs', label: 'CST IBS/CBS', max: 3 },
    { id: 'cclass_trib_ibs_cbs', label: 'cClassTrib IBS/CBS', max: 6 },
]

export function ProductFiscalPanel({
    product, companyId, onBusy, onSaved
}: {
    product: ApiProduct
    companyId: number
    onBusy: (busy: boolean) => void
    onSaved: (dados: FiscalProdutoDados) => void
}) {
    const session = useAuthSession()
    const canEdit = session?.empresa.id === companyId &&
        ['OWNER', 'ADMIN'].includes(session?.empresa.papel ?? '')

    const [open, setOpen] = useState(false)
    const [ncmBusy, setNcmBusy] = useState(false)
    const [dados, setDados] = useState<FiscalProdutoDados | null>(null)
    const [original, setOriginal] = useState<FiscalProdutoDados | null>(null)
    const [loading, setLoading] = useState(false)
    const [saving, setSaving] = useState(false)
    const [error, setError] = useState('')
    const [message, setMessage] = useState('')
    const [reload, setReload] = useState(0)
    const inFlight = useRef(false)

    useEffect(() => {
        if (!open) return
        let active = true
        setLoading(true)
        setError('')
        setDados(null)
        setOriginal(null)

        getFiscalProduto(product.id, companyId)
            .then(result => {
                if (!active) return
                setDados(result.dados)
                setOriginal(result.dados)
            })
            .catch(e => {
                if (active) setError(String(e.message || e))
            })
            .finally(() => {
                if (active) setLoading(false)
            })

        return () => { active = false }
    }, [open, product.id, companyId, reload])

    const save = async () => {
        if (!dados || !original || !canEdit || ncmBusy || inFlight.current) return

        const payload: Partial<FiscalProdutoDados> = {}

        for (const field of campos) {
            if (dados[field.id] !== original[field.id]) {
                payload[field.id] = dados[field.id]
            }
        }

        if (!Object.keys(payload).length) {
            setMessage('Nenhuma alteracao fiscal pendente.')
            return
        }

        inFlight.current = true
        setSaving(true)
        onBusy(true)
        setError('')
        setMessage('')

        try {
            const result = await patchFiscalProduto(
                product.id, payload, companyId
            )
            setDados(result.dados)
            setOriginal(result.dados)
            onSaved(result.dados)
            setMessage('Dados fiscais salvos com sucesso.')
        } catch (e) {
            setError(e instanceof Error ? e.message : String(e))
        } finally {
            inFlight.current = false
            setSaving(false)
            onBusy(false)
        }
    }

    return <section style={{ marginTop: 20 }}>
        <button type="button"
            className="secondary-button"
            disabled={saving || ncmBusy}
            aria-expanded={open}
            onClick={() => setOpen(v => !v)}>
            {open ? 'Ocultar dados fiscais' : 'Dados fiscais'}
        </button>

        {open && <div style={{ display: 'grid', gap: 12, marginTop: 12 }}>
            {loading && <p role="status">Carregando dados fiscais...</p>}
            {error && <p role="alert">{error}</p>}
            {message && <p role="status">{message}</p>}

            {!loading && !dados && <button type="button"
                className="secondary-button"
                onClick={() => setReload(v => v + 1)}>
                Tentar novamente
            </button>}

            {dados && <>
                <label className="modal-field">
                    NCM
                    <input readOnly value={dados.ncm ?? ''} />
                </label>
                {canEdit && !saving && <details>
                    <summary>Consultar tabela oficial NCM</summary>
                    <ProductNcmPanel
                        key={`${companyId}:${product.id}`}
                        product={product}
                        companyId={String(companyId)}
                        onBusy={busy => {
                            setNcmBusy(busy)
                            onBusy(busy)
                        }}
                        onApproved={codigo => {
                            setDados(v => v ? {...v, ncm: codigo} : v)
                            setOriginal(v => v ? {...v, ncm: codigo} : v)
                            onSaved({...dados, ncm: codigo})
                            setMessage('NCM aprovado e salvo.')
                        }}
                    />
                </details>}

                <div style={{
                    display: 'grid',
                    gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
                    gap: 12
                }}>
                    {campos.map(field => <label
                        className="modal-field" key={field.id}>
                        {field.label}
                        <input
                            inputMode="numeric"
                            maxLength={field.max}
                            disabled={!canEdit || saving || ncmBusy}
                            value={dados[field.id] ?? ''}
                            onChange={e => {
                                const value = e.target.value.replace(/\D/g, '')
                                setDados(v => v ? {
                                    ...v, [field.id]: value || null
                                } : v)
                                setMessage('')
                            }}
                        />
                    </label>)}
                </div>

                {canEdit && <button type="button"
                    className="primary-button"
                    disabled={saving || loading || ncmBusy}
                    onClick={() => void save()}>
                    {saving ? 'Salvando...' : 'Salvar dados fiscais'}
                </button>}
            </>}
        </div>}
    </section>
}