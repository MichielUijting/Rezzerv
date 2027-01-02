# Inhuis UI-styleguide

Status: **canonieke UI-bron** voor gebruikerszichtbare vormgeving en interactiepatronen in Inhuis.  
Laatst inhoudelijk vastgesteld door de PO: 25 september 2026.
Aanvullend PO-besluit over de uniforme mobiele header en compacte Voorraad: 8 oktober 2026.

Deze styleguide is de actuele leesbare UI-bron voor nieuwe schermen en wijzigingen aan bestaande schermen. Historische styleguidedocumenten blijven audittrail, maar nieuwe UI-beslissingen worden hier geconsolideerd. Bij een conflict met een oudere UI-notitie geldt deze canonieke styleguide, tenzij de PO expliciet een nieuwere afwijking heeft vastgesteld.

De mobiele Voorraadbaseline is op **22 september 2026** ingezet en op **23 september 2026** door de PO verder verfijnd. De actuele variant combineert de rustige vlakke lijststructuur met de lichtgroene gevlekte Inhuis-achtergrond, een mobiele header via de centrale primaire kleurtoken (standaard `#005F6A`) en een gebruikersspecifieke onderste actiebalk. Eerdere Voorraad-borging geldt niet meer wanneer zij met dit nieuwere PO-besluit conflicteert.

Het mobiele **Voorraad-artikeldetail** is op **23 september 2026** naar dezelfde nieuwe mobiele richting gemigreerd. Het hoofdscherm Voorraad blijft de primaire lijstbaseline; het artikeldetail is de actuele detailbaseline voor gedeelde navigatie, kleur en artikelpresentatie.

Historische besluiten die hierin zijn opgenomen:
- `docs/Rezzerv-Styleguide_v05.08.md`: knoptekst is niet vet;
- `Rezzerv-Styleguide_v05.14.md`: niet-numerieke tabelkolommen links, numerieke kolommen rechts, met gelijke uitlijning voor titel/filter/cellen.

## Tabelcentrering: Platformbeheer → Gebruikers — 23 november 2026

Als een tabelgroep smaller is dan de beschikbare hoofdinhoud, wordt deze in beginsel **horizontaal gecentreerd**. Een bewust schermvullende tabel of tabel met horizontale scrollruimte behoudt de benodigde breedte en bediening; deze regel veroorzaakt geen globale wijziging aan `Table` of `DataTable`.

In **Platformbeheer → Gebruikers** heeft de tabelgroep maximaal 930 px breedte en staat deze met `margin-inline: auto` gecentreerd in de scherminhoud. Selectie van alle rijen, tabel, paginering en bulkacties blijven samen in dezelfde breedte. Op smalle schermen blijft de groep 100% van de beschikbare breedte gebruiken. Kolomuitlijning, filters, sortering, permissies, gegevens en gebruikersacties veranderen niet. De uitlijning wordt in de bestaande Playwright-test zowel op 1440 px als 390 px gecontroleerd.

## Afzonderlijke winkelonboarding — 25 november 2026

De winkelnaam krijgt links het herkenbare label uit het PO-ontwerp: wit `ah` op lichtblauw, zwart `J` op geel en wit `L` op donkerblauw. De drie kolomkoppen gebruiken de centrale primaire achtergrond en witte tekstkleur op de cellen zelf. Op smalle mobiele schermen blijven tabel en acties binnen de viewport; namen en statustekst mogen omlopen.

Na het aanmaken en inrichten van een nieuw huishouden toont Inhuis een zelfstandige
keuzetabel met **Albert Heijn**, **Jumbo** en **Lidl**, zonder hergebruik van de
reguliere pagina Instellingen → Winkelkoppelingen. Boven de tabel staat één vraag:
**Met welke winkels wil je koppelen om je kassabonnen op te halen?**

- De kolom **Ja** bevat per winkel een afzonderlijk rond selectievakje in de
  centrale primaire kleur (standaard `#005F6A`), met een wit vinkje. Meerdere
  winkels kunnen tegelijk worden gekozen.
- **Resultaat** gebruikt dezelfde winkelnamen, met verticaal gecentreerd
  statusicoon en label. Uitsluitend door Inhuis bevestigde resultaten krijgen
  lichtgroene (geslaagd) of lichtoranje (mislukt) rij-arcering. Een geopende
  website of onvoltooide browserstap blijft neutraal.
- De gekozen winkels volgen hun **bestaande** AH-aanmeldroute en
  Jumbo/Lidl-browseroverdracht; de gewone instellingen blijven ongewijzigd.
  Herhaald openen van een gekoppelde winkel is geen verplichte onboardingstap.
- Winkelkeuzes en resultaten worden duurzaam per actief huishouden bewaard via
  de beveiligde Inhuis-backend. Alleen een beheerder met
  `household_settings.manage` kan ze aanpassen. Een onvoltooide keuze wordt
  na opnieuw aanmelden aangeboden; **Later koppelen** laat het dashboard vrij.
- De oranje dashboard-introductieoverlay inclusief pijl is volledig verwijderd;
  afronding gaat rechtstreeks naar het dashboard zonder introductietrigger.
  Eventuele afzonderlijke onboardingpijlen blijven buiten deze correctie.
- Bij een actieve winkelimport blijft de tabel zichtbaar met de bestaande
  voortgangsbalk, maar worden de keuze- en dashboardacties tijdelijk verborgen.
  Na veilige ontvangst toont de teller het aantal in Kassa **verwerkte** bonnen.
  Een reeds gescande persoonlijke import wordt hervat zonder de winkelbrowser
  opnieuw te openen. Pas na serverbevestiging van alle geselecteerde resultaten
  volgt automatisch het dashboard; een echte fout blijft via de centrale
  feedback zichtbaar. Buiten actieve verwerking blijft de expliciete keuze
  om later te koppelen beschikbaar.
- Wanneer Platformbeheer automatische kassabonverwerking pauzeert, blijft de
  persoonlijke winkelkeuze zichtbaar met een blijvende gewone-taalmelding en
  de bestaande actie **Opnieuw controleren**. De keuze en ontvangen bonnen
  blijven bewaard; er wordt geen nieuwe winkel geopend zolang de pauze geldt.
  Een reeds volledig verwerkte run kan nog worden bevestigd. Een pauze is geen
  mislukte winkelkoppeling en leidt niet automatisch naar het dashboard.

## Snelle onboarding op één scherm — 23 november 2026

Voor nieuwe reguliere accounts toont **Account maken** uitsluitend de invoervelden **E-mailadres**, **Wachtwoord** en **Huishouden** (leeg verplicht veld met neutraalgrijze voorbeeldtekst Mijn huishouden; bij het eerste teken verdwijnt de volledige voorbeeldtekst, bij leegmaken keert deze terug; nooit automatisch opslaan als veldwaarde), één korte informatieve regel **Wat Inhuis · Aantallen · Alleen** en één primaire actie **Start Inhuis**. Het gebruiksprofiel en de aantallen worden standaard toegepast; de gebruiker hoeft daarvoor geen radioknoppen te bedienen. Geen afzonderlijke wachtwoordherhaling of verklarende kaarten. Na voltooide account- en huishoudinrichting volgt afzonderlijk **Winkels koppelen**, met de bestaande optie **Later**. De interactie blijft binnen de SPA zonder volledige paginaverversing.

De bestaande gecentreerde Inhuis-invoerkaart, centrale invoer- en knopcomponenten, kleur- en focusregels blijven leidend. Geen nieuw component voor de algemene vormgevingsbasis. Uitnodigingsregistratie en reeds begonnen profieltrajecten behouden hun eigen afhandeling.

## Artikelbeheer: verbruiksclassificatie en synoniemuitlijning — 9 december 2026

In Classificeren toont het geselecteerde Catalogusartikel de afzonderlijke bevestigde verbruikswaarde Ja, Nee of Onbekend, met onderbouwing. Bevestiging gebruikt de centrale feedback-overlay. Bij Synoniemen kan een bevoegde medewerker ook reeds bevestigde relaties selecteren voor **Classificaties beoordelen**. De keuze voor een conflicterende verbruiksclassificatie staat afzonderlijk van GS1 en CBS; annuleren verandert niets.

De twee bestaande DataTables in Synoniemen behouden op desktop gezamenlijk uitgelijnde koppen, tabelgebieden en paginering, ook wanneer de actieknoppen onder een tabel over twee regels lopen. Op mobiel blijven beide tabelpanelen onder elkaar staan, met acties na de paginering. De bestaande Button, DataTable, selecties, centrale meldingen, kleur- en typografietokens blijven leidend.

## Artikelbeheer: centrale classificatie- en synoniemacties — 19 november 2026

Catalogus heeft op desktop én mobiel geen aparte bulkknoppen meer voor **Artikelclassificaties toekennen** en **Synoniemenanalyse**. De Cataloguslijst en detailnavigatie blijven ongewijzigd; beveiligde diepe links blijven bereikbaar voor bestaande verwijzingen.

In Artikelbeheer → **Classificeren** staan de CBS-bulkknoppen onder de gepagineerde tabel. Ze gebruiken de centrale Inhuis-knop en expliciete bevestigingsmelding; de officiële categorie wordt gekozen via de reeds gedeelde classificatie-overlay. Het maximum van 100 artikelen per CBS-bewerking is zichtbaar zonder de grotere exportselectie ongedaan te maken.

In Artikelbeheer → **Synoniemen** gebruikt de rij met vier aantallen de bestaande tellerstijl (0, 1, 2, 3+) inclusief de actieve filterstatus, ook op smalle viewports. Het datumfilter en beide bestaande DataTables blijven onafhankelijk bruikbaar. Er is geen nieuwe kleur, losstaand tabel-/dialogcomponent of alternatieve mobiele navigatie geïntroduceerd.

## Bijna op: Voorspeltermijn en identiteitsgebonden productfoto — 16 november 2026

Bijna op (desktop én mobiel) toont boven de lijst de **Voorspeltermijn: N dagen** uit exact dezelfde huishoudinstelling als Instellingen → Bijna op. Een regulier huishoudlid of beheerder kan via **Wijzigen** het aantal hele, niet-negatieve dagen invoeren en expliciet opslaan of annuleren. Overige instellingen behouden hun bestaande schrijfrechten. Instellingen noemt het veld **Voorspeltermijn (dagen)**. Beide schermen laden de actuele huishoudinstelling en tonen na opslag onmiddellijk de nieuwe waarde. Als voorspelling is uitgeschakeld wordt dit naast de bewaarde waarde vermeld.

De bestaande Bijna-op-lijst toont alleen artikelen die aan de signaalregels voldoen. Bewezen overeenkomende Catalogusproducten en alleen aantoonbaar veilige synoniem-/producttypegroepen kunnen gezamenlijk worden geprojecteerd. Foto's komen eerst van het eigen artikel, vervolgens van een bevestigd groepslid en daarna van de bestaande exact-identiteits-/direct bevestigde synoniemresolver. Zonder betrouwbaar beeld blijft **Geen foto** correct; geen fuzzy naam- of GPC-breed plaatje tonen.

### Bijna op — Cataloguspresentatie bij bewezen bonmatches (16 november 2026)

De kolom **Huishoudnaam** en mobiele kaarttitel blijven de huishoudspecifieke
artikelnaam. **Productnaam** toont de werkelijke naam van het bewezen
Catalogusproduct, ook wanneer oudere huishoudartikelen slechts via een
bevestigde kassabonmatch, GTIN of `product_identities` aan de centrale
Catalogus verbonden zijn. De foto en bekende GS1-hiërarchie komen van
diezelfde bewezen product-ID. Zonder foto verschijnt de begrijpelijke
redenen **Geen bevestigde Cataloguskoppeling** of **Catalogus heeft geen
foto**. Op mobiel staat de reden in de reguliere contextregel, op desktop
naast de compacte foto. Een naamgelijkenis is op zichzelf nooit een
productidentiteit. De onderliggende voorraad, selectie, navigatie en
huishoudartikel-ID blijven ongewijzigd.

## Gedeelde tabel: horizontale scrollbar onder de laatste rij — 10 november 2026

Alle schermen die het standaard Inhuis-tabelcomponent `Table` / `DataTable` gebruiken, tonen een eventuele horizontale scrollbar **onder** de laatste zichtbare tabelrij. De scrollbar mag niet over de onderste rij, checkbox of tekst heen vallen. De gedeelde `.rz-table-wrapper` reserveert hiervoor een eigen onderruimte van 24 px en telt die mee in de maximale tabelhoogte. Dezelfde ruimte geldt voor de gespecialiseerde Voorraad- en winkelbatchtabellen. Paginering en bulkacties blijven buiten de tabelscrollcontainer staan; horizontaal scrollen verandert geen selectie of zichtbare regels.

## App-brede responsieve UI-selectie vanaf 25 september 2026

De keuze tussen desktop-/tabelpresentatie en een beschikbare mobiele presentatie is **uitsluitend viewport-gestuurd** en geldt app-breed:

- `<=720px` gebruikt de mobiele app-chrome en, waar een scherm al een mobiele variant heeft, die mobiele variant;
- `>720px` gebruikt de desktop-/tabelpresentatie;
- gebruikersrol, Superuser/Beheerder/Gebruiker, platformrechten, huishoudenstype en locatieconfiguratie bepalen **nooit** welke UI-variant wordt gekozen;
- Inhuis toont **geen functionele schakelaar** voor Mobiel/Tabel/Automatisch;
- op desktop/laptop kan de mobiele variant voor testen worden geactiveerd door de browserviewport responsief/smal te maken, bijvoorbeeld via de browser-device-mode (Ctrl+Shift+M waar ondersteund);
- tabletgedrag volgt dezelfde viewportregel; oriëntatie, split-screen of browserweergave kan daardoor de effectieve variant veranderen;
- locatieconfiguratie bepaalt alleen welke locatiegegevens, filters en sorteringen binnen een scherm beschikbaar zijn, niet de keuze van de schermvariant;
- toekomstige responsive schermwrappers gebruiken dezelfde centrale `MOBILE_APP_MEDIA_QUERY`/viewport-hook en introduceren geen eigen rol- of permissiegate voor presentatiekeuze.

## Gedeelde mobiele header en compacte voorraad — 8 oktober 2026

Voor alle **aangemelde Inhuis-schermen** op mobiele viewports (maximaal 720px) geldt één uniforme, sticky applicatieheader:

- De header wordt centraal gerenderd door `MobileAppChrome` via `MobileModuleHeader` en staat boven de scherminhoud, met `position: sticky; top: 0`. De Terug-knop blijft **in de header** zichtbaar tijdens scrollen, links uitgelijnd. De paginatitel staat ernaast en het Inhuis-logo staat rechts.
- De bestaande `BrandLogo` is de enige herbruikbare logobron voor de header; schermen onderhouden geen eigen mobiele woordmerken of afzonderlijke zwevende Terug-knoppen.
- In de mobiele app-shell zijn oude schermheaders niet afzonderlijk zichtbaar; op desktop blijven de bestaande headers en gebruikerscontext onveranderd.
- Dit contract geldt voor alle door de aangemelde router beschermde schermen, waaronder dashboard, Voorraad, Boodschappen, Uitpakken, Catalogus, Instellingen, onboarding, detailpagina's en platformfuncties. Publieke toegangsschermen (login, registratie en wachtwoordherstel) behouden hun eigen toegangspresentatie.
- De gedeelde Terug-knop bewaart bestaande uitzonderingen: vanaf Dashboard vraagt de knop bevestiging voor verlaten/uitloggen en in Kassa krijgt de actuele Kassa-flow eerst de gelegenheid interne navigatie af te handelen.

Voor de **mobiele Voorraadlijst** geldt daarnaast:

- Per artikel worden de classificatieregels `Brick` en `Productfamilie` niet getoond, zodat meer artikelen op het scherm passen. De GS1/GPC-gegevens blijven in het datamodel en bij zoeken beschikbaar.
- De pagineringscomponent heeft een normale tussenruimte van 12px boven de bediening en zit niet direct tegen de lijst.
- Bij gewone plus/min-/exacte voorraadwijzigingen verandert de zichtbare hoeveelheid direct, zonder succesmelding; bij een opslagfout herstelt de vorige hoeveelheid en verschijnt wel een foutmelding. Een geslaagde mutatie vereist geen volledige herlaadactie van de lijst.

## Mobiele Instellingenbaseline vanaf 27 september 2026

Voor **Instellingen** geldt op viewports van maximaal 720px dezelfde centrale mobiele app-chrome als voor de overige beveiligde mobiele schermen:

- de gedeelde **Terug**-knop en bottom-navigation komen uitsluitend uit `MobileAppChrome`; Settings-schermen bouwen geen eigen concurrerende mobiele navigatie;
- het hoofdscherm gebruikt compacte, touchvriendelijke instellingstegels per functionele sectie;
- invoervelden, selecties en primaire acties benutten de beschikbare mobiele breedte en hebben voldoende touchhoogte;
- modals blijven binnen de mobiele viewport en scrollen intern wanneer de inhoud hoger is dan het scherm;
- desktop-tabellen blijven boven 720px ongewijzigd; binnen Instellingen worden tabelrijen op mobiel als verticale kaarten gepresenteerd;
- iedere mobiele tabelcel toont het bijbehorende kolomlabel naast de waarde, zodat informatie niet betekenisloos wordt wanneer de desktopkop verdwijnt;
- kolom-resizebediening is op mobiel niet zichtbaar;
- autorisatie, routes, beschikbare velden en acties zijn identiek aan desktop; responsiviteit mag geen functionele rechten of gegevens verwijderen.

## Mobiel dashboard als landingspagina vanaf 2 oktober 2026

De mobiele landingspagina is vanaf deze wijziging een **dashboard** en geen tweede navigatiemenu:

- de vaste onderste actiebalk blijft de primaire mobiele navigatie naar modules;
- bovenaan het dashboard staat één compacte, horizontale statusregel met **Meldingen**, **Boodschappen** en **Nog opbergen**; ieder statusvlak is volledig aanklikbaar en opent de betreffende functionele flow;
- daaronder staan informatiegerichte dashboardtegels voor **Uitgaven t.o.v. vorig jaar**, **Uitgaven**, **Bezochte winkels** en **Begrote uitgaven**;
- dashboardtegels tonen een kernwaarde, korte vergelijking/context en een compacte grafische weergave;
- boven de grafieken staat één compacte schakelaar **Dagen / Weken / Maanden**; iedere keuze toont exact de laatste vier perioden;
- **Uitgaven t.o.v. vorig jaar** vergelijkt die vier perioden met exact dezelfde perioden één jaar eerder; de vergelijkingswaarden zijn lichtgroen;
- de overige historische vergelijkingsgrafieken vergelijken de vier huidige perioden met de vier direct voorafgaande perioden;
- **alle vier dashboardtegels** reageren op de periodekeuze; de begroting toont overeenkomstig de komende 4 dagen, 4 weken of 4 maanden;
- vergelijkingsgrafieken tonen een zichtbare verticale waarde-as; de actuele periode gebruikt de primaire donkergroene kleur en de vergelijkingsperiode een lichtgroene kleur;
- de tekst **Bekijk details** staat niet in de dashboardtegels; de volledige tegel blijft aanklikbaar;
- de gebruiker kan een dashboardgrafiek verslepen met muis of door aanraken en bewegen op het grafiekvlak; de overige grafieken herschikken direct;
- de dashboardvolgorde wordt per gebruiker lokaal bewaard en bij terugkeer naar het dashboard opnieuw toegepast;
- **Begrote uitgaven** wordt niet afgeleid van een simpel historisch weekgemiddelde, maar van verwachte **herhalingskoop** per artikel op basis van het historische koopritme en het verwachte volgende koopmoment;
- de status **Nog opbergen** opent rechtstreeks **Kassa > Bonnen** en niet de camera;
- de globale onderste actie **Meer** opent een apart overzicht met de overige beschikbare hoofdfuncties die niet al als recente acties onderin staan;
- een klik op een dashboardtegel opent een consistente drill-down met meer detail;
- een afzonderlijke staaf in een dashboardgrafiek is eveneens klikbaar/tikbaar en opent een drill-down die uitsluitend de bonnen, artikelen, winkels of verwachte herhalingskopen van precies die staafperiode en die reeks toont;
- de twee **Uitgaven**-grafieken stapelen elke staaf op basis van **GS1 GPC-familie**: maximaal vijf grootste productfamilies krijgen een eigen segment, kleinere families worden samengevoegd tot **Overig** en ontbrekende classificaties vallen onder **Niet ingedeeld**;
- ieder gestapeld segment is afzonderlijk klikbaar/tikbaar en filtert de staafdrill-down verder tot alleen die GPC-familie, **Overig** of **Niet ingedeeld**;
- de brede **Uitgaven**-drill-down toont daarnaast een zichtbaar blok **Per categorie** met dezelfde top-5/Overig/Niet-ingedeeld-logica, inclusief een gestapelde balk, bedragen en procentuele verdeling;
- vanuit een dashboarddrill-down opent **Open kassabon** altijd de bestaande mobiele **Kassa → Bonnen**-context en nooit de camerascan als eerste scherm;
- segmentbedragen worden per bon proportioneel aan de productregels aan het bonbedrag gekoppeld, zodat gestapelde segmenten samen exact het uitgavenbedrag van de staaf blijven vormen;
- bij vergelijkingsgrafieken blijft onderscheid bestaan tussen de huidige staaf en de lichtgroene vergelijkingsstaaf; de drill-down volgt exact de aangeklikte reeks;
- de dashboardtegels gebruiken de centrale primaire kleur, witte surfaces, `--radius-md` en uitsluitend de twee centrale tekstgroottes;
- de landingspagina toont niet daarnaast opnieuw grote actiekaarten voor Voorraad, Boodschappen, Kassa, Uitpakken, Catalogus en andere hoofdmodules;
- Gebruiker, Beheerder en Frontteamlid gebruiken hetzelfde huishoud-dashboard; Frontteamfunctionaliteit blijft aanvullend via de centrale navigatie beschikbaar;
- Superuser gebruikt het bestaande Superuser-beheercentrum als eigen dashboardingang;
- gebruikerszichtbare huishoudrollen heten **Gebruiker** en **Beheerder**; legacy technische role keys mogen intern blijven bestaan;
- Superuser, Platformbeheerder en IP-eigenaar blijven drie onderscheiden gebruikerszichtbare platformrollen: Superuser voor functioneel platformbeheer, Platformbeheerder voor technisch beheer/support en IP-eigenaar als beschermde hoogste bevoegdheid met beide sets plus speciaal rollenbeheer.

## Catalogus GPC-hiërarchie vanaf 3 oktober 2026

Voor de artikelcatalogus geldt:

- ieder catalogusartikel krijgt waar nog geen Brick is vastgelegd automatisch een best passende Brick uit de bestaande Nederlandse GS1 GPC-referentielijst; een bestaande handmatige/bevestigde Brick wordt nooit overschreven;
- vanuit die Brick toont ieder catalogusartikel automatisch de bijbehorende **GPC-familie**;
- de familie wordt niet handmatig dubbel opgeslagen maar afgeleid uit de centrale GS1-hiërarchie **Brick → Class/Groep → Family**; daardoor geldt dezelfde logica direct voor bestaande én nieuw geclassificeerde catalogusartikelen;
- de desktop-Catalogus toont **GPC-familie** als afzonderlijke sorteerbare en filterbare kolom en neemt de familie mee in export;
- de mobiele Catalogus en het Catalogusdetail tonen eveneens de GPC-familie;
- **Niet geclassificeerd** is alleen toegestaan als de Nederlandse referentielijst geen bruikbare kandidaat voor het artikel oplevert; dit wordt als uitzonderings-/datakwaliteitsgeval behandeld en mag niet de normale toestand van bestaande Catalogusartikelen zijn;
- gebruikerszichtbare GPC-labels voor **Brick**, **GPC-groep/Class**, **GPC-familie** en Segment komen uitsluitend uit de officiële Nederlandse GS1 GPC-publicatie;
- een Engelstalige naam is geen toegestane gebruikerszichtbare fallback; ontbreekt een Nederlands label lokaal, dan geldt dat als een onvolledige GS1-import/referentiedatafout die moet worden hersteld.

## Nederlandse GPC-hiërarchie in artikeloverzichten vanaf 3 oktober 2026

Voor **Catalogus, Voorraad, Bijna op en Boodschappen** geldt één centrale GPC-weergaveregel:

- GPC-identiteit wordt uitsluitend afgeleid via de canonieke productkoppeling: huishoudartikel → `global_product_id` → bestaande of automatisch afgeleide GPC Brick → `gpc_product_groups`;
- gebruikerszichtbare namen komen uit de bestaande Nederlandse GS1-referentielijst met `language_code = nl`;
- waar een canonieke productkoppeling bestaat, worden **Brick**, **GPC-groep/Class** en **GPC-familie** direct geprojecteerd voor zowel bestaande als nieuw toegevoegde artikelen; er is geen eenmalige artikelmigratie nodig;
- **Voorraad**, **Bijna op** en **Boodschappen** tonen de Nederlandse GPC-hiërarchie als artikelmetadata; desktopoverzichten ondersteunen zoeken/filteren op die GPC-tekst;
- de Catalogus blijft de centrale bron voor de GPC-classificatie en toont in elk geval de Nederlandse Brick/Producttype- en Familienaam; detail/classificatie toont de volledige hiërarchie;
- een puur lokale handmatige boodschappenregel zonder koppeling aan een huishoudartikel of Catalogusproduct krijgt niet op basis van alleen de artikelnaam een GPC-code toegewezen; naamgokken is niet toegestaan. Zodra zo'n regel canoniek wordt gekoppeld, verschijnt de Nederlandse GPC-hiërarchie automatisch;
- Engelse GPC-labels worden niet als gebruikerszichtbare fallback gebruikt.

## Mobiele Boodschappen-interactie vanaf 3 oktober 2026

Voor het mobiele scherm **Boodschappen** geldt aanvullend:

- een tik op een artikel onder **Nog te kopen** verplaatst het direct naar **In winkelwagen**;
- een tik op een artikel in **In winkelwagen** verplaatst het direct terug naar **Nog te kopen**;
- de eerdere selectiecheckboxen en bulkknoppen voor verplaatsen/verwijderen vervallen;
- iedere artikelrij toont rechts na `-` / aantal / `+` een afzonderlijke prullenbakknop;
- de prullenbakknop heeft dezelfde compacte breedte en dezelfde touchhoogte als de min- en plusknop en verwijdert alleen die artikelregel; het pictogram zelf is circa 25% groter dan de eerste implementatie zodat het duidelijk herkenbaar is;
- min, aantal, plus en prullenbak activeren niet per ongeluk de rijverplaatsing;
- als **In winkelwagen** leeg is, wordt onder de sectiekop geen extra leegtekst gerenderd; alleen de kop en teller 0 blijven zichtbaar;
- bij **Artikel toevoegen** verschijnt tijdens zoeken geen inline tekst **Zoeken…**;
- zoekresultaten worden als een zwevende **dropdown/overlay** direct onder het zoekveld getoond en nemen geen extra verticale ruimte in de schermflow in;
- een klik/tik op een bestaand zoekresultaat geldt direct als toevoegen; een aparte vaste knop **Toevoegen** wordt niet getoond;
- als de zoekactie geen kandidaat oplevert, verschijnt in dezelfde dropdown altijd de optie **Toevoegen: [ingevoerde tekst]** om het artikel uitsluitend aan de lokale boodschappenlijst toe te voegen;
- handmatige vrije invoer zonder zoekresultaat kan daarnaast met Enter worden toegevoegd.
- de actie **Boodschappen afgerond** staat rechtsonder onder de sectie **In winkelwagen**, na lijst en paginering, met duidelijke verticale tussenruimte zodat de knop niet tegen de lijst aansluit;


## Superuser-override mobiele actiebalk vanaf 7 oktober 2026

De Superuser kan platformbreed de mobiele actiebalk tijdelijk vastzetten via de instelling **Actiebalk vastzetten (Ja/Nee)** onder **Superuser → Actieknoppen**.

- standaardwaarde voor deze wijziging is **Ja**;
- bij **Ja** staan de vier primaire procesacties in deze vaste volgorde direct op de mobiele actiebalk: **Winkelen**, **Kassa**, **Uitpakken**, **Voorraad**;
- **Meer** blijft als vijfde bediening beschikbaar en bevat alle overige beschikbare hoofdfuncties;
- de vaste selectie vervangt zolang de instelling op Ja staat de normale selectie op basis van recente acties en de eerdere verplichte directe positie van **Bijna op**;
- bestaande routeautorisatie, rollen, permissies en functionele beschikbaarheid blijven leidend; de override verleent geen extra rechten;
- bij **Nee** gebruikt de mobiele actiebalk opnieuw de bestaande dynamische/recent-gebruikte selectie.

## Mobiele paginering en onderste actiebalk vanaf 5 oktober 2026

Voor mobiele viewports van maximaal 720 px gelden aanvullend de volgende app-brede presentatieafspraken:

- tabellen, kaartreeksen en andere gegevenslijsten tonen per pagina maximaal **10 voorkomens**;
- gedeelde mobiele lijsten gebruiken de centrale pagineringscomponent; schermspecifieke paginering wordt alleen behouden wanneer de backend al server-side pagina's van maximaal 10 levert, zoals de Catalogus;
- `MobilePagination` (`src/ui/MobilePagination.jsx`) is de canonieke centrale component voor mobiele paginering van reeksen en lijsten; nieuwe feature-specifieke mobiele paginering is niet toegestaan wanneer dit component volstaat;
- de regel geldt onder meer voor Voorraad, Catalogus, Bijna op, Boodschappen, Meldingen, Kassa en Uitpakken, inclusief bon- en bonregellijsten;
- paginering verandert uitsluitend de presentatie van de reeds beschikbare gegevens en geen autorisatie-, selectie-, filter-, sorteer- of domeinregels;
- de vaste onderste actiebalk toont bij de vier directe acties alleen het bestaande actie-icoon; uitsluitend **Meer** behoudt zichtbare tekst;
- de directe actie-iconen zijn **44 x 44 px**; dit is tweemaal de eerdere 22 x 22 px icoonmaat en verandert de centrale 14/16px teksttypografie niet;
- de mobiele content reserveert voldoende onderruimte voor de grotere vaste actiebalk zodat lijstinhoud, overlays en feedback niet achter de navigatie verdwijnen.

## Mobiele ontwerpbaseline vanaf 22 september 2026

Voor mobiele modulehoofschermen geldt, te beginnen met **Voorraad**, de visuele grammatica uit het door de PO aangeleverde ontwerpvoorstel:

- een rustige **lichtgroene gevlekte Inhuis-achtergrond** via de bestaande groene wallpaper; blur en zwevende glassmorphism-cards blijven vervallen;
- ieder beveiligd mobiel scherm krijgt vanuit de centrale `MobileAppChrome` linksboven de gedeelde knop **Terug** via `--color-mobile-ui-primary` (standaard `#005F6A`); een aanwezige module-/appheader reserveert hiervoor links ruimte en toont daarnaast de schermtitel en waar van toepassing het **witte Inhuis-logo**;
- één applicatiebrede primaire donkergroene/blauwgroene tokenfamilie met standaardkleur **`#005F6A`** voor headers, primaire knoppen, tabelheaders, voorraadmutatieknoppen, focusaccenten en actieve mobiele accenten; er wordt geen tweede primaire donkergroene tint gebruikt;
- zoeken en filters staan compact boven de inhoud, zonder een grote omhullende filtercard;
- de voorraadlijst vormt één rustige witte lijstgroep met subtiele scheidingslijnen; iedere rij toont productfoto, artikelnaam, ondersteunende metadata, hoeveelheid en chevron;
- geen losse verhoogde card per voorraadartikel en geen decoratieve schaduwen als hoofdstructuur;
- een vaste witte onderste actiebalk met maximaal vier door de **huidige gebruiker recent gebruikte en nog beschikbare acties**, waarbij de **actief geopende module altijd wordt uitgesloten**, aangevuld met beschikbare andere acties wanneer nog onvoldoende gebruikshistorie bestaat, plus altijd **Meer** als laatste item;
- de bestaande actie **Incidentele aankoop** blijft functioneel beschikbaar, maar staat als compacte groene actie bij de lijstcontext en is niet langer een grote sticky knop boven een apart inline meldingenblok;
- alle bestaande data-, autorisatie-, huishoudisolatie-, detailroute- en filterfunctionaliteit blijft leidend. Dit PO-besluit wijzigt de presentatie, niet het domeinmodel.

Andere mobiele kernschermen worden niet stilzwijgend meegewijzigd. Totdat zij expliciet worden gemigreerd mogen zij tijdelijk nog de eerdere visuele shell gebruiken. Nieuwe of aangepaste tests borgen de actuele groene wallpaper, maar mogen blur, individuele zwevende schaduwcards of de oude sticky CTA niet opnieuw afdwingen.


## Platformbrede primaire Inhuis-kleur vanaf 5 oktober 2026

De primaire Inhuis-kleur is een **platformbrede functionele weergave-instelling** en geen persoonlijke apparaatvoorkeur.

- de standaardkleur blijft `#005F6A`;
- alleen een bevoegde **Superuser** kan de primaire kleur wijzigen of naar de standaard terugzetten;
- de ingestelde kleur geldt voor alle gebruikers en apparaten via de centrale primaire kleurtokens en wordt bij het laden centraal toegepast;
- een aangepaste kleur moet voldoende contrast met witte tekst behouden; minimaal WCAG-contrastverhouding 4,5:1;
- gewone huishoudinstellingen tonen geen eigen primaire-kleurkiezer;
- deze platforminstelling wijzigt geen autorisatie-, huishoud- of functionele domeingrenzen.

## Ontwerpprincipes

Inhuis is:
- rustig en overzichtelijk;
- huiselijk en warm zonder decoratieve drukte;
- eenvoudig te begrijpen zonder technische voorkennis;
- mobiel eerst voor de kernflow;
- consistent: dezelfde functie ziet er op verschillende schermen hetzelfde uit.

Visuele hiërarchie ontstaat primair door positie, witruimte, gewicht, kleur en surface, niet door veel verschillende lettergroottes of losse schermspecifieke patronen.

## Typografie

Centrale tokens:
- `--font-family-base`: `Arial, sans-serif`
- `--font-size-ui-body`: `14px`
- `--font-size-ui-title`: `16px`

Regels:
- gebruikerszichtbare tekst gebruikt Arial;
- per applicatiescherm zijn exact twee tekstgroottes toegestaan;
- `14px` is de normale UI-maat voor labels, invoer, filters, knoppen, badges, metadata, tabeltekst en toelichtingen;
- veldlabels, de geselecteerde waarde van een dropdown en de opties in de geopende dropdownlijst gebruiken dezelfde `14px` bodymaat; een dropdown introduceert geen grotere tekstmaat;
- `16px` is voor schermtitels, sectietitels en expliciete hoofdnadruk;
- extra hiërarchie komt uit gewicht, kleur en witruimte, niet uit een derde tekstgrootte;
- knoptekst gebruikt normaal gewicht (`font-weight: 400`) en is niet vet;
- titels/hoofdnadruk mogen semibold/bold zijn wanneer dat voor hiërarchie nodig is;
- decoratieve iconen en symbolen zijn geen tekst en mogen onafhankelijk worden geschaald;
- nieuwe UI-code introduceert geen derde gebruikerszichtbare tekstmaat;
- de twee mobiele referentieschermen worden beoordeeld op de **uiteindelijk gerenderde** typografie: centrale normalisatie naar `14px`/`16px` is leidend boven historische lokale CSS-declaraties met andere maten.

## Kleuren

Centrale tokens:
- `--color-brand-primary`: `#005F6A` — centrale brand-/interactiekleur;
- `--color-ui-primary`: `#005F6A` — dezelfde centrale primaire UI-kleur voor desktop, tabellen en gedeelde componenten;
- `--color-mobile-ui-primary`: `#005F6A` — dezelfde centrale primaire UI-kleur voor mobiele headers, acties, steppers, focusaccenten en passieve feedbackoverlays;
- deze drie tokens mogen niet naar verschillende donkergroene/blauwgroene hexwaarden divergeren; de standaardwaarde is `#005F6A`.
- **Instellingen → Weergave** mag op het huidige apparaat één afwijkende donkere hoofdkleur kiezen; die runtimevoorkeur overschrijft alle drie primary-tokens tegelijk en wordt lokaal in de browser bewaard. **Standaard herstellen** zet alle drie terug op `#005F6A`.
- de instelbare hoofdkleur moet met witte tekst minimaal WCAG-contrast 4,5:1 behouden; te lichte kleuren worden geweigerd.
- `--color-ui-primary-text`: `#FFFFFF` — witte tekst en iconen op primaire blauw-groene surfaces;
- `--color-brand-light`: `#D9F5E0`;
- `--color-text-primary`: `#1A1A1A`;
- `--color-text-inverse`: `#FFFFFF`;
- `--color-border-default`: `#CFE8D6`;
- `--color-table-grid`: `#8FD19E`.

Gebruik:
- op **lichtgroene knoppen of lichtgroene interactieve knoptoestanden** is de tekst/iconkleur altijd de centrale donkergroene primaire kleur; witte tekst is daar niet toegestaan;
- witte knoptekst is alleen voor voldoende donkere primaire surfaces bedoeld;
- `#005F6A` is de standaard primaire Inhuis-UI-kleur; alle primaire surfaces lezen de centrale tokens zodat een geldige lokale Weergave-voorkeur applicatiebreed tegelijk doorwerkt;
- tekst en iconen op `#005F6A` gebruiken centraal `#FFFFFF`; dit geldt applicatiebreed voor primaire gekleurde surfaces en vervangt de eerdere donkere tekstkleur;
- `#005F6A` blijft de brand-ink voor tekst, iconen, focus/accent en geselecteerde status op lichte of witte surfaces;
- normale tekst gebruikt de primaire donkere tekstkleur;
- lichte groentinten zijn ondersteunend en concurreren niet met de primaire actie;
- de legacy-tokens `--rz-accent` en `--rz-green-dark` worden centraal gekoppeld aan `--color-ui-primary`; zij definiëren nooit een eigen donkergroene waarde;
- voeg geen nieuwe dominante merkkleur toe zonder expliciete PO-beslissing en styleguide-update;
- witte tekst op gekleurde primaire surfaces blijft verplicht; dit geldt zowel op `#005F6A` als op de mobiele Voorraadpilottint `#005F6A`;
- fout-, waarschuwing- en succeskleuren mogen semantisch afwijken, maar worden niet als alternatieve merkkleur ingezet.

## Spacing, radius en elevation

Centrale spacingtokens:
- `--space-xs`: `4px`
- `--space-sm`: `8px`
- `--space-md`: `16px`
- `--space-lg`: `24px`
- `--space-xl`: `32px`
- `--space-mobile-field-inline`: `1ch`

Centrale radiustokens:
- `--radius-sm`: `4px`
- `--radius-md`: `6px`
- `--radius-lg`: `14px`

Centrale elevationtokens:
- `--elevation-0`: `none`
- `--elevation-1`: `0 2px 6px rgba(0,0,0,0.10)`
- `--elevation-1-hover`: `0 4px 10px rgba(0,0,0,0.14)`
- `--elevation-2`: `0 10px 24px rgba(0,0,0,0.18)`
- `--elevation-3`: `0 18px 40px rgba(0,0,0,0.28)`

Regels:
- nieuwe gedeelde componenten gebruiken waar mogelijk de centrale tokens;
- willekeurige bijna-gelijke spacing- of radiuswaarden worden niet als nieuwe standaard toegevoegd;
- op mobiel hebben veldachtige rijen links en rechts standaard ongeveer één teken (`1ch`) interne ademruimte; bestaande grotere padding van echte invoervelden blijft behouden;
- de `1ch`-binnenmarge hoort bij de mobiele rijcomponent zelf en blijft dus gelden bij browserzoom of responsive emulatie, onafhankelijk van CSS-breakpoints;
- als een bestaande afwijking wordt aangeraakt, wordt bewust gekozen: behouden als expliciete uitzondering of convergeren naar een centraal token.

## Schermopbouw

Voor mobiele modulehoofschermen is de standaardvolgorde:
1. compacte moduleheader;
2. zoeken/filteren/context;
3. hoofdinhoud in lijst/cards/tabel;
4. één dominante primaire actie waar nodig;
5. vaste `MobileRecentActionsBar` onderin op ieder beveiligd mobiel scherm.

Alle onderdelen volgen één horizontale uitlijning en herhaalbare spacing. De vaste onderste navigatie is onderdeel van de centrale mobiele applicatieshell en wordt niet meer per scherm geïmplementeerd.

Voor de mobiele Voorraadpilot geldt:
- de hoofdinhoud staat gecentreerd en wordt niet breder dan circa `640px`;
- op smalle mobiele breedtes is circa `10px` horizontale buitenruimte de referentie; op ruimere mobiele breedtes circa `14px`;
- de lijst gebruikt subtiele scheidingslijnen in één surface in plaats van verticale ruimte tussen losse cards;
- de scherminhoud reserveert onderaan voldoende ruimte voor de vaste onderste navigatie plus `env(safe-area-inset-bottom)`.

## Passieve meldingen op mobiel

Passieve succes- en informatiemeldingen gebruiken uitsluitend de centrale `AppFeedbackProvider/useAppFeedback` en worden op mobiele schermen als **overlay** gerenderd:
- de melding neemt geen ruimte in de documentflow in en schuift onderliggende inhoud nooit op;
- de mobiele overlay gebruikt `--color-mobile-ui-primary` (standaard `#005F6A`);
- één klik/tap **op de melding** sluit de melding;
- één klik/tap **elders op het scherm** sluit de melding;
- zonder gebruikersactie verdwijnt een passieve melding automatisch na **maximaal 3.000 ms**;
- een scherm maakt hiervoor geen lokale inline succes-/foutmelding of eigen timer;
- interactieve bevestigingen, formulieren, technische-detaildialogen en voortgangsfeedback zijn niet transient en verdwijnen niet automatisch; zij blijven de bestaande AppFeedback-dialogsemantiek volgen.

Op ieder beveiligd mobiel scherm staat de feedbackoverlay boven de vaste `MobileRecentActionsBar`, zodat melding en navigatie elkaar niet afdekken.

## Mobiele artikelbeelden en scanner vanaf 2 oktober 2026

Voor artikelpresentatie en mobiel scannen geldt aanvullend:

- de artikelfoto's in lijsten behouden hun bestaande compacte afmetingen; de 40%-vergroting geldt **niet** voor de lijstweergave;
- een beschikbare artikelfoto is overal waar de gedeelde artikelbeeldcomponent wordt gebruikt aanklikbaar en opent een schermvullende overlay; een volgende klik/tap sluit de overlay;
- de foto in die overlay wordt circa **40% groter** weergegeven dan de eerdere overlaypresentatie; de donkere overlayachtergrond en onvervormde beeldverhouding blijven behouden;
- de centrale mobiele **Terug**-knop blijft de enige terugbediening in de app-chrome, is compact en staat links in de header; schermen bouwen geen tweede concurrerende Terug-knop;
- wanneer live barcodecamera in een mobiele browser niet beschikbaar is of faalt, blijft de scanactie herstelbaar via de native camera-/fotokeuze van het apparaat;
- op de mobiele startpagina wordt **Meldingen** niet als extra losse actiekaart gedupliceerd wanneer het aparte meldingenoverzicht bovenaan al doorklikbaar aanwezig is; Meldingen blijft wel beschikbaar voor de centrale onderste actiebalk.

## Mobiele navigatie

Inhuis gebruikt op mobiel twee navigatieniveaus:
- hoofdmodules worden rechtstreeks geopend vanuit de centrale hoofd-/tabnavigatie;
- details en vervolgstappen liggen op een navigatiestack boven de module waaruit zij zijn geopend.

Voor de browserapp geldt:
- de browsergeschiedenis blijft de inhoudelijke bron voor terugnavigatie;
- elk beveiligd mobiel scherm toont linksboven de gedeelde knop **Terug** vanuit `MobileAppChrome`; alleen het centrale `MobileBackControl` mag `navigate(-1)` gebruiken en valt zonder bruikbare geschiedenis veilig terug op `/home`;
- schermspecifieke terugknoppen of hard gecodeerde terugroutes zijn niet toegestaan;
- een detailroute wordt normaal via routing geopend;
- terugkeren naar een lijst hoort zoek-/filter-/sorteringscontext en scrollpositie zo veel mogelijk te behouden.

Voor een native mobiele shell geldt hetzelfde route-/stackmodel, maar zonder zichtbare browserbediening:
- terugpijl, iOS edge-swipe en Android systeem-back voeren semantisch dezelfde stap terug uit;
- terug betekent terug naar de herkomstcontext en niet naar een hard gecodeerde hoofdmodule;
- een sprong naar een hoofdmodule is een modulewissel en geen terugactie.

## Header en branding

De bestaande generieke/desktopheader blijft:
- standaard `58px` hoog op grotere schermen;
- `--color-ui-primary` (standaard `#005F6A`) met witte titel/iconen;
- gebruikerszichtbaar merk **Inhuis**; interne technische naamgeving `Rezzerv` wordt niet als gebruikersmerk getoond.

Voor de mobiele Voorraadbaseline geldt:
- compacte gekleurde header via `--color-mobile-ui-primary` (standaard `#005F6A`);
- schermtitel **Voorraad** links;
- wit Inhuis-logo rechts;
- geen desktopachtige huishoudenregel of userbox in de module-root;
- de browser-/native shell en onderste actiebalk leveren de overige appcontext;
- detail- en nog niet gemigreerde schermen mogen tijdelijk de bestaande header houden totdat zij expliciet worden omgezet.

## Mobiele achtergrond en surfaces

Voor de mobiele Voorraadbaseline:
- pagina-achtergrond gebruikt de bestaande lichtgroene gevlekte `/inhuis-green-wallpaper.svg` op een lichte groene basis;
- de oranje wallpaper is geen Voorraadbaseline;
- blur/glassmorphism is niet toegestaan als hoofdstructuur;
- zoeken en filters staan compact op de pagina zonder verhoogde omhullende card;
- voorraadartikelen staan in één witte lijstsurface met subtiele scheidingslijnen;
- individuele voorraadregels hebben geen decoratieve elevation of zwevende-cardpresentatie;
- focus-, hover- en active-status blijven duidelijk zichtbaar.

Het nog niet gemigreerde **Voorraad-artikeldetail** mag tijdelijk de oudere groen gevlekte surface behouden; die tijdelijke detailstijl is geen precedent voor nieuwe modulehoofschermen.

## Mobiele referentieschermen

### Referentie A — mobiele lijstweergave: Voorraad

**Voorraad** is vanaf 22 september 2026 de concrete visuele referentie voor nieuwe mobiele module-/lijstschermen.

Vaste kenmerken:
- compacte gekleurde header met **Voorraad links** en het witte Inhuis-logo rechts;
- zoekveld als eerste ingang, gevolgd door compacte locatie-/artikelgroep-/sorteerfilters; artikelsortering biedt **Naam A–Z** en **Naam Z–A**, terwijl sortering op aantal niet wordt aangeboden;
- iedere voorraadregel toont voor bevoegde Beheerder direct `−` vóór en `+` na het aantal; `−` boekt exact één eenheid af via de bestaande inventory-eventlogica en `+` verhoogt exact één eenheid via de bestaande handmatige voorraadcorrectie; na iedere mutatie wordt de backendvoorraad opnieuw geladen;
- interactieve zoek-/select-/actievelden hebben minimaal circa `44px` touchhoogte;
- aantalscontext en de bestaande actie **Incidentele aankoop** staan compact boven de lijst;
- één witte lijstcontainer met subtiele horizontale scheidingen;
- iedere rij toont waar beschikbaar een representatieve productfoto, artikelnaam, ondersteunende metadata, hoeveelheid en chevron;
- de hele rij is het detailklikdoel;
- geen afzonderlijke schaduwcard, wallpaper, blur of sticky schermbrede CTA per artikel;
- vaste witte onderste actiebalk met maximaal vier recent gebruikte, voor de huidige gebruiker nog beschikbare acties en altijd **Meer** als laatste item; de actieve module zelf wordt bewust niet in die balk getoond;
- onderaan wordt altijd ruimte gereserveerd voor de navigatie en safe-area.

### Referentie B — mobiel detailscherm: Voorraad-artikeldetail (tijdelijk legacy-visueel)

Het bestaande Voorraad-artikeldetail blijft voorlopig functioneel en visueel ongewijzigd. De bestaande plus/min-, locatie-, instellingen- en snelle-actiescontracten blijven geldig, maar de oudere wallpaper/card-shell is **niet** meer de visuele bron voor nieuwe mobiele schermen.

Bij latere migratie van het detailscherm wordt de presentatie naar Referentie A en het PO-ontwerpdocument gebracht zonder het domeinmodel, API's of voorraadmutaties te wijzigen.

### Typografie, touch en routes

Voor de nieuwe Voorraadbaseline blijven de generieke toegankelijkheidscontracten van kracht:
- uiteindelijk gerenderde tekst gebruikt `14px` body en `16px` titel/hoofdnadruk;
- interactieve primaire touchdoelen zijn minimaal circa `44px` hoog;
- productthumbnail blijft waar beschikbaar circa `52 × 52px`;
- alleen bestaande geautoriseerde routes worden in de onderste navigatie opgenomen; een ontwerpitem zonder werkende appfunctie wordt niet als dode navigatie nagebouwd.

## Meldingen en feedback

De centrale authority voor feedback is `AppFeedbackProvider/useAppFeedback`. Schermen maken geen eigen tijdelijke succes-, info-, waarschuwing- of foutbalk wanneer deze centrale component het patroon afdekt.

### Platformbeheer → Gebruikers: centrale actiebevestigingen (22 november 2026)

- **Gebruiker schorsen**, **Schorsing opheffen** en **Gebruiker definitief verwijderen** openen elk de bestaande centrale interactieve `AppFeedbackProvider`-overlay, nooit een losse bevestigingskaart onder de gebruikerslijst.
- Het bevestigingsvenster is ondoorzichtig, modaal en blijft open tot **Annuleren** of expliciete bevestiging. Klikken buiten het venster mag geen accountactie uitvoeren. Tijdens verwerking is een herhaalde bevestiging geblokkeerd.
- Verwijderen toont de gevolgen en een apart invoerveld **binnen dezelfde overlay**. De centrale melding ondersteunt een optionele exacte invoerwaarde (`matchValue`): de definitieve actie blijft uitgeschakeld totdat de tekst exact klopt. Serverautorisatie en bevestigingsvalidatie blijven verplicht.
- Laden en controleren, succes, fouten en geweigerde acties lopen eveneens via de centrale feedbackcomponent. Een mislukte actie verandert geen weergegeven accountstatus; de fout blijft bij de bevestiging zichtbaar of wordt als centrale foutmelding met **OK** getoond. Lege lijsten en gewone statusvelden blijven normale scherminhoud.
- **Overzicht en selectie:** alle gebruikers worden getoond in de bestaande centrale `DataTable`, met standaard sortering, kolomfilters, resize en paginering van acht regels; geen losse gebruikerskaarten. De eerste kolom bevat een rijcheckbox, de kolomkop selecteert de huidige pagina en **Alle rijen in de tabel** selecteert alle gefilterde pagina's. Selecties blijven bij navigatie en filters bestaan, totdat zij bewust worden gewist of succesvol verwerkt.
- **Tabelgebonden uitlijning (PO, 22 november 2026):** het gebruikersoverzicht heeft één begrensd, responsief tabelpaneel (maximaal 930 px). De selectievakjes **Alle rijen in de tabel** staan rechtsboven binnen diezelfde breedte; de paginering staat gecentreerd onder de tabel, met de bulkacties op de volgende, rechts uitgelijnde regel **binnen het tabelpaneel**. Bij kleinere schermen breken de knoppen binnen het paneel af en blijven de tabelkolommen in hun eigen horizontale scrollgebied. Geen van deze onderdelen mag tot de rechterkant van de volledige pagina uitschuiven. De gebruikers-ID is een intern identificatieveld en verschijnt niet als kolom of in de gebruikers-CSV. Het bovenste technisch-uitlegpanel vervalt; de centrale paginakop blijft.
- **Bulkacties onder de tabel:** **Exporteren**, **Schorsen**, **Schorsing annuleren** en **Gebruiker verwijderen** verschijnen rechts onder de paginering, op de eigen tabelgebonden actieregel. Schorsen verwerkt alleen geselecteerde actieve accounts; annuleren alleen geselecteerde geschorste accounts. **Gebruiker verwijderen** is uitsluitend beschikbaar bij precies één geselecteerde gebruiker en na de bestaande onomkeerbare accountbevestiging. Het actuele beheeraccount blijft in de tabel zichtbaar, maar is niet selecteerbaar voor mutaties.
- Bij meerdere schorsingen of annuleringen wordt ieder account met de bestaande server-side autorisatie gecontroleerd. Geslaagde accounts worden uit de selectie verwijderd, niet-verwerkte accounts blijven geselecteerd en het resultaat vermeldt aantallen en concrete fouten. De export bevat uitsluitend expliciet geselecteerde gebruikers, als CSV met veilige spreadsheetcellen. De bulkbevestigingen blijven één centrale interactieve `AppFeedbackProvider`-overlay.



**Bindend PO-besluit 6 november 2026 — applicatiebreed:** status-, succes-, waarschuwing- en foutmeldingen staan nooit als dynamische melding tussen de inhoud van een scherm. Alleen een centrale overlay of de centrale vaste balk onderin is toegestaan. Een **foutmelding** is altijd een centrale, blokkerende melding met expliciete **OK**-knop, ook op mobiel: zij verdwijnt **niet** na een timer, niet bij klikken op de melding en niet bij klikken buiten de overlay. Onderliggende functionele leegstand-, veldlabel- en voortgangsmetadata zijn geen tijdelijke meldingen. Bij een mislukte Bijna-op-laadactie blijft de foutmelding uitsluitend de centrale OK-overlay; de lijst zelf toont de functionele status ‘Bijna-op-lijst niet beschikbaar’ met de actie ‘Opnieuw proberen’, nooit een succesvol leeg resultaat. Dit geldt gelijk op desktop en mobiel. Schermen implementeren geen eigen `rz-inline-feedback`-meldingsblokken of fout-dismisstimers.

**Bindend PO-besluit 5 december 2026 — applicatiebreed:** ook passieve waarschuwingen blijven net als fouten zichtbaar tot expliciet OK, op desktop en mobiel. Geen timer, buitenklik, navigatiecleanup of automatische voortgang-/succesmelding mag een onbevestigde waarschuwing of fout verwijderen. Afzonderlijke vervolgwaarschuwingen en fouten worden in volgorde aangeboden. Interactieve bevestigingen behouden hun bestaande expliciete acties; tijdelijke succes- en informatiemeldingen behouden het bestaande patroon.

**Bindend PO-besluit 31 december 2026 — applicatiebreed:** Inhuis-overlays, dialogen en het mobiele Meer-menu hebben geen afsluitkruisje (X/× of sluiticoon), ook niet rechtsboven. Gebruik de bestaande standaardknop met een begrijpelijke tekst in de actieregel onderaan: **OK** voor het sluiten van een detail of menu, **Annuleren** bij het afbreken van een invoer of bevestiging. Een reeds aanwezige afsluitactie blijft de enige zichtbare afsluitknop. Behoud bestaande toetsenbord-/focusafhandeling en de geldende bevestigingsregels; sluiten mag geen nieuwe gegevensmutatie veroorzaken. Het verbod geldt voor de eigen Inhuis-interface, niet voor browser- of besturingssysteemknoppen. De centrale styleguide-validator controleert op terugkeer van de oude sluitklasse en gebruikelijke iconische sluitknoppen.

### Desktop: ondoorzichtige resultaatmeldingen bij Uitpakken (8 november 2026)

- Een bulkactie **Naar voorraad** toont slechts **één** centrale melding via `AppFeedbackProvider/useAppFeedback`. Dezelfde actie mag niet daarnaast een eigen `rz-modal-backdrop` of tweede passieve melding openen.
- Op desktop zijn alle centrale feedbackkaarten, ook passieve succes- en informatiemeldingen, **ondoorzichtig wit**, met contrasterende tekst en de bestaande rand en binnenruimte. Inhoud van de onderliggende pagina mag nooit door de kaart heen zichtbaar zijn.
- De uitslag van een voorraadbulkactie blijft als één centrale melding met **OK** zichtbaar totdat de gebruiker deze bevestigt. Bij een gedeeltelijke verwerking vermeldt de melding expliciet hoeveel bonregels nog openstaan; zij mag niet beweren dat de volledige bon is afgerond.
- Ook bij **overgeslagen** regels wordt het bulkresultaat nooit een tijdelijke waarschuwing: de centrale melding blijft open met **OK**. Een gedeeltelijke verwerking toont **Geselecteerde artikelen verwerkt**, een deels mislukte verwerking **Verwerking deels mislukt** (foutvariant), en uitsluitend een volledig verwerkte bon **Verwerking afgerond**. Verwerkt, overgeslagen en mislukt blijven onderscheiden in de tekst.
- Deze specifieke, expliciet te bevestigen resultaatmelding is **niet transient**. De algemene mobiele regels voor overige passieve meldingen blijven ongewijzigd.

### Mobiele passieve feedback

Op mobiele schermen is **passieve succes- en informatiefeedback** altijd een **overlay**:
- de melding staat buiten de documentflow en schuift inhoud nooit omlaag of omhoog;
- er wordt op mobiel geen permanente lege feedbackbalk of extra feedback-clearance gereserveerd;
- de overlay gebruikt `--color-mobile-ui-primary` (standaard `#005F6A`) met witte tekst;
- tik/klik **op de melding** sluit haar direct;
- tik/klik **elders op het scherm** sluit haar direct;
- zonder interactie verdwijnt de melding automatisch na maximaal **3.000 ms**;
- een scherm implementeert hiervoor geen eigen timer, lokale feedbackstate of lokale feedback-CSS;
- op schermen met een vaste onderste actiebalk staat de overlay daar visueel boven.

Interactieve bevestigingen, invoerformulieren, technische-detaildialogen en voortgangsmeldingen zijn niet transient. Zij blijven centrale AppFeedback-dialogen en verdwijnen niet automatisch.

### ED2: expliciete waarschuwing bij merk-/huismerkconflict
Wanneer de bevoegde gebruiker in Externe databases 2 een met OFF-bewijs gevonden kandidaat selecteert waarvan het merk afwijkt van een herkenbare huismerkmarker op de bon, verschijnt de **bestaande centrale interactieve Melding**. Deze heeft een ondoorzichtige achtergrond, noemt het oorspronkelijke artikel en de afwijkende merkidentiteit, en biedt **Annuleren** en **Toch koppelen**. Zonder expliciete bevestiging is er **geen koppeling**. Alleen deze concrete huismerkheuristiek mag worden overruled; ontbrekend/verlopen OFF-bewijs, ongeldig barcodebewijs, conflicterende centrale identiteit en autorisatiecontroles blijven harde blokkades. Dit geldt voor beide ED2-kandidaatstromen op desktop en mobiel. De bewuste uitzondering wordt server-side bij de koppeling geregistreerd en mag op latere ED2-weergave niet opnieuw als ongeldige reguliere koppeling worden weggefilterd.


### Ondoorzichtige interactieve dialogen — Catalogus fotokeuze, 30 oktober 2026

- Bij een centrale AppFeedback-dialoog met actieknoppen of invoervelden is de dialoogkaart altijd volledig **ondoorzichtig wit**, met donkere leesbare tekst, een subtiele rand, normale binnenruimte en een duidelijke begrenzing.
- De donkere achtergrondlaag dimt de onderliggende pagina, maar teksten, tabellen en kaarten mogen nooit door de dialoogkaart heen zichtbaar blijven. Dit geldt onder meer voor **Productfoto toevoegen** in Catalogus met de acties **Foto maken** en **Foto uploaden**.
- De bestaande centrale AppFeedbackProvider verzorgt deze presentatie op desktop en mobiel; afzonderlijke pagina's leggen geen eigen transparante fotokeuzedialoog over het scherm.
- Dit verandert niet de bestaande snelle, niet-interactieve feedbackbalk en ook niet de opslag- of camera-functionaliteit.

### Desktop en nog niet gemigreerde niet-mobiele feedback

Op desktop mag het bestaande centrale onderste-balkpatroon blijven gelden:
- de feedbacklaag is fixed en verschuift de pagina-inhoud niet;
- achtergrond gebruikt `--color-ui-primary` (standaard `#005F6A`) met witte tekst/iconen;
- interactieve dialogen blijven afzonderlijke dialogen en worden niet in de balk gepropt.

## Zoeken, invoer en filters

- zoek- en filtervelden hebben dezelfde visuele familie;
- In alle desktop- en mobiele tabellen gebruikt een filterbare kolom met één tot en met tien verschillende waarden een dropdown via de centrale `TableColumnFilter` en bestaande `Select`. De opties komen uit de volledige relevante, ongefilterde tabeldataset, nooit uit uitsluitend een pagina of een al gefilterde lijst. Bij meer dan tien waarden blijft het tekstfilter beschikbaar. Een keuze filtert exact; wissen herstelt alle waarden. De dropdown toont de afzonderlijke keuze **Leeg** direct na Filter (filter wissen) ook wanneer er geen lege cel is (het resultaat mag dan nul rijen zijn). De extra keuze telt alleen mee voor de drempel als er werkelijk lege waarden voorkomen. Alle lege representaties (null, ontbrekende waarde, lege tekst of alleen witruimte) tellen gezamenlijk als één van de maximaal tien verschillende waarden. De keuze Leeg toont uitsluitend lege cellen; Filter wist de selectie en toont alle rijen. De tekstwaarde 'Leeg' blijft afzonderlijk herkenbaar als 'Leeg (tekstwaarde)'. Bij serverpaginering is een volledige, geautoriseerde waardenverzameling nodig; tot die bewezen is blijft het bestaande filter actief. Rijselectie en niet-filterbare actie-/bewerkingskolommen veranderen niet.
- tekst is `14px`;
- gebruikerszichtbare dropdowns gebruiken de centrale Inhuis-`Select`-component; native browser/OS-`<select>`-popups zijn voor deze schermen niet toegestaan omdat hun geopende optielijst de Inhuis-typografie niet betrouwbaar volgt;
- de centrale Inhuis-`Select` gebruikt voor veldwaarde én alle opties in de geopende lijst exact `14px`, gelijk aan de veldlabels;
- de geopende Inhuis-`Select` wordt als overlay op de centrale applicatielaag gerenderd en ligt altijd vóór de onderliggende cards, lijsten en tabellen; stacking contexts van de inhoud mogen de dropdown niet afdekken;
- bij **zoekgestuurde kandidaatselectie** worden gevonden kandidaten direct onder het zoekveld zichtbaar; de gebruiker hoeft niet eerst een gesloten resultaatveld of dropdown te openen;
- zo'n zoekkandidatenlijst toont maximaal **5 kandidaten** tegelijk en gebruikt de centrale `SearchCandidateList`/`searchCandidatePolicy`; dit geldt applicatiebreed, waaronder Boodschappenlijst, Voorraad-autocomplete, handmatige externe productzoeking en Catalogus/GPC-zoeking;
- automatische GS1 GPC-classificatie toont bij een nog ongeclassificeerd Catalogusartikel maximaal **5 direct zichtbare kandidaten**, gerangschikt op indicatieve matchsterkte; iedere kandidaat toont minimaal Brickcode, omschrijving, hiërarchie en een korte reden voor de match, en kan afzonderlijk worden bevestigd of genegeerd;
- ieder actief Inhuis-productintent declareert centraal een GPC-kandidaatstrategie: generieke taxonomierangschikking, expliciete semantische GPC-termen of aantoonbaar `manual_only` met reden; CI blokkeert nieuwe taxonomie-items zonder zo'n strategie;
- wanneer Nederlandse bon-/productterminologie onvoldoende rechtstreeks overeenkomt met de officiële Engelstalige GS1 GPC-termen, worden semantische brugtermen centraal in de producttaxonomie vastgelegd; schermcode bevat hiervoor geen artikel-specifieke uitzonderingen;
- wanneer automatische GS1 GPC-classificatie in **Externe databases** ontbreekt of niet eenduidig is, mag de gebruiker handmatig zoeken op Brickcode of producttype; alleen resultaten uit de officiële geïmporteerde `gpc_bricks`-catalogus zijn selecteerbaar, maximaal 5 tegelijk;
- een handmatig gekozen GPC Brick is geen vrije tekstwaarde: de backend valideert de Brick opnieuw tegen de officiële GPC-catalogus en bewaart de classificatieherkomst als `manual`; automatisch overgenomen classificaties bewaren herkomst `external`;
- gewone tabel-/kolomfilters, locatiekeuzes en andere statische keuzelijsten zijn geen zoekkandidatenlijst en vallen niet onder deze maximum-5-regel;
- interactieve velden hebben voldoende hoogte en een duidelijk focusbeeld;
- op mobiel is een touchhoogte van minimaal ongeveer `44px` het uitgangspunt;
- veldachtige mobiele rijen houden links en rechts minimaal de centrale `1ch`-marge aan;
- labels zijn duidelijk maar visueel ondergeschikt aan de inhoud;
- filters worden logisch gegroepeerd en blijven leesbaar bij smalle schermen;
- focus gebruikt de donkere brand-ink en mag niet alleen door kleurverschil onzichtbaar subtiel zijn.

## Cards en lijstregels

Een standaard listcard op niet-gemigreerde schermen bevat:
- primaire informatie links;
- secundaire metadata/chips onder of naast de primaire tekst;
- status/aantal/chevron aan de rechterkant wanneer relevant;
- één duidelijk klikdoel per rij, bij voorkeur de hele card;
- witte of bijna-witte surface met rustige rand/schaduw;
- consistente padding en afronding.

De primaire itemnaam mag `16px` gebruiken als hoofdnadruk; overige tekst blijft `14px`. De mobiele Voorraadpilot gebruikt in plaats van losse listcards één vlakke lijstsurface met gescheiden rijen.

## Productafbeeldingen

- productafbeeldingen uit externe productbronnen worden als ondersteunende productidentificatie getoond en vervangen nooit de artikelnaam of GTIN;
- Cataloguslijsten gebruiken waar beschikbaar een compacte thumbnail naast de artikelnaam, zonder een extra brede fotokolom af te dwingen;
- Catalogusdetail mag dezelfde afbeelding groter tonen met behoud van beeldverhouding en `object-fit: contain`;
- wanneer een gebruiker `platform.catalog.update` heeft, is het volledige Catalogusdetail-fotovlak het klikdoel voor **Foto uploaden** of **Foto maken**; de keuze wordt via de centrale AppFeedback-dialog aangeboden en de fotozone houdt een duidelijke focusstatus;
- een door de gebruiker gekozen Catalogusfoto wordt vóór opslag client-side verkleind tot maximaal **640 × 640px** met behoud van beeldverhouding en gecomprimeerd naar JPEG; het detailvlak blijft circa **160 × 160px** en gebruikt `object-fit: contain`, zodat beeldkwaliteit en opslagomvang in balans blijven;
- **Foto maken** gebruikt een live camerastream via de browser-API `navigator.mediaDevices.getUserMedia()` en opent dus geen bestandskiezer; op mobiele toestellen wordt waar mogelijk de achtercamera gevraagd via `facingMode: environment`, terwijl desktop/laptop de beschikbare webcam gebruikt;
- de camerastream wordt in een Inhuis-dialog als live preview getoond met expliciete acties **Foto maken** en **Annuleren**; bij sluiten, navigeren of na het maken van de foto worden alle cameratracks direct gestopt;
- als cameratoegang ontbreekt, geweigerd wordt of de camera al bezet is, krijgt de gebruiker een begrijpelijke foutmelding; **Foto uploaden** blijft de afzonderlijke bestandskiezerroute;
- **Voorraad**, **Bijna op** en **Boodschappenlijst/Winkelen** tonen een stabiele **representatieve foto op huishoudartikelniveau** als compacte thumbnail direct naast de artikelnaam;
- winkel- en GTIN-specifieke productnummers mogen wisselen zonder dat de Voorraadfoto mee hoeft te wisselen: de gekozen representatieve foto wordt persistent op het huishoudartikel bewaard;
- de GS1 GPC Brick vormt de compatibiliteitsgrens voor automatische fotokeuze: een exacte Catalogusfoto mag als representatieve foto worden gebruikt wanneer het product dezelfde Brick heeft als het huishoudartikel; wanneer het huishoudartikel nog geen Brick-relatie heeft, mag een artikelgroep alleen een Brick leveren als de groepsnaam exact en eenduidig overeenkomt met de officiële Brickomschrijving of Nederlandse Brickvertaling;
- bij bestaande data wordt de representatieve foto terugwerkend gevuld uit, in volgorde, een reeds gekoppeld exact Catalogusproduct, een recent exact aankoopproduct met passende Brick, of een exact actief Catalogusproduct met foto binnen dezelfde Brick;
- een eenmaal gekozen representatieve foto blijft stabiel bij latere aankopen bij andere winkels en wordt niet automatisch door een andere winkelverpakking vervangen;
- operationele schermen voeren geen eigen externe afbeeldingszoekactie uit; de bronafbeelding komt uit de persistente Catalogus-`image_url`, waarna de geselecteerde afbeelding op huishoudartikelniveau wordt vastgelegd;
- oudere huishoudartikelen zonder representatieve foto mogen daarnaast nog terugvallen op bestaande canonieke `product_identities`, exacte GTIN/barcode of bevestigde externe artikelkoppeling; vrije naamgelijkheid alleen blijft onvoldoende;
- de standaard operationele thumbnail is circa **52 × 52px**, gebruikt `object-fit: contain` en mag op mobiel als vaste eerste contentkolom vóór de artikeltekst staan;
- ontbrekende of niet-laadbare afbeeldingen krijgen een rustige neutrale beeld-placeholder zonder broken-image-icoon; de artikelnaam blijft altijd zichtbaar;
- bij Boodschappenlijst/Winkelen wordt alleen een Catalogusfoto geprojecteerd als de regel canoniek naar een huishoudartikel en daarmee naar een Catalogusproduct verwijst; producttype- of artikelgroepregels krijgen niet kunstmatig een willekeurige productfoto;
- een externe afbeelding-URL wordt niet automatisch gebruikt om een reeds aanwezige Catalogusafbeelding te overschrijven.

## Badges, chips en aantallen

- badges/chips gebruiken `14px`; zij ogen compacter door padding, achtergrond en gewicht, niet door kleinere tekst;
- aantallen gebruiken eveneens `14px`;
- pill-/chipvormen zijn ondersteunend en mogen niet sterker concurreren dan de primaire schermactie;
- numerieke aantallen mogen tabular numerals gebruiken.

## Knoppen en acties

- primaire knop gebruikt `--color-ui-primary` met witte tekst/iconen (`#FFFFFF`); standaard is dat `#005F6A`, en een geldige Weergave-voorkeur overschrijft de primaire tokenfamilie als één geheel;
- knoptekst is `14px` en niet vet (`font-weight: 400`);
- per scherm is bij voorkeur één dominante primaire actie;
- secundaire acties krijgen minder visueel gewicht;
- volledige-breedteknoppen zijn op mobiel passend wanneer één duidelijke vervolgstap centraal staat;
- disabled-, hover-, active- en focusstatus zijn zichtbaar en consistent;
- de primaire actie mag sticky onderaan staan als dit content en de tijdelijke feedbackoverlay niet blokkeert;
- een sticky mobiele actie krijgt expliciet voldoende bottom-offset boven eventuele tijdelijke feedbackoverlay en de scrollcontainer reserveert daarnaast voldoende eindruimte om de actie volledig zichtbaar en bereikbaar te maken.

## Tabellen

De standaard desktop-/matrixweergave toont waar een tabel pagineert **10 zichtbare bodyregels** per pagina. Wanneer minder dan 10 records beschikbaar zijn, mag de tabelhoogte met lege niet-interactieve fillerregels op 10 regels worden gestabiliseerd zodat de lay-out niet springt.
Voor **Catalogus** geldt dit expliciet: per pagina worden maximaal **10 inhoudelijke catalogusregels** getoond; de tabelcontainer wordt op die 10 inhoudelijke regels gedimensioneerd, zodat productthumbnails geen onbedoelde kortere viewport met extra verticale scroll veroorzaken.
Voor **Voorraad desktop** geldt hetzelfde zichtbare maximum van **10 inhoudelijke regels**; met de 52px-productthumbnail rekent de tabel daarom met een 56px bodyrij. De standaard Voorraadtabel is **25% breder** dan de eerdere baseline (kolombreedtes 55/325/225/150/200/200px) en de omliggende card/contentcontainer mag die breedte zonder vroegtijdig afkappen opnemen.

- zoek- en filterregel staat direct boven de kolomtitels;
- eerste zoekveld heet `Zoek`;
- filters tonen `Filter` zonder extra label erboven wanneer het bestaande tabelpatroon dat gebruikt;
- niet-numerieke kolommen zijn links uitgelijnd;
- numerieke kolommen zijn rechts uitgelijnd;
- checkboxkolommen zijn gecentreerd;
- **Artikelbeheer → Identificeren** toont uitsluitend aan de platform-Superuser de actie **Importeren** bij de tabelacties. Die opent een **apart scherm** (geen overlay en geen extra tekst onder Artikelbeheer). De importlijst gebruikt de canonieke `DataTable` met per kolom de toepasselijke filtervelden, sortering, de selectiekolom met paginaselectie en centrale paginering van 10 regels. De selecties blijven behouden bij paginawisseling en filteren. De selectieteller onderscheidt expliciet **op de huidige pagina geselecteerd**, **elders geselecteerd** en **totaal geselecteerd**; hierdoor kan de gebruiker nooit een onzichtbare selectie verwarren met een zichtbare checkbox. Er is geen aanvullende knop **Selectie wissen**; deselecteren gebeurt via de bestaande rij- en paginacheckboxen. Het imports scherm bevat ook geen aparte knop **Terug naar Artikelbeheer**; de reguliere navigatie blijft beschikbaar. Rechts onder de tabel staan de bulkacties **Verwijderen** en **Goedkeuren**. Verwijderen verwijdert alleen geselecteerde voorstellen uit de importlijst, niet uit de database. Goedkeuren verwerkt alleen expliciet geselecteerde, ongeblokkeerde voorstellen; geblokkeerde regels zijn niet goed te keuren. De backend controleert per regel Superuserrechten, een unieke actuele artikelidentiteit en een valide GTIN; bestaande koppelingen worden niet overschreven. De standaardcomponent **Melding** toont importfouten, validatie-/inleesvoortgang, verwerkingsvoortgang en resultaten uitsluitend als overlay, nooit als extra status- of fouttekst in het scherm. De reguliere inleestellers blijven functionele tabelmetadata. **Goedkeuren** start direct op de geselecteerde regels zonder extra bevestigingsvraag; **Verwijderen** behoudt een Melding-bevestiging.
- in **Artikelbeheer → Identificeren** heeft de selectiekolom in de kolomtitel een standaard checkbox met dezelfde afmetingen als de rijcheckboxes; die selecteert/deselecteert uitsluitend de zichtbare huidige tabelpagina;
- de checkbox **Alle artikelen op alle pagina’s** blijft op zijn bestaande positie boven de tabel en selecteert/deselecteert alle artikelen in de actuele gefilterde tabelresultaten, ook op andere pagina’s; de paginacheckbox laat selecties buiten die pagina ongemoeid;
- titel, filter en cellen van één kolom gebruiken exact dezelfde uitlijning;
- Nederlandse decimaalnotatie wordt gebruikt waar van toepassing;
- sortering is beschikbaar waar het tabelcontract dit voorschrijft;
- tabelheaders gebruiken `--color-ui-primary` (standaard `#005F6A`) met witte tekst; sorteerindicatoren op de header zijn eveneens wit en resize-indicatoren blijven visueel herkenbaar;
- actieve kolom/focus op lichte surfaces gebruikt de donkere brand-ink;
- horizontale scroll is toegestaan wanneer responsive reductie anders inhoud verbergt;
- hergebruik `Table`/`DataTable` en bestaande resize-/filterpatronen;
- beheer-/ledenlijsten, waaronder **Frontteam beheren**, plaatsen de invoer-/toevoegactie in een afzonderlijk blok boven de tabel en gebruiken daaronder de canonieke `DataTable` met selectiekolom, filterregel, sortering en standaardpaginering; bulkacties staan bij de tabelpaginering en individuele rijactieknoppen worden vermeden wanneer dezelfde actie veilig op een selectie kan worden uitgevoerd;
- wanneer een tabel intern verticaal scrolt, blijven de kolomtitelrij en de zoek-/filterrij samen als één sticky kopblok zichtbaar; de titelrij staat op `top: 0` en de zoek-/filterrij blijft direct onder de titelrij op de gemeten of centrale headerhoogte, zonder schermspecifieke sticky-hack.
- dit sticky kopblok is het generieke tabelpatroon voor alle schermen die titel- én zoek/filterrij tonen; schermen activeren het patroon via de centrale tabelklassen in plaats van lokale positionerings-CSS.

### Tabel-loadingoverlay

- bij het laden of verversen van tabelgegevens wordt de blokkerende loading-overlay pas zichtbaar nadat de laadstatus **1.000 ms onafgebroken** actief is; kortere laadacties tonen geen overlay-flits;
- gebruik hiervoor de centrale `DelayedTableLoadingOverlay`; feature-specifieke letter-, spinner- of cirkelvarianten zijn niet toegestaan;
- de overlay toont uitsluitend het dedicated **groene Inhuis-beeldmerk zonder woordmerk** (`/inhuis-loading-mark.svg`), dus geen losse letter `R`, geen cirkelkader en geen zichtbare tekst onder het logo;
- op een regulier desktopvenster is het laadbeeldmerk **420px breed** en responsief begrensd tot maximaal `80vw`, zodat het ook bij browserzoom duidelijk als groot Inhuis-beeldmerk herkenbaar blijft;
- zodra laden gereed is of faalt verdwijnt de overlay direct;
- dezelfde vertraagde overlay wordt ook gebruikt voor langdurige interactieve Catalogus-acties, waaronder het ophalen/controleren van een GPC-classificatie en het zoeken naar GPC Bricks; ook daar verschijnt het beeldmerk pas na 1.000 ms onafgebroken wachten;
- de overlay gebruikt `role="status"`, `aria-busy="true"` en een niet-zichtbaar toegankelijk laadlabel; animatie wordt uitgeschakeld bij `prefers-reduced-motion`.

## Iconen en toegankelijkheid

- iconen zijn functioneel, eenvoudig en consistent;
- iconen tellen niet mee als één van de twee tekstgroottes wanneer zij als icoon zijn gemarkeerd;
- klikbare iconen hebben een bruikbaar touch-/klikgebied;
- interactieve elementen hebben een zichtbare focusstatus;
- kleur is nooit het enige signaal voor betekenis;
- tekst en iconen op `#005F6A` gebruiken `#FFFFFF`, conform de applicatiebrede primaire-foregroundregel;
- leesbaarheid en contrast gaan voor decoratieve transparantie.

## Dropdowns en keuzelijsten

- De geopende keuzelijst is een platte tabel met witte rijen, één dun Inhuis-tabelraster tussen de opties en één buitenrand. Geen losse afgeronde optieknoppen of slagschaduwen. Dezelfde gedeelde stijl geldt ook voor de keuzelijsten in zoekoverlays.

- alle gebruikerszichtbare keuzelijsten gebruiken de centrale `Select`; er worden geen schermspecifieke korte/lange dropdownvarianten gemaakt;
- op mobiel bestaat de gesloten dropdown uit één veld met de huidige selectie of placeholder plus pijl; bij openen verschijnt altijd hetzelfde overlaypaneel;
- iedere geopende **mobiele** dropdown bevat bovenaan een vast zoekveld **Zoeken…**; typen filtert de opties zonder een ander dropdowntype te openen;
- de geopende lijst staat als portal/overlay boven de bestaande pagina en verandert nooit de hoogte of positie van omliggende content;
- hetzelfde mobiele listbox-patroon geldt ongeacht het aantal opties: maximaal **5 opties** zijn tegelijk zichtbaar; vanaf de zesde optie scrollt uitsluitend de optiesviewport van de dropdown zelf verticaal;
- muiswiel, touch/pan en toetsenbordnavigatie blijven binnen de dropdown werken; de actieve toetsenbordoptie wordt automatisch in beeld gescrold;
- de dropdown reserveert een stabiele scrollbarzone zodat een lange lijst niet ineens een ander breedte-/uitlijningspatroon krijgt;
- de mobiele zoekregel blijft boven de scrollbare opties staan en scrollt dus niet mee;
- alleen de plaatsing boven of onder het veld mag wisselen wanneer de beschikbare viewport dat vereist; de dropdowncomponent en interactie blijven identiek.

## Centrale componenten en verplichte hergebruikroute

De machineleesbare catalogus `frontend/src/ui/componentCatalog.js` is de technische bron voor reeds goedgekeurde herbruikbare UI-componenten. Nieuwe of aangepaste schermen raadplegen deze catalogus **vóór** lokaal UI-code wordt toegevoegd.

Actueel expliciet goedgekeurd en herbruikbaar zijn onder meer:
- `AppFeedbackProvider/useAppFeedback` — tijdelijke meldingen en interactieve feedbackdialogen;
- `Button` — primaire/secundaire acties;
- `Select` — gebruikerszichtbare dropdowns;
- `SearchCandidateList` + `searchCandidatePolicy` — directe zoekkandidaten;
- `CatalogArticleThumbnail` — operationele productthumbnail met fallback;
- `DelayedTableLoadingOverlay` — loadingoverlay na 1.000 ms;
- `Table`/`DataTable` — canonieke tabellen;
- `MobileModuleHeader` — compacte mobiele moduleheader;
- `MobileBackControl` via `MobileAppChrome` — één centrale terugactie linksboven op ieder beveiligd mobiel scherm;
- `MobileRecentActionsBar` — vaste recente-actiebalk onderin ieder beveiligd mobiel scherm;
- `QuantityStepper` — canonieke `− waarde +`-bediening met optionele directe numerieke aantalinvoer; domeinmutaties en de beslissing of inline bewerken veilig is blijven buiten het component.

Harde werkwijze:
1. bestaand goedgekeurd component dat functioneel past wordt hergebruikt;
2. een scherm maakt geen lokale kopie/variant voor alleen spacing, kleur, label of kleine presentatieverschillen;
3. als geen bestaand component past, wordt een nieuw gedeeld component onder `frontend/src/ui/` gemaakt wanneer het patroon herbruikbaar is;
4. ieder nieuw centraal component krijgt in dezelfde wijziging een catalogus-entry met **purpose**, **reuseRule**, publieke API en contracttests;
5. nieuwe schermspecifieke lokale componenten zijn alleen toegestaan wanneer het patroon aantoonbaar niet herbruikbaar is;
6. `frontend/tests/ui-component-reuse.contract.mjs` faalt wanneer een nieuw centraal JSX-component niet is gecatalogiseerd of wanneer een gemigreerd referentiescherm een verplichte centrale component niet meer gebruikt.

De catalogus bevat ook bestaande UI-modules die nog niet als expliciet PO-goedgekeurd hergebruikcomponent zijn geclassificeerd. Zij mogen niet stilzwijgend als nieuwe standaard worden gekopieerd; bij aanraking worden zij beoordeeld en zo nodig bevorderd naar een gespecificeerd component.

## Kernflowconsistentie

De mobiele kernflow **Voorraad → Bijna op → Boodschappenlijst → Kassa → Uitpakken** migreert gefaseerd naar de nieuwe ontwerpbaseline. Daardoor is tijdelijke visuele variatie tussen **Voorraad** en nog niet gemigreerde schermen toegestaan.

Tijdens deze overgang:
- functionele routes, autorisatie, data-identiteit en domeinacties blijven ongewijzigd;
- **Voorraad** is de visuele bron voor volgende migraties;
- niet-gemigreerde schermen worden niet opportunistisch meegewijzigd in een Voorraad-PR;
- nieuwe schermwijzigingen kopiëren geen inmiddels vervallen Voorraad-wallpaper/glassmorphism/sticky-CTA-patroon;
- bij iedere volgende migratie wordt de canonieke styleguide in dezelfde PR bijgewerkt.

### Mobiele Voorraad — aantalbediening

- de `−`, waarde- en `+`-bediening gebruikt touchdoelen van minimaal **44 × 44px**;
- tussen de `+`-bediening en de `>`-navigatie staat extra visuele/tactiele ruimte; de mobiele Voorraadbaseline gebruikt **14px** tussen de stepper en de chevron;
- een tik op het aantal mag **nooit** doorbubbelen naar de artikeldetailnavigatie;
- een klikbare Voorraadkaart en de detailchevron `>` tonen op pointer-apparaten `cursor: pointer`; bij hover krijgt de chevron een subtiele teal/groene nadruk zodat zichtbaar is dat dit de detailnavigatie is;
- wanneer de zichtbare regel exact één onderliggende voorraadregel heeft en de gebruiker mag muteren, is het aantal direct numeriek bewerkbaar; `inputMode="decimal"` opent op ondersteunde telefoons het numerieke toetsenbord en Enter/veld verlaten bevestigt de nieuwe exacte waarde;
- directe aantalinvoer gebruikt dezelfde bestaande huishoudartikel-`inventory-events` authority en maakt geen parallel voorraadmodel;
- wanneer één zichtbare Voorraadregel meerdere onderliggende voorraadlocaties samenvoegt, wordt het samengevoegde totaal niet inline als één locatie overschreven; de waarde blijft wel een afgeschermd niet-navigerend touchgebied en locatiegerichte aanpassing verloopt via het artikeldetail.

## Mobiele Boodschappenlijst

De mobiele **Boodschappenlijst** is een responsive presentatie van de bestaande actieve shopping-list en introduceert geen parallel domeinmodel. Interne route-, permissie- en technische sleutels mogen `winkelen` blijven heten.

Vaste regels:
- desktop `/winkelen` behoudt de bestaande `DataTable`; iedere gebruiker krijgt op `<=720px` de mobiele presentatie, uitsluitend bepaald door de app-brede viewportregel;
- dezelfde bestaande shopping-list endpoints en permissies blijven de enige functionele authority;
- bovenaan staat uitsluitend het blok **Artikel toevoegen**; na minimaal twee zoektekens verschijnen maximaal **5 kandidaten direct onder het zoekveld**, zonder extra klik op een gesloten resultaatselectie;
- de compacte **Mijn lijst**-contextcard staat direct vóór de reeds geselecteerde artikelen en toont totaal aantal regels en aantal **nog te kopen**;
- het afzonderlijke mobiele blok **Zoek in je winkellijst / Producttype / Sorteren / Filters wissen** wordt niet getoond;
- de daadwerkelijke lijst heeft één functionele titel: **Boodschappenlijst**; een fallbackkop zoals **Niet ingedeeld** wordt niet als lijsttitel getoond;
- iedere kaart toont minimaal gekochtstatus, artikelnaam en **Aantal**, met producttype, echte artikelgroep, omvang en opmerking wanneer aanwezig;
- **Aantal**, **Omvang** en **Opmerking** blijven bewerkbaar via dezelfde bestaande update-route;
- wanneer dezelfde canonieke kandidaat opnieuw wordt toegevoegd, blijft één regel zichtbaar en wordt **Aantal** verhoogd; gelijke namen met verschillende bronidentiteit worden niet stil samengevoegd;
- regels blijven selecteerbaar voor de bestaande acties **Exporteren** en **Verwijderen**;
- **Winkelen afgerond** blijft de dominante sticky primaire afrondactie boven eventuele tijdelijke feedbackoverlay en gebruikt dezelfde bestaande complete-route;
- passieve succesfeedback verschijnt via de centrale mobiele AppFeedback-overlay; verwijder- en afrondbevestigingen blijven interactieve AppFeedback-dialogen;
- content reserveert onderaan de vaste navigatie/actie plus safe-area, zodat de laatste kaart en sticky actie volledig bereikbaar blijven.

Niet tonen zolang hiervoor geen echte appfunctionaliteit bestaat:
- tabs of secties **Suggesties**, **Aanbiedingen** of **Vaak gekocht**;
- winkelgroepering of winkelsortering op een shopping-list-regel;
- productafbeeldingen zonder bestaande productbeeldbron of zonder canonieke koppeling naar een Catalogusproduct;
- plus/min-bediening voor Aantal wanneer die niet als bestaande domeinactie is geïmplementeerd.

## Mobiel Voorraad-artikeldetail

Het mobiele **Artikel in Voorraad** bouwt visueel voort op de mobiele Voorraadbaseline. Mobiel is een doelgerichte werkweergave en hoeft niet alle desktopinformatie te tonen.

Vaste opbouw:
1. de gedeelde mobiele header **Artikel in Voorraad**;
2. één compacte artikel-/voorraadkaart met foto of **Geen foto**, artikelnaam, artikelgroep/status, actuele locatie en de centrale `QuantityStepper`;
3. direct daaronder één horizontaal scrollbare mobiele tabbalk;
4. de inhoud van precies één actieve tab.

De mobiele hoofdtabbladen zijn:
- **Artikel**;
- **Huishouden**;
- **Identiteit**;
- **Productdata**;
- **Voorraad**, uitsluitend wanneer **Waar inhuis** (locatieregistratie) actief is; zonder locatieregistratie staat de totale actuele voorraad met bestaande `QuantityStepper` uitsluitend in de bovenste kaart;
- **Locaties**, uitsluitend wanneer **Waar inhuis** (locatieregistratie) actief is.

Er is op mobiel **geen Overzicht-tab met subtabs**. De vier desktop-onderdelen Artikel, Huishouden, Identiteit en Productdata zijn ieder een zelfstandig hoofdtabblad. De bestaande gedeelde artikelcomponenten blijven de inhoudelijke authority, maar hun desktop-subtabbalk wordt in deze mobiele presentatie verborgen.

**Historie** en **Analyse** zijn bewust desktop-only en worden niet als mobiele tabs aangeboden. Dit is een expliciete PO-keuze en geen ontbrekende implementatie.

Mobiele presentatieregels:
- de tabbalk gebruikt compacte pill-tabs zonder desktopachtige knopshadow; actieve tab is duidelijk gemarkeerd en de balk mag horizontaal scrollen;
- velden en acties worden op smalle schermen verticaal gestapeld; horizontaal pagina-scrollen is niet nodig;
- **Voorraad** gebruikt wanneer locatieregistratie actief is dezelfde bestaande voorraadmutatie-authority als desktop; het openen van de tab en het herladen na een mutatie mogen geen JavaScript-fout veroorzaken; de bovenste `QuantityStepper` blijft ook zonder locatieregistratie de bestaande (bevoegdheidsbewaakte) voorraadmutatie bedienen;
- **Locaties** gebruikt dezelfde bestaande locatie-/verplaatsauthority als desktop;
- bij actieve locatie-ondersteuning wordt de actuele locatie ook in de bovenste voorraadkaart getoond;
- voor het **Systeemhuishouden** geldt de systeemcontext als locatie-ondersteunend, ook zonder reguliere `household_product_configuration`;
- **Op boodschappenlijst** blijft als compacte mobiele actie onder de tab **Artikel** beschikbaar;
- terugnavigatie komt uitsluitend uit de gedeelde knop **Terug** van `MobileAppChrome`;
- passieve feedback gebruikt uitsluitend de centrale `AppFeedbackProvider/useAppFeedback`;
- er is geen aparte generieke Opslaan-knop voor het volledige scherm.

## Wijzigings- en governance-regel

Deze styleguide is onderdeel van de repository-governance.

Voor iedere PR met gebruikerszichtbare frontendwijzigingen wordt de styleguide-impact expliciet beoordeeld.

### Styleguide-dragende wijziging

Wijzigingen aan onder meer:
- `frontend/src/ui/**`;
- frontend stylingbestanden (`.css`, `.scss`, `.sass`, `.less`);
- Inhuis visuele assets onder `frontend/public/inhuis-*`;

moeten in dezelfde PR:
1. `docs/project/UI-STYLEGUIDE-SUMMARY.md` bijwerken;
2. in de PR-body opnemen:
   - `STYLEGUIDE_IMPACT: updated`
   - `STYLEGUIDE_REASON: <concrete toelichting>`

Een marker alleen mag een verplichte styleguide-update niet omzeilen.

### Overige UI-wijziging

Een overige frontend UI-/schermwijziging moet óf de styleguide bijwerken, óf expliciet verklaren waarom de bestaande regels ongewijzigd blijven:
- `STYLEGUIDE_IMPACT: reviewed-no-change`
- `STYLEGUIDE_REASON: <concrete toelichting>`

### Niet-UI-wijziging

Voor een wijziging zonder UI-impact mag worden gebruikt:
- `STYLEGUIDE_IMPACT: not-applicable`

De CI-gate `UI styleguide governance validation` controleert fail-closed:
- documentstructuur;
- synchronisatie tussen de centrale design tokens en dit document;
- gewijzigde UI-paden ten opzichte van de PR-base;
- verplichte styleguide-update voor styleguide-dragende wijzigingen;
- expliciete reviewverklaring voor overige UI-wijzigingen.

## Mobiele UI-conformiteit tijdens de redesign

De mobiele redesign gebruikt vanaf 23 september 2026 een gescheiden testmodel:

- functionele mobiele contracttests blijven routes, data, API-gebruik, autorisatie, domeinacties en noodzakelijke interacties bewaken;
- historische visuele assertions van nog niet gemigreerde mobiele schermen zijn geen actuele UI-authority en mogen een nieuw schermontwerp niet blokkeren;
- de actuele visuele authority voor gemigreerde mobiele modulehoofschermen staat in `frontend/tests/mobile-ui-conformity.contract.mjs`;
- die conformiteitstest bevat uitsluitend schermen waarvoor de PO de nieuwe baseline expliciet heeft vastgesteld;
- bij iedere volgende mobiele schermmigratie wordt dezelfde conformiteitstest met de nieuwe schermbaseline uitgebreid en worden eventuele resterende legacy-visuele assertions voor dat scherm verwijderd;
- functionele regressiedekking wordt daarbij niet verlaagd of omzeild: alleen de vervangen visuele baseline verhuist naar de nieuwe authority.

De applicatiebrede mobiele UI-conformiteitsset omvat **Startpagina, Voorraad, Voorraad-artikeldetail, Bijna op, Boodschappenlijst/Winkelen en Kassa**. Deze schermen staan centraal in één manifest in `frontend/tests/mobile-ui-conformity.contract.mjs`. De gate controleert voor ieder geregistreerd mobiel scherm minimaal de gedeelde `MobileModuleHeader`, uitsluitend de twee centrale lettergroottes `--font-size-ui-body` en `--font-size-ui-title`, en het verbod op alternatieve primaire groentinten. Een bestaand scherm mag niet stilzwijgend uit het manifest verdwijnen.

## Historische styleguidedocumenten

`docs/Rezzerv-Styleguide_v05.08.md` en `Rezzerv-Styleguide_v05.14.md` blijven behouden als audittrail van eerdere PO-besluiten. Hun actuele regels zijn hierboven geconsolideerd. Nieuwe wijzigingen worden niet als nieuwe losse styleguideversies toegevoegd tenzij de PO daar expliciet om vraagt; de canonieke bron wordt direct bijgewerkt.


## Mobiele Kassa

De mobiele **Kassa** is camera-first en gebruikt de bestaande receipt-lifecycle als functionele authority. Desktop Kassa blijft ongewijzigd.

Vaste mobiele flow:
1. **Kassa** opent direct de achtercamera waar browser/permissies dit toelaten;
2. de camerashot wordt via de bestaande bonimport en herkenning verwerkt;
3. **Bon controleren** toont de gestructureerde winkel-, datum-, totaal- en artikelgegevens;
4. **Annuleren** verwijdert uitsluitend de zojuist gemaakte scan en keert terug naar cameramodus;
5. **Opslaan** bewaart de scan en opent **Bonnen**;
6. **Bonnen** is het mobiele detailscherm met opgeslagen kassabonnen en een actie **Nieuwe scan**;
7. **Kassabon** biedt correctie van bongegevens en **Bon bevestigen** gebruikt de bestaande approve-/voorraadketen.

Presentatieregels:
- de mobiele modulekop gebruikt `MobileModuleHeader`; globale terugnavigatie blijft uitsluitend de centrale **Terug**-bediening;
- lokale toestandnavigatie gebruikt geen labels **Terug naar ...**; vanuit Kassabon heet de lokale actie **Bonnen**;
- cameraweergave is dominant; administratieve bonhistorie staat niet op het camerascherm;
- wanneer directe `getUserMedia`-toegang ontbreekt of wordt geweigerd, blijft native camera/file-capture beschikbaar als fallback;
- de gestructureerde bonweergave gebruikt 14/16px typografie en de centrale primaire Inhuis-kleur; feature-CSS introduceert geen alternatieve primaire kleur;
- mobiel wijzigt alleen de presentatie en bediening, niet de receipt-, Uitpakken- of Voorraad-authority.

## Mobiele componenthergebruik (bindend)

- Mobiele schermen met artikelregels gebruiken `frontend/src/ui/MobileArticleRow.jsx`; Voorraad is de visuele referentie. Geen feature-specifieke kopie van dezelfde rijstructuur.
- Aantalbediening gebruikt `frontend/src/ui/QuantityStepper.jsx` wanneer min/plus nodig is.
- Mobiele modulekoppen gebruiken `frontend/src/ui/MobileModuleHeader.jsx` en de globale Terug-bediening uit `MobileAppChrome`; featurepagina's implementeren geen eigen sticky Terug-knop.
- Een afwijkende artikelregel of moduleheader vereist een expliciet functioneel verschil en een contracttest die die afwijking motiveert.
- Nieuwe mobiele modules controleren eerst de centrale UI-componentcatalogus voordat feature-specifieke markup of CSS wordt toegevoegd.


## Mobiele Startpagina — persoonlijke snelstart

De mobiele **Startpagina** is vanaf 26 september 2026 een persoonlijke snelstart en gebruikt op `<=720px` een eigen mobiele presentatie; desktop blijft de bestaande Startpagina gebruiken.

Vaste regels:
- de gedeelde donkergroene `MobileModuleHeader` met titel **Startpagina** staat altijd bovenaan; de globale **Terug**-knop uit `MobileAppChrome` staat op exact dezelfde vaste positie als op alle andere beveiligde mobiele schermen en de titel sluit daarop aan met de reguliere gedeelde headerafstand;
- alle reguliere tekst op de mobiele Startpagina gebruikt uitsluitend de twee centrale groottes `--font-size-ui-body` en `--font-size-ui-title`; het InHuis-woordmerk mag qua lettervorm afwijken, niet qua grootte;
- bovenaan staat één begroeting **Welkom <voornaam> InHuis**; er staat geen tweede InHuis-logo of huis-icoon op de Startpagina;
- het woordmerk is tekstueel **InHuis**: **In** in een schuin geschreven accentvorm in `#28a99e`, **Huis** direct aansluitend in de centrale donkergroene kleur; dak-, blad- en losse decoratieve streepjes zijn niet toegestaan;
- het woordmerk is de enige expliciete typografische uitzondering op Arial; overige gebruikerszichtbare tekst blijft de centrale 14/16px-typografie volgen;
- een compacte meldingenkaart toont het actuele aantal open gebruikersmeldingen wanneer dit beschikbaar is en opent de centrale route **Meldingen**; toekomstige applicatiemeldingen sluiten op dezelfde centrale meldingenervaring aan en vormen geen tweede losse inbox op de Startpagina;
- de eerste vier persoonlijke acties worden als grote snelstartregels getoond; resterende beschikbare acties staan compact onder **Meer acties**;
- **Aanpassen** opent een mobiele ordeningsweergave waarin de gebruiker acties omhoog/omlaag kan plaatsen; de persoonlijke volgorde wordt per gebruiker op het apparaat bewaard en bij een volgende lokale sessie opnieuw toegepast;
- globale platformbeschikbaarheid, autorisatie en featureflags blijven leidend: persoonlijk ordenen kan een niet-beschikbare actie nooit zichtbaar maken;
- de vaste globale mobiele bottom navigation blijft onderdeel van `MobileAppChrome` en staat los van de persoonlijke snelstartvolgorde;
- de Startpagina toont dezelfde globale **Terug**-knop uit `MobileAppChrome` als alle andere beveiligde mobiele schermen; er is geen lokale Startpagina-variant van deze knop.


### Mobiele InHuis-header en persoonlijke Startpagina
- Iedere mobiele moduleheader gebruikt het gedeelde InHuis-woordmerk: turquoise `In` en wit `Huis` op de centrale donkergroene header.
- De mobiele Startpagina toont geen huishoudnaam boven de begroeting; de persoonlijke begroeting is `Welkom <voornaam> InHuis`.
- Primaire actie-iconen zijn groter dan de standaard body-iconen en mogen per actie een eigen zachte accentkleur hebben; dit verandert de centrale primaire UI-kleur niet.
- De regel onder de begroeting is platformbreed configureerbare content en wordt beheerd bij Superuser > Actieknoppen; de standaardtekst is `Fijn dat je er weer bent.`.


## Mobiele Meldingen — geïntegreerde inbox

- De mobiele route **Meldingen** gebruikt de gedeelde `MobileModuleHeader`, globale **Terug**-bediening en globale bottom navigation.
- De inbox combineert menselijke **Berichten** met door **Inhuis** gegenereerde applicatiemeldingen in één chronologische lijst.
- De vaste filters zijn **Alles**, **Berichten** en **Inhuis**; **Alles** is standaard.
- Menselijke communicatie blijft een supportgesprek met onderwerp, status en antwoordmogelijkheid; applicatiemeldingen openen via een deeplink het relevante onderdeel.
- Applicatiemeldingen gebruiken naast tekst een semantische linkerrand: rood actie nodig, oranje aandacht, groen succesvol en blauw informatief. Kleur is nooit de enige informatiedrager.
- Ongelezen applicatiemeldingen krijgen een zichtbare stip en een persistente server-side gelezenstatus.
- Reguliere mobiele typografie blijft beperkt tot `--font-size-ui-body` en `--font-size-ui-title`.
- Een lege inbox toont **Geen nieuwe meldingen** en **Alles is op dit moment bijgewerkt.**


## App-brede knopvorm

- Gewone interactieve knoppen hebben op desktop en mobiel één centrale geometrie: `border-radius: var(--radius-md)` (momenteel 6px).
- Schermen en features mogen geen eigen pilvormige of volledig ronde knopgeometrie afdwingen.
- `frontend/tests/button-shape-global.contract.mjs` bewaakt deze authority bronbreed en draait als onderdeel van de volledige frontendregressie.


## Mobiele Terug-knop en select-typografie

- De globale mobiele Terug-knop blijft visueel binnen de sticky headerbalk en gebruikt overal dezelfde positie en geometrie.
- Op de mobiele Startpagina vraagt Terug expliciet om **Uitloggen** of **Annuleren**; er vindt geen stille browsernavigatie plaats.
- Native `select`-velden gebruiken app-breed `var(--font-family-base)` en `var(--font-size-ui-body)`; schermen mogen geen browserafhankelijke grotere select-typografie introduceren.
- Een bericht aan de Superuser is een Frontteamfunctie: niet-Frontteamgebruikers krijgen geen verzendactie in de UI en de backend weigert directe verzend- of antwoordaanroepen.


## Inlogscherm — gedeelde desktop- en mobiele login

De loginroute gebruikt op desktop en mobiel dezelfde functionele loginform en dezelfde Inhuis-identiteit; viewportwissels mogen de invoervelden of primaire loginactie nooit verbergen.

Vaste regels:
- het vrijstaande woordmerk toont een lichtgroene `In` en `Huis` in de centrale primaire Inhuis-kleur; achter het woordmerk staat geen afzonderlijk groen logoblok;
- er staat geen afzonderlijke paginakop **Welkom**; het loginformulier sluit direct onder het vrijstaande InHuis-woordmerk aan;
- e-mailadres en wachtwoord blijven op iedere viewport zichtbaar, bruikbaar en gekoppeld aan dezelfde authenticatielogica;
- het wachtwoordveld gebruikt een oogbediening in het veld voor tonen/verbergen;
- de primaire **Inloggen**-knop gebruikt de centrale primaire UI-kleur en de app-brede knopradius `var(--radius-md)`;
- de zachte crème/groene achtergrond, decoratieve golven en bladaccenten zijn presentatielaag en veranderen geen login-, sessie- of autorisatiegedrag;
- desktop behoudt de reguliere applicatieheader; mobiel gebruikt de compacte loginpresentatie zonder die desktopheader.


### Platformbrede achtergrond van het inlogscherm

- De Superuser kan onder **Inlogscherm** één JPG/JPEG als platformbrede loginachtergrond instellen.
- De ingestelde afbeelding geldt voor alle gebruikers en voor zowel desktop als mobiel; loginstate en authenticatie blijven één gedeelde flow.
- Alleen de platform-Superuser mag de afbeelding vervangen of de standaardachtergrond herstellen; het uitlezen van de actieve achtergrond is vóór authenticatie beschikbaar omdat het inlogscherm publiek is.
- Uploads zijn beperkt tot geldige JPG/JPEG-bestanden van maximaal 8 MB en worden ook server-side gevalideerd.
- De afbeelding wordt gecentreerd over de volledige beschikbare schermhoogte weergegeven met behoud van de oorspronkelijke beeldverhouding; de breedte schaalt automatisch mee en mag bij een smalle viewport buiten beeld vallen.
- Op mobiel is de login-card bewust compacter en smaller, met verkleinde verticale tussenruimtes en bediening, zodat meer van de ingestelde achtergrond zichtbaar blijft zonder loginfunctionaliteit te verwijderen.
- Zonder aangepaste JPG blijft de ingebouwde standaardachtergrond actief.

## App-brede letterkleurnorm vanaf 28 september 2026

Voor gebruikerszichtbare tekst gebruikt Inhuis uitsluitend:

- **zwart (`#000000`)** voor gewone tekst, labels, toelichtingen en waarden;
- **Inhuis-donkergroen (`#005F6A`)** voor links, acties en semantische status-/waarschuwings-/fouttekst.

Rode, oranje, blauwe, paarse of grijze letterkleuren zijn niet toegestaan. Achtergrond-, rand-, grafiek- en decoratieve iconenkleuren vallen niet onder deze letterkleurnorm. **Wit (`#FFFFFF`)** is verplicht als contrastkleur op ieder canoniek donkergroen UI-vlak (`#005F6A`), waaronder headers, primaire acties, groene tabelheaders en de sorteerbediening daarin. Zwarte of donkergroene letters op zulke donkergroene vlakken zijn niet toegestaan.


## Mobiele Catalogus — overzicht en detail

De mobiele **Catalogus** gebruikt op `<=720px` een eigen Inhuis-presentatie; de bestaande desktop-tabel en desktop-detailweergave blijven ongewijzigd. Overzicht en detail vormen daarbij één mobiele Catalogus-flow met dezelfde gedeelde presentatie-authority.

Vaste regels:
- overzicht en detail gebruiken de gedeelde `MobileModuleHeader`, de globale mobiele navigatie en de groene Inhuis-achtergrond;
- het overzicht toont zoeken, soortfilter, A–Z/Z–A-sortering en compacte productregels met foto; een productregel opent het catalogusdetail;
- het mobiele detail toont productsamenvatting, GPC-classificatie, identiteiten, gekoppelde huishoudartikelen en kassabonregels als leesbare mobiele secties in plaats van brede tabellen;
- productfoto uploaden/camera en bestaande GPC-bevoegdheden blijven functioneel gelijk aan desktop;
- reguliere tekst gebruikt uitsluitend de centrale body-/titelgroottes en de app-brede zwart/donkergroen-letterkleurnorm;
- mobiel verandert uitsluitend presentatie en bediening; catalogus-, autorisatie- en classificatie-authority blijven gedeeld met desktop.

## Installeerbare mobiele Inhuis-app (PWA)

Inhuis kan vanuit een ondersteunde mobiele browser als standalone web-app worden geïnstalleerd wanneer de runtime via HTTPS wordt aangeboden.

Vaste regels:
- het web-appmanifest gebruikt de gebruikerszichtbare naam **Inhuis**, start op `/` en gebruikt `display: standalone`;
- de installatieset bevat expliciete app-iconen voor minimaal **192x192** en **512x512**;
- het app-icoon gebruikt de centrale Inhuis-donkergroene achtergrond `#005F6A`, het witte huis/winkelmand-beeldmerk en het woordmerk **InHuis** met turquoise `In` (`#28A99E`) en witte `Huis`;
- de PWA-themakleur volgt de centrale primaire Inhuis-kleur `#005F6A`;
- installatie verandert geen authenticatie-, autorisatie-, data- of backendcontract; de geïnstalleerde app gebruikt dezelfde beveiligde webapp en API-routes.


### Mobiel Uitpakken vanaf 28 september 2026
- Uitpakken gebruikt op mobiel dezelfde compacte lijsttaal als Voorraad en Boodschappen: canonieke groene moduleheader, zoek/filterstrook, witte kaartregels en minimaal 44 px touchdoelen.
- Een kassabonregel toont selectie, winkel, datum, aantal artikelen en status; openen gebeurt via de regel/chevron.
- Bulkacties blijven beschikbaar zonder de lijstbreedte op mobiel te vergroten; detailinhoud blijft functioneel bereikbaar onder het overzicht.


### Toegankelijke tekstgrootte vanaf 28 september 2026
- InHuis gebruikt app-breed twee semantische lettergroottes: gewone UI-tekst en titels.
- De gebruiker kan onder Instellingen > Weergave kiezen uit Standaard, Groot en Extra groot; de keuze geldt op het huidige apparaat en wordt direct app-breed toegepast.
- Schermen en componenten gebruiken uitsluitend de centrale `--font-size-ui-body` en `--font-size-ui-title` tokens voor de genormeerde UI-typografie, zodat toegankelijk vergroten de onderlinge hiërarchie behoudt.
- Browser- en systeemzoom mogen niet worden geblokkeerd en blijven aanvullend beschikbaar.


### Mobiele Kassa — gedeelde accentkleur en kassabondetail (29 september 2026)

- Selectievakjes bij bonregels en bulkselectie gebruiken `accent-color: var(--color-mobile-ui-primary)`; een hard gecodeerde primaire hexkleur is niet toegestaan, zodat de persoonlijke Weergave-instelling ook hier doorwerkt.
- De mobiele kassabon toont uitsluitend de tabs **Bonregels** en **Bonkop**. De bestaande desktop-Kassa behoudt daarnaast **Bron**.
- De mobiele camera-, bestandsupload-, boncorrectie- en goedkeuracties gebruiken de bestaande centrale knop- en overlaycomponenten. De mobiele totalencontrole blijft onderdeel van het kassabondetail.
- Live camerabegeleiding in Kassa, waaronder de AI-bonranddetectielabels en camerahints, gebruikt uitsluitend `--font-size-ui-body`; feature-CSS introduceert hiervoor geen lokale 12px/13px-lettergrootte.


### Mobiel hoofdlocaties toevoegen in Instellingen (29 september 2026)

- Op viewports van maximaal 720 px staat boven de hoofdlocatietabel een compact invoerformulier met het label **Nieuwe hoofdlocatie**, een volledig breed naamveld en de centrale knop **Locatie toevoegen**.
- Boven 720 px blijft de bestaande desktopinvoerrij onder de hoofdlocatietabel zichtbaar; het mobiele formulier is daar verborgen. Beide varianten gebruiken dezelfde bestaande validatie, autorisatie, API en centrale overlaymeldingen.
- De mobiele formulierbreedte volgt de beschikbare viewport zonder horizontale verschuiving; de tabel blijft indien nodig binnen de eigen container horizontaal scrollbaar.


### Mobiel Uitpakken — locatie direct vanuit een bonartikel aanmaken (29 september 2026)

- De locatiekiezer behoudt ook op mobiel de twee kolommen **Locatie** en **Sublocatie** naast elkaar, met de acties **+ Nieuwe locatie** en **+ Nieuwe sublocatie** direct onder de bijbehorende keuzelijsten voor een bevoegde huishoudadmin. Er komt geen extra knop boven de lijsten.
- Het bestaande inline aanmaakformulier gebruikt de bestaande autorisatie en API. Bij exacte locatie-inrichting leidt een nieuw aangemaakte hoofdlocatie direct door naar het aanmaken van een sublocatie; alleen een complete locatie/sublocatie wordt als artikelbestemming geselecteerd.


### Uitpakken → Locatiebeheer → Uitpakken (29 september 2026)

- Vanuit de bonregel kan een bevoegde huishoudadmin naar **Instellingen → Locaties** navigeren, met behoud van de bonartikelcontext. De locatiekiezer zelf bevat geen knop **Beheer locaties**.
- Bij exacte locatie-inrichting volgt na het toevoegen van een hoofdlocatie de sublocatie. Na opslaan keert Inhuis terug naar het bonartikel en neemt de volledige locatie/sublocatie over, met behoud van bestaande keuzes rond artikelstandaardlocaties.
- De actie **Terug naar Uitpakken** keert terug zonder nieuwe bestemming.

- In de mobiele kassabon is de route naar Locatiebeheer ook **direct onder de locatiekeuze van elke open bonregel** zichtbaar; niet verborgen in een dropdownoptie. De bestaande desktop-locatiekiezer blijft intact.

- In de locatiekiezer heet de afsluitknop **Overnemen** in plaats van **Sluiten**; de bestaande directe selectie van locatie/sublocatie blijft behouden.

### Uitpakken — locatiekiezer: zoeken en actierij (29 september 2026)

- Het gedeelde zoekveld doorzoekt op mobiel en desktop zowel de naam van de hoofdlocatie als de namen van haar sublocaties. Een sublocatiematch toont de bijbehorende hoofdlocatie en de overeenkomende sublocaties; een hoofdlocatiematch toont haar sublocaties.
- De onderste acties **Standaard locatie**, **Verwijderen** en **Overnemen** vullen, wanneer alle drie zichtbaar zijn, elk een gelijk derde van de beschikbare overlaybreedte. De bestaande twee kolommen voor locatie en sublocatie blijven intact.

### Compacte aantalknoppen Voorraad en Boodschappen (29 september 2026)

- Uitsluitend op de mobiele overzichtsregels van Voorraad en Boodschappen is de combinatie **− / aantal / +** circa 30% smaller; de gedeelde QuantityStepper behoudt elders zijn bestaande afmetingen.
- De knophoogte en veldhoogte blijven 44 px, de app-brede lettergroottes blijven ongewijzigd. Het bewerkbare aantal in Voorraad blijft rechtstreeks via het numerieke toetsenbord aanpasbaar.

## Mobiele detailnavigatie vanaf 29 september 2026

Op alle mobiele lijst- en instellingenschermen met een detailroute wordt de volledige detailrij zelf gebruikt om het detail te openen. Een losse `>`/`›`-chevron of aparte detailknop aan het einde van de rij is overbodig en wordt niet getoond. Bestaande bediening in de rij (checkbox, aantalknoppen en invoervelden) blijft onafhankelijk werken; desktopweergave blijft ongewijzigd.


## Boodschappen — persoonlijke zoekwijze

- Het zoekblok **Artikel toevoegen** toont op desktop en mobiel de filter **Zoekwijze** met **Specifiek** en **Generiek**.
- **Specifiek** is standaard en is bedoeld voor concrete artikelen met de grootste kans op productidentiteit en productfoto; **Generiek** is bedoeld voor Producttypen en Artikelgroepen.
- De zoekwijze is een persoonlijke gebruikersvoorkeur en mag niet huishoudbreed voor andere gebruikers worden overschreven.
- De bestaande centrale kandidaatpresentatie (`SearchCandidateList`) en maximumregel van vijf kandidaten blijven ongewijzigd van kracht.


### Boodschappen — selectie en winkelwagen (30 september 2026)

- In het blok **Artikel toevoegen** staat het zoekveld boven **Zoekwijze**.
- **Zoekwijze** gebruikt de centrale `Select`; trigger, lijst en opties volgen `var(--font-size-ui-body)` en daarmee de app-brede instelling Standaard/Groot/Extra groot.
- De checkbox vóór een mobiele boodschappenregel is een selectiecheckbox voor bulkacties en verandert nooit rechtstreeks de koopstatus.
- **Nog te kopen** staat altijd boven **In winkelwagen**; beide secties blijven tegelijk zichtbaar.
- Geselecteerde regels onder **Nog te kopen** bieden **Verwijderen** en **In winkelwagen**; geselecteerde regels onder **In winkelwagen** bieden **Verwijderen** en **Terug naar nog te kopen**.
- De artikelregel blijft één compacte `MobileArticleRow` met foto, artikelnaam en de bestaande compacte `QuantityStepper`.

## Mobiele Incidentele aankoop (1 oktober 2026)

- De route **Incidentele aankoop toevoegen** gebruikt op viewports van maximaal 720 px een eigen mobiele presentatie; de bestaande desktopweergave blijft boven 720 px ongewijzigd.
- De mobiele pagina gebruikt `MobileModuleHeader` met titel **Incidentele aankoop**, de globale **Terug**-bediening en de centrale mobiele bottom navigation uit `MobileAppChrome`.
- **Barcode scannen** is de primaire mobiele ingang. Na herkenning sluit de camera-overlay en wordt het bestaande barcode-opzoekpad gebruikt om artikelgegevens waar mogelijk aan te vullen.
- Het mobiele formulier staat in één kolom en gebruikt in deze volgorde: Barcode, Artikelnaam, Artikelnummer, Aantal, Aankoopdatum, Locatie, Sublocatie, Winkel / platform, Prijs en Notitie.
- Voor locatiekeuze worden op mobiel uitsluitend hoofdlocaties aangeboden waarvoor ten minste één actieve sublocatie beschikbaar is; locatie en sublocatie gebruiken de centrale `Select`.
- Wanneer geen complete locatie/sublocatiecombinatie beschikbaar is, toont de pagina de actie **Locatie toevoegen** naar **Instellingen → Locaties**.
- Passieve barcode-, validatie- en opslagfeedback gebruikt op mobiel uitsluitend `AppFeedbackProvider/useAppFeedback` en verschuift de formulierinhoud niet.
- Onderaan staan mobiel uitsluitend **Leegmaken** en **Opslaan**. Een aparte knop **Annuleren** wordt niet getoond omdat de globale mobiele **Terug**-bediening die navigatiefunctie vervult.
- Na succesvol opslaan blijft het bestaande gedrag gelden: de aankoop wordt aan Voorraad toegevoegd en de gebruiker keert terug naar **Voorraad**.
- Mobiele invoervelden en acties hebben minimaal circa 44 px touchhoogte, gebruiken uitsluitend de centrale body-/titeltypografie en volgen de app-brede primaire kleur en knopgeometrie.


## Mobiel dashboardstatus vanaf 6 oktober 2026

- De mobiele dashboardstatus gebruikt vijf directe statusknoppen: **Meldingen**, **Boodschappen**, **Bonnen open**, **Bonnen downloaden** en **Bijna op**.
- **Bonnen open** telt unieke kassabonnen die in Kassa of Uitpakken nog niet volledig naar Voorraad zijn verwerkt; bonregels worden niet als afzonderlijke bonnen geteld.
- **Bonnen downloaden** toont uitsluitend een live, objectief bepaalbaar aantal uit persistent gekoppelde winkelaccounts. Browser-assisted koppelingen zonder server-side boninventaris worden niet stil als nul meegeteld.
- **Bijna op** toont het actuele aantal Bijna-op-signalen en opent rechtstreeks de module Bijna op.


## Mobiele actiebalk en Superuser-header vanaf 6 oktober 2026

- De globale mobiele onderste actiebalk bevat geen dubbele acties. **Bijna op** is een vaste beschikbare actie; de overige posities worden uniek aangevuld uit recente beschikbare acties, gevolgd door **Meer**.
- In de mobiele actiebalk gebruikt **Meldingen** een grote cursieve donkergroene letter **i** als informatie-icoon.
- **Voorraad** gebruikt in de mobiele actiebalk een stellingkast met dozen als icoon.
- **Kassa** gebruikt in de mobiele actiebalk een groene betaalpas als icoon.
- **Uitpakken** gebruikt in de mobiele actiebalk een boodschappentas met horizontale kleurstrepen.
- Op de mobiele Superuser-route staat de globale **Terug**-bediening links in een eigen sticky donkergroene headerbalk; zij scrollt niet weg met de pagina-inhoud.


### Mobiele dashboardkleuren en actiebalkiconen — 6 oktober 2026

- De vijf mobiele dashboardstatusknoppen gebruiken lichte pastelachtergronden zodat gewone donkere tekst leesbaar blijft: Meldingen pastelrood, Boodschappen pastelblauw, Bonnen open pastelpaars, Bonnen downloaden pastelgeel en Bijna op pastelbruin.
- De grote cursieve **i** van Meldingen is oranje.
- Bij het icoon **Bijna op** is uitsluitend de neerwaartse pijl oranje; de overige lijnen behouden de reguliere actiebalkkleur.
- Het Voorraad-icoon blijft een stellingkast; de dooscontouren zijn fijner dan de kastlijnen. Rechtsboven en links in het midden staan bewust geen dozen.


### App-brede paginering — 6 oktober 2026

- Alle pagineringscomponenten gebruiken centraal dezelfde bediening: **1**, **−**, **+** en als laatste knop het bekende totale aantal pagina's.
- Alleen wanneer het totale aantal pagina's technisch niet bepaalbaar is, luidt de laatste knop **Einde**.
- Schermen introduceren geen eigen afwijkende labels voor Eerste/Vorige/Volgende/Laatste; de gedeelde `Pagination`-component is hiervoor de UI-authority.


### Mobiele Kassa — directe bonnenlijst en batchgoedkeuring — 6 oktober 2026

- Een deeplink naar **Kassa → Bonnen** initialiseert de mobiele Kassa direct in de bonnenlijst; het camerascherm wordt daarbij niet eerst kort getoond.
- Bij geselecteerde bonnen staat **Goedkeuren** links van **Verwijderen**, met de standaard centrale marge tussen beide acties.
- Batchgoedkeuring hergebruikt per bon de bestaande canonieke receipt-goedkeurroute. Bonnen die niet kunnen worden goedgekeurd blijven geselecteerd en worden expliciet gemeld; geslaagde bonnen gaan volgens de bestaande flow naar Uitpakken.


### Voorraad-hoofdscherm en Kassa-volgorde — 6 oktober 2026

- Het hoofdscherm **Voorraad** toont naast artikelnaam en aantal uitsluitend de gebruikte metadata **Brick**, **Productfamilie**, **Locatie** en **Sublocatie**. Op desktop en mobiel bepaalt de huishoudelijke locatiemodus (`none`, `global`, `exact`) centraal de zichtbare velden: geen locaties, alleen hoofdlocaties, of hoofd- en sublocaties. Deze regel geldt ook voor filters, sortering, detailvelden, aankoop, Uitpakken, Bijna op en locatiegebonden exports; de bestaande opgeslagen historische gegevens blijven behouden. Kolommen worden op sleutel geselecteerd, nooit op fysieke kolompositie. Lege locatievelden worden niet als placeholdermetadata getoond.
- **GPC-groep/Class**, Artikelgroep en een tweede productnaam worden niet meer als extra metadata in het Voorraad-hoofdscherm getoond; zij blijven waar van toepassing beschikbaar in detail- of beheercontext.
- De open bonnen in **Kassa** worden op aankoopdatum oplopend weergegeven: de oudste bon staat bovenaan. Bij gelijke of ontbrekende aankoopdatum is aanmaaktijd de stabiele vervolgsortering.


### Huishoudinstelling automatische kassabongoedkeuring — 6 oktober 2026

- **Instellingen → Winkelimport** bevat per huishouden de instelling **Kassabonnen automatisch goedkeuren**; de veilige standaardwaarde is **uit**.
- Alleen een huishoud-**Beheerder** mag deze instelling wijzigen. Een reguliere **Gebruiker** kan de instelling niet aan- of uitzetten; de backend handhaaft dit met dezelfde admin-authority als de overige huishoudbrede Winkelimport-instellingen.
- Wanneer automatische goedkeuring aan staat, mag alleen een technisch complete bon met geldige winkel, aankoopdatum, ten minste één geldige bonregel en sluitende totalen automatisch naar **Uitpakken** gaan. Twijfel of een totalenafwijking blijft fail-closed in **Kassa**.


- De automatische goedkeurpoort hergebruikt exact dezelfde interne receipt-approval authority als handmatig Goedkeuren. Automatisch goedkeuren staat **geen** totalenoverride toe en stopt bij een afgeleide/default aankoopdatum of een winkelnaam die gebruikerscontrole vereist.
- Voor reeds binnengehaalde digitale winkelbonnen wordt de instelling eveneens toegepast voordat de open Kassa-wachtrij wordt getoond, zodat complete bonnen rechtstreeks naar Uitpakken doorstromen.


### Mobiele Boodschappen en Meer-popup — 6 oktober 2026

- **Boodschappen afgerond** staat buiten en direct onder de sectie/tabel **In winkelwagen**, met de standaard tussenruimte.
- De mobiele actie **Meer** opent een modale popup boven de huidige pagina en navigeert niet naar een afzonderlijk Meer-scherm.
- Een keuze uit de popup sluit deze en opent daarna de gekozen functie; tikken buiten de popup of op sluiten laat de huidige pagina intact.


- Het mobiele **Kassa**-icoon is een eenvoudige betaalpas in de centrale groene Inhuis-kleur; het eerdere kassaregister-icoon vervalt.


### Mobiel Uitpakken — Kassabondetail in dezelfde UI-lijn als Kassa — 7 oktober 2026

- Het mobiele Kassabondetail in **Uitpakken** opent direct op **Bonregels**; de desktop-tabs **Bonregels** en **Diagnose** worden op mobiel niet getoond.
- Boven de bonregels staat op mobiel één gecombineerd zoek-/filterveld. Dit veld zoekt over artikeltekst, status en statusreden, mapping, locatie, artikelgroep en de aanduiding dat een regel al naar voorraad is verwerkt.
- De eerdere losse mobiele filters voor status, mapping en locatie en de afzonderlijke actie **Filters wissen** vervallen in dit detail; desktop behoudt zijn bestaande tabel- en filterbediening.
- De bonregels blijven op mobiel als compacte kaart-/lijstweergave met paginering staan, in dezelfde mobiele detailtaal als **Kassa**.
- In het mobiele kassabondetail heeft iedere bonregel een zichtbare actie **Details**. Die opent dezelfde bestaande bonartikeldetailfunctie als desktop, inclusief barcode/GTIN-controle, barcodecamera, universeel artikel en koppelen.
- Een huishoud-Beheerder gebruikt op mobiel dezelfde locatiepicker als desktop en kan daarin inline **+ Nieuwe locatie** en **+ Nieuwe sublocatie** gebruiken; de nieuw aangemaakte keuze wordt via de bestaande flow direct op de bonregel toegepast.
- De actie **Exporteren** wordt in het mobiele Uitpakken-Kassabondetail niet getoond; desktop blijft ongewijzigd.
- De kassabonkop toont mobiel alleen **Winkel · aankoopdatum** als duidelijke donkergroene bloktitel; technische status-, regelaantal- en vereenvoudigingstoelichting wordt daar niet getoond.
- Boven de bonregels staat één checkbox **Alle artikelen** waarmee alle nog niet verwerkte artikelregels van de kassabon in één keer worden geselecteerd, ook wanneer ze over meerdere mobiele pagina's zijn verdeeld.
- De mobiele bulkactie voor locatie heet **Pas standaardlocatie toe**.
- De mobiele samenvattingsregel **Totaal / Klaar / Actie nodig / Al naar voorraad** wordt niet getoond.
- Bonregels die klaar zijn om naar Voorraad te gaan hebben een lichtgroene achtergrond; open bonregels die nog niet klaar zijn hebben een lichtoranje achtergrond; reeds verwerkte regels blijven neutraal en alleen-lezen.
- Autorisaties blijven leidend: een Viewer kan details bekijken maar geen locatie, artikelgroep, barcodekoppeling of voorraadverwerking wijzigen; locatie-aanmaak blijft uitsluitend beschikbaar voor de huishoud-Beheerder; reeds verwerkte regels zijn in detail alleen-lezen.



### Huishoudwisselaar in de header — 7 oktober 2026

- De huishoudwisselaar in de gedeelde header wordt uitsluitend getoond wanneer de backend expliciet `can_switch_households=true` retourneert én er meer dan één beschikbaar regulier huishouden is.
- Bij één huishouden, een niet-reguliere context of een fout bij het ophalen van huishoudens wordt de wisselaar fail-closed niet getoond.
- Deze regel verandert geen styling, maatvoering of design tokens van de header; zij borgt alleen dat de bestaande wisselbediening niet zichtbaar blijft zonder actuele server-side authority.
- De zichtbaarheid van deze bediening is daarmee onderdeel van de gedeelde Header-contractafspraak en mag niet door alleen client-side telling van huishoudens worden afgeleid.


### App-breed mobiel: Exporteren is desktop-only — 7 oktober 2026

- Op de centrale mobiele viewport (`<=720px`) wordt de actie **Exporteren** nergens in Inhuis gebruikerszichtbaar aangeboden, ongeacht module, overzicht of detailscherm.
- Desktopweergaven (`>720px`) behouden bestaande exportfunctionaliteit ongewijzigd.
- Deze app-brede mobiele regel vervangt oudere mobiele afspraken waarin **Exporteren** nog als zichtbare bulk- of detailactie werd genoemd.
- De exportcode hoeft niet per module te worden verwijderd; de gedeelde Button-authority markeert de exacte actie **Exporteren** en de centrale mobiele styling verbergt die uitsluitend op de mobiele viewport.

## Pagina-eigen meldingen bij Winkelkoppelingen — 11 oktober 2026

- Het resultaat van handmatige AH-bonnensynchronisatie wordt op **Winkelkoppelingen** getoond via de bestaande centrale `AppFeedbackProvider` en blijft op die pagina zichtbaar tot de gebruiker de melding sluit of navigeert.
- Bij verlaten van de pagina **Winkelkoppelingen** wordt de bijbehorende AH-synchronisatiemelding direct verwijderd. Een laat binnenkomend resultaat mag die melding niet opnieuw tonen op een andere pagina.
- De eigenaar van de melding wordt onderscheiden met de sleutel `ah-receipt-sync`. De op pagina-verlaten uitgevoerde opruiming mag uitsluitend een melding met deze sleutel wissen, nooit een gelijktijdige melding van een andere module.
- Er is **geen nieuwe modale, kaart-, kleur- of tokenvariant** geïntroduceerd; gebruik en vormgeving volgen volledig de bestaande centrale feedbackstijl.

### Lidl-webimport: paginagebonden feedback en eerlijke verwerkingstelling — 11 oktober 2026

- Lidl-webimportmeldingen gebruiken dezelfde centrale `AppFeedbackProvider` als AH en krijgen een eigen sleutel `lidl-receipt-import`. Bij verlaten van Winkelkoppelingen verdwijnen uitsluitend de Lidl- en AH-pagina-eigen syncmeldingen; meldingen van andere onderdelen blijven intact.
- Ook bij een laat antwoord van de browserbridge na het verlaten van Winkelkoppelingen verschijnt geen nieuwe Lidl-melding op Kassa of elders.
- Een succesvolle serverreactie betekent niet automatisch een nieuwe bon. De Lidl-terugkoppeling onderscheidt **nieuw**, **al bekend**, **bestaande bon bijgewerkt** en **mislukt** aan de hand van het bestaande backend-importresultaat. Een onbekend resultaat telt nooit stilzwijgend als nieuw.
- De melding presenteert alleen aantoonbaar nieuwe bonnen als toegevoegd aan Kassa; bestaande bonnen houden hun bestaande verwerkingstoestand. Er wordt geen nieuw feedbackdesign, kleurpatroon of modale variant geïntroduceerd.

## Mobiele headerbranding en Uitpakken-acties (PR #588)

- De gedeelde mobiele header toont rechts het officiële tweedelige InHuis-woordmerk uit de bestaande inlogpagina (de herkenbare groene cursieve **In** plus **Huis**), op mobiele schaal. Geen los huis-pictogram als vervanging voor de productidentiteit.
- Deze headercorrectie is appbreed: individuele schermen plaatsen geen eigen afwijkend mobiel headerlogo.
- In het mobiele Uitpakken-overzicht staan de bestaande bulkacties **Exporteren** en **Verwijderen** onder de paginering in de normale documentstroom. Het actiegebied is niet sticky/fixed en krijgt geen extra wit paneel, rand of aparte achtergrond.
- Bestaande voorwaarden voor selectie, beschikbaarheid en autorisaties blijven van toepassing.

## Uniforme paginering voor tabellen en lijsten — 15 oktober 2026

Voor alle gebruikerszichtbare tabellen en lange, tabelachtige lijsten op desktop en mobiel geldt de uniforme pagineringsbaseline:

- Per pagina worden maximaal **10 resultaten** getoond, na filtering en sortering over de volledige relevante resultaatset.
- De pagineringsbediening staat **onder** de tabel of lijst in de normale documentstroom en verschijnt uitsluitend wanneer er meer dan 10 resultaten zijn; zij is niet sticky of zwevend.
- Bij wijziging van filters of sortering wordt pagina 1 getoond; na verwijdering of mutatie wordt een inmiddels ongeldige paginapositie naar de laatste bestaande pagina teruggebracht.
- Bestaande geselecteerde records blijven geselecteerd bij wisselen van pagina. Een actie **Alles selecteren** heeft uitsluitend betrekking op de zichtbare records van de huidige pagina; bulkacties respecteren de totale expliciete selectie.
- Dezelfde regels gelden voor eigen tabelimplementaties, de gedeelde `DataTable` en mobiele kaartlijsten; reeds aanwezige paginering wordt hergebruikt en niet gedupliceerd.
- Korte statische navigatiemenu's, formulieren en vaste configuratiekeuzes worden niet kunstmatig gepagineerd.

## Rustige paginawisseling (desktop en mobiel)

Bij een asynchrone paginawisseling blijven de laatst geladen tabelregels of mobiele kaarten zichtbaar totdat de nieuwe set succesvol beschikbaar is (stale-while-revalidate). Alleen de records/kaarten en totalen voor de nieuwe pagina worden daarna tegelijk vervangen. Gebruik een bescheiden voortgangsindicatie zonder lege tussenweergave en blokkeer tijdelijk acties op nog zichtbare regels van de vorige pagina. Bij een eerste bezoek zonder eerdere resultaten blijft de normale laadmelding gelden. Bij wisseling van huishouden, autorisatiescope of andere gevoelige dataset mogen oude records niet zichtbaar blijven. Lokale paginering over al aanwezige gegevens wisselt direct, zonder laadstatus.

## PR #590 — uniforme mobiele tabelselectie en bulkacties (17 oktober 2026)

- **Uitpakken mobiel is de referentie**: de checkbox **Alles** staat bovenaan, rechts uitgelijnd direct boven iedere selecteerbare lijst/tabel. De selectie geldt voor de zichtbare pagina en bewaart een eerder geselecteerde andere pagina waar het scherm die selectie ondersteunt.
- Bulkknoppen staan **rechts onder de tabel en onder de paginering**, in de normale documentstroom (geen sticky of zwevend actieblok). Dit geldt ook wanneer meerdere knoppen over regels moeten afbreken op smalle schermen.
- Gebruik waar toepasselijk de gedeelde CSS-klassen `rz-mobile-table-select-row` en `rz-mobile-table-bulk-actions`, niet per scherm verschillende selectiebalken.
- Toepassing op de mobiele bulkoverzichten Uitpakken (zowel bonnenlijst als bonregels in het detail), Kassa-bonnen, Kassa-bonregels en Bijna op. De bonregels in Uitpakken selecteren met **Alles** alleen de huidige pagina; selectie op andere pagina's blijft intact. Schermen zonder bulkselectie (zoals mobiele Voorraad en Boodschappen) krijgen niet kunstmatig een selectievakje.
- **Bijna op** behoudt de aparte handeling **Verwijderingen ongedaan maken** onder het tabelpaneel op de groene schermachtergrond; deze handeling valt niet onder geselecteerde-rijen-bulkacties.

## PR #590 — compact mobiel Dashboard (17 oktober 2026)

- In de vijf bovenste status-/navigatietegels staat de **telling bovenaan** en de omschrijving **onderaan** in de tegel, gecentreerd; kleuren, tellerbronnen en navigatie blijven gelijk.
- In iedere mobiele dashboardgrafiek staan de **titel links en de bijbehorende waarde rechts op dezelfde eerste regel**. De bestaande toelichting volgt er direct onder in **zwart**. De grafiek zelf en de vier periode-/drilldowncontracten blijven ongewijzigd.
- De gedeelde `mobileHome.css`-grid gebruikt `title value` gevolgd door `detail detail` en `chart chart`. Er wordt geen afzonderlijke mobiele datalogica of tweede bron voor bedragen toegevoegd.

## PR #590 — verdere verdichting mobiel Dashboard (17 oktober 2026)

- Verwijder de **gezamenlijke witte achtergrond en omlijsting** achter de vijf status-tegels en achter de periodeknoppen Dagen/Weken/Maanden. Behoud de vijf afzonderlijke gekleurde klikbare tegels en de zichtbare actieve periodeknop.
- Toon de welkomtekst en de gepersonaliseerde subtitel op dezelfde regel waar voldoende ruimte is; regelomloop blijft mogelijk op smalle mobiele schermen.
- Maak de grafiekkaarten compacter met minder verticale kaartpadding en tussenruimte. Behoud de bestaande grafiekhoogte, aslabels, klikbare staven en toegankelijke focusstijlen: verkleinen mag geen gegevens of assen afsnijden.
- Deze wijziging raakt alleen de mobiele dashboardpresentatie; waarden, periodefilters, grafiekgegevens en drilldowns blijven ongewijzigd.

## PR #591 — heldere huishoudwissel en rustige Kassa-start (18 oktober 2026)

- Keuzevelden en dropdowns in de header tonen **donkergroene tekst op een witte of lichtgroene achtergrond**, of **witte tekst op een donkergroene achtergrond**. Witte tekst op grijs en andere onvoldoende contrasterende combinaties zijn niet toegestaan. Deze norm geldt ook voor de zichtbare opties van de huishoudwisselaar.
- De huishoudwisselaar blijft een bestaande toegankelijke select, met de actuele huishoudnaam, bestaande autorisatievoorwaarden en zichtbare toetsenbordfocus. Er worden geen nieuwe rollen of wisselroutes ingevoerd.
- In Kassa desktop is het paneel met de afbeelding/preview van de kassabon **standaard ingeklapt** bij openen of wisselen van bon. De gebruiker kan het paneel altijd weer uitklappen; de inhoud en bonregels blijven beschikbaar.
- Voorraad presenteert aanwezige artikelregels zodra de primaire voorraadrespons arriveert; optionele artikelgroeplabels mogen later worden aangevuld, zonder wijzigingen van bewerkte artikelwaarden of huishoudencontext.
- De bestaande pagineringsstandaard blijft **10 resultaten per pagina**; een eventuele appbrede wijziging naar 8 vereist een apart expliciet PO-besluit en daarop aansluitende contractaanpassing.

## PR #591 — mobiele kassabonkaarten en uniforme actiebalk (18 oktober 2026)

- De mobiele bonnenlijsten van **Uitpakken** en **Kassa** gebruiken dezelfde compacte kaartstructuur: selectiecheckbox links, winkelnaam bovenaan, daaronder datum en aantal artikelen. De statusnaam wordt **niet als zichtbare tekst** op de kaart herhaald.
- Een bon met de status **Controle nodig** krijgt als volledig kaartvlak lichtoranje (`#FFF1DC`); **Gecontroleerd** krijgt een volledig lichtgroen kaartvlak (`#EEF7F0`). Deze achtergrond blijft zichtbaar bij selectie, hover en aanraking. Andere statussen behouden hun neutrale weergave; de feitelijke status, filters en verwerkingsregels blijven ongewijzigd.
- De niet-zichtbare status blijft via de toegankelijke naam van de openknop beschikbaar voor ondersteunende technologie.
- In de vaste mobiele actiebalk is **Meer** een ongekaderde actie, met dezelfde iconhoogte (44 px), totaalhoogte, tekstpositie en focusbehandeling als de andere acties. Geen extra knoprand of afwijkende knopachtergrond.

## PR #591 — bonnenlijsten zonder omvattend paneel (18 oktober 2026)

- In de mobiele bonnenlijsten van **Kassa** en **Uitpakken** staat **geen wit of ander omvattend paneel** achter de afzonderlijke bonkaarten. De lijstcontainer is transparant, zonder eigen rand of afronding; de lichtgroene schermachtergrond blijft tussen de kaarten zichtbaar.
- De checkbox voor selectie staat **naast en buiten de eigenlijke bonkaart**, rechtstreeks op de lichtgroene schermachtergrond.
- Alleen het klikbare individuele bonpaneel heeft een eigen afgeronde achtergrond en een subtiele schaduw. De kleur blijft oranje bij **Controle nodig**, lichtgroen bij **Gecontroleerd**, en wit bij overige statussen. Dit betreft uitsluitend de visuele presentatie; status, bonselectie en verwerking blijven ongewijzigd.

## PR #595 — onderhoudsmelding als headeroverlay

- De bestaande onderhoudsmelding staat op desktop en mobiel als vaste overlay over de header, zonder extra ruimte boven de header.
- Toon de tekst vetgedrukt op een dekkende lichtoranje achtergrond met donkere tekst en duidelijke rand. Lange berichten breken af en blijven binnen de viewport scrollbaar.
- Behoud de bestaande statusbron, verversingsinterval, aankondigingstekst en blokkeringsmelding. Bij normale status verdwijnt de overlay.

## Winkelkoppelingen — compact overzicht (PO, 23 oktober 2026)

De pagina **Winkelkoppelingen** toont zonder extra inleidend paneel één titel **Mijn winkelkoppelingen** en direct daaronder de bestaande `DataTable`, met uitsluitend de kolommen **Winkel**, **Laatst bijgewerkt** en **Status** (de actieknoppen staan in de Status-kolom). Geen samenvatting, technische uitleg of apart klantenkaartpaneel boven of onder deze overzichtstabel. De bij de gekozen winkel behorende bediening en uniforme voortgang volgen onder de tabel.

Voor Aldi en PLUS luidt de zichtbare statusknop **Geen koppeling mogelijk**, met eenvoudige uitleg dat er geen digitale kassabonnen via website of klantenpas beschikbaar zijn. De presentatie moet op desktop en mobiel begrijpelijk blijven; op mobiel worden de drie kolommen met compacte breedten en zonder technische extra kolommen getoond.

In alle gebruikerszichtbare teksten wordt waar mogelijk **Inhuis** gebruikt in plaats van de technische infrastructuurterm 'server'. Onderdelen die technisch `server` heten (variabelen, API's, interne statuscodes) blijven ongewijzigd om contractbreuk te vermijden. Voor onderhouduitleg is **Onderhoud aan Inhuis** de functionele benaming.


## Winkelkoppelingen: vaste paneelbreedte en Jumbo-koppelvenster — 23 oktober 2026

De drie-kolomstabel met **Winkel**, **Laatst bijgewerkt** en **Status** bepaalt de beschikbare paneelbreedte: alle onderliggende, op aanvraag zichtbare winkelpanelen gebruiken dezelfde breedte, zodat er bij het wisselen van winkel geen horizontale sprong optreedt. Kleinere mobiele viewports behouden binnen de tabel de bestaande horizontale scroll.

Voor Jumbo en Lidl toont **Laatst bijgewerkt** de geverifieerde laatste importdatum of, bij een eerste import, **1 januari van het voorafgaande jaar** als herkenbare startdatum. De `Vanaf`-datum in het onderliggende paneel komt overeen met diezelfde datum; gebruikers kunnen handmatig een andere periode kiezen. Na een succesvol afgesloten import kan de datum worden ververst.

De Jumbo-bedieningsrij plaatst **Open mijn Jumbo** links en **Eerste keer koppelen met Jumbo?** rechts. De tweede knop opent een modal met een naar de favorietenbalk sleepbare **Jumbo-bonnen ophalen**-knop. Deze modal sluit uitsluitend door **OK**, niet door Escape of klikken buiten de modal, en behoudt de toetsenbordfocus binnen het venster. Voor de openstaande modal blijven dezelfde bestaande Inhuis-knoppen en tekst-/contrastregels gelden.

## Winkelkoppelingen: niet-interactieve onbeschikbare status en uniforme retailerpanelen — 23 oktober 2026

Bij Aldi en PLUS is **Geen koppeling mogelijk** in de Status-kolom gewone tekst met de Inhuis-primaire donkergroene kleur; geen knop, hoveractie of toetsenbordfocus. De eenvoudige reden blijft beschikbaar via het label/de tooltip. De andere winkels houden een echte actieknop.

De onderste Jumbo- en Lidl-panelen hanteren dezelfde presentatievolgorde en maatvoering: dezelfde twee datumvelden, één horizontale actierij (**Open mijn [winkel]** links; **Eerste keer koppelen met [winkel]?** rechts) en voor de eerste keer dezelfde gedeelde overlay met sleepbare browserfavoriet. Beide overlays hebben één sluitactie, **OK**, en blijven staan bij Escape of klikken buiten het venster. Het technische verschil blijft intern: Lidl slaat een gewijzigde importperiode via de bestaande huishoudroute automatisch op zodra de gebruiker op **Open mijn Lidl** klikt. Alleen na bevestigde opslag wordt het Lidl-tabblad geopend. De extra knoppen **Periode opslaan** en **Automatische periode** en de bijbehorende waarschuwing zijn verwijderd; bij een fout krijgt de gebruiker één begrijpelijke melding en blijft de Lidl-bonophaalactie zonder effect. De bestaande bonimport en autorisatie blijven intact.

## Winkelkoppelingen: exacte gedeelde Jumbo/Lidl-paneelgeometrie (PO, 23 oktober 2026)

Beide winkelpanelen zijn één en dezelfde `RetailerReceiptPanel`-component. Kopieer de markup voor Jumbo en Lidl niet meer afzonderlijk. Gebruik dezelfde ene korte toelichting (‘Kies de periode en haal je kassabonnen op.’), dezelfde typografie, identieke datumveldvolgorde en verticale marges. De onderste acties staan in een vaste gedeelde tweekolomsindeling met op desktop 160 px voor **Open mijn [winkel]** en 240 px voor **Eerste keer koppelen met [winkel]?**. Op kleine schermen worden beide kolommen evenredig geschaald, waarbij hun posities en breedtes tussen winkels exact overeenkomen en knopteksten mogen afbreken. Na openen van Jumbo of Lidl mag geen verschil ontstaan in buitenbreedte, panelhoogte (zonder importresultaten), veldhoogte of verticale positie van de datums en knoppen. Provider-specifieke opslag, accountautorisatie, bonbevestiging, foutmeldingen en browseroverdracht blijven technische logica buiten dit gedeelde visuele component.

## Winkelkoppelingen: reguliere verticale afstanden in winkelpanelen (PO, 23 oktober 2026)

De onderste winkelpanelen behouden op mobiel dezelfde reguliere verticale tussenruimte als op desktop: 12 px tussen hoofdonderdelen en datumvelden, 6 px tussen datumlabel en invoerveld en 6 px boven toelichtingen. Bestaande interne afstanden van 10 of 6 px in overige winkelpanelen blijven behouden. Dit vervangt het eerdere besluit om mobiele detailregels op nul te zetten. De compacte overzichtstabel bovenaan blijft ongewijzigd. Jumbo en Lidl blijven dezelfde gedeelde component gebruiken; globale Input-opmaak wordt niet gewijzigd. Gerichte layoutcontroles gelden op 390, 500, 896 en 1280 px.

## Winkelkoppelingen: compacte mobiele hoofdtabel (PO, 23 oktober 2026)

Op mobiel wordt **Mijn winkelkoppelingen** weergegeven als één compacte rij per winkel in de bestaande `DataTable`, met éénmaal de kolomkoppen **Winkel**, **Laatst bijgewerkt**, **Status**. De algemene Instellingen-opmaak die tabelrijen omzet naar grote gestapelde kaartjes geldt niet voor uitsluitend deze tabel. Daardoor staan de winkelnaam, datum en actie naast elkaar in één korte rij, zonder telkens drie herhaalde labels en zonder extra binnenpanelen. De Status-knoppen blijven rechtstreeks bedienbaar en **Geen koppeling mogelijk** blijft niet-klikbare donkergroene tekst. Op desktop en alle andere mobiele Instellingen-tabellen verandert niets. Er gelden gerichte controles voor 390, 500 en 896 pixels; de zes winkelregels blijven in beeld en de tabel mag niet horizontaal uit het scherm lopen.


## Externe databases: automatisch producttype — 23 oktober 2026

Het bestaande detailpaneel toont **Automatisch producttype voor Bijna op** als
read-only resultaat, via dezelfde koppen, tekst en feedbacktypografie als de
omringende secties. De standaardflow vraagt geen varianttekst of bevestiging
van deze afgeleide indeling. Bij onvoldoende gegevens staat expliciet dat het
artikel voorlopig apart blijft en geen invoer nodig is. Bestaande optionele
platformtools voor bron-/GPC-beheer blijven beschikbaar. De verandering gebruikt
geen nieuwe kleuren, kader-, formulier- of navigatiepatronen. Zowel 390 als
1280 pixels worden gericht getest.

### GPC-selectie in Externe databases — 24 oktober 2026

Een keuzelijst die als keuze wordt gepresenteerd is bedienbaar zodra de
classificatiecontrole klaar is. De geselecteerde code wordt expliciet als
selectie getoond, met uitleg over generiek versus exact koppelen. Selecteren
is geen opslaan. Tijdens controleren of opslaan mag de bestaande centrale
select tijdelijk worden uitgeschakeld.

### Externe databases 2: zeven kandidaten per pagina — PO, 25 oktober 2026

Uitsluitend de onderste kandidatentabel toont maximaal **7 resultaten per pagina**
op desktop en mobiel. Meer kandidaten blijven beschikbaar via de bestaande
DataTable-paginering onder de tabel; filteren en sorteren bestrijken alle
opgehaalde resultaten en zetten de pagina terug op 1. De bovenste artikellijst
en de algemene standaard van 10 wijzigen niet. Het bestaande productpaneel
toont ook AH-/Jumbo-bronbewijs; naamsuggesties blijven expliciet herkenbaar.

### Externe databases 2: compacte kandidatentabel — PO, 25 oktober 2026

De eerste kolom toont alleen het volgnummer; de zichtbare kop **Voorkeur**
vervalt. **Herkenning** benoemt uitsluitend herkenning op naam zonder het woord
*Suggestie*, en in de kolom **Bron** wordt *Open Food Facts* afgekort tot **OFF**.
De toelichting boven de onderste tabel introduceert deze afkorting als
**Open Food Facts (OFF)**. De standaardmelding over Jumbo-producten die alleen
op naam overeenkomen wordt in dit paneel niet herhaald; eventuele aanvullende
bronwaarschuwingen blijven zichtbaar. Tussen paneeltitel en toelichting en
tussen toelichting en direct volgende tabel staat telkens één compacte
regel tussenruimte; geen lege melding mag een extra rij toevoegen.

### Artikel-synoniemen — PO, 26 oktober 2026

De actiebutton **Artikel-synoniemen** is beschikbaar voor Superusers en
Frontteamleden. Het scherm gebruikt AppShell, ScreenCard en de centrale DataTable
met selectie, kolomfilters, sortering, resize en standaardpaginering. De bulkknop
**Koppelen** staat bij de tabelacties onder de tabel en is inactief zonder selectie.
De zeven kolommen zijn: selectie (lege, smalle kolomkop); eerste artikelnaam, foto en winkel; tweede
artikelnaam, foto en andere winkel. De afbeelding gebruikt de gedeelde
Catalogusfoto met placeholder. Een zichtbare winkelaanduiding is altijd afkomstig
uit vastgelegde winkelinformatie. De knop Vernieuwen vervalt.
Catalogus desktop toont de numerieke, rechts uitgelijnde, sorteerbare en
filterbare kolom **Gekoppelde winkels** naast Huishoudartikelen. Het gaat om
unieke andere winkels van uitsluitend directe bevestigde synoniemkoppelingen;
de waarde staat ook op mobiel, in het artikeldetail en in de export.
Er is één korte toelichting over handmatig controleren en een link naar
Externe databases 2 voor ontbrekende codes. De mobiele header/Terug en feedback
komen uit de bestaande gedeelde componenten.

### Externe databases 2: vrij zoeken in OFF — PO, 26 oktober 2026

De vaste productgegevensregel is de enige toelichting in het automatische
kandidatenpaneel: eventuele bronstatusalinea's, bronbewijsdetails en links
worden daar niet meer getoond. Direct daarna staat de knop **Zelf zoeken in
OFF**. Deze opent een afzonderlijk scherm met één vrij zoektekstveld en
een zoekknop. OFF-resultaten komen in een gewone DataTable, zonder eigen
kolomfilters en met zeven kandidaten per pagina en paginering als er meer
resultaten zijn. Het zoekscherm heeft **geen extra Terugknop**: de mobiele gedeelde
header-Terug blijft bestaan. De Overeenkomstkolom toont een niet-nul
productrelevantiescore (winkelnamen worden niet als naamovereenkomst geteld)
en bepaalt standaard de rangorde; niet-berekenbare scores verschijnen als
streepje, niet als verzonnen 0%. Dubbelklik op desktop, tik op mobiel of
Enter op een rij opent de waarschuwingsoverlay met uitsluitend de vraag
**Weet u zeker dat u dit artikel wilt koppelen?** en **Annuleren** / **OK**,
zonder extra titel of toelichting. Bij OK valideert de backend een kortlevend,
cryptografisch ondertekend OFF-zoekbewijs, bronbonartikel en GTIN, zonder
tweede externe OFF-opvraag. De centrale Catalogus koppelt alleen bij de
verplichte identiteit-, merk- en officiële GS1 GPC-controles. Een verlopen
bewijs of ontbrekende officiële classificatie geeft na OK een foutmelding
in **Externe databases 2**; nooit een onterechte succesmelding of databasewrite.
Ook na een bevestigingsfout of timeout keert **OK** terug naar het overzicht.
Een niet ontvangen serverbevestiging wordt altijd als **niet bevestigd**
getoond. Een succesmelding verdwijnt na maximaal vier seconden. Een mislukte
Catalogusmutatie is een blijvende, aanklikbare foutregel tot de gebruiker die
zelf sluit of het scherm verlaat, zodat de afwijzing niet onopgemerkt verdwijnt.
Alleen bij bevestigd `linked: true` verschijnt de succesmelding. **Annuleren** sluit
alleen de dialoog en blijft op het zoekscherm zonder koppeling.
OFF-zoeken zelf blijft uitsluitend lezen.

### Externe databases 2: tellerkleuren en gezamenlijk OFF-zoekveld — PO, 28 oktober 2026

De drie klikbare statusfilters boven de ED2-tabel hebben elk een herkenbare
achtergrond: **Gekoppeld** lichtgroen (`#D9F5E0`), **Niet gekoppeld**
lichtoranje (`#FFD9A8`) en **Classificatie ontbreekt** wit (`#FFFFFF`).
Alle drie gebruiken donkergroene tekst en rand; de actieve selectie behoudt
een duidelijk zichtbaar extra kader. De statustekst blijft altijd zichtbaar,
zodat kleur niet als enig betekenissignaal dient.

Het afzonderlijke scherm **Zelf zoeken in OFF** heeft één invoerveld voor
omschrijving, merk, trefwoorden of barcode. Een invoer met alleen cijfers
wordt als GTIN/EAN behandeld (8, 12, 13 of 14 cijfers); anders zoekt Inhuis
op tekst. Het onderscheid verandert geen backendvalidatie of expliciete
koppelbevestiging. De centrale knop **Zoeken** staat direct rechts naast het
veld, met exact gelijke invoer-/knophoogte en gelijk uitgelijnde onderranden,
ook bij een smalle mobiele viewport. Er komen geen extra zoekvelden of
afwijkende knopcomponenten bij.

### Externe databases 2: artikelkop en bulkverwerking — PO, 28 oktober 2026

In **Zelf zoeken in OFF** staat direct boven het gecombineerde zoekveld de
geselecteerde bonartikelnaam **vetgedrukt**; het voorafgaande label `Artikel:`
blijft normaal. De ED2-hoofdtabel heeft een smalle selectiekolom zonder titel.
**Alles op pagina** selecteert uitsluitend de getoonde tabelpagina; een selectie
op andere pagina's blijft bewaard. **Exporteren** en **Ontkoppelen** staan als
bulkacties onder de tabel en zijn zichtbaar maar inactief zonder passende
selectie. Exporteren levert uitsluitend de geselecteerde artikelen als CSV;
ontkoppelen vraagt eerst expliciete bevestiging met **Annuleren** en **OK**.
Alleen een aantoonbare OFF-koppeling kan ontkoppeld worden, maximaal honderd
bonartikelen per keer. Bij een serverfout of verouderde selectie blijft de
actie zonder succesvolle melding. Na een geslaagde ontkoppeling worden de
tellers en de tabel ververst. Bestaande DataTable-opmaak, sortering, filters,
resize, paginering en mobiele bediening blijven leidend.

### Externe databases 2: GS1-classificatie aanvullen en tekstfilters — PO, 28 oktober 2026

De kolomtitel **Status** wordt **GS1-class.**; de kolom blijft de bekende
Nederlandse statusteksten weergeven. Onder zowel **Art.code** als
**GS1-class.** staat het standaard tekstfilter van de gedeelde `DataTable`,
zonder afwijkende keuzelijst. De drie gekleurde tellers blijven aparte
klikfilters en kunnen samen met de tekstfilters worden gebruikt.

Bij **Classificatie ontbreekt** opent een compact GS1-aanvulpaneel in ED2,
met de bonartikelnaam vetgedrukt, officiële GS1-voorstellen en één zoekveld
voor code of Nederlandse omschrijving. De kandidaatregels volgen de gewone
`DataTable` met maximaal zeven per pagina. Een regel kiezen is géén mutatie;
**Classificatie opslaan** vraagt expliciet **Annuleren/OK**. Bij bewezen
succes sluit het paneel en vernieuwt de bovenste tabel inclusief tellers;
bij fouten blijft de gebruiker op het paneel met een leesbare melding.


### Catalogus: artikelclassificaties en leesbare OFF-voorstellen — PO, 28 oktober 2026

Het scherm **Artikelclassificaties toekennen** gebruikt de bestaande, gedeelde
`DataTable` met een selectiekolom zonder titel, standaard kolomfilters,
sortering, verstelbare kolombreedtes en paginering van acht rijen. Er zijn
geen afzonderlijke zoekvelden en geen extra navigatie per honderd rijen.
De titel en de tekst daaronder zijn respectievelijk **Artikelclassificaties
toekennen** en **Via OFF kun je suggesties opvragen voor de artikelclassificatie.**

De tabel toont **Artikel**, **Barcode**, **Artikelclassificatie** en
**Voorgestelde artikelclassificatie**. De volledige tabelbreedte, het
tabelkader, de paginering en de vier bulkacties zijn op elkaar uitgelijnd,
zonder een lege randstrook aan de rechterzijde. Onder de paginering staan
**Voorstel ophalen**, **Voorstel bevestigen**, **Exporteren** en
**Classificatie verwijderen**; ze blijven zichtbaar en worden alleen actief
bij een passende selectie. Bevestiging slaat uitsluitend een expliciet
beoordeelde classificatie op; verwijderen vraagt een aparte bevestiging en
laat het artikel, de barcode en de wijzigingshistorie ongemoeid.

Lange voorgestelde classificaties mogen compact worden afgekapt in een
tabelcel, maar de voorsteltekst is altijd aanklikbaar. Die klik opent een
duidelijke, gecentreerde Inhuis-melding met **volledig witte ondoorzichtige
achtergrond**, een herkenbare donkergroene rand en goed afbrekende regels.
De volledige categorie, artikelnaam, barcode en eventuele waarschuwing
moeten leesbaar zijn zonder onderliggende tabeltekst die doorschijnt.
De gebruiker sluit de melding via **Sluiten** of een klik buiten de melding.
Een herhaalde klik op hetzelfde voorstel opent dezelfde melding opnieuw.

Wanneer meerdere geselecteerde artikelen via **Voorstel ophalen** worden
beoordeeld, verschijnt uitsluitend het **eerste geslaagde OFF-voorstel
direct bij ontvangst** automatisch in de melding. De overige OFF-verzoeken
lopen vervolgens op de achtergrond door en vullen hun eigen tabelrij,
zonder de bestaande melding te vervangen of een tweede automatische
overlay te tonen. Na sluiten kan de gebruiker elk afzonderlijk voorstel
zelf opnieuw openen. Het tonen of sluiten van voorstellen is geen
classificatiebevestiging.

### Catalogus: zichtbare artikelclassificatie en standaardfilter — PO, 28 oktober 2026

De aparte, handmatig bevestigde **Artikelclassificatie** staat in de
hoofdtabel **Catalogus** direct naast **Universeel artikel**, zodat deze niet
buiten beeld aan het verre rechtereinde van de tabel verdwijnt. Dezelfde
bevestigde categorie wordt in het mobiele overzicht en het artikeldetail
getoond, zonder bestaande GS1/GPC-velden te veranderen.

In **Artikelclassificaties toekennen** start het standaard tekstfilter onder
**Artikelclassificatie** met **Niet geclassificeerd**. De waarde in het filter
moet gelijk zijn aan de zichtbare tekst in de cel en aan de filterbare waarde:
een lege, oningevulde classificatie is dus niet intern een lege string voor de
gebruiker. Na bevestigen verdwijnt het artikel uit de standaardselectie met
ontbrekende classificaties, maar is via wissen van het filter of in de
Catalogus weer terug te vinden. Sortering en zoeken behandelen de status
op beide schermen identiek.


## Synoniemenanalyse in centrale Catalogus — 29 oktober 2026

De Catalogus toont voor Superusers en Frontteamleden zowel op desktop als mobiel
een actie **Synoniemenanalyse**. De route gebruikt de bestaande gedeelde mobiele
sticky header en de bestaande platformrol-/permissieafscherming.

Het scherm gebruikt de bestaande **ScreenCard**, **Button**, **Select** en
**DataTable** in plaats van nieuwe tabel-, filter- of navigatiecomponenten.
De indeling bestaat uit:
- een compacte rij tellers voor rechtstreeks bevestigde artikelparen, open
  tekstkandidaten, artikelen zonder gevonden kandidaat en artikelen waarvan
  de winkel onbekend is;
- filters op artikelsoort, winkel, status en zoektekst;
- een standaard gepagineerde tabel met artikelsoort, winkel en aantallen;
- een tweede standaard gepagineerde tabel voor de betrokken Catalogusartikelen,
  met Catalogusfoto, rechtstreeks gekoppelde winkels, voorstelstatus en een
  doorklikactie naar de bestaande handmatige Artikel-synoniemen-beoordeling.

Getallen zijn uitsluitend gebaseerd op actuele centrale Catalogusgegevens.
De UI vermeldt dat een tekstkandidaat géén bewezen functionele gelijkwaardigheid
is, dat ontbrekende kandidaten geen ontbrekend supermarktassortiment bewijzen
en dat alleen rechtstreeks bevestigde relaties als gekoppeld tellen.
Een product mag tegelijk gekoppelde winkels en nog te beoordelen voorstellen
hebben. Ontbrekende winkelidentiteit heet **Winkel onbekend** en wordt niet
als werkelijk aanwezige winkel gepresenteerd.

De tellers gebruiken een neutrale, compacte opmaak met dezelfde bestaande
design tokens; de eigen scherm-CSS beperkt zich tot grid/spacing en de
responsieve stapeling op maximaal 720px. Tabelkolommen, uitlijning,
paginering en actieknoppen volgen de cumulatieve Inhuis-styleguide.


### Synoniemenanalyse: directe artikelwerklijst — PO, 29 oktober 2026

De startweergave toont **één standaard DataTable met individuele artikelen**,
geen technische GPC-matrix boven de werklijst. Boven die tabel staan vier
compacte aanklikbare tellers voor artikelen met **0, 1, 2 of 3+** rechtstreeks
bevestigde synoniemen. De actieve teller gebruikt dezelfde primaire Inhuis-token
en een subtiele groene achtergrond. Nogmaals klikken schakelt het filter uit.
De bestaande gedeelde DataTable levert zoeken, sorteren en pagineren.

Een klik op een artikel toont **onder de tabel** een tweede standaard DataTable
met maximaal vijf kandidaatartikelen, hun foto, winkel en kenmerken. De
lege selectiekolom gebruikt een radioknop voor precies één kandidaat.
Dubbelklik op een kandidaat bevestigt direct; een enkele selectie gevolgd door
**Merk kandidaat aan als synoniem** doet hetzelfde. Totdat die bevestiging
gebeurt, verandert de Catalogus niet. Succes ververst de tellers, het artikel
en de beide directe gekoppelde Catalogusartikelen; errors blijven zichtbaar.
De actie is uitsluitend beschikbaar voor Superuser en Frontteam, ook op mobiel.


### Synoniemenanalyse: compacte tabel en dubbelklik — PO, 29 oktober 2026

De artikelnaam in de hoofdtabel is **gewone tekst**, nooit een knop of een
gekleurde actietegel. De volledige tabelrij opent het kandidaatpaneel
**uitsluitend na dubbelklik**, niet na één klik; toetsenbordbediening blijft
mogelijk met Enter op een gefocuste rij. Dit gebruikt de bestaande gedeelde
DataTable en verandert geen overige tabellen. Op de hoofdpagina ontbreken de
redundante zwarte toelichtingsalinea's en de dubbele paginatitel; tellers,
filters en hoofdtabel staan direct onder elkaar. Foutmeldingen en laadstatus
blijven beschikbaar. Het paneel onder de tabel krijgt uitsluitend een korte
titel met artikelnaam, de kandidaat-DataTable en de benodigde selectie-/koppel-
acties; verklarende zwarte alinea's vervallen. De bevestigingsknop blijft
**onder** de kandidaat-tabel aanwezig.


### Synoniemenanalyse: filters en tabelscroll — PO, 29 oktober 2026

Verwijder alle extra filtervelden boven de Synoniemenanalyse-tabel; het
centrale DataTable-filter onder de kolomkoppen heeft exact dezelfde functie.
De vier synoniem-tellers blijven beschikbaar. De standaard paginering en
kolom-resize blijven behouden. De schermspecifieke tabel-wrapper toont zijn
volledige pagina van tien artikelen, zodat de horizontale scrollbar **onder**
de laatste tabelrij wordt geplaatst en nooit door de tekst loopt. Dezelfde
regel geldt voor de onderste kandidaattabel met maximaal vijf rijen.
Verwijder de aparte knop **Sluiten** bij de kandidaatsectie, maar behoud de
bevoegde koppelactie onder de kandidaattabel en foutmeldingen bij problemen.


## Catalogusdetail — universele naam wijzigen (30 oktober 2026)

- Op zowel desktop als mobiel staat naast de **universele artikelnaam** in het Catalogusdetail de actie **Naam wijzigen** voor gebruikers met de bestaande platformpermissie `platform.catalog.update`. Een gewone huishoudbeheerder kan wel een ontbrekende GTIN bijdragen, maar mag zonder catalogusbevoegdheid geen bestaande universele naam overschrijven.
- De actie toont een compact invoerveld op dezelfde plek met **Opslaan** en **Annuleren**; het standaard Catalogusdetail blijft leesbaar. Invoer en knoppen volgen de bestaande Inhuis-kleurtokens, typografie en responsieve regel.
- Een wijziging verandert alleen de gedeelde artikelnaam en de daarbij horende productvingerafdruk. De artikel-ID, barcode, voorraad, huishoudkoppelingen en kassabonregels blijven bestaan.
- Bij een ondertussen gewijzigde naam of conflict met een ander artikel meldt Inhuis de fout en wordt niet stilzwijgend samengevoegd.

## Catalogus en Externe databases 2 — terugkeer naar tabelcontext en barcode-invoer (31 oktober 2026)

De hoofdtabellen behouden tijdens navigatie naar een artikeldetail de actuele
pagina, filters, sortering en geselecteerde status. De terugroute of browser-terug
herstelt deze context op desktop en mobiel. De gedeelde DataTable ondersteunt
daarvoor een optionele gecontroleerde paginapositie; bestaande ongecontroleerde
tabellen behouden hun bestaande gedrag.

Bij Externe databases 2 staat in het artikelpaneel een compacte actie
**Barcode handmatig opslaan** naast de bestaande OFF-zoekroute. Het invoerveld,
de actieknop en het expliciete bevestigingsvenster hergebruiken de Inhuis
standaardknoppen, invoervelden en modals. In het ED2-overzicht staat een aparte
kolom **Ingevoerde barcode**; dit is niet de canonieke **Art.code** en
beïnvloedt de gekleurde GS1-statussen niet zonder officiële koppeling.

### Externe databases 2 — barcode direct in hoofdtable tonen (31 oktober 2026)

De kolom **Art./Barcode** combineert de bestaande artikelcode met een apart
bewaarde, nog niet bevestigde handmatige barcode: uitsluitend de zichtbare
waarde is gecombineerd, de backendidentiteit en GS1-status blijven strikt
gescheiden. Bij een handmatige barcode maakt de cel via een standaard tooltip
zichtbaar dat deze nog niet aan de Catalogus is gekoppeld. De extra kolom
**Ingevoerde barcode** vervalt om horizontale schermruimte te besparen.


### Bevestigingsknoppen: actienaam tijdens verwerking (31 oktober 2026)

Een interactieve bevestigingsdialoog via de gedeelde component Melding
(`AppFeedbackProvider`) behoudt bij het uitvoeren van de primaire actie
de functionele knopnaam. De wachtstand voegt uitsluitend drie puntjes toe:
**Verwijderen** wordt **Verwijderen...**, **Koppelen** wordt
**Koppelen...** en **Opslaan** wordt **Opslaan...**. Een verwijderactie
mag nooit stilzwijgend de knoptekst **Opslaan...** tonen. Tijdens de
verwerking blijft de primaire knop niet nogmaals aanklikbaar. De
bestaande fout-, succes-, waarschuwing- en bevestigingspresentatie
blijft verder ongewijzigd.


### Externe databases 2 — barcodecontrole via standaard Melding (31 oktober 2026)

Wanneer **Barcode opslaan** bij een handmatig ingevoerde barcode faalt
(bijvoorbeeld doordat OFF een andere, niet-compatibele productidentiteit
oplevert), toont het scherm de fout uitsluitend als passieve foutoverlay
via de centrale `AppFeedbackProvider/useAppFeedback`, met een begrijpelijke
tekst en zonder een blijvende foutalinea onder het invoerveld. De ingevoerde
barcode blijft staan zodat de gebruiker deze kan controleren of wijzigen.
Een afwijzing maakt geen Cataloguskoppeling of voorraadmutatie en mag niet
als succesvolle opslag worden gepresenteerd. De bestaande expliciete
bevestigingsdialoog voor de schrijfhandeling blijft afzonderlijk bestaan.

## Vervallen oude Externe databases-actie (1 november 2026)

De oude actiebutton en het oude scherm **Externe databases** zijn verwijderd.
**Externe databases 2** is de enige actieve productherkenningsactie. Zowel
de startnavigatie als de directe routerregistratie bevatten geen oude
schermroute meer; ook opgeslagen oude actievolgordes mogen deze niet
terugbrengen.

Dit is een sanering en **geen** nieuwe visuele stijl: Externe databases 2,
de gedeelde tabellen, Melding, OFF-kandidaten, GS1-classificatie en de
Catalogus blijven bestaande componenten en patronen gebruiken. Herkennings-,
barcode- en productgegevens blijven behouden; uitsluitend de exclusieve oude
interface en oude API-wrappers verdwijnen. Het actuele frontteam- en
platformrechtencontract van ED2 blijft gelden.

### Externe databases 2 — Barcode scannen bij OFF-kandidaten (1 november 2026)

Naast **Zelf zoeken in OFF** staat bij het geselecteerde bonartikel de secundaire
knop **Barcode scannen** (desktop en mobiel). Deze hergebruikt de bestaande
camera-/EAN-decoder van Incidentele aankoop en Catalogus, inclusief
**Camera wisselen** en de fallback **Barcode uit foto** als de camera niet
werkt. Een scan vult uitsluitend het bestaande handmatige barcodeveld in en
opent de bestaande expliciete bevestiging met bonartikel en barcode.

Na bevestiging doet alleen de server de exacte OFF-zoekactie, identiteitscontrole
en eventuele gecontroleerde Catalogusverrijking, inclusief beschikbare
afbeelding. Zonder OFF-resultaat of bij een tijdelijke storing wordt alleen
barcodebewijs voor het bonartikel opgeslagen, niet een verzonnen Catalogus-,
GS1- of voorraadkoppeling. Bij een ongeldige of conflicterende barcode volgt
de centrale Melding. De scan zelf wijzigt geen records; voor reeds gekoppelde
bonartikelen is de scanactie niet beschikbaar.

### Externe databases 2 — camerafout en foto-alternatief (1 november 2026)

Bij **Barcode scannen** blijft het cameravenster bij een fout zichtbaar, met
de werkelijke, begrijpelijke foutmelding en de actie **Camera opnieuw proberen**.
De losse knop **Barcode uit foto** onder de hoofdbediening verdwijnt: deze
herkenning van een bestaande barcodefoto blijft uitsluitend als toegelichte
reserveoptie in het cameravenster beschikbaar wanneer de camera niet werkt.
Er wordt niet ongemerkt een bestandsdialoog geopend. **Camera sluiten** sluit
het venster expliciet. De scan en fotoherkenning wijzigen geen artikel of
voorraad zonder de bestaande aparte bevestiging voor opslag.

### Externe databases 2 — scannerbeeld en standaard Melding (1 november 2026)

De ED2-camerascanner toont geen statusbanners of technische decodeertellers
binnen het cameravenster. De scanpreview, camerabediening en korte vaste uitleg
blijven zichtbaar. Camerafouten en waarschuwingen wanneer geen barcode werd
gelezen verschijnen als de **centrale Melding-overlay**, met OK, zonder
onderliggende statusregel in het scherm. Andere scanners houden hun bestaande
statuspresentatie totdat die afzonderlijk functioneel is beoordeeld.

De gedeelde cameradecoder levert een herkende barcode uit de bewerkte
beeldframes aan de bestaande resultaatcallback door. De eerste decodeerbeurt
start na initialisatie van de controles; barcodeherkenning zelf schrijft niets.
Een regressie met een geldige EAN-13 controleert deze resultaatdoorvoer.
\n### Externe databases 2 — camerabarcode via juiste grijswaarden (2 november 2026)\n\nDe gedeelde ZXing-frameverwerking gebruikte onterecht de ruwe RGBA-bytes\n(4 bytes per pixel) als zwartwitbeeld (1 byte per pixel). Daardoor werden\nrijen en scanlijnen verkeerd gelezen en kon een zichtbare EAN-13 onherkend\nblijven. De invoer wordt nu expliciet omgezet naar een compact grijswaardenbeeld\nmet correcte transparantiewaarden. Een uitvoerbare contracttest toetst\nde pixelwaarden, beelddimensies en daadwerkelijke resultaatcallback.\n\nIn Externe databases 2 is een nog niet herkende barcode tijdens een actieve\ncamerasessie geen foutmelding: de cameravoorvertoning blijft ononderbroken\nscannen totdat de gebruiker sluit of een barcode wordt gelezen. Daardoor\nblokkeert geen automatische waarschuwing na zeven seconden de scanpreview.\nEchte camerafouten blijven via de standaard Melding-overlay zichtbaar.\nVoor andere schermen blijft de bestaande zeven-secondenregeling ongewijzigd.\n
### Externe databases 2 — alleen drie statustellers (2 november 2026)

De tellerbalk bevat uitsluitend de statusknoppen **Niet gekoppeld**,
**Classificatie ontbreekt** en **Gekoppeld**. De extra knop **Wis filters**
wordt niet getoond, ook niet bij een actief tabel- of statusfilter.
Kolomfilters blijven in de tabel bewerkbaar en iedere statusknop blijft
afzonderlijk in- en uitschakelbaar. Er verschijnt geen vierde donkergroene knop.


## Artikel-synoniemen — twee afzonderlijke tabellen (4 november 2026)

Voor de actie **Artikel-synoniemen** geldt vanaf dit PO-besluit:

- Gebruik twee bestaande **DataTable**-componenten naast elkaar bij desktop:
  links de te kiezen centrale Catalogusartikelen, rechts de relaties en andere
  centrale artikelen. Bij schermen tot 900 px staan de tabellen onder elkaar.
- Eén regel representeert **exact één Catalogusartikel** met een afzonderlijke
  canonieke product-ID. Een reeds gekozen artikel komt nooit rechts terug.
  Het veld **Art./Barcode** maakt identieke namen onderscheidbaar.
- Rechts staan bestaande relaties eerst (**Al gekoppeld**, lichtgroen,
  niet opnieuw selecteerbaar), daarna **Voorstel** (subtiele accentkleur) en
  **Overig** (neutraal). Niet-koppelbare identiteitsconflicten krijgen de
  tekst **Niet koppelbaar** en kunnen niet worden geselecteerd.
- Gekozen regels krijgen een zichtbare selectiemarkering volgens het bestaande
  tabelselectiepatroon. Een klik op de rechterrij selecteert alleen; pas de
  bestaande, niet-vette bulkknop **Koppelen** slaat de relatie op.
- Zoek-/filtervelden, numerieke uitlijning, horizontale scrollbar, sortering
  en paginering volgen in beide panelen de gedeelde DataTable; er komt geen
  schermspecifieke kopie van Tabel of een alternatieve tabelcomponent.
- De winkel is uitsluitend presentatie en heeft geen invloed op het
  bepalen of bevestigen van synoniemen. Gebruik de bestaande
  `AppFeedback`-overlay voor succes/fouten en behoud de normale rechten.

De paneel-grid en lichte statusaccenten zijn lokaal vastgelegd in
`frontend/src/features/articleSynonyms/synonymAnalysis.css`; bestaande
centrale ontwerpvariabelen en het primaire Inhuis-kleurgebruik blijven
leidend. Deze paragraaf is een aanvullende functionele UI-regel en
wijzigt geen andere schermen.


### Artikel-synoniemen — compacte tabeluitlijning (4 november 2026)

De twee standaard-DataTables beginnen op dezelfde verticale positie op
desktop; hun vaste kolommen zijn **selectievakje, foto, artikelnaam,
barcode**. Er wordt geen winkelkolom of selectieteller in deze
werkomgeving getoond. Links toont een checkbox de ene gekozen Catalogus-ID;
rechts kunnen meerdere zelfstandige artikelrijen met checkboxen worden
geselecteerd, zonder dat een rijarcering de selectie vertegenwoordigt.

In de rechtertabel worden afzonderlijke **direct bevestigde** relaties
lichtgroen gearceerd, automatisch berekende nog niet bevestigde
voorstellen oranje en overige artikelen niet gearceerd. Gebruik lokale
subtiele tabelcelachtergronden en de gedeelde Inhuis-kleurvariabelen voor
selectiemarkering. Onderaan rechts staan twee standaardknoppen
**Koppelen** en **Ontkoppelen** naast elkaar; alleen de passende knop
is actief voor een geselecteerde bestaande of nieuwe relatie.
Op mobiele breedte staan de twee tabellen onder elkaar.
De tabellen behouden standaardfiltering, sorteren en paginering.


### Artikel-synoniemen — uitlijning paginering en synoniemteller (4 november 2026)

De standaardpaginering van beide onafhankelijke DataTables staat op desktop
**op exact dezelfde verticale hoogte**, ook wanneer links/rechts een ander
aantal zichtbare artikelen staat. De pagineringscomponent zelf wordt niet
gedupliceerd of vervangen: de twee tabelshells krijgen gelijke hoogte en
beide panelen reserveren dezelfde actieregel onder de paginering.
De knoppen **Koppelen** en **Ontkoppelen** staan uitsluitend **onder**
de rechterpaginering, samen rechts uitgelijnd. Op mobiel mogen de twee
tabellen onder elkaar staan en is onderlinge pagineringsuitlijning niet nodig.

De linkertabel heeft aanvullend de kolom **Synoniemen** met het aantal
**rechtstreeks bevestigde** synoniemen per Catalogusartikel, numeriek
rechts uitgelijnd, sorteerbaar. De rechtertabel behoudt de vier kolommen
checkbox, foto, artikelnaam, barcode. Tellers zijn data uit de bestaande
bevoegde analyseprojectie; geen nieuwe databaseberekeningen of writes.


### Artikel-synoniemen — compacte linker teller en expliciete selectie (4 november 2026)

De linker DataTable moet op gangbare desktopbreedte alle vijf
kolommen tegelijk tonen: selectievakje, foto, artikelnaam, compacte
barcode en **Syn.**. De Syn.-teller is rechts uitgelijnd en houdt de
bestaande directe synoniemtelling. Verklein voor deze specifieke
tabel de standaardkolombreedtes zonder wijzigingen aan het gedeelde
DataTable-contract.

Rechts zijn alle checkboxen toegankelijk, óók als een artikel niet
veilig koppelbaar blijkt. De selectie is alleen een gebruikerskeuze:
de actie **Koppelen** meldt een bestaand identiteits-/GS1 GPC-conflict
en verricht dan geen opslag. Beveiligingen van de backend blijven
volledig gelden. De aanvullende linktekst naar **Externe databases 2**
onder de pagina wordt verwijderd om schermruimte te sparen.


### Artikel-synoniemen — verklarende overlay bij koppelconflict (4 november 2026)

Niet-koppelbare geselecteerde rechterregels veroorzaken **geen**
in-screen-fouttekst. Gebruik de bestaande centrale
`AppFeedbackProvider`-overlay met de betrokken artikelnamen,
een begrijpelijke foutoorzaak op basis van de bestaande centrale
GTIN, artikelcode of officiële GPC Brick en een passende
herstelactie. Een toegankelijke actie navigeert alleen naar een al
bestaande Catalogusdetail- of GS1 GPC-classificatiefunctie;
**Sluiten** annuleert. Foute productidentiteit of een werkelijk
strijdige officiële GPC Brick wordt niet zonder correctie omzeild.
Geen aangepaste of tweede meldingscomponent.


## Artikel-synoniemen — expliciete classificatiekeuze in centrale Melding (4 november 2026)

Wanneer twee te koppelen centrale Catalogusartikelen verschillende reeds bevestigde
GS1 GPC- of CBS ECOICOPv2-indelingen hebben, toont de standaard
`AppFeedbackProvider`-overlay hun gegevens **naast elkaar** met de officiële
code, omschrijving, bronartikel en CBS-referentieversie. Per verschillend
classificatiesysteem gebruikt de overlay een verplichte native selectie
(`inputFields.type='select'`) met precies de twee door de backend opgehaalde
bestaande indelingen. Er is **geen vooraf geselecteerde keuze**. Aanvullend
`comparisonRows` toont de huidige waarden zonder een nieuwe modalcomponent.

**Annuleren** sluit zonder koppeling of mutatie. **Keuze bevestigen en koppelen**
mag pas slagen wanneer alle afwijkende systemen expliciet zijn gekozen.
Inhuis valideert server-side opnieuw de actuele pair-identiteit,
classificatiegegevens, gekozen bron en autorisatie, en slaat relatie en
eventuele geautoriseerde classificatiewijzigingen in één transactie op.
De centrale overlay blijft ook voor mobiel bruikbaar. De gewone succes-,
waarschuwing- en foutpresentatie blijft via dezelfde component verlopen.


## Artikelbeheer werkgebieden — 4 november 2026

Voor superuser/frontteam wordt de gebruikerszichtbare ingang **Artikelbeheer** met vier werkgebieden (Identificeren, Classificeren, Synoniemen, Synchroniseren) opgebouwd via bestaande `AppShell`, `ScreenCard`, `Button` en `DataTable`. Er zijn geen eigen scorecard- of tabcontrols: de vier compacte standaardknoppen markeren het geselecteerde werkgebied, en elk paneel behoudt dezelfde responsiviteit voor mobiel en desktop. Het oorspronkelijke bonartikeloverzicht is uitsluitend binnen **Identificeren** zichtbaar en behoudt zijn bestaande statusknoppen; die zijn expliciet bonregistratietellingen, geen unieke centrale Catalogustaken. Verschillende populaties worden niet in één monitor opgeteld. Wanneer synchronisatiebewijs ontbreekt, geeft het scherm dit tekstueel aan en toont geen fictieve nul. Toegang volgt de bestaande beveiligde routes en autorisaties.

### Artikelbeheer: werkgebieden laden op verzoek — 4 november 2026

Het Artikelbeheer-hoofdscherm toont bij openen **geen automatische artikellijst of statuscijfers**. De standaardknoppen Identificeren, Classificeren en Synoniemen zijn de enige zichtbare werkroutes. De inhoud van een werkgebied wordt pas geladen na aanklikken. Onder Identificeren verschijnt de oorspronkelijke standaard-DataTable met bestaande aantallen; onder Classificeren verschijnt één geselecteerd centraal Catalogusartikel met GS1 GPC en CBS ECOICOPv2 via bestaande componenten; onder Synoniemen verschijnen direct de bestaande twee standaardtabellen. Synchroniseren is geen aparte navigatieknop: automatische verwerking blijft op de achtergrond en uitzonderingen krijgen waar nodig de bestaande bevestigingsoverlay. Geen tweede knoppenrij voor GS1/CBS; GS1-autorisatie blijft behouden.

### Artikelbeheer: één centrale artikelselectie voor GS1 en CBS — 4 november 2026

Bij de knop **Classificeren** verschijnt direct de bestaande centrale Catalogusartikelpopulatie als één standaard-DataTable, met paginering en kolomfilters. Er is geen verborgen zoekveld als enige ingang. Na selecteren van één canoniek Catalogusartikel blijven artikelnaam en barcode zichtbaar en worden voor datzelfde artikel rechtstreeks de bestaande GS1 GPC- en CBS ECOICOPv2-classificatiecomponenten getoond. De classificaties hebben afzonderlijke autorisatie, bewijs en expliciete bevestiging. De samengevoegde werkplek introduceert geen tweede schrijfroute. Er is geen gebruikerszichtbare synchronisatieknop.

### Artikelbeheer: zij-aan-zij classificatiedetail — 4 november 2026

Bij een geselecteerd centraal Catalogusartikel toont de classificatiewerkplek de artikelidentiteit **eenmaal** boven het detail, met twee gelijkwaardige, even brede panelen: links **GS1 GPC**, rechts **CBS ECOICOPv2**. Beide tonen bovenaan de huidige officiële classificatie en daarna de bestaande zoeken/selecteren/bevestigen-route. De categorieën blijven onafhankelijke autoriteiten; er wordt niet stilzwijgend in beide systemen geschreven. Onder de uniforme responsive grens van 720px worden de panelen verticaal getoond, GS1 gevolgd door CBS. Geen dubbele artikellijst of dubbele productkop binnen de panelen. De beveiligde schrijfbevoegdheden en de standaard Inhuis-feedbackcomponenten blijven gelden.

### Artikelbeheer: selectie en officiële classificatiezoekers — 4 november 2026

De gekozen rij in de centrale standaard-DataTable wordt lichtgroen gearceerd en blijft gemarkeerd zolang dit artikel geselecteerd is. Alleen voor de geselecteerde canonieke Catalogusartikelidentiteit verschijnen GS1 links en CBS rechts. In beide panelen opent de bestaande categoriezoekactie een compacte, responsieve overlay met één zoekveld en aanklikbare, volledig benoemde resultaten, **zonder rijgebonden koppelknoppen**. Een definitieve GS1 Brick of laagste CBS ECOICOPv2-categorie wordt na expliciete gebruikersselectie via het bestaande beveiligde opslagendpoint vastgelegd; niet-definitieve CBS-rijen navigeren uitsluitend naar subcategorieën. Het CBS-paneel vraagt voor het gekozen artikel automatisch kandidaten op. De losse CBS/GS1-schermen behouden hun bestaande bedieningscontracten. Er is geen impliciete classificatie op basis van een naamscore.

### Artikelsynoniemen: datumfilter en gelijkblijvende tabeluitlijning — 8 november 2026

Boven de **linker** standaardtabel van Artikelsynoniemen staat `Toegevoegd vanaf`, een gewoon toegankelijk datumveld. Standaard is het leeg en zijn alle Catalogusartikelen zichtbaar. Na datumselectie worden artikelen met een bekende Catalogusaanmaakdatum vanaf die datum getoond; historische artikelen zonder betrouwbare aanmaakdatum blijven zichtbaar, zodat ze niet onterecht buiten de review vallen. Een oudere datum brengt oude artikelen terug voor een nieuwe beoordeling; er wordt niets automatisch ontkoppeld of goedgekeurd. De koppen van beide naast elkaar geplaatste tabellen behouden op desktop dezelfde hoogte en hun tabelheaders blijven uitgelijnd. De rechterkandidatentabel wordt niet door dit datumfilter beïnvloed; op mobiel blijven de twee tabellen onder elkaar staan.


### Standaardtabel: lege kolomwaarden filteren — 8 november 2026

De centrale `DataTable` accepteert in bestaande tekstkolomfilters exact de opdrachten `=leeg` en `=nietleeg` (hoofdletterongevoelig). `=leeg` toont uitsluitend rijen waarvan de kolomwaarde ontbreekt, `null` is, een lege/alleen-spaties-tekst is of een lege lijst is; `=nietleeg` toont de overige rijen, inclusief `0` en `false`. De opdracht werkt op de reeds vastgelegde kolomfilterwaarde (`getFilterValue`, `getValue` of normale celwaarde) en overschrijft alleen voor deze twee exacte opdrachten een eventueel vrij-tekst-filterpredicaat. Een leeg filterveld houdt alle rijen; gewone tekstfiltering, sorting, paginering, selectie en lay-out blijven behouden. Er komt geen aparte filterknop of extra rij bij.

### Artikelsynoniemen: compacte kwaliteitsadviezen bij kandidaten — 10 november 2026

De bestaande twee standaard-DataTables behouden hun kolommen, tabelkoppen,
rijselectie, kleuren, paginering en responsieve plaatsing. In de rechtertabel
staat uitsluitend onder de bestaande artikelnaam een kleine, ingetogen
beoordelingsregel: **Sterke kandidaat**, **Beoordelen** of **Controleren**,
met een concrete producteigenschapsreden. Lange tekst wordt op één regel
afgekapt; de volledige verklaring blijft via het bestaande rij-`title`
beschikbaar. Dit is informatieve schermtekst en geen aparte in-screen
succes-, fout- of bevestigingsmelding. De gedeelde `DataTable` wordt niet
gewijzigd. Een extra standaard-`Button` onder de rechtertabel kan sterke,
niet-gekoppelde kandidaten voorselecteren. De bestaande knoppen
**Koppelen**/**Ontkoppelen**, beveiligde overlays en expliciete
bevestigingsmomenten blijven ongewijzigd. De actiebalk mag op smalle schermen
afbreken zonder een rij of de horizontale scrollbar te overlappen.


## Artikel-synoniemen — voorstel tegenover overige artikelen (13 november 2026)

De rechtertabel behoudt de drie bestaande contractuele volgordegroepen:
**Al gekoppeld**, **Voorstel** en **Overig**. Het delen van een woord in
de productnaam is onvoldoende om een door de expliciet geteste productfamilie
uitgesloten combinatie toch als automatisch voorstel te tonen.
Verse courgette en babyvoeding, diepvriesproducten of maaltijdmixen zijn
daarom geen automatisch synoniemvoorstel. Overige Catalogusartikelen blijven
handmatig doorzoekbaar, zoals eerder vastgesteld; hun aanwezigheid in de
tabel betekent niet dat Inhuis ze als equivalent aanbeveelt.

Boven de rechtertabel staat een compacte, niet-interactieve toelichting met
het aantal **voorstellen** en **overige artikelen**. De toelichting staat
binnen de bestaande twee-tabellayout, verandert geen selectie of autorisatie,
en gebruikt de bestaande centrale body-typografie
`--font-size-ui-body` (14px) en secundaire tekstkleur.
Er komt geen nieuwe kleur, nieuw interactiepatroon of derde tekstmaat.


## Identificeren — aparte barcode- en Catalogusstatus

De centrale DataTable voor Identificeren toont een extra standaardkolom
**Identificatie**. De gegevensbron onderscheidt de status van een bewaarde
barcode van een bevestigde Catalogusverwijzing, onafhankelijk van de
bestaande GS1-/Kassa-status. De bestaande knop
**Bewaarde barcodes koppelen** blijft centraal vormgegeven en geeft
bij oude herstelbare records aan dat maximaal vijftig opgeslagen barcodes
in een expliciet bevestigde handeling kunnen worden hersteld.
Onbekende of conflicterende barcodegegevens krijgen
**Identificatie controleren**. Er zijn geen nieuwe stijlelementen,
kleuren, gewijzigde tabelcomponenten of feedbackpatronen.


## Artikelbeheer — expliciete barcodevrije courgettefamilie (13 november 2026)
Dubbelklikken op een ongeïdentificeerd, barcodevrij bonartikel uit de geteste
verse courgettefamilie toont een voorstel binnen het bestaande detailpaneel.
De gebruiker kiest bewust het Catalogusproduct en bevestigt met de bestaande
centrale Inhuis-feedbackdialoog. Een aparte gele of biologische variant
wordt zichtbaar als **Variant als synoniem bevestigen**; de barcode wordt
nooit uit een bonartikelnummer geconstrueerd. Identificeren toont de
identificatiestatus en de onafhankelijke GS1-status afzonderlijk; er wordt
geen nieuwe standaardtabel, kleurenset of meldingscomponent ingevoerd.


## Artikelbeheer — productfamilie in één keer beoordelen (13 november 2026)
Op het bestaande Identificeren-scherm krijgt een bevoegde gebruiker één extra
**Courgettes gezamenlijk herkennen**-actie. Deze opent binnen dezelfde
werkruimte een compact, alleen-lezen overzicht van de server-beoordeelde,
nog niet geïdentificeerde artikelen. De bestaande Catalogusidentiteit wordt
expliciet gekozen, met per regel een gewone checkbox en begrijpelijke
omschrijving: **hetzelfde verse product** of **afzonderlijke synoniemvariant**.
Bestaande conflicten blijven afzonderlijk zichtbaar en kunnen niet ongemerkt
worden mee-geselecteerd. De selectie wordt met één standaard Inhuis-overlay
voorgelegd en in één transactie bevestigd. Alle meldingen gebruiken de
bestaande centrale feedbackvoorziening; er komen geen eigen modals,
onzichtbare achtergrondupdates, een tweede navigatie of nieuwe tabellen
met afwijkende pagination. Op mobiele schermen blijft de overzichtslijst
lineair leesbaar; de bestaande standaardtabel blijft ongewijzigd.


### Artikelbeheer Identificeren — beoordelingsreden bij meerdere uitvoeringen (14 november 2026)

De standaardkolom **Identificatie** behoudt de primaire status
**Nog identificeren**. Alleen wanneer de server meerdere afzonderlijke
**bevestigde Catalogusproducten** met dezelfde winkelneutrale bonnaam
vindt, verschijnt onder die status een ingetogen bruine
**Niet automatisch gematcht**-regel met de concrete reden. Waar
beschikbaar staan de productnamen en barcodes in de regel en
standaardtooltip. Het is een blijvende artikelbeoordelingsstatus en
geen aparte succes-/foutmelding; geen nieuwe tabel, statusfilter,
knoppen of modal. Verschillende barcodes binnen éénzelfde bevestigde
Catalogus-ID veroorzaken deze waarschuwing niet.


**Artikelbeheer > Matchen (14 november 2026).** Het exclusief voor
platform-Superusers beschikbare Matchen-werkgebied volgt de twee zelfstandige,
gelijke standaard DataTables van Synoniemen. Links kies je één nog te matchen
bonartikel en rechts één eerder bevestigd bonartikel; beide tabellen delen
dezelfde kolommen, filters, paginering en selectorbediening. De actie onder
de rechter tabel bevestigt alleen een gekozen paar. Automatische bonnaamregels
en familiematching staan in een afzonderlijk uitklapbaar gedeelte. Andere
Artikelbeheer-werkgebieden tonen geen centrale matchacties.


**Matchen bij toegang — 14 november 2026:** De Superuser-functie
Artikelbeheer → Matchen voert bij het openen eerst de geautoriseerde
automatische matching uit en toont daarvoor de **centrale, niet-tijdelijke
Melding-voortgangsoverlay**. Bij een nog onbekend aantal batches wordt een
indeterminate/native voortgangsindicator gebruikt; een fictief percentage
is verboden. Tijdens deze controle zijn de twee handmatige tabellen niet
beschikbaar. Alleen na geslaagde volledige controle verschijnt links de
werkvoorraad met **handmatig te matchen** artikelen (meerdere bewezen
Catalogusuitvoeringen); andere niet-geïdentificeerde artikelen horen uitsluitend
bij Identificeren. Een fout geeft de bestaande centrale blokkerende Melding
met OK en een afzonderlijke optie om de automatische controle opnieuw te doen.
Dit is geen autorisatie-uitzondering voor andere onderdelen van Artikelbeheer.

## Artikelbeheer: grafisch Overzicht van Catalogusrelaties — 14 november 2026

Op expliciet PO-verzoek bevat Artikelbeheer naast **Identificeren**, **Matchen**,
**Classificeren** en **Synoniemen** een vijfde knop **Overzicht**. De gebruiker
kiest bovenaan een Catalogusartikel via een zoekveld met maximaal vijf
artikelvoorstellen. Het gekozen artikel staat als centrale Cataloguskaart
in een visuele relatiekaart, met waar beschikbaar de echte Catalogusfoto.

- **Groene, doorgetrokken verbindingen** met label **Match** betekenen dat
  een bonartikel een bevestigde Catalogusidentiteit deelt met de kaart.
- **Blauwgroene, gestreepte verbindingen** met label **Synoniem** verbinden
  uitsluitend twee apart bevestigde Catalogusproducten. Hun eigen
  bonartikelmatches staan direct bij die synoniemkaart.
- Een zijpaneel bevat de voor de selectie geldende aantallen, legenda en
  uitsluitend onbevestigde **Nog te beoordelen**-bonnamen. Een overeenkomst
  op naam geeft nooit een groene match of een synoniemlijn.
- De filterknoppen **Alles**, **Matches**, **Synoniemen** en **Nog te beoordelen**
  wijzigen alleen de weergave; bij veel kaarten is **Alle relaties tonen**
  beschikbaar. Alle bediening is alleen-lezen.
- Op mobiele viewport worden de knooppunten onder elkaar weergegeven binnen
  de bestaande centrale app-chrome; er komt geen tweede tabel, horizontale
  schermscroll of schermspecifieke header.

Gebruik bestaande centrale `AppShell`, `ScreenCard`, `Button` en de
`CatalogProductImage`-component. Knoplabels behouden normaal lettergewicht.
Het kleurgebruik sluit aan bij de primaire Inhuis-token (standaard
`#005F6A`); er ontstaat geen afzonderlijke appbrede styleguidevariant.

### Standaardtabel: paginering onder horizontale scrollbar — 10 november 2026

De pagineringsknoppen moeten onder de complete tabelrand en eventuele
horizontale scrollbar staan, zonder de onderste tabelrij te overlappen.
De gedeelde `DataTable` houdt daarom minstens 20 px afstand tussen
de scrollbare tabel en zijn actie-/pagineringsbalk. Schermen die het
standaard `Table`-component met een losse `Pagination` gebruiken
(onder andere Catalogus, Voorraad en Bijna op) krijgen minimaal
24 px ruimte onder hun tabelviewport. Dit is alleen een visuele
afstandscorrectie; het aantal rijen, sortering, filters, scrollbar,
selectie en keyboardbediening blijven gelijk.


## Artikelbeheer: aparte procesingang Werkvoorraad — 15 november 2026

De vier uitvoerende werkgebieden **Identificeren, Matchen, Classificeren en Synoniemen** vormen de bovenste knoppenrij. Daaronder staan de afzonderlijke standaardknoppen **Werkvoorraad** (procesbegeleiding) en direct rechts daarnaast **Overzicht** (alleen-lezen grafische Catalogusrelaties). De twee knoppen blijven ook op mobiele schermen samen in één responsieve rij zolang de beschikbare breedte dit toelaat. Werkvoorraad is geen editor en voert bij openen geen matching-POST uit; Overzicht behoudt de bestaande leesfunctionaliteit. Navigatie naar alle werkgebieden en bestaande bevoegdheden blijven ongewijzigd.

De Werkvoorraad wordt pas na expliciete selectie geladen en hergebruikt uitsluitend bestaande, bevoegdheidsbewaakte read-only gegevensbronnen. Binnen de bestaande centrale \`DataTable\` staan taaksoort, artikel, winkel, bonartikelnummer, barcode, concrete reden en een actie naar het juiste bestaande werkgebied. De afzonderlijke taaksoortknoppen tonen alleen volledig verifieerbare tellers; per GS1/CBS-systeem kan hetzelfde Catalogusproduct twee verschillende classificatietaken hebben. Een onbeschikbare projectie geeft een fout zonder fictieve nul of een gedeeltelijke eindteller. De bestaande server-bevoegdheidsgecontroleerde synoniemanalyse levert per Catalogusproduct een afzonderlijke beoordeeltaak wanneer minstens één niet-bevestigd synoniemvoorstel bestaat. Deze teller betreft dus **artikelen met een synoniemvoorstel**, niet het aantal bewezen equivalenties. Bij fout of onvolledigheid worden helemaal geen fictieve aantallen getoond.

Een geselecteerde rij krijgt de bestaande standaardselectiestijl; de actieknop eronder navigeert naar het betreffende werkgebied en brengt waar mogelijk de bron-/Catalogusselectie mee. Alleen de Superuser krijgt uitvoerbare Matchen-taken; Frontteamgebruikers krijgen de overige taken naar bestaande serverbevoegdheden. Het scherm gebruikt \`AppShell\`, \`ScreenCard\`, \`Button\`, \`DataTable\`, gewone responsieve paginering en bestaande primaire kleur-/feedbacktokens. Er is geen aparte kaart-, tabel-, modal- of overlayvariant toegevoegd.


### Artikelbeheer: Superuser-overlay voor conflicterende barcodes — 15 november 2026

Bij een bonartikel met twee verschillende bestaande barcodeclaims opent bij
selectie voor de platform-Superuser de bestaande centrale Inhuis-Melding als
blokkerende overlay, met de Catalogusbarcode en handmatig opgeslagen barcode.
Een standaard keuzelijst biedt **Catalogus behouden**, **Handmatig behouden**
of **Andere echte barcode invoeren**. De bestaande centrale overlay gebruikt
hierbij een contextgebonden keuzelijst-placeholder in plaats van de tekst van
een classificatiedialoog. Na **Gevolgen bekijken** volgt een tweede centrale
overlay voor expliciete definitieve bevestiging; annuleren schrijft niets.

De opslagcontrole is aan één exacte combinatie van winkelketen, genormaliseerde
bonnaam en bonartikelnummer gebonden. Een gedeelde, onduidelijke of tussentijds
gewijzigde koppeling levert een blokkerende melding met reden op. De bestaande
Catalogusproducten, oorspronkelijke kassabonnen, huishoudartikelen en voorraad
worden niet automatisch gewijzigd of verwijderd. Frontteam ziet bij een conflict
uitsluitend uitleg, niet de oude ongeschikte koppelingknop en niet de
Superuser-correctieactie. Bestaande `Button`-, formulier- en Melding-componenten
worden hergebruikt; geen nieuwe kleur, schermafmetingen, componentstijl of
extra in-screen feedbackpatroon.

### Artikelbeheer: gelijkwaardige GTIN-notaties zonder melding — 15 november 2026

Een checksum-geldige GTIN-13 en GTIN-14 met precies één extra voorloopnul
beschrijven dezelfde identiteit. Bij dezelfde bevestigde Catalogusproducteigenaar
toont **Identificeren** automatisch één uniforme barcode (GTIN-13 waar geldig),
zonder dubbele regel, informatieve melding, correctieknop of OFF-kandidatenzoekactie.
Deze stille presentatienormalisatie schrijft geen barcodeclaim, bon, product,
huishoudartikel of voorraadgegeven om. Een ongeldig controlecijfer blijft zichtbaar
als een afzonderlijke claim. Bij verschillende Catalogusproducteigenaren blijft
de expliciete identiteitscontrole vereist; die mag nooit stil worden afgehandeld.

### Artikelbeheer: Werkvoorraad gebruikt dezelfde GTIN-identiteitscontrole — 15 november 2026

De Werkvoorraad `Identificatie controleren` mag een geldige GTIN-13 en een
gelijkwaardige GTIN-14 met één voorloopnul niet als twee barcodeclaims tellen.
Dezelfde checksum-geverifieerde GTIN-vergelijking als in Identificeren is leidend.
Bij dezelfde Catalogusproducteigenaar en de status `catalog_linked` verdwijnt
de onterechte controletaak automatisch, zonder schrijven naar de database.
Werkelijke afwijkende barcodes, verschillende Catalogusproducteigenaren en
servermatig gemarkeerde reviewstatussen blijven controleerbaar. De kolom
`Waarom deze taak?` onderscheidt die concrete oorzaken in begrijpelijke tekst.
Deze wijziging wijzigt geen beveiliging, Catalogusidentiteit, kassabon of voorraad.

### Artikelbeheer: leesbare Werkvoorraad-filters — 15 november 2026

De taaksoortknoppen van de Werkvoorraad blijven ook tijdens het laden leesbaar.
De actieve taaksoort gebruikt de bestaande primaire Inhuis-knop (donkergroene
achtergrond, witte tekst). Inactieve taaksoorten gebruiken binnen de bestaande
ED2-tellerbalk een witte achtergrond, donkergroene tekst en een dunne rand
met de standaard Inhuis-kleurtoken `--color-ui-primary`. Daarmee wordt het
contrast hersteld zonder een nieuwe knopcomponent of kleurtoken. Eventuele
bestaande statusafhankelijke ED2-tellerachtergronden blijven behouden.
De filterknoppen, de tellerdefinities en alle beveiligde read-only gegevensbronnen
blijven functioneel ongewijzigd. De bestaande Playwrighttest controleert de
leesbare kleurcombinatie voor mobiele en desktopweergave.

### Artikelbeheer: Catalogus voor externe classificatie exporteren — 15 november 2026

Artikelbeheer toont voor bevoegde Superusers en Frontteamleden één aparte
standaardactie **Catalogus exporteren**, ongeacht welk werkgebied openstaat.
De bestaande bonartikel-actie **Exporteren** onder Identificeren blijft uitsluitend
een selectie-export en verandert niet. De nieuwe Catalogusactie levert een
download met de volledige niet-verwijderde centrale Catalogus, bestaande officiële
GS1/CBS-classificaties, bevestigde winkel-/bonartikelmatches, expliciet bevestigde
synoniemen en actuele officiële classificatiereferenties. Geen onbevestigde
matches, voorstellen, privékassabonnen, huishouddata of voorraad worden
meegenomen. De actie schrijft niets en geeft voortgang, succes of fouten via
de bestaande centrale Melding-overlay; geen eigen dialoog of in-screenmelding.
Een latere classificatie-import is een **afzonderlijke** PO-opdracht en niet
aanwezig in deze wijziging.

### Artikelbeheer: import/export onder Classificeren — 16 november 2026

De knop **Catalogus exporteren** staat uitsluitend binnen het werkgebied
**Classificeren** (in de navigatie: Classificeren) en niet langer op de lege
Artikelbeheer-startpagina. In dezelfde sectie kan de Superuser of een volgens
bestaande autorisatieregels bevoegde Frontteammedewerker een Excel-/CSV-
classificatievoorstellenbestand selecteren, eerst alleen-lezen laten toetsen en
per artikel expliciet GS1- en CBS-codes goedkeuren. De importwerkvoorraad toont uitsluitend GS1- of CBS-classificaties die
**nieuw** of **anders** zijn dan de actuele Cataloguscode. Voorstellen die
gelijk zijn aan de huidige classificatie verdwijnen, ook wanneer het Excelbestand
nog een controlemarkering heeft. De gebruiker selecteert artikelen met een rijcheckbox, een checkbox zonder
kolomtitel in de eerste tabelkop voor **de huidige pagina**, of de checkbox
**Alle rijen in de tabel** rechtsboven de tabel. Alleen die laatste selecteert
ook de overige pagina's binnen de huidige zoek-/weergave-/kolomfilters;
beide groepsselecties sluiten geblokkeerde rijen uit. Een paginaselectie
wijzigt niet de geselecteerde rijen op andere pagina's. Bij meer dan 100 geselecteerde artikelrijen verschijnt een blijvende
centrale Melding-overlay met **Eerste 100 rijen verwerken** en **Annuleren**.
De gebruiker kan de overlay sluiten via Annuleren of buiten het venster;
er is geen automatische verdwijntijd. De bulkactie blijft beschikbaar.
Per batch worden maximaal 100 complete artikelen met hun bijbehorende GS1-
en CBS-wijzigingen verwerkt, maximaal 200 codes in één transactie.
Andere geselecteerde rijen blijven na succesvolle verwerking geselecteerd.
Er staan geen codekeuzelijsten of vervangingscheckboxes in de tabel. De bulkknop staat rechts
**onder de standaardtabel** en de bestaande centrale Melding-overlay vraagt
expliciet akkoord op de getelde toevoegingen en vervangingen. Maximaal 100 complete artikelrijen (en maximaal 200 classificatiecodes)
per transactionele batch; verschillende onduidelijke alternatieven worden
geblokkeerd. Bestaande classificaties van niet-geselecteerde
artikelen blijven onveranderd.

**Aanvullend PO-besluit: selecteren en exporteren in de onderste
Cataloguswerkvoorraad (16 november 2026).** Deze onderste tabel toont alle
Catalogusartikelen en de actuele GS1-/CBS-status, onafhankelijk van de
importpreview. De tabel volgt hetzelfde selectiesjabloon: een rijcheckbox,
een onbenoemde checkbox in de eerste kolomkop voor alleen de zichtbare pagina,
en **Alle rijen in de tabel** inclusief checkbox rechtsboven voor alle
actueel gefilterde rijen, ook op andere pagina's. Filters en paginawissels
wissen andere bestaande selecties niet. **Selectie wissen** en
**Geselecteerde rijen exporteren** staan onder de standaardtabel.
De CSV bevat alleen de geselecteerde Catalogusvelden en is read-only,
geen nieuwe classificatie of importbestand. Het openen van de twee
classificatiepanelen via een artikelrij werkt onafhankelijk van de checkbox.

## Barcode scannen bij een individueel artikel — 17 november 2026

**Uitgangspunt:** er staat géén algemene barcodescanner in de mobiele of desktop bovenbalk, en er is géén losse scanwerkstroom zonder artikelcontext. De scanner is een gedeelde mobiele actie bij een **geopend individueel artikel** in Artikelbeheer → Identificeren, Catalogusartikeldetails, Voorraadartikeldetails en de individuele bonregel in Uitpakken. Niet op lijst-/overzichtsniveau. De bestaande handmatige barcodevelden blijven op desktop bestaan.

De gedeelde component `ArticleBarcodeScanAction` toont een knop **Barcode scannen** bij de huidige artikelnaam en bestaande barcode. In het mobiele venster **Bonartikel details** van een Kassabon/Uitpakken staat deze knop direct onder **Barcode / GTIN** voor een Frontteamlid, Superuser of bevoegde huishoudbeheerder. Ook wanneer een artikel tijdelijk niet bewerkbaar of reeds verwerkt is, blijft de knop zichtbaar maar uitgeschakeld en wordt de reden vermeld; hij verdwijnt niet stilzwijgend. De cameradialoog vermeldt de **artikelnaam**. Een herkenning leest uitsluitend de barcode; er wordt niet direct geschreven. Daarna wordt één bestaande centrale bevestigings-overlay gebruikt:

- Heeft het artikel **geen barcode**, dan verschijnt `Barcode [nieuwe code] opslaan bij [artikelnaam]?` met **Opslaan** en **Annuleren**.
- Heeft het artikel **een andere barcode**, dan verschijnt `Bestaande barcode [oude code] vervangen door [nieuwe code]?` met **Vervangen** en **Annuleren**.
- Is de gescande code gelijk aan de bestaande, dan volgt uitsluitend de melding **Barcode is al bekend** en wordt niets opgeslagen.

De gebruiker hoeft nooit een doelartikel te kiezen: de geopende artikelidentiteit is de bestemming. Een gewone scan of Annuleren maakt geen aankoop-, huishoud- of voorraadmutatie. Opgeslagen gegevens volgen altijd de bestaande, bevoegde routes voor het specifieke type artikel; mogelijke conflicten, dubbele barcode-eigenaren en verbonden huishoud-/winkelidentiteiten worden fail-closed behandeld. Voor een gedeelde Catalogusvervanging is uitsluitend de bevoegdheid `platform.catalog.update` voldoende; toevoeging van een ontbrekende barcode behoudt het bestaande nauw begrensde rechtenbeleid. Bestaande winkelidentiteitcorrecties worden gecontroleerd met het canonieke preview-fingerprint en de bevoegde correctieroute. Een niet aantoonbaar veilige vervanging wordt geweigerd met een begrijpelijke reden; er worden geen bestaande relaties stilzwijgend overschreven.

**Camerafout/herstel:** Inhuis toont oorzaakspecifieke uitleg en kan na afzonderlijke toestemming tijdelijk een eenvoudige camera-instelling voor die scansessie proberen. De browser/Windows-privacytoestemming wordt nooit door Inhuis aangepast. Foto kiezen blijft een alternatief. Na beëindiging worden mediatracks vrijgegeven. Alle meldingen verlopen via de bestaande overlay en volgen de geldende styleguide. De onderste mobiele actiebalk blijft ongewijzigd.


### Artikelbeheer: Classificeren met volledige serverpaginering — 18 november 2026

De onderste Cataloguswerkvoorraad binnen **Classificeren** toont de standaard
Inhuis-tabel met **acht artikelen per pagina**. De gebruiker kan de eerste pagina
direct gebruiken; de volledige Catalogus wordt niet langer op de achtergrond
gedownload als voorwaarde voor selectie, filteren of bewerken.

De centrale DataTable heeft voor deze servergestuurde tabel de expliciete modus
`serverSide`. Die modus laat dezelfde tabelkoppen, sticky filters, kolombreedtes,
checkboxen, kolomsortering en mobiele/desktopweergave staan, maar voert niet
ook nog lokaal filters of sortering op uitsluitend de acht binnengekomen rijen
uit. De zichtbare gegevens en de exacte paginateller komen van de
geautoriseerde API. Paginering gebruikt de bestaande Pagination-component
onder de tabel. Geen nieuw kleur-, knop-, lettertype- of overlaypatroon.

Filters op artikelnaam/merk, barcode, GS1-status en CBS-status en de
kolomsortering gelden voor de **gehele Catalogus**. De selectievakjes volgen
het bestaande Inhuis-selectiesjabloon: de onbenoemde checkbox linksboven
selecteert uitsluitend de acht rijen op de zichtbare pagina; de aparte
checkbox **Alle rijen in de tabel** selecteert alle artikelen in het huidige
filter, óók op overige pagina's. Selecties van buiten een gewijzigd filter
blijven bewaard en kunnen later via de reeds bestaande actie
**Selectie wissen** worden gewist.

Voor een expliciete totale selectie worden uitsluitend canonieke artikel-ID's
opgevraagd; het laden van de eerste pagina haalt nooit verborgen pagina's
met productdetails op. **Geselecteerde rijen exporteren** haalt de exacte
geselecteerde Catalogusgegevens pas bij die knopdruk op; uitsluitend
read-only CSV, zonder een classificatie-, import- of matchingmutatie.
Tijdens de opvraag toont de bestaande tabeltekst **Cataloguspagina laden…**
en blijven de filtervelden bereikbaar. Voor geautoriseerde gebruikers blijven
GS1/CBS-details en acties bij een geopend individueel artikel ongewijzigd.

De globale aantallen artikelen en open GS1-/CBS-taken worden afzonderlijk
opgehaald en verschijnen pas wanneer de volledige telling beschikbaar is;
een gedeeltelijke pagina telt nooit ten onrechte als het volledige totaal.
Verzoeken met ongeldige artikelidentiteiten of conflicterende aantallen
stoppen fail-closed met de bestaande centrale meldings-overlay.


## Visuele onboarding Winkelkoppelingen — 24 november 2026

De nieuwe-account-default en de routering naar Winkelkoppelingen blijven ongewijzigd. De eerder ontworpen grote tekstkaart in de onboarding is **vervallen**. De tabel met winkels is onmiddellijk zichtbaar; alleen een **grote oranje pijl** als overlay wijst naar de bestaande winkelknop. De pijl gebruikt de Inhuis-oranje accentkleur `#D97706` (ook in de mobiele actiebalk). Er komt **geen** dimlaag of gewijzigde achtergrond over de rest van het scherm. De betreffende knop krijgt tijdelijk een duidelijk zichtbare, licht variërende oranje nadruk, met een rustig alternatief bij een verminderde-bewegingvoorkeur.

De pijlen worden achtereenvolgens getoond voor **Albert Heijn → Jumbo → Lidl**; hun echte actieknoppen mogen niet worden geblokkeerd. Een tik of klik op het scherm laat de huidige pijl verdwijnen en de volgende verschijnen. De drie pijlen zijn instructie, **geen verificatie van de koppeling**, geen verplichting om een winkel te gebruiken en geen initiatie van een kassabonimport. Na de derde pijl volgt automatisch het dashboard; optioneel overslaan blijft mogelijk. Een onderbroken browserwissel mag de begeleidingsvolgorde niet laten terugvallen naar de eerste pijl en mag geen gebruikers- of bongegevens aanpassen.

Bij de eerste doorgang naar het dashboard verschijnt uitsluitend een **compacte oranje overlay dicht bij de mobiele actiebalk**. De korte tekst legt de dynamische snelknoppen en **Meer** uit. Het dashboard wordt niet van kleur veranderd en onderliggende navigatie blijft bedienbaar; een tik verwijdert de uitleg. Geen tekstzware dialoog of drietrapswizard.

In **Mijn winkelkoppelingen** komt `Status` vóór `Laatst bijgewerkt` op desktop en mobiel. Alleen dit scherm krijgt compactere panelmarges, buitenpadding, tabelcelpadding en kolomtussenruimtes voor betere zichtbaarheid op Android. De gedeelde `DataTable`-implementatie en andere schermen blijven ongewijzigd. Korte teksten, voldoende contrast en een afgebakende visuele aanwijzing blijven leidend.


**PO-correctie 24 november 2026:** op mobiel staan de winkelnaam, echte winkelactie en datum expliciet in respectievelijk kolom 1, 2 (Status) en 3, ook bij liggende telefoon. De oranje aanwijzing bevat uitsluitend **Nu winkel(s) koppelen!**, zonder stapnummer of winkelnaam. De pijlspits wijst naar het midden van de boven- of onderrand van de werkelijke actieknop. De gewone winkelactieknoppen en hun teksten blijven functioneel ongewijzigd.


### Mobiele winkelonboarding: minimale handelingen (25 november 2026)
Na de bestaande winkelkeuze toont Inhuis alleen de noodzakelijke handeling. De mobiele bladwijzernaam wordt via de paginatitel voorbereid; bij de start wordt kopieren geprobeerd binnen de gebruikersklik. Bij weigering blijft handmatig kopieren beschikbaar. Een gecombineerde bladwijzer kiest uitsluitend de exacte Jumbo- of Lidl-origin en behoudt de bestaande importbevestiging. Een browsersessiehint mag installatie-instructies overslaan, maar is geen koppelbewijs. De Jumbo-periode blijft vooralsnog in de bladwijzer vastgelegd; bij een periodewijziging moet deze opnieuw worden ingesteld. Desktop blijft ongewijzigd.


### Persoonlijke huishoud-uitnodigingslink — 30 november 2026

Binnen Gebruikers & rollen gebruikt de beheerder de bestaande Input- en Button-componenten voor het accountadres, **Link aanmaken**, **Link kopiëren**, **Nieuwe link** en **Intrekken**. De persoonlijke URL staat tijdelijk in een alleen-lezen veld in een compact, responsief deelpaneel, met een aanklikbare hyperlink en **Link delen** wanneer het platform de Web Share API ondersteunt. Kopiëren biedt waar ondersteund HTML-hyperlink en platte URL; anders alleen de platte URL. Na kopiëren blijft het deelpaneel beschikbaar tot het scherm wordt verlaten of de link wordt vervangen of ingetrokken. Geen e-mailactie of verzendstatus. De URL gebruikt uitsluitend het centraal geconfigureerde uitnodigingsadres, niet het adres van de beheerder. Zonder geldige configuratie zijn Link aanmaken en Nieuwe link uitgeschakeld met een korte uitleg; bij een Tailscale-adres wordt de toegangsvoorwaarde getoond. Feedback gebruikt de centrale Melding-overlay. De uitnodigingspagina gebruikt de bestaande Header, Card en Input; Huishouden is alleen-lezen en toont de server-bevestigde naam. Installatie blijft een expliciete gebruikersactie met bestaande Button en korte platforminstructies. Geen nieuwe globale design tokens of navigatiepatronen.

De installatieoverdracht wordt expliciet voorbereid met een kortlevende beveiligde cookie; na starten van de geïnstalleerde webapp wordt de uitnodiging alleen hervat als de browser die cookie deelt en de server de uitnodiging opnieuw valideert. Een gewone browserstart behoudt het bestaande inlogpad. Op de uitnodigingspagina staat één optionele installatieactie boven de direct beschikbare accountvelden; de korte platformspecifieke vervolgstap en hervatinstructie verschijnen pas na expliciete, geslaagde voorbereiding. Een geïnstalleerde app toont geen installatieacties. De alleen-lezen huishoudnaam wordt niet herhaald in afzonderlijke uitleg. Bij geweigerde installatie blijft registratie of inloggen in dezelfde browser mogelijk. De Android-testapp accepteert in het bestaande beveiligde startveld ook een geplakte uitnodigingslink; dit is een herstelroute, geen bewijs van een geverifieerde Android App Link of automatische APK-installatie.


## Native iOS: veilige schermranden (29 november 2026)

De bestaande mobiele header, onderste actiebalk en aanmeldschermen behouden hun kleur, typografie, navigatie en rol-/viewportregels. In de native iOS Capacitor WebView wordt `viewport-fit=cover` geactiveerd zodat de door WebKit geleverde `safe-area-inset-*` waarden de statusbalk, camera-uitsparing en systeemnavigatie vrijhouden. De centrale header reserveert de bovenste inset; de actiebalk en scrollruimte reserveren de onderste inset. De native login en registratie houden eveneens rekening met deze randen. Geen vaste device-afmetingen; geen wijziging van Android- of gewone browserweergave. De geïsoleerde iPhone-simulatortest controleert de gemeten insets en bedieningselementen. Dit is een technische uitwerking van de bestaande mobiele styleguide, geen nieuwe visuele identiteit.

**Native iOS invoervelden (technische WebKit-uitzondering):** alleen bewerkbare invoervelden, tekstgebieden en select-elementen in de native iOS WebView gebruiken minimaal 16 CSS-pixels om automatische focuszoom te voorkomen. Grotere toegankelijkheidsinstellingen blijven gelden. Knijpzoom, overige typografie, Android en reguliere browsers blijven ongewijzigd. De strikte viewport- en safe-area-controles blijven verplicht.

### Bijna op — artikelnaam (3 december 2026)
In Bijna op worden artikelnamen op desktop en mobiel in normaal lettergewicht (400) getoond, niet vet. Dit verandert geen algemene voorraad- of Catalogusstijl.

### Bijna op — compact artikeloverzicht en detailoverlay (3 december 2026)
Desktop en mobiel tonen per artikel uitsluitend de representatieve foto en de normale artikelnaam naast de bestaande selectie. Alle bestaande rijmetadata staat in de gedeelde detailoverlay, inclusief voorraad, te kopen hoeveelheid, GPC, verpakking, beschikbare prognose en locatie indien van toepassing. De foto en naam openen dezelfde overlay; fotovergroting blijft in de overlay beschikbaar. De bestaande volledige artikeldetailroute blijft toegankelijk vanuit de overlay. Selectie, bulkacties, zoeken, sortering en paginering blijven behouden; aanvullende desktopfilters zijn inklapbaar.


### PO-besluit 3 december 2026: uniforme artikelrijen
Voorraad is de presentatiebaseline voor Bijna op en Winkelen. Mobiel wordt de bestaande `MobileArticleRow` hergebruikt: links bulkselectie, foto, normale artikelnaam en bestaande schermspecifieke acties rechts. Selectie van de huidige pagina en van alle artikelen zijn afzonderlijke acties; selectie blijft behouden tijdens paginering. Exporteren exporteert uitsluitend de geselecteerde artikelen via CSV. De normale voorraadstart blijft gepagineerd; volledige selectie/export mag pas op expliciete gebruikersactie de volledige voorraad opvragen. De koopstatus is onafhankelijk van bulkselectie. Foto's volgen de bestaande Catalogusautoriteit, zonder nieuwe matches of gegevensmutaties.

De expliciete PO-uitzondering op de bestaande desktop-only exportregel geldt uitsluitend voor de mobiele artikeloverzichten Voorraad, Bijna op en Winkelen. Gebruik `Button allowMobileExport`; overige exports blijven onder de bestaande viewportregel vallen.


### AH-historie en originele bronbon — 5 december 2026

In Instellingen → Winkelkoppelingen gebruikt AH naast Nu synchroniseren een bestaande secundaire Button met **Volledige historie controleren**. Deze expliciete actie hergebruikt de volledige server-side historische scan en voegt ontbrekende originele PDF's toe waar de opgeslagen bonidentiteit aantoonbaar overeenkomt. De gewone synchronisatie blijft incrementeel. De centrale feedback onderscheidt nieuwe bonnen van aanvullende bronbestanden; ontbrekende PDF's zijn geen mislukte aankopen. Geen nieuw navigatiepatroon.


### Android-winkelonboarding — 12 december 2026 (PR745)

- Inhuis toont uitsluitend de eigen canonieke header, zonder native browser-X erboven; de Android-statusbalkruimte blijft behouden. Externe winkels behouden de bestaande browserbediening en veilige terugkeer.
- PO-correctie 12 december 2026: de laatste Lidl-specifieke browserwijzigingen zijn teruggedraaid naar de eerdere kandidaat bb2707ef. De oorspronkelijke browseropening en begrensde watchdog-herstelroute zijn hersteld; bij herstel kan het winkelvenster tijdelijk zichtbaar worden. De wens van een stabiel Inhuis-scherm blijft open voor een afzonderlijk bewezen oplossing. De eigen Inhuis-header zonder native X blijft behouden.
- De bestaande voortgangscomponent volgt bevestigde verwerking, zonder standaard onderhoudsmelding bij normale verwerking. Echte onderhoudspauzes en fouten blijven onderscheiden.


### Winkelkoppelingen — werkelijke synchronisatiedatum (12 december 2026, PR745)

Deze PO-correctie vervangt de eerdere gedeelde datumdefinitie voor Jumbo en Lidl: **Laatst bijgewerkt** toont de bewezen persoonlijke succesvolle synchronisatiedatum (Nederlandse kalenderdag), niet de laatste aankoopdatum of de eerste historische startdatum. Voor een nog onbewezen datum staat een streepje. De technische inclusieve aankoopcheckpoint en de bestaande eerste importperiode blijven uitsluitend in de datumvelden en importlogica. De bestaande drie kolommen en AH-weergave blijven behouden; geen nieuwe kolom, fictieve datum of automatische wijziging van de importperiode.

### AH-onboarding — betrouwbare resultaatstatus (12 december 2026, PR745)

De bestaande winkelrij toont tijdens aantoonbaar lopende historische voorraadverwerking **Bezig met verwerken**. Bij gemeten voortgang toont de bestaande voortgangscomponent gekoppelde artikelregels en het werkelijke totaal, niet een verzonnen percentage; onbevestigde beginvoorraad blijft zichtbaar. Een volledig geslaagde scan krijgt **Geslaagd**; een bewezen gedeeltelijke AH-scan krijgt **Deels geslaagd** in waarschuwingsstijl, met ontvangen en afgewezen aantallen. De canonieke voorraadbevestiging blijft verplicht voordat onboarding automatisch doorgaat naar de volgende winkel of het Dashboard. De bestaande feedbackoverlay meldt de gedeeltelijke uitkomst bij afronding. Verbindings-, identiteits- en onbekende technische fouten blijven **Mislukt**; herstelbare bronafwijzingen vereisen geen nieuwe OAuth-login. Jumbo/Lidl behouden hun bestaande contract.

### AH-onboarding — gemeten procesvoortgang (13 december 2026)
Tijdens het lezen van de AH-bonnenlijst toont de bestaande voortgangscomponent het aantal gevonden bonnen; pas na volledige enumeratie is het totaal bekend. Daarna toont dezelfde component het werkelijk behandelde aantal bonnen inclusief bekende en afgewezen bonnen, met totaal en percentage. Tijdens de historische verwerking toont zij gemeten gecontroleerde bonregels, behandelde voorraadgroepen of de actuele fase, nooit onvastgelegde voorraad als afgerond. Een oude meting wordt herkenbaar als zodanig gemeld; geen gefingeerd percentage. De gebruiker hoeft niet opnieuw te koppelen; definitieve voorraadcontrole en automatische vervolgnavigatie blijven verplicht. Geen volledige schermverversing of nieuwe centrale feedbackvariant. Aanvulling 13 december 2026: bij winkelonboarding gebruiken ook Jumbo en Lidl dezelfde werkelijke historische voorraadfasen, eenheden en percentageweergave als AH. Bij ontbreken van betrouwbaar totaal of tijdens pauze/onderbroken verbinding is de voortgang onbepaald. De bestaande reguliere Winkelkoppelingen-presentatie blijft ongewijzigd.

### Artikeldetails — laadstatus (15 december 2026)
Bij het openen van Voorraadartikeldetails op desktop en mobiel vervangt een onbepaalde native voortgangsbalk de toelichtende laadtekst over live- en demo-informatie. Gebruik de centrale primaire kleurtoken, een toegankelijk label en geen fictief percentage. De indicator volgt de bestaande laadstatus; foutmeldingen, detailinhoud, autorisatie en gegevensafhandeling blijven ongewijzigd.


### Winkelkoppelingen — voortgang en afronding (19 december 2026, PR745)

Bij het openen van Winkelkoppelingen en terugkeer uit de winkelbrowser staat
de gebruiker bovenaan het scherm, zowel op desktop als mobiel. De gedeelde
voortgangskaart voor AH, Jumbo en Lidl staat bovenaan; de historische
aankopen blijven als afzonderlijk overzicht beschikbaar buiten actieve
import. In de onderste winkelgegevens staat tijdens de import geen tweede
voortgangs- of statusuitleg. De bestaande acties voor een expliciete
winkelkeuze, eventuele desktopperiode en handmatige preview blijven behouden.
Ook bij een volledig gevulde voortgangsbalk is een ontvangstbewijs nog geen
bevestiging van Kassa-verwerking. Alleen na de bestaande bevestigde afronding
verdwijnt de voortgangskaart en verschijnt de centrale tijdelijke
succesmelding met het resultaat en dat de gebruiker verder kan. Bij een
verborgen browsertab wordt de melding pas bij terugkeer getoond. Bij
onboarding blijft de automatische vervolgwinkel ongewijzigd; pas nadat alle
geselecteerde winkels en de beginvoorraad volgens het bestaande contract
zijn bevestigd verschijnt een afrondingsmelding bij het Dashboard.
Gedeeltelijke resultaten, pauzes, fouten en onbevestigde verwerking blijven
onderscheiden; geen succes op alleen een volledige teller.

### Artikelbeheer — bronbewijs en concrete vervolgacties in importdetails (30 december 2026)

De importlijst van Identificeren gebruikt de gedeelde DataTable met compacte
product- en statuscellen; lange bronnotities en bestaande identificatiegegevens
staan uitsluitend in een afzonderlijke detaildialoog. Open de detaildialoog
met dubbelklik op desktop, tik op mobiel of Enter/Spatie op de gefocuste rij.
Een klik op de selectiekolom opent geen details. De bestaande modal-/knopstijl,
mobiele viewporthelper en feedbackbevestiging worden hergebruikt. In de
dialoog staan bonidentiteit, gevonden product, status, bron en bewijs en
statusafhankelijke vervolgacties. Volledige bronverantwoording is opvraagbaar,
niet standaard als lange tabeltekst. OK behoudt de importlijst,
selecties, filters en pagina. Verwijderen betreft uitsluitend het voorstel;
goedkeuren blijft dezelfde bestaande expliciete backendbevestiging.

**PO-aanvulling 31 december 2026:** houd bronconflicten kort: bronproduct, barcode,
betrokken bestaande bonartikelen en de acties Alsnog koppelen, Matchen,
Ontkoppelen en Niet koppelen. Elke actie is zelfstandig te starten. Een ontbrekende veilige directe bevestiging
opent een korte concrete vervolgkeuze in het bestaande Identificeren of Matchen
(of zoeken naar bestaande relaties), in een nieuw tabblad. Geen voorinvulling van
onbewezen barcodes of automatische writes. Alleen de eindbevestiging is voorwaardelijk.
Een wachtende classificatie verhindert alleen gebruik als matchbewijs, niet
het afzonderlijk beoordelen van de overige acties. Een bevestiging verduidelijkt
het gevolg. Volledige bronverantwoording blijft uitklapbaar. OK sluit de
dialoog zonder mutatie. Gebruik de bestaande Button en Melding-overlay, geen
nieuwe tabellen of afzonderlijke navigatieroute. Hergebruik het bestaande werkgebied
met exacte bronfocus; bewaar het importbestand en hercontroleer de preview.

**PO-aanvulling 31 december 2026 — concrete importstatus:** de tabel toont de
korte, serverbepaalde blokkade- of beoordelingsreden (bijvoorbeeld Artikelgegevens
gewijzigd, Bestaande barcode wijkt af, Classificatie ontbreekt, Artikelidentiteit
onduidelijk, Tegenstrijdige barcodes of Onvoldoende bewijs). De bestaande
goedkeuringsstatus en tellers blijven afzonderlijk leidend; een begrijpelijker
label verleent nooit goedkeuring. De detaildialoog toont meteen de concrete reden
en onder Wat kun je doen? de passende korte instructie en bestaande werkgebiedlinks.
Een exact reeds bevestigde koppeling verschijnt als Al gekoppeld, ook bij
herlezing van een oudere export; geen tweede selectie of opslag. Een bewaarde
barcode zonder bewezen koppeling, wachtende classificatie of afwijkende barcode
blijft apart zichtbaar en niet goedkeurbaar. Hergebruik het ene importpreviewcontract
en de bestaande Identificeren-/Catalogusroute; geen automatische gegevensmutatie.
Volledige bronverantwoording blijft uitklapbaar; OK sluit zonder mutaties.

### Artikelbeheer — verkoopverpakking en aankoophoeveelheid (PR 770)

In Identificeren staat **Gekocht aantal** voor de oorspronkelijke bonhoeveelheid;
in het bestaande importdetail en Catalogusdetail staat **Verkoopverpakking**
afzonderlijk. Bij een bronconflict blijft de uitleg kort, met de vier bestaande
acties en de knop **OK**, zonder X. Dezelfde optionele invoergroep voor aantal
per verpakking, inhoud per stuk en inhoudseenheid wordt in Catalogusdetail,
Identificeren en het bestaande bronconflictvenster gebruikt. Onbekend is geen
standaardwaarde 1. De bestaande invoer-, Button-, focus-, Melding- en
desktop/mobiele layoutpatronen blijven leidend. Geen nieuwe tabelstructuur,
nieuwe kleur of aparte platformvariant.

- Artikelbeheer, importoverlay: toon alleen relevante bekende gegevens, één
  korte reden en de acties. Toon gekocht aantal, kandidaat-samenstelling en
  barcode per stuk apart; herhaal geen bronverpakking, lege metadata of de
  al zichtbare korte reden in de bronverantwoording.
  Volledige bronverantwoording en bestaande gekoppelde bonartikelen staan
  standaard ingeklapt. Toon keuzes en eventuele invoervelden pas na de actie.
  Behoud bronlink, Koppelen met verpakkingsfactor / Alsnog koppelen, Matchen,
  Ontkoppelen, Niet koppelen en OK bij concrete bronconflicten volgens de
  bestaande bevoegdheden; geen X. Zonder concrete product- of barcodeverwijzing
  en zonder aantoonbaar verpakkingsconflict: status Onvoldoende informatie,
  één korte reden (met ontbrekend bonnummer indien van toepassing), uitsluitend
  Identificeren, Matchen, Niet koppelen en OK. De eerste twee openen de bestaande
  bevoegde werkruimte, ook zonder exacte bonartikelidentiteit; Niet koppelen
  verwijdert alleen het importvoorstel. Geen extra schrijfroute.
