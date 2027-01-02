// Central DataTable filter terms. Only the complete reserved token is special;
// a normal (including '=') query continues using case-insensitive contains.
export const TABLE_FILTER_DROPDOWN_LIMIT = 10
const EXACT_VALUE_PREFIX = '=waarde:'
// A dropdown's empty choice belongs to the displayed option values, unlike
// the existing typed =leeg query which retains its original filter semantics.
export const EMPTY_DROPDOWN_VALUE = '=leeg:keuze'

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
  return filter === EMPTY_DROPDOWN_VALUE || (typeof filter === 'string' && filter.startsWith(EXACT_VALUE_PREFIX))
}

export function tableFilterDisplayValue(filter) {
  if (filter === EMPTY_DROPDOWN_VALUE) return '=leeg'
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
    const rawLabel = String(raw ?? '').trim()
    const value = empty ? EMPTY_DROPDOWN_VALUE : EXACT_VALUE_PREFIX + rawLabel
    const label = tableFilterOptionLabel(value)
    const key = empty ? EMPTY_DROPDOWN_VALUE : EXACT_VALUE_PREFIX + normalizeTableFilterText(raw)
    if (!options.has(key)) options.set(key, { value, label })
    if (options.size > TABLE_FILTER_DROPDOWN_LIMIT) return null
  }
  if (!options.size) return null
  // Leeg is always a selectable predicate; only observed values determine
  // the threshold. In particular a complete nonempty set may return zero rows.
  if (!options.has(EMPTY_DROPDOWN_VALUE)) {
    options.set(EMPTY_DROPDOWN_VALUE, { value: EMPTY_DROPDOWN_VALUE, label: 'Leeg' })
  }
  return [...options.values()].sort((a, b) => {
    if (a.value === EMPTY_DROPDOWN_VALUE) return -1
    if (b.value === EMPTY_DROPDOWN_VALUE) return 1
    return a.label.localeCompare(b.label, 'nl', { numeric: true })
  })
}

export function tableFilterOptionLabel(filter) {
  if (filter === EMPTY_DROPDOWN_VALUE) return 'Leeg'
  const label = tableFilterDisplayValue(filter)
  return isExactTableFilter(filter) && normalizeTableFilterText(label) === 'leeg' ? `${label} (tekstwaarde)` : label
}

export function matchesTableFilter(value, filter) {
  if (filter === EMPTY_DROPDOWN_VALUE) return isEmptyTableCell(value)
  if (isExactTableFilter(filter)) return !isEmptyTableCell(value) && normalizeTableFilterText(value) === normalizeTableFilterText(tableFilterDisplayValue(filter))
  const term = normalizeTableFilterText(filter)
  if (!term) return true
  if (term === '=leeg') return isEmptyTableCell(value)
  if (term === '=nietleeg') return !isEmptyTableCell(value)
  return normalizeTableFilterText(value).includes(term)
}
