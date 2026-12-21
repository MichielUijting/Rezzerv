// The existing self-service deletion endpoint is the only authority for
// the account and for the impact preview. An HTTP 200 without its required
// application-level confirmation is not proof of deletion.
export function requireAccountDeletionPreview(preview) {
  const validCount = (value) => Number.isSafeInteger(value) && value >= 0
  if (preview?.account_will_be_deleted !== true
      || !validCount(preview.households_to_keep)
      || !validCount(preview.households_to_delete)) {
    throw new Error('De gevolgen van accountverwijdering konden niet worden bevestigd. Probeer opnieuw.')
  }
  return preview
}

export function requireAccountDeletionConfirmation(payload) {
  if (payload?.deleted !== true) {
    throw new Error('De server heeft de accountverwijdering niet bevestigd. Controleer je accountstatus voordat je opnieuw probeert.')
  }
}
