import { Children, isValidElement } from 'react'
import Select from './Select.jsx'

// An adapter for existing controlled form fields that declare their choices as
// JSX. The single Select implementation still owns rendering and interaction.
function optionText(children) {
  return Children.toArray(children).map((child) =>
    isValidElement(child) ? optionText(child.props.children) : String(child)
  ).join('')
}

export default function SelectField({
  children,
  value,
  onChange,
  disabled,
  className = '',
  'aria-label': ariaLabel,
  'aria-labelledby': ariaLabelledby,
  'data-testid': dataTestId,
  required,
  ...triggerProps
}) {
  const options = Children.toArray(children)
    .filter((child) => isValidElement(child) && child.type === 'option')
    .map(({ props }) => ({
      value: String(props.value ?? optionText(props.children)),
      label: props.label ?? optionText(props.children).trim(),
      disabled: props.disabled,
    }))

  return (
    <Select
      value={value}
      onChange={(nextValue) => {
        const target = { value: nextValue }
        onChange?.({ target, currentTarget: target })
      }}
      options={options}
      disabled={disabled}
      className="rz-select-field"
      triggerClassName={className}
      ariaLabel={ariaLabel}
      ariaLabelledby={ariaLabelledby}
      dataTestId={dataTestId}
      triggerProps={{ ...triggerProps, role: 'combobox', 'aria-required': required || undefined }}
    />
  )
}
