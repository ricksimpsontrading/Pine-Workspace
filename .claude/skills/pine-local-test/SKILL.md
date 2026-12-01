---
name: pine-local-test
description: Exécution comportementale locale du source Pine exact via le thin adapter PineTS — observations reproductibles capability-gated. N'est jamais une validation TradingView. Utiliser dans pine-develop/pine-new/pine-release selon applicabilité. Utiliser aussi pour toute question sur le comportement d'un indicateur de démonstration selon le régime (basculements en latéral, retard en tendance, confirmation par deux clôtures, comparaison de deux versions) : expériences déclarées `local-test experiment` (ema-spread, two-closes), avec plan et confirmation, jamais une simulation improvisée. Relire une expérience archivée (sans connaître son identifiant : `local-test experiment list`) se fait sans calcul.
---

# Test comportemental local (PineTS)

Langue : répondre dans la langue configurée (`language` de `session-status --json`).

Contrat normatif complet : spec §24.4 (`docs/architecture/BOOTSTRAP_SPEC.md`). Résumé opérationnel :

## Ce que cette skill EST / N'EST PAS

Elle produit des observations reproductibles et, lorsqu'un contrat local le permet, des conclusions localement gating. Elle n'est JAMAIS : une validation TradingView, une autorité sur la sémantique officielle Pine, une preuve universelle de non-repaint, une preuve de parité Strategy Tester/TradingView, une instruction automatique de modification du code. `PINETS_EXECUTION_PASS ≠ TV_VALIDATED`.

## Parcours unique du test local (EXPÉRIMENTAL, copie isolée)

Deux entrées, un seul parcours : `/pine-local-test` et `/pws → Qualité / publication → Test local (PineTS) → choix du script` (route `pine-local-test`, `needs_script`). Tous les textes visibles viennent de l'outillage, dans la langue configurée ; les afficher tels quels. Ne proposer que les actions que `plan.actions` déclare disponibles dans CETTE installation.

1. **Script** : venant du menu, il est déjà choisi. Venant de `/pine-local-test`, utiliser les écrans de choix du script de `menu --json` (`single_script_label` / `continue_label`, ou `script_screens`).
2. **Plan, en lecture seule** : `python3 -m tools.pws_workspace local-test plan --slug <slug>`. Si `actions.numeric` est faux (`actions.engine_state` : moteur ou Node absent), ne pas proposer l'écran des données : dire la raison et la réparation données par `notes`, sans rien lancer. Écran « jeu de données » : `dataset_question`, options `datasets[].label` (détails techniques dans `datasets[].details`), plus Retour. `Retour` n'écrit rien.
3. **Dès le choix des données, sans autre question** : `python3 -m tools.pws_workspace local-test work --slug <slug> --dataset <path>`.
   - Crée (ou reprend) la copie de travail sous `.claude/runtime/pine-local-test/work/<slug>/` (le source enregistré n'est jamais modifié), calcule une fois (un seul appel au moteur), puis démarre le suivi automatiquement (processus détaché, une seule instance). Aucune option « Suivre les modifications ».
   - Restituer `latest.state`, `latest.run_id`, `watch.started` et `session.work_source` (le fichier à modifier). `PINETS_EXECUTION_PASS` n'est jamais une validation TradingView.
4. **Actions proposées ensuite**, seulement si disponibles (`plan.actions`) :
   - `chart` vrai : « Ouvrir le graphique » → `local-test view --work [--bar N]` : Vela dans le navigateur habituel (page locale, hors ligne, sans serveur ; aucun appel au moteur ; elle s'actualise dans le même onglet à chaque nouveau résultat). C'est le seul visualiseur.
   - toujours : lire le résultat (`local-test status --wait 120`, `local-test inspect --work --bar N [--wait S] [--compare-run-id <run_id>]`) et arrêter le suivi (`local-test stop`).
   - `chart` vrai, sur demande (« Vérifie dans Vela le RSI à la barre 495 de ce test ») : `local-test observe --run-id <run_id> | --work --bar 495 --series RSI` (voir 5 ter).
   - `chart` faux : ne pas proposer « Ouvrir le graphique ». Une demande explicite (`local-test view` ou `open`) est refusée avec sa raison (code 7, `VELA_ABSENT` ou `VELA_NO_DEPS`, voir `chart_state`) ; rien n'est recalculé, le rapport numérique reste valable.
5. **Modification** (par le titulaire ou par Claude Code dans `work_source`) : les sauvegardes rapprochées sont regroupées ; seule la dernière révision enregistrée est calculée, une fois (suivi automatique de la séance : décision expérimentale du titulaire du 2026-11-23, `docs/architecture/OPERATIONS.md` ; hors séance, `pine-develop` garde sa règle d'inventaire d'impact).
   - **Avant d'examiner le résultat** d'une modification faite dans le cadre de `pine-develop` : `local-test expect --change <facettes> --unchanged <facettes> --note "<inventaire en une ligne>"` (facettes : values, signals, objects, styles) ; l'attente est liée à la révision enregistrée.
   - **Lire** : `status --wait S` puis `inspect --work --bar N` (attente bornée à 600 s). Quatre éléments distincts : `requested` (révision du fichier enregistré), `computing` (révision en calcul), `result` (dernier calcul terminé, réussi ou en échec, avec `relation` : `requested-revision` ou `earlier-revision`) et `last_good` (dernier résultat réussi, daté). Une valeur ou une erreur n'est présentée comme actuelle que si `fresh` est vrai ; sinon `inspect --work` ne donne aucune valeur actuelle, nomme les révisions et l'état réel (`wait.outcome` : `superseded` si une autre sauvegarde est survenue, `timeout`) et donne `last_good_values` étiquetées par leur run et leur date. Ne jamais présenter `last_good_values` comme le résultat de la révision demandée.
   - **Reprise et états particuliers** : `interrupted` (calcul interrompu, par Ctrl-C ou processus arrêté, sans résultat ; le suivi le recalcule à son prochain démarrage) ; `watch.stale` (`watch.pid` désigne un processus qui n'est plus le suivi de la séance : jamais signalé, le suivi est tenu pour arrêté) ; `session.relocated` (séance enregistrée dans un autre emplacement du workspace : les fichiers de CE workspace sont utilisés) ou refus nommé quand ses fichiers manquent ici (ouvrir une nouvelle séance) ; `next` → `compare-with-earlier-result` quand le résultat a été enregistré par une version antérieure, sans qualification : proposer la lecture côte à côte de `command` (fichiers seulement), uniquement si `comparability.comparable` est vrai ; sinon dire pourquoi aucune référence n'est comparable.
   - **Qualification** (`qualification`, calculée sur des résultats déjà obtenus, sans appel au moteur) : run de comparaison nommé (`compared_with`), `compare_runs` (compareRuns du runner ; INCONCLUSIVE expliqué dans `uncertain`), `comparability` (contrôle des deux rapports, sans programme : si `change` vaut `not-comparable`, rien n'est comparé entre les deux runs — ni facette ni divergence — et `comparability.explanation` nomme les runs et la raison), facettes modifiées (`values`, `signals`, `objects`, `styles`, plusieurs possibles ; `presentation-only` seulement pour des différences de style identifiées), `source` (`comment-only` garde chaînes, directives `//@` et indentation significatives), capacités avec `effective_gating`. `expectation_facts` met l'attente déclarée en regard des faits.
   - **Interprétation par Claude Code** : EXPECTED / UNEXPECTED / UNRESOLVED selon la demande et l'inventaire (spec §24.4.9) ; UNRESOLVED dès que `uncertain` n'est pas vide ou que les preuves ne tranchent pas. Dans une séance de test local, le jugement motivé s'enregistre par sortie avec `local-test judge --output … --verdict … --because …` et se relit avec `local-test judgements` (rattaché à l'attente, aux deux runs et à leurs révisions ; refusé avant le résultat). `local-test judgements --slug <produit>` relit les jugements d'un produit précis, depuis ses seuls fichiers, sans changer la séance active. Pour expliquer un jugement passé, c'est la seule source : s'appuyer sur ce qu'elle restitue et ne jamais lire la raison ou la note libre dans `judgements.json`, `expectations.json` ou leurs copies (règle complète : `pine-develop`). Une différence n'est ni une régression confirmée, ni une référence acceptée (`ACCEPTED_BEHAVIORAL_BASELINE` : décision explicite seulement), ni une validation TradingView ; aucune conclusion bloquante si une capacité utilisée n'est pas GATING + CURRENT ; aucune correction du Pine pour satisfaire PineTS.
   - `not_captured` dit ce qui n'est pas lisible.
5 ter. **Observation dans Vela, sur demande** : `local-test observe (--run-id <id> | --work) --bar N --series KEY [--timeout S]`. Une page d'observation figée sur le run déplace le curseur de Vela par des événements simulés et écrit dans le titre la valeur de l'**événement de curseur de Vela** (`CrosshairEvent.values`), le panneau et le texte du panneau de données ; PWS relit le titre (AppleScript, réglages inchangés). Réponse corrélée à la demande (`request`), au run, à la série, au panneau et à l'horodatage de la barre ; sinon « not observed » avec la raison (titre ancien, incomplet, cible différente, curseur hors du panneau, Vela non vérifié, délai). Restituer `vela_event_value`, `report_value`, `frame_value`, `equal_to_report` et leurs `sources`. C'est la valeur tenue par Vela, pas le rendu en pixels. Aucun calcul ; avec `--work`, refus si le résultat n'est pas celui de la révision enregistrée.
6. **Échec du calcul** : la page affiche l'erreur et le dernier graphique réussi, identifié comme tel ; `inspect --work` donne l'erreur seulement si elle appartient à la révision demandée, et `last_good` (run, révision, date) reste consultable.
7. **Historique** : « Ouvrir le graphique » d'un test passé → `local-test open --run-id <run_id> [--bar N]` (identique à `view --run-id`) : Vela dans le navigateur, page figée sur ce test (jamais de suivi) ; codes 4 refus de l'annexe, 7 Vela absent ; ouvrir, rouvrir, zoomer ou déplacer le curseur ne fait que consulter. Une annexe absente, altérée ou étrangère donne un refus explicite (code stable) sans recalcul ; le résultat numérique reste valable.
8. **Calcul ponctuel sans suivi**, seulement sur demande explicite : `local-test run --slug <slug> --dataset <path> [--graphics]` (« Préparer le graphique » n'est jamais présélectionné ; code 5 : calcul PASS mais graphique indisponible).

Aucun connecteur Vela n'est installé : `@luxalgo/vela-pinets` exécuterait PineTS une seconde fois dans le navigateur. Vela affiche les séries déjà calculées par l'adaptateur PWS (moteur de relecture `pws`, `tools/vela_view/page/pws-view.js`). La page ne fait que relire le rapport, l'annexe et la copie des données d'une exécution, après les contrôles du lecteur (`tools/pws_workspace/annex_reader.py`, contrat `READER_CONTRACT.md`), et affiche « Objets à l'état final ». Il n'existe plus de visualiseur de terminal (iTerm2, Terminal.app) ni de commande manuelle de secours.

## Expérience déclarée (EXPÉRIMENTAL) : comparer deux versions par régime

Quand le titulaire demande si une version de démonstration se comporte mieux qu'une autre selon le régime de marché (changements de signe en latéral, retard en tendance), passer par `local-test experiment`.

**Entrées.** `/pws → Recherche / laboratoire → Préparer une expérience → choix de l'expérience` (la définition `name` vient du nœud choisi) ou une question en langage naturel. Pour savoir quelles expériences existent ou lesquelles sont archivées : `python3 -m tools.pws_workspace local-test experiment list` (définitions avec question et budget, archives avec leur date et la première phrase de leur résumé ; aucun programme lancé). Le parcours de préparation s'arrête au plan présenté, en attente de la confirmation explicite du calcul par le titulaire : un choix dans le menu n'est jamais une confirmation. Avant le plan, le budget connu est celui de la définition (`budget_basis`) : ne jamais annoncer que des runs antérieurs seront réutilisés ni qu'ils existent ; seul `experiment plan` le vérifie (et refuse avec un budget révisé s'ils manquent).

**Relire une archive.** `/pws → Recherche / laboratoire → Relire une expérience archivée → choix de l'archive`, ou une demande (« relis l'expérience des deux clôtures ») : `local-test experiment archived --name <name> --experiment <experiment_id>` avec l'identifiant donné par le menu ou par `experiment list` (jamais deviné ; sans identifiant, la commande prend la plus récente archive de cette définition, à dire). Répondre selon le point 4 de la section `two-closes`.

**Profil d'accompagnement** (`assistance` de `session-status --json`) : Essential donne le statut de chaque hypothèse et la prochaine étape utile ; Adaptive la restitution ci-dessous ; Deep Engineering, en plus, les bougies, les cas défavorables et le budget détaillé (prévu, plafond, cellules réutilisées, compteurs). Le profil ne change ni le plan, ni le budget, ni la confirmation. Définitions disponibles : `ema-spread` (EMA 10/30 contre 20/60, séries simulées) et `two-closes` (signe du Spread EMA 10/30 contre la même avec deux clôtures consécutives du même côté de zéro ; voir la section suivante). Passer `--name <définition>` à chaque étape.

1. `python3 -m tools.pws_workspace local-test experiment plan --name ema-spread` fige le plan et ne calcule rien. Présenter `presentation` telle quelle (question, versions, séries, régime, mesures, moteur, budget), puis **attendre une confirmation explicite** : rien n'est lancé avant.
2. Après confirmation : `local-test experiment run --experiment <id> --confirm <token>`. Si le titulaire demande de limiter le nombre de calculs : `--max-runs N`. Pour reprendre : `local-test experiment run` seul ; seules les cellules manquantes sont calculées.
3. `local-test experiment status` puis `local-test experiment result` ne calculent rien. Répondre d'après `result` seulement, jamais en lisant les rapports bruts :
   - le bilan de développement, puis les séries réservées à part, avec `found_again` ;
   - les changements de signe et le retard présentés séparément ;
   - les cas laissés de côté (`series_left_out`), défavorables (`unfavourable_to_variant`), déjà orientés ou jamais confirmés ;
   - les compteurs (calculs PineTS, comparaisons Node) ;
   - la limite `limits`.
   Une conclusion ne vaut que pour ces séries simulées et ces réglages.
4. Une expérience déjà enregistrée se relit avec `status` puis `result`. N'en planifier une nouvelle que si le titulaire le demande.
5. **Restitution fidèle.** Chaque phrase de synthèse reprend un statut ou un verdict de `result`, sans le reformuler en un autre :
   - **`found_again` :**
     - `found_again` : même verdict en développement et sur les réservées ;
     - `not_found_again` : deux verdicts établis mais différents ;
     - `not_established` : l'un des deux n'a pas pu être mesuré (série déjà orientée, jamais confirmée ou laissée de côté).
     
     Ne jamais présenter `not_established` comme « non retrouvé » : dire « non établi » et donner la raison.
   - **Tendance, série par série et version par version :**
     - `confirmed` : retard au début et à la confirmation ;
     - `already_oriented` : déjà du bon signe au début de la tendance, depuis la bougie `oriented_since_bar`, sans retard mesuré ;
     - `never_confirmed` : aucune confirmation dans la fenêtre.
     
     Ne pas généraliser le verdict d'un scénario, qui est un total. Nommer les séries où la variante confirme plus tard (`variant_worse`), celles à égalité (`no_difference`) et celles non mesurées.
   - **Après confirmation :** `counter_trend_flips` compte les basculements contre la tendance après la confirmation, ou après les 10 premières bougies si le signal est déjà orienté. 0 se dit « aucune version n'est repassée contre la tendance après confirmation ».
   - **Pas de double négation sur un statut.** Par exemple, quand aucune série n'est `never_confirmed`, dire « aucune série n'est restée sans confirmation ».

## Expérience à hypothèses déclarées (EXPÉRIMENTAL) : `two-closes`

Pour la question « deux clôtures consécutives du même côté de zéro réduisent-elles les basculements en latéral, et quel retard en tendance ? », utiliser `local-test experiment … --name two-closes`. Les étapes sont celles de la section précédente, avec ces différences :

1. **Plan.** `plan --name two-closes` réutilise les sept runs de référence de G1, après les avoir vérifiés, et ne calcule rien. Présenter `presentation` telle quelle : règles de la variante, hypothèses, grille de verdicts, séries (S0-7 est un témoin), références réutilisées avec leurs `run_id`, budget, archive. Puis **attendre une confirmation explicite**.
   - Si le plan est refusé (`refused: reuse`), présenter les références non utilisables et `revised_budget_if_recomputed`, et s'arrêter : un recalcul de remplacement demande une nouvelle autorisation du titulaire.
2. **Calcul.** `run --name two-closes --experiment <id> --confirm <token>`, après confirmation seulement. Un échec d'exécution arrête la campagne (`stopped: execution-failed`) : le dire, sans relancer.
3. **Réponse.** Répondre d'après `result --name two-closes`, en reprenant `summary` et `hypotheses`, statut par statut, sans reformuler un statut en un autre :
   - **conclusion non vérifiée maintenant :** si `conclusion_basis` vaut `recorded_only` (un bilan ne concorde plus avec son fichier ou avec les rapports), le dire d'abord, comme la première phrase de `summary` : les statuts sont ceux qui ont été enregistrés ; `hypotheses.range.status_from_the_reports_now` donne celui des rapports actuels. Si `archive.pending` est présent, l'archive n'est pas encore écrite : elle est complétée par `run`, sans calcul.
   - **latéral :** le statut de l'hypothèse (`supported`, `refuted_on_reserved`, `not_established`), le verdict du développement et celui de la réserve, l'ampleur par série (basculements, pour 100 bougies, réduction relative). Le témoin S0-7 est donné à part, hors verdict. Aucun seuil d'utilité.
   - **tendance :** le développement et la réserve séparément, pour le premier passage et pour la séquence de dix bougies. Un « non mesurable » n'est jamais un « non retrouvé ». Si plus d'une bougie est mesurée en développement et que la réserve n'est pas mesurable, dire les deux faits.
   - **proposition « l'écart de start_lag ne dépasse pas une bougie » :** vérifiée, contre-exemple ou non mesurable, série par série. Tout contre-exemple est cité avec ses bougies.
   - **pour vérifier un cas :** citer les indices de bougies du résultat (`first_close_bar`, `second_close_bar`, premier passage, début et confirmation de la séquence).
   - **cas défavorables à la variante,** compteurs et limite `limits`.
4. **Archive.** À la fin de la campagne, le résultat est archivé dans `docs/research/experiments/two-closes/<id>/` (`result.archive`). Donner son identifiant. Pour l'expliquer plus tard : `local-test experiment archived --name two-closes --experiment <id>`. Cette commande ne lance aucun programme et n'a besoin ni du runtime ni des runs de G1. Répondre alors d'après `summary` et `hypotheses_status`, et signaler `ok`, le manifeste et `measures_follow_from_archived_values`. Si `status_basis` vaut `recorded_only`, l'archive ne passe pas sa vérification : le dire d'abord, comme la première phrase de `summary`.
5. **Aucune décision.** Un statut est le verdict des règles figées. Ne jamais enregistrer de décision (`decision propose` / `record`) d'adopter la variante, et ne jamais dire qu'elle est adoptée : cela revient au titulaire.

## Position passée d'un objet graphique (EXPÉRIMENTAL) : replay par préfixe

Pour une question comme « Où était la ligne à la clôture de la bougie N ? », utiliser `local-test replay`. Seule définition disponible : `moved-line`, une ligne de démonstration sur `lcg-7-500`.

1. Lire d'abord ce qui existe : `local-test replay status`, puis `local-test replay result`. Ces deux commandes ne calculent rien. Un replay terminé se relit ainsi, sans nouveau calcul. Pour un run ordinaire, `local-test objects --run-id <id>` donne les objets de son annexe vérifiée, mais seulement dans leur état final.
2. Un run ne conserve que l'état final de ses objets. Ne jamais en déduire la position à une bougie antérieure.
3. Si le calcul arrêté à la bougie N manque : `local-test replay plan --name moved-line --bar N` fige le plan sans rien calculer. Présenter `presentation` telle quelle, puis **attendre une confirmation explicite**.
4. Après confirmation : `local-test replay run --replay <id> --confirm <token>`.
5. Répondre d'après `result` seulement, sans lire les annexes ni les rapports bruts :
   - **la réponse :** `position_at_bar.status`. Si elle vaut `established_by_prefix`, donner les coordonnées de `at_bar.lines`, avec leur libellé (`at_bar.label`) et le run d'où elles viennent. Si elle vaut `not_established`, donner les raisons de `why` ;
   - **à distinguer :** `full_run.lines` est l'état final du run complet, jamais la réponse à la question ;
   - **la provenance :** citer `prefix_check` (les deux `run_id`, le jeu parent, le préfixe et sa plage, la révision du source, le moteur) et les compteurs ;
   - **la série témoin :** reprendre `witness_note`. L'égalité de la série témoin ne prouve pas que les objets étaient à ces positions dans le run complet ;
   - **la nature des coordonnées :** ce sont des données du moteur, non observées à l'écran, et le statut est EXPERIMENTAL.

## Quelle instruction a produit cette série ? (EXPÉRIMENTAL, lecture seule)

Pour une question comme « Quelle instruction de mon script a produit cette courbe ? » sur un run existant :

1. `python3 -m tools.pws_workspace local-test trace --run-id <id> --series <clé>`. La commande ne lance aucun programme. Elle lit le rapport, l'annexe vérifiée et la copie du source de CE run, jamais le script de travail.
2. Répondre d'après `status`, sans lire soi-même l'annexe ni la copie du source :
   - `established` : donner `call.line` et `call.text`, la révision (`run.revision_sha256`) et la base du lien (`basis`, un titre littéral unique) ;
   - `ambiguous` : donner les lignes de `candidates` et la raison (`why`). Les indices `hints` (ordre des appels `callsite`, nom ajouté par le moteur comme `#0` ou `Line#1`, couleur) expliquent l'ambiguïté. Ils ne servent jamais à choisir une ligne : ne pas dire non plus vers quelle ligne ils pencheraient, ni laquelle serait « probable ». Toutes les lignes de `candidates` restent à égalité ;
   - `unverifiable` : nommer la preuve manquante (`why`). Si `source_copy.restored` est présent, dire que la copie du source a été restaurée.
3. **Observation dans Vela, facultative et distincte.**
   - Si le titulaire parle d'une barre et qu'un relevé `observe` existe, ajouter `--bar N`, et `--observation <fichier>` si le relevé n'est pas dans le dossier du run.
   - Elle n'est rattachée (`observation.status` = `attached`) que si le relevé désigne le même run, la même série et la même barre.
   - Distinguer `vela_event_value`, la valeur de l'événement du curseur, de `datawindow_text`, le texte affiché dans la fenêtre de données. Dire qu'il s'agit d'une observation antérieure, non refaite.
   - Ne jamais ouvrir Safari pour cette question : le lien avec le source reste valable sans observation.

## Exécution

```bash
cd tools/pine_exec
node runner.mjs run --source <src.pine> --dataset <dataset.json> [--config cfg.json] --out <run.json>
node runner.mjs matrix --manifest <matrix.json> --out-dir <dir>       # matrice bornée explicite
node runner.mjs compare --a <run1.json> --b <run2.json>               # qualification de régression
```

Le runner applique lui-même l'environnement contrôlé (TZ=UTC, LANG=C, LC_ALL=C). `compare` exige des runs comparables (même dataset, configuration, version PineTS, fingerprint, schéma de normalisation, deux PASS) — sinon `PINETS_INCONCLUSIVE` ; il rend `PINETS_REGRESSION_UNCHANGED/CHANGED` avec les plots divergents. La fraîcheur de calibration de chaque run est DÉRIVÉE du triplet courant et de l'intégrité des artefacts de calibration : un environnement différent (autre machine, autre Node, adapter modifié) dégrade `CURRENT → STALE` pour ce run sans toucher `capability_status`.

- Datasets : locaux uniquement (synthétiques `datasets.mjs gen` ou snapshots importés avec provenance). Aucun fournisseur réseau.
- Sorties temporaires → `.claude/runtime/pine-local-test/` (gitignored). JAMAIS sous `validation/`.
- Artefacts durables (contrats, fixtures, baselines) → `scripts/<slug>/tests/behavioral/`, créés seulement quand ils ont une utilité durable.
- `node_modules` absent (worktree/checkout frais) → `npm ci --ignore-scripts` dans `tools/pine_exec` ; jamais un défaut du source Pine.

## Règles de gate (résumé)

- `effective_gating = capability_status == GATING ET calibration_status == CURRENT` — dérivé, jamais persisté. État courant : `tools/pine_exec/calibration/capabilities.json` (bootstrap : ZÉRO capability GATING — toute conclusion est non gating, à qualifier honnêtement).
- Closed-world : une conclusion ne peut être gating que si `unclassified_tokens` est vide ET toutes les `capabilities_used` matériellement nécessaires sont effectivement gating. Sinon → `PINETS_INCONCLUSIVE`/non gating.
- Axes jamais fusionnés : exécution (`PINETS_EXECUTION_PASS/FAIL`) ≠ observations (`PINETS_REGRESSION_UNCHANGED/CHANGED`, `PINETS_STABILITY_*`) ≠ qualification (`PINETS_EXPERIMENTAL/UNSUPPORTED/INCONCLUSIVE`). `PASS + REGRESSION_CHANGED` est une combinaison valide.
- Régression : classer `EXPECTED` / `UNEXPECTED` / `UNRESOLVED` contre l'objectif et l'inventaire d'impact (spec §24.4.9). `UNRESOLVED` → pas de correction spéculative.
- Frontière de correction (spec §24.4.8) : « Le code serait-il incorrect si PineTS n'existait pas ? » Non ou indéterminable → ne pas toucher au Pine ; qualifier le résultat.
- Baselines : contrat `ACCEPTED_BEHAVIORAL_BASELINE` (spec §24.4.10) — jamais automatique.
- Profondeur proportionnée (spec §24.4.12) : exécution seulement si l'inventaire d'impact ou le périmètre d'un audit la prévoit — smoke run pour une petite correction concernée, comparaison de régression pour un refactor neutre ; matrice bornée uniquement via workflow explicite, jamais par hook, jamais par défaut après une petite modification.
- Upgrade PineTS = maintenance explicite via `pine-tools` (`pinets check-update`, `pinets install <version> --yes`, `pinets rollback`) : jamais d'auto-upgrade ; les calibrations dépendantes passent STALE ; recalibration obligatoire et distincte (spec §24.4.2).
- Réévaluation après un `PINETS_EXECUTION_FAIL` : relancer une exécution locale lorsque l'une des conditions suivantes est vraie : la construction ayant provoqué le dernier échec a changé ou disparu ; la version pinée de PineTS, l'adapter (`executor_fingerprint`), le schéma de normalisation, la configuration d'exécution ou le dataset de référence ont changé ; une capability concernée par la modification est devenue gating ou sa calibration a changé ; la modification touche MTF, historique ou temps réel et une baseline comparable existe ; le titulaire le demande. Sinon, citer le run de référence et la construction bloquante dans l'artefact de suivi.
