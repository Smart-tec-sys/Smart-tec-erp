
import { formatCurrency, negotiateMotorSalePrice, restoreSuggestedMotorSalePrice, suggestedMotorSalePrice, type ApiProduct, type BudgetProduct, type CommercialType } from '../types/budget'
import { normalizeRoloDrive } from '../types/rolo'
import { useEffect, useState } from 'react'
import { getRoloMotors } from '../services/api'
import type { RoloMotor } from '../types/rolo'
import { parseDecimal } from '../types/budget'
import { ZeroNumberInput } from './ZeroNumberInput'

type Props = {
    product: BudgetProduct
    catalog: ApiProduct[]
    commercialType: CommercialType
    allowManualPrice: boolean
    onChange: (product: BudgetProduct) => void
}

export function RoloMotorSelector({ product, catalog, commercialType, allowManualPrice, onChange }: Props) {
    const [fornecedor, setFornecedor] = useState('')

    const motorized = normalizeRoloDrive(
        product.acionamento ??
        (product.roloKind === 'MOTORIZADA' ? 'motorizado' : 'manual')
    ) === 'motorizado'

    const [consulta, setConsulta] = useState<{
        chave: string
        motores: RoloMotor[]
        erro?: string
    } | null>(null)

    const chave = JSON.stringify([
        product.productId,
        product.width,
        product.height,
        product.quantity,
        product.color || '',
        motorized
    ])

    useEffect(() => {
        const [produto_id, width, height, quantidade, cor, ativo] =
            JSON.parse(chave)

        const largura = parseDecimal(width)
        const altura = parseDecimal(height)

        if (!ativo || !produto_id || largura <= 0 || altura <= 0
            || !Number.isInteger(quantidade) || quantidade <= 0) return

        let cancelado = false

        const timer = setTimeout(() => {
            getRoloMotors({
                produto_id,
                largura,
                altura,
                quantidade,
                desconto: 0,
                perfil_comercial: 'VAREJO',
                cor: cor || undefined,
                acionamento: 'motorizado'
            }).then(resultado => {
                if (!cancelado) {
                    setConsulta({ chave, motores: resultado })
                }
            }).catch(erro => {
                if (!cancelado) {
                    setConsulta({
                        chave,
                        motores: [],
                        erro: erro instanceof Error
                            ? erro.message
                            : 'Falha na consulta tecnica.'
                    })
                }
            })
        }, 350)

        return () => {
            cancelado = true
            clearTimeout(timer)
        }
    }, [chave])

    const atual = consulta?.chave === chave
        ? consulta
        : null

    const tecnicos = atual?.motores ?? []

    const ids = new Set(
        tecnicos.filter(m => m.kits.length === 1)
            .map(m => m.produto_id)
    )

    const motores = catalog.filter(p => ids.has(p.id))

    const fornecedores = [...new Set(
        motores.map(p => p.nome_fornecedor || 'Fornecedor não informado')
    )].sort()

    const motoresFiltrados = fornecedor
        ? motores.filter(p =>
            (p.nome_fornecedor || 'Fornecedor não informado') === fornecedor
        )
        : motores
    const motorSelecionado = catalog.find(p => p.id === product.motorProdutoId)
    const precoSugerido = motorSelecionado
        ? suggestedMotorSalePrice(motorSelecionado, commercialType)
        : undefined

    useEffect(() => {
        if (!motorized || precoSugerido === undefined) return
        const precoAtual = product.motorPriceManual ? product.motorPrice : precoSugerido
        if (product.motorSuggestedPrice === precoSugerido && product.motorPrice === precoAtual) return
        onChange({
            ...product,
            motorSuggestedPrice: precoSugerido,
            motorPrice: precoAtual,
        })
    }, [motorized, precoSugerido, product, onChange])

    if (!motorized) return null

    return (
        <>
            <label className="field">
                <span>Fornecedor do motor</span>
                <select
                    aria-label="Fornecedor do motor"
                    value={fornecedor}
                    onChange={event => {
                        setFornecedor(event.target.value)
                        onChange({
                            ...product,
                            motorProdutoId: undefined,
                            kitProdutoId: undefined,
                            rolo: undefined,
                            suggestedPrice: undefined,
                            motorPrice: undefined,
                            motorPriceManual: false,
                            motorSuggestedPrice: undefined,
                        })
                    }}
                >
                    <option value="">Todos os fornecedores</option>
                    {fornecedores.map(nome => (
                        <option key={nome} value={nome}>{nome}</option>
                    ))}
                </select>
            </label>

            <label className="field">
                <span>Modelo do motor</span>
                <select
                    aria-label={`Motor de ${product.product || 'Rolô'}`}
                    value={product.motorProdutoId ?? ''}
                    onChange={event => {
                        const motorProdutoId = event.target.value ? Number(event.target.value) : undefined
                        const motor = catalog.find(p => p.id === motorProdutoId)
                        const preco = motor ? suggestedMotorSalePrice(motor, commercialType) : undefined
                        onChange({
                            ...product,
                            motorProdutoId,
                            kitProdutoId: undefined,
                            rolo: undefined,
                            suggestedPrice: undefined,
                            motorPrice: preco,
                            motorPriceManual: false,
                            motorSuggestedPrice: preco,
                        })
                    }}
                >
                    <option value="">Selecione o motor</option>
                    {motoresFiltrados.map(p => (
                        <option key={p.id} value={p.id}>{p.nome}</option>
                    ))}
                </select>
                {!atual && (
                    <small>Informe as medidas e aguarde a consulta tecnica.</small>
                )}
                {atual?.erro && (
                    <small role="alert">{atual.erro}</small>
                )}
                {atual && !atual.erro && !motoresFiltrados.length && (
                    <small>Nenhum motor compativel com esta configuracao.</small>
                )}
                {product.motorProdutoId != null && atual
                    && !ids.has(product.motorProdutoId) && (
                    <small role="alert">
                        Motor selecionado incompativel.
                        Selecione novamente.
                    </small>
                )}
                {tecnicos.some(m =>
                    m.produto_id === product.motorProdutoId
                    && m.carga_pendente === true
                ) && (
                    <small role="status">
                        Capacidade de carga pendente de confirmacao.
                    </small>
                )}
            </label>

            {product.motorProdutoId != null && (
                <>
                    <label className="field">
                        <span>Valor de venda do motor (R$)</span>
                        <ZeroNumberInput
                            min="0"
                            step="0.01"
                            aria-label="Valor de venda do motor (R$)"
                            readOnly={!allowManualPrice || product.priceManual}
                            value={product.motorPriceManual && product.motorPrice === 0
                                ? '0,00'
                                : product.motorPrice ?? precoSugerido ?? 0}
                            onValueChange={value => onChange(negotiateMotorSalePrice(product, value))}
                        />
                        <small>
                            {product.motorPriceManual ? 'Preço do motor negociado por unidade.' : 'Preço sugerido por unidade.'}
                            {precoSugerido !== undefined && ` Sugestão: ${formatCurrency(precoSugerido)}.`}
                            {' '}Zero representa bonificação comercial.
                        </small>
                        {product.priceManual && <small>Restaure o preço sugerido do produto para negociar o motor separadamente.</small>}
                        {allowManualPrice && !product.priceManual && product.motorPriceManual && (
                            <button
                                type="button"
                                className="secondary-button"
                                disabled={precoSugerido === undefined}
                                onClick={() => onChange(restoreSuggestedMotorSalePrice({
                                    ...product,
                                    motorSuggestedPrice: precoSugerido,
                                }))}
                            >
                                Restaurar preço sugerido
                            </button>
                        )}
                        {precoSugerido === undefined && (
                            <small role="alert">Custo cadastrado do motor indisponível para sugerir o preço comercial.</small>
                        )}
                    </label>
                    <label className="field">
                        <span>
                            <input
                                type="checkbox"
                                checked={product.incluirKitInstalacao ?? false}
                                onChange={event => onChange({
                                    ...product,
                                    incluirKitInstalacao: event.target.checked,
                                    rolo: undefined,
                                    suggestedPrice: undefined,
                                })}
                            />
                            {' '}Incluir conjunto de instalacao
                        </span>
                    </label>
                </>
            )}
        </>
    )
}
