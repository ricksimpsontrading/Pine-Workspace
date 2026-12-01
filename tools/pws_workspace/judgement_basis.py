# SPDX-License-Identifier: Apache-2.0
"""The structured basis of a judgement of Claude Code (F2): beside the verdict Claude Code chooses, what it rests
on, in references PWS can verify within the product — the output, the expectation declared for its facet, and the
facts Claude Code cites (`bar:<n>`, `line:<n>` — a line of the judged revision, read beside its counterpart in the
reference revision found by a diff of the two sources —, `identical`), plus the missing proof PWS establishes for an
UNRESOLVED verdict. PWS verifies the references from the two runs of the judgement and their source snapshots;
it never chooses or checks the verdict; it says when a cited fact cannot show the change being judged (a bar where
the two runs agree). Reads files only: no program is started, nothing is computed."""
import difflib
import hashlib
from pathlib import Path

from . import recommend

SCHEMA = "pws-judgement-basis-v1"
KINDS = ("bar", "line", "identical")


def parse_cites(cites):
    """`bar:9`, `line:3`, `identical`, given repeated or comma-separated. Returns (items, error)."""
    items = []
    for raw in cites or []:
        for c in str(raw).split(","):
            c = c.strip()
            if not c:
                continue
            if c == "identical":
                items.append(("identical", None)); continue
            kind, _, n = c.partition(":")
            if kind not in ("bar", "line") or not n.strip().isdigit():
                return None, ("cannot read the cited fact %r: cite bar:<bar index>, line:<source line> or identical" % c)
            items.append((kind, int(n)))
    seen, out = set(), []
    for it in items:
        if it not in seen:
            seen.add(it); out.append(it)
    return out, None


def _relation(a, b):
    da, db = recommend._defined(a), recommend._defined(b)
    if not da and not db:
        return "no value in either run"
    if da and not db:
        return "a value in the reference run only"
    if db and not da:
        return "a value in the result run only"
    return "equal values" if a == b else "two different values"


def _value(v):
    return v if recommend._defined(v) else None


def _snapshot_lines(root, run_rel):
    """The source snapshot of a run, as lines, when it is in the run folder (no link leading out); else None."""
    from . import judgement as J, live
    lt = J._here(root, Path(run_rel) / "local-test.json")
    snap = (live._read_json(lt) or {}).get("source_snapshot") if lt is not None and lt.is_file() else None
    if not isinstance(snap, str) or not snap or "/" in snap or snap in (".", ".."):
        return None
    p = J._here(root, Path(run_rel) / snap)
    if p is None or not p.is_file():
        return None
    return p.read_text(encoding="utf-8", errors="replace").splitlines()


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _line_fact(ref_lines, res_lines, n, m=None):
    """(reference text, result text) of line n of the result revision and line m of the reference revision (m = n
    when not given: a fact recorded before lines were aligned, read as it was recorded)."""
    m = n if m is None else m
    a = ref_lines[m - 1] if ref_lines is not None and m and 0 < m <= len(ref_lines) else None
    b = res_lines[n - 1] if res_lines is not None and 0 < n <= len(res_lines) else None
    return a, b


def _counterpart(ref_lines, res_lines, n):
    """The line of the reference revision that line n of the result revision corresponds to, aligned by a diff of the
    two sources: an equal line, or a line replaced one for one. None when line n was added, or rewritten together
    with a different number of lines (no pairing is established)."""
    sm = difflib.SequenceMatcher(None, ref_lines, res_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if j1 <= n - 1 < j2:
            if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
                return i1 + (n - 1 - j1) + 1
            return None
    return None


NO_CHANGE_SHOWN = {"no value in either run": "both runs have no value at bar %d",
                   "equal values": "both runs have the same value at bar %d"}


def _not_shown(e, verdict, changed):
    """What a cited bar establishes when it cannot show the change being judged, else None: a bar where the two runs
    agree (no value in either, or the same value) is a true fact, but it shows no change of the output."""
    if not isinstance(e, dict) or e.get("kind") != "bar" or verdict not in ("EXPECTED", "UNEXPECTED") or changed is not True:
        return None
    what = NO_CHANGE_SHOWN.get(e.get("relation"))
    return what % e["bar"] if what and isinstance(e.get("bar"), int) else None


def _fact_reading(what):
    return "the cited fact confirms %s; it does not show the judged change" % what


def _for_the_verdict(all_weak):
    return ("no cited fact shows the judged change: the basis is not probative for this verdict" if all_weak else
            "only the other cited facts can show the judged change")


def _expectation(exp, pred, output):
    holder = exp.get("declared_by_holder")
    facet = (pred or {}).get("facet") or "values"
    if isinstance(holder, dict):
        said = ("unchanged" if facet in (holder.get("unchanged") or []) else
                "change" if facet in (holder.get("change") or []) else "not declared")
    else:
        said = None
    return {"output": output, "facet": facet,
            "declared_by_holder": said,
            "holder_declaration_recorded": isinstance(holder, dict),
            "recorded_unchanged": exp.get("unchanged") or [], "recorded_change": exp.get("change") or [],
            "impact": ({"status": pred.get("status"), "output_lines": pred.get("lines"),
                        "because": next((x.get("because") for x in exp.get("impact") or [] if x.get("output") == output), None)}
                       if pred else None),
            "declared_at": exp.get("declared_at"), "result_already_finished": exp.get("result_already_finished")}


def build(root, output, verdict, exp, pred, facts, ref, res, cites, now):
    """The basis recorded with a judgement, or (None, refusal) when a cited reference cannot be verified.
    `ref` / `res`: {"run_id", "revision_sha256", "rel"} of the two runs, already confined to the product."""
    items, err = parse_cites(cites)
    if err:
        return None, err
    from . import judgement as J
    dirs = {k: J._here(root, Path(r["rel"])) for k, r in (("reference", ref), ("result", res))}
    inv = {k: recommend._series_inventory(d) for k, d in dirs.items()}
    values = {k: inv[k]["values"].get(output) for k in inv}
    lines = {k: None for k in dirs}
    evidence = []
    for kind, n in items:
        if kind in ("bar", "identical"):
            if values["reference"] is None or values["result"] is None or len(values["reference"]) != len(values["result"]):
                return None, ("%s has no numeric series of the same length in both run reports: %s cannot be cited (signals, "
                              "fills and drawings are not cited by bar)" % (output, "a bar" if kind == "bar" else "identity"))
        if kind == "bar":
            if not 0 <= n < len(values["result"]):
                return None, "bar %d is outside the %d bars of the runs" % (n, len(values["result"]))
            a, b = values["reference"][n], values["result"][n]
            evidence.append({"kind": "bar", "bar": n, "reference": _value(a), "result": _value(b), "relation": _relation(a, b)})
        elif kind == "identical":
            counts = recommend._bar_counts(output, inv["reference"], inv["result"])
            if counts is None or counts["first_difference"] is not None:
                return None, ("%s is not identical in the two runs (first difference at bar %s): cite its bars instead"
                              % (output, (counts or {}).get("first_difference")))
            evidence.append({"kind": "identical", "bars": counts["bars"], "bars_defined_in_both": counts["defined"],
                             "no_value_in_either": counts["no_value"]})
        else:
            for k in dirs:
                if lines[k] is None:
                    lines[k] = _snapshot_lines(root, (ref if k == "reference" else res)["rel"])
            if lines["reference"] is None or lines["result"] is None:
                return None, "line %d cannot be verified: a run has no source snapshot in its folder" % n
            if not 0 < n <= len(lines["result"]):
                if 0 < n <= len(lines["reference"]):
                    return None, ("line %d is not in the result revision (%d lines): a cited line is a line of the judged "
                                  "revision, compared with its counterpart in the reference" % (n, len(lines["result"])))
                return None, "line %d is in neither source (reference %d lines, result %d lines)" % (
                    n, len(lines["reference"]), len(lines["result"]))
            m = _counterpart(lines["reference"], lines["result"], n)
            a, b = _line_fact(lines["reference"], lines["result"], n, m if m is not None else 0)
            fact = {"kind": "line", "line": n}
            if m != n:
                fact["reference_line"] = m                   # the counterpart, when it is not at the same position
            fact.update({"in_reference": a is not None, "in_result": b is not None, "changed_between_revisions": a != b,
                         "reference_sha256": _sha(a) if a is not None else None, "result_sha256": _sha(b) if b is not None else None})
            evidence.append(fact)
    weak = []
    for e in evidence:
        what = _not_shown(e, verdict, facts.get("changed"))
        if what:
            e.update(shows_the_judged_change=False, reading=_fact_reading(what))
            weak.append("bar:%d" % e["bar"])
    missing = []
    if not facts.get("measured"):
        missing.append({"kind": "output-not-measured", "output": output, "limit": facts.get("observed")})
    if pred and pred.get("status") == "uncertain":
        missing.append({"kind": "relation-uncertain", "output": output,
                        "because": next((x.get("because") for x in exp.get("impact") or [] if x.get("output") == output), None)})
    out = {"schema": SCHEMA, "verified_by_pws_at": now, "output": output, "verdict_chosen_by": "Claude Code",
           "verdict": verdict,
           "runs": {"reference": ref["run_id"], "result": res["run_id"]},
           "revisions": {"reference": ref["revision_sha256"], "result": res["revision_sha256"]},
           "expectation": _expectation(exp, pred, output), "evidence": evidence, "missing_proof": missing}
    if weak:
        out["not_probative"] = {"facts": weak, "for_the_verdict": _for_the_verdict(len(weak) == len(evidence))}
    return out, None


def warning(b):
    """The qualification of a basis whose cited facts do not all show the judged change, in words, else None."""
    if not isinstance(b, dict) or not b.get("not_probative"):
        return None
    return "%s; %s" % ("; ".join(e["reading"] for e in b["evidence"] if e.get("shows_the_judged_change") is False),
                       b["not_probative"]["for_the_verdict"])


# --------------------------------------------------------------------------------------- rereading

def _incoherent(b, j):
    why = []
    if b.get("schema") != SCHEMA:
        why.append("unknown basis schema %r" % b.get("schema"))
    if b.get("output") != j.get("output"):
        why.append("the basis names another output than the judgement")
    if b.get("verdict") != j.get("verdict"):
        why.append("the basis names another verdict than the judgement")
    runs = j.get("runs") or {}
    for role in ("reference", "result"):
        if (b.get("runs") or {}).get(role) != (runs.get(role) or {}).get("run_id") or \
                (b.get("revisions") or {}).get(role) != (runs.get(role) or {}).get("revision_sha256"):
            why.append("the basis names another %s run than the judgement" % role)
    if not isinstance(b.get("evidence"), list) or not all(isinstance(e, dict) and e.get("kind") in KINDS for e in b["evidence"]):
        why.append("the basis evidence is not readable")
    return why


def reread(root, j, check):
    """(recorded, now): the basis as recorded (or why it is not given back) and what each of its references
    gives at this reading. None, None for a judgement recorded without a basis."""
    from . import judgement as J
    b = j.get("basis")
    if b is None:
        return None, None
    if not isinstance(b, dict):
        return {"withheld": "the recorded basis is not readable"}, []
    if any(check[r]["state"] == J.OUTSIDE for r in ("reference", "result")):
        return {"withheld": J.DERIVED_OUTSIDE, "recorded": True}, [{"verifiable": False, "why": J.OUTSIDE}]
    bad = _incoherent(b, j)
    if bad:
        return {"withheld": "incoherent basis: %s; nothing it designates is given back" % "; ".join(bad), "recorded": True}, []
    # values and identity need both reports as recorded; a source line needs both source snapshots as recorded
    blocked = ["the %s run is %s" % (r, check[r]["state"]) for r in ("reference", "result")
               if check[r]["state"] != "present, consistent with its record"]
    blocked_lines = ["the %s run is %s" % (r, check[r]["state"]) if not check[r].get("checks") else
                     "the source snapshot of the %s run is %s" % (r, check[r]["checks"].get("source_snapshot"))
                     for r in ("reference", "result")
                     if not check[r].get("checks") or check[r]["checks"].get("source_snapshot") != "consistent"]
    output = b["output"]
    inv = None
    if not blocked:
        dirs = {r: J._here(root, Path(check[r]["run_folder"])) for r in ("reference", "result")}
        inv = {r: recommend._series_inventory(d) for r, d in dirs.items()}
    lines = None if blocked_lines else {r: _snapshot_lines(root, check[r]["run_folder"]) for r in ("reference", "result")}
    changed = (j.get("facts") or {}).get("changed") if isinstance(j.get("facts"), dict) else None
    now = []
    for e in b["evidence"]:
        item = {"kind": e["kind"], ("bar" if e["kind"] == "bar" else "line" if e["kind"] == "line" else "kind"): e.get(e["kind"], e["kind"])}
        what = _not_shown(e, b["verdict"], changed)
        if what:
            item.update(shows_the_judged_change=False, what_it_shows=what)
        stop = blocked_lines if e["kind"] == "line" else blocked
        if stop:
            now.append(dict(item, verifiable=False, why="not verifiable now: %s" % "; ".join(stop))); continue
        va, vb = (inv["reference"]["values"].get(output), inv["result"]["values"].get(output)) if inv else (None, None)
        if e["kind"] == "bar":
            n = e["bar"]
            if va is None or vb is None or not 0 <= n < min(len(va), len(vb)):
                now.append(dict(item, verifiable=False, why="bar %d is no longer in both series" % n)); continue
            a, c = _value(va[n]), _value(vb[n])
            same = (a, c) == (e.get("reference"), e.get("result"))
            now.append(dict(item, verifiable=True, state="confirmed" if same else "differs now",
                            **({} if same else {"reference_now": a, "result_now": c})))
        elif e["kind"] == "identical":
            counts = recommend._bar_counts(output, inv["reference"], inv["result"])
            same = counts is not None and counts["first_difference"] is None and counts["defined"] == e.get("bars_defined_in_both")
            now.append(dict(item, verifiable=counts is not None, state="confirmed" if same else "differs now"))
        else:
            if lines["reference"] is None or lines["result"] is None:
                now.append(dict(item, verifiable=False, why="a source snapshot is no longer in its run folder")); continue
            m = e.get("reference_line", e["line"])
            a, c = _line_fact(lines["reference"], lines["result"], e["line"], m if m is not None else 0)
            same = (_sha(a) if a is not None else None, _sha(c) if c is not None else None) == (e.get("reference_sha256"), e.get("result_sha256"))
            now.append(dict(item, verifiable=True, state="confirmed" if same else "differs now",
                            **({"reference_text": a, "result_text": c} if same else {})))
    for m in b.get("missing_proof") or []:
        if m.get("kind") == "output-not-measured" and not blocked:
            facet = (b.get("expectation") or {}).get("facet") or "values"
            lim = recommend._proof(output, facet, inv["reference"], inv["result"], b["runs"]["reference"], b["runs"]["result"])
            now.append({"kind": "missing-proof", "missing": m["kind"], "verifiable": True,
                        "state": "still missing: %s" % lim["limit"] if lim else "no longer missing: the output is identified in both runs now"})
        else:
            now.append({"kind": "missing-proof", "missing": m.get("kind"), "verifiable": False,
                        "why": "not verifiable now: %s" % "; ".join(blocked) if blocked else "recorded as established then"})
    return b, now


def _v(x):
    return "no value" if x is None else repr(x)


def describe(b, now, changed=None):
    """A reading of the basis for the holder, built from its structured fields only (no free text). `changed`: whether
    the judgement's measured facts recorded a change of the output (what a cited bar is read against)."""
    if b is None or "withheld" in b:
        return None
    e = b["expectation"]
    if e.get("declared_by_holder"):
        said = {"unchanged": "the holder declared %s unchanged", "change": "the holder declared %s to change",
                "not declared": "the holder declared nothing about %s"}[e["declared_by_holder"]] % e["facet"]
    else:
        said = ("%s %s in the recorded expectation's unchanged facets (holder's declaration not kept apart)"
                % (e["facet"], "is" if e["facet"] in e.get("recorded_unchanged") else "is not"))
    imp = e.get("impact") or {}
    parts = ["%s %s — basis recorded at judgement time (verdict chosen by Claude Code, references verified by PWS): %s%s" % (
        b["output"], b["verdict"], said, "; impact prediction: %s" % imp["status"] if imp.get("status") else "")]
    ev, weak = [], 0
    for x in b["evidence"]:
        if x["kind"] == "bar":
            what = _not_shown(x, b["verdict"], changed)
            reading = x.get("reading") or (_fact_reading(what) if what else None)
            weak += 1 if reading else 0
            ev.append("bar %d: reference %s, result %s (%s%s)" % (x["bar"], _v(x["reference"]), _v(x["result"]), x["relation"],
                                                                  "; %s" % reading if reading else ""))
        elif x["kind"] == "line":
            m, how = x.get("reference_line", x["line"]), "changed" if x["changed_between_revisions"] else "unchanged"
            ev.append("line %d %s between the revisions" % (x["line"], how) if m == x["line"] else
                      "line %d of the result revision has no counterpart in the reference revision (added or rewritten)"
                      % x["line"] if m is None else
                      "line %d of the result revision (line %d of the reference revision) %s between the revisions"
                      % (x["line"], m, how))
        else:
            ev.append("identical on the %d bars defined in both runs" % x["bars_defined_in_both"])
    if ev:
        parts.append("cited facts: " + "; ".join(ev))
    if weak:
        parts.append("basis: " + ((b.get("not_probative") or {}).get("for_the_verdict") or _for_the_verdict(weak == len(b["evidence"]))))
    if b.get("missing_proof"):
        parts.append("missing proof: " + "; ".join("%s (%s)" % (m["kind"], m.get("limit") or m.get("because")) for m in b["missing_proof"]))
    checked = []
    for x in now or []:
        label = ("bar %s" % x["bar"] if x["kind"] == "bar" else "line %s" % x["line"] if x["kind"] == "line" else
                 "identity" if x["kind"] == "identical" else "missing proof")
        state = x["state"] if x.get("verifiable") and "state" in x else x.get("why") or x.get("state")
        if x.get("shows_the_judged_change") is False and x.get("state") == "confirmed":
            state += " (%s, which does not show the judged change)" % x["what_it_shows"]
        checked.append("%s %s" % (label, state))
    if checked:
        parts.append("checked now: " + "; ".join(checked))
    return ". ".join(parts) + "."
