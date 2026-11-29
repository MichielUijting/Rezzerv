# PR #732 / Artikelbeheer / Catalogus — één functionele autoriteit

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
| Huishoudspecifieke `consumable` en instellingen | `household_consumable_review`, `temporary_consumable_automation_policy`, `product_day_auto_consume_service` | Hergebruikt de huishoudbeslissing en overschrijft geen expliciete of onbekende legacy-keuze |
| Historische fysieke bonregels en inleesperiode | Bestaande receipt-/queue-/statusautoriteiten, geen zichtbare fictieve Kassa-goedkeuring | Alleen PR #732-specifieke orchestratie en historiedatum; bronbon blijft onveranderd |
| Historische automatische voorraad en aankoopcadans | `historical_household_stock_source` + `historical_household_stock_replay` + `historical_household_stock_writer` | Eén idempotente huishoudgebonden onderhoudstransactie, geen parallelle voorraadwriter |
| Bewezen oude huishoudartikel-doublures | `historical_household_duplicate_repair` in de bestaande onderhoudstransactie | Alleen aantoonbaar veilige gevallen, zonder enige centrale Catalogusmutatie |

## Grenzen die *niet* op naam mogen worden samengevoegd

1. `catalog_identity_live_repair_service` koppelt een **centraal product** aan een huishoudartikel; de nieuwe historische doublure-reparatie richt zich op **twee reeds bestaande huishoudartikelen** met verwijzingen, handmatige instellingen en voorraad. Dat zijn verschillende schrijftaken. Zij mogen uitsluitend gedeelde bewijs- en lock-/veiligheidsprimitieven hergebruiken, niet één generieke willekeurige merge.
2. `receipt_stock_review_service._confirmed_catalog_product_for_receipt` is uitsluitend nog een compatibiliteitsadapter naar **`catalog_identity_resolution_service.resolve_strict_confirmed_receipt_identity`**. Die vereist de bestaande exacte **winkel + bontekst + code**-bevestiging en barcodeconsistentie. `resolve_catalog_identity` ondersteunt aanvullend bepaalde **code-only** of GTIN-routes. Beide beslissingen zijn nu in dezelfde Catalogusservice gehuisvest, maar worden **niet** ten onrechte één ruimere kassabonroute. Gerichte negatieve tests borgen dit onderscheid.
3. Bonnaamalias, winkeltaxonomiesynoniem en **bevestigd Catalogus-productsynoniem** zijn verschillende typen kennis. Geen daarvan mag op naam alleen een Catalogusproduct of huishoudartikel afdwingen.
4. `consumable` (huishoudelijke verbruikseigenschap) is geen GS1 GPC- of CBS-classificatie; ontbrekende herkomst van een vroegere `false` mag nooit door taxonomie worden overschreven.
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
