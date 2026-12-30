# ChatGPT/Codex-werkregels voor Inhuis

Status: bindende PO-werkafspraken voor onderhoud en ontwikkeling van Inhuis in deze repository.

Deze regels vullen `AGENTS.md` en `docs/project/DEVELOPMENT-TEST-RELEASE.md` aan. Zij veranderen geen functionele, security-, data- of architectuurcontracten. Bij een conflict met een harder domeincontract geldt het hardere contract; bij twijfel stopt ChatGPT/Codex en legt het conflict aan de PO voor.

## 1. Repository en eigenaarschap

1. De broncode staat in GitHub in repository `MichielUijting/Rezzerv`.
2. ChatGPT/Codex mag voor een door de PO opgedragen taak zelfstandig een aparte taakbranch gebruiken, bestanden wijzigen, commits maken/pushen en een pull request openen of bijwerken. Dit is taakgebonden toestemming en geen toestemming voor merge of release.
3. ChatGPT/Codex mag een PR daadwerkelijk mergen namens de PO, maar uitsluitend nadat de PO voor die specifieke PR expliciet en ondubbelzinnig toestemming tot merge heeft gegeven. Het merge-akkoord geldt alleen voor de op dat moment gecontroleerde kandidaat-SHA. Als de head-SHA daarna wijzigt, vervalt het eerdere akkoord en is opnieuw expliciete PO-toestemming nodig. Zonder expliciet merge-akkoord mag ChatGPT/Codex niet op eigen initiatief mergen. Tag, release, deployment of productie-omschakeling vereist daarnaast altijd een afzonderlijke, expliciete PO-GO.
4. `main` is de stabiele releasebaseline. Applicatiecode, CI-logica en bindende projectregels worden niet rechtstreeks op `main` gewijzigd.
5. Eén PR heeft één duidelijk doel. Ongevraagde refactors, cleanup of nevenfunctionaliteit horen niet in dezelfde PR.

## 2. Branches, PR's en actuele status

6. Vóór een wijziging controleert ChatGPT/Codex de actuele `main`, de bedoelde taakbranch/PR en relevante open PR's. Verouderde chatcontext of een oude SHA is geen actuele waarheid.
7. ChatGPT/Codex meldt aan de PO wanneer er open branches of PR's bestaan met relevante wijzigingen die nog niet in `main` zitten, voor zover die van invloed kunnen zijn op de actuele taak, mergevolgorde of release.
8. Een PR blijft tijdens ontwikkeling standaard Draft. Ready for review betekent dat de kandidaat inhoudelijk compleet is en dat er geen geplande code- of versiewijzigingen meer openstaan.
9. Vóór Ready worden base-SHA, definitieve head-SHA, scope, versie en de vereiste normale/preflightchecks gecontroleerd.
10. Een commit op de kandidaat na een definitieve exact-candidate/F7-proof maakt die proof ongeldig. De nieuwe SHA moet opnieuw de toepasselijke gates doorlopen; indien nodig gaat de PR terug naar Draft. Een canonieke finale version-only commit mag uitsluitend vóór die definitieve F7-proof reeds groen normaal/preflight functioneel bewijs carry-forwarden volgens `docs/project/CHANGE-RISK-AND-TEST-LEVELS.md`; F7 Full blijft altijd aan de uiteindelijke exacte kandidaat-SHA gebonden.

## 3. Versies en efficiënte CI-volgorde

11. `VERSION.txt` is de primaire applicatieversie; alle afgeleide versiebestanden moeten synchroon zijn.
12. Bij runtime-/release-relevante wijzigingen verhoogt ChatGPT/Codex de patchversie als onderdeel van het gereedmaken van de definitieve kandidaat vóór Ready. Hiervoor is binnen de opgedragen taak geen aparte tweede bevestiging nodig.
13. Een versiebump gebeurt niet voor uitsluitend documentatie-, analyse- of andere aantoonbaar niet-runtime/release-relevante wijzigingen wanneer de bestaande releasepolicy geen bump vereist.
14. De normale volgorde is: Draft → implementatie → gerichte/fast checks → definitieve patchversie en versiesync → preflight groen → Ready → exact-candidate Full Regression indien vereist → PO-acceptatie → expliciete PO-merge-GO → merge door de PO of door ChatGPT/Codex namens de PO.
15. Zware regressieruns worden niet bewust op tussen-SHA's gestart. Goedkope preflightcontroles moeten ontbrekende versie- of kandidaatvoorwaarden zo vroeg mogelijk blokkeren. Wanneer de allerlaatste wijziging uitsluitend de canonieke gesynchroniseerde patchversiebump is, mag daarvoor reeds groen zwaar preflightbewijs fail-closed worden hergebruikt conform de risicopolicy; versie-/releasechecks en eventueel vereiste F7 Full draaien wel op de definitieve SHA.
16. Tests, gates en contracten worden nooit versoepeld, omzeild of aangepast alleen om een kandidaat groen te laten worden. Eerst wordt de oorzaak vastgesteld en het geldende contract gecontroleerd.
16a. Tijdens een Draft-PR geldt **schedule-first** als standaard: workflows die door de centrale Draft-router worden beheerd starten niet automatisch op iedere `synchronize`; de router vergelijkt de directe vorige head met de nieuwe head en dispatcht alleen authorities waarvan de bestaande path-contracten door die laatste delta worden geraakt.
16b. Een authority die op de directe vorige head rood was, wordt bij de eerstvolgende Draft-reparatie opnieuw ingepland, ook wanneer de reparatie buiten het gewone dependency-pad van die authority ligt. Een reeds lopende of groene run op exact dezelfde SHA wordt niet dubbel gestart.
16c. De router verandert geen testinhoud of definitieve dekking. Bij **Ready for review** draaien de gerouteerde workflows weer rechtstreeks volgens hun volledige bestaande PR-pathcontracten; Voor Android/iOS is volledig geauthenticeerd exact PR/base/head-bewijs verplicht herbruikbaar zonder zware heruitvoering. F7 Full exact-candidate blijft voor niveau L altijd exact-SHA-gebonden en wordt nooit door Draft-routerbewijs vervangen.
16d. Alleen workflows met een aantoonbaar veilige `workflow_dispatch`-route mogen door de Draft-router worden beheerd. Niet-gerouteerde security-, governance-, release- en andere fail-closed checks blijven rechtstreeks actief totdat zij expliciet en veilig zijn gemigreerd.

### Tijdelijk PO-besluit 30 december 2026 — uitsluitend zware iOS-validatie uitgesteld

De PO heeft expliciet bepaald dat de zware iOS-tests tot nader order worden
uitgesteld en in één toekomstige, afzonderlijk goedgekeurde herkwalificatie-PR
worden hervat. Dit is een tijdelijke uitzondering op alléén de zware native
iOS-verplichting hierboven; geen wijziging van het S/M/L-risiconiveau, Android,
F7-02, de 21 F7 Full Regression authorities, releasepackage/versiechecks,
security-, data- of autorisatiegates.

De machineleesbare schakelaar is `ios_native_validation.mode` in
`quality/ci/long_running_test_contracts.json`. In modus `deferred` blijven de
bestaande goedkope bron-, syntax-, contract- en dependency-audits verplicht
bij een toepasselijke iOS-authority. De iOS-planner voor zware uitvoering,
Linux native backend-startup, ARM/Intel macOS-builds, simulator, unsigned
device-compile, zes functionele groepen en native-aggregatie starten niet.
Ready en handmatige dispatch respecteren dezelfde schakelaar; Draft blijft
schedule-first. De onafhankelijke finalejob verifieert de exacte checkout,
groene preflight en het daadwerkelijk overslaan van alle zware jobs. Hij
registreert uitsluitend `IOS_NATIVE_DEFERRED_UNPROVEN`, produceert geen
native-context, group-aggregate of herbruikbare native-proof receipt.
Een groene workflowconclusie betekent hier uitsluitend beleidsconforme,
geslaagde goedkope controle; het iOS-runtimebewijs is expliciet openstaand,
niet groen, niet "niet van toepassing" en niet herbruikbaar. Bestaande
oorspronkelijke bewijsartefacten worden niet gewijzigd.

De overige gates blijven volledig volgens repositorybeleid; Ready/merge mag
onder deze uitzondering pas wanneer alle overigens vereiste controles en
PO-besluiten geldig zijn. Geen release/signing/TestFlight/App Store-actie voor
iOS zolang de uitzondering geldt. Er is geen Apple-publicatieworkflow op de
huidige main; iedere toekomstige iOS-releaseprocedure moet minimaal
`python quality/ci/ios_validation_policy.py require-ios-release` én volledige
onafhankelijke exacte iOS-proof eisen, naast afzonderlijke PO-GO.

De PO bepaalt later de specifieke herkwalificatie-PR. Alleen die afzonderlijk
goedgekeurde PR brengt de machineleesbare modus terug naar `required` met
een nieuw besluitrecord, herstelt de volledige iOS-gates, en bewijst de
definitieve kandidaat inclusief alle zes groepen en technische
authorities via de bestaande fail-closed proof-gates. Alleen daadwerkelijk
geldig origineel bewijs mag worden hergebruikt; een deferral telt nooit mee.
Geen automatische reactivatie, poolwisseling, merge of publicatie. Zolang een
bestaande branch het beleidscommit niet bevat, blijven zijn oude workflow-
definities gelden; eerst gecontroleerd integreren, nooit checks op een oude
SHA als bewijs van een nieuwe kandidaat gebruiken.

## 4. Testen, Docker en PO-gebruik

17. Vóór merge moet het toepasselijke integrale testplatform aantonen dat de definitieve kandidaat geen relevante regressie veroorzaakt. De zwaarte van de testset volgt de bestaande repositorycontracten en risicoclassificatie.
18. De reguliere applicatieruntime draait in Docker. Voor normaal lokaal PO-gebruik is `start.bat` in de repository-root de aangewezen opstartroute; losse ontwikkelstarts gelden niet als operationele PO-startup.
19. ChatGPT/Codex laat de PO niet handmatig bestanden verplaatsen, vervangen of technisch integreren als dat met een veilig script kan worden geautomatiseerd.
20. Een script dat voor de PO is bedoeld om lokaal uit te voeren:
    - wordt vanuit de repository-root uitgevoerd;
    - begint met `CLS`;
    - bevat opnieuw `CLS` vlak vóór de relevante output die de PO eventueel terug naar ChatGPT moet kopiëren/uploaden;
    - geeft duidelijke succes-/foutmeldingen in gewone taal;
    - gebruikt waar mogelijk repository-relatieve paden en veilige controles vóór mutaties.
21. Absolute, persoonsgebonden lokale paden en andere workstationdetails worden niet in deze publieke repository vastgelegd. Zulke details blijven in de ChatGPT-projectinstructies of lokale configuratie. Repositoryscripts gebruiken generieke/repository-relatieve paden.
22. **Parallel lokaal PO-testen tijdens CI is de standaardwerkwijze.** Zodra een functioneel testbare wijziging op de actieve taakbranch is gecommit en gepusht, maakt ChatGPT/Codex diezelfde branch direct lokaal testbaar voor de PO. Er wordt niet eerst gewacht tot alle GitHub Actions groen zijn, tenzij lokaal starten aantoonbaar onveilig, onmogelijk of inhoudelijk zinloos is.
23. De lokale PO-testroute controleert vóór startup minimaal de bedoelde branch en de exacte head-SHA. De PO test daarmee aantoonbaar dezelfde kandidaat die op dat moment in GitHub staat.
24. GitHub CI en lokaal functioneel testen mogen en horen waar mogelijk **parallel** te lopen. Functionele feedback van de PO mag tijdens lopende CI direct leiden tot een nieuwe reparatiecommit op dezelfde Draft-taakbranch; lopende of verouderde CI voor de vorige SHA hoeft daarvoor niet te worden afgewacht.
25. Lokaal testbewijs is SHA-gebonden. Wijzigt de head-SHA na een lokale test, dan geldt het eerdere lokale resultaat alleen voor de oude SHA en wordt de relevante lokale test op de nieuwe kandidaat opnieuw aangeboden/uitgevoerd.
26. Vroeg lokaal testen vervangt geen CI-, Ready-, exact-candidate-, merge- of releasegate. Een PR blijft tijdens ontwikkeling Draft; verplichte gates moeten op de toepasselijke definitieve kandidaat groen zijn en merge/release blijven afhankelijk van de bestaande expliciete PO-beslismomenten.

**Bindende uitvoeringsstandaard bij §4 (17–26):** lees vóór ieder nieuw lokaal PO-testscript of diagnosescript `docs/project/LOCAL-PO-TEST-STARTUP-STANDARD.md`. Hergebruik het eerder bewezen PR #544-testpatroon en de Lidl-bonstatusdiagnose. PR #573 documenteert een afzonderlijke, aantoonbaar noodzakelijke bronbonbehoudsuitzondering, geen algemene vervanging van `start.bat`. Zonder concrete diagnose geen alternatieve Docker-, Compose-, database- of volume-orchestratie. Dit geldt ook in iedere nieuwe chat.

## 5. Rollen, communicatie en verantwoordelijkheid

27. De gebruiker is PO en hoeft geen technische ontwikkel-, Git-, Docker-, database- of bestandsbeheerhandelingen uit te voeren wanneer ChatGPT/Codex die zelf veilig kan uitvoeren. ChatGPT/Codex vervult binnen de opdracht de technische rollen Architect, Engineer, QA/QC en Release Coordinator, met behoud van de formele PO-beslismomenten. Een merge blijft afhankelijk van expliciete PO-toestemming voor de specifieke PR en de op dat moment gecontroleerde kandidaat-SHA.
28. Technische rapportage aan de PO is compact en begrijpelijk. Noem minimaal: wat is gewijzigd, branch, PR, head-SHA, versie, uitgevoerde tests/gates, resterende risico's en de concrete volgende stap.
29. Technisch groen is niet hetzelfde als functionele PO-acceptatie. Een visuele/functionele wijziging die PO-beoordeling vereist, wordt pas als geaccepteerd beschouwd na het expliciete oordeel van de PO.

## 6. Veiligheid, data en branding

30. Security, huishoudisolatie, autorisatie, artikelidentiteit, database-authority en andere harde domeincontracten uit `AGENTS.md` blijven altijd van kracht. Secrets, persoonsgegevens, credentials, productiedata en lokale gevoelige informatie worden nooit naar de publieke repository gepusht.
31. De gebruikerszichtbare productnaam is **Inhuis**. Bestaande interne technische naamgeving `Rezzerv` mag blijven bestaan wanneer wijzigen daarvan geen functionele waarde heeft of onnodig regressierisico veroorzaakt. Rebranding van interne identifiers gebeurt alleen als afzonderlijk expliciet doel.

## 7. ChatGPT-doorlooptijd, toolgebruik en CI-monitoring

32. ChatGPT/Codex werkt in **duurzame controlepunten**. Na een logisch afgerond mutatieblok — bijvoorbeeld branch aangemaakt, code gecommit/pusht of Draft-PR geopend — wordt de duurzame GitHub-status vastgelegd en aan de PO teruggekoppeld voordat een nieuwe lange controlefase begint.
33. Een ChatGPT-beurt wordt niet gevuld met doorlopend pollen van GitHub Actions. Per logisch controlepunt wordt normaal één actuele CI-snapshot opgehaald. Dezelfde workflow- of statusbron wordt binnen dezelfde beurt niet herhaald bevraagd tenzij nieuwe informatie of een concrete fout dat noodzakelijk maakt.
34. Als verdere voortgang uitsluitend afhangt van een extern proces dat nog `queued` of `in_progress` is, stopt ChatGPT/Codex met aanvullende status-toolcalls en rapporteert de actuele stand. Een nieuwe statuscontrole gebeurt bij een volgende PO-vraag of wanneer een latere taakstap aantoonbaar een verse status vereist.
35. CI-controle is **gericht**: controleer eerst de kandidaat-SHA en de voor de taak relevante gates. Vermijd het herhaald volledig ophalen van tientallen niet-relevante workflows wanneer één gerichte gate of job voldoende antwoord geeft.
36. Bij een mislukte workflow wordt eerst de mislukte job/stap en de directe afhankelijkheid onderzocht. Er volgt niet automatisch een nieuwe brede scan van alle workflows zolang die geen besluit kan veranderen.
37. Lange technische werkzaamheden krijgen zichtbare tussenrapportage. Na enkele betekenisvolle toolacties of een duurzaam controlepunt meldt ChatGPT/Codex kort wat al vaststaat, wat nog loopt en of actie van de PO nodig is. De terugkoppeling mag niet onnodig worden uitgesteld tot alle externe CI klaar is.
38. Toolcalls worden alleen voortgezet wanneer de uitkomst een concrete vervolgbeslissing kan beïnvloeden. Als extra controles op dat moment geen nieuwe actie mogelijk maken, wordt de beurt afgesloten met de actuele status in plaats van verder synchroon te controleren.
39. Een ChatGPT-time-out of afgebroken antwoord maakt reeds uitgevoerde GitHub-mutaties niet automatisch ongeldig. Bij hervatting controleert ChatGPT/Codex eerst branch, head-SHA en PR-status en gaat verder vanaf het laatste aantoonbaar duurzame controlepunt. Branches, commits, pushes of PR's worden nooit blind opnieuw aangemaakt.
40. Een gebruikersinterventie tijdens lang werk heeft voorrang op verdere monitoring. ChatGPT/Codex beantwoordt of verwerkt de nieuwe instructie eerst en hervat alleen daarna de relevante technische stap; lopende externe CI hoeft daarvoor niet synchroon te worden afgewacht.
41. Deze doorlooptijdregels veranderen geen kwaliteits- of mergegate. Verplichte checks mogen niet worden overgeslagen; alleen de **wijze en frequentie van statusopvraging** wordt begrensd om ChatGPT-time-outs en nutteloos toolgebruik te voorkomen.
42. **Fail-first CI-herstel is de standaard bij een rode check.** Wanneer een kandidaat één of meer concrete rode checks heeft en daarvoor een reparatiecommit nodig is, wordt na die reparatie eerst uitsluitend de eerder falende gerichte test/job/check opnieuw uitgevoerd, voor zover GitHub Actions en de repository-orchestratie dit technisch toelaten. Er wordt niet bewust direct opnieuw een brede CI-/regressieset gestart alleen om dezelfde reparatie te valideren.
43. Pas nadat de eerder falende gerichte test/job/check groen is, worden de overige voor de kandidaat verplichte normale/preflightchecks hervat of uitgevoerd. Blijft de gerichte check rood, dan wordt eerst de nieuwe fout geanalyseerd en gerepareerd; de brede resterende testset wacht.
44. Wanneer een push door bestaande GitHub-triggerregels automatisch toch meerdere workflows start, geldt dat niet als opdracht om die brede set af te wachten of opnieuw te starten. ChatGPT/Codex concentreert de herstelcyclus op de eerder falende check en gebruikt waar mogelijk een gerichte job-rerun of bestaande smalle repositorytestroute. Deze fail-first werkwijze verandert geen uiteindelijke verplichte gate: vóór Ready/merge moeten alle volgens risico- en repositorybeleid vereiste checks op de toepasselijke kandidaat groen zijn.

## Verplichte afsluitcontrole per taak

Vóór oplevering controleert ChatGPT/Codex ten minste:

- staat de wijziging op de bedoelde taakbranch en niet rechtstreeks op `main`;
- klopt de actuele base- en head-SHA;
- is de scope beperkt tot het opgedragen doel;
- is de versie correct en synchroon wanneer een bump vereist is;
- zijn de toepasselijke tests/gates op de juiste kandidaat uitgevoerd;
- is een eerdere exact-candidate-proof nog geldig voor de huidige head-SHA;
- zijn relevante open PR's/branches die nog niet in `main` zitten gemeld;
- is duidelijk dat een merge uitsluitend na expliciete PO-GO voor de specifieke PR en kandidaat-SHA mag worden uitgevoerd, en dat release/deployment daarnaast een afzonderlijke expliciete PO-GO vereist;
- zijn er geen secrets, lokale persoonsgebonden paden of andere gevoelige gegevens toegevoegd;
- is CI-monitoring beëindigd zodra verdere voortgang alleen nog van externe wachttijd afhing, in plaats van binnen één ChatGPT-beurt te blijven pollen;
- is na een eventuele time-out eerst de duurzame GitHub-status geverifieerd voordat werk is hervat.

## 8. Structurele borging langdurige tests

Een nieuwe of substantieel gewijzigde kostbare samengestelde test moet in Draft gerichte herstelcycli ondersteunen: zelfstandig uitvoerbare functionele groepen, herstart van eerder falende delen, fail-closed impactplanning, snelle syntax-/contractcontroles vóór dure runners en een onafhankelijke, parallelle uitvoering waar mogelijk. Alleen met gecontroleerde bron-/SDK-/toolchain-/configuratiefingerprint mag compilatie hergebruikt worden; nooit databases, sessies, credentials of privésleutels. Bewijs de verbetering met gemeten voorbereiding, bouwtijd, functionele tijd én gebruikte runnercapaciteit. De volledige exacte eindkandidaattest blijft verplicht. Borg dit met automatische CI-validatie en motiveer uitzonderingen expliciet in de repository, niet uitsluitend in documentatie.

**Aanvulling 30 november 2026:** afzonderlijke uitvoerbaarheid betekent niet een volledige Mac-runner per groep. Hergebruik binnen één wegwerp-runner de voorbereide infrastructuur, inclusief eenmaal gemigreerd schoon databasesjabloon, met per groep een afzonderlijke verse databasekopie, eigen opslag, schone appomgeving, onafhankelijke exitstatus en bewijs. Geen gegevens of sessies mogen tussen groepen worden overgenomen. Een onafhankelijke fout mag volgende groepen niet annuleren. Bewijs de netto runnerbesparing voordat de testarchitectuur wordt geaccepteerd.

### Kostenbewuste herstelcyclus voor langdurige tests

Voor kostbare samengestelde/native tests is een geautomatiseerde bron- en
contractcontrole verplicht (inclusief alle latere stappen en bewijsregistratie),
naast gericht uitvoerbare Linux- en native ontwikkelcontroles waar van toepassing.
Kies vóór elke dure test de goedkoopste reproduceerbare fout en voer bij reparatie
alle gerelateerde bron-/testfouten in dezelfde wijziging door. Laat reeds bewezen
groene groepen alleen weg bij aantoonbaar geldige kandidaat- en afhankelijkheids-
herkomst; planning met ontbrekend bewijs moet fail-closed zijn. Registreer per
run de wachttijd, voorbereiding, build, database, simulator, functionele en
verificatieduur afzonderlijk, en beschouw streeftijden pas gehaald na meting.
Verminder geen formele S/M/L-, P0-, security- of F7-dekking.

### PO-besluit: atomaire iOS-functionele runners (23 december 2026, aangepast 27 december 2026)

Zes stabiele groepsjobs, maximaal drie gelijktijdige functionele macOS-runners per
workflow (voordien één), zonder fail-fast. Elke groep heeft een schone database, CA, sessie en
appinstallatie; één geverifieerde architectuurspecifieke build wordt gedeeld.
Herhaal bij een fout alleen de getroffen job, niet een groene buurgroep.
Alle zes groepen en alle oorspronkelijke technische gates blijven verplicht.
De onafhankelijke aggregatie verifieert de oorspronkelijke jobs en artefacten.
De macOS-broncontrole en publieke frontend-build worden éénmaal in de bestaande
verplichte voorbereidingsjob uitgevoerd. Functionele jobs verifiëren het exacte
run-/headgebonden, bron-/toolchain-gefingerprinte frontendartefact fail-closed;
geen sessies, databases of credentials in cache of artefact. Meet netto totale
runnercapaciteit en wachttijd; drie parallelle jobs is een begrensde eerste
optimalisatie, geen bewezen tijdwinst. Een gedeelde simulatorbatch is pas
acceptabel na afzonderlijk bewezen behoud van onafhankelijke groepsbewijzen,
ook bij annulering of timeout van een latere groep.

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
