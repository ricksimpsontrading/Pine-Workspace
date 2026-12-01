# SPDX-License-Identifier: Apache-2.0
"""Assistance profiles (J): how much Claude Code explains and proposes, never what is allowed.

Three profiles, chosen by the holder (`assistance_profile` in pws.config.json, default `adaptive`):

  essential         a short answer and the one next useful check; details only on request
  adaptive          explanations scaled to the change (the behaviour of the skills before profiles)
  deep-engineering  the detailed evidence and, for every check proposed, its cost, before it is run

A profile changes the presentation and the moment checks are suggested. It never changes a budget, a confirmation, a
protection, the TradingView rules or the verification levels: a review or an audit still needs an explicit request
of the holder (master §9.1), an experiment still stops at its plan, a session still starts only from the holder's
choice of script and data. `controls` is the cost of each check, as the tooling counts it; the skills quote it, they
never estimate it."""

PROFILES = ("essential", "adaptive", "deep-engineering")
DEFAULT = "adaptive"

LABELS = {"essential": "Essential", "adaptive": "Adaptive", "deep-engineering": "Deep Engineering"}

TEXT = {
    "essential": {
        "fr": {"desc": "Réponse courte et prochaine vérification utile ; le détail sur demande.",
               "presentation": "Une réponse courte : ce qui change ou ce qui est établi, puis la seule prochaine vérification utile (celle que l'outil désigne). Les chaînes de dépendances, les preuves détaillées et les coûts ne sont donnés que sur demande.",
               "timing": "Les vérifications sont proposées à la fin de l'étape, une seule à la fois."},
        "en": {"desc": "A short answer and the next useful check; details on request.",
               "presentation": "A short answer: what changes or what is established, then the one next useful check (the one the tooling names). Dependency chains, detailed evidence and costs only on request.",
               "timing": "Checks are proposed at the end of the step, one at a time."}},
    "adaptive": {
        "fr": {"desc": "Explications adaptées au changement (par défaut).",
               "presentation": "Des explications proportionnées au changement : brèves pour une petite correction, avec l'inventaire d'impact et ses raisons pour un changement de calcul ou structurel ; les écarts sont expliqués avec la barre et les valeurs que l'outil donne.",
               "timing": "Les vérifications sont proposées au fil de la séquence, quand l'inventaire d'impact les justifie."},
        "en": {"desc": "Explanations scaled to the change (default).",
               "presentation": "Explanations proportionate to the change: brief for a small fix, with the impact inventory and its reasons for a calculation or structural change; differences are explained with the bar and values the tooling gives.",
               "timing": "Checks are proposed along the sequence, when the impact inventory justifies them."}},
    "deep-engineering": {
        "fr": {"desc": "Preuves détaillées et coût de chaque contrôle proposé.",
               "presentation": "Les preuves détaillées : chaînes de définitions de l'inventaire, révisions et runs comparés, barres et valeurs, liens série → ligne, décisions et jugements liés aux symboles touchés, limites de chaque preuve. Chaque contrôle proposé est donné avec son coût, tel que l'outil le compte (calculs PineTS, comparaisons Node, navigateur, agent).",
               "timing": "Les contrôles sont proposés dès le plan, avant la modification, avec leur coût ; aucun n'est lancé sans l'accord habituel, et une revue ou un audit reste soumis à une demande explicite."},
        "en": {"desc": "Detailed evidence and the cost of every proposed check.",
               "presentation": "The detailed evidence: definition chains of the inventory, revisions and runs compared, bars and values, series-to-line links, decisions and judgements tied to the touched symbols, limits of every proof. Every proposed check is given with its cost, as the tooling counts it (PineTS calculations, Node comparisons, browser, agent).",
               "timing": "Checks are proposed from the plan on, before the modification, with their cost; none runs without the usual agreement, and a review or an audit still needs an explicit request."}},
}

INVARIANT = {
    "fr": "Le profil change la présentation et le moment des suggestions, jamais les règles : mêmes budgets, mêmes confirmations, mêmes protections, mêmes règles TradingView ; une revue ou un audit reste soumis à une demande explicite ; une consultation n'ouvre jamais de séance.",
    "en": "The profile changes the presentation and the moment of the suggestions, never the rules: same budgets, same confirmations, same protections, same TradingView rules; a review or an audit still needs an explicit request; a consultation never opens a session."}

# cost of each check as the tooling counts it (verified against the code: local_test.run is the only PineTS call;
# qualify.compare_runs is `node runner.mjs compare`, no engine import, made when a result is qualified)
CONTROLS = [
    {"id": "guard", "pinets": 0, "node": 0, "fr": "contrôles mécaniques du script", "en": "mechanical checks of the script"},
    {"id": "impact", "pinets": 0, "node": 0, "fr": "inventaire d'impact (analyse du source)", "en": "impact inventory (source analysis)"},
    {"id": "read", "pinets": 0, "node": 0, "fr": "lecture d'un résultat déjà calculé (état, barre, prochaine vérification, lien série → ligne)",
     "en": "reading a result already computed (state, bar, next check, series-to-line link)"},
    {"id": "recall", "pinets": 0, "node": 0, "fr": "retrouver une décision ou un jugement", "en": "recall a decision or a judgement"},
    {"id": "archived", "pinets": 0, "node": 0, "fr": "relire une expérience archivée", "en": "read an archived experiment"},
    {"id": "session", "pinets": "1 + 1 per save", "node": "1 per qualified result",
     "fr": "séance de suivi : un calcul au démarrage, puis un par sauvegarde stabilisée (comparaison Node sans moteur à chaque résultat)",
     "en": "follow-up session: one calculation at start, then one per stabilized save (Node comparison without engine for each result)"},
    {"id": "run", "pinets": 1, "node": 0, "fr": "calcul ponctuel, sans suivi", "en": "one-off calculation, no follow-up"},
    {"id": "chart", "pinets": 0, "node": 0, "browser": True, "fr": "graphique Vela d'un résultat déjà calculé (navigateur)",
     "en": "Vela chart of a result already computed (browser)"},
    {"id": "replay", "pinets": "budget of the plan", "node": 0, "confirmation": True,
     "fr": "position passée d'un objet : le plan donne le nombre de calculs, rien avant confirmation",
     "en": "past position of an object: the plan gives the number of calculations, nothing before confirmation"},
    {"id": "experiment", "pinets": "budget of the plan", "node": "budget of the plan", "confirmation": True,
     "fr": "expérience déclarée : budget prévu et plafond dans le plan, rien avant confirmation",
     "en": "declared experiment: planned budget and ceiling in the plan, nothing before confirmation"},
    {"id": "review", "pinets": 0, "node": 0, "agent": True, "explicit_request": True,
     "fr": "revue indépendante (agent à contexte frais), sur demande explicite seulement",
     "en": "independent review (fresh-context agent), on explicit request only"},
    {"id": "audit", "pinets": "announced in its scope", "node": 0, "agent": True, "explicit_request": True,
     "fr": "audit approfondi, périmètre annoncé avant exécution, sur demande explicite seulement",
     "en": "deep audit, scope announced before it runs, on explicit request only"},
    {"id": "tradingview", "pinets": 0, "node": 0, "holder": True,
     "fr": "validation TradingView, faite par le titulaire selon le mode configuré",
     "en": "TradingView validation, done by the holder in the configured mode"},
]


def normalize(value):
    return value if value in PROFILES else None


def guide(profile, lang, source="configured"):
    """The rules of one profile in the configured language, the invariant, and the cost of each check."""
    lang = lang if lang in ("fr", "en") else "en"
    p = normalize(profile) or DEFAULT
    t = TEXT[p][lang]
    return {"profile": p, "label": LABELS[p], "source": source if normalize(profile) else "default",
            "presentation": t["presentation"], "timing": t["timing"], "invariant": INVARIANT[lang],
            "controls": [dict({k: v for k, v in c.items() if k not in ("fr", "en")}, label=c[lang]) for c in CONTROLS]}
