# Architectuur en datamodel

## Technische hoofdlijn

Rezzerv bestaat uit een React/Vite-frontend, FastAPI-backend, PostgreSQL 17, Docker Compose-runtime en GitHub Actions-gates.

**Toekomstontwerp, niet huidig gedrag:** [centrale hosting, mobiele apps en winkelkoppelingen](TOEKOMSTARCHITECTUUR-HOSTING-MOBIELE-APPS-WINKELKOPPELINGEN.md). De huidige lokale Docker-/Tailscale-werkwijze, gegevensopslag en winkelkoppelingen worden hierdoor niet gewijzigd.

Normale lokale runtime wordt gestart via `start.bat` en gebruikt gezamenlijk `docker-compose.yml`, `docker-compose.postgresql.yml` en Compose-profile `postgresql`.

Standaard lokale bindings:

- backend: `http://localhost:8011` naar containerpoort 8000;
- frontend: `http://localhost:5174` naar containerpoort 80;
- health: `http://localhost:8011/api/health`;
- PostgreSQL: `127.0.0.1:5432` naar containerpoort 5432.

PostgreSQL gebruikt de named volume `rezzerv_postgres`. Historische SQLite-bestanden zijn uitsluitend migratie-/rollbackartefacten en zijn geen actieve runtime-database.

## Database- en schema-authority

De PostgreSQL-credentials zijn operationeel gescheiden:

1. bootstrap-role - initialisatie van een verse PostgreSQL-cluster/database;
2. migrator-role - Alembic/schema-authority;
3. runtime-role - applicatie-DML, zonder schema-`CREATE`.

`MIGRATION_DATABASE_URL` gebruikt de migrator-role. `DATABASE_URL` gebruikt de runtime-role.

Alembic is de exclusieve schema-authority. Runtime/request-paden maken of wijzigen geen schema-objecten. Tijdens backend-start voert `app.runtime_preflight` de migratiepreflight met de migratorcredential uit en valideert daarna de runtimeverbinding tegen dezelfde schemahead.

De PostgreSQL-service geldt pas als operationeel gereed wanneer zowel migrator als runtime via TCP met hun eigen credentials kunnen authenticeren. Een bootstrap-only serverantwoord is daarvoor onvoldoende.

Zie `docs/project/POSTGRESQL-OPERATIONAL-STARTUP.md` voor de volledige operationele startupregels.

## Datalaag

De kernscheiding is:

1. **Global product** - centrale productkennis, identiteit en verrijking.
2. **Household article** - huishoudspecifieke representatie van een product.
3. **Inventory** - actuele voorraad binnen een huishouden.
4. **Inventory events** - aankopen, verbruik, correcties en verplaatsingen.
5. **Receipt/import** - bronregels die naar product en huishoudartikel worden gekoppeld.

Een centraal product mag nooit automatisch huishoudgegevens delen. Huishoudartikelen, locaties, voorraad en gebruik blijven per huishouden gescheiden.

**Catalogus en Externe databases zijn platformbrede domeinen.** De definitieve koppeling tussen een winkel-/bonartikel en een centraal product wordt centraal opgeslagen en geprojecteerd. `household_articles.global_product_id` blijft een huishoudspecifieke relatie en mag niet als fallback of blokkade voor een platformbrede Cataloguskoppeling worden gebruikt. Een platformbrede externe-databaseactie mag daarom niet stilzwijgend household articles, bonregels of purchase-importregels van één huishouden wijzigen.

## Identiteiten

Productidentiteiten omvatten onder meer GTIN/EAN/barcode, winkelartikelnummers, externe database-ID's en interne product-ID's. Normalisatie voorkomt duplicaten en ondersteunt koppeling.

Een centrale winkel-/bonartikelkoppeling kent twee expliciete identiteitsmodi:

1. **exact** — het centrale product heeft een geldige primaire GTIN/EAN, een bijpassende GTIN-identiteit en een actieve officiële GS1 GPC-classificatie;
2. **generic** — het centrale product is expliciet gemarkeerd met bron `external_databases_generic`, heeft geen GTIN, merk of variant nodig en heeft wél een actieve officiële GS1 GPC-classificatie. De bevestigde bonartikelkoppeling wordt daarbij gemarkeerd met `confirmed_by=external_databases_generic_link`.

De generieke modus is geen fallback op een incompleet exact product. Alleen een bewuste generieke gebruikersactie mag een GTIN-loos product als geldige centrale bonartikelkoppeling bevestigen. Andere incomplete Catalogusproducten blijven fail-closed.

Een afzonderlijke **stagingstatus** `classification_pending` is toegestaan voor
een expliciet door de gebruiker gekozen OFF-product met een gecontroleerde
GTIN, overeenkomende primaire GTIN-identiteit en compatibele artikel-/merknaam.
Dit product is zichtbaar in Catalogus met *Classificatie ontbreekt*. De
winkelartikelrelatie wordt duurzaam opgeslagen maar is geen volledige `exact`
of `generic` koppeling. De centrale kassabon- en voorraadconsumenten krijgen
haar uitsluitend terug wanneer een officiële actieve GS1 GPC Brick aanwezig
is. Externe databases 2 kan de pendingstatus wél lezen om het al gecatalogiseerde
artikel niet opnieuw als barcode-loos aan te bieden. Later classificeren maakt
de relatie automatisch effectief; er wordt niets stilzwijgend geclassificeerd
of in huishoudelijke voorraad geschreven. Het scheidingcontract tussen
`global_product`, huishouden en voorraad blijft ongewijzigd.
De nieuwe ED2-route `POST /api/external-databases/off/classify-pending`
is gebonden aan `platform.external_products.link_existing`. Zij valideert
de geselecteerde stagingrelatie, actieve centrale exacte GTIN-identiteit,
merkcompatibiliteit en de officiële achtcijferige GS1 GPC Brick opnieuw
onder één transactie. De canonieke officiële producttypegroep/
`product_group_memberships` én `global_product_gpc_bricks` worden
consistent ingevuld via bestaande services. Alleen als de bestaande
read-projectie daarna de bonartikelkoppeling daadwerkelijk als `linked`
beschouwt, wordt de transactie gecommit; anders volgt volledige rollback.
Er worden geen kassabonregels, huishouden- of voorraadposities gemuteerd.
De statusuitbreiding is een PostgreSQL-applicatiemigratie. De historische
SQLite-bronbaseline is onveranderlijk; de wachtstatus wordt daarin niet
geschreven en de handmatige OFF-route stopt daar veilig.

De ED2-verwijderactie is een afzonderlijke transactie, uitsluitend voor de
platform-Superuser. Zij legt de exacte getoonde bonartikelidentiteit vast in
`ed2_removed_articles` en zet alleen een uitsluitend aan de selectie
gekoppeld `global_products.status` op `deleted` (soft-delete). De
historische brontabellen, huishoudartikelen, voorraad en productidentiteiten
worden niet gemuteerd. De backend herleidt de identiteit opnieuw en weigert
gedeelde Catalogusproducten of synoniemen; een gedeeltelijke verwijdering
is niet toegestaan. De nieuwe PostgreSQL-tabel gebruikt de
onderhouds-write-barrier. De hoofdactie **Ontkoppelen** blijft onafhankelijk.

De expliciete ED2-bulkactie voor **ontkoppeling van OFF** wijzigt alleen
gecontroleerde `external_article_product_links` met OFF-herkomst: van
`confirmed` of `classification_pending` naar `inactive`. De actie legt de
ontkoppeling vast met `confirmed_by=external_databases_off_unlinked`, zodat
een historische impliciete GTIN-match de verbroken koppeling niet onmiddellijk
kan herstellen. Een later nieuw expliciet bevestigd verband gaat boven die
ontkoppelmarkering. De selectie wordt onder dezelfde databasetransactie opnieuw
herleid en volledig geverifieerd; gedeelde centrale links moeten integraal
geselecteerd zijn. Bij twijfel wordt de volledige transactie teruggedraaid.
Deze bulkactie schrijft nooit in aankoop-, bon-, Catalogus-, huishoud- of
voorraadtabellen; de oudere kandidaat-ontkoppelroute met andere semantiek
wordt hier uitdrukkelijk niet aangeroepen.

Een expliciete huismerkmarker in de bontekst is onderdeel van de **exacte** identiteitsbewaking: bij een herkenbare marker van de winkelketen (zoals `AH` bij Albert Heijn) moet een exact extern product een passende merkidentiteit aantonen. Een conflict wordt voor exacte koppelingen in automatische kandidaatselectie, write-route en read-projectie fail-closed behandeld. Handmatig zoeken mag conflicterende producten wel als niet-koppelbare zoekresultaten tonen. Een expliciet generieke koppeling valt niet onder deze exacte merkregel, omdat zij bewust geen merkidentiteit claimt.

## Migraties

Databasemigraties worden gefaseerd uitgevoerd. Per release geldt één hoofddoel met expliciete basisversie, doelversie, schemawijziging, backfill, compatibiliteit, herstelpad en regressietestscope.

Voor de SQLite → PostgreSQL-transitie geldt dat historische productie-SQLite niet als fictieve Alembic-revision wordt gestampt. Historische data wordt eerst tegen een verse canonical SQLite op de actuele Alembic-head geadopteerd/herbouwd en daarna naar een verse PostgreSQL-target geïmporteerd en strikt gevalideerd.


### Centrale bonnamen: PO-uitbreiding 14 november 2026

Platformbrede exacte bonnaamherkenning mag, na een bewuste bevoegde
Bonnamen matchen-actie, op basis van een onafhankelijk bewezen
Catalogusproduct dezelfde genormaliseerde bonnaam hergebruiken bij
verschillende winkelartikelnummers en verschillende winkels.
De oorspronkelijke winkel+bonnaam+nummer-combinatie wordt per stuk
opgeslagen en krijgt een auditregistratie. Alle afwijkende
productclaims blijven blokkeren.

Bovendien kan een expliciet bevestigde gerichte bonnaamalias
zoals HV Melk → Halfvolle melk centraal worden opgeslagen, mits
de doelbonnaam een unieke bewezen Catalogusbestemming heeft.
Deze aanwijzing geldt voor alle bonregels met diezelfde aliasnaam,
ongeacht winkel en nummer, maar leidt niet tot samenvoegen van
verschillende Catalogusproducten of product-product-synoniemen.
Huishoudartikelen, bonnen en voorraad worden niet gemuteerd.


### Bereikbaar adres voor persoonlijke huishoud-uitnodigingen

De server geeft aan geautoriseerde huishoudbeheerders in de bestaande uitnodigingenlijst `invitation_base_url` terug. De gewone Windows-start `start.bat` ontdekt uitsluitend een **reeds geconfigureerde private Tailscale Serve op HTTPS-poort 443**, gekoppeld aan de bestaande lokale frontendpoort en rootroute. De read-only helper controleert de actieve Tailscale-node, diens `*.ts.net`-naam en de Serve-proxyconfiguratie; bij een ingeschakelde publieke Funnel wordt geen automatisch adres aangeboden. Een door Tailscale weggelaten of null AllowFunnel-map betekent dat er geen publieke Funnel-route is; die geldige private Serve-configuratie wordt niet meer door de resolver afgewezen. Ook een IPv6-loopbackproxy wordt als lokale frontend herkend. Het automatische uitnodigingsadres heeft de vorm `https://<node>.<tailnet>.ts.net` en wordt alleen aangeboden wanneer de bestaande configuratie overeenkomt. Er wordt niets gestart of aan Tailscale, Serve, Funnel, netwerktoegang of firewall gewijzigd. Een expliciete `REZZERV_INVITATION_BASE_URL` in de bestaande lokale `.env` of procesomgeving heeft voorrang. Gebruik daarvoor een origin zonder pad, query of credentials, bijvoorbeeld `https://inhuis.example.test` voor toekomstige hosting. Alle voor de UI aangeboden uitnodigingsadressen vereisen HTTPS, ook wanneer de origin expliciet is ingesteld; een HTTP-adres wordt niet als sharebare link geaccepteerd. Een expliciet ongeldig adres blokkeert de UI; het valt niet stilzwijgend terug op een ander adres. De bestaande directe uitnodigings-API blijft onafhankelijk van de beschikbaarheid van een sharebare origin. Zonder geldige origin maakt of roteert de UI geen uitnodiging. De bestaande API-tokencontracten, mailconfiguratie en zeven dagen TTL wijzigen niet. Een private Tailscale Serve is alleen bereikbaar voor ontvangers met passende toegang tot de node. De helper configureert geen HTTPS of publieke verbinding: een nog niet ingestelde Serve resulteert in een duidelijke ontbrekende-originmelding en geen nieuwe UI-uitnodiging. Een expliciet geconfigureerde origin behoudt zijn bestaande validatie en voorrang. De daadwerkelijke bereikbaarheid moet op het ontvangende apparaat worden getest.

### Eenmalige persoonlijke winkelonboarding (PR #740)
Een nieuw via uitnodiging geregistreerd account krijgt de persoonlijke eerste winkelonboarding. Een bestaand account dat een uitnodiging accepteert krijgt geen nieuwe onboarding. Een afgeronde persoonlijke winkelonboarding kan niet opnieuw worden geactiveerd via de selectie-API of de directe onboardingroute. Overige account- en huishoudrechten blijven ongewijzigd.


### Read-only artikelgroepen in huishoudinstellingen (PR #740)

Het scherm Artikelgroepen leest de standaard voorraadverwerking via `POST /api/households/{household_id}/articles/inventory-handling/read-batch` met `articles.view`. De handler voert uitsluitend de bestaande, huishoudgeïsoleerde default-lookup uit en maakt geen Direct-locatie aan. De bestaande `/inventory-handling/batch`-route behoudt voor andere clients zijn bestaande provisioningcontract. Hierdoor leidt het bekijken van Artikelgroepen als gewoon lid niet tot wijzigingen van locaties.

### Gedeelde native winkeltransportadapter

De native transportcapability wordt uitsluitend vastgesteld via
`frontend/src/features/storeConnections/nativeRetailerTransport.js`.
Deze module is de enige eigenaar van de framework-onafhankelijke native
shellvalidatie, de bestaande login-voorbereiding, het verzoekkanaal met nonce
en de tijdelijke binding aan de actuele Inhuis-sessie. De interactieve Jumbo-
en Lidl-adapters gebruiken dezelfde relaylevenscyclus; zij behouden uitsluitend
hun eigen gecontroleerde berichttypen, origin en verzoekprotocol. AH gebruikt
dezelfde requestbinding met zijn bestaande strikte HTTPS-startadrescontrole.
De uitnodigingsinterface en de login gebruiken dezelfde capability, niet
een door een user-agent afgeleide autoriteit. Er wordt geen alternatieve
onboarding of browserfallback toegevoegd. De server blijft de enige autoriteit
voor sessie, huishouden, winkelresultaat, bonimport en historische voorraad.

De bestaande goedkope winkelonboarding-CI voert de gedragscontracten voor
beide relays en de AH-adapter uit, ook bij wijziging van uitsluitend deze
gedeelde module. De reguliere native gates en exacte bewijsreuse blijven
ongewijzigd.

Zie [structureel platformverbeterprogramma](../architecture/platform-architecture-improvement-20261220.md)
voor de bevindingen, fasevolgorde en nog te bewijzen doelarchitectuur.
