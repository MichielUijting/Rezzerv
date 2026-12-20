# PR #740 – uitnodigingen, persoonlijke winkelimport en autorisatie

**Status:** implementatiecontract. Deze tekst is geen acceptatie- of runtimebewijs.
**Risicoklasse:** L. Definitieve vrijgave vereist de normale/preflightchecks,
F7 exact-candidate en een lokale PO-proef volgens de repositoryregels.

## Uitnodigingen

- `start.bat` gebruikt de bestaande origin-resolver, gebaseerd op de private
  Tailscale Serve-configuratie. Een expliciete geldige HTTPS-origin heeft
  voorrang; de applicatie configureert geen publieke Tailscale Funnel.
- De backend weigert een `link_only`-uitnodiging **vóór** een databasewrite
  wanneer geen valide HTTPS-uitnodigingsadres is ingesteld.
- Meerdere onafhankelijke uitnodigingen mogen naast elkaar geldig zijn.
  De token zelf wordt niet blijvend plaintext in de database opgeslagen.
- Ook het scherm voor het **inrichten van een nieuw gedeeld huishouden**
  gebruikt nu uitsluitend `Link aanmaken`, niet het eerdere verplichte
  e-mailveld of een e-mailverzendknop. Het hergebruikt dezelfde origincontrole,
  eenmalige token-link, rijke/gewone klembordfunctionaliteit en mobiele
  deeloptie als de reguliere huishoudinstellingen. De link is direct klikbaar.
  Eventueel tijdens de inrichting aangemaakte links worden ingetrokken als
  de beheerder die inrichting naar Alleen terugzet.
- Acceptatie en werkelijk ongebruikt verlopen schrijven ieder via de bestaande
  idempotente lifecycle hoogstens één persoonlijke melding voor de uitnodiger.
- De bestaande onderhoudsbeveiligde achtergrondcyclus verwerkt vervaldatums
  periodiek zonder actief verzoek van de uitnodiger, los van AH-autoimport.

## Persoonlijke digitale winkelverbindingen

- Een nieuw uitgenodigd regulier lid start alleen zijn of haar eigen
  eenmalige onboarding, met server-side voortgang per gebruiker/huishouden.
- AH OAuth-verbindingen en accountcheckpoint zijn persoonlijk. Een nieuwe
  expliciete OAuth-login reset het persoonlijke importbewijs en boncheckpoint;
  een reguliere tokenverversing doet dit niet.
- De eerste persoonlijke AH-onboarding pagineert over de **volledige**
  beschikbare historie, met pagina's van maximaal 100 bonnen. Ook bij exact
  100 bonnen wordt een volgende lege pagina gecontroleerd. De veiligheidsgrens
  is 5.000 bonnen; overschrijding of overlappende pagina's faalt zichtbaar
  zonder vals voltooiingsbewijs. Vernieuwde OAuth-sessies worden per pagina
  veilig vastgelegd. Latere losse synchronisaties blijven normaal incrementeel; zie de afzonderlijke uitzondering voor bewezen gedeeltelijke AH-ontvangst hieronder.
  Alleen een aantoonbaar complete eerste scan mag het AH-onboardingbewijs
  opslaan.
- Jumbo en Lidl gebruiken een server-side gebonden persoonlijke run-ID,
  geautoriseerde wachtrij-ID's en voltooiingsbewijs uit de canonieke Kassa.
  Er is geen succesvol onboardingsresultaat zolang daarin niet alle bonnen
  de vereiste verwerkingsstatus hebben bereikt.
- Voor Lidl geeft `GET /api/receipts/retailers/lidl/import-window`
  afzonderlijk `can_manage` en `personal_import` terug. De frontend
  beslist via `personal_import`, niet via een veronderstelde rol.
- `GET /api/receipts/retailers/import-queue/status` laat voor een persoonlijke
  import alleen wachtrij-ID's zien waarvoor het huidige lid een eigen
  `personal_retailer_history_queue`-relatie heeft.
- `GET /api/receipts/retailers/history-progress` blijft de gedeelde bon- en
  voorraadstatistieken tonen, maar gebruikt bij persoonlijke verbindingen
  alleen de huidige eigenaar voor importwachtrijstatistieken.
- Bij rolwijziging blijft een bestaande persoonlijke winkelidentiteit en
  historie persoonsgebonden. Legacy-beheerderscredentials worden niet
  automatisch overgenomen, vermengd of van eigenaar veranderd.

## Gedeelde import en huishoudinstellingen

- De oude `/api/store-connections`-routes zijn beheergebonden. Een
  `latest-batch`-opvraag vereist huishoudbeheerder en filtert op het
  werkelijk geautoriseerde huishouden.
- Legacy admin-, diagnose- en testfixture-routes die kassabon- of
  voorraadgegevens muteren of gedetailleerd uitlezen vereisen platformadmin
  of huishoudbeheerder, en controleren dat vóór de eerste databasewrite.
  Een bekende batch-UUID of een directe test-API-link is geen bevoegdheid.
- Legacy `/api/purchase-import-batches/{id}` en de oude
  `/api/purchase-import-lines/{id}`-lees- en schrijfroutes gebruiken de
  actuele sessie en het huishouden uit de betreffende batch. De bestaande
  functionele rechten van leden blijven behouden, maar Kijkers kunnen
  geen importregels muteren.
- Huishoudleden kunnen de toepasselijke huishoudinstellingen bekijken,
  zonder toegang tot het gedetailleerde persoonlijke rolwijzigingslogboek.
  De afzonderlijke `authorization/members`-lezing geeft alleen bij
  `permissions.manage` de persoonlijke permission overrides met interne
  beheerdersredenen terug. Een regulier lid mag die redenen niet uitlezen.
  Het afzonderlijke `/api/household/role-audit` vereist beheerdersrol.

## Visuele presentatie

- Centrale thumbnails en detailoverlay blijven de bronnen voor de
  representatieve artikelfoto. Geen willekeurige gelijknamige match.
- De selectievakjes voor de gehele desktop-tabel hebben overal dezelfde
  formulering. Mobiele 'Deze pagina'-selectie raakt alleen de zichtbare pagina.
- Bestaande filters, bulkacties, paginering en CSV-export blijven apart
  testbaar in Voorraad, Bijna op en Winkelen.

## Acceptatie en beperkingen

De contracttests onder `backend/tests/test_personal_*`,
`backend/tests/test_legacy_*`, de uitnodigingstests en de
relevante `frontend/tests/*.contract.mjs` bewaken regressies.
Dit garandeert niet dat een werkelijk extern toestel de Tailscale Serve-origin
kan bereiken of dat een echt AH/Jumbo/Lidl-account op de testdag succesvol
bonnen teruglevert. Die proef vergt de werkende, niet-destructief bewaarde
lokale runtime en afzonderlijk bewijs. Een Draft-groene check van een eerdere
SHA geldt nooit als F7-bewijs voor de definitieve kandidaat.

## PR745: nieuwe eerste beheerder

Nieuwe reguliere registraties en quick-start van een nieuw huishouden seeden de bestaande persoonlijke winkelonboarding met de server-side gebruikersidentiteit. Daarmee gebruikt ook de eerste beheerder de bestaande persoonlijke AH-/Jumbo-/Lidl-autoriteit en de eenmalige onboardingstatus, niet de legacy huishoudcredential. Reeds bestaande legacy koppelingen worden niet gemigreerd, verwijderd of overschreven. Voorraad blijft huishoudgebonden. Gerichte registratie-, contract- en browserregressie en echte twee-account-praktijkproef vereist.

## PR745: gedeeltelijke AH-ontvangst

Een volledig geïnventariseerde persoonlijke AH-historie kan een afzonderlijk, server-side bewezen gedeeltelijk resultaat krijgen als minstens één bon ontvangen/bekend is en de overige afwijzingen uitsluitend toegestane inhoudelijke bronfouten zijn. De exacte persoonlijke credential blijft de bewijsautoriteit. Een gedeeltelijk resultaat bewijst niet dat alle bonnen geïmporteerd zijn. De finale historische voorraadcontrole blijft onverkort vereist; na geslaagde verwerking volgt automatische onboardingafronding met waarschuwing. De reguliere AH-achtergrondimport wacht tot persoonlijke onboarding is afgerond en herhaalt bij gedeeltelijk bewijs de volledige historie voor dezelfde credential. Andere leden en Jumbo/Lidl behouden hun eigen bestaande autoriteit. Nieuwe expliciete OAuth-login verwijdert het eerdere bewijs; cookies zijn geïsoleerd per poging.

## PR745: Android-uitnodiging en hervatting van winkelonboarding

Dezelfde persoonlijke winkelroute geldt voor beheerder en genodigd lid, op
Android, iOS en web/desktop. PO-besluit 14 december 2026: geen
platformafhankelijke functionele processturing. De opgeslagen persoonlijke
selectie, winkelresultaten, runbewijzen en canonieke volgende-winkelkeuze zijn
leidend. Een gedeeltelijk AH-resultaat verhindert Jumbo/Lidl niet. De
hervattingsroute controleert eerst de persoonlijke runbewijzen en kiest daarna
de eerstvolgende nog niet gestarte geselecteerde winkel; de bestaande
AH-credentialhervatting blijft intact. Geen automatische retry van mislukte
winkels of nieuwe start bij gepauzeerde verwerking. De speciale Android-gate,
browserkeuzeknop en providerselectie via een browser-handoffquery zijn
verwijderd. Geen parallelle onboarding, dubbele statuslogica of oude
alternatieve beslisroute behouden.

PO-correctie 15 december 2026: automatische onboarding gebruikt uitsluitend
de automatische winkeltransportadapter. De oude bladwijzerroute, Chrome-intent,
browseradresoverdracht en winkel-overslaanactie zijn uit de onboarding verwijderd.
Handmatige bonimport blijft uitsluitend beschikbaar via de bestaande Instellingen.
Een ontbrekende automatische brug wordt generiek vóór een nieuwe geselecteerde
winkelreeks gecontroleerd, ongeacht OS, rol of user-agent; bij ontbrekende
capaciteit blijft de opgeslagen keuze pending en worden geen bonnen, resultaten
of winkelkeuzes gewijzigd. AH-only blijft via de bestaande OAuth mogelijk.
Een gewone browser zonder automatische Jumbo/Lidl-adapter kan die geselecteerde
reeks niet automatisch uitvoeren, ook niet op desktop. Geen overdracht van
tokens, cookies of accountcredentials. De uitnodigingspagina kan nog installatiemogelijkheden
tonen vóór de onboarding; geverifieerde Android App Links en automatische
APK-installatie zijn niet bewezen. Praktijkbewijs voor beide gebruikersrollen
en de toepasselijke clients blijft vereist.

### PR745: hervattingsreparatie na Android-praktijkproef

Een laat beschikbare native JavaScript-interface wordt binnen de vertrouwde
document-origin begrensd opnieuw gecontroleerd. De app accepteert pas een
start nadat de native listeners geregistreerd zijn. Een tijdelijke transportfout
bij het lezen van de persoonlijke runstatus wordt maximaal driemaal geprobeerd;
autorisatie- of protocolfouten blijven fail-closed. Bij blijvende onzekerheid
toont de centrale feedback een herstelbare fout, zonder de winkelkeuze, bonnen
of onboardingresultaten te veranderen. Een opgeslagen gedeeltelijk AH-resultaat
wordt niet opnieuw geopend; de bestaande volgende-winkelkeuze blijft leidend.
Automatische overdracht van een HTTPS-uitnodiging naar de test-APK blijft
afhankelijk van geverifieerde Android App Links en signing; geen bearer-token
via een custom URI-scheme. Praktijkbewijs voor de hervatting blijft verplicht.
