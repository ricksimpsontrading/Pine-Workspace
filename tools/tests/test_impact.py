# SPDX-License-Identifier: Apache-2.0
"""EXPERIMENTAL impact of a source change on the outputs (tools/pws_workspace/impact.py) and its use by
`local-test next` (D2): dependencies established from names in single-line definitions only;
constants stay identical; unfollowed constructs make the relation uncertain; a may-change output
identical on the tested bars is not an anomaly; an output predicted identical that differs is read
at its first divergence bar (D1); an unusable annex still makes everything unverifiable."""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.pws_workspace import annex_reader, impact, live, local_test, qualify, recommend
from tools.tests.test_adaptive_loop import make_run, rewrite_run
from tools.tests.test_next_check import REAL_COMPARE, ROOT

BASE = '''//@version=6
indicator("Demo")
r = ta.rsi(close, 14)
plot(r, "RSI", color=color.purple)
hline(70, "Upper", color=color.red)
hline(30, "Lower", color=color.green)
plotshape(r > 70, "Overbought", shape.triangledown, location.top, color=color.red)
'''


def status_of(an):
    return {r["output"]: r["status"] for r in an["outputs"]}


class Analysis(unittest.TestCase):
    def test_rsi_period_change(self):
        an = impact.analyse(BASE, BASE.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)"))
        self.assertEqual(status_of(an), {"RSI": "may-change", "Upper": "stays-identical", "Lower": "stays-identical",
                                         "Overbought": "may-change"})
        why = {r["output"]: r["because"] for r in an["outputs"]}
        self.assertEqual(why["Overbought"], ["Overbought <- r (line 3 changed: r = ta.rsi(close, 14) -> r = ta.rsi(close, 21))"])
        self.assertEqual(why["Upper"], "constant 70: depends on no definition")
        sx = impact.expectation(an)
        self.assertEqual((sx["unchanged"], sx["may_change"], sx["change"]), (["styles", "objects"], ["signals", "values"], []))

    def test_transitive_chain_and_unrelated_output(self):
        old = BASE.replace("r = ta.rsi(close, 14)", "src = close\nr = ta.rsi(src, 14)\nm = ta.sma(close, 5)") + 'plot(m, "MA")\n'
        an = impact.analyse(old, old.replace("src = close", "src = hl2"))
        st = status_of(an)
        self.assertEqual((st["RSI"], st["Overbought"], st["MA"]), ("may-change", "may-change", "stays-identical"))
        self.assertIn("RSI <- r (line 4) <- src (line 3 changed", next(r for r in an["outputs"] if r["output"] == "RSI")["because"][0])

    def test_same_name_or_value_is_not_a_dependency(self):
        old = BASE + 'rsi_copy = ta.rsi(close, 14)\nplot(rsi_copy, "RSI copy")\n'
        an = impact.analyse(old, old.replace("r = ta.rsi(close, 14)", "r = ta.rsi(close, 21)"))
        self.assertEqual(status_of(an)["RSI copy"], "stays-identical")    # same formula, separate definition

    def test_uncertain_constructs(self):
        old = BASE.replace("r = ta.rsi(close, 14)", "r = f(close)\nf(x) => ta.rsi(x, 14)")
        an = impact.analyse(old, old.replace("ta.rsi(x, 14)", "ta.rsi(x, 21)"))
        st = status_of(an)
        self.assertEqual((st["RSI"], st["Upper"]), ("may-change", "stays-identical"))   # E1b: the body change of f() is followed
        self.assertIn("body of f()", next(r for r in an["outputs"] if r["output"] == "RSI")["because"][0])
        old2 = BASE + "if close > open\n    r := r + 1\n"
        an2 = impact.analyse(old2, old2.replace("r + 1", "r + 2"))           # a write in an if block is followed now
        self.assertEqual(status_of(an2)["RSI"], "may-change")
        self.assertIn("RSI <- r (line 9 changed: r := r + 1 -> r := r + 2)", next(r for r in an2["outputs"] if r["output"] == "RSI")["because"][0])
        an3 = impact.analyse(BASE + "plot(r)\n", BASE.replace("14", "21") + "plot(r)\n")
        untitled = [r for r in an3["outputs"] if r["title"] is None][0]
        self.assertEqual((untitled["output"], untitled["status"]), ("plot@8", "may-change"))
        self.assertIn("no literal title", untitled["identity"])

    def test_state_qualifier_is_a_change(self):
        old = '//@version=6\nindicator("T")\nfloat r = close\nplot(r, "R")\nhline(50, "Mid")\n'
        an = impact.analyse(old, old.replace("float r = close", "var float r = close"))
        self.assertEqual(status_of(an), {"R": "may-change", "Mid": "stays-identical"})
        self.assertEqual(an["outputs"][0]["because"], ["R <- r (line 3 changed: float r = close -> var float r = close)"])

    def test_style_variable_is_reported_apart_from_the_value(self):
        old = '//@version=6\nindicator("T")\ntone = color.red\nx = close\nplot(x, "X", color=tone)\n'
        an = impact.analyse(old, old.replace("tone = color.red", "tone = color.blue"))
        x = an["outputs"][0]
        self.assertEqual(x["status"], "stays-identical")                     # the plotted value
        self.assertEqual(x["style"], {"status": "may-change", "because": ["X.color <- tone (line 3 changed: tone = color.red -> tone = color.blue)"]})
        self.assertNotIn("styles", impact.expectation(an)["unchanged"])
        unsure = old.replace("tone = color.red", "tone = pick()\npick() => color.red")
        x2 = impact.analyse(unsure, unsure.replace("color.red", "color.blue"))["outputs"][0]
        self.assertEqual(x2["style"]["status"], "may-change")               # E1b: the changed body of pick() is followed

    def test_colour_only_is_a_style_change(self):
        an = impact.analyse(BASE, BASE.replace("color.purple", "color.orange"))
        rsi = next(r for r in an["outputs"] if r["output"] == "RSI")
        self.assertEqual((rsi["status"], rsi["style_change"]), ("stays-identical", {"color": ("color.purple", "color.orange")}))
        self.assertNotIn("styles", impact.expectation(an)["unchanged"])


def patch_series(d, key, values):
    """Change one numeric series of a fixture run consistently (payload, annex, hashes)."""
    rep = json.loads((d / "run.json").read_text()); g = json.loads((d / "graphics.json").read_text())
    rep["normalized"]["plots"][key] = [dict(p, v=values[i]) for i, p in enumerate(rep["normalized"]["plots"][key])]
    rep["normalized_payload_sha256"] = annex_reader.payload_sha256(rep["normalized"])
    for s in g["series"]:
        if s["key"] == key:
            s["points"] = [dict(p, v=values[i]) for i, p in enumerate(s["points"])]
    g["normalized_payload_sha256"] = rep["normalized_payload_sha256"]
    text = json.dumps(g, indent=1) + "\n"; (d / "graphics.json").write_text(text)
    rep["graphics_annex"]["sha256"] = hashlib.sha256(text.encode()).hexdigest()
    (d / "run.json").write_text(json.dumps(rep, indent=1))


def add_series(d, key, values, kind="hline", n_points=None):
    """Add one series to a fixture run (payload, annex, hashes); `n_points` truncates it."""
    rep = json.loads((d / "run.json").read_text()); g = json.loads((d / "graphics.json").read_text())
    t0 = rep["normalized"]["plots"]["RSI"][0]["t"]; n = n_points if n_points is not None else len(values)
    pts = [{"t": t0 + i * 3600000, "v": values[i]} for i in range(n)]
    rep["normalized"]["plots"][key] = pts
    rep["normalized_payload_sha256"] = annex_reader.payload_sha256(rep["normalized"])
    g["series"].append({"key": key, "title": key, "callsite": "#9", "kind": kind, "options": {"color": "#00FF00"}, "points": pts})
    g["normalized_payload_sha256"] = rep["normalized_payload_sha256"]
    text = json.dumps(g, indent=1) + "\n"; (d / "graphics.json").write_text(text)
    rep["graphics_annex"]["sha256"] = hashlib.sha256(text.encode()).hexdigest()
    (d / "run.json").write_text(json.dumps(rep, indent=1))



EMA_NATURAL = """//@version=6
indicator("EMA cross", overlay = true)
length = input.int(21, "Length")
showSignals = input.bool(true, "Show signals")
basis = ta.ema(close, length)
crossUp = ta.crossover(close, basis)
plot(basis, color = color.orange, linewidth = 2)
plotshape(showSignals and crossUp,
     style = shape.triangleup,
     location = location.belowbar,
     color = color.teal,
     size = size.small)
"""


def _an(before, change):
    return impact.analyse(before, before.replace(*change))


def _by_site(an):
    return {r["site"]: r for r in an["outputs"]}


class HonestImpact(unittest.TestCase):
    """E1a: never `stays-identical` for what the analysis does not follow; every output call visible."""

    def test_var_written_in_an_if_block(self):                      # E0 c06 / Count
        src = ('//@version=6\nindicator("Counter")\nthreshold = input.float(1.0, "Threshold")\nvar int count = 0\n'
               'if close - open > threshold\n    count += 1\nplot(count, "Count")\nplot(close - open, "Body")\n')
        o = _by_site(_an(src, ("1.0", "2.0")))
        self.assertEqual((o["plot@7"]["status"], o["plot@8"]["status"]), ("may-change", "stays-identical"))
        self.assertIn("count (line 4, 5, 6) <- threshold (line 3 changed", o["plot@7"]["because"][0])

    def test_method_on_a_receiver_that_depends(self):                # E0 r3 / Upper
        src = ('//@version=6\nindicator("Typed band", overlay = true)\ntype Band\n    float mid\n    float width\n'
               'method upper(Band b) =>\n    b.mid + b.width\nlength = input.int(20, "Length")\n'
               'b = Band.new(ta.sma(close, length), ta.atr(14))\nplot(b.upper(), "Upper")\nplot(ta.atr(14), "ATR")\n')
        o = _by_site(_an(src, ('input.int(20, "Length")', 'input.int(30, "Length")')))
        self.assertEqual((o["plot@10"]["status"], o["plot@11"]["status"]), ("may-change", "stays-identical"))
        self.assertNotIn("also_uncertain", o["plot@10"])               # E2: upper(Band b) is followed, b is a Band
        self.assertIn("Upper <- b (line 9) <- length (line 8 changed", o["plot@10"]["because"][0])
        self.assertIn("b.upper(): b is of type Band: b = Band.new(ta.sma(close, length), ta.atr(14)) (line 9); the definition "
                      "called is method upper(Band b) (line 6); it uses b = b and no global name", o["plot@10"]["notes"])

    def test_two_methods_of_the_same_name(self):                    # E0 a1b / Fast level
        src = ('//@version=6\nindicator("M", overlay = true)\nlength = input.int(20, "Length")\ntype Fast\n    float v\n'
               'type Slow\n    float v\nmethod level(Fast f) =>\n    f.v + ta.sma(close, length)\nmethod level(Slow s) =>\n'
               '    s.v + ta.sma(close, 100)\nfastOne = Fast.new(0.0)\nplot(fastOne.level(), "Fast level")\n')
        o = _by_site(_an(src, ("20", "30")))["plot@13"]
        self.assertEqual(o["status"], "may-change")                      # E2: fastOne is a Fast, level(Fast f) reads length
        self.assertIn("Fast level <- method level(Fast f) (line 8) with f = fastOne <- length (line 3 changed", o["because"][0])

    def test_value_modified_by_a_user_function(self):               # E0 a2 / Last
        src = ('//@version=6\nindicator("A")\nlength = input.int(10, "Length")\nvar buf = array.new<float>()\n'
               'push(a, x) =>\n    a.push(x)\n    a.size()\npush(buf, ta.sma(close, length))\nplot(buf.size(), "Size")\n'
               'plot(buf.size() > 0 ? buf.last() : na, "Last")\nplot(close, "Close")\n')
        o = _by_site(_an(src, ("10", "20")))
        self.assertEqual(o["plot@10"]["status"], "may-change")          # E2: push() is followed, a is bound to buf
        self.assertIn("Last <- buf (line 4, 8) <- length (line 3 changed", o["plot@10"]["because"][0])
        self.assertEqual(o["plot@9"]["status"], "stays-identical")      # the size counts the additions, not their values
        self.assertEqual(o["plot@11"]["status"], "stays-identical")

    def test_built_in_mutation_and_compound_loop_write(self):
        push = ('//@version=6\nindicator("P")\nlength = input.int(10, "Length")\nvar vals = array.new<float>()\n'
                'vals.push(ta.sma(close, length))\nplot(vals.last(), "Last pushed")\nplot(close, "Close")\n')
        o = _by_site(_an(push, ("10", "20")))
        self.assertEqual((o["plot@6"]["status"], o["plot@7"]["status"]), ("may-change", "stays-identical"))
        loop = ('//@version=6\nindicator("L")\nn = input.int(5, "Count")\nfloat acc = 0.0\nfor i = 0 to n - 1\n'
                '    acc -= low[i]\nplot(acc, "Acc")\nplot(high - low, "Range")\n')
        o = _by_site(_an(loop, ('input.int(5, "Count")', 'input.int(8, "Count")')))
        self.assertEqual((o["plot@7"]["status"], o["plot@8"]["status"]), ("may-change", "stays-identical"))

    def test_untitled_and_multiline_outputs_are_visible_with_their_lines(self):   # maquette EMA, natural form
        an = _an(EMA_NATURAL, ('input.int(21, "Length")', 'input.int(34, "Length")'))
        o = _by_site(an)
        self.assertEqual(sorted(o), ["plot@7", "plotshape@8"])
        self.assertEqual((o["plot@7"]["lines"], o["plotshape@8"]["lines"]), ([7], [8, 9, 10, 11, 12]))
        self.assertEqual((o["plot@7"]["status"], o["plotshape@8"]["status"]), ("may-change", "may-change"))
        self.assertIn("crossUp (line 6) <- basis (line 5) <- length (line 3 changed", o["plotshape@8"]["because"][0])
        gates = {g["operand"]: g["reaches_change"] for g in o["plotshape@8"]["gates"]}
        self.assertEqual(gates, {"showSignals": False, "crossUp": True})
        self.assertIn("no literal title", o["plotshape@8"]["identity"])
        self.assertEqual(sorted(impact.expectation(an)["outputs"]), ["plot@7", "plotshape@8"])

    def test_invalid_draft_concludes_nothing(self):                 # E0 c08
        bad = EMA_NATURAL.replace("ta.ema(close, length)", "ta.ema(close, length")
        an = _an(bad, ('input.int(21, "Length")', 'input.int(34, "Length")'))
        self.assertEqual({r["site"]: r["status"] for r in an["outputs"]}, {"plot@7": "uncertain", "plotshape@8": "uncertain"})
        self.assertIn("bracket opened at line 5 is never closed", an["outputs"][0]["because"][0])
        sx = impact.expectation(an)
        self.assertEqual((sx["unchanged"], sx["may_change"]), ([], []))

    def test_request_security_link_is_static(self):                 # E0 c10
        src = ('//@version=6\nindicator("HTF", overlay = true)\nlength = input.int(20, "Length")\n'
               'htf = request.security(syminfo.tickerid, "D", ta.ema(close, length))\nplot(htf, "HTF EMA")\n'
               'plot(volume, "Volume")\n')
        o = _by_site(_an(src, ("20", "40")))
        self.assertEqual((o["plot@5"]["status"], o["plot@6"]["status"]), ("may-change", "stays-identical"))
        self.assertIn("the static link is established", o["plot@5"]["notes"][0])

    def test_shared_title_is_reported_by_call_site(self):            # E0 c02
        src = ('//@version=6\nindicator("Two", overlay = true)\nfastLen = input.int(10, "Fast length")\n'
               'fast = ta.sma(close, fastLen)\nslow = ta.sma(close, 100)\nplot(fast, "Line")\nplot(slow, "Line")\n')
        an = _an(src, ("10,", "12,"))
        self.assertEqual({r["output"]: r["status"] for r in an["outputs"]}, {"plot@6": "may-change", "plot@7": "stays-identical"})
        self.assertIn("is shared by 2 outputs", an["outputs"][1]["identity"])


class CallSiteOutputsInNext(unittest.TestCase):
    def test_an_output_reported_by_call_site_is_not_measured(self):
        inv = {"bars": 30, "report": {"#0": 30}, "annex": {"#0": [30], "plotshape#0": [30]}}
        lim = recommend._proof("plot@7", "values", inv, inv, "pexec-a", "pexec-b")
        self.assertEqual(lim["kind"], "unidentified")
        self.assertIn("cannot be identified in the runs", lim["limit"])
        self.assertIsNone(recommend._proof("RSI", "values", {"bars": 30, "report": {"RSI": 30}, "annex": {"RSI": [30]}},
                                           {"bars": 30, "report": {"RSI": 30}, "annex": {"RSI": [30]}}, "a", "b"))


ENVELOPE = """//@version=6
indicator("Envelope demo", overlay = true)
length = input.int(20, "Length")
factor = input.float(2.0, "Factor")
src = input(close, "Source")
mid = ta.sma(src, length)
width = factor * ta.atr(14)
upper = mid + width
lower = mid - width
plot(mid, "Basis", color = #2962FF)
p1 = plot(upper, "Upper", color = #F23645)
p2 = plot(lower, "Lower", color = #089981)
fill(p1, p2, title = "Zone", color = color.new(#2196F3, 90))
"""


class AssignedOutputs(unittest.TestCase):
    """An output bound to a variable (p1 = plot(...)) is an output, and its handle explains a fill."""

    def setUp(self):
        self.an = impact.analyse(ENVELOPE, ENVELOPE.replace('input.float(2.0, "Factor")', 'input.float(2.5, "Factor")'))
        self.o = {r["output"]: r for r in self.an["outputs"]}

    def test_each_band_appears_once_with_its_title_and_line(self):
        self.assertEqual([r["output"] for r in self.an["outputs"]], ["Basis", "Upper", "Lower", "Zone"])
        self.assertEqual([(self.o[k]["site"], self.o[k]["lines"], self.o[k].get("handle")) for k in ("Upper", "Lower")],
                         [("plot@11", [11], "p1"), ("plot@12", [12], "p2")])
        self.assertEqual((self.o["Upper"]["status"], self.o["Lower"]["status"]), ("may-change", "may-change"))
        self.assertIn("Upper <- upper (line 8) <- width (line 7) <- factor (line 4 changed", self.o["Upper"]["because"][0])

    def test_direct_plot_is_still_recognised_and_certain(self):
        b = self.o["Basis"]
        self.assertEqual((b["site"], b["status"]), ("plot@10", "stays-identical"))
        self.assertEqual(b["because"], "depends on length, mid, src, none of which changed")

    def test_fill_geometry_follows_both_ends_and_colour_is_apart(self):
        z = self.o["Zone"]
        self.assertEqual(z["status"], "may-change")
        self.assertEqual([c.split(" <- ")[1] for c in z["because"]], ["p1 (line 11)", "p2 (line 12)"])
        self.assertEqual(z["fill"]["ends"], [{"handle": "p1", "output": "Upper"}, {"handle": "p2", "output": "Lower"}])
        self.assertEqual(z["style"]["status"], "stays-identical")        # color.new(#2196F3, 90) is a constant

    def test_no_parasitic_reason_and_a_real_unknown_function_is_still_reported(self):
        dump = json.dumps(self.an["outputs"])
        for parasite in ("input() is not a known function", "plot() is not a known function", "F23645", "2962FF", "089981", "2196F3"):
            self.assertNotIn(parasite, dump)
        src = '//@version=6\nindicator("U")\nk = input.int(14, "K")\nplot(foo(close, k), "Foo")\n'
        foo = impact.analyse(src, src.replace("14", "21"))["outputs"][0]
        self.assertIn("foo() is not a known function (not followed)", foo["also_uncertain"])

    def test_hline_handles_in_a_fill(self):
        src = ('//@version=6\nindicator("H")\nh1 = hline(70, "Top")\nh2 = hline(30, "Bottom")\n'
               'fill(h1, h2, color = color.new(#7E57C2, 90))\nplot(close, "Close")\n')
        an = impact.analyse(src, src.replace('"Close"', '"Close price"'))
        o = {r["site"]: r for r in an["outputs"]}
        self.assertEqual((o["hline@3"]["output"], o["hline@4"]["output"]), ("Top", "Bottom"))
        self.assertEqual(o["fill@5"]["status"], "stays-identical")
        self.assertEqual(o["fill@5"]["fill"]["ends"], [{"handle": "h1", "output": "Top"}, {"handle": "h2", "output": "Bottom"}])

    def test_user_function_is_followed_and_an_uncovered_body_stays_uncertain(self):
        src = ENVELOPE.replace("mid = ta.sma(src, length)", "mid = avg(src, length)").replace(
            'src = input(close, "Source")', 'src = input(close, "Source")\navg(s, n) =>\n    ta.sma(s, n)')
        an = impact.analyse(src, src.replace('input.float(2.0, "Factor")', 'input.float(2.5, "Factor")'))
        basis = next(r for r in an["outputs"] if r["output"] == "Basis")
        self.assertEqual(basis["status"], "stays-identical")                  # E1b: the body of avg() is followed
        loop = src.replace("avg(s, n) =>\n    ta.sma(s, n)", "avg(s, n) =>\n    float t = 0.0\n    for i = 0 to n - 1\n        t += s[i]\n    t / n")
        an = impact.analyse(loop, loop.replace('input.float(2.0, "Factor")', 'input.float(2.5, "Factor")'))
        basis = next(r for r in an["outputs"] if r["output"] == "Basis")
        self.assertEqual(basis["status"], "uncertain")
        self.assertEqual(basis["because"], ["avg() is a user function (line 6) whose body is not followed: a for block at line 8 is not followed"])


class FillAndInitialisationInNext(unittest.TestCase):
    def test_fill_is_read_through_its_ends_and_its_colour(self):
        nan = None
        inv = lambda up, lo, colour: {"bars": 4, "report": {"Upper": 4, "Lower": 4}, "annex": {"Upper": [4], "Lower": [4], "Zone": [4]},
                                     "fills": {"Zone": {"plot1": "Upper", "plot2": "Lower", "color": colour}},
                                     "values": {"Upper": up, "Lower": lo, "Zone": [nan] * 4}}
        a, b = inv([nan, 1.0, 2.0, 3.0], [nan, 0.0, 0.0, 0.0], "c1"), inv([nan, 1.0, 2.5, 3.5], [nan, 0.0, 0.0, 0.0], "c1")
        self.assertEqual(recommend._bar_counts("Upper", a, b),
                         {"bars": 4, "defined": 3, "changed": 2, "no_value": [[0, 0]], "reference_only": [], "result_only": [],
                          "first_difference": 2, "first_difference_kind": "values", "first_value_difference": 2})
        txt = recommend._observed_text("Upper", {"first_index": 2}, recommend._bar_counts("Upper", a, b), 4)
        self.assertEqual(txt, "changed on 2 of the 3 bars defined in both runs, first divergence at bar 2 (two different values); "
                              "no value in either run at bar 0; first difference between two defined values at bar 2")

    def test_a_value_missing_in_one_run_only_is_not_a_value_difference(self):     # E3
        nan = None
        inv = lambda v: {"values": {"L": v}}
        a, b = inv([nan, 1.0, 2.0, 3.0, 4.0, 5.0]), inv([nan, 1.0, nan, 3.0, 4.0, 5.0])
        c = recommend._bar_counts("L", a, b)
        self.assertEqual((c["reference_only"], c["result_only"], c["changed"], c["first_difference_kind"]), ([[2, 2]], [], 0, "reference-only"))
        self.assertEqual(recommend._observed_text("L", {"first_index": 2}, c, 6),
                         "changed on 0 of the 4 bars defined in both runs, first divergence at bar 2 (a value in the reference run only); "
                         "no value in either run at bar 0; a value in the reference run only at bar 2; no difference between two defined values")
        c = recommend._bar_counts("L", b, a)                                     # reference and result swapped
        self.assertEqual((c["reference_only"], c["result_only"], c["first_difference_kind"]), ([], [[2, 2]], "result-only"))


BANDS = """//@version=6
indicator("MA bands demo", overlay = true)
length = input.int(20, "Length")
maType = input.string("SMA", "MA type", options = ["SMA", "EMA", "RMA"])
src = input(close, "Source")
mult = input.float(2.0, "Multiplier")
pick(source, len, kind) =>
    switch kind
        "SMA" => ta.sma(source, len)
        "EMA" => ta.ema(source, len)
        => ta.rma(source, len)
basis = pick(src, length, maType)
dev = mult * ta.stdev(src, length)
plot(basis, "Basis", color = #2962FF)
p1 = plot(basis + dev, "Upper", color = #F23645)
p2 = plot(basis - dev, "Lower", color = #089981)
"""
MULT = ('input.float(2.0, "Multiplier")', 'input.float(2.5, "Multiplier")')


class UserFunctions(unittest.TestCase):
    """E1b: user functions with a followed body (locals, one-line switch cases, default branch)."""

    def an(self, src):
        return {r["output"]: r for r in impact.analyse(src, src.replace(*MULT))["outputs"]}

    def test_switch_without_the_changed_name_is_independent(self):
        o = self.an(BANDS)
        self.assertEqual((o["Basis"]["status"], o["Upper"]["status"], o["Lower"]["status"]), ("stays-identical", "may-change", "may-change"))
        note = o["Basis"]["notes"][0]
        self.assertIn("pick() (line 7) returns one branch of `switch kind` (kind = maType", note)
        self.assertIn('branch "SMA" (line 9) uses len = length, source = src', note)
        self.assertIn("the default branch (line 11) uses len = length, source = src", note)
        self.assertTrue(note.endswith("no branch reaches the change"))
        self.assertIn("Upper <- dev (line 13) <- mult (line 6 changed", o["Upper"]["because"][0])

    def test_a_branch_reading_the_global_makes_it_may_change(self):
        src = BANDS.replace('        "EMA" => ta.ema(source, len)', '        "EMA" => ta.ema(source, len)\n        "WIDE" => ta.sma(source, len) + mult * ta.atr(len)')
        o = self.an(src)["Basis"]
        self.assertEqual(o["status"], "may-change")
        self.assertIn("pick() (line 7) with kind = maType, len = length, source = src <- mult (line 6 changed", o["because"][0])
        self.assertIn('the conclusion depends on branch "WIDE" (line 11)', o["notes"][0])

    def test_the_default_branch_counts(self):
        src = BANDS.replace("        => ta.rma(source, len)", "        => ta.wma(source, len) * mult")
        o = self.an(src)["Basis"]
        self.assertEqual(o["status"], "may-change")
        self.assertIn("the conclusion depends on the default branch (line 11)", o["notes"][0])

    def test_a_parameter_named_like_the_changed_global(self):
        src = ('//@version=6\nindicator("S", overlay = true)\nmult = input.float(2.0, "Multiplier")\nbasis = ta.sma(close, 20)\n'
               'scale(x, mult) =>\n    span = ta.stdev(x, 20)\n    x + mult * span\nplot(scale(basis, 1.0), "Fixed scale")\n'
               'plot(scale(basis, mult), "Input scale")\n')
        o = self.an(src)
        self.assertEqual((o["Fixed scale"]["status"], o["Input scale"]["status"]), ("stays-identical", "may-change"))
        self.assertIn("mult is its parameter (line 5), bound here to 1.0 — the global mult (line 3) is not read", o["Fixed scale"]["notes"][0])

    def test_overloads_and_methods_stay_uncertain(self):
        src = BANDS + "f(x) => x\nf(x, y) => x + y\nplot(f(dev), \"Overloaded\")\n"
        o = self.an(src)["Overloaded"]
        self.assertIn("f() has 2 declarations", " ".join(o.get("also_uncertain") or o["because"]))

class PerOutputNext(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pws impact "))
        self.root = self.tmp / "root"; (self.root / live.WORK / "x").mkdir(parents=True)
        self.src = self.root / live.WORK / "x" / "S.pine"
        self.sess = {"slug": "x", "work_source": str(self.src), "dataset": "d", "language": "fr", "token": "t1"}
        (self.root / live.SESSION).write_text(json.dumps(self.sess))
        self.plan, self.n, self.rewrite = {}, 0, {}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fake_run(self, root, slug, dataset, graphics, lang, source=None, origin=None):
        text = Path(source).read_text(); self.n += 1; rid = "pexec-%02d" % self.n
        vals, upper, lower = self.plan[text]
        d = make_run(self.tmp / "runs" / rid, rid, vals=vals, src=text, shape=[0.0] * 30)
        if upper:
            patch_series(d, "Upper", upper)
        if lower is not None:
            add_series(d, "Lower", [30] * 30, n_points=lower)
        if self.rewrite.get(text):
            rewrite_run(d, **self.rewrite[text])
        return {"ok": True, "run_id": rid, "run_dir": str(d), "execution_status": "PINETS_EXECUTION_PASS", "error": None,
                "source_sha256": hashlib.sha256(text.encode()).hexdigest()}

    def compute(self, text, vals=None, upper=None, lower=30):
        """`lower`: number of points of the 'Lower' series in this run (None: absent)."""
        self.plan[text] = (vals, upper, lower); self.src.write_text(text)
        with mock.patch.object(local_test, "run", side_effect=self.fake_run), \
                mock.patch.object(local_test, "chart_component", return_value=True), \
                mock.patch.object(live, "write_work_frame", return_value=None), \
                mock.patch.object(qualify, "compare_runs", lambda root, a, b, runner=None: REAL_COMPARE(ROOT, a, b)):
            return live.compute(self.root, self.sess, "save")

    def declare(self, text):
        self.src.write_text(text)
        return live.expect(self.root, from_impact=True, note="RSI 14 -> 21")["expectation"]

    def test_period_change_signal_identical_on_tested_bars(self):
        src = BASE.replace("plotshape(r > 70", "plotshape(r > 70").replace('"Overbought"', '"Sig"')
        self.compute(src)
        new = src.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
        e = self.declare(new)                                             # bound to the saved revision, before its result
        self.assertEqual((e["revision_sha256"], e["result_already_finished"]), (live._sha(self.src), False))
        self.assertEqual(e["outputs"]["Sig"]["status"], "may-change"); self.assertEqual(e["outputs"]["Upper"]["status"], "stays-identical")
        self.compute(new, vals=[40.0 + i for i in range(30)])
        r = recommend.next_check(self.root); n = r["next_check"]
        self.assertEqual(n["kind"], "none")
        obs = {o["output"]: o for o in r["outputs_observed"]}
        self.assertEqual(obs["RSI"]["observed"], "changed on 29 of the 30 bars defined in both runs, first divergence at bar 0")
        self.assertEqual(obs["Sig"]["note"], "depends on the change but stays identical on these bars (not an anomaly)")
        self.assertEqual(obs["Upper"]["observed"], "identical on the 30 bars defined in both runs (measured in both results)")
        self.assertEqual(obs["Lower"]["observed"], "identical on the 30 bars defined in both runs (measured in both results)")

    def test_output_predicted_identical_that_differs_is_read_at_its_bar(self):
        src = BASE.replace('"Overbought"', '"Sig"')
        self.compute(src)
        new = src.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
        self.declare(new)
        upper = [70] * 30; upper[17] = 71
        self.compute(new, vals=[40.0 + i for i in range(30)], upper=upper)
        n = recommend.next_check(self.root)["next_check"]
        self.assertEqual((n["kind"], n["series"], n["bar"]), ("read-bar", "Upper", 17))
        self.assertIn("was predicted to stay identical (constant 70: depends on no definition)", n["reason"])
        self.assertEqual((n["at_bar"]["reference"]["chart_value"], n["at_bar"]["result"]["chart_value"]), (70, 71))

    def _lower_case(self, ref_lower, cur_lower):
        src = BASE.replace('"Overbought"', '"Sig"')
        self.compute(src, lower=ref_lower)
        new = src.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
        self.declare(new)
        self.compute(new, vals=[40.0 + i for i in range(30)], lower=cur_lower)
        return recommend.next_check(self.root)

    def test_output_absent_from_both_results_is_not_called_identical(self):
        r = self._lower_case(None, None); n = r["next_check"]
        self.assertEqual((n["kind"], n["outputs"]), ("incomplete-proof", ["Lower"]))
        self.assertIn("Lower absent from both results: the reference pexec-01 and the result pexec-02 have no series 'Lower' (report and annex)", n["reason"])
        obs = {o["output"]: o for o in r["outputs_observed"]}
        self.assertTrue(obs["Lower"]["observed"].startswith("not comparable: absent from both results"))
        self.assertEqual(obs["Upper"]["observed"], "identical on the 30 bars defined in both runs (measured in both results)")   # facts kept
        self.assertEqual(obs["RSI"]["observed"], "changed on 29 of the 30 bars defined in both runs, first divergence at bar 0")
        self.assertNotIn("no further check", json.dumps(n))

    def test_output_absent_from_one_result(self):
        n = self._lower_case(30, None)["next_check"]
        self.assertEqual(n["kind"], "incomplete-proof")
        self.assertIn("Lower absent from the result pexec-02 (no series 'Lower' in its report or annex), present in the other run", n["reason"])

    def test_output_partially_covered(self):
        # through the normal path the reader contract already refuses an annex that does not cover the dataset
        # (OTHER_DATASET); the proof rule itself is checked here on inventories
        ref = {"bars": 30, "report": {"Lower": 30}, "annex": {"Lower": [30]}}
        cur = {"bars": 30, "report": {"Lower": 20}, "annex": {"Lower": [20]}}
        lim = recommend._proof("Lower", "values", ref, cur, "pexec-01", "pexec-02")
        self.assertEqual(lim["limit"], "partially covered: result pexec-02 covers 20 of its 30 bars (report)")
        self.assertIsNone(recommend._proof("Lower", "values", ref, dict(cur, report={"Lower": 30}, annex={"Lower": [30]}),
                                           "pexec-01", "pexec-02"))
        sig = recommend._proof("Sig", "signals", {"bars": 30, "report": {"Sig": 30}, "annex": {}}, {"bars": 30, "report": {"Sig": 30}, "annex": {"Sig": [30]}}, "a", "b")
        self.assertEqual(sig["kind"], "absent")                         # a signal is proven by its annex only

    def test_ambiguous_output(self):
        src = BASE.replace('"Overbought"', '"Sig"')
        self.compute(src)
        new = src.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
        self.declare(new)
        rec = self.compute(new, vals=[40.0 + i for i in range(30)])
        add_series(Path(rec["run_dir"]), "Upper", [70] * 30)                 # a second series named Upper
        lt = live._read_json(live.work_dir(self.root, "x") / "latest.json")
        n = recommend.next_check(self.root)["next_check"]
        self.assertEqual(n["kind"], "incomplete-proof")
        self.assertIn("Upper ambiguous: result pexec-02 has 2 series named 'Upper' in its annex", n["reason"])

    def test_signal_needs_its_annex(self):
        src = BASE.replace('"Overbought"', '"Sig"')
        self.compute(src)
        new = src.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
        self.declare(new)
        rec = self.compute(new, vals=[40.0 + i for i in range(30)])
        g = json.loads((Path(rec["run_dir"]) / "graphics.json").read_text())
        g["series"] = [x for x in g["series"] if x["key"] != "Sig"]
        (Path(rec["run_dir"]) / "graphics.json").write_text(json.dumps(g))   # altered: refused, never a proof
        self.assertEqual(recommend.next_check(self.root)["next_check"]["kind"], "unverifiable")

    def test_reference_bytes_must_be_the_recorded_revision(self):
        src = BASE.replace('"Overbought"', '"Sig"')
        rec = self.compute(src)
        snap = Path(rec["run_dir"]) / "S.pine"
        snap.write_text(src.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)"))   # same recorded SHA, other bytes
        self.src.write_text(src.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)"))
        r = live.impact_of_change(self.root)
        self.assertEqual((r["ok"], r["refused"]), (False, "reference-mismatch"))
        self.assertIn("does not match its recorded revision", r["reason"])
        with self.assertRaises(ValueError):
            live.expect(self.root, from_impact=True)
        exps = live._read_json(live.work_dir(self.root, "x") / live.EXPECT) or {}
        self.assertNotIn(live._sha(self.src), exps)                            # nothing recorded from that reference

    # ------------------------------------------------------------------ runs that are not comparable
    def _not_comparable_case(self, **rewrite):
        """D2 fixture, Lower present in both runs, 30 bars each; the result run rewritten (dataset,
        configuration, executor), each run staying valid on its own."""
        src = BASE.replace('"Overbought"', '"Sig"')
        self.compute(src)
        new = src.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
        self.declare(new)
        self.rewrite[new] = rewrite
        upper = [70] * 30; upper[17] = 71                                  # a "divergence" that must never be stated
        self.compute(new, vals=[40.0 + i for i in range(30)], upper=upper if rewrite.get("close_delta") else None)
        for rid in ("pexec-01", "pexec-02"):
            self.assertTrue(local_test.check(self.root, self.tmp / "runs" / rid)["ok"], rid)
        return recommend.next_check(self.root)

    def assert_nothing_between_the_runs(self, r, short):
        n = r["next_check"]
        self.assertEqual((n["kind"], n["runs"]), ("not-comparable", {"reference": "pexec-01", "result": "pexec-02"}))
        self.assertNotIn("bar", n); self.assertNotIn("at_bar", n); self.assertNotIn("command", n)
        self.assertEqual([o["output"] for o in r["outputs_observed"]], ["Lower", "RSI", "Sig", "Upper"])
        for o in r["outputs_observed"]:                                      # the limit applies to EVERY output
            self.assertEqual(o["observed"], "not comparable: the runs are not comparable (%s): reference pexec-01, "
                                            "result pexec-02" % short, o["output"])
            self.assertNotIn("note", o)
        self.assertEqual(sorted(u["output"] for u in r["outputs_not_comparable"]), ["Lower", "RSI", "Sig", "Upper"])
        self.assertIsNone(r["facts"]); self.assertEqual(r["missing"], [n["reason"]])
        self.assertEqual(r["qualification"]["change"], "not-comparable"); self.assertNotIn("facets", r["qualification"])
        dump = json.dumps(r)
        for claim in ("identical on", "first divergence at", "measured in both", "first established", "changed, "):
            self.assertNotIn(claim, dump)

    def test_other_dataset_global_verdict_and_every_output_row(self):
        r = self._not_comparable_case(days=365)
        n = r["next_check"]
        self.assertEqual(n["reasons"], ["dataset_sha256"])
        self.assertEqual(n["reason"], "the reference pexec-01 and the result pexec-02 are not comparable: the two runs used "
                                      "different datasets (same 30 bars and prices, every timestamp shifted by +365 days); no "
                                      "equality, difference or first divergence between them can be established, for any output")
        self.assert_nothing_between_the_runs(r, "different datasets")
        ref, cur = n["per_run"]["reference"], n["per_run"]["result"]          # facts verified separately for each run
        self.assertEqual((ref["dataset"]["bars"], ref["dataset"]["first_time"]), (30, "2020-01-01T00:00:00Z"))
        self.assertEqual((cur["dataset"]["bars"], cur["dataset"]["first_time"]), (30, "2020-12-31T00:00:00Z"))
        self.assertTrue(ref["dataset"]["matches_report"] and cur["dataset"]["matches_report"])
        self.assertEqual(r["outputs_observed"][0]["per_run"], {"reference": {"report_points": 30, "annex_points": 30},
                                                                "result": {"report_points": 30, "annex_points": 30}})

    def test_same_timestamps_other_prices_never_designate_a_bar(self):
        r = self._not_comparable_case(close_delta={5: 100})
        self.assertIn("same timestamps, prices differ from bar 5", r["next_check"]["reason"])
        self.assert_nothing_between_the_runs(r, "different datasets")

    def test_other_configuration_or_executor(self):
        r = self._not_comparable_case(configuration={"inputs": {"len": 21}})
        self.assertEqual(r["next_check"]["reasons"], ["configuration"])
        self.assertIn("the run configuration differs (inputs)", r["next_check"]["reason"])
        self.assert_nothing_between_the_runs(r, "different run configurations")

    def test_other_executor(self):
        r = self._not_comparable_case(fingerprint="c" * 64)
        self.assertEqual(r["next_check"]["reasons"], ["executor_fingerprint"])
        self.assertIn("(reference bbbbbbbbbbbb, result cccccccccccc)", r["next_check"]["reason"])
        self.assert_nothing_between_the_runs(r, "different executors")

    def test_stale_qualification_claiming_comparable_runs_is_not_trusted(self):
        self._not_comparable_case(days=365)
        f = live.work_dir(self.root, "x") / "latest.json"; lt = live._read_json(f)
        q = lt["qualification"]
        q.pop("comparability", None)                                         # as written by an earlier version
        q.update(compare_runs={"comparable": True, "status": "PINETS_REGRESSION_UNCHANGED", "changed": []}, change="unchanged",
                 annex="compared (reader contract v1 passed on both)", uncertain=[],
                 divergences=[], facets={"values": [], "signals": [], "objects": [], "styles": []})
        live._write_json(f, lt)
        r = recommend.next_check(self.root)
        self.assertEqual(r["next_check"]["reasons"], ["dataset_sha256"])
        self.assert_nothing_between_the_runs(r, "different datasets")

    def test_not_comparable_comes_first_and_keeps_the_annex_state(self):
        self._not_comparable_case(days=365)
        (self.tmp / "runs" / "pexec-02" / "graphics.json").unlink()
        r = recommend.next_check(self.root)
        self.assertEqual(r["next_check"]["kind"], "not-comparable")
        self.assertEqual(r["next_check"]["per_run"]["result"]["annex"]["code"], "MISSING")
        self.assertEqual(r["outputs_observed"][0]["per_run"]["result"]["annex_points"], "annex not usable (MISSING)")

    def test_wrong_shapes_never_crash_the_not_comparable_answer(self):
        """Run files of the wrong JSON shape or field types: an answer, never an exception."""
        self._not_comparable_case(days=365)
        d = self.tmp / "runs" / "pexec-02"
        rep = json.loads((d / "run.json").read_text())
        for name, mutate in (("graphics-list", lambda: (d / "graphics.json").write_text("[]")),
                             ("series-not-list", lambda: (d / "graphics.json").write_text(json.dumps({"series": {"a": 1}}))),
                             ("dataset-list", lambda: (d / "dataset.json").write_text("[1, 2]")),
                             ("report-list", lambda: (d / "run.json").write_text("[]")),
                             ("fingerprint-int", lambda: (d / "run.json").write_text(json.dumps(dict(rep, executor_fingerprint=7)))),
                             ("plots-list", lambda: (d / "run.json").write_text(json.dumps(dict(rep, normalized={"plots": [1]})))),
                             ("nan", lambda: (d / "run.json").write_text(json.dumps(rep).replace('"configuration": {}', '"configuration": {"x": NaN}')))):
            mutate()
            r = recommend.next_check(self.root)
            self.assertEqual(r["next_check"]["kind"], "not-comparable", name)
            self.assertIn("pexec-02", r["next_check"]["reason"], name)
        (d / "run.json").write_text("[]")
        r = recommend.next_check(self.root)
        self.assertIn("the report of the result pexec-02 is missing or unreadable (run.json)", r["next_check"]["reason"])
        self.assertEqual(r["next_check"]["what_would_compare"], "usable reports for both runs (run.json)")

    def test_no_capability_conclusion_between_runs_that_are_not_comparable(self):
        r = self._not_comparable_case(days=365)
        self.assertEqual(r["qualification"]["gating_note"], "the runs are not comparable: no conclusion between them, blocking or not")
        self.assertNotIn("conclusion is possible", json.dumps(r))

    def test_inspect_compare_says_whether_the_runs_are_comparable(self):
        self._not_comparable_case(days=365)
        ins = live.inspect(self.root, self.tmp / "runs" / "pexec-02", bar=5, compare=self.tmp / "runs" / "pexec-01")
        c = ins["compare"]
        self.assertFalse(c["same_dataset"]); self.assertFalse(c["comparable"]["comparable"])
        self.assertIn("not comparable", c["note"])
        self.assertIn("values", c); self.assertIn("chart_values", c)        # each run's own values stay readable
        same = live.inspect(self.root, self.tmp / "runs" / "pexec-01", bar=5, compare=self.tmp / "runs" / "pexec-01")
        self.assertTrue(same["compare"]["comparable"]["comparable"]); self.assertNotIn("note", same["compare"])

    def test_unusable_annex_still_unverifiable(self):
        src = BASE.replace('"Overbought"', '"Sig"')
        self.compute(src)
        new = src.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
        self.declare(new)
        rec = self.compute(new, vals=[40.0 + i for i in range(30)])
        (Path(rec["run_dir"]) / "graphics.json").unlink()
        self.assertEqual(recommend.next_check(self.root)["next_check"]["kind"], "unverifiable")

    def _shifted(self, ref_from, res_from):                                # E3: series that do not start at the same bar
        src = BASE.replace('"Overbought"', '"Sig"')
        ref = [None] * ref_from + [40.0 + i for i in range(30 - ref_from)]
        res = [None] * res_from + [60.0 + i for i in range(30 - res_from)]
        self.compute(src, vals=ref)
        new = src.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
        self.declare(new)
        self.compute(new, vals=res)
        r = recommend.next_check(self.root)
        return r, {o["output"]: o for o in r["outputs_observed"]}

    def test_first_gap_value_in_the_reference_run_only(self):
        r, obs = self._shifted(9, 19)
        self.assertEqual(r["next_check"]["kind"], "none")                 # the expectation allows RSI to change
        self.assertEqual(obs["RSI"]["observed"],
                         "changed on 11 of the 11 bars defined in both runs, first divergence at bar 9 (a value in the reference run only); "
                         "no value in either run at bars 0-8; a value in the reference run only at bars 9-18; "
                         "first difference between two defined values at bar 19")
        self.assertEqual(obs["RSI"]["bars"], {"no_value": [[0, 8]], "reference_only": [[9, 18]], "result_only": [], "defined": 11,
                                              "changed": 11, "first_difference": 9, "first_difference_kind": "reference-only",
                                              "first_value_difference": 19})
        self.assertEqual(obs["Upper"]["observed"], "identical on the 30 bars defined in both runs (measured in both results)")
        self.assertNotIn("initialisation", json.dumps(r))

    def test_first_gap_follows_the_run_that_has_the_value(self):
        r, obs = self._shifted(19, 9)                                      # reference and result swapped
        self.assertEqual(obs["RSI"]["observed"],
                         "changed on 11 of the 11 bars defined in both runs, first divergence at bar 9 (a value in the result run only); "
                         "no value in either run at bars 0-8; a value in the result run only at bars 9-18; "
                         "first difference between two defined values at bar 19")
        self.assertEqual(obs["RSI"]["bars"]["first_difference_kind"], "result-only")

    def test_identical_series_starting_late_in_both_runs(self):
        src = BASE.replace('"Overbought"', '"Sig"')
        vals = [None] * 5 + [40.0 + i for i in range(25)]
        self.compute(src, vals=vals)
        new = src.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
        self.declare(new)
        self.compute(new, vals=list(vals))
        obs = {o["output"]: o for o in recommend.next_check(self.root)["outputs_observed"]}
        self.assertEqual(obs["RSI"]["observed"], "identical on the 25 bars defined in both runs (measured in both results); "
                                                 "no value in either run at bars 0-4")
        self.assertEqual(obs["RSI"]["note"], "depends on the change but stays identical on these bars (not an anomaly)")


if __name__ == "__main__":
    unittest.main()


TWO = ('//@version=6\nindicator("Two types, same method name", overlay = true)\nlength = input.int(20, "Length")\n'
       'type Fast\n    float v\ntype Slow\n    float v\nmethod level(Fast f) =>\n    f.v + ta.sma(close, length)\n'
       'method level(Slow s) =>\n    s.v + ta.sma(close, 100)\n')
LEN = ('input.int(20, "Length")', 'input.int(30, "Length")')



class MethodTypes(unittest.TestCase):
    """E2: methods of the same name on different user types, resolved by the type of the receiver."""

    def test_slow_receiver_is_independent_of_length(self):              # E0 a1
        o = _by_site(_an(TWO + 'slowOne = Slow.new(0.0)\nplot(slowOne.level(), "Slow level")\n', LEN))["plot@13"]
        self.assertEqual(o["status"], "stays-identical")
        self.assertEqual(o["notes"], ["slowOne.level(): slowOne is of type Slow: slowOne = Slow.new(0.0) (line 12); the definition "
                                      "called is method level(Slow s) (line 10), not level(Fast f) (line 8); it uses s = slowOne "
                                      "and no global name"])

    def test_fast_receiver_depends_on_length(self):                    # E0 a1b
        o = _by_site(_an(TWO + 'fastOne = Fast.new(0.0)\nplot(fastOne.level(), "Fast level")\n', LEN))["plot@13"]
        self.assertEqual(o["status"], "may-change")
        self.assertIn("the definition called is method level(Fast f) (line 8), not level(Slow s) (line 10); it uses f = fastOne, "
                      "length (global)", o["notes"][0])

    def test_both_receivers_in_one_script(self):
        o = _by_site(_an(TWO + 'fastOne = Fast.new(0.0)\nslowOne = Slow.new(0.0)\nplot(fastOne.level(), "F")\n'
                         'plot(slowOne.level(), "S")\n', LEN))
        self.assertEqual((o["plot@14"]["status"], o["plot@15"]["status"]), ("may-change", "stays-identical"))

    def test_type_not_established_stays_uncertain(self):               # E2 witness w1
        o = _by_site(_an(TWO + 'makeOne() =>\n    Fast.new(0.0)\nsomeOne = makeOne()\nplot(someOne.level(), "Some level")\n',
                         LEN))["plot@15"]
        self.assertEqual(o["status"], "uncertain")
        self.assertIn("the type of someOne is not established: its value at line 14 (someOne = makeOne()) is not <Type>.new(...)",
                      o["because"][0])

    def test_typed_declaration_is_not_read_and_stays_uncertain(self):
        o = _by_site(_an(TWO + 'var Fast fastOne = Fast.new(0.0)\nplot(fastOne.level(), "Fast level")\n', LEN))["plot@13"]
        self.assertEqual(o["status"], "uncertain")
        self.assertIn("the type of fastOne is not established", " ".join(o["because"]))

    def test_no_method_for_the_receiver_type(self):
        src = TWO.replace("type Slow", "type Mid\n    float v\ntype Slow") + 'm = Mid.new(0.0)\nplot(m.level(), "Mid level")\n'
        o = _by_site(_an(src, LEN))["plot@15"]
        self.assertEqual(o["status"], "uncertain")
        self.assertIn("m is of type Mid, and no user method level() is declared for Mid", o["because"][0])

    def test_changed_body_reaches_only_the_receivers_of_that_type(self):
        src = TWO + 'fastOne = Fast.new(0.0)\nslowOne = Slow.new(0.0)\nplot(fastOne.level(), "F")\nplot(slowOne.level(), "S")\n'
        o = _by_site(_an(src, ("ta.sma(close, 100)", "ta.sma(close, 150)")))
        self.assertEqual((o["plot@14"]["status"], o["plot@15"]["status"]), ("stays-identical", "may-change"))
        self.assertIn("S <- method level(Slow s) (line 10) (line 11 changed: body of method level(Slow s))", o["plot@15"]["because"][0])

    def test_uncovered_method_body_stays_uncertain(self):
        src = TWO.replace("    s.v + ta.sma(close, 100)\n", "    float t = 0.0\n    for i = 0 to 3\n        t += s.v\n    t\n") + \
              'slowOne = Slow.new(0.0)\nplot(slowOne.level(), "Slow level")\n'
        o = _by_site(_an(src, LEN))["plot@16"]
        self.assertEqual(o["status"], "uncertain")
        self.assertIn("the definition called is method level(Slow s) (line 10)", o["because"][0])
        self.assertIn("whose body is not followed: a for block at line 12 is not followed", o["because"][0])

    def test_field_write_in_a_method_body_is_not_followed(self):
        src = TWO.replace("    s.v + ta.sma(close, 100)\n", "    s.v := ta.sma(close, 100)\n    s.v\n") + \
              'slowOne = Slow.new(0.0)\nplot(slowOne.level(), "Slow level")\n'
        o = _by_site(_an(src, LEN))["plot@14"]
        self.assertEqual(o["status"], "uncertain")
        self.assertIn("a write to a field at line 11 is not followed", o["because"][0])


ARR = ('//@version=6\nindicator("Array filled by a function")\nlength = input.int(10, "Length")\nvar buf = array.new<float>()\n'
       'push(a, x) =>\n    a.push(x)\n    a.size()\n')
OUTS = 'plot(buf.size(), "Size")\nplot(buf.size() > 0 ? buf.last() : na, "Last")\n'
L10 = ('input.int(10, "Length")', 'input.int(20, "Length")')


class ArrayModifiedByAFunction(unittest.TestCase):
    """E2: a user function that modifies an array received as a parameter; its size versus its values."""

    def test_a2_size_counts_the_additions_and_last_reads_the_value(self):       # E0 a2
        o = _by_site(_an(ARR + 'push(buf, ta.sma(close, length))\n' + OUTS, L10))
        size, last = o["plot@9"], o["plot@10"]
        self.assertEqual((size["status"], last["status"]), ("stays-identical", "may-change"))
        self.assertEqual(size["notes"], ["size of buf (read by buf.size()): `var buf = array.new<float>()` (line 4) creates it empty; "
                                         "`a.push(x)` (line 6) adds one element each time `push(buf, ta.sma(close, length))` (line 8) "
                                         "runs, under no condition; the values added (ta.sma(close, length)) do not count"])
        self.assertIn("buf is modified at line 8: push(buf, ta.sma(close, length)) calls push() (line 5), whose parameter a is "
                      "bound to buf; a.push(x) (line 6) appends ta.sma(close, length)", last["notes"])

    def test_condition_of_the_addition_at_the_call(self):                       # E2 counter-example w2a
        src = ARR.replace("length = input.int(10", "threshold = input.float(1.0") + 'if close - open > threshold\n    push(buf, close)\n' + OUTS
        o = _by_site(_an(src, ("input.float(1.0", "input.float(2.0")))
        self.assertEqual((o["plot@10"]["status"], o["plot@11"]["status"]), ("may-change", "may-change"))
        self.assertIn("Size <- size of buf (line 4, 6, 8, 9) <- threshold (line 3 changed", o["plot@10"]["because"][0])
        self.assertIn("only when close - open > threshold (line 8)", o["plot@10"]["notes"][0])

    def test_condition_inside_the_body_stays_uncertain(self):                   # E2 counter-example w2b
        src = ARR.replace("    a.push(x)\n", "    if x > length\n        a.push(x)\n") + 'push(buf, close - open)\n' + OUTS
        o = _by_site(_an(src, L10))
        self.assertEqual((o["plot@10"]["status"], o["plot@11"]["status"]), ("uncertain", "uncertain"))
        self.assertIn("whose body is not followed (a if block at line 6 is not followed): it may add or remove elements",
                      o["plot@10"]["because"][0])

    def test_changed_value_at_the_call_keeps_the_size(self):
        o = _by_site(_an(ARR + 'push(buf, ta.sma(close, 14))\n' + OUTS, ("ta.sma(close, 14)", "ta.sma(close, 21)")))
        self.assertEqual((o["plot@9"]["status"], o["plot@10"]["status"]), ("stays-identical", "may-change"))
        self.assertIn("Last <- buf (line 8 changed: push(buf, ta.sma(close, 14)) -> push(buf, ta.sma(close, 21)))", o["plot@10"]["because"][0])

    def test_added_call_changes_the_size(self):
        src = ARR + 'push(buf, close)\n' + OUTS
        o = _by_site(impact.analyse(src, src.replace('push(buf, close)\n', 'push(buf, close)\npush(buf, open)\n')))
        self.assertEqual(o["plot@10"]["status"], "may-change")
        self.assertIn("what sets the number of elements", o["plot@10"]["because"][0])

    def test_set_keeps_the_size(self):
        src = ('//@version=6\nindicator("S")\nlength = input.int(10, "Length")\nvar buf = array.new<float>(3, 0.0)\n'
               'buf.set(0, ta.sma(close, length))\n' + OUTS)
        o = _by_site(_an(src, L10))
        self.assertEqual((o["plot@6"]["status"], o["plot@7"]["status"]), ("stays-identical", "may-change"))
        self.assertIn("`buf.set(0, ta.sma(close, length))` (line 5) does not change its size", o["plot@6"]["notes"][0])

    def test_direct_push_under_a_condition(self):
        src = ('//@version=6\nindicator("D")\nlength = input.int(10, "Length")\nvar buf = array.new<float>()\n'
               'if close > ta.sma(close, length)\n    buf.push(close)\n' + OUTS)
        o = _by_site(_an(src, L10))
        self.assertEqual((o["plot@7"]["status"], o["plot@8"]["status"]), ("may-change", "may-change"))

    def test_function_modifying_a_global(self):
        src = ('//@version=6\nindicator("G")\nlength = input.int(10, "Length")\nvar buf = array.new<float>()\n'
               'record() =>\n    buf.push(ta.sma(close, length))\n    0\nrecord()\n' + OUTS)
        o = _by_site(_an(src, L10))
        self.assertEqual((o["plot@9"]["status"], o["plot@10"]["status"]), ("stays-identical", "may-change"))
        self.assertIn("calls record() (line 5), which modifies the global buf", " ".join(o["plot@10"]["notes"]))

    def test_fresh_array_argument_modifies_nothing_outside(self):
        o = _by_site(_an(ARR + 'n = push(array.new<float>(), ta.sma(close, length))\n' + OUTS, L10))
        self.assertEqual((o["plot@9"]["status"], o["plot@10"]["status"]), ("stays-identical", "stays-identical"))

    def test_array_handed_to_a_function_not_followed_inside_an_expression(self):
        src = ARR.replace("    a.push(x)\n", "    for i = 0 to 1\n        a.push(x)\n") + 'n = push(buf, ta.sma(close, length))\n' + OUTS
        o = _by_site(_an(src, L10))
        self.assertEqual((o["plot@10"]["status"], o["plot@11"]["status"]), ("uncertain", "uncertain"))
        self.assertIn("buf is passed to push() (line 9), whose body is not followed (a for block at line 6 is not followed)",
                      " ".join(o["plot@11"]["because"]))

    def test_modification_of_a_local_is_not_followed(self):
        src = ARR.replace("    a.push(x)\n", "    b = a\n    b.push(x)\n") + 'push(buf, close)\n' + OUTS
        o = _by_site(_an(src, L10))
        self.assertEqual(o["plot@10"]["status"], "uncertain")
        self.assertIn("a modification of the local b at line 7 is not followed", o["plot@10"]["because"][0])

