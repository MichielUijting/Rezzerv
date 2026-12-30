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
| AR-02 / 2.1 | Bereikbare backend en demo-account | Bestaande iOS fullstack geïsoleerde CI-backend en canonieke accounts | PR #756 build-time kwalificatie groen; nieuw opt-in geïsoleerd reviewprofiel en read-only configuratiebewijs; read-only lokale runtimecontrole beschikbaar; publieke host, bewijs van synthetische dataprovenance en reviewaccount nog niet ingericht |
| AR-03 / 5.1.1(v) | Account aanmaken én verwijderen | SettingsMyAccountPage/AccountDeletionPanel, consumer_account_deletion_service; bestaande route-, DB- en filesystemtests. Baseline accepteert onvolledig verwijdervoorbeeld en onbevestigde HTTP-200-verwijderrespons; deze increment repareert dit. | PR #754: drie contracttests, Playwright-review en finale kandidaatvalidatie groen. Controleer fysieke self-service delete, gedeelde huishouddata, credentials, sessies en bewaartermijnen; geen herimplementatie |
| AR-04 / 5.1.1(i) | Privacyverklaring vanuit app, publiek URL en dataretentie | SettingsHelpAboutPage linkt naar instellingen, geen privacyverklaring op die route; privacy-instellingen zijn geen privacybeleid | Inventaris van daadwerkelijke gegevens/ontvangers/retentie, bevestigde verantwoordelijke/contact, gedragen privacytekst en bereikbare officiële URL |
| AR-05 / 5.1.1(ii) | Vrije toestemming, correcte status, intrekken | Baselinefout gereproduceerd: mislukte GET toont defaults; service accepteert ongeldige JSON bij HTTP 200; PUT schrijft alle zes keuzes. Deze increment repareert dit. | PR #754: vijf contracttests, Playwright-herstel/intrekking en finale kandidaatvalidatie groen. Controleer later ook de daadwerkelijke toepassing van toestemmingen door de centrale backend |
| AR-06 / 4.2 | Voldoende zelfstandige functionaliteit | Native iOS-groepen account, shopping, inventory, kassa, almost, native; bestaande bronfixtures | Hergebruik bestaande groepen; fysieke navigatie, toetsenbord, camera/barcodes, voorraad en bonketen; geen website-wrapper als terugvalroute |
| AR-07 / 5.2.2 | Toegestane winkelkoppelingen | AH/Jumbo/Lidl integraties; #753 sluit echte winkelaccounts expliciet uit | Per dienst autorisatie/gebruiksvoorwaarden aantonen; normale fout-/annuleer-/terugkeerroute beproeven met toestemming; geen onrechtmatige toegang of reviewer-specifieke bypass |
| AR-08 / 5.1, 2.1 | iOS-permissieteksten, privacy manifest en SDK-inventaris | Capacitor iOS 8.6.0; gegenereerd Xcode-project | PR #754-archief: beide SDK-manifesten aantoonbaar aanwezig; cameratekst ontbreekt. Dit increment voegt de cameratekst en fail-closed archiefcontrole toe. App-level gegevensinventaris/required-reason-audit, SDK-signing en werkelijke toesteltest blijven open. |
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
| Privacy | Open Hulp & Over, lees actuele keuzes, simuleer 503 en onvolledig HTTP 200, herlaad, trek toestemming in | Bestaande Help/About Playwright-test uitgebreid; service weigert onvolledige antwoorden en requests | PR #754: vijf contracttests en UI-CI groen; echte privacyverklaring en beleidsafdwinging open |
| Account | Open Mijn account, bekijk verwijderimpact, bevestig met wachtwoord; test uitsluitend fictieve accounts | Bestaande deletion-preview, delete-service, route-, DB- en filesystemtests; bij gedeeld huishouden behoud overige gegevens | PR #754: drie contracttests en UI-CI groen; fysieke review en retentie-inventaris open |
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


## Increment: aantoonbare iPhone-pakketprivacy en cameratoestemming

PR #754 is gemerged op main `66be9152e7b4a801e254a03571ed316de9fec6ce`,
versie 1.12.565. Finale kandidaat `5c207abc02faac1c7bed0ef4f434e4a1eb534c8a`:
[exact F7](https://github.com/MichielUijting/Rezzerv/actions/runs/50916281465)
21/21 authorities groen; oorspronkelijke native iOS run
[50908421719, poging 2](https://github.com/MichielUijting/Rezzerv/actions/runs/50908421719)
met alle zes groepen en oorspronkelijke Android run
[50906409399, poging 2](https://github.com/MichielUijting/Rezzerv/actions/runs/50906409399)
zijn onafhankelijk hergebruikt bij Ready. Geen nieuw fysiek bewijs.

De SHA-256-check van het daadwerkelijke ongetekende PR #754-archief (artifact
17484439854) is geslaagd. Inspectie van `App.app` toont twee Swift PM-frameworks:

| Gebundelde SDK | Bundle-ID | PrivacyInfo.xcprivacy (SHA-256) |
| --- | --- | --- |
| Capacitor | com.capacitorjs.ios.Capacitor | 1bac827f49b2b8a5358491b9698203bf191791a6f1ba3a3ace3b1285d52d2d17 |
| Cordova | com.getcapacitor.ios.CapacitorCordova | 5a9b8fc0cddb10201bb47cc2804b3f004c7251476622d25bfc4eb54ed46e1084 |

Beide SDK-manifesten verklaren bij deze specifieke SDK-versie geen tracking,
trackingdomeinen, verzamelde datatypes of required-reason APIs. Dit zijn
**uitsluitend SDK-verklaringen**, geen verklaringen over Inhuis of de centrale
backend. Apple noemt beide SDK's in de
[SDK-manifestvereisten](https://developer.apple.com/support/third-party-SDK-requirements/).
Ondertekende SDK- en appdistributie is niet door dit ongetekende archief bewezen.

Dezelfde inspectie toont dat `NSCameraUsageDescription` ontbreekt, terwijl
`frontend/src/features/kassa/receiptCamera.js` en
`frontend/src/lib/barcodeScanner.js` video zonder audio aanvragen en
`ArticleBarcodeScanAction.jsx` de camera via de bestaande file-input gebruikt.
Risico: een ontbrekende iOS-permissietekst kan camera-aanvragen onbruikbaar
maken en app-review/gebruik blokkeren. De bestaande native projectgeneratie
krijgt één Nederlandstalige cameratekst; geen nieuwe bedrijfslogica, geen
microfoon- of extra fotobibliotheektoestemming zonder aangetoonde noodzaak.

De bestaande device-compile valideert SDK-identiteit, beide daadwerkelijk
gebundelde manifesten, hun gecontroleerde semantische inhoud en de cameratekst
vóór publicatie van het ongetekende CI-artefact. Bij een gewijzigde SDK-verklaring
is nieuwe inhoudelijke beoordeling vereist; het script schrijft geen SDK-manifest.
Het bestaande artefact bevat voortaan `privacy-evidence.json` met SDK-paden,
hashes en cameratekst. Zeven goedkope negatieve/positieve contracttests draaien
in de bestaande preflight; op het originele PR #754-archief faalt de nieuwe
controle aantoonbaar op de ontbrekende cameratekst. Het nieuwe macOS-archief
moet nog bewijzen dat de reparatie daadwerkelijk in de build zit.

Open voor volgende review-incrementen: app-eigen gegevensstromen, ontvangers,
retentie, formele App Privacy-antwoorden en onderzoek van app-eigen
required-reason APIs (geen leeg appmanifest op basis van SDK-manifesten);
verificatie van de publieke privacy-URL; veilige testhost en reviewer-account;
Universal Links en uitnodigingshervatting; Apple-team, signing, TestFlight en
fysieke camera-/reviewproef. Geen inzending of productieactie zonder afzonderlijke GO.


## Increment na PR #755: kwalificatie van het TestFlight-reviewdoel

PR #755 is gemerged op main `d1825eb52c7853a500ae7f40790461e59c5fd987`,
versie 1.12.566. Finale kandidaat `be10015c9dc723f09d60b8e78cbe60443e0efc20`:
[exact F7](https://github.com/MichielUijting/Rezzerv/actions/runs/51028035765)
21/21 authorities groen. Oorspronkelijk Android-bewijs run
[51007558572](https://github.com/MichielUijting/Rezzerv/actions/runs/51007558572)
poging 1 en iOS-bewijs
[51008085651](https://github.com/MichielUijting/Rezzerv/actions/runs/51008085651)
poging 4 zijn bij Ready onafhankelijk hergebruikt. Het ongetekende fysieke
archief met cameratekst en SDK-manifesten is daadwerkelijk gecontroleerd;
geen Apple-signing of fysieke installatie.

**AR-02 oorzaak en risico:** de bestaande distributie-origincontrole
controleert syntactisch een HTTPS-host, maar een geldige hostnaam kon
ook een intern DNS-adres, verkeerd databasemilieu of onjuiste serverversie
opleveren. Een build met zo'n doel kan onbruikbaar zijn of in het verkeerde
milieu gebruikersgegevens verwerken.

**Impact / oplossing:** de bestaande fysieke native generatie weigert een
geconfigureerde build totdat de read-only kwalificatie van het expliciete
reviewdoel slaagt. Via de al bestaande centrale /api/health en /api/version
worden exact de aangewezen afzonderlijk benoemde PostgreSQL-database en
kandidaatversie gecontroleerd, met normale HTTPS-certificaatvalidatie,
DNS-adrescontrole en -pinning, geen redirects, begrensde respons en deadline.
Geen wijziging aan backendroutes, bedrijfslogica, desktop, Android,
simulatorproces of gebruikersdata; geen nieuwe zware CI-authoriteit.
De offline ongetekende device-build blijft ongewijzigd in doel en gedrag.
Zie het [reviewdoelcontract](../../packaging/ios-inhuis-probe/README.md#testflight-reviewdoel).

**Verwachte uitkomst en restbewijs:** de build faalt gecontroleerd vóór
het vastleggen van een ongeschikt origin; de contracttests gebruiken
synthetische responses, niet een werkelijke reviewhost. Database-identiteit
is niet hetzelfde als gegevensisolatie. Voor een echte review moeten nog
een apart leeg datamilieu en veilig publiek hostingprofiel worden aangelegd
en gecontroleerd, een synthetisch reviewer-account via de bestaande
accountvoorziening beschikbaar zijn, de host daadwerkelijk kwalificeren en
de fysieke app alle genoemde scenario's doorlopen. Apple-team, signing,
Universal Links, privacyverklaring en daadwerkelijke TestFlight-/reviewactie
blijven open. Geen productie- of externe actie geautoriseerd door deze PR.


## Increment na PR #756: geïsoleerd review-runtimeprofiel

PR #756 is gemerged op main `3f044087175d3e3dc550f97f0c2841b557350882`,
versie 1.12.567. Gecontroleerde kandidaat `c4453a2cb3b31cb9e1bdb76f26ea9fcff2403e03`:
[exact F7](https://github.com/MichielUijting/Rezzerv/actions/runs/51065433779)
21/21 groen; Android oorsprong 51049840791/1 en iOS oorsprong 51050326416/2
zijn bij Ready onafhankelijk hergebruikt; geen zware heruitvoering.
De nieuwe buildkwalificatie is bewezen met contract- en archieftests,
niet met een echt publiek reviewdoel.

**AR-02 oorzaak en oplossing:** de bestaande lokale Compose-defaults mogen
niet rechtstreeks publiek worden gebruikt. Het opt-in [reviewprofiel](../deployment/TESTFLIGHT-REVIEW-ENVIRONMENT.md)
combineert dezelfde twee Compose-bronbestanden met gescheiden project-/database-
identiteit, eigen volumes/rollen, loopback-ingang, uitsluitend privé backend-
en databasenetwerk, veilige sessieconfiguratie en uitgeschakelde externe
credentials. De centrale database-entrypoints en de read-only validator
gebruiken hetzelfde technische review-configuratiecontract. Er is geen
alternatief bedrijfsproces of eigen reviewbackend.

Vijf gerichte goedkope contracttests bevatten meerdere negatieve varianten
en bewijzen dat beide database-entrypoints een onveilige review-URL
weigeren vóór engine-initialisatie. De bestaande releasepackage-CI rendert
en valideert ook het werkelijke samengestelde Compose-model met tijdelijke
synthetische inputs vóór de bestaande build. Geen nieuwe zware workflow,
deployment, echte secrets of echte reviewdata.

Restbewijs: werkelijk leeg/gescheiden datamilieu, veilige host en lokaal
netwerk, modelassets en runtime-acceptatie (geen warmup-bypass), synthetisch
reviewaccount, werkelijk HTTPS-doel, signing en TestFlight-proef. De
privacyverklaring, Universal Links, app-eigen gegevensinventaris en overige
reviewmatrixpunten blijven afzonderlijk open.

## Increment na PR #757: werkelijk gekoppelde review-runtime controleren

PR #757 is gemerged op main `1c24e6c4272604f584c364f96a100a7f9a62663a`,
versie 1.12.568, gecontroleerde kandidaat `e5a0089989c77e5d7c9b4545dd8aed350568580e`.
[Exact F7](https://github.com/MichielUijting/Rezzerv/actions/runs/51288550462)
21/21 groen; alle 41 Ready-workflows groen. iOS
[51176284943/poging 7](https://github.com/MichielUijting/Rezzerv/actions/runs/51176284943)
en Android [51175617901/poging 1](https://github.com/MichielUijting/Rezzerv/actions/runs/51175617901)
zijn bij Ready onafhankelijk hergebruikt; geen zware native heruitvoering.
De ongetekende fysieke iPhone-build en HTTPS-simulatorbuild zijn groen,
net als de zes functionele iOS-groepen. Geen bewijs van Apple-signing of
installatie via TestFlight.

**AR-02 oorzaak en risico:** de configuratievalidator kan geen afwijkende
bestaande containers, gekoppelde volumes, gedeelde netwerken, stiekeme
environment-overrides of een oude runtime constateren. Alleen een geldige
Compose-configuratie of database-naam is dus onvoldoende.

**Impact / oplossing:** het reviewprofiel krijgt expliciete kandidaatlabels
op de bestaande backend- en frontend-images. De nieuwe read-only
runtime-inspectie gebruikt dezelfde configuratievalidator en dezelfde
project-/volume-/netwerkcontracten; zij inspecteert uitsluitend het expliciete
reviewproject op een lokale Docker-context, geen startup of mutaties.
Het daadwerkelijke netwerk, de mounts en de versie/commit via de bestaande
loopback-API en het frontend-buildmarker worden fail-closed gecontroleerd.
Geen nieuwe bedrijfslogica, API, databasewijziging of platformadapter.
Zie [het reviewcontract](../deployment/TESTFLIGHT-REVIEW-ENVIRONMENT.md).
De bestaande release-CI rendert het overlay-model en draait dertien goedkope
contracttests met synthetische Docker-metadata en negatieve varianten.

**Restbewijs:** deze controle bewijst actuele configuratie/attachment en
gerapporteerde kandidaatidentiteit, niet de inhoud of herkomst van de
volumes, cryptografische imageherkomst, bescherming tegen een beheerder op de
host, echte runtimeacceptatie, publieke HTTPS, egress-beleid of Apple-signing.
Het gecontroleerde provisioning-/startplan, modelassets, demonstratieaccount
en de fysieke praktijkproef blijven open; geen host gekozen of gestart.
