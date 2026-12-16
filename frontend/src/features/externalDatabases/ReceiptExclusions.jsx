import { useCallback, useEffect, useState } from 'react'
import Button from '../../ui/Button'
import DataTable from '../../ui/DataTable'
import { useAppFeedback } from '../../ui/AppFeedbackProvider'
import { fetchJsonWithAuth } from '../../lib/authSession'

const API = '/api/catalog/receipt-exclusions'
const stores = { ah: 'Albert Heijn', jumbo: 'Jumbo', lidl: 'Lidl', picnic: 'Picnic' }
const columns = [
  { key: 'selection', label: '', width: 48 },
  { key: 'store', label: 'Winkelketen', width: 130, sortable: true, filterable: true },
  { key: 'label', label: 'Exacte bonnaam', width: 180, sortable: true, filterable: true },
  { key: 'article_code', label: 'Artikelnummer', width: 130, sortable: true, filterable: true },
  { key: 'amountLabel', label: 'Bedrag', width: 90, align: 'right' },
  { key: 'reason', label: 'Reden', width: 230, filterable: true },
  { key: 'valid_from', label: 'Vanaf', width: 110, sortable: true },
  { key: 'valid_until', label: 'Tot en met', width: 110, sortable: true },
  { key: 'status', label: 'Status', width: 100, sortable: true, filterable: true },
]
const historyColumns = [
  ...columns.slice(1),
  { key: 'version', label: 'Versie', width: 70, align: 'right' },
  { key: 'changed_by', label: 'Gewijzigd door', width: 170 },
  { key: 'changed_at', label: 'Tijdstip', width: 190 },
]
const decorate = row => ({ ...row, store: stores[row.provider] || row.provider,
  amountLabel: '€ 0,00', status: row.active ? 'Actief' : 'Inactief' })

async function request(path = '', options = {}) {
  const response = await fetchJsonWithAuth(API + path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(typeof body.detail === 'string' ? body.detail : 'Het uitsluitingsregister kon niet worden verwerkt.')
  }
  return response.json()
}

export default function ReceiptExclusions() {
  const { showFeedback } = useAppFeedback()
  const [rows, setRows] = useState([])
  const [selectedId, setSelectedId] = useState(null)
  const [history, setHistory] = useState(null)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const selected = rows.find(row => row.rule_id === selectedId)

  const load = useCallback(async () => {
    setBusy(true)
    setError('')
    setHistory(null)
    try {
      const result = await request()
      setRows(result.items.map(decorate))
    } catch (err) {
      setRows([])
      setError(err.message)
    } finally { setBusy(false) }
  }, [])

  useEffect(() => { void load() }, [load])

  function edit(row) {
    showFeedback({
      variant: 'warning',
      title: row ? 'Uitsluitingsregel wijzigen' : 'Uitsluitingsregel toevoegen',
      message: 'Deze regel geldt centraal voor alle huishoudens. Alleen gratis bonregels zonder barcode worden uitgesloten. De oorspronkelijke kassabon blijft behouden.',
      detail: 'Bedrag: € 0,00. Laat beide datums leeg voor een onbeperkte geldigheid.',
      dismissMode: 'blocked',
      primaryActionLabel: 'Opslaan',
      secondaryActionLabel: 'Annuleren',
      inputFields: [
        { name: 'provider', label: 'Winkelketen', type: 'select', required: true,
          value: row?.provider || 'ah', options: Object.entries(stores).map(([value, label]) => ({ value, label })) },
        { name: 'label', label: 'Exacte bonnaam', required: true, value: row?.label || '' },
        { name: 'article_code', label: 'Winkelartikelnummer', required: true, value: row?.article_code || '' },
        { name: 'reason', label: 'Reden', required: true, value: row?.reason || '' },
        { name: 'valid_from', label: 'Geldig vanaf', type: 'date', value: row?.valid_from || '' },
        { name: 'valid_until', label: 'Geldig tot en met', type: 'date', value: row?.valid_until || '' },
        { name: 'active', label: 'Status', type: 'select', required: true, value: row && !row.active ? 'inactive' : 'active',
          options: [{ value: 'active', label: 'Actief' }, { value: 'inactive', label: 'Inactief' }] },
      ],
      onPrimaryAction: async fields => {
        if (fields.valid_from && fields.valid_until && fields.valid_from > fields.valid_until) {
          throw new Error('De einddatum ligt vóór de begindatum.')
        }
        const payload = {
          provider: fields.provider, label: fields.label.trim(), article_code: fields.article_code.trim(),
          amount: '0.00', reason: fields.reason.trim(), valid_from: fields.valid_from || null,
          valid_until: fields.valid_until || null, active: fields.active === 'active',
          expected_version: row?.version || 0,
        }
        const saved = await request(row ? '/' + encodeURIComponent(row.rule_id) : '', {
          method: row ? 'PUT' : 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        })
        setSelectedId(saved.rule_id)
        await load()
        showFeedback({ variant: 'success', message: 'De uitsluitingsregel is opgeslagen.' })
      },
    })
  }

  async function showHistory() {
    if (!selected) return
    setBusy(true)
    setHistory(null)
    try {
      const result = await request('/' + encodeURIComponent(selected.rule_id) + '/history')
      setHistory({ label: selected.label, items: result.items.map(decorate) })
    } catch (err) {
      showFeedback({ variant: 'error', message: err.message })
    } finally { setBusy(false) }
  }

  const tableColumns = columns.map(column => column.key === 'selection' ? {
    ...column,
    renderCell: row => <input type="radio" name="receipt-exclusion-selection"
      aria-label={'Selecteer ' + row.store + ' ' + row.label}
      checked={row.rule_id === selectedId}
      onChange={() => { setSelectedId(row.rule_id); setHistory(null) }} />,
  } : column)

  return <section aria-label="Uitsluitingen" data-testid="receipt-exclusions">
    <h2>Uitsluitingen</h2>
    <p>Centraal register voor gratis promotieregels. Alleen een exacte winkel, bonnaam, artikelnummer en nulbedrag zonder barcode komen in aanmerking.</p>
    {busy && <p role="status">Uitsluitingsregister laden…</p>}
    {error && <p role="alert">{error}</p>}
    <DataTable columns={tableColumns} data={rows} getRowKey={row => row.rule_id}
      dataTestId="receipt-exclusion-table" pageSize={10} emptyMessage="Geen uitsluitingsregels beschikbaar." />
    <div className="rz-button-row">
      <Button type="button" disabled={busy || Boolean(error)} onClick={() => edit(null)}>Toevoegen</Button>
      <Button type="button" variant="secondary" disabled={busy || !selected || Boolean(error)} onClick={() => edit(selected)}>Wijzigen</Button>
      <Button type="button" variant="secondary" disabled={busy || !selected || Boolean(error)} onClick={showHistory}>Historie</Button>
      <Button type="button" variant="secondary" disabled={busy} onClick={load}>Verversen</Button>
    </div>
    {history && <section aria-label="Wijzigingshistorie">
      <h3>Wijzigingshistorie: {history.label}</h3>
      <DataTable columns={historyColumns} data={history.items}
        getRowKey={row => row.rule_id + ':' + row.version} pageSize={10}
        emptyMessage="Geen historie beschikbaar." />
    </section>}
  </section>
}
