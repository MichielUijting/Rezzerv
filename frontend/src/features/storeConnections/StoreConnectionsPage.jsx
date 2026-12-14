import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { readStoredAuthContext } from '../../lib/authSession.js'
import AppShell from '../../app/AppShell'
import Card from '../../ui/Card'
import Button from '../../ui/Button'
import Input from '../../ui/Input'
import DataTable from '../../ui/DataTable.jsx'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import { fetchJson, normalizeErrorMessage } from '../stores/storeImportShared.jsx'
import {
  LIDL_BOOKMARKLET_VERSION,
  LIDL_HISTORY_URL,
  LIDL_WEB_ORIGIN,
  buildLidlWebBookmarklet,
  buildLidlWebPageScript,
  awaitLidlDurableAck,
} from './lidlWebReceiptBridge.js'
import {
  JUMBO_BOOKMARKLET_VERSION,
  JUMBO_ORDERS_URL,
  JUMBO_POC_FRAGMENT_PREFIX,
  buildJumboPocBookmarklet,
} from './jumboReceiptPocBridge.js'
import { buildUniversalRetailerBookmarklet, mobileBookmarkletSetupKeys, hasMobileBookmarkletSetup, copyRetailerBookmarklet } from './universalRetailerBookmarklet.js'
import { JUMBO_WEB_ORIGIN, buildJumboImportEnvelope } from './jumboReceiptImport.js'
import { jumboDateWindow, stageJumboBatch } from './jumboReceiptBatch.js'
import { snapshotJumboImportContext, jumboImportContextMatches, verifyJumboImportContext, verifyRetailerQueueContext } from './jumboImportContext.js'
import { nativeJumboShell, startNativeJumboTransport } from './nativeJumboTransport.js'
import { startNativeLidlTransport } from './nativeLidlTransport.js'
import { openNativeAhLogin, validNativeAhLoginUrl } from './nativeAhTransport.js'
import { deriveStoreConnectionRows, formatLastSync } from './storeConnectionsModel.js'
import { deriveReceiptConnectionOverview, displayedImportDate, firstImportDate, currentJumboImportPeriod } from './receiptConnectionOverviewModel.js'
import { useMobileAppViewport } from '../../app/mobileViewport.js'
import PicnicAccountResearchPanel from './PicnicAccountResearchPanel.jsx'
import ImportProgress from './ImportProgress.jsx'
import StoreOnboardingSelection from '../onboarding/StoreOnboardingSelection.jsx'
import {
  fetchStoreOnboardingProgress, saveStoreOnboardingSelection,
  saveStoreOnboardingResult, nextStoreForOnboarding, skipStoreForOnboarding, awaitPersonalHistoryCompletion, findResumablePersonalHistory, confirmStoreOnboardingOnce, AutoImportPausedError, awaitHistoricalStockConfirmation, isFinishedStoreResult, describeAhPartial, describeMeasuredImportActivity, describeStockConfirmation,
} from '../onboarding/onboardingStoreConnections.js'
import HistoricalImportProgress from './HistoricalImportProgress.jsx'
import AhImportOutcome, { AH_REASON_LABELS, AH_SOURCE_DIAGNOSTIC_LABELS } from './AhImportOutcome.jsx'
import { hasPendingHistoryWork } from './historicalImportStatusModel.js'
import RetailerBookmarkletHelp from './RetailerBookmarkletHelp.jsx'
import { detectMobileRetailerEnvironment, needsAndroidNativeOnboardingChoice } from './retailerMobileEnvironment.js'
import RetailerReceiptPanel from './RetailerReceiptPanel.jsx'
import { filterOnboardingReceiptStores } from '../onboarding/onboardingStoreConnections.js'
import './receiptConnectionCompact.css'

export default function StoreConnectionsPage({ onboardingMode = false, onFinish = null }) {
  const navigate = useNavigate()
  const { showFeedback, dismissFeedbackIfKey } = useAppFeedback()
  const isMobileViewport = useMobileAppViewport()
  const retailerEnvironment = detectMobileRetailerEnvironment()
  const mobileRetailer = retailerEnvironment.device !== 'desktop'
  const [activeProvider, setActiveProvider] = useState('')
  const expectedLidlWindowRef = useRef(null)
  const expectedJumboWindowRef = useRef(null)
  const jumboBrowserLaunchRef = useRef(null)
  const lidlBrowserLaunchRef = useRef(null)
  const nativeJumboTransportRef = useRef(null)
  const nativeLidlTransportRef = useRef(null)
  const [nativeJumbo, setNativeJumbo] = useState(() => Boolean(nativeJumboShell()))
  // Browser import remains available by explicit choice, but never silently
  // replaces the native pilot route when an Android invitation opened a PWA.
  const [browserOnboardingChosen, setBrowserOnboardingChosen] = useState(false)
  const needsNativeChoice = needsAndroidNativeOnboardingChoice({
    onboardingMode, device: retailerEnvironment.device, native: nativeJumbo,
    browserChosen: browserOnboardingChosen,
  })
  useEffect(() => {
    const refresh = () => setNativeJumbo(Boolean(nativeJumboShell()))
    window.addEventListener('inhuis-native-shell-ready', refresh)
    refresh()
    return () => window.removeEventListener('inhuis-native-shell-ready', refresh)
  }, [])
  const jumboAutomaticRunRef = useRef(null)
  const [storeOnboarding, setStoreOnboardingState] = useState(null)
  // Long-lived browser handlers retain their run and ACK state. Read the latest
  // server-confirmed onboarding state, not the render that installed a listener.
  const storeOnboardingRef = useRef(null)
  const onboardingConfirmationsRef = useRef(new Map())
  const [pendingStoreSelection, setPendingStoreSelection] = useState(null)
  const [storeOnboardingBusy, setStoreOnboardingBusy] = useState(false)
  const [personalImportWaiting, setPersonalImportWaiting] = useState(false)
  const lidlOnboardingQueueIdRef = useRef(null)
  const resumedPersonalRunRef = useRef(new Set())
  const automaticResumeFailedRef = useRef(false)
  const lastStoreAttemptRef = useRef('')
  const nativeAutoOpenedRef = useRef('')
  const [connectionHelpOpen, setConnectionHelpOpen] = useState(() => new URLSearchParams(window.location.search).has('ah'))
  const [latestSyncDates, setLatestSyncDates] = useState({})
  const [historySummary, setHistorySummary] = useState(null)
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyError, setHistoryError] = useState('')
  const [setupHelpStore, setSetupHelpStore] = useState('')
  const [preparedCopy, setPreparedCopy] = useState(null)
  const jumboReturningRef = useRef(String(window.location.hash || '').startsWith(JUMBO_POC_FRAGMENT_PREFIX))
  const ahSyncPageMountedRef = useRef(false)
  const ahLoginNavigatingRef = useRef(false)
  const ahReturnOutcomeRef = useRef(null)
  const lidlImportPageMountedRef = useRef(false)
  const [household, setHousehold] = useState(null)
  const [providers, setProviders] = useState([])
  const [connections, setConnections] = useState([])
  const [isLoading, setIsLoading] = useState(true)
  const [isSaving, setIsSaving] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { if (error) showFeedback({ variant: 'error', message: error }) }, [error, showFeedback])
  const [status, setStatus] = useState('')
  const [editingCode, setEditingCode] = useState('')
  const [cardNumber, setCardNumber] = useState('')
  const [ahConnection, setAhConnection] = useState({ connected: false, persistence: 'encrypted_database' })
  const [ahBusy, setAhBusy] = useState(false)
  const [ahSyncProgress, setAhSyncProgress] = useState('')
  const [ahPhase, setAhPhase] = useState('')
  const [ahCounts, setAhCounts] = useState(null)
  const [ahProgress, setAhProgress] = useState(null)
  const [lidlWebProgress, setLidlWebProgress] = useState('')
  const [lidlPhase, setLidlPhase] = useState('')
  const [lidlCountsView, setLidlCountsView] = useState(null)
  const [lidlTransferProgress, setLidlTransferProgress] = useState(null)
  const [lidlWindow, setLidlWindow] = useState(null)
  const [lidlFrom, setLidlFrom] = useState('')
  const [lidlTo, setLidlTo] = useState('')
  const [lidlWindowSaving, setLidlWindowSaving] = useState(false)
  const [jumboPocProgress, setJumboPocProgress] = useState('')
  const [jumboPhase, setJumboPhase] = useState('')
  const [jumboProgress, setJumboProgress] = useState(null)
  const [jumboPocResult, setJumboPocResult] = useState(null)
  const [jumboImportCandidate, setJumboImportCandidate] = useState(null)
  const [jumboImportBusy, setJumboImportBusy] = useState(false)
  const [jumboFrom, setJumboFrom] = useState(() => firstImportDate())
  const [jumboTo, setJumboTo] = useState(() => {
    const d = new Date()
    return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-')
  })

  const rows = useMemo(
    () => deriveStoreConnectionRows(providers, connections, ahConnection),
    [providers, connections, ahConnection],
  )
  const digitalReceiptRows = useMemo(() => {
    const phases = { ah: ahPhase, jumbo: jumboPhase, lidl: lidlPhase }
    const phaseLabels = {
      waiting: 'Verbinding maken', fetching: 'Bonnen ophalen',
      validating: 'Controleren', importing: 'Verwerken',
      queued: 'Veilig ontvangen',
      completed: 'Afgerond', partial: 'Deels geslaagd', failed: 'Controle nodig',
    }
    const overview = deriveReceiptConnectionOverview(rows, ahConnection, latestSyncDates).map(row => ({
      ...row,
      statusLabel: phaseLabels[phases[row.providerCode]] || row.statusLabel,
    }))
    return onboardingMode ? filterOnboardingReceiptStores(overview) : overview
  }, [rows, ahConnection, latestSyncDates, ahPhase, jumboPhase, lidlPhase, onboardingMode])
  const editingRow = rows.find((row) => row.providerCode === editingCode) || null
  const lidlPeriodUnsaved = Boolean(lidlWindow) && (
    lidlFrom !== (lidlWindow.configured_from_date || lidlWindow.from_date || '') ||
    lidlTo !== (lidlWindow.configured_to_date || '')
  )
  const lidlBookmarklet = useMemo(() => buildLidlWebBookmarklet(window.location.origin), [])
  const jumboPeriodValid = useMemo(() => {
    try {
      jumboDateWindow(jumboFrom, jumboTo)
      return true
    } catch {
      return false
    }
  }, [jumboFrom, jumboTo])
  // One bound browser handshake on every platform; desktop retains its
  // chosen date range and explicit preview/confirmation.
  const universalBookmarklet = useMemo(
    () => buildUniversalRetailerBookmarklet(window.location.origin, lidlBookmarklet),
    [lidlBookmarklet],
  )
  const setupKeys = useMemo(() => mobileBookmarkletSetupKeys(), [])
  const visibleOnboardingSelection = pendingStoreSelection ?? storeOnboarding?.selected ?? []
  const setupBrowserUrl = useMemo(() => {
    const url = new URL(window.location.pathname, window.location.origin)
    if (onboardingMode && ['jumbo', 'lidl'].includes(activeProvider)) url.searchParams.set('inhuis_setup', activeProvider)
    return url.href
  }, [activeProvider, onboardingMode])

  const receiptConnectionColumns = useMemo(() => [
    {
      key: 'providerName',
      header: 'Winkel',
      cellClassName: 'rz-receipt-store-cell',
      width: isMobileViewport ? 90 : 190,
      renderCell: row => <span data-testid={`receipt-connection-name-${row.providerCode}`}>{row.providerName}</span>,
    },
    {
      key: 'action',
      header: 'Status',
      cellClassName: 'rz-receipt-status-cell',
      width: isMobileViewport ? 175 : 230,
      renderCell: row => (
        <span data-testid={`receipt-connection-status-${row.providerCode}`}>
          {row.providerCode === 'aldi' || row.providerCode === 'plus' ? (
            <span
              data-testid={`receipt-connection-unavailable-${row.providerCode}`}
              title="Deze winkelketen biedt geen digitale kassabonnen aan via haar website of klantenpas."
              style={{ color: 'var(--color-ui-primary)', fontWeight: 600 }}
            >Geen koppeling mogelijk</span>
          ) : (
            <Button
              type="button"
              variant={activeProvider === row.providerCode ? 'secondary' : 'primary'}
              data-testid={`receipt-connection-action-${row.providerCode}`}
              disabled={isLoading || personalImportWaiting}
              onClick={() => handleReceiptConnectionAction(row)}
            >
              {row.actionLabel}
            </Button>
          )}
        </span>
      ),
    },
    {
      key: 'lastSyncLabel',
      header: 'Laatst bijgewerkt',
      cellClassName: 'rz-receipt-updated-cell',
      width: isMobileViewport ? 115 : 180,
      renderCell: row => (
        <span
          data-testid={`receipt-connection-updated-${row.providerCode}`}
          title={row.isDefaultImportDate ? 'Nog geen bewezen synchronisatiedatum. De aankoopdatum voor de importperiode staat bij de winkel.' : undefined}
        >
          {row.lastSyncLabel}
        </span>
      ),
    },
  ], [activeProvider, isLoading, isMobileViewport, personalImportWaiting])

  const storeConnectionColumns = useMemo(() => [
    {
      key: 'providerName',
      header: 'Winkel',
      width: 180,
      renderCell: (row) => <span data-testid={`store-connection-name-${row.providerCode}`}>{row.providerName}</span>,
    },
    {
      key: 'typeLabel',
      header: 'Type koppeling',
      width: 190,
      renderCell: (row) => <span data-testid={`store-connection-type-${row.providerCode}`}>{row.typeLabel}</span>,
    },
    {
      key: 'statusLabel',
      header: 'Status',
      width: 130,
      renderCell: (row) => <span data-testid={`store-connection-status-${row.providerCode}`}>{row.statusLabel}</span>,
    },
    {
      key: 'lastSyncLabel',
      header: 'Laatste synchronisatie',
      width: 210,
      renderCell: (row) => <span data-testid={`store-connection-sync-${row.providerCode}`}>{row.lastSyncLabel}</span>,
    },
    {
      key: 'action',
      header: 'Actie',
      width: 210,
      renderCell: (row) => (
        <div>
          <Button
            type="button"
            variant={(row.connectionSource === 'ah_account' && row.statusLabel === 'gekoppeld') || row.connection ? 'secondary' : 'primary'}
            data-testid={`store-connection-action-${row.providerCode}`}
            onClick={() => handleStoreConnectionAction(row)}
            disabled={isLoading || isSaving || row.providerCode === 'aldi'}
          >
            {row.actionLabel}
          </Button>
          <div
            data-testid={`store-connection-ref-${row.providerCode}`}
            style={{ fontSize: 'var(--font-size-ui-body)', marginTop: '6px' }}
          >
            {row.cardNumber || '—'}
          </div>
        </div>
      ),
    },
  ], [isLoading, isSaving])

  async function refreshHistoricalProgress() {
    setHistoryLoading(true)
    try {
      const overview = await fetchJson('/api/receipts/retailers/history-progress')
      setHistorySummary(overview)
      setHistoryError('')
    } catch {
      // Keep any last known counts; never present a failed refresh as zero.
      setHistoryError('De actuele importstatus kon niet worden opgehaald. Probeer Vernieuwen.')
    } finally {
      setHistoryLoading(false)
    }
  }

  async function loadAhStatus(attemptId = '') {
    const data = await fetchJson('/api/receipts/retailers/ah/status' + (attemptId ? '?attempt_id=' + encodeURIComponent(attemptId) : ''))
    setAhConnection(data || { connected: false, persistence: 'encrypted_database' })
    return data
  }

  async function refreshLatestImportDates({ resetPeriods = false } = {}) {
    const response = await fetchJson('/api/receipts/retailers/last-updated')
    const latest = response?.dates || {}
    // These are intentionally independent. Never substitute a purchase
    // checkpoint for a missing successful synchronization timestamp.
    setLatestSyncDates(response?.sync_dates || {})
    if (resetPeriods) {
      setJumboFrom(displayedImportDate(latest.jumbo).day)
      setLidlFrom(displayedImportDate(latest.lidl).day)
    }
    return latest
  }

  async function loadPageData() {
    setIsLoading(true)
    setError('')
    try {
      if (onboardingMode) {
        // Fetch the persisted personal selection first. An unrelated retailer
        // status failure may not be presented as an inactive onboarding.
        const progress = await fetchStoreOnboardingProgress()
        setStoreOnboarding(previous => previous ?? progress)
      }
      const householdData = await fetchJson('/api/household')
      const [providerData, connectionData] = await Promise.all([
        fetchJson('/api/store-providers'),
        Promise.resolve([]), // Digital connections use their own authenticated provider APIs, not legacy household cards.
      ])
      setHousehold(householdData)
      setProviders(providerData)
      setConnections(connectionData)
      await loadAhStatus()
      const windowData = await fetchJson('/api/receipts/retailers/lidl/import-window')
      setLidlWindow(windowData)
      setLidlFrom(windowData.configured_from_date || windowData.from_date || '')
      setLidlTo(windowData.configured_to_date || '')
      try {
        await refreshLatestImportDates({ resetPeriods: true })
      } catch {
        // A temporary read failure must not prevent using Winkelkoppelingen.
        // The previous year's first day remains the conservative initial window.
        setJumboFrom(firstImportDate())
        setLidlFrom(firstImportDate())
      }
    } catch (err) {
      setError(normalizeErrorMessage(err?.message) || 'Winkelkoppelingen konden niet worden geladen.')
    } finally {
      setIsLoading(false)
    }
  }

  function setStoreOnboarding(next) {
    const value = typeof next === 'function' ? next(storeOnboardingRef.current) : next
    storeOnboardingRef.current = value
    setStoreOnboardingState(value)
  }

  async function currentStoreOnboarding() {
    if (!storeOnboardingRef.current) {
      const progress = await fetchStoreOnboardingProgress()
      setStoreOnboarding(previous => previous ?? progress)
    }
    const current = storeOnboardingRef.current
    if (current?.available !== true || !Array.isArray(current.selected) || !current.results) {
      throw new Error('De actuele winkelonboarding kon niet worden gecontroleerd.')
    }
    return current
  }

  function pauseStoreOnboarding() {
    // The selection and acknowledged run remain durable. A retry rereads the
    // platform flag and resumes that exact run, never an implicit opt-out.
    setStoreOnboarding(previous => previous && { ...previous, auto_import_enabled: false })
    setActiveProvider('')
    setSetupHelpStore('')
  }

  function finishConfirmedOnboarding(confirmed) {
    if (confirmed?.results?.ah === 'partial') {
      showFeedback({
        key: 'ah-onboarding-partial', variant: 'warning',
        title: 'Albert Heijn deels geslaagd',
        message: 'Albert Heijn is gekoppeld. ' + describeAhPartial(confirmed.ah_initial_history_proof),
        detail: 'De beginvoorraad van de ontvangen aankopen is gecontroleerd. De ontbrekende bonnen worden bij een volgende synchronisatie opnieuw geprobeerd. Je hoeft niet opnieuw in te loggen.',
      })
    }
    onFinish?.()
  }

  function markOnboardingStoreResult(provider, result, queueId = null, runId = null, beforeAdvance = null) {
    if (!onboardingMode) return Promise.resolve(false)
    const confirm = () => persistOnboardingStoreResult(provider, result, queueId, runId, beforeAdvance)
    if (!isFinishedStoreResult(result)) return confirm()
    return confirmStoreOnboardingOnce(onboardingConfirmationsRef.current, provider, runId, confirm)
  }

  async function persistOnboardingStoreResult(provider, result, queueId, runId, beforeAdvance) {
    let waitingForPersonalConfirmation = false
    try {
      const expectedContext = snapshotJumboImportContext(readStoredAuthContext())
      const current = await currentStoreOnboarding()
      if (isFinishedStoreResult(current?.results?.[provider])) {
        // A late duplicate must neither overwrite confirmed success nor navigate twice.
        return true
      }
      // Only a household-bound import-run confirmation or AH credential finishes a store.
      if (provider === 'ah' && result === 'success') {
        setActiveProvider('ah')
        // A confirmed AH account is not proof that its historical receipts
        // were successfully synchronized. Attempt the initial sync now.
        const synced = await syncAhReceipts()
        if (synced === null || synced === undefined) {
          // A lost response is not a failed store and must not strand an
          // invisible active provider. Explicit retry first rereads proof.
          if (lidlImportPageMountedRef.current &&
              jumboImportContextMatches(expectedContext, readStoredAuthContext())) {
            setActiveProvider('')
            showFeedback({ variant: 'warning', title: 'Albert Heijn',
              message: 'Het importresultaat is nog niet bevestigd. Gebruik de bestaande koppelknop om de opgeslagen koppeling opnieuw te controleren.' })
          }
          return false
        }
        if (!synced) result = 'failed'
        else {
          if (synced === 'partial') result = 'partial'
          resumedPersonalRunRef.current.add('ah:confirmed')
          waitingForPersonalConfirmation = true
          setPersonalImportWaiting(true)
          setAhPhase('importing')
          setAhProgress(null)
          setAhSyncProgress('Bonnen ontvangen. Inhuis verwerkt en controleert de beginvoorraad…')
        }
      }
      if (current?.personal === true && ['jumbo', 'lidl'].includes(provider) &&
          isFinishedStoreResult(result)) {
        // Keep the entire poll-and-confirm sequence busy, including the final POST.
        waitingForPersonalConfirmation = true
        resumedPersonalRunRef.current.add(provider + ':' + runId)
        setPersonalImportWaiting(true)
        setActiveProvider(provider)
        const showProgress = progress => {
          const values = { processed: progress.processed, total: progress.total }
          const message = progress.maintenance_paused && !progress.queue_completed
            ? 'De bonverwerking is tijdelijk gepauzeerd wegens onderhoud. De ontvangen bonnen blijven bewaard.'
            : progress.processed + ' van ' + progress.total +
              ' bonnen verwerkt in Kassa. De volgende winkel start na afronding.'
          if (provider === 'jumbo') {
            setJumboPhase('importing')
            setJumboProgress(values)
            setJumboPocProgress(message)
          } else {
            setLidlPhase('importing')
            setLidlTransferProgress(values)
            setLidlWebProgress(message)
          }
        }
        const progress = await awaitPersonalHistoryCompletion(provider, runId, {
          onProgress: showProgress,
          onWaiting: () => {
            const message = 'Verbinding tijdelijk onderbroken. Inhuis controleert dezelfde opgeslagen bonimport opnieuw.'
            if (provider === 'jumbo') {
              setJumboPhase('importing')
              setJumboPocProgress(message)
            } else {
              setLidlPhase('importing')
              setLidlWebProgress(message)
            }
          },
          canContinue: () => lidlImportPageMountedRef.current &&
            jumboImportContextMatches(expectedContext, readStoredAuthContext()),
        })
        queueId = progress.queue_id
      }
      if (!lidlImportPageMountedRef.current) return false
      const confirmed = await awaitHistoricalStockConfirmation(
        () => saveStoreOnboardingResult(provider, result, queueId, runId), {
          canContinue: () => lidlImportPageMountedRef.current &&
            jumboImportContextMatches(expectedContext, readStoredAuthContext()),
          onWaiting: (status, stockProgress) => {
            waitingForPersonalConfirmation = true
            setPersonalImportWaiting(true)
            setActiveProvider(provider)
            const { progress, message } = describeStockConfirmation(status, stockProgress)
            if (provider === 'lidl') {
              setLidlPhase('importing')
              setLidlTransferProgress(progress)
              setLidlWebProgress(message)
            } else if (provider === 'jumbo') {
              setJumboPhase('importing')
              setJumboProgress(progress)
              setJumboPocProgress(message)
            } else if (provider === 'ah') {
              setAhPhase('importing')
              setAhProgress(progress)
              setAhSyncProgress(message)
            }
          },
        },
      )
      if (!lidlImportPageMountedRef.current ||
          !jumboImportContextMatches(expectedContext, readStoredAuthContext())) return false
      if (isFinishedStoreResult(result) && confirmed.results?.[provider] !== result) {
        throw new Error('Het winkelresultaat is niet bevestigd.')
      }
      setStoreOnboarding(confirmed)
      if (waitingForPersonalConfirmation) {
        if (provider === 'jumbo') setJumboPhase('completed')
        else if (provider === 'lidl') setLidlPhase('completed')
        else if (provider === 'ah') setAhPhase(result === 'partial' ? 'partial' : 'completed')
      }
      if (beforeAdvance) beforeAdvance()
      setPendingStoreSelection(null)
      const next = nextStoreForOnboarding(confirmed.selected, confirmed.results, provider)
      if (next) {
        setSetupHelpStore('')
        lastStoreAttemptRef.current = provider
        launchConfirmedOnboardingStore(confirmed)
      } else {
        setActiveProvider('')
        if (confirmed.selected.every(code => isFinishedStoreResult(confirmed.results[code])) &&
            (confirmed.personal !== true || confirmed.pending === false)) {
          finishConfirmedOnboarding(confirmed)
        }
        // Failed retailers stay visible: explicit Retry or Dashboard, no loop.
      }
      return true
    } catch (err) {
      if (err instanceof AutoImportPausedError) {
        if (lidlImportPageMountedRef.current) pauseStoreOnboarding()
        return false
      }
      setActiveProvider('')
      if (lidlImportPageMountedRef.current) {
        showFeedback({
          variant: 'error', title: 'Winkelonboarding',
          message: normalizeErrorMessage(err?.message) || 'Het winkelresultaat kon niet worden bevestigd.',
        })
      }
      return false
    } finally {
      if (waitingForPersonalConfirmation) setPersonalImportWaiting(false)
    }
  }


  // A reloaded invitation onboarding resumes an already scanned personal run.
  // Never create another retailer run or reopen the shop just to wait for Kassa.
  useEffect(() => {
    if (!onboardingMode || !storeOnboarding?.personal || !storeOnboarding.pending ||
        activeProvider || personalImportWaiting || storeOnboardingBusy || isLoading || ahBusy ||
        automaticResumeFailedRef.current) return undefined
    let cancelled = false
    let expectedContext
    const canContinue = () => !cancelled && lidlImportPageMountedRef.current &&
      jumboImportContextMatches(expectedContext, readStoredAuthContext())
    async function resumeConfirmedHistory() {
      try {
        expectedContext = snapshotJumboImportContext(readStoredAuthContext())
        // A confirmed personal AH history can resume the same final check
        // after a page interruption without another login or receipt import.
        if (storeOnboarding.selected.includes('ah') &&
            !isFinishedStoreResult(storeOnboarding.results?.ah) &&
            (ahConnection?.full_history_confirmed === true || ahConnection?.initial_history_proof?.status === 'partial') &&
            !resumedPersonalRunRef.current.has('ah:confirmed')) {
          resumedPersonalRunRef.current.add('ah:confirmed')
          await markOnboardingStoreResult('ah', 'success')
          return
        }
        const saved = await findResumablePersonalHistory(storeOnboarding, {
          skipped: resumedPersonalRunRef.current, canContinue,
        })
        if (!canContinue()) return
        if (!saved) {
          // A member switching from the browser to the native app can sign in
          // normally. Resume the next untouched store only after checking
          // existing personal runs and only with a real, current native bridge.
          const next = nextStoreForOnboarding(storeOnboarding.selected, storeOnboarding.results)
          if (nativeJumbo && nativeJumboShell() && storeOnboarding.auto_import_enabled !== false &&
              storeOnboarding.selected.some(code => isFinishedStoreResult(storeOnboarding.results?.[code])) &&
              ['jumbo', 'lidl'].includes(next)) {
            launchConfirmedOnboardingStore(storeOnboarding)
          }
          return
        }
        const { provider, progress, key } = saved
        resumedPersonalRunRef.current.add(key)
        await markOnboardingStoreResult(provider, progress.total > 0 ? 'success' : 'empty',
          progress.queue_id, progress.run_id)
      } catch {
        if (cancelled || !lidlImportPageMountedRef.current ||
            (expectedContext && !jumboImportContextMatches(expectedContext, readStoredAuthContext()))) return
        automaticResumeFailedRef.current = true
        // No false failure or completed state. Keep the saved choice intact;
        // the existing retry button rechecks the exact personal history.
        showFeedback({
          variant: 'error', title: 'Winkelonboarding',
          message: 'Inhuis kon de opgeslagen winkelvoortgang niet controleren. Je ontvangen bonnen blijven bewaard. Kies Overige winkels koppelen om de controle opnieuw uit te voeren.',
        })
      }
    }
    void resumeConfirmedHistory()
    return () => { cancelled = true }
  }, [onboardingMode, storeOnboarding, activeProvider, personalImportWaiting, storeOnboardingBusy, isLoading, ahBusy, ahConnection?.full_history_confirmed, ahConnection?.initial_history_proof?.status, nativeJumbo])

  // Checkbox clicks never call the backend, open a browser or navigate.
  function chooseOnboardingStore(provider, checked) {
    if (!storeOnboarding?.available || storeOnboardingBusy ||
        isFinishedStoreResult(storeOnboarding.results?.[provider])) return
    setPendingStoreSelection(previous => {
      const current = previous ?? storeOnboarding.selected
      return ['ah', 'jumbo', 'lidl'].filter(code =>
        code === provider ? checked : current.includes(code))
    })
  }

  async function skipCurrentOnboardingStore(provider) {
    if (!onboardingMode || !storeOnboarding?.available || storeOnboardingBusy) return
    setStoreOnboardingBusy(true)
    try {
      const expectedContext = snapshotJumboImportContext(readStoredAuthContext())
      const confirmed = await awaitHistoricalStockConfirmation(
        () => saveStoreOnboardingSelection(skipStoreForOnboarding(storeOnboarding.selected, provider)),
        { canContinue: () => lidlImportPageMountedRef.current &&
            jumboImportContextMatches(expectedContext, readStoredAuthContext()) },
      )
      setStoreOnboarding(confirmed)
      setSetupHelpStore('')
      const next = nextStoreForOnboarding(confirmed.selected, confirmed.results, provider)
      if (next) {
        lastStoreAttemptRef.current = provider
        launchConfirmedOnboardingStore(confirmed)
      } else {
        setActiveProvider('')
        if (confirmed.selected.every(code => isFinishedStoreResult(confirmed.results[code])) &&
            (confirmed.personal !== true || confirmed.pending === false)) {
          finishConfirmedOnboarding(confirmed)
        }
      }
    } catch (err) {
      showFeedback({ variant: 'error', title: 'Winkel overslaan',
        message: normalizeErrorMessage(err?.message) || 'De keuze kon niet worden opgeslagen.' })
    } finally {
      setStoreOnboardingBusy(false)
    }
  }

  // A browser launch from a standalone PWA may require the normal browser.
  // Resume only a selected, unfinished store, never a connection result.
  useEffect(() => {
    if (!onboardingMode || isLoading || !storeOnboarding?.available) return
    const url = new URL(window.location.href)
    const provider = url.searchParams.get('inhuis_setup')
    if (!provider) return
    url.searchParams.delete('inhuis_setup')
    window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash)
    if (['jumbo', 'lidl'].includes(provider) && storeOnboarding.selected.includes(provider) &&
        !isFinishedStoreResult(storeOnboarding.results[provider])) {
      setActiveProvider(provider)
      setSetupHelpStore(needsNativeChoice ? '' : provider)
    }
  }, [onboardingMode, isLoading, storeOnboarding, needsNativeChoice])

  // No second start screen after selecting stores. Do not cover a returned
  // Jumbo import preview with the installation guide.
  useEffect(() => {
    if (onboardingMode && mobileRetailer && !nativeJumbo && !needsNativeChoice && (activeProvider === 'jumbo' || activeProvider === 'lidl') &&
        !(activeProvider === 'jumbo' && jumboReturningRef.current)) {
      setSetupHelpStore(activeProvider)
    }
  }, [activeProvider, onboardingMode, mobileRetailer, nativeJumbo, needsNativeChoice])

  function launchConfirmedOnboardingStore(confirmed, preparedPromise = null) {
    const code = nextStoreForOnboarding(
      confirmed.selected, confirmed.results, lastStoreAttemptRef.current, true,
    )
    if (!code) return
    if (confirmed.auto_import_enabled === false) {
      pauseStoreOnboarding()
      return
    }
    lastStoreAttemptRef.current = code
    if (code === 'ah') {
      if (ahConnection?.connected === true) {
        void markOnboardingStoreResult('ah', 'success')
      } else {
        void startAhLogin()
      }
      return
    }
    jumboReturningRef.current = false
    nativeAutoOpenedRef.current = ''
    if (mobileRetailer && !nativeJumboShell() && !needsNativeChoice) {
      const value = universalBookmarklet
      if (value && !hasMobileBookmarkletSetup(setupKeys[code])) {
        setPreparedCopy(preparedPromise ? { value, promise: preparedPromise } : null)
      } else setPreparedCopy(null)
    }
    setSetupHelpStore(nativeJumboShell() || needsNativeChoice ? '' : code)
    setActiveProvider(code)
  }

  async function startOnboardingStore() {
    if (!storeOnboarding?.available || storeOnboardingBusy) return
    const selected = visibleOnboardingSelection
    const code = nextStoreForOnboarding(selected, storeOnboarding.results, lastStoreAttemptRef.current, true)
    if (!code) return
    // Clipboard activation runs during the click, not after an awaited PUT.
    // Copying only prepares a favorite: it never starts retailer login/import.
    const preparedPromise = mobileRetailer && !nativeJumbo && !needsNativeChoice && ['jumbo', 'lidl'].includes(code) &&
      !hasMobileBookmarkletSetup(setupKeys[code])
      ? copyRetailerBookmarklet(universalBookmarklet) : null
    setStoreOnboardingBusy(true)
    automaticResumeFailedRef.current = false
    try {
      const confirmed = await saveStoreOnboardingSelection(selected)
      setStoreOnboarding(confirmed)
      setPendingStoreSelection(null)
      // Explicit retry must check every unfinished personal store before
      // launching a new retailer session. Never overwrite a completed scan
      // whose Kassa processing or result acknowledgement was interrupted.
      const saved = await findResumablePersonalHistory(confirmed)
      if (saved) {
        const { provider, progress, key } = saved
        resumedPersonalRunRef.current.add(key)
        await markOnboardingStoreResult(provider, progress.total > 0 ? 'success' : 'empty',
          progress.queue_id, progress.run_id)
      } else {
        launchConfirmedOnboardingStore(confirmed, preparedPromise)
      }
    } catch (err) {
      // Retain every local checkbox for an explicit retry of the same selection.
      showFeedback({
        variant: 'error', title: 'Winkelkeuze',
        message: normalizeErrorMessage(err?.message) || 'De winkelkeuze kon niet worden bewaard. Probeer opnieuw.',
      })
    } finally {
      setStoreOnboardingBusy(false)
    }
  }

  useEffect(() => {
    if (activeProvider !== 'jumbo' && nativeJumboTransportRef.current) {
      nativeJumboTransportRef.current.close()
      nativeJumboTransportRef.current = null
      expectedJumboWindowRef.current = null
    }
    if (activeProvider !== 'lidl' && nativeLidlTransportRef.current) {
      nativeLidlTransportRef.current.close()
      nativeLidlTransportRef.current = null
      expectedLidlWindowRef.current = null
    }
  }, [activeProvider])
  useEffect(() => () => {
    nativeJumboTransportRef.current?.close()
    nativeJumboTransportRef.current = null
    nativeLidlTransportRef.current?.close()
    nativeLidlTransportRef.current = null
  }, [])

  // Open the retailer window synchronously within its user click. Jumbo's
  // favorite will request a fresh window from THIS authenticated opener.
  function openJumboFromInhuis() {
    if (nativeJumboShell()) {
      nativeJumboTransportRef.current?.close()
      const transport = startNativeJumboTransport()
      if (!transport) {
        showFeedback({ variant: 'error', title: 'Jumbo openen',
          message: 'De veilige native Jumbo-browser is niet beschikbaar.' })
        return false
      }
      nativeJumboTransportRef.current = transport
      expectedJumboWindowRef.current = transport
      return true
    }
    let expectedContext, manualPeriod
    try {
      expectedContext = snapshotJumboImportContext(readStoredAuthContext())
      manualPeriod = !mobileRetailer && !onboardingMode ? jumboDateWindow(jumboFrom, jumboTo) : null
    } catch (error) {
      showFeedback({ variant: 'error', title: 'Jumbo openen', message: normalizeErrorMessage(error?.message) })
      return false
    }
    let tab = null
    try { tab = window.open('about:blank', '_blank') } catch { /* blocked */ }
    if (!tab) {
      showFeedback({
        variant: 'error', title: 'Jumbo openen',
        message: 'De browser heeft het Jumbo-tabblad geblokkeerd. Sta pop-ups voor Inhuis toe en probeer opnieuw.',
      })
      return false
    }
    expectedJumboWindowRef.current = tab
    jumboBrowserLaunchRef.current = { window: tab, expectedContext, manualPeriod }
    jumboAutomaticRunRef.current = null
    try {
      if (tab.document?.body) {
        tab.document.title = 'Inhuis - Jumbo'
        tab.document.body.textContent = 'Openen van Jumbo…'
      }
      tab.location.replace(JUMBO_ORDERS_URL)
      return true
    } catch {
      expectedJumboWindowRef.current = null
      jumboBrowserLaunchRef.current = null
      try { tab.close() } catch { /* noop */ }
      showFeedback({ variant: 'error', title: 'Jumbo openen', message: 'Jumbo kon niet veilig worden geopend.' })
      return false
    }
  }

  async function openLidlWithSavedPeriod() {
    if (lidlWindowSaving) return
    if (!lidlWindow || (!mobileRetailer && (!lidlFrom || (lidlTo && lidlFrom > lidlTo)))) {
      if (onboardingMode) void markOnboardingStoreResult('lidl', 'failed')
      showFeedback({
        variant: 'error',
        title: 'Lidl openen',
        message: 'Kies eerst een geldige periode om je Lidl-bonnen op te halen.',
      })
      return
    }

    // Lidl uses the signed-in member's confirmed import window.
    // Save changed dates before visiting Lidl; never run with a stale period.
    const needsSave = !onboardingMode && !mobileRetailer && lidlPeriodUnsaved
    if (needsSave && !lidlWindow.can_manage) {
      if (onboardingMode) void markOnboardingStoreResult('lidl', 'failed')
      showFeedback({
        variant: 'error',
        title: 'Lidl openen',
        message: 'De persoonlijke Lidl-periode kan niet worden opgeslagen.',
      })
      return
    }

    if (nativeJumboShell()) {
      nativeLidlTransportRef.current?.close()
      const transport = startNativeLidlTransport()
      if (!transport) {
        showFeedback({ variant: 'error', title: 'Lidl openen', message: 'De veilige native Lidl-browser is niet beschikbaar.' })
        return false
      }
      nativeLidlTransportRef.current = transport
      expectedLidlWindowRef.current = transport
      setLidlPhase('waiting')
      setLidlWebProgress('Lidl wordt geopend. Inhuis haalt de bonnen automatisch op.')
      setSetupHelpStore('')
      return true
    }

    // Open synchronously within the user click. An async window.open would
    // otherwise be blocked by Firefox/other browser popup protection.
    // The fresh window retains its opener reference for Lidl's existing postMessage
    // contract; it navigates to Lidl only AFTER confirmed persistence.
    let expectedContext, manualPeriod
    try {
      expectedContext = snapshotJumboImportContext(readStoredAuthContext())
      manualPeriod = !onboardingMode && !mobileRetailer
        ? jumboDateWindow(lidlFrom, lidlTo || lidlWindow.to_date) : null
    } catch (error) {
      showFeedback({ variant: 'error', title: 'Lidl openen', message: normalizeErrorMessage(error?.message) })
      return false
    }
    let lidlTab
    try {
      lidlTab = window.open('about:blank', '_blank')
    } catch {
      lidlTab = null
    }
    if (!lidlTab) {
      if (onboardingMode) void markOnboardingStoreResult('lidl', 'failed')
      showFeedback({
        variant: 'error',
        title: 'Lidl openen',
        message: 'De browser heeft het Lidl-tabblad geblokkeerd. Sta pop-ups voor Inhuis toe en probeer opnieuw.',
      })
      return
    }

    setLidlWindowSaving(true)
    try {
      // The newly opened tab stays visible while the period is saved.
      // Never expose household or receipt data in the provisional page.
      if (lidlTab.document?.body) {
        lidlTab.document.title = 'Inhuis - Lidl'
        lidlTab.document.body.textContent = 'Inhuis bereidt Lidl voor…'
      }
      const boundHeaders = await verifyJumboImportContext(expectedContext, () => fetchJson('/api/session'))
      if (needsSave) {
        const data = await fetchJson('/api/receipts/retailers/lidl/import-window', {
          method: 'PUT', headers: boundHeaders,
          body: JSON.stringify({
            from_date: lidlFrom,
            to_date: lidlTo || null,
          }),
        })
        if (
          data?.configured_from_date !== lidlFrom ||
          (data?.configured_to_date || '') !== lidlTo
        ) {
          throw new Error('Inhuis kon de gekozen importperiode niet bevestigen.')
        }
        setLidlWindow(data)
        setLidlFrom(data.configured_from_date)
        setLidlTo(data.configured_to_date || '')
      }

      if (lidlTab.closed) {
        throw new Error('Het Lidl-tabblad is gesloten voordat de periode gereed was.')
      }
      await verifyJumboImportContext(expectedContext, () => fetchJson('/api/session'))
      expectedLidlWindowRef.current = lidlTab
      lidlBrowserLaunchRef.current = { window: lidlTab, expectedContext, manualPeriod }
      lidlTab.location.replace(LIDL_HISTORY_URL)
      return true
    } catch (err) {
      if (!lidlTab.closed) lidlTab.close()
      if (onboardingMode) void markOnboardingStoreResult('lidl', 'failed')
      showFeedback({
        variant: 'error',
        title: 'Lidl openen',
        message: 'De gekozen periode kon niet worden voorbereid. Lidl is niet geopend. Probeer het opnieuw.',
        detail: normalizeErrorMessage(err?.message),
      })
    } finally {
      setLidlWindowSaving(false)
    }
  }

  useEffect(() => {
    ahSyncPageMountedRef.current = true
    lidlImportPageMountedRef.current = true
    return () => {
      ahSyncPageMountedRef.current = false
      dismissFeedbackIfKey('ah-receipt-sync')
      lidlImportPageMountedRef.current = false
      dismissFeedbackIfKey('lidl-receipt-import')
    }
  }, [dismissFeedbackIfKey])

  useEffect(() => {
    loadPageData()
    void refreshHistoricalProgress()
  }, [])

  // Android can leave the Inhuis page alive while opening AH in a browser tab.
  // Coming back must not preserve the 'AH-login openen…' busy state forever.
  // Only the household-scoped status endpoint can confirm a real connection.
  useEffect(() => {
    function resumeAhLogin() {
      if (!ahLoginNavigatingRef.current || document.visibilityState === 'hidden') return
      ahLoginNavigatingRef.current = false
      setAhBusy(false)
      void loadAhStatus().then((confirmation) => {
        if (onboardingMode && confirmation?.connected === true) {
          void markOnboardingStoreResult('ah', 'success')
        }
      }).catch(() => {
        showFeedback({
          variant: 'warning',
          title: 'Albert Heijn koppelen',
          message: 'De AH-koppelstatus kon niet worden gecontroleerd. Vernieuw Winkelkoppelingen.',
        })
      })
    }
    window.addEventListener('pageshow', resumeAhLogin)
    window.addEventListener('focus', resumeAhLogin)
    document.addEventListener('visibilitychange', resumeAhLogin)
    return () => {
      window.removeEventListener('pageshow', resumeAhLogin)
      window.removeEventListener('focus', resumeAhLogin)
      document.removeEventListener('visibilitychange', resumeAhLogin)
    }
  }, [showFeedback])

  const pendingHistoryWork = hasPendingHistoryWork(historySummary)
  useEffect(() => {
    if (!pendingHistoryWork) return undefined
    const timer = window.setInterval(() => { void refreshHistoricalProgress() }, 10000)
    return () => window.clearInterval(timer)
  }, [pendingHistoryWork])

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const fromUrl = params.get('ah')
    if (fromUrl) {
      // Retain this one-time outcome across React StrictMode effect replays.
      ahReturnOutcomeRef.current = fromUrl
      params.delete('ah')
      const query = params.toString()
      window.history.replaceState(null, '', window.location.pathname + (query ? '?' + query : '') + window.location.hash)
    }
    const ahResult = ahReturnOutcomeRef.current
    if (ahResult !== 'connected' && ahResult !== 'error') return

    // A redirect query only reports a browser outcome, not an established AH
    // connection. Check the household-scoped backend before claiming success.
    let cancelled = false
    async function confirmAhLogin() {
      try {
        const attemptId = sessionStorage.getItem('inhuis-ah-attempt') || ''
        const confirmation = await loadAhStatus(attemptId)
        if (cancelled) return
        sessionStorage.removeItem('inhuis-ah-attempt')
        ahReturnOutcomeRef.current = null
        if (confirmation?.connected === true && (attemptId ? confirmation.attempt_status === 'connected' : ahResult === 'connected')) {
          if (onboardingMode) await markOnboardingStoreResult('ah', 'success')
          else setActiveProvider('ah')
          if (onboardingMode) return
          showFeedback({
            variant: 'success',
            title: 'Albert Heijn gekoppeld',
            message: 'De koppeling is veilig opgeslagen. Nieuwe digitale AH-bonnen kunnen nu rechtstreeks in Inhuis worden opgehaald.',
          })
        } else {
          if (onboardingMode) await markOnboardingStoreResult('ah', 'failed')
          showFeedback({
            variant: 'error',
            title: 'Albert Heijn koppelen',
            message: 'De AH-login is niet voltooid of verlopen. Probeer de koppeling opnieuw.',
          })
        }
      } catch {
        if (!cancelled) {
          ahReturnOutcomeRef.current = null
          showFeedback({
            variant: 'warning',
            title: 'Albert Heijn koppelen',
            message: 'De AH-koppelstatus kon niet worden gecontroleerd. Vernieuw Winkelkoppelingen.',
          })
        }
      }
    }
    void confirmAhLogin()
    return () => { cancelled = true }
  }, [showFeedback])

  // The permanent mobile favorite asks the exact Inhuis-opened Jumbo tab for
  // a fresh household-scoped period before running the existing v14 importer.
  useEffect(() => {
    let cancelled = false
    async function handleJumboHandshake(event) {
      if (event.origin !== JUMBO_WEB_ORIGIN ||
          !expectedJumboWindowRef.current ||
          event.source !== expectedJumboWindowRef.current ||
          activeProvider !== 'jumbo') return
      const data = event.data
      if (!data || data.type !== 'inhuis:jumbo-handshake' ||
          data.bookmarklet_version !== JUMBO_BOOKMARKLET_VERSION ||
          typeof data.request_id !== 'string' ||
          !/^[A-Za-z0-9-]{15,72}$/.test(data.request_id)) return
      if (onboardingMode && (!storeOnboarding?.selected?.includes('jumbo') ||
          storeOnboarding?.results?.jumbo === 'success')) return
      const sourceWindow = event.source
      try {
        const nativeSource = sourceWindow === nativeJumboTransportRef.current
        const launch = jumboBrowserLaunchRef.current
        const expectedContext = nativeSource ? sourceWindow.expectedContext
          : launch?.window === sourceWindow ? launch.expectedContext : null
        const headers = await verifyJumboImportContext(expectedContext, () => fetchJson('/api/session'))
        const manualPeriod = nativeSource ? null : launch?.manualPeriod
        let reserved = null
        let period = manualPeriod
        if (!manualPeriod) {
          const response = await fetchJson('/api/receipts/retailers/last-updated')
          if (cancelled || expectedJumboWindowRef.current !== sourceWindow) return
          if (!response?.dates || typeof response.dates !== 'object' ||
              !Object.prototype.hasOwnProperty.call(response.dates, 'jumbo')) {
            throw new Error('Jumbo-importperiode ontbreekt.')
          }
          const baseline = currentJumboImportPeriod(response.dates.jumbo)
          reserved = await fetchJson('/api/receipts/retailers/jumbo/history/begin', {
            method: 'POST', headers, body: JSON.stringify({}),
          })
          if (cancelled || expectedJumboWindowRef.current !== sourceWindow) return
          period = jumboDateWindow(reserved?.from_date, reserved?.to_date)
          if (!/^[0-9a-f-]{36}$/.test(String(reserved?.run_id || '')) ||
              period.from_date > baseline.from_date || period.to_date !== baseline.to_date) {
            throw new Error('Jumbo-herstelperiode kon niet veilig worden vastgelegd.')
          }
        }
        if (cancelled || expectedJumboWindowRef.current !== sourceWindow) return
        // Only this trusted, already opened Jumbo tab receives the script.
        // The import service retains an older unfinished start even if newer receipts
        // have meanwhile appeared in Kassa.
        const script = decodeURIComponent(buildJumboPocBookmarklet(
          window.location.origin + window.location.pathname, period,
          { automatic: !manualPeriod, manualBridge: Boolean(manualPeriod), nativeBridge: nativeSource,
            requestId: data.request_id, inhuisOrigin: window.location.origin },
        ).slice('javascript:'.length))
        jumboAutomaticRunRef.current = {
          requestId: data.request_id, runId: reserved?.run_id, source: sourceWindow,
          expectedContext, manual: Boolean(manualPeriod), previewReceived: false,
          period, queued: [], seen: new Set(), index: 0, received: 0,
          busy: false, failed: false, complete: false,
        }
        sourceWindow.postMessage({
          type: 'inhuis:jumbo-script',
          bookmarklet_version: JUMBO_BOOKMARKLET_VERSION,
          request_id: data.request_id, script,
        }, JUMBO_WEB_ORIGIN)
        setJumboPhase('fetching')
        setJumboPocProgress('Jumbo-bonnen ophalen van ' + period.from_date + ' tot ' + period.to_date + '…')
      } catch (err) {
        if (cancelled) return
        try {
          sourceWindow.postMessage({
            type: 'inhuis:jumbo-script',
            bookmarklet_version: JUMBO_BOOKMARKLET_VERSION,
            request_id: data.request_id, script: '',
          }, JUMBO_WEB_ORIGIN)
        } catch { /* Tab may have closed. */ }
        setJumboPhase('failed')
        showFeedback({
          variant: 'error', title: 'Jumbo-importperiode',
          message: normalizeErrorMessage(err?.message) || 'Jumbo-importperiode kon niet veilig worden bepaald.',
        })
      }
    }
    const handleNative = event => {
      const relay = event.detail
      if (relay?.origin === JUMBO_WEB_ORIGIN) void handleJumboHandshake(relay)
    }
    window.addEventListener('message', handleJumboHandshake)
    window.addEventListener('inhuis-jumbo-native-message', handleNative)
    return () => {
      cancelled = true
      window.removeEventListener('message', handleJumboHandshake)
      window.removeEventListener('inhuis-jumbo-native-message', handleNative)
    }
  }, [activeProvider, onboardingMode, storeOnboarding, showFeedback])

  // Mobile Jumbo sends one existing <=10 receipt queue batch at a time.
  // Never mark an entire date range complete based merely on a partial ACK.
  useEffect(() => {
    async function handleAutomaticJumbo(event) {
      if (event.origin !== JUMBO_WEB_ORIGIN ||
          event.source !== expectedJumboWindowRef.current || activeProvider !== 'jumbo') return
      const data = event.data
      if (!data || !['inhuis:jumbo-batch', 'inhuis:jumbo-complete', 'inhuis:jumbo-error', 'inhuis:jumbo-preview'].includes(data.type)) return
      const run = jumboAutomaticRunRef.current
      if (!run || run.source !== event.source || run.requestId !== data.request_id ||
          data.version !== JUMBO_BOOKMARKLET_VERSION || data.source_origin !== JUMBO_WEB_ORIGIN ||
          run.failed || run.complete) return

      const fail = async (message) => {
        run.failed = true
        setJumboPhase('failed')
        setJumboPocProgress(message + ' De niet-afgeronde periode wordt bij de volgende poging opnieuw gecontroleerd.')
        if (onboardingMode) await markOnboardingStoreResult('jumbo', 'failed')
        showFeedback({ variant: 'error', title: 'Jumbo-historie onvolledig', message })
      }
      if (run.manual) {
        if (data.type !== 'inhuis:jumbo-preview' || run.previewReceived) return
        try {
          await verifyJumboImportContext(run.expectedContext, () => fetchJson('/api/session'))
          if (jumboAutomaticRunRef.current !== run || expectedJumboWindowRef.current !== event.source) return
          if (!data.ok) throw new Error(String(data.error || 'Jumbo-bonnen ophalen is mislukt.'))
          if (data.date_range?.from_date !== run.period.from_date ||
              data.date_range?.to_date !== run.period.to_date ||
              !Array.isArray(data.details) || data.details.length > 10) {
            throw new Error('Jumbo-resultaat wijkt af van de gekozen periode.')
          }
          run.previewReceived = true
          setJumboImportCandidate(data.details.length ? data : null)
          setJumboPhase('validating')
          setJumboProgress(null)
          setJumboPocResult({ totalResults: Number(data.total_results || 0),
            selectedCount: data.details.length, details: data.details })
          setJumboPocProgress(data.details.length
            ? data.details.length + ' Jumbo-bon(nen) opgehaald. Controleer de gegevens hieronder.'
            : 'Geen kassabonnen in de gekozen periode gevonden.')
          showFeedback({ variant: 'success', title: 'Jumbo-bonnen opgehaald',
            message: data.details.length ? 'Controleer de bonnen en bevestig de import.' : 'Geen bonnen in deze periode gevonden.' })
        } catch (error) {
          await fail(normalizeErrorMessage(error?.message))
        }
        return
      }
      if (data.type === 'inhuis:jumbo-preview') return
      if (data.type === 'inhuis:jumbo-error') {
        await fail(String(data.error || 'Jumbo-historie kon niet volledig worden gelezen.'))
        return
      }
      if (data.type === 'inhuis:jumbo-batch') {
        let response = { type: 'inhuis:jumbo-ack', version: JUMBO_BOOKMARKLET_VERSION,
          request_id: run.requestId, index: data.index, ok: false }
        try {
          if (run.busy || data.index !== run.index || !Number.isInteger(data.total_batches) ||
              data.total_batches < 1 || data.total_batches > 2000 ||
              !Number.isInteger(data.total_receipts) ||
              data.total_receipts < 1 || data.total_receipts > 2000 ||
              !Array.isArray(data.details) || data.details.length < 1 || data.details.length > 10 ||
              data.date_range?.from_date !== run.period.from_date ||
              data.date_range?.to_date !== run.period.to_date) {
            throw new Error('Jumbo-deelbatch komt niet overeen met de gecontroleerde import.')
          }
          const ids = data.details.map(item => String(item?.transactionId || ''))
          if (ids.length !== new Set(ids).size || ids.some(id => run.seen.has(id))) {
            throw new Error('Jumbo leverde hetzelfde bonnummer in meerdere deelperioden.')
          }
          run.busy = true
          const boundHeaders = await verifyRetailerQueueContext(run.expectedContext, run.runId, () => fetchJson('/api/session'))
          const queue = await stageJumboBatch(
            { ok: true, version: JUMBO_BOOKMARKLET_VERSION,
              source_origin: JUMBO_WEB_ORIGIN, details: data.details },
            async (envelopes) => fetchJson('/api/receipts/retailers/import-queue', {
              method: 'POST', headers: boundHeaders, body: JSON.stringify(envelopes),
            }),
            buildJumboImportEnvelope,
          )
          queue.forEach(item => run.queued.push(item.queue_id))
          ids.forEach(id => run.seen.add(id))
          run.received += queue.length
          run.index += 1
          setJumboPhase('queued')
          setJumboProgress({ processed: run.received, total: data.total_receipts })
          setJumboPocProgress('Jumbo: ' + run.received + ' van ' + data.total_receipts +
            ' bonnen veilig ontvangen, deelperiode ' + run.index + ' van ' + data.total_batches +
            '. Kassa verwerkt de bonnen afzonderlijk.')
          response = { ...response, ok: true }
        } catch (error) {
          const message = normalizeErrorMessage(error?.message) || 'Jumbo-deelimport mislukt.'
          response = { ...response, error: message }
          await fail(message)
        } finally {
          run.busy = false
          try { event.source?.postMessage(response, JUMBO_WEB_ORIGIN) }
          catch { /* Missing ACK leaves the pending import range intact. */ }
        }
        return
      }
      if (data.type === 'inhuis:jumbo-complete') {
        if (run.busy || data.index !== undefined ||
            data.date_range?.from_date !== run.period.from_date ||
            data.date_range?.to_date !== run.period.to_date ||
            data.count !== run.received || data.batches !== run.index) {
          await fail('Jumbo heeft niet alle deelperioden aantoonbaar afgerond.')
          return
        }
        run.complete = true
        try {
          const boundHeaders = await verifyJumboImportContext(run.expectedContext, () => fetchJson('/api/session'))
          const result = await fetchJson('/api/receipts/retailers/jumbo/history/complete', {
            method: 'POST', headers: boundHeaders,
            body: JSON.stringify({ run_id: run.runId, queue_ids: run.queued }),
          })
          if (result?.scan_complete !== true || result.staged_receipts !== run.received) {
            throw new Error('Jumbo-afronding werd niet door Inhuis bevestigd.')
          }
          if (run.source === nativeJumboTransportRef.current) {
            nativeJumboTransportRef.current.close()
            nativeJumboTransportRef.current = null
            expectedJumboWindowRef.current = null
          }
          const message = 'Jumbo: ' + run.received +
            ' bonnen veilig ontvangen uit de volledige historie. Verwerking in Kassa loopt afzonderlijk.' +
            (result.queue_completed ? '' : ' De herstelperiode blijft bewaard totdat de bonnen zijn verwerkt.')
          setJumboPhase(run.received ? 'queued' : 'completed')
          setJumboPocProgress(message)
          if (onboardingMode) {
            await markOnboardingStoreResult('jumbo', run.queued.length ? 'success' : 'empty',
              run.queued[0] || null, run.runId)
            return
          }
          await confirmRegularHistory('jumbo', run.runId, run.expectedContext)
        } catch (error) {
          await fail(normalizeErrorMessage(error?.message) || 'Jumbo-import kon niet veilig worden afgerond.')
        }
      }
    }
    const handleNative = event => {
      const relay = event.detail
      if (relay?.origin === JUMBO_WEB_ORIGIN) void handleAutomaticJumbo(relay)
    }
    window.addEventListener('message', handleAutomaticJumbo)
    window.addEventListener('inhuis-jumbo-native-message', handleNative)
    return () => {
      window.removeEventListener('message', handleAutomaticJumbo)
      window.removeEventListener('inhuis-jumbo-native-message', handleNative)
    }
  }, [activeProvider, onboardingMode, showFeedback])

  useEffect(() => {
    let lidlCounts = { queued: 0, failed: 0 }
    let cancelled = false
    let lidlSourceWindow = null
    let lidlOnboardingRun = null

    async function handleMessage(event) {
      if (cancelled || event.origin !== LIDL_WEB_ORIGIN) return
      const data = event.data
      if (!data || typeof data !== 'object') return

      if (data.type === 'inhuis:lidl-handshake') {
        if (!expectedLidlWindowRef.current || event.source !== expectedLidlWindowRef.current) return
        if (lidlOnboardingRun?.completing && event.source === lidlSourceWindow) return
        lidlOnboardingRun = null
        lidlSourceWindow = null
        lidlOnboardingQueueIdRef.current = null
        setSetupHelpStore('')
        setActiveProvider('lidl')
        lidlCounts = { queued: 0, failed: 0 }
        setLidlCountsView(null)
        setLidlTransferProgress(null)
        setLidlPhase('waiting')
        if (Number(data.bookmarklet_version || 0) !== LIDL_BOOKMARKLET_VERSION) {
          setLidlPhase('failed')
          if (onboardingMode) void markOnboardingStoreResult('lidl', 'failed')
          setLidlWebProgress('Je gebruikt een oude Lidl-favoriet. Verwijder die en sleep de nieuwe Lidl-bonnen naar Inhuis v2-knop opnieuw naar je favorietenbalk.')
          showFeedback({
            key: 'lidl-receipt-import',
            variant: 'warning',
            title: 'Lidl-favoriet vernieuwen',
            message: 'De opgeslagen Lidl-favoriet is verouderd.',
            detail: 'Verwijder de oude favoriet en sleep de nieuwe v2-knop één keer opnieuw naar je favorietenbalk.',
          })
          return
        }
        lidlSourceWindow = event.source
        setLidlPhase('fetching')
        setLidlWebProgress('Lidl is verbonden met deze Inhuis-sessie. Bonnen worden voorbereid…')
        try {
          const nativeLidlSource = event.source === nativeLidlTransportRef.current
          const launch = lidlBrowserLaunchRef.current
          const expectedContext = nativeLidlSource ? event.source.expectedContext
            : launch?.window === event.source ? launch.expectedContext : null
          const boundHeaders = await verifyJumboImportContext(expectedContext, () => fetchJson('/api/session'))
          const period = await fetchJson('/api/receipts/retailers/lidl/history/begin', {
            method: 'POST', headers: boundHeaders,
            body: JSON.stringify(nativeLidlSource ? {} : launch?.manualPeriod || {}),
          })
          if (cancelled || lidlSourceWindow !== event.source || expectedLidlWindowRef.current !== event.source) return
          if (!/^[0-9a-f-]{36}$/.test(String(period?.run_id || '')) ||
              !/^20\d{2}-\d{2}-\d{2}$/.test(period?.from_date || '') ||
              !/^20\d{2}-\d{2}-\d{2}$/.test(period?.to_date || '')) {
            throw new Error('Lidl-importperiode kon niet veilig worden vastgelegd.')
          }
          lidlOnboardingRun = { id: period.run_id, period, queueIds: [], expectedContext }
          setLidlWindow(period)
          setLidlWebProgress('Lidl-bonnen zoeken van ' + period.from_date + ' tot ' + period.to_date + '…')
          event.source?.postMessage({
            type: 'inhuis:lidl-script',
            script: buildLidlWebPageScript(window.location.origin, period,
              event.source === nativeLidlTransportRef.current ? event.source.requestId : ''),
          }, LIDL_WEB_ORIGIN)
        } catch (err) {
          setLidlPhase('failed')
          if (onboardingMode) void markOnboardingStoreResult('lidl', 'failed')
          setLidlWebProgress('Lidl-import afgebroken: importperiode kon niet worden geladen.')
          showFeedback({ variant: 'error', title: 'Lidl-importperiode', message: normalizeErrorMessage(err?.message) || 'Importperiode ophalen mislukt.' })
        }
        return
      }

      if (!lidlSourceWindow || event.source !== lidlSourceWindow || event.source !== expectedLidlWindowRef.current) return
      // The terminal scan message owns the remainder of this run. Late relay
      // messages must not restart progress, enqueue receipts or publish errors.
      if (lidlOnboardingRun?.completing) return

      if (data.type === 'inhuis:lidl-progress' && data.stage === 'known-receipt-check') {
        if (!lidlOnboardingRun || event.source !== nativeLidlTransportRef.current) return
        const receiptId = String(data.receipt_id || '')
        if (!/^\d{8,40}$/.test(receiptId)) return
        const receiptRun = lidlOnboardingRun
        const known = receiptRun.period.known_receipts || {}
        const queueId = Object.hasOwn(known, receiptId) ? known[receiptId] : null
        let reusable = false
        try {
          if (typeof queueId === 'string' && /^[0-9a-f-]{36}$/i.test(queueId) &&
              !receiptRun.queueIds.includes(queueId)) {
            const headers = await verifyRetailerQueueContext(receiptRun.expectedContext, receiptRun.id, async () => readStoredAuthContext())
            if (cancelled || lidlOnboardingRun !== receiptRun || expectedLidlWindowRef.current !== event.source) return
            const body = JSON.stringify({ run_id: receiptRun.id, receipt_id: receiptId, queue_id: queueId })
            const result = await awaitLidlDurableAck(
              () => fetchJson('/api/receipts/retailers/lidl/history/known-receipt', {
                method: 'POST', headers, body,
              }),
              async signal => {
                if (cancelled || lidlOnboardingRun !== receiptRun || expectedLidlWindowRef.current !== event.source) return null
                const proof = await fetchJson('/api/receipts/retailers/lidl/history/receipt-ack', {
                  method: 'POST', headers, body, signal,
                })
                return proof?.item?.queue_id === queueId ? { known: true, queue_id: queueId } : null
              },
              { onWaiting: () => setLidlWebProgress('Inhuis controleert of de Lidl-bon veilig is ontvangen…') },
            )
            if (cancelled || lidlOnboardingRun !== receiptRun || expectedLidlWindowRef.current !== event.source) return
            if (result?.known === true && result.queue_id === queueId) {
              receiptRun.queueIds.push(queueId)
              lidlOnboardingQueueIdRef.current = queueId
              lidlCounts.queued += 1
              setLidlCountsView({ ...lidlCounts })
              reusable = true
            } else if (result?.known !== false || result.queue_id !== null) {
              throw new Error('Eerder ontvangen Lidl-bon kon niet betrouwbaar worden bevestigd.')
            }
          }
          event.source.postMessage({ type: 'inhuis:lidl-ack', receipt_id: receiptId,
            ok: true, known: reusable }, LIDL_WEB_ORIGIN)
        } catch (err) {
          if (cancelled || lidlOnboardingRun !== receiptRun || expectedLidlWindowRef.current !== event.source) return
          const message = normalizeErrorMessage(err?.message) || 'Eerder ontvangen Lidl-bon kon niet worden bevestigd.'
          event.source.postMessage({ type: 'inhuis:lidl-ack', receipt_id: receiptId,
            ok: false, error: message }, LIDL_WEB_ORIGIN)
        }
        return
      }

      if (data.type === 'inhuis:lidl-progress') {
        setLidlPhase('fetching')
        setLidlWebProgress(String(data.message || 'Lidl-bonnen verwerken…'))
        if (Number.isSafeInteger(data.total) && data.total >= 0 && Number.isSafeInteger(data.processed) && data.processed >= 0 && data.processed <= data.total) {
          setLidlTransferProgress({ processed: data.processed, total: data.total })
        }
        return
      }

      if (data.type === 'inhuis:lidl-receipt') {
        setLidlPhase('importing')
        const receipt = data.receipt
        const receiptId = String(receipt?.id || '').trim()
        const products = Array.isArray(receipt?.products) ? receipt.products : []
        if (!/^\d{8,40}$/.test(receiptId) || !products.length) {
          lidlCounts.failed += 1
          setLidlCountsView({ ...lidlCounts })
          setLidlPhase('failed')
          if (onboardingMode) void markOnboardingStoreResult('lidl', 'failed')
          setLidlWebProgress('Lidl-bon bevat geen geldig bonnummer of artikelregels.')
          event.source?.postMessage({
            type: 'inhuis:lidl-ack',
            receipt_id: receiptId,
            ok: false,
            error: 'Lidl-bon bevat geen geldig bonnummer of artikelregels.',
          }, LIDL_WEB_ORIGIN)
          return
        }

        const receiptRun = lidlOnboardingRun
        try {
          // Local context rejects an already changed session without an extra
          // round trip. The staging endpoint still authenticates the live
          // session and locks the exact personal run for every receipt.
          if (!receiptRun) throw new Error('Lidl-import is niet meer aan een persoonlijke sessie gekoppeld.')
          const boundHeaders = await verifyRetailerQueueContext(receiptRun.expectedContext, receiptRun.id, async () => readStoredAuthContext())
          if (cancelled || lidlOnboardingRun !== receiptRun || expectedLidlWindowRef.current !== event.source) return
          const envelope = {
            schema_version: '1.0',
            provider: 'lidl',
            external_receipt_id: receiptId,
            receipt,
          }
          const result = await awaitLidlDurableAck(
            () => fetchJson('/api/receipts/retailers/import-queue', {
              method: 'POST', headers: boundHeaders, body: JSON.stringify([envelope]),
            }),
            async signal => {
              if (cancelled || lidlOnboardingRun !== receiptRun || expectedLidlWindowRef.current !== event.source) return null
              const proof = await fetchJson('/api/receipts/retailers/lidl/history/receipt-ack', {
                method: 'POST', headers: boundHeaders, signal,
                body: JSON.stringify({ run_id: receiptRun.id, receipt_id: receiptId, envelope }),
              })
              return proof?.item ? { received: 1, items: [proof.item], import_completed: false } : null
            },
            { onWaiting: () => setLidlWebProgress('Inhuis controleert of de Lidl-bon veilig is ontvangen…') },
          )
          if (cancelled || lidlOnboardingRun !== receiptRun || expectedLidlWindowRef.current !== event.source) return
          if (result?.received !== 1 || result?.import_completed !== false ||
              result?.items?.length !== 1 || !result.items[0]?.queue_id ||
              !['pending', 'processing', 'completed', 'review_required'].includes(result.items[0]?.status)) {
            // Unknown acknowledgement is not proof of a new receipt.
            lidlCounts.failed += 1
            setLidlCountsView({ ...lidlCounts })
            setLidlPhase('failed')
            setLidlWebProgress('Inhuis gaf geen herkenbaar Lidl-importresultaat terug.')
            event.source?.postMessage({
              type: 'inhuis:lidl-ack',
              receipt_id: receiptId,
              ok: false,
              error: 'Inhuis gaf geen herkenbaar importresultaat terug.',
            }, LIDL_WEB_ORIGIN)
            return
          }
          lidlCounts.queued += 1
          lidlOnboardingQueueIdRef.current = result.items[0].queue_id
          receiptRun.queueIds.push(result.items[0].queue_id)
          setLidlCountsView({ ...lidlCounts })
          setLidlWebProgress('Lidl: ' + lidlCounts.queued
            + ' bonnen veilig ontvangen; verwerking in Kassa volgt automatisch.')
          event.source?.postMessage({
            type: 'inhuis:lidl-ack',
            receipt_id: receiptId,
            ok: true,
          }, LIDL_WEB_ORIGIN)
        } catch (err) {
          if (cancelled || lidlOnboardingRun !== receiptRun || expectedLidlWindowRef.current !== event.source) return
          lidlCounts.failed += 1
          const message = normalizeErrorMessage(err?.message) || 'De Lidl-bon kon niet worden geïmporteerd.'
          setLidlCountsView({ ...lidlCounts })
          setLidlPhase('failed')
          setLidlWebProgress(message)
          event.source?.postMessage({
            type: 'inhuis:lidl-ack',
            receipt_id: receiptId,
            ok: false,
            error: message,
          }, LIDL_WEB_ORIGIN)
          if (lidlImportPageMountedRef.current) showFeedback({
            key: 'lidl-receipt-import', variant: 'error', title: 'Lidl-bon importeren', message,
          })
        }
        return
      }

      if (data.type === 'inhuis:lidl-complete') {
        if (!lidlOnboardingRun) return
        const completedRun = lidlOnboardingRun
        completedRun.completing = true
        if (lidlCounts.failed === 0 && lidlCounts.queued === 0) {
          try {
            await refreshLatestImportDates({ resetPeriods: true })
          } catch {
            // Receipt results are already acknowledged; date display can retry next visit.
          }
        }
        setLidlCountsView({ ...lidlCounts })
        void refreshHistoricalProgress()
        setLidlPhase(lidlCounts.failed ? 'failed' : lidlCounts.queued ? 'queued' : 'completed')
        if (lidlOnboardingRun === completedRun && expectedLidlWindowRef.current === event.source) {
          try {
            if (lidlCounts.failed || !lidlOnboardingRun ||
                data.mode !== 'history' || data.count !== lidlCounts.queued ||
                data.from_date !== lidlOnboardingRun.period.from_date ||
                data.to_date !== lidlOnboardingRun.period.to_date ||
                lidlOnboardingRun.queueIds.length !== lidlCounts.queued) {
              throw new Error('Lidl heeft niet alle geselecteerde kassabonnen aantoonbaar afgerond.')
            }
            const boundHeaders = await verifyJumboImportContext(completedRun.expectedContext, () => fetchJson('/api/session'))
            if (cancelled || lidlOnboardingRun !== completedRun || expectedLidlWindowRef.current !== event.source) return
            const result = await fetchJson('/api/receipts/retailers/lidl/history/complete', {
              method: 'POST', headers: boundHeaders,
              body: JSON.stringify({
                run_id: completedRun.id,
                queue_ids: completedRun.queueIds,
                from_date: completedRun.period.from_date,
                to_date: completedRun.period.to_date,
              }),
            })
            if (cancelled || lidlOnboardingRun !== completedRun || expectedLidlWindowRef.current !== event.source) return
            if (result?.scan_complete !== true || result.staged_receipts !== lidlCounts.queued) {
              throw new Error('Lidl-voltooiing is niet door Inhuis bevestigd.')
            }
            let nativeFinished = false
            const finishNative = () => {
              if (nativeFinished) return
              nativeFinished = true
              if (!cancelled && event.source === nativeLidlTransportRef.current) {
                event.source.postMessage({ type: 'inhuis:lidl-finish' }, LIDL_WEB_ORIGIN)
              }
            }
            if (onboardingMode) {
              // Close the native retailer handoff after safe receipt transfer.
              // Personal Kassa processing may continue while Inhuis is visible.
              const current = await currentStoreOnboarding()
              if (cancelled || lidlOnboardingRun !== completedRun || expectedLidlWindowRef.current !== event.source) return
              if (current?.personal === true) finishNative()
              await markOnboardingStoreResult('lidl', lidlCounts.queued ? 'success' : 'empty',
                lidlOnboardingQueueIdRef.current, completedRun.id, finishNative)
              // The central confirmation owns the result and any error feedback.
              // Never publish a second transfer warning after a completed scan.
              return
            } else {
              finishNative()
              await confirmRegularHistory('lidl', completedRun.id, completedRun.expectedContext)
              return
            }
          } catch (error) {
            if (cancelled || lidlOnboardingRun !== completedRun || expectedLidlWindowRef.current !== event.source) return
            lidlCounts.failed += 1
            setLidlPhase('failed')
            await markOnboardingStoreResult('lidl', 'failed')
            showFeedback({ variant: 'error', title: 'Lidl-import onvolledig',
              message: normalizeErrorMessage(error?.message) || 'Controleer de Lidl-geschiedenis opnieuw.' })
            return
          }
        }
        // A stale browser callback has no current personal-run proof.
        // Never publish a receipt or completion result for that callback.
        return
      }

      if (data.type === 'inhuis:lidl-error') {
        if (onboardingMode) void markOnboardingStoreResult('lidl', 'failed')
        const message = String(data.message || 'De Lidl-webimport is mislukt.')
        setLidlPhase('failed')
        setLidlWebProgress(message)
        if (lidlImportPageMountedRef.current) showFeedback({
          key: 'lidl-receipt-import', variant: 'error', title: 'Lidl-webimport', message,
        })
      }
    }

    const handleNative = event => {
      if (event.detail?.origin === LIDL_WEB_ORIGIN) void handleMessage(event.detail)
    }
    window.addEventListener('message', handleMessage)
    window.addEventListener('inhuis-lidl-native-message', handleNative)
    return () => {
      cancelled = true
      window.removeEventListener('message', handleMessage)
      window.removeEventListener('inhuis-lidl-native-message', handleNative)
    }
  }, [showFeedback])

  // The Android bridge is injected after a fresh document loads (including
  // the AH return). Start only once the real bridge, persisted selection,
  // receipt handlers and import period are ready. Never auto-open a popup
  // in Chrome, a PWA or the iOS probe.
  useEffect(() => {
    if (!onboardingMode || !nativeJumbo || !nativeJumboShell() || isLoading || personalImportWaiting ||
        !storeOnboarding?.available || storeOnboarding.auto_import_enabled === false ||
        !storeOnboarding.selected.includes(activeProvider) ||
        isFinishedStoreResult(storeOnboarding.results?.[activeProvider]) ||
        !['jumbo', 'lidl'].includes(activeProvider) ||
        nativeAutoOpenedRef.current === activeProvider) return
    if (activeProvider === 'lidl' && (!lidlWindow || lidlWindowSaving)) return
    nativeAutoOpenedRef.current = activeProvider
    setSetupHelpStore('')
    if (activeProvider === 'jumbo') {
      if (nativeJumboTransportRef.current) return
      setJumboPhase('waiting')
      setJumboProgress(null)
      setJumboPocProgress('Jumbo wordt geopend. Inhuis haalt de bonnen daarna automatisch op.')
      setJumboPocResult(null)
      setJumboImportCandidate(null)
      if (!openJumboFromInhuis()) {
        setJumboPhase('failed')
        void markOnboardingStoreResult('jumbo', 'failed')
      }
    } else if (!nativeLidlTransportRef.current) {
      void openLidlWithSavedPeriod().then(opened => {
        if (opened === false) {
          setLidlPhase('failed')
          void markOnboardingStoreResult('lidl', 'failed')
        }
      })
    }
  }, [onboardingMode, nativeJumbo, isLoading, activeProvider, storeOnboarding, lidlWindow, lidlWindowSaving, personalImportWaiting])

  useEffect(() => {
    const hash = String(window.location.hash || '')
    if (!hash.startsWith(JUMBO_POC_FRAGMENT_PREFIX)) return
    jumboReturningRef.current = true
    setSetupHelpStore('')
    setActiveProvider('jumbo')

    // A previous date-specific favorite carries no original session binding.
    // Never adopt its receipt payload into the currently active account.
    setJumboPhase('failed')
    setJumboImportCandidate(null)
    setJumboPocResult(null)
    setJumboPocProgress('Gebruik de nieuwe Inhuis-favoriet en open Jumbo vanuit Winkelkoppelingen.')
    showFeedback({ variant: 'warning', title: 'Jumbo-favoriet vernieuwen',
      message: 'Deze oude favoriet is niet meer veilig gekoppeld aan je Inhuis-account. Vervang de favoriet en probeer opnieuw.' })
    window.history.replaceState(null, '', window.location.pathname + window.location.search)
  }, [showFeedback])

  // Both regular browser routes and the existing desktop preview use the
  // same current personal run evidence as onboarding. No repeat staging.
  async function confirmRegularHistory(provider, runId, expectedContext) {
    const name = provider === 'lidl' ? 'Lidl' : 'Jumbo'
    const setPhase = provider === 'lidl' ? setLidlPhase : setJumboPhase
    const setMessage = provider === 'lidl' ? setLidlWebProgress : setJumboPocProgress
    const setProgress = provider === 'lidl' ? setLidlTransferProgress : setJumboProgress
    const canContinue = () => lidlImportPageMountedRef.current &&
      jumboImportContextMatches(expectedContext, readStoredAuthContext())
    if (!canContinue()) return
    setPersonalImportWaiting(true)
    setPhase('importing')
    setMessage(name + '-bonnen ontvangen. Inhuis controleert de verwerking in Kassa…')
    setProgress(null)
    try {
      const completed = await awaitPersonalHistoryCompletion(provider, runId, {
        canContinue, waitWhilePaused: true,
        onProgress: progress => {
          setProgress({ processed: progress.processed, total: progress.total })
          setMessage(!progress.queue_completed && progress.maintenance_paused
            ? 'De bonverwerking is tijdelijk gepauzeerd wegens onderhoud.'
            : !progress.queue_completed && progress.auto_import_enabled === false
              ? 'Automatische bonverwerking is tijdelijk gepauzeerd door Platformbeheer.'
              : progress.processed + ' van ' + progress.total + ' bonnen verwerkt in Kassa.')
        },
      })
      if (!canContinue()) return
      setPhase('completed')
      const message = completed.total + ' van ' + completed.total + ' bonnen verwerkt in Kassa.'
      setMessage(message)
      showFeedback({ key: provider + '-receipt-import', variant: 'success',
        title: name + '-bonnen verwerkt', message })
      try { await refreshLatestImportDates({ resetPeriods: true }) } catch { /* Retry on next visit. */ }
      if (canContinue()) await refreshHistoricalProgress()
    } catch (error) {
      if (!canContinue()) return
      setPhase('failed')
      const message = normalizeErrorMessage(error?.message) || 'De bonverwerking kon niet worden bevestigd.'
      setMessage(message)
      showFeedback({ key: provider + '-receipt-import', variant: 'error',
        title: name + '-bonverwerking', message })
      await refreshHistoricalProgress()
    } finally {
      if (lidlImportPageMountedRef.current) setPersonalImportWaiting(false)
    }
  }

  async function confirmJumboImport() {
    // Desktop onboarding uses the current automatic run; old URL fragments
    // are not authorized to stage an unbound receipt or finish onboarding.
    const run = jumboAutomaticRunRef.current
    if (onboardingMode || !jumboImportCandidate || jumboImportBusy || !run?.manual ||
        !run.previewReceived || run.failed || run.complete) return
    setJumboImportBusy(true)
    setJumboPhase('validating')
    setJumboProgress(null)
    try {
      const headers = await verifyJumboImportContext(run.expectedContext, () => fetchJson('/api/session'))
      const reserved = await fetchJson('/api/receipts/retailers/jumbo/history/begin', {
        method: 'POST', headers, body: JSON.stringify(run.period),
      })
      if (!/^[0-9a-f-]{36}$/.test(String(reserved?.run_id || '')) ||
          reserved.from_date !== run.period.from_date || reserved.to_date !== run.period.to_date) {
        throw new Error('Jumbo-importperiode kon niet veilig worden vastgelegd.')
      }
      const queued = await stageJumboBatch(
        jumboImportCandidate,
        async (envelopes) => fetchJson('/api/receipts/retailers/import-queue', {
          method: 'POST',
          headers: await verifyRetailerQueueContext(run.expectedContext, reserved.run_id, () => fetchJson('/api/session')),
          body: JSON.stringify(envelopes),
        }),
        buildJumboImportEnvelope,
      )
      const result = await fetchJson('/api/receipts/retailers/jumbo/history/complete', {
        method: 'POST',
        headers: await verifyJumboImportContext(run.expectedContext, () => fetchJson('/api/session')),
        body: JSON.stringify({ run_id: reserved.run_id, queue_ids: queued.map(item => item.queue_id) }),
      })
      if (result?.scan_complete !== true || result.staged_receipts !== queued.length) {
        throw new Error('Jumbo-afronding werd niet door Inhuis bevestigd.')
      }
      run.complete = true
      setJumboImportCandidate(null)
      setJumboPocResult(null)
      await confirmRegularHistory('jumbo', reserved.run_id, run.expectedContext)
    } catch (err) {
      const message = normalizeErrorMessage(err?.message) || 'De Jumbo-bon kon niet veilig worden geïmporteerd.'
      const progress = err?.jumboProcessed != null
        ? ' (' + err.jumboProcessed + ' al verwerkt; veilig gestopt bij volgende bon.)'
        : ''
      setJumboPhase('failed')
      if (onboardingMode) await markOnboardingStoreResult('jumbo', 'failed')
      setJumboPocProgress(message + progress)
      showFeedback({ variant: 'error', title: 'Jumbo kassabon', message: message + progress })
    } finally {
      setJumboImportBusy(false)
    }
  }

  async function startAhLogin() {
    setAhBusy(true)
    try {
      const returnTo = window.location.origin + (onboardingMode ? '/onboarding/winkels' : '/instellingen/winkelkoppelingen')
      const nativeAh = Boolean(nativeJumboShell())
      const data = await fetchJson(
        '/api/receipts/retailers/ah/connect?return_to=' + encodeURIComponent(returnTo) +
          (onboardingMode ? '&onboarding=true' : ''),
      )
      if (!data?.login_url) throw new Error('AH-loginadres ontbreekt.')
      const login = new URL(data.login_url)
      if (login.username || login.password || login.search || login.hash ||
          !/^\/ah-oauth\/launch\/[A-Za-z0-9_-]+$/.test(login.pathname) ||
          (nativeAh ? !validNativeAhLoginUrl(login.href, window.location.origin) :
            (window.location.protocol === 'https:' && login.protocol !== 'https:')) ||
          !['https:', 'http:'].includes(login.protocol)) {
        throw new Error('De AH-aanmeldroute is niet veilig bereikbaar via HTTPS. Controleer de beveiligde AH-koppeling.')
      }
      sessionStorage.removeItem('inhuis-ah-attempt')
      if (/^[0-9a-f-]{36}$/i.test(String(data.attempt_id || ''))) sessionStorage.setItem('inhuis-ah-attempt', data.attempt_id)
      ahLoginNavigatingRef.current = true
      if (nativeAh) {
        if (!openNativeAhLogin(data.login_url)) {
          throw new Error('De beveiligde Android-AH-browser kon niet worden geopend.')
        }
      } else window.location.assign(data.login_url)
    } catch (err) {
      ahLoginNavigatingRef.current = false
      setAhBusy(false)
      if (onboardingMode) await markOnboardingStoreResult('ah', 'failed')
      showFeedback({
        variant: 'error',
        title: 'Albert Heijn koppelen',
        message: normalizeErrorMessage(err?.message) || 'De AH-login kon niet worden gestart.',
      })
    }
  }

  function restoreAhHistoryProof(status) {
    if (status?.full_history_confirmed === true) {
      setAhPhase('completed')
      setAhSyncProgress('Volledige AH-historie door Inhuis bevestigd.')
      return true
    }
    const proof = status?.initial_history_proof
    if (proof?.status === 'partial') {
      setAhPhase('partial')
      setAhSyncProgress(describeAhPartial(proof))
      return 'partial'
    }
    return null
  }

  async function recoverAhOnboardingProof(expectedContext) {
    // Read-only recovery: a lost response must never manufacture success or
    // cause a second import. Only the server's personal full-history proof counts.
    if (onboardingMode) {
      const canContinue = () => ahSyncPageMountedRef.current &&
        jumboImportContextMatches(expectedContext, readStoredAuthContext())
      let idleChecks = 0
      while (idleChecks < 12 && canContinue()) {
        try {
          const status = await loadAhStatus()
          if (!canContinue()) return null
          const confirmed = restoreAhHistoryProof(status)
          if (confirmed !== null) return confirmed
          const activity = describeMeasuredImportActivity(status?.sync_activity, 'ah')
          if (activity && status.sync_activity.age_seconds <= 30) {
            // An observed live scan can last much longer than one minute.
            idleChecks = 0
            setAhPhase(activity.phase)
            setAhProgress(activity.progress)
            setAhSyncProgress(activity.message)
          } else idleChecks += 1
        } catch { idleChecks += 1 /* a read failure is not an import failure */ }
        if (idleChecks < 12 && canContinue()) await new Promise(resolve => window.setTimeout(resolve, 5000))
      }
    }
    setAhPhase('idle')
    setAhSyncProgress('AH-import nog niet bevestigd. Controleer de status of probeer opnieuw.')
    return null
  }

  async function syncAhReceipts({ fullHistory = false } = {}) {
    setAhBusy(true)
    setAhPhase('fetching')
    setAhCounts(null)
    setAhProgress(null)
    setAhSyncProgress('AH-bonnen worden opgehaald en gecontroleerd…')
    const expectedContext = snapshotJumboImportContext(readStoredAuthContext())
    let polling = true
    let pollTimer
    const canPoll = () => polling && ahSyncPageMountedRef.current &&
      jumboImportContextMatches(expectedContext, readStoredAuthContext())
    const stopPolling = () => {
      polling = false
      if (pollTimer !== undefined) window.clearTimeout(pollTimer)
    }
    async function pollAhActivity() {
      if (!canPoll()) return
      try {
        const status = await fetchJson('/api/receipts/retailers/ah/status', { cache: 'no-store' })
        if (!canPoll()) return
        const activity = describeMeasuredImportActivity(status?.sync_activity, 'ah')
        if (activity) {
          setAhPhase(activity.phase)
          setAhProgress(activity.progress)
          setAhSyncProgress(activity.message)
        }
      } catch { /* No progress measurement is not a failed import. */ }
      if (canPoll()) pollTimer = window.setTimeout(pollAhActivity, 2000)
    }
    try {
      if (onboardingMode) {
        const status = await loadAhStatus()
        const confirmed = restoreAhHistoryProof(status)
        if (confirmed !== null) return confirmed
        // The flag can change while the user is in the AH login browser.
        // Do not start a new automatic first sync in that case.
        const current = await fetchStoreOnboardingProgress()
        setStoreOnboarding(current)
        if (current.auto_import_enabled === false) throw new AutoImportPausedError()
      }
      pollTimer = window.setTimeout(pollAhActivity, 500)
      const result = await fetchJson('/api/receipts/retailers/ah/sync', {
        method: 'POST',
        body: JSON.stringify({ limit: 100, full_history: Boolean(onboardingMode || fullHistory) }),
      })
      if (result?.sync_in_progress === true) {
        setAhSyncProgress('Een AH-import loopt al. Het resultaat wordt nog gecontroleerd.')
        return await recoverAhOnboardingProof(expectedContext)
      }
      stopPolling()
      const found = Number(result?.receipts_found || 0)
      const processed = Number(result?.receipts_processed || 0)
      const skipped = Number(result?.receipts_skipped_known || 0)
      const failed = Number(result?.receipts_failed || 0)
      const backfill = result?.source_pdf_backfill
      const pdfSummary = backfill && (backfill.stored || backfill.unavailable || backfill.storage_failed)
        ? ' Originele PDF bij bestaande bonnen: ' + Number(backfill.stored || 0) + ' toegevoegd, '
          + Number(backfill.unavailable || 0) + ' niet ontvangen, ' + Number(backfill.storage_failed || 0) + ' niet opgeslagen.'
        : ''
      const summary = found + ' gevonden · ' + processed + ' nieuw verwerkt · ' + skipped + ' al bekend · ' + failed + ' mislukt.' + pdfSummary
      const failureCounts = new Map()
      const diagnosticCounts = new Map()
      const increment = (map, code) => map.set(code, (map.get(code) || 0) + 1)
      for (const entry of Array.isArray(result?.errors) ? result.errors : []) {
        const code = Object.hasOwn(AH_REASON_LABELS, entry?.reason_code) ? entry.reason_code : 'other_import_failure'
        increment(failureCounts, code)
        const diagnostic = entry?.structure_diagnostic
        if (code !== 'missing_article_lines' || !diagnostic) continue
        const probe = diagnostic.basic_query_status === 'unavailable' ? 'basic_query_unavailable'
          : diagnostic.basic_query_status === 'identity_conflict' ? 'basic_query_identity_conflict'
          : diagnostic.basic_query_status
        if (Object.hasOwn(AH_SOURCE_DIAGNOSTIC_LABELS, probe) && String(probe).startsWith('basic_query_')) increment(diagnosticCounts, probe)
        if (typeof diagnostic.original_pdf_available === 'boolean') increment(diagnosticCounts,
          diagnostic.original_pdf_available ? 'missing_products_pdf_available' : 'missing_products_pdf_unavailable')
      }
      const formatCounts = (counts, labels) => [...counts].map(([code, count]) => labels[code] + ' (' + count + ')').join('; ')
      const failureDiagnosis = failed ? 'Redenen: ' + (formatCounts(failureCounts, AH_REASON_LABELS) || 'Nog onbekend') + '.' : ''
      const lineDiagnostic = diagnosticCounts.size ? ' Aanvullende broncontrole (aantallen kunnen overlappen): ' +
        formatCounts(diagnosticCounts, AH_SOURCE_DIAGNOSTIC_LABELS) + '.' : ''
      setAhCounts({ new: processed, known: skipped, refreshed: 0, failed })
      if (Number.isSafeInteger(found) && found >= 0 && Number.isSafeInteger(processed + skipped) && processed + skipped >= 0 && processed + skipped <= found) {
        setAhProgress({ processed: processed + skipped, total: found })
      }
      setAhPhase(failed ? (processed + skipped > 0 ? 'partial' : 'failed') : 'completed')
      setAhSyncProgress(summary + (failureDiagnosis ? ' ' + failureDiagnosis : '') + (lineDiagnostic ? ' ' + lineDiagnostic : ''))
      if (!ahSyncPageMountedRef.current) return
      const status = await loadAhStatus()
      const partialConfirmed = status?.initial_history_proof?.status === 'partial'
      // The warning is displayed after stock processing and automatic
      // navigation, not as a blocking popup while processing continues.
      if (!onboardingMode || (failed && !partialConfirmed)) showFeedback({
        key: 'ah-receipt-sync',
        variant: failed ? 'warning' : 'success',
        title: failed ? (processed + skipped > 0 ? 'AH-synchronisatie deels gelukt' : 'AH-synchronisatie mislukt') : 'AH-synchronisatie afgerond',
        message: summary,
        detail: failed
          ? failureDiagnosis + (lineDiagnostic ? ' ' + lineDiagnostic : '') + ' Mislukte bonnen worden bij een volgende synchronisatie opnieuw geprobeerd.'
          : processed ? 'De nieuwe bonnen staan nu in Kassa.' : 'Er waren geen nieuwe bonnen om te verwerken.',
      })
      await refreshHistoricalProgress()
      if (onboardingMode) {
        if (status?.full_history_confirmed === true) return true
        if (partialConfirmed) return 'partial'
        return false
      }
      return failed === 0
    } catch (err) {
      stopPolling()
      if (err instanceof AutoImportPausedError) throw err
      const message = normalizeErrorMessage(err?.message) || 'De AH-bonnen konden niet worden opgehaald.'
      if (onboardingMode) {
        setAhSyncProgress('Verbinding onderbroken. Inhuis controleert het bestaande importresultaat.')
        return await recoverAhOnboardingProof(expectedContext)
      }
      setAhPhase('failed')
      setAhSyncProgress('AH-synchronisatie mislukt. ' + message)
      if (!ahSyncPageMountedRef.current) return
      showFeedback({
        key: 'ah-receipt-sync',
        variant: 'error',
        title: 'AH-bonnen ophalen',
        message,
      })
      return false
    } finally {
      stopPolling()
      setAhBusy(false)
    }
  }

  async function disconnectAh() {
    setAhBusy(true)
    try {
      const result = await fetchJson('/api/receipts/retailers/ah/connect', { method: 'DELETE' })
      setAhConnection(result)
      showFeedback({ variant: 'success', message: 'Albert Heijn is ontkoppeld.' })
    } catch (err) {
      showFeedback({
        variant: 'error',
        message: normalizeErrorMessage(err?.message) || 'Albert Heijn kon niet worden ontkoppeld.',
      })
    } finally {
      setAhBusy(false)
    }
  }

  function openEditor(row) {
    setStatus('')
    setError('')
    setEditingCode(row.providerCode)
    setCardNumber(row.cardNumber || '')
  }

  function closeEditor() {
    setEditingCode('')
    setCardNumber('')
  }

  function handleReceiptConnectionAction(row) {
    if (!row || personalImportWaiting) return
    setEditingCode('')
    setActiveProvider(row.providerCode)
  }

  useEffect(() => {
    if (!activeProvider || onboardingMode) return
    document.querySelector('[data-testid="receipt-connection-details"]')?.scrollIntoView({
      behavior: 'smooth', block: 'start',
    })
  }, [activeProvider, onboardingMode])

  function handleStoreConnectionAction(row) {
    if (row?.providerCode === 'aldi') return
    if (row?.connectionSource === 'ah_account') {
      closeEditor()
      document.querySelector('[data-testid="ah-digital-receipts"]')?.scrollIntoView({
        behavior: 'smooth',
        block: 'start',
      })
      return
    }
    openEditor(row)
  }

  async function handleSave() {
    if (!editingRow || !household || editingRow.providerCode === 'aldi') return
    const trimmed = String(cardNumber || '').trim()
    if (!trimmed) {
      setError('Kaartnummer is verplicht.')
      return
    }
    setIsSaving(true)
    setError('')
    setStatus('')
    try {
      if (editingRow.connection?.id) {
        await fetchJson(`/api/store-connections/${editingRow.connection.id}`, {
          method: 'PUT',
          body: JSON.stringify({ external_account_ref: trimmed }),
        })
        setStatus(`${editingRow.providerName} is bijgewerkt.`)
      } else {
        await fetchJson('/api/store-connections', {
          method: 'POST',
          body: JSON.stringify({
            household_id: household.id,
            store_provider_code: editingRow.providerCode,
            external_account_ref: trimmed,
          }),
        })
        setStatus(`${editingRow.providerName} is gekoppeld.`)
      }
      await loadPageData()
      setEditingCode('')
      setCardNumber('')
    } catch (err) {
      setError(normalizeErrorMessage(err?.message) || 'De winkelkoppeling kon niet worden opgeslagen.')
    } finally {
      setIsSaving(false)
    }
  }

  async function finishGuidance() {
    if (!onboardingMode || !storeOnboarding?.available) {
      onFinish?.()
      return
    }
    if (storeOnboardingBusy || personalImportWaiting) return
    // "Later koppelen" must persist an intentional opt-out: an unfinished
    // selection must not force the user back to onboarding at next login.
    // Previously confirmed stores stay intact; settings can reconnect others.
    const completed = storeOnboarding.selected.filter(code =>
      isFinishedStoreResult(storeOnboarding.results?.[code]))
    if (completed.length === storeOnboarding.selected.length && !storeOnboarding.personal) {
      onFinish?.()
      return
    }
    setStoreOnboardingBusy(true)
    try {
      const expectedContext = snapshotJumboImportContext(readStoredAuthContext())
      const confirmed = await awaitHistoricalStockConfirmation(
        () => saveStoreOnboardingSelection(completed),
        { canContinue: () => lidlImportPageMountedRef.current &&
            jumboImportContextMatches(expectedContext, readStoredAuthContext()) },
      )
      setStoreOnboarding(confirmed)
      setPendingStoreSelection(null)
      finishConfirmedOnboarding(confirmed)
    } catch (error) {
      showFeedback({ variant: 'error', title: 'Winkels later koppelen',
        message: normalizeErrorMessage(error?.message) ||
          'De keuze kon niet worden opgeslagen. Probeer opnieuw.' })
    } finally {
      setStoreOnboardingBusy(false)
    }
  }

  return (
    <AppShell title={onboardingMode ? 'Winkels aansluiten' : 'Winkelkoppelingen'} showExit={false}>
      <div style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(0, 1fr)',
        gap: '16px',
        width: '100%',
        maxWidth: '760px',
        minWidth: 0,
        margin: '0 auto',
      }} data-testid="store-connections-page" data-onboarding={onboardingMode ? "true" : undefined}>
        {!onboardingMode ? (
          <Card>
            <details data-testid="store-connections-help" open={connectionHelpOpen}
              onToggle={(event) => setConnectionHelpOpen(event.currentTarget.open)}>
              <summary style={{ cursor: 'pointer', fontWeight: 700 }}>Uitleg: winkels koppelen en bonnen ophalen</summary>
              <div style={{ display: 'grid', rowGap: '8px', marginTop: '10px' }}>
                <p style={{ margin: 0 }}>1. Kies een winkel in het overzicht. Albert Heijn vraagt om een
                  aanmelding bij Mijn AH; daarna keer je terug naar Winkelkoppelingen.
                  Lidl en Jumbo gebruiken op je telefoon een apart in te stellen bladwijzerscript. Volg de mobiele stappen om de bonnen daadwerkelijk op te halen.</p>
                <p style={{ margin: 0 }}>2. Controleer of AH gekoppeld is en tik op Nu synchroniseren als je
                  bonnen wilt ophalen. Geen gevonden bonnen kan correct zijn. Historische aankopen
                  toont opgeslagen bonrecords en verwerkingen, niet het totaal bij de winkel.</p>
                <p style={{ margin: 0 }}>3. Inhuis kun je via Terug of het dashboard verder gebruiken.
                  Boodschappen, Kassa en Voorraad vind je via de actiebalk;
                  onder Meer staan andere functies en Instellingen.</p>
                <div>
                  <Button type="button" variant="secondary" onClick={() => navigate('/home')}
                    data-testid="store-connections-guide-dashboard">
                    Bekijk dashboard
                  </Button>
                </div>
              </div>
            </details>
          </Card>
        ) : null}
        {onboardingMode ? (
          storeOnboarding?.available ? (
            <StoreOnboardingSelection
              selected={visibleOnboardingSelection}
              results={storeOnboarding.results}
              processingProvider={personalImportWaiting ? activeProvider : ''}
              ahPartialProof={storeOnboarding.ah_initial_history_proof}
              importPaused={storeOnboarding.auto_import_enabled === false}
              busy={storeOnboardingBusy || personalImportWaiting || isLoading || ahBusy || jumboImportBusy || lidlWindowSaving || (nativeJumbo && ((activeProvider === 'jumbo' && jumboPhase !== 'failed') || (activeProvider === 'lidl' && lidlPhase !== 'failed')))}
              onSelect={chooseOnboardingStore}
              onStart={startOnboardingStore}
              onRetry={startOnboardingStore}
              onLater={finishGuidance}
            />
          ) : isLoading ? (
            <Card><p data-testid="store-onboarding-loading">Winkelkeuze laden…</p></Card>
          ) : storeOnboarding?.available === false ? (
            <Card>
              <p data-testid="store-onboarding-unavailable">De eerste winkelonboarding is niet actief voor dit huishouden. Winkels kun je via Instellingen koppelen.</p>
              <Button type="button" variant="secondary" onClick={finishGuidance}>Naar dashboard</Button>
            </Card>
          ) : (
            <Card>
              <Button type="button" onClick={() => void loadPageData()} data-testid="store-onboarding-retry">Opnieuw proberen</Button>
            </Card>
          )
        ) : null}
        {activeProvider === 'ah' && ahPhase ? (
          <Card><ImportProgress store="Albert Heijn" phase={ahPhase} message={ahSyncProgress}
            processed={ahProgress?.processed} total={ahProgress?.total}
            counts={ahCounts} counterUnit={ahProgress?.unit} counterLabel={ahProgress?.label} showPercent testId="ah-sync-progress" /></Card>
        ) : null}
        {activeProvider === 'jumbo' && jumboPhase ? (
          <Card><ImportProgress store="Jumbo" phase={jumboPhase} message={jumboPocProgress}
            processed={jumboProgress?.processed} total={jumboProgress?.total}
            counts={jumboProgress?.counts} counterUnit={jumboProgress?.unit}
            counterLabel={jumboProgress?.label || (personalImportWaiting ? 'verwerkt' : 'ontvangen')}
            showPercent={onboardingMode} testId="jumbo-poc-progress" /></Card>
        ) : null}
        {activeProvider === 'lidl' && lidlPhase ? (
          <Card><ImportProgress store="Lidl" phase={lidlPhase} message={lidlWebProgress}
            processed={lidlTransferProgress?.processed} total={lidlTransferProgress?.total}
            counts={lidlCountsView} counterUnit={lidlTransferProgress?.unit}
            counterLabel={lidlTransferProgress?.label || (personalImportWaiting ? 'verwerkt' : 'ontvangen')}
            showPercent={onboardingMode} testId={onboardingMode ? 'lidl-onboarding-progress' : 'lidl-web-progress'} /></Card>
        ) : null}
        {!onboardingMode ? <Card>
          <div data-testid="receipt-connections-overview" style={{ display: 'grid', gap: '12px', minWidth: 0 }}>
            <h3 style={{ margin: 0 }}>Mijn winkelkoppelingen</h3>

            {isMobileViewport ? (
              <div className="rz-receipt-connection-mobile-heading" data-testid="receipt-connection-mobile-heading" role="group" aria-label="Kolommen winkelkoppelingen">
                <span>Winkel</span>
                <span>Status</span>
                <span>Laatst bijgewerkt</span>
              </div>
            ) : null}
            <DataTable
              columns={receiptConnectionColumns}
              data={digitalReceiptRows}
              getRowKey={row => row.providerCode}
              dataTestId="receipt-connections-overview-table"
              tableClassName="rz-store-review-table rz-receipt-connection-compact-table"
              wrapperClassName={isMobileViewport ? 'rz-receipt-connections-mobile' : ''}
              emptyMessage="Geen winkelkoppelingen beschikbaar."
              stickyHeader={false}
              stickyFilters={false}
            />
          </div>
        </Card> : null}

        {!onboardingMode ? <Card>
          <HistoricalImportProgress
            summary={historySummary}
            loading={historyLoading}
            error={historyError}
            onRefresh={refreshHistoricalProgress}
          />
        </Card> : null}

        {activeProvider ? <div data-testid="receipt-connection-details" /> : null}

        {activeProvider === 'ah' && !onboardingMode ? (
        <Card>
          <div data-testid="ah-digital-receipts" style={{ display: 'grid', rowGap: '12px', maxWidth: '680px' }}>
            <div>
              <h3 style={{ margin: 0 }}>Albert Heijn digitale bonnen</h3>
              <p style={{ margin: '6px 0 0', color: '#667085' }}>
                Status: <strong>{ahConnection?.connected ? 'gekoppeld' : 'niet gekoppeld'}</strong>.
                {ahConnection?.connected ? ' Inhuis haalt automatisch ongeveer ieder kwartier nieuwe AH-bonnen op.' : ''}
                {ahConnection?.last_sync_at ? <> Laatst gesynchroniseerd: <strong>{formatLastSync(ahConnection.last_sync_at)}</strong>.</> : null}
              </p>
            </div>

            {ahConnection?.connected ? <AhImportOutcome refreshKey={ahConnection} showEmpty /> : null}
            {!ahConnection?.connected ? (
              <div style={{ display: 'grid', rowGap: '10px' }}>
                <div style={{ color: '#667085' }}>
                  Tik of klik op Koppelen en meld je aan bij Albert Heijn. Inhuis regelt daarna de toegang en het ophalen van nieuwe bonnen.
                </div>
                <div>
                  <Button type="button" onClick={startAhLogin} disabled={ahBusy || isLoading} data-testid="ah-connect-start">
                    {ahBusy ? 'AH-login openen…' : 'Albert Heijn koppelen'}
                  </Button>
                </div>
              </div>
            ) : (
              <div style={{ display: 'flex', columnGap: '12px', rowGap: '12px', flexWrap: 'wrap' }}>
                <Button type="button" onClick={() => void syncAhReceipts()} disabled={ahBusy} data-testid="ah-sync-receipts">
                  {ahBusy ? 'AH-bonnen ophalen…' : 'Nu synchroniseren'}
                </Button>
                <Button type="button" variant="secondary" onClick={() => void syncAhReceipts({ fullHistory: true })} disabled={ahBusy} data-testid="ah-sync-full-history">
                  Volledige historie controleren
                </Button>
                <Button type="button" variant="secondary" onClick={disconnectAh} disabled={ahBusy} data-testid="ah-disconnect">
                  Ontkoppelen
                </Button>
              </div>
            )}

          </div>
        </Card>
        ) : null}

        {needsNativeChoice && ['jumbo', 'lidl'].includes(activeProvider) && !personalImportWaiting ? (
          <Card>
            <div data-testid="onboarding-native-android-required" role="status" style={{ display: 'grid', gap: 8 }}>
              <h3 style={{ margin: 0 }}>Ga verder in de Inhuis-app</h3>
              <p style={{ margin: 0 }}>Open de native Inhuis Android-app en log in met hetzelfde Inhuis-account. Je winkelkeuze en ontvangen kassabonnen blijven bewaard. In de app worden Jumbo en Lidl automatisch geopend.</p>
              <Button type="button" variant="secondary" data-testid="onboarding-explicit-browser-choice" onClick={() => setBrowserOnboardingChosen(true)}>
                Toch koppelen via de browser
              </Button>
            </div>
          </Card>
        ) : null}

        {activeProvider === 'jumbo' && !(onboardingMode && nativeJumbo) && !needsNativeChoice && !personalImportWaiting ? (
        <Card>
          <RetailerReceiptPanel
            retailer="Jumbo"
            testId="jumbo-receipt-poc"
            nativeAutomatic={nativeJumbo}
            showSetupHelp={!nativeJumbo}
            hideDates={mobileRetailer || onboardingMode}
            isMobileViewport={isMobileViewport}
            from={jumboFrom}
            to={jumboTo}
            fromTestId="jumbo-from-date"
            toTestId="jumbo-to-date"
            onFromChange={(event) => {
              setJumboFrom(event.target.value)
              setJumboImportCandidate(null)
              setJumboPocResult(null)
            }}
            onToChange={(event) => {
              setJumboTo(event.target.value)
              setJumboImportCandidate(null)
              setJumboPocResult(null)
            }}
            openTestId="jumbo-poc-open"
            onOpen={() => {
              setJumboPhase('waiting')
              setJumboProgress(null)
              setJumboPocProgress(nativeJumbo ? 'Jumbo wordt geopend. Inhuis haalt de bonnen daarna automatisch op.' : 'Open op Jumbo de favoriet om de kassabonnen op te halen.')
              setJumboPocResult(null)
              setJumboImportCandidate(null)
              openJumboFromInhuis()
            }}
            helpTestId="jumbo-help-open"
            onHelp={nativeJumbo ? undefined : () => setSetupHelpStore('jumbo')}
            periodError={!mobileRetailer && !onboardingMode && !jumboPeriodValid ? 'Kies een geldige begin- en einddatum voor Jumbo.' : ''}
            setupHelp={!nativeJumbo ? (
              <RetailerBookmarkletHelp
                provider="jumbo"
                retailer="Jumbo"
                open={setupHelpStore === 'jumbo'}
                onClose={() => setSetupHelpStore('')}
                bookmarklet={universalBookmarklet}
                onboardingMode={onboardingMode}
                universalBookmarklet={universalBookmarklet}
                setupKeys={setupKeys}
                preparedCopy={preparedCopy}
                browserUrl={setupBrowserUrl}
                valid={mobileRetailer || onboardingMode || jumboPeriodValid}
                onOpenStore={() => { if (openJumboFromInhuis()) setSetupHelpStore('') }}
                onSkip={onboardingMode ? () => { void skipCurrentOnboardingStore('jumbo') } : null}
                instructions={<>Gebruik daarna <strong>Open mijn Jumbo</strong> en klik op de favoriet
                  wanneer je op de website van Jumbo bent. Dezelfde favoriet gebruikt de gekozen periode.</>}
              />
            ) : null}
          >
            {!onboardingMode && jumboPocResult ? (
              <div data-testid="jumbo-poc-result" style={{ display: 'grid', rowGap: '10px' }}>
                {jumboPocResult.details.length ? (
                  <>
                    <strong>Gevonden kassabonnen ({jumboPocResult.details.length})</strong>
                    {jumboPocResult.details.map((detail) => (
                      <div key={detail.transactionId} style={{ display: 'flex', justifyContent: 'space-between', gap: '12px', flexWrap: 'wrap' }}>
                        <span>{detail.purchaseEndOn?.slice(0, 10) || 'Datum onbekend'} · {detail.storeName || 'Jumbo'}</span>
                        <strong>€ {typeof detail.parsed?.total === 'number' ? detail.parsed.total.toFixed(2).replace('.', ',') : 'onbekend'}</strong>
                      </div>
                    ))}
                    <div style={{ color: '#667085' }}>Controleer de bedragen. De bonnen worden pas opgeslagen nadat je de import bevestigt.</div>
                    <Button type="button" disabled={jumboImportBusy || !jumboImportCandidate} onClick={confirmJumboImport} data-testid="jumbo-confirm-import">
                      {jumboImportBusy ? 'Jumbo-bonnen verwerken…' : 'Importeer ' + jumboPocResult.selectedCount + ' bon(nen) naar Kassa'}
                    </Button>
                  </>
                ) : (
                  <div>Er zijn geen Jumbo-bonnen gevonden in de gekozen periode.</div>
                )}
              </div>
            ) : null}

          </RetailerReceiptPanel>
        </Card>
        ) : null}

        {activeProvider === 'lidl' && !(onboardingMode && nativeJumbo) && !needsNativeChoice && !personalImportWaiting ? (
        <Card>
          <RetailerReceiptPanel
            retailer="Lidl"
            testId="lidl-digital-receipts"
            nativeAutomatic={nativeJumbo}
            showSetupHelp={!nativeJumbo}
            dateRangeTestId="lidl-import-window"
            isMobileViewport={isMobileViewport}
            hideDates={mobileRetailer || onboardingMode}
            from={lidlFrom}
            to={lidlTo || lidlWindow?.to_date || ''}
            fromTestId="lidl-from-date"
            toTestId="lidl-to-date"
            onFromChange={(event) => setLidlFrom(event.target.value)}
            onToChange={(event) => setLidlTo(event.target.value)}
            datesDisabled={lidlWindowSaving || !lidlWindow?.can_manage}
            openTestId="lidl-web-open-history"
            onOpen={openLidlWithSavedPeriod}
            openDisabled={lidlWindowSaving || !lidlWindow}
            openBusy={lidlWindowSaving}
            helpTestId="lidl-help-open"
            onHelp={nativeJumbo ? undefined : () => setSetupHelpStore('lidl')}
            setupHelp={!nativeJumbo ? (
              <RetailerBookmarkletHelp
                provider="lidl"
                retailer="Lidl"
                open={setupHelpStore === 'lidl'}
                onClose={() => setSetupHelpStore('')}
                bookmarklet={lidlBookmarklet}
                onboardingMode={onboardingMode}
                universalBookmarklet={universalBookmarklet}
                setupKeys={setupKeys}
                preparedCopy={preparedCopy}
                browserUrl={setupBrowserUrl}
                onOpenStore={() => { void openLidlWithSavedPeriod().then(opened => { if (opened) setSetupHelpStore('') }) }}
                onSkip={onboardingMode ? () => { void skipCurrentOnboardingStore('lidl') } : null}
                instructions={<>Open daarna <strong>mijn Lidl</strong>, meld je aan bij Lidl en klik op de
                  opgeslagen favoriet. Laat het Inhuis-tabblad open terwijl Lidl de bonnen doorgeeft.</>}
              />
            ) : null}
          />
        </Card>
        ) : null}

        {(activeProvider === 'aldi' || activeProvider === 'plus') ? (
        <Card>
          <div data-testid="aldi-digital-unavailable" role="status" style={{ display: 'grid', rowGap: '6px' }}>
            <h3 style={{ margin: 0 }}>{activeProvider === 'aldi' ? 'Aldi' : 'PLUS'}</h3>
            <p style={{ margin: 0 }}>Deze winkelketen biedt geen digitale kassabonnen aan via haar website of klantenpas. Een koppeling met Inhuis is daarom niet mogelijk.</p>
            <p style={{ margin: 0 }}>Papieren kassabonnen kun je nog steeds in Kassa scannen.</p>
          </div>
        </Card>
        ) : null}

        {activeProvider === 'picnic' ? <PicnicAccountResearchPanel /> : null}

        {onboardingMode && activeProvider && !nativeJumbo ? (
          <div className="rz-store-onboarding-actions">
            <Button type="button" variant="secondary"
              data-testid="onboarding-stores-back"
              onClick={() => setActiveProvider('')}
              disabled={ahBusy || jumboImportBusy || lidlWindowSaving}>
              Winkelkeuze
            </Button>
          </div>
        ) : null}



      </div>
    </AppShell>
  )
}
