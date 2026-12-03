export function localToday(date = new Date()): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function addCivilDays(date: string, days: number): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isInteger(days)) {
    throw new Error('Data ou intervalo de parcelas inválido.')
  }
  const value = new Date(`${date}T00:00:00Z`)
  if (Number.isNaN(value.getTime()) || value.toISOString().slice(0, 10) !== date) {
    throw new Error('Data de vencimento inválida.')
  }
  value.setUTCDate(value.getUTCDate() + days)
  return value.toISOString().slice(0, 10)
}
