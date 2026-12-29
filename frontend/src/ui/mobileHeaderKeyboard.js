// A tap on non-interactive mobile chrome dismisses the active software keyboard.
// Do not intercept controls or change the value of the field being edited.
const headerControls = 'button,a,input,textarea,select,label,[role="button"],[role="link"],[contenteditable]'
const textInputs = 'input:not([type]),input[type="text"],input[type="search"],input[type="email"],input[type="password"],input[type="tel"],input[type="url"],input[type="number"],textarea'

export function dismissHeaderTextInput(event) {
  if (!event.target?.closest || event.target.closest(headerControls)) return
  const active = event.currentTarget.ownerDocument.activeElement
  if (active && (active.isContentEditable || active.matches(textInputs))) active.blur()
}
