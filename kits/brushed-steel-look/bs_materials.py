"""Brushed stainless + ball-contact wear: the two finished materials of the look kit `brushed-steel-look` (bpy; imported by bs_build_kit.py).

COPY of Table B right ramp `tb_rr_materials.py` (the author, approved by the owner 2026-10-02):
the stainless() node-tree builder and the PARAMETERS block are unchanged (same names, same values); only the material names changed to the table-agnostic
`Kit Stainless brushed` / `Kit Stainless brushed wear`, the provenance custom properties are `kit_*` and the TB-only parts-library helpers were dropped.
Do not edit a value here to change the look: follow the README's "Changing the look" (try it on a table, get the owner's pick, then put it here + look.json).

TWO materials (no parts-library equivalent: grain along the ramp + the wall's ball-contact mark):
  Kit Stainless brushed        the sheet: floor, flap, wall OUTSIDES + rims, tabs.  Linear brushed stainless, grain along UV U.
  Kit Stainless brushed wear   the walls' channel-side faces: the SAME node tree (same colour / roughness / anisotropy / grain) + the ball-guide wear look
                               ported from the parts library's 'Metal - Aluminium Ball Guide': a thin dark line at ball-centre height with scuffs.

What drives what
  grain      UVMap (the layer must be named `UVMap`), in inches (UV / UV_SCALE): U along the travel, V across.  Streaks = noise stretched along U ->
             roughness + a slight bump; the anisotropic tangent = the UV map's U axis turned 90 deg (Principled stretches the highlight ALONG its tangent;
             grooves along U need it ACROSS U).
  wear mark  V of the wall UVs = inches above the floor top at that station; the ball (1.0625 in) rides the floor, so it touches a vertical wall at 0.531.
             There: a THIN DARK LINE (WEAR_LINE_*: width, tint, wander, gaps) with a faint polished fringe (WEAR_FRINGE*), sparse small light scuffs in a zone
             round it (SCUFF_*: Voronoi cells stretched along the travel, a random share kept), and a barely perceptible polish band (WEAR_POLISH).
             Per wall: the object's custom property `rr_wear_cut` (0 = full, 1 = none; a missing property reads 0 = full) scales the line and thins the scuffs.
  floor track FLOOR_TRACK (default 0 = OFF: the brighter band up the floor in the owner's photo is the same steel at a different angle).  When > 0: a smoother
             band either side of the floor's centre line (floor V = offset from the centre line), only on objects with the custom property `rr_floor` = 1
             and only on faces that look up.
Nothing screen-space, no image textures, no world dependence: Cycles under the VLM bake settings (caustics off, clamp indirect 30, bounces 16) renders
it like any Principled metal.
"""
import bpy

KIT_VERSION = 2
MAT, MAT_WEAR = "Kit Stainless brushed", "Kit Stainless brushed wear"

# ============================================================================ PARAMETERS (look)
UV_SCALE = 1.0 / 16.0            # 1 UV unit = 16 in (TB: tb_rr_model.UV_SCALE)
BASE_COLOR = (0.55, 0.544, 0.532)   # v2 (owner 2026-10-03, look-dev D2 + their roughness 0.11 grain field): lighter steel so the shinier sheet reads silver; v1 0.45 = round 4 (owner: "not dark enough"; b15 = our v3c render read pale cream at 0.62): a mid grey, barely warm, between b16's dark guide and the product shot's lit stainless
ROUGHNESS = 0.21   # v2 (owner 2026-10-03: "less white, shinier"; ladder 0.12 mirror .. 0.36 dull, they set 0.21); v1 0.38. mean roughness (v3b 0.34 read as brushed steel, v3c 0.44 as blotchy satin)
GRAIN_ROUGH_VAR = 0.10   # v2 (v1 0.16; must stay < ROUGHNESS) +- roughness carried by the strokes
ANISOTROPY = 0.70   # 
GRAIN_FINE = (1.8, 110.0)   # v2: strokes ~0.55 in, same density across (owner: "a bit shorter but still just as dense"); v1 (1.2, 110) ~0.8 in. stroke noise frequency per inch (along U, across V): fine distinct lines, strokes ~0.8 in (v3b (0.9, 140) with Detail-less contrast = unbroken; v3c (3, 90) = lost at ramp distance)
GRAIN_COARSE = (0.55, 22.0)   # the wider tone strokes, ~1.8 in: what reads at ramp distance
GRAIN_BUMP = 0.30   # bump strength of the strokes (v2; v1 0.085: at roughness ~0.2 the strokes vanish without it)
GRAIN_BUMP_DIST = 0.00002
SHEET_ANGLE_DEG = 5.0   # v2: every OBJECT is its own sheet: its strokes turn by a random +- this (Object Info Random); the wear line keeps its height.
#                          Owner 2026-10-03: the separate entrance flap read as welded to the floor (same grain direction / tone across the seam)
SHEET_TONE = 0.06   # v2: ... and its colour scales by a random 1 +- this
# wear MARK on the walls' channel faces (round 4, like an owner reference photo: a thin dark line + light scuffs; NOT a wide band)
WEAR_STRENGTH = 1.0              # 0..1 overall weight of the line / fringe / polish (per wall: x (1 - WEAR_CUT))
WEAR_CENTER = 0.531              # in above the floor = ball centre height
WEAR_LINE_WIDTH = 0.03   # in: the dark line (full inside 0.55 x half of this, gone at 1.25 x half)
WEAR_LINE_TINT = 0.50            # colour multiplier inside the line (b16: clearly darker than the steel)
WEAR_WANDER = 0.025              # in: +- drift of the line's height along the length
WEAR_WANDER_PER_IN = 0.30        # ... how fast it drifts (cycles per inch)
WEAR_LINE_GAPS = 0.35   # 0 = unbroken .. 1 = about half the length missing
WEAR_LINE_GAP_PER_IN = 0.9       # gap / intensity variation frequency along the length
WEAR_FRINGE_WIDTH = 0.02         # in: the faint polished fringe either side of the line
WEAR_FRINGE = 0.6                # its strength (smoother + 10 % lighter x this)
WEAR_POLISH = 0.12               # the remaining broad polish band: barely perceptible (0 = gone)
WEAR_HALF_WIDTH = 0.20           # in: that band's half width
WEAR_ROUGH_MULT = 0.447          # roughness multiplier where fully polished (library ball guide: sqrt(0.2))
WEAR_ANISO_KEEP = 0.15           # share of the anisotropy left where polished / scuffed
SCUFF_CELLS_PER_IN = 5.0         # candidate scuffs per inch ALONG the wall (x SCUFF_ASPECT across)
SCUFF_ASPECT = 5.0   # a scuff is this much longer along the travel than across
SCUFF_SHARE = 0.30   # share of the candidates that exist on a full-weight wall (5 x 25 cells / in^2 x a ~0.3 in zone x 0.30 = a dozen small nicks per inch, most of them faint; left wall about half)
SCUFF_SIZE = 0.16   # scuff radius in cell units (x 0.45..1.45 random): ~0.025-0.075 in long, a fifth of that across
SCUFF_ZONE = 0.20   # in: scuffs live within +- this of the zone centre
SCUFF_ZONE_OFFSET = 0.08   # in: the zone sits a little ABOVE the line (b16: the nicks are mostly above it)
SCUFF_LIGHTEN = 0.26   # a scuff is a little lighter (colour x (1 + this)); 0.35 rendered as white pills in the first v3d dry frame
SCUFF_ROUGH_ADD = 0.16   # ... and a little duller
WEAR_CUT = {"Ramp_WallRight": 0.0,   # TB's per-wall weights, an EXAMPLE only (not read by the material: it reads each object's `rr_wear_cut` property; bs_apply_look --cut sets it)
 "Ramp_WallUOuter": 0.0, "Ramp_WallLeft": 0.45, "Ramp_WallHairpin": 0.60}   # per wall: 0 = full, 1 = none.  The run curves
#                                  left (both wall arcs have their centres on the left), so the ball presses the RIGHT wall and the outer U strip
FLOOR_TRACK = 0.0                # 0..1; 0 = off (default)
FLOOR_TRACK_HALF_WIDTH = 0.25    # in
FLOOR_TRACK_ROUGH_MULT = 0.6


# ============================================================================ the brushed stainless
def _nodes(m):
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    x = [0]

    def N(kind, label=None, **props):
        n = nt.nodes.new(kind)
        n.location = (x[0], 0)
        x[0] += 180
        if label:
            n.label = n.name = label
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def math(op, a, b=None, clamp=False, label=None):
        n = N("ShaderNodeMath", label, operation=op, use_clamp=clamp)
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                nt.links.new(v, n.inputs[i])
        return n.outputs[0]

    def ramp(v, lo, hi, label=None):
        """smooth 0..1 between lo and hi (Map Range, smoothstep, clamped)."""
        n = N("ShaderNodeMapRange", label, interpolation_type="SMOOTHSTEP")
        nt.links.new(v, n.inputs["Value"])
        n.inputs["From Min"].default_value, n.inputs["From Max"].default_value = lo, hi
        return n.outputs["Result"]

    return nt, N, math, ramp


def stainless(wear=False):
    """build (or rebuild in place) Kit Stainless brushed / Kit Stainless brushed wear."""
    name = MAT_WEAR if wear else MAT
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt, N, math, ramp = _nodes(m)
    L = nt.links.new
    uv = N("ShaderNodeUVMap", "UV (UVMap)", uv_map="UVMap")
    inch = N("ShaderNodeVectorMath", "UV in inches", operation="SCALE")
    L(uv.outputs["UV"], inch.inputs[0])
    inch.inputs["Scale"].default_value = 1.0 / UV_SCALE
    sep = N("ShaderNodeSeparateXYZ", "u, v (in)")
    L(inch.outputs["Vector"], sep.inputs[0])
    u_in, v_in = sep.outputs["X"], sep.outputs["Y"]
    oi = N("ShaderNodeObjectInfo", "per object")
    seed = math("MULTIPLY", oi.outputs["Random"], 37.0, label="seed")
    # v2 per-sheet variation: the strokes of each object turn by a random angle; its colour scales by a random tone (SHEET_*)
    import math as _pm
    ang = math("MULTIPLY", math("SUBTRACT", oi.outputs["Random"], 0.5), 2.0 * _pm.radians(SHEET_ANGLE_DEG), label="sheet grain angle")
    ca, sa = math("COSINE", ang), math("SINE", ang)
    u_s = math("SUBTRACT", math("MULTIPLY", u_in, ca), math("MULTIPLY", v_in, sa), label="u (sheet grain)")
    v_s = math("ADD", math("MULTIPLY", u_in, sa), math("MULTIPLY", v_in, ca), label="v (sheet grain)")
    sheet_tone = math("ADD", 1.0, math("MULTIPLY", math("SUBTRACT", math("FRACT", math("MULTIPLY", oi.outputs["Random"], 7.31)), 0.5), 2.0 * SHEET_TONE), label="sheet tone")

    def streaks(freq, label):
        c = N("ShaderNodeCombineXYZ", label + " coords")
        L(math("MULTIPLY", u_s, freq[0], label=label + " per in along U"), c.inputs["X"])
        L(math("MULTIPLY", v_s, freq[1], label=label + " per in across V"), c.inputs["Y"])
        L(seed, c.inputs["Z"])
        n = N("ShaderNodeTexNoise", label, noise_dimensions="3D")
        L(c.outputs["Vector"], n.inputs["Vector"])
        n.inputs["Scale"].default_value, n.inputs["Detail"].default_value, n.inputs["Roughness"].default_value = 1.0, 2.0, 0.55
        return n.outputs["Fac"] if "Fac" in n.outputs else n.outputs[0]

    fine, coarse = streaks(GRAIN_FINE, "streaks fine"), streaks(GRAIN_COARSE, "streaks coarse")
    grain = math("ADD", math("MULTIPLY", fine, 0.6), math("MULTIPLY", coarse, 0.4), label="grain 0..1")
    rough = math("ADD", ROUGHNESS - GRAIN_ROUGH_VAR, math("MULTIPLY", grain, 2.0 * GRAIN_ROUGH_VAR, label="grain roughness var x2"), label="roughness (grain)")
    bump_k = None
    colour_k = None
    aniso = None
    if wear:
        # ---- ball-contact WEAR MARK (round 4, owner's reference an owner reference photo: a real guide): a thin dark line at ball-centre height with a faint
        # polished fringe, small light scuffs scattered round it, and at most a barely perceptible polish band.  All in (u, v) inches; no images.
        wn = N("ShaderNodeTexNoise", "line wander", noise_dimensions="2D")
        c = N("ShaderNodeCombineXYZ", "line wander coords")
        L(math("MULTIPLY", u_in, WEAR_WANDER_PER_IN, label="line wander per in"), c.inputs["X"])
        L(seed, c.inputs["Y"])
        L(c.outputs["Vector"], wn.inputs["Vector"])
        wn.inputs["Scale"].default_value, wn.inputs["Detail"].default_value = 1.0, 2.0
        wfac = wn.outputs["Fac"] if "Fac" in wn.outputs else wn.outputs[0]
        centre = math("ADD", WEAR_CENTER - 2.0 * WEAR_WANDER, math("MULTIPLY", wfac, 4.0 * WEAR_WANDER, label="line wander x4"), label="line centre (in)")     # noise spans ~0.25..0.75
        dist = math("ABSOLUTE", math("SUBTRACT", v_in, centre), label="|h - centre|")
        hw = 0.5 * WEAR_LINE_WIDTH
        gn = N("ShaderNodeTexNoise", "line gaps", noise_dimensions="2D")
        c = N("ShaderNodeCombineXYZ", "line gaps coords")
        L(math("MULTIPLY", u_in, WEAR_LINE_GAP_PER_IN, label="line gaps per in"), c.inputs["X"])
        L(math("ADD", seed, 11.0), c.inputs["Y"])
        L(c.outputs["Vector"], gn.inputs["Vector"])
        gn.inputs["Scale"].default_value, gn.inputs["Detail"].default_value = 1.0, 2.0
        gfac = gn.outputs["Fac"] if "Fac" in gn.outputs else gn.outputs[0]
        thr = 0.25 + 0.30 * WEAR_LINE_GAPS
        present = math("MULTIPLY", ramp(gfac, thr - 0.04, thr + 0.04), math("ADD", 0.55, math("MULTIPLY", coarse, 0.9), clamp=True), label="line present")
        at = N("ShaderNodeAttribute", "rr_wear_cut (object)", attribute_type="OBJECT", attribute_name="rr_wear_cut")
        keep = math("SUBTRACT", 1.0, at.outputs["Fac"], clamp=True, label="1 - cut")
        amount = math("MULTIPLY", keep, WEAR_STRENGTH, clamp=True, label="wall weight")
        line = math("MULTIPLY", math("MULTIPLY", math("SUBTRACT", 1.0, ramp(dist, 0.55 * hw, 1.25 * hw)), present), amount, clamp=True, label="wear line")
        fringe = math("MULTIPLY", math("SUBTRACT", math("SUBTRACT", 1.0, ramp(dist, hw + 0.3 * WEAR_FRINGE_WIDTH, hw + WEAR_FRINGE_WIDTH)), line, clamp=True),
                      math("MULTIPLY", amount, WEAR_FRINGE, label="fringe strength"), label="fringe")
        polish = math("MULTIPLY", math("SUBTRACT", 1.0, ramp(dist, 0.5 * WEAR_HALF_WIDTH, 1.5 * WEAR_HALF_WIDTH)), math("MULTIPLY", amount, WEAR_POLISH, label="polish strength"), label="polish band")
        # scuffs: one candidate per Voronoi cell (cells SCUFF_ASPECT x longer along the travel), a random share of them kept, random size, inside the zone
        vc = N("ShaderNodeCombineXYZ", "scuff coords")
        L(math("MULTIPLY", u_in, SCUFF_CELLS_PER_IN, label="scuff cells per in along"), vc.inputs["X"])
        L(math("MULTIPLY", v_in, SCUFF_CELLS_PER_IN * SCUFF_ASPECT, label="scuff cells per in across"), vc.inputs["Y"])
        L(seed, vc.inputs["Z"])
        vo = N("ShaderNodeTexVoronoi", "scuff cells", voronoi_dimensions="3D", feature="F1")
        L(vc.outputs["Vector"], vo.inputs["Vector"])
        vo.inputs["Scale"].default_value = 1.0
        vcol = N("ShaderNodeSeparateColor", "scuff random")
        L(vo.outputs["Color"], vcol.inputs["Color"])
        kept = math("GREATER_THAN", vcol.outputs["Red"], math("SUBTRACT", 1.0, math("MULTIPLY", keep, SCUFF_SHARE, label="scuff share")), label="scuff kept")
        size = math("MULTIPLY", math("ADD", 0.45, vcol.outputs["Green"]), SCUFF_SIZE, label="scuff size")
        blob = N("ShaderNodeMapRange", "scuff blob", interpolation_type="SMOOTHSTEP")
        L(vo.outputs["Distance"], blob.inputs["Value"])
        L(math("MULTIPLY", size, 0.45), blob.inputs["From Min"])
        L(size, blob.inputs["From Max"])
        blob.inputs["To Min"].default_value, blob.inputs["To Max"].default_value = 1.0, 0.0
        zone = math("SUBTRACT", 1.0, ramp(math("ABSOLUTE", math("SUBTRACT", v_in, WEAR_CENTER + SCUFF_ZONE_OFFSET, label="scuff zone centre (in)")), 0.55 * SCUFF_ZONE, SCUFF_ZONE), label="scuff zone")
        scuff = math("MULTIPLY", math("MULTIPLY", blob.outputs["Result"], kept), math("MULTIPLY", zone, ramp(fine, 0.35, 0.65)), clamp=True, label="scuffs")
        mask = math("MAXIMUM", line, scuff, label="wear amount")          # (the render script's --wear-mask shows this)
        smooth = math("MAXIMUM", fringe, polish, label="polished")
        rough = math("MULTIPLY", rough, math("SUBTRACT", 1.0, math("MULTIPLY", smooth, 1.0 - WEAR_ROUGH_MULT, label="polish roughness cut")), label="roughness (polish)")
        rough = math("ADD", math("MULTIPLY", rough, math("SUBTRACT", 1.0, math("MULTIPLY", line, 0.25))), math("MULTIPLY", scuff, SCUFF_ROUGH_ADD, label="scuff roughness add"), clamp=True, label="roughness (wear)")
        bump_k = math("SUBTRACT", 1.0, math("MULTIPLY", math("MAXIMUM", mask, smooth), 0.8), label="bump keep")
        colour_k = math("MULTIPLY", math("SUBTRACT", 1.0, math("MULTIPLY", line, 1.0 - WEAR_LINE_TINT, label="line darkening")),
                        math("ADD", 1.0, math("ADD", math("MULTIPLY", scuff, SCUFF_LIGHTEN, label="scuff lighten"), math("MULTIPLY", fringe, 0.10, label="fringe lighten"))), label="tint")
        aniso = math("MULTIPLY", ANISOTROPY, math("SUBTRACT", 1.0, math("MULTIPLY", smooth, 1.0 - WEAR_ANISO_KEEP, label="polish anisotropy cut")), label="anisotropy (wear)")
    elif FLOOR_TRACK > 0:
        at = N("ShaderNodeAttribute", "rr_floor (object)", attribute_type="OBJECT", attribute_name="rr_floor")
        geo = N("ShaderNodeNewGeometry", "geometry")
        sn = N("ShaderNodeSeparateXYZ", "true normal")
        L(geo.outputs["True Normal"], sn.inputs[0])
        nz = math("MULTIPLY", sn.outputs["Z"], math("SUBTRACT", 1.0, math("MULTIPLY", geo.outputs["Backfacing"], 2.0)))    # gotchas: un-flip back-facing hits
        up = ramp(nz, 0.5, 0.7, "faces up")
        band = math("SUBTRACT", 1.0, ramp(math("ABSOLUTE", v_in), 0.4 * FLOOR_TRACK_HALF_WIDTH, 1.6 * FLOOR_TRACK_HALF_WIDTH), label="track band")
        tr = math("MULTIPLY", math("MULTIPLY", band, up), math("MULTIPLY", at.outputs["Fac"], FLOOR_TRACK), clamp=True, label="track amount")
        rough = math("MULTIPLY", rough, math("SUBTRACT", 1.0, math("MULTIPLY", tr, 1.0 - FLOOR_TRACK_ROUGH_MULT)), label="roughness (track)")
    colour_k = sheet_tone if colour_k is None else math("MULTIPLY", colour_k, sheet_tone, label="tint x sheet tone")
    bump = N("ShaderNodeBump", "grain bump")
    L(grain, bump.inputs["Height"])
    bump.inputs["Distance"].default_value = GRAIN_BUMP_DIST
    if bump_k is None:
        bump.inputs["Strength"].default_value = GRAIN_BUMP
    else:
        L(math("MULTIPLY", bump_k, GRAIN_BUMP, label="grain bump strength"), bump.inputs["Strength"])
    tg = N("ShaderNodeTangent", "tangent = UVMap U", direction_type="UV_MAP", uv_map="UVMap")
    bsdf = N("ShaderNodeBsdfPrincipled", "Principled BSDF")
    bsdf.inputs["Metallic"].default_value = 1.0
    bsdf.inputs["Base Color"].default_value = (*BASE_COLOR, 1)
    if colour_k is not None:
        mx = N("ShaderNodeMix", "tint colour", data_type="RGBA", blend_type="MULTIPLY")
        mx.inputs["Factor"].default_value = 1.0
        mx.inputs["A"].default_value = (*BASE_COLOR, 1)
        gy = N("ShaderNodeCombineColor", "grey")
        for k in ("Red", "Green", "Blue"):
            L(colour_k, gy.inputs[k])
        L(gy.outputs["Color"], mx.inputs["B"])
        L(mx.outputs["Result"], bsdf.inputs["Base Color"])
    L(rough, bsdf.inputs["Roughness"])
    if aniso is None:
        bsdf.inputs["Anisotropic"].default_value = ANISOTROPY
    else:
        L(aniso, bsdf.inputs["Anisotropic"])
    bsdf.inputs["Anisotropic Rotation"].default_value = 0.25       # the Principled highlight stretches ALONG its tangent: grooves along U need the tangent across U
    L(tg.outputs["Tangent"], bsdf.inputs["Tangent"])
    L(bump.outputs["Normal"], bsdf.inputs["Normal"])
    out = N("ShaderNodeOutputMaterial", "Material Output")
    L(bsdf.outputs["BSDF"], out.inputs["Surface"])
    m.diffuse_color = (*BASE_COLOR, 1.0)
    m.metallic, m.roughness = 1.0, ROUGHNESS
    m["kit_source"] = "brushed-steel-look bs_materials.py stainless(wear=%s)" % wear
    m["kit_version"] = KIT_VERSION
    m["kit_params"] = dict(base_color=list(BASE_COLOR), roughness=ROUGHNESS, grain_rough_var=GRAIN_ROUGH_VAR, anisotropy=ANISOTROPY, anisotropic_rotation=0.25,
                          grain_fine_per_in=list(GRAIN_FINE), grain_coarse_per_in=list(GRAIN_COARSE), grain_bump=GRAIN_BUMP, uv_scale=UV_SCALE, sheet_angle_deg=SHEET_ANGLE_DEG, sheet_tone=SHEET_TONE,
                          **(dict(wear={k: v for k, v in globals().items() if k.startswith(('WEAR_', 'SCUFF_')) and not isinstance(v, dict)}) if wear else dict(floor_track=FLOOR_TRACK)))
    return m


def params():
    return {k: (list(v) if isinstance(v, tuple) else v) for k, v in globals().items() if k.isupper() and k not in ("MAT", "MAT_WEAR")}
