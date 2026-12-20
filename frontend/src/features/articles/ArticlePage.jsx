import { useParams, useSearchParams } from 'react-router-dom'
import { useEffect, useMemo, useState } from 'react'
import AppShell from '../../app/AppShell'
import ScreenCard from '../../ui/ScreenCard'
import Tabs from '../../ui/Tabs'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import demoData from '../../demo-articles.json'
import { useArticleFieldVisibility } from './hooks/useArticleFieldVisibility'
import ArticleOverviewSubtabs from './tabs/ArticleOverviewSubtabs'
import ArticleStockTab from './tabs/ArticleStockTab'
import ArticleLocationsTab from './tabs/ArticleLocationsTab'
import ArticleHistoryTab from './tabs/ArticleHistoryTab'
import { mapLiveHistoryRows } from './lib/articleHistoryPresentation.js'
import ArticleAnalyticsSubtabs from './tabs/ArticleAnalyticsSubtabs'
import { fetchJsonWithAuth } from '../../lib/authSession'

const TABS_WITH_LOCATIONS = ['Overzicht', 'Voorraad', 'Locaties', 'Historie', 'Analyse']
const TABS_WITHOUT_LOCATIONS = ['Overzicht', 'Voorraad', 'Historie', 'Analyse']

function PlaceholderTab({ text }) {
  return <div style={{ color: '#667085' }}>{text}</div>
}

function normalizeName(value) {
  return String(value || '').trim().toLowerCase()
}

function extractRouteArticleName(articleId) {
  const value = String(articleId || '').trim()
  if (!value.startsWith('article::')) return ''
  return value.slice('article::'.length).trim()
}

function buildHouseholdDetailsParams({ articleId = '', articleName = '' } = {}) {
  const params = new URLSearchParams()
  const trimmedArticleId = String(articleId || '').trim()
  const resolvedName = String(articleName || '').trim() || extractRouteArticleName(trimmedArticleId)
  if (trimmedArticleId && !trimmedArticleId.startsWith('article::') && !trimmedArticleId.startsWith('live::')) {
    params.set('article_id', trimmedArticleId)
  }
  if (resolvedName) params.set('article_name', resolvedName)
  return params
}

function buildFallbackArticle(article) {
  const safeArticle = article || {}
  const firstLocation = safeArticle.locations?.[0] || {}
  const totalQuantity = (safeArticle.locations || []).reduce((sum, entry) => sum + (Number(entry.aantal) || 0), 0)
  const history = Array.isArray(safeArticle.history) ? safeArticle.history : []
  return {
    ...safeArticle,
    history,
    article_type: safeArticle.article_type || safeArticle.type || '',
    size_value: safeArticle.size_value || safeArticle.weight || '',
    notes: safeArticle.notes || '',
    calories: safeArticle.calories ?? '',
    fat_total: safeArticle.fat_total ?? '',
    emballage: safeArticle.emballage ?? false,
    emballage_amount: safeArticle.emballage_amount ?? '',
    total_quantity: totalQuantity,
    main_location: firstLocation.locatie || '',
    sub_location: firstLocation.sublocatie || '',
  }
}

function mergeLiveLocations(baseArticle, liveRows) {
  const fallbackArticle = buildFallbackArticle(baseArticle)
  if (!Array.isArray(liveRows) || !liveRows.length) return fallbackArticle

  const articleName = fallbackArticle?.name || ''
  const nameKey = normalizeName(articleName)
  const matchingRows = liveRows.filter((row) => normalizeName(row?.artikel) === nameKey)
  if (!matchingRows.length) return fallbackArticle

  const liveLocations = matchingRows.map((row) => ({
    id: row?.id || '',
    space_id: row?.space_id || '',
    sublocation_id: row?.sublocation_id || '',
    locatie: row?.locatie || '',
    sublocatie: row?.sublocatie || '',
    aantal: Number(row?.aantal) || 0,
  }))

  const firstLocation = liveLocations[0] || {}
  const totalQuantity = liveLocations.reduce((sum, entry) => sum + (Number(entry.aantal) || 0), 0)

  return {
    ...fallbackArticle,
    name: articleName || fallbackArticle.name,
    locations: liveLocations,
    total_quantity: totalQuantity,
    main_location: firstLocation.locatie || '',
    sub_location: firstLocation.sublocatie || '',
  }
}

function isCanonicalDetailRoute(articleId) {
  const id = String(articleId || '').trim()
  return Boolean(id) && !id.startsWith('article::') && !id.startsWith('live::')
    && !demoData.articles.some((article) => String(article.id) === id)
}

async function fetchInventoryPreview(articleId) {
  const scope = isCanonicalDetailRoute(articleId)
    ? `?household_article_id=${encodeURIComponent(articleId)}&include_gpc=false`
    : ''
  const response = await fetchJsonWithAuth(`/api/dev/inventory-preview${scope}`)
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(data?.detail || data?.message || data?.error || 'Live artikelvoorraad kon niet worden geladen')
  }
  return Array.isArray(data?.rows) ? data.rows : []
}

async function fetchArticleLocationTrackingLevel() {
  const response = await fetchJsonWithAuth('/api/onboarding')
  if (!response.ok) return 'none'
  const data = await response.json().catch(() => ({}))
  return String(data?.product_configuration?.location_tracking_level || 'none').trim().toLowerCase()
}

async function fetchArticleHistory(articleId, articleName = '') {
  const trimmedArticleId = String(articleId || '').trim()
  if (trimmedArticleId && !trimmedArticleId.startsWith('article::') && !trimmedArticleId.startsWith('live::')) {
    const response = await fetchJsonWithAuth(`/api/household-articles/${encodeURIComponent(trimmedArticleId)}/events`)
    const data = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(data?.detail || 'Live artikelhistorie kon niet worden geladen')
    return Array.isArray(data?.items) ? data.items : []
  }
  const response = await fetchJsonWithAuth(`/api/dev/article-history?article_name=${encodeURIComponent(articleName)}`)
  if (!response.ok) throw new Error('Live artikelhistorie kon niet worden geladen')
  const data = await response.json()
  return Array.isArray(data?.rows) ? data.rows : []
}

async function fetchArticleHouseholdDetails({ articleId = '', includeAnalysis = true } = {}) {
  const trimmedArticleId = String(articleId || '').trim()
  if (!trimmedArticleId) {
    throw new Error('Artikeldetails konden niet worden geladen')
  }

  const isStableHouseholdArticleId = !trimmedArticleId.startsWith('article::') && !trimmedArticleId.startsWith('live::')
  const endpoint = isStableHouseholdArticleId
    ? `/api/household-articles/${encodeURIComponent(trimmedArticleId)}${includeAnalysis ? '' : '?include_analysis=false'}`
    : `/api/inventory/${encodeURIComponent(trimmedArticleId)}/article-detail`

  const response = await fetchJsonWithAuth(endpoint, { method: 'GET' })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(data?.detail || 'Artikeldetails konden niet worden geladen')
  return data && typeof data === 'object' ? data : {}
}

function buildLiveOnlyArticle(articleName, liveRows, articleId = '') {
  const normalizedTarget = normalizeName(articleName)
  const matchingRows = Array.isArray(liveRows) ? liveRows.filter((row) => normalizeName(row?.artikel) === normalizedTarget) : []
  const liveLocations = matchingRows.map((row) => ({
    id: row?.id || '',
    space_id: row?.space_id || '',
    sublocation_id: row?.sublocation_id || '',
    locatie: row?.locatie || '',
    sublocatie: row?.sublocatie || '',
    aantal: Number(row?.aantal) || 0,
  }))
  const firstLocation = liveLocations[0] || {}
  const totalQuantity = liveLocations.reduce((sum, entry) => sum + (Number(entry.aantal) || 0), 0)
  return {
    id: articleId || `live-${normalizedTarget || 'unknown'}`,
    name: articleName || 'Onbekend artikel',
    type: '',
    article_type: '',
    weight: '',
    size_value: '',
    notes: '',
    calories: '',
    fat_total: '',
    emballage: false,
    emballage_amount: '',
    history: [],
    locations: liveLocations,
    total_quantity: totalQuantity,
    main_location: firstLocation.locatie || '',
    sub_location: firstLocation.sublocatie || '',
  }
}

function buildLiveFirstArticle(articleName, liveRows, fallbackArticle = null, articleId = '') {
  const liveArticle = buildLiveOnlyArticle(articleName, liveRows, articleId)
  if (!fallbackArticle) return liveArticle

  const fallback = buildFallbackArticle(fallbackArticle)
  return {
    ...fallback,
    id: fallback.id || liveArticle.id,
    name: liveArticle.name || fallback.name,
    locations: liveArticle.locations,
    total_quantity: liveArticle.total_quantity,
    main_location: liveArticle.main_location,
    sub_location: liveArticle.sub_location,
  }
}

function hasLiveInventoryRowsForArticle(articleName, liveRows) {
  const normalizedTarget = normalizeName(articleName)
  if (!normalizedTarget) return false
  return Array.isArray(liveRows) && liveRows.some((row) => normalizeName(row?.artikel) === normalizedTarget)
}

function buildArticleResolution({ articleId, requestedArticleName, liveInventoryRows }) {
  const trimmedArticleId = String(articleId || '').trim()
  const trimmedRequestedName = String(requestedArticleName || '').trim()
  const liveRows = Array.isArray(liveInventoryRows) ? liveInventoryRows : []

  const liveRowById = trimmedArticleId ? liveRows.find((row) => String(row?.id) === trimmedArticleId) : null
  const routeDerivedArticleName = extractRouteArticleName(trimmedArticleId)
  const preferredName = trimmedRequestedName || routeDerivedArticleName || liveRowById?.artikel || ''
  const liveNameMatch = preferredName ? demoData.articles.find((article) => normalizeName(article.name) === normalizeName(preferredName)) : null
  const directDemoMatch = trimmedArticleId ? demoData.articles.find((article) => String(article.id) === trimmedArticleId) : null

  if (preferredName) {
    const hasLiveMatch = hasLiveInventoryRowsForArticle(preferredName, liveRows)
    return {
      status: 'resolved',
      article: hasLiveMatch
        ? buildLiveFirstArticle(preferredName, liveRows, liveNameMatch || null, trimmedArticleId)
        : liveNameMatch
          ? buildFallbackArticle(liveNameMatch)
          : buildLiveFirstArticle(preferredName, liveRows, null, trimmedArticleId),
      articleName: preferredName,
      hasLiveInventoryMatch: hasLiveMatch,
      isPureDemoArticle: Boolean(liveNameMatch) && !hasLiveMatch,
    }
  }

  if (directDemoMatch) {
    return {
      status: 'resolved',
      article: mergeLiveLocations(directDemoMatch, liveRows),
      articleName: directDemoMatch.name || '',
      hasLiveInventoryMatch: hasLiveInventoryRowsForArticle(directDemoMatch.name, liveRows),
      isPureDemoArticle: !hasLiveInventoryRowsForArticle(directDemoMatch.name, liveRows),
    }
  }

  if (!trimmedArticleId && !trimmedRequestedName) {
    return {
      status: 'missing-identifier',
      article: null,
      articleName: '',
      hasLiveInventoryMatch: false,
      isPureDemoArticle: false,
    }
  }

  return {
    status: 'not-found',
    article: null,
    articleName: preferredName || '',
    hasLiveInventoryMatch: false,
    isPureDemoArticle: false,
  }
}

function ArticleDetailState({ title, message }) {
  return (
    <section className="rz-article-detail-section">
      <h3 className="rz-article-detail-section-title">{title}</h3>
      <div className="rz-empty-state rz-article-detail-section-body">{message}</div>
    </section>
  )
}

export default function ArticlePage() {
  const { articleId } = useParams()
  const [searchParams] = useSearchParams()
  const { showFeedback } = useAppFeedback()
  const { visibilityMap, isLoading: visibilityLoading, error: visibilityError } = useArticleFieldVisibility()
  const [automationVersion, setAutomationVersion] = useState(0)
  const [liveInventoryRows, setLiveInventoryRows] = useState([])
  const [liveHistoryRows, setLiveHistoryRows] = useState([])
  const [historyLoadError, setHistoryLoadError] = useState('')
  const [inventoryLoading, setInventoryLoading] = useState(true)
  const [historyLoading, setHistoryLoading] = useState(false)
  const [inventoryRefreshVersion, setInventoryRefreshVersion] = useState(0)
  const [loadedHouseholdDetails, setHouseholdDetails] = useState(null)
  const [detailsLoading, setDetailsLoading] = useState(true)
  const [activeTab, setActiveTab] = useState('Overzicht')
  const [analysisResult, setAnalysisResult] = useState(null)
  const canonicalRoute = isCanonicalDetailRoute(articleId)
  const householdDetails = !canonicalRoute || String(loadedHouseholdDetails?.article_id || loadedHouseholdDetails?.id || '') === String(articleId)
    ? loadedHouseholdDetails : null
  const analysisKey = `${articleId}:${inventoryRefreshVersion}`
  const [locationTrackingLevel, setLocationTrackingLevel] = useState('none')

  useEffect(() => {
    function handleAutomationChange() {
      setAutomationVersion((value) => value + 1)
    }

    window.addEventListener('rezzerv-household-automation-updated', handleAutomationChange)
    window.addEventListener('rezzerv-article-auto-consume-overrides-updated', handleAutomationChange)

    return () => {
      window.removeEventListener('rezzerv-household-automation-updated', handleAutomationChange)
      window.removeEventListener('rezzerv-article-auto-consume-overrides-updated', handleAutomationChange)
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    fetchArticleLocationTrackingLevel()
      .then((value) => {
        if (!cancelled) setLocationTrackingLevel(value)
      })
      .catch(() => {
        if (!cancelled) setLocationTrackingLevel('none')
      })
    return () => {
      cancelled = true
    }
  }, [])

  function refreshArticleLiveData() {
    setInventoryRefreshVersion((value) => value + 1)
  }

  const requestedArticleName = useMemo(() => searchParams.get('artikel') || '', [searchParams])

  useEffect(() => {
    let cancelled = false
    if (inventoryRefreshVersion === 0) {
      setInventoryLoading(true)
    }
    fetchInventoryPreview(articleId)
      .then((rows) => {
        if (!cancelled) {
          setLiveInventoryRows(rows)
        }
      })
      .catch((error) => {
        if (!cancelled) {
          const message = 'Live artikelvoorraad kon niet worden geladen. Demo-locaties worden getoond waar beschikbaar.'
          const technicalDetail = String(error?.message || '').trim()
          setLiveInventoryRows([])
          showFeedback({
            variant: 'error',
            message,
            detail: 'De overige artikelgegevens blijven beschikbaar waar fallbackinformatie beschikbaar is.',
            technicalDetail,
            showTechnicalToggle: Boolean(technicalDetail),
            key: 'article-inventory-load-error',
          })
        }
      })
      .finally(() => {
        if (!cancelled) {
          setInventoryLoading(false)
        }
      })

    return () => {
      cancelled = true
    }
  }, [articleId, inventoryRefreshVersion, showFeedback])

  const resolution = useMemo(() => {
    return buildArticleResolution({ articleId, requestedArticleName, liveInventoryRows })
  }, [articleId, requestedArticleName, liveInventoryRows, automationVersion])

  const activeArticle = resolution.article
  const hasLiveInventoryMatch = resolution.hasLiveInventoryMatch
  const isPureDemoArticle = resolution.isPureDemoArticle
  const resolvedArticleName = resolution.articleName
  // For a canonical route the URL is already the identity; article names and
  // late-arriving preview/details must not retrigger the same history request.
  const historyId = String(canonicalRoute ? articleId : (householdDetails?.article_id || articleId || '')).trim()
  const historyName = canonicalRoute ? '' : String(householdDetails?.article_name || resolvedArticleName || '').trim()

  useEffect(() => {
    let cancelled = false
    setHistoryLoadError('')

    const stableArticleId = historyId
    const articleNameForHistory = historyName

    if (!stableArticleId && !articleNameForHistory) {
      setLiveHistoryRows([])
      setHistoryLoading(false)
      return () => {
        cancelled = true
      }
    }

    setHistoryLoading(true)
    fetchArticleHistory(stableArticleId, articleNameForHistory)
      .then((rows) => {
        if (!cancelled) {
          setLiveHistoryRows(rows)
        }
      })
      .catch((error) => {
        if (!cancelled) {
          const message = canonicalRoute
            ? 'Live artikelhistorie kon niet worden geladen.'
            : 'Live artikelhistorie kon niet worden geladen. Demo-historie wordt getoond waar beschikbaar.'
          setLiveHistoryRows([])
          setHistoryLoadError(message)
          showFeedback({
            variant: 'error',
            message,
            detail: 'De overige artikelgegevens blijven beschikbaar.',
            technicalDetail: String(error?.message || '').trim(),
            showTechnicalToggle: Boolean(String(error?.message || '').trim()),
            key: `article-history-load-error:${stableArticleId || articleNameForHistory}`,
          })
        }
      })
      .finally(() => {
        if (!cancelled) {
          setHistoryLoading(false)
        }
      })

    return () => {
      cancelled = true
    }
  }, [historyId, historyName, canonicalRoute, inventoryRefreshVersion, showFeedback])

  useEffect(() => {
    let cancelled = false
    if (!String(articleId || '').trim()) {
      setDetailsLoading(false)
      setHouseholdDetails(null)
      return () => {
        cancelled = true
      }
    }

    setDetailsLoading(true)
    fetchArticleHouseholdDetails({ articleId, includeAnalysis: !canonicalRoute })
      .then((details) => {
        if (!cancelled) setHouseholdDetails(details)
      })
      .catch(() => {
        if (!cancelled) setHouseholdDetails(null)
      })
      .finally(() => {
        if (!cancelled) setDetailsLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [articleId, canonicalRoute, inventoryRefreshVersion])

  // Only Analyse needs the expensive cadence and price calculations. The
  // overview/stock/location screens and event history need not wait for them.
  useEffect(() => {
    if (activeTab !== 'Analyse' || !canonicalRoute) return undefined
    if (analysisResult?.key === analysisKey) return undefined
    let cancelled = false
    fetchArticleHouseholdDetails({ articleId })
      .then((details) => {
        if (!cancelled) setAnalysisResult({ key: analysisKey, details })
      })
      .catch(() => {
        if (!cancelled) setAnalysisResult({ key: analysisKey, error: 'Artikelanalyse kon niet worden geladen.' })
      })
    return () => { cancelled = true }
  }, [activeTab, canonicalRoute, articleId, analysisKey, analysisResult?.key])

  const articleData = useMemo(() => {
    if (!activeArticle && !householdDetails) return null
    const baseArticle = activeArticle || householdDetails || null
    if (!baseArticle) return null
    const merged = householdDetails ? {
      ...baseArticle,
      ...householdDetails,
      name: householdDetails?.article_name || baseArticle?.name || baseArticle?.article_name,
      brand: householdDetails?.brand_or_maker || baseArticle?.brand,
    } : baseArticle
    const liveHistory = mapLiveHistoryRows(liveHistoryRows)

    if (hasLiveInventoryMatch) {
      return { ...merged, history: liveHistory }
    }

    if (isPureDemoArticle) {
      return merged
    }

    return liveHistory.length ? { ...merged, history: liveHistory } : merged
  }, [activeArticle, automationVersion, householdDetails, liveHistoryRows, hasLiveInventoryMatch, isPureDemoArticle])

  const pageTitle = `Artikel details: ${articleData?.name || resolvedArticleName || 'Onbekend artikel'}`
  const tabs = useMemo(
    () => locationTrackingLevel === 'none' ? TABS_WITHOUT_LOCATIONS : TABS_WITH_LOCATIONS,
    [locationTrackingLevel],
  )

  useEffect(() => {
    const requestedTab = String(searchParams.get('tab') || '').trim()
    if (tabs.includes(requestedTab)) {
      setActiveTab(requestedTab)
    } else if (!tabs.includes(activeTab)) {
      setActiveTab('Overzicht')
    }
  }, [searchParams, tabs, activeTab])

  const tabContent = {
    Overzicht: articleData ? <ArticleOverviewSubtabs articleData={articleData} visibilityMap={visibilityMap} visibilityLoading={visibilityLoading} visibilityError={visibilityError} onDetailsSaved={(details) => { setHouseholdDetails((current) => ({ ...(current || {}), ...(details || {}) })); refreshArticleLiveData() }} /> : null,
    Voorraad: articleData ? <ArticleStockTab articleData={articleData} onInventoryChanged={refreshArticleLiveData} /> : null,
    Locaties: articleData ? <ArticleLocationsTab articleData={articleData} onInventoryChanged={refreshArticleLiveData} /> : null,
    Historie: articleData ? <ArticleHistoryTab articleData={articleData} isLoading={historyLoading} loadError={historyLoadError} /> : null,
    Analyse: articleData ? (
      !canonicalRoute
        ? <ArticleAnalyticsSubtabs articleData={articleData} automationVersion={automationVersion} />
        : analysisResult?.key !== analysisKey
          ? <ArticleDetailState title="Analyse laden" message={<progress aria-label="Artikelanalyse laden" style={{ width: '100%', accentColor: 'var(--color-ui-primary)' }} />} />
          : analysisResult.error
            ? <ArticleDetailState title="Analyse niet beschikbaar" message={analysisResult.error} />
            : <ArticleAnalyticsSubtabs articleData={{ ...articleData, ...analysisResult.details, history: mapLiveHistoryRows(analysisResult.details?.events || []) }} automationVersion={automationVersion} />
    ) : null,
  }

  const hasBlockingState = !householdDetails && (canonicalRoute || resolution.status === 'missing-identifier' || resolution.status === 'not-found')

  return (
    <AppShell title={pageTitle} showExit={false}>
      <ScreenCard fullWidth>
        <div className="rz-article-detail-page" data-testid="article-detail-page">
          <div data-testid="article-detail-title" style={{ display: 'none' }}>{pageTitle}</div>

          {inventoryLoading || (canonicalRoute && detailsLoading && !householdDetails) ? (
            <ArticleDetailState title="Artikeldetail laden" message={<progress aria-label="Artikeldetails laden" style={{ width: '100%', accentColor: 'var(--color-ui-primary)' }} />} />
          ) : hasBlockingState ? (
            <ArticleDetailState
              title={resolution.status === 'missing-identifier' ? 'Artikel niet geselecteerd' : 'Artikel niet gevonden'}
              message={
                resolution.status === 'missing-identifier'
                  ? 'Er is geen geldig artikel opgegeven voor deze detailpagina.'
                  : 'Voor dit artikel konden geen detailgegevens worden gevonden. Controleer de route of open het artikel opnieuw vanuit Voorraad.'
              }
            />
          ) : articleData ? (
            <Tabs tabs={tabs} activeTab={activeTab} onTabChange={setActiveTab} tabTestIdMap={{ Historie: "article-history-tab", Analyse: "article-analysis-tab" }}>
              {(currentTab) => {
                const content = tabContent[currentTab]
                return content || <PlaceholderTab text="Deze tab volgt later." />
              }}
            </Tabs>
          ) : (
            <ArticleDetailState title="Artikel niet beschikbaar" message="Er zijn op dit moment geen stabiele read-gegevens beschikbaar voor deze detailpagina." />
          )}
        </div>
      </ScreenCard>
    </AppShell>
  )
}
