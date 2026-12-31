import { commercialDisplayText } from '../utils/commercialDisplay'
import { GradesVariacoesPage } from './GradesVariacoesPage'
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { useAuthSession, useRefreshAuthSession } from '../components/AuthGate'
import { authEnabled, getApiAuthHeaders } from '../services/auth'
import { getCurrentCompany, updateCurrentCompany, type CurrentCompany, type CompanyPublicProfile } from '../services/api'
import { cnpjValido, consultarCnpj, normalizarCnpj, type DadosConsultaCnpj } from '../services/cadastroConsultas'
import { applyCompanyCnpj, changeCompanyField, companyLookupLabels, type CompanyLookupField } from '../services/companyCnpj'

const publicFields: Array<{ key: keyof CompanyPublicProfile; label: string; max: number; type?: string }> = [
  { key: 'logradouro', label: 'Logradouro', max: 255 }, { key: 'numero', label: 'Número', max: 30 },
  { key: 'complemento', label: 'Complemento', max: 150 }, { key: 'bairro', label: 'Bairro', max: 100 },
  { key: 'cidade', label: 'Cidade', max: 100 }, { key: 'estado', label: 'UF', max: 2 },
  { key: 'cep', label: 'CEP', max: 9 }, { key: 'cnae_principal', label: 'CNAE principal (7 dígitos)', max: 7 },
  { key: 'telefone_comercial', label: 'Telefone comercial', max: 30, type: 'tel' },
  { key: 'telefone_celular', label: 'Celular / WhatsApp', max: 30, type: 'tel' },
  { key: 'email', label: 'E-mail comercial', max: 255, type: 'email' }, { key: 'site', label: 'Site', max: 255 },
]

const API_URL = import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000'

export function SettingsPage() {
  const [showGrades, setShowGrades] = useState(false)
  const authSession = useAuthSession()
  const refreshAuthSession = useRefreshAuthSession()
  const fileInputRef = useRef<HTMLInputElement>(null)

  const [uploading, setUploading] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [profile, setProfile] = useState<CurrentCompany | null>(null)
  const [profileLoading, setProfileLoading] = useState(true)
  const [profileSaving, setProfileSaving] = useState(false)
  const [profileError, setProfileError] = useState('')
  const [profileMessage, setProfileMessage] = useState('')
  const activeCompanyId = authSession?.empresa.id
  const profileGeneration = useRef(0)
  const profileRef = useRef<CurrentCompany | null>(null)
  const consultaGeneration = useRef(0)
  const fieldRevisions = useRef<Partial<Record<CompanyLookupField, number>>>({})
  const [consulting, setConsulting] = useState(false)
  const [pendingCnpj, setPendingCnpj] = useState<{ document: string; snapshot: CurrentCompany; data: DadosConsultaCnpj; revisions: Partial<Record<CompanyLookupField, number>> } | null>(null)
  const originalCnpj = useRef('')
  const lastCnpj = useRef('')
  const documentEdited = useRef(false)

  function updateProfile(next: CurrentCompany) {
    profileRef.current = next
    setProfile(next)
  }

  useEffect(() => {
    const generation = ++profileGeneration.current
    let cancelled = false
    setProfileLoading(true)
    setProfile(null)
    profileRef.current = null
    consultaGeneration.current++
    setConsulting(false)
    setPendingCnpj(null)
    lastCnpj.current = ''
    documentEdited.current = false
    fieldRevisions.current = {}
    setProfileError('')
    setProfileMessage('')
    void getCurrentCompany().then(data => {
      if (!cancelled && generation === profileGeneration.current) {
        originalCnpj.current = normalizarCnpj(data.documento ?? '')
        updateProfile(data)
      }
    }).catch(err => {
      if (!cancelled) setProfileError(err instanceof Error ? err.message : String(err))
    }).finally(() => { if (!cancelled) setProfileLoading(false) })
    return () => { cancelled = true; profileGeneration.current++; consultaGeneration.current++ }
  }, [activeCompanyId])

  async function handleSaveCompany(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!profile || profileSaving) return
    const generation = profileGeneration.current
    consultaGeneration.current++
    setConsulting(false)
    setPendingCnpj(null)
    setProfileSaving(true)
    setProfileError('')
    setProfileMessage('')
    try {
      const headers = await getApiAuthHeaders()
      if (Number(headers['X-Empresa-ID']) !== profile.id) throw new Error('A empresa ativa mudou. Reabra as configurações.')
      const updated = await updateCurrentCompany({
        nome: profile.nome, nome_fantasia: profile.nome_fantasia, documento: profile.documento,
        perfil_publico: profile.perfil_publico,
      }, profile.id)
      if (generation !== profileGeneration.current) return
      updateProfile(updated)
      originalCnpj.current = normalizarCnpj(updated.documento ?? '')
      documentEdited.current = false
      setProfileMessage('Dados públicos da empresa salvos. Os próximos PDFs usarão estas informações.')
      if (authEnabled) await refreshAuthSession()
    } catch (err) {
      if (generation === profileGeneration.current) setProfileError(err instanceof Error ? err.message : String(err))
    } finally { setProfileSaving(false) }
  }

  function editCompany(field: CompanyLookupField, value: string) {
    if (!profileRef.current) return
    fieldRevisions.current[field] = (fieldRevisions.current[field] ?? 0) + 1
    updateProfile(changeCompanyField(profileRef.current, field, value))
  }

  function applyResult(snapshot: CurrentCompany, data: DadosConsultaCnpj, revisions: Partial<Record<CompanyLookupField, number>>) {
    const current = profileRef.current
    if (!current) return
    const changed: Partial<Record<CompanyLookupField, boolean>> = {}
    for (const field of Object.keys(companyLookupLabels) as CompanyLookupField[])
      changed[field] = (revisions[field] ?? 0) !== (fieldRevisions.current[field] ?? 0)
    const result = applyCompanyCnpj(snapshot, current, data, changed)
    updateProfile(result.profile)
    if (result.invalid.length) setProfileError(`Valores excedem o limite e não foram aplicados: ${result.invalid.map(field => companyLookupLabels[field]).join(', ')}.`)
  }

  async function handleCnpjLookup() {
    const snapshot = profileRef.current
    if (!snapshot || profileSaving) return
    const document = normalizarCnpj(snapshot.documento ?? '')
    if (!/^\d{14}$/.test(document) || !cnpjValido(document) || lastCnpj.current === document) return
    lastCnpj.current = document
    const requestId = ++consultaGeneration.current
    const generation = profileGeneration.current
    const revisions = { ...fieldRevisions.current }
    setConsulting(true)
    setPendingCnpj(null)
    setProfileError('')
    setProfileMessage('')
    try {
      const response = await consultarCnpj(document)
      const current = profileRef.current
      if (!current || generation !== profileGeneration.current || requestId !== consultaGeneration.current ||
          current.id !== snapshot.id || normalizarCnpj(current.documento ?? '') !== document) return
      if (originalCnpj.current !== document) {
        setPendingCnpj({ document, snapshot, data: response.dados, revisions })
        setProfileMessage('O CNPJ consultado difere do cadastro original. Os dados existentes foram preservados; confirme antes de substituí-los.')
      } else {
        applyResult(snapshot, response.dados, revisions)
        setProfileMessage(`Dados consultados em ${response.fonte}. Revise antes de salvar.${response.avisos?.length ? ` ${response.avisos.join(' ')}` : ''}`)
      }
    } catch (err) {
      if (generation === profileGeneration.current && requestId === consultaGeneration.current)
        setProfileError(`${err instanceof Error ? err.message : 'Consulta indisponível.'} O preenchimento manual continua disponível. Para tentar novamente, altere e informe o CNPJ outra vez.`)
    } finally {
      if (generation === profileGeneration.current && requestId === consultaGeneration.current) setConsulting(false)
    }
  }

  useEffect(() => {
    if (!documentEdited.current || profileSaving || !profile) return
    const document = normalizarCnpj(profile.documento ?? '')
    if (!/^\d{14}$/.test(document) || !cnpjValido(document)) return
    const timer = setTimeout(() => { void handleCnpjLookup() }, 500)
    return () => clearTimeout(timer)
  }, [profile?.documento, profile?.id, profileSaving])


  const company = authSession?.empresa
  const logoPath = company?.logo_url || null
  const logoUrl = logoPath
    ? logoPath.startsWith('http')
      ? logoPath
      : `${API_URL}${logoPath}`
    : null

  async function handleLogoSelected(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (!file) return

    setUploading(true)
    setMessage('')
    setError('')

    try {
      const headers = await getApiAuthHeaders()
      const formData = new FormData()
      formData.append('file', file)

      const response = await fetch(`${API_URL}/empresa/logo`, {
        method: 'POST',
        headers,
        body: formData,
      })

      const body = await response.json().catch(() => ({}))

      if (!response.ok) {
        throw new Error(
          body?.detail || `Não foi possível enviar a logo (${response.status}).`
        )
      }

      await refreshAuthSession()
      setMessage('Logo da empresa atualizada com sucesso.')
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Não foi possível atualizar a logo da empresa.'
      )
    } finally {
      setUploading(false)

      if (fileInputRef.current) {
        fileInputRef.current.value = ''
      }
    }
  }

  async function handleRemoveLogo() {
    setUploading(true)
    setMessage('')
    setError('')

    try {
      const headers = await getApiAuthHeaders()

      const response = await fetch(`${API_URL}/empresa/logo`, {
        method: 'DELETE',
        headers,
      })

      const body = await response.json().catch(() => ({}))

      if (!response.ok) {
        throw new Error(
          body?.detail || `Não foi possível remover a logo (${response.status}).`
        )
      }

      await refreshAuthSession()
      setMessage('Logo da empresa removida com sucesso.')
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Não foi possível remover a logo da empresa.'
      )
    } finally {
      setUploading(false)
    }
  }

  if (showGrades) return <GradesVariacoesPage onBack={() => setShowGrades(false)} />

  return (
    <section className="settings-page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">CONFIGURAÇÕES</p>
          <h1 className="commercial-title">Configurações</h1>
          <p className="heading-subtitle">
            Gerencie os dados e a identidade visual da empresa.
          </p>
        </div>
      </div>

      {authEnabled && (authSession?.empresa.papel === 'OWNER' || authSession?.empresa.papel === 'ADMIN') && <div className="settings-card">
        <div className="settings-card-header"><div><h2 className="commercial-title">Visita Técnica</h2><p>Gerencie as autorizações de consulta comercial.</p></div></div>
        <a className="profile-secondary-button" href="?integracao_visita=gerenciar">Gerenciar conexão</a>
      </div>}
      <div className="settings-card">
        <div className="settings-card-header"><div><h2 className="commercial-title">Opções auxiliares</h2><p>Cadastros gerais reutilizáveis do ERP.</p></div></div>
        <button type="button" className="profile-secondary-button" onClick={() => setShowGrades(true)}>Grades/Variações</button>
      </div>
      <div className="settings-card">
        <div className="settings-card-header">
          <div>
            <h2 className="commercial-title">Dados da empresa</h2>
            <p>Informações exibidas no ambiente da empresa.</p>
          </div>
        </div>

        {profileLoading ? <p role="status">Carregando dados da empresa...</p> : profile && (
          <form onSubmit={handleSaveCompany}>
            <p>Preencha somente os dados públicos que devem aparecer no cabeçalho dos orçamentos.</p>
            <div className="settings-company-grid">
              <label className="field"><span>Razão social</span><input className={commercialDisplayText(profile.nome) === profile.nome.toLocaleUpperCase('pt-BR') ? 'commercial-name' : undefined} required maxLength={255} value={profile.nome}
                disabled={profileSaving} onChange={event => editCompany('nome', event.target.value)} /></label>
              <label className="field"><span>Nome fantasia</span><input className={commercialDisplayText(profile.nome_fantasia ?? '') === (profile.nome_fantasia ?? '').toLocaleUpperCase('pt-BR') ? 'commercial-name' : undefined} maxLength={255} value={profile.nome_fantasia ?? ''}
                disabled={profileSaving} onChange={event => editCompany('nome_fantasia', event.target.value)} /></label>
              <label className="field"><span>CPF / CNPJ</span><input maxLength={50} value={profile.documento ?? ''}
                disabled={profileSaving} onChange={event => {
                  if (normalizarCnpj(profile.documento ?? '') !== normalizarCnpj(event.target.value)) {
                    consultaGeneration.current++; setConsulting(false); setPendingCnpj(null); setProfileMessage(''); setProfileError('')
                    lastCnpj.current = ''
                  }
                  documentEdited.current = true
                  updateProfile({ ...profile, documento: event.target.value })
                }} /></label>
              {publicFields.map(field => <label className="field" key={field.key}>
                <span>{field.label}</span><input className={['logradouro', 'numero', 'complemento', 'bairro', 'cidade', 'estado'].includes(field.key) && commercialDisplayText(profile.perfil_publico[field.key] ?? '') === (profile.perfil_publico[field.key] ?? '').toLocaleUpperCase('pt-BR') ? 'commercial-address' : undefined} type={field.type ?? 'text'} maxLength={field.max}
                  disabled={profileSaving} value={profile.perfil_publico[field.key] ?? ''}
                  onChange={event => {
                    if (field.key in companyLookupLabels) editCompany(field.key as CompanyLookupField, event.target.value)
                    else updateProfile({ ...profile, perfil_publico: { ...profile.perfil_publico, [field.key]: event.target.value } })
                  }} />
              </label>)}
            </div>
            {consulting && <p role="status">Consultando CNPJ...</p>}
            {pendingCnpj && <div className="revenda-suggestions" aria-label="Confirmar alteração de CNPJ">
              <p>Aplicar os dados consultados para o CNPJ {pendingCnpj.document}? Os campos alterados durante a consulta serão preservados.</p>
              <button type="button" className="cad-secondary" disabled={profileSaving} onClick={() => {
                applyResult(pendingCnpj.snapshot, pendingCnpj.data, pendingCnpj.revisions)
                setPendingCnpj(null)
                setProfileMessage('Dados consultados aplicados. Revise antes de salvar.')
              }}>Aplicar dados do CNPJ</button>
              <button type="button" className="cad-secondary" onClick={() => setPendingCnpj(null)}>Manter dados atuais</button>
            </div>}
            {profileMessage && <div className="settings-message" role="status">{profileMessage}</div>}
            <button type="submit" className="profile-secondary-button" disabled={profileSaving}>
              {profileSaving ? 'Salvando...' : 'Salvar dados da empresa'}
            </button>
          </form>
        )}
        {profileError && <div className="settings-error" role="alert">{profileError}</div>}

        <div className="settings-logo-section">
          {message && (
            <div className="settings-message" role="status">
              {message}
            </div>
          )}

          {error && (
            <div className="settings-error" role="alert">
              {error}
            </div>
          )}

          <div className="settings-logo-row">
            <div className="settings-logo-preview">
              {logoUrl ? (
                <img src={logoUrl} alt="Logo da empresa" />
              ) : (
                <span>ST</span>
              )}
            </div>

            <div className="settings-logo-copy">
              <strong>Logo da empresa</strong>
              <p>JPG, PNG ou WEBP de até 5 MB.</p>
            </div>

            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png,image/webp"
              onChange={handleLogoSelected}
              hidden
            />

            <div className="settings-logo-actions">
              <button
                type="button"
                className="profile-secondary-button"
                disabled={uploading}
                onClick={() => fileInputRef.current?.click()}
              >
                {uploading
                  ? 'Enviando...'
                  : logoUrl
                    ? 'Alterar logo'
                    : 'Selecionar logo'}
              </button>

              {logoUrl && (
                <button
                  type="button"
                  className="profile-danger-button"
                  disabled={uploading}
                  onClick={handleRemoveLogo}
                >
                  Remover logo
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}
