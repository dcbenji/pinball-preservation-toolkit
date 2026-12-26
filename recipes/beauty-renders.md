# Recipe: beauty renders (table / cabinet scene -> Cycles stills, fast viewport grabs, orbit video)
Status: proven. Proven on: Table E cabinet stills 2026-11-06; DLSS viewport grabs 2026-11-12; orbit video 2026-11-13
(experiment). Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- Gallery stills, check shots and short orbit videos of a table or cabinet scene. Not a part recipe and not bake QA.
- **Budget: no beauty still should take more than a couple of minutes on a modern GPU.** Treat a longer render as a
  misconfiguration until proven otherwise (Table E v5 shots took 20-100 min each because they rendered on the CPU).

## What it produces
- Final stills by F12 / `-b` Cycles on the GPU; quick shots as screenshots of a live Rendered viewport with the DLSS
  denoiser; optional orbit video joined from viewport grabs.

## Steps
### 1. GPU setup: required in every render script
Set all four in the script. A blend's saved device is often CPU, and `-b` uses it:
```python
p = bpy.context.preferences.addons['cycles'].preferences
p.compute_device_type = 'OPTIX'          # RTX; 'CUDA' only as fallback
p.get_devices()
for d in p.devices: d.use = (d.type == 'OPTIX')
sc.cycles.device = 'GPU'                 # without this Cycles stays on CPU even with OPTIX devices enabled
```
- **Denoise on the GPU too:** `sc.cycles.denoiser = 'OPTIX'`, or OIDN with `sc.cycles.denoising_use_gpu = True`. The CPU OIDN pass alone costs minutes at 4K.
- **Keep the device setup independent of other flags.** TE bug: the OPTIX block was the `else:` of `if '--no-denoise'` instead of `if '--cpu'`, and `cycles.device` was never set, so every shot ran on CPU.
- **Fail loudly:** log the device, the enabled device names and the denoiser in the per-shot log line. Assert at least one enabled GPU device unless `--cpu` was given.
- **Watch it:** during the first shot, `nvidia-smi` should show high GPU util. If GPU is at 0% while Blender uses hundreds of % CPU, it's on the CPU: kill it by exact PID and fix the script.

### 2. Settings that keep stills fast
- Use adaptive sampling. 128-256 spp plus the GPU denoiser is plenty for gallery stills.
- Keep `persistent_data` on when rendering many cameras in one process.
- Don't use a CPU-thread pin like `cpus=0-7` plus nice 15 on the render job. It only matters, and only hurts, when the job fell back to CPU.
- Use a timeout per shot (the TE wrapper uses 2400 s) as a backstop, not as a budget. A shot that needs more than about 5 min means something is wrong.

## Variants
### Fast path: DLSS viewport grabs (render-pc, Blender 5.3)
Seconds per shot instead of minutes. Use for check shots and quick beauty shots; keep the F12 path above for final gallery stills.
- **What it is:** Blender 5.3's DLSS Ray Reconstruction denoiser. It is **viewport-only** (`scene.cycles.preview_denoiser = 'DLSS'`, `preview_denoising_upscale_quality = 'NONE'`); `cycles.denoiser` for F12 / `-b` renders still offers only OptiX and OIDN. So a shot is a screenshot of a live GUI viewport in Rendered mode.
- **Where it works:** render-pc only so far (RTX 4070, driver 595.99.02, `/usr/local/blender-5.3.0-linux-x64`). Needs an RTX card; never the Mac.
- **Launch from the Blender folder or DLSS silently stays off:** `cd /usr/local/blender-5.3.0-linux-x64 && DISPLAY=:0 blender -p 1920 0 3840 2160 <blend> --python <script>`. Linux Blender does not ship the DLSS library; `libnvidia-ngx-dlssd.so.310.9.16` (NVIDIA DLSS SDK, github.com/NVIDIA/DLSS `lib/Linux_x86_64/rel/`) sits in that folder and NVIDIA's runtime only scans the current working directory for it. On a new box: copy that file into the Blender folder.
- **Confirm it engaged:** run once with `--debug-cycles --log cycles --log-level trace`; the render stats must say `Denoiser: Use: True`. `Use: False` plus grainy grabs means the library was not found. Selecting DLSS raises no error either way.
- **Script:** `tools/vlm/dlss_viewport_shots.py` (also at `render-pc:~/blender-render/dlss_test/`). Env: `TAG`, `SPP` (64 is enough), `VIEWS` (json list of `[name, target, eye, lens]`, target/eye in table-length units from the Playfield bbox centre), `FIRST` / `WAITS` (seconds after load / after each camera move), `HIDE` (collections hidden in the viewport, default `F` = flashers), `DN` (`OPENIMAGEDENOISE` for a comparison). It maximises the 3D view, sets OPTIX + GPU, turns film transparency off, grabs with `bpy.ops.screen.screenshot`, quits, and never saves the blend. Output `~/blender-render/dlss_test/out/<TAG>_<view>_<NN>s.png` at 3840x2123.
- **Rules that still apply:** take `~/blender-render/.vlm_render.lock.d` first; one Blender on the GPU; the window opens on render-pc's 4K monitor (DP-0), so the desktop session must be logged in.
- **Timing (TableE-VLM.blend, 4K, 64 spp):** clean about 1 s after a camera move, settled by 5-8 s; first view about 12 s including scene load. OIDN in the same viewport needs 15-30 s and is softer.
- **Driver gate: DLSS needs the 595 driver.** render-pc was upgraded 580 -> 595.99 for it (2026-11-12). On 580.178 Blender never calls NGX: no NGX log lines, `Denoiser: Use: False`, raw noise. The same script on render-pc gives `Use: True`.
- **Traps:** `screenshot_area` crops the wrong region on the two-monitor desktop (returns blank checker), use `screenshot`. The first GPU run after a driver or Blender change recompiles OptiX kernels: about 90 s of blank grey grabs. Grab size is capped at the monitor. DLSS is temporal and can smear or invent fine detail, so re-render anything suspicious the normal way before acting on it. A VLM bake scene shows every light collection at once (all inserts + GI) and its bake world as the backdrop; set those per shot.

### Orbit video from the same trick (experiment, 2026-11-13)
- `tools/vlm/dlss_viewport_orbit.py` steps the viewport camera along an arc and grabs one screenshot per step, once per value in `WAITS` (seconds allowed per frame); ffmpeg joins the PNGs (`-framerate 30 -i f_%04d.png -c:v libx264 -crf 16 -pix_fmt yuv420p`). Env: `FRAMES`, `WAITS`, `A0`/`A1` degrees (0 = player end), `RADIUS`/`HEIGHT` in table lengths, `LENS`. Window `-p 1920 0 1280 720` gives exact 1280x720 frames. Output `~/blender-render/dlss_test/vid/<TAG>/w<ms>/`.
- Table E, 720p: 150 frames (5 s of video) took 38 s at 0.25 s per frame and 75 s at 0.5 s. Against a 1.0 s per frame pass, 0.4 s scored SSIM 0.994 and 0.15 s scored 0.976 with one glitched frame, so 0.25-0.5 s is the useful range. Stills from consecutive frames look consistent; motion shimmer was not yet judged by the user.
- **Close-ups with depth of field:** set `FSTOP` (and `TARGET=x,y,z` offsets from the table centre in table lengths; `HEIGHT` is then above the target). The script adds a temporary camera, because viewport DOF only exists in camera view, focused on the target. Table E 2026-11-13: `LENS=60 FSTOP=2.8 RADIUS=0.26 HEIGHT=0.12`, 0.5 s per frame. Sharp subject looks good; **the out-of-focus areas keep visible grain** (also at 1.5 s per frame with `SPP=64`), so try a higher `SPP` with a longer wait, or a larger f-number. Keep the arc inside the cabinet walls (table half-width is about 0.22 table lengths).
- Good framing for a whole-table orbit: `RADIUS=0.72 HEIGHT=0.40 LENS=35`, arc -70..70.

## Checks
- The per-shot log line names the device, the enabled GPU device names and the denoiser; `nvidia-smi` shows high GPU
  use during the first shot.
- DLSS grabs: the render stats say `Denoiser: Use: True`; re-render anything suspicious the normal way before acting on it.

## Notes for the next table
- OPEN: The user has not judged motion shimmer in the orbit video; out-of-focus areas keep grain with depth of field.
