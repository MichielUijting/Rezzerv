# Ontwikkel-, test- en releaseproces

## Hoofdregel

Eén release of PR heeft één doel. UI-, backend-, infrastructuur-, styleguide- en patchwijzigingen worden niet onnodig gecombineerd.

## Werkstroom

1. scope en acceptatiecriteria vastleggen;
2. actuele documentatie en runtime controleren;
3. branch maken vanaf actuele `main`;
4. wijziging bouwen;
5. gerichte contracten en regressietests uitvoeren;
6. QA/QC-scopecontrole;
7. expliciete PO-GO;
8. merge met verwachte head-SHA;
9. mergecommit afzonderlijk tegen `main` verifiëren.

## Normale operationele startup

Voor normaal lokaal/PO-gebruik is `start.bat` de aangewezen startup. Losse PowerShell-, Python-, backend- of frontendstarts zijn diagnose-/ontwikkelroutes en bewijzen de operationele runtime niet.

De actuele PostgreSQL-startup gebruikt base Compose + `docker-compose.postgresql.yml` + profile `postgresql` en moet fail-closed bewijzen dat:

- PostgreSQL role-ready is via de Compose-netwerkroute `postgres:5432`;
- migrator- en runtimecredentials daadwerkelijk via die netwerkroute bruikbaar zijn;
- backend-health `datastore == postgresql` rapporteert met een niet-lege database-identiteit;
- geen SQLite-bestand als runtime is gekoppeld;
- de frontend bereikbaar is en de repositoryversie toont;
- de routine zelfstandig eindigt met `Startup complete.`.

De normale startup start de volledige stack één keer. Er volgt geen redundante tweede geforceerde frontend-recreate.

De named volume `rezzerv_postgres` is de operationele persistentie en wordt door normale startup niet verwijderd.

Zie `docs/project/POSTGRESQL-OPERATIONAL-STARTUP.md`.

## Startupbewijs versus ketenbewijs

Een groene `start.bat` is een operationeel startup-/smokebewijs. Dit is **niet** hetzelfde als een volledige functionele/technische ketentest.

Voor de keten **Kassabon → Uitpakken → Voorraad → Bijna op** is de officiële lokale PostgreSQL-runner:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run-receipt-inventory-chain.ps1
```

Gebruik voor het echte ketenbewijs geen `-DisplayValidatedResult`; die optie is uitsluitend bedoeld om in CI de zichtbare PowerShell-resultaatpresentatie te controleren.

## Canonical PostgreSQL-ketentest — 12 stappen

De runner gebruikt het geïsoleerde Compose-project `rezzerv-receipt-chain-test` met eigen hostpoorten en eigen PostgreSQL-testvolume. De normale lokale `rezzerv_postgres`-volume wordt niet als testdatabase gebruikt en niet verwijderd.

De runner bewijst achtereenvolgens:

1. projectmap en uitvoeromgeving zijn geldig;
2. de PostgreSQL-testconfiguratie is geldig;
3. een geïsoleerde PostgreSQL-testomgeving wordt opgebouwd en via Alembic naar de canonical head gemigreerd;
4. de productieketentest start voor huishouden `0` als runtime-role `rezzerv_app`;
5. kassabon 1 muteert voorraad `0 -> 2`;
6. kassabon 2 muteert voorraad `2 -> 5`;
7. herhaling van kassabon 2 blijft `5 -> 5` en bewijst idempotentie;
8. het universele product en huishoudartikel zijn gekoppeld;
9. de producttypekoppeling bestaat;
10. koop-/spaarzegels blijven buiten fysieke voorraad;
11. verbruik muteert `5 -> 1` en Bijna op verandert `NEE -> JA`;
12. PostgreSQL/DML-only eindbewijs bevestigt dat runtime-`CREATE` wordt geweigerd en de migration credential tijdens de businessketen afwezig is.

De bewezen canonical Alembic-head voor deze baseline is `20260902_01`.

## Geldig ketenresultaat

Een ketentest mag alleen als groen worden gerapporteerd wanneer de runner minimaal eindigt met:

```text
KETENTEST GESLAAGD - 12/12 STAPPEN GROEN - 100%
Datastore: PostgreSQL
Runtime CREATE-recht: GEWEIGERD
Migratiecredential tijdens keten: AFWEZIG
Huishouden: 0
Voorraadpad: 0 -> 2 -> 5 -> 5 -> 1
Bijna-op-pad: NEE -> JA
Dubbele voorraadmutatie voorkomen: JA
Universeel product en producttype gekoppeld: JA
Koopzegels buiten fysieke voorraad: JA
```

Daarna moet de geïsoleerde cleanup slagen en zichtbaar eindigen met:

```text
[GROEN] Geisoleerde PostgreSQL-ketenteststack en testvolume zijn verwijderd.
```

De PowerShell-exitcode moet `0` zijn. Een echte non-zero cleanup-exitcode blijft een fout en mag niet worden verborgen. Normale Docker-progress op stderr is op zichzelf geen `NativeCommandError`.

## CI-borging van de keten

De workflow `.github/workflows/receipt-inventory-chain-post-merge.yml` is de Receipt inventory chain merge gate voor relevante receipt/inventorywijzigingen.

De gate bevat onder meer:

- compilatie en contractchecks;
- PostgreSQL 17;
- aparte `rezzerv_migrator` en `rezzerv_app` rollen;
- canonical Alembic-migratie;
- volledige productie-keten als DML-only PostgreSQL-runtime;
- expliciet bewijs dat runtime `CREATE` niet mag;
- inventorypad `0 -> 2 -> 5 -> 5 -> 1`;
- Bijna-op-pad `NEE -> JA`;
- een PowerShell-presentatiecheck.

De CI-presentatiecheck met `-DisplayValidatedResult` vervangt niet de lokale echte runner wanneer Windows/PowerShell-cleanupgedrag zelf onderdeel van de wijziging is.

## Verplichte technische controles

Afhankelijk van wijzigingszwaarte: compile- en syntaxcontrole, backend/API-contracten, frontendbuild, Dockerbuild en start, healthcheck, databaseschema en migratiecontrole, Playwright-regressies, huishoud-/object-/rolcontracten, routecatalogus, kassabonketen-validatie en mergegate.

Bij database-/startupinfrastructuur horen daarnaast expliciet:

- exact base- en head-SHA vastleggen;
- PostgreSQL Compose-model valideren;
- Alembic-head controleren;
- migrator/runtime-rolegrens bewijzen;
- authenticatie via de Compose-netwerkroute bewijzen;
- persisted credential-drift fail-closed detecteren;
- een geïsoleerde echte startup-rehearsal uitvoeren;
- productie-cutover niet gelijkstellen aan een technische rehearsal.

Bij wijzigingen aan de Kassabon → Voorraad → Bijna-op-keten of de ketenrunner hoort daarnaast de canonical 12/12 PostgreSQL-ketentest groen te zijn.

## Verplichte A-B-C Artikel-synoniemenregressie bij iedere PR

Bij **iedere** pull request naar `main`, ongeacht de gewijzigde bestanden of het S/M/L-testniveau, draait de onafhankelijke workflow `.github/workflows/article-synonyms-abc-every-pr.yml`. Er is bewust **geen padfilter en geen Draft-router-uitzondering**: ook wijzigingen buiten Artikelbeheer mogen de synoniemen- en classificatieketen niet onopgemerkt breken.

De workflow controleert met **uitsluitend geïsoleerde testdata** de volgende vaste acceptatiestappen:

1. Artikel A heeft een bevestigde GS1 GPC- én CBS ECOICOPv2-classificatie; B heeft geen van beide; C heeft twee afwijkende officiële classificaties en een eigen valide barcode.
2. Na expliciete synoniemkoppeling A–B worden precies de twee ontbrekende classificaties naar B overgenomen; A en C blijven ongewijzigd.
3. Bij de voorgestelde koppeling A–C zijn zowel GS1- als CBS-verschillen zichtbaar; zonder twee afzonderlijke expliciete beslissingen wordt niets opgeslagen.
4. Na de twee expliciete keuzes voor de prevalerende classificaties worden A, B en C consistent geclassificeerd, met behoud van afzonderlijke centrale productidentiteiten en zonder huishouden-/voorraadmutaties.
5. Herhaling veroorzaakt geen extra classificaties, synoniemrelaties, CBS-historieregels of synchronisatie-auditgebeurtenissen.
6. De bestaande keuze-overlay wordt met Playwright op mobiel en desktop gecontroleerd, inclusief de weergegeven codes en annuleren zonder opslag.

De PostgreSQL-test gebruikt een aparte, tijdelijk aangemaakte schema-namespace op de bestaande **CI-testdatabase** en verwijdert uitsluitend die eigen testnamespace. De test gebruikt **geen echte Inhuis-data of gebruikersdatabase**. Beide jobs moeten groen zijn; een afgebroken, ontbrekende of overgeslagen verplichte job geldt niet als aantoonbaar geslaagd.

De normale risicogestuurde F7-, security-, migratie- en releasegates blijven **daarnaast** volledig van kracht. De A-B-C-gate op iedere PR is pas organisatiebreed van kracht nadat de workflow in `main` is gemerged. Voor branch protection moet indien gewenst ook de GitHub required-status instelling op deze twee jobnamen worden vastgezet; een workflow alleen blokkeert een merge niet automatisch zonder de geldende GitHub-ruleset.

## Centrale Draft CI-router: schedule-first vóór carry-forward

Naast carry-forward gebruikt Inhuis een centrale Draft-router om het aantal GitHub Actions-runs al **vóór scheduling** te beperken. De kernreden is dat GitHub `pull_request.paths` op een synchronize-event tegen de volledige PR-diff beoordeelt; daardoor kan een oude, grote PR-diff anders bij iedere kleine reparatie opnieuw tientallen workflows activeren.

De workflow `.github/workflows/draft-ci-targeted-router.yml` gebruikt `scripts/ci/draft_workflow_router.py` en hanteert fail-closed deze regels:

- op een Draft-`synchronize` wordt primair de delta `previous-head...new-head` gebruikt;
- de bestaande `pull_request.paths` van iedere gerouteerde workflow blijven de dependency-authority; er is dus geen tweede handmatige padlijst;
- alleen workflows die expliciet met `# draft-ci-router: routed` zijn gemarkeerd én een veilige `workflow_dispatch` hebben, worden door de router beheerd;
- een eerder rode gerouteerde workflow wordt bij de volgende repair-push opnieuw geselecteerd, ook wanneer alleen een ondersteunend bestand buiten zijn gewone pathfilter is gewijzigd;
- een reeds queued/running of groene run op exact dezelfde SHA wordt niet dubbel gestart;
- onbekende routerfouten falen de centrale routercheck; zij leiden niet tot stil overslaan;
- bij `ready_for_review` keren gerouteerde workflows terug naar hun normale volledige PR-pathcontract en wordt de Draft-optimalisatie niet als finale dekking gebruikt;
- F7 Full exact-candidate blijft buiten deze optimalisatie.

Hierdoor wordt de Draft repair-loop **schedule-first**: eerst zo weinig mogelijk workflows starten, daarna binnen de daadwerkelijk relevante zware workflows eventueel carry-forward of targeted rerun toepassen.

## Incrementele carry-forward tijdens een Draft PR

GitHub beoordeelt `pull_request.paths` tegen de volledige PR-diff. Daardoor kan
een zware workflow na iedere nieuwe commit opnieuw worden ingepland, ook wanneer
de laatste push zijn authority niet raakt. Inhuis gebruikt daarom naast de
speciale finale version-only route ook **fail-closed incrementele carry-forward**
voor zware Draft/preflight-authorities.

De veiligheidsregels zijn:

- het volledige `base...head`-verschil blijft de bron voor S/M/L-risico en voor
  de vraag welke authorities in de PR relevant zijn;
- alleen op een `pull_request synchronize`-event wordt aanvullend de delta
  `vorige PR-head...nieuwe PR-head` beoordeeld;
- carry-forward is alleen toegestaan als op de vorige head een groene run bestaat
  van dezelfde workflow, dezelfde PR, dezelfde base-SHA en dezelfde branch;
- een authority waarvan de laatste delta een gedeclareerd dependency-pad raakt,
  draait opnieuw; alleen niet-geraakte reeds groene authorities worden
  doorgeschoven;
- een gevoelig runtime-/test-/CI-pad dat niet in de authority-map voorkomt maakt
  de planner fail-closed en veroorzaakt normale heruitvoering;
- PR253 kent aanvullend een `contracts`-modus: wanneer uitsluitend top-level
  `frontend/tests/*.contract.mjs`-tests wijzigen en de vorige PR253-run groen
  was, draaien alleen die gewijzigde contracttests opnieuw;
- goedkope onafhankelijke checks blijven per SHA draaien;
- **F7 Full Regression exact-candidate** wordt nooit incrementeel doorgeschoven en
  blijft aan de definitieve kandidaat-SHA gebonden.

De machineleesbare policy staat in
`quality/ci/change_risk_policy.json`. De planners zijn
`scripts/ci/shared_fullstack_plan.py` en
`scripts/ci/frontend_regression_plan.py`.

### Gecontroleerde overdracht van Draft-router naar bestaande planners

De Draft-router draagt voor PR253 en de vijf TP-CI shared workflows
een expliciete kandidaatcontext over, ook bij het openen van een Draft.
Bij de eerste run ontbreekt eerder bewijs en wordt breed getest. De planner controleert de
live Draft-PR, repository, branch, base/head-SHA, checkout, GitHub Actions-actor
en oorspronkelijke routerrun. De vorige SHA moet een ancestor zijn.
Ontbrekende, handmatige, gewijzigde of ongeldige context draait breed.
De eerdere planners blijven de enige impactautoriteiten. Een groen
workflowresultaat is niet automatisch bewijs voor een overgeslagen deeltest:
uitsluitend werkelijk uitgevoerde geslaagde deeltests tellen als bronbewijs.
Bij een rode shared-stack-run is de bestaande eindcontrole met de werkelijke
step-outcomes leidend (niet de door continue-on-error gewijzigde conclusie).
De vijf planners vergelijken maximaal acht voorgaande commits op dezelfde
PR/base/branch met de actuele kandidaat. Een nieuwer rood/onbewezen resultaat
blokkeert ouder bewijs; een expliciet overgeslagen groep mag een eerder
werkelijk groen resultaat behouden mits geen afhankelijkheid is veranderd.
Ontbrekende of tegenstrijdige logregels laten de betreffende groepen opnieuw
draaien. PR253 herhaalt alleen specs uit een complete, eenduidige Playwright
foutsummary; ontbrekende bestanden, onvolledige lijsten of infrastructuurfouten
vallen terug op volledige uitvoering. Deze optimalisaties zijn uitsluitend
iteratief; de bestaande F7-drempels en testinhoud worden niet aangepast.

Praktijkmeting PR746 (9 december 2026): de volledige TP-CI-04-run
48305357473 op 03d84e6 gebruikte 460 s functionele runner plus 16 s
planner. De gerichte run 48325459869 op a3b76a1 gebruikte 241 s
runner plus 20 s planner; beide P0-groepen aantoonbaar overgeslagen,
F6 Voorraad opnieuw groen. De historische auditproef is daarna exact
hersteld op 4e590f7; de formele F6-controle 48328935134 is groen.
De bron- en proefkandidaten verschilden in wijzigingsomvang; geen algemene
tijdsgarantie. TP-CI-07 draaide bij deze proef volledig vanwege de
onbekende impact van het historische auditbestand. Die veilige fallback
blijft behouden. De echte Playwright-foutsummary uit PR745 run
48188539182 is als regressiefixture opgenomen, uitsluitend om de
parser te valideren; bewijs uit een andere PR is nooit carry-forwardbewijs.
De vijf shared workflows worden tevens op hun daadwerkelijke
step-ID/uitkomstalias en het red-resultaatpad getest. Een echte
gerichte herstelrun op een rode shared kandidaat blijft apart te bewijzen.

Praktijkdiagnose PR746: run 48354367527 reproduceerde op de historische
rode Kassa-run 48337408918 de HTTP 401 na een cross-origin redirect met
autorisatieheader (synthetisch token); zonder die header bleef P0-bron
48332429204 behouden en was alleen F6 verplicht. De gedeelde jobloglezer
gebruikt HTTPS, geeft geen credentials door naar externe opslag en meldt
een gesaneerde foutcode; ontbrekend bewijs blijft fail-closed. PR253 en de
native Draft-router sluiten uitsluitend bestaande, expliciet in één
shared-stack manifest opgenomen zelfstandige fullstack-specs buiten de
werkelijke PR253-Playwrightlijst uit. Bij onbekende paden of onleesbare
lijsten blijft de brede selectie behouden. Ready-contracten blijven gelijk.
Een rode PR253-run mag alleen gericht worden herhaald als de volledige
laatste delta uitsluitend de gefaalde specs of aantoonbaar irrelevante
paden raakt; gedeelde runtimewijzigingen vereisen een volledige run.

Een wijziging uitsluitend aan de centrale Draft-router of zijn inventaris
activeert tijdens Draft geen nieuwe native build; de verplichte goedkope
router- en plannerchecks blijven per SHA draaien. De volledige native
Ready-pathcontracten en eerder rode/actieve native authorities blijven intact.
Onbekende gedeelde frontend-/backend-runtime-impact blijft fail-closed.

### Fasegebonden native validatie (PO-besluit PR746)

Standaard is een Draft-PR in de functionele fase: bonimport, huishoudflow,
artikelidentiteit, voorraad en andere functionele tests worden eerst
ontwikkeld en praktisch geaccepteerd. De router stelt Android/iOS uit,
ook als een vorige native run rood of actief was, en vermeldt uitstel
expliciet in het routerbewijs. Uitstel is geen groen bewijs. Na expliciete
functionele PO-acceptatie wordt in de PR-body exact één regel
`DRAFT_PLATFORM_ACCEPTED_SHA: <volledige head-SHA>` vastgelegd. De router
reageert op de body-edit, controleert de live Draft/PR/base/branch/head en
selecteert toepasselijke platformen op de volledige PR-delta. Een nieuwe
commit trekt deze vrijgave in; vóór daadwerkelijke native dispatch wordt
dezelfde acceptatie opnieuw gecontroleerd. De geselecteerde goedkope
authorities moeten op dezelfde SHA groen zijn; Android gaat vooraf aan
iOS als beide relevant zijn. Handmatige native diagnose blijft apart
mogelijk. Ready, handmatige finale platformvalidatie, F7 en merge/release
voorwaarden zijn niet gewijzigd.

### Native impact bij Ready en Draft (PO-correctie PR746)
Een wijziging aan uitsluitend bekende CI-governance-/planningsbestanden is
geen native runtimewijziging. De gedeelde `scripts/ci/native_ci_impact.py`
beslist op de volledige, exacte base/head-delta (ook bij Ready). De
oorspronkelijke native workflowtriggers blijven veiligheidsnet; een goedkope
impactjob en uitvoerbare architectuurcontrole gaan vooraf aan dure jobs.
Alleen expliciet geregistreerde governancepaden en de exact herkenbare
mechanische invoeging van de impactadapter (zonder verandering aan de
oorspronkelijke native uitvoering) kunnen niet van toepassing zijn.
Onbekende, gemengde of native uitvoerings-/runtimewijzigingen behouden
volledige toepasselijke Ready-dekking. Handmatige dispatch behoudt volledige toepasselijke dekking; uitsluitend volledig gecontroleerd exact-kandidaatbewijs wordt verplicht hergebruikt;
Draft-dispatch behoudt zijn eigen bewezen selectieve groepsroute. Een
governance-only kandidaat herstart geen oude, niet-toepasselijke native
fout; uitstel bij echte platformimpact blijft openstaand. Niet van toepassing
is nooit groen native testbewijs of een APK. F7-02 valideert de adapter en
de bestaande native bronarchitectuur onafhankelijk, F7 Full blijft ongewijzigd.

### Repositorybrede CI-testprincipes en meetrapportage

De bestaande inventaris (194 workflows bij PR746) bevat nu één expliciet
uitvoeringsprofiel per workflow. De vijf shared clusters (16 authorities),
PR253 en iOS hebben eigen granulariteit; Android behoudt een ondeelbare
APK-/securityketen. Overige gerouteerde workflows hebben veilige selectie
op workflowniveau, geen onbewezen claim van deeltest-carry. Directe gates
en expliciete uitzonderingen behouden hun bestaande dekking. Nieuwe of
gewijzigde generieke workflow-YAML moet een concrete optimalisatiereview
vastleggen; wijzigingen aan directe uitzonderingen, Ready-padvernauwing of
extra triggers en verwijderde workflows vereisen een nieuw PO-reviewrecord. De onafhankelijke
plannercheck, de router en de door de actieve main-ruleset verplichte
F7-02-kandidaatgate vergelijken met de PR-base. Dit is een
structurele review- en schema-controle, geen bewijs dat alle bestaande
tests intern optimaal zijn. De workflow-inventaris is de enige registratie.

De router publiceert de beslissing voor iedere gerouteerde workflow en
onderscheidt geplande dispatch van bevestigde dispatch. Uitstel of niet
geselecteerd is geen groen bewijs. `report_pr_ci_cycle.py` leest GitHub
Actions-metadata alleen read-only; de bestaande onafhankelijke check maakt
automatisch een momentopname van de vorige en huidige head (handmatige
dispatch kan de huidige head verversen), en F7 Full publiceert een actuele
momentopname na zijn aggregatie. Geen polling op afronding of extra
functionele workflows voor rapportage. Gemeten wall-clock en runnerseconden
zijn expliciet gescheiden; jobkopieën bij reruns worden ontdubbeld, actieve
of ontbrekende metingen zijn onvolledig, niet nul. Geen fictieve besparing
zonder vergelijkbare baselines. Meetrapporten vervangen geen testbewijs.

Router-dispatches dragen herkenbaar de titel `Draft incremental`; F7-02 en
F7-03 accepteren die niet als eindbewijs. PR253 vereist bovendien expliciete
success-evidence voor de volledige frontendregressiestap. Ready en gewone
handmatige dispatch blijven breed; onafhankelijke verplichte gates blijven
ongewijzigd.

## Centrale CI-dependencies en Alembic-head authority

Backend acceptance- en API-selftests gebruiken de centrale backend dependencyset uit `backend/requirements.txt`; de FastAPI/Starlette `TestClient`-dependency `httpx` wordt daar expliciet gepind zodat workflows geen lokale installatiestap hoeven te onderhouden.

De actuele Alembic-head wordt niet als datumcode in CI-, migration- of selftest-authorities vastgelegd. `backend/app/alembic_head_authority.py` leest fail-closed exact één head uit de repository-migratiegraph. Migration helpers, foundation-selftests en workflows vergelijken hun database-revision met deze dynamische authority. `backend/tests/alembic_head_authority_selftest.py` bewaakt dat de actuele head niet opnieuw in de centrale authoritybestanden wordt hardcoded.

## Draft fast-loop en migratie-impact

Tijdens Draft-ontwikkeling mogen zware domeinauthorities incrementeel worden overgeslagen wanneer de laatste kandidaatdelta hun gedeclareerde afhankelijkheden niet raakt en, waar nodig, eerder groen bewijs voor dezelfde PR/base/branch bestaat. Een niet-Draft/Ready-kandidaat draait de betreffende authority opnieuw.

Nieuwe of gewijzigde Alembic-migraties declareren fail-closed hun CI-impact via `CI_IMPACT_DOMAINS`. De policy `quality/ci/draft_domain_impact_policy.json` bepaalt de toegestane domeinen. Ontbrekende of ongeldige metadata veroorzaakt geen stille skip: de Draft-planner kiest dan zwaar testen en de centrale migration-foundation-preflight blokkeert de kandidaat. Daarmee kan bijvoorbeeld een expliciete inventory/receipt-migratie Support, GPC en Invitations tijdens iteratieve Draft-pushes ontzien, terwijl onbekende migraties breed blijven testen.

De planner staat in `scripts/ci/draft_domain_impact.py`. De optimalisatie verandert niets aan de definitieve S/M/L-classificatie of aan F7 Full exact-candidate evidence. Een aanvullende statische preflight (`scripts/ci/validate_alembic_head_literals.py`) weigert gedateerde Alembic-head-literals in runtime- en testcode; zulke code moet de centrale `repository_head_revision()`-authority gebruiken.

## Gerichte repair-loop na rode regressie

Een rode regressierun wordt tijdens Draft-ontwikkeling niet gebruikt als aanleiding om na iedere reparatie onmiddellijk de volledige regressieset opnieuw te draaien.

Voor PR253 geldt fail-closed de volgende herstelvolgorde:

1. analyseer eerst de volledige foutoutput en bepaal de primaire oorzaak;
2. inspecteer de geraakte code en nabije potentiële fouthaarden voordat een reparatie wordt gepusht;
3. wanneer de vorige PR253-run op de directe vorige PR-head rood was en de mislukte Playwright-specbestanden eenduidig uit de GitHub-joblogs kunnen worden afgeleid, plant de volgende Draft-`synchronize` uitsluitend die mislukte specs opnieuw in;
4. als de mislukte specs niet veilig/eenduidig kunnen worden vastgesteld, valt de planner terug op de volledige regressieset;
5. een gerichte groene repair-run is uitsluitend iteratief bewijs en vervangt nooit de finale brede regressie;
6. zodra de PR Ready for review wordt, is de eventactie geen Draft-`synchronize` meer en draait PR253 opnieuw volledig op de definitieve kandidaat;
7. F7 Full exact-candidate blijft ongewijzigd en kan nooit door gericht repair-bewijs worden vervangen.

De planner hiervoor is `scripts/ci/frontend_regression_plan.py`. De PR253-workflow vermeldt in de job summary expliciet wanneer alleen eerder mislukte Playwright-specs zijn herhaald. Hierdoor blijft het onderscheid tussen snelle foutreparatie en finale regressiedekking zichtbaar.

## Finale patchbump zonder dubbele zware regressie

De normale versievolgorde blijft: implementatie stabiliseren, daarna de
gesynchroniseerde patchversie vastleggen vóór Ready. Wanneer die laatste push
aantoonbaar uitsluitend de officiële zes versiebestanden wijzigt, gebruikt CI
`scripts/ci/version_only_carry_forward.py` om de vorige groene kandidaat als
bronbewijs te controleren.

De zware shared F7-02-clusters en PR253 mogen dan hun vorige groene resultaat
hergebruiken. Dit is geen algemene SHA-bypass: dezelfde PR/base/branch zijn
verplicht, de commit moet een directe parent/child-relatie hebben, de patch moet
exact +1 zijn en iedere niet-versiewijziging schakelt carry-forward uit.

Release/version checks draaien opnieuw op de definitieve SHA. Als de volledige
PR als L classificeert, draait F7 Full daarna eveneens op die definitieve SHA.

## F7 Full Regression: shared PR-CI versus parallel eindkandidaat

De normale PR-CI blijft de vijf shared-stackclusters `TP-CI-02/03/04/05/07` gebruiken om Docker-builds en voorbereiding binnen een gewone wijzigingscyclus te delen.

Voor de zware F7 Full Regression op de definitieve exact-candidate geldt een ander uitvoeringsprofiel:

- `TP-CI-02` blijft als gedeelde Kassa-run bestaan, omdat de twee historische standalone Kassa-fallbackworkflows niet meer bestaan;
- de veertien authorities uit `TP-CI-03`, `TP-CI-04`, `TP-CI-05` en `TP-CI-07` worden via hun bestaande standalone workflows als onafhankelijke GitHub Actions-runs gestart;
- iedere standalone full-stack authority krijgt daardoor een eigen runner en eigen verse Docker/PostgreSQL-omgeving;
- de overige standalone schema-, policy-, membership- en volledige frontend-authorities blijven afzonderlijk vereist;
- F7 aggregeert in totaal 21 workflows op exact dezelfde kandidaat-SHA en accepteert alleen complete success-evidence;
- bestaande succesvolle evidence mag alleen volgens het exact-SHA/reuse-contract worden hergebruikt;
- de F7-wachtrunner gebruikt unbuffered Python-output zodat de voortgang tijdens lange authorities zichtbaar blijft.

Deze parallelisering verlaagt de regressiedekking niet; uitsluitend de scheduling van onafhankelijke authorities wijzigt. Een wijziging aan de kandidaat-SHA na de definitieve F7-proof maakt die proof nog steeds ongeldig.

## Risicogestuurde regressieniveaus S/M/L

Iedere wijziging krijgt vóór implementatie een voorlopige S/M/L-classificatie en
na implementatie een fail-closed classificatie over de volledige base...head
kandidaatdelta. Het definitieve niveau kan alleen gelijk blijven of opschalen.

- **S**: F7-RISK + goedkope F7-02 authorities; geen zware shared/full aggregate
  alleen vanwege F7.
- **M**: F7-RISK + F7-02 PR Fast Regression met geselecteerde shared clusters.
- **L**: F7-RISK + F7-02 + F7 Full Regression exact-candidate.

Voor L blijft de huidige F7 Full Regression bestaan uit 21 authorities met
parallelle uitvoering en exact-SHA reuse/attach/dispatch. Voor S/M blijft de Full
Regression decision workflow op een Ready-kandidaat zichtbaar groen met expliciet
bypassbewijs; andere zelfstandig verplichte CI-workflows worden niet onderdrukt.

Zie `docs/project/CHANGE-RISK-AND-TEST-LEVELS.md` en
`quality/ci/change_risk_policy.json`.

## Releasegate

Een release is technisch gereed wanneer relevante workflows groen zijn, scope en bestanden kloppen, geen onverklaarde route- of schemaafwijking bestaat, documentatie is bijgewerkt, QA/QC akkoord is en de PO expliciet GO geeft.

Een Draft PR, groene startup of groene technische rehearsal is nooit op zichzelf toestemming om te mergen of productie om te schakelen.

## Historische bewijsbaselines

Oudere meetpunten en runner-versies blijven bruikbaar als historische evidence wanneer zij expliciet als historisch zijn gelabeld. Zij zijn geen vervanging voor de actuele PostgreSQL startup- en ketenauthority hierboven.

Voor de huidige operationele baseline per 2 september 2026 gelden PostgreSQL 17, Alembic-head `20260902_01`, `start.bat` voor normale startup en `scripts/run-receipt-inventory-chain.ps1` voor de canonical 12/12 receipt/inventory-keten.


### AH-duplicaten: expliciete onderhoudsingang (PR #742)

TEST_LEVEL_PROVISIONAL: L. De interne module `app.maintenance.ah_duplicate_repair`
is uitsluitend bedoeld voor een bevoegde operator in de bestaande backendruntime.
Geen publieke HTTP-route, geen automatische startup- of achtergrondtaak.
Een expliciet regulier huishoud-ID en modus (historical/current) zijn verplicht.
Zonder apply-plan-SHA is de uitvoering uitsluitend een PostgreSQL read-only
repeatable-read diagnose. Een afzonderlijk geautoriseerde uitvoering vereist de
exacte SHA-256 van het getoonde plan; de bestaande onderhouds-write-barrier
registreert de operatie vóór de hersteltransactie. De herstelservice controleert
het plan opnieuw onder databasevergrendeling en stopt bij afwijkingen.
Een onverwachte fout laat de onderhoudsregistratie onopgelost conform het
bestaande crash-recoverycontract. Voer geen muterende onderhoudsactie uit zonder
afzonderlijke toestemming, gevalideerde kandidaat en gecontroleerde backup.
Complexe of onbewezen gevallen blijven geblokkeerd. Geen bronbestanden wissen.


### CI-only native bewijsherverificatie (PO-besluit PR752, 21 december 2026)

Bij een uitsluitend geregistreerde wijziging aan CI-bewijs/policy mag de
native eindcontrole rechtstreeks het volledige oorspronkelijke testbewijs van
een voorouder op dezelfde PR/branch/base herverifiëren, zonder zware tests
te herhalen. Zie het bindende contract in
`docs/project/CHANGE-RISK-AND-TEST-LEVELS.md` en de uitvoerbare
`ci_proof_only_delta`-allowlist. De nieuwe exacte kandidaat heeft een eigen
onafhankelijke groene receipt; uitvoeringsdekking, Ready, F7 Full exact-SHA
en PO-merge-/releasebesluiten blijven onverminderd verplicht.


### PO-besluit 23 december 2026: native CI-resilience en merged-source bewijs

**Verduidelijking PR761 — dezelfde exacte kandidaat:** volledige oorspronkelijke
v3 iOS-dekking mag uit meerdere uitvoeringen/pogingen op dezelfde repository,
PR, branch, base, head, workflow en bewijscontract bestaan. De onafhankelijke
finale verifier verifieert de groene aggregate, alle zes oorspronkelijke
atomaire groepsjobs (ook de bronjobs van carried namen), vereiste gedeelde
voorbereiding, simulator- en device-build, originele job-/attempt-identiteit,
creatietijd en artefactdigest rechtstreeks. Een oorspronkelijke mislukte
aggregate blijft diagnostisch; alleen een latere geauthenticeerde groene
aggregate kan deze vervangen. Nieuwere feitelijke rode/actieve uitvoering,
onvolledige, verlopen of afwijkende bewijzen blijven blokkeren. Geen gewone
Draft-carry, cross-head testdelta, receiptketen of verruiming van de bestaande
CI-only allowlist; F7 Full blijft exact aan de uiteindelijke kandidaat gebonden.

- Een groep is één stabiele iOS-job; vanaf het PO-optimalisatiebesluit van
  27 december maximaal drie gelijktijdige functionele groepen per workflow. De oorspronkelijke zes groepen, onafhankelijke Linux- en native
  buildcontroles, exacte aggregatie en F7 blijven verplicht. Herhaal alleen
  mislukte of ontbrekende jobs; groen bewijs uit een eerdere poging wordt
  onafhankelijk geverifieerd. Bestaande volledige v2-bewijzen blijven geldig
  volgens hun oorspronkelijke contract; nieuwe aggregatie gebruikt v3.
- Een korte afzonderlijke capaciteitsprobe inspecteert beide standaard macOS 26
  runnerpools. Dit is geen native testbewijs; start bij openen/heropenen van
  de eigen diagnose-PR of expliciet handmatig, niet bij elke kandidaatpush.
  Bij gewijzigde diagnose-inhoud of een nieuwe operationele vraag is een
  gerichte nieuwe diagnose vereist. De standaard ARM-pool blijft
  actief; een nieuwe handmatige uitvoering kan expliciet Intel kiezen na
  toolchaincontrole. De bestaande Draft-router ondersteunt eveneens de
  expliciete kandidaatmarker `DRAFT_IOS_RUNNER_POOL: <head-SHA> intel`
  (of `arm64`), uitsluitend na de bestaande exacte platformacceptatie.
  Een ontbrekende marker behoudt ARM64; dubbel, onbekend of stale blokkeert
  dispatch. Geldig of actief exact bewijs houdt voorrang; de marker wijzigt
  nooit een lopende uitvoering. Geen automatische poolwisseling of betaalde runner. De app-buildfingerprint bevat de
  werkelijke architectuur. Queue/cancel is geen functioneel testresultaat.
- Uitsluitend volledige oorspronkelijke groene native uitvoering uit een andere
  **gemergde** PR kan worden herverifieerd. De bron-PR, branch, head, repo,
  originele run/attempt, originele jobs, artefactdigests, contract en werkelijke
  source-tree moeten worden geauthenticeerd. De merge moet een voorouder van
  de actuele base zijn, de bron-head een voorouder van de doel-head, en de
  volledige delta moet tree-identiek zijn of uitsluitend wijzigingen aan de
  bestaande expliciete CI-bewijsallowlist bevatten. Geen runtime-, test-,
  versie-, dependency-, workflow- of onbekende wijziging; geen open PR,
  squash zonder aantoonbare voorouder, ontbrekende/expired/rode bronproof,
  cross-PR partiële carry of bewijsreeks. F7 blijft exact kandidaatgebonden.
- ChatGPT/Codex kan voor de betreffende authority de geauthenticeerde bronrun
  lokaliseren via `NATIVE_MERGED_SOURCE_IOS: <run-id>` of
  `NATIVE_MERGED_SOURCE_ANDROID: <run-id>` in de PR-body. Dit is uitsluitend
  een locator; de onafhankelijke proof gate controleert opnieuw de originele
  bron en volledige delta. Exact huidig rood bewijs wordt niet verborgen.
  Ongeldig bewijs blokkeert; geen groenverklaring op basis van een marker.
  Zonder geschikte bron blijft de normale kandidaatvalidatie gelden.
- Geen wijziging aan merge-, F7-, release-, productie- of PO-acceptatiegates.
