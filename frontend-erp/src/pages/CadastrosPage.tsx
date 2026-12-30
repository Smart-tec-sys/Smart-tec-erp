import { commercialDisplayText } from '../utils/commercialDisplay'
import { ClienteImportPanel } from '../components/ClienteImportPanel'
import { CadastroImportPanel } from '../components/CadastroImportPanel'
import { ColumnManager } from '../components/ColumnManager'
import { RevendaForm } from '../components/RevendaForm'
import { ClassificacaoComercialForm } from '../components/ClassificacaoComercialForm'
import { carregarClassificacoes, salvarClassificacoes } from '../services/classificacaoComercial'
import { RevendasPage } from './RevendasPage'
import { ServicosPage } from './ServicosPage'
import { useEffect, useMemo, useState } from 'react'
import { Eye, Pencil, Plus, Search, Trash2, X } from 'lucide-react'
import {
  createRepresentative,
  getRepresentativesCadastro,
  createClienteCadastro,
  createFornecedorCadastro,
  createFuncionarioCadastro,
  createTransportadoraCadastro,
  deleteClienteCadastro,
  deleteFornecedorCadastro,
  deleteFuncionarioCadastro,
  deleteTransportadoraCadastro,
  getClientesCadastro,
  getFornecedoresCadastro,
  getFuncionariosCadastro,
  getTransportadorasCadastro,
  updateClienteCadastro,
  updateFornecedorCadastro,
  updateFuncionarioCadastro,
  updateTransportadoraCadastro,
  type CadastroPayload,
  getCommercialPartners,
  getRepresentatives,
  type ApiCommercialPartner,
  type ApiRepresentative,
  type CadastroRecord,
} from '../services/api'
import {
  dadosRevendaDoCliente,
  reclassificarClienteComoRevenda,
  type Revenda,
} from '../services/revendas'
import './cadastrosPage.css'

export type CadastroEntity =
  | 'clientes'
  | 'revendas'
  | 'servicos'
  | 'representantes'
  | 'fornecedores'
  | 'transportadoras'
  | 'funcionarios'

type FieldType = 'text' | 'number' | 'textarea' | 'boolean' | 'select'

type FieldConfig = {
  key: string
  label: string
  type?: FieldType
  required?: boolean
  options?: string[]
  step?: string
}

type EntityConfig = {
  title: string
  singular: string
  fields: FieldConfig[]
  listColumns: string[]
  load: () => Promise<CadastroRecord[]>
  create: (payload: CadastroPayload) => Promise<CadastroRecord>
  update?: (id: number, payload: CadastroPayload) => Promise<CadastroRecord>
  remove?: (id: number) => Promise<unknown>
}

const situacaoField: FieldConfig = {
  key: 'situacao',
  label: 'Situação',
  type: 'select',
  options: ['Ativo', 'Inativo', 'Bloqueado'],
}

type CadastroGenericoEntity = Exclude<CadastroEntity, 'revendas' | 'servicos'>

const configs: Record<CadastroGenericoEntity, EntityConfig> = {
  representantes: {
    title: 'Representantes', singular: 'Representante',
    load: getRepresentativesCadastro, create: createRepresentative,
    listColumns: ['nome', 'documento', 'email', 'telefone', 'tipo_rt_padrao'],
    fields: [
      { key: 'nome', label: 'Nome', required: true },
      { key: 'documento', label: 'CPF / CNPJ' },
      { key: 'email', label: 'E-mail' },
      { key: 'telefone', label: 'Telefone' },
      { key: 'tipo_rt_padrao', label: 'Tipo de RT padrão', type: 'select', options: ['PERCENTUAL', 'VALOR_FIXO'] },
      { key: 'percentual_rt_padrao', label: 'Percentual RT padrão (%)', type: 'number', step: '0.0001' },
      { key: 'valor_rt_padrao', label: 'Valor RT padrão', type: 'number', step: '0.01' },
      { key: 'observacao', label: 'Observações', type: 'textarea' },
    ],
  },
  clientes: {
    title: 'Clientes',
    singular: 'Cliente',
    listColumns: ['nome', 'tipo', 'documento', 'telefone_celular', 'cidade', 'situacao'],
    load: getClientesCadastro,
    create: createClienteCadastro,
    update: updateClienteCadastro,
    remove: deleteClienteCadastro,
    fields: [
      {
        key: 'tipo',
        label: 'Tipo de cliente',
        type: 'select',
        required: true,
        options: ['Selecione', 'Física', 'Jurídica'],
      },
      situacaoField,
      { key: 'nome', label: 'Nome', required: true },
      { key: 'documento', label: 'CPF / CNPJ' },
      { key: 'email', label: 'E-mail' },
      { key: 'telefone_comercial', label: 'Telefone comercial' },
      { key: 'telefone_celular', label: 'Telefone celular' },
      { key: 'site', label: 'Site' },
      { key: 'vendedor_responsavel', label: 'Vendedor / Responsável' },
      { key: 'cep', label: 'CEP' },
      { key: 'logradouro', label: 'Logradouro' },
      { key: 'numero', label: 'Número' },
      { key: 'complemento', label: 'Complemento' },
      { key: 'bairro', label: 'Bairro' },
      { key: 'cidade', label: 'Cidade' },
      { key: 'estado', label: 'UF' },
      { key: 'limite_credito', label: 'Limite de crédito', type: 'number', step: '0.01' },
      { key: 'permitir_exceder', label: 'Permitir exceder limite', type: 'boolean' },
      { key: 'observacoes', label: 'Observações', type: 'textarea' },
    ],
  },

  fornecedores: {
    title: 'Fornecedores',
    singular: 'Fornecedor',
    listColumns: ['nome', 'tipo', 'documento', 'telefone_comercial', 'cidade', 'situacao'],
    load: getFornecedoresCadastro,
    create: createFornecedorCadastro,
    update: updateFornecedorCadastro,
    remove: deleteFornecedorCadastro,
    fields: [
      { key: 'nome', label: 'Nome', required: true },
      {
        key: 'tipo',
        label: 'Tipo de fornecedor',
        type: 'select',
        required: true,
        options: ['Selecione', 'Física', 'Jurídica'],
      },
      {
        key: 'situacao',
        label: 'Situação',
        type: 'select',
        options: ['Ativo', 'Inativo', 'Bloqueado'],
      },
      { key: 'documento', label: 'CPF / CNPJ' },
      { key: 'email', label: 'E-mail' },
      { key: 'site', label: 'Site' },
      { key: 'telefone_comercial', label: 'Telefone comercial' },
      { key: 'telefone_celular', label: 'Telefone celular' },
      { key: 'cep', label: 'CEP' },
      { key: 'logradouro', label: 'Logradouro' },
      { key: 'numero', label: 'Número' },
      { key: 'complemento', label: 'Complemento' },
      { key: 'bairro', label: 'Bairro' },
      { key: 'cidade', label: 'Cidade' },
      { key: 'estado', label: 'UF' },
      { key: 'observacoes', label: 'Observações', type: 'textarea' },
    ],
  },

  transportadoras: {
    title: 'Transportadoras',
    singular: 'Transportadora',
    listColumns: ['nome', 'tipo', 'documento', 'telefone', 'cidade_uf', 'situacao'],
    load: getTransportadorasCadastro,
    create: createTransportadoraCadastro,
    update: updateTransportadoraCadastro,
    remove: deleteTransportadoraCadastro,
    fields: [
      {
        key: 'tipo',
        label: 'Tipo de transportadora',
        type: 'select',
        required: true,
        options: ['Selecione', 'Pessoa Física', 'Pessoa Jurídica'],
      },
      {
        key: 'situacao',
        label: 'Situação',
        type: 'select',
        options: ['Ativo', 'Inativo'],
      },
      { key: 'nome', label: 'Nome', required: true },
      { key: 'documento', label: 'CPF / CNPJ' },
      { key: 'razao_social', label: 'Razão social' },
      { key: 'inscricao_estadual', label: 'Inscrição estadual' },
      { key: 'inscricao_municipal', label: 'Inscrição municipal' },
      { key: 'responsavel', label: 'Responsável' },
      { key: 'email', label: 'E-mail' },
      { key: 'telefone', label: 'Telefone' },
      { key: 'celular', label: 'Celular' },
      { key: 'cep', label: 'CEP' },
      { key: 'logradouro', label: 'Logradouro' },
      { key: 'numero', label: 'Número' },
      { key: 'complemento', label: 'Complemento' },
      { key: 'bairro', label: 'Bairro' },
      { key: 'cidade_uf', label: 'Cidade / UF' },
      { key: 'observacoes', label: 'Observações', type: 'textarea' },
    ],
  },

  funcionarios: {
    title: 'Funcionários',
    singular: 'Funcionário',
    listColumns: ['nome', 'cargo', 'departamento', 'telefone', 'email', 'situacao'],
    load: getFuncionariosCadastro,
    create: createFuncionarioCadastro,
    update: updateFuncionarioCadastro,
    remove: deleteFuncionarioCadastro,
    fields: [
      { key: 'nome', label: 'Nome', required: true },
      { key: 'cpf', label: 'CPF' },
      { key: 'rg', label: 'RG' },
      { key: 'data_nascimento', label: 'Data de nascimento' },
      {
        key: 'sexo',
        label: 'Sexo',
        type: 'select',
        options: ['Selecione', 'Masculino', 'Feminino', 'Outro'],
      },
      { key: 'email', label: 'E-mail' },
      {
        key: 'comissao',
        label: 'Comissão (%)',
        type: 'number',
        step: '0.5',
      },
      situacaoField,
      {
        key: 'permite_acesso',
        label: 'Permitir acesso ao sistema',
        type: 'boolean',
      },
      { key: 'cargo', label: 'Cargo' },
      { key: 'departamento', label: 'Departamento' },
      { key: 'salario', label: 'Salário', type: 'number', step: '0.01' },
      { key: 'telefone', label: 'Telefone' },
      { key: 'celular1', label: 'Celular 1' },
      { key: 'celular2', label: 'Celular 2' },
      { key: 'cep', label: 'CEP' },
      { key: 'logradouro', label: 'Logradouro' },
      { key: 'numero', label: 'Número' },
      { key: 'complemento', label: 'Complemento' },
      { key: 'bairro', label: 'Bairro' },
      { key: 'cidade', label: 'Cidade' },
      { key: 'estado', label: 'UF' },
      { key: 'observacoes', label: 'Observações', type: 'textarea' },
    ],
  },
}

function emptyPayload(config: EntityConfig): CadastroPayload {
  const payload: CadastroPayload = {}

  for (const field of config.fields) {
    if (field.key === 'tipo_rt_padrao') payload[field.key] = 'PERCENTUAL'
    else if (field.key === 'situacao') payload[field.key] = 'Ativo'
    else if (field.key === 'permitir_exceder') payload[field.key] = false
    else if (field.key === 'permite_acesso') payload[field.key] = 'Não'
    else if (field.type === 'number') payload[field.key] = 0
    else payload[field.key] = ''
  }

  return payload
}

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '?'
  if (typeof value === 'boolean') return value ? 'Sim' : 'Não'
  return String(value)
}

function labelFor(config: EntityConfig, key: string) {
  return config.fields.find((field) => field.key === key)?.label ?? key
}

export function CadastrosPage({ entity }: { entity: CadastroEntity }) {
  if (entity === 'revendas') return <RevendasPage />
  if (entity === 'servicos') return <ServicosPage />
  return <CadastrosGenericosPage entity={entity} />
}

export function CadastroClienteDialog({ onClose, onSaved }: { onClose: () => void; onSaved: (cliente: CadastroRecord) => void }) {
  return <CadastrosGenericosPage entity="clientes" createDialog={{ onClose, onSaved }} />
}

function CadastrosGenericosPage({ entity, createDialog }: {
  entity: CadastroGenericoEntity
  createDialog?: { onClose: () => void; onSaved: (cliente: CadastroRecord) => void }
}) {
  const config = configs[entity]

  const [items, setItems] = useState<CadastroRecord[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [mode, setMode] = useState<'create' | 'edit' | 'view' | null>(createDialog ? 'create' : null)
  const [selected, setSelected] = useState<CadastroRecord | null>(null)
  const [form, setForm] = useState<CadastroPayload>(() => emptyPayload(config))
  const [saving, setSaving] = useState(false)
  const [moreActionsOpen, setMoreActionsOpen] = useState(false)
  const [reclassifying, setReclassifying] = useState(false)
  const [classificacaoOpen, setClassificacaoOpen] = useState(false)
  const [classificacaoDados, setClassificacaoDados] = useState<Awaited<ReturnType<typeof carregarClassificacoes>> | null>(null)
  const [notice, setNotice] = useState('')
  const [showImport, setShowImport] = useState(false)
  const [importBusy, setImportBusy] = useState(false)

  const [commercialPartners,setCommercialPartners]=
    useState<ApiCommercialPartner[]>([])

  const [commercialRepresentatives,setCommercialRepresentatives]=
    useState<ApiRepresentative[]>([])

  const [clientLinkType,setClientLinkType]=useState<
    'DIRETO'|'PARCEIRO'|'REPRESENTANTE'
  >('DIRETO')
  const reload = async () => {
    setLoading(true)
    setError('')

    try {
      setItems(await config.load())
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao carregar cadastro.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (createDialog) return
    setMode(null)
    setSelected(null)
    setShowImport(false)
    setForm(emptyPayload(config))
    void reload()
  }, [entity])
  useEffect(()=>{
    if (createDialog) return
    if(entity!=='clientes'){
      setCommercialPartners([])
      setCommercialRepresentatives([])
      return
    }

    let cancelled=false

    void Promise.all([
      getCommercialPartners(),
      getRepresentatives(),
    ])
      .then(([partnerRows,representativeRows])=>{
        if(cancelled)return

        setCommercialPartners(partnerRows)
        setCommercialRepresentatives(representativeRows)
      })
      .catch(err=>{
        if(cancelled)return

        console.error(
          'Falha ao carregar vínculos comerciais',
          err,
        )
      })

    return ()=>{
      cancelled=true
    }
  },[entity])

  const filtered = useMemo(() => {
    const term = search.trim().toLocaleLowerCase('pt-BR')
    if (!term) return items

    return items.filter((item) =>
      Object.values(item).some((value) =>
        displayValue(value).toLocaleLowerCase('pt-BR').includes(term),
      ),
    )
  }, [items, search])

  const openCreate = () => {
    setSelected(null)
    setForm(emptyPayload(config))

    if(entity==='clientes'){
      setClientLinkType('DIRETO')
    }

    setMode('create')
  }

  const openRecord = (item: CadastroRecord, nextMode: 'edit' | 'view') => {
    setMoreActionsOpen(false)
    setSelected(item)

    const payload = emptyPayload(config)
    for (const field of config.fields) {
      const value = item[field.key]
      if (value !== undefined && value !== null) {
        payload[field.key] = value as never
      }
    }

    if(entity==='clientes'){
      payload.parceiro_id =
        item.parceiro_id == null
          ? null
          : Number(item.parceiro_id)

      payload.representante_id =
        item.representante_id == null
          ? null
          : Number(item.representante_id)

      setClientLinkType('DIRETO')
    }

    setForm(payload)
    setMode(nextMode)
  }

  const closeForm = () => {
    if (saving && createDialog) return
    setMoreActionsOpen(false)
    setMode(null)
    setSelected(null)
    createDialog?.onClose()
  }

  const save = async (another = false) => {
    if (saving) return
    const missing = config.fields.find(
      (field) =>
        field.required &&
        String(form[field.key] ?? '').trim().length === 0,
    )

    if (missing) {
      setError(`O campo ${missing.label} ? obrigat?rio.`)
      return
    }

    if (entity === 'clientes' && form.tipo === 'Selecione') {
      setError('Selecione o tipo de cliente.')
      return
    }

    if (entity === 'fornecedores' && form.tipo === 'Selecione') {
      setError('Selecione o tipo de fornecedor.')
      return
    }

    if (entity === 'transportadoras' && form.tipo === 'Selecione') {
      setError('Selecione o tipo de transportadora.')
      return
    }

    if(

      entity==='clientes' &&

      clientLinkType==='PARCEIRO' &&

      !Number(form.parceiro_id)

    ){

      setError('Selecione a revenda.')

      return

    }


    if(

      entity==='clientes' &&

      clientLinkType==='REPRESENTANTE' &&

      !Number(form.representante_id)

    ){

      setError('Selecione o representante.')

      return

    }


    const payloadToSave: CadastroPayload =
      entity==='clientes'
        ? {
            ...form,
            parceiro_id:null,
            representante_id:null,
          }
        : form

    setSaving(true)

    setError('')

    try {
      if (mode === 'edit' && selected) {
        if (!config.update) return
        await config.update(selected.id, payloadToSave)
      } else {
        const created = await config.create(payloadToSave)
        if (createDialog) {
          createDialog.onSaved(created)
          return
        }
      }

      if (another && mode === 'create' && !createDialog) { openCreate(); setNotice('Cadastro salvo. Você pode cadastrar outro.') }
      else closeForm()
      await reload()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao salvar cadastro.')
    } finally {
      setSaving(false)
    }
  }

  const remove = async (item: CadastroRecord) => {
    if (!config.remove) return
    if (!window.confirm(`Excluir ${config.singular.toLowerCase()} "${displayValue(item.nome)}"?`)) {
      return
    }

    setError('')

    try {
      await config.remove(item.id)
      await reload()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao excluir cadastro.')
    }
  }

  return (
    <section className="cad-page">
      {!createDialog && <>
      <div className="cad-heading">
        <div>
          <p className="cad-eyebrow">CADASTROS</p>
          <h1 className="commercial-title">{config.title}</h1>
          <p>Gerencie os dados de {config.title.toLowerCase()} da empresa.</p>
        </div>

        <div className="cad-heading-actions">
          {(entity === 'clientes' || entity === 'fornecedores') && <button type="button" className="cad-secondary" disabled={importBusy} onClick={() => setShowImport(current => !current)}>{showImport ? 'Ocultar importação' : `Importar ${entity}`}</button>}
          <button className="primary-button" disabled={importBusy} onClick={openCreate}>
            <Plus size={18} />
            {config.singular === 'Revenda' ? 'Nova' : 'Novo'} {config.singular.toLowerCase()}
          </button>
        </div>
      </div>

      {entity === 'clientes' && showImport && <ClienteImportPanel onComplete={reload} onClose={() => setShowImport(false)} onBusyChange={setImportBusy} />}
      {entity === 'fornecedores' && showImport && <CadastroImportPanel entity="fornecedores" onComplete={reload} onClose={() => setShowImport(false)} onBusyChange={setImportBusy} />}

      <div className="cad-toolbar">
        <div className="cad-search">
          <Search size={17} />
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder={`Buscar em ${config.title.toLowerCase()}...`}
          />
          {search && (
            <button onClick={() => setSearch('')} aria-label="Limpar busca">
              <X size={16} />
            </button>
          )}
        </div>

        <span>{filtered.length} registro(s)</span>
      </div>

      {!config.update && <p className="cad-empty">Listagem e inclusão disponíveis. Edição e exclusão aguardam suporte no backend.</p>}

      {error && <div className="cad-error">{error}</div>}
      {notice && <div className="cad-success" role="status">{notice}</div>}

      <div className="cad-table-card">
        {loading ? (
          <div className="cad-empty">Carregando...</div>
        ) : filtered.length === 0 ? (
          <div className="cad-empty">Nenhum registro encontrado.</div>
        ) : (
          <div className="cad-table-wrap">
            <ColumnManager key={entity} storageKey={`smarttec:columns:${{ clientes: 'clients', revendas: 'resellers', representantes: 'representatives', fornecedores: 'suppliers', transportadoras: 'carriers', funcionarios: 'employees' }[entity]}`} lockedColumns={['nome', 'actions']} columns={[...config.listColumns.map(id => ({ id, label: labelFor(config, id), defaultVisible: true })), { id: 'actions', label: 'Ações', defaultVisible: true }]}><table className="cad-table">
              <thead>
                <tr>
                  {config.listColumns.map((column) => (
                    <th key={column}>{labelFor(config, column)}</th>
                  ))}
                  <th className="cad-actions-col">Ações</th>
                </tr>
              </thead>

              <tbody>
                {filtered.map((item) => (
                  <tr key={item.id}>
                    {config.listColumns.map((column) => (
                      <td key={column}>
                        {column === 'nome' ? (
                          <strong>{commercialDisplayText(displayValue(item[column]))}</strong>
                        ) : (
                          ['cidade','cidade_uf','logradouro','bairro','razao_social'].includes(column) ? commercialDisplayText(displayValue(item[column])) : displayValue(item[column])
                        )}
                      </td>
                    ))}

                    <td>
                      <div className="cad-actions">
                        <button
                          title="Visualizar"
                          onClick={() => openRecord(item, 'view')}
                        >
                          <Eye size={16} />
                        </button>

                        <button
                          title={config.update ? 'Editar' : 'Edição indisponível: endpoint não implementado'}
                          disabled={!config.update}
                          onClick={() => openRecord(item, 'edit')}
                        >
                          <Pencil size={16} />
                        </button>

                        <button
                          title={config.remove ? 'Excluir' : 'Exclusão indisponível: endpoint não implementado'}
                          disabled={!config.remove}
                          className="danger"
                          onClick={() => void remove(item)}
                        >
                          <Trash2 size={16} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table></ColumnManager>
          </div>
        )}
      </div>

      </>}
      {mode && (
        <div className="cad-modal-backdrop" onMouseDown={closeForm}>
          <div
            className="cad-modal"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="cad-modal-header">
              <div>
                <span>
                  {mode === 'create'
                    ? 'NOVO CADASTRO'
                    : mode === 'edit'
                      ? 'EDITAR CADASTRO'
                      : 'VISUALIZAR CADASTRO'}
                </span>
                <h2 className={mode === 'create' ? 'commercial-title' : undefined}>
                  {mode === 'create'
                    ? `${config.singular === 'Revenda' ? 'Nova' : 'Novo'} ${config.singular.toLowerCase()}`
                    : commercialDisplayText(displayValue(selected?.nome))}
                </h2>
              </div>

              <button onClick={closeForm} aria-label="Fechar">
                <X size={19} />
              </button>
            </div>

            <div className="cad-form-grid">

              {config.fields.map((field) => {
                const value = form[field.key]

                if (field.type === 'textarea') {
                  return (
                    <label className="cad-field cad-field-full" key={field.key}>
                      <span>
                        {field.label}
                        {field.required && ' *'}
                      </span>
                      <textarea
                        disabled={mode === 'view'}
                        value={String(value ?? '')}
                        onChange={(event) =>
                          setForm((current) => ({
                            ...current,
                            [field.key]: event.target.value,
                          }))
                        }
                      />
                    </label>
                  )
                }

                if (field.type === 'boolean') {
                  return (
                    <label className="cad-checkbox" key={field.key}>
                      <input
                        type="checkbox"
                        disabled={mode === 'view'}
                        checked={
                          field.key === 'permite_acesso'
                            ? String(value ?? '').toLowerCase() === 'sim'
                            : Boolean(value)
                        }
                        onChange={(event) =>
                          setForm((current) => ({
                            ...current,
                            [field.key]:
                              field.key === 'permite_acesso'
                                ? event.target.checked
                                  ? 'Sim'
                                  : 'Não'
                                : event.target.checked,
                          }))
                        }
                      />
                      <span>{field.label}</span>
                    </label>
                  )
                }

                if (field.type === 'select') {
                  return (
                    <label className="cad-field" key={field.key}>
                      <span>
                        {field.label}
                        {field.required && ' *'}
                      </span>
                      <select
                        disabled={mode === 'view'}
                        value={String(value ?? '')}
                        onChange={(event) =>
                          setForm((current) => ({
                            ...current,
                            [field.key]: event.target.value,
                          }))
                        }
                      >
                        {(field.options ?? []).map((option) => (
                          <option value={option} key={option}>
                            {option}
                          </option>
                        ))}
                      </select>
                    </label>
                  )
                }

                return (
                  <label className="cad-field" key={field.key}>
                    <span>
                      {field.label}
                      {field.required && ' *'}
                    </span>
                    <input
                      className={['nome','razao_social','vendedor_responsavel','responsavel','logradouro','numero','complemento','bairro','cidade','cidade_uf','estado'].includes(field.key) && commercialDisplayText(String(value ?? '')) === String(value ?? '').toLocaleUpperCase('pt-BR') ? (['nome','razao_social','vendedor_responsavel','responsavel'].includes(field.key) ? 'commercial-name' : 'commercial-address') : undefined}
                      disabled={mode === 'view'}
                      type={field.type === 'number' ? 'number' : 'text'}
                      step={field.step}
                      value={String(value ?? '')}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          [field.key]:
                            field.type === 'number'
                              ? Number(event.target.value || 0)
                              : event.target.value,
                        }))
                      }
                    />
                  </label>
                )
              })}
            </div>

            <div className="cad-modal-footer">
              {createDialog && error && <div className="cad-error" role="alert">{error}</div>}
              {entity === 'clientes' && mode === 'edit' && selected && !reclassifying && (
                <div className="cad-more-actions">
                  <button
                    type="button"
                    className="cad-secondary"
                    aria-expanded={moreActionsOpen}
                    onClick={() => setMoreActionsOpen(open => !open)}
                  >
                    Mais ações
                  </button>
                  {moreActionsOpen && (
                    <></>
                  )}

{moreActionsOpen && (
  <button
    type="button"
    className="card-secondary"
    onClick={() => {
      setMoreActionsOpen(false)
      setMode(null)
      setClassificacaoDados(null)
    if (selected) {
      void carregarClassificacoes(selected.id)
        .then((atuacoes) => {
          setClassificacaoDados(atuacoes)
          setClassificacaoOpen(true)
        })
        .catch(() => {
          setNotice(
            'Nao foi possivel carregar as classificacoes. Nenhuma alteracao foi realizada.'
          )
        })
    }
    }}
  >
    Classifica??o comercial
  </button>
)}

                </div>
              )}
              <button className="cad-secondary" disabled={saving && Boolean(createDialog)} onClick={closeForm}>
                {mode === 'view' ? 'Voltar' : 'Cancelar'}
              </button>

              {mode === 'create' && !createDialog && <button className="cad-secondary" disabled={saving} onClick={() => void save(true)}>Salvar e cadastrar outro</button>}
              {mode !== 'view' && (
                <button
                  className="primary-button"
                  disabled={saving}
                  onClick={() => void save()}
                >
                  {saving ? 'Salvando...' : 'Salvar'}
                </button>
              )}
            </div>
          </div>
        </div>
      )}

{classificacaoOpen && selected && classificacaoDados !== null && (
  <div
    role="dialog"
    aria-modal="true"
    aria-label="Classifica??es comerciais"
    style={{
      position: 'fixed',
      inset: 0,
      zIndex: 10000,
      background: 'rgba(0,0,0,0.5)',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      padding: 24,
    }}
  >
    <div style={{
      background: 'white',
      borderRadius: 12,
      padding: 24,
      width: '100%',
      maxWidth: 680,
      maxHeight: '90vh',
      overflowY: 'auto',
    }}>
      <ClassificacaoComercialForm
        clienteId={selected.id}
        clienteNome={String(selected.nome ?? '')}
        initialValues={classificacaoDados}
        onCancel={() => {
          setClassificacaoOpen(false)
          setClassificacaoDados(null)
        }}
        onSave={async (clienteId, atuacoes) => {
          await salvarClassificacoes(clienteId, atuacoes)
          setClassificacaoOpen(false)
          setClassificacaoDados(null)
          setNotice('Classificacoes comerciais salvas com sucesso.')
        }}
      />
    </div>
  </div>
)}

{reclassifying && selected && (
        <RevendaForm
          key={`reclassificar-${selected.id}`}
          initialValues={dadosRevendaDoCliente(selected)}
          consultasExternas={false}
          camposOriginaisSomenteLeitura
          titulo="Reclassificar Cliente → Revenda"
          descricao="Categoria atual: Cliente. Nova categoria: Revenda. Nome, documento, contatos e endereço foram preservados do cadastro original. Complete os dados específicos e confirme; orçamentos e pedidos existentes continuarão vinculados ao cliente original."
          textoSalvar="Confirmar alteração para Revenda"
          onSubmit={payload => reclassificarClienteComoRevenda(selected.id, payload)}
          onClose={() => {
            setReclassifying(false)
            setMode('edit')
          }}
          onSaved={async (_revenda: Revenda) => {
            setReclassifying(false)
            setSelected(null)
            setMode(null)
            await reload()
            setNotice('Categoria alterada. O cadastro está disponível em Cadastros → Revendas.')
          }}
        />
      )}
    </section>
  )
}
