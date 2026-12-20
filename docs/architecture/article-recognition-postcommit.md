# Inhuis: autonome bewezen artikelherkenning na bonopslag

**Aanvulling 9 december 2026:** [PR #745 besluiten](../project/PR745-KASSABON-ARTIKEL-VOORRAAD-PO-BESLUITEN.md) wijzigen uitsluitend de handmatige Frontteam-Matchen-autorisatie. De system-service actor, post-commit-boundary en overige veiligheidsgrenzen blijven intact.

Status: implementatiecontract voor PR #687, 15 november 2026.
TEST_LEVEL_PROVISIONAL: L (backend, autorisatie/audit en kassabonketen).

## Proces

1. Kassa/bonimport parseert en slaat de bron, bon en bonregels via het bestaande transactieschema op. De duplicate gate en huishoud-/voorraadverwerking blijven gezaghebbend.
2. **Pas nadat** de opslagtransactie is gecommit, zet de server een niet-blokkerend intern signaal. Het bevat **geen** bondata, account-ID, productkeuze of gebruikersrechten.
   Hetzelfde signaal wordt na een bevestigde barcode-/Catalogusmaterialisatie vanuit Artikelbeheer gegeven. Hierdoor worden andere artikelidentiteiten direct opnieuw bekeken zodra nieuw veilig bewijs beschikbaar is.
3. Een uitsluitend serverintern achtergrondproces voert maximaal acht batches na elkaar uit en hervat wanneer er nog **daadwerkelijk nieuwe bevestigde matches** zijn ontstaan. Het bewaakt onderhoudsstatus en pakt één globale PostgreSQL-advisory-lock voordat het de bestaande matchingservices aanroept.
4. De bestaande bewezen exact-bonnaam-/curated-identiteitservices valideren de huidige bron en de actuele Catalogusproducten opnieuw en gebruiken de bestaande transactionele writes, audit en conflictblokkades. Het workerpad gebruikt een gereserveerde **system_service**-actor, nooit een geleend Superuser- of huishoudaccount.
5. De onbemande curated matching beperkt zich tot **same_product**. Aanmaken van een nieuwe variant, bevestigen van een synoniemrelatie en ambiguïteit vereisen nog altijd de bestaande menselijke controle.
6. Een tweede ontvangst, herstart of extra workerproces mag hoogstens een nieuwe controle veroorzaken. Confirmed-key uniqueness, existing proof guards, transaction locks en idempotente writes verhinderen dubbele koppelingen. De oorspronkelijke bon-/huishoudgegevens en voorraad worden nooit door dit proces gewijzigd.
7. Een periodieke hercontrole vangt gemiste in-memory wakeups door procesuitval of andere processen op. De worker start later dan het applicatie-opstartpad en blokkeert de ontvangst niet.

## Beperkingen en expliciete veiligheid

- De interne wake-up is **niet** een duurzame outbox, maar verlies betekent nooit een gefingeerde of foutieve productmatch: de periodieke scan en startupcontroles herstellen automatisch wanneer Inhuis beschikbaar is.
- De Kassa-response mag daarom niet claimen dat alle herkenning voltooid is. De Werkvoorraad toont de actueel openstaande, onbevestigde taken. Een apart historisch job-/voortgangsscherm wordt hier niet toegevoegd.
- Een mislukte automatische controle wordt zonder gevoelige kassabon-/accountwaarden gelogd. Een periodieke controle blijft mogelijk; foutieve matching wordt niet automatisch goedgekeurd of verzonnen.
- Nieuwe echte product-synoniemen zijn **voorstellen ter beoordeling**, geen automatische identiteitsconclusie.
- **PR #745 / 23A:** de bestaande handmatige platform-Matchen HTTP-POST is voor de bevoegde Superuser én Frontteamlid volgens dezelfde centrale permissiecontrole. Het achtergrondproces blijft uitsluitend de bestaande interne geaudite systeemroute, geen publiek extra endpoint of geleend gebruikersrecht.
- Voor een hele bon geeft de huidige Kassa-keten niet automatisch een definitieve matching-teller: de achtergrondcontrole is asynchroon. De definitieve taakstatus is in Artikelbeheer inzichtelijk.
- Databasebehoud: geen migratie, geen bestaande bon-/Catalogus-ID-mutatie buiten reeds bestaande bewezen centrale koppelroutes, geen database- of Docker-opstartalternatief.

## Bevestigde Catalogus-verbruiksclassificatie (PR #745 / 10A, 13B, 24A)

De bestaande interne worker past bevestigde Ja/Nee-besluiten toe via `household_consumable_review`, uitsluitend op reeds bewezen, actieve Catalogusrelaties binnen het server-side vastgestelde huishouden. Er wordt geen voorraad geschreven door de classificatieservice. Per transactie worden maximaal 200 betrokken huishoudens gecontroleerd met een keysetcursor; de 201e rij dient uitsluitend als bewijs dat een volgende pagina bestaat. De cursor is tijdelijk binnen de private workerlifecycle, geen onderdeel van een signaal of HTTP-API. Pas na succesvolle commit wordt hij verplaatst. Ook zonder nieuwe matches volgt een volgende pagina; na maximaal acht passes volgt de bestaande wake-upgrens. Een foutieve historie blokkeert uitsluitend het betreffende savepoint en wordt bij de volgende periodieke sweep opnieuw gecontroleerd. Een herstart begint veilig opnieuw; alle writes zijn idempotent. De aparte historische voorraadlimiet blijft ongewijzigd.

## Regresseeisen

- Exact bewezen identiteit van AH/Jumbo/Lidl mag worden overgenomen wanneer één bewezen Catalogus-ID bestaat.
- Concurrente en herhaalde triggers worden veilig afgehandeld; geen duplicaten/voorradewijziging.
- Afwijkende GTIN-claims, winkelcodes, verschillende bewezen Catalogusproducten en lege bewijsbronnen worden niet geraden.
- Uitgestelde worker start alleen na commit; dubbele bon wordt niet opnieuw als nieuw aangekondigd.
- Backendstatus locked/draining/blocked weigert nieuwe interne matchschrijfacties.
- actor_type=system_service en vaste actor-ID in auditroutes; actor_type=platform_user blijft bij Superuser-interacties.
- Bevoegde Frontteamplatformsessies krijgen uitsluitend het gerichte reguliere Matchen-recht van PR #745 / 23A. Reguliere huishoudsessies krijgen géén centraal match-POST-recht.
- Grijze gevallen en varianten blijven zichtbaar voor Identificeren, Matchen of Synoniemen.

## PR-volgorde en versie

PR #685 (functioneel ontwerp) en #686 (Werkvoorraad) zijn aparte producten. Deze backend-PR is voorbereid op dezelfde main als #686 en blijft Draft totdat alle vereiste L-gates en de geldige patchversie op het exacte kandidaat-SHA groen zijn. Na een eventuele merge van #686 moet deze branch opnieuw aan de actuele main worden getoetst en zo nodig de patchversie worden verhoogd. Geen merge of release zonder afzonderlijke PO-GO.


### PR745 — gemeten actieve AH-overdracht en historische replay

De bestaande private worker mag uitsluitend het kostbare historische voorraaddeel voor het betreffende huishouden tijdelijk uitstellen zolang in hetzelfde proces een recente, gemeten en nog niet volledige AH-bonoverdracht bestaat. Andere huishoudens, centrale herkenning en classificatie behouden hun normale route. Bij voltooiing, ontbrekende/stagnerende telemetrie of procesherstart is er geen uitstel op basis van deze hint. De bestaande korte retry-interval en post-commit-signalen hervatten de replay; geen tweede worker of queue. Deze optimalisatie is uitdrukkelijk geen bewijs van voltooiing, foutstatus of cross-processisolatie: de duurzame bronrevision, transactiegrenzen en finale voorraadcontrole blijven gezaghebbend.

**Aanvulling PR #745 (14 december 2026):** De handmatige Matchen-werkruimte stelt haar extra post-commit herkenningssignaal uit tot het verlaten van de gewijzigde werkruimte. Individuele bevestigingen blijven onmiddellijk gecommitteerd en server-side gevalideerd. De bevoegde finish-route geeft uitsluitend het bestaande wake-upsignaal; het periodieke servervangnet en andere bestaande post-commit triggers blijven ongewijzigd. Een viewport-remount mag geen nieuwe volledige matchingcyclus starten. Geen bevestigde koppeling wordt door een browserfout teruggedraaid.
