"""Read-only previews of FITS observations in the configured local folder."""
from pathlib import Path
import hashlib
import io
import os
import threading
import data_store
import numpy as np
from astropy.io import fits
from PIL import Image

ROOT = Path(os.environ['CUPHOTON_IMAGES_DIR']) if os.environ.get('CUPHOTON_IMAGES_DIR') else None
LOCK = threading.Lock()
CACHE = {}
PLANES = ('IMAGE', 'MASK', 'VARIANCE')

def sources():
    if ROOT is None:
        return {d['id']:data_store.input_path(d,'original') for d in data_store.datasets() if d['kind']=='observation'}
    if not ROOT.is_dir():
        return {}
    return {hashlib.sha256(p.name.encode()).hexdigest()[:24]: p for p in sorted(ROOT.glob('*.fits'))
            if p.is_file() and p.resolve().parent == ROOT.resolve()}

def source(key):
    p = sources().get(key)
    if p is None:
        raise ValueError('Unknown observation')
    return p

def catalog():
    result = []
    for key, p in sources().items():
        item = {'id': key, 'filename': data_store.dataset(key)['files']['original']['original_filename'] if ROOT is None else p.name, 'planes': []}
        try:
            with fits.open(p) as hdus:
                planes = [{'name': h.name, 'width': h.header.get('NAXIS1'),
                           'height': h.header.get('NAXIS2'), 'unit': h.header.get('BUNIT', '')}
                          for h in hdus if h.name in PLANES and h.header.get('NAXIS') == 2]
                item.update(bytes=p.stat().st_size, filter=hdus[0].header.get('FILTER', ''), planes=planes)
        except (OSError, ValueError) as exc:
            item['error'] = str(exc)
        result.append(item)
    return result

def preview(key, plane):
    p = source(key)
    if plane not in PLANES:
        raise ValueError('Choose IMAGE, MASK, or VARIANCE')
    stamp = (key, plane, p.stat().st_mtime_ns, p.stat().st_size)
    with LOCK:
        if stamp in CACHE:
            return CACHE[stamp]
        with fits.open(p) as hdus:
            if plane not in hdus or hdus[plane].header.get('NAXIS') != 2:
                raise ValueError('This file has no requested image plane')
            data = hdus[plane].data
            # A bounded, explicitly labeled display sample; original pixels stay untouched.
            step = max(1, int(np.ceil(max(data.shape) / 1200)))
            a = np.asarray(data[::step, ::step], dtype=np.float64)
            finite = np.isfinite(a)
            valid = a[finite]
            if not valid.size:
                raise ValueError('This plane contains no finite pixels')
            if plane == 'MASK':
                rgb = np.zeros((*a.shape, 3), dtype=np.uint8)
                rgb[finite & (a != 0)] = (245, 180, 65)
            elif plane == 'IMAGE':
                scale = max(float(np.percentile(np.abs(valid), 99)), np.finfo(float).tiny)
                v = np.clip(np.nan_to_num(a / scale, nan=0), -1, 1)
                rgb = np.empty((*a.shape, 3), dtype=np.uint8)
                rgb[..., 0] = (255 * (1 + np.minimum(v, 0))).astype(np.uint8)
                rgb[..., 1] = (255 * (1 - np.abs(v))).astype(np.uint8)
                rgb[..., 2] = (255 * (1 - np.maximum(v, 0))).astype(np.uint8)
            else:
                lo, hi = np.percentile(valid, [1, 99])
                v = np.clip(np.nan_to_num((a-lo)/max(float(hi-lo), np.finfo(float).tiny), nan=0), 0, 1)
                rgb = np.repeat((v[..., None]*255).astype(np.uint8), 3, axis=2)
            rgb[~finite] = (90, 90, 90)
            stream = io.BytesIO()
            # FITS origin at lower left.
            Image.fromarray(rgb[::-1]).save(stream, format='PNG')
            payload = stream.getvalue()
        if len(CACHE) >= 12:
            CACHE.clear()
        CACHE[stamp] = payload
        return payload
