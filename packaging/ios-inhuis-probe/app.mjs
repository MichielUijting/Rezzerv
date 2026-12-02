import { nextScreen, platformEvidence } from './probe.mjs'
let screen = 'start'
const platform = platformEvidence(window.Capacitor)
document.getElementById('platform').textContent = platform === 'ios-native'
  ? 'Native iOS-omgeving gedetecteerd.' : 'Browserweergave: geen native iOS-bewijs.'
function render() {
  for (const panel of document.querySelectorAll('[data-screen]')) {
    panel.hidden = panel.dataset.screen !== screen
  }
  document.querySelector('[data-screen="' + screen + '"] h2').focus()
}
for (const button of document.querySelectorAll('button[data-action]')) {
  button.addEventListener('click', () => {
    screen = nextScreen(screen, button.dataset.action)
    render()
  })
}
render()
