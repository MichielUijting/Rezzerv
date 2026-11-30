import { mkdir, copyFile, readFile, writeFile } from 'node:fs/promises'
import { validatedTestServer } from './server-target.mjs'
const config = JSON.parse(await readFile('capacitor.config.json', 'utf8'))
if (config.server?.cleartext !== false || config.server?.errorPath !== 'offline.html') {
  throw Error('Offline error page and secure transport are required')
}
let retry = '<p>Een testserver is nog niet geconfigureerd. Dit is een technische proef.</p>'
if (config.server.url) {
  const url = new URL(config.server.url)
  const origin = validatedTestServer(config.server.url, url.hostname, {
    allowCiLoopback: process.env.GITHUB_ACTIONS === 'true' &&
      process.env.RUNNER_OS === 'macOS' &&
      process.env.INHUIS_IOS_CI_LOOPBACK === 'true',
  })
  const escaped = origin.replace(/&/g, '&amp;').replace(/"/g, '&quot;')
  retry = '<a href="' + escaped + '">Opnieuw proberen</a>'
}
const template = await readFile('offline-template.html', 'utf8')
const marker = '__INHUIS_TEST_SERVER_RETRY__'
if (template.split(marker).length !== 2) throw Error('Untrusted fallback template')
await mkdir('dist', { recursive: true })
await Promise.all(['index.html','probe.mjs','app.mjs','style.css'].map(file =>
  copyFile(file, 'dist/' + file)))
await writeFile('dist/offline.html', template.replace(marker,retry))
