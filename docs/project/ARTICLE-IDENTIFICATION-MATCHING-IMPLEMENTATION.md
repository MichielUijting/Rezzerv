# PR #758 – uitvoering M1–M7 en aantoonbare sanering

PO-opdracht 22 december 2026: voer de zeven maatregelen uit en verwijder
aantoonbaar ongebruikte code in het geraakte domein. TEST_LEVEL_PROVISIONAL: L
(gedeelde artikelidentiteit, externe bronselectie en ED2). Analysebasis main
3f044087175d3e3dc550f97f0c2841b557350882, eerdere documentatiehead
1f8b0c7a2f7e345bda662624ac9986ce54986626.

## Wijzigingen
- M1: alle vijf bestaande beslisplaatsen in proven_exact_receipt_name_service
  gebruiken dezelfde kleine conflictvergelijking. Alleen de bestaande
  strict_receipt_gtin_key en global_candidate-scope mogen een verschilnotatie
  opheffen. Werkelijke conflicten, restricted codes, ongeldige codes, product-ID
  en schrijfroutes blijven geblokkeerd zoals voorheen.
- M2: bonbron gebruikt store_chain vóór store_name, zoals het centrale overzicht
  en bevestiging; zoekroute, AH/Jumbo-adapter en OFF-huismerkguard gebruiken
  dezelfde canonieke winkelidentiteit. Oude dubbele retailer_code-implementatie
  verwijderd; importalias behoudt compatibele functienaam.
- M3: uitsluitend het unieke winkelartikel met één door de winkel waargenomen
  barcode en OFF not_found/temporarily unavailable kan de bestaande handmatige
  barcodebevestiging voorvullen. De kandidaat blijft een leesbaar voorstel,
  geen ondertekend bewijs en geen automatische write. Operator klikt, ziet
  bronartikel, kandidaat, merk en barcode en bevestigt expliciet via exact de
  bestaande manual-barcodes POST en serverautorisatie. Bij OFF-conflict en
  naam-/meervoudige suggesties blijft de bestaande OFF-bewijsroute gelden.
  Geen nieuw endpoint, schrijver, autorisatie, productdata of proofcontract.
- M4: één begrensde OFF-providertraversal voor automatisch en handmatig zoeken.
  Automatisch fallback als de eerste provider geen relevante bruikbare
  kandidaat heeft; handmatig blijven beide providers gecombineerd. Hoogstens
  twee pogingen per provider, bestaande maximaal vijf queryvarianten.
- M5: alleen letterlijke checksum-geldige niet-nulcodes in de kandidatenlijst;
  dedupe vóór limiet met bestaande strict_receipt_gtin_key. Globale equivalente
  GTIN-13/14 tellen maximaal eenmaal per zoekquery; restricted codes krijgen geen
  contextvrije equivalentie. Oorspronkelijke code en server-proof blijven intact.
- M6: twee in de oorspronkelijke analyse gereproduceerde exacte afkortingen
  geactiveerd binnen het bestaande curated rules-bestand als zoekhints met
  expliciete ketenscope: AH HV MELK en KASTANJE CHAMPIG. Geen algemene fuzzy
  matching of nieuwe aliasregistratie. De bestaande naam-/variantguard blijft
  vereist voor winkelbewijs; een hint kan een conflict vetoën, nooit zelfstandig
  productidentiteit bewijzen. Geen nieuwe productfamilies.
- M7: inhoudsscore gebruikt expliciete package_label_extraction en
  normalized_package_quantity, inclusief dimensie en pack-count. Afwezig of
  ambigu pakket geeft geen bonus; aankoophoeveelheid wordt niet als verpakking
  gebruikt. Geen voorraad-/synoniem-/parserwijziging.

## Geen spookcode
Verwijderd: de dubbele retailernaam-normalisatie, gedupliceerde OFF-provider-
retryloop, twee import-/patch-targets (app.receipt_ingestion.service en
app.receipt_ingestion.receipt_reparse_service) uit external_receipt_auto_coverage
en de daardoor overbodige importlib-import. De volledige actuele Git-boom
bevat beide targetmodules niet; receipt_ingestion/__init__.py biedt daarvoor
geen modulealias, actuele ingest gebruikt app.services.receipt_service en
de post-commit-worker. De dynamische compatibiliteitsroute voor geladen API's,
het bestaande ensure-candidates-endpoint, gedeelde OFF-index/cache en
geparkeerde PR #661 worden niet blind verwijderd: de afwezigheid van alle
consumenten is niet bewezen. Geen parallelle matchingengine.

## Validatie en grenzen
Lokale bronextracten zonder Git-worktree, SQLAlchemy/pytest, Docker of database.
Python syntax/compile (gewijzigde modules/tests) en Node-syntax van het
Playwright-testbestand. Geïsoleerde contractsuite op originele en gewijzigde
bronfuncties met uitsluitend DB-/netwerkafhankelijkheden gemockt: 7/7 OFF
checks groen; vijf negatieve/positieve equivalente-GTIN-plannerproeven en
AH/Lidl alias/waargenomen barcode zonder OFF groen. De baseline OFF-selftest
verwachtte ten onrechte drie queries terwijl actuele main er vier uitvoert
(inclusief passata jumbo). De ongewijzigde baseline faalde aantoonbaar op
deze verwachting; de fixture is gecorrigeerd naar werkelijk bestaand gedrag,
niet de werkende queryvariant verwijderd. Nieuwe backendcontracten en
mobiele/desktop Playwright-regressies toegevoegd; daadwerkelijke volledige
backend/PostgreSQL- en frontenduitvoering via CI nog te valideren.
Geen actuele lokale praktijknulmeting of scorepercentages; fixtures zijn
synthetisch. Geen wijziging aan bestaande databases, huishoud-/voorraaddata,
productiedata, release of deployment. Draft blijft 1.12.567 tot de definitieve
kandidaat; #757 heeft op dit moment eigen patch 1.12.568, voor Ready actuele
main opnieuw controleren. Geen zware F7 zolang kandidaat niet definitief.
