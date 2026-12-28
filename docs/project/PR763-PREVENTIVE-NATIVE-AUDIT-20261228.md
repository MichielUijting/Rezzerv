# PR763 — preventieve Native iPhone ketenaudit (28 december 2026)

**Scope:** alleen een tijdelijke diagnoseoverlay, nooit mergen. Officiële PR
763 blijft Draft op b5dd432a9da6d6d0ed40e41168571c37fd4a90b2; base/main
14567645b12e7ddb01332113668e49d3309bf21e; 1.12.572; TEST_LEVEL_PROVISIONAL: L.
Geen kandidaat-/markerwijziging, geen F7, Ready, release of productie. De
voorbereide PO-regelteksten zijn op deze branch een concept voor de uiteindelijke
echte PR; ze zijn nog niet actief op main.

## Bronnen en feiten

- Officieel rood: iOS run 52326393482, Native job 161839151034: echte XCTest
  strandde bij artikeldetail; eerdere vijf groepen hebben groen Draft-bewijs.
- Diagnostische backend-run 52339819611, artefact 18069801119: geen simulator,
  één host/activiteitssample, load1 13,78 bij vier logische CPU's; TCP 13–19 ms;
  geen aangetoonde fout tijdens die korte meting.
- Diagnostische run 52345195984 strandde in bestaande broncontracttest door
  eigen overlay in een beschermd shellblok; hersteld zonder dat blok te wijzigen.
- Diagnostische run 52348438916, job 161909775327, artefact 18073253587:
  backend health, fixture, HTML en driver bereikt; driver stopte na HTTP 200
  met generiek initialization/Error/line 0, vóór stage-trace en Xcode. Geen
  bewijs over gedrag tijdens XCTest. De eerdere artikelverbindingsfout is
  dus niet gereproduceerd of verklaard.
- Originele numerieke artefacten tonen in de laatste run 41 hostsamples,
  102 PostgreSQL-activiteitsmetingen, 44 direct-connect probes, 145 checkouts
  plus 145 checkins. Vier logische CPU's; load1 min 126,66, mediaan 196,46,
  max 371,91; pageouts +15.610. TCP connect mediaan 56 ms, max 5.412 ms;
  socket mediaan 29 ms, max 5.800 ms. Activiteitsquery max 2.490 ms.
  Max vijf DB-clients (serverlimiet 100), maximaal drie app-poolcheckouts,
  nul lock waits, nul engine-/directprobe-errors. Aanzienlijke hostdruk en
  variabele latency zijn **aangetoond**; causaliteit voor de specifieke JS-
  initialisatiefout en de historische API-fout is nog **niet** aangetoond.

## Failure-mode audit en preventieve beheersing

| Grens | Feit / voorzienbare fout | Preventie, bestaande contracten, resterend bewijs |
| --- | --- | --- |
| PR/branch/base/head | Parallelle PR's, stale marker of verkeerd bronbewijs | Exact open Draft/main-controle vóór overlay en vóór Mac; volledige kandidaatdelta, pin parent-chain, geen wijziging van officiële PR of proof. Stop bij afwijking. |
| Planning en hergebruik | Herstart groene groepen, verkeerde architectuur/toolchain | Eén Native-slot; originele vier artefacten exact run/head/naam/digest; aparte diagnoseresultaten, geen officiële proof. Bestaande zes groepen, onafhankelijke aggregate en finale gate intact. |
| Broncontracten | Overlay brak beschermd Xcode-blok; een lokale subset miste dit | Complete bron-/contractset, architectuurvalidator, exact-candidate proof-contracts, syntax en nieuwe uitvoerbare negatieve tests vóór Mac. Beschermde Swift package-/XCTest-sectie byte-identiek. |
| Runnercapaciteit | Extreme hostdruk en trage lokale connecties aangetoond | Conservatieve tijdelijke admission: drie samples, load1/CPU >= 8 of scheduler-overrun > 2s of ontbrekende/ongeldige sample blokkeert; entry, vóór driver en vóór Xcode. Dit detecteert grove ongeschiktheid, geen algemene SLA of bewezen causaliteit. Geen automatische runnerretry/poolwisseling. |
| Platform/dependencies | SDK-, Xcode-, node-, npm-, PG-, app- of wheel-afwijking | Bestaande toolchain-, artifact-, architecture-, schema- en identitycontroles behouden. Vóór simulator en driver blokkerend. Resterend: echte Intel-omgeving bij volgende expliciete diagnose. |
| DB/startup | Verkeerde rollen/schema, geheugen/lock/pool/transportproblemen | Schone disposable Postgres, health, rollen, fixture; onafhankelijke socket/TCP/activity/engine/hostmeting blijft. Geen wijziging in pool, timeout, auth of DB. Laatste run toont geen DB-pooluitputting, maar geen compile-coverage. |
| Fixture en driverbootstrap | HTTP 200 betekent geen geldige JSON, groep, storage, viewport of stage; oude diagnose operation initialization | Originele werkelijke driver voert aparte allowlisted grenzen uit: origin, response, JSON, schema, stage-storage, trace en viewport. Fail-closed Native-fixture/stage en eindige geometrie; geen ruwe fouten, payloads, IDs of credentials. Deterministische Node-VM tests executeren dezelfde driver met positieve en negatieve inputs; geen browser-/appbewijs. |
| Simulator/HTTPS | Cold boot, trust en laden kunnen falen onder druk | Bestaande echte simulator/CA, gezondheids- en denychecks behouden; admission vóór duur werk. Native simulatorstart en real WKWebViewgedrag niet te bewijzen op Linux. |
| Swift/XCTest | Package resolution, build, UI-asserties, article-detail verbinding | Exact originele shellblok, Swift-test, deadlines en functionele asserts behouden; bestaande HTTP618 package retry ongewijzigd. Onafhankelijke monitoring gebruikt bestaande outputbestanden. Native fase nog niet gereproduceerd. |
| Foutcategorie/cleanup | Generieke initialization, faillogs ontbraken in eerdere upload; overbelaste observatie | Bounded fixed diagnostic categories, sanitized native-driver-error.json en admission evidence; stop vóór functionele uitvoering op capaciteit; cleanup/exitstatus behouden. Observatie zonder bereik van XCTest blijft rode/onvolledige diagnose. |
| Finale bewijs/GO | Diagnostisch groen verwarren met formeel groen | Source-only push, geen automatische Mac-job. Eén expliciete isolated diagnostic pas na bronbewijs en herbeoordeling. Geen groene groepsretry zolang bestaande exacte proof-gates die bewijzen geldig achten. Geen F7, Ready, merge, release. |

## Strategie

De eerste nieuwe push voert uitsluitend goedkope controles uit. De Mac-job is
niet door een push te starten; een toekomstige expliciete diagnose moet dezelfde
kandidaat, branch en volledige broncontrole respecteren en capaciteit aantonen.
De tijdelijke overlay maakt geen claim over echte WKWebView, XCTest, simulator-
of verbindingsgedrag. Een gemeten gezonde runner neemt de historische
artikeldetailfout niet weg; bij resterend rood is de nieuwe exacte foutcategorie
en de continue meting leidend. Geen nieuwe officiële kandidaat zolang de
relevante reparatie niet objectief is onderbouwd. Breng alleen aantoonbaar
noodzakelijke, scopegebonden structurele verbeteringen en PO-regels later naar
de echte PR volgens de bestaande gates; geen diagnosebranch merge.

De twee conceptuele governance-aanvullingen zijn voor integratie in de echte
PR, niet een wijziging van de autoriteit op main. De gekozen capaciteitsgrenzen
zijn bewust voorlopig: de extreme gemeten overload wordt geweigerd, niet elke
lichte druk. De goedkope harness bewijst voorspelbare invoer- en foutpaden,
niet de specifieke historische JS-fout. Andere externe runnerstoringen en
WKWebView/Xcode gedrag blijven mogelijk.

## Correctie: meetbare gereedheid in plaats van load-drempel

De eerdere tijdelijke load/CPU-grens en de bron-only startstrategie hierboven
zijn historisch, niet de nieuwe uitvoeringsbeslissing. De PO gaf expliciet GO
voor één gerichte diagnose na toetsing van een verbeterde gereedheidscontrole.

- Run 52356161100 attempt 1 (job 161936357768): load1 101,05/93,04/85,91,
  scheduler-overrun 0,001/0/0,001 s, vier CPU's. Attempt 2 (job 161944480873):
  load1 84,32/77,64/71,51, overrun 0,001/0,059/0,045 s. Beide stopten uitsluitend
  op de loadgrens vóór artifactinstallatie/runtime. De ontbrekende
  disk-, netwerk-, DB- en simulatormetingen maken een historisch totaaloordeel
  onmogelijk. Load blijft geregistreerde context, geen afwijscriterium.
- Drie onafhankelijke metingen bij runner-entry (vóór zware voorbereiding),
  vóór driver en vóór Xcode op dezelfde runner. Elke meting: werkelijke
  scheduler-overrun en kleine CPU-taak, 1 MiB eigen scratch write/fsync/readback,
  lokale TCP roundtrip op eigen tijdelijke poort. De twee runtimegrenzen
  meten daarnaast de reeds aanwezige disposable PostgreSQL via TCP en Unix-
  socket met SELECT 1, backend HTTP health, proxy HTTPS health met de bestaande
  geverifieerde CA, en een read-only simctl-getenv op de geselecteerde device.
  Geen extra fixture-, app- of productieactie; geen gewijzigde bestaande
  test-, HTTP-proxy- of PostgreSQL-applicatietimeouts; bestaande native monitor
  blijft continu meten. Falen, ontbrekende/ongeldige meting en subprocessdeadline
  blokkeren; geen retry. Alleen vaste numerieke waarden en foutcategorieën.
- Voorlopige zachte/harde grenzen (seconden, zelfde metric): scheduler 2/10,
  CPU 1/5, scratch 2/10, loopback 1/5, PG TCP/socket 2/10 elk, HTTP/HTTPS
  2/5 elk, simulator 3/8. Twee van drie boven zachte grens óf één op/boven
  harde grens is ongeschikt, één matige uitschieter is zichtbaar maar niet
  doorslaggevend. Geen SLA; schijfmeting is geen cold-read benchmark,
  simctl is geen WKWebView/XCTest-prestatiebewijs.
- Retrospectief op de **werkelijke elapsed_ms** (connect + query + close)
  van 18069801119 en 18073253587: backend-only TCP 14–19 ms, socket 5–9 ms,
  0/5 boven 2 s per transport. Bij de zware run: TCP mediaan 58 ms/max 5521,
  socket mediaan 31 ms/max 5971; 3/22 boven 2 s per transport. In exact de
  drie opeenvolgende probes TCP 2998/272/3846 ms en socket 3257/24/3382 ms
  blokkeert de nieuwe aanhoudende-latencyregel terecht op de gemeten vertraging.
  Het grootste solitaire gemeten resultaat 5971 ms is geen hard-limit. De
  overige gemeten prestaties uit die oude runs zijn niet volledig beschikbaar;
  de nieuwe grenswaarden daarvoor zijn voorlopig gekozen en getest op
  expliciete grensgevallen, niet empirisch gekalibreerd op echte macOS-runs.
- Eerdere mislukking door de loadgrens is met een synthetische volledige
  adequate meetset uitvoerbaar gereproduceerd: historische load/overrun
  combineren met **hypothetische** adequate overige metrics geeft nu
  terecht geen load-only afwijzing. Ontbrekende echte metrics blokkeren.
  Goedkope tests oefenen de echte lokale CPU-, fsync-, loopbackoperaties
  uit en de fail-closed health-, PostgreSQL-, simulator- en foutpaden.
- De eenmalige push op deze diagnosebranch mag pas na de volledige goedkope
  GitHub-sourcejob een Intel-job starten. Parent-chain, exacte PR/head/base,
  originele artifacts en broncontracten worden opnieuw geverifieerd. Geen
  herhaling van de vijf andere groepen, app-build of zware groene proofs.
  Niet integreren of mergen; run is uitsluitend diagnostisch. Bij een
  gemeten blokkade/nieuwe fout stoppen en objectief rapporteren, niet opnieuw
  proberen of automatisch wisselen van runnerpool.

De gemeten vertragingen zijn een concrete infrastructuurbevinding maar geen
bewezen oorzaak van de historische Native-fout. De echte simulator/API/
WKWebView/XCTest-omgeving kan nog falen. Alleen een daadwerkelijke run op
de gekozen runner kan de huidige operationele gereedheid aantonen.
