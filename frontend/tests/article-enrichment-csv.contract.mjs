import assert from 'node:assert/strict'
import { ARTICLE_ENRICHMENT_FORMAT, buildArticleEnrichmentCsv } from '../src/features/externalDatabases/articleEnrichmentCsv.js'

const row = {
  id: 'receipt-table-line:synthetic', retailer: 'Lidl', retailer_code: 'lidl',
  receipt_line_text: '= test; "quoted"', receipt_article_number: '0001234',
  article_code: '04006381333931', manual_barcode: '00000000',
  identity_status: 'review', identity_status_label: 'Identificatie controleren',
  link_status: 'unlinked', quantity_label: '250 g', identity_catalog_product_id: 'p1',
  catalog_product_name: 'Voorbeeld', automatic_match_review_reason: 'Controleer variant',
  household_id: 'PRIVATE-HOUSEHOLD', user_id: 'PRIVATE-USER', receipt_id: 'PRIVATE-RECEIPT',
}
const labels = { unlinked: 'Niet gekoppeld' }
const csv = buildArticleEnrichmentCsv([row], labels)
assert.ok(csv.startsWith('\uFEFF"Artikel";"Winkelketen";"Bonartikelnummer";"Art./Barcode"'))
assert.ok(csv.includes(`"${ARTICLE_ENRICHMENT_FORMAT}";"receipt-table-line:synthetic";"lidl"`))
assert.ok(csv.includes('"Bestaande Catalogusbarcode";"Bestaande handmatige barcode"'))
assert.ok(csv.includes('"04006381333931";"00000000";"p1"'))
assert.ok(csv.includes('"0001234";"4006381333931"'))
assert.ok(csv.includes(`"'= test; ""quoted"""`))
assert.ok(csv.includes('"Voorgestelde barcode";"Gevonden productnaam"'))
assert.ok(csv.endsWith(';"";"";"";"";"";"";"";"";""'))
assert.ok(!csv.includes('PRIVATE-'))
const legacy = buildArticleEnrichmentCsv([row], labels, { enrichment: false })
assert.equal(legacy, '\uFEFF"Artikel";"Winkelketen";"Bonartikelnummer";"Art./Barcode";"Identificatie";"GS1-class.";"Omvang / gewicht"\r\n"\'= test; ""quoted""";"Lidl";"0001234";"4006381333931";"Identificatie controleren";"Niet gekoppeld";"250 g"')
console.log('Article enrichment CSV: legacy format, snapshot, empty proposal fields, privacy and formula protection OK')
assert.ok(csv.includes('"Aantal per verpakking";"Inhoud per stuk";"Inhoudseenheid"'))
assert.ok(csv.includes('"Omvang / gewicht"'))

const researchHeaders = '"Aankoopdatum (maand)";"Prijs per verkoopeenheid (EUR)";"Artikelkorting (EUR)";"Oorspronkelijke kassabonregel"'
assert.ok(csv.includes(researchHeaders))
const purchaseContext = { [row.id]: { purchase_month: '2026-03', unit_price: '2.4900',
  article_discount: '0.00', original_receipt_label: 'AH TEST', household_id: 'PRIVATE-HOUSEHOLD' },
  'receipt-table-line:other': { purchase_month: 'PRIVATE-OTHER' } }
const contextCsv = buildArticleEnrichmentCsv([row], labels, { purchaseContext })
assert.ok(contextCsv.includes('"2026-03";"2.4900";"0.00";"AH TEST"'))
assert.ok(!contextCsv.includes('PRIVATE-'))
assert.equal(buildArticleEnrichmentCsv([row], labels, { enrichment: false, purchaseContext }), legacy)
const missing = buildArticleEnrichmentCsv([{ ...row, id: 'receipt-table-line:missing' }], labels, { purchaseContext })
assert.ok(!missing.includes('2026-03'))
assert.ok(!missing.includes('PRIVATE-'))
