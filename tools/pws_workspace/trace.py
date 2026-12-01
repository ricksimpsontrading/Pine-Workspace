# SPDX-License-Identifier: Apache-2.0
"""Which Pine call of the computed revision produced a series of ONE existing run (H1, EXPERIMENTAL).

Read only: no PineTS calculation, no Node call, no browser. The run's own files are used, never the work script:

  run.json        well formed (qualify.report_reasons); run_id, source revision, dataset, engine;
  graphics.json   the reader contract v1 (local_test.check);
  source copy     the copy of the source kept in the run folder (local-test.json `source_snapshot`, or its only .pine
                  file), whose SHA-256 must equal the report's `source_sha256`; a copy put back later is announced by
                  a `restored-source.json` next to it and said to be restored.

The link from a series to a call is established only by a literal title: one series of the annex carries the
key, its title is borne by exactly one series of a compatible kind and by exactly one compatible output call of
the verified copy (impact.parse). Otherwise it is ambiguous (candidate lines given) or unverifiable (the missing
proof named). Call order (`callsite`), names made by the engine (`#0`, `Line#1`) and colors may explain an
ambiguity; they never choose a line.

An observation in Vela is a separate, optional proof: a recorded `local-test observe` result (`--observation FILE`
or `observations.jsonl` in the run folder) is attached only if it names the same run, series and bar; the value
of Vela's crosshair event and the data window text are kept apart; it is an earlier observation, not repeated."""
import hashlib
import json
import re
from pathlib import Path

from . import impact, local_test, qualify

ENGINE_NAME = re.compile(r"^#\d+$")
KIND_FUNCS = {"hline": {"hline"}, "shape": {"plotshape"}, "char": {"plotchar"}, "fill": {"fill"},
              "background": {"bgcolor"}, "barcolor": {"barcolor"}}
PLOT_FAMILY = {"plot", "plotarrow", "plotcandle", "plotbar"}

READ = {
    "established": {"fr": "Lien établi : la série %s (titre « %s ») vient de la ligne %d de la copie vérifiée du source de ce run (révision %s) : %s",
                    "en": "Link established: series %s (title '%s') comes from line %d of the verified source copy of this run (revision %s): %s"},
    "ambiguous": {"fr": "Lien ambigu : la série %s (titre « %s ») ne désigne pas un seul appel de la révision %s ; lignes candidates : %s.",
                  "en": "Link ambiguous: series %s (title '%s') does not designate a single call of revision %s; candidate lines: %s."},
    "unverifiable": {"fr": "Lien invérifiable pour la série %s : %s.", "en": "Link unverifiable for series %s: %s."},
    "hints": {"fr": "L'ordre des appels, les noms ajoutés par le moteur et les couleurs peuvent expliquer l'ambiguïté ; ils ne suffisent pas à choisir une ligne.",
              "en": "Call order, names added by the engine and colors may explain the ambiguity; they are not enough to choose a line."},
    "obs": {"fr": "Observation antérieure dans Vela (relevé %s, non refaite maintenant, aucun navigateur ouvert) : valeur de l'événement du curseur %s ; texte de la fenêtre de données « %s ».",
            "en": "Earlier observation in Vela (record %s, not repeated now, no browser opened): value of the crosshair event %s; data window text '%s'."},
}


def _r(key, lang, *a):
    return READ[key]["fr" if lang == "fr" else "en"] % a


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _read_json(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _compatible(kind):
    return KIND_FUNCS.get(kind, PLOT_FAMILY)


def _source_copy(run_dir, rep):
    """(path or None, info). The copy of THIS run only."""
    lt = _read_json(run_dir / "local-test.json") or {}
    name = lt.get("source_snapshot")
    if name:
        cands = [run_dir / name]
    else:
        cands = sorted(run_dir.glob("*.pine"))
    info = {"expected_sha256": rep.get("source_sha256")}
    if not cands or not cands[0].is_file():
        info["problem"] = "no source copy in the run folder"
        return None, info
    if len(cands) > 1:
        info["problem"] = "several .pine files in the run folder and no source_snapshot named: %s" % ", ".join(p.name for p in cands)
        return None, info
    p = cands[0]
    info.update(file=p.name, sha256=_sha(p))
    info["matches_report"] = info["sha256"] == rep.get("source_sha256")
    rs = _read_json(run_dir / "restored-source.json")
    if isinstance(rs, dict) and rs.get("file") == p.name:
        info["restored"] = {k: rs.get(k) for k in ("from", "sha256", "restored_at", "note")}
    if not info["matches_report"]:
        info["problem"] = "the SHA-256 of the source copy (%s) differs from the report's source_sha256 (%s)" % (
            info["sha256"][:12], (rep.get("source_sha256") or "none")[:12])
        return None, info
    return p, info


def _observations(run_dir, extra):
    recs, files = [], ([Path(extra)] if extra else []) + [run_dir / "observations.jsonl"]
    for f in files:
        if not f.is_file():
            continue
        text = f.read_text(encoding="utf-8").strip()
        items = []
        try:
            j = json.loads(text)
            items = j if isinstance(j, list) else [j]
        except ValueError:
            for line in text.splitlines():
                try:
                    items.append(json.loads(line))
                except ValueError:
                    continue
        recs += [dict(x, _file=f.name) for x in items if isinstance(x, dict)]
    return recs


def _observation(run_dir, rep, key, bar, extra, lang):
    recs = [x for x in _observations(run_dir, extra) if x.get("run_id") == rep.get("run_id") and x.get("series") == key]
    if not recs:
        return {"status": "none", "note": "no recorded observation of this run and series"}
    if bar is None:
        return {"status": "not_attached", "bars_recorded": sorted({x.get("bar") for x in recs if isinstance(x.get("bar"), int)}),
                "note": "an observation is attached only for the bar concerned (--bar)"}
    hit = next((x for x in recs if x.get("bar") == bar and x.get("status") == "observed"), None)
    if not hit:
        return {"status": "not_attached", "note": "no observed record for bar %d (records: %s)" % (
            bar, "; ".join("bar %s %s" % (x.get("bar"), x.get("status")) for x in recs))}
    pts = (((rep.get("normalized") or {}).get("plots") or {}).get(key)) or []
    rv = pts[bar].get("v") if 0 <= bar < len(pts) and isinstance(pts[bar], dict) else None
    return {"status": "attached", "earlier": True, "record": hit["_file"], "record_copied_from": hit.get("copied_from"),
            "bar": bar, "bar_time": hit.get("bar_time"),
            "pane": hit.get("pane"), "cursor_pane": hit.get("cursor_pane"), "vela": hit.get("vela"),
            "vela_event_value": hit.get("vela_event_value"), "datawindow_text": hit.get("datawindow"),
            "report_value": rv, "event_equals_report": hit.get("vela_event_value") == rv,
            "limit": hit.get("limit") or "value held by Vela for its series at that bar, not the drawn pixels",
            "reading": _r("obs", lang, hit["_file"], hit.get("vela_event_value"), hit.get("datawindow"))}


def trace(root, run_dir, key, bar=None, observation=None, lang="en"):
    run_dir = Path(run_dir)
    out = {"ok": True, "series_key": key, "pinets_calculations": 0, "node_calls": 0, "status": None, "why": [],
           "status_experimental": "EXPERIMENTAL"}
    rep = _read_json(run_dir / "run.json")
    bad = [r for r in qualify.report_reasons(rep, rep) if r.startswith("malformed_report_a")] if rep is not None else ["no run.json"]
    if bad:
        out.update(status="unverifiable", why=["the run report is missing or malformed: %s" % ", ".join(bad)])
        out["reading"] = _r("unverifiable", lang, key, out["why"][0]); return out
    out["run"] = {"run_id": rep.get("run_id"), "revision_sha256": rep.get("source_sha256"), "dataset_sha256": rep.get("dataset_sha256"),
                  "engine": {k: rep.get(k) for k in ("pinets_version", "executor_fingerprint", "normalization_schema")},
                  "execution_status": rep.get("execution_status")}
    rev = (rep.get("source_sha256") or "")[:12]
    chk = local_test.check(root, run_dir)
    out["annex_check"] = {k: chk.get(k) for k in ("ok", "code", "detail")}
    src, info = _source_copy(run_dir, rep)
    out["source_copy"] = info
    if not chk["ok"]:
        out["why"].append("the graphics annex fails the reader contract v1 [%s] %s" % (chk.get("code"), chk.get("detail")))
    if src is None:
        out["why"].append(info["problem"])
    series = (_read_json(run_dir / "graphics.json") or {}).get("series") if chk["ok"] else None
    s = next((x for x in series or [] if isinstance(x, dict) and x.get("key") == key), None)
    if chk["ok"] and s is None:
        out["why"].append("no series %r in this run (annex keys: %s)" % (key, ", ".join(x.get("key", "?") for x in series or [])))
    if out["why"]:
        out["status"] = "unverifiable"
        out["reading"] = _r("unverifiable", lang, key, "; ".join(out["why"]))
        out["observation"] = _observation(run_dir, rep, key, bar, observation, lang)
        return out
    title, kind = s.get("title"), s.get("kind")
    out["series"] = {"key": key, "title": title, "kind": kind, "callsite": s.get("callsite"), "color": (s.get("options") or {}).get("color")}
    text = src.read_text(encoding="utf-8")
    lines = text.splitlines()
    parsed = impact.parse(text)
    if parsed.get("problem"):
        out.update(status="unverifiable", why=["the source copy does not parse: %s" % parsed["problem"]])
        out["reading"] = _r("unverifiable", lang, key, out["why"][0]); return out
    funcs = _compatible(kind)
    calls = [o for o in parsed["outputs"] if o["func"] in funcs]
    same_series = [x for x in series if isinstance(x, dict) and x.get("title") == title and _compatible(x.get("kind")) == funcs]

    def cand(o):
        return {"line": o["line"], "lines": o["lines"], "func": o["func"], "title": o["title"],
                "text": "\n".join(lines[i - 1] for i in o["lines"] if 0 < i <= len(lines)), "style": o.get("style")}

    literal = [o for o in calls if o["title"] == title]
    engine_named = bool(ENGINE_NAME.match(title or "")) or key != title
    hints = {"callsite": s.get("callsite"), "engine_name": key if engine_named else None, "series_color": out["series"]["color"],
             "series_with_this_title": [{"key": x.get("key"), "callsite": x.get("callsite"), "color": (x.get("options") or {}).get("color")} for x in same_series]}
    if len(literal) == 1 and len(same_series) == 1 and key == title and not ENGINE_NAME.match(title or ""):
        o = literal[0]
        out.update(status="established", call=cand(o),
                   basis="the literal title %r is borne by exactly one series of a compatible kind (%s) and by exactly one "
                         "compatible output call (%s@%d) of the verified source copy" % (title, kind, o["func"], o["line"]))
        out["reading"] = _r("established", lang, key, title, o["line"], rev, out["call"]["text"].strip())
    else:
        if literal:
            cands = literal
            why = ("%d compatible calls carry the title %r" % (len(literal), title)) if len(literal) > 1 else \
                  ("%d series of the annex carry the title %r (engine name %r)" % (len(same_series), title, key))
        elif ENGINE_NAME.match(title or ""):
            cands = [o for o in calls if o["title"] is None]
            why = "the name %r is made by the engine, not a literal title of the source; %d compatible call(s) have no literal title" % (key, len(cands))
        else:
            cands = []
        if not cands:
            out.update(status="unverifiable", why=["no compatible output call (%s) of this revision carries the title %r" % ("/".join(sorted(funcs)), title)])
            out["reading"] = _r("unverifiable", lang, key, out["why"][0])
        else:
            out.update(status="ambiguous", candidates=[cand(o) for o in cands], why=[why], hints=hints, hints_note=_r("hints", lang))
            out["reading"] = _r("ambiguous", lang, key, title, rev, ", ".join(str(o["line"]) for o in cands)) + " " + _r("hints", lang)
    out["observation"] = _observation(run_dir, rep, key, bar, observation, lang)
    return out
