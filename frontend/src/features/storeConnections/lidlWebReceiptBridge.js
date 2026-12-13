export const LIDL_WEB_ORIGIN = 'https://www.lidl.nl'
export const LIDL_BOOKMARKLET_VERSION = 2

// One write only. If its response is slow, independently read committed proof
// for the same source and run. Never re-send the original import request.
export async function awaitLidlDurableAck(send, probe, {
  intervalMs = 25000, deadlineMs = 75000, onWaiting = () => {},
} = {}) {
  const controller = new AbortController()
  let finished = false
  let timer
  let deadline
  const recovery = new Promise((resolve, reject) => {
    const schedule = () => {
      timer = setTimeout(async () => {
        if (finished) return
        try {
          onWaiting()
          const confirmed = await probe(controller.signal)
          if (finished) return
          if (confirmed) {
            resolve(confirmed)
            return
          }
        } catch { /* No read result is not proof of receipt or non-receipt. */ }
        if (!finished) schedule()
      }, intervalMs)
    }
    schedule()
    deadline = setTimeout(() => reject(new Error(
      'De ontvangst van deze Lidl-bon kon nog niet worden bevestigd. Reeds opgeslagen bonnen blijven bewaard; hervat de import later.',
    )), deadlineMs)
  })
  try {
    return await Promise.race([Promise.resolve().then(send), recovery])
  } finally {
    finished = true
    clearTimeout(timer)
    clearTimeout(deadline)
    controller.abort()
  }
}

export const LIDL_HISTORY_URL =
  'https://www.lidl.nl/mre/purchase-history?client_id=NetherlandsEcommerceClient&country_code=nl&language=nl-NL&page=1'

// Bounded lookahead: only one source detail may be prepared while the current
// receipt waits for its durable ACK. No lookahead operation writes to Inhuis.
export function createLidlDetailPrefetch(load) {
  let slot = null
  function cancel() {
    if (slot) slot.controller.abort()
    slot = null
  }
  function start(entry) {
    if (!entry || slot?.id === entry.id) return
    cancel()
    const controller = new AbortController()
    const item = { id: entry.id, controller }
    item.result = Promise.resolve().then(() => load(entry, controller.signal))
      .then(receipt => ({ receipt }), error => ({ error }))
    slot = item
  }
  async function take(entry) {
    start(entry)
    const item = slot
    const result = await item.result
    if (slot === item) slot = null
    if (result.error) throw result.error
    return result.receipt
  }
  return { start, take, cancel }
}

function lidlWebPageRunner(INHUIS_ORIGIN, DATE_RANGE, createDetailPrefetch) {
  const nativeRequestId = String(DATE_RANGE?.native_request_id || '')
  const target = nativeRequestId ? window.__inhuisNativeLidlOpener : window.opener
  if (!target) {
    alert('De bestaande Inhuis-sessie is niet meer beschikbaar. Open Lidl opnieuw via Inhuis > Winkelkoppelingen.')
    return
  }

  const clean = (value) => String(value || '').replace(/\s+/g, ' ').trim()

  function post(data) {
    target.postMessage(data, INHUIS_ORIGIN)
  }

  function receiptIdFromUrl(url) {
    try {
      return new URL(url, location.origin).searchParams.get('t') || ''
    } catch {
      return ''
    }
  }

  function waitForAck(receiptId, timeoutMs = 30000) {
    return new Promise((resolve, reject) => {
      const eventName = nativeRequestId ? 'inhuis-native-lidl-ack' : 'message'
      const timer = setTimeout(() => {
        window.removeEventListener(eventName, onMessage)
        reject(new Error('Inhuis reageert niet op bon ' + receiptId))
      }, timeoutMs)
      function onMessage(event) {
        if (nativeRequestId) {
          if (event.detail?.request_id !== nativeRequestId) return
        } else if (event.origin !== INHUIS_ORIGIN || event.source !== target) return
        const data = nativeRequestId ? event.detail : event.data
        if (!data || data.type !== 'inhuis:lidl-ack') return
        if (String(data.receipt_id || '') !== String(receiptId)) return
        clearTimeout(timer)
        window.removeEventListener(eventName, onMessage)
        if (data.ok) resolve(data)
        else reject(new Error(data.error || 'Import in Inhuis is mislukt'))
      }
      window.addEventListener(eventName, onMessage)
    })
  }

  const fromDate = String(DATE_RANGE?.from_date || '')
  const toDate = String(DATE_RANGE?.to_date || '')

  function normalizeDay(value) {
    const text = String(value || '')
    const iso = text.match(/(\d{4})-(\d{2})-(\d{2})/)
    if (iso) return iso[1] + '-' + iso[2] + '-' + iso[3]
    const dutch = text.match(/(\d{1,2})[.\/-](\d{1,2})[.\/-](\d{4})/)
    if (dutch) return dutch[3] + '-' + dutch[2].padStart(2, '0') + '-' + dutch[1].padStart(2, '0')
    const names = ['januari', 'februari', 'maart', 'april', 'mei', 'juni', 'juli', 'augustus', 'september', 'oktober', 'november', 'december']
    const named = text.toLowerCase().match(/(\d{1,2})\s+([a-zéë]+)\.?\s+(\d{4})/)
    if (named) {
      const month = names.findIndex((name) => name === named[2] || name.startsWith(named[2]))
      if (month >= 0) return named[3] + '-' + String(month + 1).padStart(2, '0') + '-' + named[1].padStart(2, '0')
    }
    return ''
  }

  function withinWindow(value) {
    const day = normalizeDay(value)
    if (!day) return null
    return (!fromDate || day >= fromDate) && (!toDate || day <= toDate)
  }

  function historyRowDay(anchor, doc) {
    const raw = clean(anchor.querySelector('[data-testid="purchase-history-row-date"]')?.textContent)
    const absolute = normalizeDay(raw)
    if (absolute) return absolute

    // Lidl renders '9 september' beneath a 'September 2026' section heading.
    // An undated history row must NEVER be accepted as within the window.
    const names = ['januari', 'februari', 'maart', 'april', 'mei', 'juni',
      'juli', 'augustus', 'september', 'oktober', 'november', 'december']
    const match = raw.toLowerCase().match(/^(\d{1,2})\s+([a-zéë]+)$/)
    if (!match) throw new Error('Datum van Lidl-historieregel ontbreekt of is onbekend: ' + raw)
    const month = names.findIndex(name => name === match[2] || name.startsWith(match[2]))
    if (month < 0) throw new Error('Lidl-historiemaand niet herkend: ' + raw)

    let year = ''
    for (const node of doc.querySelectorAll('h1,h2,h3,h4,h5,h6,p,span,strong,div')) {
      if (!(node.compareDocumentPosition(anchor) & Node.DOCUMENT_POSITION_FOLLOWING)) continue
      const label = clean(node.textContent)
      const header = label.match(/^(januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|december)\s+(20\d{2})$/i)
      if (header && names.indexOf(header[1].toLowerCase()) === month) year = header[2]
    }
    if (!year) throw new Error('Jaartal ontbreekt bij Lidl-historiebon ' + raw + '; import veilig afgebroken.')
    const day = normalizeDay(match[1] + ' ' + match[2] + ' ' + year)
    if (!day) throw new Error('Lidl-historiedatum kan niet worden vastgesteld: ' + raw)
    return day
  }

  function parseDateTime(text, fallbackDate = '') {
    const match = String(text || '').match(/(\d{2})[.\/-](\d{2})[.\/-](\d{2,4})\s+(\d{2}:\d{2})/)
    if (!match) return fallbackDate
    let year = match[3]
    if (year.length === 2) year = '20' + year
    return year + '-' + match[2] + '-' + match[1] + 'T' + match[4] + ':00'
  }

  function snapshotReceipt(pre) {
    const text = String(pre?.innerText || pre?.textContent || '')
    const lines = text.replace(/\r/g, '').split('\n')
    const canvas = document.createElement('canvas')
    const context = canvas.getContext('2d')
    if (!context) return ''

    const fontSize = 15
    const lineHeight = 20
    const padding = 28
    context.font = fontSize + 'px ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace'
    let widest = 0
    for (const line of lines) {
      widest = Math.max(widest, context.measureText(line || ' ').width)
    }

    canvas.width = Math.max(420, Math.min(1400, Math.ceil(widest + padding * 2)))
    canvas.height = Math.max(320, Math.min(16000, Math.ceil(lines.length * lineHeight + padding * 2)))

    context.fillStyle = '#ffffff'
    context.fillRect(0, 0, canvas.width, canvas.height)
    context.fillStyle = '#111111'
    context.font = fontSize + 'px ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace'
    context.textBaseline = 'top'

    let y = padding
    for (const line of lines) {
      if (y + lineHeight > canvas.height - padding) break
      context.fillText(line, padding, y)
      y += lineHeight
    }

    try {
      return canvas.toDataURL('image/png')
    } catch {
      return ''
    }
  }

  function numericAmount(value) {
    const cleaned = String(value || '').replace('€', '').replace(/\s+/g, '').replace(',', '.')
    const parsed = Number(cleaned)
    return Number.isFinite(parsed) ? parsed : null
  }

  function datasetIdentifier(data) {
    for (const key of ['gtin', 'ean', 'barcode', 'codeInput', 'productCode']) {
      const value = clean(data?.[key])
      if (value) return value
    }
    return null
  }

  function inferPackageSize(description, rawText) {
    const haystack = (String(description || '') + ' ' + String(rawText || '')).replace(',', '.')
    const multi = haystack.match(/\b(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)\s*(kg|g|l|ml|cl)\b/i)
    if (multi) return multi[1] + ' x ' + multi[2] + ' ' + multi[3].toLowerCase()
    const single = haystack.match(/\b(\d+(?:\.\d+)?)\s*(kg|g|l|ml|cl)\b/i)
    if (single) return single[1] + ' ' + single[2].toLowerCase()
    return null
  }

  function parseReceipt(doc, receiptId, fallback = {}) {
    const pre = doc.querySelector('[data-testid="ticket-' + CSS.escape(receiptId) + '"] pre')
    if (!pre) throw new Error('Lidl-bon ' + receiptId + ' kon niet worden gelezen')

    const grouped = new Map()
    let anonymousRowIndex = 0
    for (const span of pre.querySelectorAll('.purchase_list span[id], .purchase_list span[data-art-description]')) {
      const parentWithId = span.parentElement?.closest?.('[id]')
      const key = span.id || parentWithId?.id || ('row-anonymous-' + anonymousRowIndex++)
      if (!grouped.has(key)) grouped.set(key, [])
      grouped.get(key).push(span)
    }

    const vatByType = new Map()
    for (const span of pre.querySelectorAll('.vat_info span[data-tax-type]')) {
      const data = span.dataset || {}
      const taxType = clean(data.taxType)
      if (!taxType) continue
      vatByType.set(taxType, {
        type: taxType,
        percentage: clean(data.taxPercentage) || null,
        gross: clean(data.taxBaseAmount) || null,
        tax: clean(data.taxAmount) || null,
      })
    }

    const products = []
    let current = null
    for (const spans of grouped.values()) {
      const first = spans[0]
      const structuredArticleSpan =
        spans.find((span) => clean(span.dataset?.artDescription)) ||
        spans.find((span) => span.classList.contains('article')) ||
        first
      const text = spans.map((span) => span.textContent || '').join('').replace(/\u00a0/g, ' ')
      const data = structuredArticleSpan.dataset || {}
      const amountMatch = text.match(/(-?\d+[,.]\d{2})\s*[A-Z]?\s*$/)
      const amount = amountMatch ? amountMatch[1] : null
      const description = clean(data.artDescription)
      const isArticle = spans.some((span) => span.classList.contains('article')) || Boolean(description)

      if (isArticle && description) {
        const identifier = datasetIdentifier(data)
        const taxInfo = vatByType.get(clean(data.taxType)) || null
        const packageSize = inferPackageSize(description, text)
        current = {
          name: description,
          quantity: clean(data.artQuantity) || '1',
          unitPrice: clean(data.unitPrice) || null,
          grossAmount: amount,
          lineTotal: amount,
          articleId: clean(data.artId) || null,
          retailerSku: clean(data.artId) || null,
          taxType: clean(data.taxType) || null,
          taxRate: taxInfo?.percentage || null,
          taxAmount: null,
          unit: clean(data.unit || data.unitOfMeasure || data.uom) || packageSize || null,
          packageSize,
          rawText: clean(text),
          // Lidl marks deposits as a structured article in some receipt layouts.
          // Preserve the financial line but never treat it as stockable product.
          lineType: /\b(statiegeld|deposit|pfand)\b/i.test(description) ? 'deposit' : 'product',
          discounts: [],
        }
        if (identifier) {
          current.barcode = identifier
          current.codeInput = identifier
        }
        products.push(current)
        continue
      }

      if (current && isArticle && !description && !clean(data.artQuantity)) {
        const qtyMatch = text.match(/^\s*(\d+(?:[,.]\d+)?)\s*(?:Stk\.?|stuk|stuks?)?\s*x\b/i)
        const packageSize = inferPackageSize('', text)
        if (qtyMatch) current.quantity = qtyMatch[1].replace(',', '.')
        if (packageSize) {
          current.packageSize = packageSize
          if (!current.unit) current.unit = packageSize
        }
        if (qtyMatch || packageSize) continue
      }

      const lower = clean(text).toLowerCase()
      if (amount && /\b(statiegeld|deposit|pfand)\b/i.test(lower)) {
        products.push({
          name: clean(text.replace(amount, '')) || 'Statiegeld',
          quantity: '1',
          unitPrice: amount,
          grossAmount: amount,
          lineTotal: amount,
          lineType: 'deposit',
          rawText: clean(text),
          discounts: [],
        })
        current = null
        continue
      }

      if (current && amount && String(amount).startsWith('-')) {
        current.discounts.push({
          description: clean(text.replace(amount, '')) || 'Korting',
          amount: String(amount).replace('-', ''),
        })
      }
    }

    if (!products.length) {
      throw new Error('Geen gestructureerde artikelregels gevonden op Lidl-bon ' + receiptId)
    }

    let lineDiscountTotal = 0
    let depositTotal = 0
    for (const product of products) {
      const gross = numericAmount(product.grossAmount)
      if (product.lineType === 'deposit') {
        if (gross !== null) depositTotal += gross
        continue
      }
      const discountTotal = product.discounts.reduce((sum, discount) => {
        const value = numericAmount(discount.amount)
        return sum + (value === null ? 0 : Math.abs(value))
      }, 0)
      if (discountTotal > 0) {
        product.discountAmount = discountTotal.toFixed(2)
        lineDiscountTotal += discountTotal
        if (gross !== null) product.lineTotal = Math.max(0, gross - discountTotal).toFixed(2)
      }
    }

    const receiptText = pre.textContent || ''
    const expectedArticleCountMatch =
      receiptText.match(/Aantal\s+artikelen\s+(\d+)/i) ||
      receiptText.match(/Anzahl\s+Artikel\s+(\d+)/i)
    const expectedArticleCount = expectedArticleCountMatch
      ? Number.parseInt(expectedArticleCountMatch[1], 10)
      : null
    const extractedArticleQuantity = products
      .filter((product) => product.lineType !== 'deposit')
      .reduce((sum, product) => {
        const value = Number(String(product.quantity || '1').replace(',', '.'))
        return sum + (Number.isFinite(value) ? value : 1)
      }, 0)
    const totalMatch =
      receiptText.match(/Totaal\s+(-?\d+[,.]\d{2})/i) ||
      receiptText.match(/Zu zahlen\s+(-?\d+[,.]\d{2})/i)
    const receiptDiscountMatch =
      receiptText.match(/Totaal\s+(?:korting|prijsvoordeel)\s+(-?\d+[,.]\d{2})/i) ||
      receiptText.match(/Uw\s+voordeel\s+(-?\d+[,.]\d{2})/i)

    const receiptDiscountValue = numericAmount(receiptDiscountMatch?.[1])
    const discountTotal = receiptDiscountValue === null
      ? lineDiscountTotal
      : Math.abs(receiptDiscountValue)

    const detailStore = clean(doc.querySelector('[data-testid="store"] [class*="_title_"]')?.textContent)
    const storeName = detailStore || clean(fallback.store) || 'Lidl'
    const payment = clean(pre.querySelector('[data-tender-description]')?.dataset?.tenderDescription)
    const coupons = [...doc.querySelectorAll('[data-testid="coupons"] [class*="_item_"]')]
      .map((element) => clean(element.textContent))
      .filter(Boolean)

    const vat = [...vatByType.values()]

    return {
      id: receiptId,
      dateTime: parseDateTime(receiptText, fallback.date || ''),
      totalAmount: clean((totalMatch && totalMatch[1]) || fallback.amount || '').replace('€', '').trim(),
      discountTotal: discountTotal > 0 ? discountTotal.toFixed(2) : null,
      depositTotal: depositTotal > 0 ? depositTotal.toFixed(2) : null,
      paidTotal: clean((totalMatch && totalMatch[1]) || fallback.amount || '').replace('€', '').trim(),
      paymentMethod: payment || null,
      store: { name: storeName, city: storeName },
      products,
      vat,
      coupons,
      extractionDiagnostics: {
        structuredRowCount: grouped.size,
        extractedProductCount: products.filter((product) => product.lineType !== 'deposit').length,
        extractedArticleQuantity,
        expectedArticleCount,
        articleCountMatches:
          expectedArticleCount === null ? null : Math.abs(extractedArticleQuantity - expectedArticleCount) < 0.001,
      },
      _sourceSnapshotDataUrl: snapshotReceipt(pre),
      sourceUrl: location.origin + '/mre/purchase-detail?t=' + encodeURIComponent(receiptId),
    }
  }

  // React to iframe loads and actual DOM changes instead of waiting for a
  // background WebView timer tick even when the expected content is ready.
  // The short polling fallback also handles documents without mutation events.
  function waitForDetailChange(iframe, doc, signal) {
    return new Promise(resolve => {
      let observer
      let timer
      let done = false
      const finish = () => {
        if (done) return
        done = true
        clearTimeout(timer)
        observer?.disconnect()
        iframe.removeEventListener('load', finish)
        signal?.removeEventListener('abort', finish)
        resolve()
      }
      iframe.addEventListener('load', finish, { once: true })
      signal?.addEventListener('abort', finish, { once: true })
      try {
        if (doc?.body) {
          observer = new MutationObserver(finish)
          observer.observe(doc.body, { childList: true, subtree: true, characterData: true })
        }
      } catch {}
      timer = setTimeout(finish, 250)
      if (signal?.aborted) finish()
    })
  }

  // Presence only, shared by history and detail loading. Never read a
  // credential field, its value, or submit the retailer's login form.
  function hasLoginForm(doc) {
    const hasLogin = Boolean(doc?.querySelector('input[type="password"], form[action*="login"]'))
    return hasLogin
  }

  function terminalDetailError(message) {
    const error = new Error(message)
    error.terminal = true
    return error
  }

  async function loadDetail(url, fallback, timeoutMs = 45000, signal) {
    const receiptId = receiptIdFromUrl(url)
    if (!receiptId) throw terminalDetailError('Lidl-bon heeft geen bonnummer')
    const iframe = document.createElement('iframe')
    iframe.style.cssText = 'position:fixed;left:-10000px;top:0;width:1200px;height:900px;border:0;opacity:0'
    document.body.appendChild(iframe)
    try {
      iframe.src = url
      const started = Date.now()
      let diagnostic = 'bondetail ontbreekt'
      let failedMarkup = null
      while (Date.now() - started < timeoutMs) {
        if (signal?.aborted) throw terminalDetailError('Lidl-voorbereiding geannuleerd')
        let doc
        try {
          doc = iframe.contentDocument
          const pre = doc?.querySelector('[data-testid="ticket-' + CSS.escape(receiptId) + '"] pre')
          if (pre) {
            // A failed parse of unchanged markup cannot become valid by
            // repeating the same work. Try again only on changed content.
            const markup = pre.innerHTML
            if (markup !== failedMarkup) {
              try { return parseReceipt(doc, receiptId, fallback) }
              catch {
                failedMarkup = markup
                diagnostic = 'bondetail aanwezig maar uitlezen mislukt'
              }
            }
          } else if (!doc) diagnostic = 'browserframe niet toegankelijk'
          else if (doc.readyState !== 'complete') diagnostic = 'pagina nog niet geladen'
          else if (/(?:login|sign.?in|auth)/i.test(doc.location.pathname) &&
                   hasLoginForm(doc)) {
            throw terminalDetailError('Lidl vraagt opnieuw om inloggen. Reeds ontvangen bonnen blijven bewaard.')
          } else diagnostic = 'pagina geladen zonder verwacht bondetail'
        } catch (error) {
          if (error?.terminal) throw error
          diagnostic = 'browserframe uitlezen mislukt'
        }
        await waitForDetailChange(iframe, doc, signal)
      }
      throw new Error('Lidl-bon ' + receiptId + ' kon niet worden geladen (' + diagnostic + ', ' + Math.round((Date.now() - started) / 1000) + ' seconden)')
    } finally {
      iframe.remove()
    }
  }

  async function collectHistory() {
    const all = []
    const seen = new Set()
    let orderedPages = 0
    let previousOldestDay = ''

    for (let pageNumber = 1; pageNumber <= 50; pageNumber += 1) {
      const url = new URL('/mre/purchase-history', location.origin)
      url.searchParams.set('client_id', 'NetherlandsEcommerceClient')
      url.searchParams.set('country_code', 'nl')
      url.searchParams.set('language', 'nl-NL')
      url.searchParams.set('page', String(pageNumber))

      const iframe = document.createElement('iframe')
      iframe.style.cssText = 'position:fixed;left:-10000px;top:0;width:1200px;height:900px;border:0;opacity:0'
      const useCurrentPage = pageNumber === 1 && Number(new URL(location.href).searchParams.get('page') || '1') === 1
      if (!useCurrentPage) document.body.appendChild(iframe)
      post({ type: 'inhuis:lidl-progress', message: 'Lidl-historiepagina ' + pageNumber + ' controleren…' })
      let anchors = []
      let explicitEnd = false
      try {
        if (!useCurrentPage) iframe.src = url.href
        const started = Date.now()
        while (Date.now() - started < 30000) {
          let doc
          try {
            doc = useCurrentPage ? document : iframe.contentDocument
            anchors = doc ? [...doc.querySelectorAll('a[href*="/mre/purchase-detail"]')] : []
            if (anchors.length) break
            // Explicit retailer empty-state, not an unloaded or unauthenticated page.
            const empty = doc?.querySelector('[data-testid="purchase-history-empty"], [data-testid="purchase-history-no-results"], [data-testid="history-empty-state"]')
            const main = doc?.querySelector('main')
            const explicitEmpty = String(empty?.textContent || main?.textContent || '').trim()
            const historyView = doc?.querySelector('[data-testid="purchase-history-page"]') ||
              /(?:digitale\s*)?kassabonnen|aankoopgeschiedenis|purchase\s*history/i.test(
                String(doc?.querySelector('h1,h2')?.textContent || ''))
            const emptyMessage = /(?:geen|no|keine).{0,80}(?:kassabonnen?|bonnen?|receipts?|purchases?|aankopen?|aankoopgeschiedenis)/i.test(explicitEmpty)
            const hasLogin = hasLoginForm(doc)
            if (doc?.readyState === 'complete' && historyView && emptyMessage &&
                (empty || main) && !hasLogin) {
              if (pageNumber === 1) return []
              explicitEnd = true
              break
            }
          } catch {}
          // Reuse the existing load/DOM-change wakeup with its bounded timer
          // fallback. The already visible first page needs no initial delay.
          await waitForDetailChange(iframe, doc)
        }

        if (!anchors.length) {
          if (!explicitEnd) throw new Error('Lidl-historie kon niet volledig worden geladen; er is geen import afgerond.')
          break
        }
        let added = 0
        const pageDays = anchors.map(anchor => historyRowDay(anchor, useCurrentPage ? document : iframe.contentDocument))
        const fullyDated = pageDays.every(Boolean)
        const descending = fullyDated && pageDays.every((day, index) => index === 0 || pageDays[index - 1] >= day)
        const pageConsistent = descending && (!previousOldestDay || previousOldestDay >= pageDays[0])
        orderedPages = pageConsistent ? orderedPages + 1 : 0
        previousOldestDay = pageConsistent ? pageDays[pageDays.length - 1] : ''
        for (const [rowIndex, anchor] of anchors.entries()) {
          const id = receiptIdFromUrl(anchor.href)
          if (!id || seen.has(id)) continue
          seen.add(id)
          added += 1
          const q = (testId) => clean(anchor.querySelector('[data-testid="' + testId + '"]')?.textContent)
          const rowDate = pageDays[rowIndex]
          if (withinWindow(rowDate) !== true) continue
          all.push({
            id,
            href: anchor.href,
            date: rowDate,
            store: q('purchase-history-row-store'),
            amount: q('primary-amount'),
          })
        }
        // Stop only after two consecutive consistently newest-first pages are
        // entirely before the inclusive start date. Unknown/unsorted pages
        // never authorize an early stop.
        if (!added) throw new Error('Lidl leverde een herhaalde historiepagina; import afgebroken zonder checkpoint.')
        if (orderedPages >= 2 && fromDate && pageDays.every(day => day < fromDate)) break
        if (pageNumber === 50) throw new Error('Lidl-historie heeft meer dan 50 pagina’s; import onvolledig, checkpoint niet bijgewerkt.')
      } finally {
        iframe.remove()
      }
    }

    return all
  }

  const checkKnownReceipts = Boolean(nativeRequestId) && DATE_RANGE?.check_known_receipts !== false
  // Never send the private known-receipt map to the retailer page.
  // Only a server-issued empty map permits skipping that round trip.
  const allowLookahead = Boolean(nativeRequestId) && !checkKnownReceipts
  const detailPrefetch = createDetailPrefetch((entry, signal) =>
    loadDetail(entry.href, entry, nativeRequestId ? 60000 : 45000, signal))

  ;(async () => {
    try {
      post({ type: 'inhuis:lidl-progress', message: 'Lidl-bonnen zoeken…' })
      let entries = []

      if (location.pathname.includes('/mre/purchase-detail')) {
        entries = [{ id: receiptIdFromUrl(location.href), href: location.href, date: '', store: '', amount: '' }]
      } else if (location.pathname.includes('/mre/purchase-history')) {
        entries = await collectHistory()
      } else {
        throw new Error('Open eerst Mijn digitale kassabonnen of een Lidl-kassabon.')
      }

      if (!entries.length) {
        post({ type: 'inhuis:lidl-complete', count: 0, mode: 'history',
          last_imported_date: null, from_date: fromDate, to_date: toDate })
        target.focus()
        return
      }

      const isHistory = location.pathname.includes('/mre/purchase-history')
      post({ type: 'inhuis:lidl-progress', stage: 'receipts', processed: 0, total: entries.length, message: entries.length + ' bonnen binnen de ingestelde periode gevonden; details worden verwerkt…' })
      let lastImportedDay = ''
      let imported = 0
      // Never reload a confirmed receipt during this scan. Defer unreadable
      // details, but do not declare the scan complete while any remain.
      let pending = entries.slice()
      let attemptSequence = 0
      for (let attempt = 0; attempt <= (nativeRequestId ? 3 : 0) && pending.length; attempt++) {
        const deferred = []
        for (const [index, entry] of pending.entries()) {
          post({
            type: 'inhuis:lidl-progress', stage: 'receipt-attempt',
            attempt_sequence: ++attemptSequence,
            message: 'Lidl-bon ' + (imported + 1) + ' van ' + entries.length + ' lezen…',
          })
          if (checkKnownReceipts) {
            const knownAck = waitForAck(entry.id, 90000)
            post({ type: 'inhuis:lidl-progress', stage: 'known-receipt-check', receipt_id: entry.id })
            if ((await knownAck).known === true) {
              imported += 1
              if (entry.date > lastImportedDay) lastImportedDay = entry.date
              post({ type: 'inhuis:lidl-progress', processed: imported, total: entries.length,
                message: imported + ' van ' + entries.length + ' bonnen ontvangen (eerder veilig opgeslagen inbegrepen).' })
              continue
            }
          }
          let receipt
          try {
            receipt = await detailPrefetch.take(entry)
          } catch (error) {
            if (!nativeRequestId || error?.terminal) throw error
            deferred.push({ ...entry, diagnostic: String(error.message || 'Bondetail niet beschikbaar') })
            post({ type: 'inhuis:lidl-progress', stage: 'receipt-deferred',
              message: 'Lidl-bon tijdelijk uitgesteld; overige bonnen worden opgehaald.' })
            continue
          }
          const matchesWindow = withinWindow(receipt.dateTime)
          if (isHistory && matchesWindow !== true) {
            if (matchesWindow === null) throw new Error('Datum van Lidl-bon ' + receipt.id + ' ontbreekt; import gestopt om verkeerde periode te voorkomen.')
            continue
          }
          // A receipt delivered near the deadline still needs its own durable ACK.
          // Inhuis checks persisted evidence during the bounded confirmation window.
          // Never retry an uncertain write inside the browser: preserve the period.
          const acknowledgement = waitForAck(receipt.id, 90000)
          post({ type: 'inhuis:lidl-receipt', receipt })
          // Prepare source data only; the next write still follows this ACK.
          if (allowLookahead && pending[index + 1]) detailPrefetch.start(pending[index + 1])
          await acknowledgement
          if (isHistory) {
            const day = normalizeDay(receipt.dateTime)
            if (day > lastImportedDay) lastImportedDay = day
          }
          imported += 1
          post({
            type: 'inhuis:lidl-progress',
            processed: imported, total: entries.length, message: imported + ' van ' + entries.length + ' bonnen ontvangen.',
          })
        }
        pending = deferred
      }
      if (pending.length) {
        throw new Error(pending.length + ' Lidl-bonnen konden niet worden geladen. ' +
          pending[0].diagnostic + '. De periode blijft hervatbaar.')
      }

      post({
        type: 'inhuis:lidl-complete', count: imported,
        mode: isHistory ? 'history' : 'detail',
        last_imported_date: isHistory ? (lastImportedDay || null) : null,
        from_date: fromDate, to_date: toDate,
      })
      target.focus()
    } catch (error) {
      post({ type: 'inhuis:lidl-error', message: String(error && error.message ? error.message : error) })
      target.focus()
    } finally {
      detailPrefetch.cancel()
    }
  })()
}

export function buildLidlWebBookmarklet(inhuisOrigin) {
  const origin = String(inhuisOrigin || '').replace(/\/$/, '')
  if (!/^https?:\/\/(localhost|127\.0\.0\.1|\[[^\]]+\]|[^/]+)(:\d+)?$/i.test(origin)) {
    throw new Error('Ongeldige Inhuis-origin voor Lidl-import')
  }
  return (
    'javascript:(()=>{' +
    'const O=' + JSON.stringify(origin) + ';' +
    'const V=' + String(LIDL_BOOKMARKLET_VERSION) + ';' +
    'const W=window.opener;' +
    'if(!W){alert("Open Mijn Lidl-kassabonnen eerst vanuit Inhuis > Winkelkoppelingen. Laat dat Inhuis-tabblad open en gebruik daarna deze favoriet.");return;}' +
    'let done=false;' +
    'window.addEventListener("message",e=>{' +
    'if(done||e.origin!==O||e.source!==W||!e.data||e.data.type!=="inhuis:lidl-script")return;' +
    'done=true;' +
    'try{new Function(e.data.script)();}catch(err){alert("Lidl-import kon niet starten: "+String(err&&err.message||err));}' +
    '},{once:false});' +
    'W.postMessage({type:"inhuis:lidl-handshake",bookmarklet_version:V},O);' +
    'setTimeout(()=>{if(!done)alert("De bestaande Inhuis-sessie reageert niet. Open Lidl opnieuw via Inhuis > Winkelkoppelingen.");},4000);' +
    '})()'
  )
}

export function buildLidlWebPageScript(inhuisOrigin, dateWindow = {}, nativeRequestId = '') {
  if (nativeRequestId && !/^[0-9a-f-]{36}$/i.test(nativeRequestId)) {
    throw new Error('Ongeldige native Lidl-importpoging')
  }
  const origin = String(inhuisOrigin || '').replace(/\/$/, '')
  return (nativeRequestId ? '/* INHUIS_LIDL_NATIVE_V2 */' : '') +
    '(' + lidlWebPageRunner.toString() + ')(' + JSON.stringify(origin) + ',' + JSON.stringify({
    from_date: String(dateWindow.from_date || ''),
    to_date: String(dateWindow.to_date || ''),
    ...(nativeRequestId ? {
      native_request_id: nativeRequestId,
      ...(dateWindow.known_receipts && typeof dateWindow.known_receipts === 'object' &&
          !Array.isArray(dateWindow.known_receipts) && Object.keys(dateWindow.known_receipts).length === 0
        ? { check_known_receipts: false } : {}),
    } : {}),
  }) + ',' + createLidlDetailPrefetch.toString() + ')'
}
