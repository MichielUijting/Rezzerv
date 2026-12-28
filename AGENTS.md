# AGENTS.md — Rezzerv ontwikkelregels

Deze regels gelden voor de volledige repository.

## 1. Bronnen van waarheid

Lees vóór iedere wijziging minimaal:

1. `docs/project/README.md`
2. `docs/project/CHATGPT-CODEX-WORKRULES.md`
3. `docs/project/PRODUCT-VISION.md`
4. `docs/project/FUNCTIONAL-OVERVIEW.md`
5. `docs/project/ARCHITECTURE-AND-DATA.md`
6. `docs/project/DEVELOPMENT-TEST-RELEASE.md`
7. het specifieke contract en de bestaande implementatie van het geraakte domein.

`docs/project/CHATGPT-CODEX-WORKRULES.md` bevat de bindende PO-werkafspraken voor ChatGPT/Codex. Die afspraken regelen onder meer branch-/PR-werkwijze, PO-beslismomenten, versie-/CI-volgorde, lokale PO-scripts en verplichte opleverrapportage. Zij vervangen geen hardere functionele, security-, identity-, data- of architectuurcontracten.

`docs/project/README.md` is uitsluitend de index van de projectdocumentatie. Het
is geen autoriteit voor de actuele commit, releaseversie, branchstatus of
runtime. Bepaal actuele technische feiten uit de huidige Git-status,
configuratie, code, tests en de daarvoor aangewezen SSOT.

Aanvullende harde bronnen:

- UI: `docs/project/UI-STYLEGUIDE-SUMMARY.md` plus de toepasselijke cumulatieve
  styleguidebesluiten, waaronder `docs/Rezzerv-Styleguide_v05.08.md` en
  `Rezzerv-Styleguide_v05.14.md`. V05.14 is een latere aanvulling en vervangt
  niet zelfstandig de volledige styleguide.
- backend/SSOT: `docs/technical/TECHNISCH-ONTWERP.md`
- huishoudartikelidentiteit:
  `docs/architecture/household-article-single-source-contract.md`
- Artikelbeheer / Catalogus / bon-identiteit / huishoudelijke voorraad:
  `docs/architecture/pr732-article-catalog-authority-map.md`, samen met
  `docs/project/ARTICLE-IDENTITY-FUNCTIONAL-DESIGN-v2.md` en het
  Artikelbeheer-werkproces; verplicht raadplegen bij aanpassingen aan
  Artikelbeheer, Catalogus, Kassa/Uitpakken, historische import, household
  articles, synoniemen, classificatie en Voorraad.
- kassabonketen:
  `docs/Rezzerv-procesketen-kassa-voorraad-bijna-op.md`
- security en rollen:
  `docs/security/ROLLEN-EN-ACCOUNTMODEL-v2.0.md` als PO-goedgekeurde functionele
  SSOT voor rollen, accounttypen, huishoudrelatie, systeemhuishouden 0 en
  toewijzingsregels;
- huidige autorisatieruntime:
  `docs/security/AUTORISATIEMECHANISME-EN-MATRIX-v1.1.md`
- autorisatieregressie:
  `docs/testing/AUTORISATIE-REGRESSIEPROTOCOL-v1.1.md`
- formele releases:
  `Rezzerv-Release-Gate_v1.10.md`

Gebruik historische release-, PR-, analyse- en consolidatiedocumenten alleen als
context. Een roadmap of doelarchitectuur is geen automatische opdracht tot
refactoring.

Tijdens de overgang naar het rollen- en accountmodel v2.0 blijven
`AUTORISATIEMECHANISME-EN-MATRIX-v1.1.md` en de uitvoerbare 190-check matrix de
beschrijving en regressiebaseline van de huidige runtime. Implementatiestap 9.1
moet runtime en regressies bewust met v2.0 in overeenstemming brengen. Los een
conflict tussen runtime-v1.1 en functioneel-v2.0 nooit stilzwijgend op.

De actuele expliciete opdracht bepaalt de scope. Bij tegenspraak geldt normaal
het meest specifieke en recentste bindende contract. Voor technische
runtimefeiten gaan actuele code, configuratie en uitvoerbare contracttests voor
op verouderde voorbeelden.

Als de actuele opdracht materieel conflicteert met een bindend security-,
identity-, data- of functioneel contract, kies dan niet stilzwijgend één van
beide. Meld het conflict, leg de gevolgen uit en vraag om een expliciet besluit
voordat je de conflicterende wijziging uitvoert.

## 2. Werkwijze en scope

- Lees eerst de relevante documentatie, implementatie, callers en tests.
- Stel de actuele oorzaak en contracten vast voordat je code wijzigt.
- Houd iedere taak bij één expliciet doel.
- Voer geen scope creep, opportunistische cleanup of ongevraagde refactoring uit.
- Verander geen API-, schema-, route-, status- of UI-contract buiten de gevraagde
  scope.
- Behoud bestaande gebruikersdata en compatibiliteit tenzij een expliciet
  goedgekeurde migratie anders bepaalt.
- Los geen lokaal symptoom op door data tussen huishoudens te verplaatsen,
  beveiliging te versoepelen of een naamgebaseerde fallback toe te voegen.
- Behandel `main` als stabiele branch en releasebaseline.
- Wijzig geen applicatiecode rechtstreeks op `main`.
- Gebruik voor echte wijzigingen een aparte taakbranch of worktree, tenzij de
  gebruiker expliciet anders opdraagt.
- Maak geen branch of worktree wanneer de taak uitsluitend analyse, review of
  rapportage vraagt.
- Controleer vóór een wijziging de actuele `main`, de bedoelde branch/PR en
  relevante open PR's; oude chatcontext of een historische SHA is geen actuele
  technische waarheid.
- Meld relevante open branches/PR's met wijzigingen die nog niet in `main` zitten
  wanneer zij de actuele taak, mergevolgorde of release kunnen beïnvloeden.

## 3. Gevaarlijke en muterende scripts

Voer zonder voorafgaande toestemming geen scripts uit die bestanden, databases,
dependencies, containers, configuratie of runtime kunnen wijzigen.

Dit geldt in ieder geval voor:

- `start.bat`;
- `release.bat`;
- centrale regressierunners die dependencies installeren, databases kopiëren of
  wijzigen, containers starten of verwijderen, rapporten schrijven of de runtime
  aanpassen;
- repair-, migratie-, patch-, reset-, cleanup- of hard-reset-scripts;
- scripts waarvan niet vooraf duidelijk en aantoonbaar is dat zij uitsluitend
  lezen.

Een scriptnaam of documentatieclaim is geen voldoende bewijs dat het script
read-only is. Inspecteer bij twijfel eerst de inhoud. Meld wat het script doet,
welke mutaties mogelijk zijn en vraag expliciete toestemming voordat je het
uitvoert.

Verplichte leesstap voor lokale PO-test- en diagnosescripts:
`docs/project/LOCAL-PO-TEST-STARTUP-STANDARD.md`.
Hergebruik de bewezen opstartwerkwijze. Nieuwe Docker- of database-orchestratie
is geen standaardonderdeel van een lokale PR-test.

Voor scripts die de PO zelf lokaal moet uitvoeren gelden aanvullend de
PO-werkafspraken uit `docs/project/CHATGPT-CODEX-WORKRULES.md`: voerbaar vanuit
de repository-root, beginnen met `CLS`, opnieuw `CLS` vlak vóór relevante
terugkoppeloutput, duidelijke gewone-taalmeldingen en geen onnodig handmatig
verplaatsen/vervangen van bestanden door de PO. Leg geen persoonsgebonden
absolute lokale paden vast in de publieke repository.

## 4. Harde domeincontracten

### Huishoudisolatie en autorisatie

- De backend is de autoriteit voor sessie, gebruiker, actief huishouden, rol,
  permissions en objectownership.
- Vertrouw nooit op door de browser aangeleverde `role`, `permissions` of
  `household_id`.
- Scope iedere relevante read en write expliciet op het geautoriseerde huishouden.
- Leid objectownership server-side af; een meegestuurd household-ID is geen
  autorisatiebewijs.
- Geen geldige sessie geeft 401; onvoldoende bevoegdheid geeft 403.
- Geen automatische fallback naar huishouden `0`.
- Pas de canonieke autorisatiematrix toe op backendroutes, frontendguards en
  zichtbaarheid.
- Behandel security en household isolation als harde regressiecontracten, ook
  voor dev-, test-, preview- en diagnoseroutes.

### Artikel- en voorraadidentiteit

- `household_articles.id` / `household_article_id` is het functionele artikelanker
  binnen één huishouden.
- Gebruik geen artikelnaam, bontekst, `inventory.id`, frontendalias of tijdelijke
  importwaarde als vervangende identiteit.
- Houd `global_product`, Producttype, huishoudartikel, Artikelgroep, inventory en
  receipt/import strikt gescheiden.
- Artikelgroepen zijn handmatig en huishoudspecifiek; leid ze niet automatisch af
  uit GTIN, OCR, externe databases of productherkenning.
- Voorraadmutaties moeten herleidbaar, household-scoped en idempotent zijn.

### Kassabon, OCR en import

- Kassa en receipt ingestion zijn invoerlagen, geen voorraadlaag.
- Parser en OCR leveren feiten en technische diagnose.
- Alleen de statusbaseline-service bepaalt de functionele kassabonstatus.
- Leid functionele status niet af uit `parse_status`, filename, receipt-ID,
  artikelnaam, bedrag of frontendlogica.
- Hardcode geen specifieke bonnen of fixturewaarden in productievoorwaarden.
- Onzekere productmatches blijven reviewbaar en worden niet stil als waarheid
  opgeslagen.
- Kortingen, betalingen, totalen en spaar-/koopzegels mogen niet als fysieke
  voorraad worden verwerkt.
- Behoud het receipt → Kassa → Uitpakken → inventory-event-contract en de
  idempotentie van herverwerking.

## 5. Frontend en UI

- Lees vóór een UI-wijziging
  `docs/project/UI-STYLEGUIDE-SUMMARY.md` en de toepasselijke cumulatieve
  styleguidebesluiten.
- Behandel `docs/Rezzerv-Styleguide_v05.08.md` en
  `Rezzerv-Styleguide_v05.14.md` als aanvullingen binnen die cumulatieve
  styleguide. V05.14 is niet zelfstandig de volledige styleguide.
- Hergebruik bestaande centrale componenten en het meest vergelijkbare bestaande
  scherm.
- Maak geen eigen tabel-, card-, button-, modal-, feedback- of navigatiepatroon
  wanneer een centrale component bestaat.
- Gebruik waar toepasselijk `AppShell`, `Card`, `Button`, `Table`/`DataTable`,
  `ResizableHeaderCell` en bestaande resize- en actiepatronen.
- Niet-numerieke tabelkolommen zijn links uitgelijnd; numerieke kolommen rechts.
  Titel, filter en cellen van één kolom gebruiken dezelfde uitlijning.
- Knoptekst is niet vet.
- Voeg geen schermspecifieke styleguide-afwijking toe zonder expliciete opdracht.
- UI-afscherming vervangt nooit backendautorisatie.
- Gebruik canonieke backend-ID’s; presentatievelden zijn geen structurele sleutels.
- De gebruikerszichtbare productnaam is `Inhuis`. Bestaande interne technische
  naamgeving `Rezzerv` mag blijven wanneer wijziging geen functionele waarde heeft
  of onnodig regressierisico veroorzaakt; interne rebranding is een afzonderlijk
  expliciet doel.

## 6. Backend en gevoelige bestanden

Werk extra conservatief in:

- `backend/app/main.py`
- `backend/app/session_entrypoint.py`
- `backend/app/db.py`
- autorisatie-, sessie- en household-contextservices
- receipt status/SSOT-services
- receipt-ingestion- en winkelparsermodules
- inventory-, household-article- en migratielogica
- baseline- en fixturebestanden
- `docker-compose.yml`, Dockerfiles en Nginx-configuratie
- versie- en releasescripts
- centrale frontendrouter, guards en UI-componenten.

Voor wijzigingen aan deze onderdelen:

- inventariseer callers en relevante contracttests;
- behoud endpoint-, response-, schema- en statuscontracten;
- combineer geen structurele refactor met functionele wijziging;
- wijzig of verwijder geen baseline, migratie of compatibilitylaag zonder
  expliciete scope en bewijs;
- benoem het verhoogde regressierisico in de oplevering.

## 7. Publieke repository en gevoelige gegevens

Behandel de repository alsof alle gepushte inhoud publiek toegankelijk kan
worden.

- Commit of push nooit secrets, API-keys, toegangstokens, sessietokens,
  wachtwoorden, persoonsgegevens, productiedata, lokale credentials of andere
  gevoelige configuratie.
- Plaats gevoelige waarden niet in broncode, fixtures, logs, screenshots,
  rapporten, documentatie, voorbeeldcommando’s of Git-history.
- Controleer nieuwe configuratie- en fixturebestanden vóór toevoeging op secrets,
  persoonsgegevens, lokale paden, interne endpoints en productiegegevens.
- Voeg alleen configuratie- of fixturebestanden toe wanneer zij aantoonbaar
  geschikt zijn voor een publieke repository.
- Gebruik veilige placeholders voor voorbeeldwaarden.
- Meld direct wanneer bestaande gevoelige gegevens worden aangetroffen. Verwijder,
  roteer of herschrijf niets zonder expliciete opdracht, omdat ook dat aanvullende
  gevolgen kan hebben voor Git-history en actieve credentials.

## 8. Testen en validatie

Voer vóór oplevering alle relevante bestaande controles uit die veilig en
toepasselijk zijn op de wijziging.

Minimaal per geraakt gebied:

- backend: gerichte contract-/selftests en syntax/compilecontrole;
- frontend: build plus gerichte contract- en Playwrighttests;
- sessie, rollen of guards: volledige autorisatiematrix en relevante UI-test;
- household-, object- of artikelidentiteit: isolatie- en identitycontracten;
- Catalogus-/bon-/voorraadidentiteit: wijs per beslissing één bestaande autoriteit
  aan en hergebruik deze via een dunne adapter. Behoud verschil tussen
  bevestigde Catalogusproducten, exacte winkeltuples, brongebonden bonnaam-
  aliassen, productsynoniemen, huishoudidentiteit en voorraadbewegingen;
  winkel-SKU is nooit GTIN. Bij wijzigen van gedeelde beslisregels moeten
  zowel actuele als historische bon- en PostgreSQL-contracttests groen zijn.
  Een codeconsolidatie autoriseert geen Catalogus- of huishoud-datamerge;
- receipt/OCR/Kassa/Uitpakken/Voorraad/Producttype/Bijna op/loyalty:
  relevante receipt-status-, parser-, scanner- en ketenregressies;
- schema of migratie: schema-, backfill-, rollback-, persistentie- en
  household-isolatiecontrole;
- releaseversie: `validate-version-sync.bat`.

Bij twijfel geldt de zwaarste relevante bestaande testset. Pas tests niet aan om
een afwijkende implementatie groen te maken zonder eerst het goedgekeurde
contract vast te stellen.

De testverplichting geeft geen automatische toestemming om muterende runners uit
te voeren. Inspecteer runners eerst en volg de toestemmingsregels uit sectie 3.

Meld tests die niet konden worden uitgevoerd en verklaar waarom. Claim nooit
groen op basis van aannames of een verouderde runtime. Laat geen gegenereerde
testartefacten in de werkmap achter.

## 9. Git, PR en release

- `main` is de stabiele releasebaseline.
- Wijzig geen applicatiecode rechtstreeks op `main`.
- Gebruik voor echte wijzigingen een aparte taakbranch of worktree, tenzij
  expliciet anders opgedragen.
- Een concrete PO-opdracht om een taak in GitHub uit te voeren geldt als
  taakgebonden toestemming om de benodigde branch, commits/pushes en PR aan te
  maken of bij te werken. Daarvoor is niet voor iedere tussenhandeling een aparte
  bevestiging nodig, tenzij de PO de scope beperkt.
- ChatGPT/Codex mag een PR daadwerkelijk mergen namens de PO, maar uitsluitend
  nadat de PO voor die specifieke PR expliciet en ondubbelzinnig toestemming tot
  merge heeft gegeven. Het akkoord geldt alleen voor de op dat moment
  gecontroleerde kandidaat-SHA. Als de head-SHA daarna wijzigt, vervalt het
  eerdere akkoord en is opnieuw expliciete PO-toestemming nodig. Zonder expliciet
  merge-akkoord mag ChatGPT/Codex niet op eigen initiatief mergen.
- Tag, release, deployment of productie-omschakeling vereist altijd een
  afzonderlijke expliciete PO-GO.
- `VERSION.txt` is de primaire releaseversie; afgeleide versiebestanden moeten
  synchroon blijven.
- Bij runtime-/release-relevante wijzigingen mag ChatGPT/Codex binnen de
  opgedragen taak de vereiste patchversie zelfstandig verhogen als onderdeel van
  het gereedmaken van de definitieve kandidaat vóór Ready. Uitsluitend
  documentatie-/analysewijzigingen krijgen geen bump wanneer de releasepolicy dat
  niet vereist.
- Houd een PR tijdens ontwikkeling standaard Draft. Maak hem pas Ready wanneer
  code/scope definitief zijn, de vereiste versie is gezet en de toepasselijke
  normale/preflightchecks groen zijn.
- Start zware exact-candidate/Full Regression-gates zo veel mogelijk slechts één
  keer op de definitieve SHA. Een SHA-wijziging na zo'n proof maakt de oude proof
  ongeldig en vereist een nieuwe kandidaatcontrole.
- Eén PR of release heeft één doel.
- Geen merge of release bij rode of onduidelijke relevante regressie.
- Technisch groen is niet hetzelfde als functionele PO-acceptatie.
- Een formele merge vereist controle van de bedoelde head-SHA en expliciete
  PO-merge-GO voor die specifieke PR en kandidaat. Na die GO mag de mergehandeling
  door de PO of door ChatGPT/Codex namens de PO worden uitgevoerd.
- Een formele release volgt de Scope Gate, QA/QC Gate en Packaging Gate uit
  `Rezzerv-Release-Gate_v1.10.md`.

## 10. Verplichte opleverrapportage

Rapporteer na iedere taak:

- exact welke bestanden zijn gewijzigd;
- wat functioneel en technisch is veranderd;
- branch, PR-nummer en actuele head-SHA;
- applicatieversie of waarom geen versiebump van toepassing is;
- welke tests en controles zijn uitgevoerd en hun resultaat;
- welke relevante tests niet zijn uitgevoerd;
- resterende risico’s, aannames en bekende beperkingen;
- relevante open branches/PR's met wijzigingen die nog niet in `main` zitten en
  de actuele taak/mergevolgorde kunnen beïnvloeden;
- de uitkomst van `git status --short` wanneer een lokale worktree beschikbaar is;
  wanneer via een connector zonder lokale worktree wordt gewerkt, meld dat
  expliciet en rapporteer in plaats daarvan branch-/commitstatus uit GitHub.

Als niets is gewijzigd, meld dat expliciet.

## 11. Verplichte S/M/L-classificatie vóór iedere wijziging

Voor ieder nieuw wijzigingsverzoek geldt vóór de eerste implementatiewijziging de
bindende policy uit `docs/project/CHANGE-RISK-AND-TEST-LEVELS.md` en de
machineleesbare bron `quality/ci/change_risk_policy.json`.

- Leg vóór implementatie expliciet `TEST_LEVEL_PROVISIONAL: S`, `M` of `L` vast,
  met een korte reden.
- Neem dezelfde marker op in de PR-body. Ontbreekt hij, dan gebruikt CI
  fail-closed voorlopig niveau `L`.
- Bepaal na implementatie het niveau opnieuw uit de volledige candidate-delta
  tussen base-SHA en exacte head-SHA; alleen de laatste commit bekijken is niet
  voldoende.
- Het definitieve niveau is altijd het hoogste van voorlopig niveau en
  delta-niveau. Automatisch afschalen is verboden.
- Niveau S gebruikt F7-RISK plus de goedkope F7-02 authorities; niveau M gebruikt
  daarnaast de normale geselecteerde F7-02 shared authorities; niveau L gebruikt
  daarnaast de zware F7 Full Regression op de exacte kandidaat.
- De huidige F7 Full Regression-inventaris voor niveau L blijft 21 authorities en
  behoudt exact-SHA reuse/attach/dispatch.
- Onbekende paden, wijzigingen aan CI/testorchestratie, deze ontwikkelregels of
  de risk-policy zelf classificeren fail-closed als `L`.
- Een handmatige Full Regression-dispatch forceert altijd `L`.
- De risicoclassificatie onderdrukt geen andere zelfstandige CI die door een
  bestaand contract of padfilter verplicht blijft.
- Het testniveau bepaalt uitsluitend de vereiste regressieset en geeft nooit
  automatisch merge- of release-autorisatie.

## Langdurige samengestelde tests

Nieuwe of ingrijpend gewijzigde langdurige ketentests moeten zelfstandig uitvoerbare functionele testgroepen, gerichte Draft-hertests inclusief eerder mislukte groepen, goedkope preflight vóór kostbare runners, onafhankelijke uitvoering zonder vroegtijdige annulering (`fail-fast: false` bij een matrix, of expliciet geteste afzonderlijke groepsresultaten in een gedeelde runner), veilig op bron-/buildconfig-/SDK-/toolchainfingerprint gebaseerd buildhergebruik, meetbare groeps- en totale doorlooptijden, specifieke foutregistratie en een verplichte volledige finale kandidaatvalidatie hebben. Productiegegevens, credentials, databasevolumes en privésleutels mogen nooit via buildcache worden gedeeld. Uitzonderingen worden vooraf technisch gemotiveerd en geregistreerd in `quality/ci/long_running_test_contracts.json`; `quality/ci/validate_long_running_test_contracts.py` controleert dit blokkerend in CI. Bestaande veiligheids- en releasegates mogen niet vervallen.

Vóór iedere kostbare native CI-run moeten de broncontracten van de volledige testketen,
checkpointvolgorde, diagnose-allowlists en de actuele UI-selectors automatisch zijn
gecontroleerd. Een gerichte mislukking wordt eerst op de goedkoopste relevante testlaag
onderzocht. Hergebruik van groene resultaten vereist traceerbare bewijsherkomst en
ongewijzigde relevante afhankelijkheden; ontbrekend of ongeldig bewijs is nooit groen.
Behoud de volledige exacte eindkandidaatacceptatie voor risiconiveau L.

**iOS-autoriteit (PO 23 december 2026, aangepast 27 december 2026):** Zes afzonderlijke atomaire groepsjobs,
maximaal drie gelijktijdige functionele macOS-runners per workflow (voordien één).
Binnen iedere runner blijven één migratie-/simulatorvoorbereiding en afzonderlijke
schone groepsdatabases, sessies en appinstallaties verplicht. Onafhankelijke
native-compilatie en Linux-validatie starten na goedkope preflight parallel.
Elke runner publiceert een uniek resultaat; een afzonderlijke finale aggregatie
weigert ontbrekende/dubbele resultaten, andere head-/run-/attemptidentiteit of
onbewezen groene carries. Op de definitieve kandidaat blijven alle zes groepen
verplicht. De macOS-broncontrole en bron-/toolchain-gefingerprinte publieke frontend-build
worden eenmaal uitgevoerd in de verplichte gedeelde voorbereidingsjob; iedere
functionele runner verifieert het oorspronkelijke exacte run-/headgebonden
frontendartefact vóór executie. Geen gedeelde sessies, databases of secrets.
Meet naast doorlooptijd ook de totale runnercapaciteit; verdere batching van
simulatoren vereist eerst aantoonbaar behoud van onafhankelijk origineel bewijs.


### Platformspecifieke CI (PR #736)
Native Android en iOS worden tijdens Draft via de centrale schedule-first router ingepland in twee fasen. Functionele ontwikkeling is de standaard: zware native authorities worden uitgesteld (ook eerder rood/actief), expliciet als openstaand en nooit als groen geregistreerd. Na expliciete functionele PO-acceptatie voor dezelfde kandidaat legt ChatGPT/Codex `DRAFT_PLATFORM_ACCEPTED_SHA: <volledige head-SHA>` vast in de PR-body; een body-edit activeert de platformfase op die exacte SHA. Elke nieuwe head maakt de vrijgave ongeldig, behalve bij expliciet PO-akkoord voor voortzetting na een aantoonbaar uitsluitend CI-bewijs/policy-delta volgens de onderstaande uitzondering; registreer ook dan de nieuwe exacte SHA, nooit een oude marker. In de platformfase geldt de volledige toepasselijke PR-padselectie, eerdere rode/actieve authorities en de bestaande fail-closed impactselectie; de iOS-groepsplanner hergebruikt uitsluitend gecontroleerde bronbewijzen en herhaalt getroffen of mislukte groepen. Android behoudt alle protocol-, beveiligings- en APK-controles. Ready en handmatige validatie behouden volledige toepasselijke platformdekking na de fail-closed native impactbeslissing. Volledig bewezen groen origineel native bewijs op exact dezelfde PR, branch, base, head, workflow en bewijscontract moet worden hergebruikt; onafhankelijk opnieuw verifiëren, niet opnieuw zwaar uitvoeren. Uitsluitend de hieronder gespecificeerde en PO-goedgekeurde CI-only en merged-source uitzonderingen staan head-overstijgende finale native herverificatie toe. Gewone Draft-carry vervangt geen finale native proof of F7-proof. Een andere of geparkeerde PR mag nooit als blokkade voor deze kandidaat worden gebruikt. Geen automatische release of merge. Meet werkelijk bespaarde tijd en runnercapaciteit.


### Fail-first vrijgave native platformtests
Tijdens Draft worden geselecteerde goedkopere authorities eerst ingepland. Pas na functionele PO-acceptatie op dezelfde head-SHA en groen technisch bewijs op die SHA worden de geselecteerde native authorities vrijgegeven, eerst Android en daarna iOS wanneer beide relevant zijn. Handmatige gerichte native diagnose blijft mogelijk bij expliciete technische noodzaak; dit is geen functionele acceptatie of finale proof. Rood, annulering, ontbrekend bewijs of timeout blokkeren de vrijgave; geen groenverklaring of omzeiling. De native preflight controleert ook gedeelde onboarding-/kleurcontracten en Android/iOS dependency-audits vóór macOS. De Android-build blijft achter eigen contracttests en securityaudit. Definitieve Ready/F7-dekking blijft verplicht.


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

### Repositorybrede CI-borging (PR #746)
Iedere bestaande en nieuwe workflow staat in de centrale inventaris
`quality/ci/draft_ci_workflow_inventory.json` met uitvoeringsprofiel en
reden. De onafhankelijke Incremental CI carry-forward gate valideert de
volledige inventaris per PR-kandidaat (ook Ready), naast de routercontrole.
De bestaande door de actieve main-ruleset vereiste F7-02 kandidaatgate
voert dezelfde validator verplicht uit vóór kandidaatacceptatie.
Gerouteerde workflows starten rechtstreeks uitsluitend bij Ready; Draft
verloopt via schedule-first. Nieuwe/gewijzigde workflow-level YAML vereist
een concrete optimalisatiereview (kleinste veilige testeenheden, hergebruik,
fail-first en resterende beperkingen). Nieuwe of gewijzigde directe
uitzonderingen, verwijderde workflows, wegvallende Ready-paden of extra triggers vereisen een nieuw
traceerbaar PO-reviewrecord; de validator toetst aanwezigheid/verschil met
de base, niet de authenticiteit van de menselijke toestemming. Bescherm de
bestaande verplichte gates en wijzig de policy niet om een fout te omzeilen.
Geen onbewezen carry: workflow-level is geen claim van interne deeltestreuse.
De router rapporteert alle beslissingen, inclusief niet-geselecteerd,
uitgesteld, werkelijk gedispatcht en bestaande runs. CI-rapportage gebruikt
werkelijke jobtijden per SHA, inclusief afzonderlijke rerunpogingen zonder
dubbel getelde gekopieerde jobs; momentopnamen kunnen onvolledig zijn.
Nieuwe PR's gebruiken deze centrale regels vanaf main; bij bestaande branches
moet main eerst veilig worden geïntegreerd. Handmatige gerichte herstelroutes
en finale exact-candidate-gates blijven intact.

### Cumulatief bewijs bij infrastructuuruitval (Draft)
Voor iedere onafhankelijke testgroep mag een nieuwere, geverifieerde groene
bronattestatie uit dezelfde branch en een compatibele voorouderconfiguratie
worden gecombineerd met andere groene bronattestaties. De exacte oorsprong
(head, run, poging en groep) blijft traceerbaar; relevante bron-/testwijzigingen,
werkelijk uitgevoerde rode tests en oncontroleerbare nieuwere resultaten blokkeren
hergebruik. Alleen aantoonbaar niet gestarte jobs (geen stappen of runner) zijn
geen nieuwe testobservatie. De iOS-planner controleert oorspronkelijke
runnerartefacten, niet alleen workflowconclusies of geërfde groene labels.
Ontbrekend/verlopen bewijs blijft ongetest. De goedkope Linux-eindcontrole
publiceert de volledige dekking en herkomst. Compact bewijs wordt 90 dagen
bewaard voor zover GitHub-repositorybeleid dit toestaat. Deze aanpak is de
standaard voor uitbreiding naar Android en reguliere CI; geen dekking of
securitygate vervalt. Ready/handmatige finale validatie en F7 Full blijven
onder hun bestaande exacte-kandidaatcontract verplicht; geen merge/release-GO.


### PO-besluit 21 december 2026: native bewijs bij uitsluitend CI-bewijswijzigingen (PR752)

Een gewijzigd head-SHA op dezelfde PR/branch/base mag bestaand volledig native
testbewijs behouden als en alleen als de geauthenticeerde GitHub-vergelijking
aantoont dat de oorspronkelijke kandidaat een voorouder is en de volledige
delta uitsluitend bestaat uit expliciet geregistreerde bestaande CI-bewijs-,
planner-, contracttest- of beleidsbestanden. De machineleesbare authority is
`CI_PROOF_ONLY_PATHS` en `ci_proof_only_delta` in
`scripts/ci/exact_candidate_reuse.py`. Geen generieke CI-mapuitzondering;
gewijzigde runtime, workflow-YAML, testuitvoering, fixtures, afhankelijkheden,
versie, base, nieuwe/verwijderde/hernoemde of onbekende bestanden maken deze
uitzondering niet toepasbaar. Onvolledig/afwijkend bewijs blokkeert.

De nieuwe kandidaat krijgt uitsluitend na onafhankelijke groene native
herverificatie een eigen receipt op zijn exacte head met bronhead, run,
poging, volledig delta-overzicht en origineel artefactbewijs. De nieuwe gate
hercontroleert de oorspronkelijke context, alle toepasselijke job-/stapresultaten
en alle vereiste digests/artefacten, inclusief origineel bewijs van eerdere
pogingen binnen dezelfde run. Een iOS-run met alleen een gefaalde onafhankelijke
bewijsverificatie kan worden herbeoordeeld wanneer alle echte tests, builds en
aggregatie groen zijn en de nieuwe verifier het volledige oorspronkelijke bewijs
zelf opnieuw valideert. De oorspronkelijke run blijft historisch rood; geen
functionele, security- of compilerfout mag worden overgeërfd als groen.
Een nieuwere rode exacte kandidaat wordt niet gemaskeerd; receiptketens
worden nooit als bron gebruikt zonder directe verificatie van de oorspronkelijke
uitvoering en de complete delta. Voer geen bewezen geldige zware tests opnieuw
uit. Bij onbekende of verlopen dekking gelden de bestaande fail-closed gates
en gerichte herstelregels.

PO-vrijgave voor een aantoonbaar uitsluitend CI-bewijsdelta kan de lichte
platformherverificatie op de nieuwe SHA autoriseren zonder nieuwe functionele
PO-proef. De normale/preflightcontroles op de nieuwe SHA, Ready en F7 Full
exact-candidate blijven verplicht; deze uitzondering is geen merge-GO, geen
release-GO en verandert geen F7-, autorisatie- of veiligheidsdekking.

De PO-marker `NATIVE_CI_REVERIFY_ONLY_SHA: <actuele head-SHA>` blokkeert zware native heruitvoering als de onafhankelijke bronverificatie niet kan slagen. De marker verleent zelf nooit groen bewijs.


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

## Preventieve kwaliteitsborging bij complexe CI-herstelcycli (PO-besluit 28 december 2026)

Bij opeenvolgende fouten in een kostbare samengestelde test is de volgende
dure uitvoering niet de standaard volgende stap. Stop de automatische
herstelcyclus en leg vóór een nieuwe uitvoering een integrale failure-mode
audit vast van de volledige relevante keten, inclusief afhankelijkheden,
bron-/artifactidentiteit, runtime- en runnercapaciteit, startup/fixtures,
transport/authenticatie/opslag, testuitvoering, tijdgrenzen, foutdiagnose,
cleanup en onafhankelijke bewijsgates. Maak onderscheid tussen aangetoonde
oorzaak, voorzienbaar implementatierisico en onbewezen hypothese.

Herstel gezamenlijk de aantoonbare tekortkomingen binnen de opdracht; voer
de volledige bestaande goedkope bron-/contractcontrole én gerichte positieve
en negatieve uitvoerbare scenario's op de werkelijke geraakte code uit vóór
inzet van een kostbare runner. Een generieke foutmelding die een relevante
grens niet onderscheidt is zelf een te onderzoeken diagnosetekort. Een
ongeschikte runner of ontbrekende meting is een infrastructuurblokkade, nooit
functioneel groen. Een capaciteitsgrens moet meetbaar, conservatief, getest
en als voorlopig waar niet gekalibreerd beschreven zijn. Geen blinde retries,
timeoutverruiming of omzeiling van fail-closed bewijs. Hergebruik geldig
origineel groen bewijs; diagnostische overlays zijn geen officieel bewijs.
Documenteer restrisico's waarvoor uitsluitend echte platformuitvoering bewijs
kan leveren. Onbekend blijft onbekend; claim geen volledige foutpreventie.
