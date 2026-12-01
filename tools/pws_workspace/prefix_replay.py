# SPDX-License-Identifier: Apache-2.0
"""Replay by prefix (G3, EXPERIMENTAL): where was a drawing object at the close of a chosen bar?

A run keeps only the FINAL state of its drawing objects (graphics annex, `drawings_scope: final-state`; PineTS
itself keeps one snapshot of the live objects, replaced at each change). The position of an object at the close
of bar N is therefore read in the final state of a calculation stopped at bar N: the same source revision, on the
exact prefix of the dataset (bars 0..N inclusive), with the same engine.

  plan    freezes, in .claude/runtime/replays/<name>/<id>/: a copy of the source and its SHA-256, the parent dataset
          and its derived prefix (written outside the adapter by regime_series.prefix, naming the parent's SHA-256
          and the range), the engine identity, the two calculations (full run, prefix run) and the budget; no PineTS
          calculation; returns the plan to present and a confirmation token.
  run     with --confirm the first time, computes only the missing calculations through local_test.execute (the
          existing engine call, graphics annex included); nothing at all when both are done.
  status  / result: read only. result gives the end points of each line from the VERIFIED annexes, each pair tagged
          with the run it comes from, and the prefix check.

The prefix check is its own: the two datasets differ on purpose, the ordinary comparability rule (qualify) is not
used nor relaxed. Equal witness values (Close) are never presented as proof that objects were historically the
same. A script that reads a built-in depending on where the data ends is said not established. Coordinates are
engine data (annex fields that the reader contract v1 does not guarantee), never an observation on screen."""
import datetime
import json
import math
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from . import experiment as X, local_test, qualify, regime_series

DEF_SCHEMA = "pws-replay-definition-v1"
PLAN_SCHEMA = "pws-replay-plan-v1"
RUNTIME = Path(".claude/runtime/replays")
LAB = X.LAB
# built-ins whose value may depend on where the data ends (known list, lexical check, not a proof)
LAST_BAR_BUILTINS = ("barstate.islast", "barstate.isrealtime", "barstate.isconfirmed", "barstate.islastconfirmedhistory",
                     "barstate.isnew", "last_bar_index", "last_bar_time", "timenow",
                     "chart.left_visible_bar_time", "chart.right_visible_bar_time")
_STRING = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')

T = {
    "full": {"fr": "état final du run complet (bougies 0 à %d) : le run complet ne conserve que l'état final des objets, ce n'est pas la position à la bougie %d",
             "en": "final state of the full run (bars 0 to %d): the full run keeps only the final state of objects; this is not the position at bar %d"},
    "prefix": {"fr": "état final du calcul arrêté à la bougie %d (bougies 0 à %d), lu dans les données du moteur (annexe vérifiée) ; EXPERIMENTAL ; non observé à l'écran",
               "en": "final state of the calculation stopped at bar %d (bars 0 to %d), read in the engine data (verified annex); EXPERIMENTAL; not observed on screen"},
    "witness": {"fr": "L'égalité de %s sur les bougies 0 à %d montre que les deux calculs ont lu les mêmes bougies et produit la même série témoin ; elle ne prouve pas que les objets du run complet étaient à ces positions à la bougie %d : le run complet ne conserve aucun historique des objets.",
                "en": "Equal %s on bars 0 to %d shows that both calculations read the same candles and produced the same witness series; it does not prove that the objects of the full run were at these positions at bar %d: the full run keeps no history of objects."},
    "final_only": {"fr": "Un run ne conserve que l'état final de ses objets graphiques (annexe « final-state ») : il ne dit pas où était un objet à une bougie antérieure.",
                   "en": "A run keeps only the final state of its drawing objects (annex 'final-state'): it does not say where an object was at an earlier bar."},
}


def _t(key, lang, *a):
    return T[key]["fr" if lang == "fr" else "en"] % a


def definition(name):
    if not X.NAME_RE.match(name or ""):
        raise ValueError("invalid replay name: %r" % name)
    d = X._read_json(LAB / name / "replay.json")
    if not isinstance(d, dict) or d.get("schema") != DEF_SCHEMA:
        raise ValueError("no replay definition named %r" % name)
    return d


def last_bar_scan(text):
    """Known last-bar-dependent built-ins read by the source, outside strings and comments: [{line, builtin}]."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        code = _STRING.sub('""', line)
        code = code.split("//", 1)[0]
        for b in LAST_BAR_BUILTINS:
            if re.search(r"(?<![\w.])%s(?![\w])" % re.escape(b), code):
                out.append({"line": n, "builtin": b})
    return out


def _base(root, name):
    return Path(root) / RUNTIME / name


def _locate(root, name, rid=None):
    base = _base(root, name)
    if rid:
        if not re.fullmatch(r"[0-9TZ]+-[0-9a-f]{8}", rid):
            raise ValueError("invalid replay id: %r" % rid)
        if not (base / rid / "plan.json").is_file():
            raise ValueError("no replay %s of %s" % (rid, name))
        return base / rid
    found = sorted(p.parent for p in base.glob("*/plan.json"))
    if not found:
        raise ValueError("no replay of %s yet: local-test replay plan --name %s" % (name, name))
    return found[-1]


def plan(root, name="moved-line", bar=None, lang="en"):
    root = Path(root)
    defn = definition(name)
    bar = defn["default_bar"] if bar is None else int(bar)
    _, pbars, ptext, psha = regime_series.build(defn["parent"]["spec"])
    if psha != defn["parent"]["expected_sha256"]:
        raise ValueError("the parent dataset written now differs from %s (%s)" % (defn["parent"]["id"], psha))
    xdesc, xbars, xtext, xsha = regime_series.prefix(ptext, bar)
    identity, node_ev = X.engine_identity(root)
    if not all(identity.values()):
        raise ValueError("engine identity unavailable (PineTS installed? `npm ci --ignore-scripts` in tools/pine_exec): %s" % identity)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    d = _base(root, name) / ("%s-%s" % (stamp, uuid.uuid4().hex[:8]))
    (d / "sources").mkdir(parents=True); (d / "datasets").mkdir(); (d / "cells").mkdir()
    src = d / "sources" / defn["source"]
    shutil.copyfile(LAB / name / defn["source"], src)
    (d / "datasets" / "parent.json").write_text(ptext, encoding="utf-8")
    (d / "datasets" / ("prefix-0-%d.json" % bar)).write_text(xtext, encoding="utf-8")
    scan = last_bar_scan(src.read_text(encoding="utf-8"))
    p = {"schema": PLAN_SCHEMA, "replay_id": d.name, "name": name, "created_at": X._now(), "bar": bar,
         "question": {k: v % bar for k, v in defn["question"].items()},
         "source": {"file": "sources/" + defn["source"], "sha256": X._sha_file(src)},
         "parent": {"id": defn["parent"]["id"], "file": "datasets/parent.json", "sha256": psha, "bars": len(pbars)},
         "prefix": {"file": "datasets/prefix-0-%d.json" % bar, "sha256": xsha, "bars": len(xbars), "range": [0, bar],
                    "prefix_of": xdesc["prefix_of"]},
         "engine": identity, "configuration": {}, "family": defn["family"], "witness_series": defn["witness_series"],
         "last_bar_builtins_read": scan,
         "cells": [{"id": "full", "dataset": "parent"}, {"id": "prefix", "dataset": "prefix"}],
         "budget": defn["budget"]}
    X._write_json(d / "plan.json", p)
    token = uuid.uuid4().hex[:12]
    X._append(d, node_ev)
    X._append(d, {"event": "plan_recorded", "plan_sha256": X._sha_file(d / "plan.json"),
                  "confirmation_token_sha256": X._sha_bytes(token.encode())})
    return {"ok": True, "replay_id": d.name, "replay_dir": str(d), "token": token, "presentation": presentation(p, lang),
            "pinets_calculations": 0, "node_calls": {"identity": 1},
            "next": "show `presentation` as is and wait for an explicit confirmation; then "
                    "local-test replay run --replay %s --confirm %s" % (d.name, token)}


def presentation(p, lang="en"):
    fr, n, b = lang == "fr", p["parent"]["bars"], p["bar"]
    L = [("Question : " if fr else "Question: ") + p["question"]["fr" if fr else "en"], "",
         (("Le run complet ne suffit pas : il ne conserve que l'état final des objets. La position à la clôture de la bougie %d se lit dans l'état final d'un calcul arrêté à cette bougie." if fr else
           "The full run is not enough: it keeps only the final state of objects. The position at the close of bar %d is read in the final state of a calculation stopped at that bar.") % b), "",
         ("Source figée : %s (%s)" if fr else "Frozen source: %s (%s)") % (Path(p["source"]["file"]).name, p["source"]["sha256"][:12]),
         ("Jeu parent : %s, %d bougies (%s)" if fr else "Parent dataset: %s, %d bars (%s)") % (p["parent"]["id"], n, p["parent"]["sha256"][:12]),
         ("Préfixe exact : bougies 0 à %d incluses, %d bougies, écrit hors de l'adaptateur (%s) ; il nomme son parent" if fr else
          "Exact prefix: bars 0 to %d inclusive, %d bars, written outside the adapter (%s); it names its parent") % (b, b + 1, p["prefix"]["sha256"][:12]),
         ("Moteur figé : PineTS %s, empreinte %s, schéma %s" if fr else "Frozen engine: PineTS %s, fingerprint %s, schema %s")
         % (p["engine"]["pinets_version"], p["engine"]["executor_fingerprint"][:12], p["engine"]["normalization_schema"]), "",
         ("Calculs : 1) run complet sur les %d bougies ; 2) calcul arrêté à la bougie %d. Budget : %d calculs PineTS prévus, plafond %d tentatives, échecs compris." if fr else
          "Calculations: 1) full run on the %d bars; 2) calculation stopped at bar %d. Budget: %d PineTS calculations planned, ceiling %d attempts, failures included.")
         % (n, b, p["budget"]["planned"], p["budget"]["ceiling"]),
         ("Contrôle du préfixe : 101 bougies identiques au parent, même source et même moteur, annexes vérifiées, série témoin %s égale sur les bougies 0 à %d." if fr else
          "Prefix check: bars identical to the parent, same source and engine, verified annexes, witness series %s equal on bars 0 to %d.").replace("101", str(b + 1)) % (p["witness_series"], b),
         ("Lecture : extrémités de la ligne dans les annexes vérifiées, chaque paire avec le run dont elle vient ; données du moteur, EXPERIMENTAL, non observées à l'écran." if fr else
          "Reading: end points of the line from the verified annexes, each pair with the run it comes from; engine data, EXPERIMENTAL, not observed on screen.")]
    sc = p["last_bar_builtins_read"]
    L.append((("Sensible à la dernière bougie : %s ; la position serait dite non établie." if fr else "Sensitive to the last bar: %s; the position would be said not established.")
              % ", ".join("%s (ligne %d)" % (x["builtin"], x["line"]) if fr else "%s (line %d)" % (x["builtin"], x["line"]) for x in sc)) if sc else
             ("Aucune fonction connue dépendant de la dernière bougie n'est lue par la source (contrôle lexical, non une preuve)." if fr else
              "No known built-in depending on the last bar is read by the source (lexical check, not a proof)."))
    L.append("Rien n'est calculé avant votre confirmation." if fr else "Nothing is computed before your confirmation.")
    return "\n".join(L)


# ---------------------------------------------------------------- state

def _load(d):
    p = X._read_json(d / "plan.json")
    ev = X._events(d)
    rec = [e for e in ev if e.get("event") == "plan_recorded"]
    if not isinstance(p, dict) or p.get("schema") != PLAN_SCHEMA:
        return p, ev, ["plan unreadable"]
    if not rec or X._sha_file(d / "plan.json") != rec[0].get("plan_sha256"):
        return p, ev, ["plan.json differs from the plan recorded in the ledger"]
    return p, ev, []


def _dataset(p, cell):
    return p["parent"] if cell["dataset"] == "parent" else p["prefix"]


def _report_check(p, cell, rep):
    reasons = [r.replace("_a:", ":") for r in qualify.report_reasons(rep, rep) if r.startswith("malformed_report_a")]
    if reasons:
        return reasons
    if rep.get("source_sha256") != p["source"]["sha256"]:
        reasons.append("source differs from the plan")
    if rep.get("dataset_sha256") != _dataset(p, cell)["sha256"]:
        reasons.append("dataset differs from the plan")
    for k in ("pinets_version", "executor_fingerprint", "normalization_schema"):
        if rep.get(k) != p["engine"][k]:
            reasons.append("%s differs from the plan" % k)
    if rep.get("configuration") != {}:
        reasons.append("configuration differs from the plan")
    return reasons


def cell_state(d, p, ev, cell):
    started = [e for e in ev if e.get("event") == "attempt_started" and e.get("cell") == cell["id"]]
    settled = sorted((e for e in ev if e.get("event") in ("attempt_finished", "attempt_recovered", "attempt_abandoned")
                      and e.get("cell") == cell["id"]), key=lambda e: e["attempt"])
    out = {"cell": cell["id"], "attempts": len(started), "state": "planned", "reasons": []}
    for e in settled:
        if not e.get("valid"):
            out.update(state="invalid", reasons=e.get("reasons") or []); continue
        rd = d / e["run_dir"]
        for f, k in (("run.json", "report_sha256"), ("graphics.json", "annex_sha256")):
            if not (rd / f).is_file() or X._sha_file(rd / f) != e.get(k):
                out.update(state="altered", reasons=["%s differs from the one recorded (SHA-256)" % f], run_dir=str(rd)); return out
        rep = X._read_json(rd / "run.json")
        reasons = _report_check(p, cell, rep)
        if reasons:
            out.update(state="altered", reasons=reasons, run_dir=str(rd)); return out
        out.update(state="done" if rep.get("execution_status") == "PINETS_EXECUTION_PASS" else "failed", run_dir=str(rd),
                   run_id=rep.get("run_id"), execution_status=rep.get("execution_status"), error=rep.get("error"))
        return out
    if len(started) > len(settled):
        out.update(state="interrupted", reasons=["an attempt was started and never finished"])
    return out


def _counters(ev):
    return {"pinets_attempts": sum(e.get("event") == "attempt_started" for e in ev),
            "node_identity": sum(e.get("event") == "node_identity" for e in ev)}


def status(root, name="moved-line", rid=None, lang="en"):
    d = _locate(root, name, rid)
    p, ev, problems = _load(d)
    if problems:
        return {"ok": False, "replay_id": d.name, "problems": problems, "pinets_calculations": 0}
    cells = [cell_state(d, p, ev, c) for c in p["cells"]]
    cnt = _counters(ev)
    remaining = [c["cell"] for c in cells if c["state"] in ("planned", "interrupted", "invalid")]
    fr = lang == "fr"
    reading = ("%d calcul(s) sur %d terminé(s) ; %d tentative(s) PineTS sur un plafond de %d ; %d appel(s) d'identité Node." if fr else
               "%d of %d calculation(s) done; %d PineTS attempt(s) out of a ceiling of %d; %d Node identity call(s).") % (
        sum(c["state"] == "done" for c in cells), len(cells), cnt["pinets_attempts"], p["budget"]["ceiling"], cnt["node_identity"])
    if remaining:
        reading += (" Reste : %s (local-test replay run)." if fr else " Left: %s (local-test replay run).") % ", ".join(remaining)
    return {"ok": True, "replay_id": d.name, "replay_dir": str(d), "bar": p["bar"],
            "confirmed": any(e.get("event") == "confirmed" for e in ev), "cells": cells, "remaining": remaining,
            "budget": {"planned": p["budget"]["planned"], "ceiling": p["budget"]["ceiling"], "attempts_used": cnt["pinets_attempts"],
                       "attempts_left": max(0, p["budget"]["ceiling"] - cnt["pinets_attempts"])},
            "counters": cnt, "pinets_calculations": 0, "reading": reading}


def run(root, name="moved-line", rid=None, confirm=None, max_runs=None, lang="en"):
    root = Path(root)
    d = _locate(root, name, rid)
    with X._Lock(d):
        p, ev, problems = _load(d)
        if problems:
            return {"ok": False, "replay_id": d.name, "problems": problems, "pinets_calculations": 0}
        if not any(e.get("event") == "confirmed" for e in ev):
            rec = next(e for e in ev if e.get("event") == "plan_recorded")
            if not confirm or X._sha_bytes(confirm.encode()) != rec.get("confirmation_token_sha256"):
                return {"ok": False, "replay_id": d.name, "pinets_calculations": 0,
                        "error": "not confirmed: show the plan (local-test replay plan) and run with --confirm <token> "
                                 "after the holder's explicit confirmation"}
            ev.append(X._append(d, {"event": "confirmed"}))
        for e in [x for x in ev if x.get("event") == "attempt_started"]:
            if not any(x.get("event") in ("attempt_finished", "attempt_recovered", "attempt_abandoned")
                       and x.get("cell") == e["cell"] and x.get("attempt") == e["attempt"] for x in ev):
                cell = next(c for c in p["cells"] if c["id"] == e["cell"])
                rd = d / e["run_dir"]; rep = X._read_json(rd / "run.json") if (rd / "run.json").is_file() else None
                reasons = (_report_check(p, cell, rep) if rep else ["no report"]) + ([] if (rd / "graphics.json").is_file() else ["no annex"])
                ev.append(X._append(d, dict({"event": "attempt_recovered", "valid": True, "report_sha256": X._sha_file(rd / "run.json"),
                                              "annex_sha256": X._sha_file(rd / "graphics.json"), "run_id": rep.get("run_id")}
                                             if not reasons else {"event": "attempt_abandoned", "valid": False, "reasons": reasons},
                                             cell=cell["id"], attempt=e["attempt"], run_dir=e["run_dir"])))
        todo = [c for c in p["cells"] if cell_state(d, p, ev, c)["state"] in ("planned", "interrupted", "invalid")]
        if not todo:                                   # rereading a finished replay starts no program at all
            return {"ok": True, "replay_id": d.name, "stopped": None, "new_pinets_attempts": 0, "pinets_calculations": 0,
                    "status": status(root, name, d.name, lang)}
        identity, node_ev = X.engine_identity(root)
        ev.append(X._append(d, node_ev))
        if identity != p["engine"]:
            ev.append(X._append(d, {"event": "engine_differs", "now": identity, "plan": p["engine"]}))
            return {"ok": False, "replay_id": d.name, "pinets_calculations": 0,
                    "error": "the engine differs from the plan: nothing is computed (now %s, plan %s)" % (identity, p["engine"])}
        new, stop = 0, None
        for cell in todo:
            st = cell_state(d, p, ev, cell)
            if _counters(ev)["pinets_attempts"] >= p["budget"]["ceiling"]:
                stop = "ceiling"; break
            if max_runs is not None and new >= max_runs:
                stop = "max-runs"; break
            n, rd = X._attempt_dir(d / "cells" / cell["id"], st["attempts"])
            rel = str(rd.relative_to(d))
            ev.append(X._append(d, {"event": "attempt_started", "cell": cell["id"], "attempt": n, "run_dir": rel}))
            try:
                proc, rep, _ = local_test.execute(root, rd, d / p["source"]["file"], d / _dataset(p, cell)["file"], graphics=True)
                code, err = proc.returncode, proc.stderr.strip()[-300:]
            except KeyboardInterrupt:
                ev.append(X._append(d, {"event": "attempt_interrupted", "cell": cell["id"], "attempt": n}))
                raise
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                rep, code, err = {}, None, str(exc)[:300]
            new += 1
            reasons = _report_check(p, cell, rep) if rep else ["no report (runner exit %s): %s" % (code, err)]
            if rep and not (rd / "graphics.json").is_file():
                reasons.append("no graphics annex (runner exit %s): %s" % (code, err))
            ev.append(X._append(d, {"event": "attempt_finished", "cell": cell["id"], "attempt": n, "run_dir": rel,
                                    "valid": not reasons, "reasons": reasons,
                                    "report_sha256": X._sha_file(rd / "run.json") if (rd / "run.json").is_file() else None,
                                    "annex_sha256": X._sha_file(rd / "graphics.json") if (rd / "graphics.json").is_file() else None,
                                    "run_id": rep.get("run_id"), "execution_status": rep.get("execution_status"),
                                    "runner_exit_code": code}))
        if stop:
            ev.append(X._append(d, {"event": "run_stopped", "reason": stop, "new_pinets_attempts": new}))
        return {"ok": True, "replay_id": d.name, "stopped": stop, "new_pinets_attempts": new, "pinets_calculations": new,
                "status": status(root, name, d.name, lang)}


# ---------------------------------------------------------------- reading

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def objects(root, run_dir, family="lines", lang="en"):
    """Drawing objects of ONE run from its verified annex (reader contract v1), as the final state of that run.
    Each line: its end points (bar index, price) and what is unverifiable, field by field. Reads files only."""
    run_dir = Path(run_dir)
    c = local_test.check(root, run_dir)
    rep = X._read_json(run_dir / "run.json") or {}
    ds = X._read_json(run_dir / "dataset.json") or {}
    bars = ds.get("bars") or []
    out = {"run_id": rep.get("run_id"), "source_revision_sha256": rep.get("source_sha256"), "dataset_sha256": rep.get("dataset_sha256"),
           "bars": [0, len(bars) - 1], "annex_verified": c["ok"], "scope": "final-state", "family": family,
           "note": _t("final_only", lang), "lines": []}
    if not c["ok"]:
        out.update(refusal_code=c["code"], refusal_detail=c["detail"]); return out
    g = X._read_json(run_dir / "graphics.json") or {}
    times = {b["t"]: i for i, b in enumerate(bars)}
    for o in (g.get("drawings") or {}).get(family) or []:
        line, unver = {"id": o.get("id"), "xloc": o.get("xloc")}, []
        for end, (kx, ky) in (("start", ("x1", "y1")), ("end", ("x2", "y2"))):
            x, y = o.get(kx), o.get(ky)
            pt = {}
            if not _num(x):
                unver.append("%s: absent or not a finite number" % kx)
            elif o.get("xloc") == "bi":
                pt["bar"] = int(x) if float(x).is_integer() else x
            elif o.get("xloc") == "bt":
                if x in times:
                    pt["bar"], pt["time"] = times[x], x
                else:
                    pt["time"] = x; unver.append("%s: time %s is not the open time of a bar of this run's dataset" % (kx, x))
            else:
                unver.append("xloc %r: the bar of %s cannot be read" % (o.get("xloc"), kx))
            if _num(y):
                pt["price"] = y
            else:
                unver.append("%s: absent or not a finite number" % ky)
            line[end] = pt
        line["unverifiable"] = unver
        out["lines"].append(line)
    return out


def _witness(full_rep, pre_rep, key, bar):
    a = (((full_rep.get("normalized") or {}).get("plots") or {}).get(key))
    b = (((pre_rep.get("normalized") or {}).get("plots") or {}).get(key))
    if not isinstance(a, list) or not isinstance(b, list):
        return {"series": key, "equal": False, "why": "witness series missing in a report"}
    if len(b) != bar + 1 or len(a) <= bar:
        return {"series": key, "equal": False, "why": "witness series lengths %d and %d do not cover bars 0..%d" % (len(a), len(b), bar)}
    diff = next((i for i in range(bar + 1) if a[i] != b[i]), None)
    return {"series": key, "bars_compared": bar + 1, "equal": diff is None, "first_difference": diff}


def prefix_check(d, p, full, pre):
    """The replay's own check of the two calculations (never the ordinary comparability rule)."""
    fd, xd = Path(full["run_dir"]), Path(pre["run_dir"])
    fr, xr = X._read_json(fd / "run.json") or {}, X._read_json(xd / "run.json") or {}
    fds, xds = X._read_json(fd / "dataset.json") or {}, X._read_json(xd / "dataset.json") or {}
    b = p["bar"]
    po = (xds.get("descriptor") or {}).get("prefix_of") or {}
    checks = {
        "parent_dataset_is_the_planned_one": X._sha_file(fd / "dataset.json") == p["parent"]["sha256"],
        "prefix_dataset_is_the_planned_one": X._sha_file(xd / "dataset.json") == p["prefix"]["sha256"],
        "prefix_names_its_parent_and_range": po.get("sha256") == p["parent"]["sha256"] and po.get("first_bar") == 0 and po.get("last_bar") == b,
        "prefix_has_%d_bars" % (b + 1): len(xds.get("bars") or []) == b + 1,
        "prefix_bars_equal_parent_bars_0_%d" % b: (xds.get("bars") or []) == (fds.get("bars") or [])[:b + 1],
        "same_source_revision": fr.get("source_sha256") == xr.get("source_sha256") == p["source"]["sha256"],
        "same_engine": all(fr.get(k) == xr.get(k) == p["engine"][k] for k in p["engine"]),
        "configuration_empty_in_both": fr.get("configuration") == xr.get("configuration") == {},
        "both_pass": fr.get("execution_status") == xr.get("execution_status") == "PINETS_EXECUTION_PASS",
        "both_annexes_verified": local_test.check(None, fd)["ok"] and local_test.check(None, xd)["ok"],
    }
    w = _witness(fr, xr, p["witness_series"], b)
    checks["witness_equal_on_bars_0_%d" % b] = w["equal"]
    return {"checks": checks, "passed": all(checks.values()), "witness": w,
            "run_ids": {"full": fr.get("run_id"), "prefix": xr.get("run_id")},
            "datasets": {"parent": p["parent"]["sha256"], "prefix": p["prefix"]["sha256"], "range": [0, b]},
            "source_revision_sha256": p["source"]["sha256"], "engine": p["engine"],
            "rule": "own check of the prefix: the datasets differ on purpose; the ordinary comparability rule is not used"}


def result(root, name="moved-line", rid=None, lang="en"):
    d = _locate(root, name, rid)
    p, ev, problems = _load(d)
    if problems:
        return {"ok": False, "replay_id": d.name, "problems": problems, "pinets_calculations": 0}
    b, n = p["bar"], p["parent"]["bars"]
    st = {c["id"]: cell_state(d, p, ev, c) for c in p["cells"]}
    out = {"ok": True, "replay_id": d.name, "question": p["question"]["fr" if lang == "fr" else "en"], "bar": b,
           "pinets_calculations": 0, "counters": _counters(ev), "status_experimental": "EXPERIMENTAL",
           "not_observed_on_screen": True, "cells": {k: {x: v.get(x) for x in ("state", "attempts", "run_id", "reasons")} for k, v in st.items()}}
    if st["full"]["state"] == "done":
        out["full_run"] = dict(objects(root, st["full"]["run_dir"], p["family"], lang), label=_t("full", lang, n - 1, b))
    if st["prefix"]["state"] == "done":
        out["at_bar"] = dict(objects(root, st["prefix"]["run_dir"], p["family"], lang), label=_t("prefix", lang, b, b))
    why = []
    if st["prefix"]["state"] != "done":
        why.append("the calculation stopped at bar %d is %s (local-test replay run)" % (b, st["prefix"]["state"]))
    if st["full"]["state"] != "done":
        why.append("the full run is %s: the prefix check needs it" % st["full"]["state"])
    if not why:
        pc = prefix_check(d, p, st["full"], st["prefix"])
        out["prefix_check"] = pc
        out["witness_note"] = _t("witness", lang, p["witness_series"], b, b)
        if not pc["passed"]:
            why.append("prefix check failed: %s" % ", ".join(k for k, v in pc["checks"].items() if not v))
        if not out["at_bar"]["annex_verified"]:
            why.append("the annex of the prefix run is not verified (%s)" % out["at_bar"].get("refusal_code"))
        elif not out["at_bar"]["lines"]:
            why.append("no %s in the final state of the prefix run" % p["family"])
        for ln in out["at_bar"].get("lines") or []:
            if ln["unverifiable"]:
                why.append("line %s: %s" % (ln["id"], "; ".join(ln["unverifiable"])))
    if p["last_bar_builtins_read"]:
        why.append("the source reads %s, whose value depends on where the data ends: a calculation stopped at bar %d may "
                   "differ from the full run at that bar" % (", ".join(x["builtin"] for x in p["last_bar_builtins_read"]), b))
    out["position_at_bar"] = {"status": "not_established" if why else "established_by_prefix", "why": why,
                              "from_run": (st["prefix"].get("run_id") if not why else None)}
    if "full_run" not in out and st["full"]["state"] != "done":
        out["full_run_note"] = _t("final_only", lang)
    return out
