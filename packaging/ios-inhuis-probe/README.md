# Inhuis — geïsoleerde iOS-haalbaarheidsproef

TEST_LEVEL_PROVISIONAL: L
Reden: nieuw native platform en CI-build, onbekende packagingpaden.

Deze eerste increment is een afzonderlijke Capacitor 8.6.0 iOS-simulatorproef met
bundle-ID nl.inhuis.iosprobe. Het is geen nieuwe versie van de reguliere Inhuis-app
en gebruikt uitsluitend lokale fixtures. Geen echte Inhuis-login, winkelbezoek,
kassabonimport, accounts, backend, data, cookies, certificaten of signing.
De technische fixture is geen nieuw productie-UI-patroon.

De macOS-workflow genereert het Xcode-project met Swift Package Manager, bouwt voor
iOS Simulator zonder distributieondertekening en probeert het resultaat te installeren
en te starten in een beschikbare iPhone-simulator. Een launch bewijst nog niet de
visuele of functionele werking. Het buildartifact is niet installeerbaar op een iPhone.
De npm-lock uit de eerste geslaagde run is nu vastgelegd; CI controleert
SHA-256 024d91b39541d49cbb9a4cd0722c949049a4e237cc757780fdc3661fd3b27512
voordat npm ci draait. Directe npm-versies
zijn exact gelijk aan de bestaande Android Capacitor-versies; geen Android-plugin
wordt geïnstalleerd. De proef heeft eigen versie 0.1.0; de reguliere versie blijft
ongewijzigd tijdens deze Draft-increment.

## Volgende acceptatiestappen binnen deze Draft

1. Native build, simulatorlaunch en visuele navigatie bewijzen.
2. Gedeelde Inhuis-frontend en veilige HTTPS/Tailscale-testserverroute beoordelen.
   Eerst een geïsoleerde testomgeving waarin echte winkelintegraties ook server-side
   uitgeschakeld zijn. Geen kopie van de Android-retailerbrug.
3. Echte Inhuis-testlogin en bestaande navigatie op iOS bewijzen; sessies,
   toetsenbord, veilige schermranden en lifecycle controleren. Geen auth-bypass.
4. Testresultaten documenteren, normale gates en eventuele versiesync afronden.
   F7 Full uitsluitend op de finale kandidaat. Geen productiepublicatie, merge
   of signing/TestFlight zonder toepasselijke afzonderlijke PO-GO.

Camera/barcodes, volledige iPhone-functionele acceptatie en de gesimuleerde
winkelbrowser volgen na deze basisproef. Echte winkelintegraties blijven uit
tot de benodigde toestemming en technische toegangsvoorwaarden zijn bevestigd.

## Tweede increment: echte Inhuis-schermen in een geïsoleerde simulator

De bestaande offline proef blijft intact. Een afzonderlijke macOS CI-job bouwt
de ongewijzigde gedeelde frontend en start de echte server-session backend
op een nieuwe PostgreSQL 17 database in RUNNER_TEMP, met de bestaande
split-role initializer, Alembic-preflight en onboarding-databaseverificatie.
De migratorcredential wordt niet aan de backend meegegeven.

De testomgeving is alleen bereikbaar op loopback. Een per run gegenereerde
CA wordt alleen in de wegwerp-iPhone-simulator vertrouwd; ATS/TLS worden niet
uitgeschakeld. De iOS server.url wordt uitsluitend in de tijdelijke checkout
gegenereerd. De proxy blokkeert echte winkelmutaties en externe redirects.
Automatische retailerimport en externe productzoekfuncties worden via de
bestaande platformflags uitgeschakeld; Python DNS/socket-egress wordt geblokkeerd.
Dit is geen algemene OS-netwerksandbox. Geen echte accounts of integratiekeys.

Een CI-only DOM-driver in de echte native WKWebView bedient de bestaande
registratie-, later-koppelen-, logout- en login-knoppen; controleert server-
sessies, zichtbare mobiele pagina's en de bestaande PostgreSQL-authority;
en legt acht screenshots vast. Het driver-script wordt alleen door de
tijdelijke HTTPS-server toegevoegd; het komt niet in een productiebuild.
De navigatie naar modules gebruikt de bestaande routes. Dit bewijst geen
fysieke touch-/toetsenbordinteractie, camera, barcode, gevulde Voorraad of
winkelbrowser. Een simulatorscreenshot is pas bewijs na een groene checkpoint.

MacOS-serverdependencycompatibiliteit, TLS-trust, de daadwerkelijke native
schermtests en lock-checksum moeten met geldig kandidaatbewijs zijn afgedekt.
De lokale Tailscale-/fysieke iPhone-route en Apple-distributie blijven open.
Er wordt geen echte winkelintegratie, productieomgeving of publicatie geactiveerd.

## Derde increment: native iOS veilige schermranden

De gedeelde frontend activeert viewport-fit=cover uitsluitend in de native iOS Capacitor WebView. De bestaande centrale mobiele header en actiebalk gebruiken de WebKit safe-area-insets; registratie, login en horizontale padding zijn aanvullend afgeschermd. De native checkpoints controleren positieve insets en de positie van header- en navigatiebediening. Geen vaste notch-afmetingen en geen Android- of desktopoverride. Fysieke touch, toetsenbord en overige modules blijven afzonderlijk te testen.

## Vierde increment (deel 1): functionele native testuitbreiding

De acht bestaande checkpoints blijven behouden. De native driver voegt boodschappen handmatig toe, wijzigt hoeveelheid en winkelwagenstatus, leest de serverstatus terug en slaat een Bijna-op-instelling op. Meer wordt geopend en gesloten. De bestaande P0 Uitpakken-fixture levert een afzonderlijk synthetisch huishouden, gevulde Voorraad en een canonieke dagartikelbon; de native UI verwerkt de bon en de bestaande P0 PostgreSQL-verifier controleert de eindtoestand. De proxy staat uitsluitend de noodzakelijke testwrites toe. Geen echte winkelaccounts of externe verbinding. DOM-focus en invoer zijn geen bewijs van fysieke iOS-toetsenbordinteractie. Kassa, voorraadcorrectie, gevulde Bijna op en fysieke toetsenbordinteractie blijven afzonderlijke uitbreidingen.

## Vierde increment (deel 2): winkels en instellingen

De CI-only native WKWebView-driver controleert voortaan naast toevoegen en ophogen
ook het terugplaatsen van een winkelwagenartikel, opnieuw afvinken, een tweede
synthetisch artikel verwijderen en de boodschappenlijst afronden. Na iedere
mutatie wordt via de bestaande geauthenticeerde API de echte servertoestand
gecontroleerd. De test staat alleen mutaties van de afgesloten boodschappenlijst
toe; winkelaccounts en retailer-import blijven geblokkeerd.

De Bijna-op-instelling wordt na opslaan ook na weg- en terugnavigeren opnieuw
uit het bestaande invoerveld en van de server uitgelezen. Dit bewijst behoud
van de gewijzigde waarde binnen de tijdelijke iOS-sessie. Native toetsenbord-
en fysieke iPhone-bediening zijn hiermee nog niet bewezen.

## Canonieke iOS-regressie: Kassa en Bijna op

De geïsoleerde iPhone-simulatortest bevat nu ook synthetische Kassa- en Bijna-op-fixtures
uit de bestaande P0-testvoorzieningen. De test bedient de zichtbare mobiele
bonregel- en voorraadbediening en toetst daarna de werkelijke PostgreSQL-gegevens.
Kassa is beperkt tot precies twee testbonnen; een nieuwe bonregel is uitsluitend
synthetisch. Bijna op controleert de drempelovergang (1 naar 4) en historisch
herberekende mutatievolgorde. Externe winkelintegraties blijven ontoegankelijk.
Deze DOM-driver is géén native toetsenbordtest.

## Native toetsenbord- en sessiecontrole met XCUITest

De geïsoleerde macOS-CI kan na de WebView-test een aparte native XCUITest-bundel
genereren voor het al gebouwde Inhuis iOS-project. Deze gebruikt echte
tik- en typehandelingen via Apple's toegankelijkheidslaag: zoeken,
numerieke/decimale voorraad invoeren, zichtbaarheid ten opzichte van het
iOS-toetsenbord en terugkeer naar de bestaande sessie na onderbreken en hervatten.
De test mag niet worden verward met simulatorbewijs voordat de native XCTest
op de definitieve kandidaat aantoonbaar slaagt. De bundel krijgt geen signing,
retailerrechten of toegang tot een andere backend dan de bestaande tijdelijke CI.

## Native Voorraad — gevulde serverpaginering en zoeken

Een apart, uitsluitend op tijdelijke macOS-CI toegelaten fixture maakt twaalf
reguliere synthetische voorraadartikelen naast het bestaande canonieke dagartikel.
De iPhone-simulator bedient vervolgens de echte paginering 1/2 → 2/2 → 1/2,
zoekt naar een artikel op pagina 2 via de serverzoekfunctie en opent het dagartikel.
Het opzetten van de fixture is fail-closed bij elke andere database/CI-omgeving.
De werking geldt pas als bewezen wanneer de bijbehorende native fullstack-job groen is.

## Veilige simulatie van een tijdelijke netwerkonderbreking

De tijdelijke CI-HTTPS-proxy kan voor dezelfde geïsoleerde, ingelogde
iOS-simulator kort een 503-afwezigheid van de backend simuleren. De test gaat
daarna **via de mobiele navigatie** naar Voorraad en controleert een
begrijpelijke foutmelding. Nadat de proxy hersteld is, wordt dezelfde
sessie opnieuw gecontroleerd en moet Voorraad op de echte PostgreSQL-data
herladen. De toggler is uitsluitend toegankelijk via de lokale testorigin en
de CI-code; hij wijzigt geen server, databank, ATS of TLS-configuratie.

## Lokale foutpagina bij niet bereikbare externe testserver

Capacitor `server.errorPath=offline.html` laat indien een remote HTTPS-navigatie
mislukt een lokaal gebundelde Nederlandse foutpagina zien met de optie
**Opnieuw proberen** naar uitsluitend het expliciet geconfigureerde HTTPS-origin.
De foutpagina bevat geen login, gekoppelde retailer, API-sleutel of externe
scripts. WebKit toont deze foutpagina bij sommige DNS-/TLS-fouten mogelijk
niet of pas na een systeemtimeout; dit **is nog geen bewezen fysieke offline-
ervaring** en vereist aparte acceptatie op een echte iPhone.

## TestFlight-voorbereiding: gedeelde frontend in de fysieke bouwjob

De bestaande `device-compile`-job bouwt nu eerst `frontend/dist` uit dezelfde
canonieke frontendbron als desktop en Android, en verpakt alle bestanden in
de gegenereerde Capacitor-iOS-app. De job vergelijkt de bestanden in de
uiteindelijke `.app/public` byte voor byte met de frontendbuild en controleert
de canonieke applicatieversie uit `VERSION.txt`, de distributie-identiteit,
het Inhuis-icoon en de afwezigheid van de proefpagina en testserver-URL.

Dit is uitsluitend ongetekend archiefbewijs, niet een installeerbare of
functioneel verbonden app. De bestaande offline- en functionele
simulatorroutes blijven ongewijzigd. De configuratie wordt alleen in de
wegwerp-checkout van de fysieke compilejob gewijzigd; er is geen nieuwe
backend, bedrijfslogica, browserfallback of productieconfiguratie.

Vóór TestFlight zijn nog nodig:
- één centrale, veilige native API-/sessieroute voor de gebundelde frontend,
  inclusief aantoonbare authenticatie, huishoudenscheiding en netwerkherstel
  op een fysieke iPhone (de bestaande adapter wordt hieronder beschreven);
- een bevestigde permanente Apple-appidentiteit, Apple-team, provisioning en
  passende beveiligde signing-voorziening;
- een geverifieerd HTTPS-testdoel en veilige Universal Links/invitation
  recovery en retailerterugkeer volgens de gedeelde functionele processen;
- ondertekende fysieke installatie en end-to-end bewijs met een geïsoleerd
  testhuishouden; TestFlight-upload alleen met afzonderlijke PO-GO.

De huidige versie van de reguliere applicatie blijft ongewijzigd: deze
increment verandert alleen CI-compilebewijs en geen geleverd runtimegedrag.


## Native API- en sessieadapter voor de gebundelde iOS-app

De lokaal gebundelde iOS-frontend (`capacitor://localhost`) gebruikt dezelfde
API-aanroepen, autorisatie, gegevensverwerking en UI als desktop en Android.
Bij de bestaande frontend-bootstrap wordt uitsluitend voor dit origin en
platform een technische fetch-adapter geïnstalleerd. De native Capacitor-plugin
gebruikt één door de build vastgelegd HTTPS-backendorigin, geen door JavaScript
gekozen server, geen HTTP of doorgestuurde redirects. Sessiecookies blijven in
de eigen ephemeral URLSession; de server blijft verantwoordelijk voor
authenticatie en huishoudenscheiding. De bridge retourneert geen cookie- of
autorisatieheaders. Er is geen tweede functioneel inlogproces of browserfallback.
De adapter begrenst verzoek- en antwoordbody's tot 32 MiB en ondersteunt
annulering; annulering garandeert geen rollback van een servermutatie.

Impact: desktop, Android, externe winkelvensters en de bestaande HTTPS
simulator gebruiken hun bestaande fetch-transport. De fysieke compilejob
blijft zonder expliciet testorigin fail-closed. Het bestaande geïsoleerde
accountscenario controleert aanvullend de werkelijke native URLSession
(login, geldige sessie, gescheiden browsercookie-opslag en logout).
Geen nieuwe zware workflow; gebruik de bestaande CI-router en bewijsregels.

Nog te valideren: native compilatie en simulatorbewijs, daadwerkelijke
gebundelde UI op een fysieke iPhone, veilige persistente login na
procesbeëindiging (de ephemeral sessie overleeft die niet), eventuele
assetverzoeken buiten fetch, herstel na netwerkverlies, een geverifieerd
HTTPS-testdoel, permanente appidentiteit en signing. Geen productie- of
TestFlight-upload zonder afzonderlijk PO-akkoord.


## TestFlight-voorbereiding: ongetekend Xcode-distributiearchief

De bestaande fysieke `device-compile`-job gebruikt nu het Xcode-commando
`archive` in plaats van alleen `build`. De job levert
`Inhuis-unsigned-iphone-archive.zip` met SHA-256-checksum en een
statusverklaring op, binnen de bestaande kandidaatgebonden artifactnaam.
De archive- en app-plist worden gecontroleerd op dezelfde bundelidentiteit;
de app op canonieke versie, buildnummer, gedeelde frontend, lokale
Capacitor-configuratie en afwezigheid van provisioning/backendconfiguratie.
Dit is **geen** ondertekend IPA-bestand of installeerbare TestFlight-build.

De voorgestelde permanente distributie-identiteit is `nl.inhuis.app`,
centraal vastgelegd in `distribution-profile.mjs`. Het Apple-team moet
beschikbaarheid en registratie bevestigen voordat deze voor signing wordt
gebruikt. De simulator behoudt `nl.inhuis.iosprobe`. Beide gebruiken
de bestaande Capacitor-generatie en dezelfde native API-adapter; er wordt
geen apart Xcode-project of functioneel proces geïntroduceerd.

De distributieconfiguratie staat alleen de lokale appbundel toe, zonder
remote server.url, cleartext, afwijkende lokale origin of globale HTTP-/
cookiebrug. Een ontbrekend backenddoel blijft fail-closed. Toekomstige
testbuilds moeten de bestaande expliciete testomgevingvariabelen gebruiken
met één DNS-host op standaard HTTPS; geen IP-adres of gereserveerde lokale
suffix. De syntaxcontrole bewijst geen domeineigendom, DNS-resolutie,
TLS-vertrouwen, isolatie van de testserver of bereikbaarheid. Deze moeten
afzonderlijk aantoonbaar worden vastgesteld; geen domein is hier gekozen.

Impact en borging: alleen gegenereerde fysieke verpakking en de configuratie-
controle van de bestaande adapter veranderen. Geen wijzigingen in het
gedeelde runtimeproces, Android, desktop, database, autorisatie, reguliere
versie of backend. Gerichte Node-contracttests controleren de identiteiten,
origin-beperkingen en de archiefroute. De bestaande native CI-job en
artifactnaam worden hergebruikt; geen extra dure workflow, platformuitzondering
of verruiming van testbewijs. De bestaande CI-router en regels voor geldig
testbewijs blijven leidend. Het nieuwe fysieke archief moet nog op macOS
worden gevalideerd; wijzigingen in gedeelde native voorbereidingscode kunnen
ook bestaand simulatorbewijs raken.

Vervolg: bevestigde Apple-teamregistratie, aantoonbaar geïsoleerde en
bereikbare HTTPS-testserver, veilige signing/provisioning en gecontroleerde
TestFlight-export/upload, uitsluitend met passende afzonderlijke PO-GO.
De huidige ephemeral sessie overleeft geen procesbeëindiging; fysieke
acceptatie van login, netwerkherstel, links en winkelterugkeer blijft
open. Zie [fysieke iPhone-proef](PHYSICAL-IPHONE-PO-TEST.md).


## TestFlight-reviewdoel

Een geconfigureerde fysieke distributiebuild (niet de offline compile of
de disposable iOS-simulator) moet in de bestaande native projectgeneratie
het expliciete reviewdoel kwalificeren voordat het origin in Info.plist
wordt geschreven. Gebruik in de afzonderlijk toegestane, beveiligde
buildomgeving de bestaande variabelen `INHUIS_IOS_ENV=test`,
`INHUIS_IOS_API_ORIGIN` en `INHUIS_IOS_API_HOST`, aangevuld met
`INHUIS_IOS_REVIEW_DATABASE`: de vooraf onafhankelijk toegewezen
PostgreSQL-databasenaam `inhuis_testflight_<12–40 kleine letters/cijfers>`.
Geen standaardnaam, CI-database of echte productiegegevens.

De controle gebruikt DNS en alleen de bestaande ongewijzigde read-only
`GET /api/health` en `GET /api/version` van dezelfde centrale backend.
Alle DNS-adressen moeten publiek zijn (maximaal acht). Iedere HTTPS-request
wordt aan het gecontroleerde adres gebonden, met de oorspronkelijke
hostnaam voor SNI/certificaatvalidatie, TLS 1.2 of hoger, geen redirects,
geen credentials, begrensde JSON en een deadline. Health moet PostgreSQL
en de aangewezen database rapporteren; de backendversie moet exact gelijk
zijn aan de canonieke kandidaatversie in VERSION.txt. Geen verbinding met
een willekeurige alternatieve host na een fout. De ongetekende reguliere
CI blijft bewust zonder backend; de nieuwe goedkope contracttests gebruiken
alleen fixtures, geen publieke verbinding.

**Veiligheidsgrens:** dit verifieert de gerapporteerde serverconfiguratie en
HTTPS-bereikbaarheid vanaf de buildrunner, niet de inhoud of fysieke
isolatie van de database, de echtheid van een reviewaccount of de
bereikbaarheid vanaf Apple's netwerk of een iPhone. Voor het daadwerkelijk
openen van een reviewomgeving moet de beheerder vooraf, onafhankelijk van
deze controle, de eigen PostgreSQL-instance/volume en rollen, lege
synthetische data, willekeurige unieke beheerderscredentials (geen
standaard testwachtwoord), veilige servercookies, afwezige live
winkel-/mailcredentials en passende netwerk-/toegangsbeperkingen
aantonen. De lokale Compose- en CI-testdefaults zijn geen publiek
hostingprofiel. Geen browserfallback, uitgeschakelde TLS of
productiedata. Geen provisionering, signing, upload of publicatie zonder
afzonderlijke PO-GO.

Het opt-in infrastructuurprofiel voor de afzonderlijke testbackend staat in
[TESTFLIGHT-REVIEW-ENVIRONMENT.md](../../docs/deployment/TESTFLIGHT-REVIEW-ENVIRONMENT.md).
De read-only configuratiecontrole vervangt niet de werkelijke reviewdoelkwalificatie.

De operationele [read-only review-runtimecontrole](../../docs/deployment/TESTFLIGHT-REVIEW-ENVIRONMENT.md)
controleert vóór de publieke HTTPS-kwalificatie de daadwerkelijk draaiende
Docker-attachment en gerapporteerde versie-/database-identiteit op de
afzonderlijk goedgekeurde host. Een groen configuratie- of runtimecontract is
geen toestemming om te signen, te uploaden of een host in gebruik te nemen.
