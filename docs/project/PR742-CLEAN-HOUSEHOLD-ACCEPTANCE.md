# PR #742 — Praktijkvalidatie schoon huishouden met twee gebruikers

PO-besluit: primaire acceptatieproef is een nieuw huishouden. Bestaande
huishoudens blijven onaangeroerd; historische AH-opschoning is geparkeerd.
De bestaande historische diagnose/repair-contracttests blijven regressies.

## Meetvolgorde
- M0: na registratie van beheerder, vóór de eerste winkelkoppeling.
- M1: na AH van beheerder, indien afzonderlijk observeerbaar zonder de automatische
  onboarding te verstoren. Anders M0 direct vergelijken met M2; AH-bewijs wordt
  tijdens import in de bon en de bestaande AH-uitkomst vastgelegd. De rapportage
  vermeldt dat M1 niet afzonderlijk is waargenomen.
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

## Oorspronkelijk importbewijs
Nieuwe digitale bonnen van AH, Jumbo en Lidl bewaren in dezelfde database-
transactie een allowlisted JSON-observatie met parserstatus, aantallen per
canonieke regelrol, financiële controle en afwijkingscodes. Dit verandert geen
goedkeuring, voorraadbeslissing of bronidentiteit. Reparse overschrijft het
oorspronkelijke bewijs niet. Oudere bonnen hebben expliciet geen importbewijs.
AH gebruikt de bestaande financiële autoriteit; een rekenkundige aansluiting
bij andere ketens is slechts conditioneel. Geen ruwe bontekst, credentials of
persoonsgegevens in deze observatie.

## Lokale meetroute
Gebruik scripts/po-tests/Inhuis_PR742_Kwaliteitsmeting.bat na de officiële start.
Kies M0 vóór koppelen; selecteer het nummer van het nieuwe huishouden uit de actuele lijst. Latere metingen gebruiken
hetzelfde household-ID uit de vorige snapshot. M1 mag worden overgeslagen.
Rapporten worden per kandidaat-SHA opgeslagen en niet overschreven. De
meetroute controleert versie en relevante backendbronbestanden in de draaiende
container tegen de lokale kandidaat. De vergelijking van opgeslagen digitale
bron en database is een conditionele replaycontrole; zij bewijst niet dat de
bron zelf alle winkeltransacties bevat of dat een origineel PDF identiek is.
