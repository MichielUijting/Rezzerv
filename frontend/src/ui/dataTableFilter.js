// Central DataTable filter terms. Only the complete reserved token is special;
// a normal (including '=') query continues using case-insensitive contains.
export const TABLE_FILTER_DROPDOWN_LIMIT = 10
const EXACT_VALUE_PREFIX = '=waarde:'

export function normalizeTableFilterText(value) {
  return String(value ?? '').trim().toLocaleLowerCase('nl')
}

export function isEmptyTableCell(value) {
  if (value == null) return true
  if (typeof value === 'string') return value.trim() === ''
  if (Array.isArray(value)) return value.length === 0
  return false
}

// A dropdown selection is exact; typed text keeps the existing contains semantics.
export function isExactTableFilter(filter) {
  return typeof filter === 'string' && filter.startsWith(EXACT_VALUE_PREFIX)
}

export function tableFilterDisplayValue(filter) {
  return isExactTableFilter(filter) ? filter.slice(EXACT_VALUE_PREFIX.length) : String(filter ?? '')
}

// null means that a complete small distinct-value set is not available.
// Stop at the eleventh distinct value, independently of row count or pagination.
export function buildTableFilterOptions(rows, getValue) {
  if (!Array.isArray(rows) || typeof getValue !== 'function') return null
  const options = new Map()
  for (const row of rows) {
    const raw = getValue(row)
    const empty = isEmptyTableCell(raw)
    const label = empty ? 'Leeg' : String(raw).trim()
    const value = empty ? '=leeg' : EXACT_VALUE_PREFIX + label
    const key = empty ? '=leeg' : EXACT_VALUE_PREFIX + normalizeTableFilterText(raw)
    if (!options.has(key)) options.set(key, { value, label })
    if (options.size > TABLE_FILTER_DROPDOWN_LIMIT) return null
  }
  return options.size ? [...options.values()].sort((a, b) => a.label.localeCompare(b.label, 'nl', { numeric: true })) : null
}

export function matchesTableFilter(value, filter) {
  if (isExactTableFilter(filter)) return !isEmptyTableCell(value) && normalizeTableFilterText(value) === normalizeTableFilterText(tableFilterDisplayValue(filter))
  const term = normalizeTableFilterText(filter)
  if (!term) return true
  if (term === '=leeg') return isEmptyTableCell(value)
  if (term === '=nietleeg') return !isEmptyTableCell(value)
  return normalizeTableFilterText(value).includes(term)
}
