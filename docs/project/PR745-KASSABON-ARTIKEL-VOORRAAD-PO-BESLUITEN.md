# PR #745 — bindende PO-besluiten voor bonverwerking, Artikelbeheer, Voorraad en Bijna op

**Status:** definitief functioneel besluit, 9 december 2026. **TEST_LEVEL_PROVISIONAL: L.**
**Scope:** gerichte afronding van de bestaande keten, geen nieuw ontwerp of autonome datamigratie. Dit document verduidelijkt of vervangt uitsluitend de hieronder expliciet genoemde eerdere besluiten. De overige security-, household-, herkomst- en voorraadcontracten blijven gelden.

## 1. Dertig definitieve besluiten (nummer en keuzeletter zijn normatief)

### A — Huishoudartikelidentiteit zonder Cataloguskoppeling

1. **1B** — Twee bonartikelen zonder Cataloguskoppeling zijn uitsluitend hetzelfde huishoudartikel bij identieke naam én dezelfde winkel, onder voorbehoud van 2B.
2. **2B** — Zelfde winkel en naam maar verschillende bekende winkelartikelnummers: afzonderlijke huishoudartikelen tot er bewezen Catalogusidentiteit is.
3. **3B** — Vergelijk technisch opgeschoonde bonnamen: verwijder uitsluitend prijs, hoeveelheid, overbodige spaties en hoofdletterverschillen. Behoud betekenisdragende kenmerken en originele brondata.
4. **4A** — Een betrouwbare fysieke voorraadgerechtigde bonregel zonder huishoudartikel/Cataloguskoppeling krijgt via de bestaande canonieke route direct een huishoudartikel en aankoopverwerking; bied de nog onbekende bron aan Artikelbeheer aan. Respecteer Kassa, Uitpakken, Voorraad en huishoudinstellingen.

### B — Catalogus, matching en synoniemen

5. **5A** — Identieke namen bij verschillende winkels met één uniek bewezen Catalogusproduct mogen uitsluitend volgens de bestaande centrale veilige matchingregels automatisch worden gekoppeld.
6. **6A** — Twee huishoudartikelen die aantoonbaar hetzelfde Catalogusproduct vertegenwoordigen mogen veilig worden samengevoegd met behoud van historie, voorraad en instellingen; conflicten afzonderlijk behandelen.
7. **7B** — Bevestigde synoniemen van verschillende Catalogusproducten houden afzonderlijke identiteiten; verbruik, herhaalaankopen en Bijna op gebruiken hun bevestigde groep met bewezen hoeveelheidsconversie.
8. **8A** — Synoniemen automatisch bevestigen uitsluitend binnen eerdere expliciet goedgekeurde en bewezen veilige productregels; overige gevallen voor menselijke beoordeling.

### C — Classificatie

9. **9C** — GS1 GPC én CBS ECOICOPv2 blijven leidend volgens PR #644. Het eerdere CBS-only-besluit uit PR #640 is herroepen.
10. **10A** — Neem bij bevestigde Catalogusmatch of synoniemrelatie ook beschikbare bevestigde verbruiksclassificatie Ja/Nee over, naast toepasselijke overige classificaties.
11. **11B** — Bij conflicterende bevestigde classificaties beslist een bevoegde medewerker afzonderlijk per classificatiesysteem; annuleren verandert niets.
12. **12B** — Een herkenbaar levensmiddel zonder Cataloguskoppeling mag via één bestaande beperkt gecontroleerde woordenlijst automatisch als verbruiksartikel worden geclassificeerd.
13. **13B** — Een beschikbare bevestigde Catalogus-verbruiksclassificatie heeft voorrang op een eerdere huishoudelijke verbruiksclassificatie, óók wanneer die bewust anders is ingesteld. Dit geldt uitsluitend voor de verbruiksclassificatie; andere artikelinstellingen, minimumvoorraad en afboekafwijkingen blijven behouden. Ontbrekend Catalogusbewijs wist geen bekende huishoudclassificatie.

### D — Voorraad en automatisch verbruik

14. **14A** — Bij een bewezen herhaalaankoop zonder Cataloguskoppeling en met onbekende verbruiksclassificatie geldt de ingestelde huishoudautomatisering, behoudens expliciete artikelafwijking.
15. **15A** — Nieuwe huishoudens krijgen als standaard bij herhaalaankoop: oude voorraad op nul, nieuwe aankoop toevoegen.
16. **16A** — Expliciet niet-verbruiksartikel: aankopen optellen zonder automatische afboeking, behalve bij afzonderlijke expliciete artikelafwijking.
17. **17A** — Meerdere aankopen van hetzelfde artikel op één kalenderdag tellen in historische voorraadopbouw als één productdag; daarna geldt de bestaande afboekregel.
18. **18A** — Los gewogen artikelen: één voorraadpartij per fysieke aankoopregel met origineel gewicht; verpakte artikelen blijven per verpakking tellen.

### E — Herhaalaankopen en Bijna op

19. **19A** — De eerste bewezen herhaalaankoop op een andere aankoopdag leidt tot een gemiddelde herhaalaankooptermijn.
20. **20A** — Gebruik alle betrouwbare historische en actuele aankopen, inclusief bewezen matches/synoniemen; maximaal één aankoopmoment per kalenderdag.
21. **21A** — Een artikel zonder Cataloguskoppeling mag in Bijna op verschijnen wanneer het voldoet aan de bestaande voorraad-, minimum- en voorspelregels.
22. **22A** — Na later bewezen identiteits- of synoniemrelaties wordt de termijn opnieuw berekend uit de volledige betrouwbare historie.

### F — Artikelbeheer, werkvoorraad en rollen

23. **23A** — Actieve platform-Superusers en bevoegde Frontteamleden mogen Identificeren, Matchen, Synoniemen en Classificeren uitvoeren. Dit **vervangt** de eerdere exclusieve Superuser-writebeperking voor reguliere Matchen-acties in het werkvoorraadontwerp en het post-commit-herkenningscontract. Andere platformrechten en huishoudisolatie worden **niet** uitgebreid.
24. **24A** — Automatische herkenning start via de bestaande post-commit-verwerking na elke nieuw betrouwbaar opgeslagen bonbron en relevante nieuwe bevestigde Catalogusrelatie.
25. **25A** — Eén centrale Werkvoorraadtaak per unieke winkelartikelidentiteit, ook bij aankopen door tien huishoudens; bevestigde oplossing is daarna centraal beschikbaar.
26. **26A** — Ontbrekende Cataloguskoppeling of openstaande Werkvoorraadtaak blokkeert betrouwbare bonverwerking naar Voorraad nooit.

### G — Herstel en acceptatie

27. **27A** — Originele kassabonnen blijven behouden; uitsluitend aantoonbaar verkeerde afgeleide gegevens gericht en idempotent herstellen.
28. **28A** — Handmatige voorraadcorrecties en latere gebruikersacties blijven behouden. Herstel alleen aantoonbaar veilig afleidbare gegevens; conflicten afzonderlijk. Uitzondering: specifieke Catalogus-verbruiksvoorrang uit 13B.
29. **29A** — Ontbrekende Cataloguskoppelingen zijn een afzonderlijke Artikelbeheer-werkvoorraadindicator, geen bonimportkwaliteitsfout.
30. **30A** — Praktijkvalidatie omvat zowel een bestaand testhuishouden met originele bonnen als een schoon nieuw huishouden dat AH, Jumbo en Lidl doorloopt.

## 2. Voorrang, identiteit en historische aansluiting

- **2B beperkt 1B:** gelijke winkel/naam alleen is onvoldoende wanneer verschillende winkelartikelnummers bekend zijn. Ontbrekende nummers zijn niet zonder aanvullend veilig bronbewijs gelijk aan een bekend nummer; geen identiteit verzinnen.
- **Catalogusidentiteit ≠ bronidentiteit ≠ huishoudartikelidentiteit:** bewezen exact bonlabel en SKU zijn geen universele GTIN; Product-synoniemen zijn geen productmerges; `household_articles.id` blijft het huishoudelijke functionele anker.
- **13B vervangt de eerdere conservatieve niet-overschrijfregel uitsluitend voor bevestigde Catalogus-verbruiksclassificatie.** Herkomst, expliciet bewijs en audit blijven vereist; GS1/CBS-conflicten volgen 11B. Ontbrekende Cataloguswaarde is geen wissen.
- **23A vervangt** alleen de eerdere Matchen-beperking tot Superuser. Het systeemservice-workercontract uit PR #687 blijft intern; nieuwe Frontteam-HTTP-bevoegdheid vereist dezelfde bestaande server-side guards, scopes en regressietests. Geen geleende systeemsessie.
- De overige 30 punten bevestigen of preciseren bestaande contracten voor centrale matching, GS1/CBS, synoniemen, fysieke regels, productdagen, bronbehoud, idempotentie, werkvoorraad en Bijna op.
- Bij een materieel onopgelost conflict tussen deze besluiten en een bindend security-/identity-/datacontract geldt fail-closed: documenteer het conflict en vraag specifiek PO-besluit vóór de conflicterende mutatie.

## 3. Bronnen en reeds uitgevoerde impactanalyse

**Historische beslisbronnen:** PR #640 (CBS-only, herroepen), #644 (GPC én CBS), #645 (classificatieovername/conflicten), #671 (centrale identiteit), #674 (selectief herstel), #676 (huishouddoublures), #677 (winkel/barcode), #678–#679 (synoniem/factor), #682–#684 (matching/overzicht), #685–#687 (Werkvoorraad en post-commit-worker), #693 en #701 (Bijna op), #707–#708 en #710–#713 (onboarding, historische voorraad en koopritme), #732 (consolidatie).

**Bestaande autoriteiten — verplicht hergebruiken:**

| Beslissing | Bestaande canonieke voorziening |
| --- | --- |
| GTIN, barcodes, Catalogusidentiteit | `gtin_validation_service`, `barcode_identity_service`, `barcode_scope_service`, `catalog_identity_resolution_service` |
| Winkelartikel, bonlabel, huishoudartikel | `external_article_product_link_service`, `proven_exact_receipt_name_service`, `receipt_stock_review_service.resolve_stock_household_article` en bestaande `ensure_household_article` |
| Synoniem / classificatie | `article_synonym_service`, `synonym_classification_inheritance_service`, `product_taxonomy_store.infer_food_consumable_from_seed`, `household_consumable_review` |
| Automatisch verbruik en historische voorraad | `product_day_auto_consume_service`, `historical_household_duplicate_repair`, `historical_household_stock_source`, `historical_household_stock_replay`, `historical_household_stock_writer`, `historical_household_purchase_cadence` |
| Herkenning / werkvoorraad | `article_recognition_background_worker`, `article_workqueue_service` |
| Bijna op / voorraadpresentatie | `almost_out_query_prefetch`, `almost_out_group_service`, `almost_out_historical_cadence`, `canonical_inventory_identity_service` |

**Concrete codebevindingen die vóór implementatie met actuele callsites en tests moeten worden bevestigd:**

1. `resolve_stock_household_article` en `ensure_household_article` kunnen naamgebaseerd hergebruik blokkeren; `find_proven_store_sku_household_article_id` bestaat. `get_confirmed_store_memory` / `normalized_store_memory_key` bevat mogelijk geen SKU. Corrigeer alleen de canonieke resolver/aanmaakroute, met database-uniciteitscontrole en transactieveiligheid.
2. `fill_unknown_catalog_consumables` vult slechts onbekende waarden. Bevestig eerst of er werkelijk een centrale, herkomstvastgelegde Catalogus-verbruiksautoriteit bestaat; verwar haar niet met GPC/CBS of huishoudafboekbeleid.
3. `resolve_auto_consume_effective_mode` en `historical_household_stock_source` onderscheiden onbekend en expliciet Nee mogelijk onvoldoende. Verander de bestaande policy, niet het productdag-/voorraadalgoritme.
4. `temporary_consumable_automation_policy` bevat zowel een dunne adapter als een PostgreSQL-specifiek voorraadschrijfpunt; verwijder niets zonder bewijs dat bestaande databasecompatibiliteit niet beschadigt.
5. `historical_household_duplicate_repair` en `historical_household_stock_writer` beschermen bedrijfshistorie, events, instellingen en baselines; onveilige merges blijven geblokkeerd.
6. De PR #687-worker bestaat al; controleer de post-commit-triggers in plaats van een nieuwe herkenner.
7. Frontteam-Matchen vereist gerichte backend-, frontend- en testwijzigingen zonder andere rolverruiming.
8. `almost_out_query_prefetch` onderscheidt bestaande canonieke artikel-ID's; behoud de projectie en verifieer nieuwe regels via onafhankelijke ketentests.

Dit is een **impactanalyse, geen claim dat alle callsites of de nieuwe acceptatiecriteria reeds bewezen zijn**. De eerdere onafhankelijke steekproef telde 37 originele bonnen, 13 fysieke regels zonder huishoudartikel, 203 regels met onbekende verbruiksclassificatie, en 235 voorraadposities waarvan 71 voorwaardelijk controleerbaar en 164 nog niet onafhankelijk bewezen. Bij de 71 werden geen rekenafwijkingen geconstateerd. Onbewezen betekent niet fout; ontbrekende Cataloguskoppeling is geen importfout.

## 4. Beperkte implementatie A–E

**A. Identiteit:** in bestaande bon-naar-huishoudartikel-resolver en aanmaakroute winkel/SKU/schone naam onderscheiden, brongegevens bewaren, geldige fysieke bonregels afhandelen; geen naam-only merge, dubbele voorraadboekingen of tweede resolver.

**B. Classificatie/afboekbeleid:** bestaande Catalogus- en verbruiksherkomstautoriteit gebruiken, gecontroleerde woordenlijst hergebruiken, bevestigde overname/voorrang auditen, `NULL` onderscheiden van expliciet Nee, bestaande productdagregel behouden.

**C. Artikelbeheer-autorisatie:** uitsluitend de vier reguliere werkgebieden voor bevoegde Frontteamleden binnen bestaande platformpermissies/guards, met volledige frontend/backend/securityregressie.

**D. Historisch herstel:** bestaande idempotente repair/replay/writer, uitsluitend bewijsbaar veilige mutaties; originele bonnen en later handmatig werk behouden. Eerst synthetisch/geïsoleerd PostgreSQL-testbewijs; geen destructieve productie- of PO-datamutatie zonder afzonderlijke toestemming/controles.

**E. Onafhankelijke kwaliteitscontrole:** bestaande PR #732/#745-diagnostiek uitbreiden; bronkwaliteit, financieel/fysiek, artikelidentiteit, voorraadkoppeling, Werkvoorraad, classificatie, boekingen, koopritme en Bijna op afzonderlijk rapporteren, met scheiding bewezen fout / nog niet bewezen.

## 5. Codehygiëne en acceptatiebewijs

Per gewijzigde module verplicht registreren: (1) behouden autoriteit, (2) feitelijk defect, (3) kleinste correctie, (4) geraakte callers/tests, (5) overbodige code veilig verwijderd of motivatie voor behoud. **Geen** nieuwe matchingmotor, Catalogusresolver, synoniemenmotor, classificatiesysteem, woordenlijst, historische voorraadschrijver, herkenningsworker, Werkvoorraad, retailer-onboardingmatcher of extra database/API zonder afzonderlijk aangetoonde noodzaak. Geen dubbele schrijfroutes, ongebruikte imports, bypasses of spookcode; behoud noodzakelijke compatibiliteitsadapters.

Acceptatie moet aantonen: alle betrouwbare fysieke voorraadregels verwerkt; geen onterecht ontbrekende koppelingen, doublures of merges; juiste SKU-herhaalaankopen; gedeelde Werkvoorraadtaken; veilige Catalogus-/synoniemclassificaties inclusief 13B; correcte onbekend/expliciet Nee-afboeking, handmatige artikelafwijkingen, productdagen en gewichten; juiste koopritmes en Bijna op; idempotente herimport/herstel; geen schade aan handmatige of andere huishouddata; geteste Frontteam-/Superusergrenzen. **Nul fouten zonder voldoende onafhankelijke testdekking is geen groenbewijs.**

Praktijkproeven: (A) 37 oorspronkelijke bonnen en 13 ontbrekende huishoudartikelrelaties in het bestaande testhuishouden, hercontrole voorraad/classificatie/cadans/Bijna op; (B) volledig nieuw huishouden met AH, Jumbo en Lidl, onafhankelijke automatische voorraad en Werkvoorraad. Eerst gerichte bestaande unit-/PostgreSQL-/authorization-/frontendcontracttests, daarna verplichte normale/preflightgates, definitieve versiesync en F7 Full **uitsluitend op de definitieve SHA**. PR blijft Draft tot de gates groen zijn. Merge en productieacties vereisen elk hun eigen expliciete PO-GO.

**Normatieve samenhang:** [Artikelidentiteit](ARTICLE-IDENTITY-FUNCTIONAL-DESIGN-v2.md), [Artikelbeheer-Werkvoorraad](ARTIKELBEHEER-WERKPROCES-EN-WERKVOORRAAD-ONTWERP.md), [GPC/CBS/synoniemen](GPC-CBS-SYNONIEMEN-GECOMBINEERDE-CLASSIFICATIE.md), [PR732 autoriteitsmatrix](../architecture/pr732-article-catalog-authority-map.md), [huishoudartikel-SSOT](../architecture/household-article-single-source-contract.md), [post-commit-herkenning](../architecture/article-recognition-postcommit.md), [security-rollen](../security/ROLLEN-EN-ACCOUNTMODEL-v2.0.md).

### PO-verduidelijking 11 december 2026 — volledige synoniemafboeking

Bij de modus `consume_all_existing_before_purchase` wordt alle oude voorraad
van de bevestigde, actieve, eenduidige huishoudelijke synoniemgroep afgeboekt,
zonder verpakkingsfactor. Aankopen op dezelfde productdag blijven behouden,
elk in hun eigen huishoudartikel en eigen native voorraadeenheid (ook bewezen
gewogen partijen). De volledige afboeking vraagt geen hoeveelheidsconversie.
Bij afboeking ter grootte van de nieuwe aankoop blijft een bewezen
gemeenschappelijke inhoudseenheid verplicht. Geen wijziging aan identiteit,
expliciete artikelafwijkingen, direct verbruik, huishoudisolatie of
bescherming van bestaande handmatige voorraad. Geldt historisch en live;
de onafhankelijke controle rekent voor volledige vervanging de laatste
productdag per huishoudartikel na en blijft bij ontbrekend bewijs fail-closed.
Dit preciseert besluit 7B; andere hoeveelheidsconversies (o.a. Bijna op)
worden niet versoepeld.

### PO-besluit 11 december 2026 — AH prijs en inbegrepen verpakkingsheffing (3A/3B)

- 3A: ontbrekende stuksprijs bij een bewezen positief geheel aankoopantal en
  betrouwbaar regelbedrag afleiden als regelbedrag gedeeld door aantal,
  uitsluitend bij exacte representatie binnen bestaande prijsnauwkeurigheid.
  Geen afleiding bij gewicht, onzekere eenheid, ontbrekend aantal, conflicterende
  prijs- of kortingsinformatie. Een aangeleverde prijs blijft leidend. De
  originele bron blijft ongewijzigd; een afgeleide prijs is geen afzonderlijke
  bronobservatie of bewijs van de schapprijs.
- 3B: AH `packageTax.name = INCL.HEF.SUP` is expliciet inbegrepen in het
  artikelbedrag. Behoud deze per-artikelinformatie in de onveranderde digitale
  bron; maak geen tweede verschuldigde financiële bonregel aan. Afzonderlijke
  heffingen, statiegeld, koopzegels en kortingen behouden hun bestaande
  verwerking en controles. Geen afleiding van de betekenis uit een sluitende
  som alleen. Onbekende/conflicterende feiten blijven controleerbaar.
- De onafhankelijke vergelijking met de originele PDF (3C) blijft een apart
  bewijsdoel. Geen statusversoepeling, schemawijziging, historische automatische
  reparatie, productiehandeling of echte praktijkbondata in de repository.

### PO-besluit 11 december 2026 — originele digitale bonbestanden (3C)

- Bij ontvangst van een origineel digitaal bonbestand wordt de SHA-256 van
  de ontvangen bytes vastgelegd, niet van een later gereconstrueerde bon.
  De huidige AH-PDF-opslag hergebruikt de bestaande `_ah_pdf_sha256` in
  het door de database gehashte bron-JSON, ook voor gewone API-bonnen.
- Een werkelijk later ontvangen PDF bij een bestaande bron zonder digest
  krijgt een create-only capture-record gekoppeld aan de gecontroleerde
  bronhash; dit is bewijs van latere ontvangst, niet van de oorspronkelijke
  import en niet op zichzelf een database-verankerde digest. Een al bestaand
  bestand krijgt geen achteraf verzonnen oorsprongsbewijs. Een ontbrekend
  bestand met bekende digest mag alleen met exact dezelfde bytes worden
  aangevuld. Geen overschrijving van bronbonnen of gebruikerscorrecties.
- De bestaande alleen-lezen AH-PDF-vergelijking rapporteert de bestandsintegriteit
  apart van inhoudelijke vergelijking, en parseert geen conflicterende bytes.
  M0–M4 rapporteert de integriteitsstatus per bon. Zelfs overeenkomst met
  de PDF-parser is conditioneel bewijs, geen automatische goedkeuring of
  bewijs van artikelidentiteit, herkomst/echtheid of volledigheid.
- Alle huidige gestructureerde winkelbronnen hebben al een opgeslagen
  bron-JSON-hash. De actuele originele bestandsroute is AH-PDF; de Lidl-PNG
  is een vervangbare browserweergave en geen origineel winkelbestand.
  Nieuwe winkelroutes die originele documenten leveren volgen dezelfde
  vastlegging bij ontvangst, zonder de bestaande bestandscontracten te
  verruimen. Geen databasemigratie of retroactieve herstelactie.

### PO-besluit 11 december 2026 — Lidl naamcorrectiebewijs (meetpunt 4)

De alleen-lezen kwaliteitscontrole onderscheidt de opgeschoonde zichtbare
bontekst van de mogelijk uitgebreidere gestructureerde winkelnaam. De
opgeslagen gestructureerde naam moet overeenkomen met de uit de gehashte
bron gereplayde naam; de zichtbare correctie moet aantoonbaar uit de
bestaande technische tekstnormalisatie volgen. Controleer het bruto
regelbedrag vóór een expliciet aansluitende korting, respectievelijk het
uitgebreide bedrag van een bewezen gewichtsregel, naast de bestaande
hoeveelheids-, prijs-, rol-, eenheids- en kortingsvergelijking. Hergebruik de
bestaande normalisatie en gewichtsclassificatie. Voorkom dubbel gebruik van
bronregels; afwijkende of ontbrekende feiten, andere correctievelden,
onbewezen bronhashes en parser-review blijven controleerbaar. Overeenstemming
met de opgeslagen bron bewijst niet de auteur van een correctie, de
echtheid van de winkelbon of een Catalogusidentiteit. Geen verandering aan
de applicatieparser, aankoop-, voorraad-, matching- of statusautoriteit.


### Aanvullend PO-besluit 12 december 2026 — betrouwbare aankopen bij naamvarianten

De PO heeft de aanvulling op 1B/4A/26A goedgekeurd: bij dezelfde winkel en hetzelfde winkelartikelnummer mogen aantoonbaar betekenisloze naamverschillen een koppeling niet blokkeren. Bij een niet bewezen gelijke identiteit wordt de betrouwbare fysieke aankoop afzonderlijk verwerkt en blijft de onbevestigde bron beschikbaar voor Artikelbeheer. Geen automatische Catalogusclaim, geforceerde merge of verlies van een aankoop. Verschillende winkelnummers, andere huishoudens, nummerloze bronnen en originele bonteksten blijven beschermd. Een tegenstrijdige exacte identiteit, barcodebewijs binnen die identiteit, meerdere mogelijke doelen of onvolledig bewijs blijft expliciet geblokkeerd voor veilige beoordeling.

Eerste implementatiestap: dezelfde gedeelde voorraadresolver selecteert de bewezen exacte privé-identiteit per omschrijving binnen de SKU. Alleen de plaats van de zelfstandige qualifier 'bio' bij één ander woord wordt aanvullend gelijkgesteld bij privéartikelen; geen algemene token-sortering, fuzzy matching, afkortingenlijst of automatische interpretatie van afgekorte varianten. Andere namen zonder bewijs worden als afzonderlijke privé-identiteit geboekt via de bestaande writer en per transactie hergebruikt. Een reeds aan Catalogus gekoppeld artikel erft geen nieuwe naamvariant zonder bestaande strikte Catalogusautoriteit. De oorspronkelijke bronregistratie en centrale Werkvoorraad blijven ongewijzigd. De bestaande unit- en PostgreSQL-proeven worden uitgebreid met synthetische naamvarianten, afzonderlijke boeking, idempotentie en echte identiteitsconflicten. Praktijkherstel en technische gates zijn nog niet bewezen.


### DRIEL6 — verwerking en winkelstatus (12 december 2026)

Reparaties 2/3/6: ontvangst, persoonlijke importwachtrij, canonieke historische voorraad en finale onboardingbevestiging blijven afzonderlijke bestaande autoriteiten. De voorraadwriter slaat uitsluitend bij een werkelijk afgeronde incomplete projectie een huishoudgebonden hash van het volledige bron-/replay- en controlebewijs op in de bestaande settings; bij voltooiing vervalt die marker. Een gewijzigd bronbestand of andere projectie mag geen oude review erven. De bestaande onboardingroute onderscheidt getypeerde verwerking/onderhoud van definitief reviewbewijs. Geen nieuwe voorraadschrijver of wachtrij, geen nieuwe API-route of databasekolom. De bestaande frontendbevestiging blijft sessiegebonden wachten op normale verwerking zonder de oude 15-pogingengrens; een gecommitte review blijft een concrete fout. AH toont ook voorraadverwerking; reguliere Jumbo/Lidl (incl. desktoppreview) volgen dezelfde bestaande persoonlijke run-progress en tonen feitelijke onderhoudspauze, bevestigd resultaat of concrete fout. Herladen van een bevestigde persoonlijke AH-import hervat de controle, niet de bronimport. Geen herinlezing, nieuwe opslagroute of productieactie. Gerichte technische bewijsvoering en DRIEL6 blijven vereist.

Bij een rollback van een huishoudelijke voorraadpass wordt uitsluitend bij aantoonbaar dezelfde bronrevisie een afzonderlijke technische-foutmarker vastgelegd via de bestaande worker/savepoint. Onbewezen of gewijzigde bronnen krijgen die fout niet; latere geslaagde verwerking ruimt de marker op. De PostgreSQL-proef controleert normale achterstand, gecommitte review, foutstatus, gewijzigde bron en herstel. Globale workeruitval zonder aantoonbaar huishoudgebonden bronbewijs blijft onbevestigde verwerking, geen gefingeerde succesvolle of mislukte aankoop.


### DRIEL6 — mobiele presentatie en gerichte CI-reparatie

Reparaties 4/5: de bestaande Android-Lidl-watchdog maakte het verborgen winkelvenster bij een stilstand opnieuw zichtbaar. In de gepinde Capgo-versie 8.27.9 zijn `InvisibilityMode.FAKE_VISIBLE` (behoud verborgen viewport) en `ToolBarType.BLANK` (geen toolbar) gecontroleerd in de broncode. Gebruik de eerste uitsluitend voor Lidl; geen automatische show/reload-recovery, wel de bestaande begrensde fout- en hervatroute. Gebruik de tweede uitsluitend voor de eigen Inhuis-WebView, met bestaande safe-area-instellingen; laat externe winkels hun afsluitbediening behouden. Geen dependency-upgrade, tweede browser, native bridge- of beveiligingswijziging. De fysieke oorzaak/voltooiing blijft te valideren op de Android-APK.

CI vorige kandidaat: vier rode workflows. Drie tonen de ontbrekende module-import van SQLAlchemy text bij de onderhoudsstatus van persoonlijke historie; de bestaande autoriteitstest controleert nu normale, aangekondigde en actieve onderhoudsstatus na persoonlijke scope. De twee desktop/mobiele Jumbo-frontendgevallen verwachten voorheen alleen staging; zij bewijzen nu dat ontvangst nog geen voltooiing is, dat tussentijdse verwerking zichtbaar blijft en dat alleen actuele serverbevestiging voltooiing geeft, zonder extra staging. Geen verlaagde gates. Eerst de eerder gefaalde authorities opnieuw beoordelen; overige automatische routerselectie blijft ongewijzigd.


### DRIEL6 — reparatie 7: Laatst bijgewerkt

De bestaande persoonlijke historiequery geeft de laatst bevestigde aankoopdag terug. Die blijft onder `dates` en is uitsluitend de inclusieve technische checkpoint (incl. Lidl-windowservice). `sync_dates` is een afzonderlijk read-only veld op dezelfde endpoint. De bestaande runmanifestautoriteit legt atomair een daadwerkelijke scanvoltooiing vast in een gebruiker/huishouden/provider-gebonden setting; de canonieke wachtrij levert haar bestaande `finished_at`-bewijs. Pas bij volledige verwerking van de exacte manifest geeft de combinatie een synchronisatiedatum; lege en reeds bekende scans gebruiken hun eigen bevestigde scanmoment. De laatste bewezen datum blijft bij een volgende scan behouden. Oude scans zonder tijdsbewijs krijgen geen achteraf verzonnen synchronisatiedatum. Geen nieuwe tabel, migratie, queue of worker. AH behoudt zijn eigen persoonsgebonden last_sync_at-contract. UI- en backendtests controleren datumonderscheid, scope, pending/review, onbekend bewijs en lege scans. De praktijkproef blijft noodzakelijk.

### DRIEL6 — PO-rollback Lidl (12 december 2026)

Na de praktijkproef op f53dae3b met AH en Jumbo geslaagd en Lidl zonder geregistreerde importrun heeft de PO opdracht gegeven de laatste Lidl-specifieke wijzigingen terug te draaien. Herstel uitsluitend de native Lidl-browseropening en de begrensde watchdog-herstelroute uit bb2707ef, inclusief de bijbehorende contracttests. Verwijder FAKE_VISIBLE en herstel de eerdere standaardbrowsermodus, maximaal drie herstelpogingen en de eerdere hide/ack-logica. De eigen Inhuis-header zonder X, de gezamenlijke voorraad- en statusreparaties, synchronisatiedata, autorisatie en bronbehoud blijven behouden. De eerdere zichtbare Lidl-herstelovergang kan terugkomen; fysieke acceptatie blijft vereist. Geen nieuwe platform- of datamutatie.

### DRIEL7 — AH-aanmelding en importregie (12 december 2026)
**TEST_LEVEL_PROVISIONAL: L.** De praktijktest op 035caa8e bevestigt de gedeelde huishoudrelatie en uiteindelijk volledige koppeling van de ontvangen bonregels. Geen bewijs voor een verkeerd AH-account: de opgeslagen externe lididentiteit ontbreekt, de persoonlijke checkpoints overlappen niet. De AH-proxy hergebruikt de bestaande flow-/credentialautoriteit, maar namespaceert upstream cookies nu per unieke server-side installatie-ID van de aanmeldpoging; legacy en andere flowcookies worden nooit doorgestuurd. Geen wijziging aan externe SMS-beleid, tokenopslag, Lidl/Jumbo of voorraadschrijver. De bestaande AH-achtergrondworker leest onder zijn huishoudlock de canonieke persoonlijke onboardingstatus en stelt reguliere synchronisatie voor die eigenaar uit zolang de onboarding pending is. Andere leden behouden hun eigen synchronisatie. De bestaande OAuth- en workercontracttests bewaken flow- en gebruikersisolatie; fysieke login en nieuwe kandidaatchecks blijven vereist.

### DRIEL8 — AH gedeeltelijke ontvangst en feitelijke afronding (12 december 2026)

De persoonlijke volledige AH-scan moet exhaustief gepagineerd en exact verantwoord zijn. Wanneer minimaal één bon bekend of ontvangen is en uitsluitend expliciet toegelaten bron-/boninhoudsfouten overblijven, schrijft dezelfde credentialgebonden bewijsautoriteit een gedeeltelijk resultaat met gevonden en afgewezen aantallen. Geen succesbewijs bij incomplete enumeratie, identiteitsconflict, transportfout of onbekende fout. Het bestaande volledige bewijs blijft ongewijzigd. De onboarding mag met een gedeeltelijk resultaat uitsluitend eindigen na de bestaande canonieke historische voorraadcontrole van de ontvangen regels; geen nieuwe voorraadschrijver of goedkeuring van afgewezen bonnen. Tijdens verwerking geeft de bestaande 409-route veilige meetbare voortgang terug. Na bevestiging volgt de volgende winkel of het Dashboard, met een waarschuwing voor de ontbrekende bonnen. De bestaande AH-achtergrondcyclus herhaalt voor hetzelfde persoonlijke credential met gedeeltelijk bewijs de volledige historie (ook oude afwijzingen), tot volledige bevestiging. De expliciete aanmelding blijft persoonsgebonden. Geen automatische nieuwe login voor inhoudelijke bonfouten.

Praktijkbewijs op 035caa8e: uiteindelijk 4093/4093 gekoppelde regels, 460 bonnen, 1365 huishoudartikelen, 1353 voorraadposities; 8 AH-bonnen met totaalconflict niet opgenomen en 63 opgeslagen AH-bonnen met review-status. Deze laatste twee groepen zijn afzonderlijke bronkwaliteitsvragen. Geen versoepeling van de PDF-controle zonder concrete bronvergelijking. De oorzaak van de individuele afwijzingen is nog niet bewezen; voor de opgeslagen reviewgroep is de bestaande read-only PDF-vergelijking beschikbaar. Geen claim dat alle bronbonnen juist of volledig zijn. CI en praktijkproef op de nieuwe kandidaat blijven vereist.

### DRIEL9 — eerste performancecorrectie historische onboarding (13 december 2026)

**TEST_LEVEL_PROVISIONAL: L.** De praktijksituatie toont een actieve herkenningstransactie van circa 44 minuten, zonder waargenomen databaseblokkade in twee metingen. De oorzaak van de volledige looptijd is nog niet geprofileerd. De historische schrijver hergebruikt de reeds aanwezige exacte Catalogus-proofcache nu ook in de gedeelde receipt-to-stock-resolver, zodat dezelfde exacte winkel/nummer/label/barcode-tuple niet herhaald door de centrale bewijsreader hoeft. Geen andere matchingregel, geen cache over transacties heen en geen naamfallback. Centrale herkenning commit vóór de historische fase; ieder huishouden commit zijn eigen bestaande atomair berekende voorraadresultaat vóór het volgende huishouden. Dezelfde herkenningsvergrendeling blijft sessiegebonden over de fasen actief en wordt ook bij fout vrijgegeven; bij onzekere vrijgave wordt de verbinding geïnvalideerd. Classificatie commit eveneens per huishouden. Geen tweede writer, geen wijziging aan bronbonnen, geen herberekening in de browser. Testcontracten bewaken exacte cachegrenzen, zelfstandige commits en lockvrijgave. Praktijktijdwinst en actuele in-flight voortgang binnen één huishouden nog te bewijzen; geen claim van gemeten versnelling.

### DRIEL10 — echte tussentijdse voortgang en herstelregie (13 december 2026)

De bestaande AH-route rapporteert gemeten volledige-lijsttelling en per-bon-afhandeling via de bestaande persoonlijke statusroute. Het bestaande historische writerproces rapporteert per huishouden de feitelijk gecontroleerde bronregels, voorraadgroepen en fase. De vluchtige, thread-veilige telemetrie is uitsluitend informatief, bevat geen broninhoud, identiteit of credentials en verdwijnt na de writer/commit. Bij proceswisseling of herstart ontbreekt zij mogelijk; de canonieke databasecontrole blijft bepalend. Recente metingen maken dure volledige herreplay per browserpoll overbodig; zonder recente meting volgt de bestaande controle met een ruimere pollinterval. De frontend onderscheidt actuele meting, oude meting en nog onbevestigde verwerking, en toont aantallen/percentages alleen bij een bekend totaal. Geen vroegtijdige Dashboardbevestiging of tweede voorraadwriter. De voltooide AH-bewijstransactie wekt de bestaande worker opnieuw; bij busy/paused herprobeert de bestaande scheduler na 15s in plaats van 15 minuten. Anonieme fase-/huishoudduur wordt gemeten voor verdere performancevalidatie. De werkelijk behaalde doorlooptijd en proceshervatting op echte data zijn nog niet bewezen.

### DRIEL11 — AH-proxycookie-lifecycle (13 december 2026)

De browserproef toont een Nginx 400 Request Header Or Cookie Too Large direct na AH-aanmelding. De actuele cookieomvang is niet gemeten; de eerdere implementatie liet aantoonbaar lange upstream-vervaltermijnen en per-flow cookienamen achter zonder volledige opruiming. Behoud de afzonderlijke per-flow namespace en persoonsgebonden credentialbinding. Alle nieuwe proxycookies hebben maximaal de resterende levensduur van de flow; kortere expiratie en deletie blijven leidend. Expireer uitsluitend gereserveerde AH-proxycookies: oude zichtbare cookies bij launch/proxy, de geregistreerde exacte cookiepaden (alleen naam/pad, geen waarde) bij succes/fout callback. Late upstreamresponses na consume mogen geen nieuwe proxycookies zetten. Geen verhoging van Nginx-headerlimieten, geen Clear-Site-Data, geen verwijdering van Inhuis-authenticatiecookies of databasegegevens. Legacy cookies met onbekende paden kunnen alleen bij een passend verzoek worden opgeruimd; een browser die vóór de app al door Nginx wordt geweigerd moet eenmalig een schone browsersessie gebruiken of uitsluitend de sitecookies wissen. Regressies bewaken herhaalde login, expiry, callbackcleanup en late response. Werkelijke AH-browserproef blijft noodzakelijk.


## Aanvullend PO-besluit 14 december 2026 — bonnaamvarianten bij dezelfde winkelcode

**TEST_LEVEL_PROVISIONAL: L** — artikelidentiteit, bestaande centrale matching en historische voorraadketen.

Bij dezelfde winkel én hetzelfde bekende winkelartikelnummer mogen technisch opgeschoonde
omschrijvingen met aantoonbare afkortings-, afkappings- of woordvolgordevarianten als
kandidaten voor dezelfde artikelidentiteit worden behandeld. Dit is een aanvulling op 1B
en 3B uitsluitend voor kandidaatbeoordeling, geen autonome identiteitsbeslissing.
Betekenisdragende productkenmerken, aantallen, varianten en verpakkingsgrootten blijven
beschermd. Een gelijke winkelcode is geen GTIN en bewijst nooit zelfstandig equivalentie.

Gebruik de bestaande Artikelbeheer-Werkvoorraad en exact-tuple-bevestiging door een
bevoegde actor. Een plausibele bonnaamvariant met eenduidig bevestigd Catalogusanker
wordt zichtbaar in Matchen; zonder bewezen anker of bij conflicterende claims blijft
Identificeren de aangewezen route. Geen globale vrije naamalias, nieuw product,
automatische huishoudmerge of tweede matchingautoriteit. Na bevestiging hergebruiken
nieuwe imports de bestaande exacte bronkoppeling. Historisch herstel gebruikt de
bestaande gecontroleerde doublurereparatie, voorraadreplay en cadansberekening;
oorspronkelijke bonnen, handmatige instellingen en latere gebruikersacties blijven
beschermd. Alleen daadwerkelijk bewezen en veilig herstelbare gevallen muteren.


De expliciete Matchen-bevestiging mag bij zo'n variant uitsluitend de bestaande
claims van het geselecteerde, opnieuw exact bewezen Catalogusanker naast de nieuwe
exacte bonnaam laten bestaan. Alle andere barcodeclaims, wachtende koppelingen,
tegenstrijdige producten en niet-bevestigde ankers blokkeren. De bestaande
code-/tuplelocks en auditroute worden gebruikt. Automatisch Matchen krijgt
deze uitzondering niet; de oorspronkelijke bron, barcode en het Catalogusproduct
worden niet gewijzigd.

### Generieke praktijkcorrectie — voorlopige Catalogusclaims en hersteltrigger

**TEST_LEVEL_PROVISIONAL: L.** De bestaande centrale read-projectie houdt een classificatie-pending relatie zichtbaar, inclusief haar bewaarde product-/barcodebewijs en bestaande classificatieroute. Zij is geen definitieve bonidentiteit voor Matchen. De werkvoorraad markeert deze claim als te beoordelen; automatische exacte naamherkenning, variantvoorstellen en handmatige Matchen-bevestiging mogen haar niet als bevestigd anker gebruiken. Onafhankelijk bevestigde exacte bronrelaties blijven toegestaan zonder dat GS1/CBS-classificatie op zichzelf een identiteit bepaalt. De bestaande handmatige bevestigingsroute wekt na een werkelijk gecommitte nieuwe koppeling de bestaande herkennings-/historische voorraadworker. Geen tweede writer, nieuwe matchingmotor, naamalias, product-specifieke uitzondering of huishoudmutatie in de centrale API. Onbewezen naamvarianten blijven afzonderlijk met behoud van bonnen en aankopen totdat de bestaande identiteitsautoriteit voldoende bewijs heeft. Synthetische tests borgen staging, hergebruik, afwijzing en post-commit-volgorde. Praktijkbevestiging en historisch herstel blijven te bewijzen.

### Generieke praktijkcorrectie — verborgen voorlopige bronkoppelingen

**TEST_LEVEL_PROVISIONAL: L.** De werkvoorraad toont ook een nog opgeslagen voorlopige exacte bronkoppeling die de operationele Catalogusresolver afwijst. Deze blijft reviewbewijs, geen GTIN/identiteitsbewijs; een unieke expliciete OFF-stagingrelatie is via de bestaande bevoegde ontkoppelroute corrigeerbaar. Tegenstrijdigheden worden niet automatisch overschreven of verwijderd. Een onopgeloste bron met een wachtende winkelcodeclaim gaat naar beoordeling. Geen nieuwe writer of productgegevens in code.


### PO-besluit 14 december 2026 — Bijna op zonder historische inhaalvraag

**TEST_LEVEL_PROVISIONAL: L.** Behoud de bestaande bewezen aankoopkalender,
laatste vervangingshoeveelheid, minimumgrens, veilige groepsprojectie en
signalering. In het uitsluitend-historische, ongemuteerde baseline-pad is de
geschatte resterende voorraad vandaag `max(0, baseline - dagverbruik ×
verstreken dagen)`. Pas daarna wordt het verwachte verbruik binnen de effectieve
toekomstige horizon afgetrokken. Een negatieve horizonhoeveelheid is uitsluitend
toekomstige onvervulde behoefte, geen historische inhaalschuld en geen werkelijke
negatieve voorraad. De historische en actuele voorraad blijven ongewijzigd.
De bestaande `Te kopen`-berekening vult tot de streefvoorraad aan met die
horizonhoeveelheid; een expliciete positieve verpakkingsstap blijft leidend,
anders hele native koopeenheden (bij groepen de bewezen referentieverpakking).
De huidige minimumvoorraadroute, bestaande live-volumeprognoses, identiteiten,
hoeveelheidsconversies en instellingen blijven behouden. De afzonderlijke
onafhankelijke audit volgt dezelfde functionele regel zonder de runtimeformule
te importeren. Geen specifieke bon-, artikel- of huishoudgegevens in code.


### PO-besluit 15 december 2026 — uitbreiding 12B, stap 3D

De PO heeft de uitbreiding van besluit 12B expliciet goedgekeurd: eenduidig herkenbare levensmiddelen én niet-eetbare verbruiksartikelen mogen automatisch Ja krijgen; eenduidig herkenbare duurzame artikelen mogen automatisch Nee krijgen; bij onvoldoende of tegenstrijdig bewijs blijft de waarde Onbekend (NULL). Alleen de bestaande centrale taxonomie-authority en canonieke huishoudschrijfroutes zijn toegestaan. Geen merk-only-, substring- of identiteitsspeculatie voor de nieuwe categorieën. Bestaande bekende waarden, herkomst, beoordeling en artikelinstellingen blijven beschermd, behalve de reeds goedgekeurde bevestigde Catalogusvoorrang (13B). Automatisch Nee krijgt afzonderlijke herkomst automatic_negative; het bestaande afboekbeleid 14A/16A blijft leidend. Geen nieuwe matchautoriteit, schema, voorraadschrijver of directe datamigratie. Historische reparatie volgt de bestaande gecontroleerde replay en behoudt originele bonnen en handmatige voorraadcorrecties. Praktijkacceptatie volgt op de exacte kandidaat.


## PO-besluit 16 december 2026 — uitsluitingen (stap 5K)

**TEST_LEVEL_PROVISIONAL: L.** De PO bevestigt dat de gratis AH-MINI-promotieregel geen huishoudvoorraadartikel is. Voeg de exacte term MINI toe aan de reeds bestaande centrale AH-nulwaarde-campagnelijst. De bestaande bewijsvoorwaarden (AH, exacte genormaliseerde bonnaam, nulcode, geen barcode, nulbedrag en geen tegenstrijdige financiële componenten) blijven ongewijzigd. De betaalde AH MINI, genummerde echte producten, andere winkels en niet-geregistreerde gratis artikelen blijven buiten deze uitsluiting. Bewaar alle originele bronregels en bedragen. Gebruik voor historische correctie uitsluitend de bestaande bewaakte historische herstel- en replayroute; behoud gebruikerscorrecties en andere historie. Geen verwijdering van huishoudartikelen op naam.

Vervolgopdracht: maak het centrale register generiek, bewerkbaar in Artikelbeheer > Uitsluitingen. Alleen een actieve platform-Superuser in systeemcontext mag regels toevoegen, wijzigen, activeren of deactiveren; Frontteam, huishoudbeheerders, Platformbeheerder zonder Superuserrol en overige gebruikers krijgen geen schrijfrecht. Server en UI bewaken dit afzonderlijk. Traceer oude/nieuwe waarden, verantwoordelijke Superuser en tijdstip. Ondersteun specifieke winkel, exacte bonnaam, winkelartikelnummer, bedragvoorwaarden, reden en optionele geldigheid. Geldigheidsdatums van MINI zijn nog niet vastgesteld; de eerste correctie gebruikt de bestaande strikte nulwaarderegel. De configureerbare administratie, autorisatie en beheer-UI zijn nog afzonderlijke implementatiepunten, niet geleverd door deze seedwijziging.


### R1B–R4 — aanvullende praktijkbewijsroute (17 december 2026)

**TEST_LEVEL_PROVISIONAL: L.** De bestaande onafhankelijke audit krijgt een begrensde
nulbeginvoorraadroute: uitsluitend complete, exact gekoppelde actuele
bon-/import-/aankoopevents, geen eerdere fysieke bron in het beginvoorraadvenster,
geen onverklaarde mutaties, geen onopgeloste groep of interacterende actuele
groepsmutaties. Meerdere productdagen met automatische afboeking blijven zonder
afzonderlijk verbruiksbewijs onbewezen. Een bevestigde synoniemrelatie zonder
fysieke beginvoorraad is op zichzelf geen reden een fictieve nulboeking te maken.
De voorraadschrijver, bronbonnen en historische gebruikersdata blijven ongewijzigd.

De bestaande identiteitsdiagnose kan uitsluitend met expliciete lokale fase-A-optie
`--identity-review-details` de exacte nog te beoordelen winkelcode en bonlabels
rapporteren. De standaardrapportage blijft geaggregeerd. De bestaande centrale
identiteitsautoriteit en Artikelbeheer blijven beslissend; gemengde bewezen
Catalogus-/privébronidentiteiten zijn geen merge-bewijs. Geen nieuwe werkvoorraad,
matchautoriteit of mutatie.

De bestaande canonieke payment-only PDF-contracttest verbiedt expliciet een
approved-status zonder het oorspronkelijke reviewcontract. Financiële bronproof
is niet functionele bonacceptatie. De PDF-diagnose toont daarom apart welke
retained reviewgevallen volgens de bestaande exacte settlement-proof geen fysieke
actie vereisen; de ruwe PDF- en parserstatus blijven zichtbaar en onveranderd.
Geen automatische goedkeuring, voorraad- of spaartegoedtransactie; eventuele
wijziging van de functionele status vereist een afzonderlijk uitgewerkt
statuscontract en acceptatiebewijs.

De expliciete lokale fase-A-optie `--almost-out-projection` gebruikt een observer
in de bestaande `build_almost_out_items`-projectie (zelfde evaluator, prefetch en
filters als het endpoint). Vergelijk positieve én negatieve onafhankelijke
voorspellingen met dezelfde datum, horizon, individuele scope, modelbasis,
koopdagen, voorraad, minimum, signaal en opname in de backendprojectie. Verborgen,
gegroepeerde, ontbrekende of anders berekende uitkomsten blijven zichtbaar als
niet vergelijkbaar; geen tweede runtime-voorspelmotor, geen browseracceptatieclaim.
De normale endpointcaller geeft geen observer mee. De uitgebreide diagnose
blijft binnen dezelfde lokale read-only transactie. Nieuwe gerichte tests en
praktijkbewijs op exacte kandidaat vereist.


### Technische herstelreview: temporal inventory PostgreSQL-testinfrastructuur (17 december 2026)

TEST_LEVEL_PROVISIONAL: L. Aanleiding: kandidaat 8af6eed8, PostgreSQL test infrastructure boundary run 50022033936: de gewijzigde temporal-inventory-test gebruikte nog een SQLite-engine. De bestaande twaalf scenario's (inclusief exacte bonchronologie, migratie en fail-closed indexcontract) draaien voortaan in afzonderlijke schema's op een expliciet benoemde PostgreSQL-testdatabase. Geen productie- of migratiecodewijziging, geen wijziging aan de residual-scan of allowlist, geen releaseversiebump.

CI-optimalisatiereview: de bestaande gerouteerde Temporal inventory validation behoudt dezelfde padtriggers, workflow_dispatch en testset; één gedeelde PostgreSQL-service voor de twaalf scenario's, geen full-stack bootstrap of nieuwe workflow. Syntaxcontrole blijft voorafgaan aan de tests; de database-URL is verplicht in deze workflow en de fixture weigert een niet-afzonderlijke database. Geen interne carry-forwardclaim: de eerdere temporal-test- en infrastructuurfout moeten op de nieuwe kandidaat worden herbevestigd. Lokale runs zonder expliciete testdatabase slaan deze scenario's over, niet de CI-authority. Overige gates blijven intact. Werkelijke duur en uiteindelijke CI-uitkomst nog te verifiëren.


### 17 december — R2B/R3C/R4 vervolg na praktijkmeting 1.12.535

TEST_LEVEL_PROVISIONAL: L. DRIEL7 stage A op 1797baf9: 13 eerder niet-bewezen voorraadgevallen conditioneel verklaard; 655 ritmes overeenkomend, 8 exclusieve verzilveringen zonder voorraadactie, vier gemengde AH-identiteiten nog te beoordelen. Geen hardcoded SKU of artikelnamen. R2B: bestaande same-SKU-variantreview accepteert één alfabetische woordgrens als menselijke suggestie, zonder nieuwe automatische match, naamalias of writer; conflicterend Catalogus-/verpakkingbewijs houdt Identificeren open. R3C: Kassa-detail toont uitsluitend bij opnieuw geverifieerd origineel, exacte financiële regels en afwezige downstreamboekingen een afzonderlijke uitleg 'geen aankoop of voorraadboeking nodig'; de bestaande status-SSOT, technische review, goedkeuringscontracten en financiële administratie blijven ongewijzigd. Geen stilzwijgende goedkeuring. Een nieuwe functionele status of afrondingsactie vereist afzonderlijk contract en bewijs; deze stap sluit dat restpunt niet definitief af.

R4: stage A CLI weigert de oude applicatie-import expliciet; live geauthenticeerde huishoudbeheerder-route voert de reeds geladen canonieke Bijna op-evaluator met observer uit binnen een begrensde REPEATABLE READ READ ONLY-transactie. Alleen aggregaten en logische databasecontext verlaten de diagnose. Geen tweede evaluator, nieuwe datawriter of startup vanuit de diagnose. De expliciet opgevraagde desktop-kwaliteitsmeting op localhost gebruikt bestaande Button/feedback en sessie; standaardpagina ongewijzigd. Kassa gebruikt bestaande detailtekst en statusweergave, geen nieuwe statuskleur of token. Volledige browser-, werkvoorraad-, financiële afhandeling en R4-meetacceptatie blijven open; geen Ready, merge, release of gebruikersdatawijziging.
STYLEGUIDE_REASON: gebruik bestaande Button/feedback in opt-in diagnose en bestaande detailstatuspresentatie; geen nieuw component, kleur of lay-outstandaard.


### 17 december — gerichte CI-reparatie transactiegrens R3C/R4

TEST_LEVEL_PROVISIONAL: L. Zes gerouteerde browserworkflows op 9dfdc04f tonen dezelfde concrete PostgreSQL ActiveSqlTransaction-fout in get_receipt_detail: SET TRANSACTION ISOLATION LEVEL must be called before any query. De twee nieuwe read-only runtime-routes gebruiken nu één expliciete driver-level snapshotverbinding met SQLAlchemy execution_options (repeatable read, postgresql_readonly) vóór checkout; controleer werkelijke serverinstellingen en rollback ook bij fouten. Geen wijziging aan normale sessieautoriteit, bronbewijs, status-SSOT, voorraadwriter, voorspellingsberekening of poolglobale defaults. Bestaande CLI-route blijft ongewijzigd. Gerichte test op echte PostgreSQL-verbinding met poolhergebruik en reset, zonder datamutaties, plus statische routecontrole. De eerdere zes browserfouten en overige kandidaatgates moeten nog aantoonbaar groen worden; geen acceptatieclaim.


### R4B — afzonderlijke groepsscope na praktijkbewijs

TEST_LEVEL_PROVISIONAL: L. Op de voorgaande kandidaat waren 591 van 592 onafhankelijke voorspellingen conditioneel gelijk, zonder vastgestelde afwijking; één forecast werd wegens groep uitgesloten. Dit bewijst niet dat het een eenledige groep betreft. De bestaande live observer geeft nu ook het canonieke aggregatietype door. Een automatisch producttype met exact één lid, tevens de representant, heeft per definitie factor één en geen gecombineerde minimumvoorraad of kalender. Vergelijk uitsluitend onder alle eerdere datum-, horizon-, voorraad-, drempel-, model-, koopdag- en zichtbaarheidsvoorwaarden. Een meerledige, onbekende of ongeldige groep blijft een apart bewijsrestpunt; rapporteer uitsluitend redenaantallen, geen bronartikelen of private identifiers. Geen wijziging aan de groepsautoriteit, producttypeclassificatie, de productieve evaluator of voorraadschrijver. De bestaande kwaliteitsmeting en synthetische regressie controleren ook de negatieve uitkomst. Herhaal de live meting op de nieuwe kandidaat; geen claim dat het resterende werkelijke geval nu matcht.

R2C blijft een bevoegde Artikelbeheer-bevestiging van de exacte bronidentiteit en verpakking, niet een repo-hardcode of automatische samenvoeging. R3D: de bestaande status- en goedkeuringsautoriteit is niet gewijzigd; een afzonderlijk getest contract moet technische review en financiële afronding scheiden zonder fysieke boekingen of fictieve gebruikersgoedkeuring. Historische receipt-opslag, actuele Kassa en goedkeuring zijn verschillende feiten. Onboarding blijft afzonderlijk te valideren voor beheerder en genodigde, winkelaccounts en daadwerkelijke browseropvolging. Geen gegevens of credentials uit praktijkrapporten in de repository.


### R3D — financiële no-action-dispositie en bescherming van de aankoopautoriteit

TEST_LEVEL_PROVISIONAL: L. De bestaande expliciete approval-trigger en startup-reconciliatie herstellen parse_status=approved zodra approved_at is vastgelegd. Het hergebruiken van deze datum voor financiële afronding zou de technische bronreview overschrijven en de purchase-batchpoort openen. Daarom is financiële afwikkeling een afzonderlijk, read-only bewijsveld (financially_explained_no_physical_action), uitsluitend uit de bestaande exacte AH-PDF-, regel- en dependencyproof. De canonieke approval-writer hercontroleert deze proof na een receipt-lock en weigert vóór de eerste UPDATE of batch bij bewezen no-action, ook bij totals override; normale bonnen en onbewezen cases houden het bestaande reviewcontract. De bestaande detailactie wordt niet aangeboden bij bewezen no-action; geen alternatieve goedkeuringsroute, nieuwe statuskleur, datawriter, schema of financiële boeking. De functionele status-SSOT en de technische parserreview blijven intact. Stage A rapporteert de afzonderlijke aantallen historische/current/legacy/onzekere financiële gevallen met de bestaande cutoverclassifier. Historische bonnen blijven bewaard en buiten actuele Kassa-acties volgens bestaand contract; een actuele financiële bon blijft zichtbaar met no-action-uitleg. Geen automatische verwijdering uit Kassa of fictieve gebruikersgoedkeuring: een duurzame afzonderlijke afsluitactie voor actuele financiële bonnen vraagt een aanvullend lifecycle-contract. Regressies toetsen complete proof, onzekere/andere gevallen, lock, afwezigheid van mutaties en overrides. Praktijkbewijs voor de acht werkelijke bonnen blijft open.
STYLEGUIDE_REASON: behoud bestaande detailtekst en Button; uitsluitend de niet-toepasselijke gewone goedkeuringsactie wordt verborgen bij bewezen financiële no-action.


### R2C — exacte bronidentiteit zichtbaar in bestaande Werkvoorraad

TEST_LEVEL_PROVISIONAL: L. Concrete code-inconsistentie: het algemene operationele Catalogus-leespad kan bij een bekend winkelartikelnummer een bevestigde link van een andere bonnaam teruggeven, terwijl de historische/actuele voorraadresolver terecht de exacte winkeltuple vereist. In het ED2-overzicht verdwijnt zo een nog onbevestigde bron uit Identificeren/Matchen en erft deze mogelijk ook de barcode en ontkoppel-ID van een andere bron. Beperk de correctie tot digitale receipt-table-line-bronnen van AH/Jumbo/Lidl met een aantoonbaar afwijkende bevestigde labeltuple bij hetzelfde nummer, zonder exacte opgeslagen barcode/familyclaim. Bestaande staged/tegenstrijdige claims en bronbarcodebeoordeling blijven beschermd. Dezelfde bestaande variantreview bepaalt Matchen versus Identificeren; de algemene naamvoorstelroute en automatische naamwriter mogen deze onbevestigde tuple niet passeren. De bestaande expliciete Matchen-writer moet de gekozen zelfde-SKU-variant en het exacte bevestigde doel onder de bestaande locks herbewijzen. Geen nieuwe matchingmotor, naamalias, product-specifieke uitzondering, autorisatie, voorraadschrijver of huishoudmerge. Bij expliciet lokale stage-A-detailmeting wordt de volledige bestaande ED2-readprojectie vergeleken met alleen de reeds gerapporteerde huishoudbrontuples; uitsluitend de geobserveerde werkgebieden en redenaantallen worden toegevoegd, zonder platform-ID's, barcodes of andere huishoudgegevens. Geen automatische bevestiging. Synthetische tests voor exacte/afwijkende labels, andere winkel/nummer, pending, echte bronbarcode, handmatige en automatische blokkade en beperkte rapportage. De vier werkelijke bronparen en eventuele post-commit historische reparatie moeten in de lokale bevoegde Artikelbeheer-route worden bewezen; geen claim van uitgevoerde bevestiging.


### 20 december — PO-praktijktest DRIEL8: artikeldetail en statiegeld

De PO bevestigt voor kandidaat 1.12.560 dat desktop en Android dezelfde
voorraadtelling en sortering tonen. Detailopening voelt nog te traag.
Het detail gebruikt bij een exact huishoudartikel-ID de bestaande beperkte
voorraadprojectie (zonder GPC) en de bestaande detailresource met
`include_analysis=false`. Een event-read vraagt uitsluitend de bestaande
huishoudgebonden, exacte events op. Desktop Analyse vraagt de volledige
bestaande detailprojectie pas bij openen van die tab. De standaard API-contracten
voor andere callers blijven volledig; geen nieuwe data- of autorisatieroute.
Praktijkdoorlooptijd in DRIEL8 is nog niet gemeten op de aangepaste kandidaat.

Het bewerkbare veld Naam in dit huishouden toont Artikelnaam zolang geen
eigen naam is vastgelegd. Alleen een afwijkende naam wordt opgeslagen; wissen
herstelt de weergave van de gewone naam. De bestaande centrale huishoudaliaspolicy blijft ongewijzigd: catalogusverrijking mag geen
huishoudalias invullen of overschrijven. Bestaande waarden worden niet
autonoom gewist, omdat historische gebruikerskeuzes en automatisch ingevulde
waarden niet zonder herkomstbewijs te onderscheiden zijn.

Conform docs/implementation/LIDL-RECEIPT-QUALITY-AND-RETENTION.md:
afgekorte geprijsde bronregels met het begrensde statiegeldtoken
`st.geld` (bijvoorbeeld `6-pk ger.st.geld` en `8-pk blik st.geld`) zijn
financiele `deposit`-regels, geen voorraadartikelen. De centrale bronclassifier
wordt uitgebreid; de gewone productwoorden blijven onaangetast. Bonbedragen
en originele bronregels blijven bewaard. Geen filter op de naam in Voorraad.
De bestaande expliciete legacy-deposit-repair herkent deze bronregels nu ook;
het correctieplan en historische replay moeten per actuele runtime met
bronbewijs, backup en behoud van handmatig werk worden gevalideerd. Er wordt
geen automatische datamutatie of verwijdering van reeds geboekte stock uitgevoerd.
