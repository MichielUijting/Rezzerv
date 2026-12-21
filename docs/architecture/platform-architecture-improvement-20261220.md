# Inhuis — structureel architectuurprogramma

Status: eerste broncode-audit en implementatiecheckpoint, geen integrale eindacceptatie.
Nulmeting: `main@bed4ae950ba606976b6b114b5f27de6523a53c02`, versie 1.12.561 (PR #748 in main).
Deze opdracht is een gefaseerde verbetering van de bestaande applicatie, geen herbouw.
De bindende domeincontracten in AGENTS.md blijven van kracht. De onderstaande
vervolgpunten zijn geen toestemming voor datamutatie of productiepublicatie.

## Nulmeting en bewijsgrenzen

De volledige getrackte boom is lokaal beschikbaar: 2.623 paden, waaronder 353
onder `frontend/src`, 692 onder `backend/app`. De statische inventaris bestrijkt
frontend, backend, packaging Android/iOS, PostgreSQL/Alembic, API, UI en CI.
Een AST-vergelijking over Python-functies bracht letterlijk overeenkomstige
implementaties aan het licht; overeenkomst in tekst alleen is geen bewijs dat
beide runtimepaden bereikbaar zijn of dezelfde functionele betekenis hebben.
Dit is een eerste inventaris, geen uitputtend gecontroleerde callgraph of live
performanceprofiel. Geen gebruikersdatabase, winkelaccount, productieomgeving
of winkelprovider is benaderd. Geen onbewezen performancewinst claimen.

### Bewezen bevindingen en prioriteit

| ID | Actuele bron en waarneming | Oorzaak / risico | Oplossing / verwacht resultaat |
| --- | --- | --- | --- |
| A01 | `frontend/src/features/storeConnections/nativeAhTransport.js` en `packaging/mobile-inhuis-app/app-contract.mjs` bevatten equivalent geïmplementeerde AH-launch-URL-admissie. Beide zijn actieve callers (`StoreConnectionsPage.jsx`, `app.mjs`). | Twee onafhankelijke beveiligingsbesluiten kunnen divergeren. | **Eerste PR:** één pure technische validator in de gedeelde frontendbron; beide grenzen blijven hem zelf uitvoeren. Bestaande exports blijven aliases, geen tweede implementatie. Contracttest verifieert identiteit van de functies én bestaande acceptatie/weigering. |
| A02 | `_set_session_cookie` heeft dezelfde signature en AST-body in `backend/app/api/server_session_routes.py`, `session_household_routes.py` en `household_invitation_acceptance_routes.py`. | Afwijkende cookie-instellingen bij registratie, login, toetreden of wisselen van huishouden kunnen ontstaan. | Centraliseer in één bestaande session/API-authority, behoud alle TTL/context/cookiecontracten, volledige autorisatiematrix + uitnodigings-/sessieregressie. |
| A03 | `backend/app/services/receipt_status_baseline_service.py` naast package `receipt_status_baseline_service/__init__.py`; package meldt expliciet dat hij normale Python-imports overschaduwt. Tests `test_receipt_status_baseline_platform_authorization.py` en `postgresql_receipt_residual_portability_selftest.py` lezen ook het sibling-bestand by path. | Broninspectie kan een andere implementatie toetsen dan runtime; losweg verwijderen breekt tests/historische tooling. | Bewijs eerst alle imports, directe bestandsconsumenten, v4-shim en toepasselijke statuscontracten; migreer tests naar actieve authority en verwijder alleen aantoonbaar niet-actieve duplicaten. Bewijs importresolutie + ketenregressie. |
| A04 | `inventory_desktop_pagination_routes.py` en `inventory_pagination_routes.py` hebben afzonderlijke SQL-projecties; desktop importeert al gedeelde identiteit/join/naamexpressies uit mobile. | Dubbele actieve-voorraadfilters en context-/queryprojecties kunnen verschillen; presentatievorm rechtvaardigt niet een tweede identiteit- of voorraadregel. | Behoud gedeelde identiteit en verschillende noodzakelijke responsevormen; vergelijk identieke datasets en queryplannen, centraliseer de gedeelde query/service-authority zonder gegevensmutatie of terugval naar naamidentiteit. |
| A05 | Android `packaging/mobile-inhuis-app` is een InAppBrowser-shell met providerbridges. iOS `packaging/ios-inhuis-probe` is een testserver-/feasibility-schil; de lokale probe heeft alleen technische fixtures. Configs hebben testidentiteiten, er zijn geen getrackte `assetlinks.json`, AASA, AndroidManifest of iOS-entitlements. | Geen bewijs van productie App/Universal Links of stabiele release-identiteiten; platformverschillen in techniek zijn echt. | Bouw voort op Capacitor en gedeelde frontend, geen tweede UI. Ontwerp stabiele release-identiteiten, expliciete domeinconfig, HTTPS-verificatie, veilige uitnodigingshandoff, debug/test vs release-keybeheer. Externe verificatie/publicatie apart; geen productieclaim. |
| A06 | `nativeJumboTransport.js` en `nativeLidlTransport.js` delen shell, nonce, auth-change cleanup en postingstructuur maar hebben verschillende request-/ACK-protocollen; AH leest eveneens de Jumbo-naamgegeven session helper. | Cross-provider technische lifecycle kan uiteenlopen, terwijl protocolverschil functioneel noodzakelijk kan zijn. | Maak één transport-lifecycle zonder eigen functionele besluiten; behoud provideradapters en afzonderlijke bronprotocollen. Bewijs sessie/huishoudenwissel, stale ACK, replay, cancel en verlies van bridge met bestaande contracts. |
| A07 | `StoreConnectionsPage.jsx` is één scherm voor onboarding en Instellingen (2.449 regels), met meerdere effecten, 10s history polling en aparte AH status/activity polling. | Veel verantwoordelijkheden in één orchestrator; overlap en requestbelasting zijn onderzoekspunten, geen bewezen runtime-dubbelaanroep. | Scheid state/projectie/transport van presentatie via bestaande `onboardingStoreConnections.js` en backend `store_onboarding_progress_service.py`; meet overlappende requests per scenario en consolideer alleen bewezen overlap; behoud duurzame verwerking en selectie. |
| A08 | `backend/app/main.py` 20.416 regels; `frontend/src/features/receipts/KassaPage.jsx` 3.823 regels; `frontend/src/pages/Voorraad.jsx` 1.979 regels. Bestaande API-routers, UI-componenten en services zijn er al. | Grote modules maken impact lastig aantoonbaar; grootte op zichzelf bewijst geen fout of traagheid. | Per domein eerst callers en tests, dan gerichte extractie van bestaande verantwoordelijkheid; geen wholesale rewrite of tweede service. |

### Bestaande centrale voorzieningen bewust behouden

- **Gebruiker en huishouden:** sessie-, autorisatie- en membershipservices,
  bestaande uitnodigingsroutes; backend blijft enige security-authority. Nieuw
  huishouden en genodigde hebben verschillende toegestane aanvangscondities,
  niet verschillende regels voor persoonlijke import. `InvitationAcceptancePage`
  verifieert de servercontext; `AppRouter` gebruikt voor beide winkelonboarding
  dezelfde `StoreConnectionsPage` met `onboardingMode`.
- **Historische aankopen:** `store_onboarding_progress_service`,
  `retailer_import_queue`/worker, `personal_retailer_history_service`,
  `receipt_historical_import_policy`, `historical_household_stock_writer` en
  bestaande stock-/cadence-services. Persoonlijke koppelproof versus gedeelde
  voorraad blijft onderscheiden, geen tweede historische engine.
- **Artikelen/Catalogus:** `catalog_identity_resolution_service`,
  `canonical_inventory_identity_service`, `article_synonym_service`,
  `receipt_line_classifier`, `receipt_exclusion_register` en de autoriteitskaart
  `pr732-article-catalog-authority-map.md`/PR745-besluiten. Per beslissing
  bevestigde Catalogusidentiteit, winkeltuple, alias, huishoudartikel en
  voorraadbeweging apart traceren; geen herimplementatie of datamerge.
- **Kassa/Uitpakken/Voorraad/Bijna op/Winkelen:** bestaande
  `receipt_inventory_lifecycle_service`, `almost_out_group_service` en
  `shopping_list_service` zijn startpunten voor end-to-end bron-/calleraudit.
  De statusbaseline-SSOT en PostgreSQL-keten blijven leidend. A03/A04 isoleren
  concrete verbeteringen; geen claim dat alle overige routes al uniform zijn.
- **UI:** `AppShell`, `MobileAppChrome`, `Header`, `DataTable`, `Table`,
  `Pagination`, `MobilePagination`, `AppFeedbackProvider` en
  `CatalogArticleThumbnail` bestaan. Onderzoek alle schermvarianten op werkelijk
  hergebruik, inclusief sticky chrome, selectie, detail, loading en overlays;
  behoud afmetingen/layoutcontract en bewuste mobiele presentatieverschillen.
- **Database:** bestaande PostgreSQL 17/Alembic schema-authority en gescheiden
  migrator/runtime-rollen behouden. Geen operationele SQLite-fallback toevoegen.
  Onderzoek queryplannen, locks, transactiegrenzen en bestaande queue-perf met
  uitsluitend synthetische/CI-data. N+1, dubbele query of latency eerst meten.
- **CI:** PR #748 zit in main. Exact-native-bewijs hergebruiken conform
  dezelfde PR/base/head/workflow/contract en onafhankelijke terminale controle;
  F7 Full ongewijzigd. Geen nieuwe workflow voor de eerste stap: bestaande
  onboarding-, frontend- en native contracts worden gebruikt.

## Doelarchitectuur

```text
Desktop / Android Capacitor / iOS Capacitor
  └─ dezelfde React-functionaliteit, componenten, state en API-contracten
     └─ adapter voor technische capabilities (link, browser, camera, lifecycle)
        └─ één FastAPI-backend: autorisatie → domeinservice → datalaag
           ├─ persoonlijk onboarding-/retailer-runcontract
           ├─ canonieke bon-/artikel-/voorraad-/prognoseketen
           └─ PostgreSQL + bestaande geautoriseerde achtergrondverwerking
```

Platformdetectie mag de beschikbare technische capability kiezen, nooit een
alternatieve bedrijfsregel of een schijnsucces. Geen automatische browserroute
als een vereiste native capability ontbreekt. Een bestaande handmatige,
expliciete winkelimport is geen onboardingfallback en wordt niet zonder
impactbewijs weggehaald. Platformschillen en backend toetsen afzonderlijk hun
vertrouwensgrens; de technische frontends delen waar mogelijk dezelfde pure
policy, maar dat vervangt nooit onafhankelijke server-side autorisatie.

## Gefaseerde PR-volgorde en bewijs

PR's blijven Draft en worden niet gestapeld op ongeaccepteerde productiewijzigingen
zonder expliciete technische afhankelijkheid. Herijk iedere volgende PR tegen
actuele main/open PR's en de geldende domeincontracten.

1. **A01** gedeelde technische AH-launch authority + bestaande CI-contracten
   (deze PR). Geen semantiek-, route-, cookie- of databasewijzigingen.
2. **A02** centrale sessiecookie- en onboarding-auth-grens; audit registratie,
   uitnodiging en hervatten; bewijspoort: sessie-, membership-, isolatie- en
   autorisatiematrix op exacte kandidaat.
3. **A06/A07** gemeenschappelijke native capability/lifecycle en onboarding
   orchestrator, in afzonderlijke PR's; bewijs identieke functionele state,
   providerprotocollen, selectie AH/Jumbo/Lidl, hervatten en voltooiing voor
   beheerder en genodigde. Praktijkacceptatie per beschikbare adapter.
4. **A05** appstore-voorbereiding: stabiele release-identiteit/signingconfig en
   geverifieerde HTTPS-linkcontracten, daarna veilige installatie-/invite-resume
   en providerreturn. Werkelijke domein-, certificaat- en winkeltoestemming als
   afzonderlijk bewijs; keuzes met blijvende externe gevolgen aan PO voorleggen.
5. **A03** bewijs status-authority en verwijder shadow-code met aangepaste
   broncontracten die de echte runtime controleren; behoud volledige status- en
   canonical PostgreSQL-keten.
6. **A04** gedeelde voorraadprojectie en vervolgens audit van Catalogus,
   artikelidentiteit, matching, historische/actuele bonverwerking en Bijna op/
   boodschappen. Splits uitsluitend bewezen dubbelbeslissingen in eigen PR's.
7. **A08** uniforme UI en gemeten performance, per domein: aantal API-aanroepen,
   query count en p50/p95/werkelijke verwerkingstijd met gelijke synthetische
   datasets voor/na. Geen laadindicator als vervanging voor verbetering.
8. Eindvalidatie en bindende regels bijwerken met de inmiddels geteste,
   afgedwongen grenzen; uitbreiden van bestaande architectuur-/CI-contracten per
   fase, niet pas op het eind. Geen reeds geldig testbewijs opnieuw uitvoeren.

Een geplande PR is geen bewijs van een voltooide wijziging. De integrale audit
blijft doorlopen: elk domein vereist expliciete runtime-callers, mogelijke
compatibiliteitsconsumenten, acceptatiecontracten en gemeten resultaat vóór
verwijdering of consolidatie. Open #661 (ED1 latere opruiming), #570 (standalone
packaging) en #234 (Inzichten-prototype) blijven buiten deze kandidaat; #661 kan
relevant zijn voor latere externe-databaseaudit. Geen wijzigingen aan deze PR's.


## Increment A06 — gemeenschappelijke native transportgrens

Technische afhankelijkheid: A01 (PR #749, kandidaat
`698c80b35ba4440e7def4f61b2bff8ee6d2f7419`) centraliseert de AH URL-policy
die ook A06 moet hergebruiken. A06 is een afzonderlijk increment, alvast
voorbereid op die exacte kandidaat zonder A01 te wijzigen. Het verandert
geen A01-besluit, backend, cookiecontract of aanname over appstorepublicatie.
A02 (sessiecookie-authority) blijft een apart increment. Voor de volgende
Ready-kandidaat moeten A01 in main, de actuele base/head, de volledige delta,
versie en kandidaatgebonden tests opnieuw worden gecontroleerd.

**Impact/oorzaak:** vóór A06 hadden Jumbo en Lidl aparte implementaties
van de capability, nonce, auth-change cleanup en post/relay. AH en Login
importeerden generieke techniek uit Jumbo. Een native post-fout kon een
listener achterlaten; daarnaast controleerde het uitnodigingsscherm vanaf
andere OS alleen de aanwezigheid van een globaal shellobject.

**Implementatie:** `nativeRetailerTransport.js` bevat één gedeelde
capability-/request-/relay-autoriteit. AH hergebruikt de A01 URL-policy en
de requestbinding. Jumbo en Lidl gebruiken dezelfde relaylevenscyclus,
met behoud van de eigen origin-, berichttype-, handshake- en request-ID-
contracten. De frontendcaller kiest alleen de technische capability.
Gebruiker/huishouden, geselecteerde winkelreeks, persoonlijke import, ACK,
voorraadbewijs, API en database blijven bij de bestaande authorities.
Geen tijdelijke browserroute, extra UI-proces of datamigratie.

**Geautomatiseerde borging:** de bestaande goedkope onboarding-workflow
test dezelfde gedragscontracten op beide relays: correcte startbinding,
onjuiste kanaal/nonce, verkeerde command-origin, request-ID, kanaalwissel,
huishoudwissel, idempotent sluiten, geen resterende listeners na falende
start, AH-private HTTPS-start en ongeldige sessie. De bestaande
onboarding-, uitnodigings- en verplichte native contracts blijven gelden.
Dependency-paden van de bestaande gerouteerde authority worden uitsluitend
uitgebreid, geen extra workflow of extra eventtrigger. De in PR #748
gerealiseerde exacte native bewijsreuse en F7-inventaris blijven ongewijzigd.

**Beperking:** de codeconsolidatie maakt iOS nog niet tot een werkende
winkeltransportadapter en bewijst geen desktop-capability, App Links,
Universal Links, distributiesigning of performanceverbetering. Echte
praktijkproeven en kandidaatgate-evidence volgen conform de bindende regels.
