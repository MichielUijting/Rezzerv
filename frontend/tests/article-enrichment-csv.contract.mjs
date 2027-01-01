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
