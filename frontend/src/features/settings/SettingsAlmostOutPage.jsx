import SelectField from '../../ui/SelectField.jsx'
import { useEffect, useMemo, useState } from 'react'
import { useBlocker } from 'react-router-dom'
import AppShell from '../../app/AppShell'
import Card from '../../ui/Card'
import Button from '../../ui/Button'
import Input from '../../ui/Input'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import {
  ALMOST_OUT_POLICY_OPTIONS,
  ALMOST_OUT_POLICY_MODES,
  fetchAlmostOutSettings,
  saveAlmostOutSettings,
  savePredictionTerm,
  isValidPredictionDays,
} from './services/almostOutSettingsService'

function stableStringify(value) {
  if (Array.isArray(value)) return `[${value.map(stableStringify).join(',')}]`
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${stableStringify(value[key])}`).join(',')}}`
  }
  return JSON.stringify(value)
}

export default function SettingsAlmostOutPage() {
  const [predictionEnabled, setPredictionEnabled] = useState(false)
  const [predictionDays, setPredictionDays] = useState('7')
  const [shoppingDays, setShoppingDays] = useState('0')
  const [policyMode, setPolicyMode] = useState(ALMOST_OUT_POLICY_MODES.ADVISORY)
  const [canEdit, setCanEdit] = useState(false)
  const [canEditPredictionDays, setCanEditPredictionDays] = useState(false)
  const [isLoading, setIsLoading] = useState(true)
  const [isSaving, setIsSaving] = useState(false)
  const { showFeedback } = useAppFeedback()
  const [lastSavedSnapshot, setLastSavedSnapshot] = useState('')
  const [showLeaveModal, setShowLeaveModal] = useState(false)

  useEffect(() => {
    let cancelled = false
    fetchAlmostOutSettings()
      .then((settings) => {
        if (cancelled) return
        setPredictionEnabled(Boolean(settings.predictionEnabled))
        setPredictionDays(String(settings.predictionDays ?? 0))
        setShoppingDays(String(settings.shoppingDays ?? 0))
        setPolicyMode(settings.policyMode || ALMOST_OUT_POLICY_MODES.ADVISORY)
        setCanEdit(Boolean(settings.isHouseholdAdmin))
        setCanEditPredictionDays(Boolean(settings.canEditPredictionDays))
      })
      .catch((error) => {
        if (cancelled) return
        showFeedback({ variant: 'error', message: error?.message || 'De instellingen voor Bijna op konden niet worden geladen.' })
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [showFeedback])

  const currentSettings = useMemo(() => ({
    predictionEnabled: Boolean(predictionEnabled),
    predictionDays: Math.max(0, Number(predictionDays) || 0),
    shoppingDays: Math.max(0, Number(shoppingDays) || 0),
    policyMode,
  }), [predictionEnabled, predictionDays, shoppingDays, policyMode])
  const currentSnapshot = useMemo(() => stableStringify(currentSettings), [currentSettings])
  const isDirty = !isLoading && !!lastSavedSnapshot && currentSnapshot !== lastSavedSnapshot
  const blocker = useBlocker(isDirty)

  useEffect(() => {
    if (!isLoading && !lastSavedSnapshot) {
      setLastSavedSnapshot(currentSnapshot)
    }
  }, [isLoading, lastSavedSnapshot, currentSnapshot])

  useEffect(() => {
    if (blocker.state === 'blocked') setShowLeaveModal(true)
  }, [blocker.state])

  useEffect(() => {
    function handleBeforeUnload(event) {
      if (!isDirty) return
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handleBeforeUnload)
    return () => window.removeEventListener('beforeunload', handleBeforeUnload)
  }, [isDirty])

  async function handleSave() {
    if (!isValidPredictionDays(predictionDays)) {
      showFeedback({ variant: 'error', message: 'Voorspeltermijn moet een heel niet-negatief aantal dagen zijn.' })
      return false
    }
    const days = Number(shoppingDays)
    if (!Number.isInteger(days) || days < 0 || days > 365) {
      showFeedback({ variant: 'error', message: 'Vul een heel aantal dagen tussen 0 en 365 in.' })
      return false
    }
    setIsSaving(true)
    try {
      const saved = canEdit ? await saveAlmostOutSettings({
        predictionEnabled,
        predictionDays: Math.max(0, Number(predictionDays) || 0),
        shoppingDays: days,
        policyMode,
      }) : await savePredictionTerm(Number(predictionDays))
      const nextSettings = {
        predictionEnabled: Boolean(saved.predictionEnabled),
        predictionDays: Math.max(0, Number(saved.predictionDays) || 0),
        shoppingDays: Math.max(0, Number(saved.shoppingDays) || 0),
        policyMode: saved.policyMode || ALMOST_OUT_POLICY_MODES.ADVISORY,
      }
      setPredictionEnabled(nextSettings.predictionEnabled)
      setPredictionDays(String(nextSettings.predictionDays))
      setShoppingDays(String(nextSettings.shoppingDays))
      setPolicyMode(nextSettings.policyMode)
      setLastSavedSnapshot(stableStringify(nextSettings))
      return true
    } catch (error) {
      showFeedback({ variant: 'error', message: error?.message || 'Opslaan is niet gelukt.' })
      return false
    } finally {
      setIsSaving(false)
    }
  }

  async function handleSaveAndLeave() {
    const ok = await handleSave()
    if (!ok) return
    setShowLeaveModal(false)
    if (blocker.state === 'blocked') blocker.proceed()
  }

  function handleLeaveWithoutSaving() {
    setShowLeaveModal(false)
    if (blocker.state === 'blocked') blocker.proceed()
  }

  function handleStay() {
    setShowLeaveModal(false)
    if (blocker.state === 'blocked') blocker.reset()
  }

  return (
    <AppShell title="Instellingen" showExit={false}>
      <div data-testid="settings-almost-out-page">
        <Card>
          <div style={{ display: 'grid', gap: '18px' }}>
            <div>
              <h2 style={{ margin: '0 0 8px 0', fontSize: '20px' }}>Bijna op voorspelling</h2>
              <p style={{ margin: 0, color: '#667085' }}>
                Stel in wanneer jullie weer boodschappen doen. Bijna op houdt rekening met artikelen die naar verwachting vóór dat moment opraken en blijft de ingestelde minimumvoorraad bewaken.
              </p>
              {!isLoading && !canEdit ? (
                <p style={{ margin: '8px 0 0 0', color: '#b54708', fontWeight: 600 }}>
                  Je kunt de voorspeltermijn wijzigen. De overige instellingen zijn alleen-lezen.
                </p>
              ) : null}
            </div>

            <div style={{ display: 'grid', gap: 8 }}>
              <Input
                label="Over hoeveel dagen ga je boodschappen doen?"
                type="number"
                min="0"
                max="365"
                step="1"
                value={shoppingDays}
                onChange={(event) => {
                                setShoppingDays(event.target.value)
                }}
                disabled={!canEdit || isSaving}
                data-testid="almost-out-shopping-days"
                placeholder="Bijvoorbeeld: 3"
              />
              <p style={{ margin: 0, color: '#667085' }}>
                0 betekent: geen vaste boodschappendatum. Met een andere waarde kijkt Inhuis tot jullie volgende winkelbezoek vooruit. Zonder voldoende aankoopgeschiedenis blijft de minimumvoorraad leidend.
              </p>
            </div>

            <div className="rz-automation-setting-card">
              <div className="rz-automation-setting-copy">
                <div className="rz-automation-setting-title">Extra voorspelling naast je winkelplanning</div>
                <div className="rz-automation-setting-text">Kijk ook buiten het volgende winkelbezoek vooruit op basis van eerdere aankopen. De langste van beide termijnen wordt gebruikt.</div>
              </div>
              <label style={{ display: 'flex', alignItems: 'center', gap: 10, color: '#0f172a', fontWeight: 600 }}>
                <input
                  type="checkbox"
                  style={{ accentColor: 'var(--color-ui-primary)', width: 16, height: 16 }}
                  checked={predictionEnabled}
                  onChange={(event) => {
                                      setPredictionEnabled(event.target.checked)
                  }}
                  disabled={!canEdit || isSaving}
                  data-testid="almost-out-prediction-enabled"
                />
                Ingeschakeld
              </label>
            </div>

            <div style={{ display: 'grid', gap: '16px', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))' }}>
              <Input
                label="Voorspeltermijn (dagen)"
                type="number"
                min="0"
                step="1"
                value={predictionDays}
                onChange={(event) => {
                                setPredictionDays(event.target.value)
                }}
                disabled={!canEditPredictionDays || isSaving}
                data-testid="almost-out-prediction-days"
                placeholder="Bijvoorbeeld: 7"
              />

              <label className="rz-input-field">
                <div className="rz-label">Regel prioriteit</div>
                <SelectField
                  className="rz-input"
                  value={policyMode}
                  onChange={(event) => {
                                      setPolicyMode(event.target.value)
                  }}
                  disabled={!canEdit || isSaving}
                  data-testid="almost-out-policy-mode"
                >
                  {ALMOST_OUT_POLICY_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                  ))}
                </SelectField>
              </label>
            </div>

            <Card>
              <div style={{ display: 'grid', gap: 10 }}>
                <div style={{ fontWeight: 600 }}>Toelichting beleidsmodi</div>
                {ALMOST_OUT_POLICY_OPTIONS.map((option) => (
                  <div key={option.value} style={{ display: 'grid', gap: 4 }}>
                    <div style={{ fontWeight: 600 }}>{option.label}</div>
                    <div style={{ color: '#667085' }}>{option.description}</div>
                  </div>
                ))}
              </div>
            </Card>

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '12px', flexWrap: 'wrap' }}>
              <div />
              <div className="rz-save-cluster">
                <Button onClick={handleSave} disabled={isSaving || (!canEdit && !canEditPredictionDays) || isLoading} data-testid="almost-out-settings-save">
                  {isSaving ? 'Opslaan…' : 'Opslaan'}
                </Button>
              </div>
            </div>
          </div>
        </Card>

        {showLeaveModal ? (
          <div className="rz-modal-backdrop" role="presentation">
            <div className="rz-modal-card" role="dialog" aria-modal="true" aria-labelledby="leave-almost-out-settings-title">
              <h3 id="leave-almost-out-settings-title" className="rz-modal-title">Wijzigingen niet opgeslagen</h3>
              <p className="rz-modal-text">Je hebt wijzigingen aangebracht die nog niet zijn opgeslagen.</p>
              <div className="rz-modal-actions">
                <Button variant="secondary" onClick={handleStay}>Blijven</Button>
                <Button variant="secondary" onClick={handleLeaveWithoutSaving}>Niet opslaan</Button>
                <Button onClick={handleSaveAndLeave} disabled={isSaving}>{isSaving ? 'Opslaan…' : 'Opslaan en doorgaan'}</Button>
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </AppShell>
  )
}
