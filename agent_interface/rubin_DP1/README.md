# Current data locations

The data has moved to `/home/nvidia/Desktop/cuPhoton/data/inputs/imageanalysis/real-demo-ia-001/` and `/home/nvidia/Desktop/cuPhoton/data/outputs/imageanalysis/real-demo-ia-001/`. The original visit.fits filename is preserved. The old xscan directory is now outputs/xcans/. Images and cutouts are under outputs/images/, and counts.json is under the output dataset root. run_realbogus_demo.py has been updated to use these locations. The original documentation below describes how the supplied products were generated.

# Rubin DP1 real / bogus demo

One LSSTComCam detector from the public Rubin Data Preview 1, processed into figures and xScan stamps.

| | |
| --- | --- |
| Field | Extended Chandra Deep Field South |
| Visit | 2024112800105 (`CC_O_20241128_000105`) |
| Night | 2024-11-28 |
| Exposure | 30 s, filter `r_03` |
| Detector | R22_S11, the center chip, 4000 × 4072 pixels |
| Template | tract 5063, patch 11, r band |

The visit and the difference image share a pixel grid. The template shown beside the visit is `visit − difference`, which is the warped template Rubin subtracted. The deep coadd in `09_template_coadd.png` is the same patch before that warp, so it is not pixel-aligned with the visit.

## What the frame shows

Rubin found **718** objects on this visit.

- **465** are stationary. They are in the visit and in the template, and the difference at that position is under 3.5 times the noise. Stars and galaxies do not move between this template and a single 30-second visit.
- **221** still leave a residual. **23** of those are the red/blue pairs on bright stars. That pattern is a subtraction residual, not a moving star.
- **0** sources are bright in the visit and absent from the template. This chip has no clean mover.
- **3** satellite-trail regions. Rubin’s `STREAK` mask covers 936,638 pixels. The trails cross the chip. Their flux was interpolated out, so the difference looks quiet and the mask is the detection. These are bogus.
- **6** cosmic-ray spikes away from stars and trails, also bogus.

## Files to drop into a demo

`images/`

- `00_full_detector.png` — the whole chip: visit, template, difference
- `01_visit_template_difference.png` — a clean patch where the objects vanish
- `02_objects_on_visit.png` — yellow circles subtract away, orange still has a residual
- `04_stationary_object.png` — one object, gone in the difference
- `05_bright_star_residual.png` — red/blue pair on a real star
- `06_bogus_streaks.png` — satellite trails outlined on the visit
- `06b_streak_crossing.png` — a trail that is still visible in the template
- `07_bogus_cosmic_ray.png` — a cosmic-ray spike, circled
- `09_template_coadd.png` — the deep template coadd
- `10_xscan_stamps.png` — stamp-sized bogus leftovers
- `cutouts/` — the same 480-pixel window as FITS (`visit`, `template_on_visit`, `difference`)

`xscan/`

`search.npy`, `template.npy`, and `difference.npy` are stamp stacks shaped `(N, 96, 96)`, in nJy. `labels.npy` is 0 for every row. `metadata.json` says whether the row is a bright-star residual or a cosmic ray. These are teaching labels, not a trained xScan score. The satellite trails are too long for a 96-pixel stamp; use `06_bogus_streaks.png` for those.

`source-fits/`

Full single-extension-compressed Rubin exposures: `visit.fits`, `difference.fits`, and `template.fits`. About 280 MB.

## Rerun

```bash
python run_realbogus_demo.py
```

The script reads `source-fits/` and rewrites `images/`, `xscan/`, and `counts.json`.

Data citation: NSF-DOE Vera C. Rubin Observatory, Legacy Survey of Space and Time Data Preview 1.
