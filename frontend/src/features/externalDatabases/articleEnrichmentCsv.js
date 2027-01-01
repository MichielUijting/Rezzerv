import { displayEd2Gtin } from './ed2BarcodeIdentity.js'

export const ARTICLE_ENRICHMENT_FORMAT = 'inhuis-artikelverrijking-v1'

const legacyColumns = [
  ['Artikel', (r) => r.receipt_line_text],
  ['Winkelketen', (r) => r.retailer],
  ['Bonartikelnummer', (r) => r.receipt_article_number],
  ['Art./Barcode', (r) => displayEd2Gtin(r.article_code || r.manual_barcode || '')],
  ['Identificatie', (r) => r.identity_status_label],
  ['GS1-class.', (r, labels) => labels[r.link_status] || labels.unlinked],
  ['Omvang / gewicht', (r) => r.quantity_label],
]
const enrichmentColumns = [
  ...legacyColumns,
  ['Exportformaat', () => ARTICLE_ENRICHMENT_FORMAT],
  ['Artikelreferentie', (r) => r.id],
  ['Winkelcode', (r) => r.retailer_code],
  ['Bestaande Catalogusbarcode', (r) => r.article_code],
  ['Bestaande handmatige barcode', (r) => r.manual_barcode],
  ['Catalogusreferentie', (r) => r.identity_catalog_product_id || r.catalog_product_id],
  ['Catalogusnaam', (r) => r.catalog_product_name],
  ['Identificatiestatus', (r) => r.identity_status],
  ['Koppelingstatus', (r) => r.link_status],
  ['Reden controle', (r) => r.automatic_match_review_reason || r.workqueue_review_reason || r.same_sku_variant_review_reason],
  ['Aankoopdatum (maand)', (r, labels, context) => context.purchase_month],
  ['Prijs per verkoopeenheid (EUR)', (r, labels, context) => context.unit_price],
  ['Artikelkorting (EUR)', (r, labels, context) => context.article_discount],
  ['Oorspronkelijke kassabonregel', (r, labels, context) => context.original_receipt_label],
  ...['Voorgestelde barcode', 'Gevonden productnaam', 'Merk', 'Variant', 'Verpakking',
    'Voorgestelde Catalogusreferentie', 'Bron-URL', 'Onderbouwing', 'Bewijsstatus',
    'Aantal per verpakking', 'Inhoud per stuk', 'Inhoudseenheid'].map((name) => [name, () => '']),
]

function csvCell(value) {
  const content = String(value ?? '')
  // Match the existing spreadsheet-injection protection; codes remain text.
  const safe = /^\s*[=+@-]/.test(content) ? `'${content}` : content
  return `"${safe.replaceAll('"', '""')}"`
}

// Explicit allowlist: never spread private source/household data into the CSV.
export function buildArticleEnrichmentCsv(rows, classificationLabels, { enrichment = true, purchaseContext = {} } = {}) {
  const columns = enrichment ? enrichmentColumns : legacyColumns
  return '\uFEFF' + [columns.map(([label]) => label),
    ...rows.map((row) => columns.map(([, value]) => value(row, classificationLabels, Object.hasOwn(purchaseContext, row.id) ? (purchaseContext[row.id] || {}) : {})))].map((row) =>
    row.map(csvCell).join(';')).join('\r\n')
}
