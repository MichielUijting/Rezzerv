/** Matchen resumes the existing Superuser job after viewport remounts. */
export function matchingEntryAction(job, forceNewCheck = false) {
  if (forceNewCheck) return 'start'
  if (job?.ok === false && job?.state === 'not_started') return 'start'
  if (job?.ok === true && ['running', 'completed', 'error'].includes(job.state)) return 'resume'
  return 'invalid'
}


// MobileAppChrome can remount at a viewport breakpoint. Delay cleanup one
// task so a replacement workspace can cancel it. A committed write is never
// lost: the worker also has its existing periodic server-side recovery.
let pending = false
let active = 0
let timer = null
let send = null

function flushMatchingExit() {
  if (timer !== null) clearTimeout(timer)
  timer = null
  if (!pending || !send) return
  pending = false
  // Invoke fetch immediately for pagehide/keepalive. Periodic recovery
  // still covers a lost browser connection; no product state is stored.
  try { void Promise.resolve(send()).catch(() => {}) } catch {}
}

export function enterMatchingWorkspace(finish) {
  send = finish
  active += 1
  if (timer !== null) clearTimeout(timer)
  timer = null
  return () => {
    active = Math.max(0, active - 1)
    if (!active && pending) timer = setTimeout(flushMatchingExit, 0)
  }
}

export function matchingWorkspaceHasChanges() {
  return pending
}

export function noteMatchingWorkspaceChange() {
  pending = true
  if (!active && timer === null) timer = setTimeout(flushMatchingExit, 0)
}

export function finishMatchingWorkspaceOnPageHide() {
  flushMatchingExit()
}
