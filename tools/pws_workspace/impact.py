# SPDX-License-Identifier: Apache-2.0
"""EXPERIMENTAL impact of a source change on the outputs of a Pine script (isolated study copy).

Static and deliberately bounded: it follows what the source lets one follow without executing it —
statements written on one or several lines (an open bracket or a trailing operator continues a
statement), assignments (`x = …`, `x := …`, `var x = …`, compound `+=`, `-=`, `*=`, `/=`, `%=`, tuples),
assignments inside `if` / `else` / `for` / `while` blocks together with the condition or the loop
bounds that control them, in-place mutations (`arr.push(…)`, `array.push(arr, …)`), output calls (plot,
plotshape, plotchar, plotarrow, hline, bgcolor, barcolor, fill, alertcondition, plotcandle, plotbar).
For each output of the new revision it says, with the chain of definitions that justifies it:

- `may-change`      its value depends (through named definitions) on a definition that changed;
- `stays-identical` it depends on nothing that changed (e.g. a constant level 70);
- `uncertain`       the relation cannot be established, with the precise reason: a user function or
                    a user method whose body is not followed, a value passed to a function that may
                    modify it, a construct not followed, an unknown name, a revision that does not parse.

It never states `stays-identical` for an output that reaches something it does not follow. Every
output call found is reported, with its lines; an output without a unique literal title is reported by
its call site (`plot@7`). A dependency is a name used in an expression — never a shared series name or
a coincidence of values. `may-change` is not `will change`: an output can depend on a changed
definition and stay identical on the tested bars. Nothing here executes the script.
"""
import re

OUTPUT_FUNCS = {"plot": "values", "plotshape": "signals", "plotchar": "signals", "plotarrow": "signals",
                "hline": "values", "bgcolor": "styles", "barcolor": "styles", "fill": "styles",
                "alertcondition": "signals", "plotcandle": "values", "plotbar": "values"}
DECLARATIONS = ("indicator", "strategy", "library")
BUILTIN_SERIES = {"open", "high", "low", "close", "volume", "hl2", "hlc3", "ohlc4", "hlcc4", "bar_index", "time",
                  "time_close", "last_bar_index", "timenow", "last_bar_time"}
KEYWORDS = {"and", "or", "not", "true", "false", "na", "if", "else", "for", "to", "by", "while", "switch", "in",
            "var", "varip", "const", "simple", "series", "int", "float", "bool", "string", "color"}
BUILTIN_FUNCS = {"na", "nz", "fixnan", "int", "float", "bool", "string", "color", "max_bars_back", "timestamp",
                 "year", "month", "weekofyear", "dayofmonth", "dayofweek", "hour", "minute", "second", "time", "time_close",
                 "input", "indicator", "strategy", "library", "alert", "plot", "plotshape", "plotchar", "plotarrow", "hline",
                 "bgcolor", "barcolor", "fill", "alertcondition", "plotcandle", "plotbar"}
HANDLE_FUNCS = ("plot", "hline", "plotcandle", "plotbar")        # calls whose result can be bound to a variable (a fill() endpoint)
HEX_COLOR = re.compile(r"#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?\b")
NAMESPACES = {"ta", "math", "color", "str", "array", "map", "matrix", "request", "input", "syminfo", "timeframe",
              "barstate", "strategy", "chart", "ticker", "line", "label", "box", "table", "polyline", "linefill",
              "runtime", "log", "location", "shape", "size", "plot", "display", "position", "xloc", "yloc", "extend",
              "text", "font", "order", "currency", "session", "dayofweek", "adjustment", "earnings", "dividends",
              "splits", "format", "scale", "alert", "hline", "math", "barmerge", "backadjustment", "settlement_as_close"}
COLLECTION_NS = ("array", "map", "matrix")
# chart placement arguments: where an output is drawn, not what it computes (positional index per call)
PLACEMENT_ARGS = {"plot": {"offset": 7}, "plotshape": {"offset": 5}, "plotchar": {"offset": 5}, "plotarrow": {"offset": 4}}
OHLC_FUNCS = ("plotcandle", "plotbar")                           # four value arguments: open, high, low, close
# states the analysis does not follow: they result from every order call, or from every object created
UNTRACKED_READS = (
    (re.compile(r"\bstrategy\.(?!(?:entry|exit|close|close_all|order|cancel|cancel_all|long|short|risk|commission|oca|"
                r"cash|fixed|percent_of_equity|direction|account_currency)\b)([a-z_]\w*)"),
     "reads strategy.%s, a strategy state the analysis does not follow: it results from every order call of the script"),
    (re.compile(r"\b(label|line|box|table|polyline|linefill)\.all\b"),
     "reads %s.all, the collection of every object of that kind, which the analysis does not follow: it results from "
     "every object created or deleted by the script"))
# declaration arguments, by what a change does: recompute every series on other data or settings, move the
# outputs on the chart, change only titles or display formats, or limit the drawing objects kept
DECL_VALUES = {"timeframe", "timeframe_gaps", "calc_bars_count", "max_bars_back", "dynamic_requests"}
DECL_PLACEMENT = {"overlay", "scale", "behind_chart"}
DECL_DISPLAY = {"title", "shorttitle", "format", "precision", "explicit_plot_zorder"}
DECL_OBJECTS = {"max_lines_count", "max_labels_count", "max_boxes_count", "max_polylines_count"}
DECL_POSITIONAL = ("title", "shorttitle", "overlay")              # the leading positional parameters of indicator / strategy
SIZE_STEP = {"push", "unshift", "insert", "pop", "shift", "remove", "clear"}   # one element more or less, whatever the value
SIZE_KEPT = {"set", "fill", "sort", "reverse"}                                 # the values change, never the size
COLLECTION_MUTATORS = SIZE_STEP | SIZE_KEPT | {"concat", "put", "put_all", "add_row", "add_col", "remove_row", "remove_col"}
COLLECTION_READERS = {"size", "get", "first", "last", "sum", "avg", "min", "max", "includes", "indexof", "lastindexof", "copy",
                      "slice", "join", "median", "mode", "stdev", "variance", "range", "contains", "keys", "values", "rows",
                      "columns"}
ASSIGN = re.compile(r"^(?:(var|varip)\s+)?(?:(?:const|simple|series)\s+)?(?:(?:int|float|bool|string|color)\s+)?"
                    r"(?:(?:array|map|matrix)<[^>]*>\s+)?([A-Za-z_]\w*)\s*(:=|\+=|-=|\*=|/=|%=|=)(?!=)\s*(.+)$", re.S)
TUPLE = re.compile(r"^\[([^\]]*)\]\s*(:=|=)(?!=)\s*(.+)$", re.S)
HEADER = re.compile(r"^(if|else\s+if|else|for|while)\b\s*(.*)$", re.S)
FUNC_HEADER = re.compile(r"^(?:export\s+)?(method\s+)?([A-Za-z_]\w*)\s*\(([^)]*)\)\s*=>\s*(.*)$", re.S)
OPAQUE_HEADER = re.compile(r"^(?:export\s+)?(type|enum|switch)\b")
CONTINUES = re.compile(r"(?:\b(?:and|or|not)|[-+*/%?:,(\[<>]|(?<![=!<>:])=)\s*$")

def _code(line):
    """The line without its `//` comment (strings kept; `//@` directive lines dropped)."""
    if line.lstrip().startswith("//@"):
        return ""
    out, q, i = [], None, 0
    while i < len(line):
        c = line[i]
        if q:
            out.append(c)
            if c == "\\" and i + 1 < len(line):
                out.append(line[i + 1]); i += 2; continue
            if c == q:
                q = None
        elif c in ("'", '"'):
            q = c; out.append(c)
        elif c == "/" and line[i + 1:i + 2] == "/":
            break
        else:
            out.append(c)
        i += 1
    return "".join(out).rstrip()


def _split_args(s):
    args, depth, q, cur = [], 0, None, []
    for c in s:
        if q:
            cur.append(c)
            if c == q:
                q = None
            continue
        if c in ("'", '"'):
            q = c
        elif c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == "," and depth == 0:
            args.append("".join(cur).strip()); cur = []; continue
        cur.append(c)
    if "".join(cur).strip():
        args.append("".join(cur).strip())
    return args


def _norm(expr):
    return re.sub(r"\s+", "", expr or "")



def _depth(line):
    d, q = 0, None
    for c in line:
        if q:
            if c == q: q = None
            continue
        if c in ("'", '"'): q = c
        elif c in "([": d += 1
        elif c in ")]": d -= 1
    return d


def statements(text):
    """Logical statements: (first line, last line, indentation, code joined on one line). A statement
    continues while a bracket is open, or when it ends with an operator and the next line is indented.
    Returns (statements, problem) — problem names an unclosed / unbalanced bracket."""
    out, cur, problem = [], None, None
    for n, raw in enumerate(text.splitlines(), 1):
        line = _code(raw)
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" \t"))
        if cur and (cur["depth"] > 0 or (CONTINUES.search(cur["code"]) and not cur["code"].rstrip().endswith("=>") and indent > cur["indent"])):
            cur["code"] += " " + line.strip(); cur["last"] = n; cur["depth"] += _depth(line)
            continue
        if cur:
            out.append(cur)
        cur = {"line": n, "last": n, "indent": indent, "code": line.strip(), "depth": _depth(line)}
        if cur["depth"] < 0 and problem is None:
            problem = "unbalanced closing bracket at line %d" % n
    if cur:
        out.append(cur)
        if cur["depth"] > 0 and problem is None:
            problem = "bracket opened at line %d is never closed" % cur["line"]
    for s_ in out:
        if s_["depth"] < 0 and problem is None:
            problem = "unbalanced closing bracket in the statement at line %d" % s_["line"]
    return out, problem


def _output_sites(text):
    """Every output call that starts a line, even in a revision that does not parse."""
    sites = []
    for n, raw in enumerate(text.splitlines(), 1):
        m = re.match(r"^([A-Za-z_]\w*)\s*\(", _code(raw))
        if m and m.group(1) in OUTPUT_FUNCS:
            sites.append({"line": n, "func": m.group(1)})
    return sites


def _param(text):
    """A function parameter: (name, default expression or None); type keywords dropped."""
    head, _, default = text.partition("=")
    toks = re.findall(r"[A-Za-z_]\w*", head)
    return (toks[-1] if toks else head.strip()), (default.strip() or None)


def _receiver_type(params_raw):
    """Declared type of a method's first parameter (`Fast f` -> Fast; `series float x` -> float), or None."""
    first = (_split_args(params_raw) or [""])[0]
    toks = re.findall(r"[A-Za-z_]\w*(?:<[^>]*>)?", first.partition("=")[0])
    return toks[-2] if len(toks) >= 2 else None


def _split_arrow(code):
    """`pattern => value` of a switch case, split at its first top-level `=>`."""
    depth, q = 0, None
    for i, c in enumerate(code):
        if q:
            if c == q: q = None
            continue
        if c in ("'", '"'): q = c
        elif c in "([": depth += 1
        elif c in ")]": depth -= 1
        elif depth == 0 and code.startswith("=>", i):
            return code[:i].strip(), code[i + 2:].strip()
    return None


def _call_args(expr, name):
    """Argument lists of every call `name(...)` in an expression (not `x.name(...)`)."""
    out = []
    for m in re.finditer(r"(?<![\w.])%s\s*\(" % re.escape(name), expr or ""):
        depth, i = 1, m.end()
        while i < len(expr) and depth:
            if expr[i] in "([": depth += 1
            elif expr[i] in ")]": depth -= 1
            i += 1
        out.append(_split_args(expr[m.end():i - 1]))
    return out


def _method_args(expr, recv, meth):
    """Argument lists of every call `recv.meth(...)` in an expression."""
    out = []
    for m in re.finditer(r"(?<![\w.])%s\s*\.\s*%s\s*\(" % (re.escape(recv), re.escape(meth)), expr or ""):
        depth, i = 1, m.end()
        while i < len(expr) and depth:
            if expr[i] in "([": depth += 1
            elif expr[i] in ")]": depth -= 1
            i += 1
        out.append(_split_args(expr[m.end():i - 1]))
    return out


def _mutation(code, user_methods=()):
    """`x.push(v)` or `array.push(x, v)` used as a statement: (target, method, other arguments), or None."""
    m = re.match(r"^([A-Za-z_]\w*)\s*\.\s*([A-Za-z_]\w*)\s*\((.*)\)\s*$", code, re.S)
    if not m:
        return None
    if m.group(1) in COLLECTION_NS:
        args = _split_args(m.group(3))
        if args and re.fullmatch(r"[A-Za-z_]\w*", args[0]) and m.group(2) in COLLECTION_MUTATORS:
            return args[0], m.group(2), args[1:]
        return None
    if m.group(1) in NAMESPACES or m.group(2) in user_methods or m.group(2) not in COLLECTION_MUTATORS:
        return None
    return m.group(1), m.group(2), _split_args(m.group(3))


def function_model(rec, ctx):
    """What the value returned by a user function depends on, from its body: the parameters and the
    global names it reads (locals resolved inside), and for a `switch` every branch, the default one
    included. Covered: an inline body, or local assignments and a final expression or `switch` whose
    cases are one-line. Anything else is not followed and gives the reason (ok False)."""
    params = [_param(x) for x in _split_args(rec["params_raw"])]
    pnames = [x[0] for x in params]
    body = rec["body"]
    def fail(why):
        return {"ok": False, "why": why, "line": rec["line"], "params": params}
    locals_, branches, selector, ret, mutations = {}, None, None, None, []
    user_methods = ctx.get("methods") or set()
    if rec["inline"]:
        if rec["inline"].startswith("switch"):
            return fail("its inline switch is not followed")
        ret = rec["inline"]
    elif not body:
        return fail("its body is empty or not read")
    else:
        base = body[0]["indent"]; i = 0
        while i < len(body):
            st = body[i]; code = st["code"]
            if st["indent"] != base:
                return fail("a nested block at line %d is not followed" % st["line"])
            sw = re.match(r"^(?:([A-Za-z_]\w*)\s*=\s*)?switch\b\s*(.*)$", code)
            if sw:
                cases, j = [], i + 1
                while j < len(body) and body[j]["indent"] > base:
                    c = _split_arrow(body[j]["code"])
                    if not c or not c[1]:
                        return fail("the case at line %d is not a one-line `=>` case" % body[j]["line"])
                    cases.append({"case": c[0] or "default", "line": body[j]["line"], "expr": c[1]}); j += 1
                selector = {"expr": sw.group(2).strip(), "line": st["line"]}
                branches = cases
                value = " ".join([selector["expr"]] + [c["expr"] for c in cases] +
                                 ([] if selector["expr"] else [c["case"] for c in cases if c["case"] != "default"]))
                if sw.group(1):
                    locals_[sw.group(1)] = value
                    ret = sw.group(1) if j == len(body) else ret
                else:
                    ret = value
                i = j; continue
            if HEADER.match(code):
                return fail("a %s block at line %d is not followed" % (HEADER.match(code).group(1), st["line"]))
            if re.match(r"^(var|varip)\b", code):
                return fail("a var / varip state at line %d is not followed" % st["line"])
            if re.match(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+\s*(?::=|\+=|-=|\*=|/=|%=)", code):
                return fail("a write to a field at line %d is not followed" % st["line"])
            a = ASSIGN.match(code)
            if a and a.group(3) in ("=", ":="):
                locals_[a.group(2)] = a.group(4); ret = a.group(2) if i == len(body) - 1 else ret
            elif a:
                return fail("a compound write (%s) at line %d is not followed" % (a.group(3), st["line"]))
            elif TUPLE.match(code):
                return fail("a tuple at line %d is not followed" % st["line"])
            elif _mutation(code, user_methods):
                tgt, meth, margs = _mutation(code, user_methods)
                if tgt in locals_:
                    return fail("a modification of the local %s at line %d is not followed" % (tgt, st["line"]))
                mutations.append({"target": tgt, "param": tgt in pnames, "method": meth, "args": margs, "line": st["line"],
                                  "text": code})
                ret = code if i == len(body) - 1 else ret
            elif i == len(body) - 1:
                ret = code
            else:
                return fail("the statement at line %d is not followed" % st["line"])
            i += 1
    if ret is None:
        return fail("its returned value could not be identified")
    used_p, used_g, seen = set(), set(), set()
    def resolve(expr):
        for kind, nm in names(expr, ctx):
            if kind == "call":
                raise ValueError("%s() is called inside it (line %d) and not followed" % (nm, rec["line"]))
            if kind == "method":
                meth = nm.rsplit(".", 1)[-1]
                if meth in user_methods or meth not in COLLECTION_READERS | COLLECTION_MUTATORS:
                    raise ValueError("%s() is a method call inside it, not followed" % nm)
                continue                                 # a built-in collection method: its receiver is read
            if kind == "import":
                used_g.add(nm); continue
            if nm in seen:
                continue
            seen.add(nm)
            if nm in locals_:
                resolve(locals_[nm])
            elif nm in pnames:
                used_p.add(nm)
            else:
                used_g.add(nm)
    try:
        resolve(ret)
        for mu in mutations:                             # what the modification depends on, apart from its target
            used_p0, used_g0 = set(used_p), set(used_g)
            used_p.clear(); used_g.clear(); seen.clear()
            resolve(", ".join(mu["args"]))
            mu["used_params"], mu["used_globals"] = sorted(used_p), sorted(used_g)
            used_p.clear(); used_g.clear(); seen.clear(); used_p |= used_p0; used_g |= used_g0
        for b in branches or []:
            bp, bg = set(), set()
            for kind, nm in names(b["expr"], ctx):
                if kind == "name":
                    (bp if nm in pnames else bg).add(nm)
            b["params"], b["globals"] = sorted(bp), sorted(bg)
        if selector:
            selector["params"] = sorted(nm for k, nm in names(selector["expr"], ctx) if k == "name" and nm in pnames)
            selector["globals"] = sorted(nm for k, nm in names(selector["expr"], ctx) if k == "name" and nm not in pnames)
    except ValueError as exc:
        return fail(str(exc))
    return {"ok": True, "line": rec["line"], "params": params, "used_params": sorted(used_p), "used_globals": sorted(used_g),
            "branches": branches, "selector": selector, "mutations": mutations}


def _bind(model, args):
    """Parameter -> argument expression of one call (positional, then named, then default)."""
    bound, pos = {}, [a for a in args if not re.match(r"^[A-Za-z_]\w*\s*=(?!=)", a)]
    named = {a.split("=", 1)[0].strip(): a.split("=", 1)[1].strip() for a in args if re.match(r"^[A-Za-z_]\w*\s*=(?!=)", a)}
    for i, (nm, default) in enumerate(model["params"]):
        bound[nm] = named.get(nm, pos[i] if i < len(pos) else (default or "na"))
    return bound


def _output(func, argstr, n, last):
    """One output call: value, title, style arguments and lines."""
    args = _split_args(argstr); pos = [a for a in args if not re.match(r"^[A-Za-z_]\w*\s*=(?!=)", a)]
    kw = {a.split("=", 1)[0].strip(): a.split("=", 1)[1].strip() for a in args if re.match(r"^[A-Za-z_]\w*\s*=(?!=)", a)}
    value = pos[0] if pos else kw.get("series", kw.get("price", kw.get("condition", "")))
    placement = {}
    for arg, idx in PLACEMENT_ARGS.get(func, {}).items():
        if arg in kw:
            placement[arg] = kw.pop(arg)
        elif len(pos) > idx:
            placement[arg] = pos[idx]; pos = pos[:idx] + ["<placement>"] + pos[idx + 1:]
    if func in OHLC_FUNCS:                              # every price argument is a value, the title comes after them
        prices = [kw.get(k) or (pos[i] if len(pos) > i else None) for i, k in enumerate(("open", "high", "low", "close"))]
        value = ", ".join(x for x in prices if x)
        kw = {k: v for k, v in kw.items() if k not in ("open", "high", "low", "close")}
        pos = [value] + pos[4:]
    fill_ends = None
    if func == "fill":
        fill_ends = [kw.get("hline1") or kw.get("plot1") or (pos[0] if pos else None), kw.get("hline2") or kw.get("plot2") or (pos[1] if len(pos) > 1 else None)]
        value = ",".join(x for x in fill_ends if x)
        pos = [value] + pos[2:] if len(pos) >= 2 else [value]
    title_arg = kw.get("title") or (pos[1] if len(pos) > 1 else None)
    title = title_arg[1:-1] if title_arg and title_arg[:1] in ("'", '"') and title_arg[-1:] == title_arg[:1] else None
    style = {k: v for k, v in kw.items() if k not in ("title", "series", "price", "condition", "plot1", "plot2", "hline1", "hline2")}
    style.update({"#%d" % i: a for i, a in enumerate(pos[2:], 2) if a != "<placement>"})
    return {"line": n, "lines": list(range(n, last + 1)), "func": func, "facet": OUTPUT_FUNCS[func], "value": value,
            "title": title, "key": title, "style": style, "fill_ends": fill_ends, "placement": placement}


def _declaration_args(rev):
    """Function and arguments of the declaration statement (indicator / strategy / library)."""
    d = (rev["defs"].get("<declaration>") or [{}])[0]
    args = _split_args(d.get("raw") or d.get("expr") or "")
    out, i = {}, 0
    for a in args:
        if re.match(r"^[A-Za-z_]\w*\s*=(?!=)", a):
            k, v = a.split("=", 1); out[k.strip()] = _norm(v.strip())
        else:
            out[DECL_POSITIONAL[i] if i < len(DECL_POSITIONAL) else "#%d" % i] = _norm(a); i += 1
    return d.get("func"), out


def _declaration_effect(old, new):
    """What a change of the declaration does to the outputs: {values, placement, objects, not_followed}."""
    fo, ao = _declaration_args(old); fn, an = _declaration_args(new)
    diff = sorted(k for k in set(ao) | set(an) if ao.get(k) != an.get(k))
    eff = {"values": [], "placement": [], "objects": [], "not_followed": [], "display": []}
    if fo != fn:
        eff["not_followed"].append("declaration %s() -> %s()" % (fo, fn))
    for k in diff:
        kind = ("values" if k in DECL_VALUES else "placement" if k in DECL_PLACEMENT else "display" if k in DECL_DISPLAY
                else "objects" if k in DECL_OBJECTS else "not_followed")
        eff[kind].append("%s: %s -> %s" % (k, ao.get(k, "(absent)"), an.get(k, "(absent)")))
    return eff


def _untracked_reads(exprs):
    """Reasons for every state read by these expressions that the analysis does not follow."""
    out = set()
    for e in exprs:
        e = re.sub(r"\"(?:\\.|[^\"])*\"|'(?:\\.|[^'])*'", " ", e or "")
        for rx, why in UNTRACKED_READS:
            for m in rx.finditer(e):
                out.add(why % m.group(1))
    return out


def _moved_statements(old, new):
    """Statements present in both revisions whose place in the order of execution changed: the
    values they read or write at that point may differ (a read moved before a write)."""
    import difflib
    key = lambda s: (_norm(s["code"]), s["control"])
    a, b = [key(s) for s in old["sites"]], [key(s) for s in new["sites"]]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    kept = set()
    for blk in sm.get_matching_blocks():
        kept.update(range(blk.b, blk.b + blk.size))
    olds = set(a)
    return [s for i, s in enumerate(new["sites"]) if i not in kept and key(s) in olds]


def parse(text):
    """Definitions, outputs, functions, methods, types, imports and statements not followed, of one revision."""
    stmts, problem = statements(text)
    defs, outputs, unfollowed = {}, [], []
    funcs, methods, types, imports, passed = {}, {}, set(), {}, {}
    stack, last_if, sites = [], {}, []                  # (indent, kind, control expression, header line); if conditions
    def add(name, rec):
        defs.setdefault(name, []).append(rec)
    for st in stmts:
        code, n, ind = st["code"], st["line"], st["indent"]
        while stack and ind <= stack[-1][0]:
            stack.pop()
        opaque = next((k for k in stack if k[1] in ("function", "opaque")), None)
        if opaque:                                      # function / method / type / switch body
            if opaque[1] == "function":
                opaque[2]["body"].append({"line": n, "last": st["last"], "indent": ind, "code": code})
            fn = opaque[2] if opaque[1] == "function" else None
            unfollowed.append({"line": n, "text": code, "why": "inside a %s body" % opaque[1], "in": opaque[1],
                               "func": fn["name"] if fn and not fn["method"] else None,
                               "method": (fn["name"], fn["rtype"]) if fn and fn["method"] else None}); continue
        controls = [k for k in stack if k[1] == "control"]
        ctl = " ".join("(%s)" % k[2] for k in controls if k[2])
        ctl_lines = [k[3] for k in controls]
        sites.append({"line": n, "code": code, "control": ctl, "control_lines": ctl_lines})
        h = HEADER.match(code)
        if h:
            kw, rest_ = h.group(1), h.group(2)
            if kw == "for":
                fm = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.+?)\s+to\s+(.+?)(?:\s+by\s+(.+))?$", rest_) or \
                     re.match(r"^\[?([A-Za-z_]\w*)(?:\s*,\s*[A-Za-z_]\w*)?\]?\s+in\s+(.+)$", rest_)
                expr = " ".join(x for x in (fm.groups()[1:] if fm else (rest_,)) if x)
                if fm:
                    add(fm.group(1), {"line": n, "expr": expr, "op": "=", "state": None, "text": code, "control": ctl, "control_lines": ctl_lines})
            else:
                expr = rest_
            if kw.startswith("else"):                     # an `else` branch is controlled by the condition of its `if`
                expr = " ".join(x for x in (last_if.get(ind), rest_) if x)
            elif kw == "if":
                last_if[ind] = rest_
            stack.append((ind, "control", expr, n)); continue
        f = FUNC_HEADER.match(code)
        if f:
            target = methods if f.group(1) else funcs
            rec = {"line": n, "name": f.group(2), "params": [_param(x)[0] for x in _split_args(f.group(3))],
                   "params_raw": f.group(3), "inline": f.group(4).strip(), "body": [],
                   "method": bool(f.group(1)), "rtype": _receiver_type(f.group(3)) if f.group(1) else None}
            target.setdefault(f.group(2), []).append(rec)
            if not f.group(4).strip():
                stack.append((ind, "function", rec, n))
            unfollowed.append({"line": n, "text": code, "why": "%s declaration" % ("method" if f.group(1) else "function"), "in": "function",
                               "func": None if f.group(1) else f.group(2)})
            continue
        o = OPAQUE_HEADER.match(code)
        if o or re.match(r"^[A-Za-z_]\w*\s*=\s*switch\b", code):
            if o and o.group(1) == "type":
                types.add(code.split()[1] if not code.startswith("export") else code.split()[2])
            stack.append((ind, "opaque", None, n))
            unfollowed.append({"line": n, "text": code, "why": "%s block not followed" % (o.group(1) if o else "switch"), "in": "opaque"}); continue
        im = re.match(r"^import\s+(\S+)(?:\s+as\s+([A-Za-z_]\w*))?", code)
        if im:
            imports[im.group(2) or im.group(1).split("/")[1]] = {"line": n, "path": im.group(1), "text": code}; continue
        m = re.match(r"^([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\s*\((.*)\)\s*$", code, re.S)
        if m and m.group(1) in DECLARATIONS:
            defs["<declaration>"] = [{"line": n, "expr": m.group(2), "op": "=", "func": m.group(1)}]; continue
        if m and m.group(1) in OUTPUT_FUNCS:
            outputs.append(_output(m.group(1), m.group(2), n, st["last"])); continue
        h = re.match(r"^(?:(?:var|varip)\s+)?(?:(?:plot|hline)\s+)?([A-Za-z_]\w*)\s*=(?!=)\s*(%s)\s*\((.*)\)\s*$" % "|".join(HANDLE_FUNCS), code, re.S)
        if h:                                           # p1 = plot(...): an output whose handle can be filled
            o = _output(h.group(2), h.group(3), n, st["last"]); o["handle"] = h.group(1)
            outputs.append(o)
            add(h.group(1), {"line": n, "expr": o["value"], "op": "=", "state": None, "text": code, "control": ctl,
                             "control_lines": ctl_lines, "handle_of": o["title"] or "%s@%d" % (o["func"], n)})
            continue
        if m:                                           # a call used as a statement: may modify what it receives
            callee, args = m.group(1), _split_args(m.group(2))
            root = callee.split(".")[0]
            if "." in callee and root not in NAMESPACES and root not in types and root not in imports:
                add(root, {"line": n, "expr": ", ".join(args), "op": "mutate", "state": None, "text": code, "control": ctl,
                           "control_lines": ctl_lines, "method": callee.split(".", 1)[1]})        # arr.push(x)
                continue
            if root in COLLECTION_NS and args and re.fullmatch(r"[A-Za-z_]\w*", args[0]):
                add(args[0], {"line": n, "expr": ", ".join(args[1:]), "op": "mutate", "state": None, "text": code, "control": ctl,
                              "control_lines": ctl_lines, "method": callee})                   # array.push(arr, x)
                continue
            for a in args:                                  # a value handed to a user function may be modified by it
                if re.fullmatch(r"[A-Za-z_]\w*", a):
                    passed.setdefault(a, []).append({"line": n, "to": callee})
            unfollowed.append({"line": n, "text": code, "why": "call of %s() used as a statement" % callee, "call": callee}); continue
        t = TUPLE.match(code)
        if t:
            for nm in [x.strip() for x in t.group(1).split(",") if x.strip()]:
                add(nm, {"line": n, "expr": t.group(3), "op": t.group(2), "state": None, "text": code, "control": ctl, "control_lines": ctl_lines,
                         "tuple": True})
            continue
        a = ASSIGN.match(code)
        if a:
            op, expr = a.group(3), a.group(4)
            if op not in ("=", ":="):                       # compound: the new value also depends on the old one
                expr = "%s %s (%s)" % (a.group(2), op[0], expr)
            add(a.group(2), {"line": n, "expr": expr, "op": op, "state": a.group(1), "text": code, "control": ctl, "control_lines": ctl_lines})
            continue
        unfollowed.append({"line": n, "text": code, "why": "statement not followed"})
    for name, recs in defs.items():                     # the control condition of a write is part of what it depends on
        for r in recs:
            r["raw"] = r["expr"]
            if r.get("control"):
                r["expr"] = "%s %s" % (r["expr"], r["control"])
    return {"defs": defs, "outputs": outputs, "unfollowed": unfollowed, "funcs": funcs, "methods": methods, "types": types,
            "imports": imports, "passed": passed, "problem": problem, "statements": stmts, "sites": sites}


def names(expr, ctx=None):
    """User-level names an expression uses: identifiers outside strings, minus named-argument labels,
    keywords, built-in series and namespaced built-ins (ta.rsi, color.red …). A dotted name on a user
    receiver (`b.upper()`, `buf.last()`) uses the receiver; a call through it is a method call."""
    ctx = ctx or {}
    types, imports = ctx.get("types", set()), ctx.get("imports", {})
    e = re.sub(r"\"(?:\\.|[^\"])*\"|'(?:\\.|[^'])*'", " ", expr or "")
    e = HEX_COLOR.sub(" ", e)                                          # colour literals (#F23645) are not names
    e = re.sub(r"\b[A-Za-z_]\w*\s*=(?!=)", " ", e)                     # named arguments
    e = re.sub(r"<[A-Za-z_][\w,\s<>.]*>(?=\s*\()", " ", e)            # generic type arguments: array.new<float>()
    out = []
    for m in re.finditer(r"(?<![\w.])[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", e):
        tok = m.group(0)
        if re.fullmatch(r"\d\w*", tok):
            continue
        rest = e[m.end():].lstrip()
        call = rest.startswith("(")
        if "." in tok:
            root, member = tok.split(".", 1)
            if root in NAMESPACES or root in types or root in BUILTIN_SERIES:
                continue
            if root in imports:
                out.append(("import", root)); continue
            out.append(("name", root))
            if call:
                out.append(("method", tok))
            continue
        if tok in KEYWORDS or tok in BUILTIN_SERIES:
            continue
        if call:
            if tok not in BUILTIN_FUNCS:
                out.append(("call", tok))
            continue
        out.append(("name", tok))
    return out


def _assigned_in(lines):
    """Names written by statements not followed (compound operators included)."""
    out = set()
    for u in lines:
        for m in re.finditer(r"([A-Za-z_]\w*)\s*(?::=|\+=|-=|\*=|/=|%=|=)(?!=)", u["text"]):
            out.add(m.group(1))
    return out


def _site(o):
    return "%s@%d" % (o["func"], o["line"])


def _top_and(expr):
    """Operands of a top-level `and` (a signal condition `showSignals and crossUp`)."""
    parts, depth, cur, toks = [], 0, [], re.split(r"(\s+and\s+|[()\[\]])", expr or "")
    for t in toks:
        if t in ("(", "["): depth += 1
        elif t in (")", "]"): depth -= 1
        if depth == 0 and re.fullmatch(r"\s+and\s+", t or ""):
            parts.append("".join(cur).strip()); cur = []; continue
        cur.append(t or "")
    parts.append("".join(cur).strip())
    return [x for x in parts if x] if len(parts) > 1 else []


def _follow_calls(rev, models):
    """Calls of user functions whose body is followed: each modification the body makes to a parameter
    becomes a write, at the call, of the variable bound to that parameter (a modification of a global
    becomes a write of that global). Such calls are no longer reported as "passed to a function that
    may modify it"."""
    for site in rev["sites"]:
        for nm, m in models.items():
            if not m.get("ok") or not m["mutations"]:
                continue
            calls = _call_args(site["code"], nm)
            plain = re.fullmatch(r"(?:(?:var|varip)\s+)?(?:[A-Za-z_]\w*\s*(?::=|=)\s*)?%s\s*\(.*\)\s*" % re.escape(nm), site["code"], re.S)
            for args in calls:
                bound = _bind(m, args)
                for mu in m["mutations"]:
                    tgt = _norm(bound[mu["target"]]) if mu["param"] else mu["target"]
                    method = mu["method"]
                    if not re.fullmatch(r"[A-Za-z_]\w*", tgt or ""):
                        root = re.match(r"^([A-Za-z_]\w*)\s*[.\[]", tgt or "")
                        if not root or root.group(1) in NAMESPACES:
                            continue                     # a fresh collection (array.new…) or no variable: nothing outside is modified
                        tgt, method = root.group(1), "element of %s" % tgt
                    sub = lambda t: re.sub(r"(?<![\w.])([A-Za-z_]\w*)(?![\w(])",
                                           lambda w: bound[w.group(1)] if w.group(1) in bound else w.group(1), t)
                    value = " ".join(["(%s)" % bound[x] for x in mu["used_params"]] + mu["used_globals"])
                    rev["defs"].setdefault(tgt, []).append({
                        "line": site["line"], "op": "mutate", "state": None, "method": method, "raw": value,
                        "expr": value + (" %s" % site["control"] if site["control"] else ""),
                        "text": site["code"], "control": site["control"], "control_lines": site["control_lines"],
                        "count_expr": "" if plain else site["code"],
                        "via": {"func": nm, "func_line": m["line"], "param": mu["target"] if mu["param"] else None,
                                "line": mu["line"], "text": mu["text"], "method": mu["method"],
                                "value": ", ".join(sub(a) for a in mu["args"])}})
    rev["passed"] = {k: [z for z in v if not (models.get(z["to"]) or {}).get("ok")] for k, v in rev["passed"].items()}
    rev["passed"] = {k: v for k, v in rev["passed"].items() if v}


def _size_reads(expr, is_collection):
    """`x.size()` / `array.size(x)` of a collection: the size alone is read, written `__size_of__x`."""
    e = re.sub(r"(?<![\w.])([A-Za-z_]\w*)\s*\.\s*size\s*\(\s*\)",
               lambda m: "__size_of__" + m.group(1) if is_collection(m.group(1)) else m.group(0), expr or "")
    return re.sub(r"(?<![\w.])array\s*\.\s*size\s*\(\s*([A-Za-z_]\w*)\s*\)",
                  lambda m: "__size_of__" + m.group(1) if is_collection(m.group(1)) else m.group(0), e)


def _size_parts(rev, x):
    """What the number of elements of the collection x depends on, definition by definition:
    (definition, count expression — None when the size is kept —, reason when it is not known)."""
    out = []
    for d in rev["defs"].get(x, []):
        ctl = d.get("control") or ""
        meth = d.get("method") or ""
        if d["op"] in ("=", ":=") and not d.get("tuple"):
            mn = re.match(r"^\s*array\s*\.\s*new(?:<[^>]*>)?\s*\((.*)\)\s*$", d["raw"], re.S)
            cnt = ((_split_args(mn.group(1)) or [""])[0] if mn else d["raw"])
            out.append((d, ("%s %s" % (cnt, ctl)).strip(), None))
        elif d["op"] == "mutate" and meth in SIZE_KEPT:
            out.append((d, None, None))
        elif d["op"] == "mutate" and meth in SIZE_STEP:
            out.append((d, ("%s %s" % (d.get("count_expr") or "", ctl)).strip(), None))
        elif d["op"] == "mutate" and (meth in rev["methods"] or meth.startswith("element of")):
            out.append((d, None, "%s modifies it (line %d) and its effect on the size is not followed" % (
                "%s.%s()" % (x, meth) if meth in rev["methods"] else "a modification of %s" % meth[len("element of "):], d["line"])))
        else:
            out.append((d, d["expr"], None))
    return out


def _no_definition(value):
    used = sorted({t for t in re.findall(r"[A-Za-z_]\w*", value or "") if t in BUILTIN_SERIES})
    if used:
        return "%s: depends only on built-in series (%s), on no definition" % (value, ", ".join(used))
    return "constant %s: depends on no definition" % value


def analyse(old_text, new_text):
    """Outputs of the new revision with may-change / stays-identical / uncertain and the reason."""
    old, new = parse(old_text), parse(new_text)
    if new["problem"]:                                  # a draft that does not parse: every output found stays visible, uncertain
        why = "the revision does not parse (%s): nothing can be established for this output" % new["problem"]
        results = [{"output": None, "site": "%s@%d" % (x["func"], x["line"]), "func": x["func"], "facet": OUTPUT_FUNCS[x["func"]],
                    "line": x["line"], "lines": [x["line"]], "title": None, "status": "uncertain", "because": [why],
                    "style": {"status": "uncertain", "because": [why]}} for x in _output_sites(new_text)]
        for r in results:
            r["output"] = r["site"]
        return {"outputs": results, "changed_definitions": {}, "declaration_changed": False, "removed_outputs": [],
                "not_followed": [], "parse_error": new["problem"],
                "limits": "the revision does not parse: no dependency can be established"}
    ctx = {"types": new["types"], "imports": new["imports"], "methods": set(new["methods"])}
    models = {nm: function_model(recs[0], ctx) for nm, recs in new["funcs"].items() if len(recs) == 1}
    old_ctx = {"types": old["types"], "imports": old["imports"], "methods": set(old["methods"])}
    old_models = {nm: function_model(recs[0], old_ctx) for nm, recs in old["funcs"].items() if len(recs) == 1}
    _follow_calls(old, old_models); _follow_calls(new, models)
    def fsig(rec):
        return (_norm(rec["params_raw"]), _norm(rec["inline"]), [(_norm(b["code"]), b["indent"]) for b in rec["body"]])
    funcs_changed = {}
    for nm, recs in new["funcs"].items():
        olds = old["funcs"].get(nm) or []
        if [fsig(r) for r in recs] != [fsig(r) for r in olds]:
            prev = {(_norm(b["code"]), b["indent"]) for r in olds for b in r["body"]}
            lines = [b["line"] for r in recs for b in r["body"] if (_norm(b["code"]), b["indent"]) not in prev] or [r["line"] for r in recs]
            funcs_changed[nm] = lines
    def by_type(recs):
        out = {}
        for r in recs:
            out.setdefault(r["rtype"], []).append(r)
        return out
    mmodels, methods_changed = {}, {}                   # methods, one per (name, receiver type)
    for nm, recs in new["methods"].items():
        olds = by_type(old["methods"].get(nm) or [])
        for t, rs in by_type(recs).items():
            if len(rs) == 1 and t:
                mmodels[(nm, t)] = function_model(rs[0], ctx)
            if [fsig(r) for r in rs] != [fsig(r) for r in olds.get(t) or []]:
                prev = {(_norm(b["code"]), b["indent"]) for r in olds.get(t) or [] for b in r["body"]}
                methods_changed[(nm, t)] = [b["line"] for r in rs for b in r["body"] if (_norm(b["code"]), b["indent"]) not in prev] \
                    or [r["line"] for r in rs]
    changed = {}
    for name in set(old["defs"]) | set(new["defs"]):
        a = [(_norm(d["expr"]), d["op"], d.get("state")) for d in old["defs"].get(name, [])]
        b = [(_norm(d["expr"]), d["op"], d.get("state")) for d in new["defs"].get(name, [])]
        if a != b:
            shown = lambda d: d.get("text") or d["expr"]
            olds = [d for d in old["defs"].get(name, []) if (_norm(d["expr"]), d["op"], d.get("state")) not in b]
            news = [d for d in new["defs"].get(name, []) if (_norm(d["expr"]), d["op"], d.get("state")) not in a]
            changed[name] = {"from": [shown(d) for d in olds], "to": [shown(d) for d in news],
                             "lines": [d["line"] for d in news] or [d["line"] for d in new["defs"].get(name, [])]}
    for s in _moved_statements(old, new):
        for name, recs in new["defs"].items():
            if name == "<declaration>" or name in changed:
                continue
            for d in recs:
                if d["line"] == s["line"]:
                    changed[name] = {"from": ["%s (earlier place in the order of statements)" % (d.get("text") or d["expr"])],
                                     "to": ["%s (moved: it now runs before or after other statements)" % (d.get("text") or d["expr"])],
                                     "lines": [s["line"]], "moved": True}
    changed_imports = {al: im for al, im in new["imports"].items() if (old["imports"].get(al) or {}).get("path") != im["path"]}
    titles = {}
    for o in new["outputs"]:
        if o["title"]:
            titles[o["title"]] = titles.get(o["title"], 0) + 1
    for rev in (old, new):                              # an output is keyed by its title only when that title is unique
        cnt = {}
        for o in rev["outputs"]:
            if o["title"]:
                cnt[o["title"]] = cnt.get(o["title"], 0) + 1
        for o in rev["outputs"]:
            o["key"] = o["title"] if o["title"] and cnt[o["title"]] == 1 else _site(o)
    ou = {o["key"]: o for o in old["outputs"]}
    followed_func = lambda u, fm=models: ((u.get("func") and (models.get(u["func"]) or {}).get("ok"))   # a body now followed
                                          or (u.get("method") and (mmodels.get(u["method"]) or {}).get("ok"))
                                          or (u.get("call") and (fm.get(u["call"]) or {}).get("ok")))        # a call now followed
    unf_old = {_norm(u["text"]) for u in old["unfollowed"]}
    changed_unfollowed = [u for u in new["unfollowed"] if _norm(u["text"]) not in unf_old and not followed_func(u)]
    removed_unfollowed = [u for u in old["unfollowed"] if _norm(u["text"]) not in {_norm(x["text"]) for x in new["unfollowed"]}
                          and not followed_func(u, old_models)]
    touched = (_assigned_in([u for u in new["unfollowed"] if u.get("in") != "function"])
               | _assigned_in([u for u in old["unfollowed"] if u.get("in") != "function"]))
    def collection(nm, rev=new):
        return any(re.match(r"^(array|map|matrix)\.", d["expr"].strip()) or re.match(r"^(array|map|matrix)\.new", d["expr"].strip())
                   for d in rev["defs"].get(nm, []) if d["op"] != "mutate")
    def is_object(nm):
        return any(re.match(r"^\s*([A-Za-z_]\w*)\s*\.\s*new\s*\(", d["expr"]) and
                   re.match(r"^\s*([A-Za-z_]\w*)", d["expr"]).group(1) in new["types"] for d in new["defs"].get(nm, []))
    for site in new["sites"]:                           # a collection or an object handed, inside an expression, to a function not followed
        for nm in new["funcs"]:
            if (models.get(nm) or {}).get("ok") and len(new["funcs"][nm]) == 1:
                continue
            for args in _call_args(site["code"], nm):
                for a in args:
                    a = a.split("=", 1)[1].strip() if re.match(r"^[A-Za-z_]\w*\s*=(?!=)", a) else a
                    if re.fullmatch(r"[A-Za-z_]\w*", a) and (collection(a) or is_object(a)) and not any(
                            z["line"] == site["line"] and z["to"] == nm for z in new["passed"].get(a, [])):
                        new["passed"].setdefault(a, []).append({"line": site["line"], "to": nm})
    def expand(nm, e, path, reasons, notes, label, stack):
        """A call of a user function whose body is followed."""
        expand_model(models[nm], "%s() (line %d)" % (nm, models[nm]["line"]), "%s()" % nm, funcs_changed.get(nm),
                     _call_args(e, nm) or [[]], path, reasons, notes, label, stack)

    def expand_model(m, where, body_of, changed_lines, calls, path, reasons, notes, label, stack):
        """A call of a user function or method whose body is followed: its value depends on the arguments
        bound to the parameters it uses and on the global names it reads; every switch branch is counted."""
        if changed_lines:
            reasons.append("%s <- %s (line %s changed: body of %s)" % (label, " <- ".join(path + [where]),
                                                                    ", ".join(map(str, changed_lines)), body_of))
        for args in calls:
            bound = _bind(m, args)
            dep = " ".join(["(%s)" % bound[p_] for p_ in m["used_params"]] + m["used_globals"])
            stack.append((dep, path + [where + " with " + ", ".join("%s = %s" % (p_, bound[p_]) for p_ in m["used_params"])
                                       if m["used_params"] else where]))
            shadow = [p_ for p_, _ in m["params"] if p_ in new["defs"]]
            if shadow:
                for x in shadow:
                    glines = ", ".join(str(d["line"]) for d in new["defs"][x])
                    notes.add(("inside %s, %s is its parameter (line %d), bound here to the global %s (line %s)" if _norm(bound[x]) == x else
                               "inside %s, %s is its parameter (line %d), bound here to %s — the global %s (line %s) is not read")
                              % ((where, x, m["line"], x, glines) if _norm(bound[x]) == x else (where, x, m["line"], bound[x], x, glines)))
            if m["branches"]:
                sel = m["selector"] or {}
                sel_txt = sel.get("expr") or "(conditions)"
                sel_bound = " ".join(bound.get(x, x) for x in sel.get("params") or []) or ", ".join(sel.get("globals") or []) or sel_txt
                parts = []
                for b in m["branches"]:
                    sub = " ".join(["(%s)" % bound[x] for x in b["params"] if x in bound] + b["globals"])
                    rs, _, _, _ = closure(sub, label) if sub.strip() else ([], set(), set(), set())
                    uses = ", ".join(["%s = %s" % (x, bound[x]) for x in b["params"] if x in bound] + ["%s (global)" % g for g in b["globals"]])
                    parts.append("%s (line %d) uses %s%s" % ('branch %s' % b["case"] if b["case"] != "default" else "the default branch",
                                                            b["line"], uses or "no definition", " — reaches the change" if rs else ""))
                reach = [x for x in parts if x.endswith("reaches the change")]
                notes.add("%s returns one branch of `switch %s` (%s = %s; the branch taken is not known before the run, so every "
                          "branch is counted): %s; %s" % (where, sel_txt, sel_txt, sel_bound, "; ".join(parts),
                          "the conclusion depends on %s" % " and ".join(x.split(" uses ")[0] for x in reach) if reach else
                          "no branch reaches the change"))

    def receiver_type(recv):
        """(type, how) of a receiver at the call site: every followed definition is `<Type>.new(...)` of
        one declared type; otherwise (None, why)."""
        defs = new["defs"].get(recv)
        if not defs:
            return None, "%s is not defined by a followed assignment" % recv
        ts = set()
        for d in defs:
            mt = re.match(r"^\s*([A-Za-z_]\w*)\s*\.\s*new\s*\(", d["expr"])
            if not (mt and mt.group(1) in new["types"] and d["op"] in ("=", ":=")):
                return None, "its value at line %d (%s) is not <Type>.new(...) of a type declared in the script" % (
                    d["line"], d.get("text") or d["expr"])
            ts.add(mt.group(1))
        if len(ts) > 1:
            return None, "its definitions give several types (%s)" % ", ".join(sorted(ts))
        return ts.pop(), "%s (line %s)" % (" | ".join(d.get("text") or d["expr"] for d in defs), ", ".join(str(d["line"]) for d in defs))

    def resolve_method(recv, meth, e, path, reasons, unknown, notes, label, stack):
        """`recv.meth(...)` with user methods of that name: the definition called is the one declared for
        the type of the receiver, when that type is established."""
        recs = new["methods"][meth]
        lines = ", ".join("%d (%s)" % (r["line"], r["rtype"] or "?") for r in recs)
        t, how = receiver_type(recv)
        if t is None:
            unknown.add("%s.%s() calls a user method: %d method%s %s() (line %s); the type of %s is not established: %s" % (
                recv, meth, len(recs), "s" if len(recs) > 1 else "", meth, lines, recv, how)); return
        cands = [r for r in recs if r["rtype"] == t]
        if not cands:
            unknown.add("%s.%s(): %s is of type %s, and no user method %s() is declared for %s (line %s): not followed" % (
                recv, meth, recv, t, meth, t, lines)); return
        if len(cands) > 1:
            unknown.add("%s.%s(): %d methods %s() for type %s (line %s): the one called depends on the other arguments, not followed" % (
                recv, meth, len(cands), meth, t, ", ".join(str(r["line"]) for r in cands))); return
        rec, m = cands[0], mmodels[(meth, t)]
        sig = "method %s(%s)" % (meth, rec["params_raw"].strip())
        others = [r for r in recs if r is not rec]
        chosen = "%s is of type %s: %s; the definition called is %s (line %d)%s" % (
            recv, t, how, sig, rec["line"], (", not " + ", ".join("%s(%s) (line %d)" % (meth, r["params_raw"].strip(), r["line"])
                                                                for r in others)) if others else "")
        if not m["ok"]:
            unknown.add("%s.%s(): %s, whose body is not followed: %s" % (recv, meth, chosen, m["why"])); return
        uses = ["%s = %s" % (p_, recv if i == 0 else "argument") for i, (p_, _) in enumerate(m["params"]) if p_ in m["used_params"]]
        notes.add("%s.%s(): %s; it uses %s" % (recv, meth, chosen, ", ".join(uses + ["%s (global)" % g for g in m["used_globals"]])
                                                                       + ("" if m["used_globals"] else (" and " if uses else "") + "no global name")))
        expand_model(m, "%s (line %d)" % (sig, rec["line"]), sig, methods_changed.get((meth, t)),
                     [[recv] + a for a in (_method_args(e, recv, meth) or [[]])], path, reasons, notes, label, stack)

    def via_note(x, d):
        v = d["via"]
        return ("%s is modified at line %d: %s calls %s() (line %d)%s; %s (line %d) %s" % (
            x, d["line"], d["text"], v["func"], v["func_line"],
            ", whose parameter %s is bound to %s" % (v["param"], x) if v["param"] else ", which modifies the global %s" % x,
            v["text"], v["line"], "appends %s" % v["value"] if v["method"] in ("push", "unshift") else
            "inserts %s" % v["value"] if v["method"] == "insert" else "%s with %s" % (v["method"], v["value"] or "no argument")))

    def size_of(x, path, reasons, unknown, seen, notes, label, stack):
        """The number of elements of a collection: its creation and each addition or removal, with the
        condition under which it runs — never the values added."""
        key = "size of %s" % x
        if key in seen:
            return
        seen.add(key)
        for pz in new["passed"].get(x, []):             # the same reservations as a read of the whole collection
            mz = models.get(pz["to"])
            unknown.add(("%s: %s is passed to %s() (line %d), whose body is not followed (%s): it may add or remove elements" % (
                             key, x, pz["to"], pz["line"], mz["why"])) if mz and not mz["ok"] else
                        "%s: %s is passed to %s() (line %d), which may add or remove elements and is not followed" % (key, x, pz["to"], pz["line"]))
        if x in touched:
            unknown.add("%s: %s is assigned in a construct not followed" % (key, x))
        parts, olds = _size_parts(new, x), _size_parts(old, x)
        sig = lambda ps: [(d["op"], d.get("method"), None if c is None else _norm(c), u) for d, c, u in ps]
        lines = sorted({d["line"] for d, c, u in parts if c is not None or u} |
                       {l for d, c, u in parts if c is not None for l in d.get("control_lines") or []} |
                       {d["via"]["line"] for d, c, u in parts if d.get("via") and c is not None})
        where = "%s (line %s)" % (key, ", ".join(map(str, lines)))
        if sig(parts) != sig(olds):
            a, b = sig(parts), sig(olds)
            news = [d.get("text") or d["expr"] for (d, c, u), z in zip(parts, a) if z not in b]
            gone = [d.get("text") or d["expr"] for (d, c, u), z in zip(olds, b) if z not in a]
            reasons.append("%s <- %s (line %s changed: what sets the number of elements: %s -> %s)" % (
                label, " <- ".join(path + [where]), ", ".join(str(d["line"]) for (d, c, u), z in zip(parts, a) if z not in b) or "?",
                " | ".join(gone) or "(absent)", " | ".join(news) or "(removed)"))
        items, values = [], []
        for d, c, u in parts:
            cond = (", only when %s (line %s)" % (d["control"].strip()[1:-1] if d["control"].strip().startswith("(") else d["control"],
                                                 ", ".join(map(str, d.get("control_lines") or [])))
                    if d.get("control") else ", under no condition")
            meth = d.get("method") or ""
            if u:
                unknown.add("%s: %s" % (key, u)); continue
            if d["op"] in ("=", ":="):
                items.append("`%s` (line %d) creates it%s" % (d.get("text") or d["expr"], d["line"],
                             " empty" if re.match(r"^\s*array\s*\.\s*new(?:<[^>]*>)?\s*\(\s*\)\s*$", d["raw"]) else ""))
            elif c is None:
                items.append("`%s` (line %d) does not change its size" % (d["via"]["text"] if d.get("via") else d["text"], d["line"]))
            elif meth in SIZE_STEP:
                verb = "adds one element" if meth in ("push", "unshift", "insert") else "empties it" if meth == "clear" else "removes one element"
                if d.get("via"):
                    items.append("`%s` (line %d) %s each time `%s` (line %d) runs%s" % (d["via"]["text"], d["via"]["line"], verb,
                                                                                    d["text"], d["line"], cond))
                    values.append(d["via"]["value"])
                else:
                    items.append("`%s` (line %d) %s%s" % (d["text"], d["line"], verb, cond))
                    values.append(d["raw"])
                if d.get("count_expr"):
                    items[-1] += " (inside an expression: everything it reads is counted)"
            else:
                items.append("`%s` (line %d) may change its size through its arguments" % (d.get("text") or d["expr"], d["line"]))
        notes.add("%s (read by %s.size()): %s%s" % (key, x, "; ".join(items) or "no definition",
                  "; the values added (%s) do not count" % ", ".join(values) if values else ""))
        dep = " ".join(c for d, c, u in parts if c)
        if dep.strip():
            stack.append((dep, path + [where]))

    def closure(expr, label):
        reasons, unknown, seen, notes, stack = [], set(), set(), set(), [(expr, [])]
        while stack:
            e, path = stack.pop()
            if "request.security" in (e or "") or "request.security_lower_tf" in (e or ""):
                notes.add("depends on request.security (%s): the static link is established; whether it changes the "
                          "result can only be measured on data from which the requested context can be computed"
                          % (" <- ".join(path) or label))
            for kind, nm in names(_size_reads(e, collection), ctx):
                if kind == "name" and nm.startswith("__size_of__"):
                    size_of(nm[len("__size_of__"):], path, reasons, unknown, seen, notes, label, stack)
                    continue
                if kind == "call":
                    if nm in new["funcs"] and len(new["funcs"][nm]) > 1:
                        unknown.add("%s() has %d declarations (lines %s): the one called depends on the argument types, not followed" % (
                            nm, len(new["funcs"][nm]), ", ".join(str(f["line"]) for f in new["funcs"][nm])))
                    elif nm in new["funcs"] and not models[nm]["ok"]:
                        unknown.add("%s() is a user function (line %d) whose body is not followed: %s" % (nm, models[nm]["line"], models[nm]["why"]))
                    elif nm in new["funcs"]:
                        expand(nm, e, path, reasons, notes, label, stack)
                    else:
                        unknown.add("%s() is not a known function (not followed)" % nm)
                    continue
                if kind == "method":
                    recv, meth = nm.split(".", 1)
                    meth = meth.split(".")[0]
                    if meth in new["methods"] and nm.count(".") == 1:
                        resolve_method(recv, meth, e, path, reasons, unknown, notes, label, stack)
                    elif meth in new["methods"]:
                        lines = ", ".join(str(m["line"]) for m in new["methods"][meth])
                        unknown.add("%s calls the user method %s() (line %s), whose body is not followed%s" % (
                            nm, meth, lines, "; %d methods share this name and the one applied depends on the type of %s"
                            % (len(new["methods"][meth]), recv) if len(new["methods"][meth]) > 1 else ""))
                    elif not collection(recv):
                        unknown.add("%s() is a method call on %s, not followed" % (nm, recv))
                    continue
                if kind == "import":
                    im = new["imports"][nm]
                    if nm in changed_imports:
                        reasons.append("%s <- %s (line %d changed: library %s -> %s; its body is not available)" % (
                            label, " <- ".join(path + [nm]), im["line"], (old["imports"].get(nm) or {}).get("path", "(absent)"), im["path"]))
                    continue
                if nm in seen:
                    continue
                seen.add(nm)
                if nm in new["passed"]:
                    for pz in new["passed"][nm]:
                        mz = models.get(pz["to"])
                        unknown.add(("%s is passed to %s() (line %d), whose body is not followed (%s): it may modify it" % (
                                         nm, pz["to"], pz["line"], mz["why"])) if mz and not mz["ok"] else
                                    "%s is passed to %s() (line %d), which may modify it and is not followed" % (nm, pz["to"], pz["line"]))
                if nm in touched:
                    unknown.add("%s is assigned in a construct not followed" % nm)
                if nm not in new["defs"]:
                    unknown.add("%s is not defined by a followed assignment" % nm); continue
                if nm in changed:
                    c = changed[nm]
                    reasons.append("%s <- %s (line %s changed: %s -> %s)" % (
                        label, " <- ".join(path + [nm]), ",".join(map(str, c["lines"])) or "?", " | ".join(c["from"]) or "(absent)",
                        " | ".join(c["to"]) or "(removed)"))
                where = sorted({d["line"] for d in new["defs"][nm]} | {l for d in new["defs"][nm] for l in d.get("control_lines") or []})
                pth = path + ["%s (line %s)" % (nm, ", ".join(map(str, where)))]
                for d in new["defs"][nm]:
                    stack.append((d["expr"], pth))
                    if d.get("via"):
                        notes.add(via_note(nm, d))
        return reasons, unknown, seen, notes

    decl = _declaration_effect(old, new)
    site_key = lambda s: (_norm(s["code"]), s["control"])
    anything_changed = bool(changed or changed_unfollowed or removed_unfollowed or funcs_changed or methods_changed
                            or changed_imports or any(decl.values())
                            or [site_key(s) for s in old["sites"]] != [site_key(s) for s in new["sites"]])
    results = []
    for o in new["outputs"]:
        key = o["key"]
        r = {"output": key, "site": _site(o), "func": o["func"], "facet": o["facet"], "line": o["line"], "lines": o["lines"],
             "title": o["title"], "expression": o["value"]}
        if not o["title"]:
            r["identity"] = ("no literal title: reported by its call site %s (line%s); its series in a run cannot be "
                             "identified by title" % (_site(o), "s %d-%d" % (o["lines"][0], o["lines"][-1]) if len(o["lines"]) > 1 else " %d" % o["line"]))
        elif titles[o["title"]] > 1:
            r["identity"] = ("title %r is shared by %d outputs: reported by its call site %s; its series in a run cannot be "
                             "identified by title" % (o["title"], titles[o["title"]], _site(o)))
        prev = ou.get(key)
        own = []
        if prev is None:
            own.append("new output (absent from the reference revision)")
        elif _norm(prev["value"]) != _norm(o["value"]):
            own.append("its own expression changed: %s -> %s" % (prev["value"], o["value"]))
        chain_reasons, unknown, seen, notes = closure(o["value"], key)
        if o.get("fill_ends"):                         # one chain per end of the band
            chain_reasons = []
            for e_ in [x for x in o["fill_ends"] if x]:
                rs_, _, _, _ = closure(e_, key)
                chain_reasons += rs_
        chain_reasons = own + chain_reasons
        style_changed = prev is not None and prev["style"] != o["style"]
        r["depends_on"] = sorted(seen)
        untracked = _untracked_reads([o["value"]] + [d.get("raw") or d["expr"] for x in seen for d in new["defs"].get(x, [])])
        if untracked and anything_changed:
            unknown = set(unknown) | untracked
        if o["facet"] in ("values", "signals") and not chain_reasons:
            if decl["values"]:
                chain_reasons = ["the declaration changed (%s): every series is computed again on other data or settings"
                                 % "; ".join(decl["values"])]
            elif decl["not_followed"]:
                unknown = set(unknown) | {"the declaration changed (%s): its effect on the values is not followed"
                                          % "; ".join(decl["not_followed"])}
        placement_reasons = []
        if prev is not None and (prev.get("placement") or {}) != (o.get("placement") or {}):
            placement_reasons.append("chart placement changed: %s" % ", ".join(
                "%s %s -> %s" % (k, (prev.get("placement") or {}).get(k, "(absent)"), (o.get("placement") or {}).get(k, "(absent)"))
                for k in sorted(set(prev.get("placement") or {}) | set(o.get("placement") or {}))
                if (prev.get("placement") or {}).get(k) != (o.get("placement") or {}).get(k)))
        for arg, expr in sorted((o.get("placement") or {}).items()):
            rs, _, _, _ = closure(expr, "%s.%s" % (key, arg))
            placement_reasons += ["chart placement: %s" % x for x in rs]
        if decl["placement"]:
            placement_reasons.append("chart placement: the declaration changed (%s)" % "; ".join(decl["placement"]))
        if chain_reasons:
            r.update(status="may-change", because=chain_reasons, change_kind="values")
            if placement_reasons:
                r["placement"] = {"status": "may-change", "because": placement_reasons}
        elif unknown:
            r.update(status="uncertain", because=sorted(unknown), change_kind="not-followed")
            if placement_reasons:
                r["placement"] = {"status": "may-change", "because": placement_reasons}
        elif placement_reasons:
            r.update(status="may-change", because=placement_reasons, change_kind="placement",
                     values="no definition the computed values depend on changed: the same values may be drawn elsewhere")
        elif changed_unfollowed or removed_unfollowed:
            r.update(status="uncertain", because=["a line not followed changed (line %s)" % ", ".join(
                str(u["line"]) for u in changed_unfollowed or removed_unfollowed)] if seen else None)
            r["change_kind"] = "not-followed"
            if not seen:                                                 # a constant cannot be reached by any statement
                r.update(status="stays-identical", because=_no_definition(o["value"]), change_kind=None)
        else:
            r.update(status="stays-identical", because=("depends on %s, none of which changed" % ", ".join(sorted(seen))
                                                        if seen else _no_definition(o["value"])), change_kind=None)
        if unknown and r["status"] == "may-change":
            r["also_uncertain"] = sorted(unknown)
        if notes:
            r["notes"] = sorted(notes)
        if o.get("handle"):
            r["handle"] = o["handle"]
        if o.get("fill_ends"):                         # a fill: its geometry is the band between two outputs, its colour a style
            handles = {x["handle"]: x["key"] for x in new["outputs"] if x.get("handle")}
            ends = [{"handle": e_, "output": handles.get(e_)} for e_ in o["fill_ends"] if e_]
            r["fill"] = {"ends": ends,
                         "geometry": "the band between %s; it follows them" % " and ".join(
                             "%s (%s)" % (e_["handle"], e_["output"] or "not an output of this revision") for e_ in ends),
                         "colour": "its colour is a style argument (see style)"}
        if o["facet"] == "signals":                      # display gates: operands of a top-level `and`
            ops = _top_and(o["value"])
            if ops:
                r["gates"] = []
                for op_ in ops:
                    rs, un, sn, _ = closure(op_, key)
                    r["gates"].append({"operand": op_, "reaches_change": bool(rs), "uncertain": sorted(un) if un else None,
                                       "defined_at": [d["line"] for x in sn for d in new["defs"].get(x, [])][:3]})
        if style_changed:
            r["style_change"] = {k: (prev["style"].get(k), o["style"].get(k)) for k in sorted(set(prev["style"]) | set(o["style"]))
                                 if prev["style"].get(k) != o["style"].get(k)}
        st_reasons, st_unknown = [], set()
        for arg, expr in sorted(o["style"].items()):
            rs, un, _, _ = closure(expr, "%s.%s" % (key, arg))
            st_reasons += rs; st_unknown |= un
        if style_changed:
            st_reasons = ["%s argument changed: %s -> %s" % (k, a, b) for k, (a, b) in r["style_change"].items()] + st_reasons
        r["style"] = ({"status": "may-change", "because": st_reasons} if st_reasons else
                      {"status": "uncertain", "because": sorted(st_unknown)} if st_unknown else
                      {"status": "stays-identical", "because": "no style argument depends on a changed definition"})
        results.append(r)
    removed = [k for k in ou if k not in {o["key"] for o in new["outputs"]}]
    declaration_changed = "<declaration>" in changed
    return {"outputs": results, "changed_definitions": {k: v for k, v in changed.items() if k != "<declaration>"},
            "declaration_changed": declaration_changed, "declaration_effect": decl, "removed_outputs": removed,
            "not_followed": new["unfollowed"], "parse_error": None,
            "objects_created": any(re.search(r"\b(line|label|box|table|polyline|linefill)\.new\b", st["code"]) for st in new["statements"]),
            "limits": "static; follows statements on one or several lines, assignments in if / else / for / while blocks, "
                      "mutations, imports, user function bodies and methods resolved by the declared type of their receiver; "
                      "other bodies are not followed (uncertain); strategy states (strategy.equity …) and object "
                      "collections (label.all …) are not followed (uncertain); the order of statements is compared; "
                      "change_kind tells a change of the computed values from a change of chart placement (offset, "
                      "overlay, scale) and from what is not followed; may-change "
                      "means the value depends on a changed definition, not that it will differ on the tested bars"}


def expectation(an):
    """The expectation derived from the analysis, per output, plus the facets that must stay unchanged."""
    outs = {r["output"]: {"status": r["status"], "facet": r["facet"], "site": r.get("site"), "lines": r.get("lines"),
                          "change_kind": r.get("change_kind")}
            for r in an["outputs"] if r["output"]}
    decl = an.get("declaration_effect") or {}
    style_changes = (any(r.get("style_change") or (r.get("style") or {}).get("status") in ("may-change", "uncertain")
                         for r in an["outputs"]) or an["declaration_changed"])
    unchanged = [] if style_changes else ["styles"]
    if an.get("parse_error"):
        unchanged = []                                  # nothing is established for a revision that does not parse
    elif not decl.get("objects") and not decl.get("not_followed") and not an.get("objects_created") and not any(u["text"].split("(")[0].split(".")[0] in ("line", "label", "box", "table", "polyline", "linefill")
               or re.search(r"\b(line|label|box|table|polyline|linefill)\.new\b", u["text"]) for u in an["not_followed"]):
        unchanged.append("objects")
    return {"outputs": outs, "unchanged": unchanged, "change": [],
            "may_change": sorted({v["facet"] for v in outs.values() if v["status"] == "may-change"})}
