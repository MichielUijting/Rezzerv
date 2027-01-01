import Select from './Select.jsx'
import { buildTableFilterOptions, tableFilterDisplayValue, tableFilterOptionLabel } from './dataTableFilter.js'

// Use the same control in DataTable and specialized tables, including mobile.
// rows must be the full unfiltered result set, never just the rendered page.
export default function TableColumnFilter({
  rows = null,
  getValue,
  value = '',
  onChange,
  placeholder = 'Filter',
  ariaLabel,
  className = 'rz-input rz-inline-input',
}) {
  const options = buildTableFilterOptions(rows, getValue)
  if (options) {
    const choices = [{ value: '', label: placeholder }, ...options]
    // Preserve an existing filter during dataset changes or a return from a detail.
    // Do not silently reinterpret a text query as an exact selection.
    if (value && !choices.some((option) => option.value === value)) {
      choices.push({ value, label: tableFilterOptionLabel(value) })
    }
    return (
      <Select
        value={value}
        onChange={onChange}
        options={choices}
        persistentOptionValues={['']}
        className="rz-table-column-filter"
        triggerClassName={className}
        ariaLabel={ariaLabel}
      />
    )
  }
  return (
    <input
      className={className}
      value={tableFilterDisplayValue(value)}
      onChange={(event) => onChange(event.target.value)}
      placeholder={placeholder}
      aria-label={ariaLabel}
    />
  )
}
