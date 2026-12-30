# PR #732 / Artikelbeheer / Catalogus — één functionele autoriteit

**Normatieve aanvulling (9 december 2026):** [PR #745 PO-besluiten](../project/PR745-KASSABON-ARTIKEL-VOORRAAD-PO-BESLUITEN.md) preciseren huishoudartikelidentiteit, expliciet bevestigde Catalogus-verbruiksvoorrang (13B) en gerichte Frontteam-Matchen-bevoegdheid (23A). Deze aanvulling vervangt alleen tegenstrijdige historische beperkingen; behoud dezelfde functionele autoriteiten en canonieke schrijfroutes.

Status: architectuur- en code-reviewcontract voor Draft PR #732, 29 november 2026.
TEST_LEVEL_PROVISIONAL: L
Dit document verduidelijkt de bestaande bindende identiteit-/huishoudcontracten; het verleent geen nieuwe rechten en keurt geen dataherstel goed.

## Uitgangspunt

Een functionaliteit heeft één autoritatieve **beslissing** en één canonieke schrijfroute. Meerdere presentaties en bronadapters zijn toegestaan; eigen GTIN-algoritmen, synoniemregels, productidentiteiten en classificatieregels in winkelonboarding zijn dat niet. Artikelbeheer/Werkvoorraad organiseert bestaande vijf werkgebieden (Identificeren, Matchen, Classificeren, Synoniemen, Overzicht) en introduceert geen zesde herkenner.

## Eigenaar per beslissing en expliciete afnemers

| Beslissing | Bestaande autoriteit | Rol van PR #732 |
| --- | --- | --- |
| GTIN-syntaxis en controlecijfer | Eén GS1-modulo-10 in `gtin_validation_service.calculate_gtin_check_digit`; `barcode_identity_service.validate_barcode` voor GTIN-beoordeling; `barcode_scope_service.classify_barcode_scope` voor codebereik | Roept dezelfde validator aan; oorspronkelijke winkelcode blijft aparte retailer-SKU |
| Bewezen centrale Catalogusidentiteit | `catalog_identity_resolution_service.resolve_catalog_identity` voor algemene Catalogusidentiteit en `resolve_strict_confirmed_receipt_identity` voor exact bevestigde bon-tuples; beide hergebruiken de bestaande Articlebeheer-besluiten uit `external_article_product_link_service` | Hergebruikt *bewezen* relaties; een nieuwe historische bon maakt geen centrale match aan |
| Bonregel naar huishoudartikel | `receipt_stock_review_service.resolve_stock_household_article`, de bestaande canonieke `household_articles.id`-schrijfroute | Roept dezelfde resolver aan voor historische én actuele regels |
| Catalogus-product-synoniemen | `article_synonym_service`, aantoonbaar bevestigde relaties; huishoudaggregatie via `synonym_auto_consume_identity` en `synonym_auto_consume_service` | Leest bevestigde relaties/verpakkingsfactoren; maakt geen synoniem |
| Productclassificatie | Bestaande GS1 GPC-/CBS-authorities in Artikelbeheer/Catalogus | Wijzigt geen GS1-/CBS-classificaties; de producttaxonomie is uitsluitend een conservatieve verbruiks-*hint* |
| Huishoudspecifieke `consumable` en instellingen | `household_consumable_review`, `temporary_consumable_automation_policy`, `product_day_auto_consume_service` | Hergebruikt de huishoudbeslissing; PR #745/13B geeft uitsluitend een bevestigde Catalogus-verbruiksclassificatie voorrang op een afwijkende huishoudwaarde, met bewijs en audit |
| Historische fysieke bonregels en inleesperiode | Bestaande receipt-/queue-/statusautoriteiten, geen zichtbare fictieve Kassa-goedkeuring | Alleen PR #732-specifieke orchestratie en historiedatum; bronbon blijft onveranderd |
| Historische automatische voorraad en aankoopcadans | `historical_household_stock_source` + `historical_household_stock_replay` + `historical_household_stock_writer` | Eén idempotente huishoudgebonden onderhoudstransactie, geen parallelle voorraadwriter |
| Bewezen oude huishoudartikel-doublures | `historical_household_duplicate_repair` in de bestaande onderhoudstransactie | Alleen aantoonbaar veilige gevallen, zonder enige centrale Catalogusmutatie |

## Grenzen die *niet* op naam mogen worden samengevoegd

1. `catalog_identity_live_repair_service` koppelt een **centraal product** aan een huishoudartikel; de nieuwe historische doublure-reparatie richt zich op **twee reeds bestaande huishoudartikelen** met verwijzingen, handmatige instellingen en voorraad. Dat zijn verschillende schrijftaken. Zij mogen uitsluitend gedeelde bewijs- en lock-/veiligheidsprimitieven hergebruiken, niet één generieke willekeurige merge.
2. `receipt_stock_review_service._confirmed_catalog_product_for_receipt` is uitsluitend nog een compatibiliteitsadapter naar **`catalog_identity_resolution_service.resolve_strict_confirmed_receipt_identity`**. Die vereist de bestaande exacte **winkel + bontekst + code**-bevestiging en barcodeconsistentie. `resolve_catalog_identity` ondersteunt aanvullend bepaalde **code-only** of GTIN-routes. Beide beslissingen zijn nu in dezelfde Catalogusservice gehuisvest, maar worden **niet** ten onrechte één ruimere kassabonroute. Gerichte negatieve tests borgen dit onderscheid.
3. Bonnaamalias, winkeltaxonomiesynoniem en **bevestigd Catalogus-productsynoniem** zijn verschillende typen kennis. Geen daarvan mag op naam alleen een Catalogusproduct of huishoudartikel afdwingen.
4. `consumable` (huishoudelijke verbruikseigenschap) is geen GS1 GPC- of CBS-classificatie. Taxonomie-hints overschrijven nooit een bekende huishoudclassificatie; alleen een **afzonderlijk bevestigde** Catalogus-verbruiksclassificatie heeft volgens PR #745/13B voorrang. Ontbrekend bewijs wist niets en alle andere huishoudinstellingen blijven staan.
5. Een bronqueue-ACK, ontvangen bon, bevestigde productmatch en voltooide voorraadmutatie zijn afzonderlijke bewijzen; een eerder stadium mag geen later stadium simuleren.

## PR- en code-reviewregels

- Een wijziging aan centrale productidentiteit, barcode/scope, synoniemen of officiële classificatie wordt **in de bestaande autoriteitsservice** en zijn bestaande regressietests doorgevoerd, niet opnieuw in `historical_*`, `jumbo_*`, `lidl_*` of onboarding-frontend geïmplementeerd.
- Een speciale historiebewijsregel (twee onafhankelijke AH-/Jumbo-bronnen, cutoff, household, bron-SHA, beschermde voorraad) blijft in de historische *bewijsadapter*; generieke GTIN-validatie blijft centraal. Lidl-specifiek verwijderen van de betalingstaart uit een bonomschrijving blijft eveneens in de **retailer-/kassabonadapter**; de centrale Catalogusresolver leest uitsluitend de reeds genormaliseerde bronclaim.
- Nieuwe bronnen volgen: origineel bewijs -> centrale identiteitsbeslissing -> canoniek household_article_id -> bestaande voorraad-/cadansautoriteit. Onzeker bewijs blijft onbeslist en, indien toegestaan, zichtbaar in de bestaande Artikelbeheer-Werkvoorraad; geen tweede taakdatabase of automatische superuser-bevestiging.
- Een reviewer controleert expliciet: is een bestaande functie hergebruikt? Zo nee, waarom zijn context, bewijsniveau of securityverschillen objectief anders? Wordt informatie dubbel opgeslagen? Zijn backward compatibility, household-isolatie, autorisatie en read-only uitkomsten behouden?
- Geen merge bij onverklaarde dubbele match- of schrijfautoriteit, of wanneer fail-closed onderscheid alleen door een naam/synoniem/retailer-SKU verloren gaat.

## Verplichte gerichte regressies vóór PR #732-Ready

1. Geldige GTIN-13 en gelijkwaardige voorloopnul-GTIN-14 gebruiken **dezelfde** centrale check-digit-implementatie; ongeldige controlecijfers, gefabriceerde GTIN, winkelcodes en los geformatteerde boncodes blijven geweigerd.
2. Eén bevestigde Catalogusidentiteit wordt door actuele en historische bonverwerking als dezelfde huishoudidentiteit gelezen; een onzekere identiteitsclaim creëert geen tweede afgeleide centrale productmatch.
3. Bij conflicterende winkelcode, barcode of exact bontekstbewijs blijft het oorspronkelijke huishoudartikel en de oorspronkelijke bon behouden.
4. Bevestigde Catalogussynoniemen en bewezen verpakkingsfactoren doorlopen bestaande live- en historische consumptiecontracten; onbevestigde relaties leveren geen extra aankoop of voorraad op.
5. Herhaalde historische herverwerking blijft idempotent, behoudt actuele/handmatige voorraad en ander huishouden; waar bewijs niet voldoet volgt een zichtbare blokkade, geen stille merge.
6. Catalogusclassificatie en Articlebeheer-Werkvoorraadrechten veranderen niet als gevolg van een winkelimport.
7. De gerichte PostgreSQL-regressie, verplichte A-B-C-synoniemen- en classificatieautoriteit, F7 Fast en finale F7 Full exact-candidate zijn groen. Groene unit-/statische checks alléén zijn geen PO-praktijkacceptatie.

## Volgende veilige consolidatie

De audit toonde **drie** onafhankelijke GTIN-controlecijferimplementaties: in `gtin_validation_service`, `barcode_identity_service` en de kassabon-/voorraadservice. In PR #732 is het GS1-modulo-10-algoritme nu alleen aanwezig in `gtin_validation_service.calculate_gtin_check_digit`. De publieke Catalogusfunctie delegeert daaraan, terwijl de kassabon-/historielezer de bestaande `barcode_identity_service.validate_barcode` aanroept. Strenge broninvoer, codebereikcontrole, GTIN-14-vergelijking en bestaande publieke interfaces blijven gehandhaafd. Een gerichte regressietest en de PR732-PostgreSQL-gate bewaken dit.

De eerder lokale strikte reader `_confirmed_catalog_product_for_receipt` is inmiddels een **compatibiliteitsadapter**: de volledige exact-tupleregel leeft nu naast de algemene resolver in de centrale `catalog_identity_resolution_service`. De strikte GTIN-bronvergelijking is naar `barcode_identity_service.strict_receipt_gtin_key` verplaatst; bestaande consumenten blijven dezelfde helper via hun oude naam gebruiken. Bij toekomstige wijzigingen is de **centrale service** dus de enige plaats om de beslissing aan te passen. De bestaande verschilcontracten voor code-only en exacte tuples zijn uitgebreid; vervolg blijft onderzoek van nog niet eerder beoordeelde domeinranden (barcode-scope, conflicterende historische productclaims) met synthetische PostgreSQL-evidentie. Er is géén automatische historische herclassificatie of dataherstel geautoriseerd.

## Bronnen

- `AGENTS.md`
- `docs/project/ARTIKELBEHEER-WERKPROCES-EN-WERKVOORRAAD-ONTWERP.md`
- `docs/project/ARTICLE-IDENTITY-FUNCTIONAL-DESIGN-v2.md`
- `docs/project/ARTICLE-SYNONYMS.md`
- `docs/architecture/household-article-single-source-contract.md`
- `docs/project/PR3-AUTOMATISCHE-HISTORISCHE-VOORRAAD.md`


## Controleerbare functiematrix — code-audit 29 november 2026

Deze matrix beschrijft de bestaande beslis- en schrijfgrenzen op de gecontroleerde
Draft-head `be023028bba477471e774948c9f3930ee8d15545`. **Beslissingen** en **contextafhankelijke adapters**
zijn niet hetzelfde; gelijke data-objecten geven niet automatisch een
uitwisselbaar bewijsniveau. Verdere runtimebewijzen volgen uit de genoemde
tests/gates. Deze audit is geen toestemming om productiegegevens te wijzigen.

| Functionele beslissing | Één aangewezen autoriteit (bestand/functie) | Concrete afnemer, overlap of grens | Conclusie / wijziging |
| --- | --- | --- | --- |
| GS1 controlecijfer | `backend/app/services/gtin_validation_service.py::calculate_gtin_check_digit` | `barcode_identity_service.calculate_gtin_check_digit` is compatibiliteitswrapper; `validate_barcode` doet type/lengte; `receipt_stock_review_service._checked_gtin_key` verwijst via `barcode_identity_service.strict_receipt_gtin_key` door | Eén rekenalgoritme; geen retailer-SKU als GTIN; `test_gtin_validation_service.py` bewaakt beide API's |
| Mondiaal of beperkt barcodebereik | `barcode_scope_service.classify_barcode_scope` na `barcode_identity_service.validate_barcode` | `catalog_identity_resolution_service.resolve_catalog_identity` blokkeert restricted code als globale lookup; **`historical_verified_receipt_gtin.verified_uncataloged_groups` accepteerde daarvoor slechts checksum** | **Hersteld in deze audit:** de historische bewijsadapter raadpleegt dezelfde scopeautoriteit bij bron- en opgeslagen code; restricted code geeft geen kruiswinkel-merge; `test_historical_household_duplicate_repair.py` |
| Retailerbron, bonnaam, origineel SKU | `retailer_receipts/normalizer.py::clean_lidl_transaction_label` voor Lidl-betalingsstaart; `external_article_product_link_service.normalize_external_link_receipt_text` en `normalize_external_link_article_code` voor centrale bewijsvelden | `receipt_stock_review_service._confirmed_catalog_product_for_receipt` reinigt uitsluitend de retailerspecifieke bron en delegeert; `find_proven_store_sku_household_article_id` doet een **huishoudelijke reeds-bevestigde** SKU-/naam-/barcodevergelijking | Verschillende bronnormalisatie versus centrale identiteitsnormalisatie bewust gescheiden; winkelcode is nooit mondiale GTIN |
| Algemene bewezen Catalogusidentiteit | `catalog_identity_resolution_service.resolve_catalog_identity` met bevestigde links uit `external_article_product_link_service`; expliciete creatie/bevestiging via `catalog_identity_confirmation_service.confirm_scanned_retailer_identity` en bevoegde linkroute | `catalog_identity_live_repair_service.repair_household_articles_for_confirmed_store_code` is huishoudaanhechting, geen eigen productmatcher; `ed2_receipt_family_link_service.confirm_courgette_receipt` is expliciete, geautoriseerde tuple-bevestiging | Centrale ID alleen uit bewezen unieke relaties; code-only route niet toepassen op onbevestigde bontekst |
| Strikt bevestigde bonidentiteit | `catalog_identity_resolution_service.resolve_strict_confirmed_receipt_identity` | `receipt_stock_review_service._confirmed_catalog_product_for_receipt` dunne adapter; `historical_household_duplicate_repair._confirmed_catalog_candidates` is uitsluitend een bewijsconsument | Strikte winkel + bontekst + winkelcode + eventuele consistente GTIN, afzonderlijke veilige modus binnen dezelfde Catalogusautoriteit; negatieve `test_catalog_identity_resolution_service.py` |
| Productsynoniemen en productfamilies | `article_synonym_service.confirm_pairs` / `confirmed_pairs` voor opgeslagen bevestiging; `synonym_product_family_rules.verified_package_ratio` voor veilige factor | `synonym_auto_consume_identity.confirmed_household_synonym_group` en `synonym_auto_consume_service._verified_household_package_factors` zijn huishouduitvoering op bevestigde centrale relaties | Geen synoniemschrijver in historische onboarding; suggesties, expliciet bevestigde relaties en per-productdag consumptie blijven afzonderlijk |
| Centrale GS1 GPC / CBS | `gpc_article_assignment_service` en bestaande GPC-catalogusservices voor GS1; `cbs_classification_authority.validate_cbs_code` / `validate_cbs_reference` met `cbs_classification_service` voor CBS | `article_workqueue_service.project_classification_tasks` projecteert taken, schrijft geen alternatieve classificaties | GS1 en CBS zijn aparte metadata-autoriteiten; `classification_pending` is niet automatisch bewezen matching |
| Huishoudelijk verbruikskenmerk | `household_consumable_review.record_explicit_consumable_review` en `fill_unknown_catalog_consumables` voor herkomstgevoelige wijziging; `product_day_auto_consume_service.resolve_auto_consume_effective_mode` voor effectieve modus | `product_taxonomy_store.infer_food_consumable_from_seed` geeft alleen een hint voor onbekende waarde; `temporary_consumable_automation_policy` bewaakt de legacy-herkomstgrens | `consumable` is geen GS1/CBS, vroegere expliciete/ongekende FALSE blijft onaangetast |
| Huishoudartikel bepalen/aanmaken | `receipt_stock_review_service.resolve_stock_household_article` plus canonieke household-create/lookup-invoer in `main`; `household_articles.id` blijft anker | Actuele Kassa/Uitpakken en `historical_household_stock_writer._prepare_historical_article_links` gebruiken dezelfde resolver; `catalog_identity_live_repair_service` schrijft alleen bewezen link naar bestaand artikel | Geen nieuwe naamgebaseerde huishoudidentiteitsautoriteit, geen tweede huishoud-ID |
| Huishoudelijke doublures herstellen | `historical_household_duplicate_repair.repair_proven_historical_household_duplicates` en `historical_verified_receipt_gtin.verified_uncataloged_groups` | De live Catalogusrepair koppelt een product; deze historische transactie verlegt uitsluitend aantoonbaar veilige huishoudverwijzingen, onder `_block_existing_business_history`, `_expire_unreferenced_owned_baseline` en savepoint | **Bewust gescheiden schrijftaken.** Geen automatische centrale productmerge, geen aanname dat dezelfde naam dezelfde identiteit is |
| Bronbon, historische periode, actuele Kassa | `receipt_historical_import_policy.classify_receipt_for_household` / `historical_history_start_date`, bestaande receipt-status-/queue- en `receipt_inventory_lifecycle_service` | `retailer_receipts/normalizer.py::normalize_retailer_receipt` voert bronmapping uit; `historical_household_stock_source.load_automatic_historical_stock` leest historische bewijsregels | Bron-ACK, bonopslag, Kassa-goedkeuring, voorraadmutatie en historische projectie zijn **verschillende** statussen |
| Voorraad, synoniemafboeking en koopritme | `product_day_auto_consume_service.compute_product_day_auto_deduction`, `synonym_auto_consume_service.plan_confirmed_synonym_deduction`, `historical_household_stock_replay.replay_historical_stock`, bestaande `temporal_inventory_service.reconcile_inventory_total` | `historical_household_stock_writer.refresh_automatic_historical_stock` is één transactionele historische onderhoudsschrijver met koopritme-`_sync_historical_purchase_cadences`, geen algemene tweede live-aankoopwriter | Historisch berekende beginsituatie en live voorraadboekingen gescheiden, maar dezelfde modus-/synoniemautoriteiten; bestaande handmatige en actuele events beschermen |
| Artikelbeheer-Werkvoorraad | `article_workqueue_service.load_identification_workqueue` / `load_classification_workqueue` als centrale read-only projectie, bestaande Artikelbeheer-werkgebieden voor bevoegde writes | Historische audit `historical_onboarding_repair_audit` is huishoudgebonden **diagnostisch** en geen tweede centraal takenregister; `retailer_history_progress` toont importvoortgang en geen matchautoriteit | Geen tweede werkvoorraad of automatische privilege-escalatie vanuit huishouden/onboarding |

### Onafhankelijke audit en huidige grenzen (29 november 2026)

- Read-only diagnose: `backend/app/maintenance/pr732_independent_stock_audit.py`; lokale Windows-ingang: `scripts/po-tests/Inhuis_PR732_Readonly_Voorraadcontrole.bat`. Alleen de **al draaiende** PostgreSQL-runtime wordt gelezen. De audit start geen tweede database, schrijft geen SQL-mutaties en kiest pas na expliciete huishoudselectie.
- De audit inventariseert **alle** binnen het gekozen huishouden opgeslagen bronbonregels, inclusief actuele en ongedateerde bonnen; deze worden met expliciete reden buiten de initiële historische voorraad gehouden, niet stilzwijgend weggelaten. Het rapport bevat de herkomst-hash, historische datumgrens, oorspronkelijke/gecorrigeerde hoeveelheid, opgeslagen identiteitsbewijs, classificatieherkomst, baseline en bijbehorend event, werkelijk opgeslagen actuele voorraadregels en het volledige inventory-eventregister per huishoudartikel. Exacte bronaantallen worden slechts conditioneel, in **hele, bewezen verpakkingen** nagerekend. Aanwezigheid van een persistente `matched`-status is niet op zichzelf onafhankelijk GTIN-bewijs.
- De vergelijkingen voor historische baselines en eenvoudige koopritmes zijn **conditioneel**; synoniemgroepen, handmatige actuele mutaties, onbekende classificatieherkomst, ontbrekende originele bronbestanden en fractionele gewichtsregels blijven zichtbaar als onbewezen. Het volledige chronologische actuele grootboek is nog **niet onafhankelijk gereconcilieerd**; beschikbaarheid van de events is hiervoor bewijsmateriaal, niet een groen oordeel.
- PostgreSQL-reproduceerbaarheid wordt getest via `backend/tests/receipt_historical_postgresql_selftest.py`, inclusief 125 gelijkluidende retailer-SKU-herhalingen en een aantoonbare verschilproef zonder databasewijziging. Deze synthetische CI-bewijzen mogen nooit worden gepresenteerd als praktijkbewijs op de uitsluitend lokaal toegankelijke PO-database.
- De oorspronkelijke controlerapporten `Inhuis_PR732_Voorraadcontrole_v2_23164_24105.json` en `Inhuis_PR732_Voorraadcontrole_v3_24094_7209.json` ontbreken in de gecontroleerde repository/context; de bevindingen moeten op die bestanden worden gerevalideerd zodra werkelijk beschikbaar. Voor fractioneel gewogen producten ontbreekt een door de PO geaccepteerd contract voor voorraad in exacte massa-eenheden; geen fictieve stuks of impliciete afronding toegestaan.

### Bronbewijs en herhaalaankopen: extra begrenzing (29 november 2026)

- `find_proven_store_sku_household_article_id` leest uitsluitend eerder als `matched` of `product_matched` opgeslagen bronregels van hetzelfde huishouden en dezelfde retailer. De retailer-SKU bewijst niets zelfstandig. Conflicterende oorspronkelijke omschrijvingen, geverifieerde GTIN's of doel-huishoudartikel-ID's blokkeren hergebruik.
- Identieke, eerder bevestigde brontupels worden in de SQL **vóór** de veiligheidslimiet gegroepeerd. Meer dan honderd bonnen van exact hetzelfde product zijn geen honderdeen verschillende identiteitsbewijzen; meer dan honderd verschillende bewijstupels blijven fail-closed.
- Ook voor een privé-huishoudartikel zonder gekoppeld Catalogusproduct vereist historische voorraadprojectie een expliciet opgeslagen `matched` of `product_matched` status. Alleen een ingevulde `matched_article_id` is geen bewijs van een bevestigde bonmatch.
- Deze codewijzigingen repareren geen oude gegevens of gewichtsconversies en vervangen geen onafhankelijke controle tegen de oorspronkelijke bonnen. Het werkelijke PostgreSQL-/CI- en PO-praktijkbewijs blijft een aparte acceptatiepoort.

### Drie verschillende soorten doublures

1. **Programmalogica:** herstel door een beslisalgoritme bij zijn bestaande
   autoriteit onder te brengen en oude interfaces te adapteren, met regressietests.
   De gedeelde GTIN-checksum en de strikte bon-Catalogusresolver zijn al
   geconsolideerd; deze audit sluit het resterende restricted-scope-gat in de
   *historische verificatie* zonder een nieuw scopealgoritme te introduceren.
2. **Centrale Catalogusproducten:** eenzelfde bewezen mondiale GTIN mag geen
   tweede centraal product krijgen. Dat vereist de bestaande unieke-identiteit-,
   confirmatie- en correctieprocedures; een huishoudmerge corrigeert dit niet.
3. **Huishoudartikelen:** object-ID, huishoudgrens, handmatige keuzes, bronbonnen,
   voorraad en referenties moeten afzonderlijk gecontroleerd worden. De
   historisch gespecialiseerde reparatie blijft fail-closed. Geen generieke
   naam-/barcode-/Catalogusproductmerge en geen migratie naar aanleiding van
   alleen deze code-audit.

### Auditsporen, verplichte checks en toekomstige wijzigingen

- Gerichte autoriteitscontracten:
  `backend/tests/test_gtin_validation_service.py`,
  `test_catalog_identity_resolution_service.py`,
  `test_receipt_stock_review_service.py`,
  `test_historical_household_duplicate_repair.py`,
  `test_household_consumable_classification_provenance.py`.
- Werkelijke PostgreSQL keten inclusief AH/Lidl/Jumbo en idempotentie:
  `backend/tests/receipt_historical_postgresql_selftest.py`, aangeroepen door
  `.github/workflows/pr732-historical-repair-postgresql-validation.yml`.
  Gespecialiseerde synoniem A-B-C, CBS en autorisatiechecks blijven
  onafhankelijk verplicht.
- Elke nieuwe retailer houdt bonbron- en huishoudbevoegdheid in de adapter,
  roept de centrale **bevestigde** Catalogusbeslissing aan, gebruikt
  `resolve_stock_household_article` en de bestaande Kassa-/historische
  voorraadketen. Nieuwe algoritmen in `historical_*`, `jumbo_*`, `lidl_*`
  of onboarding worden in code review afgewezen als bestaande autoriteit kan
  worden hergebruikt. Een restricted code mag niet door een geldige checksum
  tot kruiswinkelidentiteit worden gepromoveerd.
- F7 Fast en F7 Full zijn verschillend bewijs: Full alleen op definitieve
  exacte head-SHA conform niveau L. CI-success is geen PO-acceptatie.

### Openstaande feitelijke bewijsgrenzen

Deze matrix is een statische code-/contractreview. Zonder groen bewijs op
de *na deze correctie verkregen* commit zijn er nog geen finale uitspraken
over de PostgreSQL-test, versie-/migratiecompatibiliteit, F7 Full, Android
APK of daadwerkelijke PO-voorraadgegevens mogelijk. Historisch datamergen
mag pas op actuele, voldoende bewezen records gebeuren; onbekende handmatige
`consumable`-herkomst blijft een expliciete blokkade.


## Aanvullende consolidatie — consumable en beperkte winkelcodes

Een aanvullende audit vond dat `product_day_auto_consume_service.infer_consumable_from_name`
naast de centrale `product_taxonomy_store.infer_food_consumable_from_seed`
nog een lokale trefwoordenlijst en ongecontroleerde substring-herkenning had.
Daardoor kon een onbekend voorwerp met `water`, `melk` of `kaas`
in de naam onterecht als verbruiksartikel voor historisch voorraadverbruik
gelden. Deze lokale beslisroute is verwijderd: de publieke helper is een
compatibiliteitsadapter naar de bestaande producttaxonomieservice. De
exacte, al ondersteunde legacy-voedingsnamen zijn in diezelfde
autoriteit behouden (uitsluitend hint voor onbekende waarden, nooit een
Catalogusmatch). Bij een opgeslagen `consumable=0` of `1` blijft de
expliciete huishoudkeuze leidend.

Voor huishoudartikelmerge uit historische AH/Jumbo-kassabonnen geldt nu
zowel de gedeelde `barcode_identity_service`-checksumcontrole als de
centrale `barcode_scope_service.classify_barcode_scope`: codes met
beperkt winkel-/gebiedsbereik, ook mét geldig controlecijfer, zijn geen
mondiale onafhankelijke productidentiteit. Deze negatieve contracten
staan bij de historische ontdubbelingstest.

De PR732 PostgreSQL-workflow heeft voortaan expliciete padtriggers voor
deze bronautoriteiten en tests; wijziging van hun broncode alleen mag
de gespecialiseerde regressie niet stilzwijgend overslaan.


### Herstel van de bestaande publieke importinterface

De bestaande `main.py` importeert nog de naam
`product_day_auto_consume_service.KNOWN_CONSUMABLE_ARTICLE_NAMES`.
De eerste nieuwe PostgreSQL- en kassabonketen-CI stopten daardoor al bij
Python module-import, vóór uitvoering van de regressietests. De naam
blijft als **zuivere compatibiliteitsalias** naar de ene verzameling
`product_taxonomy_store._CONSUMABLE_EXACT_LEGACY_NAMES` beschikbaar.
Het doel is hetzelfde bestaande API-contract zonder tweede
trefwoorden- of besluitautoriteit. Een regressietest bewaakt de
objectidentieke alias. Dit is geen aanpassing van testverwachtingen
om een foutieve beslissing groen te maken.


## Aanvullende autoriteitsgrenzen voor centrale bewijsovername

De code-audit omvat eveneens de reeds bestaande specialistische
*Artikelbeheer-schrijfprocessen*. Dit zijn geen onafhankelijke waarheid van
winkelonboarding: ze creëren uitsluitend **gecontroleerde centrale
bevestigingen**. De Catalogusresolver leest het resultaat, en Kassa/historisch
mogen er niets zelf aan toevoegen.

| Bestaande gespecialiseerde interface | Gezag, schrijfgrens en afnemers | Waarom afzonderlijk / toekomstige regel |
| --- | --- | --- |
| `external_article_confirmation_service.resolve_external_article_identity` en `confirm_external_article_for_receipt_item` | Bepaalt de aantoonbare bron van het bonitem, delegeert opslag naar `external_article_product_link_domain_service.confirm_global_external_article_product_link` | Een tijdelijk bonitem-ID is géén Catalogus-ID; alleen de bevoegde centrale bevestiging mag een stabiele externe artikelrelatie schrijven |
| `purchase_import_store_identity.retailer_from_purchase_import_payload` | Bronadapter voor de winkelidentiteit uit originele importmetadata, afnemers onder meer bronconfirmatie en UI-overzicht | Winkelnaam wordt niet uit merk, producttekst of invoer door een willekeurige huishoudsessie geraden |
| `proven_exact_receipt_name_service._proven_name_targets`, `_candidate_plan` en `automatically_match_proven_exact_names` | Alleen Artikelbeheer: herleidt een *uniek onafhankelijk bevestigd* productanker uit eerdere code-/GTIN-bron en controleert betwiste naamgroepen, volledige bronprojectie, actor, schrijf-lock en savepoints. `_persist_exact_name_match` schrijft uitsluitend een exacte, controleerbare `ed2_receipt_family_links`-bevestiging | **Niet** hetzelfde als product-synoniem of automatische huishoudmatch. Nieuwe naambevestigingen alleen binnen het bestaande beveiligde centrale Artikelbeheerproces; de naam alléén mag niet rechtstreeks in Kassa/historische import als identiteit worden gebruikt |
| `proven_exact_receipt_name_service.confirm_bonnaam_alias` en `load_confirmed_bonnaam_aliases` | Bestaande bevoegd bevestigde, richtinggebonden alias van één exact bonlabel naar een bewezen bonlabel. Alleen bronbewijs voor de centrale exact-name-review, niet voor huishoudartikelen | Bonnaamalias is geen `article_synonym_links`-productsynoniem en geen vrij toepasbare naamgelijkheid. Geen aparte alias- of synoniemopslag in PR #732 |
| `ed2_receipt_family_link_service.confirm_courgette_receipt` en `automatic_curated_identity_matching_service.automatically_match_curated_receipts` | Bestaande beperkte familieflow, actor- en tuplebevestiging via gedeelde `ed2_receipt_family_links` en centrale Catalogusuitlezing | Er is géén generieke vrije productfamilieheuristiek: alleen expliciet geteste familie, strikte conflictafhandeling en geautoriseerde centrale schrijftaak; huishoudelijke resolver volgt pas de bevestigde uitkomst |
| `receipt_semantic_matching.normalize_semantic_receipt_label` en `semantic_labels_match` | Technische vergelijkings-/suggestiehulp voor bontekst, géén persistente bewezen productidentiteit; bronautoriteit blijft `external_article_product_link_service.normalize_external_link_receipt_text` voor bevestigde bewijsvelden | Verschillende niveaus: normalisatie voor suggesties mag nooit bevestigde Catalogusmatcher of verplichte strikte winkeltuple vervangen |
| `external_product_identity_policy.assert_external_product_identity_compatible` | Defensieve retailermarkering/merkcompatibiliteit bij externe verrijkingsvoorstellen | Een merkconflict weigert onveilige overname; deze policy creëert zelf geen GTIN, centrale match of huishoudartikel |
| `canonical_inventory_identity_service.apply_inventory_purchase_by_identity` en `get_inventory_total_by_household_article` | Centrale voorraad-ID `(household_id, household_article_id, location)`; zowel actuele `main.py` als `historical_household_stock_writer` roepen de aankoopautoriteit aan | Een bonimport is niet gelijk aan voorraad en historisch herberekenen heeft andere transactieregels. Nieuw voorraad-algoritme in een bon-/onboardingadapter is verboden |

### Bevestigd aanroeppad voor nieuwe en historische bonnen

- De actuele Kassa-aanroep in `backend/app/main.py` gebruikt
  `resolve_stock_household_article`; de historische
  `historical_household_stock_writer._prepare_historical_article_links`
  gebruikt **dezelfde functie** uit
  `receipt_stock_review_service` en creëert geen nieuwe resolver.
- Beide voorraadschrijfpaden gebruiken
  `canonical_inventory_identity_service.apply_inventory_purchase_by_identity`
  en de bestaande event-/projectiebewaking.
- Bonnaam- en productfamiliebevestiging vormen beveiligde
  **centrale Artikelbeheer-acceptatiepaden**, geen naam- of code-only
  productidentiteitsregel voor huishoudens.
- Het bewijzen van één canonieke productidentiteit, het corrigeren van
  dubbele centrale `global_products` en het voorzichtig herstellen van
  dubbele `household_articles` zijn drie verschillende operationele
  procedures. Dit contract autoriseert geen van de twee datamerges.

Deze aanvullende matrix is gebaseerd op actuele bronfuncties en de specifieke
schrijfqueries. Een onafhankelijke controle van daadwerkelijk voorkomende
dataduplicaten in live huishoudens blijft buiten deze niet-destructieve code-PR.


### Herstel bonregel → canonieke GTIN-schrijfgrens

Tijdens de afsluitende callsite-audit is een resterende echte vermenging
gevonden in `receipt_stock_review_service.resolve_stock_household_article`:
bij een al bekende `matched_global_product_id` kon
`line.external_article_code` als parameter `barcode` aan
`main.ensure_household_article_for_global_product` worden doorgegeven.
De laatste writer kon die waarde als `product_identities.identity_type='gtin'`
persistenteren. Dit is **geen** toegestane compatibiliteitsadapter.

De gecorrigeerde gemeenschappelijke resolver gebruikt uitsluitend het
afzonderlijke bronveld `barcode`, laat de bestaande
`barcode_identity_service.strict_receipt_gtin_key` de checksum en structuur
controleren en raadpleegt daarna `barcode_scope_service.classify_barcode_scope`.
Een retailer-SKU, ongeldige barcode of restricted-circulationcode mag niet
als GTIN naar de centrale writer. Een echte valide mondiale barcode wordt
ongewijzigd doorgegeven, zodat bestaande conflictchecks intact blijven.
Het contract geldt **zowel voor Kassa als voor historische verwerking**.
Negatieve tests staan in `test_receipt_stock_review_service.py`, met
en zonder historische onboarding. De correctie verandert geen bestaande
`global_products`, `household_articles` of voorraadrecords; bestaand
onjuiste database-identiteiten vereisen een afzonderlijk bewijsgericht
datacorrectieproces en mogen niet blind worden samengevoegd.


**PR745, 12 december 2026:** het aanvullende PO-besluit 1B/4A/26A laat een afzonderlijke private huishoudidentiteit toe voor betrouwbare fysieke aankopen met een nog niet bewezen gelijkwaardige naamvariant bij dezelfde SKU. De bestaande `receipt_stock_review_service` blijft de enige autoriteit: exacte of beperkt aantoonbaar equivalente private labels, unieke doelselectie, barcodecontrole en dezelfde huishouden/SKU-lock; verschillende namen zonder gelijkwaardigheidsbewijs worden niet geforceerd gekoppeld. De bestaande strikte Catalogusautoriteit blijft ongewijzigd. Geen tweede herkenner of Werkvoorraad.


### Verwijderde Catalogusproducten en synoniemgroepen (PR #745)

Een expliciet soft-verwijderd centraal product (status `deleted`) neemt niet deel aan de actieve synoniemgraaf. Bestaande bevestigde relaties met zo'n product blijven als historische gegevens behouden maar worden logisch uitgesloten, zowel in de centrale graaf als in de huishoudelijke voorraad-/cadansresolver en de onafhankelijke audit. Er ontstaat nooit een nieuwe verbinding via een verwijderd product. Andere inactieve of ontbrekende producten, dubbele huishoudrepresentaties en te grote groepen blijven fail-closed. Het bestaande historische voorraad-/cadansonderhoud blijft de enige schrijver. De Catalogus-bulkverwijderroute weigert een selectie met nog bevestigde relaties naar niet-verwijderde producten, atomair onder dezelfde lock als bevestigen/ontkoppelen. Eerst expliciet ontkoppelen; geen impliciete verwijdering van bevestigde relaties of historische gegevens. Heractivering van dezelfde centrale identiteit behoudt de oorspronkelijke bevestigde relaties; er wordt geen nieuwe relatie afgeleid.


### AH koopzegelbetaling met retour PIN (PR #745)

Een positieve retourbetaling wordt alleen als wisselgeld bij koopzegelverzilvering herkend wanneer de originele, hash-gebonden PDF een exclusief en eenduidig betaalblok bevat: BETAALD MET / KOOPZEGELS / TERUG / RETOUR PIN. PDF-totaal, API-totaal, retourbedrag en betaald bedrag moeten exact aansluiten; geen negatieve fysieke regels, andere betaalwijzen of overige parserwaarschuwingen. De bestaande canonieke parser behandelt de verzilvering als afzonderlijke betaalregel, niet als aankoop, korting, fysieke retour of extra koopzegelaankoop. Dezelfde bestaande import-/historische route kan een onbeoordeelde bon met ongewijzigde, exact vergelijkbare bronregels financieel aanvullen nadat het originele PDF duurzaam beschikbaar is. Geen vervanging van bestaande bonregels, geen voorraadboeking, geen wijziging van de originele importkwaliteitsobservatie of bronbestanden. Herhaling is idempotent. De bestaande rapportage van gekochte zegels blijft een aankoopoverzicht; deze wijziging introduceert geen berekend actueel spaartegoedsaldo.


### PR745 3D — beperkte positieve verbruiksclassificatie

De bestaande exacte levensmiddelenlijst in `product_taxonomy_store.infer_food_consumable_from_seed` is aangevuld met eenduidige voedselnamen die eerder buiten de dekking vielen. Alleen exacte normalisatie, geen nieuwe substring- of merkheuristiek. De bestaande `fill_unknown_catalog_consumables`-route behoudt haar NULL-, herkomst-, historie-, actieve-Catalogus- en huishoudguards; de bestaande expliciet bevestigde Catalogusbeslissing behoudt voorrang (13B). Niet-herkende, afgekorte generieke of ambigue namen worden niet als Nee of Ja ingevuld. Onbekend blijft de bestaande huishoudautomatisering volgen (14A). Er ontstaat geen nieuwe classificatie-, match- of voorraadschrijver. De bestaande taxonomie- en herkomsttests dekken de uitbreiding en de ongewijzigde schrijfbescherming. Geen productidentiteit afleiden uit deze namen.


### PR745 3D — dekking exacte voedseltermen

De bestaande positieve taxonomie-authority krijgt aanvullende algemene, exact genormaliseerde levensmiddelentermen. De bestaande voorrang van actieve bevestigde Catalogusbeslissingen, herkomstbescherming en huishoudscope blijven onveranderd; er wordt geen tweede matcher of writer toegevoegd. Conform besluit 12B blijft automatische naamclassificatie beperkt tot herkenbaar voedsel. Niet-eetbare verbruiksartikelen en expliciete Nee vereisen een bevestigde beslissing; een onbekende naam wordt niet automatisch Nee. Testen dekken positieve en dubbelzinnige termen, en de bestaande historische NULL-only route. Geen lokale praktijkgegevens, identifiers of bonnen opgenomen.


### PR745 3D — uitgebreid PO-besluit 12B (15 december 2026)

De canonieke taxonomie biedt infer_consumable_classification (Ja/Nee/NULL); de oude food-hint blijft voor voedselgerichte diagnostiek en de boolean-adapter voor bestaande presentaties. Exacte niet-eetbare verbruiks- en duurzame namen worden alleen als attribuut herkend. De bestaande automatische herkomstroute onderscheidt automatic_positive en automatic_negative. De centrale persist_unknown_consumable-helper wordt door live en historische NULL-reparatie gebruikt, met behoud van huishouden, actieve identiteit, herkomst/historie en bevestigde Catalogusbeslissingen. Nieuwe artikelen krijgen dezelfde tri-state-classificatie en herkomst. Historische read-only replay gebruikt de opgeslagen classificatie; onbekend blijft huishoudbeleid volgen, en de bestaande writer synchroniseert en herrekent in dezelfde transactie. Geen aparte naam- of voorraadschrijver. De bestaande testmodules voor taxonomie, herkomst, historische reparatie en Catalogusvoorrang bewaken deze uitbreiding. Eerdere voedsel-only beperking hierboven is hiermee vervangen; overige contracten blijven gelden.


### PR745 4F — exacte historische voorspelgrens

TEST_LEVEL_PROVISIONAL: L. De ongemuteerde historische baselineprojectie vergelijkt interval-geschaalde hoeveelheden exact vóór conversie naar float. Een voorspelde voorraad precies op de minimumgrens signaleert; werkelijk positieve restvoorraad boven de grens wordt niet met een willekeurige epsilon weggepoetst. De onafhankelijke audit gebruikt kruisvermenigvuldiging vanuit de oorspronkelijke aankoopkalender. Dezelfde bestaande helper bedient individuele en bewezen groepsprojecties; geen nieuwe voorraadschrijver of wijziging van de actuele voorraad. Synthetische tests voor onder/op/boven de grens en groepsprojectie. Praktijkbewijs voor de volledige API/UI en actuele aankopen blijft afzonderlijk vereist.


### PR745 4F — AH-PDF-verificatiebewijs

TEST_LEVEL_PROVISIONAL: L. De bestaande geauthenticeerde PDF-terugval geeft bij de bestaande onverifieerbare controles een vaste checkpointcode mee. Alleen negen allowlisted codes worden via de reeds bestaande persoonsgebonden AH-importuitkomst als aanvullend bewijs geteld. De primaire foutcategorie, gedeeltelijke-historiebewijsvoering, retry, bron-, parser-, identiteit- en financiële afwijzingsvoorwaarden blijven ongewijzigd. Geen extra mislukte bon tellen, geen ruwe fouttekst, PDF-inhoud, bonidentiteit of credentials opslaan in de diagnose. Geen broncontrole versoepelen zonder concreet bewijs. Het volgende normale herhaalresultaat moet de werkelijke blokkade bevestigen; oudere uitkomsten hebben geen checkpointbewijs.


### PR745 4F — exclusieve AH-koopzegeluitbetaling zonder artikelen

TEST_LEVEL_PROVISIONAL: L. Broncontrole bevestigt een aparte bestaande documentvorm: expliciet nul artikelen en nul subtotaal/totaal, uitsluitend koopzegeltender met hetzelfde positieve retour-PIN-bedrag. Breid de bestaande AH-betaalblokautoriteit en geauthenticeerde PDF-terugval uit; alleen met exact leeg aankoopblok, consistent nulbedrag in de API en PDF, en zonder conflicterend artikel- of financieel bewijs. Een aanwezige API-retourbetaling moet overeenkomen; een ontbrekende observatie wordt niet als API-feit aangevuld. De bewezen tender en retourbetaling zijn twee niet-additieve financiële betaalregels, geen gekochte zegels of fysieke artikelen. De bestaande PDF-fallback blijft review-only, met originele bronbytes en digest, persoonlijke identiteit, opslag- en duplicaatguards. Geen automatisch goedkeuren, geen nieuwe saldoberekening, geen voorraadschrijver of wijzigingen aan gewone productbonnen. Synthetische tests voor nulbon, ontbrekende versus conflicterende API-retour, gratis fysieke regels, andere betaalwijzen, onbetrouwbare injectie en financiële regelrol. PostgreSQL- en lokale praktijkacceptatie blijven vereist.


### PR745 4F — canonieke acceptatie exclusieve uitbetaling

TEST_LEVEL_PROVISIONAL: L. De praktijkproef 1.12.510 toont nog acht geweigerde bonnen met de algemene validatiefout. De bestaande canonieke body vereist een productachtige regel en weigerde de uitsluitend financiële betaalregels. Behoud die eis voor overige scannerresultaten; alleen de expliciete AH-nulbonvorm (twee overeenstemmende positieve betaalregels, nul charges, retailer-PDF-reviewcontext, geen productidentiteit) krijgt een structurele uitzondering. De geauthenticeerde broncontrole en PDF-integriteit blijven aan de bestaande AH-fallback/import gebonden; geen automatische goedkeuring. De reeds bestaande PostgreSQL-authority voert nu ook de AH-fallbacktestmodule daadwerkelijk uit. De rollback-only proef gebruikt de bestaande volledige import-, scanner-, opslag- en duplicaatroutes, echte advisory lock en de bestaande spaarzegelprojectie; controleert geen voorraadartikelen, events of gekochte zegels. Praktijkacceptatie vereist opnieuw de echte acht bronbonnen. Geen algemene acceptatie van willekeurige payment-only scanneroutput.


### PR745 5K — eerste gecontroleerde promotie-uitsluiting

TEST_LEVEL_PROVISIONAL: L. Hergebruik de bestaande AH-nulwaardecampagne-authority (`receipt_spaarzegels_terms.json`, `is_ah_zero_value_campaign_label`, `_ah_missing_code_line_type`) voor de door de PO bevestigde gratis MINI-regel. Geen prijs- of naamheuristiek buiten de bestaande voorwaarden. De historische writer voert dezelfde bronreplay uit met digest-, correctie-, identiteits- en voorraadbescherming. De bestaande PostgreSQL-proef wordt voor MINI herhaald, inclusief geweigerde tampering en handmatige validatie, baseline-expiratie en idempotentie. Het generieke, Superuser-only bewerkbare register en scherm zijn een volgende implementatie-eenheid; geen tweede runtime-authority introduceren.

### Stap 5K — centraal uitsluitingsregister

De actuele uitsluitingsbeslissing komt uit `receipt_exclusion_rule_versions` (laatste versie per regel). De bestaande digitale bonnormalisatie ontvangt een expliciete snapshot; een lege snapshot is geen terugval naar de oude seed. Exacte winkel, genormaliseerde bonnaam, winkelartikelnummer, nulbedrag, ontbrekende barcode en eventuele aankoopdatumgrenzen zijn vereist. Betaalde regels blijven ongewijzigd. Bestaande bronbonnen worden nooit gewijzigd. Historisch herstel blijft begrensd tot het bestaande bewezen AH-nulcodeherstel; deactiveren herstelt niet automatisch eerder gecorrigeerde historie.

### Exacte nummerloze bonreferentie en digitale Jumbo-koopzegels (28 december 2026)

- **Catalogusautoriteit:** de bestaande `resolve_catalog_identity` ontvangt in de bestaande Kassa-synchronisatie voortaan de exacte bonomschrijving voor fysieke regels zonder winkelartikelnummer. De bevestigde winkeltuple blijft verplicht voor herkenning zonder barcode; een nummer-, naam- of GTIN-fallback wordt niet toegevoegd. Bestaande conflicterende centrale of huishoudclaims en gewijzigde bronfeiten blokkeren de nieuwe directe referentie. De bestaande historische writer mag een ontbrekende referentie op een reeds bestaand, passend en bewezen eigen huishoudartikel invullen onafhankelijk van de voorraadhoeveelheid. Aanmaak/selectie van een nieuw huishoudartikel vereist onveranderd betrouwbare voorraadeenheden. Beschermde historische huishoudankers blijven reviewbaar; dit is geen toestemming om ze te mergen of te herschrijven.
- **Niet-fysieke regels:** `receipt_spaarzegels_terms.json` bevat één exacte Jumbo-bronomschrijving voor digitale koopzegels; `spaarzegels_terms` ontsluit die. De bestaande structured-retailer normalizer en signed-source validator verwerken de expliciete nummerloze, niet-negatieve geldregel als loyaliteit zonder wijziging van oorspronkelijke bron, bedrag of browser-wirecontract. De centrale bronprojectie sluit ook de oude nummerloze kandidaatomschrijving uit; een werkelijke barcode of SKU en soortgelijke namen blijven onderscheiden.
- **Historisch herstel:** verruim de bestaande AH-rolreparatie tot dezelfde bewaakte nonproduct-replay voor Jumbo; geen parallel proces. Verifieer originele retailerbron, hash, exacte regelverzameling, geldbedragen, huishoudownership, ongewijzigde bon, huidige rollen, ontbrekende identiteit en afwezigheid van gebruikers-/voorraadhistorie. Hergebruik de bestaande loyaliteitstransactieprojectie en historische baseline-writer; verander geen bronbedrag, betaalregel, Catalogusproduct of huishoudartikel. Ontbrekend of conflicterend bewijs blijft ongewijzigd.
- **Regressies:** bestaande structured-receipt-, Artikelbeheer-bronprojectie- en historische PostgreSQL-contracttests uitgebreid met synthetische positieve/negatieve voorbeelden, exacte bevestiging, isolatie, voorraad- en financiële invarianten, bronhash, uservalidatie en idempotentie. Geen nieuwe matcher, woordenlijst, service, schema, API, worker of workflow. Nieuwe voorraad-/datacorrectie op echte bonnen vereist afzonderlijk aantoonbaar praktijkbewijs.
