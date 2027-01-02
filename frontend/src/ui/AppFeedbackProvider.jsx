import SelectField from './SelectField.jsx'
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import Button from './Button'
import { acknowledgeFeedback, feedbackDismissMode, isTransientFeedback, requiresFeedbackAcknowledgement, selectNextFeedback, transientFeedbackDuration } from './feedbackPolicy.js'

const AppFeedbackContext = createContext(null)
const MOBILE_FEEDBACK_MEDIA_QUERY = '(max-width: 720px)'

function useMobileFeedbackViewport() {
  const [isMobileViewport, setIsMobileViewport] = useState(() => (
    typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia(MOBILE_FEEDBACK_MEDIA_QUERY).matches
  ))

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return undefined
    const media = window.matchMedia(MOBILE_FEEDBACK_MEDIA_QUERY)
    const sync = () => setIsMobileViewport(media.matches)
    sync()
    media.addEventListener?.('change', sync)
    return () => media.removeEventListener?.('change', sync)
  }, [])

  return isMobileViewport
}

function normalizeVariant(variant) {
  const value = String(variant || '').trim().toLowerCase()
  if (['success', 'warning', 'error', 'info', 'progress'].includes(value)) return value
  return 'info'
}

function titleForVariant(variant) {
  if (variant === 'success') return 'Gelukt'
  if (variant === 'warning') return 'Let op'
  if (variant === 'error') return 'Melding'
  if (variant === 'progress') return 'Bezig met verwerken'
  return 'Informatie'
}

function classNameForVariant(variant) {
  if (variant === 'error') return 'rz-inline-feedback rz-inline-feedback--error'
  if (variant === 'warning') return 'rz-inline-feedback rz-inline-feedback--warning'
  if (variant === 'success' || variant === 'progress') return 'rz-inline-feedback rz-inline-feedback--success'
  return 'rz-inline-feedback'
}

function ariaLiveForVariant(variant) {
  return variant === 'error' || variant === 'warning' ? 'assertive' : 'polite'
}

function normalizeFeedback(input) {
  if (!input) return null
  const variant = normalizeVariant(input.variant)
  const rawMessage = String(input.message || '').trim()
  const message = rawMessage === 'Bon is goedgekeurd voor Uitpakken.'
    ? 'Bon is goedgekeurd.'
    : rawMessage
  const detail = String(input.detail || '').trim()
  const technicalDetail = String(input.technicalDetail || '').trim()
  const title = String(input.title || titleForVariant(variant)).trim()
  if (!title && !message && !detail && !technicalDetail) return null

  return {
    ...input,
    id: input.id || `${Date.now()}-${Math.random().toString(36).slice(2)}`,
    variant,
    title,
    message,
    detail,
    technicalDetail,
    dismissMode: feedbackDismissMode({ ...input, variant }),
    testId: input.testId || `app-feedback-${variant}`,
    progress: Number.isFinite(Number(input.progress))
      ? Math.max(0, Math.min(100, Number(input.progress)))
      : null,
    showTechnicalToggle: Boolean(input.showTechnicalToggle && technicalDetail),
    comparisonRows: Array.isArray(input.comparisonRows) ? input.comparisonRows
      .map((row) => ({
        system: String(row?.system || ''),
        leftName: String(row?.leftName || ''),
        leftValue: String(row?.leftValue || ''),
        rightName: String(row?.rightName || ''),
        rightValue: String(row?.rightValue || ''),
      })).filter((row) => row.system && row.leftValue && row.rightValue) : [],
    inputFields: Array.isArray(input.inputFields)
      ? input.inputFields
        .map((field) => ({
          name: String(field?.name || '').trim(),
          label: String(field?.label || '').trim(),
          type: String(field?.type || 'text').trim() || 'text',
          value: String(field?.value ?? ''),
          placeholder: String(field?.placeholder || ''),
          options: Array.isArray(field?.options) ? field.options.map((option) => ({
            value: String(option?.value || ''),
            label: String(option?.label || ''),
          })).filter((option) => option.value && option.label) : [],
          required: Boolean(field?.required),
          // Optional exact-match gate for irreversible confirmations. Other inputs keep their existing behavior.
          matchValue: typeof field?.matchValue === 'string' ? field.matchValue : null,
          autoFocus: Boolean(field?.autoFocus),
        }))
        .filter((field) => field.name && field.label)
      : [],
    primaryActionLabel: String(input.primaryActionLabel || 'Opslaan').trim() || 'Opslaan',
    secondaryActionLabel: String(input.secondaryActionLabel || '').trim(),
    onPrimaryAction: typeof input.onPrimaryAction === 'function' ? input.onPrimaryAction : null,
    onSecondaryAction: typeof input.onSecondaryAction === 'function' ? input.onSecondaryAction : null,
  }
}

export function AppFeedbackProvider({ children }) {
  const [feedback, setFeedback] = useState(null)
  const [isTechnicalOpen, setIsTechnicalOpen] = useState(false)
  const [fieldValues, setFieldValues] = useState({})
  const [actionError, setActionError] = useState('')
  const [isActionPending, setIsActionPending] = useState(false)
  const lastFeedbackRef = useRef({ signature: '', at: 0 })
  const mobileFeedbackViewport = useMobileFeedbackViewport()

  const dismissFeedback = useCallback(() => {
    setFeedback((current) => requiresFeedbackAcknowledgement(current) ? current : null)
    setIsTechnicalOpen(false)
    setFieldValues({})
    setActionError('')
    setIsActionPending(false)
  }, [])

  const acknowledgeCurrentFeedback = useCallback(() => {
    setFeedback(acknowledgeFeedback)
    setIsTechnicalOpen(false)
    setFieldValues({})
    setActionError('')
    setIsActionPending(false)
  }, [])

  const dismissFeedbackIfKey = useCallback((key) => {
    // A page may only dismiss the feedback it owns, not another page's alert.
    setFeedback((current) => current?.key === key && !requiresFeedbackAcknowledgement(current) ? null : current)
  }, [])

  const showFeedback = useCallback((nextFeedback) => {
    const normalized = normalizeFeedback(nextFeedback)
    if (!normalized) return

    const hasExplicitAction = Boolean(normalized.onPrimaryAction || normalized.onSecondaryAction)
    const dedupeMs = Number.isFinite(Number(nextFeedback?.dedupeMs))
      ? Number(nextFeedback.dedupeMs)
      : (hasExplicitAction ? 0 : 1500)
    const signature = String(
      nextFeedback?.key
      || [
        normalized.variant,
        normalized.title,
        normalized.message,
        normalized.detail,
        normalized.technicalDetail,
      ].join('|')
    )
    const now = Date.now()
    const last = lastFeedbackRef.current || { signature: '', at: 0 }

    if (last.signature === signature && now - Number(last.at || 0) < dedupeMs) return

    lastFeedbackRef.current = { signature, at: now }
    setFeedback((current) => selectNextFeedback(current, { ...normalized, signature }))
  }, [])

  useEffect(() => {
    setIsTechnicalOpen(false)
    setActionError('')
    setIsActionPending(false)
    setFieldValues(Object.fromEntries((feedback?.inputFields || []).map((field) => [field.name, field.value])))
  }, [feedback?.id])

  useEffect(() => {
    const duration = transientFeedbackDuration(feedback)
    if (!feedback || duration <= 0) return undefined
    const timer = window.setTimeout(dismissFeedback, duration)
    return () => window.clearTimeout(timer)
  }, [feedback, dismissFeedback])

  const value = useMemo(() => ({
    feedback,
    showFeedback,
    dismissFeedback,
    dismissFeedbackIfKey,
  }), [feedback, showFeedback, dismissFeedback, dismissFeedbackIfKey])

  return (
    <AppFeedbackContext.Provider value={value}>
      {children}
      <AppFeedbackDialog
        feedback={feedback}
        isTechnicalOpen={isTechnicalOpen}
        fieldValues={fieldValues}
        actionError={actionError}
        isActionPending={isActionPending}
        onFieldChange={(name, value) => {
          setFieldValues((current) => ({ ...current, [name]: value }))
          setActionError('')
        }}
        onToggleTechnical={() => setIsTechnicalOpen((current) => !current)}
        onDismiss={acknowledgeCurrentFeedback}
        onPrimaryAction={async () => {
          if (!feedback) return

          const missingField = (feedback.inputFields || []).find(
            (field) => field.required && !String(fieldValues[field.name] || '').trim(),
          )

          if (missingField) {
            setActionError(`Vul ${missingField.label.toLowerCase()} in.`)
            return
          }

          const unmatchedField = (feedback.inputFields || []).find(
            (field) => field.matchValue !== null
              && String(fieldValues[field.name] ?? '') !== field.matchValue,
          )
          if (unmatchedField) {
            setActionError(`Typ de bevestiging bij ${unmatchedField.label.toLowerCase()} exact over.`)
            return
          }

          setIsActionPending(true)
          setActionError('')

          try {
            const result = await feedback.onPrimaryAction?.({ ...fieldValues })
            if (result !== false) {
              // Never dismiss a success/error feedback that the action just displayed.
              setFeedback((current) => current?.id === feedback.id ? null : current)
            }
          } catch (error) {
            setActionError(
              String(error?.message || '').trim()
              || 'De gegevens konden niet worden opgeslagen.',
            )
          } finally {
            setIsActionPending(false)
          }
        }}
        mobileFeedbackViewport={mobileFeedbackViewport}
        onSecondaryAction={async () => {
          try {
            await feedback?.onSecondaryAction?.()
          } finally {
            setFeedback((current) => current?.id === feedback?.id ? null : current)
          }
        }}
      />
    </AppFeedbackContext.Provider>
  )
}

export function useAppFeedback() {
  const context = useContext(AppFeedbackContext)
  if (!context) {
    throw new Error('useAppFeedback moet binnen AppFeedbackProvider worden gebruikt.')
  }
  return context
}

function AppFeedbackDialog({
  feedback,
  isTechnicalOpen = false,
  fieldValues = {},
  actionError = '',
  isActionPending = false,
  onFieldChange,
  onToggleTechnical,
  onDismiss,
  mobileFeedbackViewport = false,
  onPrimaryAction,
  onSecondaryAction,
}) {
  if (!feedback) return null

  const {
    variant,
    title,
    message,
    detail,
    technicalDetail,
    dismissMode,
    testId,
    progress,
    showTechnicalToggle,
    comparisonRows,
    inputFields,
    primaryActionLabel,
    secondaryActionLabel,
    onPrimaryAction: hasPrimaryAction,
  } = feedback

  const mobileTransient = mobileFeedbackViewport && isTransientFeedback(feedback)
  // Action prompts must be opaque: the informational feedback class does not
  // provide a background, allowing the page to show through the dialog.
  // Passive notifications keep their existing compact bottom-bar treatment.
  const interactiveDialog = !mobileTransient || variant === 'error' || Boolean(hasPrimaryAction || feedback.onSecondaryAction || inputFields?.length)
  const canDismissWithOk = dismissMode !== 'blocked'
  const canDismissOutside = variant !== 'error' && !requiresFeedbackAcknowledgement(feedback) && dismissMode === 'outside-or-ok'
  const hasUnmatchedConfirmation = (inputFields || []).some(
    (field) => field.matchValue !== null
      && String(fieldValues[field.name] ?? '') !== field.matchValue,
  )

  function dismiss() {
    if (dismissMode === 'blocked') return
    onDismiss?.()
  }

  function handleOverlayMouseDown(event) {
    // Voorkomt dat de browser focus uit het onderliggende invoerveld trekt
    // voordat de gebruiker bewust op OK klikt.
    if (event.target === event.currentTarget) event.preventDefault()
  }

  return (
    <div
      data-testid={`${testId}-overlay`}
      aria-live={ariaLiveForVariant(variant)}
      role="presentation"
      onMouseDown={handleOverlayMouseDown}
      onClick={() => { if (canDismissOutside) dismiss() }}
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 10000,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '24px',
        background: 'rgba(16, 24, 40, 0.38)',
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${testId}-title`}
        className={classNameForVariant(variant)}
        data-testid={testId}
        data-feedback-transient={mobileTransient ? 'true' : 'false'}
        onMouseDown={(event) => event.stopPropagation()}
        onClick={(event) => {
          event.stopPropagation()
          if (mobileTransient) dismiss()
        }}
        style={{
          width: 'min(560px, 100%)',
          maxHeight: 'calc(100vh - 48px)',
          overflow: 'auto',
          display: 'grid',
          gap: '14px',
          boxShadow: '0 24px 64px rgba(16, 24, 40, 0.28)',
          fontSize: '18px',
          lineHeight: 1.45,
          fontWeight: 700,
          ...(interactiveDialog ? {
            background: '#FFFFFF',
            color: '#1A1A1A',
            border: '1px solid #D0D5DD',
            borderRadius: '12px',
            padding: '20px 24px',
          } : {}),
        }}
      >
        <div style={{ display: 'grid', gap: '8px' }}>
          {title ? (
            <div
              id={`${testId}-title`}
              style={{
                fontSize: '22px',
                lineHeight: 1.3,
                fontWeight: 800,
              }}
            >
              {title}
            </div>
          ) : null}
          {message ? (
            <div
              style={{
                fontSize: '18px',
                lineHeight: 1.45,
                fontWeight: 600,
              }}
            >
              {message}
            </div>
          ) : null}
          {detail ? (
            <div
              style={{
                color: '#344054',
                fontSize: '18px',
                lineHeight: 1.45,
                fontWeight: 500,
              }}
            >
              {detail}
            </div>
          ) : null}
        </div>

        {comparisonRows?.length ? (
          <div data-testid={`${testId}-comparison`} style={{ display: 'grid', gap: '14px' }}>
            {comparisonRows.map((row, index) => (
              <div key={`${row.system}-${index}`} style={{ display: 'grid', gap: '7px' }}>
                <strong style={{ fontSize: '16px' }}>{row.system}</strong>
                <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: '8px' }}>
                  {[{ name: row.leftName, value: row.leftValue },
                    { name: row.rightName, value: row.rightValue }].map((side, sideIndex) => (
                    <div key={sideIndex} style={{
                      border: '1px solid #D0D5DD', borderRadius: '8px',
                      padding: '10px', minWidth: 0, overflowWrap: 'anywhere',
                    }}>
                      <div style={{ fontSize: '13px', color: '#475467', fontWeight: 600 }}>
                        {sideIndex === 0 ? 'Artikel links' : 'Artikel rechts'}: {side.name}
                      </div>
                      <div style={{ fontSize: '15px', fontWeight: 600, marginTop: '5px' }}>{side.value}</div>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        ) : null}

        {inputFields?.length ? (
          <div style={{ display: 'grid', gap: '12px' }}>
            {inputFields.map((field) => (
              <label
                key={field.name}
                style={{
                  display: 'grid',
                  gap: '6px',
                  color: '#1A1A1A',
                  fontSize: '18px',
                  lineHeight: 1.4,
                  fontWeight: 500,
                }}
              >
                <span>
                  {field.label}
                  {field.required ? ' *' : ''}
                </span>
                {field.type === 'select' ? (
                  <SelectField
                    className="rz-input"
                    value={fieldValues[field.name] ?? ''}
                    required={field.required}
                    autoFocus={field.autoFocus}
                    disabled={isActionPending}
                    onChange={(event) => onFieldChange?.(field.name, event.target.value)}
                    data-testid={`${testId}-field-${field.name}`}
                    style={{ minHeight: '48px', padding: '10px 12px', fontSize: '16px', width: '100%' }}
                  >
                    <option value="">{field.placeholder || "Maak een keuze"}</option>
                    {field.options.map((option) => (
                      <option key={option.value} value={option.value}>{option.label}</option>
                    ))}
                  </SelectField>
                ) : (
                  <input
                    className="rz-input"
                    type={field.type}
                    value={fieldValues[field.name] ?? ''}
                    placeholder={field.placeholder}
                    required={field.required}
                    autoFocus={field.autoFocus}
                    disabled={isActionPending}
                    onChange={(event) => onFieldChange?.(field.name, event.target.value)}
                    data-testid={`${testId}-field-${field.name}`}
                    style={{
                      minHeight: '48px',
                      padding: '10px 12px',
                      fontSize: '18px',
                      lineHeight: 1.4,
                      fontWeight: 400,
                    }}
                  />
                )}
              </label>
            ))}
          </div>
        ) : null}

        {actionError ? (
          <div
            role="alert"
            data-testid={`${testId}-action-error`}
            style={{
              border: '1px solid #FDA29B',
              borderRadius: '8px',
              background: '#FFFBFA',
              color: '#B42318',
              padding: '10px 12px',
              fontSize: '13px',
              fontWeight: 600,
            }}
          >
            {actionError}
          </div>
        ) : null}

        {variant === 'progress' && progress === null ? (
          <progress aria-label="Voortgang van verwerking" style={{ width: '100%', accentColor: 'var(--color-ui-primary)' }} />
        ) : null}

        {variant === 'progress' && progress !== null ? (
          <div style={{ display: 'grid', gap: '6px' }}>
            <div style={{ height: '8px', borderRadius: '999px', background: '#E4E7EC', overflow: 'hidden' }}>
              <div
                style={{
                  height: '100%',
                  width: `${progress}%`,
                  borderRadius: '999px',
                  background: 'var(--color-ui-primary)',
                  transition: 'width 180ms ease',
                }}
              />
            </div>
            <div style={{ fontSize: '12px', color: '#344054', fontWeight: 500 }}>{progress}%</div>
          </div>
        ) : null}

        {showTechnicalToggle ? (
          <div style={{ display: 'grid', gap: '8px' }}>
            <Button
              type="button"
              variant="secondary"
              onClick={onToggleTechnical}
              data-testid="app-feedback-technical-toggle"
              style={{ width: 'fit-content' }}
            >
              {isTechnicalOpen ? 'Verberg technische foutmelding' : 'Toon technische foutmelding'}
            </Button>

            {isTechnicalOpen ? (
              <pre
                data-testid="app-feedback-technical-details"
                style={{
                  whiteSpace: 'pre-wrap',
                  margin: 0,
                  padding: '12px',
                  borderRadius: '10px',
                  border: '1px solid #FDA29B',
                  background: '#FFFBFA',
                  color: '#7A271A',
                  fontSize: '12px',
                  maxHeight: '260px',
                  overflow: 'auto',
                  fontWeight: 500,
                }}
              >
                {technicalDetail}
              </pre>
            ) : null}
          </div>
        ) : null}

        {inputFields?.length || hasPrimaryAction ? (
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', flexWrap: 'wrap' }}>
            {secondaryActionLabel ? (
              <Button
                type="button"
                variant="secondary"
                onClick={onSecondaryAction}
                disabled={isActionPending}
                data-testid={`${testId}-secondary-button`}
              >
                {secondaryActionLabel}
              </Button>
            ) : null}
            <Button
              type="button"
              variant="primary"
              onClick={onPrimaryAction}
              disabled={isActionPending || hasUnmatchedConfirmation}
              data-testid={`${testId}-primary-button`}
              style={{
                minHeight: '44px',
                padding: '10px 18px',
                fontSize: '16px',
                lineHeight: 1.3,
              }}
            >
              {isActionPending ? `${primaryActionLabel}...` : primaryActionLabel}
            </Button>
          </div>
        ) : canDismissWithOk && !mobileTransient ? (
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
            <Button
              type="button"
              variant="primary"
              onClick={dismiss}
              data-testid={`${testId}-ok-button`}
            >
              OK
            </Button>
          </div>
        ) : null}
      </div>
    </div>
  )
}
