import { inject } from 'vue'

export const productKey = Symbol('crm-product')

export function useProduct() {
  return inject(productKey)
}

function parseDecimal(value) {
  if (value === undefined || value === null) return null
  const text = String(value).trim()
  if (!/^[+-]?(?:\d+\.?\d*|\.\d+)$/.test(text)) return null
  const negative = text.startsWith('-')
  const unsigned = text.replace(/^[+-]/, '')
  const [intPart = '0', fracPart = ''] = unsigned.split('.')
  const digits = BigInt((intPart || '0') + fracPart)
  return { negative: negative && digits !== 0n, digits, scale: fracPart.length }
}

function formatScaledBigInt(negative, digits, scale) {
  if (digits === 0n) return scale > 0 ? `0.${'0'.repeat(scale)}` : '0'
  const raw = digits.toString().padStart(scale + 1, '0')
  const sign = negative ? '-' : ''
  if (scale <= 0) return sign + raw
  return `${sign}${raw.slice(0, -scale)}.${raw.slice(-scale)}`
}

function roundToScale(digits, currentScale, targetScale) {
  if (currentScale <= targetScale) {
    return digits * (10n ** BigInt(targetScale - currentScale))
  }
  const factor = 10n ** BigInt(currentScale - targetScale)
  const quotient = digits / factor
  const remainder = digits % factor
  return remainder * 2n >= factor ? quotient + 1n : quotient
}

/**
 * Exact base-10 multiply/divide avoiding IEEE-754 floating-point drift.
 */
export function scaleDecimal(value, factor = 1, { divide = false, decimals = 2 } = {}) {
  const parsed = parseDecimal(value)
  const mult = parseDecimal(factor ?? 1)
  if (!parsed || !mult || mult.digits === 0n) return null
  const negative = parsed.negative !== mult.negative
  let rounded
  if (!divide) {
    rounded = roundToScale(parsed.digits * mult.digits, parsed.scale + mult.scale, decimals)
  } else {
    const numerator = parsed.digits * (10n ** BigInt(decimals + mult.scale))
    const denominator = mult.digits * (10n ** BigInt(parsed.scale))
    const quotient = numerator / denominator
    const remainder = numerator % denominator
    rounded = remainder * 2n >= denominator ? quotient + 1n : quotient
  }
  return formatScaledBigInt(negative, rounded, decimals)
}

export function formatDecimalWithCommas(decimalString) {
  if (!decimalString) return '--'
  const negative = decimalString.startsWith('-')
  const unsigned = negative ? decimalString.slice(1) : decimalString
  const [intPart, fracPart] = unsigned.split('.')
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return `${negative ? '-' : ''}${grouped}${fracPart !== undefined ? `.${fracPart}` : ''}`
}

export function money(value, config) {
  if (value == null || value === '' || value === '••••') return value === '••••' ? value : '--'
  const scaled = scaleDecimal(value, config?.branding.display_amount_multiplier ?? 1, { decimals: 2 })
  return scaled === null ? '--' : formatDecimalWithCommas(scaled)
}

export function formatCustomFieldValue(value) {
  if (value === undefined || value === null || value === '') return '—'
  if (typeof value === 'boolean') return value ? '是' : '否'
  return String(value)
}

export function dictionary(config, type) {
  return config?.dicts[type] || []
}

export function stageOptions(config) {
  return config?.stages || []
}

export function stageStatuses(config, stage) {
  return stageOptions(config).find(item => item.name === stage)?.sub_statuses || []
}

export function roleAllows(user, permission) {
  return Boolean(user?.actions?.includes(permission))
}
