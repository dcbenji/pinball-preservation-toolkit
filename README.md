# Pinball Preservation Toolkit

**A Claude Code skill for documenting and restoring real pinball machines in VPX.**

A playbook for documenting and restoring real pinball machines as accurate digital versions for
[Visual Pinball X](https://github.com/vpinball/vpinball). It covers measuring parts from manuals, scans and owner photos, modelling them in
Blender, baking light with [VLM (vpx_lightmapper)](https://github.com/vbousquet/vpx_lightmapper), and testing that the ball behaves
like the real machine.

It is a set of methods, traps and tools learned on real table projects. It is not a one-click table generator.

## What you bring
- Scans, photos, manuals and tables that you own or have permission to use.
- **Not included:** game ROMs, table files, playfield scans, manufacturer artwork or other authors' models.
- Credit the original table authors, ask before modifying someone's table, and follow your community's release rules.

## What's inside
- `SKILL.md`: the index Claude reads first.
- `protocol.md`: how each part is briefed, checked and reviewed. `gotchas.md` and `gotchas/`: traps that cost real time.
- `recipes/`: playfields, inserts, plastics, ramps, wireforms, hardware, toys, ball tests, and the bake in stages.
- `kits/brushed-steel-look/`: a brushed-steel material, as scripts. `tools/`: bake, UV, table-size and ball-test helpers, a VBScript linter,
  backglass slimming and a decision board.

**Taking an existing table to VLM?** Start from `recipes/vpx-conversion.md`, with the table author's permission.

**Building an original table?** Inserts, plastics, ramps, wireforms, hardware, ball tests and baking all apply. Start from
`recipes/whitewood-from-concept.md`.

## Install
```bash
git clone https://github.com/dcbenji/pinball-preservation-toolkit.git ~/.claude/skills/pinball-rebuild
pip install -r ~/.claude/skills/pinball-rebuild/requirements.txt
```
You also need Blender 5.x, the VLM add-on, VPX 10.8+ and [vpxtool](https://github.com/francisdb/vpxtool). Then ask Claude Code, for example:
"Model the left wireform from these photos and the manual page."

## Know before you start
- **Examples cite "Table A" to "Table F".** Those are the author's own projects. Paths such as `TableA/...` and scripts named `ta_*`, `tb_*`
  and so on show how a job was done; they are not in this repo.
- **The bake tools were written against a custom VLM build that is not published yet.** Stock VLM has not been tested with them. The method,
  checks and settings still apply.
- **Some files the recipes mention are not included:** the inserts look kit, the kit `.blend` and reference photos, ball-test calibration runs,
  the bake chain and remote-run scripts, their self-tests, per-table conversion scripts and the author's own notes.
- **The author uses a Mac, a Linux render PC and a home server.** Scripts that ran across them need your own paths. See "Machines" in `SKILL.md`.
- The ball-test runner needs a VPX build with ball logging, which is not included.

## Credits and licence
VLM is by Niwak (vbousquet). `tools/vlm/` builds on its code, so this repo is GPL-3.0 (see `LICENSE`). The brushed-steel material is adapted
from the [pinball-parts](https://github.com/vbousquet/pinball-parts) library, which is CC BY-SA 4.0.
