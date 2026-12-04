// The server supplies a configured origin. Never infer it from the browser.
export function normalizeInvitationOrigin(value) {
  if (typeof value !== 'string' || !value.trim() || /[\s\\]/.test(value.trim())) return ''
  try {
    const url = new URL(value.trim())
    const host = url.hostname.toLowerCase().replace(/\.$/, '')
    if (url.protocol !== 'https:' || url.username || url.password ||
        url.pathname !== '/' || url.search || url.hash || /[?#]/.test(value) ||
        host === 'localhost' || host.startsWith('localhost.') || host.endsWith('.localhost') ||
        host.startsWith('127.') || host.startsWith('0.') || host.startsWith('169.254.') ||
        host === '[::]' || host === '[::1]' || host.startsWith('[::ffff:7f') ||
        host.startsWith('[::ffff:0:') || /^\[fe[89ab]/.test(host)) return ''
    return url.origin
  } catch {
    return ''
  }
}

export function invitationLinkFromToken(token, origin) {
  const validated = normalizeInvitationOrigin(origin)
  return token && validated ? validated + '/uitnodiging/' + encodeURIComponent(token) : ''
}

export function invitationNetworkHint(origin) {
  const validated = normalizeInvitationOrigin(origin)
  if (!validated) return ''
  const url = new URL(validated)
  const host = url.hostname.toLowerCase().replace(/\.$/, '')
  if (/^100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./.test(host) || host.endsWith('.ts.net')) {
    return 'De ontvanger moet via Tailscale toegang hebben tot deze Inhuis-server.'
  }
  if (/^192\.168\.|^10\.|^172\.(?:1[6-9]|2\d|3[01])\./.test(host)) {
    return 'De ontvanger moet toegang hebben tot het netwerk van deze Inhuis-server.'
  }
  return 'De ontvanger moet de Inhuis-server via dit adres kunnen bereiken.'
}

 
// Rich HTML links are useful for Signal/WhatsApp sharing, with plain-text
// clipboard fallback when the native rich clipboard API is unavailable.
export async function copyInvitationUrl(url) {
  if (typeof ClipboardItem !== 'undefined' && navigator.clipboard?.write) {
    try {
      const escaped = url.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;')
      await navigator.clipboard.write([new ClipboardItem({
        'text/plain': new Blob([url], { type: 'text/plain' }),
        'text/html': new Blob(['<a href="' + escaped + '">' + escaped + '</a>'], { type: 'text/html' }),
      })])
      return
    } catch {
      // Preserve the plain URL fallback when rich clipboard is unavailable.
    }
  }
  await navigator.clipboard.writeText(url)
}
