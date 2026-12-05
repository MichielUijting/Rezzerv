# F7 starten via eigenaar-commentaar

Status: voorgestelde CI-uitbreiding; pas actief nadat deze PR volgens de normale gates naar main is gemerged.

De bestaande handmatige F7-workflow blijft de enige uitvoeringsautoriteit. Op een open PR kan uitsluitend de repository-eigenaar een nieuw commentaar plaatsen:

```
/inhuis-f7 <exacte actuele 40-teken head-SHA>
```

De bestaande PO-scriptworkflow ontvangt het commentaar op de vertrouwde default branch. Een afzonderlijke job met uitsluitend contents:read, pull-requests:read en actions:write controleert eigenaar-ID/login, commentaarauthority, open PR, same-repo codex-branch, actuele main/base, exacte head en de groene goedkope preflightbewijzen op dezelfde kandidaat, PR en base-SHA. Na een wijziging van main kan nieuw preflightbewijs nodig zijn; oud basisbewijs wordt niet stilzwijgend hergebruikt. Een reeds actieve F7 of geslaagde handmatige F7 op dezelfde SHA wordt niet gedupliceerd. De live kandidaat wordt opnieuw geverifieerd vlak voor de officiële workflow_dispatch. Commentaar is data, geen uitvoerbare code. Er is geen checkout van PR-code in de commentaarjob.

De bestaande F7-workflow forceert niveau L en behoudt de 21 authorities en exacte kandidaatcontrole. Geen Ready-transitie, merge, release, productieactie of versiewijziging door deze opdracht. Bij een latere head-wijziging vervalt het eerder behaalde F7-bewijs. Een handmatige start is geen vervanging van de verplichte finale Ready/mergegates.

Tests voor autorisatie, injectie, stale kandidaat, preflight en dubbele uitvoering draaien in de bestaande F7-01 orchestration audit. De live commentaarroute zelf is pas na merge op main beschikbaar; daarvoor blijft de normale handmatige GitHub-start geldig.
