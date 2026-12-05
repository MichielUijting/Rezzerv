export const MAX_TRANSIENT_FEEDBACK_MS = 4000

export function requiresFeedbackAcknowledgement(feedback) {
  return Boolean(feedback && ['warning', 'error'].includes(feedback.variant)
    && !feedback.onPrimaryAction && !feedback.onSecondaryAction
    && !(Array.isArray(feedback.inputFields) && feedback.inputFields.length))
}

export function feedbackDismissMode(feedback) {
  // A passive warning must be acknowledged. An interactive warning keeps its
  // explicit cancel/approval contract, including an allowed outside cancel.
  if (feedback.variant === 'error' || requiresFeedbackAcknowledgement(feedback)) return 'ok-only'
  return feedback.dismissMode || (feedback.variant === 'progress' ? 'blocked' : 'outside-or-ok')
}

export function selectNextFeedback(current, incoming) {
  // A passive warning/error cannot disappear due to automatic progress or success.
  // Distinct subsequent warnings/errors are queued until explicit acknowledgement.
  if (!requiresFeedbackAcknowledgement(current)) return incoming
  if (!requiresFeedbackAcknowledgement(incoming)) return current
  const queue = current.pendingAcknowledgements || []
  if ([current, ...queue].some(item => item.signature === incoming.signature
    && item.message === incoming.message && item.detail === incoming.detail
    && item.technicalDetail === incoming.technicalDetail)) return current
  return { ...current, pendingAcknowledgements: [...queue, incoming] }
}

export function acknowledgeFeedback(current) {
  const [next, ...remaining] = current?.pendingAcknowledgements || []
  return next ? { ...next, pendingAcknowledgements: remaining } : null
}

export function isTransientFeedback(feedback) {
  if (!feedback) return false
  if (['error', 'warning', 'progress'].includes(feedback.variant) || feedback.dismissMode === 'blocked' || feedback.dismissMode === 'ok-only') return false
  if (feedback.onPrimaryAction || feedback.onSecondaryAction) return false
  if (Array.isArray(feedback.inputFields) && feedback.inputFields.length > 0) return false
  if (feedback.showTechnicalToggle) return false
  return true
}

export function transientFeedbackDuration(feedback) {
  if (!isTransientFeedback(feedback)) return 0
  return MAX_TRANSIENT_FEEDBACK_MS
}
