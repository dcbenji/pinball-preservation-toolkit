#!/usr/bin/env python3
"""Depth Mask ON for chosen primitives of an exported VLM table, in place, byte-level (no extract / assemble).

Why: VLM's exporter writes ZMSK (Primitive "Depth Mask") False for every non-opaque collection (vlm_export.py: `False if (is_lightmap or
pf or not col.is_opaque)`). In VPX that also means no backface culling, so clear plastics show their undersides and the lightmaps behind them.
Whether a translucent BM needs Depth Mask ON is a per-table LOOK choice (Bad Cats VPW ticks it by hand; TC BM_Overlay needs it), so VLM is
NOT patched: this pass runs after every export and flips only the listed prims. Table-agnostic: the part names come from the caller.

usage: vpx_depthmask.py <table.vpx> [--on NAME[,NAME...]]... [--config cfg.json] [--check] [--out copy.vpx] [--allow-missing]
  --on / --config  prims to set ON. cfg.json = {"depth_mask_on": ["BM_Overlay", ...]}. A name is an fnmatch pattern on the prim name and also
                   matches the wide-sheet split names "<name>_NNN" (VLM splits BM_Parts into BM_Parts, BM_Parts_001, ...).
  --check          read only: print each matched prim's value, exit 1 if any is still off
  --out            patch a copy instead of the file
  --allow-missing  a name that matches no primitive is a warning, not exit 2 (default: error, so a typo or a rename can't pass silently)
exit 0 = every listed prim is ON (after the patch), 1 = --check found one off, 2 = bad name / read-back mismatch.

How: a .vpx is an OLE/CFB file; each GameStg/GameItemN stream = int32 item type (19 = Primitive) + BIFF records (int32 len, 4-char tag, data)
(VPX primitive.cpp: `bw.WriteBool(FID(ZMSK), m_d.m_useDepthMask)`, 4-byte BOOL). The flip is 0 -> 1 on 1 byte, so the stream keeps its size and
olefile rewrites just those sectors: every other stream, the MAC hash included, stays byte-identical (a vpxtool re-assemble re-encodes ~640
mesh streams; that is why this is not extract / assemble). `vpxtool verify` passes afterwards (VPX does not check the MAC on load).
Needs: python3 + olefile (pip install olefile; present on render-pc and the Mac). Run it BEFORE `importvbs` / prune or after; order does not matter.
"""
import argparse, fnmatch, json, os, shutil, struct, sys

PRIMITIVE = 19


def biff(d):
    """yield (offset of the record, length field, tag, data offset, data) for a GameItem stream (after the 4-byte item type)."""
    p = 4
    while p + 8 <= len(d):
        n = struct.unpack_from("<i", d, p)[0]
        tag = bytes(d[p + 4:p + 8])
        yield p, n, tag, p + 8, d[p + 8:p + 4 + n]
        if tag == b"ENDB":
            return
        p += 4 + n


def prim_info(d):
    """(name, ZMSK data offset, ZMSK value) of a Primitive stream, or None for another item type."""
    if len(d) < 8 or struct.unpack_from("<i", d)[0] != PRIMITIVE:
        return None
    name = zoff = zval = None
    for _p, _n, tag, off, data in biff(d):
        if tag == b"NAME":
            name = bytes(data[4:4 + struct.unpack_from("<i", data)[0]]).decode("utf-16le")
        elif tag == b"ZMSK":
            zoff, zval = off, struct.unpack_from("<i", data)[0]
    return name, zoff, zval


def wanted(name, pats):
    return any(fnmatch.fnmatchcase(name, p) or fnmatch.fnmatchcase(name, p + "_[0-9][0-9][0-9]") for p in pats)


def scan(path):
    """{stream path: (name, zoff, zval)} for every Primitive, read only."""
    import olefile
    sys.setrecursionlimit(20000)          # olefile walks the directory tree recursively; a 1,400-entry table is a deep chain
    o = olefile.OleFileIO(path)
    out = {}
    try:
        for s in o.listdir():
            if s[0] == "GameStg" and s[-1].startswith("GameItem"):
                info = prim_info(o.openstream(s).read())
                if info:
                    out[tuple(s)] = info
    finally:
        o.close()
    return out


def apply(path, pats, check=False, allow_missing=False, log=print):
    """Set ZMSK ON for the prims matching pats. Returns (exit code, {name: (before, after)})."""
    import olefile
    prims = scan(path)
    hit = {s: i for s, i in prims.items() if i[0] and wanted(i[0], pats)}
    code, res = 0, {}
    for p in pats:
        if not any(wanted(i[0], [p]) for i in hit.values()):
            log(f"{'WARN' if allow_missing else 'ERROR'}: '{p}' matches no primitive")
            if not allow_missing:
                code = 2
    todo = []
    for s, (name, zoff, zval) in sorted(hit.items(), key=lambda kv: kv[1][0]):
        if zoff is None:
            log(f"ERROR: {name} has no ZMSK record"); code = 2; continue
        res[name] = (zval, zval)
        log(f"{name}: depth mask {'ON' if zval else 'OFF'}")
        if not zval:
            todo.append((s, name, zoff))
    if check:
        return (code or (1 if todo else 0)), res
    if code or not todo:
        return code, res
    sys.setrecursionlimit(20000)
    o = olefile.OleFileIO(path, write_mode=True)
    try:
        for s, name, zoff in todo:
            d = bytearray(o.openstream(list(s)).read())
            assert struct.unpack_from("<i", d, zoff)[0] == 0
            d[zoff:zoff + 4] = struct.pack("<i", 1)
            o.write_stream(list(s), bytes(d))     # same size: only this stream's sectors change
            log(f"{name}: OFF -> ON")
    finally:
        o.close()
    after = scan(path)                           # read back from disk
    for s, name, _z in todo:
        res[name] = (0, after[s][2])
        if after[s][2] != 1:
            log(f"ERROR: read-back of {name} is {after[s][2]}"); code = 2
    return code, res


def names_from_args(a):
    pats = []
    for chunk in a.on or []:
        pats += [x for x in chunk.split(",") if x]
    if a.config:
        pats += json.load(open(a.config)).get("depth_mask_on", [])
    return pats


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("vpx"); ap.add_argument("--on", action="append"); ap.add_argument("--config")
    ap.add_argument("--check", action="store_true"); ap.add_argument("--out"); ap.add_argument("--allow-missing", action="store_true")
    a = ap.parse_args()
    pats = names_from_args(a)
    if not pats:
        sys.exit("no part names: pass --on and/or --config")
    target = a.vpx
    if a.out and not a.check:
        shutil.copyfile(a.vpx, a.out); target = a.out
    code, _ = apply(target, pats, check=a.check, allow_missing=a.allow_missing)
    sys.exit(code)
