# PR #742 — Praktijkvalidatie schoon huishouden met twee gebruikers

PO-besluit: primaire acceptatieproef is een nieuw huishouden. Bestaande
huishoudens blijven onaangeroerd; historische AH-opschoning is geparkeerd.
De bestaande historische diagnose/repair-contracttests blijven regressies.

## Meetvolgorde
- M0: na registratie van beheerder, vóór de eerste winkelkoppeling.
- M1: na AH van beheerder, indien afzonderlijk observeerbaar zonder de automatische
  onboarding te verstoren. Anders afzonderlijk AH-bewijs uit de importregistratie
  bewaren; geen kunstmatige M1 of handmatige onderbreking.
- M2: na alle drie winkels beheerder en afgewikkelde wachtrijen.
- M3: na uitnodigingslink, eigen accounts van tweede gebruiker, alle drie winkels
  en afgewikkelde wachtrijen.
- M4: opnieuw synchroniseren zonder nieuwe aankopen of handmatige wijzigingen.

De lokale read-only module clean_household_import_quality leest in één PostgreSQL
repeatable-read read-only transactie de expliciet gekozen household-ID.
M0 vereist nul records in de gemeten domeinen. Volgende snapshots vergelijken
dezelfde huishoud-ID, schema, volgorde en vorige digest. M4 vergelijkt aantallen
én fingerprints van bon-/voorraadfeiten; wijzigingen blijven zichtbaar.
Persoonlijke resultaten worden niet bij elkaar opgeteld als unieke bonnen.
Bestaande AH-uitkomsten en persoonlijke Jumbo/Lidl-runs zijn de autoriteit voor
importvoortgang, niet voor financiële of fysieke juistheid.

## Acceptatiegrenzen
Een opgeslagen bon is geen bewijs van volledige winkelhistorie. Een parserstatus
is geen functionele kassabonstatus. Een gekoppeld artikel is geen bewijs van
voorraad. Een bronhash is geen financiële aansluiting. Onbewezen controles
blijven expliciet onbewezen. Vergelijk originele bronnen, kortingen, emballage,
koopzegels, aantallen en prijzen; controleer de onafhankelijke voorraad/cadans-
audit en de huishoudisolatie. Geen automatische herstelactie, goedkeuring,
bronverwijdering of mutatie vanuit de diagnose. Geen productiedata in Git.
Een volledig groene praktijkproef is pas mogelijk nadat ook de bronvergelijking,
per-import kwaliteitsregistratie en de praktische meetroute zijn gevalideerd.
