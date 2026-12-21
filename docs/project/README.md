# Rezzerv projectdocumentatie

Statusdatum: 22 juli 2026  
Actuele technische baseline: `main@9385354c1c92e80a9ca210da3d9b3f095896e5c2`

Deze map is de leesbare ingang voor product, ontwikkeling, kwaliteit, release en beheer van Rezzerv.

## Documenten

**Aanvullende bindende PO-besluiten (9 december 2026):** [PR #745 — kassabonverwerking, huishoudartikelidentiteit, classificatie, Voorraad en Bijna op](PR745-KASSABON-ARTIKEL-VOORRAAD-PO-BESLUITEN.md). De daarin expliciet genoemde besluiten 13B en 23A vervangen oudere beperkingen. Dit is een functioneel contract, geen claim van voltooide runtimeimplementatie.

**Actuele PO-richting voor productclassificatie (3 november 2026):** [GPC + CBS + artikelsynoniemen — gezamenlijk contract](GPC-CBS-SYNONIEMEN-GECOMBINEERDE-CLASSIFICATIE.md). De eerdere CBS-only/GPC-uitfaseerrichting is herroepen.

1. [Productvisie en scope](PRODUCT-VISION.md)
2. [Organisatie, rollen en besluitvorming](GOVERNANCE-AND-ROLES.md)
3. [Functionele hoofdprocessen](FUNCTIONAL-OVERVIEW.md)
4. [Architectuur en datamodel](ARCHITECTURE-AND-DATA.md)
5. [Ontwikkel-, test- en releaseproces](DEVELOPMENT-TEST-RELEASE.md)
6. [Beveiliging en huishoudisolatie](SECURITY-AND-HOUSEHOLD-ISOLATION.md)
7. [PO-test en acceptatie](PO-ACCEPTANCE.md)
8. [Canonieke Inhuis UI-styleguide](UI-STYLEGUIDE-SUMMARY.md)
9. [Rollen- en accountmodel v2.0](../security/ROLLEN-EN-ACCOUNTMODEL-v2.0.md) —
   PO-goedgekeurde functionele SSOT; v1.1 en de 190-check matrix blijven tot
   implementatiestap 9.1 de huidige runtime- en regressiebaseline.
10. [Wijzigingsrisico en testniveaus S/M/L](CHANGE-RISK-AND-TEST-LEVELS.md) —
    bindende fail-closed classificatie voor de vereiste regressiezwaarte.
11. [Toekomstarchitectuur: hosting, Android/iOS en winkelkoppelingen](TOEKOMSTARCHITECTUUR-HOSTING-MOBIELE-APPS-WINKELKOPPELINGEN.md) —
    uitsluitend ontwerp voor later; huidige Docker/Tailscale-oplossing blijft ongewijzigd.

12. [Apple Review Readiness](APPLE-REVIEW-READINESS.md) — toetsbare voorbereiding op TestFlight en App Store-review; geen publicatiebesluit.

## Bestaande formele kwaliteitsdocumenten

- `docs/quality/M2C2N-CLOSURE-MATRIX.md`
- `docs/quality/M2C2N-FINAL-REPORT.md`
- `docs/quality/M2C2N-ROUTE-CATALOG-BASELINE.json`

## Status in gewone taal

De recente M2C2n-reeks heeft geen grote nieuwe schermfunctie opgeleverd. De reeks heeft vooral geregeld dat huishoudgegevens, objecten en rollen technisch beter van elkaar zijn gescheiden en dat nieuwe afwijkingen automatisch worden geblokkeerd. Functionele PO-acceptatie en een algemene productierelease blijven afzonderlijke besluiten.
