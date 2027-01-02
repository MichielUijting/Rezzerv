import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'

const selectSource = readFileSync(new URL('../src/ui/Select.jsx', import.meta.url), 'utf8')
const selectCss = readFileSync(new URL('../src/ui/components/select.css', import.meta.url), 'utf8')
const voorraadSource = readFileSync(new URL('../src/pages/MobileVoorraad.jsx', import.meta.url), 'utf8')
const almostOutSource = readFileSync(new URL('../src/features/almostOut/MobileAlmostOut.jsx', import.meta.url), 'utf8')

assert.match(selectSource, /role="listbox"/)
assert.match(selectSource, /role="option"/)
assert.match(selectSource, /aria-haspopup="listbox"/)
assert.match(selectSource, /import \{ createPortal \} from 'react-dom'/)
assert.match(selectSource, /createPortal\(/)
assert.match(selectSource, /document\.body/)
assert.match(selectSource, /getBoundingClientRect\(\)/)
assert.match(selectSource, /window\.addEventListener\('scroll', updatePosition, true\)/)
assert.match(selectSource, /onKeyDown=\{handleKeyDown\}/)
assert.match(selectSource, /MOBILE_SELECT_MEDIA_QUERY = '\(max-width: 720px\)'/)
assert.match(selectSource, /SELECT_MAX_VISIBLE_OPTIONS = 5/)
assert.match(selectSource, /SELECT_OPTIONS_MAX_HEIGHT = SELECT_MAX_VISIBLE_OPTIONS \* SELECT_OPTION_HEIGHT/)
assert.match(selectSource, /placeholder="Zoeken…"/)
assert.match(selectSource, /type="search"/)
assert.match(selectSource, /aria-label=\{ariaLabel \? `Zoek in \$\{ariaLabel\}` : 'Zoek in dropdown'\}/)
assert.match(selectSource, /visibleOptions\.filter|normalizedOptions\.filter/)
assert.match(selectSource, /data-select-option-index=\{index\}/)
assert.match(selectSource, /const optionTop = activeOption\.offsetTop/)
assert.match(selectSource, /const viewportTop = listbox\.scrollTop/)
assert.match(selectSource, /listbox\.scrollTop = optionTop/)
assert.match(selectSource, /listbox\.scrollTop = optionBottom - listbox\.clientHeight/)
assert.doesNotMatch(selectSource, /scrollIntoView\(/)
assert.match(selectCss, /\.rz-select-trigger[\s\S]*font-size: var\(--font-size-ui-body\) !important;/)
assert.match(selectCss, /\.rz-select-listbox[\s\S]*font-size: var\(--font-size-ui-body\) !important;/)
assert.match(selectCss, /\.rz-select-popover[\s\S]*position: fixed;/)
assert.match(selectCss, /\.rz-select-popover[\s\S]*z-index: 9000;/)
assert.match(selectCss, /@media \(max-width: 720px\)[\s\S]*\.rz-select-search\s*\{[\s\S]*display:\s*block;/)
assert.match(selectCss, /\.rz-select-listbox[\s\S]*max-height:\s*220px;/)
assert.match(selectCss, /\.rz-select-listbox[\s\S]*overflow-y:\s*auto;/)
assert.match(selectCss, /\.rz-select-listbox[\s\S]*overscroll-behavior:\s*contain;/)
assert.match(selectCss, /\.rz-select-listbox[\s\S]*scrollbar-gutter:\s*stable;/)
assert.match(selectCss, /\.rz-select-option[\s\S]*font-size: var\(--font-size-ui-body\) !important;/)

for (const source of [voorraadSource, almostOutSource]) {
  assert.match(source, /import Select from/)
  assert.doesNotMatch(source, /<select\b/)
}

assert.match(voorraadSource, /ariaLabelledby="mobile-inventory-sort-label"/)
assert.match(almostOutSource, /ariaLabelledby="mobile-almost-out-sort-label"/)

assert.match(selectCss, /:is\(\.rz-select-popover,[^)]*\) \{[^}]*box-shadow: none !important;/)
assert.match(selectCss, /:is\(\.rz-select-option,[^)]*\) \{[^}]*border-bottom: 1px solid var\(--color-table-grid\) !important;[^}]*border-radius: 0 !important;[^}]*box-shadow: none !important;/)
const selectFieldSource = readFileSync(new URL('../src/ui/SelectField.jsx', import.meta.url), 'utf8')
assert.match(selectFieldSource, /import Select from '\.\/Select\.jsx'/)
// Guard all screen code against restoring browser-native option popups.
const sourceDir = new URL('../src/', import.meta.url)
for (const file of readdirSync(sourceDir, { recursive: true }).filter((name) => /\.[jt]sx$/.test(name))) {
  assert.doesNotMatch(readFileSync(new URL(file, sourceDir), 'utf8'), /<select\b/, file)
}
console.log('INHUIS_SELECT_CONTRACT_GREEN')
