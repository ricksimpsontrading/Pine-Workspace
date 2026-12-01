# SPDX-License-Identifier: Apache-2.0
"""The holder's development decisions per product (F3), in scripts/<product>/DECISIONS.md (spec §49).

A verdict of Claude Code (EXPECTED / UNEXPECTED / UNRESOLVED) is not a decision of the holder. A decision is
recorded in two steps: `propose` shows the exact decision (product, subject, decision, rationale, scope, the
judgements it rests on, the one that limits its scope, the decision it replaces) and writes nothing but a pending
proposal in the runtime; `record --confirm <token>` appends it, only with the token of that exact proposal, after
the holder confirmed it. A revocation goes through the same two steps.

DECISIONS.md is append-only: an entry is never rewritten. A replacement or a revocation is a later event with its
date and reference; the status of a decision is derived from the events. Recording writes only DECISIONS.md: no
script, work copy or session file is touched, no change is applied. Evidence is read through the product's own
judgements (judgement.judgements): a judgement that is not in this product is refused without being looked for
elsewhere; the free texts of judgements stay withheld. No program is started."""
import hashlib
import json
import re
from pathlib import Path

from . import core, impact, judgement, judgement_basis, live, local_test, scan

FILE = "DECISIONS.md"
SCHEMA = "pws-decisions-v1"
PENDING_DIR = Path(".claude") / "runtime" / "decisions"
ROLES = ("supports", "limits-scope")
HEADER = ("# Decisions — {slug}\n\n"
          "<!-- {schema}: append-only (spec §49). Each entry is kept as written; a replacement or a revocation is a later "
          "event; the status of a decision is derived from the events. Written by `python3 -m tools.pws_workspace "
          "decision record` after the holder's confirmation. -->\n")
BLOCK = re.compile(r"^## ((?:D|E)-\d{3}) [^\n]*\n\n```json\n(.*?)\n```\n", re.S | re.M)
HEAD = re.compile(r"^## ((?:D|E)-\d{3}) ", re.M)
TAIL = "an incomplete entry at the end of the file"
NOTE = ("a decision is the holder's, recorded after the confirmation of its exact text; a verdict of Claude Code is not "
        "a decision. Status comes from the later events, the original entries are never rewritten. Evidence is read now "
        "through the product's judgements: what was established then and what is verifiable now are told apart")


def _err(why, **extra):
    return dict({"ok": False, "recorded": False, "refused": why, "engine_invocations": 0}, **extra)


def _product(root, slug):
    if not judgement._valid_slug(slug):
        return None
    return next((p for p in scan.scan_workspace(root).get("products", []) if p.get("slug") == slug
                 and p.get("product_structure_status") == "REGISTERED"), None)


def _file(root, slug):
    """(path, None) of the product's DECISIONS.md (it may not exist yet), or (None, why) when a link leads out."""
    rel = Path("scripts") / slug / FILE
    real = judgement._here(root, rel)
    if real is None or judgement._here(root, Path("scripts") / slug) is None:
        return None, "the decisions file of %s leads out of the product: it is not read" % slug
    return real, None


def _parse(text):
    """Entries and events, in file order; a block that cannot be read is reported, never guessed."""
    entries, events, bad = [], [], []
    starts, end = set(), None
    for m in BLOCK.finditer(text or ""):
        starts.add(m.start()); end = m.end()
        try:
            rec = json.loads(m.group(2))
        except ValueError:
            bad.append(m.group(1)); continue
        if (not isinstance(rec, dict) or rec.get("id") != m.group(1) or rec.get("schema") != SCHEMA
                or rec.get("type") not in ("decision", "supersede", "revoke")):
            bad.append(m.group(1)); continue
        (entries if rec["type"] == "decision" else events).append(rec)
    # an entry heading without its complete block (a truncated file) is reported, never dropped in silence
    for h in HEAD.finditer(text or ""):
        if h.start() not in starts and h.group(1) not in bad:
            bad.append(h.group(1))
    if end is not None and text[end:].strip() and not HEAD.search(text[end:]):
        bad.append(TAIL)
    return entries, events, bad


def _read(root, slug):
    path, why = _file(root, slug)
    if path is None:
        return None, why
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    entries, events, bad = _parse(text)
    return {"path": path, "text": text, "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "entries": entries, "events": events, "unreadable": bad}, None


def _status(entries, events):
    st = {e["id"]: {"status": "in force", "event": None} for e in entries}
    for ev in events:
        d = st.get(ev.get("decision"))
        if d is None or d["status"] != "in force":
            continue
        if ev["type"] == "supersede":
            d.update(status="replaced", event={"id": ev["id"], "date": ev["date"], "by": ev["by"]})
        else:
            d.update(status="revoked", event={"id": ev["id"], "date": ev["date"], "rationale": ev.get("rationale")})
    return st


def _next_id(prefix, recs):
    n = max([int(r["id"][2:]) for r in recs if str(r.get("id", "")).startswith(prefix + "-")] + [0])
    return "%s-%03d" % (prefix, n + 1)


def _judgement_rows(root, slug):
    r = judgement.judgements(root, slug=slug)
    return {x["id"]: x for x in r.get("judgements") or []} if r.get("ok") else None, r


def _evidence_ref(row, role):
    h = row["historical"]
    return {"judgement": row["id"], "role": role, "output": h.get("output"), "verdict": h.get("verdict"),
            "revision_sha256": h.get("revision_sha256"), "judged_at": h.get("judged_at"),
            "expectation_declared_at": (h.get("expectation") or {}).get("declared_at")}


def _state(x):
    """The state of a judgement's evidence that a decision is proposed and recorded on (from _evidence_now)."""
    return {"available": bool(x.get("available")), "why": x.get("why"), "superseded_by": x.get("replaced_by")}


def _warnings(ev_now):
    out = []
    for x in ev_now:
        if x.get("replaced_by"):
            out.append("judgement %s is superseded by judgement %s: it is no longer the latest judgement of its output and "
                       "revision" % (x["judgement"], x["replaced_by"]))
        if not x.get("available"):
            out.append("judgement %s: %s" % (x["judgement"], x.get("why")))
    return out


def _pending_path(root, slug):
    return Path(root) / PENDING_DIR / slug / "pending.json"


def _token(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _block(rec, title):
    return "\n## %s · %s · %s\n\n```json\n%s\n```\n" % (rec["id"], rec["date"][:10], title, json.dumps(rec, indent=1, ensure_ascii=False))


def propose(root, slug, subject=None, decision=None, rationale=None, scope=None, evidence=(), limited_by=(),
            supersedes=None, revoke=None):
    """The exact text that `record` would append, and its token. Writes only the pending proposal (runtime)."""
    root = Path(root)
    if not _product(root, slug):
        return _err("unknown product identifier %r: no registered product of this workspace has it; nothing was read" % slug)
    cur, why = _read(root, slug)
    if cur is None:
        return _err(why)
    if cur["unreadable"]:
        return _err("the decisions file of %s has unreadable entries (%s): nothing is added until it is repaired by the holder"
                    % (slug, ", ".join(cur["unreadable"])))
    st = _status(cur["entries"], cur["events"])
    by_id = {e["id"]: e for e in cur["entries"]}
    now = live._now()
    if revoke:
        if revoke not in by_id:
            return _err("no decision %s in %s" % (revoke, slug))
        if st[revoke]["status"] != "in force":
            return _err("decision %s is already %s" % (revoke, st[revoke]["status"]))
        if not (rationale or "").strip():
            return _err("a revocation needs its rationale (--rationale)")
        ev = {"schema": SCHEMA, "type": "revoke", "id": _next_id("E", cur["events"]), "date": now, "decision": revoke,
              "subject": by_id[revoke]["subject"], "rationale": rationale.strip(), "leaves_in_force": None}
        others = [e["id"] for e in cur["entries"] if e["subject"] == ev["subject"] and st[e["id"]]["status"] == "in force"
                  and e["id"] != revoke]
        ev["leaves_in_force"] = others
        write = _block(ev, "revocation of %s" % revoke)
        summary = {"kind": "revocation", "decision": revoke, "subject": ev["subject"],
                   "after_it": "no decision in force on %r" % ev["subject"] if not others else "still in force: %s" % ", ".join(others)}
        records, warnings = [ev], []
    else:
        for name, v in (("--subject", subject), ("--decision", decision), ("--rationale", rationale)):
            if not (v or "").strip():
                return _err("a decision needs %s" % name)
        rows, rr = _judgement_rows(root, slug)
        if rows is None:
            rows = {}
        refs = []
        for role, ids in (("supports", evidence or ()), ("limits-scope", limited_by or ())):
            for jid in ids:
                row = rows.get(jid)
                if row is None:
                    return _err("no judgement %s among the judgements of %s: a decision rests only on this product's judgements "
                                "(nothing was looked for elsewhere)" % (jid, slug))
                if any(row["check_now"][r]["state"] == judgement.OUTSIDE for r in ("reference", "result")):
                    return _err("judgement %s rests on a reference outside the product: it cannot support a decision" % jid)
                refs.append(_evidence_ref(row, role))
        # the state of each judgement's evidence is shown with the proposal and recorded with the decision
        ev_now = [_evidence_now(r, rows) for r in refs]
        for r, x in zip(refs, ev_now):
            r["at_proposal"] = _state(x)
        warnings = _warnings(ev_now)
        if supersedes:
            if supersedes not in by_id:
                return _err("no decision %s in %s" % (supersedes, slug))
            if st[supersedes]["status"] != "in force":
                return _err("decision %s is %s: only a decision in force can be replaced" % (supersedes, st[supersedes]["status"]))
            if by_id[supersedes]["subject"] != subject.strip():
                return _err("decision %s is about %r, not %r: a replacement keeps the subject" % (supersedes, by_id[supersedes]["subject"], subject))
        d = {"schema": SCHEMA, "type": "decision", "id": _next_id("D", cur["entries"]), "date": now, "subject": subject.strip(),
             "decision": decision.strip(), "rationale": rationale.strip(), "scope": (scope or "").strip() or None,
             "evidence": refs, "supersedes": supersedes or None, "status_at_record": "in force",
             "confirmed_by": "the holder, through Claude Code (decision record --confirm)"}
        records = [d]
        write = _block(d, "decision on %s" % d["subject"])
        if supersedes:
            ev = {"schema": SCHEMA, "type": "supersede", "id": _next_id("E", cur["events"]), "date": now,
                  "decision": supersedes, "by": d["id"], "subject": d["subject"]}
            records.append(ev); write += _block(ev, "%s replaced by %s" % (supersedes, d["id"]))
        summary = {"kind": "decision", "id": d["id"], "subject": d["subject"], "decision": d["decision"], "scope": d["scope"],
                   "rests_on": [(x["judgement"], x["role"], x["output"], x["verdict"], x["revision_sha256"][:12]) for x in refs],
                   "evidence_now": [dict(_state(x), judgement=x["judgement"], role=x["role"], runs_now=x.get("runs_now"))
                                    for x in ev_now],
                   "replaces": supersedes,
                   "others_on_this_subject_in_force": [e["id"] for e in cur["entries"] if e["subject"] == d["subject"]
                                                       and st[e["id"]]["status"] == "in force" and e["id"] != supersedes]}
    pending = {"slug": slug, "records": records, "append": write, "file_sha256_at_proposal": cur["sha256"], "proposed_at": now}
    pending["token"] = _token(pending)
    p = _pending_path(root, slug); p.parent.mkdir(parents=True, exist_ok=True)
    live._write_json(p, pending)
    return {"ok": True, "recorded": False, "proposal": summary, "would_append": write, "token": pending["token"],
            "warnings": warnings,
            "file": str(Path("scripts") / slug / FILE),
            "to_record": "python3 -m tools.pws_workspace decision record --slug %s --confirm %s — only after the holder "
                         "confirmed this exact decision" % (slug, pending["token"]),
            "changes_no_script": "recording writes only %s; no script or work copy is modified, no change is applied"
                                 % (Path("scripts") / slug / FILE),
            "engine_invocations": 0}


def record(root, slug, token):
    """Append the pending proposal of this product, only with its token and if DECISIONS.md did not change since."""
    root = Path(root)
    if not _product(root, slug):
        return _err("unknown product identifier %r: nothing was recorded" % slug)
    p = _pending_path(root, slug)
    pending = live._read_json(p) if p.is_file() else None
    if not pending:
        return _err("no pending proposal for %s: propose the decision first (decision propose), show it to the holder, then "
                    "record it with its token after the holder's confirmation" % slug)
    if not token or token != pending.get("token") or _token({k: v for k, v in pending.items() if k != "token"}) != token:
        return _err("the token does not match the pending proposal of %s: nothing was recorded (the holder confirms one exact "
                    "proposal)" % slug)
    cur, why = _read(root, slug)
    if cur is None:
        return _err(why)
    if cur["sha256"] != pending["file_sha256_at_proposal"]:
        return _err("the decisions file of %s changed since the proposal: nothing was recorded; propose again" % slug)
    refs = [r for rec in pending["records"] for r in rec.get("evidence") or [] if "at_proposal" in r]
    if refs:
        rows, _ = _judgement_rows(root, slug)
        for r in refs:
            now = _state(_evidence_now(r, rows))
            if now != r["at_proposal"]:
                return _err("the evidence of judgement %s changed since the proposal (at the proposal: %s; now: %s): nothing "
                            "was recorded; propose again" % (r["judgement"], _said(r["at_proposal"]), _said(now)))
    text = (cur["text"] or HEADER.format(slug=slug, schema=SCHEMA)) + pending["append"]
    try:
        core.atomic_write_text(cur["path"], text)                # a failed write leaves the previous file whole
    except OSError as exc:
        return _err("the decisions file of %s could not be written (%s): nothing was recorded; the proposal is still pending"
                    % (slug, exc))
    p.unlink()
    # read back and recount: what was appended must be there, whole, with every earlier entry
    after, _ = _read(root, slug)
    want = len(cur["entries"]) + len(cur["events"]) + len(pending["records"])
    got = len(after["entries"]) + len(after["events"]) if after else 0
    if after is None or after["text"] != text or after["unreadable"] or got != want:
        return {"ok": False, "recorded": False, "records": pending["records"], "file": str(Path("scripts") / slug / FILE),
                "damage": "the append was written, but %s does not read back as written: %d of %d entries and events readable%s; "
                          "the holder repairs it from its version history before anything else is added" % (
                              FILE, got, want, "; unreadable: %s" % ", ".join(after["unreadable"]) if after and after["unreadable"] else ""),
                "engine_invocations": 0}
    return {"ok": True, "recorded": True, "records": pending["records"], "file": str(Path("scripts") / slug / FILE),
            "engine_invocations": 0, "note": NOTE}


def _said(state):
    return ("available" if state.get("available") else state.get("why") or "unavailable") + (
        ", superseded by judgement %s" % state["superseded_by"] if state.get("superseded_by") else "")


def _evidence_now(ref, rows):
    """What a referenced judgement gives now (through judgement.judgements of the same product)."""
    row = (rows or {}).get(ref["judgement"])
    out = {"judgement": ref["judgement"], "role": ref["role"],
           "recorded": {k: ref.get(k) for k in ("output", "verdict", "revision_sha256", "judged_at", "expectation_declared_at")}}
    if row is None:
        return dict(out, available=False, why="the judgement is no longer among this product's judgements")
    h = row["historical"]
    if (h.get("output"), h.get("verdict"), h.get("revision_sha256")) != (ref["output"], ref["verdict"], ref["revision_sha256"]):
        return dict(out, available=False, why="incoherent: the judgement now differs from the reference recorded with the decision")
    states = {r: row["check_now"][r]["state"] for r in ("reference", "result")}
    unavailable = [("the %s run is %s" % (r, s)) for r, s in states.items() if s != "present, consistent with its record"]
    basis = row["check_now"].get("basis") or []
    return dict(out, available=not unavailable, runs_now=states, history=row["history"]["position"],
                replaced_by=(row["history"].get("replaced_by") or {}).get("id"),
                checks_now=[("%s %s" % (x["kind"], x.get("bar") or x.get("line") or ""), x.get("state") or x.get("why")) for x in basis],
                why=("evidence unavailable: %s" % "; ".join(unavailable)) if unavailable else None,
                basis_reading=row.get("basis_reading"))


def _describe(e, st, ev_now):
    s = st["status"]
    head = "%s (%s, subject %s) — %s" % (e["id"], e["date"][:10], e["subject"],
                                         "in force" if s == "in force" else
                                         "replaced by %s on %s (%s)" % (st["event"]["by"], st["event"]["date"][:10], st["event"]["id"])
                                         if s == "replaced" else
                                         "revoked on %s (%s), no successor" % (st["event"]["date"][:10], st["event"]["id"]))
    parts = [head, "decision: %s" % e["decision"], "rationale: %s" % e["rationale"]]
    if e.get("scope"):
        parts.append("scope: %s" % e["scope"])
    if e.get("supersedes"):
        parts.append("replaces %s" % e["supersedes"])
    for x in ev_now:
        r = x["recorded"]
        role = "rests on" if x["role"] == "supports" else "scope limited by (counter-example, not a revocation)"
        state = ("verifiable now: %s" % "; ".join("%s %s" % c for c in x.get("checks_now") or []) if x.get("available") and x.get("checks_now")
                 else "verifiable now: runs present and consistent" if x.get("available") else x.get("why"))
        if x.get("replaced_by"):
            state = "superseded by judgement %s, a later judgement of the same output and revision; %s" % (x["replaced_by"], state)
        parts.append("%s judgement %s: %s %s on revision %s (%s)" % (role, x["judgement"], r["output"], r["verdict"],
                                                                   (r["revision_sha256"] or "?")[:12], state))
    if not ev_now:
        parts.append("no judgement attached")
    return ". ".join(parts) + "."


# ------------------------------------------------------------------------------------- symbols (F4)
# A decision concerns a Pine symbol only through its structured evidence: a judgement it rests on (or that limits its
# scope) cites a source line (F2 basis), the line's recorded hash is confirmed now, and that line, parsed in the
# revision's source snapshot, declares or uses the symbol as an identifier. A word in the decision's texts, a free
# reason or a comment is never a link.

IDENT = re.compile(r"[A-Za-z_]\w*")


def _local_declarations(f, symbol):
    """The statements of a function body that declare `symbol` (`=`, a tuple or a `for` loop variable)."""
    out = []
    for b in f["body"]:
        code = b["code"]
        a, t = impact.ASSIGN.match(code), impact.TUPLE.match(code)
        h = re.match(r"^for\s+(?:\[([^\]]*)\]|([A-Za-z_]\w*))", code)
        loop = [x.strip() for x in (h.group(1) or h.group(2)).split(",")] if h else []
        if (a and a.group(3) == "=" and a.group(2) == symbol) or symbol in loop \
                or (t and t.group(2) == "=" and symbol in [x.strip() for x in t.group(1).split(",")]):
            out.append(b)
    return out


def _visible(f, decl, st):
    """Whether a local declaration is visible at statement `st` of the same body: declared before it, and no
    statement between them leaves the block of the declaration (a smaller indentation; for a loop variable, the
    loop's own body)."""
    if decl["line"] >= st["line"]:
        return False
    loop = re.match(r"^for\b", decl["code"]) is not None
    return all(b["indent"] > decl["indent"] if loop else b["indent"] >= decl["indent"]
               for b in f["body"] if decl["line"] < b["line"] <= st["line"])


def _line_symbol(text, n, symbol):
    """What line n of one revision's source does with `symbol`: declares it, uses it (and which declaration, by Pine
    scope), neither — or None when the line holds no statement. `ambiguous` when the declaration cannot be told."""
    p = impact.parse(text)
    if p.get("problem"):
        return {"how": "ambiguous", "declarations": [], "why": "the source cannot be parsed (%s)" % p["problem"]}
    st = next((s for s in p["statements"] if s["line"] <= n <= s.get("last", s["line"])), None)
    if st is None:
        return None
    funcs = [f for fl in p["funcs"].values() for f in fl]
    defs = [d for d in p["defs"].get(symbol, []) if d.get("line")]
    if any(d["line"] == st["line"] for d in defs):
        d = next(d for d in defs if d["line"] == st["line"])
        return {"how": "declares", "declaration": {"kind": "variable", "line": d["line"], "op": d.get("op")}}
    for f in funcs:
        if f["line"] == st["line"] and symbol in (f.get("params") or []):
            return {"how": "declares", "declaration": {"kind": "parameter", "function": f["name"], "line": f["line"]}}
        if f["line"] == st["line"] and f["name"] == symbol:
            return {"how": "declares", "declaration": {"kind": "function", "line": f["line"]}}
    # inside a function body, a local declaration hides a global of the same name (Pine scope)
    host = next((f for f in funcs + [m for ml in p["methods"].values() for m in ml]
                 if any(b["line"] <= n <= b.get("last", b["line"]) for b in f["body"])), None)
    local = _local_declarations(host, symbol) if host else []
    mine = next((b for b in local if b["line"] == st["line"]), None)
    if mine:
        return {"how": "declares", "declaration": {"kind": "local variable", "function": host["name"], "line": mine["line"]}}
    used = {tok.split(".")[0] for _, tok in impact.names(impact._code(st["code"]))}
    if symbol not in used:
        return {"how": None}
    if local:
        seen = [b for b in local if _visible(host, b, st)]
        if len(seen) == 1 and len(local) == 1:
            return {"how": "uses", "declaration": {"kind": "local variable", "function": host["name"], "line": seen[0]["line"]},
                    "resolved_by": "the local declaration of %s in %s at line %d shadows any other %s"
                                   % (symbol, host["name"], seen[0]["line"], symbol)}
        hidden = [b for b in local if b not in seen]
        why = ("the local declaration of %s in %s at line %s is not established as visible at this line"
               % (symbol, host["name"], ", ".join(str(b["line"]) for b in hidden)) if hidden else
               "several local declarations of %s in %s (lines %s)" % (symbol, host["name"], ", ".join(str(b["line"]) for b in local)))
        return {"how": "ambiguous", "declarations": [{"kind": "local variable", "function": host["name"], "line": b["line"]}
                                                     for b in local],
                "why": "%s; which declaration line %d refers to is not established" % (why, n)}
    enclosing = [f for f in funcs if symbol in (f.get("params") or [])
                 and any(b["line"] <= n <= b.get("last", b["line"]) for b in f["body"])]
    if len(enclosing) == 1:
        f = enclosing[0]
        return {"how": "uses", "declaration": {"kind": "parameter", "function": f["name"], "line": f["line"]},
                "resolved_by": "the parameter of the enclosing function %s shadows any other %s" % (f["name"], symbol)}
    first = [d for d in defs if d.get("op") == "="]
    named = [f for f in funcs if f["name"] == symbol]
    candidates = [("variable", d["line"]) for d in first] + [("function", f["line"]) for f in named]
    if len(enclosing) > 1 or len(candidates) > 1:
        return {"how": "ambiguous", "declarations": [{"kind": k, "line": l} for k, l in candidates]
                + [{"kind": "parameter", "function": f["name"], "line": f["line"]} for f in enclosing],
                "why": "several declarations of %s; which one line %d refers to is not established" % (symbol, n)}
    if candidates:
        k, l = candidates[0]
        return {"how": "uses", "declaration": {"kind": k, "line": l,
                                                "reassigned_at": [d["line"] for d in defs if d.get("op") == ":="] or None}}
    return {"how": "ambiguous", "declarations": [], "why": "%s is used at line %d but no declaration of it is found" % (symbol, n)}


def _in_source_now(root, product, symbol):
    """What the product's registered source does today with `symbol` (J1): the lines that declare or use it as an
    identifier of the script, the lines where the word only appears (a built-in, an argument name), or `absent`.
    A fact of the current file only, never a link to a decision."""
    rel = product.get("source")
    if rel and Path(rel).is_absolute():
        rel = str(Path(rel).resolve().relative_to(Path(root).resolve())) if core.is_within(root, Path(rel)) else None
    real = judgement._here(root, Path(rel)) if rel else None
    if real is None or not real.is_file():
        return {"source": rel, "state": "unreadable", "lines": [], "mentions": [],
                "reading": "the registered source of %s cannot be read now" % product.get("slug")}
    raw = real.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    word = re.compile(r"(?<![\w.])%s(?!\w)" % re.escape(symbol))
    p = impact.parse(text)
    lines, mentions = [], []
    for st in p.get("statements") or []:
        if not word.search(impact._code(st["code"])):
            continue
        r = _line_symbol(text, st["line"], symbol)
        if r and r.get("how") in ("declares", "uses"):
            lines.append({"line": st["line"], "how": r["how"]})
        else:
            mentions.append(st["line"])
    sha = hashlib.sha256(raw).hexdigest()
    rev = sha[:12]
    if lines:
        state, reading = "present", "%s in the registered source of %s (revision %s): %s" % (
            symbol, product.get("slug"), rev, ", ".join("line %d %s it" % (l["line"], l["how"]) for l in lines))
    elif mentions:
        state, reading = "not-a-script-symbol", (
            "%s appears in the registered source of %s (revision %s) at line(s) %s but the script neither declares it nor "
            "uses a declaration of its own (a built-in or an argument name)" % (
                symbol, product.get("slug"), rev, ", ".join(str(n) for n in mentions)))
    else:
        state, reading = "absent", "%s does not appear in the code of the registered source of %s (revision %s)" % (
            symbol, product.get("slug"), rev)
    return {"source": rel, "sha256": sha, "state": state, "lines": lines, "mentions": mentions, "reading": reading}


def _source(root, check, role):
    lines = judgement_basis._snapshot_lines(root, check[role]["run_folder"]) if check[role].get("run_folder") else None
    return None if lines is None else "\n".join(lines) + "\n"


def _symbol_links(root, e, rows, symbol):
    """(state, links, pending, cited): how one decision is tied to `symbol` through its evidence."""
    links, pending, cited = [], [], 0
    for ref in e.get("evidence") or []:
        row = (rows or {}).get(ref["judgement"])
        if row is None:
            pending.append({"judgement": ref["judgement"], "why": "the judgement is no longer among this product's judgements"})
            continue
        basis = row["historical"].get("basis")
        cited_lines = ([x for x in (basis.get("evidence") or []) if x.get("kind") == "line"]
                       if isinstance(basis, dict) and "withheld" not in basis else [])
        now = {x.get("line"): x for x in row["check_now"].get("basis") or [] if x.get("kind") == "line"}
        for li in cited_lines:
            cited += 1
            n, state = li["line"], now.get(li["line"]) or {}
            if state.get("state") != "confirmed":
                pending.append({"judgement": ref["judgement"], "line": n,
                                "why": state.get("why") or state.get("state") or "not verifiable now"})
                continue
            for role in ("result", "reference"):
                # the cited line is a line of the result revision; in the reference it is read at its recorded
                # counterpart (the same position for a fact recorded before lines were aligned), if any
                at = n if role == "result" else li.get("reference_line", n)
                if at is None:
                    continue
                text = _source(root, row["check_now"], role)
                r = _line_symbol(text, at, symbol) if text is not None else None
                if r and r.get("how"):
                    src_lines = text.splitlines()
                    links.append(dict(r, judgement=ref["judgement"], evidence_role=ref["role"], output=ref["output"],
                                      verdict=ref["verdict"], line=at, run_role=role,
                                      revision_sha256=(row["historical"]["runs"].get(role) or {}).get("revision_sha256"),
                                      line_text=src_lines[at - 1].strip() if 0 < at <= len(src_lines) else None,
                                      **({"cited_line": n} if at != n else {})))
    if any(l["how"] in ("declares", "uses") for l in links):
        return "linked", links, pending, cited
    if any(l["how"] == "ambiguous" for l in links):
        return "ambiguous", links, pending, cited
    if pending:
        return "not verifiable now", links, pending, cited
    return ("no verifiable link" if cited == 0 else "not linked"), links, pending, cited


def _why(l):
    d = l.get("declaration") or {}
    cited = l.get("cited_line", l["line"])
    text = ("judgement %s (%s, %s %s) cites line %d; in revision %s (%s run) %s %s %s"
            % (l["judgement"], "rests on" if l["evidence_role"] == "supports" else "limits the scope", l["output"], l["verdict"],
               cited, (l.get("revision_sha256") or "?")[:12], l["run_role"],
               "that line" if cited == l["line"] else "its counterpart, line %d," % l["line"],
               "declares the symbol:" if l["how"] == "declares" else "uses the symbol:",
               "`%s`" % l["line_text"] if l.get("line_text") else ""))
    if l["how"] == "uses":
        text += " — its declaration: %s at line %s%s" % (
            "parameter of %s" % d.get("function") if d.get("kind") == "parameter" else
            "local variable of %s" % d.get("function") if d.get("kind") == "local variable" else d.get("kind"), d.get("line"),
            ", reassigned at %s" % d["reassigned_at"] if d.get("reassigned_at") else "")
    if l["how"] == "ambiguous":
        text += " — ambiguous: %s" % l.get("why")
    return text


def _by_symbol(root, entries, st, rows, symbol):
    groups = {k: [] for k in ("linked", "ambiguous", "not verifiable now", "no verifiable link", "not linked")}
    for e in entries:
        state, links, pending, cited = _symbol_links(root, e, rows, symbol)
        words = [f for f in ("subject", "decision", "rationale", "scope")
                 if re.search(r"(?<![\w.])%s(?!\w)" % re.escape(symbol), e.get(f) or "")]
        item = {"id": e["id"], "subject": e["subject"], "status": st[e["id"]], "cited_source_lines": cited,
                "links": [dict(l, why=_why(l)) for l in links], "not_verifiable": pending}
        if words and state in ("not linked", "no verifiable link"):
            item["word_in_text"] = ("%r appears in its %s, which is not a link: a decision concerns a symbol only through "
                                    "the source lines its judgements cite" % (symbol, ", ".join(words)))
        if state == "no verifiable link":
            item["why"] = ("its judgements cite no source line (or it rests on no judgement): it cannot be tied to a symbol; "
                           "its history is left as recorded")
        elif state == "not linked":
            item["why"] = "none of the %d source line(s) its judgements cite declares or uses %s" % (cited, symbol)
        groups[state].append(item)
    return groups


def listing(root, slug, subject=None, symbol=None):
    """The decisions of ONE product, each as recorded, with its status from the later events, and what its evidence
    gives now. Reads the product's files only; writes nothing; starts nothing."""
    root = Path(root)
    product = _product(root, slug)
    if not product:
        return {"ok": False, "reason": "unknown product identifier %r: no registered product of this workspace has it; nothing "
                                       "was read" % slug, "engine_invocations": 0}
    cur, why = _read(root, slug)
    if cur is None:
        return {"ok": False, "reason": why, "engine_invocations": 0}
    st = _status(cur["entries"], cur["events"])
    rows, _ = _judgement_rows(root, slug)
    if symbol is not None and not IDENT.fullmatch(symbol or ""):
        return {"ok": False, "reason": "%r is not a Pine identifier" % symbol, "engine_invocations": 0}
    groups = (_by_symbol(root, [e for e in cur["entries"] if not subject or e["subject"] == subject], st, rows, symbol)
              if symbol else None)
    keep = {x["id"] for k in ("linked", "ambiguous") for x in groups[k]} if groups else None
    out, subjects = [], {}
    for e in cur["entries"]:
        if subject and e["subject"] != subject:
            continue
        if keep is not None and e["id"] not in keep:
            continue
        ev_now = [_evidence_now(r, rows) for r in e.get("evidence") or []]
        out.append({"id": e["id"], "recorded": e, "status": st[e["id"]], "evidence_now": ev_now,
                    "reading": _describe(e, st[e["id"]], ev_now)})
        s = subjects.setdefault(e["subject"], {"in_force": [], "history": []})
        s["history"].append(e["id"])
        if st[e["id"]]["status"] == "in force":
            s["in_force"].append(e["id"])
    for name, s in subjects.items():
        if not s["in_force"]:
            s["note"] = "no decision in force on %r" % name
    res = {"ok": True, "product": slug, "file": str(Path("scripts") / slug / FILE) if cur["text"] else None,
            "decisions": out, "subjects": subjects, "events": cur["events"],
            "unreadable_entries": cur["unreadable"], "no_decision": None if out else "no decision is recorded for %s" % slug,
            "engine_invocations": 0, "note": NOTE}
    if groups is not None:
        for d in out:
            item = next(x for k in ("linked", "ambiguous") for x in groups[k] if x["id"] == d["id"])
            d["symbol"] = {"state": "linked" if item in groups["linked"] else "ambiguous", "links": item["links"],
                           "not_verifiable": item["not_verifiable"]}
            d["reading"] = d["reading"] + " Concerns %s: %s." % (symbol, "; ".join(l["why"] for l in item["links"]))
        res["no_decision"] = None if cur["entries"] else "no decision is recorded for %s" % slug
        res["symbol"] = {"name": symbol, "decisions_read": sum(len(v) for v in groups.values()),
                         "in_registered_source": _in_source_now(root, product, symbol),
                         "linked": [x["id"] for x in groups["linked"]], "ambiguous": [x["id"] for x in groups["ambiguous"]],
                         "not_verifiable_now": groups["not verifiable now"], "no_verifiable_link": groups["no verifiable link"],
                         "not_linked": groups["not linked"],
                         "scope": ("the decisions of %s only, tied to %s through the source lines their judgements cite "
                                   "(structured basis, checked now) and parsed in each revision; a word in a decision's texts, "
                                   "a free reason or a comment is not a link; decisions whose judgements cite no source line "
                                   "cannot be tied to a symbol and are listed under no_verifiable_link" % (slug, symbol)),
                         "none_found": None if groups["linked"] or groups["ambiguous"] else
                         ("no decision of %s is tied to %s by a verifiable source line; %d decision(s) could not be checked "
                          "(no cited source line, or evidence not verifiable now)" % (
                              slug, symbol, len(groups["no verifiable link"]) + len(groups["not verifiable now"])))}
    return res
