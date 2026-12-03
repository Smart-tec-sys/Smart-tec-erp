import { useState, type InputHTMLAttributes } from 'react'

/** O zero continua no estado de cálculo; somente a apresentação fica vazia. */
export function zeroInputValue(value: number | string) {
  if (typeof value === 'string') return value
  return /^[+-]?0+(?:[.,]0+)?$/.test(String(value).trim()) ? '' : value
}
export function completeDecimalValue(text: string): number | undefined {
  if (!/^[+-]?\d+(?:[.,]\d+)?$/.test(text)) return undefined
  const number = Number(text.replace(',', '.'))
  return Number.isFinite(number) ? number : undefined
}
export function validDecimalText(text: string, min: number, max: number, precision: number, allowEmpty = false) {
  if (text === '') return allowEmpty
  const number = completeDecimalValue(text)
  const fraction = text.split(/[.,]/)[1]
  return number !== undefined && number >= min && number <= max && (!fraction || fraction.replace(/0+$/, '').length <= precision)
}
type Props = Omit<InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange' | 'type'> & {
  value: number | string; onValueChange?: (value: number) => void
  onTextChange?: (value: string) => void
  integer?: boolean
}
export function ZeroNumberInput({ value, onValueChange, onTextChange, integer = false, readOnly, disabled, placeholder = '0', onFocus, onBlur, ...props }: Props) {
  const [draft, setDraft] = useState('')
  const [focused, setFocused] = useState(false)
  const protectedValue = readOnly || disabled
  return <input {...props} type="text" inputMode={integer ? 'numeric' : 'decimal'} readOnly={readOnly} disabled={disabled} placeholder={placeholder}
    value={protectedValue ? value : focused ? draft : zeroInputValue(value)}
    onFocus={event => { setDraft(String(zeroInputValue(value))); setFocused(true); onFocus?.(event) }}
    onChange={event => {
      const text = event.target.value
      if (!(integer ? /^[+-]?\d*$/ : /^[+-]?\d*(?:[.,]\d*)?$/).test(text)) return
      setDraft(text)
      onTextChange?.(text)
      const number = completeDecimalValue(text)
      if (number !== undefined) onValueChange?.(number)
    }}
    onBlur={event => {
      if (draft === '') onValueChange?.(0)
      else if (/^[+-]?\d+[.,]$/.test(draft)) {
        const number = completeDecimalValue(draft.slice(0, -1))
        if (number !== undefined) onValueChange?.(number)
        onTextChange?.(draft.slice(0, -1))
      }
      setFocused(false); onBlur?.(event)
    }} />
}
