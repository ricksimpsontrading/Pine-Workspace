---
name: pine-history
description: Retrouver une décision du titulaire ou un jugement de Claude Code sur un script onboardé, avec la preuve sur laquelle il repose — lecture seule, sans calcul, sans ouvrir ni modifier de séance. Utiliser pour toute question « qu'avions-nous décidé / jugé sur … », « pourquoi ce verdict », « quelle décision concerne ce paramètre, cette variable, ce symbole », avant une modification ou sans modification. Reprendre ensuite le développement relève de pine-develop, seulement à la demande du titulaire.
---

# Retrouver une décision ou un jugement (lecture seule)

Langue : répondre dans la langue configurée (`language` de `session-status --json`). Profil d'accompagnement : `assistance` de la même sortie (voir la fin).

Deux entrées, un seul parcours :
- `/pws → Développement → Retrouver une décision ou un jugement → choix du script` (route `pine-history`, `needs_script`) ;
- une question en langage naturel (« Qu'avions-nous décidé sur length dans ref-pane-rsi ? »).

Une consultation n'ouvre **jamais** de séance de modification et ne lance aucun calcul.

## 1. Ce qui est cherché

- **Script** : venant du menu, il est déjà choisi. Sinon, celui que nomme la question ; s'il manque ou est ambigu, les écrans de choix du script de `menu --json` (`single_script_label` / `continue_label`, ou `script_screens`).
- **Objet** : celui de la question. Venant du menu sans objet, demander en une question (AskUserQuestion, en-tête `headers.setting`) : « Un symbole du code (variable, paramètre, fonction) », « Un sujet de décision », « Tout l'historique du script », Retour. Le symbole ou le sujet se saisit ensuite librement.

## 2. Les seules commandes de cette consultation

| Question | Commande |
|---|---|
| Décisions liées à un symbole | `python3 -m tools.pws_workspace decision list --slug <produit> --symbol <nom>` |
| Décisions d'un sujet | `python3 -m tools.pws_workspace decision list --slug <produit> --subject <sujet>` |
| Tout l'historique des décisions | `python3 -m tools.pws_workspace decision list --slug <produit>` |
| Jugements (verdict, révision, preuves) | `python3 -m tools.pws_workspace local-test judgements --slug <produit>` |

Aucune autre commande : ni `local-test work`, `run`, `view`, `open`, `watch`, `expect`, `judge`, ni `decision propose` ou `record`, ni la skill `pine-develop`. Ne jamais lire directement `DECISIONS.md`, `judgements.json`, `session.json` ni les rapports de runs : la réponse vient de ce que les commandes restituent. Ces commandes ne démarrent aucun programme (`engine_invocations: 0`) ; `local-test judgements` indique que la séance active n'est pas modifiée (`active_session.unchanged_by_this_reading`).

## 3. Restitution fidèle

- **Aucune décision** : si `no_decision` est renseigné (ou `file` nul), dire qu'aucune décision n'est enregistrée pour ce produit. Avec `--symbol`, donner aussi `symbol.none_found` et sa portée (`symbol.scope`) : seules comptent les lignes du source citées par les jugements, jamais un mot du texte.
- **Le symbole dans le source actuel** (`symbol.in_registered_source`) est un fait du fichier enregistré aujourd'hui, à donner à part et tel quel : `present` (lignes qui le déclarent ou l'utilisent), `not-a-script-symbol` (le mot apparaît, mais le script ne le déclare pas : fonction intégrée ou nom d'argument), `absent` (il n'apparaît pas dans le code), avec la révision. Ce n'est jamais un lien avec une décision. Un symbole `absent` est dit absent, sans hypothèse sur un autre nom (ni « porte peut-être un autre nom », ni nom suggéré) ; chercher un autre nom seulement si le titulaire en donne un.
- **Une décision trouvée** : son identifiant, son statut (en vigueur, remplacée par, révoquée), la décision, sa raison et sa portée, les jugements sur lesquels elle repose et celui qui en limite la portée, leur révision, et ce qui reste vérifiable aujourd'hui (`evidence_now`). Pour un symbole : `linked` ou `ambiguous`, avec où et pourquoi le lien est établi (jugement, ligne citée, révision, déclaration visée). Distinguer une limite de portée d'une révocation.
- **Un jugement** : la sortie, le verdict, la révision (`historical.revision_sha256`), le motif structuré (`historical.basis`, `basis_reading`), les runs et les vérifications d'aujourd'hui (`check_now`).
- Un élément absent de la réponse (motif non structuré, preuve devenue invérifiable, texte libre retenu) est dit absent, jamais reconstitué. Un verdict de Claude Code n'est jamais présenté comme une décision du titulaire.

## 4. Après la réponse

Terminer par une ligne : reprendre le développement de ce produit est possible sur demande (`pine-develop`). Ne jamais l'engager soi-même, ni proposer d'enregistrer une décision au titulaire à partir de cette lecture.

## 5. Profil d'accompagnement

Le profil change la présentation, jamais les règles ci-dessus (`assistance.invariant`).
- **Essential** : l'état en une ou deux phrases (décision et statut, ou absence), la preuve en une ligne.
- **Adaptive** (par défaut) : la restitution complète de la section 3, proportionnée à ce qui est trouvé.
- **Deep Engineering** : en plus, chaque preuve détaillée (motif structuré, révisions complètes, lignes et déclarations, vérifications d'aujourd'hui une par une) et le coût de la consultation tel que l'outil le compte (`assistance.controls`, contrôle `recall` : aucun calcul).
