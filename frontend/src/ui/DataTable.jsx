import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import Table from './Table'
import Pagination from './Pagination.jsx'
import { buildTableWidth, ResizableHeaderCell, useResizableColumnWidths } from './resizableTable.jsx'
import { nextSortState, sortItems } from './sorting'
import { useMobileAppViewport } from '../app/mobileViewport.js'
import TableColumnFilter from './TableColumnFilter.jsx'
import { isExactTableFilter, matchesTableFilter, normalizeTableFilterText } from './dataTableFilter.js'

function normalizeText(value) {
  return String(value ?? '').trim().toLowerCase()
}

function defaultGetValue(row, column) {
  if (!row || !column?.key) return ''
  return row[column.key]
}

function getColumnFilterValue(row, column) {
  return typeof column.getFilterValue === 'function'
    ? column.getFilterValue(row)
    : typeof column.getValue === 'function'
      ? column.getValue(row)
      : defaultGetValue(row, column)
}

function getColumnOptionValue(row, column) {
  return typeof column.getFilterOptionValue === 'function'
    ? column.getFilterOptionValue(row)
    : getColumnFilterValue(row, column)
}

function buildDefaultWidths(columns) {
  return Object.fromEntries(columns.map((column) => [column.key, Number(column.width || 120)]))
}

function buildSortDefaults(columns, fallbackSort = null) {
  const defaults = {}
  columns.forEach((column) => {
    if (!column?.sortable) return
    defaults[column.key] = column.defaultDirection || (column.align === 'right' ? 'desc' : 'asc')
  })
  if (fallbackSort?.key && !defaults[fallbackSort.key]) defaults[fallbackSort.key] = fallbackSort.direction || 'asc'
  return defaults
}

function isSelectionHeaderColumn(column) {
  return Boolean(
    column
    && column.key === 'select'
    && !column.filterable
    && typeof column.renderFilter === 'function'
  )
}

export default function DataTable({
  columns = [],
  data = [],
  getRowKey = (row, index) => row?.id ?? row?.key ?? index,
  renderRow = null,
  defaultSort = null,
  emptyMessage = 'Geen gegevens gevonden.',
  wrapperClassName = '',
  tableClassName = '',
  dataTestId = undefined,
  stickyHeader = true,
  stickyFilters = true,
  filterState = null,
  onFilterChange = null,
  sortState = null,
  onSortChange = null,
  tableStyle = {},
  renderBodyAppend = null,
  renderFooter = null,
  pagination = true,
  pageSize = 10,
  paginationActions = null,
  onPageRowsChange = null,
  onFilteredRowsChange = null,
  pageState = null,
  onPageChange = null,
  pageReady = true,
  serverSide = false,
  filterValues = null,
}) {
  const isMobileViewport = useMobileAppViewport()
  const effectivePagination = Boolean(pagination || isMobileViewport)
  const visibleColumns = useMemo(() => columns.filter((column) => column && column.hidden !== true), [columns])
  const defaultWidths = useMemo(() => buildDefaultWidths(visibleColumns), [visibleColumns])
  const { widths, startResize, setColumnWidth } = useResizableColumnWidths(defaultWidths)
  const headerRowRef = useRef(null)
  const [stickyHeaderOffset, setStickyHeaderOffset] = useState(42)

  useLayoutEffect(() => {
    const headerRow = headerRowRef.current
    if (!headerRow) return
    const measure = () => {
      const offsetHeight = Number(headerRow.offsetHeight || 0)
      const rectHeight = Number(headerRow.getBoundingClientRect?.().height || 0)
      const height = Math.ceil(offsetHeight > 0 ? offsetHeight : rectHeight)
      if (height > 0) setStickyHeaderOffset(height)
    }
    measure()
    const animationFrame = window.requestAnimationFrame(measure)
    const resizeObserver = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null
    resizeObserver?.observe(headerRow)
    window.addEventListener('resize', measure)
    return () => {
      window.cancelAnimationFrame(animationFrame)
      resizeObserver?.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [visibleColumns, widths])

  const [internalFilters, setInternalFilters] = useState({})
  const [internalSort, setInternalSort] = useState(defaultSort || { key: '', direction: 'asc' })
  const [page, setPage] = useState(1)
  const activePage = pageState == null ? page : pageState
  const effectivePage = Math.max(1, Number(activePage) || 1)
  const changePage = (target) => {
    if (typeof onPageChange === 'function') onPageChange(target)
    else setPage(target)
  }
  const activeFilters = filterState || internalFilters
  const activeSort = sortState || internalSort
  const hasFilters = visibleColumns.some((column) => (
    !isSelectionHeaderColumn(column)
    && (column.filterable || typeof column.renderFilter === 'function')
  ))

  function handleFilterChange(key, value) {
    if (typeof onFilterChange === 'function') return onFilterChange(key, value)
    setInternalFilters((current) => ({ ...current, [key]: value }))
  }

  function handleSort(columnKey) {
    const sortDefaults = buildSortDefaults(visibleColumns, defaultSort)
    const next = nextSortState(activeSort, columnKey, sortDefaults)
    if (typeof onSortChange === 'function') return onSortChange(next)
    setInternalSort(next)
  }

  const filteredData = useMemo(() => serverSide ? data : data.filter((row) => visibleColumns.every((column) => {
    if (!column.filterable) return true
    const activeFilterValue = activeFilters[column.key]
    const filterValue = normalizeTableFilterText(activeFilterValue)
    if (!filterValue) return true
    // Reserved exact-match terms are handled centrally, also for columns
    // providing their own normal text predicate.
    if (!isExactTableFilter(activeFilterValue) && filterValue !== '=leeg' && filterValue !== '=nietleeg'
      && typeof column.filterPredicate === 'function') {
      return Boolean(column.filterPredicate(row, activeFilterValue))
    }
    const rawValue = isExactTableFilter(activeFilterValue)
      ? getColumnOptionValue(row, column)
      : getColumnFilterValue(row, column)
    return matchesTableFilter(rawValue, activeFilterValue)
  })), [data, visibleColumns, activeFilters, serverSide])

  const sortedData = useMemo(() => {
    if (serverSide) return [...filteredData]
    const sortGetters = Object.fromEntries(visibleColumns.map((column) => [column.key, (row) => {
      if (typeof column.getSortValue === 'function') return column.getSortValue(row)
      if (typeof column.getValue === 'function') return column.getValue(row)
      return defaultGetValue(row, column)
    }]))
    return sortItems(filteredData, activeSort, sortGetters)
  }, [filteredData, visibleColumns, activeSort, serverSide])

  const normalizedPageSize = Math.max(Number(pageSize) || 10, 1)
  const pageCount = effectivePagination ? Math.max(Math.ceil(sortedData.length / normalizedPageSize), 1) : 1

  useEffect(() => { if (pageState == null) setPage(1) }, [activeFilters, activeSort, normalizedPageSize, effectivePagination, pageState])
  useEffect(() => { if (pageReady && effectivePage > pageCount) changePage(pageCount) }, [pageReady, effectivePage, pageCount])

  const displayData = useMemo(() => {
    if (!effectivePagination) return sortedData
    const start = (Math.min(effectivePage, pageCount) - 1) * normalizedPageSize
    return sortedData.slice(start, start + normalizedPageSize)
  }, [effectivePagination, sortedData, effectivePage, pageCount, normalizedPageSize])

  useEffect(() => {
    if (typeof onPageRowsChange === 'function') onPageRowsChange(displayData)
  }, [displayData, onPageRowsChange])
  useEffect(() => {
    if (typeof onFilteredRowsChange === 'function') onFilteredRowsChange(sortedData)
  }, [sortedData, onFilteredRowsChange])

  const wrapperClasses = ['rz-data-table-wrapper', wrapperClassName].filter(Boolean).join(' ')
  const tableClasses = [
    'rz-data-table',
    stickyHeader ? 'rz-data-table--sticky-header' : '',
    stickyFilters && hasFilters ? 'rz-data-table--sticky-filters' : '',
    tableClassName,
  ].filter(Boolean).join(' ')
  const mergedTableStyle = {
    tableLayout: 'fixed',
    width: buildTableWidth(widths),
    minWidth: buildTableWidth(widths),
    '--rz-sticky-header-offset': `${stickyHeaderOffset}px`,
    ...tableStyle,
  }

  return (
    <div className="rz-data-table-shell">
      <Table
        wrapperClassName={wrapperClasses}
        tableClassName={tableClasses}
        tableStyle={mergedTableStyle}
        dataTestId={dataTestId}
        resizableColumns
        onColumnResize={(columnIndex, width) => {
          const columnKey = visibleColumns[columnIndex]?.key
          if (columnKey) setColumnWidth(columnKey, width)
        }}
      >
        <colgroup>
          {visibleColumns.map((column) => <col key={column.key} style={{ width: `${widths[column.key] || column.width || 120}px` }} />)}
        </colgroup>
        <thead>
          <tr className="rz-table-header" ref={headerRowRef}>
            {visibleColumns.map((column) => (
              <ResizableHeaderCell
                key={column.key}
                columnKey={column.key}
                widths={widths}
                onStartResize={startResize}
                className={column.align === 'right' ? 'rz-num' : column.className || ''}
                sortable={Boolean(column.sortable)}
                isSorted={activeSort?.key === column.key}
                sortDirection={activeSort?.direction || column.defaultDirection || 'asc'}
                onSort={column.sortable ? handleSort : null}
                style={column.headerStyle || {}}
              >
                {isSelectionHeaderColumn(column) ? (
                  column.renderFilter({
                    value: activeFilters[column.key] || '',
                    onChange: (value) => handleFilterChange(column.key, value),
                    column,
                    placement: 'header',
                  })
                ) : (
                  column.header ?? column.label ?? column.key
                )}
              </ResizableHeaderCell>
            ))}
          </tr>
          {stickyFilters && hasFilters ? (
            <tr className="rz-table-filters">
              {visibleColumns.map((column) => (
                <th key={column.key} className={column.align === 'right' ? 'rz-num' : column.className || ''}>
                  {isSelectionHeaderColumn(column) ? null : typeof column.renderFilter === 'function' ? (
                    column.renderFilter({
                      value: activeFilters[column.key] || '',
                      onChange: (value) => handleFilterChange(column.key, value),
                      column,
                      placement: 'filter',
                    })
                  ) : column.filterable ? (
                    <TableColumnFilter
                      rows={serverSide ? null : data}
                      optionValues={serverSide ? filterValues?.[column.key] ?? null : undefined}
                      getValue={(row) => getColumnOptionValue(row, column)}
                      value={activeFilters[column.key] || ''}
                      onChange={(value) => handleFilterChange(column.key, value)}
                      placeholder={column.filterPlaceholder || 'Filter'}
                      ariaLabel={column.filterLabel || `Filter op ${column.label || column.header || column.key}`}
                    />
                  ) : null}
                </th>
              ))}
            </tr>
          ) : null}
        </thead>
        <tbody>
          {sortedData.length === 0 ? (
            <tr><td colSpan={visibleColumns.length}>{emptyMessage}</td></tr>
          ) : renderRow ? (
            displayData.map((row, index) => renderRow(row, index))
          ) : (
            displayData.map((row, index) => (
              <tr key={getRowKey(row, index)}>
                {visibleColumns.map((column) => (
                  <td key={column.key} className={column.align === 'right' ? 'rz-num' : column.cellClassName || ''}>
                    {typeof column.renderCell === 'function' ? column.renderCell(row, index) : String(defaultGetValue(row, column) ?? '')}
                  </td>
                ))}
              </tr>
            ))
          )}
          {typeof renderBodyAppend === 'function' ? renderBodyAppend({ columns: visibleColumns, data: displayData }) : null}
        </tbody>
        {typeof renderFooter === 'function' ? renderFooter({ columns: visibleColumns, data: displayData }) : null}
      </Table>
      {(pageCount > 1 || paginationActions) ? (
        <div className="rz-data-table-controls">
          <span aria-hidden="true" />
          {pageCount > 1 ? <Pagination page={Math.min(effectivePage, pageCount)} pageCount={pageCount} onPageChange={changePage} /> : null}
          <div className="rz-data-table-actions">
            {paginationActions}
          </div>
        </div>
      ) : null}
    </div>
  )
}
