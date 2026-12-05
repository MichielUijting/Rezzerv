# Android test-APK via eigenaar-commentaar

Op een open same-repository codex-PR kan de repository-eigenaar een nieuw commentaar plaatsen: `/inhuis-apk <exacte actuele 40-teken head-SHA>`.

De vertrouwde default-branch command-job hergebruikt de F7-eigenaar-, PR-, base-, head- en preflightcontrole. Hij dispatcht uitsluitend de bestaande Android-workflow op de taakbranch met de exacte SHA als input. De Android-workflow weigert een gewijzigde event-SHA vóór checkout en bewijst vervolgens de werkelijke checkout. Bestaande router- en Ready-starts blijven compatibel zonder input. De bestaande native protocoltests, securityaudit, HTTPS-policy, APK-signatuur, versiecontrole en checksum blijven verplicht.

Actieve builds worden niet gedupliceerd. Een geslaagde build met een nog beschikbaar exact-SHA-artefact wordt hergebruikt; een verlopen of ontbrekend artefact mag opnieuw worden gebouwd. Lever uitsluitend een APK uit met geverifieerde run-SHA, artefactnaam en checksum. De Android-appversie kan afwijken van de serverversie; rapporteer beide afzonderlijk.

De commandoroute is pas beschikbaar na merge naar main én opname van de aangepaste Android-workflow in de doelbranch. Geen Ready-transitie, merge, release, productieactie, wijziging aan signing of bypass van gates. De live route moet na merge worden bewezen.
