# Wijzigingsrisico en testniveaus S/M/L

Status: bindend ontwikkel- en CI-proces voor nieuwe wijzigingsverzoeken.

## Doel

Niet iedere wijziging heeft hetzelfde regressierisico. Inhuis gebruikt daarom
drie testniveaus. De classificatie wordt vóór implementatie voorlopig vastgelegd
en na implementatie automatisch opnieuw bepaald uit de volledige kandidaatdelta.

De machineleesbare bron is `quality/ci/change_risk_policy.json`. De fail-closed
classifier is `scripts/ci/classify_change_risk.py`.

## Verplichte classificatie

Voor de eerste implementatiewijziging wordt vastgelegd:

```text
TEST_LEVEL_PROVISIONAL: S|M|L
Reden: <korte risicomotivatie>
```

Dezelfde marker staat in de PR-body. Ontbreekt de marker, dan gebruikt CI
fail-closed voorlopig niveau L.

CI classificeert daarna de volledige `base SHA ... candidate SHA` delta. Het
definitieve niveau is altijd het hoogste van:

1. de voorlopige classificatie;
2. het risico van de werkelijke gewijzigde paden.

**Automatisch afschalen is verboden.** Onbekende paden classificeren als L.

Fasegebonden native planning tijdens Draft (functionele ontwikkeling, daarna
expliciete kandidaatgebonden functionele PO-acceptatie en platformvalidatie)
verandert het risiconiveau of de definitieve verplichte gates niet. Een
uitgestelde native authority is openstaand/onbewezen, nooit groen.

**Tijdelijke iOS-uitzondering (PO 30 december 2026):** conform
`docs/project/CHATGPT-CODEX-WORKRULES.md` en de machineleesbare
`ios_native_validation.mode` in `quality/ci/long_running_test_contracts.json`
mag zware iOS-uitvoering worden uitgesteld in modus `deferred`, mits
de afzonderlijke goedkope iOS-preflight groen is en de onafhankelijke gate
`IOS_NATIVE_DEFERRED_UNPROVEN` vaststelt. Dit is geen native testbewijs.
De oorspronkelijke volledige native iOS-bewijsvereiste herleeft uitsluitend
in de door de PO aangewezen herkwalificatie-PR (modus `required`).
Geen afschaling van S/M/L, Android, F7-02 of de 21 exacte F7 Full Regression
authorities; geen iOS-signing, TestFlight of publicatie tijdens uitstel.


## S — Small/Fast

Voor documentatie en aantoonbaar laag-risico metadata.

Vereist:
- F7-RISK classificatie;
- de goedkope F7-02 acceptance-/orchestrationauthorities;
- gerichte build/smoke wanneer een bestaand contract die vereist.

Een aantoonbare version-only bundle mag S zijn wanneer uitsluitend de
gesynchroniseerde versievelden wijzigen.

## M — Normal

Voor normale applicatie- en testwijzigingen die geen High-Risk pad raken.

Vereist:
- F7-RISK classificatie;
- F7-02 PR Fast Regression;
- de door de volledige kandidaatdelta geselecteerde shared-stackclusters.

De F7 Full Regression decision workflow draait bij Ready nog steeds op de exacte
kandidaat, maar registreert voor M expliciet dat de 21 zware authorities niet
vereist zijn.

## L — High Risk

Voor onder meer:
- backend-runtime of schema/migraties;
- CI- en testorchestratie;
- Docker-, startup- en release-infrastructuur;
- Full-stack authority-contracten;
- de risk-policy en bindende ontwikkelregels zelf;
- onbekende paden.

Vereist:
- F7-RISK classificatie;
- F7-02 PR Fast Regression;
- F7 Full Regression exact-candidate.

Voor L blijft de actuele Full Regression-inventaris **21 authorities**. De
bestaande parallelle standalone uitvoering, exact-SHA reuse, attach van reeds
lopende geldige evidence en dispatch van alleen ontbrekende authorities blijven
ongewijzigd.

Wanneer GitHub Actions een authority-run al als `completed/success` meldt maar
de Jobs API de verplichte step-conclusions nog niet volledig heeft bijgewerkt,
mag F7-03 uitsluitend voor die **metadata-publicatie** maximaal de in
`coverage_metadata_grace_seconds` vastgelegde korte grace-window wachten. Dit
is geen testbypass: expliciet gefaalde of `skipped` verplichte stappen falen
direct, en ontbrekende/niet-definitieve step-evidence na afloop van de grace
faalt alsnog gesloten. Exacte kandidaat-SHA, workflowconclusie en vereiste
authoritydekking blijven ongewijzigd verplicht.

## Draft scheduling vóór regressie-uitvoering

De risicoclassificatie blijft altijd gebaseerd op de volledige `base...head`-kandidaatdelta. Dat betekent echter niet dat iedere Draft-push alle workflows uit die volledige diff opnieuw hoeft te **starten**.

Voor workflows die expliciet door de centrale Draft-router zijn gemarkeerd geldt:

- Draft-`synchronize`: scheduling gebeurt op de directe `previous-head...new-head` delta;
- het bestaande `pull_request.paths`-contract van de workflow is de dependency-map;
- een eerdere rode run wordt in de eerstvolgende repair-cyclus opnieuw geselecteerd;
- dezelfde SHA krijgt geen dubbele run wanneer geldige queued/running/groene evidence al bestaat;
- Ready/finale kandidaat valt terug op de volledige toepasselijke PR-pathselectie; de native impactjob sluit uitsluitend aantoonbaar governance-only delta uit van dure native uitvoering, zonder testbewijs te claimen; handmatige platformvalidatie blijft volledig;
- deze schedulingoptimalisatie kan het definitieve S/M/L-niveau nooit verlagen en kan F7 Full exact-candidate nooit vervangen.

Niet-gerouteerde onafhankelijke CI blijft rechtstreeks gelden. Het systeem optimaliseert daarmee scheduling zonder een authority stil te verwijderen.

## Incrementele carry-forward van reeds groen zwaar bewijs

Naast de strikte finale version-only route mag tijdens ontwikkeling zwaar
Draft/preflightbewijs per push worden hergebruikt wanneer de **laatste**
`previous-head...new-head` delta de betreffende authority aantoonbaar niet raakt.

Dit verandert niets aan de risicoclassificatie: S/M/L blijft altijd bepaald uit
de volledige `base...head` kandidaatdelta. Incrementele carry-forward bepaalt
alleen of een reeds groene zware authority opnieuw moet worden uitgevoerd.

Voorwaarden:

- alleen `pull_request synchronize`;
- vorige groene workflowrun op exact de vorige head;
- dezelfde PR, base-SHA en taakbranch;
- volledige dependency-map voor de betreffende authority;
- geraakte authority => opnieuw draaien;
- onbekend of gevoelig niet-gemapt pad => fail-closed opnieuw draaien;
- ontbrekend of niet-groen bronbewijs => opnieuw draaien.

Voor PR253 is één extra gerichte modus toegestaan: wanneer sinds de vorige
groene PR253-run uitsluitend top-level `frontend/tests/*.contract.mjs`-bestanden
(en eventueel documentatie) wijzigen, worden alleen die gewijzigde contracttests
op de nieuwe head uitgevoerd. Iedere runtime-, E2E-, backend-, package-, Docker-
of onbekende wijziging houdt PR253 in volledige modus.

Deze route geldt voor PR253 en de TP-CI-02/03/04/05/07 shared authorities.
Goedkope onafhankelijke checks blijven opnieuw draaien. F7 Full exact-candidate
is expliciet uitgesloten.

## Finale version-only carry-forward

Een finale patchversiebump verandert op zichzelf geen functioneel applicatiegedrag.
Daarom mag reeds groen zwaar functioneel bewijs worden hergebruikt wanneer de
laatste PR-push aantoonbaar een **canonieke version-only commit** is.

Dit is uitsluitend toegestaan als automatisch en fail-closed wordt bewezen dat:

- de nieuwe SHA de directe child is van de reeds geteste bron-SHA;
- exact de zes canonieke versiebestanden uit `version_only_bundle.files` wijzigen;
- in JSON/packagebestanden uitsluitend het veld `version` verandert;
- bron én kandidaat intern volledig versiesynchroon zijn;
- major/minor gelijk blijven en patch exact met één wordt verhoogd;
- hergebruikt workflowbewijs groen is en hoort bij dezelfde PR, dezelfde base-SHA
  en dezelfde taakbranch.

De carry-forward verandert **niet** de definitieve S/M/L-classificatie van de
volledige PR-delta. De complete kandidaat blijft dus bijvoorbeeld M of L wanneer
de inhoudelijke PR dat vereist. Alleen de onnodige heruitvoering van reeds groen
zwaar bewijs wordt vermeden.

Actueel herbruikbaar zwaar bewijs:

- door F7-02 geselecteerde shared full-stackclusters;
- PR253 full frontend regression.

Op de nieuwe SHA blijven minimaal opnieuw draaien:

- F7-RISK classificatie;
- release-versiesynchronisatie;
- release-package/buildvalidatie;
- goedkope governance/preflightchecks die hun eigen actuele kandidaatbewijs nodig
  hebben;
- **F7 Full Regression exact-candidate** wanneer het definitieve risiconiveau L is.

F7 Full wordt dus bewust **niet** over een version-only SHA-grens
doorgeschoven. De uiteindelijke zware mergekandidaat blijft aan één exacte SHA
gebonden. Ontbreekt enig carry-forward-bewijs of is de incrementele delta niet
exact canoniek, dan wordt fail-closed normaal opnieuw getest.

## Fail-closed regels

- ontbrekende voorlopige marker => L;
- onbekend pad => L;
- definitief niveau = max(voorlopig, delta);
- handmatige Full Regression => L;
- wijziging van de kandidaat-SHA maakt eerder **F7 Full exact-candidate** bewijs ongeldig;
- normaal/preflight zwaar bewijs mag uitsluitend volgens de hierboven beschreven fail-closed incrementele carry-forward of canonieke finale version-only carry-forward worden hergebruikt;
- risicoclassificatie geeft nooit merge- of release-toestemming.

## Onafhankelijke CI blijft gelden

S/M/L stuurt de F7-aggregaten. Het onderdrukt geen zelfstandige workflow die door
een bestaand padfilter, securitycontract, releasepreflight, styleguidecontract of
ander bindend repositorycontract verplicht blijft. De classificatie verlaagt dus
alleen aantoonbaar overbodige aggregaatzwaarte; bestaande specifieke authorities
blijven fail-closed.

## Bewijs

De standalone workflow `.github/workflows/change-risk-classification.yml`
publiceert machineleesbare evidence met base-SHA, head-SHA, voorlopige
classificatie, delta-classificatie, definitief niveau en de per-pad motivatie.
F7-02 en F7 Full gebruiken dezelfde classifier en policy.

### Verplicht exact-kandidaathergebruik native authorities (PR748)

Volledige oorspronkelijke groene Android/iOS-dekking op dezelfde PR, branch, base, head en workflow/bewijscontract mag nooit opnieuw zwaar worden uitgevoerd. De afzonderlijke finale native proof-job verifieert het oorspronkelijke run-/attempt-id, job- en artefactbewijs opnieuw; een overgeslagen zware job is op zichzelf geen groen bewijs. Bij ontbrekende/verlopen dekking is volledige toepasselijke uitvoering verplicht; rood exact bewijs blokkeert tot een bewuste gerichte retry. Een nieuwe kandidaat of base vereist nieuw bewijs, met uitsluitend de hieronder beschreven en PO-goedgekeurde CI-only en merged-source herverificatie-uitzonderingen voor native authorities. iOS Draft-carry van andere kandidaten is geen volledige finale proof. F7 Full en alle overige veiligheids-, release- en mergegates blijven ongewijzigd.

#### Gerichte herstart binnen dezelfde native run

Een failed-job-only herstart hoeft eerder geslaagde jobs niet opnieuw uit te
voeren. De onafhankelijke eindcontrole mag de oorspronkelijke planningscontext
en groepsattestaties uit eerdere pogingen van **dezelfde run en exacte
kandidaat** accepteren, uitsluitend wanneer de originele en actuele
GitHub-jobmetadata (run, head, poging, conclusie en uitvoeringstijden), de
artefactherkomst en officiële ZIP-digest aantoonbaar overeenstemmen. Voor iOS
blijven alle zes groepen, originele bronattestaties, technische checks en
aggregatie verplicht. Ontbrekend, afwijkend, overschreven, verlopen of
oncontroleerbaar bewijs blijft fail-closed. Geen gewone carry naar een andere
head-SHA of base voor finale native proof; uitsluitend de hieronder beschreven CI-only herverificatie op dezelfde base is toegestaan. F7 blijft ongewijzigd.


#### PO-goedgekeurde CI-only herverificatie (21 december 2026, PR752)

De oorspronkelijke native uitvoeringsinputs moeten onveranderd zijn. De
bindende beperkte allowlist `CI_PROOF_ONLY_PATHS` en de uitvoerbare
`ci_proof_only_delta` eisen een volledige geauthenticeerde ancestor-delta op
dezelfde PR, branch, repository, base en workflow. Geen workflow-YAML,
runtime-, functionele-test-, versie-, dependency-, fixture- of onbekende
wijziging. De actuele onafhankelijke gate verifieert het oorspronkelijke
run-/attempt-id, context, alle vereiste checks, artefactdigests, en voor
iOS alle zes groepen inclusief exacte oorspronkelijke shardherkomst.
Een bronrun met uitsluitend een gefaalde iOS-bewijsverifier vereist een
volledige nieuwe onafhankelijke verificatie van alle groene uitvoeringsjobs;
de historische bronconclusie wordt niet gewijzigd. Geen oude groene receipt
zonder directe verificatie van de oorspronkelijke uitvoering en delta.
De receipt is gebonden aan de nieuwe exacte head en vermeldt bronhead,
run, poging, delta en bewijsdigests. Geen nieuwe zware uitvoering indien
de vereiste oorspronkelijke dekking aantoonbaar geldig is. Onbekend,
incompleet of rood uitvoeringsbewijs blokkeert. De finale native verificatie,
normale/preflightchecks en F7 Full exact-SHA blijven verplicht.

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
