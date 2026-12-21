# Inhuis — Apple Review Readiness

Doel: een echte, installeerbare iPhone-app via TestFlight en daarna een
aantoonbaar complete App Store-kandidaat. Eerst een interne gesimuleerde review,
zonder Apple-aanmelding, signing, upload of productieactie. Gebruik steeds de
gedeelde runtime en bestaande bewijzen; geen review-bypass, tweede functionele
route, eigen reviewbackendlogica of live winkelcredentials.

## Reviewmatrix — eerste bronreview

Eerste bronreview op main 4fad6542041f3827bac3ae89cc9ffe60cfb7366a, met
PR #753 (230393a0f336562b6109e043838a7f3bb4571bb5) inmiddels gemerged. Dit is **geen** officiële Apple-review of fysieke acceptatie.
Status 'voorziening aanwezig' bewijst alleen brondekking, niet dat de
uiteindelijke daadwerkelijk gedistribueerde app slaagt.

| ID / Apple-richtlijn | Controle | Bestaande autoriteit / bevinding | Restbewijs of reparatie |
| --- | --- | --- | --- |
| AR-01 / 2.1, 2.2 | App installeerbaar, start, stabiliteit | PR #753 ongetekend archief gebouwd en gecontroleerd | Apple-team, signing, upload-GO, fysieke TestFlight-installatie |
| AR-02 / 2.1 | Bereikbare backend en demo-account | Bestaande iOS fullstack geïsoleerde CI-backend en canonieke accounts | Publiek vertrouwde HTTPS-testhost, aparte testdatabase, reviewer-account zonder echte gegevens; niet kiezen of publiceren zonder passende PO-toestemming |
| AR-03 / 5.1.1(v) | Account aanmaken én verwijderen | SettingsMyAccountPage/AccountDeletionPanel, consumer_account_deletion_service; bestaande route-, DB- en filesystemtests. Baseline accepteert onvolledig verwijdervoorbeeld en onbevestigde HTTP-200-verwijderrespons; deze increment repareert dit. | Drie lokale contracttests groen; Playwright-reviewtest nog in CI. Controleer fysieke self-service delete, gedeelde huishouddata, credentials, sessies en bewaartermijnen; geen herimplementatie |
| AR-04 / 5.1.1(i) | Privacyverklaring vanuit app, publiek URL en dataretentie | SettingsHelpAboutPage linkt naar instellingen, geen privacyverklaring op die route; privacy-instellingen zijn geen privacybeleid | Inventaris van daadwerkelijke gegevens/ontvangers/retentie, bevestigde verantwoordelijke/contact, gedragen privacytekst en bereikbare officiële URL |
| AR-05 / 5.1.1(ii) | Vrije toestemming, correcte status, intrekken | Baselinefout gereproduceerd: mislukte GET toont defaults; service accepteert ongeldige JSON bij HTTP 200; PUT schrijft alle zes keuzes. Deze increment repareert dit. | Vijf lokale contracttests groen; Playwright-herstel/intrekking nog te valideren in CI. Controleer later ook de daadwerkelijke toepassing van toestemmingen door de centrale backend |
| AR-06 / 4.2 | Voldoende zelfstandige functionaliteit | Native iOS-groepen account, shopping, inventory, kassa, almost, native; bestaande bronfixtures | Hergebruik bestaande groepen; fysieke navigatie, toetsenbord, camera/barcodes, voorraad en bonketen; geen website-wrapper als terugvalroute |
| AR-07 / 5.2.2 | Toegestane winkelkoppelingen | AH/Jumbo/Lidl integraties; #753 sluit echte winkelaccounts expliciet uit | Per dienst autorisatie/gebruiksvoorwaarden aantonen; normale fout-/annuleer-/terugkeerroute beproeven met toestemming; geen onrechtmatige toegang of reviewer-specifieke bypass |
| AR-08 / 5.1, 2.1 | iOS-permissieteksten, privacy manifest en SDK-inventaris | Capacitor iOS 8.6.0; gegenereerd Xcode-project | Analyse van gebundelde SDK's, gebruikte required-reason APIs, werkelijk datagebruik en plist/pakket; geen onbewezen manifestverklaringen |
| AR-09 / 2.1, 5.1 | Sessies, netwerkherstel, gescheiden huishoudens | #752 native adapter en bestaande account-/network-checkpoints; ephemeral sessie overleeft procesbeëindiging niet | Fysieke test van echte lokale WebView met de toegestane HTTPS-testorigin, logout, hervatten, isolatie en netwerkherstel; geen automatische login-bypass |
| AR-10 / 2.1 | Uitnodigingen, App/Universal Links | Bestaande gemeenschappelijke onboarding | Geverifieerde domein-association, veilige linkhervatting na installatie, bestaand huishouden toetreden; geen geïmproviseerde browserroute |
| AR-11 / 2.3 | Metadata, screenshots, support, leeftijdsclassificatie, privacygegevens en export | Nog geen App Store Connect-kandidaat | Alleen daadwerkelijke versie beschrijven; verifieer Apple-account, contact en relevante gegevens; geen claims voor niet-werkende functionaliteit |

## Baseline van de gesimuleerde review

De onderstaande geverifieerde resultaten gelden voor PR #753, niet automatisch
voor nieuwe kandidaten. Het is geen bewijs van een ondertekende fysieke app.

- [Native iOS run 50851711728](https://github.com/MichielUijting/Rezzerv/actions/runs/50851711728):
  ongetekend archive, native simulator-build, backendvalidatie, alle zes
  functionele groepen en onafhankelijke gate geslaagd; poging 3 hergebruikt de
  gecontroleerde resultaten van eerdere pogingen. Aggregate-artifact 17468472395,
  native receipt 17468709108.
- [Ready iOS-herverificatie 50876937154](https://github.com/MichielUijting/Rezzerv/actions/runs/50876937154):
  origineel run 50851711728/poging 3 geverifieerd; geen zware heruitvoering.
- [Ready Android-herverificatie 50876937258](https://github.com/MichielUijting/Rezzerv/actions/runs/50876937258):
  origineel run 50851073981/poging 1 geverifieerd; geen zware heruitvoering.
- [Exact F7 50876937142](https://github.com/MichielUijting/Rezzerv/actions/runs/50876937142):
  alle 21 authorities groen.

### Uitvoerbare reviewscenario's en resterend bewijs

| Scenario | Stappen vanuit de normale UI | Verwacht / bestaande testautoriteit | Bewijsstatus |
| --- | --- | --- | --- |
| Reviewtoegang | Open de app, registreer, sla winkels over, log uit/in | Canonieke accountgroep, servercookie; reviewaccount blijft geldig in aparte testomgeving | Simulatorbaseline groen; publieke testhost/ondertekende build open |
| Huishouden | Nodig fictief lid uit, volg link, controleer rechten en tweede huishouden | Bestaande onboarding- en autorisatiecontracten; geen gegevenslek of omzeiling | F7-baseline groen; Universal Link, installatiehervatting en echte iPhone open |
| Aankopen | Voeg synthetische boodschappen toe, plaats in winkelwagen, rond af | Bestaande shopping-groep, serverstatus en lijst | Simulatorbaseline groen; fysieke bediening open |
| Voorraad | Zoek en open artikel, pagineer, pas aantallen aan | Bestaande inventory/native-groepen, correcte PostgreSQL-state | Simulatorbaseline groen; echte camera/barcode en toetsengedrag open |
| Bonketen | Verwerk fictieve bon via Kassa en Uitpakken | Bestaande kassa/voorraad- en P0-ketenautoriteiten | Simulator/F7-baseline groen; echte winkelretour en camera open |
| Bijna op | Wijzig drempel, onderbreek en herstel netwerk, controleer aantallen | Bestaande almost-groep, netwerkherstel | Simulatorbaseline groen; echte lokale native API-route en procesherstart open |
| Privacy | Open Hulp & Over, lees actuele keuzes, simuleer 503 en onvolledig HTTP 200, herlaad, trek toestemming in | Bestaande Help/About Playwright-test uitgebreid; service weigert onvolledige antwoorden en requests | Vijf lokale contracttests groen; UI-CI nog open; echte privacyverklaring en beleidsafdwinging open |
| Account | Open Mijn account, bekijk verwijderimpact, bevestig met wachtwoord; test uitsluitend fictieve accounts | Bestaande deletion-preview, delete-service, route-, DB- en filesystemtests; bij gedeeld huishouden behoud overige gegevens | Drie lokale contracttests groen; UI-CI, fysieke review en retentie-inventaris open |
| iOS-omgeving | Verifieer archief, permission strings, manifest en SDK's; start op echte iPhone | Bestaande Capacitor-build; expliciet testorigin, geen productiehost of signing zonder akkoord | Ongetekend archief groen; verdere pakketanalyse, signing en toesteltest open |
| Externe diensten | Koppel echte winkel alleen na bevestigde toestemming, annuleer en hervat | Gedeelde winkeladapter, geen reviewer-specifieke uitzondering | Open; toestemming en veilige end-to-end proef nodig |

## Gesimuleerde praktijktest

Voer de bestaande account-, shopping-, inventory-, kassa-, almost- en native
testgroepen uit via de canonieke evidence-router, met één geldige bron per groep.
Hergebruik bewijs van dezelfde kandidaat of uitsluitend volgens de bindende
compatibiliteit- en bewijsregels. Voeg ontbrekende scenario's gericht toe aan
bestaande autoriteiten voor accountverwijdering, toestemming, links en iOS-device.
Geen nieuwe zware suite naast de bestaande. Bewaar per review-eis bewijsherkomst
en maak onderscheid tussen bronreview, contracttest, simulator, werkelijk toestel
en externe bevestiging. Zonder fysieke en externe voorwaarden is de review niet
voltooid. Geen persoonsgegevens, wachtwoorden of echte bonnen in repo of logs.

## Officiële bronnen (gecontroleerd 21 december 2026)

- https://developer.apple.com/app-store/review/guidelines/
- https://developer.apple.com/help/app-review/guideline-reference/5-1-1-account-deletion
- https://developer.apple.com/documentation/bundleresources/privacy-manifest-files
- https://developer.apple.com/documentation/bundleresources/describing-use-of-required-reason-api
- https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview/

Apple Review Readiness is geen toestemming om te mergen, te signen, te uploaden
of te publiceren. Volledige review en echte installatie zijn niet mogelijk
zonder een geschikte, geautoriseerde build én veilige geïsoleerde testomgeving.

## Increment: eerste twee aantoonbare reparaties

- Privacy: de server is gezaghebbend voor alle zes persoonlijke toestemmingen.
  Geen ontbrekende waarden vervangen door clientdefaults; scherm en actie
  blijven geblokkeerd totdat de volledige actuele status bekend is.
  Een ongeldig succesvolle opslagresponse wordt evenmin als succes getoond.
- Accountverwijdering: valideer expliciet het verwijdervoorbeeld en de
  serverbevestiging. Een HTTP 200 zonder `deleted: true` mag geen uitlog-
  of verwijdermelding veroorzaken; het oude voorbeeld en invoer worden
  gewist en een nieuwe preview is vereist. De centrale feedbackvoorziening
  verzorgt fouten. Geen verzwakking van wachtwoord, bevestiging, backend
  autorisatie, bestandsverwijdering of gedeelde huishouddata.
- De bestaande frontendregressie omvat twee extra Playwright-scenario's
  en acht goedkope uitvoerbare Node-contracttests. Geen aparte CI-workflow,
  geen daadwerkelijke accountverwijdering door browser-mocks en geen nieuw
  functioneel proces. Werkelijke database-/filesystemacceptatie blijft bij
  de bestaande PostgreSQL-authoriteit.
- Geen release, deployment, registratie van Apple-appidentiteit, signing,
  TestFlight upload of publicatie. Er is geen voltooiingsclaim voor de
  volledige gesimuleerde review of App Store-acceptatie zolang genoemd
  restbewijs openstaat.
