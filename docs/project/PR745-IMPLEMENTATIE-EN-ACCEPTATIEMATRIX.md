# PR745 — implementatie- en acceptatiematrix

Status: Draft. Normatieve bron: [dertig PO-besluiten](PR745-KASSABON-ARTIKEL-VOORRAAD-PO-BESLUITEN.md). Deze matrix is een technisch controlepunt, geen verklaring van volledige acceptatie. Code aanwezig betekent niet dat alle routes op de definitieve kandidaat bewezen zijn. Geen wijzigingen aan echte gebruikersdata of productie uitgevoerd.

## Besluiten en bewijs

| Besluit | Bestaande autoriteit / implementatie | Nog aan te tonen / open |
|---|---|---|
| 1B | receipt_stock_review_service: bewezen winkel + technisch opgeschoonde naam bij ontbrekend nummer; aparte identiteit zonder bewijs; bestaande aanmaakroute | Meerdere echte bonnen; foto-/handmatige bronroutes afzonderlijk |
| 2B | Exacte winkel-SKU en conflictcontrole; ontbrekend nummer is geen bewijs van bekend nummer | Geen samensmelting bij re-import; gemengde historische conflicten blijven geblokkeerd |
| 3B | Bestaande Lidl-transactienormalisatie plus witruimte/case; bronregels niet overschreven | Prijs-/hoeveelheidvarianten bij alle relevante bronformaten; behoud betekenisvolle variant |
| 4A | Canonieke household article-aanmaak voor betrouwbare digitale bron en voorraadketen | Foto/manual en locatieplichtige Uitpakken-route; fysieke bronbewijscontrole; geen verlies van regels bij conflict |
| 5A | catalog_identity_resolution_service, proven_exact_receipt_name_service en bevestigde familie-identiteit | Verschillende winkels, gelijke naam, uitsluitend bewezen Catalogus-ID; regressie op definitieve SHA |
| 6A | historical_household_duplicate_repair en bestaande canonieke identiteit | Samenvoeging van twee werkelijk bewezen identiteiten met behoud van voorraad, correcties en instellingen; geen mutatie zonder databesluit |
| 7B | synonym_auto_consume_identity/service, article_synonym_service, almost_out_group_service | Verschillende globale IDs, bewezen omrekenfactoren, voorraad en ritme in praktijk |
| 8A | Bestaande synonym_product_family_rules en bevestigingsroute | Geen automatische bevestiging buiten goedgekeurde veilige regels |
| 9C | Bestaande GS1/GPC- en CBS-classificatieautoriteiten | Onafhankelijke per-systeemkeuze en annulering |
| 10A | Nieuwe catalog_consumable_classification_service, bestaande household_consumable_review en synoniemovername; actor/bewijs/historie | Exacte match, bestaande en nieuwe synoniemrelaties; directe/historische/achtergrondketen; geen onbedoelde overname |
| 11B | Uitgebreide bestaande synonym_classification_review_service en classificatie-overlay | Ja/Nee-conflict afzonderlijk van GS1 en CBS; annuleren zonder wijzigingen; mobiele/desktoptest |
| 12B | Bestaande product_taxonomy_store.infer_food_consumable_from_seed | Geen uitbreiding tot onbewezen centrale bevestiging |
| 13B | Bevestigde Cataloguswaarde heeft voorrang via bestaande huishoudelijke service; eerdere waarde in historie | Handmatig Ja/Nee, onbekende Cataloguswaarde, behoud minimum/afboekafwijking; alle aanroepers en historische praktijk |
| 14A | product_day_auto_consume_service.resolve_auto_consume_effective_mode | Onbekend volgt huishouden tenzij afwijking; aankoopherhaling |
| 15A | Bestaande huishoudautomatisering en productdagafboeking | Werkelijke standaard bij aanmaken nieuw huishouden: oude voorraad nul, nieuwe erbij |
| 16A | Expliciet False/0 blokkeert automatische afboeking behalve expliciete positieve artikelafwijking | Herhaalaankoop en afzonderlijke override |
| 17A | Bestaande product_day_auto_consume_service en historische replay | Meerdere bonnen/winkels op dezelfde dag tellen één productdag |
| 18A | Bestaande receipt_weight_party en fysieke hoeveelheidverwerking | Los gewogen versus verpakt; originele hoeveelheid/gewicht behouden |
| 19A | historical_household_purchase_cadence | Eerste herhaalaankoop op andere dag geeft interval |
| 20A | Bestaande historische bron/replay en cadansservice | Alle betrouwbare historische en actuele aankopen, matches/synoniemen; maximaal één aankoopdag |
| 21A | almost_out_query_prefetch, almost_out_group_service, huishoudelijke voorraadidentiteit | Zonder Catalogus-ID toch Bijna op conform regels |
| 22A | Bestaande historische cadans en bevestigde identiteits-/synoniemroutes | Herberekening na bevestiging over volledige betrouwbare geschiedenis |
| 23A | Bestaande platformpermissies en Frontteam-route; geen verruiming conflictcorrectie | Vier reguliere functies voor bevoegde rollen; negatieve rechtenchecks |
| 24A | Bestaande article_recognition_background_worker, begrensde classificatiepagina's van 200 | Nieuwe bron/relatie, sweep bij 405 huishoudens en foutenisolatie; gerichte CI nog vereist |
| 25A | article_workqueue_service: centrale read-only bronprojectie, gedeelde technische bonnaamnormalisatie; Werkvoorraad gebruikt bestaande identification-workqueue-route | Tests van tien technische varianten, verschillende SKU's/winkels, verpakking/variant en tegenstrijdige claims; gerichte CI en werkelijke huishoudenproef nog vereist |
| 26A | Canonieke voorraadroute zonder verplichte Catalogusmatch; nieuwe nummerloze digitale route | Werkvoorraad mag fysieke voorraad niet blokkeren; onzekere/mengidentiteiten en foto-/handmatige routes nog open |
| 27A | Bestaande historische reparatie-/auditroute, originele bron ongemoeid | Read-only actuele Driel-diagnose; onafhankelijke berekening; veilige idempotente herstelproef |
| 28A | Bestaande historische correctiebescherming, classificatiehistorie voor 13B | Behoud correcties en latere acties bij echte gegevens; conflicten afzonderlijk |
| 29A | Bestaande onafhankelijke PR745-audit onderscheidt fysieke verwerking en Catalogusachterstand | Aantallen in beide praktijkproeven objectief vaststellen |
| 30A | Praktijkproef A Driel en B nieuw huishouden | Beide nog uit te voeren; geen historische aantallen als actueel bewijs |

## Gecontroleerd CI-bewijs op a0e5f9cb8c29de1caa89e0a4c36b2d2579b99989

- Receipt inventory chain merge gate: geslaagd (48292098118).
- PR732 historical household repair PostgreSQL contract: geslaagd (48292098085), inclusief gerepareerd testcontract en nieuwe nummerloze identiteitsproeven.
- CBS classification authority contracts: geslaagd (48292097937).
- Article synonyms A-B-C (48292098028): PostgreSQL-job geslaagd; browserjob 3 geslaagd, 1 gefaald. Desktop paginering 52 px verschoven door extra actieknop. Gerichte CSS-correctie in dezelfde commit als deze matrix; resultaat nog te bewijzen, testcriterium ongewijzigd.
- F7 Full overgeslagen wegens Draft. Andere CI-resultaten niet als finaal bewijs overgenomen. Iedere nieuwe head vereist eigen kandidaatbewijs.

## Praktijkacceptatie

A: identificeer actuele Driel-runtime en database read-only; verifieer originele bonnen, fysieke regels, voorraadboekingen, dagritme, verbruiksclassificaties, handmatige correcties, Bijna op en centrale werkvoorraad onafhankelijk. De historische diagnose (37 bonnen, 13 ontbrekende relaties) is geen actuele nulmeting. Eerst rapport, pas na afzonderlijke benodigde toestemming eventuele echte gegevensreparatie.

B:
- M0: leeg nieuw huishouden en beheerder, nulmeting.
- M1: meting na AH-koppeling; geen nieuwe verplichte tussenstap of overlay in onboarding.
- M2: beheerder koppelt AH, Jumbo, Lidl; historie, voorraad, ritme, Bijna op en centrale werkvoorraad.
- M3: uitnodiging van tweede lid; eigen onboarding en winkelaccounts; gezamenlijke huishoudvoorraad zonder dubbele artikelidentiteiten; afzonderlijke persoonlijke koppelingen.
- M4: opnieuw synchroniseren zonder nieuwe aankopen; geen dubbelen of voorraad-/ritmeverandering zonder nieuwe bron of expliciete correctie.

Alle vijf meetmomenten zijn verplicht voor praktijkacceptatie. De bestaande read-only kwaliteitsmeting blijft observaties bewaren wanneer de automatische overgang een afzonderlijke M1-meting onmogelijk maakte; ontbrekende meetmomenten blijven cumulatief zichtbaar en blokkeren volledige praktijkacceptatie. De M4-vergelijking rapporteert technische synchronisatieboekhouding afzonderlijk van persisterende bon-, artikel- en voorraadfeiten. Een onveranderde fingerprint of complete meetreeks is nog geen onafhankelijke fysieke juistheidsverklaring. De nieuwe gerichte regressietests zijn nog niet op de nieuwe kandidaat bewezen.

De eerste beheerder van een nieuw huishouden krijgt via dezelfde bestaande autoriteit als een genodigde een persoonlijke winkelonboarding; legacy koppelingen blijven ongemoeid. Registratie-, contract- en browserregressie zijn aangepast (mobiele fallback op afzonderlijke nieuwe registratie, niet door heropening van afgeronde onboarding). Werkelijke winkelaccounts en gedeelde voorraad nog te bewijzen.

De read-only M1-wachter wordt automatisch gestart na het wegschrijven van M0. Hij observeert uitsluitend een bevestigde persoonlijke AH-import zonder bondata of importwachtrij van andere winkels. De venstercontrole en meting gebruiken dezelfde repeatable-read transactie. Geen extra UI-stap, write of wachttijd in onboarding. Als het venster niet is waargenomen, wordt M1 niet achteraf geconstrueerd. PR745-meetscript hergebruikt de bestaande Compose/read-only route en controleert de remote kandidaat plus draaiende bronbestanden; uitvoering op Windows nog onbewezen.

Elke meting gebruikt tevens de bestaande onafhankelijke PR732-audit, expliciet begrensd tot hetzelfde huishouden en dezelfde bronroots. De geaggregeerde bewijsvelden onderscheiden ontbrekende huishoudartikelen van ontbrekende Cataloguskoppelingen, voorraad-, gebeurtenis-, cadans- en minimumdrempelafwijkingen en onbewezen prognoses. Ontbrekende cutover wordt expliciet onbewezen gerapporteerd; geen persoonsgegevens of bronpaden toegevoegd. Geen volledige Bijna-op-UI-acceptatie of onafhankelijke bewijsclaim voor alle actuele aankopen.

De echte Windows-/Docker-runtime, winkelaccounts en oorspronkelijke bonnen zijn niet vanuit de GitHub-connector toegankelijk. Gebruik de canonieke PO-testscriptgenerator en het bij de actuele kandidaat behorende Windows-uitgiftebewijs; geen handgemaakt onbewezen script. Normale start uitsluitend via start.bat. Geen alternatieve container-/databaseorchestratie.

Aanvulling meetcontract (schema 2): M0 moet naast lege bedrijfstabellen één canonieke beheerder met nog niet begonnen persoonlijke onboarding hebben. M1/M2 bewaken dezelfde gebruiker en hetzelfde lidmaatschap; M3/M4 eisen daarnaast een tweede regulier lid met een geaccepteerde uitnodiging van de beheerder. De eigen opgeslagen AH-syncmarker en uitkomst, selectie, eindstatus en Jumbo/Lidl-run/queuevoltooiing worden per lid beoordeeld via de bestaande autoriteiten. Fouten of ontbrekend bewijs blijven cumulatief zichtbaar; een later groen meetmoment wist ze niet. Lege winkelhistorie is onderscheiden van externe accountbinding. Er worden geen namen, e-mails, tokens of winkelaccount-ID's toegevoegd. Een logische PostgreSQL-database-/schemafingerprint met Alembic-revisies blokkeert vergelijking bij afwijking, maar bewijst niet de fysieke volume-identiteit; de echte Driel-/Docker-identiteit blijft afzonderlijk te controleren. Ook werkelijke winkelaccountverschillen, automatische browserovergangen, daadwerkelijke herhaalde sync en onafhankelijke bron-/voorraadjuistheid blijven afzonderlijk te bewijzen. Bestaande read-only meetroute behouden; geen nieuwe schrijfroute. Gerichte tests voor identiteitscontinuïteit, ontbrekende persoonlijke import, uitnodigingsbewijs, gedeeltelijke import, databaseverschil en cumulatieve meetfouten toegevoegd aan de bestaande PR732-testset.

M0 controleert tevens de werkelijk opgeslagen huishoudstandaarden via de bestaande alleen-lezen configuratie- en onboardingautoriteit: Wat Inhuis, aantallen, locaties uit, bonverwerking/Bijna op/boodschappen aan, alle oude voorraad afboeken bij herhaalaankoop, voorspeltermijn 30 dagen en historische cutover. Afwijkingen blokkeren de schone nulmeting. M4 rapporteert of deze instellingen zijn gewijzigd. Een automatisch geopende volgende winkel met een lege, nog niet voltooide importcheckpoint sluit het AH-meetvenster niet. Geen nieuwe UI-stap of instellingenschrijver.

### Correctie originele AH-PDF (praktijkproef stap 3)

De bestaande connector vroeg `posReceiptPdf { url }` op. De openbare
historische schema-export van 18 januari 2026 beschrijft `posReceiptPdf:
PdfResponse` met `pdfBase64: String` (bron:
https://github.com/gwillem/appie-go/blob/main/doc/graphql-schema-20260118.md).
De connector vraagt daarom `pdfBase64` op voor dezelfde geauthenticeerde
bon-ID, valideert de begrensde base64/PDF-bytes en gebruikt de bestaande
`_sourcePdfDataUrl`-opslagroute. Geen URL-download, nieuwe importautoriteit
of voorraadmutatie. Oude diagnostiekcodes blijven leesbaar; nieuwe
HTTP-/documentfoutcodes zijn begrensd en bevatten geen providertekst.

De eerder gemeten `query_failed` bewijst alleen dat de oorspronkelijke
PDF-query faalde; de concrete actuele AH-response is niet beschikbaar.
Het historische schema is extern contractbewijs, geen live bevestiging.
De bestaande persoonlijke PDF-backfill blijft de herstelroute voor bekende
bonnen zonder herimport. Een succesvolle echte AH-PDF-ophaalactie en
duurzame opslag voor de vier ontbrekende bonnen moeten in de volgende
praktijkproef worden vastgesteld. Geen gereconstrueerde PDF als bronbewijs.

### Historische Lidl-artikelkoppelingen (praktijkproef stap 4)

De meting van 11 december toont 16 fysieke Lidl-regels zonder huishoudartikel
(313 fysieke regels, 297 gekoppeld). De meting bevat geen regelgebonden
eenheids- of resolveruitkomst; een exacte oorzaak voor alle 16 is niet bewezen.

Aantoonbare codeafwijking: de Lidl-browseradapter kan een expliciete
multi-pack-aanduiding zoals `4 x 1.5 l` als eenheid bewaren. De reguliere
hoeveelheidsautoriteit accepteerde die, maar de historische tak van dezelfde
functie wees ze af vóór de bestaande huishoudartikelresolver. Die historische
tak accepteert nu de reeds aanwezige beperkte multi-pack-grammatica, uitsluitend
voor digitale bonnen met een positief geheel aantal. De binnenverpakking wordt
niet vermenigvuldigd. Geen uitbreiding naar willekeurige eenheden, geen
verandering van SKU-, naam-, Catalogus- of huishoudisolatieregels.

De bestaande historische writer en baselineherberekening blijven de enige
schrijfroutes. De onafhankelijke audit controleert multi-pack-aantallen zelf,
en de bestaande praktijkmeting geeft geaggregeerde hoeveelheids-/identiteits-
en bronobservaties voor resterende ongekoppelde fysieke regels, zonder
artikelnaam, SKU, bronpad of privé-ID. Dit is geen bewijs van de destijds
uitgevoerde writer-route. Regressie: bestaande hoeveelheidstests, onafhankelijke
audit en PostgreSQL bootstrap/herhaling zonder extra artikel/voorraadevent.
Werkelijke koppeling van de 16 regels moet met de volgende gezamenlijke
praktijkproef worden vastgesteld; geen lokale datamutatie vanuit GitHub.

### Onafhankelijke voorraadcontrole (praktijkproef stap 5)

De praktijkmeting van 11 december rapporteert 229 voorraadregels en 229 events,
222 conditioneel aansluitende voorraadvergelijkingen, zeven onbewezen
baseline-/actuele voorraadvergelijkingen en nul aangetoonde afwijkingen.
De geaggregeerde oude meting bevat niet de onzekerheden per vergelijking.
De concrete oorzaak van alle zeven kan daaruit niet worden afgeleid.

Aantoonbare auditafwijking: de onafhankelijke hoeveelheidscontrole beperkte
expliciete teleenheden tot stuk/stuks, terwijl de historische productie-
autoriteit ook fysieke verpakkingsnamen (bijv. fles, pot, doos) aanvaardt.
De audit erkent die expliciete eenheden en de bestaande meervoudige
massa-eenheden nu zelfstandig; een positief geheel aantal verpakkingen
blijft vereist. Er wordt geen productievoorraadberekening hergebruikt in
de onafhankelijke referentie, geen onbekende eenheid geaccepteerd en
geen voorraad- of bonrecord aangepast. De correctie uit stap 4 blijft intact.

De bestaande praktijkmeting neemt een geaggregeerde uitsplitsing van
onbewezen voorraadvergelijkingen op (één telling per vergelijking, met
vaste status-/redencombinaties, zonder privé-ID's of broninhoud). Onzekerheid
door een bron, classificatie, override of grootboek blijft expliciet;
onbekend bewijs wordt niet groen gemaakt. De teller is een vergelijking
per huishoudartikel, niet noodzakelijk één fysieke voorraadlocatie.
Gerichte hoeveelheidstests, privacycontract en de bestaande read-only
PostgreSQL-auditfixture toetsen dit. De gezamenlijke praktijkproef moet
vaststellen hoeveel van de zeven nog onbewezen zijn; geen correctie op
werkelijke voorraad zonder individueel bewezen afwijking (27A/28A).

### Bewijs Lidl-naamnormalisatie (praktijkproef stap 6)

De praktijkmeting van 11 december toont 314 ingevulde naamcorrecties op
32 Lidl-bonnen. Alle 314 zijn consistent met de bestaande technische
transactiestaartherkenning, zonder andere ingevulde correctievelden.
Dat is geen bewijs wie de correctie destijds heeft opgeslagen.

De bestaande read-only bronvergelijking gebruikte al een SHA256-gecontroleerde
retailer-envelop, maar de correctiecontrole keek alleen naar opgeslagen
bontekst. Zij vergelijkt nu ook de oorspronkelijke tekst, genormaliseerde
omschrijving, canonieke regelrol, voorraadgerechtigdheid, eenheid, aantal,
prijs, bedrag en korting met de herhaalde canonieke bronwaarneming.
De oorspronkelijke prijs-/hoeveelheidsstaart moet met de opgeslagen
transactiegegevens overeenstemmen. Bronmultipliciteit voorkomt dat één
bronregel meerdere opgeslagen regels ten onrechte legitimeert.
Onbekende bronnen, afwijkende waarden en andere correctievelden blijven
onbewezen. Een bronconforme naamcorrectie wijzigt geen financiële feiten;
alleen wanneer alle overige bestaande bron- en financiële controles
slagen kan de uitkomst conditioneel aansluiten. Het veld
`correction_origin_proven` blijft false: historische auteursherkomst is
niet met terugwerkende kracht bewijsbaar. De onafhankelijke originele
documentcontrole blijft eveneens onveranderd.

Geen productie-importcode, historische naamwriter, oorspronkelijke bon,
handmatige correctie, artikelidentiteit, financiële gegevens of voorraad
wordt gewijzigd. De bestaande praktijkmeting vermeldt afzonderlijk het
aantal bronconforme correctiewaarden en het resterende onbewezen aantal.
De gezamenlijke praktijkproef moet aantonen hoeveel van de 314 waarden
daadwerkelijk bronconform zijn. Een groene synthetische test vervangt
deze praktijkwaarneming niet.

### Catalogus en Werkvoorraad (praktijkproef stap 7)

De meting van 11 december toont 333 fysieke regels (AH 12, Jumbo 8,
Lidl 313), alle zonder opgeslagen Catalogusreferentie op de bonregel.
Dit bewijst geen 333 ontbrekende centrale taken of 333 verkeerde imports
(25A/26A/29A). De oorspronkelijke meting geeft geen actuele centrale
Catalogusinhoud of bewijsuitkomst per bronidentiteit. De bestaande
post-commit-worker en centrale, ontdubbelde Werkvoorraad blijven leidend.

Twee concrete codeafwijkingen zijn hersteld: de historische Catalogus-
hersteladapter sloot ontbrekende winkelnummers uit vóór de al bestaande
strikte, expliciet bevestigde lege-code-tuplecontrole; en de historische
writer bewaarde bij bootstrap/herstel alleen het huishoudartikel-ID,
niet de bewezen centrale bonregelreferentie. De bestaande herstelroute
laat nu de strikte reader beslissen over lege codes. Dezelfde writer vult
alleen een ontbrekende centrale bonregelreferentie wanneer de exacte
bronidentiteit overeenkomt met het bestaande actieve Catalogusanker
van het juiste huishouden. Geen naam-only fallback, nieuwe Catalogus-
producten, barcodeafleiding of nieuwe Werkvoorraad. Tegenstrijdig of
ontbrekend bewijs blijft onbeslist; bestaande matches worden niet
overschreven. Bestaande merge-, manual-history- en household-guards
blijven gelden. Nieuwe read-only praktijkmeting splitst ontbrekende
bonregelreferenties uit naar ontbrekend huishoudartikel, ontbrekend
Catalogusanker of alleen ontbrekende bonregelprojectie, naast aantallen
bronbarcodes/winkelnummers (geen identiteitbewijs op zichzelf).
Werkelijke centrale herkenbaarheid blijft te meten op de lokale brondata.

De rode gerichte test uit stap 6 gebruikte een verschil van precies
één cent, dat het bestaande contract toestaat. Alleen de negatieve
testfixture gebruikt nu twee cent; geen wijziging van de tolerantie.
Gerichte PostgreSQL-proof controleert het expliciet bevestigde lege
winkeltuple, uitsluiting van een genummerde fallback, behoud van de
oorspronkelijke huishoud-ID/voorraad en isolatie van een ander huishouden.

## Gates

Scope en resterende beslispunten sluiten; patchversie en versiesync definitief; normale/preflightchecks groen; Ready conform regels; F7 Full uitsluitend op definitieve kandidaat. Geen merge zonder expliciete PO-GO voor PR en SHA; geen release/deployment zonder eigen GO.

### Lidl-hervatting: herstelstap 1 (11 december)
De bekende-bonherkenning uit PR732 gebruikt opnieuw dezelfde duurzame Lidl-wachtrijautoriteit. Bij een onderbroken automatische persoonlijke scan worden alleen eigen eerdere bevestigde queue-identiteiten als hint gelezen; bij meerdere opgeslagen versies van dezelfde bon volgt de normale detaillezing. De bestaande native known-receipt-check gebruikt de hint pas na serverbevestiging en registratie op de actuele persoonlijke run. Geen complete lijst van bonidentiteiten naar de Lidl-WebView, geen automatische toewijzing van bonnen van andere leden, geen gewijzigde timers of tweede import-/voorraadroute. Volledig afgeronde scans en handmatige perioden behouden de normale detaillezing. De exacte oorzaak van de waargenomen trage HTTP-antwoorden blijft afzonderlijk te onderzoeken; functionele acceptatie, versieafronding en finale gates blijven open.

### Lidl-hervatting: herstelstap 2 (11 december)
De gedeelde bekende-bonzoeker vereist expliciete persoonlijke gebruikersscope; alleen de historische huishoudservice kiest bewust de legacy-modus. Ontbrekende, lege of niet-canonieke identiteiten blokkeren vóór de query. De persoonlijke bevestigingsroute vereist naast de backend-gecontroleerde gebruiker en het huishouden ook dezelfde run-ID in de bestaande importheader en aanvraagbody. De bestaande database- en actuele-runcontrole blijft verplicht. De geïsoleerde DML-only PostgreSQL-ketentest controleert twee echte gebruikers in één huishouden en een derde in een ander huishouden, gelijke externe bon-ID's, foutieve historische koppelingen, winkelisolatie, meerdere bronversies, herhaalde ACK, verouderde run en onjuiste voltooiing. Alleen synthetische gegevens, rollback; geen productiegegevens of nieuwe autorisatieroute. Technisch bewijs op de nieuwe kandidaat moet nog worden uitgevoerd.

### Lidl-hervatting: herstelstap 3 (11 december)
De bestaande persoonlijke voortgangsautoriteit telt bij een onvoltooide Lidl-scan de daadwerkelijk gecommitte ACK-rijen van de actuele gebruiker, het huishouden en de run, niet de nog lege finale manifestlijst. Dit is ontvangen-tot-nu-toe, niet het verwachte bronbonnentotaal en geen scanvoltooiing. Onder de bestaande run-lock blokkeert begin het vervangen van een volledig ontvangen scan zolang de canonieke verwerking niet is afgerond; dezelfde voortgangsautoriteit blijft beslissend. De bestaande automatische hervatting behoudt de oudste begindatum en persoonlijke eerdere ACK-identiteiten over meerdere mislukte herstarts. De frontend hervat een volledig ontvangen onboarding-scan langs de bestaande voortgangsroute. De echte PostgreSQL-proef is uitgebreid met verlies van respons na opslag, herhaalde herstart over een kalendergrens, normale staging van een ontbrekende bon, idempotente herlevering, ontbrekende bon in de finale manifestlijst en bescherming van een volledig ontvangen maar nog niet verwerkte scan. Geen wijziging aan timers, AH/Jumbo, schema, voorraad of productiegegevens; handmatige periodekeuze behoudt de bestaande semantiek, behoudens bescherming van een nog niet verwerkte volledige scan. Volledige bronhistorie blijft afhankelijk van de bestaande browsercontrole; eerdere eigen ACK-identiteiten alleen zijn geen bewijs dat een bon in een nieuwe bronlijst voorkomt. De live oorzaak van de vertragingen is nog niet bewezen.

### Lidl-hervatting: herstelstap 4 (11 december)
De eerder waargenomen succesvolle HTTP-antwoorden na 40–53 seconden vallen buiten de oude ACK-grens van 30 seconden. De exacte serverinterne oorzaak is niet historisch bewezen. De bestaande bonoverdracht verstuurt nog steeds precies één muterend verzoek; bij vertraagde respons controleert Inhuis na 25 seconden en vervolgens begrensd de gecommitte persoonlijke ACK-rij op de actuele open run, exacte bonidentiteit en identieke bronhash of reeds geselecteerde queue-ID. Afwezig of onzeker bewijs is geen succesvolle ACK; expliciete fouten worden niet stil herhaald. De bevestigingshulp eindigt uiterlijk na 75 seconden; de browser/native ontvangstgrens is 90 seconden, zodat de controle kan afronden. De bestaande 60-seconden-bondetail/volgende-bonbewaking blijft behouden. Fase-tijdlogs meten trage onderhoudstoelating, autorisatie, voorbereiding, verbinding, run-lock, opslag en commit zonder boninhoud, IDs of credentials te loggen. De PostgreSQL-proef en de bestaande browsercontracttest krijgen exacte bron-, scope-, vertraagde/ontbrekende bevestigings- en late-responscontroles. Geen tweede stagingroute, geen schemawijziging, geen wijziging aan AH/Jumbo-functionaliteit. De vertraagde-ACK-afhandeling is een gerichte robuustheidsreparatie, geen claim dat de onderliggende latentie is verdwenen; native APK-herbouw en functionele PO-acceptatie blijven open.

### Lidl-hervatting: herstelstap 5 (11 december)
De bestaande winkelonboardingworkflow draait de eerder alleen native uitgevoerde Lidl-bridge- en feedbackcontracten en de persoonlijke backendcontracten in de functionele fase (Node/Python, geen APK/SDK/emulator). De bestaande PostgreSQL-workflow eist voortaan alle drie expliciete Lidl-bewijsregels en behoudt alle eerdere bewijsregels en rollback. De relevante service-, bridge-, native bronprotocol- en testpaden zijn opgenomen in de bestaande workflowtriggers, zonder een nieuwe testworkflow. Een onbereikbare of tijdelijk falende ACK-leesroute krijgt aanvullende begrensde browserproeven: maximaal één opslagverzoek, geen parallelle probe, annulering van de overbodige leesaanvraag, geen succes bij afwezig bewijs, herstel bij aantoonbaar positief bewijs. Native bronprotocolcontrole is geen native runtimebewijs; volledige Android/iOS- en definitieve F7/PO-acceptatie blijven volgens de bestaande fasegates. Technische bewijsvoering op de nieuwe kandidaat moet nog worden uitgevoerd.

### Lidl-hervatting: herstelstap 6 – testkandidaat (11 december)
De CI-policy vereist voor de gewijzigde gerouteerde onboardingworkflow een traceerbare optimalisatiereview. Deze is aangevuld zonder gates of dekking te wijzigen. Voor de volgende lokale functionele praktijkproef zijn de zes canonieke serverversiebestanden gesynchroniseerd op 1.12.484; wegens wijziging aan native runtime is de zelfstandige Android-packageversie met lockfile verhoogd naar 1.12.473. Dit is een testkandidaat in Draft, geen release of Ready-besluit. Android test-APK uitsluitend via de eigenaar-commentaarroute na groene exacte preflight. De resterende live-latentie en functionele acceptatie blijven open.

### Gerichte Lidl-doorlooptijdoptimalisatie (11 december)
TEST_LEVEL_PROVISIONAL: L — browserbridge, persoonlijke autorisatie, duurzame worker en gedeelde onderhoudstoelating. Native nieuwe scans met een expliciet lege bekende-bonnenmap slaan de afzonderlijke negatieve bekendheidsroundtrip over; maximaal één bondetail wordt alvast alleen-lezen opgehaald tijdens de duurzame ACK van de huidige bon. Hervatte scans met bekende bonnen behouden de bestaande exacte bevestigingsroute. Geen tweede write, geen disclosure van bekende bon-ID's, geen wijziging aan bronbewijs, bonidentiteit of voltooiingscriteria. Iframe-load/DOM-events maken de detailcontrole minder afhankelijk van achtergrondtimers; onveranderde ongeldige markup wordt niet telkens geparsed, expliciete herlogin en ongeldige bronidentiteit stoppen direct. Tijdelijk onleesbare details behouden de bestaande begrensde herstelpogingen. De native handshake-poll stopt na succes, overlappende hide-aanroepen en dubbele berichtserialisatie vervallen; de bestaande verborgen winkelbrowser en veiligheidswatchdogs blijven. Per bon vervalt de extra HTTP-sessieaanvraag, niet de lokale contextcontrole, serverautorisatie of exacte run-lock. Backend runtimecontext wordt eenmaal opgehaald, canoniek lidmaatschap en permissions blijven verplicht. Na gecommitte staging wekt de route de bestaande worker onmiddellijk; vijfsecondenfallback, onderhoudscontrole en enkelvoudige claim blijven. Normale toelatingen gebruiken een gedeelde control-row-lock zoals de write barrier; onderhoudstransities blijven exclusief. Toegevoegde functionele contracten bewijzen lookahead, private scope, workerwake en PostgreSQL-lockcompatibiliteit. Geen schemawijziging, nieuwe worker, parallelle voorraadmutatie of productieactie. Doorlooptijdwinst op het fysieke toestel is nog niet bewezen; geen extra PO-diagnose vereist voor deze implementatie.

### Gerichte CI-reparatie Lidl-versnelling
De twee rode gerouteerde controles op 447456dc faalden op exact dezelfde bestaande presence-only beveiligingsassertie (lidl-web-receipt-bridge.contract.mjs). Historie- en detailcontrole delen nu één bestaande toegestane DOM-aanwezigheidsselector; er is geen wachtwoordwaarde-, cookie-, storage- of formulieruitlezing toegevoegd. De oorspronkelijke beveiligingsassertie blijft ongewijzigd en wordt aangevuld met een uitvoerbare proef die iedere toegang tot eigenschappen van het gevonden formulierelement laat falen. De eerder ingevoerde snelheidsmaatregelen en begrensde ontvangstbevestiging blijven behouden. Eerst de twee falende authorities hertesten via de bestaande Draft-router; geen aparte zware F7/native build op deze herstel-SHA.

### Volledige huishoudartikelverwerking als finale onboardingvoorwaarde (11 december)
TEST_LEVEL_PROVISIONAL: L — historische artikelidentiteit, canonieke voorraadwriter en persoonlijk onboardingresultaat. PO-verduidelijking 4A/26A: succesvolle bonontvangst is niet gelijk aan volledige aankoopverwerking. De bestaande resolver blijft nieuwe betrouwbare private identiteiten aanmaken zonder Cataloguskoppeling; een echte SKU-/naam-/GTIN- of ownershipbotsing blijft fail-closed, geen geforceerde match of spookartikel. De historische writer deelt dezelfde transactie-identiteitscache, koppelt alleen bij ongewijzigde bron en valideert exact één opgeslagen koppeling; een mislukte write rolt de nieuwe identiteit mee terug. De bestaande read-only replay telt fysieke digitale bronregels, ontbrekende/ongeldige huishoudartikelrelaties, ontbrekend hoeveelheids-/bronbewijs en directe consumptie afzonderlijk. Voltooiingsbewijs vergelijkt de canonieke berekening met daadwerkelijk vastgelegde baselinehoeveelheden en bijbehorende huishoudgebonden baseline-events; directe consumptie hoeft geen voorraadpositie te maken. Dit bewijs is geen onafhankelijke fysieke juistheidsverklaring, noch toestemming om latere handmatige voorraadcorrecties te herschrijven. Het laatste persoonlijke onboardingresultaat (ook afronding door overslaan na succesvolle import) wordt pas bevestigd als dit bewijs sluit; eerdere winkelovergangen en receipt/queue-ACK-semantiek blijven ongewijzigd. De bestaande feedbackroute meldt resterende regels en ontbrekende voorraadbewijzen, en de bestaande Historische aankopen-weergave toont de bronbonnen met onopgeloste regels. De frontend hercontroleert uitsluitend de specifieke nog-onvolledige finale bevestiging, begrensd en gebonden aan de lokale sessie; geen nieuwe winkelopening, scan of bonstaging. Na de grens blijft de concrete fout zichtbaar. De oorzaak van de 16 eerder waargenomen regels is niet regelgebonden bewezen; conflicten worden niet met een naamfallback omzeild. Gerichte PostgreSQL-proef controleert ontbrekend artikel vóór verwerking, automatische aanmaak, voorraad, idempotentie en een werkelijk conflict zonder nieuwe identiteit. Geen nieuwe tabel, voorraadwriter, productiemutatie of nieuwe CI-workflow. De werkelijke M2/M3-proef op de nieuwe kandidaat blijft vereist.

Aanvulling controle: een ongewijzigde beginvoorraad moet ook daadwerkelijk een overeenkomstige locatievrije voorraadprojectie hebben (of geen fysieke positie bij nul). Bij latere events wordt de actuele voorraad niet verward met de beginvoorraad. De eerdere rode winkelonboardingauthority op 79e7ea8b faalde in de geisoleerde roltests door import van het gehele main/OCR-pakket (cv2 ontbreekt). De tests substitueren nu alleen de reeds gemockte sessieafhankelijkheid in hun eigen pytest-scope; dezelfde productie-router, canonical-role checks, negatieve identitytests en volledige PostgreSQL-authorities blijven intact. Geen extra OCR-dependency, gewijzigde CI-coverage of runtime-autorisatie.


## Restpunten na praktijkproef 13 december 2026 — vervolgcontrole (Draft)

TEST_LEVEL_PROVISIONAL: L. Historisch praktijkbewijs op 43c6d105 (460 bonnen, 4103/4103 fysieke regels gekoppeld, 1367 artikelen, 1355 posities en 574 cadansen); geen volledige onafhankelijke juistheidsverklaring. De remote opvolger 1494f2eb bevat alleen de AH-cookiecorrectie. Echte bronbonnen en lokale runtime blijven buiten Git. Geen nieuwe PO-acceptatie of F7-proof.

| Restpunt | Status / nog benodigd bewijs |
|---|---|
| O1 | Cookiecorrectie aanwezig; herhaalde normale browsersessies en accountscheiding nog praktijkbewijzen. |
| O2 | Concrete codefout: onder READ COMMITTED kan de replay nieuwe bonregels zien die na de preflight/voorbereiding zichtbaar worden; een incomplete reviewmarker kan dan ten onrechte die nieuwere bronrevision claimen. De exacte oude runtime-interleaving is niet gelogd. Vergelijk nu broninputs vóór en na; bij gewijzigde scope alleen veilige voortgang committen, oude marker ongeldig maken en bestaande worker begrensd hervatten. Bestaande volledige proof en echte review blijven verplicht. Gerichte PostgreSQL-interleaving/idempotentietest en worker-timertest toegevoegd; CI en praktijkbewijs nog open. |
| O3 | Persoonlijk gedeeltelijk AH-bewijs en automatische overgang aanwezig; 423/431 ontvangen, acht afgewezen; eindovergang en herverwerking op definitieve kandidaat open. |
| O4 | Circa één bon/sec historisch gemeld; veilige netwerk-/DB-optimalisatie en fasevergelijking open. |
| O5 | Cache, onafhankelijke transacties en telemetrie aanwezig; gemeten resterende knelpunten en schaalproef open. |
| O6 | Bestaande werkelijke procestellers; end-to-end alle fasen, geen volledige refresh of X, nog praktijkbewijzen. |
| O7 | Bestaande persoonlijke checkpoints en queue-resume; onderbreking en herstart zonder dubbele opslag/auth opnieuw bewijzen. |
| O8 | Persoonlijke autoriteiten aanwezig; externe accountidentiteiten niet onafhankelijk bewezen. |
| O9 | Genodigde met alle drie winkels nog niet integraal bewezen. |
| B1 | Acht AH-afwijzingen: bron/PDF per afwijking nodig, geen tolerantieverruiming. |
| B2 | 63 reviewbonnen: inhoudelijke reviewcategorieën en bronvergelijking open. |
| B3 | Originele AH-PDF-ophaalroute aanwezig; integriteit en volledigheid praktijkbewijs open. |
| B4 | Financiële juistheid, korting, eenheden en heffingen onafhankelijk vergelijken met bron. |
| B5 | Lidl-normalisatie aanwezig; vergelijking met originele namen/varianten open. |
| B6 | Fysieke/financiële scheiding aanwezig; onafhankelijke bronregelaudit open. |
| B7 | Idempotente writers aanwezig; volledige praktijk-M4 zonder nieuwe aankoop open. |
| A1 | 21 omschrijvingsconflicten; onafhankelijke bronidentiteitsanalyse nodig, geen geforceerde merges. |
| A2 | Technische normalisatie aanwezig; variant-/verpakkingbehoud praktijkbewijzen. |
| A3 | Canonieke resolver aanwezig; alle beschikbare bevestigde Catalogusbewijzen controleren. |
| A4 | Centrale Werkvoorraadprojectie aanwezig; gedeelde taak over meerdere huishoudens bewijzen. |
| A5 | Synoniemautoriteiten aanwezig; voorraad/verbruik/cadans/Bijna op in praktijk bewijzen. |
| A6 | Classificatie/13B aanwezig; onafhankelijke juistheid per bewijsstatus open. |
| A7 | GS1/CBS en rolcontracten aanwezig; conflictscheiding en autorisatie op definitieve kandidaat toetsen. |
| V1 | 1367 artikelen versus 1355 posities; onafhankelijke hoeveelheid- en nulpositieverklaring open. |
| V2 | Automatische afboeking aanwezig; onafhankelijke productdag-/voorraadberekening open. |
| V3 | Niet-verbruik/override-contract aanwezig; praktijkcontrole open. |
| V4 | Productdagcontract aanwezig; onafhankelijke vergelijking over alle relevante dagen open. |
| V5 | Gewogen/multipack-contract aanwezig; bronhoeveelheden/factoren onafhankelijk vergelijken. |
| V6 | 574 cadansen geregistreerd; alle aankoopdagen en termijnen onafhankelijk narekenen. |
| V7 | Bijna op-projectie aanwezig; onafhankelijke voorspelling en UI open. |
| V8 | Bestaande correctiebescherming; behoud bij herverwerking en latere gebruikersacties bewijzen. |
| V9 | Reguliere keten plus foto/handmatig/locatieplichtig na onboarding nog integraal bewijzen. |

O2 behoudt de bestaande enige writer, replay, bron-/identiteitsautoriteiten en persoonlijke afrondingsroute. Geen schemawijziging, tweede queue, nieuwe API of wijziging aan bronbonnen. De test simuleert deterministisch de zichtbaarheid van een late bron tussen voorbereiding en replay; de ongewijzigde echte hoeveelheid-reviewproef blijft verplicht. De runtimewijziging blijft Draft; definitieve versiebump, versiesync, CI en exacte kandidaat-F7 volgen conform de bestaande gates. De restpunten zijn niet gesloten door deze registratie.

### O10 — registratievoorbeeld huishoudnaam (PO-aanvulling)

Feitelijk defect: RegisterPage initialiseert de echte veldwaarde als 'Mijn huishouden'. Voor nieuwe reguliere accounts is dit voortaan uitsluitend een neutraalgrijze placeholder op het lege verplichte veld. De centrale Input en bestaande submit-/trimvalidatie blijven leidend. De al bestaande profiel-/quick-startroute met opgeslagen huishoudnaam en de uitnodigingsroute blijven ongemoeid; geen wijziging aan backend of gebruikersdata. De bestaande registratiecontracttest en L4-01-browserproef controleren lege beginwaarde, eerste teken zonder voorbeeldtekst, leegmaken, verplicht veld en de daadwerkelijk opgeslagen naam. Canonieke styleguide aangepast. Implementatie gereed voor CI; praktijkacceptatie nog open. TEST_LEVEL_PROVISIONAL: L blijft voor de volledige PR gelden.

### O3 / O7 / O6 — gerichte vervolgimplementatie

Een netwerkonderbreking of gateway 502/503/504 tijdens de finale resultaat-POST of de bestaande persoonlijke queue-statusread kon de bevestiging definitief afbreken, ook wanneer opslag al was gecommit. Nu wordt uitsluitend dezelfde idempotente resultaatbevestiging of statusread met begrensde vijfsecondeninterval herhaald binnen dezelfde actieve gebruikers-/huishoudcontext. Echte review-, autorisatie- en runconflicten blijven terminal. AH-herstel wacht zolang aantoonbare live importactiviteit bestaat in plaats van na circa een minuut onterecht te stoppen; zonder bewijs blijft de koppeling onbevestigd en is expliciete hercontrole mogelijk. Geen nieuwe import of nieuwe winkelrun vanuit deze herstelpaden. Alle drie winkelrijen tonen tijdens persoonlijke verwerking dezelfde verwerkingsstatus (O6 deelcorrectie). Gerichte frontendcontracttests toegevoegd voor verloren antwoord, gateway, onleesbaar antwoord, autorisatie, dezelfde run en verkeerde run. CI en integrale praktijkacceptatie nog open; geen claim dat O3/O7/O6 volledig bewezen zijn.

O6 vervolg: alle drie retailers gebruiken nu dezelfde bestaande ImportProgress-presentatie en één functie voor de gemeten historische voorraadbevestiging, met fase, werkelijk aantal, eenheid en percentage wanneer aantoonbaar. Geen gefingeerde percentages, geen andere kleurcomponent en geen nieuw scherm. Ook bij tijdelijk wegvallende verbinding blijft de wachtfase zichtbaar. Gerichte frontendcontracttests toegevoegd voor alle drie renderpaden en onbetrouwbare/ontbrekende metingen. Live viewport-/geen-refresh-bewijs blijft open.


O4/O5 gerichte performance-implementatie: de bestaande achtergrondwerker stelt alleen het dure historische replaydeel van een huishouden uit tijdens een recente, aantoonbaar nog lopende AH-bonoverdracht in hetzelfde proces. Dit vermijdt herhaalde volledige replay op een groeiende bron; overige huishoudens en bestaande herkenningsautoriteit blijven actief. Bij volledige/stagnerende overdracht hervat de bestaande korte retry; proceslokale telemetrie is uitsluitend een planningshint. Geen wijziging aan import-/voorraadbewijs, transactionele veiligheid, gegevens of externe aanvraagparallelisme. Tests toegevoegd voor huishoudenisolatie, stale/afwezige/voltooide metingen en hervatting. Werkelijk effect op de doorlooptijd moet met dezelfde bronset in praktijk worden gemeten; geen onbewezen snelheidsclaim.


### O3 / B1 — kwaliteitsmeting in overeenstemming met gedeeltelijke AH-onboarding

De bestaande M0–M4-meting en M1-waarnemer eisten nog uitsluitend het oude volledige AH-resultaat en konden daardoor een bewezen toegestane gedeeltelijke ontvangst ten onrechte als ontbrekend onboardingcheckpoint beoordelen. Zij lezen nu de bestaande credential-gebonden persoonlijke AH-proof (geen tweede proofautoriteit) en onderscheiden de finale onboardingstatus van de resterende bonkwaliteit. Een gedeeltelijke uitkomst moet overeenkomen met de opgeslagen resultaatstatus én de gemeten scan-/afwijzingsaantallen in de laatste uitkomst; ontbrekende of afwijkende observaties blijven fail-closed. De aantallen gevonden, ontvangen, afgewezen worden per gehashte persoonlijke eigenaar apart gerapporteerd; volledige bronhistorie blijft expliciet niet bewezen. M1 kan ook tijdens automatische overgang na zo'n gedeeltelijke uitkomst worden waargenomen; geen nieuwe browserhold. Oude volledige-proofboolean blijft als compatibel rapportveld, niet als tweede beslisroute. Tests voor M1–M4, ontbrekende proof, mismatch en ongeldige aantallen. Geen bon-, database- of runtimewijziging. De acht echte afwijzingen blijven inhoudelijk te onderzoeken op oorspronkelijke bron/PDF; deze correctie verklaart ze niet als goedgekeurd.


### B2 / B4 / V4 — bestaande bronvergelijking en reviewbewijs uitgebreid

De read-only kwaliteitsmeting vergeleek eerder productfeiten zonder korting op de individuele regel, en controleerde slechts aanwezigheid/herkomst van de aankoopdatum, niet de overeenstemming met de bronkalenderdag. Beide ontbreken nu niet meer. De bestaande gedeelde regelfeitenvergelijker heeft voor digitale bronreplay expliciet de regelkorting; PDF-vergelijking behoudt haar eerdere header/regelkortingsreconciliatie. De aankoopdag wordt vergeleken zonder een niet-beschikbare tijd te verzinnen. Daarnaast gebruikt dezelfde bestaande replay de oorspronkelijke importkwaliteitautoriteit om actuele parserstatus/reviewcategorieën te rapporteren; per provider blijven alle opgeslagen reviewbonnen zichtbaar, ook bij onleesbare bron. Dit is geen hergoedkeuring, parserstatusmutatie of onafhankelijke originele PDF-validatie. Geen versoepeling van financiële controles, geen nieuwe parser, geen gewijzigde bonbestanden. Gerichte tests voor verkeerde kalenderdag, importdefault, gewijzigde regelkorting en behoud PDF-contract. De concrete 63 reviewbonnen en acht afgewezen AH-bonnen blijven pas inhoudelijk te classificeren met hun eigen oorspronkelijke bronbewijs; historische oudere huishoudresultaten niet als actuele waarheid gebruiken.


### V8 / V9 — beginvoorraad apart houden van latere aankopen

De onafhankelijke audit voegde een gedateerde bon buiten het initiële historische venster ten onrechte toe aan de onzekerheden voor de oude beginvoorraad. Daardoor kon een normale latere aankoop een anders controleerbare baseline en de daaropvolgende signed-event-ledger onbewijsbaar maken. De bestaande uitsluitingsredenen worden nu gedeeld tussen de initiële kalender- en baselinecontrole, met behoud van het bestaande verschil voor ongeldige parserstatus. Ondateerbare, onzekere of onbekende bronredenen blijven blokkeren. De bestaande onafhankelijke event-ledgercontrole blijft verplicht voor latere voorraadbewegingen, inclusief handmatige wijzigingen; die controle bewijst op zichzelf niet de oorspronkelijke bron van elke latere aankoop. Gerichte test: twee historische dagen, daarna aankoop en handmatige afboeking; onafhankelijke openingsvoorraad plus latere events, zonder de bestaande writer te wijzigen. Geen gebruikersdata gewijzigd, geen tweede replay-engine. De integrale normale aankoopketen op de definitieve kandidaat blijft open.


### O5 / V6 — bundeling van koopritme-opslag

TEST_LEVEL_PROVISIONAL: L blijft gelden. De bestaande canonieke koopritmeprojectie schreef voor ieder artikel één afzonderlijke UPSERT naar PostgreSQL. Nu worden alle records vooraf gevalideerd en in begrensde groepen van 250 via dezelfde tabel, conflictvoorwaarden, huishoudscope en transactie opgeslagen. Oude per-artikel SQL-write vervangen; geen tweede writer. De berekening, synoniemgroepen, bronfingerprint, vervallen records en het niet herschrijven van identieke waarden blijven ongewijzigd. De bestaande mockcontracten controleren dezelfde waarden en een nieuwe 574-artikelenproef controleert 3 in plaats van 574 UPSERT-opdrachten. De bestaande echte PostgreSQL-regressie blijft leidend voor idempotentie en transactiebewijs. Geen gemeten wall-clock claim, geen datamutatie buiten de normale applicatieroute. Geen integrale opschoning.


### O5 — minder databaseverkeer bij historische voorraadbescherming

TEST_LEVEL_PROVISIONAL: L blijft gelden. De bestaande `_block_existing_business_history` deed bij een ongewijzigd artikel twee afzonderlijke read-roundtrips: vreemde voorraadgebeurtenissen en vreemde voorraadposities. Beide oorspronkelijke household-/artikel-/baseline-predicaten zijn nu samengevoegd in één PostgreSQL-statement met twee EXISTS-controles. De bestaande locks en callers (voorraadwriter en veilig dubbelartikelherstel) blijven staan. Geen negatieve cache, geen gewijzigde voorraadmutatie, geen versoepeling van de handmatige-historieblokkade. Een herhaalde controle leest opnieuw de actuele situatie. De oude afzonderlijke SQL-controles zijn vervangen. Nieuwe gerichte contracttest controleert beide predicaten, scope, één statement en nieuwe uitlezing. De bestaande PostgreSQL-proeven voor correctiebehoud, isolatie en idempotentie blijven verplicht. Bij 1367 afzonderlijke groepen zonder vreemde historie vervallen maximaal 1367 SQL-read-opdrachten in deze fase; werkelijke doorlooptijdwinst nog niet gemeten. Geen integrale opschoning.


### Gerichte CI-reparatie — 13 december 2026

TEST_LEVEL_PROVISIONAL: L blijft gelden. Op fb9a3cf3 waren de rechtstreeks op pull_request gestarte workflows groen, maar drie afzonderlijk door de Draft-router via workflow_dispatch gestarte authorities rood. CI-statuscontrole moet beide events omvatten. Run 49156520118: Lidl-brugcontract verwachtte de oude statische counterLabel zonder fase-eenheid/percentage. Run 49156498265: 205 browserproeven geslaagd, één Lidl-proef verwachtte 31 van 32 bonnen zonder het nieuwe juiste percentage (97%). Run 49156491714: F6-04 registratiehelper vulde de sinds O10 lege verplichte huishoudnaam niet in, waardoor de browser geen registratie-POST deed en de wachttijd verliep. De drie bestaande tests volgen nu het goedgekeurde UI-contract; exacte counter, fase, queue, dashboard-, rollback-, 500/201- en veilige hervattingsasserties blijven behouden. Geen runtimewijziging, geen versiebump op dit tussencontrolepunt, geen testskip of timeoutverhoging. Eerder falende authorities moeten op de nieuwe SHA opnieuw groen worden.


### P1 / O5 — minder databaseverkeer bij historische huishoudartikelidentiteit

TEST_LEVEL_PROVISIONAL: L blijft gelden. In de bestaande receipt-stock-resolver wordt dezelfde transactiegebonden PostgreSQL-advisory-lock per huishouden/winkel/SKU (of nummerloze naam) slechts eenmaal per historische koppelfase aangevraagd; de volgende regels lezen wél opnieuw het actuele identiteitsbewijs en doorlopen de GTIN-/conflict-/classificatiecontroles. De set leeft uitsluitend in de bestaande historische writerpass, niet in een globale cache, en de reguliere Kassa-route blijft ongewijzigd. De bestaande nummerloze mixed-identity-guard is verplaatst naar een gecorreleerde EXISTS binnen dezelfde begrensde bronquery, met identieke scope en uitsluitingen; ontbrekend/afwijkend bewijs blijft fail-closed. De afzonderlijke query is verwijderd, geen tweede resolver. Nummerhoudende SKU's behouden hun variantbeleid. Classificatie blijft op hetzelfde moment toegepast omdat de daaropvolgende doublurebeoordeling de huishoudclassificatie gebruikt. Tests bewaken herhaalde lockaanvraag, actuele conflictcontrole, scope, nieuwe pass, reguliere route en gecombineerde nummerloze query. Geen schemawijziging, nieuwe opslag of dataherstel. Werkelijke tijdwinst nog niet gemeten.


### P2 / O5 — minder herhaalde Catalogusmatching en classificatiereads

TEST_LEVEL_PROVISIONAL: L blijft gelden. De bestaande pass-lokale exacte Catalogusproofcache gebruikte de ongenormaliseerde bonnaam en winkelcode; technisch equivalente tuples vroegen daardoor dezelfde centrale autoriteit opnieuw uit. De sleutel gebruikt nu de al bestaande centrale tuple-normalisatie, inclusief de bestaande Lidl-bronadapter. Winkel en ruwe barcode blijven apart; dit verandert geen private artikelidentiteit, geen GTIN-bewijs en geen centrale matchregels. De bestaande cache wordt niet uitgebreid naar andere transacties of herkenningspasses. Daarnaast hergebruik van de reeds onder FOR UPDATE geselecteerde actuele huishoudartikelrij binnen dezelfde private canonieke verbruiksclassificatieschrijver. De huishoudwaarde en centrale beslissing blijven afzonderlijke kolommen; artikel-ID, huishouden, verwachte toestand, herkomst, versie en audit worden behouden. De handmatige route blijft zelf de actuele artikelrij vergrendelen. Geen tweede classificatieschrijver, geen globale cache of nieuw schema. Tests bewaken equivalente centrale tuples, afwijkende naam/code/winkel/barcode, nieuwe pass, idempotentie en latere gewijzigde centrale beslissing. Werkelijke tijdwinst en definitieve kandidaatvalidatie open.


### P3 / O5 — minder databaseverkeer bij historische beginvoorraad

TEST_LEVEL_PROVISIONAL: L blijft gelden. De bestaande automatische beginvoorraadschrijver schreef voor iedere nieuwe baseline eerst het voorraad-event en daarna de baselineverwijzing met twee afzonderlijke SQL-opdrachten. Die zijn nu één afhankelijke PostgreSQL-opdracht met INSERT RETURNING; de baseline verwijst naar de daadwerkelijk ingevoegde eventrij en het resultaat wordt gecontroleerd. De oude afzonderlijke eventhelper vervalt. Voor een positieve voorraad blijft dezelfde canonieke aankoopwriter vooraf verplicht; voor nulvoorraad ontstaat nog steeds alleen het event en de baseline. Binnen een bewezen synoniemcomponent worden actieve huishoudartikelen in dezelfde vaste ID-volgorde in één FOR UPDATE gelezen; bij ontbrekend lid blijft de hele groep overgeslagen. De losse lockhelper voor expiratie delegeert aan dezelfde query. Geen nieuwe writer, geen schemawijziging, geen verslapping van actuele voorraad-, historie-, bron-, huishoud- of classificatiecontroles. De algemene locationless schemaguard blijft volledig intact: de bestaande runtimecontracttest toont dat het exacte indexpredicaat door Alembic wordt bewaakt, zodat een blind gecachte guard niet veilig is. De eerdere volledige bronpreflight en eindcontrole blijven eveneens intact. Gerichte tests voor positieve/nulbaseline, één gekoppelde write en gescopeerde groepslock toegevoegd; bestaande echte PostgreSQL-regressie blijft leidend voor rollback en idempotentie. Bij 1367 nieuw aan te maken baselines vervallen 1367 afzonderlijke SQL-opdrachten voor event/baselineregistratie. Geen gemeten wall-clock claim.


### P4 / O4 — bronleesversnelling Jumbo en Lidl

TEST_LEVEL_PROVISIONAL: L blijft gelden. Zie het aangevulde bestaande retailer-resume-contract. Automatische Jumbo-detaillezing maximaal twee gelijktijdige read-only GraphQL-queries per bestaande groep; volgorde, individuele validatie en duurzame sequentiële batch-ACK behouden. Bij detailfout beide lezingen afwachten, geen nieuwe groep of succesvolle batch/voltooiing. Bestaande browser-mock uitgebreid met begrensde gelijktijdigheid, volgorde en foutpad. Lidl-historielijst gebruikt dezelfde bestaande event-driven wachtfunctie als bondetail in plaats van de verplichte eerste 250ms-sleep; oude sleephelper verwijderd. Broncontract test deadline, bestaande volledigheidscontrole en hergebruik. AH niet verder gewijzigd: bestaande tokenrotatie, originele PDF, veilige herstelroute en volledige lijst blijven nodig. Geen gemeten wall-clock winst, geen bewezen AH-versnelling in dit controlepunt; native en echte winkels nog te valideren.


### P5 / O4–O5 — reproduceerbare fase- en praktijkmeting

TEST_LEVEL_PROVISIONAL: L blijft gelden. P4 broncontracten op 030e8177 zijn groen: winkelkoppelingen-run 49162446827 en Jumbo-run 49162422048, inclusief JUMBO_BOUNDED_DETAIL_READS_GREEN. Dit bewijst functionele begrenzing, niet echte retailerlatentie. De bestaande importactiviteitsobserver verzamelt nu cumulatieve monotone fase-intervallen (herhaalde voortgangspolls resetten geen timer) en rapporteert uitsluitend vaste soort/fase, seconden, getelde werkpogingen of maximaal waargenomen voortgang en returned/interrupted/observed in de bestaande backendlog. AH bondetaillezing inclusief originele PDF en de normale ingest inclusief noodzakelijke fallback afzonderlijk getimed; Jumbo/Lidl bestaande queueclaim tot durable afronding of fout afzonderlijk getimed; historische duplicaatbeoordeling en classificatie afzonderlijk naast de bestaande omvattende replayfase getimed. Geen ID, naam, token, broninhoud, API-wijziging of extra databaseaanvraag. De timings zijn informatief, niet autoritatief voor succes; geneste fasen overlappen en worden niet opgeteld als totale looptijd. Geen globale cache of nieuw opslag-/schedulermechanisme. Gerichte tests gebruiken een deterministische klok en bestaande importmocks voor werkelijk gemeten intervallen, herhaalde fases, foutpad en privacy. Nog niet bewezen: echte bronontvangsttijd Jumbo/Lidl vanaf browser, volledige onboardingduur per eigenaar en vergelijkbare voor/na wall-clock op dezelfde bronset/runtime. Meet dit in een geïsoleerde nieuwe praktijkproef met de bestaande M0–M4 kwaliteitsmeting, plus gefilterde timinglog en begin/eindmoment per winkel; geen herimport of verwijdering van bestaand huishouden om een benchmark te forceren. P5 blijft open tot die praktijkproef en definitieve kwaliteitscontrole.

P5 logaflevering: de normale Docker-start gebruikt `uvicorn app.session_entrypoint:app` met de standaard Uvicorn-logconfiguratie. De nieuwe allowlisted timingrecords gebruiken daarom dezelfde bestaande `uvicorn.error`-INFO-route als andere runtime-informatie; geen wijziging van globale loggingconfiguratie of logniveau. De testasserties volgen dat logkanaal. Werkelijke logaflevering op de PO-kandidaat blijft onderdeel van de praktijkproef.

### B1–B4 / A1 / V1 — bestaande-huishoudendiagnose en betrouwbaar datumbewijs

TEST_LEVEL_PROVISIONAL: L blijft gelden. De bestaande kwaliteitsmeting kon de eerdere praktijk A met drie actieve leden niet inspecteren vanwege de bewuste M0–M4-isolatiegrens. Een afzonderlijk A-meetmoment in dezelfde read-only reader gebruikt dezelfde bronhash-/financiële-/voorraadaudit, bestaande persoonlijke AH-uitkomsten, de bestaande originele-PDF-reviewvergelijking (aggregate-only) en de bestaande canonieke historische identiteitobservatie. Het A-rapport kan nooit als M0–M4 of volledige acceptatie gelden; geen tweede parser, voorraadwriter of autorisatie. De oude keuzeroute wordt hergebruikt met een extra A-optie, kandidaat- en runtimebroncontrole, geen startup. De bestaande SKU-conflictteller splitst nu per winkel en waargenomen enkelvoudige/meervoudige/ontbrekende huishoudkoppeling uit; geen identiteit bewezen door gelijke nummers of naam. De onafhankelijke voorraad-audit controleert geldige kalenderdatum en import-default vóór periodeuitsluiting, zodat een onzekere fysieke aankoop niet onterecht als buiten de periode wordt behandeld; uitgesloten verwijderde/financiële/dubbele regels blijven uitgesloten. Tests voor dagbewijs, aparte meetfase en conflictobservaties toegevoegd. De 8 werkelijk afgewezen AH-bonnen kunnen zonder originele bron/PDF niet inhoudelijk worden herleid; alleen opgeslagen laatste uitkomsten en bewijs beschikbaar. De 63 reviewbonnen en 21 conflicten worden niet op basis van tellingen gerepareerd. Geen echte data gewijzigd. Praktijk A en M0–M4, bronkwaliteit en exacte eindkandidaat blijven open.

### Correctie auditrapportage vóór lokale uitgifte

Op a4377f4d faalden kassabonketen-run 49165700838 en PR732 PostgreSQL-run 49165700812 in dezelfde bestaande `_prove_pr732_independent_readonly_audit`-assertie. De A-diagnose had datumredenen achter niet-fysieke regels geplaatst; hierdoor veranderden de twee bestaande rapportagecategorieën. De eerdere rapportagevolgorde is hersteld zonder de geldige kalenderdatum- en import-default-bewijscontrole terug te draaien. De bestaande asserties blijven intact; de echte PostgreSQL-fixture bewijst aanvullend dat een gekoppelde fysieke aankoop met een import-default datum op de cutoff onzeker blijft. Geen runtime-voorraadwriter, voorraadgegevens of parser gewijzigd. Nieuwe SHA vereist nieuwe CI en nieuwe exact-kandidaatgebonden lokale uitgifte. Geen verdere inhoudelijke wijzigingen tijdens de aangeboden PO-proef zonder concrete bevinding.


### Datakwaliteit stap 1 — identiteit en kalender buiten voorraadreferentieperiode

TEST_LEVEL_PROVISIONAL: L. Gerichte read-only praktijkdiagnose 15 december: 707 fysieke regels op 53 bewaarde AH-bonnen vallen vóór de bestaande voorraadreferentieperiode, geen actuele boekingen. De bestaande historische artikelresolver en begrensde huishoudgebonden source-selectie verwerken nu ook oudere digitale regels; de stock replay blijft strikt binnen de oorspronkelijke periode. De canonieke cadanswriter gebruikt aanvullend de oudere betrouwbare gekoppelde aankoopdagen en eigen bronfingerprint, nooit de oudere hoeveelheid voor voorraad. Onafhankelijke audit onderscheidt kalender en voorraad. Geen nieuwe writer, geen schemawijziging, geen wijziging aan onboarding of productiegegevens. Synthetische tests controleren oudere koppeling zonder voorraad, latere herhaalaankoop en idempotentie. Live herstel blijft te meten.


### Datakwaliteit stap 2 — AH ontbrekend artikelnummer en gratis campagnebewijs

TEST_LEVEL_PROVISIONAL: L. De praktijkdiagnose toont vier verschillende labels bij AH-code 0; dat is geen bewijs van één product, noch van vier fysieke producten. De bestaande AH-normalisatie projecteert een nulcode niet meer als SKU; het originele envelope blijft behouden. Exacte bekende gratis campagnelabels worden uitsluitend bij nulcode, geen barcode en aantoonbaar nulbedrag zonder tegenstrijdige financiële observatie als metadata geclassificeerd. Ambigue gratis nulcode-regels blijven unknown en review; normale positieve fysieke bedragen blijven beoordeelbaar volgens de nummerloze identiteitroute. Betaalde exact herkenbare koopzegels blijven financiële loyaltyregels en worden niet dubbel geteld met het headerbedrag. De bestaande loyalty-transactieservice respecteert metadata/unknown. Geen automatische herclassificatie, unlink, voorraadverwijdering of merge van bestaande artikelen: het bronbewijs (bedragen, bronrol, events en handmatige wijzigingen) per bestaande nulcoderegel moet eerst onafhankelijk worden vastgesteld. Geen wijzigingen aan onboarding. Gerichte normalisatieproeven toegevoegd; praktijkherstel nog open.


### Stap 2 — bronbevestigd historisch campagneherstel

TEST_LEVEL_PROVISIONAL: L. Zes bonregels voor bekende gratis campagnenamen hebben alleen automatische beginvoorraad. MINI blijft onbewezen. Bestaande historische writer herclassificeert uitsluitend hash-gecontroleerde oorspronkelijke nulcode-campagneregels met overeenkomende volledige campagne-naam/hoeveelheid-multiset. Gebruikerscorrecties, goedkeuring, Catalogusclaim, actuele voorraadmutaties of Uitpakken-referenties blokkeren deze route. Dezelfde replay trekt alleen de eigen intacte baseline in. Bronbestand, geldbedrag, oorspronkelijke code en huishoudartikelrecord blijven bewaard; afzonderlijke veilige archivering nog niet geïmplementeerd. PostgreSQL-proef controleert bronbehoud, afgeleide rol, baseline, behoud normale voorraad, ongewijzigd gedrag bij hashconflict/gebruikersvalidatie en herhaling. Geen lokale gebruikersdata of identifiers in Git.


### Stap 5L — artikelkorting met onafhankelijk bonbewijs

TEST_LEVEL_PROVISIONAL: L. Voor gescheiden AH-kortingsblokken mogen uitsluitend
hash-gebonden oorspronkelijke PDF-observaties (B/BB-markering, exact productbedrag
en aantal, unieke regelkandidaat, overeenstemmende kortingsdetails en totaal) een
brutoregelkorting opleveren. Een afzonderlijke boncorrectie bevat alleen het
niet-toegewezen restant. Afgekorte namen dienen uitsluitend voor koppeling binnen
dezelfde bon, nooit als product- of huishoudartikelidentiteit. Geen nabijheids-
fallback, dubbel aftrekken of prijsverdeling bij ambigue bundels. De bestaande
normalizer en historische replay worden hergebruikt. Historisch herstel wijzigt
uitsluitend bewezen kortingsvelden van ongecontroleerde, niet verwerkte bonnen;
bron, regel-ID, matches, voorraad en oorspronkelijke importobservatie blijven
behouden. De bestaande Uitpakken-projectie neemt bewezen netto bedragen over.
Onzeker bewijs en andere aanbieders blijven buiten deze herstelroute. De
praktijkmeting van deze kandidaat en de bredere kortingsaudit blijven vereist.


### Stap 5L — geprioriteerde kortingsnaamherkenning en bewijsregister

TEST_LEVEL_PROVISIONAL: L. De binnen één originele AH-bon bewezen B/BB-kandidaten
worden eerst op exacte genormaliseerde naam, dan op bewezen kortingsnaamvariant,
daarna op deelnaam, aaneengesloten initialen met behouden woord, volledige
betekenisdragende token en ten slotte aaneengesloten tekst beoordeeld.
Wederzijds unieke hoogste relaties worden eerst toegekend; gelijke sterke
kandidaten worden niet via volgorde of restverdeling beslist. Conflicterende
numerieke varianten krijgen geen fuzzy match. Het nieuwe huishoud- en
winkelgebonden bewijsregister leert uitsluitend van één gemarkeerde fysieke
regel tegenover één kortingsregel van dezelfde categorie, met de bestaande
volledige bron- en geldcontrole. Twee afzonderlijke externe bon-ID's en
brondigests met dezelfde exacte winkelcode en bronnaam zijn vereist; elk
conflict verhindert hergebruik. Geen zelflering uit fuzzy of onthouden matches.
Geen nieuwe huishoud- of Catalogus-identiteit, geen cross-household inzage.
De vorige rode minimale scannercheck wordt hersteld door de volledige
autorisatieproef in de bestaande PostgreSQL-proef onder te brengen, zonder
verzwakking van de test. De migratiecheck valideert beide nieuwe registers als
uitbreiding, niet als wijziging aan de onveranderlijke baseline. Nog niet
gevalideerd in praktijk; geen automatische merge of release.

### Afrondingscontrole A4 / A6 / A8 (17 december 2026)

TEST_LEVEL_PROVISIONAL: L blijft gelden voor de volledige PR. Dit is een
technisch controlepunt, geen nieuw PO-besluit of functionele acceptatie.

**A4 — artikelvarianten.** Behoud de bestaande Identificeren-/Matchen-route en
exacte bronidentiteitsbevestiging. Routeringsbewijs is geen bevestiging van
identiteit of verpakking. De bevoegde actor beoordeelt iedere variant op de
oorspronkelijke productinformatie; bij onvoldoende bewijs blijft de variant
apart. De bestaande post-commit historische herkenning/replay blijft de enige
herstelroute. Acceptatie: exacte bevestigde tuple, behoud bronregels en
Catalogusanker, veilige huishoudidentiteit of expliciet behouden onderscheid,
geen verloren of dubbel geboekte aankoop, voorraad en ritme herberekend en
onafhankelijk gecontroleerd. Geen handmatige SQL, product-specifieke regels of
automatische samenvoeging. Werkelijke actorbevestiging en doorwerking blijven open.

**A6 — ontwerpvoorstel voor actuele uitsluitend financiële verzilveringsbonnen
(nog niet geïmplementeerd; afzonderlijke functionele keuze).** De bestaande
read-only no-action-proof is een noodzakelijke voorwaarde, geen goedkeuring.
Voorgestelde gebruikersroute: een expliciete actie 'Financieel afhandelen' in
het bestaande Kassa-detail, alleen voor een actuele bon met opnieuw bewezen
volledige financiële settlement. De bon verdwijnt daarna uit de actieve
werklijst maar blijft raadpleegbaar met oorspronkelijke bron, technische
reviewstatus en afzonderlijk zichtbaar afhandelingsbewijs. Geen fictieve
approved_at, parse_status-wijziging, archive/delete als substituut,
aankoopbatch, voorraadmutatie of extra spaartegoedtransactie.

De nog te realiseren lifecycle-authority moet duurzaam en huishoudgebonden
vastleggen wie wanneer welke exacte bronversie afhandelde; dezelfde
Kassa-autorisatie, objectownership, receipt-lock en bestaande volledige
settlement-proof opnieuw controleren vóór iedere write. Herhaalde actie is
idempotent; gewijzigd/ontbrekend bewijs, historische/legacy-onzekere scope,
fysieke regels, downstream-conflict en onbevoegde actor blokkeren. Een
herimport of bronwijziging mag een oude afhandeling niet stilzwijgend op nieuw
bewijs toepassen. Desktop, mobiel, paginatie, tellers en historie lezen dezelfde
lifecycle-authority; de gewone status-SSOT en aankooppoort blijven intact.
Beoordeel bestaande lifecycle-opslag en auditmogelijkheden vóór schema-/API-
keuze; geen tweede concurrerende bonstatusautoriteit. Vereiste regressies:
positieve actuele case, herhaling, concurrente goedkeuring/herimport, gewijzigde
bron, rollback, andere huishoudens/rollen, gemengde bon en historische case,
ongewijzigde parserreview/bron/financiële ledger/voorraad, desktop/mobiele
werklijst en historie. Dit voorstel sluit A6 niet; expliciete functionele
acceptatie en implementatiebewijs zijn nog nodig.

**A8 — diagnose van de samengestelde voorraadvingerafdruk.** De bestaande
fase-A-reader rapporteert aanvullend per reeds gelezen tabel het aantal rijen
en één SHA-256 van dezelfde gesorteerde rijhashes. De oude totale fingerprint
en M0–M4-contracten blijven ongewijzigd. Geen extra query, datawriter,
migratie, ruwe rijhashes of identifiers in deze uitbreiding. Hiermee kan een
volgende vergelijking de gewijzigde tabel aanwijzen, ook bij identieke
aantallen. Een tabelhash verklaart geen individuele kolom of inhoudelijke
voorraadfout. Oudere rapporten zonder componenthashes kunnen niet
retrospectief worden ontleed; die beperking blijft expliciet. De bestaande
onafhankelijke voorraad- en ritmecontrole blijft leidend. Alleen diagnose en
test gewijzigd; geen gebruikerszichtbare runtimewijziging of versiebump op
dit tussencontrolepunt.

### A6 — afzonderlijke backendbasis voor financiële afhandeling

TEST_LEVEL_PROVISIONAL: L. Nieuwe Alembic-opslag en een interne,
transactiegebonden lifecycle-writer voor een bewezen actuele uitsluitend
financiële bon. Geen endpoint of gebruikersactie aangesloten in deze stap.
De toekomstige caller moet actor en huishouden afleiden uit de bestaande
Kassa-autorisatie. Lock op bon, bron en bestaande regels; opnieuw bestaande
settlement-proof, actuele cutover en een SHA-256 van exacte opgeslagen
bon-/bron-/regelversie. Alleen een append van afhandelingsbewijs met actor
en tijdstip; idempotente unieke sleutel per bronversie. Bij gewijzigd
bronbewijs geen hergebruik. Geen approval-, status-, voorraad- of
spaartegoedmutatie. Schema-inventaris en gerichte synthetische tests
aangepast; echte PostgreSQL- en concurrencyproeven, autorisatieroute,
desktop/mobiel, paginatie/tellers/historie en reimportintegratie blijven open.
Geen vrijgave of claim van volledige A6-implementatie.

### A6 — aansluiting Kassa en afzonderlijke raadpleeglijst

TEST_LEVEL_PROVISIONAL: L. De nieuwe POST financial-disposition gebruikt
de bestaande receipt-write-context (admin/lid, objectownership, actieve
huishoudcontext en actor uit sessie), niet de gewone approval. Detail
toont can_handle uitsluitend na bestaand exact bronbewijs, actuele cutover
en ontbrekende geldige afhandeling. Dezelfde versie-/bewijsreader
partitioneert de desktop-/mobiele paginatie, legacy-inbox en dashboardteller;
alleen eerder geregistreerde kandidaten met overeenkomende opgeslagen
bronversie worden opnieuw tegen originele bron/PDF en downstream-absence
gecontroleerd. Bij ontbrekend of veranderd bewijs geen uitsluiting uit Kassa.
De financiële raadpleeglijst gebruikt dezelfde page-route met afzonderlijke
selectie, geen initialisatie/auto-approval. Desktop en mobiel gebruiken
bestaande Button, tabel-/kaart- en paginatiepatronen; bulkacties uitgeschakeld
voor de raadpleeglijst, detail alleen raadplegen. Geen nieuwe statuskleur,
geen tweede bonstatus, geen approval-, aankoop-, voorraad- of spaartegoedwrite.
Gerichte unit- en broncontracttests toegevoegd. Echte PostgreSQL-concurrency,
household/session- en browseracceptatie, performance met veel afgehandelde
bonnen en gewijzigde bron, herimport en overige CI blijven te bewijzen.
STYLEGUIDE_REASON: bestaand Button-, tabel-, kaart-, feedback- en detailpatroon;
geen nieuw component, kleur of lay-outstandaard.

### A6 — gerichte CI-reparaties (17 december 2026)

- R1: de nieuwe optionele queryparameter financieel afgehandeld gebruikte
  een truthy FastAPI Query-object als Python-default bij rechtstreekse
  aanroep. Gebruik Annotated met echte False-default; HTTP blijft een
  gevalideerde boolean. De bestaande PostgreSQL-proef vergelijkt impliciete
  en expliciete actieve selectie en controleert de lege financiële lijst.
- R2: verwijder uitsluitend de extra mobiele terugknop in financieel detail;
  de bestaande gedeelde back-eventhandler blijft leidend. Broncontract borgt
  geen extra knop en behoud van de eventlistener.
- Geen gewijzigde afhandelingssemantiek, schema, voorraad- of bonmutatie.
  Versie 1.12.543. Eerder falende kassabonketen, PR732 PostgreSQL en frontend
  regressie moeten opnieuw groen zijn op deze kandidaat. Positieve A6-proef
  met echte PostgreSQL en functionele acceptatie blijven afzonderlijk open.
STYLEGUIDE_REASON: herstel van de bestaande gedeelde mobiele navigatiestandaard.

### A6 — positieve en negatieve PostgreSQL-praktijkproef

Uitbreiding van de bestaande geïsoleerde DML-only historische bonketenproef,
zonder nieuwe CI-workflow, migratie of runtimeversie. De bestaande synthetische
AH-importfixture wordt uitgevoerd voor legacy, historisch en actueel. De
originele PDF-bytes, hash, opgeslagen regels, bronreconciliatie en SQL-writer
worden daadwerkelijk gebruikt; de synthetische PDF-tekst en parserkop worden
op de bestaande parsergrens aangeboden. De geregistreerde afhandelingsroute,
objectlookup, rolcontrole, actieve/financiële Kassa-paginatie, idempotentie,
rollback, afwijzing gewone approval en gewijzigde bron/regel worden getoetst.
De sessieautoriteit is een fixture, geen echte browserlogin. Alle kolommen van
de relevante bon-, artikel-, voorraad-, aankoop- en spaarzegeltabellen moeten
ongewijzigd blijven bij afhandeling; alleen een dispositionrecord mag ontstaan.
De bestaande buitenste PostgreSQL-transactie wordt altijd teruggedraaid.
Geen testresultaatclaim vóór groene CI. Echte parallelle transacties,
volledige HTTP-sessie/browser-/dashboardacceptatie en echte PDF-parserdekking
blijven afzonderlijk te bewijzen; deze proef simuleert geen gebruikersdata.

Run 50102110299 op 1e4d4f90: legacy-, historische en actuele A6-proef
plus transactie-rollback gaven alle succesmarkers. De workflow faalde bij
de bestaande exacte grep-controle omdat de oorspronkelijke marker een scope
als suffix had gekregen. Herstel de ongewijzigde exacte marker pas nadat
alle drie scopes succesvol terugkeren; behoud de afzonderlijke markers en
alle assertions. Geen wijziging aan de workflow, runtime of versie. De
betrokken CI-authority moet op de nieuwe kandidaat nog groen worden.

### A6 — echte gelijktijdige PostgreSQL-transacties

De bestaande PR732-authority krijgt een afzonderlijke CI-only stap op dezelfde
wegwerpservice (geen nieuwe workflow). De huidige synthetische AH-importfixture
wordt uitsluitend in deze expliciete modus gecommit om twee onafhankelijke
runtimeverbindingen zicht op dezelfde nieuwe bon te geven. De mode weigert
andere workflow, ontbrekende opt-in, migratiecredentials en afwijkende runtime
verbinding; de gewone rollback-only proef blijft ongewijzigd. De proef observeert
pg_blocking_pids voordat de eerste transactie commit: twee gelijktijdige writers
moeten precies één afhandeling geven; een concurrerende wijziging van de
bonregel moet een wachtende writer met 409 afwijzen en de bestaande afhandeling
ongeldig maken. Alle overige domeinrijen en bronbestanden blijven gelijk.
Geen delete/reset/migratie, geen lokale database; de CI-service vervalt na de job.
PDF-tekst/parserkop blijven synthetisch; echte HTTP-sessie, browseracceptatie en
andere racevormen zijn niet door deze proef bewezen. Geen runtimeversiebump.
Beide nieuwe exacte succesmarkers zijn verplicht; resultaat op kandidaat open.

### A6 — praktijkbevinding financiële raadpleeglijst (17 december)

De PO zag een gewone actuele AH-bon ook in de raadpleeglijst. De desktop
focus-handler hield de oude loadReceipts-closure vast; dit is een aantoonbare
fout, maar de precieze requestvolgorde van de PO is niet opgenomen. Hergebruik
dezelfde paginaroute en bestaande statusauthority. Focus leest de actuele
loader, omschakelen invalideert oude requests onmiddellijk en wist selectie,
detail, tellers en preview. Desktop en mobiel weigeren rijen waarvan de
server-bevestigde financieel-afgehandeld-flag niet bij de lijst past.
De raadpleeglijst verbergt import/scan, bulkmutaties, selectie en technische
statustellers; toont het aantal gevonden afgehandelde bonnen en lege-/laad-/
foutmelding. Geen wijziging aan bronbewijs, voorraad of database. Bestaande
Playwright-suite aangevuld met desktop- en mobiele browserproef met API-fixture,
inclusief vertraagde oude actieve response en focusverversing op desktop.
Werkelijke PO-runtime en positieve browserafhandeling blijven open.
STYLEGUIDE_REASON: bestaande Button, tabel, mobiele kaarten, feedback en navigatie;
geen nieuw designpatroon. Versie 1.12.544.

### Mobiel Dashboard — vaste titelbalk en actiebalk (17 december)

PO-praktijkbevinding Android op e04c900b: beide centrale balken verdwijnen
bij scrollen. De bestaande centrale header en actiebalk zijn al sticky/fixed
gedeclareerd, maar het Dashboard gebruikte document-scroll en een eigen
min-height plus twee onderruimte-reserveringen. De feitelijke Android-WebView
scrollvolgorde is niet opgenomen. Beperk de correctie tot de bestaande
mobiele Dashboard-root in MobileAppChrome: viewport-hoge grid met beide
bestaande balken als eigen rij; alleen de Dashboard-inhoud scrollt.
Behoud safe-area, bestaande navigatie, feedback, kleur, actieknoppen en
overige route-layouts. Geen nieuwe component, platformafhankelijke route,
backend-, schema- of datawijziging. Browserproef in de bestaande frontend-suite
meet daadwerkelijk scrollbereik, balkposities en bereikbaarheid van Meer.
Echte Android-praktijkacceptatie blijft vereist. Versie 1.12.545.
STYLEGUIDE_REASON: herstel van de bestaande vaste mobiele header/actiebalk,
geen afwijkend designpatroon.

### A6 — deterministische focusverversing na lijstwisseling (17 december)

Op e04c900b en 4e1dd76c mislukte dezelfde desktopbrowserproef eerst op
waitForResponse en slaagde zij na retry; de mobiele proef slaagde direct.
De gedeelde boolean hield een oude actieve focusverversing bezet terwijl de
financiële raadpleeglijst al was geladen. De test liet de oude response los
vlak vóór de nieuwe focus: de afloopvolgorde bepaalde of focus werd genegeerd.
Herstel uitsluitend in de bestaande desktopfocus-handler: een refresh-token
bezit de guard; lijstwisseling en effect-cleanup maken het oude bezit ongeldig;
alleen de eigenaar mag de guard vrijgeven. De bestaande requestvolgorde- en
lijstpartitiecontroles blijven ongewijzigd. De regressie houdt de oude actieve
response bewust vast totdat de nieuwe financiële focusresponse is ontvangen;
daarna wordt ook de oude response geobserveerd, en blijft de gewone bon buiten
de financiële lijst. Geen timeoutverhoging, extra retry, native-/dashboard-,
backend-, schema- of datawijziging. Versie 1.12.546; TEST_LEVEL_PROVISIONAL: L
voor de integrale PR blijft gelden. Exacte kandidaatvalidatie nog open.

### Mobiel Dashboard — PO-herbeoordeling Android (17 december)

PO-screenshot op Android na APK 1.12.546: titelbalk niet zichtbaar na scroll,
grafieken, productfamilielegenda en actiebalk vallen rechts buiten het scherm.
Horizontale scrollbar zichtbaar. Praktijkacceptatie negatief. De APK bevat
alleen de native launcher/retailerbridge; de gewone website wordt via de
gekozen HTTPS-origin geladen (packaging/mobile-inhuis-app/README.md).
De op de telefoon geladen serverversie is niet vastgesteld; een nieuwe APK
is geen bewijs van een nieuwe frontend. Eerst dezelfde kandidaat op de
bedoelde testserver starten via de canonieke PO-startroute en de versie daar
verifiëren. Geen productie- of serveromschakeling op basis van deze aanname.

De eerdere grid had geen expliciete begrensde kolom; de dashboard-inner en
de legenda hadden eveneens intrinsieke minimumkolommen. Een lange echte
productfamilienaam kan de beschikbare breedte overschrijden. Behoud centrale
header, bestaande hoogte/iconen en navigatie; begrens de gridkolommen en
laat alle legendatekst omlopen met vaste kleurswatch. Verwijder uitsluitend
op dit dashboard de legacy knopshadow die Meer afwijkend kadert.
De eerdere lege API-fixture wordt vervangen door gevulde grafieken en lange
productfamilies bij 320 en 390 CSS-pixels met mobiele Chromium-emulatie.
Controleer horizontale overflow, volledige breedte van beide balken, hoogte
van de actiebalk, interne scroll, legenda en Meer. Geen wijziging aan
native bridge, router, database of voorraad. Versie 1.12.547.
STYLEGUIDE_REASON: behoud bestaande vaste balken en standaard icoonhoogte;
Meer ongekaderd zoals vastgelegd. Werkelijke Android-acceptatie blijft open.

### A4 — oudere digitale bonregels bij bewezen huishoudartikelherstel (18 december)

De lokale read-only diagnose bewijst een bevestigde exacte centrale identiteit
voor twee bonlabels, maar de oudere verwijzingen vallen buiten de initiële
voorraadreferentieperiode. De bestaande kandidaatselectie gebruikte daarvoor
`_HISTORICAL_AUTO_SOURCE_SQL`, terwijl artikelhistorie en koopritme bewust
`_HISTORICAL_ARTICLE_SOURCE_SQL` gebruiken. Hergebruik de laatste ook in de
exacte tuple-kandidaatselectie. Behoud alle exacte bron-, hoeveelheids-,
all-reference-, instellingen-, onbekende referentie-, event- en baselineveto's.
Actuele, ongedateerde, verwijderde en onbewezen verwijzingen blijven blokkeren.
Geen verruiming van de voorraadperiode, geen extra writer, geen schemawijziging.
De bestaande synthetische PostgreSQL-proef controleert een oudere aankoop van
99 stuks en een recente aankoop van 2 stuks: na latere bevestiging één actief
huishoudanker, twee aankoopdagen, uitsluitend 2 stuks beginvoorraad, behoud
van bonfeiten, actuele/onbevestigde referentieveto's en idempotentie. De
lokale diagnose bewijst de bronselectieblokkade, niet dat alle vervolgguards
zullen slagen. Geen lokale gebruikersdata in Git. Versie 1.12.548;
TEST_LEVEL_PROVISIONAL: L. PostgreSQL- en lokale praktijkacceptatie nog open.


### AH — statusherstel na afgeronde lege synchronisatie en A6 HTTP/browsertoets

Een praktijkcontrole toont een eerdere `sync_unavailable` met een latere
credential-`last_sync_at` voor beide persoonlijke koppelingen. De reguliere
sync raakt deze laatste tijd pas aan in de afronding (touch/mark), niet bij de
bronlijst of tokenopslag. De bestaande outcome-upsert behoudt opzettelijk een
eerdere betekenisvolle importuitslag bij een lege scan, maar behield daardoor
ook een eerdere uitsluitend pre-importfout. De initiële externe oorzaak is
niet bewaard en wordt niet achteraf ingevuld. Verwijder uitsluitend deze
verouderde foutstatus na een volledig verantwoorde, afgeronde lege scan met
nul nieuwe/verwerkte/mislukte bonnen, gelijke gevonden/bekende aantallen en
lege resultaat-/foutlijsten. Bescherm de bestaande persoonlijke scope,
laat partial/bonfouten, onbekende fouten en eerdere backfill-evidence intact;
geen wijzigingen aan de synchronisatie, bronbonnen, sessieherstel, voorraad
of schema. Nieuwe achtergrondfouten verkrijgen naast de bestaande veilige
foutcategorie een allowlisted sessie-/lijstfase en transportcategorie, nooit
providertekst, URL, credentials of persoonsgegevens. Werkelijke
PostgreSQL-proef behoudt betekenisvolle partial-uitslagen en andere eigenaars.

A6: voeg aan de reeds geïsoleerde PR732 CI-service een afzonderlijke positieve
HTTP-proef toe met synthetische bronbon, echte PostgreSQL-verbindingen,
bestaande tokenresolver (fixture gebruikerscache), canonieke DB-lidmaatschappen,
echte read-only detailroute en beide Kassa-lijsten. Viewer, onbevoegd en andere
huishoudens blokkeren; lid handelt af, admin herhaalt idempotent; overige
domeinrijen en bronbestanden blijven gelijk. De parsergrens blijft synthetisch.
Voeg aan de bestaande Kassa-browserregressies de daadwerkelijke desktop- en
mobiele afhandelingsactie en read-only raadpleegdetail toe met API-fixture.
Geen productiewijziging, geen echte winkelbron of daadwerkelijke PO-acceptatie
geclaimd. Werkelijke financiële afhandeling van een geschikte actuele bon
in de PO-runtime is nog onbewezen; uitsluitend historische verzilveringsbonnen
mogen niet worden heropend om deze proef te forceren. Versie 1.12.549; CI-bewijs
op de kandidaat volgt. TEST_LEVEL_PROVISIONAL: L blijft gelden.

### Jumbo — negatieve bronregels bij onboarding genodigde

TEST_LEVEL_PROVISIONAL: L blijft gelden. De praktijkproef op 1.12.550
toonde HTTP 422 bij staging door de bestaande negatieve-productprijscontrole;
de afgewezen bronregel is niet duurzaam opgeslagen en de concrete labelsoort
is daarom niet bewezen. De browseradapter herkende alleen letterlijk
STATIEGELD, terwijl de canonieke bonclassifier ook statiegeldretour, emballage
en fust herkent. Breng deze bestaande financiële herkenning in lijn vóór de
afgeleide Jumbo-headerbedragen, behoud signed bedragen en toets negatieve
statiegeldregels onafhankelijk met de bestaande serverclassifier. Expliciete
prijsvoordeel-/prijsverlaginglabels krijgen alleen bij een negatief bedrag
de bestaande kortingstypering. Onbekende negatieve productregels blijven
fail-closed met datum, begrensd bronlabel en bedrag in de bestaande gebruikersmelding;
geen opname als korting of fysieke voorraad op basis van het teken of de P-vlag.
Geen wijziging aan bestaande batches, ontvangst-/voltooiingsbewijs, AH, Lidl,
database, voorraadwriter of autorisatie. Synthetische browser- en backendcontracten
controleren financiële aansluiting, negatieve bronbedragen, voorraadeligible,
misclassificatie en batch-veto. Werkelijke bronregel en succesvolle Jumbo-import
in hetzelfde huishouden moeten nog in een praktijkproef worden vastgesteld.
Versie 1.12.551.

### Jumbo — Kies & Mix actiekorting

De praktijkproef op 1.12.551 levert met de nieuwe diagnose een negatief
bronlabel van een Kies & Mix-combinatieactie. De openbare
Jumbo-actiepagina https://www.jumbo.com/acties/kies-en-mix benoemt deze
combinatieaanbiedingen expliciet, ook broodjes. Breid uitsluitend de bestaande
Jumbo-kortingstypering voor negatieve bedragen uit met het complete
Kies & Mix-beginlabel, inclusief de schrijfwijze zonder spaties. Geen
bonnummer, aankoopdatum, bedrag of afzonderlijke artikelnaam hardcoded.
Positieve artikelen blijven ongewijzigd; onbekende negatieve regels en
lookalikes blijven fail-closed. De bestaande servercontrole, centenreconciliatie
en canonieke financiële verwerking blijven ongewijzigd. De browserproef
reproduceert eerst de oorspronkelijke fout, en test na reparatie ook
andere Kies & Mix-categorieën zonder P-vlag, positieve bedragen en veto's.
De gerichte backendproef toetst het negatieve kortingsbedrag, correcte
totalen en uitsluiting van fysieke voorraad. AH, Lidl, database en native verpakking
blijven ongemoeid. Volledige praktijkimport nog te verifiëren.
Versie 1.12.552; TEST_LEVEL_PROVISIONAL: L blijft gelden.


### Jumbo — generieke verwerking van signed bronregels

TEST_LEVEL_PROVISIONAL: L blijft gelden. Versie 1.12.553 vervangt de
batchbrede afwijzing uit 1.12.551/552 bij onbekende negatieve regels.
Een expliciet financieel beginlabel (bijvoorbeeld ACTIE met een negatief
bedrag) benoemt een krediet; een onbekende negatieve regel is geen bewezen
korting, retour of fysiek artikel. Bewaar daarom de oorspronkelijke regel
met signed regel- en stukprijs als bestaand canoniek type unknown, en zet
de bestaande beoordelingsstatus op review_needed; geen voorraadtoelating
voor die regel. De server accepteert unknown alleen met twee negatieve
bedragen en bestaande aantal-, centen- en headerreconciliatie. Het
kortingstotaal telt alleen herkende kortingstypen, het statiegeldtotaal
alleen statiegeld en het bontotaal behoudt alle signed regels.
Positieve bewezen productregels blijven kandidaat voor de bestaande
historische voorraadbron, ook bij review_needed; de voorwaarden voor
bronbewijs, koppeling, datum en hoeveelheid blijven onveranderd.
Andere geldige bonnen in dezelfde batch kunnen duurzaam worden aangeboden;
de bestaande queue-, hervattings- en duplicaatroutes blijven leidend.
Geen nieuwe lijst met productnamen, tweede classificatiemotor, database-
migratie, wijziging aan AH/Lidl, of wijziging aan native verpakking.
Ongeldige bedragen, niet-sluitende bronregels, ontbrekende identiteit en
de bestaande grenzen (onder meer bon zonder product of negatief bontotaal)
blijven een veto: deze wijziging introduceert geen onbewezen retourbonroute.
Synthetische browserbatchproef en pure backendcontracten toetsen willekeurige
onbekende credits, expliciete actie, statiegeld, behoud bronbewijs,
voorraaduitsluiting, reviewstatus, ongewijzigde positieve producten en veto's.
Praktijkimport op hetzelfde huishouden en de CI-gates blijven vereist;
ontvangst van een bon is niet hetzelfde als bevestiging van elke bonregel.


### Jumbo — sluitende financiële eindcontrole en bronbewezen statusherstel

TEST_LEVEL_PROVISIONAL: L blijft gelden. Versie 1.12.554.
De read-only praktijkmeting op 1.12.553 bevestigt de generieke verwerking
van onbekende signed regels zonder voorraadboeking. Drie andere bonnen
met herkende korting hebben een sluitende signed regelsom, maar de
legacy financiële eindcontrole telt het positieve kortingsheadertotaal
weer bij de nettoprijzen. De bronreplay en synthetische contractproef
reproduceren de onterechte reviewstatus.

Gebruik bij de bestaande canonieke normalisatie uitsluitend de door
de bestaande Jumbo-servervalidator toegelaten signed bronconventie,
met een expliciete bronmodelversie en gelijkheid tussen gevalideerde
bronbedragen/typen en canonieke bedragen/typen. De bestaande
statusautoriteit gebruikt voor die conventie de algebraïsche regelsom;
kortings- en statiegeldheaders zijn metadata en worden niet opnieuw
verrekend. Ontbrekend bewijs, onbekende regels en canonieke warnings
blijven review, ook bij een toevallig sluitend totaal. De oudere
providerformaten, AH, Lidl en native verpakking behouden hun routes.

De bestaande expliciete operator-maintenance aanpak (read-only preview,
digestgebonden apply in een PostgreSQL-transactie) krijgt een smalle
Jumbo-statusreparatie. Alleen historische actieve bonnen van het gekozen
huishouden, zonder expliciete beoordeling, correcties, gewone
aankoopbatch of verwijdering, zijn kandidaat. Originele bronhash,
bronvalidator, exacte line-facts, opgeslagen header, oorspronkelijke
importkwaliteit en gereproduceerde oude review moeten overeenkomen.
De enige DML is parserstatus plus updated_at van bewezen bonnen; geen
approved_at, raw status, bronbestanden, oorspronkelijke importkwaliteit,
regels, artikelen, voorraad, importqueue of worker aanroepen/wijzigingen.
Het oorspronkelijke importbewijs blijft bewust onveranderd; actuele
herbeoordeling wordt onderscheiden van de oorspronkelijke fout. Een
gewijzigde preview of onbewijsbare bon blijft fail-closed. Geen
herimport en geen herstart van de voorraadopbouw nodig.
Gerichte pure contractproeven en afzonderlijke geïsoleerde PostgreSQL-
proef controleren herbeoordeling, onveranderde AH/Lidl en andere
huishoudens, onbekende credits, gewijzigde bron, expliciete gates,
rollback en herhaalbaarheid. De lokale echte herbeoordeling en
verificatie van de drie bonnen zijn nog vereist; geen merge/deployment.

### Integrale eindbeoordeling — praktijkbewijs 18 december 2026

TEST_LEVEL_PROVISIONAL: L blijft gelden. Draft; geen finale F7, Ready of
merge. De onderstaande observaties betreffen de bestaande huishoudproef
met beheerder en geaccepteerde genodigde, momentopname A op 1.12.553
(5e79f8c9) en de geslaagde begrensde Jumbo-statusreparatie op 1.12.555
(a7d610d9). Geen privésleutels, labels, bronbestanden of huishoud-ID's
worden in Git gepubliceerd. De statusreparatie was geen herimport.

| Scope / eerder restpunt | Actueel praktijkbewijs | Oordeel en resterende acceptatie |
|---|---|---|
| O1–O3, O7–O9 / 30A | Twee actieve leden met geaccepteerde uitnodiging, afzonderlijke persoonlijke winkelruns. Beheerder AH 6, Jumbo 1, Lidl 33; genodigde AH 431, Jumbo 11, Lidl 47. 92/92 Jumbo/Lidl-queue-items afgerond; persoonlijke AH-uitkomsten afgerond. | Ontvangst en hervatting waargenomen. De genodigde voltooide Jumbo via Instellingen; finale selectie was AH/Lidl. Volledig automatische drie-winkelroute, identiteit van externe accounts, onderbrekingsproef en exacte M0–M4-acceptatie dus niet volledig bewezen. |
| O4–O6 | Reeds uitgevoerde gerichte optimalisaties en bestaande voortgangscontracten; geen nieuwe betrouwbare doorlooptijdmeting in deze rapporten. | Geen nieuwe prestatieclaim, geen speculatieve timer-/workerwijzigingen. Praktijkbeoordeling mobiele voortgang, sticky navigatie en timings blijft afzonderlijk. |
| B1–B6 / 18A, 29A | 529 opgeslagen bonnen (437 AH, 12 Jumbo, 80 Lidl); 6107 regelrecords, alle 529 bronhashes geverifieerd. 436 AH-PDF's oorspronkelijk hashgebonden, één later vastgelegde PDF; 80 Lidl-bronvergelijkingen conditioneel sluitend. | Bronintegriteit is geen onafhankelijke volledige winkelhistorie. Late PDF niet herlabelen als oorspronkelijk bewijs; geen ruimere heuristiek voor financiële regels. |
| B2/B4 en financiële A6 | Drie Jumbo-bonnen met bekende korting na bronreplay exact begrensd herbeoordeeld; alleen parserstatus/updated_at gewijzigd. Drie Jumbo-bonnen met onbekende signed regels blijven terecht review. Acht AH-bonnen zijn bewezen historische, uitsluitend financiële afwikkelingen; één oude AH-waarschuwing heeft nu sluitende replay en opgeslagen goedgekeurde parserstatus. | Originele kwaliteit behouden; technische parserstatus is geen expliciete goedkeuring. Actuele financiële bewijsstatus nu apart rapporteren. Onbekende Jumbo-regels niet als korting of fysiek artikel raden. Actuele financiële afhandelroute afzonderlijk acceptatietesten. |
| A1–A5 / 1B–8A, 23A–26A | 764 herhaalde identieke SKU/naam-groepen, nul gesplitste identieke groepen, nul bewezen dubbele Catalogusproductgroepen. 39 SKU/omschrijvingconflicten: 29 blijvend afzonderlijk onder huidig bewijs, vijf wachten op beoordeling, drie bewezen gemeenschappelijk Catalogusanker, twee alleen variantgebonden hergebruik. | Geen onbewijsbare samenvoeging. Werkvoorraadroute van de vijf beoordelen met bestaande ED2-projectie; geen tweede classificatie-/matchingmotor. Synoniemen, actorrechten en gecontroleerde samenvoeging via bestaande contracten. |
| A3/A4, V1 / 4A, 26A, 29A | Onafhankelijke historische audit: 4819 fysieke bronregels, nul zonder huishoudartikel; 4115 zonder Cataloguslink binnen die historische scope. Algemene opgeslagen productteller: zeven AH-regels zonder huishoudartikel; 4693 zonder regel-Catalogusreferentie over alle scopes. | De twee populaties niet verwarren. Zeven gevallen scoped uitsplitsen naar aankoopdatumgrens, workflow, parser, expliciete beoordeling/goedkeuring, bronvergelijking, ontbrekende/onopgeloste referentie en event. Geen voorraad boeken of bon goedkeuren zonder bewijs van falende reguliere writer. Catalogusachterstand is geen voorraadverlies. |
| A6/A7 / 9C–14A, 23A–24A | 1797 actieve artikelen: Ja 904, Nee 16, Onbekend 877; nul bewezen voedselartikelen met opgeslagen niet-verbruik in historische identiteitscontrole. | Onbekend bij onvoldoende bewijs behouden, geen geforceerde Ja/Nee-classificatie. Afzonderlijke GS1/CBS-, conflicten-, overriden- en actorcontracten op finale kandidaat; productieclassificatie niet door diagnose vervangen. |
| V1–V6 / 15A–20A | 1798 huishoudartikelen, 1652 posities, 1667 beginvoorraadvergelijkingen zonder mismatch of onbewezen baseline; 130 oudere kalender-only nulvoorraadvergelijkingen, 776 aankoopcadansen zonder mismatch of onbewezen cadans; nul onverklaarde actuele voorraad. | Binnen de gemeten bronpopulatie sterk positief historisch bewijs. Geen reguliere aankoopbatch gemeten; latere aankoop, override, gewicht-/verpakking- en daadwerkelijke dagafboeking aanvullend toetsen. |
| V7 / 21A–22A | 715 conditionele bronvoorspellingen; opgeslagen horizon vijf dagen, behouden. | Bestaande geauthenticeerde read-only Bijna op-projectie vergelijken; UI, groepen en handmatige instellingen apart. Niet stilzwijgend naar standaard van 30 dagen terugzetten. |
| V8–V9, B7, A8 / 27A–28A, 30A | Na Jumbo-statusreparatie alle niet-doelcomponenten en aantallen gelijk; 529 bonnen, 6107 regels, 1798 artikelen, 1652 posities, 1667 events, 776 cadansen behouden. Huishoudartikelen-componenthash week al vóór de reparatie af van eerdere A-meting, met gelijk aantal. | Geen aanwijzing dat statusreparatie voorraad veranderde. Oude hash lokaliseert geen kolom of oorzaak. Per veld aan rijidentiteit gebonden aggregate hashes toegevoegd boven dezelfde read-only artikelselectie. M4 echte hersynchronisatie zonder nieuwe aankoop, praktijkproef A op de bedoelde referentiedatabase en reguliere foto/handmatige/locatieplichtige keten blijven aan te tonen. |

De nieuwe stage-A-rapportage gebruikt uitsluitend dezelfde transactie en
bestaande canonical source comparison, datumclassificatie en financiële
no-action-authority. De uitgesplitste ongekoppelde regels moeten exact
optellen tot de oorspronkelijke teller, anders faalt de meting gesloten.
Bronreplay, oorspronkelijke waarschuwing en actuele opgeslagen status zijn
afzonderlijke feiten; een conditional match autoriseert geen statuswijziging.
De veldhashes geven bij een volgende meting alleen aan welke velden anders
zijn; de oorzaak van een wijziging in een ouder rapport blijft onbekend.
De oude gezamenlijke voorraadfingerprint, provider-tellers, M0–M4-contracten,
bronhashes en oorspronkelijke kwaliteitsgegevens blijven behouden.
Geen import-, voorraad-, Catalogus-, onboarding- of financiële writer
gewijzigd. De opgeslagen configuratie en gebruikersdata worden niet
aangepast. Gerichte contracttests dekken telling/reconciliatie,
ongeldige referenties, behouden review, volledige financiële no-action-proof
en dezelfde-count veldwijzigingen inclusief verwisselde waarden.

Vervolg vóór Ready: meet dezelfde bestaande huishoudproef read-only met
de nieuwe velden en bestaande ED2-projectie; beoordeel de zeven regels
en werkelijk onopgeloste reviewcategorieën op bronbewijs. Een nieuw
huishouden is voor deze diagnose niet nodig. Alleen als een concrete
writerfout bewezen wordt, volgt begrensde canonieke reparatie met bewijs
van behoud van alle andere winkels. Werk de open PO-acceptatiepunten
af zonder een oudere meetreeks te reconstrueren of te labelen als
volledige nieuwe-huishoudenproef. Controleer scope, actuele base/head,
normale/preflightchecks en functionele PO-acceptatie voordat native en
exact-candidate-F7 worden vrijgegeven. Geen productieactie.

### Verificatie van de integrale eindmeting — 18 december 2026

TEST_LEVEL_PROVISIONAL: L blijft gelden voor de volledige PR. De read-only
praktijkmeting op 1.12.556 (9ca1c27c) heeft de rapport- en snapshotdigest,
hetzelfde logische database-/schema- en huishoudanker, 22 gecontroleerde
draaiende backendbestanden en de volgende uitkomsten. Geen nieuwe
gebruikersdata, bronregels, bronlabels of identifiers worden opgeslagen in Git.

- De zeven opgeslagen AH-productregels zonder huishoudreferentie zijn
  alle zeven actueel, actief, technisch parsed/approved, zonder expliciete
  bonbeoordeling of bon-goedkeuring, zonder voorraad-event en conditioneel
  bronreconciliabel. Zij vallen buiten de historische voorraadwriter.
  Dit is geen aangetoonde ontbrekende historische koppeling. Geen reparatie,
  automatische goedkeuring, herimport of voorraadboeking uitvoeren.
- De onafhankelijke historische voorraadcontrole herhaalt dezelfde uitkomst:
  4819 fysieke bronregels, nul ongekoppeld; 1667 voorraadvergelijkingen,
  130 kalender-only nulvoorraadvergelijkingen, 776 aankoopritmes, nul
  gemeten afwijkingen. Alle 529 bonbronhashes bevestigd. Alle zes
  voorraadcomponenthashes zijn exact gelijk aan de hashes direct na de
  vorige begrensde Jumbo-statusreparatie, inclusief huishoudartikelen.
  Daarmee is behoud sinds die reparatie aantoonbaar; de oudere
  vóór-reparatieverandering blijft niet retrospectief verklaarbaar.
- Actueel financieel replaybewijs: AH 428 direct sluitend, één eerdere
  waarschuwing inmiddels conditioneel sluitend en acht bewezen historische
  financiële afwikkelingen met behouden technische review. Jumbo zes
  direct sluitend, drie eerdere waarschuwingen nu conditioneel sluitend,
  drie onbekende negatieve regels blijven onder review. Alle drie zijn
  opslaggetrouw, niet voorraadwaardig en zonder huishoudartikel,
  Catalogusreferentie of voorraadevent. Geen negatieve productregels
  en geen onbewezen korting/herkomst invullen. Lidl 80/80 conditioneel
  sluitend. Oorspronkelijke kwaliteitswaarschuwingen behouden.
- 54 gemengde opgeslagen SKU-identiteiten met bewezen gemeenschappelijk
  Catalogusanker; nul gemeten blokkades binnen de historische reparatieaudit.
  Vijf gemengde groepen wachten nog op bronbewezen Catalogusbeoordeling:
  12 lokale varianten, zes met zichtbare Cataloguskoppeling, drie
  identificatieroutes, één handmatige matchingroute en twee
  rapportage-ambiguïteiten. De hoofdidentiteit- en werkvoorraadservices
  blijven ongewijzigd. De diagnose gebruikte voor de vergelijking van
  de werkvoorraadroutes ten onrechte de genormaliseerde centrale
  bonnaamsleutel, terwijl ED2 de exacte presentatie-tuple (winkel,
  letterlijke bontekst en origineel artikelnummer) afzonderlijk toont.
  De synthetische regressie faalt vóór en slaagt na de correctie:
  leest nu exact de gevraagde presentatierij; een uitsluitend genormaliseerd
  alternatief wordt apart als onbewezen gerapporteerd. Meerdere werkelijk
  identieke presentatierijen blijven ambigu. Dit is alleen een
  read-only diagnosecorrectie, geen wijziging in ED2, centrale
  matchingautoriteit, identiteit of voorraad. De specifieke twee
  eerdere route-uitkomsten op echte gegevens worden pas na een
  nieuwe exacte observatie bevestigd, niet uit de namen afgeleid.
- 904 bekende verbruiksartikelen, 16 bekende niet-verbruiksartikelen
  en 877 onbekend wegens onvoldoende taxonomiebewijs; geen geforceerde
  classificatie. 715 conditionele voorspellingen, niet als geauthenticeerde
  live/visuele Bijna op-acceptatie geregistreerd.

Versie 1.12.556 blijft ongewijzigd: deze laatste correctie betreft uitsluitend
de operator-read-only rapportage, synthetische test en documentatie, geen
functionele writer, UI, schema, releaseconfiguratie of native code. De nieuwe
head vereist eigen toepasselijke technische checks en lokale bewijsvoering
waar relevant; niet als finale F7-proof overnemen. Het echte
M0–M4-pad, de automatische drie-winkelovergang voor beheerder/genodigde,
actuele aankoopketen, gecontroleerde hersynchronisatie en live Bijna op
blijven conform oorspronkelijke acceptatiecriteria afzonderlijke gaten.
Geen geforceerde gegevenswijziging, nieuwe huishoudopbouw of herimport
voor de bovenstaande diagnoses. PR blijft Draft; geen F7, merge of
productieactie zonder toepasselijke gates en PO-besluit.

### Praktijkacceptatie — Android hersynchronisatie, 19 december 2026

TEST_LEVEL_PROVISIONAL: L. PO rapporteert bij beide leden dat `Open mijn Jumbo`
tijdens de reguliere winkelkoppelingen het native configuratiescherm met melding
over een andere Inhuis-gebruiker/huishouden toont. De bestaande gedeelde native
eigenaarbewaking verklaart dit: pas bij winkelstart wordt globaal gewist en de
oude Inhuis-view gesloten. De normale expliciete Android-login vraagt nu vóór
het server-loginverzoek een kanaal/nonce-gebonden bevestiging van native
voorbereiding: bij eerdere winkeleigenaar wordt dezelfde volledige cleanup
gebruikt; pas bij geslaagde cleanup vervalt de oude eigenaarregistratie. Geen
wachtwoorden, sessiecookies of winkelimport worden via de brug verzonden of
hervat. Een actieve winkelrun of mislukte cleanup/ontbrekende ACK blokkeert de
voorbereiding; oude APK's en onverwachte wissels houden de bestaande guard.
Reguliere browser-login is ongewijzigd. De praktijkproef moet aantonen dat
inloggen als beheerder/genodigde na een expliciete login direct gevolgd wordt
door Jumbo/Lidl-open en terugkeer naar Winkelkoppelingen. Een nieuw loginmoment
kan ook bij dezelfde gebruiker een nieuwe winkelaanmelding vereisen. Geen
claim dat de APK of echte Android-praktijk al is gevalideerd. Versie 1.12.557;
Android-package en lockroot synchroon. Geen merge/deployment.
