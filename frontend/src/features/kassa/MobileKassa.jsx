import TableColumnFilter from '../../ui/TableColumnFilter.jsx'
import { useEffect, useMemo, useRef, useState } from 'react'
import MobileModuleHeader from '../../ui/MobileModuleHeader.jsx'
import Button from '../../ui/Button'
import Tabs from '../../ui/Tabs'
import { MobilePaginationControls, useMobilePagination } from '../../ui/MobilePagination.jsx'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import { fetchJson, normalizeErrorMessage } from '../stores/storeImportShared'
import LiveReceiptCornerGuide from './components/LiveReceiptCornerGuide.jsx'
import { openReceiptCamera, rememberPreferredReceiptCamera, stopReceiptCameraStream } from './receiptCamera.js'
import { mobileReceiptStatusClass } from '../receipts/mobileReceiptStatus.js'
import { signedReceiptLinePrice } from '../receipts/receiptPaidLinePrice.js'
import '../receipts/mobileReceipts.css'
import './mobileKassa.css'

function money(value, currency = 'EUR') {
  const number = Number(value)
  if (!Number.isFinite(number)) return '—'
  return new Intl.NumberFormat('nl-NL', { style: 'currency', currency: currency || 'EUR' }).format(number)
}
function dateLabel(value) {
  if (!value) return 'Datum onbekend'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value) : new Intl.DateTimeFormat('nl-NL').format(date)
}
function receiptId(receipt) { return String(receipt?.receipt_table_id || receipt?.id || '') }
function receiptLines(receipt) { return Array.isArray(receipt?.lines) ? receipt.lines : Array.isArray(receipt?.receipt_lines) ? receipt.receipt_lines : [] }

function mobileScanErrorMessage(detail) {
  const raw = typeof detail === 'string' ? detail : JSON.stringify(detail || '')
  if (/ReceiptBodyV1|receipt\.lines|at least one visible receipt line/i.test(raw)) {
    return 'Geen kassabon herkend. Zorg dat de volledige bon duidelijk binnen het kader staat en probeer opnieuw.'
  }
  return normalizeErrorMessage(raw) || 'Bon kon niet worden verwerkt. Probeer opnieuw.'
}

export default function MobileKassa({ scannerProvider = 'inhuis' }) {
  const { showFeedback } = useAppFeedback()
  const videoRef = useRef(null)
  const streamRef = useRef(null)
  const uploadRef = useRef(null)
  const [mode, setMode] = useState(() => {
    const requestedView = new URLSearchParams(window.location.search).get('view') || ''
    return requestedView === 'bonnen' ? 'list' : 'camera'
  })
  const [householdId, setHouseholdId] = useState('')
  const [receipts, setReceipts] = useState([])
  const [receiptFilterValues, setReceiptFilterValues] = useState(null)
  const [receiptPage, setReceiptPage] = useState(1)
  const [receiptTotal, setReceiptTotal] = useState(0)
  const [financialHistory, setFinancialHistory] = useState(false)
  const financialHistoryRef = useRef(false)
  const receiptQueryKeyRef = useRef('')
  const receiptBootstrapRef = useRef(true)
  const receiptHouseholdRef = useRef('')
  const [receiptsLoading, setReceiptsLoading] = useState(false)
  const [receiptsLoadError, setReceiptsLoadError] = useState('')
  useEffect(() => { if (receiptsLoadError) showFeedback({ variant: 'error', message: receiptsLoadError }) }, [receiptsLoadError, showFeedback])
  const receiptRequestRef = useRef(0)
  // A user's first tap on Bonnen must win over the asynchronous initial camera startup.
  const manualReceiptListRef = useRef(false)
  const [receipt, setReceipt] = useState(null)
  const [selectedLineIds, setSelectedLineIds] = useState([])
  const [selectedReceiptIds, setSelectedReceiptIds] = useState([])
  const [addingLine, setAddingLine] = useState(false)
  const [newLine, setNewLine] = useState({ article_name: '', quantity: 1, unit: '', unit_price: '', line_total: '' })
  const [receiptFilter, setReceiptFilter] = useState('')
  const [cameraError, setCameraError] = useState('')
  const [cameraDevices, setCameraDevices] = useState([])
  const [cameraOptimizing, setCameraOptimizing] = useState(false)
  const activeCameraIdRef = useRef('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  useEffect(() => {
    if (mode !== 'detail') return undefined
    const handleBack = (event) => {
      event.preventDefault()
      showReceiptList()
    }
    window.addEventListener('inhuis:mobile-kassa-back', handleBack)
    return () => window.removeEventListener('inhuis:mobile-kassa-back', handleBack)
  }, [mode, householdId, financialHistory, receiptPage, receiptFilter])

  useEffect(() => {
    if (!message || message === 'Bon wordt herkend en gestructureerd…') return
    showFeedback({
      variant: /bevestigd|doorgezet/i.test(message) ? 'success' : 'warning',
      title: /bevestigd|doorgezet/i.test(message) ? 'Gelukt' : 'Melding',
      message,
      testId: 'mobile-kassa-feedback',
    })
  }, [message, showFeedback])

  async function loadReceipts(id = householdId, options = {}) {
    if (financialHistory !== financialHistoryRef.current) return []
    const requestedPage = Math.max(1, Number(options.page ?? receiptPage) || 1)
    const requestId = ++receiptRequestRef.current
    const queryKey = JSON.stringify([String(id), requestedPage, receiptFilter, financialHistory])
    receiptQueryKeyRef.current = queryKey
    if (receiptHouseholdRef.current && receiptHouseholdRef.current !== String(id)) {
      setReceipts([])
      setReceiptFilterValues(null)
      setReceiptTotal(0)
      setSelectedReceiptIds([])
      setReceipt(null)
    }
    receiptHouseholdRef.current = String(id)
    setReceiptsLoading(true)
    setReceiptsLoadError('')
    try {
      if (!id) throw new Error('Het actieve huishouden is nog niet geladen.')
      const params = new URLSearchParams({
        householdId: String(id),
        page: String(requestedPage),
        page_size: '10',
        zoek: receiptFilter,
        time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
        initialize: String(options.initialize !== false && !financialHistory),
        financially_handled: String(financialHistory),
      })
      const result = await fetchJson(`/api/kassa/receipts-page?${params.toString()}`)
      if (!Array.isArray(result?.items) || !Number.isFinite(Number(result?.total))) {
        throw new Error('De kassabonlijst heeft een onverwacht antwoord ontvangen.')
      }
      if (result.items.some((item) => (item.financially_handled === true) !== financialHistory)) {
        throw new Error('De ontvangen bonnen horen niet bij de gekozen lijst.')
      }
      if (requestId === receiptRequestRef.current && financialHistory === financialHistoryRef.current) {
        setReceipts(result.items)
        setReceiptFilterValues(result.filter_values?.search ?? null)
        setReceiptTotal(Number(result.total))
      }
      return result.items
    } catch (error) {
      if (requestId === receiptRequestRef.current) {
        if (financialHistory) { setReceipts([]); setReceiptTotal(0) }
        setReceiptsLoadError(normalizeErrorMessage(error?.message) || 'Kassabonnen konden niet worden geladen.')
      }
      throw error
    } finally {
      if (requestId === receiptRequestRef.current) setReceiptsLoading(false)
    }
  }

  // Subsequent pages/searches load only their own records, without running the
  // receipt initialization/auto-approval write path on every page change.
  useEffect(() => {
    if (!householdId || mode !== 'list' || receiptBootstrapRef.current) return undefined
    const key = JSON.stringify([householdId, receiptPage, receiptFilter, financialHistory])
    if (receiptQueryKeyRef.current === key) return undefined
    const timer = window.setTimeout(() => {
      loadReceipts(householdId, { page: receiptPage, initialize: false }).catch(() => {})
    }, receiptFilter ? 250 : 0)
    return () => window.clearTimeout(timer)
  }, [householdId, mode, receiptPage, receiptFilter, financialHistory])

  function showReceiptList() {
    manualReceiptListRef.current = true
    stopReceiptCameraStream(streamRef.current)
    streamRef.current = null
    activeCameraIdRef.current = ''
    setReceipt(null)
    setSelectedLineIds([])
    setMode('list')
    loadReceipts(householdId, { initialize: !financialHistory }).catch(() => {})
  }

  async function openCamera(deviceId = '') {
    manualReceiptListRef.current = false
    setMode('camera')
    setReceipt(null)
    setMessage('')
    setCameraError('')
    stopReceiptCameraStream(streamRef.current)
    streamRef.current = null
    setCameraOptimizing(!deviceId)
    try {
      const selection = await openReceiptCamera({ deviceId })
      streamRef.current = selection.stream
      setCameraDevices(selection.devices)
      activeCameraIdRef.current = selection.activeDeviceId
      if (videoRef.current) {
        videoRef.current.srcObject = selection.stream
        await videoRef.current.play().catch(() => {})
      }
      return true
    } catch (error) {
      const denied = error?.name === 'NotAllowedError' || error?.name === 'PermissionDeniedError'
      setCameraError(denied ? 'Cameratoegang is geweigerd.' : 'De camera kon niet worden geopend.')
      showFeedback({ variant: 'warning', title: 'Cameratoegang', message: denied ? 'Geef Inhuis cameratoegang in de browserinstellingen en probeer opnieuw.' : 'Controleer of je camera beschikbaar is en probeer opnieuw.', primaryActionLabel: 'Opnieuw proberen', onPrimaryAction: () => openCamera(deviceId), secondaryActionLabel: 'Sluiten', testId: 'mobile-kassa-camera-permission' })
      return false
    } finally {
      setCameraOptimizing(false)
    }
  }

  async function switchCamera() {
    if (cameraDevices.length < 2) return
    const currentIndex = cameraDevices.findIndex((device) => device.deviceId === activeCameraIdRef.current)
    const nextIndex = currentIndex >= 0 ? (currentIndex + 1) % cameraDevices.length : 0
    const nextDeviceId = String(cameraDevices[nextIndex].deviceId || '')
    const opened = await openCamera(nextDeviceId)
    if (opened && activeCameraIdRef.current) rememberPreferredReceiptCamera(activeCameraIdRef.current)
  }

  async function startCamera() {
    if (manualReceiptListRef.current) return
    setMode('camera')
    setReceipt(null)
    setCameraError('')
    let granted = false
    try {
      const permission = await navigator.permissions?.query?.({ name: 'camera' })
      granted = permission?.state === 'granted'
    } catch { /* Niet iedere browser ondersteunt de camera-permissionquery. */ }
    if (manualReceiptListRef.current) return
    if (granted) return openCamera()
    showFeedback({
      variant: 'info',
      title: 'Cameratoegang',
      message: 'Inhuis heeft toegang tot je camera nodig om een kassabon te fotograferen.',
      detail: 'Kies Toestaan en bevestig daarna de eventuele toestemmingsvraag van je browser.',
      primaryActionLabel: 'Toestaan',
      secondaryActionLabel: 'Annuleren',
      onPrimaryAction: () => openCamera(),
      testId: 'mobile-kassa-camera-permission',
    })
  }

  useEffect(() => {
    let cancelled = false
    const searchParams = new URLSearchParams(window.location.search)
    const requestedView = searchParams.get('view') || ''
    const requestedReceiptId = searchParams.get('receipt') || ''
    fetchJson('/api/household').then(async (household) => {
      if (cancelled) return
      const id = String(household?.active_household_id ?? household?.id ?? '')
      setHouseholdId(id)
      if (requestedReceiptId) {
        receiptBootstrapRef.current = false
        await openReceipt(requestedReceiptId)
        return
      }
      if (requestedView === 'bonnen' || manualReceiptListRef.current) {
        await loadReceipts(id, { page: 1, initialize: true })
        receiptBootstrapRef.current = false
        if (cancelled) return
        setMode('list')
        return
      }
      // Opening the mobile receipt camera never requires the full inbox.
      receiptBootstrapRef.current = false
      await startCamera()
    }).catch(() => {
      receiptBootstrapRef.current = false
      if (!cancelled) setCameraError('Kassa kon niet worden gestart.')
    })
    return () => {
      cancelled = true
      stopReceiptCameraStream(streamRef.current)
    }
  }, [])

  async function uploadImage(file, source = 'camera') {
    if (!file || !householdId) {
      showFeedback({ variant: 'warning', message: 'Er is nog geen actief huishouden geladen.' })
      return
    }
    setBusy(true)
    setMessage('Bon wordt herkend en gestructureerd…')
    try {
      const form = new FormData()
      form.append('household_id', householdId)
      form.append('file', file)
      form.append('source_context', source === 'upload' ? 'manual_upload' : 'camera_capture')
      form.append('source_label', source === 'upload' ? 'Bestand gekozen in Inhuis' : 'Foto gemaakt in Inhuis')
      const response = await fetch('/api/receipts/share-import', { method: 'POST', credentials: 'include', body: form })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(mobileScanErrorMessage(result?.detail))
      const id = String(result?.receipt_table_id || result?.existing_receipt?.receipt_table_id || '')
      if (!id) throw new Error('Inhuis herkent geen bruikbare kassabon.')
      const detail = await fetchJson(`/api/receipts/${encodeURIComponent(id)}`)
      if (source === 'camera' && activeCameraIdRef.current) {
        rememberPreferredReceiptCamera(activeCameraIdRef.current)
      }
      streamRef.current?.getTracks?.().forEach((track) => track.stop())
      streamRef.current = null
      setReceipt(detail)
      setMode('review')
      setMessage('')
    } catch (error) {
      setMessage(mobileScanErrorMessage(error?.message))
    } finally {
      setBusy(false)
    }
  }

  async function takePhoto() {
    const video = videoRef.current
    if (!streamRef.current?.active) {
      await startCamera()
      return
    }
    if (!video?.videoWidth || !video?.videoHeight) {
      showFeedback({ variant: 'warning', title: 'Camera nog niet gereed', message: 'Wacht tot de camera beeld geeft en probeer opnieuw.', testId: 'mobile-kassa-camera-not-ready' })
      return
    }
    const canvas = document.createElement('canvas')
    canvas.width = video.videoWidth
    canvas.height = video.videoHeight
    canvas.getContext('2d')?.drawImage(video, 0, 0)
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.92))
    if (blob) await uploadImage(new File([blob], `kassabon-${Date.now()}.jpg`, { type: 'image/jpeg' }))
  }

  async function cancelReview() {
    const id = receiptId(receipt)
    if (id) {
      try {
        await fetchJson('/api/receipts/delete', { method: 'POST', body: JSON.stringify({ receipt_table_ids: [id] }) })
      } catch {
        setMessage('De scan kon niet worden geannuleerd.')
        return
      }
    }
    await loadReceipts()
    await startCamera()
  }

  async function saveReview() {
    showReceiptList()
  }

  async function openReceipt(id) {
    setBusy(true)
    try {
      setReceipt(await fetchJson(`/api/receipts/${encodeURIComponent(id)}`))
      setSelectedLineIds([])
      setMode('detail')
    } finally { setBusy(false) }
  }

  async function updateHeader(field, value) {
    const id = receiptId(receipt)
    const updated = await fetchJson(`/api/receipts/${encodeURIComponent(id)}`, {
      method: 'PATCH', body: JSON.stringify({ [field]: value }),
    })
    setReceipt(updated)
  }

  async function updateLine(line, field, value) {
    const id = receiptId(receipt)
    const lineId = String(line?.id || line?.receipt_line_id || '')
    if (!id || !lineId) return
    const payload = { [field]: field === 'quantity' || field === 'line_total' ? Number(value) : value, is_validated: true }
    const updated = await fetchJson(`/api/receipts/${encodeURIComponent(id)}/lines/${encodeURIComponent(lineId)}`, {
      method: 'PATCH', body: JSON.stringify(payload),
    })
    setReceipt(updated)
  }

  function feedbackError(error, fallback) {
    showFeedback({ variant: 'error', title: 'Kassa', message: normalizeErrorMessage(error?.message) || fallback })
  }

  async function addReceiptLine() {
    if (!String(newLine.article_name || '').trim()) {
      showFeedback({ variant: 'warning', message: 'Vul eerst een artikelnaam in.' })
      return
    }
    setBusy(true)
    try {
      const updated = await fetchJson(`/api/receipts/${encodeURIComponent(receiptId(receipt))}/lines`, {
        method: 'POST',
        body: JSON.stringify({
          article_name: newLine.article_name,
          quantity: Number(newLine.quantity || 1),
          unit: newLine.unit,
          unit_price: newLine.unit_price === '' ? null : Number(newLine.unit_price),
          line_total: newLine.line_total === '' ? null : Number(newLine.line_total),
          is_validated: true,
        }),
      })
      setReceipt(updated)
      setNewLine({ article_name: '', quantity: 1, unit: '', unit_price: '', line_total: '' })
      setAddingLine(true)
      showFeedback({ variant: 'success', message: 'Artikel toegevoegd. Je kunt nog een artikel toevoegen.' })
    } catch (error) { feedbackError(error, 'Bonregel kon niet worden toegevoegd.') }
    finally { setBusy(false) }
  }

  async function changeSelectedLines(deleteLines = false) {
    if (!selectedLineIds.length) return
    setBusy(true)
    try {
      let updated = receipt
      for (const id of selectedLineIds) {
        const line = receiptLines(updated).find((item) => String(item.id || item.receipt_line_id) === id)
        updated = await fetchJson(`/api/receipts/${encodeURIComponent(receiptId(updated))}/lines/${encodeURIComponent(id)}`, {
          method: 'PATCH',
          body: JSON.stringify({
            article_name: line?.normalized_label || line?.display_label || line?.article_name || line?.raw_label || '',
            quantity: Number(line?.quantity ?? 1),
            unit: line?.unit || '',
            unit_price: line?.unit_price ?? null,
            line_total: line?.line_total ?? null,
            is_validated: true,
            is_deleted: deleteLines,
          }),
        })
      }
      setReceipt(updated)
      setSelectedLineIds([])
      showFeedback({ variant: 'success', message: deleteLines ? 'Bonregels verwijderd.' : 'Bonregels gecontroleerd.' })
    } catch (error) { feedbackError(error, 'Bonregels konden niet worden bijgewerkt.') }
    finally { setBusy(false) }
  }

  function confirmDeleteLines() {
    showFeedback({
      variant: 'warning', title: 'Bonregels verwijderen?',
      message: `Wil je ${selectedLineIds.length} geselecteerde bonregels verwijderen?`,
      dismissMode: 'action-only', primaryActionLabel: 'Verwijderen', secondaryActionLabel: 'Annuleren',
      onPrimaryAction: () => changeSelectedLines(true),
    })
  }

  function confirmDeleteReceipts(ids) {
    if (!ids.length) return
    showFeedback({
      variant: 'warning', title: 'Kassabonnen verwijderen?',
      message: `Wil je ${ids.length} geselecteerde kassabonnen definitief verwijderen?`,
      dismissMode: 'action-only', primaryActionLabel: 'Verwijderen', secondaryActionLabel: 'Annuleren',
      onPrimaryAction: async () => {
        setBusy(true)
        try {
          await fetchJson('/api/receipts/delete', { method: 'POST', body: JSON.stringify({ receipt_table_ids: ids }) })
          setSelectedReceiptIds([])
          showReceiptList()
          showFeedback({ variant: 'success', message: 'Kassabonnen verwijderd.' })
        } catch (error) { feedbackError(error, 'Kassabonnen konden niet worden verwijderd.') }
        finally { setBusy(false) }
      },
    })
  }

  function exportLines() {
    const rows = receiptLines(receipt).filter((line) => selectedLineIds.includes(String(line.id || line.receipt_line_id)))
    const csv = [['Artikel', 'Aantal', 'Eenheid', 'Stukprijs', 'Bedrag'], ...rows.map((line) => [
      line.normalized_label || line.display_label || line.article_name || line.raw_label || '',
      line.quantity ?? '', line.unit ?? '', line.unit_price ?? '', line.line_total ?? '',
    ])].map((row) => row.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(';')).join('\\n')
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `inhuis-kassa-${receiptId(receipt)}.csv`
    link.click()
    URL.revokeObjectURL(url)
  }

  async function approveSelectedReceipts() {
    const ids = Array.from(new Set(selectedReceiptIds.map((id) => String(id || '').trim()).filter(Boolean)))
    if (!ids.length || busy) return

    setBusy(true)
    const approvedIds = []
    const failed = []
    try {
      for (const id of ids) {
        try {
          await fetchJson(`/api/receipts/${encodeURIComponent(id)}/approve`, { method: 'POST' })
          approvedIds.push(id)
        } catch (error) {
          failed.push({ id, message: normalizeErrorMessage(error?.message) || 'Goedkeuren mislukt.' })
        }
      }

      await loadReceipts()
      setSelectedReceiptIds(failed.map((item) => item.id))

      if (failed.length === 0) {
        showFeedback({
          variant: 'success',
          message: `${approvedIds.length} kassabon${approvedIds.length === 1 ? '' : 'nen'} goedgekeurd voor Uitpakken.`,
          key: 'mobile-kassa-batch-approve-success',
        })
      } else {
        showFeedback({
          variant: 'warning',
          title: 'Niet alle bonnen zijn goedgekeurd',
          message: `${approvedIds.length} gelukt, ${failed.length} niet gelukt. De mislukte bonnen blijven geselecteerd.`,
          detail: failed.map((item) => item.message).join(' · '),
          key: 'mobile-kassa-batch-approve-partial',
        })
      }
    } finally {
      setBusy(false)
    }
  }

  async function handleFinancialReceipt() {
    if (!receiptId(receipt) || busy || receipt?.financial_only_action?.can_handle !== true) return
    setBusy(true)
    try {
      const result = await fetchJson(`/api/receipts/${encodeURIComponent(receiptId(receipt))}/financial-disposition`, { method: 'POST' })
      if (result?.financially_handled !== true) throw new Error('Afhandeling niet bevestigd.')
      setSelectedReceiptIds((current) => current.filter((id) => id !== receiptId(receipt)))
      showReceiptList()
      showFeedback({ variant: 'success', message: 'Bon financieel afgehandeld. Geen voorraadboeking nodig.' })
    } catch (error) {
      feedbackError(error, 'Financiële afhandeling niet gelukt.')
    } finally { setBusy(false) }
  }

  async function approve() {
    if (!receiptId(receipt) || busy || receipt?.financial_only_action?.physical_action_required === false || receipt?.financially_handled) return
    if (!String(receipt.store_name || '').trim()) {
      showFeedback({ variant: 'warning', message: 'Vul eerst de winkel in bij Bonkop.' })
      return
    }
    if (!String(receipt.purchase_at || '').trim()) {
      showFeedback({ variant: 'warning', message: 'Vul eerst de aankoopdatum in bij Bonkop.' })
      return
    }
    setBusy(true)
    try {
      await fetchJson(`/api/receipts/${encodeURIComponent(receiptId(receipt))}/approve`, { method: 'POST' })
      showReceiptList()
      showFeedback({ variant: 'success', message: 'Bon is goedgekeurd voor Uitpakken.' })
    } catch (error) {
      feedbackError(error, 'Bon kon niet worden goedgekeurd.')
    } finally { setBusy(false) }
  }

  const lines = receiptLines(receipt)
  const activeLines = lines.filter((line) => !line.is_deleted)
  const filteredReceipts = receipts
  const receiptPagination = {
    page: receiptPage,
    pageCount: Math.max(1, Math.ceil(receiptTotal / 10)),
    pageItems: filteredReceipts,
    setPage: setReceiptPage,
  }
  useEffect(() => {
    if (receiptPage > receiptPagination.pageCount) setReceiptPage(receiptPagination.pageCount)
  }, [receiptPage, receiptPagination.pageCount])
  const linePagination = useMobilePagination(activeLines, receiptId(receipt))
  const lineSum = activeLines.reduce((sum, line) => sum + (Number(line.display_line_total ?? line.line_total) || 0), 0)
  const lineDiscount = activeLines.reduce((sum, line) => sum + (Number(line.discount_amount) || 0), 0)
  const receiptDiscount = Number(receipt?.discount_total_effective ?? receipt?.discount_total ?? 0) || 0
  const netTotal = lineSum + lineDiscount + receiptDiscount
  const headerTotal = receipt?.total_amount === null || receipt?.total_amount === undefined || receipt?.total_amount === '' ? null : Number(receipt.total_amount)
  const totalsMatch = headerTotal !== null && Number.isFinite(headerTotal) && activeLines.length > 0 && Math.abs(headerTotal - netTotal) < 0.01
  const alreadyControlled = String(receipt?.po_norm_status_label || '').trim().toLowerCase() === 'gecontroleerd'

  return (
    <div className="rz-mobile-kassa" data-testid="mobile-kassa-page">
      <MobileModuleHeader title={mode === 'list' ? 'Bonnen' : mode === 'detail' ? 'Kassabon' : mode === 'review' ? 'Bon controleren' : 'Kassa'} testId="mobile-kassa-header" />
      <div className="rz-mobile-kassa-scanner-status" data-testid="mobile-kassa-scanner-status">
        Actieve scanner: <strong>{scannerProvider === 'in-huis-demo' ? 'AI' : 'Inhuis'}</strong>
      </div>

      {mode === 'camera' ? (
        <main className="rz-mobile-kassa-camera" data-testid="mobile-kassa-camera">
          <div className="rz-mobile-kassa-video-stage">
            <video ref={videoRef} playsInline muted className="rz-mobile-kassa-video" />
            <LiveReceiptCornerGuide
              videoRef={videoRef}
              householdId={householdId}
              enabled={scannerProvider === 'in-huis-demo'}
              fit="cover"
            />
            {cameraOptimizing ? (
              <div className="rz-mobile-kassa-ai-guide-label">Camera kiezen…</div>
            ) : scannerProvider === 'in-huis-demo' ? (
              <div className="rz-mobile-kassa-ai-guide-label">AI zoekt de randen van de kassabon</div>
            ) : (
              <div className="rz-mobile-kassa-guide">Plaats de kassabon binnen het vlak</div>
            )}
          </div>
          <input ref={uploadRef} type="file" accept="image/*,application/pdf" hidden aria-label="Bonbestand kiezen" onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ''; if (file) uploadImage(file, 'upload') }} />
          <div className="rz-mobile-kassa-camera-actions">
            <Button type="button" onClick={showReceiptList}>Bonnen</Button>
            <Button type="button" onClick={takePhoto} disabled={busy || cameraOptimizing} aria-label="Maak foto van kassabon">Foto nemen</Button>
          </div>
          {cameraDevices.length > 1 ? (
            <Button type="button" variant="secondary" disabled={busy} onClick={switchCamera} data-testid="mobile-kassa-switch-camera">Camera wisselen</Button>
          ) : null}
          <Button type="button" variant="secondary" disabled={busy} onClick={() => uploadRef.current?.click()}>Bonbestand uploaden</Button>
        </main>
      ) : null}

      {mode === 'review' && receipt ? (
        <main className="rz-mobile-kassa-content" data-testid="mobile-kassa-review">
          <ReceiptSummary receipt={receipt} lines={lines} editable={false} />
          <div className="rz-mobile-kassa-primary-actions">
            <Button type="button" variant="secondary" onClick={cancelReview} disabled={busy}>Annuleren</Button>
            <Button type="button" onClick={saveReview} disabled={busy}>Opslaan</Button>
          </div>
        </main>
      ) : null}

      {mode === 'list' ? (
        <main className="rz-mobile-kassa-content" data-testid="mobile-kassa-list" aria-busy={receiptsLoading}>
          {!financialHistory ? <div className="rz-mobile-kassa-list-actions"><input type="file" accept="image/*,application/pdf" hidden ref={uploadRef} aria-label="Bonbestand kiezen" onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ''; if (file) uploadImage(file, 'upload') }} /><Button type="button" variant="secondary" disabled={busy} onClick={() => uploadRef.current?.click()}>Bonbestand uploaden</Button><Button type="button" onClick={startCamera}>Nieuwe scan</Button></div> : null}
          <Button type="button" variant="secondary" disabled={busy || receiptsLoading} onClick={() => {
            const nextHistory = !financialHistoryRef.current
            financialHistoryRef.current = nextHistory
            ++receiptRequestRef.current
            receiptQueryKeyRef.current = ''
            setFinancialHistory(nextHistory)
            setReceiptsLoading(true)
            setReceiptsLoadError('')
            setReceipt(null)
            setSelectedLineIds([])
            setReceiptPage(1)
            setReceiptFilter('')
            setSelectedReceiptIds([])
            setReceipts([])
            setReceiptFilterValues(null)
            setReceiptTotal(0)
          }} data-testid="mobile-kassa-financial-history">{financialHistory ? 'Actieve bonnen' : 'Financieel afgehandeld'}</Button>
          <TableColumnFilter className="rz-mobile-kassa-search" ariaLabel="Zoek kassabonnen" placeholder="Zoek winkel of status" optionValues={receiptFilterValues} value={receiptFilter} onChange={(value) => { setReceiptPage(1); setReceiptFilter(value) }} />
          {financialHistory ? <div role="status" data-testid="mobile-kassa-financial-count">{receiptsLoading ? 'Financieel afgehandelde bonnen laden…' : receiptsLoadError ? 'Financieel afgehandelde bonnen konden niet worden geladen.' : `Aantal financieel afgehandelde bonnen: ${receiptTotal}`}</div> : <div className="rz-mobile-table-select-row" aria-label="Selectie Kassa-bonnen">
            <label><input type="checkbox" aria-label="Selecteer alle zichtbare bonnen" checked={receiptPagination.pageItems.length > 0 && receiptPagination.pageItems.every((item) => selectedReceiptIds.includes(receiptId(item)))} onChange={(event) => setSelectedReceiptIds((current) => event.target.checked ? [...new Set([...current, ...receiptPagination.pageItems.map(receiptId)])] : current.filter((id) => !receiptPagination.pageItems.some((item) => receiptId(item) === id)))} disabled={financialHistory || busy || receiptsLoading || !receiptPagination.pageItems.length} /> Alles</label>
          </div>}
          {receiptsLoading && filteredReceipts.length === 0 ? <div className="rz-mobile-kassa-empty" role="status">Kassabonnen laden…</div> : null}

          {!receiptsLoading && !receiptsLoadError && filteredReceipts.length === 0 ? (
            <div className="rz-mobile-kassa-empty">{financialHistory ? 'Geen financieel afgehandelde bonnen gevonden.' : 'Nog geen opgeslagen kassabonnen voor dit huishouden.'}</div>
          ) : !receiptsLoadError && receiptPagination.pageItems.length > 0 ? (
            <div className="rz-mobile-inventory-list rz-mobile-unpack-list">
              {receiptPagination.pageItems.map((item) => {
                const statusLabel = financialHistory ? 'Financieel afgehandeld' : item.po_norm_status_label || item.inbox_status || 'Controle nodig'
                const selected = selectedReceiptIds.includes(receiptId(item))
                const storeName = item.store_name || 'Onbekende winkel'
                const purchaseDate = dateLabel(item.purchase_at)
                const lineCount = item.line_count ?? 0
                return (
                  <div key={receiptId(item)} className={`rz-mobile-inventory-card rz-mobile-unpack-card rz-mobile-kassa-receipt-card ${mobileReceiptStatusClass(statusLabel)}${selected ? ' rz-mobile-unpack-card--selected' : ''}`} data-testid={`mobile-kassa-receipt-${receiptId(item)}`}>
                    {!financialHistory ? <label className="rz-mobile-article-row-leading">
                      <input type="checkbox" checked={selected} disabled={financialHistory} onChange={(event) => setSelectedReceiptIds((current) => event.target.checked ? [...current, receiptId(item)] : current.filter((id) => id !== receiptId(item)))} aria-label={`Selecteer ${storeName} van ${purchaseDate}`} />
                    </label> : null}
                    <button type="button" className="rz-mobile-unpack-main" disabled={receiptsLoading} onClick={() => openReceipt(receiptId(item))} aria-label={`${storeName}, ${purchaseDate}, ${lineCount} artikelen, ${statusLabel}`}>
                      <span className="rz-mobile-inventory-card-title">{storeName}</span>
                      <span className="rz-mobile-inventory-card-meta"><span>{purchaseDate}</span><span>{lineCount} artikelen</span></span>
                    </button>
                  </div>
                )
              })}
            </div>
          ) : null}
          <div style={{ pointerEvents: receiptsLoading ? 'none' : undefined }}><MobilePaginationControls {...receiptPagination} ariaLabel="Paginering Bonnen" /></div>
          {!financialHistory ? <div className="rz-mobile-kassa-bulk-actions rz-mobile-table-bulk-actions" data-testid="mobile-kassa-bulk-actions">
            <Button type="button" disabled={financialHistory || !selectedReceiptIds.length || busy || receiptsLoading} onClick={approveSelectedReceipts}>Goedkeuren</Button>
            <Button type="button" variant="secondary" disabled={financialHistory || !selectedReceiptIds.length || busy || receiptsLoading} onClick={() => confirmDeleteReceipts(selectedReceiptIds)}>Verwijderen</Button>
          </div> : null}
        </main>
      ) : null}

      {mode === 'detail' && receipt && (financialHistory || receipt.financially_handled) ? (
        <main className="rz-mobile-kassa-content" data-testid="mobile-kassa-financial-detail">
          <div role="status">{receipt.financially_handled ? 'Financieel afgehandeld' : 'Afhandelingsbewijs gewijzigd; controleer de actieve bonnen.'}</div>
          <ReceiptSummary receipt={receipt} lines={lines} editable={false} />
        </main>
      ) : null}

      {mode === 'detail' && receipt && !financialHistory && !receipt.financially_handled ? (
        <main className="rz-mobile-kassa-content" data-testid="mobile-kassa-detail">
          {receipt?.financial_only_action?.message ? <div role="status">{receipt.financial_only_action.message}</div> : null}
          <div className={totalsMatch || alreadyControlled ? 'rz-mobile-kassa-totals rz-mobile-kassa-totals--ok' : 'rz-mobile-kassa-totals rz-mobile-kassa-totals--warning'} data-testid="mobile-kassa-totals">
            <strong>{totalsMatch || alreadyControlled ? 'Bonbedragen sluiten aan' : 'Totaalbedrag wijkt af van de bonregels'}</strong>
            <div>Bonregels: {money(lineSum, receipt.currency)} · Regelkortingen: {money(lineDiscount, receipt.currency)} · Boncorrectie: {money(receiptDiscount, receipt.currency)}</div>
            <div>Netto bonregels: {money(netTotal, receipt.currency)} · Bonkop: {money(headerTotal, receipt.currency)}</div>
            {receipt?.direct_inventory_pending ? <div role="status">Voorraadverwerking nog niet voltooid. Klik op Goedkeuren om verder te gaan.</div> : null}
            {!totalsMatch && !alreadyControlled && receipt?.financial_only_action?.physical_action_required !== false ? <div>Controleer de bedragen. Je kunt de afwijking bij Goedkeuren overrulen.</div> : null}
          </div>
          <Tabs tabs={['Bonregels', 'Bonkop']} defaultTab="Bonregels" ariaLabel="Kassabondetails" rootTestId="mobile-kassa-detail-tabs">
            {(tab) => tab === 'Bonkop' ? (
              <section className="rz-mobile-kassa-summary rz-mobile-kassa-fields">
                {[
                  ['Winkel', 'store_name', 'text'],
                  ['Aankoopdatum', 'purchase_at', 'date'],
                  ['Totaalbedrag', 'total_amount', 'number'],
                  ['Referentie / bonnummer', 'reference', 'text'],
                  ['Notitie', 'notes', 'text'],
                ].map(([label, field, type]) => (
                  <label key={field}>{label}<input key={`${receiptId(receipt)}-${field}-${String(receipt[field])}`} type={type} step={type === 'number' ? '0.01' : undefined} defaultValue={field === 'purchase_at' ? String(receipt[field] || '').slice(0, 10) : receipt[field] ?? ''} onBlur={(event) => { if (String(event.target.value) !== String(field === 'purchase_at' ? String(receipt[field] || '').slice(0, 10) : receipt[field] ?? '')) updateHeader(field, type === 'number' ? Number(event.target.value) : event.target.value).catch((error) => feedbackError(error, 'Bonkop kon niet worden opgeslagen.')) }} /></label>
                ))}
                <div>Valuta: {receipt.currency || 'EUR'} · {lines.length} regels</div>
              </section>
            ) : (
              <section className="rz-mobile-kassa-summary rz-mobile-kassa-fields">
                <div className="rz-mobile-table-select-row" aria-label="Selectie Kassa-bonregels">
                  <Button type="button" variant="secondary" onClick={() => setAddingLine((value) => !value)} style={{ marginRight: 'auto' }}>Artikel toevoegen</Button>
                  <label><input type="checkbox" aria-label="Selecteer alle zichtbare bonregels" checked={linePagination.pageItems.some((line) => !line.is_deleted) && linePagination.pageItems.filter((line) => !line.is_deleted).every((line) => selectedLineIds.includes(String(line.id || line.receipt_line_id)))} onChange={(event) => { const pageIds = linePagination.pageItems.filter((line) => !line.is_deleted).map((line) => String(line.id || line.receipt_line_id)); setSelectedLineIds((current) => event.target.checked ? [...new Set([...current, ...pageIds])] : current.filter((id) => !pageIds.includes(id))) }} disabled={busy || !linePagination.pageItems.some((line) => !line.is_deleted)} /> Alles</label>
                </div>
                {addingLine ? (
                  <div className="rz-mobile-kassa-fields">
                    {['article_name', 'quantity', 'unit', 'unit_price', 'line_total'].map((field) => (
                      <label key={field}>{({ article_name: 'Artikel', quantity: 'Aantal', unit: 'Eenheid', unit_price: 'Stukprijs', line_total: 'Bedrag' })[field]}<input type={['quantity', 'unit_price', 'line_total'].includes(field) ? 'number' : 'text'} step="any" value={newLine[field]} onChange={(event) => setNewLine((current) => ({ ...current, [field]: event.target.value }))} /></label>
                    ))}
                    <Button type="button" disabled={busy} onClick={addReceiptLine}>Artikel opslaan</Button>
                  </div>
                ) : null}
                {linePagination.pageItems.map((line, index) => {
                  const paid = signedReceiptLinePrice(line, {
                    gross: line.display_line_total ?? line.line_total,
                    quantity: line.display_quantity ?? line.quantity,
                    reconciled: totalsMatch,
                  })
                  return (
                  <div key={String(line.id || line.receipt_line_id || index)} className="rz-mobile-kassa-edit-line" data-testid={`mobile-kassa-line-${String(line.id || line.receipt_line_id || index)}`}>
                    <label className="rz-mobile-kassa-select"><input type="checkbox" checked={selectedLineIds.includes(String(line.id || line.receipt_line_id))} onChange={(event) => setSelectedLineIds((current) => event.target.checked ? [...current, String(line.id || line.receipt_line_id)] : current.filter((id) => id !== String(line.id || line.receipt_line_id)))} /> Regel {index + 1}</label>
                    {[
                      ['Artikel', 'article_name', line.normalized_label || line.display_label || line.article_name || line.raw_label || ''],
                      ['Aantal', 'quantity', line.quantity ?? 1],
                      ['Eenheid', 'unit', line.unit ?? ''],
                      ['Stukprijs', 'unit_price', line.unit_price ?? ''],
                      ['Bedrag', 'line_total', line.line_total ?? ''],
                    ].map(([label, field, value]) => (
                      <label key={field}>{label}<input key={`${line.id}-${field}-${value}`} type={['quantity', 'unit_price', 'line_total'].includes(field) ? 'number' : 'text'} step="any" defaultValue={value} onBlur={(event) => { if (String(event.target.value) !== String(value)) updateLine(line, field, event.target.value).catch((error) => feedbackError(error, 'Bonregel kon niet worden opgeslagen.')) }} /></label>
                    ))}
                    {paid && <div data-testid="receipt-line-net-price">
                      Korting: {money(line.discount_amount, receipt.currency)} · Netto: {money(paid.amount, receipt.currency)} · {money(paid.unitPrice, receipt.currency)} per eenheid
                    </div>}
                  </div>
                  )
                })}
                <MobilePaginationControls {...linePagination} ariaLabel="Paginering Bonregels" />
                <div className="rz-mobile-kassa-bulk-actions rz-mobile-table-bulk-actions" data-testid="mobile-kassa-line-bulk-actions">
                  <Button type="button" variant="secondary" disabled={!selectedLineIds.length || busy} onClick={exportLines}>Exporteren</Button>
                  <Button type="button" variant="secondary" disabled={!selectedLineIds.length || busy} onClick={confirmDeleteLines}>Verwijderen</Button>
                </div>
              </section>
            )}
          </Tabs>
          <div className="rz-mobile-kassa-primary-actions">
            {receipt?.financial_only_action?.can_handle === true ? (
              <Button type="button" onClick={handleFinancialReceipt} disabled={busy} data-testid="mobile-kassa-financial-disposition">Financieel afhandelen</Button>
            ) : receipt?.financial_only_action?.physical_action_required !== false ? (
              <Button type="button" onClick={approve} disabled={busy}>{busy ? 'Goedkeuren…' : 'Bon goedkeuren'}</Button>
            ) : null}
          </div>
        </main>
      ) : null}
    </div>
  )
}

function ReceiptSummary({ receipt, lines, editable, onHeaderChange, onLineChange }) {
  const summaryPagination = useMobilePagination(lines, receiptId(receipt))
  return (
    <section className="rz-mobile-kassa-summary">
      <div className="rz-mobile-kassa-receipt-head">
        {editable ? <input aria-label="Winkel" defaultValue={receipt.store_name || ''} onBlur={(e) => onHeaderChange?.('store_name', e.target.value)} /> : <strong>{receipt.store_name || 'Onbekende winkel'}</strong>}
        <span>{dateLabel(receipt.purchase_at)} · {money(receipt.total_amount, receipt.currency)}</span>
      </div>
      <div className="rz-mobile-kassa-lines">
        {lines.length === 0 ? <div>Geen artikelregels herkend.</div> : summaryPagination.pageItems.map((line, index) => {
          const id = String(line?.id || line?.receipt_line_id || index)
          const name = line.normalized_label || line.display_label || line.article_name || line.raw_label || 'Onbekend artikel'
          return (
            <div className="rz-mobile-kassa-line" key={id}>
              {editable ? <input aria-label={`Artikel ${index + 1}`} defaultValue={name} onBlur={(e) => onLineChange?.(line, 'article_name', e.target.value)} /> : <span>{name}</span>}
              {editable ? <input aria-label={`Aantal ${index + 1}`} type="number" step="any" defaultValue={line.quantity ?? 1} onBlur={(e) => onLineChange?.(line, 'quantity', e.target.value)} /> : <span>{line.quantity ?? 1}×</span>}
              <span>{money(line.line_total ?? line.total_amount, receipt.currency)}</span>
            </div>
          )
        })}
      </div>
      <MobilePaginationControls {...summaryPagination} ariaLabel="Paginering Bonregels" />
    </section>
  )
}
