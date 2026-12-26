#!/usr/bin/env python3
"""vbs_lint.py: VBScript forms that Windows VPX rejects but our test engines (Mac / Linux VPX standalone, Wine's VBScript) accept.

    python3 vbs_lint.py FILE [FILE...]        # .vbs = the script; any other file (.py build scripts) = VBS found in its string literals
    python3 vbs_lint.py --vpx TABLE.vpx       # the script embedded in a table (needs vpxtool; env VPXTOOL)
exit 0 = clean, 1 = findings (printed as FILE:LINE:COL rule: text), 2 = usage / read error.

Why: TB v0.007 (2026-10-14) shipped `If TBShooterSensor Then SoundPlungerReleaseBall Else SoundPlungerReleaseNoBall`; Windows VPX 10.8.1
stopped with "Compile error on line 362, col 56: Syntax error" (col 56 = the Else). Every test run had been on the Mac / home-server, whose
engine parsed it. Our scripts are only ever run there before release, so this list is the Windows parser's view we otherwise lack.

Rules (add one per real incident, with its date; keep each one narrow so a finding is always worth fixing):
- then-bare-else (2026-10-14, TB v0.007): one-line `If c Then <name> Else ...` where <name> is a sub called with NO arguments
  (a bare identifier, dotted allowed). Fix: a block If (If c Then / name / Else / ... / End If). Assignments (`x = 1`) and calls with
  arguments before the Else are fine on Windows (VPW's own code uses them).
- getmaterial-color-arith (2026-10-18, TB v0.009): using a GetMaterial COLOUR output (base / glossy / clearcoat, arguments 9-11) in
  any expression (`ba And 255`, `ba * 2`, `x = ba`) -> Windows "Variable uses an Automation type not supported in VBScript" (VPX returns
  the colour as an unsigned 32-bit VT_UI4; Wine accepts it). Passing it straight back into UpdateMaterial is fine. Fix: don't read the
  colour back; keep the known value as a constant (VLM bake materials ship base 0x7f).
"""
import os
import re
import subprocess
import sys
import tempfile


VT = os.environ.get("VPXTOOL", "vpxtool")

STR = re.compile(r'"(?:[^"]|"")*"')                       # VBS string literal ("" escapes a quote)
THEN_ELSE = re.compile(r"\bThen\b(?P<then>.*?)\bElse\b", re.I)
BARE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")


def code_part(line):
    """The line with string literals blanked and the ' comment cut off (column positions kept)."""
    s = STR.sub(lambda m: '"' + " " * (len(m.group()) - 2) + '"', line)
    q = s.find("'")
    s = s if q < 0 else s[:q]
    r = re.search(r"(?:^|[\s:])Rem\b", s, re.I)
    return s if not r else s[:r.start()]


GETMAT = re.compile(r"\bGetMaterial\b(?P<args>.*)", re.I)


def getmat_color_vars(c):
    """names passed as GetMaterial's colour outputs (base, glossy, clearcoat = args 9-11 counting the material name as 1)."""
    m = GETMAT.search(c)
    if not m:
        return set()
    args = [a.strip() for a in m.group("args").strip().strip("()").split(",")]
    return {a.lower() for a in args[8:11] if re.fullmatch(r"[A-Za-z_]\w*", a or "")}


def lint_lines(lines):
    """yield (line_no, col, rule, text) for VBS lines (1-based line; col counted as VPX's compile error does, 0-based)."""
    colour_vars = set()
    for n, line in enumerate(lines, 1):
        c = code_part(line)
        if re.match(r"\s*(?:Public\s+|Private\s+)?(?:Sub|Function)\b", c, re.I):
            colour_vars = set()
        if GETMAT.search(c):
            colour_vars |= getmat_color_vars(c)
        elif colour_vars and not re.search(r"\bUpdateMaterial\b|^\s*Dim\b", c, re.I):
            for v in colour_vars:
                hit = re.search(r"\b" + re.escape(v) + r"\b", c, re.I)
                if hit:
                    yield n, hit.start(), "getmaterial-color-arith", line.strip()
                    break
        if not re.match(r"\s*If\b", c, re.I) or re.match(r"\s*ElseIf\b", c, re.I):
            continue
        m = THEN_ELSE.search(c)
        if not m or not m.group("then").strip():
            continue                                      # block If (nothing after Then) or no Else
        then = m.group("then").strip()
        if then.endswith(":"):
            continue                                      # `Then X : Else Y` is legal (VPinMAME core.vbs ships it, runs on Windows)
        if BARE.fullmatch(then) and then.lower() not in ("exit", "end"):
            yield n, m.start() + len("Then") + len(m.group("then")), "then-bare-else", line.strip()


def py_vbs_lines(text):
    """VBS lines held in a build script's string literals: each line of the file, split at escaped newlines; a piece counts when
    an `If` starts it or follows a quote (the start of a VBS string). Trailing Python quoting is stripped. Line numbers stay the .py's."""
    for n, raw in enumerate(text.split("\n"), 1):
        for piece in raw.split("\\n"):
            m = re.search(r"""(?:^|["'])\s*(If\b.*)$""", piece.strip())
            if m:
                yield n, re.sub(r"""["'][),]*\s*$""", "", m.group(1))


def lint_file(path):
    text = open(path, "rb").read().decode("utf-8", "replace").replace("\r", "")
    if path.lower().endswith(".vbs"):
        return [(n, c, r, t) for n, c, r, t in lint_lines(text.split("\n"))]
    out = []
    for n, p in py_vbs_lines(text):
        for _, c, r, t in lint_lines([p]):
            out.append((n, c, r, t))
    return out


def lint_vpx(vpx):
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "script.vbs")
        r = subprocess.run([VT, "extractvbs", vpx, out], capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(out):
            raise SystemExit(f"vbs_lint: could not extract the script from {vpx}: {(r.stderr or r.stdout).strip()[:300]}")
        return lint_file(out)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    found = 0
    targets = [("vpx", argv[1])] if argv[0] == "--vpx" and len(argv) == 2 else [("file", a) for a in argv]
    for kind, path in targets:
        try:
            hits = lint_vpx(path) if kind == "vpx" else lint_file(path)
        except OSError as e:
            print(f"vbs_lint: {e}", file=sys.stderr)
            return 2
        for n, c, rule, text in hits:
            print(f"{path}:{n}:{c} {rule}: {text[:160]}")
        found += len(hits)
    if found:
        print(f"vbs_lint: {found} finding(s). then-bare-else fix = a block If (Windows VPX rejects 'Then <bare sub> Else'); "
              "getmaterial-color-arith fix = constants instead of reading GetMaterial colours (Windows VT_UI4 error).")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
