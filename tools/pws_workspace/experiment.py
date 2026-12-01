# SPDX-License-Identifier: Apache-2.0
"""A declared, paired and resumable local experiment (G1-G2, EXPERIMENTAL): two versions of a demonstration
indicator compared on the same synthetic series, scenario by scenario, with behavioural measures.

  plan    freezes everything before any computation, in .claude/runtime/experiments/<name>/<id>/: copies of the
          two sources and their SHA-256, the series (written once, from regime_series, outside the adapter), the
          engine identity, the regime rule, the measures, the budget and the order of the cells; the reserved
          series are written and sealed there too. A seed check records the seeds seen before the plan and that
          no generator state of a reserved series is shared with any other stream. Returns a confirmation token.
  run     computes the cells not yet done, in the plan's order, each attempt being ONE PineTS calculation through
          local_test.execute; `--confirm <token>` the first time. Stops at the ceiling of attempts, at --max-runs,
          or when the engine differs from the plan. Records the development result before any reserved cell is
          attempted, then the reserved result.
  status  what is done, failed, interrupted, altered or not computed, the budget and the counters.
  result  the recorded results, re-verified now from the reports.

status and result start no program. Every event is appended to ledger.jsonl (append-only): an attempt started
and not finished counts in the budget; a cell is done only if its report exists, its bytes are the recorded
ones, it is well formed and it matches the plan. PineTS calculations, Node comparisons (runner compare) and Node
identity calls (fingerprint) are counted apart.

The measures read the plotted output only (Spread) and the closes of the series; each Spread value is recomputed
in Python (EMA seeded with the SMA, the calibrated convention) and every count, bar index and status must be
equal when computed from the Python values. PineTS stays an EXPERIMENTAL local laboratory: nothing here is a
TradingView validation, a market or profitability conclusion."""
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import uuid
from fractions import Fraction
from pathlib import Path

from . import core, local_test, qualify, regime_series

PLAN_SCHEMA = "pws-experiment-plan-v1"
RESULT_SCHEMA = "pws-experiment-result-v1"
DEFINITION_SCHEMA = "pws-experiment-definition-v1"
LAB = Path(__file__).resolve().parent / "lab"
RUNTIME = Path(".claude/runtime/experiments")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

LIMITS = {
    "fr": ("Conclusion limitée aux séries simulées de ce plan et aux deux réglages testés (EMA 10/30 et 20/60). "
           "Les régimes sont connus par construction ; leur ampleur dépend de la dérive et des seuils choisis. "
           "Les capacités PineTS utilisées sont EXPERIMENTAL (aucune conclusion bloquante). "
           "Rien ici ne vaut pour un marché réel, une rentabilité ni une validation TradingView."),
    "en": ("Conclusion limited to the simulated series of this plan and to the two tested settings (EMA 10/30 and "
           "20/60). Regimes are known by construction; their size depends on the chosen drift and thresholds. "
           "The PineTS capabilities used are EXPERIMENTAL (no gating conclusion). Nothing here holds for a real "
           "market, a profitability or a TradingView validation."),
}


# ---------------------------------------------------------------- small helpers

def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def _sha_file(p):
    return _sha_bytes(Path(p).read_bytes())


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _write_json(path, obj):
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _append(d, event):
    event = dict(event, at=_now())
    with open(d / "ledger.jsonl", "a", encoding="utf-8") as f:
        f.write(_canon(event) + "\n")
        f.flush(); os.fsync(f.fileno())
    return event


def _events(d):
    out = []
    try:
        lines = (d / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            out.append({"event": "unreadable-line"})
    return out


def _node():
    return shutil.which("node") or "node"


def _node_call(root, args, timeout=120):
    """A Node program of the adapter that is NOT a PineTS calculation (compare, fingerprint)."""
    pe = Path(root) / "tools" / "pine_exec"
    return subprocess.run([_node(), *args], cwd=str(pe), capture_output=True, text=True, timeout=timeout)


def _bars_of(spec):
    return spec["bars"] if "bars" in spec else sum(s["bars"] for s in spec["segments"])


# ---------------------------------------------------------------- definition, seeds, engine

def definition(name):
    if not NAME_RE.match(name or ""):
        raise ValueError("invalid experiment name: %r" % name)
    p = LAB / name / "experiment.json"
    d = _read_json(p)
    if not isinstance(d, dict) or d.get("schema") != DEFINITION_SCHEMA:
        raise ValueError("no experiment definition named %r (%s)" % (name, ", ".join(sorted(x.name for x in LAB.iterdir() if (x / "experiment.json").is_file()))))
    return d


def seed_check(defn):
    """The seeds seen before the plan and, for each reserved series, whether its seed was used before and whether
    any generator state it consumes appears in another stream (plan series or earlier streams). A reserved seed
    that fails is replaced by the first seed (original + 1000, + 2000, ...) that passes; the replacement is
    recorded. Returns (check, {series id: seed})."""
    earlier = [(e["use"]["en"] if isinstance(e["use"], dict) else e["use"], s, e["draws"])
               for e in defn.get("seeds_seen_before_plan", []) for s in e["seeds"]]
    seen_seeds = {s for _, s, _ in earlier}
    seeds = {s["id"]: s["spec"]["seed"] for s in defn["series"]}
    draws = {s["id"]: regime_series.draws_per_series(_bars_of(s["spec"])) for s in defn["series"]}

    def states(seed, n):
        return {seed & regime_series.M32, *regime_series.stream_states(seed, n)}

    earlier_states = [(use, s, states(s, n)) for use, s, n in earlier]
    reserved = [s["id"] for s in defn["series"] if s["role"] == "reserved"]
    out = []
    for rid in reserved:
        original, seed, k = seeds[rid], seeds[rid], 0
        while True:
            mine = states(seed, draws[rid])
            shared = [{"stream": "%s seed %d" % (use, s)} for use, s, st in earlier_states if mine & st]
            shared += [{"stream": "plan series %s (seed %d)" % (oid, seeds[oid])} for oid in seeds
                       if oid != rid and mine & states(seeds[oid], draws[oid])]
            used = seed in seen_seeds
            if not used and not shared:
                break
            k += 1; seed = original + 1000 * k
        entry = {"series": rid, "seed": seed, "draws": draws[rid], "used_before_plan": False, "shares_state_with": []}
        if seed != original:
            entry["replaced"] = {"from": original, "why": "seed used before the plan or sharing a generator state"}
        seeds[rid] = seed
        out.append(entry)
    dev_seen = sorted(s["id"] for s in defn["series"] if s["role"] != "reserved" and s["spec"]["seed"] in seen_seeds)
    check = {"seen_before_plan": defn.get("seeds_seen_before_plan", []), "reserved": out,
             "development_series_seen_before_plan": dev_seen,
             "independent": True,
             "rule": "a reserved seed is kept only if it was not used before the plan and none of the generator states "
                     "it consumes (four draws per bar) appears in any other series of the plan or in the earlier streams"}
    return check, seeds


def engine_identity(root):
    """(identity, node call record). PineTS version from the installed package, executor fingerprint from the
    adapter's fingerprint CLI (one Node call, not a PineTS calculation), normalization schema from normalize.mjs."""
    pe = Path(root) / "tools" / "pine_exec"
    pkg = _read_json(pe / "node_modules" / "pinets" / "package.json") or {}
    m = re.search(r"NORMALIZATION_SCHEMA\s*=\s*'([^']+)'", (pe / "normalize.mjs").read_text(encoding="utf-8"))
    proc = _node_call(root, ["fingerprint.mjs"])
    try:
        fp = json.loads(proc.stdout)["executor_fingerprint"]
    except (ValueError, KeyError, TypeError):
        fp = None
    return ({"pinets_version": pkg.get("version"), "executor_fingerprint": fp,
             "normalization_schema": m.group(1) if m else None},
            {"event": "node_identity", "program": "fingerprint.mjs", "exit_code": proc.returncode})


# ---------------------------------------------------------------- plan

def _exp_root(root, name):
    return Path(root) / RUNTIME / name


def _locate(root, name, exp_id=None):
    base = _exp_root(root, name)
    if exp_id:
        if not re.fullmatch(r"[0-9TZ]+-[0-9a-f]{8}", exp_id):
            raise ValueError("invalid experiment id: %r" % exp_id)
        d = base / exp_id
        if not (d / "plan.json").is_file():
            raise ValueError("no experiment %s of %s" % (exp_id, name))
        return d
    found = sorted(p.parent for p in base.glob("*/plan.json"))
    if not found:
        raise ValueError("no experiment of %s yet: local-test experiment plan --name %s" % (name, name))
    return found[-1]


def _reused_ids(defn):
    ru = defn.get("reuse") or {}
    return {"%s:%s" % (sid, ru["version"]) for sid in ru.get("series", [])}


def _cells(defn):
    dev = [s for s in defn["series"] if s["role"] == "development"]
    res = [s for s in defn["series"] if s["role"] == "reserved"]
    reused = _reused_ids(defn)
    cells = []
    for s in dev:
        for v in ("reference", "variant"):
            c = {"id": "%s:%s" % (s["id"], v), "series": s["id"], "version": v, "phase": "development"}
            if c["id"] in reused:
                c["reused"] = True
            cells.append(c)
    for item in defn.get("determinism_repeats", []):
        sid, vs = (item, ("reference", "variant")) if isinstance(item, str) else (item["series"], item["versions"])
        for v in vs:
            cells.append({"id": "%s:%s:repeat" % (sid, v), "series": sid, "version": v, "phase": "determinism",
                          "repeats": "%s:%s" % (sid, v)})
    for s in res:
        for v in ("reference", "variant"):
            cells.append({"id": "%s:%s" % (s["id"], v), "series": s["id"], "version": v, "phase": "reserved"})
    return cells


def _reuse_check(root, defn, name, seeds, identity):
    """The runs the definition reuses (another experiment's recorded cells), each checked against its ledger, the
    versioned anchor list, the new plan's source and series, the engine now and the configuration. Returns
    (accepted [{cell, from_dir, provenance}], refused [{cell, reasons}], anchor info). Reads only."""
    ru = defn["reuse"]
    src = Path(root) / RUNTIME / ru["experiment"]
    anchor_p = Path(root) / ru["anchor"]
    anchor = {}
    if anchor_p.is_file():
        for line in anchor_p.read_text(encoding="utf-8").splitlines():
            parts = line.split("  ", 1)
            if len(parts) == 2:
                anchor[parts[1].strip()] = parts[0].strip()
    anchor_info = {"file": ru["anchor"], "sha256": _sha_file(anchor_p) if anchor_p.is_file() else None, "entries": len(anchor)}
    ev = _events(src) if src.is_dir() else []
    ver = defn["versions"][ru["version"]]
    src_sha = _sha_file(LAB / name / ver["file"])
    accepted, refused = [], []
    for sid in ru["series"]:
        cell = "%s:%s" % (sid, ru["version"])
        reasons = []
        spec = dict(next(s for s in defn["series"] if s["id"] == sid)["spec"], seed=seeds[sid])
        series_sha = regime_series.build(spec)[3]
        fin = [e for e in ev if e.get("event") in ("attempt_finished", "attempt_recovered") and e.get("cell") == cell and e.get("valid")]
        if not src.is_dir():
            reasons.append("the experiment %s is not in this workspace (%s)" % (ru["experiment"], RUNTIME / ru["experiment"]))
        elif not fin:
            reasons.append("no valid attempt of %s in the ledger of %s" % (cell, ru["experiment"]))
        if not anchor:
            reasons.append("the anchor list %s is missing or empty" % ru["anchor"])
        rep, run_dir = None, None
        if not reasons:
            e = fin[-1]
            run_dir = src / e["run_dir"]
            rel = "./%s/%s" % (src.name, e["run_dir"])
            for f in ("run.json", ver["file"], "dataset.json"):
                p_ = run_dir / f
                want = anchor.get("%s/%s" % (rel, f))
                if not p_.is_file():
                    reasons.append("%s missing" % f)
                elif want is None:
                    reasons.append("%s not in the anchor list" % f)
                elif _sha_file(p_) != want:
                    reasons.append("%s differs from the anchor list (SHA-256)" % f)
            if not reasons and _sha_file(run_dir / "run.json") != e.get("report_sha256"):
                reasons.append("run.json differs from the SHA-256 recorded in the ledger")
            rep = _read_json(run_dir / "run.json") if not reasons else None
            if rep is not None:
                reasons += [r.replace("_a:", ":") for r in qualify.report_reasons(rep, rep) if r.startswith("malformed_report_a")]
                if rep.get("execution_status") != "PINETS_EXECUTION_PASS":
                    reasons.append("execution status %s" % rep.get("execution_status"))
                if rep.get("source_sha256") != src_sha:
                    reasons.append("source differs from the plan's %s" % ru["version"])
                if rep.get("dataset_sha256") != series_sha:
                    reasons.append("series differs from the plan")
                for k in ("pinets_version", "executor_fingerprint", "normalization_schema"):
                    if rep.get(k) != identity[k]:
                        reasons.append("%s differs from the engine now" % k)
                if rep.get("configuration") != {}:
                    reasons.append("configuration differs")
        if reasons:
            refused.append({"cell": cell, "reasons": reasons})
        else:
            accepted.append({"cell": cell, "from_dir": run_dir,
                             "provenance": {"experiment": ru["experiment"], "cell": cell, "run_dir": e["run_dir"],
                                            "run_id": rep.get("run_id"), "report_sha256": e["report_sha256"],
                                            "attempt_finished_at": e.get("at"), "anchor": anchor_info["file"]}})
    return accepted, refused, anchor_info


def plan(root, name="ema-spread", lang="en"):
    root = Path(root)
    defn = definition(name)
    check, seeds = seed_check(defn)
    identity, node_ev = engine_identity(root)
    if not all(identity.values()):
        raise ValueError("engine identity unavailable (PineTS installed? `npm ci --ignore-scripts` in tools/pine_exec): %s" % identity)
    cells = _cells(defn)
    computed = [c for c in cells if not c.get("reused")]
    if len(computed) != defn["budget"]["planned"] or defn["budget"]["ceiling"] < len(computed):
        raise ValueError("the definition's budget does not match its cells (%d cells)" % len(computed))
    accepted, anchor_info = [], None
    if defn.get("reuse"):
        accepted, refused, anchor_info = _reuse_check(root, defn, name, seeds, identity)
        if refused:
            k = len(refused)
            return {"ok": False, "refused": "reuse", "pinets_calculations": 0, "node_calls": {"identity": 1, "compare": 0},
                    "references_not_usable": refused, "anchor": anchor_info,
                    "revised_budget_if_recomputed": {"planned": defn["budget"]["planned"] + k, "ceiling": defn["budget"]["ceiling"] + k},
                    "note": "no plan was written and nothing was computed; recomputing these references needs a new "
                            "authorisation of the holder with the revised budget"}
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    d = _exp_root(root, name) / ("%s-%s" % (stamp, uuid.uuid4().hex[:8]))
    (d / "sources").mkdir(parents=True); (d / "series").mkdir(); (d / "cells").mkdir()
    versions = {}
    for v, info in defn["versions"].items():
        dst = d / "sources" / info["file"]
        shutil.copyfile(LAB / name / info["file"], dst)
        versions[v] = {"label": info["label"], "file": "sources/" + info["file"], "sha256": _sha_file(dst)}
        for k in ("fast", "slow", "label_en", "output", "independent"):
            if k in info:
                versions[v][k] = info[k]
    series = []
    for s in defn["series"]:
        spec = dict(s["spec"], seed=seeds[s["id"]])
        desc, bars, text, sha = regime_series.build(spec)
        f = d / "series" / ("%s.json" % s["id"])
        f.write_text(text, encoding="utf-8")
        series.append({"id": s["id"], "scenario": s["scenario"], "role": s["role"], "measure": s["measure"],
                       "expected_regime": s.get("expected_regime"), "seed": spec["seed"], "bars": len(bars),
                       "generator": spec["generator"], "spec": spec, "file": "series/%s.json" % s["id"], "sha256": sha,
                       "regimes_by_construction": desc.get("regimes_by_construction"),
                       "sealed": s["role"] == "reserved"})
    reused_dirs = {}
    for a in accepted:
        c = next(x for x in cells if x["id"] == a["cell"])
        c["reused"] = a["provenance"]
        reused_dirs[a["cell"]] = a["from_dir"]
    p = {"schema": PLAN_SCHEMA, "experiment_id": d.name, "name": name, "created_at": _now(),
         "question": defn["question"], "versions": versions, "output": defn["output"],
         "independent_formula": defn["independent_formula"], "series": series, "scenarios": defn["scenarios"],
         "seed_check": check, "regime_rule": defn["regime_rule"], "measures": defn["measures"],
         "tolerance": defn["tolerance"], "engine": identity, "configuration": {}, "budget": defn["budget"],
         "cells": cells,
         "order": "development pairs (reference then variant of each series), then the determinism repeats; the "
                  "development result is recorded; then the reserved pairs; then the reserved result"}
    for k in ("hypotheses", "verdict_rules", "variant_rules", "archive", "stop_on_execution_failure"):
        if k in defn:
            p[k] = defn[k]
    if defn.get("reuse"):
        p["reuse"] = dict(defn["reuse"], anchor_sha256=anchor_info["sha256"], cells=[a["provenance"] for a in accepted])
        p["order"] = ("reused reference cells are copied at plan time (no calculation); then the variant development "
                      "cells, then the determinism repeat; the development result is recorded; then the reserved pairs "
                      "(reference then variant); then the reserved result and the archive")
    _write_json(d / "plan.json", p)
    token = uuid.uuid4().hex[:12]
    _append(d, node_ev)
    _append(d, {"event": "plan_recorded", "plan_sha256": _sha_file(d / "plan.json"),
                "confirmation_token_sha256": _sha_bytes(token.encode())})
    for cid, src_dir in reused_dirs.items():
        cell = next(x for x in cells if x["id"] == cid)
        dst = _cell_dir(d, cell) / "reused"
        shutil.copytree(src_dir, dst)
        _append(d, {"event": "cell_reused", "cell": cid, "run_dir": str(dst.relative_to(d)),
                    "report_sha256": _sha_file(dst / "run.json"), "run_id": cell["reused"]["run_id"],
                    "from": cell["reused"]["experiment"]})
    return {"ok": True, "experiment_id": d.name, "experiment_dir": str(d), "token": token,
            "presentation": presentation(p, lang), "pinets_calculations": 0, "node_calls": {"identity": 1, "compare": 0},
            "next": "show `presentation` to the holder as is and wait for an explicit confirmation; then "
                    "local-test experiment run --experiment %s --confirm %s" % (d.name, token)}


def presentation(p, lang="en"):
    if p.get("hypotheses"):
        return _presentation_hypotheses(p, lang)
    fr = lang == "fr"
    v = p["versions"]
    lines = [("Question : " if fr else "Question: ") + p["question"]["fr" if fr else "en"], ""]
    lines.append(("Versions (même sortie « %s », signal = signe du %s) :" if fr else "Versions (same output '%s', signal = sign of %s):")
                 % (p["output"], p["output"]))
    for k in ("reference", "variant"):
        lines.append("  - %s %s (source %s)" % ("référence" if fr and k == "reference" else "variante" if fr else k,
                                               v[k]["label"], v[k]["sha256"][:12]))
    lines.append("")
    lines.append("Séries (les deux versions sur les mêmes bougies, même moteur, configuration {}) :" if fr else
                 "Series (both versions on the same candles, same engine, configuration {}):")
    for sc in ("S0", "S1", "S2", "S3"):
        dev = [s for s in p["series"] if s["scenario"] == sc and s["role"] == "development"]
        lines.append("  - %s %s : %s" % (sc, p["scenarios"][sc]["fr" if fr else "en"],
                                         ", ".join("%s (graine %d, %d bougies, %s)" % (s["id"], s["seed"], s["bars"], s["sha256"][:12])
                                                   if fr else "%s (seed %d, %d bars, %s)" % (s["id"], s["seed"], s["bars"], s["sha256"][:12])
                                                   for s in dev)))
    res = [s for s in p["series"] if s["role"] == "reserved"]
    lines.append(("  - Réservées, scellées, calculées seulement après l'enregistrement du bilan de développement : " if fr else
                  "  - Reserved, sealed, computed only after the development result is recorded: ")
                 + ", ".join("%s (%s %d, %s)" % (s["id"], "graine" if fr else "seed", s["seed"], s["sha256"][:12]) for s in res))
    sc = p["seed_check"]
    lines.append(("    Graines réservées : inutilisées avant le plan, aucun état du générateur partagé avec une autre série ni avec l'étude de faisabilité (%s)." if fr else
                  "    Reserved seeds: unused before the plan, no generator state shared with another series or the feasibility study (%s).")
                 % "; ".join("%s : %s" % (e["use"]["fr" if fr else "en"] if isinstance(e["use"], dict) else e["use"],
                                         ", ".join(map(str, e["seeds"]))) for e in sc["seen_before_plan"]))
    if sc["development_series_seen_before_plan"]:
        lines.append(("    Séries de développement dont la graine a servi avant le plan (faisabilité ou choix des paramètres ; permis pour le développement) : %s." if fr else
                      "    Development series whose seed was used before the plan (feasibility or parameter choice; allowed for development): %s.")
                     % ", ".join(sc["development_series_seen_before_plan"]))
    for e in sc["reserved"]:
        if e.get("replaced"):
            lines.append(("    %s : graine %d remplacée par %d." if fr else "    %s: seed %d replaced by %d.") % (e["series"], e["replaced"]["from"], e["seed"]))
    r, m = p["regime_rule"], p["measures"]
    lines += ["",
              ("Régime : efficacité sur les %d dernières bougies ; latéral ≤ %.2f, tendance ≥ %.2f, sinon ambigu (exclu, compté). Une étiquette par bougie : un basculement n'est jamais compté deux fois." if fr else
               "Regime: efficiency over the last %d bars; range <= %.2f, trend >= %.2f, otherwise ambiguous (excluded, counted). One label per bar: a flip is never counted twice.")
              % (r["window"], r["range_max"], r["trend_min"]) if not fr else
              ("Régime : efficacité sur les %d dernières bougies ; latéral ≤ %s, tendance ≥ %s, sinon ambigu (exclu, compté). Une étiquette par bougie : un basculement n'est jamais compté deux fois."
               % (r["window"], ("%.2f" % r["range_max"]).replace(".", ","), ("%.2f" % r["trend_min"]).replace(".", ","))),
              ("Mesures (rien avant la bougie %d) :" if fr else "Measures (nothing before bar %d):") % m["warm_up_bars"],
              ("  - latéral (S0, S1) : changements de signe pour 100 bougies admissibles, mêmes bougies pour les deux versions ; un zéro garde le signe précédent, une valeur absente coupe la chaîne." if fr else
               "  - range (S0, S1): sign changes per 100 admissible bars, same bars for both versions; a zero keeps the previous sign, an absent value breaks the chain."),
              ("  - tendance (S2, S3) : depuis la bougie %d, début de la première séquence de %d bougies du bon signe et bougie de confirmation ; « déjà orienté » et « jamais confirmé » rapportés à part, sans retard ; à part, les basculements contre la tendance après la confirmation." if fr else
               "  - trend (S2, S3): from bar %d, start of the first run of %d bars of the right sign and its confirmation bar; 'already oriented' and 'never confirmed' reported apart, without a lag; apart, the counter-trend flips after the confirmation.")
              % (m["trend_onset_bar"], m["confirm_bars"]),
              ("  - vérification : chaque valeur recalculée en Python (tolérance absolue %g), comptes et indices identiques exigés." if fr else
               "  - check: every value recomputed in Python (absolute tolerance %g), counts and indices must be identical.") % p["tolerance"]["spread_abs"],
              "",
              ("Moteur figé : PineTS %s, empreinte de l'adaptateur %s, schéma %s." if fr else "Frozen engine: PineTS %s, adapter fingerprint %s, schema %s.")
              % (p["engine"]["pinets_version"], p["engine"]["executor_fingerprint"][:12], p["engine"]["normalization_schema"]),
              ("Budget : %d calculs PineTS prévus (%d de développement, %d répétitions de déterminisme, %d sur les séries réservées) ; plafond absolu %d tentatives, échecs et reprises compris." if fr else
               "Budget: %d PineTS calculations planned (%d development, %d determinism repeats, %d on the reserved series); absolute ceiling %d attempts, failures and resumes included.")
              % (len(p["cells"]), sum(c["phase"] == "development" for c in p["cells"]), sum(c["phase"] == "determinism" for c in p["cells"]),
                 sum(c["phase"] == "reserved" for c in p["cells"]), p["budget"]["ceiling"]),
              ("Rien n'est calculé avant votre confirmation." if fr else "Nothing is computed before your confirmation.")]
    return "\n".join(lines)


# ---------------------------------------------------------------- state of an experiment

def _load(d):
    p = _read_json(d / "plan.json")
    ev = _events(d)
    rec = [e for e in ev if e.get("event") == "plan_recorded"]
    problems = []
    if not isinstance(p, dict) or p.get("schema") != PLAN_SCHEMA:
        problems.append("plan unreadable")
    elif not rec or _sha_file(d / "plan.json") != rec[0].get("plan_sha256"):
        problems.append("plan.json differs from the plan recorded in the ledger")
    return p, ev, problems


def _version_sha(p, v):
    return p["versions"][v]["sha256"]


def _series(p, sid):
    return next(s for s in p["series"] if s["id"] == sid)


def _report_check(p, cell, rep):
    """Reasons why a report cannot stand for this cell of the plan ([] = it can)."""
    reasons = [r.replace("_a:", ":") for r in qualify.report_reasons(rep, rep) if r.startswith("malformed_report_a")]
    if reasons:
        return reasons
    s = _series(p, cell["series"])
    if rep.get("source_sha256") != _version_sha(p, cell["version"]):
        reasons.append("source differs from the plan")
    if rep.get("dataset_sha256") != s["sha256"]:
        reasons.append("series differs from the plan")
    for k in ("pinets_version", "executor_fingerprint", "normalization_schema"):
        if rep.get(k) != p["engine"][k]:
            reasons.append("%s differs from the plan" % k)
    if rep.get("configuration") != {}:
        reasons.append("configuration differs from the plan")
    return reasons


def _cell_dir(d, cell):
    return d / "cells" / cell["id"].replace(":", "__")


def cell_state(d, p, ev, cell):
    """{state, attempts, run_dir, report_sha256, run_id, reasons}. state: done | failed | altered | interrupted |
    invalid | planned. A reused cell (copied at plan time from another experiment) is never computed."""
    if cell.get("reused"):
        out = {"cell": cell["id"], "phase": cell["phase"], "attempts": 0, "state": "planned", "reasons": [], "reused": True}
        e = next((x for x in ev if x.get("event") == "cell_reused" and x.get("cell") == cell["id"]), None)
        if e is None:
            out.update(state="altered", reasons=["the reused report was not recorded"]); return out
        rd = d / e["run_dir"]; rj = rd / "run.json"
        if not rj.is_file() or _sha_file(rj) != e["report_sha256"] or e["report_sha256"] != cell["reused"]["report_sha256"]:
            out.update(state="altered", reasons=["the reused report differs from the one recorded (SHA-256)"], run_dir=str(rd)); return out
        rep = _read_json(rj)
        reasons = _report_check(p, cell, rep)
        if reasons:
            out.update(state="altered", reasons=reasons, run_dir=str(rd)); return out
        out.update(state="done" if rep.get("execution_status") == "PINETS_EXECUTION_PASS" else "failed", run_dir=str(rd),
                   report_sha256=e["report_sha256"], run_id=rep.get("run_id"), execution_status=rep.get("execution_status"),
                   error=rep.get("error"))
        return out
    started = [e for e in ev if e.get("event") == "attempt_started" and e.get("cell") == cell["id"]]
    settled = {e["attempt"]: e for e in ev if e.get("event") in ("attempt_finished", "attempt_recovered", "attempt_abandoned")
               and e.get("cell") == cell["id"]}
    out = {"cell": cell["id"], "phase": cell["phase"], "attempts": len(started), "state": "planned", "reasons": []}
    for e in sorted(settled.values(), key=lambda x: x["attempt"]):
        if not e.get("valid"):
            out.update(state="invalid", reasons=e.get("reasons") or []); continue
        rd = d / e["run_dir"]
        rj = rd / "run.json"
        if not rj.is_file():
            out.update(state="altered", reasons=["the recorded report is missing"], run_dir=str(rd)); return out
        if _sha_file(rj) != e["report_sha256"]:
            out.update(state="altered", reasons=["the report differs from the one recorded (SHA-256)"], run_dir=str(rd)); return out
        rep = _read_json(rj)
        reasons = _report_check(p, cell, rep)
        if reasons:
            out.update(state="altered", reasons=reasons, run_dir=str(rd)); return out
        out.update(state="done" if rep.get("execution_status") == "PINETS_EXECUTION_PASS" else "failed",
                   run_dir=str(rd), report_sha256=e["report_sha256"], run_id=rep.get("run_id"),
                   execution_status=rep.get("execution_status"), error=rep.get("error"))
        return out
    if len(started) > len(settled):
        out.update(state="interrupted", reasons=["an attempt was started and never finished"])
    return out


def _counters(ev):
    out = {"pinets_attempts": sum(e.get("event") == "attempt_started" for e in ev),
           "pinets_attempts_by_phase": {ph: sum(e.get("event") == "attempt_started" and e.get("phase") == ph for e in ev)
                                        for ph in ("development", "determinism", "reserved")},
           "node_compare": sum(e.get("event") == "node_compare" for e in ev),
           "node_identity": sum(e.get("event") == "node_identity" for e in ev)}
    reused = sum(e.get("event") == "cell_reused" for e in ev)
    if reused:
        out["reused_cells_without_calculation"] = reused
    return out


def _recorded(ev, kind):
    r = [e for e in ev if e.get("event") == kind]
    return r[-1] if r else None


def status(root, name="ema-spread", exp_id=None, lang="en"):
    d = _locate(root, name, exp_id)
    p, ev, problems = _load(d)
    if problems:
        return {"ok": False, "experiment_id": d.name, "problems": problems, "pinets_calculations": 0}
    cells = [cell_state(d, p, ev, c) for c in p["cells"]]
    by = {}
    for c in cells:
        by.setdefault(c["phase"], {}).setdefault(c["state"], []).append(c["cell"])
    cnt = _counters(ev)
    stops = [e for e in ev if e.get("event") in ("run_stopped", "engine_differs", "attempt_interrupted")]
    dev_rec, res_rec = _recorded(ev, "development_result_recorded"), _recorded(ev, "reserved_result_recorded")
    remaining = [c["cell"] for c in cells if c["state"] in ("planned", "interrupted", "invalid")]
    return {"ok": True, "experiment_id": d.name, "experiment_dir": str(d),
            "confirmed": any(e.get("event") == "confirmed" for e in ev),
            "cells": cells, "by_phase": by, "remaining": remaining,
            "budget": {"planned": sum(not c.get("reused") for c in p["cells"]), "ceiling": p["budget"]["ceiling"], "attempts_used": cnt["pinets_attempts"],
                       "attempts_left": max(0, p["budget"]["ceiling"] - cnt["pinets_attempts"])},
            "counters": cnt, "stops": stops[-5:],
            "development_result_recorded": dev_rec, "reserved_result_recorded": res_rec,
            "pinets_calculations": 0,
            "reading": _status_reading(cells, cnt, p, dev_rec, res_rec, remaining, lang)}


def _status_reading(cells, cnt, p, dev_rec, res_rec, remaining, lang):
    fr = lang == "fr"
    done = sum(c["state"] == "done" for c in cells)
    s = ("%d cellule(s) sur %d terminées ; %d tentative(s) PineTS sur un plafond de %d ; %d comparaison(s) Node, %d appel(s) d'identité Node." if fr else
         "%d of %d cell(s) done; %d PineTS attempt(s) out of a ceiling of %d; %d Node comparison(s), %d Node identity call(s).") % (
        done, len(cells), cnt["pinets_attempts"], p["budget"]["ceiling"], cnt["node_compare"], cnt["node_identity"])
    other = [c for c in cells if c["state"] in ("failed", "altered", "interrupted", "invalid")]
    if other:
        s += (" À signaler : " if fr else " To report: ") + "; ".join("%s %s" % (c["cell"], c["state"]) for c in other) + "."
    s += (" Bilan de développement %s ; bilan réservé %s." if fr else " Development result %s; reserved result %s.") % (
        ("enregistré" if dev_rec else "non enregistré") if fr else ("recorded" if dev_rec else "not recorded"),
        ("enregistré" if res_rec else "non enregistré") if fr else ("recorded" if res_rec else "not recorded"))
    if remaining:
        s += (" Reste à calculer : %s (reprise : local-test experiment run)." if fr else " Left to compute: %s (resume: local-test experiment run).") % ", ".join(remaining)
    return s


# ---------------------------------------------------------------- run

class _Lock:
    """One `run` at a time on a folder: an exclusive advisory lock (flock, core.file_lock) on run.lock, refused at
    once when another process holds it. The system releases it when its holder ends, however it ends, so the content
    of a run.lock left behind (empty, naming a process of another user or a reused process number) never matters.
    The file is left in place: removing it would let two runs lock two different files."""

    def __init__(self, d):
        self.path = d / "run.lock"
        self._held = None

    def __enter__(self):
        held = core.file_lock(self.path, timeout=0)
        try:
            held.__enter__()
        except TimeoutError:
            raise ValueError("another `experiment run` is in progress on %s" % self.path.parent.name) from None
        self._held = held
        return self

    def __exit__(self, *a):
        held, self._held = self._held, None
        return held.__exit__(*a)


def _attempt_dir(cell_dir, attempts):
    """(number, folder) of the next attempt of a cell, created empty: numbered after the recorded attempts and after
    any attempt folder already there (one left by a process stopped before its start was recorded is kept as is,
    never reused)."""
    left = [int(m.group(1)) for m in (re.fullmatch(r"a(\d+)", x.name) for x in cell_dir.iterdir()) if m] if cell_dir.is_dir() else []
    n = max([attempts] + left) + 1
    rd = cell_dir / ("a%d" % n)
    rd.mkdir(parents=True)
    return n, rd


def _compare(root, d, ev, kind, a_cell, b_cell, sa, sb):
    """One runner comparison (Node, not PineTS) of two done cells, recorded once."""
    if any(e.get("event") == "node_compare" and e.get("a") == a_cell and e.get("b") == b_cell for e in ev):
        return None
    proc = _node_call(root, ["runner.mjs", "compare", "--a", str(Path(sa["run_dir"]) / "run.json"),
                             "--b", str(Path(sb["run_dir"]) / "run.json")])
    try:
        verdict = json.loads(proc.stdout)
    except ValueError:
        verdict = {"status": "compare-unavailable", "exit_code": proc.returncode}
    e = _append(d, {"event": "node_compare", "kind": kind, "a": a_cell, "b": b_cell,
                    "status": verdict.get("status"), "comparable": verdict.get("comparable"),
                    "reasons": verdict.get("reasons") or [], "changed": verdict.get("changed") or []})
    ev.append(e)
    return e


def _pairs(p):
    out = []
    for s in p["series"]:
        out.append(("pair", "%s:reference" % s["id"], "%s:variant" % s["id"]))
    for c in p["cells"]:
        if c["phase"] == "determinism":
            out.append(("determinism", c["repeats"], c["id"]))
    return out


def _do_compares(root, d, p, ev):
    states = {c["id"]: cell_state(d, p, ev, c) for c in p["cells"]}
    for kind, a, b in _pairs(p):
        if states[a]["state"] == "done" and states[b]["state"] == "done":
            _compare(root, d, ev, kind, a, b, states[a], states[b])


def run(root, name="ema-spread", exp_id=None, confirm=None, max_runs=None, lang="en"):
    root = Path(root)
    d = _locate(root, name, exp_id)
    with _Lock(d):
        p, ev, problems = _load(d)
        if problems:
            return {"ok": False, "experiment_id": d.name, "problems": problems, "pinets_calculations": 0}
        if not any(e.get("event") == "confirmed" for e in ev):
            rec = _recorded(ev, "plan_recorded")
            if not confirm or _sha_bytes(confirm.encode()) != rec.get("confirmation_token_sha256"):
                return {"ok": False, "experiment_id": d.name, "pinets_calculations": 0,
                        "error": "not confirmed: show the plan (local-test experiment plan) and run with --confirm <token> "
                                 "after the holder's explicit confirmation"}
            ev.append(_append(d, {"event": "confirmed"}))
        # an attempt left unfinished by a stopped process: its report is kept if it stands, else the cell is redone
        for e in [x for x in ev if x.get("event") == "attempt_started"]:
            if not any(x.get("event") in ("attempt_finished", "attempt_recovered", "attempt_abandoned")
                       and x.get("cell") == e["cell"] and x.get("attempt") == e["attempt"] for x in ev):
                cell = next(c for c in p["cells"] if c["id"] == e["cell"])
                rj = d / e["run_dir"] / "run.json"
                rep = _read_json(rj) if rj.is_file() else None
                reasons = _report_check(p, cell, rep) if rep else ["no report"]
                if not reasons:
                    ev.append(_append(d, {"event": "attempt_recovered", "cell": cell["id"], "attempt": e["attempt"],
                                          "run_dir": e["run_dir"], "valid": True, "report_sha256": _sha_file(rj),
                                          "run_id": rep.get("run_id"), "execution_status": rep.get("execution_status")}))
                else:
                    ev.append(_append(d, {"event": "attempt_abandoned", "cell": cell["id"], "attempt": e["attempt"],
                                          "valid": False, "reasons": reasons}))
        identity, node_ev = engine_identity(root)
        ev.append(_append(d, node_ev))
        if identity != p["engine"]:
            ev.append(_append(d, {"event": "engine_differs", "now": identity, "plan": p["engine"]}))
            return {"ok": False, "experiment_id": d.name, "pinets_calculations": 0,
                    "error": "the engine differs from the plan: no cell is computed and none is mixed with the plan's "
                             "(now %s, plan %s)" % (identity, p["engine"]), "status": status(root, name, d.name, lang)}
        new, stop, retry_later = 0, None, []
        _do_compares(root, d, p, ev)
        for phase_group in (("development", "determinism"), ("reserved",)):
            if phase_group == ("reserved",) and not _recorded(ev, "development_result_recorded"):
                break
            for cell in [c for c in p["cells"] if c["phase"] in phase_group]:
                st = cell_state(d, p, ev, cell)
                if st["state"] in ("done", "failed", "altered") or cell["id"] in retry_later:
                    continue
                if _counters(ev)["pinets_attempts"] >= p["budget"]["ceiling"]:
                    stop = "ceiling"; break
                if max_runs is not None and new >= max_runs:
                    stop = "max-runs"; break
                n, rd = _attempt_dir(_cell_dir(d, cell), st["attempts"])
                rel = str(rd.relative_to(d))
                ev.append(_append(d, {"event": "attempt_started", "cell": cell["id"], "phase": cell["phase"],
                                      "attempt": n, "run_dir": rel}))
                s = _series(p, cell["series"])
                try:
                    proc, rep, _ = local_test.execute(root, rd, d / p["versions"][cell["version"]]["file"], d / s["file"])
                    code, err = proc.returncode, proc.stderr.strip()[-300:]
                except KeyboardInterrupt:
                    ev.append(_append(d, {"event": "attempt_interrupted", "cell": cell["id"], "attempt": n}))
                    raise
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    rep, code, err = {}, None, str(exc)[:300]
                new += 1
                rj = rd / "run.json"
                reasons = _report_check(p, cell, rep) if rep else ["no report (runner exit %s): %s" % (code, err)]
                ev.append(_append(d, {"event": "attempt_finished", "cell": cell["id"], "phase": cell["phase"], "attempt": n,
                                      "run_dir": rel, "valid": not reasons, "reasons": reasons,
                                      "report_sha256": _sha_file(rj) if rj.is_file() else None,
                                      "run_id": rep.get("run_id"), "execution_status": rep.get("execution_status"),
                                      "runner_exit_code": code}))
                if reasons:
                    retry_later.append(cell["id"])         # retried by a later `run`, never twice in one
                _do_compares(root, d, p, ev)
                if (p.get("stop_on_execution_failure") and not reasons
                        and rep.get("execution_status") != "PINETS_EXECUTION_PASS"):
                    stop = "execution-failed"; break       # the same failure is not paid for again on the next cells
            if retry_later and not stop:
                stop = "invalid-attempts"
            if stop == "max-runs":
                break
            kind = "development_result_recorded" if phase_group != ("reserved",) else "reserved_result_recorded"
            if not _recorded(ev, kind):
                states = [cell_state(d, p, ev, c) for c in p["cells"] if c["phase"] in phase_group]
                settled = all(x["state"] in ("done", "failed", "altered") for x in states)
                if settled or _counters(ev)["pinets_attempts"] >= p["budget"]["ceiling"]:
                    phase = "development" if kind.startswith("development") else "reserved"
                    res = _phase_result(d, p, ev, phase, lang)
                    f = d / ("%s-result.json" % phase)
                    _write_json(f, res)
                    ev.append(_append(d, {"event": kind, "file": f.name, "sha256": _sha_file(f)}))
            # the archive follows the recorded reserved result; one left unfinished by a stopped run is completed here
            if (phase_group == ("reserved",) and p.get("archive") and _recorded(ev, "reserved_result_recorded")
                    and not _recorded(ev, "archived")):
                a = archive(root, d, p, ev)
                ev.append(_append(d, dict(a, event="archived")))
            if stop:
                break
        if stop:
            ev.append(_append(d, {"event": "run_stopped", "reason": stop, "new_pinets_attempts": new,
                                  "cells_without_a_valid_report": retry_later}))
        st = status(root, name, d.name, lang)
        return {"ok": True, "experiment_id": d.name, "stopped": stop, "new_pinets_attempts": new,
                "cells_without_a_valid_report": retry_later,
                "pinets_calculations": new, "status": st}


# ---------------------------------------------------------------- measures

def ema_sma_seed(values, length):
    alpha, out, e = 2.0 / (length + 1), [], None
    for i, v in enumerate(values):
        if i < length - 1:
            out.append(None); continue
        e = sum(values[i - length + 1:i + 1]) / length if e is None else alpha * v + (1 - alpha) * e
        out.append(e)
    return out


def independent_spread(closes, fast, slow):
    a, b = ema_sma_seed(closes, fast), ema_sma_seed(closes, slow)
    return [None if x is None or y is None else x - y for x, y in zip(a, b)]


def signs(values):
    return [None if v is None else (1 if v > 0 else -1 if v < 0 else 0) for v in values]


def carried(sg):
    out, prev = [], None
    for s in sg:
        if s is None:
            out.append(None); prev = None
        elif s == 0:
            prev = prev if prev is not None else 0; out.append(prev)
        else:
            prev = s; out.append(s)
    return out


def flip_at(c, i):
    return i >= 1 and c[i - 1] not in (None, 0) and c[i] not in (None, 0) and c[i] != c[i - 1]


def regime_labels(closes_cents, rule):
    w, lo, hi = rule["window"], Fraction(str(rule["range_max"])), Fraction(str(rule["trend_min"]))
    out = []
    for i in range(len(closes_cents)):
        if i < w:
            out.append(None); continue
        net = abs(closes_cents[i] - closes_cents[i - w])
        path = sum(abs(closes_cents[k] - closes_cents[k - 1]) for k in range(i - w + 1, i + 1))
        er = Fraction(net, path) if path else Fraction(0)
        out.append("range" if er <= lo else "trend" if er >= hi else "ambiguous")
    return out


def _construction(s, i):
    for r in s.get("regimes_by_construction") or []:
        if r["from"] <= i <= r["to"]:
            return r
    return None


def measure_flips(s, closes_cents, values, p):
    """values: {'reference': [...], 'variant': [...]}. Same admissible bars for both versions."""
    m, labels = p["measures"], regime_labels(closes_cents, p["regime_rule"])
    n, ws = len(closes_cents), m["warm_up_bars"]
    car = {v: carried(signs(values[v])) for v in values}
    excluded = {"not_range_by_rule": 0, "ambiguous_by_rule": 0, "not_range_by_construction": 0, "absent_value": 0}
    adm = []
    for i in range(ws, n):
        if s.get("regimes_by_construction") and (_construction(s, i) or {}).get("kind") != "range":
            excluded["not_range_by_construction"] += 1; continue
        if labels[i] == "ambiguous":
            excluded["ambiguous_by_rule"] += 1; continue
        if labels[i] != "range":
            excluded["not_range_by_rule"] += 1; continue
        if any(car[v][i - 1] is None or car[v][i] is None for v in car):
            excluded["absent_value"] += 1; continue
        adm.append(i)
    window = n - ws
    share = len([i for i in range(ws, n) if labels[i] == "range"]) / window if window else 0
    out = {"measure": "flips", "window": [ws, n - 1], "admissible_bars": len(adm), "excluded": excluded,
           "range_share_by_rule": round(share, 4),
           "regime_ambiguous": bool(s.get("expected_regime") == "range" and share < m["min_regime_share"]) or not adm}
    for v in car:
        fb = [i for i in adm if flip_at(car[v], i)]
        out[v] = {"flips": len(fb), "per_100_bars": round(100 * len(fb) / len(adm), 4) if adm else None, "flip_bars": fb}
    return out


def measure_lag(s, closes_cents, values, p):
    m, labels = p["measures"], regime_labels(closes_cents, p["regime_rule"])
    n, cb = len(closes_cents), m["confirm_bars"]
    trend = next(r for r in s["regimes_by_construction"] if r["kind"] == "trend")
    T, dirn = trend["from"], 1 if trend["direction"] == "up" else -1
    chk = [i for i in range(T + p["regime_rule"]["window"], n)]
    share = sum(labels[i] == "trend" for i in chk) / len(chk) if chk else 0
    out = {"measure": "lag", "onset_bar": T, "direction": trend["direction"], "confirm_bars": cb,
           "trend_share_by_rule": round(share, 4), "regime_ambiguous": share < m["min_regime_share"]}
    for v, vals in values.items():
        sg, car = signs(vals), carried(signs(vals))
        r = {}
        if T >= 1 and sg[T - 1] == dirn and T + cb - 1 < n and all(sg[k] == dirn for k in range(T, T + cb)):
            b = T - 1
            while b - 1 >= 0 and sg[b - 1] == dirn:
                b -= 1
            r = {"status": "already_oriented", "oriented_since_bar": b, "start_lag": None, "confirmation_lag": None}
        else:
            k = next((k for k in range(T, n - cb + 1) if all(sg[j] == dirn for j in range(k, k + cb))), None)
            r = ({"status": "confirmed", "start_bar": k, "confirmation_bar": k + cb - 1, "start_lag": k - T,
                  "confirmation_lag": k + cb - 1 - T} if k is not None else
                 {"status": "never_confirmed", "last_bar_checked": n - 1, "start_lag": None, "confirmation_lag": None})
        # false reversals once the trend direction is held: flips after the confirmation bar (after T+cb-1 when
        # already oriented); the expected turn into the trend is not one of them; never confirmed: not measured
        frm = r["confirmation_bar"] + 1 if r["status"] == "confirmed" else T + cb if r["status"] == "already_oriented" else None
        fb = None if frm is None else [i for i in range(frm, n) if flip_at(car, i)]
        r["counter_trend_flips"] = None if fb is None else len(fb)
        r["counter_trend_flip_bars"] = fb
        r["counter_trend_window"] = None if frm is None else [frm, n - 1]
        out[v] = r
    return out


def _values(rep, output):
    pts = ((rep.get("normalized") or {}).get("plots") or {}).get(output)
    return None if not isinstance(pts, list) else [pt.get("v") if isinstance(pt, dict) else None for pt in pts]


def _series_data(d, s):
    ds = _read_json(d / s["file"]) or {}
    return [b["c"] for b in ds.get("bars") or []], (ds.get("descriptor") or {}).get("price_scale") or 100


def _pair_result(d, p, ev, s, states):
    """Measure of one series (both versions) with its checks, or why it is left out."""
    a, b = states["%s:reference" % s["id"]], states["%s:variant" % s["id"]]
    out = {"series": s["id"], "scenario": s["scenario"], "role": s["role"], "seed": s["seed"]}
    missing = [x for x in (a, b) if x["state"] != "done"]
    if missing:
        kinds = {x["state"] for x in missing}
        out["left_out"] = ("altered" if "altered" in kinds else "failed" if "failed" in kinds else "incomplete")
        out["why"] = ["%s: %s%s" % (x["cell"], x["state"], (" (%s)" % "; ".join(x["reasons"])) if x.get("reasons") else "") for x in missing]
        return out
    ra, rb = _read_json(Path(a["run_dir"]) / "run.json"), _read_json(Path(b["run_dir"]) / "run.json")
    reasons = qualify.report_reasons(ra, rb)
    cmp_ = next((e for e in ev if e.get("event") == "node_compare" and e.get("a") == a["cell"] and e.get("b") == b["cell"]), None)
    if cmp_ is None:
        reasons.append("runner comparison not recorded")
    elif cmp_.get("status") == "PINETS_INCONCLUSIVE":
        reasons += ["runner: %s" % r for r in cmp_.get("reasons") or ["inconclusive"]]
    if reasons:
        out.update(left_out="incomparable", why=reasons); return out
    closes, scale = _series_data(d, s)
    vals = {"reference": _values(ra, _output(p, "reference")), "variant": _values(rb, _output(p, "variant"))}
    if any(v is None or len(v) != len(closes) for v in vals.values()):
        out.update(left_out="incomparable", why=["output %s missing or not one value per bar" % (
            p["output"] or "/".join(_output(p, v) for v in ("reference", "variant")))]); return out
    out.update(_measure_values(p, s, closes, scale, vals))
    return out


def _output(p, v):
    return p["versions"][v].get("output") or p["output"]


def _independent(p, v, fl):
    """(values, kind, spread) recomputed in Python for version v: the EMA spread, or the two-closes State."""
    ind = p["versions"][v].get("independent") or {"kind": "ema_spread", "fast": p["versions"][v]["fast"], "slow": p["versions"][v]["slow"]}
    sp = independent_spread(fl, ind["fast"], ind["slow"])
    return (sp if ind["kind"] == "ema_spread" else two_closes_state(sp)), ind["kind"], sp


def _measure_values(p, s, closes, scale, vals):
    """Measures of one series from the output values of both versions, with the independent Python check (shared by
    the result, computed from the reports, and by the archive, computed from the archived values)."""
    out = {}
    tol = p["tolerance"]["spread_abs"]
    fl = [c / scale for c in closes]
    py, kinds, spreads = {}, {}, {}
    for v in vals:
        py[v], kinds[v], spreads[v] = _independent(p, v, fl)
    check = {}
    for v in vals:
        exact = kinds[v] != "ema_spread"
        bad = [i for i, (x, y) in enumerate(zip(vals[v], py[v])) if (x is None) != (y is None)
               or (x is not None and (x != y if exact else abs(x - y) > tol))]
        fragile = [i for i, y in enumerate(spreads[v]) if i >= p["measures"]["warm_up_bars"] - 1 and y is not None and abs(y) <= tol]
        check[v] = {"values_outside_tolerance": len(bad), "first_bars_outside": bad[:5], "fragile_sign_bars": fragile,
                    "max_abs_gap": max([abs(x - y) for x, y in zip(vals[v], py[v]) if x is not None and y is not None] or [0])}
        if exact:
            check[v]["exact_equality_required"] = True
    fn = measure_flips if s["measure"] == "flips" else measure_lag
    got, ref = fn(s, closes, vals, p), fn(s, closes, py, p)
    out["measure"] = got
    verified = got == ref and all(c["values_outside_tolerance"] == 0 for c in check.values())
    out["independent_check"] = {"tolerance_abs": tol, "values": check, "measures_identical": got == ref, "verified": verified}
    if p.get("hypotheses"):
        tc = measure_two_closes(s, closes, vals["reference"], vals["variant"], p, got)
        tc_py = measure_two_closes(s, closes, py["reference"], py["variant"], p, ref)
        rc = tc["rule_check"]
        ok = tc == tc_py and rc["state_from_reference_sides_equal"] and not rc["acceptances_violating_two_closes"]
        out["two_closes"] = tc
        out["independent_check"]["two_closes_identical_from_python"] = tc == tc_py
        out["independent_check"]["verified"] = verified = verified and ok
    if any(c["fragile_sign_bars"] for c in check.values()):
        out["fragile"] = True
    if not verified:
        out["left_out"] = "not_verified"; out["why"] = ["the Python recomputation disagrees (see independent_check)"]
    elif got.get("regime_ambiguous"):
        out["left_out"] = "regime_ambiguous"; out["why"] = ["the rule does not carry the expected regime on enough bars"]
    return out


# ---------------------------------------------------------------- two closes (variant rules of the definition)

def _side(v):
    return 0 if v is None or v == 0 else (1 if v > 0 else -1)


def two_closes_state(spread):
    """State of the variant: 0 (no position) until the first acceptance; at bar i the state takes the side of bar i
    when bars i-1 and i are on that side (a zero or an absent value has no side) and it differs from the state."""
    state, prev, out = 0, 0, []
    for v in spread:
        sd = _side(v)
        if sd != 0 and sd == prev and sd != state:
            state = sd
        prev = sd
        out.append(state)
    return out


def _as_state(values):
    return [None if v is None else (int(v) if v == int(v) else v) for v in values]


def acceptances(state):
    """Every acceptance of a state series: bar, kind (first_position from 0, change between +1 and -1), first and
    second close bars."""
    out, prev = [], 0
    for i, sv in enumerate(state):
        if sv not in (None, 0) and sv != prev:
            out.append({"bar": i, "kind": "first_position" if prev in (0, None) else "change", "from": prev, "to": sv,
                        "first_close_bar": i - 1, "second_close_bar": i})
        prev = sv
    return out


def measure_two_closes(s, closes_cents, spread_ref, state_values, p, lag_or_flips):
    """Checks of the two-closes rule and the three trend measures. spread_ref: the reference's Spread values;
    state_values: the variant's State; lag_or_flips: the G1 measure of the same values."""
    st = _as_state(state_values)
    acc = acceptances(st)
    sides = [_side(v) for v in spread_ref]
    viol = [a["bar"] for a in acc if not (a["bar"] >= 1 and sides[a["bar"] - 1] == sides[a["bar"]] == a["to"])]
    n, ws = len(closes_cents), p["measures"]["warm_up_bars"]
    first = next((a for a in acc if a["kind"] == "first_position"), None)
    out = {"rule_check": {"state_from_reference_sides_equal": two_closes_state(spread_ref) == st,
                          "acceptances_violating_two_closes": viol, "acceptances": len(acc)},
           "first_position": first}
    if s["measure"] == "flips":
        out["changes_in_window"] = [{"first_close_bar": a["first_close_bar"], "second_close_bar": a["second_close_bar"], "to": a["to"]}
                                    for a in acc if a["kind"] == "change" and ws <= a["bar"] < n]
        return out
    trend = next(r for r in s["regimes_by_construction"] if r["kind"] == "trend")
    T, dirn = trend["from"], 1 if trend["direction"] == "up" else -1
    fp = {}
    for v, sig in (("reference", sides), ("variant", st)):
        k = next((i for i in range(T, n) if sig[i] == dirn), None)
        fp[v] = {"bar": k, "lag": None if k is None else k - T, "pointing_before_onset": T >= 1 and sig[T - 1] == dirn}
    mr, mv = lag_or_flips["reference"], lag_or_flips["variant"]
    both = mr["status"] == "confirmed" and mv["status"] == "confirmed"
    dstart = mv["start_lag"] - mr["start_lag"] if both else None
    out["trend"] = {
        "onset_bar": T, "direction": trend["direction"],
        "accepted_after_onset": [dict(a, with_trend=a["to"] == dirn) for a in acc if a["bar"] >= T],
        "first_passage": fp,
        "first_passage_difference": (fp["variant"]["lag"] - fp["reference"]["lag"]) if None not in (fp["variant"]["lag"], fp["reference"]["lag"]) else None,
        "run": {v: {k: m.get(k) for k in ("status", "start_bar", "confirmation_bar", "start_lag", "confirmation_lag", "oriented_since_bar")}
                for v, m in (("reference", mr), ("variant", mv))},
        "start_lag_difference": dstart,
        "confirmation_lag_difference": (mv["confirmation_lag"] - mr["confirmation_lag"]) if both else None,
        "start_lag_proposition": ("holds" if dstart <= 1 else "counterexample") if both else "not_measurable"}
    return out


def _verdict(ref, var, lower_is_better=True):
    if ref is None or var is None:
        return "not_established"
    if var == ref:
        return "no_difference"
    return "variant_better" if (var < ref) == lower_is_better else "variant_worse"


def _scenario(sc, rows, kind):
    inc = [r for r in rows if not r.get("left_out")]
    out = {"scenario": sc, "series_included": [r["series"] for r in inc],
           "series_left_out": [{"series": r["series"], "left_out": r["left_out"], "why": r.get("why")} for r in rows if r.get("left_out")]}
    if not rows:
        return out
    if kind == "flips":
        adm = sum(r["measure"]["admissible_bars"] for r in inc)
        tot = {v: sum(r["measure"][v]["flips"] for r in inc) for v in ("reference", "variant")}
        rate = {v: round(100 * tot[v] / adm, 4) if adm else None for v in tot}
        out["flips"] = {"admissible_bars": adm, "flips": tot, "per_100_bars": rate,
                        "verdict": _verdict(rate["reference"], rate["variant"]),
                        "by_series": [{"series": r["series"], "admissible_bars": r["measure"]["admissible_bars"],
                                       "reference": r["measure"]["reference"]["per_100_bars"], "variant": r["measure"]["variant"]["per_100_bars"],
                                       "verdict": _verdict(r["measure"]["reference"]["per_100_bars"], r["measure"]["variant"]["per_100_bars"])} for r in inc]}
        out["unfavourable_to_variant"] = [x["series"] for x in out["flips"]["by_series"] if x["verdict"] == "variant_worse"]
    else:
        by = []
        for r in inc:
            mr, mv = r["measure"]["reference"], r["measure"]["variant"]
            by.append({"series": r["series"], "reference": {k: mr[k] for k in ("status", "start_lag", "confirmation_lag")},
                       "variant": {k: mv[k] for k in ("status", "start_lag", "confirmation_lag")},
                       "start_lag_verdict": _verdict(mr["start_lag"], mv["start_lag"]),
                       "confirmation_lag_verdict": _verdict(mr["confirmation_lag"], mv["confirmation_lag"]),
                       "counter_trend_flips": {"reference": mr["counter_trend_flips"], "variant": mv["counter_trend_flips"],
                                               "verdict": _verdict(mr["counter_trend_flips"], mv["counter_trend_flips"])}})
        both = [x for x in by if x["reference"]["status"] == "confirmed" and x["variant"]["status"] == "confirmed"]
        diff = sum(x["variant"]["confirmation_lag"] - x["reference"]["confirmation_lag"] for x in both) if both else None
        sdiff = sum(x["variant"]["start_lag"] - x["reference"]["start_lag"] for x in both) if both else None
        out["lag"] = {"by_series": by, "series_with_both_confirmed": [x["series"] for x in both],
                      "not_measured": [{"series": x["series"], "version": v, "status": x[v]["status"]} for x in by
                                       for v in ("reference", "variant") if x[v]["status"] != "confirmed"],
                      "confirmation_lag_total_difference": diff, "start_lag_total_difference": sdiff,
                      "verdict": "not_established" if diff is None else "no_difference" if diff == 0 else
                                 "variant_better" if diff < 0 else "variant_worse"}
        ok = [x for x in by if None not in (x["counter_trend_flips"]["reference"], x["counter_trend_flips"]["variant"])]
        ft = {v: sum(x["counter_trend_flips"][v] for x in ok) for v in ("reference", "variant")}
        out["counter_trend_flips"] = {"flips": ft, "series": [x["series"] for x in ok],
                                      "verdict": _verdict(ft["reference"], ft["variant"]) if ok else "not_established"}
        out["unfavourable_to_variant"] = sorted({x["series"] for x in by if "variant_worse" in (x["confirmation_lag_verdict"], x["start_lag_verdict"])})
    return out


def _phase_result(d, p, ev, phase, lang="en"):
    states = {c["id"]: cell_state(d, p, ev, c) for c in p["cells"]}
    role = "development" if phase == "development" else "reserved"
    rows = [_pair_result(d, p, ev, s, states) for s in p["series"] if s["role"] == role]
    kinds = {s["scenario"]: s["measure"] for s in p["series"]}
    scen = {sc: _scenario(sc, [r for r in rows if r["scenario"] == sc], kinds[sc]) for sc in sorted({r["scenario"] for r in rows})}
    phases = ("development", "determinism") if phase == "development" else ("reserved",)
    in_phase = {c["id"] for c in p["cells"] if c["phase"] in phases}
    res = {"schema": RESULT_SCHEMA, "experiment_id": d.name, "phase": phase, "series": rows, "scenarios": scen,
           "cells": {c: {k: v for k, v in s.items() if k in ("state", "attempts", "report_sha256", "run_id", "reasons")}
                     for c, s in states.items() if c in in_phase}}
    if phase == "development":
        det = []
        for kind, a, b in _pairs(p):
            if kind != "determinism":
                continue
            sa, sb = states[a], states[b]
            cmp_ = next((e for e in ev if e.get("event") == "node_compare" and e.get("a") == a and e.get("b") == b), None)
            if sa["state"] != "done" or sb["state"] != "done":
                det.append({"cell": b, "deterministic": None, "why": "not both done"}); continue
            pa = (_read_json(Path(sa["run_dir"]) / "run.json") or {}).get("normalized_payload_sha256")
            pb = (_read_json(Path(sb["run_dir"]) / "run.json") or {}).get("normalized_payload_sha256")
            det.append({"cell": b, "repeats": a, "same_payload": pa == pb, "runner": (cmp_ or {}).get("status"),
                        "deterministic": pa == pb and (cmp_ or {}).get("status") == "PINETS_REGRESSION_UNCHANGED"})
        res["determinism"] = det
    if p.get("hypotheses"):
        res["two_closes"] = _two_closes_phase(p, rows, phase)
    return res


# ---------------------------------------------------------------- verdicts of a declared hypothesis (two closes)

def _range_row(sid, r, control=False):
    base = {"series": sid}
    if control:
        base["control"] = True
    if r is None or r.get("left_out") or not (r.get("measure") or {}).get("admissible_bars"):
        why = (r or {}).get("why") or ([(r or {}).get("left_out")] if (r or {}).get("left_out") else ["no row" if r is None else "no admissible bar"])
        return dict(base, outcome="insufficient", why=why)
    m = r["measure"]
    rf, vf = m["reference"]["flips"], m["variant"]["flips"]
    return dict(base, outcome="strict_reduction" if vf < rf else "equality" if vf == rf else "increase",
                admissible_bars=m["admissible_bars"], window=m["window"],
                reference={"flips": rf, "per_100_bars": m["reference"]["per_100_bars"], "flip_bars": m["reference"]["flip_bars"]},
                variant={"flips": vf, "per_100_bars": m["variant"]["per_100_bars"], "flip_bars": m["variant"]["flip_bars"]},
                difference=rf - vf, relative_reduction=round((rf - vf) / rf, 4) if rf else None,
                variant_changes=r["two_closes"]["changes_in_window"], variant_first_position=r["two_closes"]["first_position"])


def _range_verdict(rows):
    outs = [x["outcome"] for x in rows]
    if not outs or "insufficient" in outs:
        return "insufficient_evidence"
    for k in ("strict_reduction", "equality", "increase"):
        if all(o == k for o in outs):
            return k
    return "mixed"


def _trend_category(ds):
    ds = [x for x in ds if x is not None]
    return "not_measurable" if not ds else "more_than_one_bar" if any(x > 1 for x in ds) else "at_most_one_bar"


def _two_closes_phase(p, rows, phase):
    H = p["hypotheses"]
    by = {r["series"]: r for r in rows}
    part = [_range_row(sid, by.get(sid)) for sid in H["range"]["participating"][phase]]
    ctrl = [_range_row(sid, by[sid], control=True) for sid in H["range"]["control"]["series"] if sid in by]
    rng = {"participating": part, "verdict": _range_verdict(part), "control": ctrl,
           "control_note": "measured and reported, never part of the verdict"}
    if rng["verdict"] != "insufficient_evidence":
        rf = sum(x["reference"]["flips"] for x in part)
        vf = sum(x["variant"]["flips"] for x in part)
        adm = sum(x["admissible_bars"] for x in part)
        rng["total"] = {"admissible_bars": adm, "reference_flips": rf, "variant_flips": vf,
                        "reference_per_100_bars": round(100 * rf / adm, 4), "variant_per_100_bars": round(100 * vf / adm, 4),
                        "difference": rf - vf, "relative_reduction": round((rf - vf) / rf, 4) if rf else None}
    trend, props, unfav = {}, [], []
    for sc in ("S2", "S3"):
        lst = []
        for sid in H["trend"]["series"][phase]:
            r = by.get(sid)
            if r is None or r["scenario"] != sc:
                continue
            if r.get("left_out"):
                lst.append({"series": sid, "left_out": r["left_out"], "why": r.get("why")}); continue
            t = r["two_closes"]["trend"]
            ct = {v: r["measure"][v]["counter_trend_flips"] for v in ("reference", "variant")}
            lst.append({"series": sid, "onset_bar": t["onset_bar"], "direction": t["direction"], "first_passage": t["first_passage"],
                        "first_passage_difference": t["first_passage_difference"], "run": t["run"],
                        "start_lag_difference": t["start_lag_difference"], "confirmation_lag_difference": t["confirmation_lag_difference"],
                        "start_lag_proposition": t["start_lag_proposition"], "counter_trend_flips": ct,
                        "accepted_after_onset": t["accepted_after_onset"]})
            props.append({"series": sid, "proposition": t["start_lag_proposition"], "start_lag_difference": t["start_lag_difference"],
                          "statuses": {v: t["run"][v]["status"] for v in ("reference", "variant")}})
            for meas, dv in (("first_passage", t["first_passage_difference"]), ("start", t["start_lag_difference"])):
                if dv is not None and dv > 1:
                    unfav.append({"series": sid, "measure": meas, "difference_bars": dv})
            if None not in ct.values() and ct["variant"] > ct["reference"]:
                unfav.append({"series": sid, "measure": "counter_trend_flips", "reference": ct["reference"], "variant": ct["variant"]})
        meas = [x for x in lst if not x.get("left_out")]
        trend[sc] = {"series": lst,
                     "first_passage": {"category": _trend_category([x["first_passage_difference"] for x in meas]),
                                       "differences": {x["series"]: x["first_passage_difference"] for x in meas},
                                       "variant_earlier": [x["series"] for x in meas if (x["first_passage_difference"] or 0) < 0]},
                     "start": {"category": _trend_category([x["start_lag_difference"] for x in meas]),
                               "differences": {x["series"]: x["start_lag_difference"] for x in meas},
                               "variant_earlier": [x["series"] for x in meas if (x["start_lag_difference"] or 0) < 0]}}
    for x in part + ctrl:
        if x["outcome"] in ("equality", "increase"):
            unfav.append({"series": x["series"], "measure": "range_flips", "outcome": x["outcome"], "control": bool(x.get("control"))})
    return {"phase": phase, "range": rng, "trend": trend, "start_lag_proposition": props,
            "counterexamples_to_the_proposition": [x["series"] for x in props if x["proposition"] == "counterexample"],
            "unfavourable_to_variant": unfav}


def _hypotheses(p, dev, res):
    """Status of each declared hypothesis from the recorded development and reserved results (rules frozen in the plan)."""
    dv, rv = dev["two_closes"]["range"]["verdict"], res["two_closes"]["range"]["verdict"]
    status = ("not_established" if rv == "insufficient_evidence" else "supported" if dv == rv == "strict_reduction" else
              "refuted_on_reserved" if rv in ("equality", "increase") else "not_established")
    trend = {}
    for sc in ("S2", "S3"):
        for meas in ("first_passage", "start"):
            a = dev["two_closes"]["trend"][sc][meas]["category"]
            b = res["two_closes"]["trend"][sc][meas]["category"]
            trend["%s/%s" % (sc, meas)] = {"development": a, "reserved": b,
                                           "outcome": "not_established" if "not_measurable" in (a, b) else
                                                      "found_again" if a == b else "not_found_again",
                                           "development_more_than_one_bar_and_reserved_not_measurable": a == "more_than_one_bar" and b == "not_measurable"}
    return {"range": {"hypothesis": p["hypotheses"]["range"], "development_verdict": dv, "reserved_verdict": rv, "status": status,
                      "development_total": dev["two_closes"]["range"].get("total"), "reserved_total": res["two_closes"]["range"].get("total")},
            "trend": {"question": p["hypotheses"]["trend"], "by_direction_and_measure": trend,
                      "start_lag_proposition": {"development_counterexamples": dev["two_closes"]["counterexamples_to_the_proposition"],
                                                "reserved_counterexamples": res["two_closes"]["counterexamples_to_the_proposition"],
                                                "per_series": dev["two_closes"]["start_lag_proposition"] + res["two_closes"]["start_lag_proposition"]}},
            "unfavourable_to_variant": {"development": dev["two_closes"]["unfavourable_to_variant"],
                                        "reserved": res["two_closes"]["unfavourable_to_variant"]},
            "no_decision": "a status is a verdict of the frozen rules, never a decision of the holder to adopt the variant"}


STATUS_FR = {"supported": "soutenue", "refuted_on_reserved": "réfutée sur la série réservée", "not_established": "non établie",
             "strict_reduction": "réduction stricte", "equality": "égalité", "increase": "hausse", "mixed": "mixte",
             "insufficient_evidence": "preuve insuffisante", "insufficient": "insuffisante",
             "at_most_one_bar": "au plus une bougie", "more_than_one_bar": "plus d'une bougie", "not_measurable": "non mesurable",
             "found_again": "retrouvé", "not_found_again": "non retrouvé", "holds": "vérifiée", "counterexample": "contre-exemple",
             "confirmed": "confirmé", "already_oriented": "déjà orienté", "never_confirmed": "jamais confirmé"}


MEASURE_FR = {"range_flips": "basculements en latéral", "first_passage": "premier passage", "start": "début de la séquence de 10",
              "counter_trend_flips": "basculements contre la tendance"}


def _t(x, fr):
    return STATUS_FR.get(x, x) if fr else x


def _pct(x, fr):
    return "—" if x is None else (("%.1f %%" % (100 * x)).replace(".", ",") if fr else "%.1f %%" % (100 * x))


def _dec(x, fr):
    return "—" if x is None else (("%.2f" % x).replace(".", ",") if fr else "%.2f" % x)


def _n(x, fr):
    return ("non mesuré" if fr else "not measured") if x is None else "%+d" % x if x else "0"


def _run_text(r, fr):
    """A 10-bar run status followed by its named bars (never a bare bar after a status)."""
    st = r.get("status")
    if st == "confirmed":
        return ("confirmée (début %d, confirmation %d)" if fr else "confirmed (start %d, confirmation %d)") % (r["start_bar"], r["confirmation_bar"])
    if st == "already_oriented":
        return ("déjà orientée depuis la bougie %d" if fr else "already oriented since bar %d") % r["oriented_since_bar"]
    return _t(st, fr)


def summary_lines(h, dev, res, lang="en"):
    """Short sentences, each carrying a status, for the dialog (the structured fields stay the reference)."""
    fr = lang == "fr"
    r = h["range"]
    L = [("Hypothèse latérale : %s (développement : %s ; réserve : %s)." if fr else "Range hypothesis: %s (development: %s; reserved: %s).")
         % (_t(r["status"], fr), _t(r["development_verdict"], fr), _t(r["reserved_verdict"], fr))]
    for ph, rr in (("development", dev), ("reserved", res)):
        for x in rr["two_closes"]["range"]["participating"] + rr["two_closes"]["range"]["control"]:
            if x["outcome"] == "insufficient":
                L.append(("  %s : %s (%s)." if fr else "  %s: %s (%s).") % (x["series"], _t("insufficient", fr), "; ".join(map(str, x["why"]))))
                continue
            L.append(("  %s%s : %d → %d basculements sur %d bougies admissibles (%s → %s pour 100), réduction relative %s : %s." if fr else
                      "  %s%s: %d → %d flips on %d admissible bars (%s → %s per 100), relative reduction %s: %s.")
                     % (x["series"], (" (témoin, hors verdict)" if fr else " (control, outside the verdict)") if x.get("control") else "",
                        x["reference"]["flips"], x["variant"]["flips"], x["admissible_bars"],
                        _dec(x["reference"]["per_100_bars"], fr), _dec(x["variant"]["per_100_bars"], fr), _pct(x["relative_reduction"], fr), _t(x["outcome"], fr)))
    for key, v in h["trend"]["by_direction_and_measure"].items():
        sc, meas = key.split("/")
        name = ({"S2": "hausse", "S3": "baisse"} if fr else {"S2": "up trend", "S3": "down trend"})[sc]
        mname = ({"first_passage": "premier passage", "start": "début de la séquence de 10"} if fr else
                 {"first_passage": "first passage", "start": "start of the 10-bar run"})[meas]
        L.append(("Tendance (%s), %s : développement %s ; réserve %s ; %s." if fr else "Trend (%s), %s: development %s; reserved %s; %s.")
                 % (name, mname, _t(v["development"], fr), _t(v["reserved"], fr), _t(v["outcome"], fr)))
        if v["development_more_than_one_bar_and_reserved_not_measurable"]:
            L.append(("  Deux faits : plus d'une bougie mesurée en développement ; réserve non mesurable." if fr else
                      "  Two facts: more than one bar measured in development; reserved not measurable."))
    for ph, rr in (("development", dev), ("reserved", res)):
        for sc in ("S2", "S3"):
            for x in rr["two_closes"]["trend"][sc]["series"]:
                if x.get("left_out"):
                    L.append(("  %s : écartée (%s)." if fr else "  %s: left out (%s).") % (x["series"], x["left_out"])); continue
                fp, run = x["first_passage"], x["run"]
                L.append(("  %s (début de tendance %d) : premier passage à la bougie %s pour la référence, %s pour la variante (écart %s) ; séquence de 10 : référence %s, variante %s (écart de start_lag %s, proposition %s)." if fr else
                          "  %s (trend onset %d): first passage at bar %s for the reference, %s for the variant (difference %s); 10-bar run: reference %s, variant %s (start_lag difference %s, proposition %s).")
                         % (x["series"], x["onset_bar"], fp["reference"]["bar"], fp["variant"]["bar"], _n(x["first_passage_difference"], fr),
                            _run_text(run["reference"], fr), _run_text(run["variant"], fr), _n(x["start_lag_difference"], fr), _t(x["start_lag_proposition"], fr)))
                acc = x["accepted_after_onset"]
                L.append(("    Bascules acceptées de la variante après le début : %s." if fr else "    Variant acceptances after the onset: %s.")
                         % ("; ".join(("%s vers %+d (première clôture %d, seconde clôture %d)" if fr else "%s to %+d (first close %d, second close %d)")
                                      % ((("prise de position" if fr else "first position") if a["kind"] == "first_position" else ("changement" if fr else "change")),
                                         a["to"], a["first_close_bar"], a["second_close_bar"]) for a in acc) or ("aucune" if fr else "none")))
    ce = h["trend"]["start_lag_proposition"]
    L.append(("Proposition « l'écart de start_lag ne dépasse pas une bougie » : contre-exemples en développement %s, en réserve %s." if fr else
              "Proposition 'the start_lag difference does not exceed one bar': counterexamples in development %s, reserved %s.")
             % (", ".join(ce["development_counterexamples"]) or ("aucun" if fr else "none"), ", ".join(ce["reserved_counterexamples"]) or ("aucun" if fr else "none")))
    uf = h["unfavourable_to_variant"]
    L.append(("Cas défavorables à la variante : %s." if fr else "Cases unfavourable to the variant: %s.")
             % ("; ".join("%s (%s)" % (u["series"], MEASURE_FR.get(u["measure"], u["measure"]) if fr else u["measure"].replace("_", " "))
                          for u in uf["development"] + uf["reserved"]) or ("aucun" if fr else "none")))
    return L


def _found_again(dev, resv):
    out = {}
    for sc, r in resv["scenarios"].items():
        dv = dev["scenarios"].get(sc) or {}
        for crit in ("flips", "lag", "counter_trend_flips"):
            if crit not in r:
                continue
            a, b = (dv.get(crit) or {}).get("verdict"), r[crit].get("verdict")
            out["%s/%s" % (sc, crit)] = {"development": a, "reserved": b,
                                         "outcome": "not_established" if "not_established" in (a, b) or a is None else
                                                    "found_again" if a == b else "not_found_again"}
    return out


def _status_basis(h, verified):
    """The hypothesis statuses qualified by their basis: verified_now (the reports or the archive give them again
    now) or recorded_only (given as recorded, not verified now)."""
    basis = "verified_now" if verified else "recorded_only"
    return dict(h, status_basis=basis, range=dict(h["range"], status_basis=basis), trend=dict(h["trend"], status_basis=basis))


def _changed_series(stored, now):
    """Series whose row of a phase result differs between the recorded result and the one computed now."""
    if not isinstance(now, dict):
        return []
    a = {r.get("series"): _canon(r) for r in (stored or {}).get("series") or []}
    b = {r.get("series"): _canon(r) for r in now.get("series") or []}
    return sorted(s for s in set(a) | set(b) if a.get(s) != b.get(s))


def _not_verified_lines(stale, out, recorded, hn, lang):
    """The sentences that open the summary when a recorded result is no longer given by the reports now."""
    fr = lang == "fr"
    phase = ({"development": "de développement", "reserved": "réservé"} if fr else {"development": "development", "reserved": "reserved"})
    why = []
    for ph in stale:
        if not out[ph]["file_intact"]:
            why.append(("le fichier du bilan %s enregistré n'est plus celui du registre" if fr else
                        "the recorded %s result file is no longer the one of the ledger") % phase[ph])
            continue
        ch = _changed_series(recorded[ph], out[ph]["now"])
        why.append(("les rapports ne donnent plus le bilan %s enregistré%s" if fr else "the reports no longer give the recorded %s result%s")
                   % (phase[ph], ((" (séries concernées : %s)" if fr else " (series concerned: %s)") % ", ".join(ch)) if ch else ""))
    head = (("Conclusion enregistrée, non vérifiée maintenant : %s ; les statuts ci-dessous sont ceux qui ont été "
             "enregistrés, pas une conclusion des rapports actuels.") % " ; ".join(why) if fr else
            ("Recorded conclusion, not verified now: %s; the statuses below are the recorded ones, not a conclusion of the "
             "reports now.") % "; ".join(why))
    return [head,
            ("D'après les rapports actuels, l'hypothèse latérale serait : %s (développement : %s ; réserve : %s)." if fr else
             "From the reports now, the range hypothesis would be: %s (development: %s; reserved: %s).")
            % (_t(hn["status"], fr), _t(hn["development_verdict"], fr), _t(hn["reserved_verdict"], fr))]


def result(root, name="ema-spread", exp_id=None, lang="en"):
    d = _locate(root, name, exp_id)
    p, ev, problems = _load(d)
    if problems:
        return {"ok": False, "experiment_id": d.name, "problems": problems, "pinets_calculations": 0}
    out = {"ok": True, "experiment_id": d.name, "question": p["question"]["fr" if lang == "fr" else "en"],
           "pinets_calculations": 0, "counters": _counters(ev), "limits": _limits(p, lang)}
    recorded = {}
    for phase in ("development", "reserved"):
        rec = _recorded(ev, "%s_result_recorded" % phase)
        now = _phase_result(d, p, ev, phase, lang)
        if rec is None:
            out[phase] = {"recorded": False, "note": "not recorded yet (local-test experiment run)",
                          "provisional": now if phase == "development" else None}
            continue
        f = d / rec["file"]
        stored = _read_json(f)
        intact = f.is_file() and _sha_file(f) == rec["sha256"]
        if isinstance(stored, dict):
            recorded[phase] = stored
        out[phase] = {"recorded": True, "recorded_at": rec["at"], "result": stored, "file_intact": intact,
                      "matches_the_reports_now": intact and stored == json.loads(json.dumps(now, sort_keys=True)),
                      "now": None if intact and stored == json.loads(json.dumps(now, sort_keys=True)) else now}
    dev_at, res_first = _recorded(ev, "development_result_recorded"), next((e for e in ev if e.get("event") == "attempt_started" and e.get("phase") == "reserved"), None)
    out["order"] = {"development_result_recorded_at": dev_at and dev_at["at"], "first_reserved_attempt_at": res_first and res_first["at"],
                    "development_recorded_before_any_reserved_attempt": bool(dev_at) and (res_first is None or ev.index(dev_at) < ev.index(res_first))}
    stale = [ph for ph in ("development", "reserved") if out[ph].get("recorded") and not out[ph]["matches_the_reports_now"]]
    out["conclusion_basis"] = "recorded_only" if stale else "verified_now"
    if stale:
        out["conclusion_note"] = ("given as recorded, not verified now: the recorded %s result no longer matches its file or "
                                  "the reports now (see file_intact, matches_the_reports_now and now)" % " and ".join(stale))
    if "development" in recorded and "reserved" in recorded:
        out["found_again"] = _found_again(recorded["development"], recorded["reserved"])
        if p.get("hypotheses"):
            h = _status_basis(_hypotheses(p, recorded["development"], recorded["reserved"]), not stale)
            head = []
            if stale:
                now = {ph: out[ph]["now"] if out[ph]["now"] is not None else recorded[ph] for ph in ("development", "reserved")}
                hn = _hypotheses(p, now["development"], now["reserved"])["range"]
                h["range"].update(status_from_the_reports_now=hn["status"], development_verdict_from_the_reports_now=hn["development_verdict"],
                                  reserved_verdict_from_the_reports_now=hn["reserved_verdict"])
                head = _not_verified_lines(stale, out, recorded, hn, lang)
            out["hypotheses"] = h
            out["summary"] = head + summary_lines(h, recorded["development"], recorded["reserved"], lang)
    if p.get("reuse"):
        out["reused"] = p["reuse"]["cells"]
    arc = _recorded(ev, "archived")
    if arc:
        out["archive"] = {k: arc.get(k) for k in ("dir", "manifest_sha256", "at")}
        out["archive"]["read_with"] = "local-test experiment archived --name %s --experiment %s" % (p["name"], d.name)
    elif p.get("archive") and "reserved" in recorded:
        out["archive"] = {"pending": True, "note": "the reserved result is recorded but its archive is not written yet",
                          "complete_with": "local-test experiment run --name %s --experiment %s" % (p["name"], d.name)}
    return out


# ---------------------------------------------------------------- archive (versioned, citable)

LIMITS_TWO_CLOSES = {
    "fr": ("Conclusion limitée aux séries simulées de ce plan et aux deux versions testées (EMA 10/30, signe du Spread, et la même "
           "avec deux clôtures). Les régimes sont connus par construction. Les capacités PineTS utilisées sont EXPERIMENTAL "
           "(aucune conclusion bloquante). Un statut est le verdict des règles figées, jamais une décision d'adopter la variante. "
           "Rien ici ne vaut pour un marché réel, une rentabilité ni une validation TradingView."),
    "en": ("Conclusion limited to the simulated series of this plan and to the two tested versions (EMA 10/30, sign of Spread, and "
           "the same with two closes). Regimes are known by construction. The PineTS capabilities used are EXPERIMENTAL (no "
           "gating conclusion). A status is the verdict of the frozen rules, never a decision to adopt the variant. Nothing "
           "here holds for a real market, a profitability or a TradingView validation."),
}


def _limits(p, lang):
    return (LIMITS_TWO_CLOSES if p.get("hypotheses") else LIMITS)["fr" if lang == "fr" else "en"]


def _archive_base(root, name, rel=None):
    return Path(root) / (rel or "docs/research/experiments") / name


def _manifest_check(a):
    """({file: sha256} listed by the MANIFEST.sha256 of an archive folder, problems found against it)."""
    problems, listed = [], {}
    for line in (a / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines() if (a / "MANIFEST.sha256").is_file() else []:
        sha_, f = line.split("  ", 1)
        listed[f] = sha_
    if not listed:
        problems.append("MANIFEST.sha256 missing or empty")
    for f, sha_ in listed.items():
        if not (a / f).is_file():
            problems.append("%s missing" % f)
        elif _sha_file(a / f) != sha_:
            problems.append("%s differs from the manifest" % f)
    extra = sorted(str(x.relative_to(a)) for x in a.rglob("*") if x.is_file() and x.name != "MANIFEST.sha256" and str(x.relative_to(a)) not in listed)
    if extra:
        problems.append("files not in the manifest: %s" % ", ".join(extra))
    return listed, problems


def archive(root, d, p, ev):
    """Writes the citable record of a finished experiment in <archive>/<name>/<id>/ (versioned folder): plan, ledger,
    recorded results, sources, series, the output values of every cell, ARCHIVE.json and MANIFEST.sha256. Written once,
    in <archive>/<name>/.partial/<id>/ first, then renamed into place: the folder of an archive is complete or absent.
    Called again after an interruption, it completes the work: an archive already in place that its manifest verifies
    is kept as it is; an incomplete folder in its place is set aside under .partial (kept) and the archive rebuilt."""
    names = _archive_base(root, p["name"], p["archive"])
    final, extra = names / d.name, {}
    if final.exists():
        listed, problems = _manifest_check(final)
        if not problems and (_read_json(final / "ARCHIVE.json") or {}).get("experiment_id") == d.name:
            return {"dir": str(final.relative_to(Path(root))), "manifest_sha256": _sha_file(final / "MANIFEST.sha256"),
                    "files": len(listed) + 1, "already_in_place": True}
        aside = names / ".partial" / ("%s.incomplete-%s" % (d.name, _now().replace(":", "")))
        aside.parent.mkdir(parents=True, exist_ok=True)
        final.rename(aside)
        extra["incomplete_set_aside"] = str(aside.relative_to(Path(root)))
    base = names / ".partial" / d.name
    if base.exists():
        shutil.rmtree(base)                    # an unfinished build of this same archive, rebuilt from the runtime folder
    (base / "values").mkdir(parents=True)
    for f in ("plan.json", "ledger.jsonl", "development-result.json", "reserved-result.json"):
        if (d / f).is_file():
            shutil.copyfile(d / f, base / f)
    shutil.copytree(d / "sources", base / "sources"); shutil.copytree(d / "series", base / "series")
    states = {c["id"]: cell_state(d, p, ev, c) for c in p["cells"]}
    cells = {}
    for c in p["cells"]:
        st = states[c["id"]]
        row = {k: st.get(k) for k in ("state", "attempts", "run_id", "report_sha256", "execution_status", "reasons")}
        if c.get("reused"):
            row["reused"] = c["reused"]
        if st["state"] == "done":
            rep = _read_json(Path(st["run_dir"]) / "run.json")
            vf = "values/%s.json" % c["id"].replace(":", "__")
            _write_json(base / vf, {"cell": c["id"], "series": c["series"], "version": c["version"], "phase": c["phase"],
                                    "run_id": rep.get("run_id"), "report_sha256": st["report_sha256"],
                                    "normalized_payload_sha256": rep.get("normalized_payload_sha256"),
                                    "execution_status": rep.get("execution_status"), "source_sha256": rep.get("source_sha256"),
                                    "dataset_sha256": rep.get("dataset_sha256"),
                                    "engine": {k: rep.get(k) for k in ("pinets_version", "executor_fingerprint", "normalization_schema")},
                                    "output": _output(p, c["version"]), "values": _values(rep, _output(p, c["version"]))})
            row["values_file"] = vf
        cells[c["id"]] = row
    dev, res = _read_json(d / "development-result.json"), _read_json(d / "reserved-result.json")
    h = _hypotheses(p, dev, res) if dev and res else None
    A = {"schema": "pws-experiment-archive-v1", "experiment_id": d.name, "name": p["name"], "archived_at": _now(),
         "question": p["question"], "hypotheses": p["hypotheses"], "verdict_rules": p["verdict_rules"],
         "variant_rules": p["variant_rules"], "versions": p["versions"], "independent_formula": p["independent_formula"],
         "series": [{k: s[k] for k in ("id", "scenario", "role", "measure", "seed", "bars", "sha256", "file")} for s in p["series"]],
         "seed_check": p["seed_check"], "regime_rule": p["regime_rule"], "measures": p["measures"], "engine": p["engine"],
         "budget": p["budget"], "counters": _counters(ev), "reuse": p.get("reuse"), "cells": cells,
         "development_result": dev, "reserved_result": res, "hypotheses_status": h,
         "summary": {lg: summary_lines(h, dev, res, lg) for lg in ("fr", "en")} if h else None,
         "limits": LIMITS_TWO_CLOSES,
         "note": "a status is the verdict of the frozen rules, never a decision of the holder"}
    _write_json(base / "ARCHIVE.json", A)
    files = sorted(x for x in base.rglob("*") if x.is_file() and x.name != "MANIFEST.sha256")
    (base / "MANIFEST.sha256").write_text("".join("%s  %s\n" % (_sha_file(x), x.relative_to(base)) for x in files), encoding="utf-8")
    base.rename(final)
    try:
        (names / ".partial").rmdir()           # only when nothing else is kept there
    except OSError:
        pass
    return dict({"dir": str(final.relative_to(Path(root))), "manifest_sha256": _sha_file(final / "MANIFEST.sha256"),
                 "files": len(files) + 1}, **extra)


def archived(root, name="two-closes", exp_id=None, lang="en"):
    """Reads an archived experiment: verifies its manifest, recomputes in Python every measure and verdict from the
    archived values and series, and compares them with the recorded results. Starts no program (no PineTS, no Node);
    needs neither the runtime experiment folder nor the experiments it reused."""
    rel = (definition(name).get("archive") if (LAB / name / "experiment.json").is_file() else None) or "docs/research/experiments"
    base = _archive_base(root, name, rel)
    if exp_id:
        if not re.fullmatch(r"[0-9TZ]+-[0-9a-f]{8}", exp_id):
            raise ValueError("invalid experiment id: %r" % exp_id)
        a = base / exp_id
    else:
        found = sorted(x.parent for x in base.glob("*/ARCHIVE.json"))
        a = found[-1] if found else base / "none"
    # folders of a later experiment without ARCHIVE.json: an archive left incomplete, not the one read here
    later = sorted(x.name for x in base.iterdir() if x.is_dir() and re.fullmatch(r"[0-9TZ]+-[0-9a-f]{8}", x.name)
                   and x.name > (a.name if (a / "ARCHIVE.json").is_file() else "") and not (x / "ARCHIVE.json").is_file()) \
        if not exp_id and base.is_dir() else []
    if not (a / "ARCHIVE.json").is_file():
        out = {"ok": False, "error": "no archive %s of %s under %s" % (exp_id or "", name, rel), "pinets_calculations": 0, "node_calls": 0}
        if later:
            out["incomplete_archives"] = later
        return out
    listed, problems = _manifest_check(a)
    A = _read_json(a / "ARCHIVE.json") or {}
    p = _read_json(a / "plan.json") or {}
    follow, checked, mismatches = True, 0, []
    for phase, key in (("development", "development_result"), ("reserved", "reserved_result")):
        stored = A.get(key) or {}
        rows = []
        for row in stored.get("series") or []:
            s = next((x for x in p.get("series", []) if x["id"] == row["series"]), None)
            vr = (A["cells"].get("%s:reference" % row["series"]) or {}).get("values_file")
            vv = (A["cells"].get("%s:variant" % row["series"]) or {}).get("values_file")
            if row.get("left_out") in ("altered", "failed", "incomplete", "incomparable") or not (s and vr and vv):
                rows.append(row); continue
            closes, scale = _series_data(a, s)
            vals = {"reference": (_read_json(a / vr) or {}).get("values"), "variant": (_read_json(a / vv) or {}).get("values")}
            again = dict({k: row[k] for k in ("series", "scenario", "role", "seed")}, **_measure_values(p, s, closes, scale, vals))
            checked += 1
            same = json.loads(json.dumps(again, sort_keys=True)) == json.loads(json.dumps(row, sort_keys=True))
            if not same:
                follow = False; mismatches.append(row["series"])
            rows.append(again)
        if p.get("hypotheses") and stored:
            again_tc = json.loads(json.dumps(_two_closes_phase(p, rows, phase), sort_keys=True))
            if again_tc != stored.get("two_closes"):
                follow = False; mismatches.append("%s verdicts" % phase)
    if A.get("development_result") and A.get("reserved_result") and p.get("hypotheses"):
        if json.loads(json.dumps(_hypotheses(p, A["development_result"], A["reserved_result"]), sort_keys=True)) != A.get("hypotheses_status"):
            follow = False; mismatches.append("hypotheses status")
    lg = "fr" if lang == "fr" else "en"
    ok = not problems and follow
    hs, summ = A.get("hypotheses_status"), None
    if hs:
        summ = summary_lines(hs, A["development_result"], A["reserved_result"], lg)
        hs = _status_basis(hs, ok)
        if not ok:
            why = problems + ([("les mesures ne découlent plus des valeurs archivées pour : %s" if lg == "fr" else
                                "the measures no longer follow from the archived values for: %s") % ", ".join(mismatches)] if mismatches else [])
            summ = [("Conclusion archivée, non vérifiée maintenant : l'archive ne passe pas sa vérification (%s) ; les statuts "
                     "ci-dessous sont ceux de l'archive." if lg == "fr" else
                     "Archived conclusion, not verified now: the archive fails its check (%s); the statuses below are the "
                     "archived ones.") % "; ".join(why)] + summ
    out = {"ok": ok, "experiment_id": A.get("experiment_id"), "archive_dir": str(a.relative_to(Path(root))),
           "manifest": {"files": len(listed), "problems": problems},
           "measures_follow_from_archived_values": follow, "series_rechecked": checked, "mismatches": mismatches,
           "status_basis": "verified_now" if ok else "recorded_only",
           "question": (A.get("question") or {}).get(lg), "hypotheses": A.get("hypotheses"), "verdict_rules": A.get("verdict_rules"),
           "variant_rules": A.get("variant_rules"), "hypotheses_status": hs,
           "summary": summ,
           "summary_note": "the summary is rewritten now from the archived results (same data); the text archived at the time is in summary_as_archived",
           "summary_as_archived": (A.get("summary") or {}).get(lg), "reuse": A.get("reuse"), "budget": A.get("budget"), "counters": A.get("counters"),
           "engine": A.get("engine"), "limits": (A.get("limits") or {}).get(lg), "archived_at": A.get("archived_at"),
           "pinets_calculations": 0, "node_calls": 0,
           "note": "read from the archive only (no PineTS, no Node, no runtime experiment folder, no reused experiment); "
                   "a status is the verdict of the frozen rules, never a decision of the holder"}
    if later:
        out["incomplete_archives_after_this_one"] = later
    return out


def _presentation_hypotheses(p, lang="en"):
    fr = lang == "fr"
    lg = "fr" if fr else "en"
    v, H, R, VR = p["versions"], p["hypotheses"], p["variant_rules"], p["verdict_rules"][lg]
    L = [("Question : " if fr else "Question: ") + p["question"][lg], ""]
    L.append("Versions :" if fr else "Versions:")
    for k in ("reference", "variant"):
        L.append("  - %s : %s, sortie « %s » (source %s)" % ("référence" if fr and k == "reference" else "variante" if fr else k,
                                                           v[k]["label"] if fr else v[k].get("label_en", v[k]["label"]),
                                                           v[k]["output"], v[k]["sha256"][:12]))
    L.append("Règles de la variante, fixées avant toute mesure :" if fr else "Variant rules, fixed before any measure:")
    for k in ("side", "initial_state", "acceptance", "first_position", "change", "zero_or_absent"):
        L.append("  - " + R[k][lg])
    L += ["", "Hypothèses figées :" if fr else "Frozen hypotheses:",
          "  - " + H["range"][lg] + (" Séries du verdict : développement %s ; réserve %s. " if fr else " Verdict series: development %s; reserved %s. ")
          % (", ".join(H["range"]["participating"]["development"]), ", ".join(H["range"]["participating"]["reserved"])) + H["range"]["control"][lg],
          "  - " + H["trend"][lg],
          ("Grille de verdicts (sans chevauchement) :" if fr else "Verdict grid (no overlap):")]
    L += ["  - " + x for x in VR["range_per_series"] + VR["range_per_phase"] + VR["range_hypothesis"]]
    L += ["  - " + VR["range_magnitude"]] + ["  - " + x for x in VR["trend_measures"] + VR["trend_per_measure_and_phase"] + VR["trend_development_vs_reserved"]]
    L += ["  - " + VR["start_lag_proposition"], ""]
    L.append("Séries :" if fr else "Series:")
    for s in p["series"]:
        L.append("  - %s (%s, %s %d, %d %s, %s)%s" % (s["id"], p["scenarios"][s["scenario"]][lg], "graine" if fr else "seed", s["seed"], s["bars"],
                                                    "bougies" if fr else "bars", s["sha256"][:12],
                                                    (" — réservée, scellée, calculée après le bilan de développement" if fr else " — reserved, sealed, computed after the development result") if s["role"] == "reserved" else ""))
    rs = p["seed_check"]["reserved"]
    L.append(("  Graines réservées : %s ; inutilisées avant le plan, aucun état du générateur partagé (y compris avec les séries de G1). Anciennes séries réservées de G1 hors campagne." if fr else
              "  Reserved seeds: %s; unused before the plan, no shared generator state (G1 series included). Former G1 reserved series out of the campaign.")
             % ", ".join("%s %d%s" % (e["series"], e["seed"], (" (remplace %d)" if fr else " (replaces %d)") % e["replaced"]["from"] if e.get("replaced") else "") for e in rs))
    ru = p.get("reuse") or {}
    if ru:
        L += ["", ("Références réutilisées sans recalcul (%d runs de %s, vérifiés : liste versionnée %s, registre, source, série, moteur) :" if fr else
                   "References reused without calculation (%d runs of %s, checked: versioned list %s, ledger, source, series, engine):")
              % (len(ru["cells"]), ru["experiment"], ru["anchor"])]
        L += ["  - %s : %s" % (c["cell"], c["run_id"]) for c in ru["cells"]]
    m = p["measures"]
    L += ["", ("Régime et mesures repris de G1 : efficacité sur %d mouvements (latéral ≤ %s, tendance ≥ %s), rien avant la bougie %d, début de tendance à la bougie %d, séquence de %d bougies ; état de la variante recalculé en Python (égalité exacte exigée)." if fr else
               "Regime and measures from G1: efficiency over %d moves (range <= %s, trend >= %s), nothing before bar %d, trend onset at bar %d, run of %d bars; variant state recomputed in Python (exact equality required).")
          % (p["regime_rule"]["window"], p["regime_rule"]["range_max"], p["regime_rule"]["trend_min"], m["warm_up_bars"], m["trend_onset_bar"], m["confirm_bars"]),
          ("Moteur figé : PineTS %s, empreinte de l'adaptateur %s, schéma %s." if fr else "Frozen engine: PineTS %s, adapter fingerprint %s, schema %s.")
          % (p["engine"]["pinets_version"], p["engine"]["executor_fingerprint"][:12], p["engine"]["normalization_schema"])]
    comp = [c for c in p["cells"] if not c.get("reused")]
    L.append(("Budget : %d calculs PineTS prévus (%d de la variante en développement, %d répétition de déterminisme, %d sur les séries réservées) ; plafond %d tentatives, échecs compris ; un échec d'exécution arrête la campagne." if fr else
              "Budget: %d PineTS calculations planned (%d variant development, %d determinism repeat, %d on the reserved series); ceiling %d attempts, failures included; an execution failure stops the campaign.")
             % (len(comp), sum(c["phase"] == "development" for c in comp), sum(c["phase"] == "determinism" for c in comp),
                sum(c["phase"] == "reserved" for c in comp), p["budget"]["ceiling"]))
    L.append(("Le bilan de développement est enregistré avant tout calcul réservé ; à la fin, le résultat est archivé dans %s/%s/%s (citable, relisible sans calcul)." if fr else
              "The development result is recorded before any reserved calculation; at the end the result is archived in %s/%s/%s (citable, readable without calculation).")
             % (p["archive"], p["name"], p["experiment_id"]))
    L.append("Rien n'est calculé avant votre confirmation." if fr else "Nothing is computed before your confirmation.")
    return "\n".join(L)


def _label(defn, lang):
    """Short visible name of a definition, from the labels of its two versions (no identifier, no command)."""
    v = defn.get("versions") or {}
    pick = lambda x: (x.get("label_en") if lang == "en" and x.get("label_en") else x.get("label")) or "?"
    return "%s / %s" % (pick(v.get("reference") or {}), pick(v.get("variant") or {}))


def catalogue(root, lang="en"):
    """The declared experiment definitions and the archived experiments of this workspace (J1), read only: no
    program, no runtime folder, no verification (reading an archive verifies it: `archived`). Used by the /pws menu
    to offer the choice of an experiment, or of an archive, without knowing its identifier."""
    lang = lang if lang in ("fr", "en") else "en"
    defs, archives, rels = [], [], {}
    for f in sorted(LAB.glob("*/experiment.json")):
        d = _read_json(f)
        if not isinstance(d, dict) or d.get("schema") != DEFINITION_SCHEMA or not NAME_RE.match(d.get("name") or ""):
            continue
        q = d.get("question") or {}
        defs.append({"name": d["name"], "label": _label(d, lang),
                     "question": (q.get(lang) or q.get("en")) if isinstance(q, dict) else q,
                     "budget": d.get("budget"), "reuses_earlier_runs": bool(d.get("reuse")),
                     "budget_basis": ("the definition's budget, before any check: only the plan verifies the earlier runs it "
                                      "would reuse and gives the real budget (refused with a revised budget when they are "
                                      "missing)" if d.get("reuse") else "the definition's budget; the plan gives the real one"),
                     "archive": d.get("archive")})
        rels[d["name"]] = (d.get("archive") or "docs/research/experiments", _label(d, lang))
    root = Path(root)
    for name, (rel, label) in sorted(rels.items()):
        base = _archive_base(root, name, rel)
        if not base.is_dir() or not core.is_within(root, base):
            continue
        for a in sorted(base.glob("*/ARCHIVE.json"), reverse=True):
            if not re.fullmatch(r"[0-9TZ]+-[0-9a-f]{8}", a.parent.name):
                continue
            A = _read_json(a)
            if not isinstance(A, dict):
                archives.append({"name": name, "experiment_id": a.parent.name, "label": label, "readable": False,
                                 "reading": "ARCHIVE.json cannot be read"})
                continue
            summ = (A.get("summary") or {}).get(lang) or []
            archives.append({"name": name, "experiment_id": a.parent.name, "label": label, "readable": True,
                             "archived_at": A.get("archived_at"), "first_line": summ[0] if summ else None,
                             "manifest_present": (a.parent / "MANIFEST.sha256").is_file(),
                             "dir": str(a.parent.relative_to(root))})
    return {"ok": True, "definitions": defs, "archives": archives, "pinets_calculations": 0, "node_calls": 0,
            "note": "a list only: an archive is verified when it is read (experiment archived), a plan is frozen by "
                    "experiment plan, and nothing is computed before the holder's explicit confirmation"}
