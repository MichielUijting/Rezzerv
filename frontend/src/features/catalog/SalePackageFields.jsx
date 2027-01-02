import SelectField from '../../ui/SelectField.jsx'
import Button from '../../ui/Button'

export const emptySalePackage = () => ({ units_per_pack: '', amount_per_unit: '', unit: '' })

export function salePackageLabel(packageInfo) {
  if (!packageInfo || packageInfo.state === 'unknown') return 'Onbekend'
  if (packageInfo.state === 'conflict') return 'Aantal of inhoud onduidelijk'
  if (packageInfo.units_per_pack && packageInfo.amount_per_unit && packageInfo.unit) {
    return `${packageInfo.units_per_pack} × ${packageInfo.amount_per_unit} ${packageInfo.unit} (totaal ${packageInfo.total} ${packageInfo.unit})`
  }
  if (packageInfo.total && packageInfo.unit) return `Totaal ${packageInfo.total} ${packageInfo.unit}; aantal onbekend`
  if (packageInfo.units_per_pack) return `${packageInfo.units_per_pack} stuks; inhoud per stuk onbekend`
  return 'Onbekend'
}

// Shared presentation, no unit conversion or product matching in the browser.
export default function SalePackageFields({ value, onChange, disabled = false, hint = null, componentMode = false }) {
  const change = (key, next) => onChange({ ...value, [key]: next })
  return <fieldset disabled={disabled}>
    <legend>Verkoopverpakking bevestigen</legend>
    {hint && hint.state !== 'unknown' ? <p>Bronvoorstel: {salePackageLabel(hint)}</p> : null}
    <p>{componentMode ? 'Barcode moet bij één stuk horen.' : 'Controleer de barcode op deze verpakking, niet die van een losse fles of een doos.'}</p>
    <div className="rz-external-off-manual-form">
      <label className="rz-input-field"><span className="rz-label">{componentMode ? "Aantal per verpakking" : "Aantal per verpakking (bijv. 1, 6, 12)"}</span>
        <input className="rz-input" inputMode="numeric" maxLength={9} value={value.units_per_pack}
          onChange={(event) => change('units_per_pack', event.target.value)} />
      </label>
      <label className="rz-input-field"><span className="rz-label">Inhoud per stuk</span>
        <input className="rz-input" inputMode="decimal" maxLength={20} value={value.amount_per_unit}
          onChange={(event) => change('amount_per_unit', event.target.value)} />
      </label>
      <label className="rz-input-field"><span className="rz-label">Inhoudseenheid</span>
        <SelectField className="rz-input" value={value.unit} onChange={(event) => change('unit', event.target.value)}>
          <option value="">Kies eenheid</option>
          {['ml', 'cl', 'dl', 'l', 'mg', 'g', 'kg', 'stuk'].map((unit) => <option key={unit} value={unit}>{unit}</option>)}
        </SelectField>
      </label>
    </div>
    {!componentMode && <Button type="button" variant="secondary" onClick={() => onChange(null)}>Samenstelling onbekend</Button>}
  </fieldset>
}

export function completeSalePackage(value) {
  return Boolean(value?.units_per_pack.trim() && value.amount_per_unit.trim() && value.unit)
}
