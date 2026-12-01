# Rendu de référence du menu PWS

Support de la skill `pws`. La structure et les textes sont **générés** par `python3 -m tools.pws_workspace menu --json` (`tools/pws_workspace/menu.py`, catalogue `i18n.py`) ; ce document décrit le rendu attendu, il n'est pas une seconde source de la structure : un écart entre ce document et la sortie du tooling est un défaut à signaler, jamais à combler à la main. Libellés ci-dessous en français ; la langue configurée (`en`/`fr`) s'applique.

## Règles de rendu

- Au plus quatre options par écran ; `Suite…` ouvre l'écran suivant ; **`Retour` figure sur chaque écran sous le premier niveau** (écran continué : deux entrées + Suite… + Retour ; dernier écran : jusqu'à trois entrées + Retour). `Retour` et `Annuler` n'écrivent rien et ne lancent rien.
- Chaque option : un intitulé simple et une courte description de l'utilité ou de l'effet (une conséquence n'est précisée que si elle aide à choisir). Aucun nom de skill, de commande, d'argument, d'empreinte ni de référence au standard dans les textes visibles.
- Un réglage affiche d'abord sa valeur actuelle, puis les autres choix et « Conserver « … » (Retour) » (aucune écriture quand la valeur ne change pas).
- Bannière du menu (champ `banner` de `menu --json`, constante `MENU` de `tools/pws_workspace/banner.py`) : ASCII Art **fixe** représentant « PWS » (FIGlet Standard, 23 colonnes, 5 lignes, un seul bloc ; décision du titulaire du 2026-11-08, remplaçant pour `/pws` seulement l'ancien repli en texte brut ; texte « PWS » depuis sa décision du 2026-11-14, à la place de « Pine-WS »). Elle est transmise **dans le texte de la question du menu principal** : `banner.question` = les cinq lignes exactes, une ligne vide, la question localisée (« Que souhaitez-vous faire ? » / « What would you like to do? »), passé tel quel à AskUserQuestion (`header` = `title`), à l'ouverture et à chaque retour au menu principal seulement. Jamais en texte libre avant l'appel (le texte intermédiaire est réécrit par la couche de présentation de Claude Code, constat du 2026-11-08), jamais devant un sous-menu, une autre question, un résultat, une sortie JSON ni un hook ; aucune adaptation à la largeur, aucun redimensionnement (largeur fixe : aucune tenue dans toute fenêtre n'est promise ; le rendu des espaces de tête par le dialogue n'est établi que par l'observation du titulaire). Usage distinct : la sous-commande `python3 -m tools.pws_workspace banner` (terminal) conserve ses variantes adaptatives PINE-WORKSPACE — large 81, compacte 64 ou texte brut 14 colonnes selon la largeur mesurée à chaque affichage, marge de deux colonnes, rien sous 14 colonnes connues (`--json` : forme structurée). Le nom officiel du workspace reste inchangé dans la documentation, les chemins, les commandes et les métadonnées : « PWS » n'est que le texte de la bannière du menu, identique dans les deux langues.

## Premier niveau (≤ 4 entrées, selon l'état réel ; pas de Retour)

```text
PWS
├── Développement                     — action d'abord, script ensuite (Nouveau script et Importer sans script)
├── Recherche / laboratoire           — action d'abord, puis le script, l'expérience ou l'archive
├── Qualité / publication             (si ≥ 1 produit REGISTERED)
└── Maintenance / configuration
```

Quatre familles décidées par le titulaire le 2026-11-30 (lot J) ; elles remplacent « Travailler sur un script » et « Nouveau / importer ». Revue et audit approfondi sont rangés dans Qualité / publication, la recherche documentaire dans Recherche / laboratoire.

## Développement → action → script

```text
Écran 1 : Développer / corriger · Retrouver une décision ou un jugement · Suite… · Retour
Écran 2 : Documentation / tutoriel · Nouveau script · Importer un script · Retour
```
Puis le script : un seul REGISTERED → « Script : <slug> (<type>, <profil>) » affiché, options « Continuer avec ce script » · Retour ; plusieurs → « Choisir le script » (`script_screens` : au plus quatre options par écran, « Autres… » et Retour compris — deux scripts par écran continué, jusqu'à trois sur le dernier). Routes : `pine-develop`, `pine-history` (lecture seule : aucune séance, aucun calcul), `pine-docs`. Sans script prêt, seules restent « Nouveau script » et « Importer un script » (les entrées masquées sont dans `hidden` avec leur raison).

« Développer / corriger » propose le suivi adapté au changement (inventaire d'impact) ; une séance de test local ne s'ouvre que sur le choix des données par le titulaire.

Nouveau script → type (Indicateur / Stratégie / Bibliothèque) → profil → récapitulatif → Démarrer / Modifier / Annuler → `pine-new`. Importer un script → `pine-onboard` (les .pine UNREGISTERED et les produits non prêts sont proposés directement).

Écran profil (indicator / strategy) :
```text
├── FREE — source public, CC BY-NC-SA 4.0
├── FREE à source fermé — propriétaire, usage gratuit accordé
├── PRIVATE — propriétaire, usage personnel ou partage limité
└── COMMERCIAL — propriétaire, EULA configurable
```
Library : profil dérivé (FREE à source public, règle TradingView) — confirmation à deux options (Continuer / Retour). Le scanner rejette toute autre combinaison si elle est injectée autrement.

## Recherche / laboratoire

```text
Écran 1 : Recherche documentaire · Préparer une expérience · Relire une expérience archivée · Retour
```
- Recherche documentaire → le script → `pine-research`.
- Préparer une expérience → « Choisir l'expérience » (`experiment_screens` : libellé des deux versions, question en description, budget prévu et plafond) → `pine-local-test`, `local-test experiment plan --name <name>`. Le parcours s'arrête au plan : rien n'est calculé avant la confirmation explicite du titulaire.
- Relire une expérience archivée → « Choisir l'expérience archivée » (`archive_screens` : libellé et date d'archivage, première phrase du résumé archivé en description) → `pine-local-test`, `local-test experiment archived --name <name> --experiment <id>`. Aucun programme lancé ; l'identifiant vient du nœud choisi.
- Entrée masquée sans définition (`no_experiment`) ou sans archive (`no_archive`), avec sa raison dans `hidden`.

## Qualité / publication

```text
Écran 1 : Test local (PineTS) · Validation TradingView · Suite… · Retour
Écran 2 : Revue · Audit approfondi · Suite… · Retour
Écran 3 : Licence et conditions d'utilisation · Préparer une publication · Export GitHub · Retour
```
Chaque entrée demande ensuite le script (même règle que ci-dessus). Test local PineTS et validation TradingView restent deux couches distinctes (l'un ne vaut jamais l'autre). Revue et audit approfondi : sur demande explicite seulement, quel que soit le profil d'accompagnement. « Licence et conditions d'utilisation » (`pine-license`) : consulter, compléter, prévisualiser, puis enregistrer et générer sur choix explicite ; indépendant de la publication (aucun contrôle de release, aucune revue, ni PineTS ni TradingView). « Préparer une publication » ne publie rien ; les informations de licence ou de publication manquantes sont signalées et bloquent seulement la finalisation concernée. « Export GitHub » : consulter, préparer et prévisualiser sont toujours possibles ; l'envoi reste soumis à une autorisation explicite sur un plan précis.

## Maintenance / configuration

```text
Écran 1 : Diagnostic du workspace · État détaillé · Suite… · Retour
Écran 2 : Configuration · Outils et mises à jour · Archives et nettoyage · Retour
```

Outils et mises à jour (sous-menu généré, 2026-11-08) :
```text
Écran 1 : PineTS · Vela (graphique du navigateur) · Mettre à jour Pine-Workspace · Retour
```
« PineTS » → `pine-tools` ; « Vela (graphique du navigateur) » → `vela-tools` ; « Mettre à jour Pine-Workspace » → `pws-update` : des gestions distinctes dans le même sous-menu. L'entrée Vela n'apparaît que si l'installation contient le composant optionnel du graphique du navigateur (`vela_state` de `session-status` : `ready`, ou `no-deps` quand ses dépendances ne sont pas encore installées) ; sans ce composant (`absent`), l'écran se réduit à « PineTS · Mettre à jour Pine-Workspace · Retour ».

Configuration (sept réglages, trois écrans, Retour sur chacun) :
```text
Écran 1 : Langue · Profil d'accompagnement · Suite… · Retour
Écran 2 : Identité du titulaire · Profil par défaut · Suite… · Retour
Écran 3 : Mode TradingView · Destinations GitHub · Entretien au lancement · Retour
```

- Langue : valeur actuelle nommée (« Français » / « English », jamais le seul code) ; autre langue + « Conserver « Français » (Retour) ». Route : `config set language <code>`.
- Profil d'accompagnement : Essential / Adaptive (par défaut) / Deep Engineering, chaque choix avec sa description (`config set assistance_profile essential|adaptive|deep-engineering`). Il change ce que Claude Code explique et propose, jamais les budgets, les confirmations, les protections ni les règles TradingView ; une revue ou un audit reste soumis à une demande explicite.
- Identité du titulaire : nom et alias actuels ; modification saisie conversationnellement (`config set identity.copyright_holder "…"`, `identity.header_aliases …`).
- Profil par défaut : FREE / PRIVATE / COMMERCIAL (`config set identity.default_profile <profil>`).
- Mode TradingView : mode courant (configuration) ; l'autre mode + Conserver (Retour) ; mutation seulement sur choix explicite du titulaire via `python3 -m tools.pws_workspace tv-mode <mode>` ; `manual` reste le défaut, `chrome-experimental` reste explicitement optionnel.
- Destinations GitHub : liste actuelle (« aucune » le cas échéant) ; ajout ou retrait sur décision du titulaire (`github destination-add` / `destination-remove`), jamais automatiquement.
- Entretien au lancement : Activé / Désactivé (`config set maintenance.startup_cleanup true|false`).

## Écrans propres aux skills routées (mêmes règles de rendu)

- Licence et conditions d'utilisation → `pine-license` : écran d'état d'abord (profil et axes, titulaire des droits distinct de l'identité juridique du fournisseur, documents du profil et leur état, informations manquantes ou à confirmer, statut brouillon / complet), puis « Consulter le détail » · « Compléter les informations » · Suite… · Retour / « Prévisualiser un document » · « Enregistrer et générer » · Retour ; le dialogue de complément avance par groupes cohérents, affiche un récapitulatif et une confirmation groupée avant toute écriture ; Retour et Annuler abandonnent les changements non enregistrés.
- Outils et mises à jour → PineTS → `pine-tools` : écran d'état d'abord (état local, disponibilité d'une mise à jour seulement d'après une recherche datée, points de retour utilisables : manifeste vérifié sur le contenu sauvegardé), puis « Vérifier l'installation de PineTS » · « Rechercher une mise à jour » · Suite… · Retour / « Installer une version » · « Préparer une recalibration » · « Revenir à une version sauvegardée » (si un point utilisable existe) · Retour.
- Outils et mises à jour → Mettre à jour Pine-Workspace → `pws-update` : écran d'état d'abord (version installée et type d'installation — distribution ou amont de développement —, dernière recherche datée ou « non recherchée », migrations en attente, sauvegardes), puis « Rechercher une nouvelle version » · « Consulter les changements et limites » · Suite… · Retour / « Préparer depuis la release officielle » · « Préparer depuis un paquet local » · « Retour arrière » · Retour ; toute préparation se termine par un récapitulatif (versions, origine et provenance, changements, conflits, migrations possibles, sauvegardes, relance de Claude Code, non-atomicité) et une seule question « Appliquer / Annuler » ; rien n'est recherché au démarrage, rien n'est appliqué sans cette confirmation ; sur l'amont de développement, consultation seulement.
- Export GitHub → `pine-github` : « Consulter la connexion et les destinations » · « Préparer un export » · Suite… · Retour / « Comparer avec le dépôt » · « Envoyer vers GitHub » · « Gérer les destinations » · Retour.
- Archives et nettoyage → `pine-maintenance` : « Voir le plan d'entretien » · « Exécuter l'entretien » · Suite… · Retour / « Importer des archives » · « Consulter l'index des archives » · Retour ; l'import se déroule en étapes distinctes (plan, copie vérifiée, indexation) et la suppression du dossier source n'est jamais comprise dans le choix d'importer.
