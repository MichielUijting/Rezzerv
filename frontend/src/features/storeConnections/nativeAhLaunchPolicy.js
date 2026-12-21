// Shared technical URL admission policy for the current Android pilot.
// Both the renderer and native shell must invoke it; it does not authorize
// an account, household, retailer session or completed import.
// Android opens AH only via the separate trusted Tailscale HTTPS listener
// on port 8443. Inhuis API traffic and callback remain on HTTPS.
export function validNativeAhLaunchUrl(value, inhuisOrigin) {
  try {
    const app = new URL(inhuisOrigin)
    const login = new URL(value)
    return app.protocol === 'https:' && app.port === '' &&
      app.hostname.endsWith('.ts.net') && app.hostname.split('.').length >= 3 &&
      login.protocol === 'https:' && login.hostname === app.hostname &&
      login.port === '8443' && !login.username && !login.password &&
      !login.search && !login.hash &&
      /^\/ah-oauth\/launch\/[A-Za-z0-9_-]{20,100}$/.test(login.pathname)
  } catch { return false }
}
