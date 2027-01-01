# Artikelbeheer — product, verkoopverpakking en aankoophoeveelheid

TEST_LEVEL_PROVISIONAL: L — gedeelde artikelidentiteit, hoeveelheid, voorraadprojecties.

PO-opdracht 31 december 2026, vervolg op gemergde PR 769, 1.12.584.
Doel: een generieke, bewezen uitleg en verwerking van één, zes of twaalf
flessen, of andere verkoopverpakkingen. Geen specifieke productnaamregels.
Eén Catalogus, één centrale beslis-/omrekenregel, geen tweede identiteit,
matcher, writer of voorraadledger. Geen automatische wijziging van bestaande
bevestigde Cataloguskoppelingen, bonnen, huishoudartikelen, aankopen of events.

## 1. Inventarisatie en gegevenscontract

| Bestaande autoriteit | Feit en grens |
| --- | --- |
| `global_products`, `product_identities`, `global_product_service.get_or_create_global_product` | Exact verkoopartikel en bevestigde GTIN; `size_value`/`size_unit` zijn totale inhoud. Een bestaande inhoud bewijst niet de samenstelling van een verpakking en mag niet stil worden overschreven. |
| `package_label_extraction`, `product_candidate_gateway` | Afzonderlijke gevonden `package_count`, `content_value`, `content_unit`; de bonregel draagt ook gekochte hoeveelheid/eigen eenheid. Tekstextractie is geen centrale bevestiging. |
| `external_unlinked_articles_service`, `articleEnrichmentCsv.js`, `barcode_import_routes` | Huidige Omvang / gewicht is een bonhoeveelheid (`rtl.quantity` en `rtl.unit`); Verpakking is vrije bronmetadata. Verwissel deze niet. CSV-preview is read-only en de bestaande writer is transactioneel. |
| `off_product_link_service._parse_quantity_label` | Externe bron legt een totale productinhoud vast; losse bronclaim is geen bevestiging van de kassabonvariant. |
| `automatic_product_type_service.package_content` | Producttype is een afgeleide consumptiegroep; inhoud wordt naar kg/l/stuk omgerekend. Geen GTIN- of synoniembeslissing. |
| `synonym_product_family_rules.normalized_package_quantity` en `verified_package_ratio` | Bevestigde relaties en expliciete dimensies; historische/live afboeking behoudt de native voorraadidentiteit. Bestaande familie-, actieve relatie- en factorgrenzen behouden. |
| `synonym_auto_consume_service`, `canonical_inventory_identity_service`, `temporal_inventory_service` | Native aantallen en events blijven op hetzelfde household_article_id. Geen herboekingen of herinterpretatie van oude aantallen. |
| `almost_out_catalog_projection`, `product_inventory_group_projection_service`, `shopping_list_service` | Lees-/planningsprojectie apart van registratie van voorraad en aankopen. Geen afronding of vermenigvuldiging van oorspronkelijke evenementen. |

### Betekenis

- Productidentiteit: welk specifiek centraal product, merk en variant. Een
  verkoopartikel met andere GTIN houdt een eigen Canoniek Catalogusanker.
  Een expliciet bevestigd productsynoniem kan equivalente producten met
  verschillende verpakkingsgroottes verbinden.
- Verkoopverpakking: aantallen deelverpakkingen, inhoud per deelverpakking,
  de inhoudseenheid, totale inhoud en de GTIN van deze **verkoopverpakking**.
  Een multipack en een losse fles zijn niet automatisch dezelfde verkoop-GTIN.
- Koophoeveelheid: hoeveel verkoopverpakkingen op de bon zijn gekocht; blijft
  een onafhankelijk bronfeit.
- Bewijs en herkomst: oorspronkelijke bron, expliciete eenheden, waar nodig
  gebruiker/actor en bevestiging. Onbekend is NULL/onbekend, nooit impliciet 1.
- Bestaande totale inhoud, bijvoorbeeld 1980 ml, bewijst geen 6 x 330 ml.
  Een label '6-pack' of '6 flessen' bewijst hooguit kandidaat-aantal; zonder
  per-stuk inhoud geen betrouwbare volume- of massaomrekening.
- Voorbeeld: 1 x (6 x 330 ml) en 2 x (6 x 330 ml) zijn respectievelijk
  1980 en 3960 ml, maar 1 en 2 gekochte verkoopverpakkingen. Een bestaande
  bon met hoeveelheid 2 mag nooit worden herschreven naar 12.

### Invoering zonder dataherstel

De eerste code in deze PR bevat uitsluitend een read-only
`PackageComposition` en gedeelde exacte hoeveelheidconversie. Het bestaande
synoniemcontract en het automatische producttype gebruiken de gedeelde
rekenregel. Een direct bekende totale inhoud behoudt voorrang; een niet-eenduidig
expliciet bronlabel krijgt geen fallback op een titel die ten onrechte zekerheid
zou geven. Er wordt nog niets nieuws persistent geschreven, en geen enkele
bestaande voorraad of Cataloguskoppeling gemigreerd. Er ontstaat dus nog geen
structurele opslag of volledige nieuwe PO-bediening.

## 2. Centrale verpakkingslogica en bevestiging

Uitbouwen van de bestaande opslag: vóór eventuele migratie de structurele
veldherkomst en beschikbare schema-autoriteit vaststellen. Behoud totale
inhoud en aangebrachte koppelingen; voeg alleen de aantoonbaar ontbrekende
samenstellings-/bewijsvelden toe via de bestaande migratieautoriteit. Geen
parallelle Catalogus. Deel de centrale parse-/eenheidregel met bonextractie en
externe bronadapters; bronspecifieke extractie blijft adapterlogica. Vergelijk
alleen bewezen, compatibele dimensies; bereken factoren exact (Decimal/rationaal)
en respecteer de bestaande afzonderlijke bevestigings- en autorisatiegates.
Geen nieuwe automatische naam-/barcodekoppeling.

## 3. Artikelbeheer en import

Verduidelijk bonhoeveelheid versus verkoopverpakking in de bestaande
Identificeren-/importpresentatie. Voorstel met oorspronkelijke bron en concrete
keuze voor omvang, bijvoorbeeld 1, 6, 12 of onbekend. Geen fictieve checkbox
of definitieve keuze zonder bron; passende Catalogus-GTIN moet afzonderlijk
bevestigd worden. Hergebruik de huidige overlay en goedkeuringsroute, zonder X.
De bestaande exportversie blijft leesbaar; extra voorstelvelden zijn compatibel
en wijziging van identiteitsvelden blokkeert. Matchen behoudt exacte
verkoopidentiteit; Synoniemen kan alleen bevestigde product-equivalentie met
compatibele factor gebruiken. Niet koppelen blijft zonder opslag.

## 4. Voorraad, Bijna op en Winkelen

Hergebruik bestaande gedeelde producttype- en synoniemprojecties. Aankoop en
voorraadmutatie blijven in native verkoophoeveelheid, geen dubbele events.
Omrekening is alleen beschikbaar bij bewezen totale inhoud en dezelfde
dimensie; ontbrekend/tegenstrijdig bewijs blijft apart. Bestaande POS/retailer-
brongegevens, voorraadhoeveelheden, events, datums, huishoudisolatie en
afzonderlijke aankoopidentiteiten blijven intact. Test historische en nieuwe
bonnen, één/meerdere verpakking(en), fractionele inhoud, mass/volume/count en
afwijkende verpakking; geef gebruiker geen misleidende voorraad of behoefte.

## 5. Integrale validatie

Nulmeting op representatieve bestaande synthetische fixtures; bewijs gelijke
identiteiten/aankopen/events voor ongewijzigde registraties. Test individuele
bronbevestiging, idempotente herimport, conflicten zonder opslag, verschillende
GTIN's, synoniemen met bekende/onbekende factoren en de integrale
bon-voorraad-bijna-op-winkelenketen op PostgreSQL. Voeg desktop/mobiele
browsertests toe bij de bestaande schermen; native routes en F7 volgen de
geldende exacte-kandidaat- en carry-forwardregels. Geen brede handmatige reruns
of wijzigingen in geldige bewijscontracten, geen productieactie.

## Implementatie vervolgkandidaat 1.12.586

- De additieve Alembic-migratie voegt uitsluitend nullable
  `global_products.sale_package_json` toe. Geen backfill, geen wijziging van
  bron- of aankooprecords. De bestaande totale inhoud blijft de projectiebron.
  Eén centraal bevestigingsproces verifieert de exacte verkoop-GTIN, vergrendelt
  het Catalogusartikel, bewaart de bron/actor en weigert een afwijkende bestaande
  totale inhoud of reeds bevestigde samenstelling. Een identieke bevestiging
  is idempotent. Verpakkingsbewijs mag bij downgrade niet verloren gaan.
- Optionele CSV-voorstelvelden: Aantal per verpakking, Inhoud per stuk,
  Inhoudseenheid. Bestaande v1-bestanden blijven geldig. Vrije bronlabels zijn
  voorstellen, geen bevestigde samenstelling. Expliciete velden vragen
  aanvullende bevestiging, en opslag gebeurt in dezelfde transactie als de
  bestaande barcodebevestiging. Een conflict blijft afzonderlijk beoordeelbaar.
- Dezelfde invoercomponent wordt gebruikt in Catalogusdetail, Identificeren en
  het bestaande bronconflictvenster. Onbekend blijft onbekend; de gebruiker
  controleert de barcode van de verkoopverpakking. Het veld Gekocht aantal
  is onafhankelijk; de bestaande CSV-kolomkop blijft compatibel.
- Matchen blijft exact; bij een expliciet gespecificeerde verkoopverpakking
  vergelijkt de bronconflictactie ook de bekende doelverpakking. Synoniemen
  blijven afzonderlijke bevestigde equivalenties met bestaande factorgrenzen.
  OFF, bonextractie, producttype en Bijna op gebruiken de gedeelde rekenkern.
  Voorraad- en Winkelenprojecties blijven op de bestaande routes; geen nieuwe
  voorraadschrijver of eventreconstructie. Historische fysieke voorraadaantallen
  blijven ongewijzigd.
- Gerichte bron-, CSV- en PostgreSQL-contracttests zijn toegevoegd. Het
  PostgreSQL-contract gebruikt uitsluitend de bestaande geïsoleerde
  identity-testdatabase met rollback; de kandidaat moet nog de toepasselijke
  CI-, functionele PO-, platform- en F7-gates doorlopen.

## Verpakkingsfactor zonder bevestigde buitenbarcode (1.12.587)

Een winkelartikel met meerdere gelijke losse artikelen kan expliciet worden
gekoppeld aan een afzonderlijke barcodevrije verkoopverpakking. De bestaande
Catalogus bewaart de echte GTIN uitsluitend bij de losse eenheid. De optionele
componentreferentie en de bestaande bevestigde samenstelling leggen de factor
vast; eenzelfde component en factor worden transactioneel hergebruikt. Een
andere factor is een andere verkoopidentiteit. De centrale bevestiging van
exacte bonartikelidentiteiten blijft de enige route voor de winkelkoppeling.
Geen aankoopregel, voorraadmutatie of eerder goedgekeurde koppeling wordt
overschreven. Bestaande maten zijn alleen aan te vullen indien zij ontbreken.

Het conflictvenster onderscheidt bronvermoeden, barcode per stuk en
verkoopverpakking. Bij een vermoed multipack is een individuele bevestiging
nodig; een onzekere eigen buitenbarcode kan via Identificeren worden onderzocht.
Een losse barcode wordt niet automatisch aan het multipack gekoppeld.
Bijna op gebruikt de bestaande read-only inhoudprojectie voor exact bevestigde
componentverpakkingen; bestaande automatische en synoniemgroepen blijven
intact. Onbekend, tegenstrijdig en niet-bevestigd bewijs leidt niet tot
een nieuwe automatische koppeling. Oude CSV-bestanden blijven compatibel.


## Migratie-equivalentie

De twee nieuwe nullable Cataloguskolommen en de componentindex zijn additieve
Alembic-extensies; de componentverwijzing is een niet-cascaderende verwijzing
naar een bestaand Catalogusartikel. PostgreSQL behoudt de bestaande DDL-route.
De geïsoleerde SQLite-legacycontrole gebruikt een inline REFERENCES-kolom in
plaats van tabelreconstructie. De oorspronkelijke Catalogusschema-fingerprint
blijft ongewijzigd: alleen de twee exacte extensiekolommen en de specifieke
nieuwe index worden uit de historische bytevergelijking geprojecteerd en
afzonderlijk semantisch gecontroleerd op beide databases. De bevroren baseline
wordt niet gewijzigd. Downgrade blijft geblokkeerd bij geregistreerd bewijs.
