# Inhuis op een fysieke iPhone – veilige proef

**Status:** technische installatievoorbereiding. Geen ondertekende iPhone-app of
TestFlight-versie beschikbaar totdat de afzonderlijke Apple-/PO-voorwaarden zijn voldaan.
Dit document is voor de Product Owner en de ontwikkelaar.

## Wat de bestaande bestanden wel en niet zijn

| Bestand of actie | Wat je ermee kunt |
| --- | --- |
| Simulatorbuild en simulator-screenshots | Alleen iOS-simulator op een Mac; niet te installeren op een eigen iPhone |
| Ongetekend Xcode-archief (`.xcarchive`, zip met SHA-256) | Verpakking voor latere distributie; niet installeerbaar |
| Met een Apple-team ondertekende iOS-app | Pas na passende provisioning op een toegestaan toestel te installeren |
| TestFlight-testversie | Door Apple ondersteunde testdistributie na autorisatie en upload |
| App Store-publicatie | Afzonderlijke productieactie; **niet** onderdeel van deze PR |

De testapp heet gebruikerszichtbaar **Inhuis**, met het bestaande Inhuis-icoon.
De voorgestelde distributie-identiteit is `nl.inhuis.app`; beschikbaarheid en
registratie bij het Apple-team zijn nog niet bevestigd. De simulator behoudt
`nl.inhuis.iosprobe` en zijn eigen versiereeks
(`packaging/ios-inhuis-probe/package.json`). Het ongetekende fysieke archief
verpakt de gedeelde frontend en gebruikt de reguliere Inhuis-versie uit
`VERSION.txt` en het CI-buildnummer. Dit is geen functioneel verbonden of
installeerbare app.

## Wat de ontwikkelaar vóór een fysieke proef moet afronden

1. Op de definitieve kandidaat zijn de mobiele functionele tests, de iOS-builds,
   de native toetsenbordtests en de vereiste repositorychecks geslaagd.
2. Er staat een **afzonderlijke** testserver met lege, eigen PostgreSQL-database
   klaar. Een HTTPS-servernaam, DNS en geldig vertrouwd certificaat moeten met
   die testserver overeenkomen. TLS/ATS mogen niet uitgeschakeld worden.
   De distributieconfiguratie accepteert alleen een expliciet testorigin
   met DNS-host en standaard HTTPS. De build kwalificeert daarna het aangewezen openbare HTTPS-doel via de
   bestaande read-only serverroutes. Dit is geen zelfstandig bewijs van
   domeineigendom, werkelijk geïsoleerde gegevens of Apple-associatie.
3. De iOS-app wordt uitsluitend voor de **expliciete testomgeving** geconfigureerd;
   het serveradres wordt vooraf gecontroleerd en in de testbuild vastgelegd.
   De technische configuratie en voorwaarden staan in het [reviewdoelcontract](README.md#testflight-reviewdoel).
   Er wordt geen productiedatabase of winkelaccount gebruikt.
4. Voor fysieke installatie zijn een beschikbaar Apple Developer-team, een
   geregistreerde appidentiteit, signing/provisioning en een ondersteunde iPhone
   nodig. De ontwikkelaar beheert die technische stappen; de PO hoeft niet met
   Xcode of bestanden op Windows te werken.
5. Voor signing, daadwerkelijke TestFlight-upload, uitnodigingen, App Store-
   publicatie en andere externe acties geldt de benodigde **afzonderlijke PO-GO**.
   Een GitHub-merge is hiervoor nooit automatisch toestemming.

De bestaande GitHub Actions-job maakt en controleert het ongetekende
Xcode-archief, de identiteit, versie en gedeelde frontendbestanden in de
gegenereerde app. Hij levert een zip met SHA-256-checksum, zonder backend,
provisioning, ondertekening of upload. Het archiefbewijs bewijst geen
API-/sessieverbinding. De bestaande native API-adapter blijft de enige route
voor de gebundelde frontend; persistente sessies na procesbeëindiging en
verbinding met de geïsoleerde server moeten nog op een echte iPhone worden
bewezen. PR #755 heeft het ongetekende archief, de cameratekst en de SDK-manifesten
met groen kandidaatbewijs gevalideerd. Voor een volgende kandidaat gelden
de normale repositorygates.

## Functionele test door de Product Owner zodra TestFlight is toegestaan

- Open de officiële TestFlight-uitnodiging, installeer **Inhuis** en open de app.
- Registreer een **synthetisch testhuishouden**. Sla de winkelkoppelingen over.
  Gebruik geen eigen AH-, Jumbo- of Lidl-account.
- Controleer Dashboard, Voorraad en Bijna op; zoek naar een testartikel,
  verhoog/verlaag de voorraad en heropen het artikel om het aantal te controleren.
- Voeg op Winkelen een testartikel toe, wijzig het aantal, plaats het in de
  winkelwagen, zet het terug en verwijder of rond de lijst af.
- Open Instellingen, wijzig een testinstelling, sla op en controleer na opnieuw
  openen of de waarde is behouden.
- Test Meer, terugnavigatie, de onderste navigatie, scrollen, overlays en
  bereikbaarheid rond de iPhone-statusbalk en de onderrand.
- Test het **echte toetsenbord** met zoeken en decimale hoeveelheden. Sluit het
  toetsenbord, ga kort naar het beginscherm en open Inhuis opnieuw; controleer
  of de ingelogde sessie nog werkt.
- Controleer bij een tijdelijke **netwerkonderbreking** dat er geen misleidende
  succesmelding verschijnt, dat het foutbericht begrijpelijk is en dat de app
  na herstel weer met de testserver werkt.
- Gebruik voor Kassa en Uitpakken uitsluitend door de ontwikkelaar aangeleverde
  **synthetische bonnen**; controleer of de goedgekeurde regels aantoonbaar
  correct in Voorraad of Bijna op terechtkomen.

**Meld bij een probleem:** het betrokken scherm, de getoonde foutmelding en
eventueel een screenshot (zonder wachtwoorden of persoonsgegevens).

## Expliciet buiten deze PR

Native AH-, Jumbo- en Lidl-winkelkoppelingen; het ophalen van live kassabonnen;
gebruik van echte winkelaccounts; productie-omschakeling; Apple-signing,
TestFlight-distributie of App Store-publicatie zonder aparte toestemming.

**Acceptatie:** een groene simulator-/compilejob bewijst geen installatie op
een fysieke iPhone. Dit blijft een open extern bewijs tot de echte proef slaagt.
