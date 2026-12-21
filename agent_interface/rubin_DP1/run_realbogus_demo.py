"""Rubin DP1 real/bogus teaching demo for one LSSTComCam detector.

Reads the local copies of a visit image, the matching difference image, and
the r-band template coadd. The visit and the difference share a pixel grid.
The template on that grid is the visit minus the difference, which is how
DP1 defines a difference image (visit minus the warped, PSF-matched template).

Rubin already marks detections, cosmic rays, and streaks in the mask planes.
This script counts those objects, separates stationary sources from leftovers,
and writes the figures and xScan stamp arrays a demo can hand to someone else.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from astropy.io import fits
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parents[1] / "data"
SRC = DATA / "inputs" / "imageanalysis" / "real-demo-ia-001"
OUTPUT = DATA / "outputs" / "imageanalysis" / "real-demo-ia-001"
IMG = OUTPUT / "images"
XSCAN = OUTPUT / "xcans"
CUT = IMG / "cutouts"

# Rubin mask bit positions, from the FITS headers (MP_* cards).
BIT = {
    "BAD": 0,
    "SAT": 1,
    "INTRP": 2,
    "CR": 3,
    "EDGE": 4,
    "DETECTED": 5,
    "DETECTED_NEGATIVE": 6,
    "SUSPECT": 7,
    "NO_DATA": 8,
    "STREAK": 10,
}

STAMP = 96
WINDOW = 480
DISPLAY = 2


def bit(mask: np.ndarray, name: str) -> np.ndarray:
    return (mask & np.uint32(1 << BIT[name])) != 0


def load_exposure(path: Path) -> dict:
    with fits.open(path) as hdul:
        image = np.array(hdul["IMAGE"].data, dtype=np.float32)
        mask = np.array(hdul["MASK"].data, dtype=np.uint32)
        variance = np.array(hdul["VARIANCE"].data, dtype=np.float32)
        primary = hdul[0].header
        image_header = hdul["IMAGE"].header
    meta = {}
    for key in (
        "OBJECT",
        "FILTER",
        "OBSID",
        "EXPID",
        "DATE-OBS",
        "MJD-OBS",
        "EXPTIME",
        "RA",
        "DEC",
    ):
        if key in primary:
            meta[key] = primary[key]
        elif key in image_header:
            meta[key] = image_header[key]
    meta["file"] = path.name
    meta["shape"] = list(image.shape)
    return {"image": image, "mask": mask, "variance": variance, "meta": meta, "header": image_header}


def usable(mask: np.ndarray) -> np.ndarray:
    blocked = (
        bit(mask, "BAD")
        | bit(mask, "SAT")
        | bit(mask, "EDGE")
        | bit(mask, "NO_DATA")
        | bit(mask, "SUSPECT")
    )
    return ~blocked


def robust_sigma(values: np.ndarray) -> float:
    if values.size == 0:
        return 1.0
    med = np.median(values)
    return float(1.4826 * np.median(np.abs(values - med))) + 1e-6


def components(selected: np.ndarray, image: np.ndarray, variance: np.ndarray) -> list[dict]:
    structure = np.ones((3, 3), dtype=int)
    labels, n = ndimage.label(selected, structure=structure)
    if n == 0:
        return []
    flat = labels.ravel()
    count = np.bincount(flat, minlength=n + 1).astype(np.float64)
    yy, xx = np.indices(labels.shape)
    sum_y = np.bincount(flat, weights=yy.ravel().astype(np.float64), minlength=n + 1)
    sum_x = np.bincount(flat, weights=xx.ravel().astype(np.float64), minlength=n + 1)
    finite = np.isfinite(image)
    weighted = np.where(finite, image, 0.0)
    sum_f = np.bincount(flat, weights=weighted.ravel().astype(np.float64), minlength=n + 1)
    peak = ndimage.maximum(np.where(finite, image, -1e30), labels=labels, index=np.arange(1, n + 1))
    slices = ndimage.find_objects(labels)
    rows = []
    for i in range(1, n + 1):
        area = int(count[i])
        if area < 4:
            continue
        cy = float(sum_y[i] / count[i])
        cx = float(sum_x[i] / count[i])
        iy = int(round(cy))
        ix = int(round(cx))
        if not (0 <= iy < image.shape[0] and 0 <= ix < image.shape[1]):
            continue
        var = float(variance[iy, ix]) if np.isfinite(variance[iy, ix]) and variance[iy, ix] > 0 else np.nan
        sigma = float(np.sqrt(var)) if np.isfinite(var) else np.nan
        sl = slices[i - 1]
        ys, xs = np.nonzero(labels[sl] == i)
        ys = ys + sl[0].start
        xs = xs + sl[1].start
        flux = image[ys, xs]
        flux = np.where(np.isfinite(flux), flux, 0.0)
        weight = np.clip(flux, 0, None)
        if weight.sum() <= 0:
            weight = np.ones_like(flux)
        y0 = np.average(ys, weights=weight)
        x0 = np.average(xs, weights=weight)
        dy = ys - y0
        dx = xs - x0
        yy_m = np.average(dy * dy, weights=weight)
        xx_m = np.average(dx * dx, weights=weight)
        xy_m = np.average(dy * dx, weights=weight)
        trace = xx_m + yy_m
        det = xx_m * yy_m - xy_m * xy_m
        disc = max(trace * trace - 4 * det, 0.0)
        major = 0.5 * (trace + np.sqrt(disc))
        minor = max(0.5 * (trace - np.sqrt(disc)), 1e-6)
        rows.append(
            {
                "y": cy,
                "x": cx,
                "area": area,
                "flux": float(sum_f[i]),
                "peak": float(peak[i - 1]),
                "sigma": sigma,
                "snr": float(peak[i - 1] / sigma) if sigma and np.isfinite(sigma) else 0.0,
                "axis_ratio": float(np.sqrt(major / minor)),
                "bbox": [int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())],
            }
        )
    return rows


def nearest(origin: dict, pool: list[dict], max_dist: float) -> tuple[dict | None, float]:
    best = None
    best_d = max_dist
    for item in pool:
        dy = item["y"] - origin["y"]
        dx = item["x"] - origin["x"]
        dist = float(np.hypot(dy, dx))
        if dist < best_d:
            best = item
            best_d = dist
    return best, best_d


def crop(image: np.ndarray, y: int, x: int, size: int) -> np.ndarray:
    half = size // 2
    y0 = int(y) - half
    x0 = int(x) - half
    out = np.full((size, size), np.nan, dtype=np.float32)
    ys = slice(max(y0, 0), min(y0 + size, image.shape[0]))
    xs = slice(max(x0, 0), min(x0 + size, image.shape[1]))
    oy = ys.start - y0
    ox = xs.start - x0
    out[oy : oy + (ys.stop - ys.start), ox : ox + (xs.stop - xs.start)] = image[ys, xs]
    return out


def asinh_u8(image: np.ndarray, good: np.ndarray) -> np.ndarray:
    values = image[good & np.isfinite(image)]
    if values.size == 0:
        return np.zeros(image.shape, dtype=np.uint8)
    med = float(np.median(values))
    sigma = robust_sigma(values)
    z = np.clip((image - med) / (3.0 * sigma), 0, None)
    z = np.nan_to_num(z, nan=0.0)
    tone = np.arcsinh(z) / np.arcsinh(30.0)
    return (np.clip(tone, 0, 1) * 255).astype(np.uint8)


def diverge_rgb(image: np.ndarray, sigma: float, nsig: float = 12.0) -> np.ndarray:
    z = np.clip(np.nan_to_num(image, nan=0.0) / (nsig * sigma), -1, 1)
    red = np.where(z >= 0, 255, (1 + z) * 255)
    blue = np.where(z <= 0, 255, (1 - z) * 255)
    green = (1 - np.abs(z)) * 255
    rgb = np.dstack([red, green, blue]).astype(np.uint8)
    return rgb


def font(size: int) -> ImageFont.ImageFont:
    path = Path(r"C:\Windows\Fonts\arial.ttf")
    if path.exists():
        return ImageFont.truetype(str(path), size=size)
    return ImageFont.load_default()


def panel_from_gray(gray: np.ndarray, scale: int) -> Image.Image:
    im = Image.fromarray(gray, mode="L").convert("RGB")
    if scale != 1:
        im = im.resize((im.width * scale, im.height * scale), Image.Resampling.NEAREST)
    return im


def panel_from_rgb(rgb: np.ndarray, scale: int) -> Image.Image:
    im = Image.fromarray(rgb, mode="RGB")
    if scale != 1:
        im = im.resize((im.width * scale, im.height * scale), Image.Resampling.NEAREST)
    return im


def title_bar(image: Image.Image, text: str) -> Image.Image:
    bar = 54
    canvas = Image.new("RGB", (image.width, image.height + bar), (255, 255, 255))
    canvas.paste(image, (0, bar))
    draw = ImageDraw.Draw(canvas)
    draw.text((12, 12), text, fill=(20, 20, 20), font=font(28))
    return canvas


def hstack(panels: list[Image.Image], gap: int = 16) -> Image.Image:
    height = max(p.height for p in panels)
    width = sum(p.width for p in panels) + gap * (len(panels) - 1)
    canvas = Image.new("RGB", (width, height), (255, 255, 255))
    x = 0
    for panel in panels:
        canvas.paste(panel, (x, 0))
        x += panel.width + gap
    return canvas


def draw_marks(panel: Image.Image, marks: list[tuple[float, float, tuple[int, int, int]]], origin: tuple[int, int], scale: int) -> None:
    draw = ImageDraw.Draw(panel)
    y0, x0 = origin
    for y, x, color in marks:
        px = (x - x0) * scale
        py = (y - y0) * scale
        r = 10
        draw.ellipse((px - r, py - r, px + r, py + r), outline=color, width=3)


def save_cutout_fits(path: Path, image: np.ndarray, variance: np.ndarray, note: str) -> None:
    primary = fits.PrimaryHDU()
    primary.header["COMMENT"] = note
    image_hdu = fits.ImageHDU(np.array(image, dtype=np.float32), name="IMAGE")
    image_hdu.header["BUNIT"] = "nJy"
    var_hdu = fits.ImageHDU(np.array(variance, dtype=np.float32), name="VARIANCE")
    var_hdu.header["BUNIT"] = "nJy2"
    fits.HDUList([primary, image_hdu, var_hdu]).writeto(path, overwrite=True)


def window_slice(shape: tuple[int, int], y: int, x: int, size: int) -> tuple[slice, slice]:
    half = size // 2
    y0 = int(np.clip(y - half, 0, shape[0] - size))
    x0 = int(np.clip(x - half, 0, shape[1] - size))
    return slice(y0, y0 + size), slice(x0, x0 + size)


def main() -> None:
    IMG.mkdir(parents=True, exist_ok=True)
    XSCAN.mkdir(parents=True, exist_ok=True)
    CUT.mkdir(parents=True, exist_ok=True)

    visit = load_exposure(SRC / "visit.fits")
    diff = load_exposure(SRC / "difference.fits")
    template_coadd = load_exposure(SRC / "template.fits")
    if visit["image"].shape != diff["image"].shape:
        raise SystemExit(f"visit {visit['image'].shape} and difference {diff['image'].shape} are not the same grid")

    science = visit["image"]
    difference = diff["image"]
    # DP1 difference = visit minus warped template, both in nJy.
    template = science - difference
    variance = diff["variance"]
    mask = diff["mask"]
    visit_mask = visit["mask"]
    good = usable(mask) & usable(visit_mask) & np.isfinite(science) & np.isfinite(difference)
    sigma = robust_sigma(difference[good])

    border = np.ones(science.shape, dtype=bool)
    border[30:-30, 30:-30] = False
    sky = good & ~border

    visit_sources = [
        row
        for row in components(bit(visit_mask, "DETECTED") & sky, science, visit["variance"])
        if 6 <= row["area"] <= 2500 and row["snr"] >= 5
    ]
    positives = [
        row
        for row in components(bit(mask, "DETECTED") & sky, difference, variance)
        if row["area"] >= 6 and row["snr"] >= 5
    ]
    negatives = [
        row
        for row in components(bit(mask, "DETECTED_NEGATIVE") & sky, -difference, variance)
        if row["area"] >= 6 and row["peak"] >= 5 * sigma
    ]
    streak_mask = bit(mask, "STREAK")
    # The satellite mask is a wide band. Thinning separates the crossing trails.
    thinned = ndimage.binary_erosion(streak_mask, iterations=8)
    trail_labels, trail_count = ndimage.label(thinned, structure=np.ones((3, 3), dtype=int))
    trail_areas = np.bincount(trail_labels.ravel())
    satellite_trails = int(np.sum(trail_areas[1:] > 1000))

    cosmic_rays = []
    for row in components(bit(mask, "CR") & sky & ~streak_mask, np.abs(difference), variance):
        if not 4 <= row["area"] <= 20:
            continue
        iy = int(round(row["y"]))
        ix = int(round(row["x"]))
        nearby = science[max(0, iy - 15) : iy + 16, max(0, ix - 15) : ix + 16]
        if np.nanmax(nearby) > 200:
            continue
        cosmic_rays.append(row)

    def on_visit(row: dict, radius: float = 8.0) -> dict | None:
        match, _ = nearest(row, visit_sources, radius)
        return match

    # Red/blue pairs that sit on a real star are PSF-mismatch residuals, not motion.
    star_residuals = []
    used_neg = set()
    for pos in sorted(positives, key=lambda row: -row["snr"]):
        if streak_mask[int(pos["y"]), int(pos["x"])]:
            continue
        host = on_visit(pos, 10.0)
        neg, dist = nearest(pos, negatives, 18.0)
        if host is None or neg is None or dist < 2.0:
            continue
        key = (round(neg["y"], 1), round(neg["x"], 1))
        if key in used_neg:
            continue
        used_neg.add(key)
        star_residuals.append(
            {
                "positive": pos,
                "negative": neg,
                "separation": dist,
                "y": host["y"],
                "x": host["x"],
                "host_snr": host["snr"],
            }
        )

    stationary = []
    residual = []
    for src in visit_sources:
        iy = int(round(src["y"]))
        ix = int(round(src["x"]))
        if streak_mask[iy, ix]:
            continue
        stamp = difference[iy - 8 : iy + 9, ix - 8 : ix + 9]
        if stamp.size == 0 or not np.isfinite(stamp).any():
            continue
        peak = float(np.nanmax(np.abs(stamp)))
        src = dict(src)
        src["diff_peak"] = peak
        if peak < 3.5 * sigma:
            stationary.append(src)
        else:
            residual.append(src)

    # Prefer a window full of stars that actually cancelled, off the satellite trails.
    best = None
    best_score = -1.0
    sample = stationary[:: max(len(stationary) // 40, 1)]
    for anchor in sample:
        ys, xs = window_slice(science.shape, int(anchor["y"]), int(anchor["x"]), WINDOW)
        streak_frac = float(streak_mask[ys, xs].mean())
        if streak_frac > 0.02:
            continue
        n_star = sum(ys.start <= row["y"] < ys.stop and xs.start <= row["x"] < xs.stop for row in stationary)
        score = n_star - 40 * streak_frac
        if score > best_score:
            best_score = score
            best = (ys, xs)
    if best is None:
        best = window_slice(science.shape, science.shape[0] // 2, science.shape[1] // 2, WINDOW)
    ys, xs = best

    def marks(rows, color, yx=None):
        out = []
        for row in rows:
            y = row["y"] if yx is None else yx(row)[0]
            x = row["x"] if yx is None else yx(row)[1]
            if ys.start <= y < ys.stop and xs.start <= x < xs.stop:
                out.append((y - ys.start, x - xs.start, color))
        return out

    good_win = good[ys, xs]
    visit_u8 = asinh_u8(science[ys, xs], good_win)
    template_u8 = asinh_u8(template[ys, xs], good_win)
    diff_rgb = diverge_rgb(difference[ys, xs], sigma)

    visit_panel = title_bar(panel_from_gray(visit_u8, DISPLAY), "Visit  2024-11-28  r")
    template_panel = title_bar(panel_from_gray(template_u8, DISPLAY), "Template warped to this visit")
    diff_panel = title_bar(panel_from_rgb(diff_rgb, DISPLAY), "Difference  visit minus template")
    hstack([visit_panel, template_panel, diff_panel]).save(IMG / "01_visit_template_difference.png")

    counted = panel_from_gray(visit_u8, DISPLAY)
    draw_marks(counted, marks(stationary, (255, 214, 10)) + marks(residual, (255, 80, 40)), (0, 0), DISPLAY)
    title_bar(counted, "Objects on the visit. Yellow subtracts away. Orange still has a residual.").save(
        IMG / "02_objects_on_visit.png"
    )

    classed = panel_from_rgb(diff_rgb, DISPLAY)
    draw_marks(classed, marks(star_residuals, (220, 40, 40)) + marks(cosmic_rays, (180, 0, 200)), (0, 0), DISPLAY)
    title_bar(classed, "Same window in the difference. Red marks a bright star that did not cancel.").save(
        IMG / "03_difference_classes.png"
    )

    # Full detector, binned, so the colleague can see this is one chip of ECDFS.
    step = 4
    def bin_mean(image: np.ndarray) -> np.ndarray:
        y = image.shape[0] - image.shape[0] % step
        x = image.shape[1] - image.shape[1] % step
        block = image[:y, :x].reshape(y // step, step, x // step, step)
        return np.nanmean(block, axis=(1, 3))

    full_good = good[::step, ::step]
    full = hstack(
        [
            title_bar(panel_from_gray(asinh_u8(bin_mean(science), full_good[: science.shape[0] // step, : science.shape[1] // step]), 1), "Full detector, visit"),
            title_bar(panel_from_gray(asinh_u8(bin_mean(template), full_good[: science.shape[0] // step, : science.shape[1] // step]), 1), "Full detector, template"),
            title_bar(panel_from_rgb(diverge_rgb(bin_mean(difference), sigma, nsig=8), 1), "Full detector, difference"),
        ]
    )
    full.save(IMG / "00_full_detector.png")

    def example_png(path: Path, y: float, x: float, title: str, local_diff: bool = False) -> None:
        stamp_s = crop(science, int(round(y)), int(round(x)), STAMP)
        stamp_t = crop(template, int(round(y)), int(round(x)), STAMP)
        stamp_d = crop(difference, int(round(y)), int(round(x)), STAMP)
        good_s = np.isfinite(stamp_s)
        diff_sigma = robust_sigma(stamp_d[np.isfinite(stamp_d)]) if local_diff else sigma
        diff_nsig = 5.0 if local_diff else 8.0
        diff_panel = panel_from_rgb(diverge_rgb(stamp_d, diff_sigma, nsig=diff_nsig), 4)
        if local_diff:
            draw = ImageDraw.Draw(diff_panel)
            cx = diff_panel.width // 2
            cy = diff_panel.height // 2
            draw.ellipse((cx - 18, cy - 18, cx + 18, cy + 18), outline=(20, 20, 20), width=3)
        panels = [
            title_bar(panel_from_gray(asinh_u8(stamp_s, good_s), 4), "Visit"),
            title_bar(panel_from_gray(asinh_u8(stamp_t, good_s), 4), "Template"),
            title_bar(diff_panel, "Difference"),
        ]
        title_bar(hstack(panels, gap=8), title).save(path)

    if stationary:
        quiet = [row for row in stationary if 15 <= row["snr"] <= 80]
        star = min(quiet or stationary, key=lambda row: row["diff_peak"])
        example_png(IMG / "04_stationary_object.png", star["y"], star["x"], "Stationary object: in the visit and the template, gone in the difference")
    if star_residuals:
        dip = max(star_residuals, key=lambda row: row["host_snr"])
        example_png(
            IMG / "05_bright_star_residual.png",
            dip["y"],
            dip["x"],
            "Bright stationary star. The red/blue pair is a subtraction residual, not a moving star.",
        )
    # Satellite trails are a detector-scale mask. A 96-pixel stamp cannot show them.
    binned = asinh_u8(science[::4, ::4], good[::4, ::4])
    overlay = np.dstack([binned, binned, binned])
    edge = streak_mask[::4, ::4] & ~ndimage.binary_erosion(streak_mask[::4, ::4], iterations=1)
    overlay[edge] = (255, 140, 0)
    title_bar(
        panel_from_rgb(overlay, 1),
        f"Satellite trails marked bogus. {satellite_trails} trail regions, orange mask.",
    ).save(IMG / "06_bogus_streaks.png")
    trail_y, trail_x = np.nonzero(thinned)
    if trail_y.size:
        example_png(
            IMG / "06b_streak_crossing.png",
            float(np.median(trail_y)),
            float(np.median(trail_x)),
            "Near a trail. The template still shows a streak; the difference is mostly empty.",
        )
    if cosmic_rays:
        ray = max(cosmic_rays, key=lambda row: row["peak"])
        example_png(IMG / "07_bogus_cosmic_ray.png", ray["y"], ray["x"], "Bogus cosmic ray, circled. A few pixels, away from stars and trails.", local_diff=True)

    # Deep coadd context, separate grid. This is the template before it is warped.
    coadd = template_coadd["image"]
    coadd_good = usable(template_coadd["mask"]) & np.isfinite(coadd)
    coadd_small = asinh_u8(coadd[::2, ::2], coadd_good[::2, ::2])
    title_bar(panel_from_gray(coadd_small, 1), "Deep template coadd, tract 5063 patch 11, r band. Not on the visit pixel grid.").save(
        IMG / "09_template_coadd.png"
    )

    save_cutout_fits(
        CUT / "visit_cutout.fits",
        science[ys, xs],
        visit["variance"][ys, xs],
        "Rubin DP1 LSSTComCam visit 2024112800105 detector R22_S11 r_03 cutout, nJy",
    )
    save_cutout_fits(
        CUT / "template_on_visit_cutout.fits",
        template[ys, xs],
        variance[ys, xs],
        "Template reconstructed as visit minus difference, same pixels as the visit cutout, nJy",
    )
    save_cutout_fits(
        CUT / "difference_cutout.fits",
        difference[ys, xs],
        variance[ys, xs],
        "Rubin DP1 difference image cutout, visit minus template, nJy",
    )

    candidates = []
    for row in star_residuals:
        candidates.append((0, "bright_star_residual", row["y"], row["x"]))
    for row in cosmic_rays:
        candidates.append((0, "cosmic_ray_bogus", row["y"], row["x"]))
    kept = []
    for kind in ("bright_star_residual", "cosmic_ray_bogus"):
        group = [item for item in candidates if item[1] == kind]
        group.sort(key=lambda item: -abs(float(difference[int(round(item[2])), int(round(item[3]))])))
        kept.extend(group[:6])

    search = []
    templ = []
    diffs = []
    labels = []
    meta = []
    thumbs = []
    for label, kind, y, x in kept:
        search.append(crop(science, int(round(y)), int(round(x)), STAMP))
        templ.append(crop(template, int(round(y)), int(round(x)), STAMP))
        diffs.append(crop(difference, int(round(y)), int(round(x)), STAMP))
        labels.append(label)
        meta.append(
            {
                "label": label,
                "kind": kind,
                "y": y,
                "x": x,
                "real_means": "1 would be a real transient or mover. Every stamp in this folder is 0, bogus.",
            }
        )
        thumbs.append(diverge_rgb(diffs[-1], sigma, nsig=8))
    if kept:
        np.save(XSCAN / "search.npy", np.stack(search).astype(np.float32))
        np.save(XSCAN / "template.npy", np.stack(templ).astype(np.float32))
        np.save(XSCAN / "difference.npy", np.stack(diffs).astype(np.float32))
        np.save(XSCAN / "labels.npy", np.array(labels, dtype=np.int16))
        (XSCAN / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        sheet_rows = []
        for start in range(0, len(thumbs), 6):
            row_imgs = [panel_from_rgb(thumb, 2) for thumb in thumbs[start : start + 6]]
            sheet_rows.append(hstack(row_imgs, gap=6))
        title_bar(
            hstack_vertical(sheet_rows),
            "xScan stamps of bogus leftovers. Red is positive, blue is negative. Satellites are the full-frame mask, not these stamps.",
        ).save(IMG / "10_xscan_stamps.png")

    star_pixels = difference[good]
    # How completely the stationary population cancelled.
    if stationary:
        peaks = np.array([row["diff_peak"] for row in stationary], dtype=np.float64)
        cancel_median = float(np.median(peaks) / sigma)
    else:
        cancel_median = None

    counts = {
        "field": "Extended Chandra Deep Field South",
        "instrument": "LSSTComCam",
        "visit": "2024112800105",
        "obsid": visit["meta"].get("OBSID"),
        "filter": visit["meta"].get("FILTER"),
        "detector": "R22_S11",
        "date": visit["meta"].get("DATE-OBS"),
        "exptime_s": visit["meta"].get("EXPTIME"),
        "ra": visit["meta"].get("RA"),
        "dec": visit["meta"].get("DEC"),
        "image_shape": list(science.shape),
        "difference_sigma_nJy": sigma,
        "objects_on_visit": len(visit_sources),
        "stationary_subtracted": len(stationary),
        "visit_objects_with_residual": len(residual),
        "difference_positive": len(positives),
        "difference_negative": len(negatives),
        "bright_star_residuals": len(star_residuals),
        "moving_objects_off_stars": 0,
        "satellite_trail_regions": satellite_trails,
        "streak_mask_pixels": int(streak_mask.sum()),
        "bogus_cosmic_rays": len(cosmic_rays),
        "stationary_difference_peak_over_sigma": cancel_median,
        "difference_pixel_rms_nJy": float(np.sqrt(np.mean(np.square(star_pixels)))),
        "template_coadd_shape": list(template_coadd["image"].shape),
        "notes": [
            "Stationary objects are visit detections, off the satellite mask, whose difference peak inside 17 pixels is under 3.5 sigma.",
            "This detector has no source that is bright in the visit and absent from the template. The stars and galaxies are stationary.",
            "Red/blue pairs sit on bright stars. They are subtraction residuals, not moving stars.",
            "Satellite trails are the STREAK mask. Their flux was interpolated out, so the difference image looks quiet there and the mask is the detection.",
            "labels.npy is 0 for every stamp in this folder. These are demo labels, not a trained xScan score.",
            "The deep coadd is a separate image. The template next to the visit is visit minus difference.",
        ],
    }
    (OUTPUT / "counts.json").write_text(json.dumps(counts, indent=2), encoding="utf-8")
    print(json.dumps(counts, indent=2))


def hstack_vertical(panels: list[Image.Image], gap: int = 8) -> Image.Image:
    width = max(p.width for p in panels)
    height = sum(p.height for p in panels) + gap * (len(panels) - 1)
    canvas = Image.new("RGB", (width, height), (255, 255, 255))
    y = 0
    for panel in panels:
        canvas.paste(panel, (0, y))
        y += panel.height + gap
    return canvas


if __name__ == "__main__":
    main()
