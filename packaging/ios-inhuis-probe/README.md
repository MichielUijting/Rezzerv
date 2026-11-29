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
Een eerste gegenereerde npm-lock wordt als bewijs bewaard; vóór definitieve oplevering
moet deze worden beoordeeld en in de proef worden vastgelegd. Directe npm-versies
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
