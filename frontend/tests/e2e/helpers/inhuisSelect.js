// Exercise the visible shared dropdown, not a hidden native control.
export async function openInhuisSelect(trigger) {
  if (await trigger.getAttribute('aria-expanded') !== 'true') await trigger.click()
  const id = await trigger.getAttribute('aria-controls')
  if (!id) throw new Error('Inhuis dropdown has no associated listbox')
  const listbox = trigger.page().locator('[id=' + JSON.stringify(id) + ']')
  await listbox.waitFor({ state: 'visible' })
  return listbox
}

export async function chooseInhuisOption(trigger, selection) {
  const listbox = await openInhuisSelect(trigger)
  const option = typeof selection === 'object' && selection.label !== undefined
    ? listbox.getByRole('option', { name: selection.label, exact: true })
    : listbox.locator('[data-select-option-value=' + JSON.stringify(String(selection?.value ?? selection)) + ']')
  await option.click()
}
