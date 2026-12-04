// CI-only observer, loaded before the real app and also during XCTest mode.
// Never inspect bodies, cookies, field values, identifiers or raw error text.
(() => {
  const original = window.fetch
  let seq = 0
  let count = 0
  const send = (scope, phase, request = 0, status = 0, elapsed = 0) => {
    if (++count > 1000) return
    const elapsed_ms = Math.min(3600000, Math.max(0, Math.round(elapsed)))
    try {
      original.call(window, '/__ios_probe/article-trace', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({scope, phase, request, status, elapsed_ms}),
        keepalive: true
      }).catch(() => {})
    } catch {}
  }
  function scopeOf(input, init) {
    try {
      const url = new URL(input instanceof Request ? input.url : input, location.href)
      const method = String(init?.method || (input instanceof Request ? input.method : 'GET')).toUpperCase()
      if (url.origin !== location.origin || method !== 'GET') return null
      if (/^\/api\/household-articles\/[^/]+$/.test(url.pathname) ||
          /^\/api\/inventory\/[^/]+\/article-detail$/.test(url.pathname)) return 'article'
      if (url.pathname === '/api/dev/inventory-preview') return 'inventory'
      if (url.pathname === '/api/onboarding') return 'onboarding'
    } catch {}
    return null
  }
  window.fetch = function(input, init) {
    const scope = scopeOf(input, init)
    if (!scope) return original.apply(this, arguments)
    const request = ++seq
    const started = performance.now()
    const emit = (phase, status = 0) => send(scope, phase, request, status, performance.now() - started)
    emit('fetch_start')
    return original.apply(this, arguments).then(response => {
      emit('fetch_response', response.status)
      const json = response.json.bind(response)
      response.json = (...args) => {
        emit('json_start', response.status)
        return json(...args).then(value => {
          emit('json_done', response.status)
          return value
        }, error => {
          emit('json_error', response.status)
          throw error
        })
      }
      return response
    }, error => {
      emit('fetch_error')
      throw error
    })
  }
  let previous = ''
  let entered = performance.now()
  function observe() {
    const page = document.querySelector('[data-testid="mobile-article-detail-page"]')
    if (!page) { previous = ''; return }
    if (!previous) entered = performance.now()
    const quantity = page.querySelector('[data-testid="mobile-article-stock-value"]')
    const phase = page.querySelector('.rz-mobile-article-state--error') ? 'ui_error' :
      page.querySelector('.rz-mobile-article-state') ? 'ui_loading' :
      quantity ? (quantity.matches('input:not(:disabled)') ? 'ui_quantity_editable' : 'ui_quantity_readonly') :
      'ui_ready'
    if (phase !== previous) {
      previous = phase
      send('ui', phase, 0, 0, performance.now() - entered)
    }
  }
  new MutationObserver(observe).observe(document.documentElement, {
    subtree: true, childList: true, attributes: true,
    attributeFilter: ['disabled', 'class', 'data-testid']
  })
  observe()
})()
