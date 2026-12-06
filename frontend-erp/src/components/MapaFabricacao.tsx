import type { OrdemProducao } from '../services/producao'

type Material = {
  codigo: string
  nome: string
  quantidade: number
  unidade: string
}

type Calculo = {
  homologacao_industrial?: {
    versao: string
    corte_tecido_largura_m: number
    corte_tecido_altura_m: number
  }
  fabricacao_por_peca?: {
    componentes?: Material[]
  }
  receita?: {
    custos?: { codigo: string; produto_id: number }[]
  }
}

type Linha = {
  etapa: string
  codigo: string
  nome: string
  medida: string
  quantidade: number
  unidade: string
  pecas: string[]
}

const etapas = [
  '01 - Corte de tecidos',
  '02 - Corte de tubos',
  '03 - Corte de bases',
  '04 - Fitas e espaguetes',
  '05 - Correntes',
  '06 - Separacao de componentes',
]

function numero(n: number) {
  return n.toLocaleString('pt-BR', {
    maximumFractionDigits: 4
  })
}

function etapaMaterial(m: Material) {
  const nome = m.nome.normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toUpperCase()

  if (m.unidade === 'M2') return etapas[0]
  if (nome.includes('TUBO') && !nome.includes('FITA'))
    return etapas[1]
  if (nome.includes('BASE') && m.unidade === 'ML')
    return etapas[2]
  if (nome.includes('FITA') || nome.includes('ESPAGUETE'))
    return etapas[3]
  if (nome.includes('CORRENTE') && m.unidade === 'ML')
    return etapas[4]
  return etapas[5]
}

function agrupar(ordem: OrdemProducao) {
  const grupos = new Map<string, Linha>()
  const excecoes: string[] = []

  for (const peca of ordem.pecas) {
    const calculo = ordem.calculos_por_peca[
      String(peca.pedido_item_id)
    ] as Calculo | undefined

    const materiais = calculo?.fabricacao_por_peca?.componentes
    const homologacao = calculo?.homologacao_industrial

    if (
      peca.modo_fabricacao !== 'AUTOMATICA' ||
      !materiais?.length ||
      !['ROLO_MANUAL_BRANCO_V1',
        'ROLO_MANUAL_BRANCO_V2',
        'ROLO_MANUAL_BRANCO_V3'].includes(
          homologacao?.versao ?? ''
        ) ||
      Number(peca.quantidade) !== 1
    ) {
      excecoes.push(peca.codigo)
      continue
    }

    const linhas: Linha[] = []
    let invalida = false

    for (const m of materiais) {
      const qtd = Number(m.quantidade)
      const vinculos = calculo?.receita?.custos?.filter(
        c => c.codigo === m.codigo
      ) ?? []

      if (
        !Number.isFinite(qtd) || qtd <= 0 ||
        vinculos.length !== 1 ||
        !vinculos[0].produto_id
      ) {
        invalida = true
        break
      }

      const etapa = etapaMaterial(m)

      let medida = ''
      let quantidade = qtd
      let unidade = m.unidade

      if (m.unidade === 'M2') {
        const largura = Number(homologacao?.corte_tecido_largura_m)
        const altura = Number(homologacao?.corte_tecido_altura_m)

        if (!(largura > 0 && altura > 0) ||
            !Number.isFinite(largura) || !Number.isFinite(altura)) {
          invalida = true
          break
        }

        medida = `${numero(largura)} x ${numero(altura)} m`
        quantidade = 1
        unidade = 'corte'
      } else if (m.unidade === 'ML') {
        medida = `${numero(qtd)} m`
        quantidade = 1
        unidade = 'corte'
      } else if (!['UN', 'KIT'].includes(m.unidade)) {
        invalida = true
        break
      }

      linhas.push({
        etapa,
        codigo: m.codigo,
        nome: m.nome,
        medida,
        quantidade,
        unidade,
        pecas: [peca.codigo]
      })
    }

    if (invalida) {
      excecoes.push(peca.codigo)
      continue
    }

    for (const linha of linhas) {
      const chave = JSON.stringify([
        linha.etapa,
        linha.codigo,
        linha.nome,
        linha.medida,
        linha.unidade,
        calculo?.receita?.custos?.find(
          c => c.codigo === linha.codigo
        )?.produto_id
      ])

      const atual = grupos.get(chave)

      if (atual) {
        atual.quantidade += linha.quantidade
        atual.pecas.push(peca.codigo)
      } else {
        grupos.set(chave, linha)
      }
    }
  }

  return {
    linhas: Array.from(grupos.values()),
    excecoes
  }
}

function escapar(v: unknown) {
  return String(v ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

export function MapaFabricacao({
  ordem,
  autorizado
}: {
  ordem: OrdemProducao
  autorizado: boolean
}) {
  const { linhas, excecoes } = agrupar(ordem)
  const liberado = Boolean(
    ordem.liberado_em && autorizado &&
    !ordem.pendencias.length && !excecoes.length
  )

  function imprimir() {
    if (!liberado) return

    const janela = window.open('', '_blank')

    if (!janela) {
      window.alert('Permita a abertura de janelas para imprimir.')
      return
    }

    const corpo = etapas.map(etapa => {
      const itens = linhas.filter(l => l.etapa === etapa)
      if (!itens.length) return ''

      return `<section>
        <h3>${escapar(etapa)}</h3>
        <table>
          <thead><tr>
            <th>Material</th>
            <th>Medida de corte</th>
            <th>Qtd.</th>
            <th>Feito</th>
          </tr></thead>
          <tbody>${itens.map(l => `
            <tr>
              <td>${escapar(l.nome)}<br>
                <small>${escapar(l.codigo)}</small>
              </td>
              <td>${escapar(l.medida || '-')}</td>
              <td>${escapar(numero(l.quantidade))}
                ${escapar(l.unidade)}</td>
              <td style="text-align:center">[ ]</td>
            </tr>
            <tr class="referencias">
              <td colspan="4">
                Pecas: ${escapar(l.pecas.join(', '))}
              </td>
            </tr>`).join('')}
          </tbody>
        </table>
      </section>`
    }).join('')

    janela.document.open()
    janela.document.write(`<!doctype html>
      <html lang="pt-BR"><head>
      <meta charset="utf-8">
      <title>Mapa de fabricacao</title>
      <style>
        @page { size:A4; margin:12mm; }
        body { font:12px Arial,sans-serif; color:#222; }
        h1 { font-size:20px; }
        h3 { margin:16px 0 6px; font-size:14px;
             break-after:avoid; }
        table { width:100%; border-collapse:collapse; }
        th,td { border:1px solid #bbb; padding:6px;
                text-align:left; }
        th { background:#eee; }
        tr { break-inside:avoid; }
        thead { display:table-header-group; }
        .referencias { font-size:9px; color:#444; }
      </style></head><body>
      <h1>SMART-TEC | MAPA DE FABRICACAO</h1>
      <p>OP-${String(ordem.id).padStart(6,'0')} |
      ${ordem.pecas.length} pecas</p>
      ${corpo}
      </body></html>`)
    janela.document.close()
    janela.focus()
    janela.print()
  }

  return <section style={{
    border:'1px solid #ddd',
    borderRadius:10,
    padding:14,
    margin:'16px 0'
  }}>
    <h3>Mapa de fabrica&ccedil;&atilde;o por lote</h3>

    <p>{ordem.pecas.length} pe&ccedil;as |
      {' '}{linhas.length} grupos de materiais</p>

    {!liberado && <p role="status">
      Pr&eacute;via. Impress&atilde;o operacional bloqueada
      at&eacute; a libera&ccedil;&atilde;o completa.
    </p>}

    {excecoes.length > 0 && <p role="alert">
      {excecoes.length} pe&ccedil;as exigem consulta
      individual: {excecoes.join(', ')}
    </p>}

    <button type="button" className="secondary-button"
      disabled={!liberado}
      onClick={imprimir}>
      Imprimir mapa de fabrica&ccedil;&atilde;o
    </button>

    {etapas.map((etapa, i) => {
      const itens = linhas.filter(l => l.etapa === etapa)
      if (!itens.length) return null

      return <details key={etapa} open={i === 0}>
        <summary style={{
          cursor:'pointer',
          padding:'12px 0',
          borderBottom:'1px solid #ddd',
          fontWeight:600
        }}>
          {etapa} ({itens.length} grupos)
        </summary>
        <div style={{overflowX:'auto'}}>
          <table style={{
            width:'100%',
            borderCollapse:'collapse',
            fontSize:13
          }}>
            <thead><tr>
              <th align="left">Material</th>
              <th align="left">Corte</th>
              <th align="right">Qtd.</th>
            </tr></thead>
            <tbody>
              {itens.map((l,j) => <tr key={j}>
                <td style={{padding:8}}>
                  {l.nome}
                  <details>
                    <summary style={{fontSize:11}}>
                      Identificar pe&ccedil;as
                    </summary>
                    {l.pecas.map(c =>
                      <div key={c}>{c}</div>
                    )}
                  </details>
                </td>
                <td>{l.medida || '-'}</td>
                <td align="right">
                  <strong>{numero(l.quantidade)}</strong>
                  {' '}{l.unidade}
                </td>
              </tr>)}
            </tbody>
          </table>
        </div>
      </details>
    })}
  </section>
}
