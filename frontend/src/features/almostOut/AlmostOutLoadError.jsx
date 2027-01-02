import Button from '../../ui/Button.jsx'

export default function AlmostOutLoadError({ onRetry }) {
  return (
    <div data-testid="almost-out-load-error" style={{ display: 'grid', gap: 8 }}>
      <span>Bijna-op-lijst niet beschikbaar</span>
      <Button type="button" variant="secondary" onClick={onRetry}>Opnieuw proberen</Button>
    </div>
  )
}
