// Change only a temporary test checkout; the tracked app defaults to the offline fixture.
import { readFile, writeFile } from 'node:fs/promises'
import { validatedTestServer } from './server-target.mjs'
const env = process.env
if (env.INHUIS_IOS_ENV !== 'test') throw Error('Explicit test environment required')
const origin = validatedTestServer(env.INHUIS_IOS_TEST_SERVER_URL, env.INHUIS_IOS_TEST_SERVER_HOST, {
  allowCiLoopback: env.GITHUB_ACTIONS === 'true' && env.RUNNER_OS === 'macOS' &&
    env.INHUIS_IOS_CI_LOOPBACK === 'true',
})
const filename = new URL('./capacitor.config.json', import.meta.url)
const config = JSON.parse(await readFile(filename, 'utf8'))
if (config.appId !== 'nl.inhuis.iosprobe' || config.server?.cleartext !== false)
  throw Error('Unexpected iOS app identity or transport policy')
if (config.server.errorPath !== 'offline.html') throw Error('Missing offline fallback route')
config.server = { cleartext: false, errorPath: 'offline.html', url: origin }
await writeFile(filename, JSON.stringify(config, null, 2) + '\n')
console.log('INHUIS_IOS_EXPLICIT_HTTPS_TEST_TARGET_CONFIGURED')
