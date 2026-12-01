# SPDX-License-Identifier: Apache-2.0
"""Claude Code's judgement of an examined result (spec 24.4.9): EXPECTED, UNEXPECTED or UNRESOLVED,
with its reason, recorded BESIDE the expectation declared before reading (`expectations.json`) and
the measured facts (`latest.json`, the runs), which it never rewrites. The verdict of `next` says
which check to make; it is kept with the judgement as the state at that time, never as the judgement.

A judgement is bound to the output examined, the expectation, both runs and their revisions. It stays
readable after a new save, with its original references. It is refused while the result of the
requested revision does not exist, and when the expectation was declared against another reference
than the one the result is compared with. An output whose effect is not measured can only be judged
UNRESOLVED. Reads and writes the session files only: no program is started."""
import hashlib
import json
import re
from pathlib import Path

from . import annex_reader, judgement_basis, live, local_test, recommend, scan

FILE = "judgements.json"
SCHEMA = "pws-cc-judgements-v1"
VERDICTS = ("EXPECTED", "UNEXPECTED", "UNRESOLVED")
NOTE = ("the judgement is Claude Code's, against the request, the impact inventory, what was announced unchanged and what "
        "was intended to change (spec 24.4.9); the expectation (declared before reading) and the facts (measured) are "
        "quoted as they were; next_check_at_judgement is next's advice at that time, not the judgement")


def _refused(why, **extra):
    return dict({"ok": False, "recorded": False, "refused": why, "engine_invocations": 0}, **extra)


def _run_ref(r):
    return {"run_id": r.get("run_id"), "revision_sha256": r.get("revision_sha256"), "run_dir": r.get("run_dir")}


def _known_outputs(exp, cw, res):
    names = set((exp or {}).get("outputs") or {})
    for d in (cw.get("run_dir"), res.get("run_dir")):
        inv = recommend._series_inventory(d) if d else {"report": {}, "annex": {}}
        names |= set(inv.get("report") or {}) | set(inv.get("annex") or {})
    return names


def judge(root, output, verdict, because, cites=None):
    root = Path(root)
    verdict = (verdict or "").strip().upper()
    if verdict not in VERDICTS:
        return _refused("the verdict must be EXPECTED, UNEXPECTED or UNRESOLVED (spec 24.4.9), not %r" % verdict)
    if not (because or "").strip():
        return _refused("a judgement needs its reason (--because): what was asked, what the impact inventory said, what was "
                        "announced unchanged or intended to change, and what was measured")
    if not output:
        return _refused("--output is required: the output examined")
    st = live.status(root)
    if not st.get("ok"):
        return _refused("no local test session: nothing to judge")
    req = st["requested"]["revision_sha256"]
    res = st.get("result") or {}
    if not st.get("fresh") or res.get("revision_sha256") != req:
        being = (st.get("computing") or {}).get("revision_sha256") == req
        return _refused("the result of the requested revision %s does not exist yet (%s): there is nothing to judge. Wait for "
                        "it (local-test next --wait 120), read it, then judge" % (req[:12], "being computed" if being else "not computed"),
                        requested_revision=req, last_result={k: res.get(k) for k in ("run_id", "revision_sha256", "state")} if res else None)
    if res.get("state") != "ok":
        return _refused("the computation of revision %s did not give a result (%s): read it first (local-test inspect --work)"
                        % (req[:12], res.get("state")), requested_revision=req)
    wd = live.work_dir(root, st["session"]["slug"])
    exp = (live._read_json(wd / live.EXPECT) or {}).get(req)
    if not exp:
        return _refused("no expectation was declared for revision %s: a judgement is made against the expectation declared "
                        "before reading (local-test expect ...)" % req[:12], requested_revision=req)
    lt = live.read_latest(root, st["session"])
    rec = recommend._for_result(st, lt, exp, root=root)
    q = lt.get("qualification") if (lt.get("result") or {}).get("run_id") == res.get("run_id") else None
    cw = (q or {}).get("compared_with") or {}
    if not q or not cw.get("run_id"):
        return _refused("revision %s has no comparable reference in this session: nothing was measured between two runs"
                        % req[:12], requested_revision=req)
    # an expectation is declared against one reference: after a return to an earlier revision, the comparison may
    # use another one, to which the expectation does not apply
    for key in ("reference", "impact_reference"):
        if key not in exp:
            continue
        declared = exp.get(key) if isinstance(exp.get(key), dict) else {}
        if declared.get("revision_sha256") != cw.get("revision_sha256"):
            return _refused("the expectation of revision %s was declared against %s; the result is compared with revision %s "
                            "(run %s): it does not apply to this comparison. Declare the expectation again (local-test "
                            "expect ...), then judge" % (
                                req[:12], "the reference revision %s (run %s)" % ((declared.get("revision_sha256") or "?")[:12],
                                                                                 declared.get("run_id"))
                                if declared else "no reference result", (cw.get("revision_sha256") or "?")[:12], cw.get("run_id")),
                            requested_revision=req)
    if output not in _known_outputs(exp, cw, res):
        return _refused("no output %r in the expectation or in either run (%s)" % (output, ", ".join(sorted(_known_outputs(exp, cw, res)))),
                        requested_revision=req)
    pred = (exp.get("outputs") or {}).get(output)
    kind = (rec.get("next_check") or {}).get("kind")
    if kind in ("not-comparable", "unverifiable"):
        facts = {"measured": False, "observed": "not measured: %s" % (rec["next_check"].get("reason") or rec["next_check"].get("summary")),
                 "limit": {"kind": kind}}
    else:
        facts = recommend.output_facts(q, cw, res, output, facet=(pred or {}).get("facet") or "values")
    if not facts["measured"] and verdict != "UNRESOLVED":
        return _refused("the effect of %s is not measured (%s): only UNRESOLVED can be recorded, the evidence does not decide"
                        % (output, facts["observed"]), requested_revision=req, facts=facts)
    facet = (pred or {}).get("facet") or "values"
    holder = exp.get("declared_by_holder") if isinstance(exp.get("declared_by_holder"), dict) else None
    # announced = what the holder declared; the facets --from-impact added are kept apart (an older expectation that
    # does not separate them gives its merged list, and no separate suggestion)
    announced = (holder.get("unchanged") or []) if holder else (exp.get("unchanged") or [])
    against = {
        "request": exp.get("note"),
        "impact_inventory": ({"status": pred.get("status"),
                              "because": next((x.get("because") for x in exp.get("impact") or [] if x.get("output") == output), None)}
                             if pred else None),
        "announced_unchanged": announced,
        "impact_suggested_unchanged": sorted(set(exp.get("unchanged") or []) - set(announced)) if holder else None,
        "intended_to_change": exp.get("change") or [],                  # declared by the holder
        "impact_may_change": exp.get("may_change") or [],               # allowed by the impact inventory, not a wish
        "facet": facet,
        "facet_announced_unchanged_but_changed": bool(facts.get("changed")) and facet in announced,
    }
    now = live._now()
    # the structured basis (F2): the judgement's own runs, confined to the product, and the facts Claude Code cites
    slug, refs = st["session"]["slug"], {}
    for role, r in (("reference", cw), ("result", res)):
        place, rel = _place(slug, r.get("run_dir"), local_test.RUNTIME)
        ok = place == "inside" and _here(root, rel) is not None and (Path(root) / rel).is_dir()
        refs[role] = {"run_id": r.get("run_id"), "revision_sha256": r.get("revision_sha256"), "rel": str(rel) if ok else None}
    if any(v["rel"] is None for v in refs.values()):
        if cites:
            return _refused("a run of this judgement is not in the product's folder: no structured basis can refer to it",
                            requested_revision=req)
        basis = None
    else:
        basis, err = judgement_basis.build(root, output, verdict, exp, pred, facts, refs["reference"], refs["result"], cites, now)
        if err:
            return _refused(err, requested_revision=req)
    entry = {
        "id": hashlib.sha256(("%s|%s|%s" % (req, output, now)).encode()).hexdigest()[:12],
        "judged_at": now, "output": output, "verdict": verdict, "because": because.strip(),
        "revision_sha256": req, "work_source": st["session"]["work_source"],
        "expectation": {k: exp.get(k) for k in ("revision_sha256", "declared_at", "result_already_finished", "change", "unchanged",
                                                 "may_change", "note", "impact_reference", "reference", "declared_by_holder")}
                       | {"for_output": pred},
        "runs": {"reference": _run_ref(cw), "result": _run_ref(res)},
        "facts": facts,
        "against": against,
        "next_check_at_judgement": {k: (rec.get("next_check") or {}).get(k) for k in ("kind", "reason", "series", "bar")},
        "missing_at_judgement": rec.get("missing") or [],
        "basis": basis,
    }
    path = wd / FILE
    data = live._read_json(path) or {"schema": SCHEMA, "judgements": []}
    # a judgement replaces only a previous one of the same output and revision made against the same declared
    # expectation; a judgement against another expectation (e.g. the change re-declared as intended) stands beside it
    previous = [j for j in data["judgements"] if j.get("revision_sha256") == req and j.get("output") == output
                and (j.get("expectation") or {}).get("declared_at") == exp.get("declared_at") and not j.get("superseded_by")]
    for j in previous:
        j["superseded_by"] = entry["id"]
    data["judgements"].append(entry)
    live._write_json(path, data)
    out = {"ok": True, "recorded": True, "judgement": entry, "superseded": [j["id"] for j in previous],
           "engine_invocations": 0, "note": NOTE}
    if judgement_basis.warning(basis):
        out["basis_warning"] = judgement_basis.warning(basis)
    return out


# ---------------------------------------------------------------- reading the judgements of one product
# A product's judgements are read from its own files only: work/<product>/judgements.json and its runs
# under pine-local-test/<product>/. A recorded path is located by its place in the product's folder of
# THIS workspace; a path or a symbolic link leading anywhere else is "outside the product": its target is
# not read and its path, content and identifiers are not shown. Reading writes nothing and starts nothing.

OUTSIDE = "reference outside the product"
CALIBRATION = Path("tools") / "pine_exec" / "calibration" / "capabilities.json"
ENGINE_FIELDS = ("pinets_version", "executor_fingerprint", "normalization_schema")
READ_NOTE = ("three parts per judgement: `historical` is the judgement as recorded (verdict, expectation, runs and next's "
             "advice at that time, never re-derived; its free texts — Claude Code's reason, the request note — are not "
             "returned, see `withheld`); `history` is its place among the judgements of the same output and revision; "
             "`check_now` is what can be checked at this reading, from the files on disk, without any computation. "
             "`explanation_from_verified_runs` is built now from the two checked runs, not the historical reason. The "
             "facts of a judgement were measured when it was made")
CALIBRATION_NOTE = ("agreement with the recorded calibration reference compares the engine identity written in each run "
                    "report with the one written in tools/pine_exec/calibration/capabilities.json; it is neither a check "
                    "of today's installation nor a new computation")


def _valid_slug(slug):
    return (isinstance(slug, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", slug) is not None
            and ".." not in slug and slug not in ("work", "datasets"))


def _here(root, rel):
    """The real path of root/rel when no symbolic link along rel leads elsewhere, else None."""
    root_real = Path(root).resolve(); want = root_real / rel
    try:
        real = (Path(root) / rel).resolve()
    except (OSError, RuntimeError):
        return None
    return want if real == want else None


def _place(slug, recorded, where):
    """Where a recorded path designates, in this workspace, an entry of the product's own folder:
    (`inside`, relative path) for …/<where>/<slug>/<name>; (`outside`, None) for anything else."""
    if not isinstance(recorded, str) or not recorded:
        return "unrecorded", None
    parts = Path(recorded).parts
    tail = tuple(Path(where).parts) + (slug,)
    if len(parts) <= len(tail) or tuple(parts[-len(tail) - 1:-1]) != tail or parts[-1] in (".", ".."):
        return "outside", None
    return "inside", Path(where) / slug / parts[-1]


def _calibration(root):
    d = live._read_json(Path(root) / CALIBRATION) or {}
    env = d.get("environment") if isinstance(d.get("environment"), dict) else {}
    if not all(isinstance(env.get(k), str) and env.get(k) for k in ENGINE_FIELDS):
        return None
    caps = d.get("capabilities") if isinstance(d.get("capabilities"), dict) else {}
    by = {}
    for v in caps.values():
        s = (v or {}).get("calibration_status") or "unknown"
        by[s] = by.get(s, 0) + 1
    return {"reference": {k: env[k] for k in ENGINE_FIELDS}, "calibrated_at": env.get("calibrated_at"),
            "capabilities_by_calibration_status": by,
            "not_current": sorted(k for k, v in caps.items() if (v or {}).get("calibration_status") != "CURRENT"),
            "file": str(CALIBRATION)}


def _short(v):
    return v[:12] if isinstance(v, str) and len(v) == 64 else v


def _engine(rep, calib):
    run = {k: rep.get(k) for k in ENGINE_FIELDS}
    shown = {k: _short(v) for k, v in run.items()}
    if calib is None:
        return {"agreement": "indeterminable", "run": shown,
                "why": "no readable calibration reference (%s with its environment)" % CALIBRATION}
    absent = [k for k in ENGINE_FIELDS if not isinstance(run[k], str) or not run[k]]
    if absent:
        return {"agreement": "indeterminable", "run": shown, "why": "the run report does not record %s" % ", ".join(absent)}
    ref = calib["reference"]
    diff = [k for k in ENGINE_FIELDS if run[k] != ref[k]]
    if diff:
        return {"agreement": "differs from the recorded calibration reference", "run": shown,
                "fields": {k: {"run": _short(run[k]), "reference": _short(ref[k])} for k in diff}}
    out = {"agreement": "matches the recorded calibration reference", "run": shown, "calibrated_at": calib["calibrated_at"]}
    if calib["not_current"]:
        out["calibration_not_current"] = calib["not_current"]
    return out


def _file_check(root, rel, expected, what):
    """SHA-256 of a file of the run folder against the value its report records."""
    if not expected:
        return "not available (%s not recorded in the report)" % what
    real = _here(root, rel)
    if real is None:
        return OUTSIDE
    if not real.is_file():
        return "missing (%s absent, its SHA-256 is recorded in the report)" % rel.name
    return "consistent" if hashlib.sha256(real.read_bytes()).hexdigest() == expected else "differs"


def _check_run(root, slug, rec, calib):
    """What can be checked now about one run named by a judgement, from its own folder only."""
    kind, rel = _place(slug, rec.get("run_dir"), local_test.RUNTIME)
    if kind == "unrecorded":
        return {"state": "indeterminable", "why": "no run folder recorded", "engine": None}
    if kind == "outside":
        return {"state": OUTSIDE, "why": "the recorded run is not in this product's folder: it is not read", "engine": None}
    real = _here(root, rel)
    if real is None:
        return {"state": OUTSIDE, "why": "a symbolic link leads out of the product: it is not read", "engine": None}
    out = {"run_folder": str(rel),
           "recorded_at_another_location": rec.get("run_dir") not in (str(Path(root).resolve() / rel), str(Path(root) / rel))}
    if not real.is_dir():
        return dict(out, state="missing", why="no run folder at %s" % rel, engine=None)
    rp = _here(root, rel / "run.json")
    if rp is None:
        return dict(out, state=OUTSIDE, why="its report is a link out of the product: it is not read", engine=None)
    rep = live._read_json(rp) if rp.is_file() else None
    if not isinstance(rep, dict):
        return dict(out, state="missing" if not rp.is_file() else "changed",
                    why="no run report (run.json)" if not rp.is_file() else "the run report is not readable", engine=None)
    checks = {"identity": "as recorded" if (rep.get("run_id") == rec.get("run_id")
                                            and rep.get("source_sha256") == rec.get("revision_sha256")) else
              "differs (run_id or revision in the report is not the one recorded by the judgement)"}
    try:
        norm = rep.get("normalized")
        checks["normalized_payload"] = ("not available (no normalized payload in the report)" if norm is None else
                                        "consistent" if annex_reader.payload_sha256(norm) == rep.get("normalized_payload_sha256")
                                        else "differs")
    except (TypeError, ValueError, AttributeError, KeyError, RecursionError):
        checks["normalized_payload"] = "differs (the payload cannot be read)"
    checks["dataset"] = _file_check(root, rel / "dataset.json", rep.get("dataset_sha256"), "dataset_sha256")
    ga = rep.get("graphics_annex") if isinstance(rep.get("graphics_annex"), dict) else {}
    checks["chart_annex"] = _file_check(root, rel / "graphics.json", ga.get("sha256"), "graphics_annex")
    lt = _here(root, rel / "local-test.json")
    snap = (live._read_json(lt) or {}).get("source_snapshot") if lt is not None and lt.is_file() else None
    checks["source_snapshot"] = (_file_check(root, rel / snap, rep.get("source_sha256"), "source_sha256")
                                 if isinstance(snap, str) and snap and "/" not in snap and snap not in (".", "..") else
                                 "not available (no source snapshot recorded)")
    bad = [k for k, v in checks.items() if v == OUTSIDE or str(v).startswith("differs")]
    gone = [k for k, v in checks.items() if str(v).startswith("missing")]       # recorded in the report, absent on disk
    state = "; ".join(s for s in (("changed: " + ", ".join(bad)) if bad else None,
                                  ("incomplete: " + ", ".join(gone)) if gone else None) if s)
    out.update(checks=checks, state=state or "present, consistent with its record", engine=_engine(rep, calib))
    return out


def _scrub(value, hidden):
    if isinstance(value, dict):
        return {k: _scrub(v, hidden) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, hidden) for v in value]
    if isinstance(value, str):
        for h in hidden:
            if h in value:
                value = value.replace(h, OUTSIDE)
    return value


def _historical(root, j, slug, outside_roles=()):
    """The judgement as recorded; recorded paths shown relative to the product, and every reference outside
    the product replaced, with its identifiers, by OUTSIDE (and nothing of it read)."""
    hidden, keep = set(), {j.get("revision_sha256")}
    def run_ref(r, role=None):
        r = r if isinstance(r, dict) else {}
        kind, rel = _place(slug, r.get("run_dir"), local_test.RUNTIME)
        if kind == "inside" and (role in outside_roles or _here(root, rel) is None):
            kind = "outside"                               # a link out of the product, or found outside by the check
        if kind == "outside":
            hidden.update(x for x in (r.get("run_dir"), r.get("run_id")) if isinstance(x, str) and x)
            if isinstance(r.get("revision_sha256"), str):
                hidden.add(r["revision_sha256"])
            return {"run": OUTSIDE}
        keep.add(r.get("revision_sha256"))
        return {"run_id": r.get("run_id"), "revision_sha256": r.get("revision_sha256"), "run_folder": str(rel) if rel else None}
    runs = {role: run_ref((j.get("runs") or {}).get(role), role) for role in ("reference", "result")}
    exp = dict(j.get("expectation") or {})
    if isinstance(exp.get("impact_reference"), dict):
        exp["impact_reference"] = run_ref(exp["impact_reference"])
    kind, rel = _place(slug, j.get("work_source"), live.WORK)
    if kind == "inside" and _here(root, rel) is None:
        kind = "outside"
    if kind == "outside":
        hidden.add(j["work_source"])
    against = dict(j.get("against") or {})
    nxt = dict(j.get("next_check_at_judgement") or {})
    # free texts: written by Claude Code or the holder, of unknown provenance — never returned by this reading
    exp["note"] = _withheld(exp.get("note"), FREE_TEXT)
    against["request"] = _withheld(against.get("request"), FREE_TEXT)
    facts, missing = j.get("facts"), j.get("missing_at_judgement")
    if any(v == {"run": OUTSIDE} for v in list(runs.values()) + [exp.get("impact_reference")]):
        # texts PWS derived at judgement time from a run (or a source) outside the product: not attributable to it
        facts = _withheld(facts, DERIVED_OUTSIDE)
        missing = _withheld(missing, DERIVED_OUTSIDE)
        nxt["reason"] = _withheld(nxt.get("reason"), DERIVED_OUTSIDE)
        if isinstance(against.get("impact_inventory"), dict):
            against["impact_inventory"] = dict(against["impact_inventory"], because=_withheld(
                against["impact_inventory"].get("because"), DERIVED_OUTSIDE))
    h = {"output": j.get("output"), "verdict": j.get("verdict"), "because": _withheld(j.get("because"), FREE_TEXT),
         "judged_at": j.get("judged_at"),
         "revision_sha256": j.get("revision_sha256"), "work_copy": str(rel) if rel else (OUTSIDE if kind == "outside" else None),
         "expectation": exp, "runs": runs, "facts": facts, "against": against,
         "next_at_judgement": nxt, "missing_at_judgement": missing}
    hidden = {x for x in hidden if x not in keep and len(x) >= 8}
    return _scrub(h, sorted(hidden, key=len, reverse=True))


FREE_TEXT = ("free text written at judgement time (by Claude Code or the holder): PWS cannot establish that it concerns only "
             "this product, so this reading does not return it; it is kept unchanged in judgements.json")
DERIVED_OUTSIDE = ("derived at judgement time from a reference outside the product: not attributable to this product, so this "
                   "reading does not return it")


def _withheld(value, why):
    if value is None or value == "" or value == []:
        return value
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True) if not isinstance(value, str) else value
    return {"withheld": why, "recorded": True, "characters": len(raw)}


def _rebuilt(root, j, check):
    """An explanation built NOW from the two runs on disk, when both are present and consistent with their record:
    what the judged output did, bar by bar, with the values at the decisive bars. Nothing is recomputed by PineTS;
    the verdict stays Claude Code's, as recorded."""
    out = j.get("output")
    for role in ("reference", "result"):
        st = check[role]["state"]
        if st != "present, consistent with its record":
            return {"rebuilt": False, "why": "the %s run is %s: no explanation is rebuilt from it" % (role, st)}
    dirs = {}
    for role in ("reference", "result"):
        rel = Path(check[role]["run_folder"])
        for name in ("run.json", "graphics.json", "dataset.json"):
            if (Path(root) / rel / name).exists() and _here(root, rel / name) is None:
                return {"rebuilt": False, "why": "a file of the %s run leads out of the product" % role}
        dirs[role] = _here(root, rel)
    ref_inv, cur_inv = recommend._series_inventory(dirs["reference"]), recommend._series_inventory(dirs["result"])
    counts = recommend._bar_counts(out, ref_inv, cur_inv)
    if counts is None:
        return {"rebuilt": False, "why": "%s has no numeric series of the same length in both run reports (signals, fills "
                                         "and drawings are not rebuilt by this reading)" % out}
    observed = recommend._observed_text(out, None, counts, cur_inv["bars"])
    a, b = ref_inv["values"][out], cur_inv["values"][out]
    bars = sorted({x for x in (counts["first_difference"], counts["first_value_difference"]) if x is not None})
    at = [{"bar": i, "reference": a[i] if recommend._defined(a[i]) else None, "result": b[i] if recommend._defined(b[i]) else None}
          for i in bars]
    e, ag = j.get("expectation") or {}, j.get("against") or {}
    facet = ag.get("facet") or (e.get("for_output") or {}).get("facet") or "values"
    holder = e.get("declared_by_holder")
    if isinstance(holder, dict):
        said = ("the holder declared %s unchanged" % facet if facet in (holder.get("unchanged") or []) else
                "the holder declared %s to change" % facet if facet in (holder.get("change") or []) else
                "the holder declared nothing about %s" % facet)
    else:
        said = ("%s is in the recorded expectation's unchanged facets (the record does not separate the holder's declaration "
                "from the impact suggestion)" % facet if facet in (e.get("unchanged") or []) else
                "%s is not in the recorded expectation's unchanged facets" % facet)
    status = (e.get("for_output") or {}).get("status")
    val = lambda v: "no value" if v is None else repr(v)
    sentence = "%s %s (Claude Code's verdict, as recorded). From the two runs on disk: %s%s. Recorded basis: %s%s." % (
        out, j.get("verdict"), observed,
        "".join("; bar %d: reference %s, result %s" % (x["bar"], val(x["reference"]), val(x["result"])) for x in at),
        said, "; impact prediction: %s" % status if status else "")
    rec = (j.get("facts") or {}).get("observed") if isinstance(j.get("facts"), dict) else None
    return {"rebuilt": True, "from": "the two runs on disk, checked now and consistent with their record; no computation",
            "output": out, "observed": observed, "at_bars": at, "sentence": sentence,
            "same_text_as_the_recorded_facts": rec == observed if rec is not None else None}


def _record_limits(j):
    """What the fields of this record do not say, from the fields present (no intention reconstructed)."""
    a, e = j.get("against") or {}, j.get("expectation") or {}
    impact_used = bool(e.get("may_change")) or bool(e.get("impact_reference")) or e.get("for_output") is not None
    out = []
    if impact_used and "impact_may_change" not in a:
        out.append("recorded before the changes intended by the holder and those allowed by the impact were kept apart: "
                   "against.intended_to_change (%s) may hold either, and which one is not recorded"
                   % (", ".join(a.get("intended_to_change") or []) or "none"))
    if impact_used and not isinstance(e.get("declared_by_holder"), dict):
        out.append("the holder's declaration is not kept apart from the impact suggestion in this record: expectation."
                   "unchanged (%s) and expectation.change (%s) merge what the holder declared and what the impact added"
                   % (", ".join(e.get("unchanged") or []) or "none", ", ".join(e.get("change") or []) or "none"))
    out.append("the judgement does not record the engine: check_now reads it from the run reports")
    return out


EXPECTATION_FIELDS = ("change", "unchanged", "may_change", "declared_by_holder")


def _expectation_state(j):
    """What the record keeps of the expectation of a judgement: ('recorded', date), ('undated', None) or ('absent', None)."""
    e = j.get("expectation")
    if not isinstance(e, dict) or not e:
        return "absent", None
    return ("recorded", e["declared_at"]) if e.get("declared_at") else ("undated", None)


def _link(old, new):
    """A replacement link as recorded (`superseded_by`), with what the record establishes about the expectations of the
    two judgements. The rule that made the link is not recorded: it is never attributed."""
    link = {"replaced": old.get("id"), "by": new.get("id"), "recorded_as": "superseded_by"}
    (so, do), (sn, dn) = _expectation_state(old), _expectation_state(new)
    if so == sn == "recorded" and do == dn:
        link["same_expectation"] = "established: the same declaration (%s)" % do
        return link
    link["same_expectation"] = "not established"
    if so == sn == "recorded":
        a, b = old["expectation"], new["expectation"]
        diff = [f for f in EXPECTATION_FIELDS if a.get(f) != b.get(f)]
        link.update(declarations={"replaced": do, "by": dn},
                    recorded_fields=("the recorded fields %s are identical" % ", ".join(EXPECTATION_FIELDS) if not diff
                                     else "the recorded fields differ: %s" % ", ".join(diff)),
                    note="two distinct expectation declarations (%s and %s): the dates tell two declarations apart, not "
                         "their content; the recorded link does not show that they were identical" % (do, dn))
    else:
        why = ["%s of judgement %s" % ("expectation absent from the record" if s == "absent" else "declaration date unavailable", x.get("id"))
               for s, x in ((so, old), (sn, new)) if s != "recorded"]
        link["note"] = ("%s: the recorded link does not show that the two judgements were made against the same expectation"
                        % "; ".join(why))
    return link


def _history(j, rows):
    by_id = {x.get("id"): x for x in rows}
    state, date = _expectation_state(j)
    replaced_ones = [x for x in rows if x.get("superseded_by") == j.get("id")]
    links = [_link(x, j) for x in replaced_ones]
    out = {"for": {"output": j.get("output"), "revision_sha256": j.get("revision_sha256"), "expectation_declared_at": date,
                   "expectation": {"recorded": "recorded", "undated": "declaration date unavailable",
                                   "absent": "expectation absent from the record"}[state]},
           "replaces": [x.get("id") for x in replaced_ones]}
    sid = j.get("superseded_by")
    if sid:
        r = by_id.get(sid)
        links.insert(0, _link(j, r) if r else {"replaced": j.get("id"), "by": sid, "recorded_as": "superseded_by",
                                               "note": "the replacing judgement is not found in the file"})
        out.update(position="replaced", replaced_by=({"id": sid, "judged_at": r.get("judged_at"), "verdict": r.get("verdict")}
                                                     if r else {"id": sid, "note": "not found in the file"}))
    elif state == "absent":
        out.update(position="latest recorded for this output and revision; expectation absent from the record", replaced_by=None)
    elif state == "undated":
        out.update(position="latest recorded for this output and revision; declaration date unavailable", replaced_by=None)
    elif any(not str(l.get("same_expectation", "")).startswith("established") for l in links):
        out.update(position="latest recorded for this output and revision; the replacement it records does not establish the "
                            "same expectation (see links)", replaced_by=None)
    else:
        out.update(position="latest recorded for this output, revision and expectation", replaced_by=None)
    out["links"] = links
    return out


def _remains(check):
    """What remains verifiable now, in words, from the run checks."""
    out = []
    for role in ("reference", "result"):
        c = check[role]; st = c["state"]
        if st == "present, consistent with its record":
            e = c["engine"] or {}
            if e.get("agreement") == "matches the recorded calibration reference":
                out.append("%s run: on disk as recorded; its engine is the one of the recorded calibration reference%s"
                           % (role, "; capabilities not CURRENT in that calibration: %s — for them the calibrated behaviour is not "
                              "established, only the run's presence and integrity" % ", ".join(e["calibration_not_current"])
                              if e.get("calibration_not_current") else ""))
            elif e.get("agreement", "").startswith("differs"):
                out.append("%s run: on disk as recorded, but computed by an engine other than the recorded calibration "
                           "reference (%s): the calibrated behaviour is not established for it" % (role, ", ".join(e["fields"])))
            else:
                out.append("%s run: on disk as recorded; its engine cannot be compared with the calibration reference (%s)"
                           % (role, e.get("why")))
        elif st.startswith("changed"):
            out.append("%s run: no longer matches its record (%s): the recorded facts cannot be re-read from it" % (role, st[9:]))
        elif st.startswith("incomplete"):
            out.append("%s run: incomplete — %s absent although its report records their SHA-256: the recorded facts "
                       "cannot be fully re-read from it" % (role, st[12:]))
        elif st == OUTSIDE:
            out.append("%s run: %s, not read: nothing about it can be checked from this product" % (role, OUTSIDE))
        else:
            out.append("%s run: %s (%s): only the judgement as recorded remains; its facts cannot be checked against "
                       "this run" % (role, st, c.get("why")))
    out.append("the facts were measured when the judgement was made; this reading recomputes nothing")
    return out


def judgements(root, slug=None):
    """The judgements of ONE product: the active session's product, or the one named by `slug` (without
    changing the active session). Reads that product's files only; writes nothing; starts nothing."""
    root = Path(root)
    sess = live.session(root) or {}
    if slug is None:
        if not sess.get("slug"):
            return {"ok": False, "reason": "no local test session: name a product with --slug <product>", "engine_invocations": 0}
        slug, read_from = sess["slug"], "active session"
    else:
        read_from = "--slug"
    product = {"slug": slug, "read_from": read_from}
    status = profile = None
    if _valid_slug(slug):
        found = next((p for p in scan.scan_workspace(root).get("products", []) if p.get("slug") == slug), None)
        if found:
            status, profile = found.get("product_structure_status"), found.get("profile")
    if read_from == "--slug" and status is None:
        return {"ok": False, "product": dict(product, status="unknown"), "engine_invocations": 0,
                "reason": "unknown product identifier %r: no product of this workspace has it; nothing was read" % slug}
    product.update(status=status or "not a registered product", profile=profile)
    on_session = sess.get("slug") == slug
    rel = live.WORK / slug / FILE
    f = _here(root, rel) if _valid_slug(slug) else None
    if f is None:
        return {"ok": False, "product": dict(product, judgements_file=OUTSIDE), "engine_invocations": 0,
                "reason": "the judgements file of %s leads out of the product: it is not read" % slug}
    data = live._read_json(f) if f.is_file() else None
    rows = (data or {}).get("judgements") if isinstance(data, dict) and isinstance(data.get("judgements"), list) else []
    rows = [x for x in rows if isinstance(x, dict)]
    product.update(judgements_file=str(rel) if f.is_file() else None, judgements_recorded=len(rows))
    req = None
    if on_session:
        try:
            req = live._sha(sess["work_source"])
        except (OSError, KeyError, TypeError):
            req = None
    calib = _calibration(root)
    out_rows = []
    for j in rows:
        check = {role: _check_run(root, slug, (j.get("runs") or {}).get(role) or {}, calib) for role in ("reference", "result")}
        limits = _record_limits(j)
        outside = [role for role, c in check.items() if c["state"] == OUTSIDE]
        row = {"id": j.get("id"), "historical": _historical(root, j, slug, outside),
               "explanation_from_verified_runs": _rebuilt(root, j, check), "history": _history(j, rows),
               "check_now": dict(check, remains_verifiable=_remains(check)), "record_limits": limits}
        rb, rn = judgement_basis.reread(root, j, check)
        row["historical"]["basis"] = rb
        row["check_now"]["basis"] = rn
        row["basis_reading"] = judgement_basis.describe(
            rb, rn, changed=(j.get("facts") or {}).get("changed") if isinstance(j.get("facts"), dict) else None)
        if j.get("basis") is None:
            limits.append("recorded without a structured basis (before F2, or a run outside the product): none is attributed "
                          "to it; its free-text reason stays on disk")
        if on_session:
            row["history"]["about_the_active_session_revision"] = j.get("revision_sha256") == req
        out_rows.append(row)
    summary = []
    for r in out_rows:
        h, c = r["historical"], r["check_now"]
        runs = "%s -> %s" % tuple(h["runs"][k].get("run_id") or h["runs"][k].get("run") for k in ("reference", "result"))
        summary.append("%s %s, judged %s on revision %s (runs %s): %s; runs now: reference: %s; result: %s" % (
            h["output"], h["verdict"], h["judged_at"], (h["revision_sha256"] or "?")[:12], runs,
            "replaced by %s" % r["history"]["replaced_by"]["id"] if r["history"]["position"] == "replaced" else r["history"]["position"],
            c["reference"]["state"], c["result"]["state"]))
    return {"ok": True, "product": product,
            "active_session": {"on_this_product": on_session, "unchanged_by_this_reading": True,
                               "requested_revision": req if on_session else None},
            "judgements": out_rows,
            "no_judgement": None if out_rows else "no judgement is recorded for %s" % slug,
            "summary": summary, "calibration_reference": calib, "calibration_note": CALIBRATION_NOTE,
            "for_requested_revision": [r["id"] for r in out_rows if r["history"].get("about_the_active_session_revision")
                                       and r["history"]["position"] != "replaced"] if on_session else None,
            "engine_invocations": 0, "note": NOTE, "reading": READ_NOTE}
