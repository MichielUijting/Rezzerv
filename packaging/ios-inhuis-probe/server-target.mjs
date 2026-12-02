// Explicit build-time destination only; ATS and system certificate validation stay enabled.
export function validatedTestServer(input, expectedHost, {allowCiLoopback = false} = {}) {
  if (!input || !expectedHost) throw Error('Explicit test server URL and expected hostname required')
  let url
  try { url = new URL(input) } catch { throw Error('Invalid test server URL') }
  if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash ||
      url.pathname !== '/' || url.hostname !== String(expectedHost).toLowerCase()) {
    throw Error('Expected exact HTTPS origin without credentials, path, query or fragment')
  }
  if (['localhost','127.0.0.1','[::1]'].includes(url.hostname) && !allowCiLoopback) {
    throw Error('Loopback only permitted on disposable macOS CI simulator')
  }
  if (!url.hostname || url.hostname.includes('..')) throw Error('Invalid server hostname')
  return url.origin
}
