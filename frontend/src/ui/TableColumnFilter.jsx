import Select from './Select.jsx'
import { EMPTY_DROPDOWN_VALUE, buildTableFilterOptions, tableFilterDisplayValue, tableFilterOptionLabel } from './dataTableFilter.js'

// Use the same control in DataTable and specialized tables, including mobile.
// rows must be the full unfiltered result set, never just the rendered page.
export default function TableColumnFilter({
  rows = null,
  optionValues = undefined,
  formatOptionLabel = null,
  getValue,
  value = '',
  onChange,
  placeholder = 'Filter',
  ariaLabel,
  className = 'rz-input rz-inline-input',
}) {
  const options = optionValues === undefined ? buildTableFilterOptions(rows, getValue) : buildTableFilterOptions(optionValues, (item) => item)
  if (options) {
    const choices = [{ value: '', label: placeholder }, ...options.map((option) => formatOptionLabel && option.value.startsWith('=waarde:') ? { ...option, label: formatOptionLabel(option.label) } : option)]
    // Preserve an existing filter during dataset changes or a return from a detail.
    // Do not silently reinterpret a text query as an exact selection.
    if (value && !choices.some((option) => option.value === value)) {
      const label = tableFilterOptionLabel(value)
      choices.push({ value, label: formatOptionLabel && value.startsWith('=waarde:') ? formatOptionLabel(label) : label })
    }
    return (
      <Select
        value={value}
        onChange={onChange}
        options={choices}
        persistentOptionValues={['', EMPTY_DROPDOWN_VALUE]}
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
