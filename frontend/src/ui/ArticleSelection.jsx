import { useState } from 'react'

export function useArticleSelection() {
  const [selectedIds, setSelectedIds] = useState([])
  const allSelected = (rows) => rows.length > 0 && rows.every(row => selectedIds.includes(row.id))
  const toggleRows = (rows, checked) => {
    const ids = new Set(rows.map(row => row.id))
    setSelectedIds(current => checked ? [...new Set([...current, ...ids])] : current.filter(id => !ids.has(id)))
  }
  return { selectedIds, allSelected, toggleRows, clear: () => setSelectedIds([]) }
}

export function ArticleSelectionToolbar({ pageRows, allRows, selection, disabled = false, pageLabel = 'Deze pagina', allLabel = 'Alle artikelen' }) {
  return <div className="rz-article-selection-toolbar">
    <label><input type="checkbox" checked={selection.allSelected(pageRows)} disabled={disabled || !pageRows.length} onChange={event => selection.toggleRows(pageRows, event.target.checked)} />{pageLabel}</label>
    <label><input type="checkbox" checked={selection.allSelected(allRows)} disabled={disabled || !allRows.length} onChange={event => selection.toggleRows(allRows, event.target.checked)} />{allLabel}</label>
  </div>
}
