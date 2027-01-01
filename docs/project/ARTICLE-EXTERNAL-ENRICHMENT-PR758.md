# PR 758 — externe artikelverrijking, besluit, export en goedkeuring (23 december 2026)

TEST_LEVEL_PROVISIONAL: L — gedeelde Artikelbeheer- en barcode-importgrens, frontend, identiteit en autorisatie. De bestaande L-gates van PR 758 blijven gelden. Geen zwaar exact-candidatebewijs tijdens deze Draft-fase.

## Doel en aanleiding

PO-besluit: vervolg de externe verrijkingsroute binnen dezelfde PR 758, niet in een aparte PR. De praktijkproef op de vorige kandidaat gaf 41/60 zoekopdrachten met suggesties in zowel M0 als M1, vijf winkelbarcodes en één exact-naamvoorstel in beide fasen. Dat is geen bewezen betere matching. Extern onderzoek is een aanvullende bronadapter, niet een beslis- of schrijfmotor. Geen wijzigingen in huishoudartikelen, bonnen, voorraad, synoniemen, classificatie of bestaande matches door het export- en beoordelingsbestand.

## Impactanalyse

| Bestaande autoriteit | Hergebruik en begrenzing |
| --- | --- |
| `ExternalDatabases2Page.jsx` / centrale ED2-overzichtsprojectie | Eén selectie, dezelfde bronrecords, één gedeelde CSV-builder; gewone zevenkoloms-export blijft bytecompatibel. Nieuw formaat uitsluitend via expliciete Superuser-desktopactie na volledig laden. |
| `barcode_import_routes.py` + `BarcodeImportReview.jsx` | Zelfde bestaande beveiligde preview en tabel. Legacy imports (inclusief vierkolomsbestand en Aanvulstatus) ongewijzigd. Preview blijft read-only; expliciete batchgoedkeuring van exact bewijs is aangesloten op de bestaande writer. |
| `external_unlinked_articles_service.list_all_external_articles` | Eén actueel bronoverzicht per preview; geen extra DB-query per rij, geen alternatief artikelregister. |
| `barcode_identity_service` en bestaande afgeleide-boncodeblokkade | Bestaande GTIN-validatie hergebruikt; een geldige checksum is geen bewijs van productidentiteit. |
| `catalog_routes.save_ed2_manual_barcode` | Zelfde onderliggende canonieke writer: materialize_saved_ed2_barcode. De bestaande handmatige route blijft beschikbaar; geen tweede Cataloguswriter. |
| PR 691/692 `catalog_classification_export_service` / import | Catalogusreferenties kunnen als afzonderlijk ondersteunend exportbestand worden gebruikt; GS1/CBS, classificatie en bevestiging blijven de bestaande aparte processen. Geen wijziging in die code. |

Vastgestelde resterende legacy-beperkingen: brononderbouwing uit het huidige CSV-bestand wordt niet als bewijs doorgegeven aan de schrijver; bulkgoedkeuren herleest het volledige overzicht per regel. Geen opportunistische wijziging van deze werkende legacy-route in dit eerste read-only increment. De oude inline CSV-builder is vervangen, niet parallel behouden.

## V1-uitwisselcontract

In Artikelbeheer → Identificeren selecteert de Superuser artikelen en kiest **Exporteren voor ChatGPT**. Normaal **Exporteren** behoudt het oude bestand. Het nieuwe UTF-8/semicolon CSV-bestand `inhuis-artikelverrijking-v1.csv` bevat uitsluitend geselecteerde bronartikelen, de oorspronkelijke zeven exportkolommen plus:

- exportformaat, bestaande artikelreferentie, winkelcode, gescheiden bestaande Catalogus- en handmatige barcode, Catalogusreferentie en -naam, technische identificatie- en koppelingstatus, bestaande controlereden;
- lege voorstelkolommen: `Voorgestelde barcode`, `Gevonden productnaam`, `Merk`, `Variant`, `Verpakking`, `Voorgestelde Catalogusreferentie`, `Bron-URL`, `Onderbouwing`, `Bewijsstatus`.

De artikelreferentie is een bestaande opake bron-ID; de server herleest en vergelijkt die plus bron- en identiteitsvelden exact. Dit is een actuele-gegevenscontrole, geen ondertekend bewijs van oorspronkelijke export of productidentiteit. Bij een veranderde/stale referentie, afwijkende bronvelden, dubbel voorkomen, ongeldige/afgeleide code of ontbrekend bewijs volgt een zichtbare blokkade. Preview schrijft niets naar de database; expliciete goedkeuring registreert het bewijs in de bestaande autorisatie-audit. Bron-URLs zijn onbetrouwbare tekst, geen automatische server-request; geen credentials, huishoudgegevens, privékassabonnen, volledige aankoopregels, voorraad of gebruikersinformatie in de export. Bestanden rechtstreeks uitwisselen als CSV; codes zijn tekst, open ze niet in een spreadsheet die voorloopnullen verwijdert. Bestaande limieten: 3.000 regels / 2 MB per import; kies kleinere selecties wanneer nodig.

### Vaste instructie voor externe verrijking (praktijkproef)

Gebruik uitsluitend de opgegeven bronrecords. Laat alle exportkolommen onveranderd, inclusief referenties, voorloopnullen en originele bontekst. Vul alleen de negen lege voorstelkolommen. Zoek met originele winkelcode + bonartikelnummer en vervolgens, indien nodig, bontekstvarianten, merk en verpakkingsgrootte. Controleer expliciet de winkel-/bonidentiteit tegen het gevonden artikel; gebruik officiële winkel-/fabrikantbronnen en controleerbare tweede bronnen waar passend. Een eventueel bestaand Catalogusproduct is een voorstel, geen bevestigde koppeling. Geen barcode afleiden, geen gok, geen vervanging van bestaande gegevens. `Bewijsstatus` is `bewezen`, `kandidaat`, `conflict` of `niet_gevonden`; dit is een externe claim, niet de beslisstatus van Inhuis. Voor `bewezen` zijn productnaam, expliciete GTIN of bestaande Catalogusreferentie, bron-URL en concrete onderbouwing verplicht; bewijs detailleerbaar met datum, exacte SKU/GTIN en variant. Bij geen bewijs: geen voorgestelde barcode of Catalogusreferentie invullen en status `niet_gevonden`. Lever hetzelfde CSV-formaat terug met alle rijen en zonder toegevoegde persoonlijke gegevens.

## Praktijk- en implementatievolgorde

1. Eerste increment: versiegebonden selectie-export, veilige alleen-lezen preview, zichtbaar bronbewijs, geen live OFF-opzoeking op versiegebonden bestanden. Geen bulkgoedkeuring of opslag van externe voorstellen. Legacy import blijft werken.
2. Praktijkproef: dezelfde 60 bronidentiteiten uit M0/M1 (20 per winkel); tel onafhankelijke bevestigde juiste identiteit/top-1/top-5, kandidaat, conflict en niet gevonden, altijd met dezelfde noemer. Beoordeel de bronbewijzen vóór implementatie van de schrijfoverdracht. Niet alle artikelen hoeven bereikbaar te zijn; geen resultaten verzinnen of oude M0 overschrijven.
3. Vervolg: na aangetoonde bewijsopbrengst één expliciete, geautoriseerde review/goedkeurroute naar bestaande identiteitsautoriteit met duurzaam bewijs/actor, recheck, idempotentie, conflictblokkade en geverifieerde batchverwerking. Geen onbewezen AI-claim als menselijke barcodebevestiging. Ontwerp de minimale opslag van bewijs op basis van bestaande autoriteiten; geen nieuw matchingregister of dubbele motor.
4. Bewijs eerder bevestigde relaties onveranderd; toon exacte winst in geaccepteerde, onafhankelijk gecontroleerde koppelingen. Geen foutieve bevestigingen, geen voorraadmutaties. Volledige normale/preflightchecks en finale F7 exact-SHA pas op definitieve kandidaat met versiesync en PO-acceptatie. Expliciete PO-GO vereist voor merge en apart voor release/deployment.

## Validatie eerste increment

- Uitgevoerde lokale Node-contracttest: bestaande zevenkoloms CSV exact behouden, nieuwe 26-koloms export met opake referentie, ruwe barcodes en voorloopnullen, lege voorstellen, formulebescherming en expliciete veldallowlist. Geïntegreerd in bestaand frontendcontract.
- 37 bestaande/nieuwe backend-testgevallen uitgevoerd met een lokale geïsoleerde harness (werkelijke route en pure canonical validators, DB/actor/netwerkgrenzen gemockt; pytest/SQLAlchemy lokaal niet geïnstalleerd). Dit is geen PostgreSQL/CI-bewijs. Compilecontrole backend en syntaxcontrole van de gewijzigde JS/Playwright-contracten.
- Toegevoegd Playwright-scenario voor zichtbaar extern bewijs en geblokkeerde goedkeuring/geen OFF-requests; echte browser- en integratievalidatie volgt via CI. Geen nieuwe F7 of platformvrijgave.


## Goedkeuring en verwerking

- Het PO-besluit van 23 december autoriseert implementatie, niet automatische goedkeuring van AI-claims. De Superuser selecteert uitsluitend goedkeurbare voorstellen en bevestigt na controle van elke bron-URL, retailerartikelnummer en GTIN. Alleen een exact nog ongeïdentificeerd bronartikel met letterlijke SKU/GTIN in de onderbouwing, geldige wereldwijde GTIN, productnaam en bron-URL komt in aanmerking. Kandidaten, niet gevonden, restricted codes en voorstellen met een Catalogusreferentie blijven ter beoordeling; bestaande koppelingen en tegenstrijdige SKU-barcodes worden geblokkeerd.
- Eén batch van maximaal 100 regels, originele CSV opnieuw ingelezen, één actuele ED2-projectie in de transactie, centrale bronresolver en bestaande canonieke writer. Alle geselecteerde regels worden samen gecommitteerd of teruggedraaid. Een herhaling met inmiddels gewijzigde identiteiten wordt vóór nieuwe writes geweigerd. Geen OFF-verzoek in deze route.
- De writer hergebruikt de bestaande strict_receipt_gtin_key voor GTIN-13/14-equivalentie, ook in de owner-lookup en lock. Bij nieuw product wordt de gecontroleerde productnaam gebruikt; merk/variant/verpakking blijven bewijsmetadata, bestaande Catalogusmetadata wordt niet overschreven.
- Het bestaande auth_audit_log bevat per aanvaarde identiteit de serveractor, datum, bronbewijs, GTIN en Catalogusproduct-ID, in dezelfde transactie. Geen nieuw bewijsregister, geen migratie. De bestaande herkenningsworker wordt pas na succesvolle commit gesignaleerd; geen directe huishoud-, bon-, voorraad-, synoniem- of classificatiewrites.
- Praktijkacceptatie: export/import van dezelfde 60 artikelen, controleer goedkeurbaarheid, annuleer eerst een bevestiging, controleer bronbewijzen en verwerk daarna uitsluitend bevestigde regels. Verifieer na verwerking de werkelijke Catalogusidentiteiten, audit, bestaande 351 referentiekoppelingen en matchscore; de preview alleen is geen bewezen matchwinst.


## Vereenvoudiging goedkeuringsroute

- Beide importformaten gebruiken de bestaande publieke goedkeuringsroute
  `POST /api/catalog/ed2/barcode-import/approve`, dezelfde Superuser-grens,
  dezelfde frontend-requestfunctie en dezelfde verwerking van goedgekeurde
  selecties. De tijdelijke tweede endpoint en zijn frontend-call zijn
  verwijderd; geen compatibiliteitsalias voor een nog niet uitgebrachte route.
- De bestaande enkelvoudige payload en respons (inclusief expliciete OFF-
  afwijkingsbevestiging) blijven ongewijzigd. De versiegebonden batch bevat
  expliciet `export_format`, de originele CSV, de geselecteerde regels en de
  bewijsbevestiging. Onbekend formaat of gemengde payload kan niet via de
  gewone barcodegoedkeuring aan het bewijscontract ontsnappen.
- De specifieke bewijscontroles, audit en atomaire batchtransactie blijven
  onderscheiden van de bestaande per-regel/OFF-verwerking. Beide gebruiken
  dezelfde canonieke ED2-opslag; geen wijziging in die opslagservice, schema,
  matchingbeslissingen, gegevens of UI-interactie.

## Praktijkbevinding: bevestigde identiteit maar onvolledige statusprojectie

De M2-praktijkmeting bevestigde opslag, exacte bron-audit en het actieve
Catalogusdoel van de goedgekeurde voorstellen, terwijl het ED2-overzicht
nog `link_status=unlinked` rapporteerde. De bestaande centrale bonresolver
leest exacte bevestigde `ed2_manual_barcodes`-tuples al. Het ED2-voorfilter
controleerde echter alleen klassieke externe koppelingen en mogelijke
bron-GTIN's en sloeg daardoor de centrale projectie over wanneer een
bevestigde tuple uitsluitend in de bestaande ED2-identiteitsautoriteit
stond.

De overzichtsoptimalisatie hergebruikt nu de reeds vooraf geladen exacte,
bevestigde barcode-evidence (en een niet-tegenstrijdige exacte barcodevrije
familieclaim zonder bewaarde barcodeclaim) om de bestaande centrale
projectie te laten beslissen. Geen nieuwe query voor ongeïdentificeerde
bronregels, geen alternatieve linkstatusbeslissing, geen barcode-afleiding
of tweede writer; andere bontekst, code of retailer, niet-bevestigde en
betwiste barcodes blijven buiten deze uitbreiding. GS1/CBS blijft een
afzonderlijke autoriteit. De centrale bonresolver, de opslag en de
huishoud-/voorraadverwerking zijn niet gewijzigd.

De gerichte synthetische regressie reproduceert de gemiste resolveraanroep
op de voorafgaande kandidaat en slaagt na de beperkte reparatie. De
bestaande geïsoleerde PostgreSQL-identiteitstest bevat ook een nieuwe
end-to-end-leesprojectieproef zonder klassieke koppeling of classificatie.
De volledige PostgreSQL- en CI-controles en PO-praktijkacceptatie blijven
vereist op de nieuwe kandidaat; geen herimport of herstelwrite nodig om
de reeds opgeslagen bevestigingen opnieuw te projecteren.

## PO-uitbreiding 27 december 2026 — handmatige bevestiging in bulk zonder bonartikelnummer

De PO heeft expliciet opdracht gegeven de bestaande handmatige bevestiging
voor nummerloze bonartikelen (onder meer Jumbo) ook vanuit een verrijkingsbestand
gezamenlijk te kunnen uitvoeren. Dit is geen automatische externe bewijsclaim.
Het reguliere exacte SKU-bewijscontract voor genummerde artikelen hierboven
blijft onveranderd; uitsluitend voor werkelijk nummerloze artikelen is nu een
afzonderlijke, menselijke bevestigingsvorm binnen dezelfde batch toegestaan.

- Een actuele, nog ongeïdentificeerde bronreferentie moet overeenkomen met de
  onveranderde exportvelden en een unieke exacte combinatie van winkel en
  genormaliseerde bonomschrijving **over alle artikelnummers**. Hiervoor wordt
  de bestaande importidentiteitscontrole hergebruikt; een genummerde of
  meervoudige gelijknamige bron, bestaande barcode/koppeling of wachtende
  Catalogusclaim blokkeert. Geen nieuw naam-matchcontract of verzonnen SKU.
- Alleen een voorstel `kandidaat` of `bewezen` met geldige letterlijke mondiale
  GTIN, concrete productnaam, bron-URL en onderbouwing is handmatig te
  bevestigen. De externe bewijsstatus blijft ongewijzigd. Conflict, niet
  gevonden, onvolledig bewijs, winkelinterne code en onbewezen
  Catalogusreferentie komen niet voor goedkeuring in aanmerking.
- De bestaande selectiekop, bulkactie en centrale Melding maken de afwijkende
  handmatige bevestiging zichtbaar. De Superuser bevestigt expliciet voor elk
  geselecteerd nummerloos artikel de winkel, exacte bonomschrijving,
  productvariant, verpakking en barcode van de oorspronkelijke aankoop.
  Een extra expliciete requestbevestiging is verplicht; alleen de oude
  `confirm_evidence` is daarvoor onvoldoende. De backend bepaalt zelf de
  toepasselijkheid na herlezing van bron en CSV binnen de transactie.
- Dezelfde atomaire batch, limiet (100), actor-/permissioncontrole, centrale
  bronresolver en `materialize_saved_ed2_barcode(require_unlinked=True)`
  blijven gelden. Audit onderscheidt `manual_numberless_identity` van
  `exact_sku_evidence`, bewaart de originele externe claim en registreert de
  menselijke bevestiging. Geen tweede writer, nieuwe route, schema,
  productmatcher, directe huishoud-/voorraadmutatie of automatische
  goedkeuring. Alle bestaande conflicten en herstel-/replayblokkades blijven
  van kracht.


## Vervolg: actuele controle tussen opeenvolgende batches

- Na iedere externe batchpoging leest de bestaande previewroute hetzelfde
  ongewijzigde CSV-bestand opnieuw tegen de actuele artikelidentiteiten.
  De bronmomentopname wordt niet aangepast of opnieuw geëxporteerd.
- Alleen expliciet bevestigde batchresultaten worden als goedgekeurd in de
  importsessie bijgehouden, uitgesloten van selectie en niet opnieuw aangeboden.
  Bij herladen van het oorspronkelijke CSV blijven eerder opgeslagen identiteiten
  door de ongewijzigde bron- en bestaande-identiteitscontrole beschermd.
- Een gewijzigde selectie wordt binnen de bestaande atomaire backendtransactie
  vóór de eerste write afgewezen met HTTP 409, inclusief regelnummers,
  artikelnamen en actuele redenen uit dezelfde previewbeslissing.
- Na een afwijzing wordt niets automatisch opnieuw verwerkt. De Superuser
  selecteert opnieuw uit de actuele lijst. Bij een mislukte hercontrole blijft
  goedkeuren geblokkeerd; Opnieuw controleren voert alleen de leesslag uit.
- Geen tweede writer, previewroute, matchingregel of opslagmodel. De
  bestaande audit, toestemming, bewijscontrole en limiet van 100 blijven gelden.

## PO-uitbreiding — individuele bevestiging van genummerde kandidaten (30 december 2026)

De PO heeft na het praktijkgebruik van PR 768 opdracht gegeven de Superuser
ook een genummerd kandidaatvoorstel individueel te laten bevestigen wanneer
de operator de bron, het precieze winkelartikelnummer, GTIN, productvariant
en verpakking zelf heeft gecontroleerd. De eerdere uitsluiting van kandidaten
met bonartikelnummer in dit document geldt daarom niet meer voor deze
afgebakende expliciete route. Het bestaande proces voor nummerloze artikelen
en het bulkproces voor bewezen artikelen blijven ongewijzigd.

- Eén actuele unieke nog ongeïdentificeerde bronreferentie, onveranderde
  exportmomentopname, geldige wereldwijde niet-afgeleide GTIN, productnaam,
  bron-URL en letterlijk winkelartikelnummer plus GTIN in de onderbouwing
  blijven vereist. Tegenstrijdige GTIN-claims voor dezelfde winkel/SKU
  (inclusief relevante kandidaatclaims), bestaande of wachtende identiteiten,
  conflicten, onvolledig bewijs, en onbewezen Catalogusreferenties kunnen
  niet worden overruled.
- De bestaande preview onderscheidt `manual_candidate` van `klaar`.
  Kandidaten tellen afzonderlijk en zijn uitgesloten van de automatische
  bulkselectie. Alleen één kandidaat, zonder andere geselecteerde regels,
  kan via de bestaande Melding en Goedkeuren worden bevestigd. Toon de
  bonidentiteit, productvariant, verpakking, bron en barcode; bij annuleren
  volgt geen write. De tabelstatus en selectieteller verklaren waarom
  goedkeuren niet beschikbaar is.
- De backend herberekent de toelatingsstatus in dezelfde transactie en vereist
  `confirm_evidence` plus `confirm_candidate_identity` voor precies één
  `manual_candidate`. Geen toestemming via een bulk- of nummerloze marker,
  geen wijziging van de originele externe bewijsstatus. Dezelfde actor,
  authorisatie, lock, resolver, writer met `require_unlinked=True`, audit en
  post-commit hercontrole blijven van toepassing. Auditmethode:
  `manual_numbered_candidate_identity`.
- De oorspronkelijke CSV, eerdere goedkeuringen en bestaande Catalogus-
  en huishoudkoppelingen blijven beschermd. Na verwerking gelden de bestaande
  PR 768-herlees- en fail-closed replayregels. Geen nieuwe route, opslag,
  automatisering, matcher of directe huishoud-/voorraadmutatie.

TEST_LEVEL_PROVISIONAL: L — gedeelde functionele importbeslisroute en UI.

## Praktijkfeedback PR 769 — bronbewijs buiten de tabel (30 december 2026)

De importtabel toont uitsluitend compacte artikel-, winkel-, artikelnummer-,
barcode-, product- en statuswaarden. Dubbelklik op desktop, tik op mobiel
of Enter/Spatie op een gefocuste rij opent een afzonderlijke detaildialoog
volgens de bestaande Inhuis-modalstijl. De selectievakjes doen alleen selectie.
De importlijst, filters, paginering, selecties en eerder bevestigde regels
blijven bij sluiten intact.

Het detail onderscheidt de originele bonidentiteit, extern gevonden product,
voorgestelde en eventueel bestaande code, externe bewijsstatus en status van
Inhuis. De originele bronverantwoording blijft volledig beschikbaar, met
een korte weergave van de eerste bronzinnen; dit blijft onbetrouwbare externe
tekst en is geen bewijsbeslissing of nieuwe barcodevoorstelgenerator.
Een geldige HTTP(S)-bron kan uitsluitend op een bewuste gebruikersklik worden
geopend; geen server-side aanvraag. De gebruikersopties volgen de bestaande
previewstatus: afzonderlijk selecteren voor de bestaande goedkeuring (alleen
waar reeds toegestaan), actuele controle, bron/variant/Catalogus onderzoeken,
nieuwe export na herstel, voorstel behouden of alleen uit de importlijst
verwijderen via de bestaande bevestiging. Een bronconflict krijgt nooit een
override of goedkeuractie. Geen extra API, writer, bronresolver of matchingregel.


## PO-besluit 31 december 2026 — individuele bronconflictbeslissing

De PO heeft de hierboven beschreven uitsluiting van een bronconflict uitsluitend
voor een expliciete individuele Superuser-beslissing uitgebreid. Gewone en
bulkgoedkeuring blijven conflicten weigeren. De bestaande exportmomentopname,
exacte nog ongeïdentificeerde bron, bron-URL, letterlijk winkelartikelnummer,
de uniek gevonden geldige wereldwijde GTIN in de onbetrouwbare bronnotitie en
een eenduidige, actuele Catalogusidentiteit zijn vereist voor de betreffende
actie. De drie schrijfopties hebben onafhankelijke toelatingscontroles. De bronnotitie is alleen een zoekhint, geen
nieuwe barcodevoorstelgenerator. Echte concurrerende SKU-/GTIN-claims,
verouderde gegevens en meerdere producteigenaren blijven geblokkeerd.

In dezelfde detaildialoog:
- **Alsnog koppelen** bevestigt na expliciete waarschuwing de externe barcode
  met de bestaande barcodewriter en diens vergrendelde eigenaarcontrole. Alleen
  een unieke actieve barcode-eigenaar is nodig, geen ander bonartikel; geen
  nieuw product, productnaamwijziging of overschrijving van bestaande koppelingen.
- **Matchen** kiest een bonartikel met onafhankelijk bevestigde identiteit: een
  bevestigd winkelartikelnummer óf een bevestigde barcode. Een ontbrekende
  classificatie is geen matchbewijs; een genummerde bevestigde barcodevrije
  match wel. Hergebruik de handmatige matchservice zonder barcode te kopiëren.
- **Ontkoppelen** kiest expliciet één of meer betrokken bonartikelen. De centrale
  unlink-service gebruikt de bestaande OFF-deactivatie (ook een expliciete
  wachtende classificatierelatie) en exact opgeslagen
  handmatige barcode-/same-productbevestigingen; gedeelde, afwijkende of
  nog bestaande claims blokkeren de gehele transactie. Geen Catalogusproduct,
  bronbon, huishoudartikel of voorraad wordt verwijderd. De geselecteerde
  handmatige bevestiging wordt in de audit bewaard; het bronartikel blijft
  open en een ontkoppeling start geen automatische herverwerking.
- **Niet koppelen** verwijdert uitsluitend het voorstel uit deze importsessie;
  geen persistente afwijzing of wijziging aan bestaande koppelingen.

De bestaande `/approve`-route accepteert uitsluitend één conflictregel met
expliciete bevestiging, beslissoort, actiegebonden selectie van actuele betrokken ID's (geen ID voor
Alsnog koppelen) en fingerprint; de server herleest het volledige CSV en de actuele identiteiten
in de transactie. Bij drift geen write. Leg actor, beslissing, oorspronkelijke
bronclaim en betrokken relaties in de bestaande audit vast. Na een geslaagde
actie wordt de import opnieuw read-only gecontroleerd, niet automatisch opnieuw
verwerkt. De detaildialoog toont eerst korte uitleg, bronbarcode en betrokken
bonartikelen; de volledige bronnotitie is alleen uitklapbaar. OK sluit zonder
write. TEST_LEVEL: L.


### Generieke afhandeling wanneer het bronconflict geen eenduidige relatie oplevert

De vier knoppen starten altijd hun eigen keuze voor een actuele conflictregel;
alleen de uiteindelijke schrijfbevestiging is voorwaardelijk. Een bronconflict
kan ook over eenheden, verpakking, ontbrekend bewijs of meerdere codes gaan,
zonder dat al een Catalogusproduct of bonartikelrelatie bestaat. Het ontbreken
van de snelle directe actie mag de operator niet buitensluiten.

- Koppelen: als geen eenduidige directe bevestiging mogelijk is, open het
  exacte bonartikel in het bestaande Identificeren. De operator voert/scant
  zelf de juiste barcode voor de verkoopverpakking; geen voorinvulling uit
  de conflicttekst.
- Matchen: open het bestaande Matchen met het exacte actuele ongeïdentificeerde
  bonartikel links en de bestaande bevestigde kandidaten rechts. Deze expliciete
  ingang start geen automatische brede matchcontrole en gebruikt dezelfde
  handmatige bevestigingsroute; normale toegang blijft ongewijzigd.
- Ontkoppelen: als geen direct veilig ontkoppelbare koppeling is gevonden,
  zoek vanuit het detail in het bestaande Identificeren, optioneel gefilterd op
  een letterlijk geldige broncode. Er wordt niets geselecteerd of verwijderd.
  Alleen de bestaande bevoegdheden en centrale unlinkservice kunnen echt
  aanwezige, expliciet gekozen relaties ontkoppelen.
- Niet koppelen blijft een importlijstactie zonder persistente mutatie.

Nieuwe tabbladen behouden het importbestand en eerdere bevestigingen. Na het
openen van een werkgebied is de importpreview verouderd en is een read-only
hercontrole verplicht. Een inmiddels exact geïdentificeerd conflictbronartikel
wordt read-only als Al gekoppeld getoond, nooit als goedgekeurd bronbewijs
of opnieuw verwerkbaar voorstel. De zoekhints zijn nooit bewijs of invoer voor een
barcodewriter. Geen extra API, writer, product, schema of matchingregel.


## Uitbreiding: productgegevens voor historisch brononderzoek (1.12.593)

Alleen bij de bestaande Superuser-desktopactie **Exporteren voor ChatGPT** vraagt de
browser de geselecteerde artikelreferenties op via de alleen-lezen export-context.
De normale zevenkoloms-export, formaatmarker v1 en alle import- en
goedkeuringsregels blijven ongewijzigd. De vier optionele onderzoekskolommen
zijn geen GTIN-, identiteits- of goedkeuringsbewijs en worden door terugimport
niet verwerkt:

- Aankoopdatum (maand), als JJJJ-MM in plaats van een individuele aankoopdag;
- Prijs per verkoopeenheid (EUR), uitsluitend geregistreerde eenheidsprijs bij
  positief integraal geteld aantal (ook zonder eenheidsaanduiding); nooit prijs
  afleiden uit bon- of regeltotaal. Onzekere gewichteenheid blijft leeg;
- Artikelkorting (EUR), geregistreerde korting bij precies één getelde
  verkoopeenheid; bij meerdere stuks of onbekende korting blijft het veld leeg;
- Oorspronkelijke kassabonregel, uitsluitend reeds zichtbare producttekst
  waarvan de oorspronkelijke bronomschrijving overeenkomt.

PO-correctie 1 januari 2027: geen drempel van vijf huishoudens en geen
toestemmingsregister per huishouden. Ook één waarneming is voldoende voor
productonderzoek. De expliciet toegestane platformbrede onderzoeksprojectie
selecteert één samenhangende waarneming voor dezelfde exacte winkel, nummer
(ook lege code, apart gehouden van genummerde varianten) en productnaam;
voorkeur voor een prijs met aankoopmaand, daarna meest recente maand.
De context is een zoekhint, geen bewijs dat een naam zonder nummer één
productidentiteit vertegenwoordigt. De selectie is onafhankelijk van
de huishoudcontext of de specifieke geselecteerde bronregel. Er is geen
huishoudtelling. Geen nieuw bon-ID, huishoud-ID, gebruikers-ID, aankoopdag,
winkelvestiging, volledige bon of bronkoppeling naar browser/CSV. De
bestaande opake artikelreferentie blijft uitsluitend ter terugimport; de
gekozen productfeiten hoeven niet uit die specifieke bronregel te komen.
De autorisatie blijft de expliciete Superuser-systeemactie met live
platform-viewpermissie; geen huishouddata-inzageroute. Productinformatie is
niet hetzelfde als een volledige aankoopregistratie; absolute anonimiteit
tegen externe voorkennis wordt niet geclaimd.

Ontbrekende feiten blijven afzonderlijk leeg; onbekende verkoopeenheid
blokkeert bijvoorbeeld niet de aankoopmaand of productomschrijving. Voor
een niet-bonbron worden de vier velden niet afgeleid. Bij een technisch
mislukte contextaanvraag wordt geen gedeeltelijk bestand gedownload.
Geen migratie, nieuw gegevensregister of gegevenswijziging.
