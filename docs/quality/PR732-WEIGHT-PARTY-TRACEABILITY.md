# PR #732 — optie B: traceerbaarheid en bewijsgrenzen

Status: **technische werkregistratie, geen release- of PO-acceptatiebewijs**. 29 november 2026.

## Scope en besluit

Eén bewezen kassabonregel met los gewogen aankoopgewicht is precies **één aangekochte partij**. De oorspronkelijke massa blijft bronbewijs en is nooit een resterend gewicht. Twee bewezen afzonderlijke regels zijn twee partijen. Meerdere vaste verpakkingen op één regel behouden het aantoonbare aantal. Geen negatieve of onbekende bonregel geeft positieve voorraad. Geen naam-, SKU- of synoniemgissing mag een partij identificeerbaar maken. De PO kiest géén resterend-gewichtadministratie.

## Canonieke keten en code-anker

| Onderdeel | Functioneel contract | Code-anker | Gerichte bewijsbron | Grens |
| --- | --- | --- | --- | --- |
| Scanner / parser | Behoud ruwe bonregel en gewicht, geen zelfbedachte productidentiteit | `backend/app/integrations/retailer_receipts/normalizer.py`, `app/receipt_ingestion` | retailer normalization, kassa-regressie | Nog volledige retailerfixturevergelijking nodig |
| Gemeenschappelijke hoeveelheid | Exact bewezen gewicht → 1 partij; vaste pakketgrootte is geen stukstelling; onbekend → niet boeken | `backend/app/services/receipt_weight_party.py` | `backend/tests/test_receipt_stock_review_service.py` | Afwijkende echte winkelunits vereisen bewijs vóór ondersteuning |
| Kassa / Uitpakken | Validatie en voorraadboeking gebruiken hetzelfde aantal, originele `quantity_raw`/`unit_raw` blijven behouden | `receipt_stock_review_service.py`, `receipt_direct_inventory_approval_patch.py`, `backend/app/main.py` | tests voor stock review, P0 receipt/inventory end-to-end | PostgreSQL-validatie op actuele SHA vereist |
| Actuele voorraadmutatie | Partij telt als 1, automatische afboeking rekent in partijen, geen variabele massa als vaste synoniemfactor | `main.py` → `canonical_inventory_identity_service.py` → `product_day_auto_consume_service.py` | P0 inventory/idempotency; A-B-C-synoniementests | Bestaande handmatige gebeurtenissen nooit overschrijven |
| Historische bron | Alleen aantoonbare fysieke, gekoppelde en huishoud-eigen bonregels | `historical_household_stock_source.py` | `test_historical_household_stock_source.py` | Twee originele lokale praktijkrapporten nog niet beschikbaar |
| Historische replay | Per regel 1 partij; massa is alleen deel van herleidbare fingerprint; gewicht geen Catalogusverpakkingsfactor | `historical_household_stock_replay.py` | `test_historical_household_stock_replay.py`, bronproeftests | Historische baseline heeft geen volledige afzonderlijke partijlocaties |
| Historisch herstel | Alleen veilige, transactionele, idempotente verwerking van eigengemaakte baselines; handmatige voorraad blokkeert destructieve wijzigingen | `historical_household_stock_writer.py` | `receipt_historical_postgresql_selftest.py` | Lokale bestaande PO-database niet vanuit GitHub beschikbaar |
| Artikeldetail desktop | Actuele voorraad blijft aantal, aankoop toont oorspronkelijke massa als historische informatie | `frontend/src/features/articles/tabs/ArticleHistoryTab.jsx` | `frontend/tests/article-history-weight.contract.mjs` | Werkelijke browser- en acceptatietest vereist |
| Artikeldetail mobiel / Android WebView | Dezelfde geschiedenis, geen lokaal afwijkende rekeneenheid | `MobileArticlePage.jsx`, `lib/articleHistoryPresentation.js` | frontend contract + mobiele regressie | Fysiek Android/APK-bewijs nog vereist |
| Koopritme / Bijna op | Rekenen met proven purchase days en hoeveelheid partijen, niet grammen alsof het stuks zijn | `historical_household_purchase_cadence.py`, almost-out-services | `test_almost_out_historical_cadence_integration.py` | Werkelijke huishoudresultaten per artikel nog niet gevalideerd |
| Privacy, huisisolatie | Geen mutatie of opvraag buiten actief huishouden; geen hardcoded PO-data | household authority, receipt lines, event ownership | PG-/security gates | Onzekerheid expliciet als onzekerheid tonen |

## Verplichte regressie- en acceptatiematrix

- [ ] 1–3: één, twee en verschillend gewogen partijen; bronherkomst, originele massa, reimport
- [ ] 4–5: vaste inhoud, meerdere pakketten op één bonregel
- [ ] 6–7: historische en actuele aankooproutes, ook ongecorrigeerde bronbonnen
- [ ] 8: reimport van dezelfde bon zonder dubbele voorraad
- [ ] 9–10: automatische en handmatige gehele-partijafboeking
- [ ] 11: koopritme, minimumvoorraad en Bijna op
- [ ] 12: vaste Catalogus-synoniemen, inclusief onverenigbare verpakkingen
- [ ] 13: onbekende, ongeldige, negatieve en fractional-piece-hoeveelheden
- [ ] 14: retour, statiegeld, korting en niet-productregels
- [ ] 15: herhaalde veilige historische herstelroute / fingerprint met gewichtsherziening
- [ ] 16–18: handmatige mutaties, huishoudisolatie, PostgreSQL-transacties en rollback
- [ ] 19: desktop/mobiel/Android interacties en toegankelijkheid
- [ ] 20: volledige oorspronkelijke PR732- en issue735-acceptatiescope

Het afvinken is **bewijsgebonden**, niet gekoppeld aan alleen een broncodecommit. Automatische checks en praktijkacceptatie zijn verschillende controles.

## Ontbrekende lokale bronbewijzen en herstelgrens

De praktijkrapporten `Inhuis_PR732_Voorraadcontrole_v2_23164_24105.json` en `Inhuis_PR732_Voorraadcontrole_v3_24094_7209.json` zijn niet in de huidige projectupload aanwezig. Daarom kan geen werkelijke artikel- of bonregelvergelijking worden geclaimd. De bestaande onafhankelijke route `scripts/po-tests/Inhuis_PR732_Readonly_Voorraadcontrole.bat` bevraagt alleen de al draaiende PostgreSQL-database in een read-only transactie en is niet zelf een herstelrun. Zij vereist een apart gecontroleerd PO-testmoment en kan de ontbrekende rapporten niet vervangen zonder uitvoering.

**Geen** automatische destructieve mutatie, reset, ongetoetste inventariscorrectie, baseline-bypass of projectie op basis van fictieve PO-data. Een nieuwe definitieve SHA maakt vorige F7-/lokale acceptatiebewijzen ongeldig. Definitieve F7 Full Regression voor niveau L is verplicht op de uiteindelijke kandidaat-SHA, vóór een formele mergevraag.
