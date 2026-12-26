# Recipe: reference video (a manufacturer's gameplay stream -> playfield-mapped, searchable record)
Status: proven. Proven on: Table B 2026-10-18 (physics) and 2026-10-21 (lamp check), steps 1-4; Table A
2026-10-22, steps 1-5 = first full catalog. Last verified: 2026-11-16 (TA index folder checked on disk).

## When to use
- At table start (SKILL.md pipeline, sources), with the manual and scans, not when a question comes up. Cheap to keep,
  slow to redo.
- It answers any question that has a place on the playfield: what a lamp does after an event, how fast a toy moves, how
  hard a shot is. A rules question is answered from the real machine (this footage) or the rulesheet, never from the
  emulator alone.

## What it produces
- One reference-video folder per table (an asset, not scratch): the stream, fixed crops, a homography per ~1.5 s, and a
  catalog: `INDEX.md` + machine-readable JSON + lookup / clip tools.
- On request: a 10-20 s clip (< 25 MB) + frame grabs answering one question.

## Inputs: collect first
- The longest clean overhead-cam stream with the display visible: manufacturer release stream, well-known streamers,
  designer streams, then long gameplay videos. Prefer 1080p60 (blink rates and fast balls need 60 fps).
- The table's playfield art and VPX item positions (inserts, flipper bats, slings, pops).

## Steps
1. **Find the source;** note the URL + stream-time offsets in the table's checkpoint.
2. **Fetch on the heavy-compute box** (`yt-dlp`, whole stream or `--download-sections`) into the table's reference-video
   folder under the work drive. Never in a trash or per-task dir.
3. **Crops:** the playfield strip and the display / score area as separate fixed pixel boxes per camera framing.
4. **Homography video -> playfield:** SIFT against the playfield art + RANSAC, one homography per ~1.5 s (stream cameras
   drift). Convert art px -> VPU from the art size. Done-check: project VPX flipper bats, slings and pops back into the
   video; they land on the real parts within ~0.2 in.
5. **Catalog (one pass, then reuse):**
   - display text index: OCR the display crop ~1/s -> timestamped text (reliable for big text; digits are noisy);
   - lamp timeline: per-frame brightness at every insert position -> on / blink rate / solid per lamp (reliable);
   - ball tracks: motion blobs vs a 60-frame median background, size-filtered, clutter masked (gaps under ramps, when
     stationary, at the plunger); drains from tracks + bonus screens; locks from display text;
   - toy / event markers: OPEN. Raw motion energy per toy region FAILED for almost every toy (bursts are lamp / flasher
     changes or the ball): needs masked lamps or a shape-change detector.
6. **Answering a question:** look up the index -> cut a clip with ffmpeg (display on top, 2x zoom of the relevant inserts
   / toy below, burned-in lamp numbers) + a few frame grabs. Check one marked frame by eye before trusting positions.

## Checks
- Step 4's reprojection gate, re-run whenever the camera framing changes.
- One marked frame checked by eye per answer.

## Traps
- Stream machines may be set up differently from spec (steeper pitch, raised difficulty): treat physics numbers as
  measurements, not settings; the owner decides.
- A reference-video copy left in a trash dir was nearly emptied: one permanent folder per table.

## Variants
- **Physics pass:** flipper shots + roll windows from ~35 min of play give slope, flipper strength and mech stroke times.
- **Lamp / rules check:** per-frame insert brightness finds a specific lamp sequence in minutes.

## Notes for the next table
- Build the catalog in the first pass; TB stopped at step 4 and had to come back.
