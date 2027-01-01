import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import AppShell from '../../app/AppShell'
import ScreenCard from '../../ui/ScreenCard'
import DataTable from '../../ui/DataTable'
import Button from '../../ui/Button'
import CatalogProductImage from '../catalog/CatalogProductImage'
import { useAppFeedback } from '../../ui/AppFeedbackProvider'
import { fetchJsonWithAuth } from '../../lib/authSession'
import './synonymAnalysis.css'

const API = '/api/external-databases/article-synonyms'
const codeOf = (article) => article?.primary_gtin || article?.barcode_labels?.[0] || article?.article_codes?.[0] || '—'
const order = { linked: 0, suggested: 1, other: 2 }
const SYNONYM_BUCKETS = [
  { key: '0', label: '0 synoniemen' },
  { key: '1', label: '1 synoniem' },
  { key: '2', label: '2 synoniemen' },
  { key: '3+', label: '3 of meer synoniemen' },
]
const orderedPair = (left, right) => [left, right].sort()

export default function ArticleSynonymsPage({ embedded = false, initialArticleId = '' }) {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const [articles, setArticles] = useState([])
  const [addedFrom, setAddedFrom] = useState('')
  const [synonymBucket, setSynonymBucket] = useState('')
  const [activeArticle, setActiveArticle] = useState(initialArticleId || searchParams.get('artikel') || '')
  const [options, setOptions] = useState([])
  const [checked, setChecked] = useState(new Set())
  const [loading, setLoading] = useState(true)
  const [loadingOptions, setLoadingOptions] = useState(false)
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)
  const { showFeedback } = useAppFeedback()

  function reportError(message) {
    showFeedback({ variant: 'error', title: 'Artikel-synoniemen',
      message: String(message || 'Er is iets misgegaan.'), dismissMode: 'ok-only' })
  }

  function showConflict(first, count) {
    const type = first.conflict_type || 'unknown'
    const left = currentArticle?.name || 'Het gekozen artikel'
    const reason = first.conflict_detail || first.reason ||
      'De artikelidentiteit of GS1 GPC-classificatie komt niet overeen.'
    let remedy = 'Controleer de artikelgegevens voordat je opnieuw koppelt.'
    let action = ''
    if (type === 'gpc_mismatch') {
      remedy = 'Controleer de officiële GS1 GPC-indeling van beide artikelen. Is een indeling aantoonbaar onjuist, corrigeer die dan via GS1 GPC als je daarvoor bevoegd bent, of laat dit door een bevoegde gebruiker doen. Probeer daarna opnieuw.'
      action = 'Naar GS1 GPC'
    } else if (type === 'same_gtin' || type === 'shared_article_code') {
      remedy = 'De artikelen hebben een gedeelde productidentiteit. Bekijk de artikelgegevens in Catalogusdetail. Een al bestaande barcode kun je daar nog niet aanpassen; een feitelijk foutieve productidentiteit vraagt apart bevoegd beheer. Zijn het twee registraties van hetzelfde fysieke product, dan zijn dit geen afzonderlijke synoniemen.'
      action = 'Bekijk Catalogusdetail'
    }
    const extra = count > 1 ? ` Ook ${count - 1} andere geselecteerde artikel(en) hebben een blokkade. Er is niets gekoppeld.` : ' Er is niets gekoppeld.'
    const route = first.resolution_route
    showFeedback({
      variant: 'warning',
      title: 'Koppeling vraagt controle',
      message: `${left} ↔ ${first.name}`,
      detail: `${reason} ${remedy}${extra}`,
      dismissMode: 'ok-only',
      ...(route && action ? {
        primaryActionLabel: action,
        secondaryActionLabel: 'Sluiten',
        onPrimaryAction: () => navigate(route),
      } : {}),
      testId: 'article-synonyms-conflict',
    })
  }

  const loadArticles = useCallback(async (signal) => {
    const response = await fetchJsonWithAuth(`${API}/analysis`, { signal })
    if (!response.ok) throw new Error('Catalogusartikelen konden niet worden geladen.')
    const result = await response.json()
    if (!signal?.aborted) setArticles(result.items || [])
  }, [])

  const loadOptions = useCallback(async (id, signal) => {
    const response = await fetchJsonWithAuth(`${API}/analysis/${encodeURIComponent(id)}/options`, { signal })
    if (!response.ok) throw new Error('Synoniemrelaties konden niet worden geladen.')
    const result = await response.json()
    if (!signal?.aborted) setOptions(result.items || [])
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    loadArticles(controller.signal)
      .catch((err) => { if (!controller.signal.aborted) reportError(err.message) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [loadArticles])

  useEffect(() => {
    const controller = new AbortController()
    setChecked(new Set())
    setOptions([])
    if (!activeArticle) return () => controller.abort()
    setLoadingOptions(true)
    loadOptions(activeArticle, controller.signal)
      .catch((err) => { if (!controller.signal.aborted) reportError(err.message) })
      .finally(() => { if (!controller.signal.aborted) setLoadingOptions(false) })
    return () => controller.abort()
  }, [activeArticle, loadOptions])

  function chooseArticle(id) {
    if (savingRef.current || loadingOptions) return
    setActiveArticle(id)
    setChecked(new Set())
  }

  function toggle(item) {
    if (savingRef.current || loadingOptions) return
    setChecked((previous) => {
      const next = new Set(previous)
      if (next.has(item.id)) next.delete(item.id)
      else {
        // Keep a single operation type: no mixed link/unlink selection.
        for (const id of next) {
          const previous = options.find((option) => option.id === id)
          if ((previous?.status === 'linked') !== (item.status === 'linked')) next.delete(id)
        }
        if (next.size < 200) next.add(item.id)
      }
      return next
    })
  }

  const currentArticle = articles.find((item) => item.id === activeArticle)
  // The counters always represent all Catalogusartikelen, not just the visible date filter.
  const synonymCounts = { '0': 0, '1': 0, '2': 0, '3+': 0 }
  for (const article of articles) {
    const count = Math.max(0, Number(article.synonym_count) || 0)
    synonymCounts[count >= 3 ? '3+' : String(count)] += 1
  }
  const visibleArticles = articles.filter((item) =>
    (!addedFrom || !item.added_on || item.added_on >= addedFrom)
    && (!synonymBucket || (synonymBucket === '3+'
      ? Number(item.synonym_count || 0) >= 3
      : Number(item.synonym_count || 0) === Number(synonymBucket)))
  )
  function toggleSynonymBucket(bucket) {
    setSynonymBucket((current) => current === bucket ? '' : bucket)
    setActiveArticle('')
    setChecked(new Set())
  }
  const rightRows = [...options].sort((a, b) =>
    order[a.status] - order[b.status]
    || (b.score || 0) - (a.score || 0)
    || a.name.localeCompare(b.name, 'nl') || a.id.localeCompare(b.id)
  )
  const selectedLinks = options.filter((item) => checked.has(item.id) && item.status !== 'linked')
  const selectedUnlinks = options.filter((item) => checked.has(item.id) && item.status === 'linked')
  const strongSuggestions = options.filter((item) =>
    item.status !== 'linked' && item.linkable && item.review_level === 'strong'
  )
  const proposedCount = options.filter((item) => item.status === 'suggested').length
  const otherCount = options.filter((item) => item.status === 'other').length
  function selectStrongSuggestions() {
    if (savingRef.current || loadingOptions) return
    // Explicit user action: only preselect; never commit a relation.
    setChecked(new Set(strongSuggestions.slice(0, 200).map((item) => item.id)))
  }

  async function submitChange(action, selections, decisions = [], rethrow = false) {
    if (savingRef.current) return
    savingRef.current = true
    setSaving(true)
    try {
      const response = await fetchJsonWithAuth(`${API}/${action}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ selections, ...(decisions.length ? { decisions } : {}) }),
      })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(
        typeof result.detail === 'string' ? result.detail : 'De synoniemrelaties konden niet worden bijgewerkt.'
      )
      await Promise.all([loadArticles(), loadOptions(activeArticle)])
      setChecked(new Set())
      const number = action === 'unlink' ? result.unlinked : result.linked
      const inheritance = action === 'link' ? result.classification_inheritance || {} : {}
      const conflicts = Array.isArray(inheritance.conflicts) ? inheritance.conflicts : []
      const gpcCount = Number(inheritance.gpc_inherited || 0)
      const cbsCount = Number(inheritance.cbs_inherited || 0)
      const gpcChosen = Number(inheritance.gpc_resolved || 0)
      const cbsChosen = Number(inheritance.cbs_resolved || 0)
      const consumableCount = Number(inheritance.consumable_inherited || 0)
      const consumableChosen = Number(inheritance.consumable_resolved || 0)
      if (conflicts.length) {
        const systems = [...new Set(conflicts.map((conflict) => conflict.system))].join(', ')
        const route = conflicts.some((conflict) => conflict.system === 'GPC')
          ? '/catalogus/gpc-classificeren'
          : '/catalogus/artikelclassificaties-toekennen'
        showFeedback({
          variant: 'warning',
          title: 'Synoniemen gekoppeld; overige classificaties controleren',
          message: `${number} synoniemkoppeling(en) bevestigd.`,
          detail: `${gpcChosen} GS1 GPC- en ${cbsChosen} CBS-keuzes bevestigd. ${gpcCount} GS1 GPC en ${cbsCount} CBS overgenomen. Voor ${conflicts.length} overig(e) classificatieverschil(len) (${systems}) zijn bestaande waarden behouden.`,
          dismissMode: 'ok-only',
          primaryActionLabel: conflicts.some((conflict) => conflict.system === 'GPC') ? 'Naar GS1 GPC' : conflicts.some((conflict) => conflict.system === 'CON') ? 'Naar Classificeren' : 'Naar CBS',
          secondaryActionLabel: 'Sluiten',
          onPrimaryAction: () => navigate(route),
          testId: 'article-synonyms-inheritance-conflict',
        })
      } else {
        showFeedback({
          variant: 'success',
          message: action === 'unlink'
            ? `${number} synoniemkoppeling(en) verwijderd.`
            : `${number} synoniemkoppeling(en) bevestigd. ${gpcCount} GS1 GPC en ${cbsCount} CBS automatisch overgenomen. ${gpcChosen} GS1 GPC- en ${cbsChosen} CBS-keuzes verwerkt.${consumableCount || consumableChosen ? ` ${consumableCount} verbruikswaarden overgenomen; ${consumableChosen} keuzes verwerkt.` : ''}`,
        })
      }
    } catch (err) {
      if (rethrow) throw err
      reportError(err.message)
    } finally {
      savingRef.current = false
      setSaving(false)
    }
  }

  async function changeLinks(action) {
    if (savingRef.current || loadingOptions || !activeArticle) return
    const reviewExisting = action === 'review'
    const targets = action === 'unlink' || reviewExisting ? selectedUnlinks : selectedLinks
    if (reviewExisting) action = 'link'
    if (!targets.length) return
    if (action === 'link') {
      // Identical GTIN/retailer identities remain forbidden. GPC mismatch is
      // eligible ONLY for an explicit classified choice at confirmation.
      const identityBlocks = targets.filter((item) => item.status !== 'linked' && !item.linkable && item.conflict_type !== 'gpc_mismatch')
      if (identityBlocks.length) {
        showConflict(identityBlocks[0], identityBlocks.length)
        return
      }
    }
    const selections = targets.map((item) => {
      const ids = orderedPair(activeArticle, item.id)
      return {
        left_product_id: ids[0],
        right_product_id: ids[1],
        fingerprint: item.fingerprint,
        ...(action === 'link' ? { manual: Boolean(item.manual) } : {}),
      }
    })
    if (selections.some((entry) => entry.left_product_id === entry.right_product_id)) {
      reportError('Een artikel kan niet aan zichzelf worden gekoppeld.')
      return
    }
    if (action === 'link') {
      let reviews = []
      savingRef.current = true
      setSaving(true)
      try {
        const response = await fetchJsonWithAuth(`${API}/link/review`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ selections }),
        })
        const result = await response.json().catch(() => ({}))
        if (!response.ok) throw new Error(
          typeof result.detail === 'string' ? result.detail : 'Classificaties konden niet worden vergeleken.'
        )
        reviews = Array.isArray(result.items) ? result.items : []
      } catch (err) {
        reportError(err.message)
        return
      } finally {
        savingRef.current = false
        setSaving(false)
      }
      if (reviews.length) {
        const pairs = reviews.flatMap((review, i) =>
          review.clashes.map((clash) => ({ review, clash, fieldName: `choice_${i}_${clash.system}` }))
        )
        // Backend pair IDs are canonically ordered. Keep the visual comparison
        // aligned with the actually selected left and right table articles.
        const orientedPairs = pairs.map(({ clash, fieldName }) => ({
          clash,
          fieldName,
          left: clash.left.id === activeArticle ? clash.left : clash.right,
          right: clash.left.id === activeArticle ? clash.right : clash.left,
        }))
        const comparisonRows = orientedPairs.map(({ clash, left, right }) => ({
          system: clash.system === 'CON' ? 'Verbruiksartikel' : clash.system === 'GPC' ? 'GS1 GPC — producttype' : 'CBS ECOICOPv2 — bestedingsdoel',
          leftName: left.name,
          rightName: right.name,
          leftValue: `${left.code}${left.reference ? ' (' + left.reference + ')' : ''} — ${left.label}`,
          rightValue: `${right.code}${right.reference ? ' (' + right.reference + ')' : ''} — ${right.label}`,
        }))
        const inputFields = orientedPairs.map(({ clash, fieldName, left, right }) => ({
          name: fieldName,
          label: `${clash.system === 'CON' ? 'Verbruiksartikel' : clash.system === 'GPC' ? 'GS1 GPC' : 'CBS'}: welke classificatie moet gelden voor beide artikelen?`,
          type: 'select',
          required: true,
          options: [
            { value: left.id, label: `${left.name}: ${left.code} — ${left.label}` },
            { value: right.id, label: `${right.name}: ${right.code} — ${right.label}` },
          ],
        }))
        showFeedback({
          variant: 'warning',
          title: 'Kies welke artikelclassificatie moet gelden',
          message: 'De geselecteerde artikelen hebben verschillende bevestigde classificaties.',
          detail: 'Bekijk de beide bestaande indelingen. Kies per classificatiesysteem welke moet prevaleren. Daarmee wordt de andere officiële indeling bewust vervangen. Zonder bevestiging wordt niets gekoppeld of gewijzigd.',
          comparisonRows,
          inputFields,
          primaryActionLabel: 'Keuze bevestigen en koppelen',
          secondaryActionLabel: 'Annuleren',
          dismissMode: 'ok-only',
          testId: 'article-synonyms-classification-choice',
          onPrimaryAction: async (values) => {
            const decisions = reviews.map((review, i) => ({
              left_product_id: review.left_id,
              right_product_id: review.right_id,
              snapshot: review.snapshot,
              ...Object.fromEntries(review.clashes.map((clash) => [
                clash.system === 'CON' ? 'consumable_source_id' : clash.system === 'GPC' ? 'gpc_source_id' : 'cbs_source_id',
                values[`choice_${i}_${clash.system}`],
              ])),
            }))
            await submitChange('link', selections, decisions, true)
            // submitChange presents the actual outcome via standard feedback.
            return false
          },
        })
        return
      }
    }
    if (reviewExisting) {
      showFeedback({ variant: 'success', message: 'Geen conflicterende bevestigde classificaties gevonden voor de geselecteerde synoniemen.' })
      return
    }
    await submitChange(action, selections)
  }

  const leftColumns = [
    { key: 'selected', label: '', width: 42 },
    { key: 'photo', label: 'Foto', width: 70 },
    { key: 'name', label: 'Artikelnaam', width: 236, sortable: true, filterable: true },
    { key: 'code', label: 'Barcode', width: 112, sortable: true, filterable: true },
    { key: 'synonym_count', label: 'Syn.', width: 52, sortable: true, align: 'right' },
  ]
  const rightColumns = [
    { key: 'selected', label: '', width: 42 },
    { key: 'photo', label: 'Foto', width: 70 },
    { key: 'name', label: 'Artikelnaam', width: 250, sortable: true, filterable: true },
    { key: 'code', label: 'Barcode', width: 150, sortable: true, filterable: true },
  ]
  const content = <>
    <ScreenCard fullWidth>
      <div className="rz-synonym-analysis-summary" aria-label="Filter op aantal synoniemen"
        data-testid="article-synonym-count-summary">
        {SYNONYM_BUCKETS.map(({ key, label }) => <button type="button" key={key}
          className="rz-synonym-analysis-stat"
          data-testid={'article-synonym-count-' + key.replace('+', 'plus')}
          aria-pressed={synonymBucket === key}
          onClick={() => toggleSynonymBucket(key)}>
          <strong>{synonymCounts[key]}</strong><span>{label}</span>
        </button>)}
      </div>
      <h2>Artikel-synoniemen</h2>
      <p>Gelijkwaardige producten mogen een andere verkoopverpakking hebben. Inhoud wordt alleen omgerekend bij bekende, vergelijkbare eenheden.</p>
      <div className="rz-synonym-side-by-side">
        <section className="rz-synonym-side" aria-label="Catalogusartikelen links">
          <div className="rz-synonym-side-heading">
            <h3>Artikel kiezen</h3>
            <label className="rz-input-field rz-synonym-date-control">
              <span>Toegevoegd vanaf</span>
              <input type="date" aria-label="Catalogusartikelen toegevoegd vanaf"
                value={addedFrom} onChange={(event) => setAddedFrom(event.target.value)} />
            </label>
          </div>
          <DataTable columns={leftColumns}
            data={visibleArticles.map((item) => ({ ...item, code: codeOf(item) }))}
            getRowKey={(item) => item.id} pageSize={10}
            wrapperClassName="rz-synonym-analysis-table-wrapper"
            dataTestId="article-synonyms-articles"
            paginationActions={<span className="rz-synonym-pagination-spacer" aria-hidden="true" />}
            emptyMessage={loading ? 'Catalogusartikelen laden...' : 'Geen gecodeerde Catalogusartikelen.'}
            renderRow={(item) => <tr key={item.id}
              className="rz-synonym-analysis-main-row"
              tabIndex={0} aria-selected={activeArticle === item.id}
              aria-label={`Artikel kiezen: ${item.name}, barcode ${item.code}`}
              onClick={() => chooseArticle(item.id)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault()
                  chooseArticle(item.id)
                }
              }}>
              <td><input type="checkbox" checked={activeArticle === item.id}
                aria-label={`Selecteer links ${item.name}, barcode ${item.code}`}
                disabled={saving || loadingOptions}
                onClick={(event) => event.stopPropagation()}
                onChange={() => chooseArticle(activeArticle === item.id ? '' : item.id)} /></td>
              <td><CatalogProductImage imageUrl={item.image_url} productName={item.name} compact /></td>
              <td>{item.name}</td>
              <td>{item.code}</td>
              <td className="rz-num">{Number(item.synonym_count) || 0}</td>
            </tr>} />
          <div className="rz-synonym-actions-placeholder" aria-hidden="true" />
        </section>
        <section className="rz-synonym-side" aria-label="Synoniemen rechts"
          data-testid="article-synonyms-candidates">
          <div className="rz-synonym-side-heading">
            <h3>Te koppelen artikelen</h3>
            {currentArticle && !loadingOptions ? <span
              className="rz-synonym-status-summary"
              data-testid="article-synonyms-suggestion-summary">
              {proposedCount} {proposedCount === 1 ? 'voorstel' : 'voorstellen'} · {otherCount} overige artikelen
              <span className="rz-synonym-status-explanation">
                Overig is geen voorstel; gebruik het naamfilter om zelf te zoeken.
              </span>
            </span> : null}
          </div>
          <DataTable columns={rightColumns}
            data={currentArticle ? rightRows.map((item) => ({ ...item, code: codeOf(item) })) : []}
            getRowKey={(item) => item.id} pageSize={10}
            wrapperClassName="rz-synonym-analysis-table-wrapper"
            dataTestId="article-synonyms-table"
            paginationActions={<span className="rz-synonym-pagination-spacer" aria-hidden="true" />}
            emptyMessage={!currentArticle
              ? 'Selecteer links één artikel.'
              : loadingOptions ? 'Artikelen laden...' : 'Geen andere gecodeerde artikelen.'}
            renderRow={(item) => <tr key={item.id}
              tabIndex={0}
              className={`rz-synonym-analysis-candidate-row rz-synonym-relation-${item.status}`}
              aria-selected={checked.has(item.id)}
              aria-label={`${item.status_label}: ${item.name}, barcode ${item.code}`}
              title={[item.status_label, item.review_label, item.review_reason, item.reason].filter(Boolean).join(': ')}
              onClick={() => toggle(item)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault()
                  toggle(item)
                }
              }}>
              <td><input type="checkbox"
                checked={checked.has(item.id)}
                disabled={saving || loadingOptions}
                aria-label={`Selecteer rechts ${item.name}, barcode ${item.code} (${item.status_label})`}
                onClick={(event) => event.stopPropagation()}
                onChange={() => toggle(item)} /></td>
              <td><CatalogProductImage imageUrl={item.image_url} productName={item.name} compact /></td>
              <td>{item.name}{item.review_label ? <div className="rz-synonym-review-hint"
                data-testid={`synonym-review-${item.id}`}>
                {item.review_label}{item.review_reason ? `: ${item.review_reason}` : ''}
              </div> : null}</td>
              <td>{item.code}</td>
            </tr>}
          />
          <div className="rz-synonym-analysis-actions">
            <Button disabled={loading || loadingOptions || saving || !strongSuggestions.length}
              onClick={selectStrongSuggestions}>Sterke voorstellen selecteren</Button>
            <Button disabled={loading || loadingOptions || saving || !selectedLinks.length}
              onClick={() => changeLinks('link')}>Koppelen</Button>
            <Button disabled={loading || loadingOptions || saving || !selectedUnlinks.length}
              onClick={() => changeLinks('review')}>Classificaties beoordelen</Button>
            <Button disabled={loading || loadingOptions || saving || !selectedUnlinks.length}
              onClick={() => changeLinks('unlink')}>Ontkoppelen</Button>
          </div>
        </section>
      </div>
    </ScreenCard>
  </>
  return embedded ? content : <AppShell title="Artikel-synoniemen" showExit={false}>{content}</AppShell>
}
