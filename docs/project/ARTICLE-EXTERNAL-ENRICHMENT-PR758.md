# PR 758 — externe artikelverrijking, besluit en eerste increment (23 december 2026)

TEST_LEVEL_PROVISIONAL: L — gedeelde Artikelbeheer- en barcode-importgrens, frontend, identiteit en autorisatie. De bestaande L-gates van PR 758 blijven gelden. Geen zwaar exact-candidatebewijs tijdens deze Draft-fase.

## Doel en aanleiding

PO-besluit: vervolg de externe verrijkingsroute binnen dezelfde PR 758, niet in een aparte PR. De praktijkproef op de vorige kandidaat gaf 41/60 zoekopdrachten met suggesties in zowel M0 als M1, vijf winkelbarcodes en één exact-naamvoorstel in beide fasen. Dat is geen bewezen betere matching. Extern onderzoek is een aanvullende bronadapter, niet een beslis- of schrijfmotor. Geen wijzigingen in huishoudartikelen, bonnen, voorraad, synoniemen, classificatie of bestaande matches door het export- en beoordelingsbestand.

## Impactanalyse

| Bestaande autoriteit | Hergebruik en begrenzing |
| --- | --- |
| `ExternalDatabases2Page.jsx` / centrale ED2-overzichtsprojectie | Eén selectie, dezelfde bronrecords, één gedeelde CSV-builder; gewone zevenkoloms-export blijft bytecompatibel. Nieuw formaat uitsluitend via expliciete Superuser-desktopactie na volledig laden. |
| `barcode_import_routes.py` + `BarcodeImportReview.jsx` | Zelfde bestaande beveiligde preview en tabel. Legacy imports (inclusief vierkolomsbestand en Aanvulstatus) ongewijzigd. Versiegebonden externe resultaten uitsluitend read-only en niet goedkeurbaar. |
| `external_unlinked_articles_service.list_all_external_articles` | Eén actueel bronoverzicht per preview; geen extra DB-query per rij, geen alternatief artikelregister. |
| `barcode_identity_service` en bestaande afgeleide-boncodeblokkade | Bestaande GTIN-validatie hergebruikt; een geldige checksum is geen bewijs van productidentiteit. |
| `catalog_routes.save_ed2_manual_barcode` | Bestaande canonieke handmatige writer blijft ongewijzigd. V1 roept deze niet aan. Een afzonderlijke bewezen overdracht naar deze autoriteit is vervolgincrement, geen tweede writer. |
| PR 691/692 `catalog_classification_export_service` / import | Catalogusreferenties kunnen als afzonderlijk ondersteunend exportbestand worden gebruikt; GS1/CBS, classificatie en bevestiging blijven de bestaande aparte processen. Geen wijziging in die code. |

Vastgestelde resterende legacy-beperkingen: brononderbouwing uit het huidige CSV-bestand wordt niet als bewijs doorgegeven aan de schrijver; bulkgoedkeuren herleest het volledige overzicht per regel. Geen opportunistische wijziging van deze werkende legacy-route in dit eerste read-only increment. De oude inline CSV-builder is vervangen, niet parallel behouden.

## V1-uitwisselcontract

In Artikelbeheer → Identificeren selecteert de Superuser artikelen en kiest **Exporteren voor ChatGPT**. Normaal **Exporteren** behoudt het oude bestand. Het nieuwe UTF-8/semicolon CSV-bestand `inhuis-artikelverrijking-v1.csv` bevat uitsluitend geselecteerde bronartikelen, de oorspronkelijke zeven exportkolommen plus:

- exportformaat, bestaande artikelreferentie, winkelcode, gescheiden bestaande Catalogus- en handmatige barcode, Catalogusreferentie en -naam, technische identificatie- en koppelingstatus, bestaande controlereden;
- lege voorstelkolommen: `Voorgestelde barcode`, `Gevonden productnaam`, `Merk`, `Variant`, `Verpakking`, `Voorgestelde Catalogusreferentie`, `Bron-URL`, `Onderbouwing`, `Bewijsstatus`.

De artikelreferentie is een bestaande opake bron-ID; de server herleest en vergelijkt die plus bron- en identiteitsvelden exact. Dit is een actuele-gegevenscontrole, geen ondertekend bewijs van oorspronkelijke export of productidentiteit. Bij een veranderde/stale referentie, afwijkende bronvelden, dubbel voorkomen, ongeldige/afgeleide code of ontbrekend bewijs volgt een zichtbare blokkade. De nieuwe velden worden niet naar de database geschreven. Bron-URLs zijn onbetrouwbare tekst, geen automatische server-request; geen credentials, huishoudgegevens, privékassabonnen, volledige aankoopregels, voorraad of gebruikersinformatie in de export. Bestanden rechtstreeks uitwisselen als CSV; codes zijn tekst, open ze niet in een spreadsheet die voorloopnullen verwijdert. Bestaande limieten: 3.000 regels / 2 MB per import; kies kleinere selecties wanneer nodig.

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
