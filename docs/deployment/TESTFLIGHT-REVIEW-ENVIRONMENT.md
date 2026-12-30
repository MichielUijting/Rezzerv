# Geïsoleerde Inhuis TestFlight-reviewomgeving

**Status:** opt-in infrastructuurcontract, geen actieve of publiek bereikbare
omgeving. Geen productie-omschakeling, DNS-wijziging, Apple-signing of upload.
Dit profiel is géén alternatief voor de normale PO-opstartroute `start.bat`.

## Oorzaak en beveiligingsgrens

De normale Compose-bestanden zijn geschikt voor lokale ontwikkeling, niet
om rechtstreeks aan Apple-reviewers of andere externe testers bloot te
stellen: zij publiceren backendpoorten en kennen lokale standaardcredentials,
onbeveiligde ontwikkelcookies en instelbare externe integratiecredentials.
Een geldige DNS-naam of een database met een testnaam (PR #756) bewijst nog
geen geïsoleerde gebruikersdata.

Gebruik daarom **dezelfde** `docker-compose.yml` en
`docker-compose.postgresql.yml` en één expliciete technische overlay
`docker-compose.testflight-review.yml`. Er ontstaan geen andere API's,
bedrijfsregels, frontend, datamodel, migraties of accountprocessen.

- Per vooraf toegewezen willekeurige review-ID een gelijknamig Compose-project
  en PostgreSQL-database `inhuis_testflight_<12–40 kleine letters/cijfers>`.
  De database-, bon-, model- en secretvolumes worden projectgebonden; geen
  externe volumes of datamappen van bestaande omgevingen.
- Dezelfde PostgreSQL 17-image, bestaande init-rollen, gescheiden bootstrap-,
  migratie- en runtimecredentials en dezelfde schema-migratie. Alleen het
  projectinterne backendadres `postgres:5432` is toegelaten.
- Backend en PostgreSQL hebben geen gepubliceerde hostpoorten; zij zitten
  uitsluitend op een intern netwerk. De bestaande frontend/Nginx-proxy heeft
  één loopbackpoort en een apart edge-netwerk; een later geautoriseerde
  host-side HTTPS-listener is nodig voor echte toegang. Geen directe HTTP-
  blootstelling aan testers of nieuwe fallbackroute.
- Secure/HttpOnly-sessiecookies via de bestaande servervoorziening, SameSite
  lax; eigen willekeurig beheerderswachtwoord voor de bestaande testbootstrap.
  Reviewlinks verwijzen naar precies het aangewezen revieworigin.
- Mail uit, geen live retailer-/GS1-/scanner-/Resend-credentials. De backend
  heeft geen beoogde internetegress; uitsluitend de canonieke lokale
  database/frontendverbinding. Geen echte winkelaccounts of gebruikersdata.

De database-entrypoints controleren vóór engine-creatie de opt-in reviewmodus
en het reële configuratiecontract. Dezelfde pure autoriteit controleert ook
de backend in het gerenderde Compose-model. Normale runtime zonder review-
marker blijft ongewijzigd. De read-only tool weigert een onjuiste projectnaam,
gedeelde volumes, open poorten, verkeerde database, ontbrekende/gelijke
credentials, onveilig revieworigin en afwijkende versies/commit.

## Veilige technische voorbereiding (read-only)

Gebruik Compose met ondersteuning voor de expliciete YAML-tags `!reset`
en `!override`. Deze verwijderen oude poortlijsten in plaats van ze op te
tellen; de bestaande gewone Compose-bestanden blijven ongewijzigd.

De beheerder genereert buiten de Git-werkmap een privébestand met precies
de volgende sleutelwaarden. Geen echte waarden in Git, CI-logs of chat:

```text
INHUIS_REVIEW_ID=<vooraf toegewezen willekeurige 12-40 kleine letters/cijfers>
INHUIS_REVIEW_ORIGIN=<exact goedgekeurd https://review-host-zonder-pad>
INHUIS_REVIEW_FRONTEND_PORT=<vrije loopbackpoort 1024-65535>
INHUIS_REVIEW_VERSION=<canonieke VERSION.txt>
INHUIS_REVIEW_COMMIT=<exacte volledige gecontroleerde Git SHA>
INHUIS_REVIEW_BOOTSTRAP_PASSWORD=<64 willekeurige hextekens>
INHUIS_REVIEW_MIGRATION_PASSWORD=<andere 64 willekeurige hextekens>
INHUIS_REVIEW_RUNTIME_PASSWORD=<andere 64 willekeurige hextekens>
INHUIS_REVIEW_ADMIN_PASSWORD=<andere 64 willekeurige hextekens>
```

Genereer vier onafhankelijke cryptografisch willekeurige waarden (bijvoorbeeld
met een veilige secretsmanager of `secrets.token_hex(32)`). Het toolcontract
controleert formaat, niet de feitelijke herkomst of entropie. Gebruik een
beperkte bestands-ACL (op POSIX 0600) en geen credentials in commandoregels.

Op een schoon checkout van de bedoelde commit:

```sh
python scripts/ci/validate_testflight_review_config.py --env-file /apart/privé/review.env
```

Dit commando rendert uitsluitend `docker compose config --format json`
met de drie genoemde bestanden, een veilige tijdelijke snapshot buiten de
repo, expliciete projectnaam en profiel, en een opgeschoonde procesomgeving.
Het toont het gerenderde model niet omdat daarin secrets zitten. Geen build,
pull, up, exec, volume- of databaseactie. De CI voert dezelfde controle uit
met nieuwe tijdelijke synthetische inputs, voor de bestaande releasebuild.

## Read-only controle van de daadwerkelijk draaiende reviewomgeving

Nadat een afzonderlijk goedgekeurde dedicated Linux-host/VM met synthetische
data en de canonieke stack veilig is ingericht, controleert deze technische
tool het **reeds draaiende** reviewproject zonder enige start, stop, wijziging,
Docker-exec of database-/accountactie:

```sh
python scripts/ci/validate_testflight_review_runtime.py --env-file /apart/privé/review.env --context <expliciete-lokale-context>
```

De beheerder kiest expliciet een lokale Unix-socket Docker-context; remote
contexten worden geweigerd. Configuratie en exacte checkout worden eerst door
de bestaande validator afgewezen of toegelaten. Daarna:

- Alle drie projectcontainers moeten draaien; PostgreSQL moet healthy zijn.
  Project-/servicelabels, effectieve loopbackpoort en netwerk-ID's worden
  gecontroleerd. De private bridge mag uitsluitend deze drie containers
  bevatten, de edge-bridge uitsluitend de frontend.
- De werkelijke volumes en read-only bind mounts moeten exact overeenkomen
  met het bestaande contract; alle reviewvolumes zijn lokaal, afzonderlijk
  en mogen niet door andere (ook gestopte) containers worden gebruikt.
  Alleen mountmetadata (geen omgevingsvariabelen) van andere containers
  wordt gelezen om ook directe overlappende binds te detecteren.
- De image-ID's, op het reviewprofiel gebouwde versie-/revision-labels, het
  entrypoint en de effectieve containeromgeving worden gecontroleerd. De
  normale Dockerfiles blijven ongewijzigd. Gevoelige metadata blijft in
  geheugen; de tool toont nooit inspect-output of credentials.
- Alleen na geslaagde inspectie leest de tool via 127.0.0.1 de bestaande
  `/api/health`, `/api/version` en `/version.json`; geen redirects of
  publieke netwerkverzoeken. Database, backendversie en frontendversie en
  -commit moeten exact overeenkomen. Daarna wordt de inspectie herhaald
  om een gewijzigde runtime tijdens de proef af te wijzen.

Dit is een momentopname van de daadwerkelijke Docker-attachment en de
gerapporteerde kandidaatidentiteit. **Het bewijst niet** dat de volumes nooit
productiedata hebben bevat, dat imagelabels cryptografische buildattestaties
zijn, of dat er geen host-side proxy, firewallwijziging of beheerder buiten
Docker aanwezig is. Het is geen provisioning-, egress-, privacy-, publieke
HTTPS- of fysieke iPhone-acceptatie. De CI test de inspectiecontracten met
synthetische metadata; de werkelijke reviewhost is nog niet ingericht.

## Nog verplicht vóór echte hosting of TestFlight

Configuratiebewijs is niet hetzelfde als runtime- of isolatiebewijs. Er is
nog geen echte server gekozen, geen database gemaakt en geen publiek domein
geconfigureerd. Vóór opening van de reviewomgeving:

1. Kies met afzonderlijke PO-toestemming een dedicated host/VM en review-
   identity; inspecteer het bestaande Docker-context, namen/labels en
   fysieke opslag read-only. Bij twijfel geen start of wijziging.
2. Verifieer aantoonbaar dat de reviewvolumes leeg of uitsluitend synthetisch
   zijn, niet afkomstig uit een bestaande data-backup. Reserveer de loopback-
   poort en zorg dat het private netwerk geen route naar productie heeft.
3. Behoud de canonieke OCR/modelwarmup. Door de afgesloten egress zijn
   onafhankelijk gecontroleerde modelbestanden in de eigen reviewvolumes
   nodig vóór de runtimeproef. Geen warmup uitschakelen om een fout te maskeren.
4. Maak met afzonderlijk akkoord een gecontroleerde start-/acceptatieroute
   die dezelfde gerenderde kandidaat en identity afdwingt; gebruik de read-only runtimecontrole hierboven en toets lokaal de
   werkelijke PostgreSQL, accounts, sessiecookies, synthetische bonnen,
   isolatie, afwezigheid van externe egress en geen externe writes. De tool
   hier geeft nadrukkelijk geen uitvoerbaar startup- of deploycommando.
5. Regel een publieke HTTPS-listener die uitsluitend deze loopbackingang
   bedient en forwarded headers veilig instelt. Valideer DNS/certificaat
   en de bestaande PR756-instelling `INHUIS_IOS_REVIEW_DATABASE` tegen de
   werkelijke reviewhost. Geen productiehost, werkelijke retaileraccounts
   of speciaal reviewer-bypassaccount.
6. Gebruik bestaande accountregistratie voor een synthetisch huishouden
   en reviewgebruiker; deel die credentials alleen vertrouwelijk met
   geautoriseerde testers/reviewers, niet het platformbeheeraccount.
7. Apple-team, signing, gecontroleerde TestFlight-upload en fysieke proef
   vereisen afzonderlijke PO-GO. App Store-publicatie is weer een afzonderlijke
   actie. De volledige reviewmatrix blijft leidend.

Dit profiel is niet bedoeld voor de reguliere productieomgeving en de
CI-configuratiecheck bewijst niet dat de echte host al veilig draait.
