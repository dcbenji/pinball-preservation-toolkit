"""bt_geom.py: generic helpers for bt_build.py (copied from the TA / TB per-table harnesses; nothing imported from a table folder).

OBJ reader, OBJ -> vpxtool primitive conversion, rolling spin, VBS number formatting, VBS lint.
"""
from __future__ import annotations

import re

import numpy as np

BALL_R = 25.0
BALL_MASS = 1.0
INERTIA = 0.4 * BALL_R * BALL_R * BALL_MASS            # hitball.h:52
VPU_PER_IN = 952.94 / 20.25                            # engine constant: VPX units per inch


def rolling_spin(direction, up, d_roll):
    """Angular momentum per unit speed for rolling without slip: I*(up x dir)/d (hitball.cpp:447-449)."""
    return INERTIA * np.cross(np.asarray(up, float), np.asarray(direction, float)) / d_roll


# ------------------------------------------------------------------ OBJ
def read_obj(path):
    """OBJ reader -> (V, T, N, F, group per face).  Faces are triangles (n-gons are fanned); each face corner is
    (v, vt, vn) 0-based.  Missing vt/vn indices default to v; a file without 'vn' gets area-weighted vertex normals."""
    V, T, N, F, G = [], [], [], [], []
    group = ""
    for line in open(path):
        s = line.split()
        if not s:
            continue
        k = s[0]
        if k == "v":
            V.append([float(x) for x in s[1:4]])
        elif k == "vt":
            T.append([float(x) for x in s[1:3]])
        elif k == "vn":
            N.append([float(x) for x in s[1:4]])
        elif k == "g":
            group = s[1] if len(s) > 1 else ""
        elif k == "f":
            idx = []
            for t in s[1:]:
                p = t.split("/") + ["", ""]
                v = int(p[0]) - 1
                idx.append([v, int(p[1]) - 1 if p[1] else v, int(p[2]) - 1 if p[2] else v])
            for i in range(1, len(idx) - 1):
                F.append([idx[0], idx[i], idx[i + 1]])
                G.append(group)
    V = np.array(V, float)
    if not N:
        N = np.zeros_like(V)
        for f in F:
            a, b, c = (V[t[0]] for t in f)
            n = np.cross(b - a, c - a)
            for t in f:
                N[t[0]] += n
        N /= np.maximum(np.linalg.norm(N, axis=1), 1e-12)[:, None]
    return V, np.array(T, float), np.array(N, float), F, G


def read_obj_inputs(path):
    V, T, N, F, _ = read_obj(path)
    return dict(V=V, T=(T if len(T) else None), N=N, F=F, Vint=V * np.array([1.0, 1.0, -1.0]))


def convert_obj(inp, name):
    """Our OBJ (VPX editor-import convention) -> vpxtool OBJ text + primitive position + triangles.

    Editor import, Convert ON: z negated, each face reversed (objloader.cpp:89-91, 151-152).  'Absolute position'
    subtracts the bbox middle and puts it in Position, size 1 (primitive.cpp:2026-2042).  vpxtool's OBJ stores z
    negated but triangles in VPX-internal index order, so each face is reversed and z kept as in the file.
    """
    V, N, F, Vint = inp["V"], inp["N"], inp["F"], inp["Vint"]
    T = inp.get("T")
    per_vertex_uv = T is not None and len(T) == len(V)      # a visual OBJ; a collision OBJ has none / one 'vt'
    for f in F:
        for vi, ti, ni in f:
            if vi != ni or (per_vertex_uv and ti != vi):
                raise SystemExit("OBJ faces must use the same index for v, vt (if per vertex) and vn")
    mid = 0.5 * (Vint.min(0) + Vint.max(0))
    loc = Vint - mid
    lines = ["# VPXTOOL table OBJ file", "# VPXTOOL OBJ file",
             f"# numVerts: {len(V)} numFaces: {len(F)}", f"o {name}"]
    lines += [f"v {x:.6f} {y:.6f} {-z:.6f}" for x, y, z in loc]
    lines += [f"vt {u:.6f} {v:.6f}" for u, v in T] if per_vertex_uv else ["vt 0.5 0.5"] * len(V)
    lines += [f"vn {x:.6f} {y:.6f} {z:.6f}" for x, y, z in N]
    tris = []
    for f in F:
        a, b, c = (t[0] for t in f)
        tris.append((c, b, a))
        lines.append(f"f {c + 1}/{c + 1}/{c + 1} {b + 1}/{b + 1}/{b + 1} {a + 1}/{a + 1}/{a + 1}")
    return "\n".join(lines) + "\n", mid, np.array(tris)


# ------------------------------------------------------------------ VBS text
def vb_num(x):
    return f"{x:.6f}".rstrip("0").rstrip(".") if abs(x) >= 1e-9 else "0"


def vb_arr(vals):
    return "Array(" + ", ".join(vb_num(float(v)) for v in vals) + ")"


VBS_BUILTINS = set("""
abs array asc atn cbool cbyte ccur cdate cdbl chr cint clng cos createobject csng cstr date
dateadd datediff datepart dateserial datevalue day eval exp filter fix formatcurrency
formatdatetime formatnumber formatpercent getobject getref hex hour inputbox instr instrrev int
isarray isdate isempty isnull isnumeric isobject join lbound lcase left len log ltrim mid minute
month monthname msgbox now oct replace rgb right rnd round rtrim second sgn sin space split sqr
strcomp string strreverse tan time timer timeserial timevalue trim typename ubound ucase vartype
weekday weekdayname year err debug vbcrlf vbcr vblf vbtab true false nothing empty null me
""".split())
VBS_KEYWORDS = set("""
and as byref byval call case class const dim do each else elseif end erase error exit explicit
for function get goto if in is let loop mod new next not on option or preserve private property
public randomize redim rem resume select set step sub then to until wend while with xor
""".split())
VPX_GLOBALS = {"getcustomparam", "gametime", "activeball", "getballs"}


def lint_vbs(text, table_items, table_name="Table1"):
    """Structure + Option Explicit check of a generated script (TA build_tables.lint_vbs): block balance, no single-line
    If/Else, no '_' line continuations, every name declared in scope or a builtin / VPX global / table item.
    Returns (problems, table items used)."""
    problems = []
    lines = []
    for n, raw in enumerate(text.split("\r\n"), 1):
        line = re.sub(r'"[^"]*"', '""', raw)
        if "'" in line:
            line = line[:line.index("'")]
        if line.rstrip().endswith(" _"):
            problems.append(f"{n}: line continuation")
        lines.append((n, line.strip(), line.strip().lower()))

    def decls(low):
        out = set()
        for m in re.finditer(r"\b(?:dim|redim(?:\s+preserve)?|const)\s+([^:=]+?)(?:=|:|$)", low):
            for a in m.group(1).split(","):
                out.add(re.sub(r"\(.*", "", a).strip())
        return out
    proc_re = re.compile(r"^(public |private )?(sub|function)\s+(\w+)\s*(\(([^)]*)\))?")
    glob, local, cur = set(), {}, None
    for n, l, low in lines:                       # pass 1: declarations per scope
        m = proc_re.match(low)
        if m:
            cur = m.group(3)
            glob.add(cur)
            local[cur] = {a.replace("byval", "").replace("byref", "").strip()
                          for a in (m.group(5) or "").split(",") if a.strip()}
            continue
        if re.match(r"^end\s+(sub|function)\b", low):
            cur = None
            continue
        (glob if cur is None else local[cur]).update(decls(low))
    stack = []
    opens = [(r"^select\s+case\b", "select"), (r"^for\b", "for"), (r"^do\b", "do"),
             (r"^with\b", "with"), (r"^while\b", "while")]
    items = {t.lower() for t in table_items} | {table_name.lower()}
    base = VBS_BUILTINS | VBS_KEYWORDS | VPX_GLOBALS | items | glob
    used_items = set()
    cur = None
    for n, l, low in lines:                       # pass 2: blocks and names
        if not low:
            continue
        m = proc_re.match(low)
        if m:
            if stack:
                problems.append(f"{n}: procedure starts inside {stack[-1]}")
            cur = m.group(3)
            stack.append((m.group(2), n))
            continue
        known = base | (local[cur] if cur else set())
        for mm in re.finditer(r"(?<![\.\w])([A-Za-z_]\w*)", l):
            w = mm.group(1).lower()
            if w in items:
                used_items.add(w)
            if w not in known:
                problems.append(f"{n}: undeclared name '{mm.group(1)}'" + (f" in {cur}" if cur else ""))
        if low.startswith("if ") and " then" in low:
            tail = low.split(" then", 1)[1].strip()
            if tail and "else" in tail.split():
                problems.append(f"{n}: single-line If with Else")
            if not tail:
                stack.append(("if", n))
        elif low.startswith("elseif") or low == "else":
            if not stack or stack[-1][0] != "if":
                problems.append(f"{n}: Else outside If")
        elif re.match(r"^end\s+(if|sub|function|select|with)\b", low):
            k = low.split()[1]
            if not stack or stack[-1][0] != k:
                problems.append(f"{n}: 'end {k}' does not close {stack[-1] if stack else 'anything'}")
            else:
                stack.pop()
            if k in ("sub", "function"):
                cur = None
        elif re.match(r"^(next|loop|wend)\b", low):
            want = {"next": "for", "loop": "do", "wend": "while"}[low.split()[0]]
            if not stack or stack[-1][0] != want:
                problems.append(f"{n}: {low.split()[0]} without {want}")
            else:
                stack.pop()
        else:
            for pat, k in opens:
                if re.match(pat, low):
                    stack.append((k, n))
                    break
    for k, n in stack:
        problems.append(f"{n}: unclosed {k}")
    return sorted(set(problems), key=lambda q: int(q.split(":")[0])), sorted(used_items)
