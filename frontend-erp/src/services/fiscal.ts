import * as fiscalApi from './api'
import { request } from './api'
import { getApiAuthHeaders } from './auth'

export type FiscalDocumentType = 'NFE' | 'NFSE' | 'NFCE'
export const fiscalDocumentLabels: Record<FiscalDocumentType, string> = {
  NFE: 'NF-e · modelo 55', NFSE: 'NFS-e', NFCE: 'NFC-e · modelo 65',
}
export type FiscalServiceReviewInput = {
  item_id: number; encaminhamento: 'PENDENTE' | 'MERCADORIA_NFE' | 'SERVICO_NFSE'; fundamento: string
}
export type FiscalCompositionInput = {
  incluir_comissao_revenda: boolean
  itens_servico_para_rateio: number[]
  ratear_desconto_venda: boolean
  confirmacao_responsavel_fiscal: true
  confirmacao_sem_nfse: boolean
  fundamento: string
}
export type FiscalPreparation = {
  empresa_id: number
  pedido_id: number
  estabelecimento_id: number | null
  numero_venda: string | null
  tipo_documento: FiscalDocumentType
  modelo: '55' | '65' | null
  ambiente_configurado: 'HOMOLOGACAO' | 'PRODUCAO' | null
  status: 'PREPARACAO_CONSULTIVA'
  persistido: false
  autorizado: false
  apto_transmissao: false
  numero_reservado: null
  referencia_preparacao: string
  total_comercial_venda: string | null
  total_comercial_itens_selecionados: string | null
  total_fiscal_nfe: string | null
  composicao_fiscal: {
    solicitacao: FiscalCompositionInput
    aprovacao: { usuario_id: number; papel: 'OWNER' | 'ADMIN' }
    componentes: Record<string, { valor: string; rateio_itens: Record<string, string> }>
    itens_servico_incorporados: number[]
    total_rateado: string
    desconto_venda_rateado?: string
    total_fiscal_nfe: string
  } | null
  itens: {
    item_id: number; tipo_item: 'PRODUTO' | 'SERVICO'; cadastro_id: number | null
    descricao: string | null; unidade: string | null; quantidade: string | null
    area?: string | null; preco_unitario: string | null; desconto: string | null
    quantidade_fiscal?: string | null; unidade_fiscal?: string | null
    desconto_fiscal?: string | null; subtotal_comercial: string | null
    preco_unitario_fiscal: string | null; valor_bruto_fiscal: string | null; subtotal_fiscal: string | null
    rateio_fiscal: Record<string, string>
    ncm: string | null; cest: string | null; origem: string | null
  }[]
  itens_fora_escopo: number[]
  itens_fora_escopo_detalhes: {
    item_id: number; tipo_item: 'SERVICO'; descricao: string | null
    quantidade: string | null; preco_unitario: string | null; subtotal_comercial: string | null
    encaminhamento_revisado: FiscalServiceReviewInput['encaminhamento'] | null; fundamento_revisao: string | null
    incorporado_em_nfe: boolean
  }[]
  pendencias: { codigo: string; campo: string; mensagem: string }[]
  limites: string[]
}
export type FiscalDestinationInput = {
  nome: string; documento: string; logradouro: string; numero: string; bairro: string
  cidade: string; estado: string; cep: string; complemento?: string | null
  codigo_municipio: string; indicador_ie: '1' | '2' | '9'; inscricao_estadual?: string | null
}

async function activeCompanyId() {
  const companyId = (await getApiAuthHeaders())['X-Empresa-ID']
  if (!companyId || !Number.isSafeInteger(Number(companyId)) || Number(companyId) <= 0) {
    throw new Error('Empresa ativa não encontrada.')
  }
  return companyId
}

async function assertActiveCompany(companyId: string) {
  if ((await getApiAuthHeaders())['X-Empresa-ID'] !== companyId) {
    throw new Error('A empresa ativa mudou. Abra novamente a preparação fiscal.')
  }
}

export async function prepareSaleFiscal(
  saleId: number, type: FiscalDocumentType, establishmentId?: number,
  destinatarioFiscal?: FiscalDestinationInput, revisaoItensServico: FiscalServiceReviewInput[] = [],
  composicaoFiscal?: FiscalCompositionInput,
): Promise<FiscalPreparation> {
  if (!Number.isSafeInteger(saleId) || saleId <= 0 || !Object.hasOwn(fiscalDocumentLabels, type)) {
    throw new Error('Venda ou tipo de documento fiscal inválido.')
  }
  if (establishmentId !== undefined && (!Number.isSafeInteger(establishmentId) || establishmentId <= 0)) {
    throw new Error('Estabelecimento fiscal inválido.')
  }
  const companyId = await activeCompanyId()
  const data = destinatarioFiscal || revisaoItensServico.length || composicaoFiscal
    ? await request<FiscalPreparation>(`/fiscal/vendas/${saleId}/preparacao`, {
      method: 'POST',
      headers: await getApiAuthHeaders(),
      body: JSON.stringify({
        tipo_documento: type, estabelecimento_id: establishmentId,
        destinatario_fiscal: destinatarioFiscal,
        revisao_itens_servico: revisaoItensServico,
        composicao_fiscal: composicaoFiscal,
      }),
    })
    : await request<FiscalPreparation>(`/fiscal/vendas/${saleId}/preparacao?${new URLSearchParams({
      tipo_documento: type,
      ...(establishmentId === undefined ? {} : { estabelecimento_id: String(establishmentId) }),
    })}`)
  await assertActiveCompany(companyId)
  if (String(data.empresa_id) !== companyId || data.pedido_id !== saleId || data.tipo_documento !== type) {
    throw new Error('Preparação fiscal incompatível com a venda e empresa ativas.')
  }
  if (data.estabelecimento_id !== (establishmentId ?? null)) {
    throw new Error('Preparação fiscal incompatível com o estabelecimento selecionado.')
  }
  if (data.status !== 'PREPARACAO_CONSULTIVA' || data.autorizado !== false ||
      data.persistido !== false || data.apto_transmissao !== false || data.numero_reservado !== null) {
    throw new Error('Resposta incompatível com o modo fiscal consultivo.')
  }
  return data
}

export type FiscalEmpresaDados = {
  inscricao_estadual: string | null
  inscricao_municipal: string | null
  cnae_principal: string | null
  regime_especial_tributacao: string | null
  informacoes_complementares: string | null
  crt: '1' | '2' | '3' | '4' | null
  uf: string | null
  municipio_codigo_ibge: string | null
  cidade: string | null
  cep: string | null
  logradouro: string | null
  numero: string | null
  bairro: string | null
  complemento: string | null
  serie_nfe: number | null
  ambiente: 'HOMOLOGACAO'
}
export type FiscalProdutoDados = {
  ncm: string | null
  cfop_padrao_saida: string | null
  cest: string | null
  origem_mercadoria: string | null
  cst_icms: string | null
  csosn: string | null
  cst_pis: string | null
  cst_cofins: string | null
  cst_ibs_cbs: string | null
  cclass_trib_ibs_cbs: string | null
}
export type FiscalEmpresaResponse = { empresa_id:number; documento:string|null; razao_social:string|null; nome_fantasia:string|null; dados:FiscalEmpresaDados; emissao_habilitada:false }
export type FiscalProdutoResponse = { empresa_id:number; produto_id:number; dados:FiscalProdutoDados; configurado:boolean; emissao_habilitada:false }

async function fiscalRequest<T>(path:string, method:'GET'|'PATCH'|'POST'='GET', body?:Record<string,unknown>, empresaEsperada?:number):Promise<T> {
  const auth = await getApiAuthHeaders()
  if (empresaEsperada !== undefined && Number(auth['X-Empresa-ID']) !== empresaEsperada) {
    throw new Error('A empresa ativa mudou. Reabra a página Fiscal.')
  }
  const response = await fetch(fiscalApi.apiConfig.baseUrl + path,{
    method, headers:{'Content-Type':'application/json',...auth},
    ...(body ? {body: JSON.stringify(body)} : {}),
  })
  if ((await getApiAuthHeaders())['X-Empresa-ID'] !== auth['X-Empresa-ID']) {
    throw new Error('A empresa ativa mudou. Reabra a página Fiscal.')
  }
  if(!response.ok) {
    // Não exibir stack traces ou corpo bruto de erro.
    throw new Error(response.status===403?'Somente administradores podem editar o cadastro fiscal.':
      response.status===404?'Cadastro não encontrado na empresa ativa.':
      response.status===422?'Revise os campos fiscais e seus formatos.':
      response.status===503?'Cadastro fiscal indisponível. Verifique a estrutura Fiscal V1.':
      'Não foi possível consultar ou salvar o cadastro fiscal.')
  }
  return response.json() as Promise<T>
}

export const getFiscalEmpresa = (empresaId?:number)=>fiscalRequest<FiscalEmpresaResponse>('/fiscal/cadastros/empresa','GET',undefined,empresaId)
export const patchFiscalEmpresa = (data:Partial<FiscalEmpresaDados>,empresaId?:number)=>
  fiscalRequest<FiscalEmpresaResponse>('/fiscal/cadastros/empresa','PATCH',data,empresaId)
export const getFiscalProduto = (id:number,empresaId?:number)=>fiscalRequest<FiscalProdutoResponse>('/fiscal/cadastros/produtos/'+id,'GET',undefined,empresaId)
export const patchFiscalProduto = (id:number,data:Partial<FiscalProdutoDados>,empresaId?:number)=>
  fiscalRequest<FiscalProdutoResponse>('/fiscal/cadastros/produtos/'+id,'PATCH',data,empresaId)

export type FiscalPreXmlCampo = { campo_xml:string; descricao:string; situacao:'INFORMADO'|'PENDENTE'|'INTEGRACAO_PENDENTE' }
export type FiscalPreXmlGrupo = { grupo:string; titulo:string; situacao:'BLOQUEADO'; campos:FiscalPreXmlCampo[] }
export type FiscalPreXmlMapa = {
  tipo:'MAPA_PRE_XML_NFE'; versao_mapa:number; modelo:'55'; estado:'NAO_APTO_EMISSAO';
  xml_gerado:false; schema_validado:false; chave_gerada:false; assinado:false; transmitido:false;
  grupos:FiscalPreXmlGrupo[];
  resumo:{grupos_total:number;campos_informados:number;campos_pendentes:number;integracoes_pendentes:number};
  aviso:string;
}
export type FiscalPendencia = { codigo:string; campo:string; nivel:string; mensagem:string }
export type PreparacaoNfeResponse = {
  documento: 'NFE'; estado: 'NAO_APTO_EMISSAO'; simulacao:true; transmitido:false;
  pedido_id:number; numero_venda:string|null;
  resumo: Record<string,string|number|null>;
  quantidade_pendencias:number; pendencias:FiscalPendencia[];
  mapa_pre_xml?:FiscalPreXmlMapa;
  cadastros_fiscais?:{
    emitente_cadastrado:boolean; total_skus:number;
    skus_com_cadastro:number; skus_sem_cadastro:number[];
    tipo_validacao:string;
  };
  aviso:string;
}
export const prepararNfeVenda = (pedidoId:number)=>
  fiscalRequest<PreparacaoNfeResponse>('/pedidos/'+pedidoId+'/fiscal/preparacao-nfe')

export type FiscalCertificadoA1Status = {
  empresa_id:number;tipo:'A1';situacao:'NAO_CONFIGURADO'|'CADASTRADO';
  cofre_configurado:boolean;certificado_armazenado:boolean;emissao_habilitada:false;aviso:string;
  importacao_habilitada?:boolean;
  integracao_kms?:'INATIVO'|'CONFIGURACAO_OIDC_DETECTADA_NAO_VERIFICADA';
}
export const getFiscalCertificadoA1Status = ()=>fiscalRequest<FiscalCertificadoA1Status>('/fiscal/cadastros/certificado-a1/status')

export type FiscalA1Laboratorio = {
  importacao_lab_habilitada: boolean
  certificado_lab_armazenado: boolean
}
const rotaA1Lab = '/fiscal/cadastros/certificado-a1/laboratorio'
export const getFiscalA1Laboratorio = () => fiscalRequest<FiscalA1Laboratorio>(rotaA1Lab)
export const verificarFiscalA1Laboratorio = () =>
  fiscalRequest<{ certificado_lab_verificado: boolean }>(rotaA1Lab + '/verificar', 'POST')
export const testarAssinaturaFiscalA1Laboratorio = () =>
  fiscalRequest<{ assinatura_lab_verificada: boolean }>(rotaA1Lab + '/testar-assinatura', 'POST')
export const conferirXmlVendaFiscalLaboratorio = () =>
  fiscalRequest<{ campos_conferidos: number; total: string; assinado: false; transmitido: false }>(
    '/fiscal/cadastros/nfe/laboratorio/conferir-venda', 'POST',
  )
export const assinarXmlVendaFiscalLaboratorio = () =>
  fiscalRequest<{ campos_conferidos: number; total: string; assinado: true; assinatura_lab_verificada: true; xsd_validado: string; transmitido: false }>(
    '/fiscal/cadastros/nfe/laboratorio/assinar-venda', 'POST',
  )

async function importarCertificadoA1(rota: string, arquivo: File, senha: string, empresaEsperada?: number) {
  if (arquivo.size < 1 || arquivo.size > 128 * 1024) {
    throw new Error('Selecione um arquivo de certificado de até 128 KB.')
  }
  const bytes = new Uint8Array(await arquivo.arrayBuffer())
  const pfx = btoa(Array.from(bytes, byte => String.fromCharCode(byte)).join(''))
  return fiscalRequest<{ certificado_armazenado: boolean }>(rota, 'POST', { pfx, senha }, empresaEsperada)
}

export const importarFiscalA1Laboratorio = (arquivo: File, senha: string) =>
  importarCertificadoA1(rotaA1Lab, arquivo, senha)

export const importarFiscalA1Empresa = (arquivo: File, senha: string, empresaId: number) =>
  importarCertificadoA1('/fiscal/cadastros/certificado-a1/importar', arquivo, senha, empresaId)


export type FiscalStatusSefazSP = {
  tpAmb: 2
  cStat: number
  xMotivo: string
}

export const consultarStatusSefazSP = (empresaId: number) =>
  fiscalRequest<FiscalStatusSefazSP>(
    '/fiscal/cadastros/nfe/homologacao/sp/status-servico',
    'POST',
    undefined,
    empresaId,
  )
