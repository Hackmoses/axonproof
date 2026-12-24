"""Axon count and g-ratio for every image of a study. See README.md.

axonproof measure FOLDER                  measure every image of a study (finished images are skipped)
axonproof measure FOLDER --pixel 0.2167   only if an image does not store its pixel size
axonproof example                         full run on a drawn nerve with known answers
"""
import argparse, csv, glob, hashlib, json, os, re, shutil, subprocess, sys, zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import numpy as np, tifffile
from roifile import ImagejRoi
from scipy import fft, ndimage as ndi
from scipy.spatial import cKDTree
from skimage import draw, filters, io, measure, morphology, segmentation

VERSION = '2.2'
SAME = ('1.9', '2.0', '2.1', '2.2')  # versions with the same measurement rules, so their results stay valid. When a rule changes, leave only the new one
HERE = os.path.dirname(os.path.abspath(__file__))
# AxonDeepSeg models, release r20240416: name, folder, sha256. The first one is measured, the second only points out doubtful axons.
MODELS = (('generalist', 'model_seg_generalist_light', 'bb5ca46db6727b90a31054b747be04aac6c69cae1efd0a308ff45c093d211ebb'),
          ('dedicated-BF', 'model_seg_generalist_BF_light', 'c1e705581c2dc0c21000d8fb0eda9733da9dcbd1ac90dae0a6c64e1e9d4f5d94'))
MIN_DIAM = 0.7  # um, smallest axon counted; use the same value for every image in a study
COLOURS = {'normal': (70, 220, 70), 'check': (255, 150, 0), 'cut by edge': (60, 150, 230), 'blurry': (190, 90, 255)}


# ---------------------------------------------------------------- reading
def load(path):
    """8-bit gray image and pixel size in um (None if the file does not say)."""
    px = None
    if path.lower().endswith(('.tif', '.tiff')):
        with tifffile.TiffFile(path) as t:
            a = np.squeeze(t.asarray())
            m = re.search(r'PhysicalSizeX="([\d.eE+-]+)"', t.ome_metadata or '')
            u = re.search(r'PhysicalSizeXUnit="([^"]+)"', t.ome_metadata or '')
            tag = t.pages[0].tags.get('XResolution')
            if m and (not u or u[1] in ('µm', 'μm', 'um')):
                px = float(m[1])
            elif (t.imagej_metadata or {}).get('unit') in ('micron', 'um', 'µm', '\\u00B5m') and tag:
                px = tag.value[1] / tag.value[0]
    else:
        a = np.squeeze(io.imread(path))
    if a.ndim == 3 and a.shape[-1] in (3, 4):
        a = a[..., :3].mean(-1)
    if a.ndim != 2:
        raise ValueError(f'expected one 2D image, got shape {a.shape}')
    return to8(a), px


def to8(a):
    """Full range to 8 bit. If a few specks squeeze the tissue into under 40% of the grey range, stretch the tissue instead."""
    f = a.astype(float); lo, hi = np.percentile(f, (1, 99)); full = 255 if a.dtype == np.uint8 else max(np.ptp(f), 1)
    if 0 < hi - lo < .4 * full:
        lo, hi = lo - .1 * (hi - lo), hi + .1 * (hi - lo)  # margin, so that axons do not turn blank white
        return (np.clip((f - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)
    return a if a.dtype == np.uint8 else ((f - f.min()) / full * 255).astype(np.uint8)


def fill(roi, shape):
    c = roi.coordinates()
    if isinstance(c, list): c = max(c, key=len)
    return draw.polygon2mask(shape, np.asarray(c, float)[:, ::-1] - .5)


def read_rois(path, shape, named=False):
    """Outlines as labels, numbered in order, or by their own names if AxonProof wrote them."""
    lab, n = np.zeros(shape, np.int32), 0
    rois = ImagejRoi.fromfile(path)
    for r in rois if isinstance(rois, list) else [rois]:
        c = r.coordinates()
        if c is None or len(c) < 3: continue  # points and lines are not outlines
        if isinstance(c, list): c = max(c, key=len)
        y, x = draw.polygon(c[:, 1] - .5, c[:, 0] - .5, shape); free = lab[y, x] == 0
        if free.any(): n += 1; lab[y[free], x[free]] = int(r.name) if named else n
    return lab


def write_rois(path, lab, ids):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for i, sl in enumerate(ndi.find_objects(lab), 1):
            if sl is None or i not in ids: continue
            c = max(measure.find_contours(np.pad(lab[sl] == i, 1).astype(float), .5), key=len)[:-1, ::-1]
            c = c - .5 + [sl[1].start, sl[0].start]
            z.writestr(f'{i:04d}.roi', ImagejRoi.frompoints(c, name=f'{i:04d}').tobytes())


# ---------------------------------------------------------------- segmentation
def ringed(img, m, usual):
    """Large axon whose thin myelin AxonDeepSeg missed: dark nearly all the way round, and not blank white inside."""
    core = np.median(img[m])
    if core > 1.27 * usual: return False
    dist, (iy, ix) = ndi.distance_transform_edt(~m, return_indices=True); z = (dist > 0) & (dist <= 5)
    low = np.full(m.shape, 999.); np.minimum.at(low, (iy[z], ix[z]), img[z])
    return (low[low < 999] < core - .32 * usual).mean() >= .75


def clean(img, axon, myelin, px):
    """AxonDeepSeg axon mask -> one label per axon that has a myelin ring; second mask = what was thrown out."""
    lab = measure.label(axon, connectivity=1)
    out, bad, n = np.zeros(lab.shape, np.int32), np.zeros(lab.shape, bool), 0
    smooth = filters.gaussian(img.astype(float), .5, preserve_range=True); usual = np.median(img[axon]) if axon.any() else 0
    for p in measure.regionprops(lab):
        b = tuple(slice(max(q.start - 6, 0), q.stop + 6) for q in p.slice)
        m = lab[b] == p.label
        ring = ndi.binary_dilation(m, iterations=3) & ~m
        d = p.equivalent_diameter_area * px
        if d < MIN_DIAM or (myelin[b][ring].mean() < .7 and not (d >= 2 and ringed(smooth[b], m, usual))):
            bad[b] |= m
        else:
            n += 1; out[b][m] = n
    return out, bad


def whole(img, lab):
    """AxonDeepSeg sometimes fills only part of an axon: follow the bright inside up to the myelin ring. Kept as it was if
    that leaks out, which shows as a much bigger or raggeder shape, touching the frame, or reaching another axon."""
    out = lab.copy(); k = 40
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        if sl is None: continue
        b = tuple(slice(max(q.start - k, 0), q.stop + k) for q in sl)
        m, r = lab[b] == i, img[b]; ring = ndi.binary_dilation(m, iterations=5) & (lab[b] == 0)
        if not ring.any(): continue
        level = (np.percentile(r[m], 75) + np.percentile(r[ring], 20)) / 2
        g = measure.label(ndi.binary_opening(r > level, structure=morphology.disk(2)) | m, connectivity=1)
        g = ndi.binary_fill_holes(g == g[m][0])
        if not 1.15 < g.sum() / m.sum() < 4 or ((out[b] > 0) & g & ~m).any() or g[[0, -1]].any() or g[:, [0, -1]].any(): continue
        a, c = (measure.regionprops(v.astype(np.uint8))[0].solidity for v in (m, g))
        if c > max(a - .05, .8): out[b][g] = i
    return out


def tail(r, t, m, free, dark, C):
    """Follow the narrow ends of an axon. They are dimmer than the body, so they are judged against their own surroundings, halfway
    between the brightest and darkest point nearby. The limits are low where AxonDeepSeg saw axon (m) and higher beyond it.
    Grey cytoplasm hugs the axon, so a piece is taken only if it is narrow, points away and is dark all round."""
    lo, hi = ndi.minimum_filter(r, footprint=morphology.disk(4)), ndi.maximum_filter(r, footprint=morphology.disk(1))
    seen = ndi.binary_dilation(m); alone = ndi.binary_erosion(free, iterations=2, border_value=1)  # another axon ahead may be the other half
    need = np.where(seen, .15, .3)
    thin = free & ~t & (hi - lo > need * C) & (r > (hi + lo) / 2) & (r > dark + need * C) & (seen | (r < dark + C))
    lab = measure.label(thin | t, connectivity=1); grown = lab == lab[t][0]
    away = ndi.distance_transform_edt(~t); more = measure.label(grown & (away > 1.5), connectivity=2); out = t.copy()
    for p in measure.regionprops(more):
        q = more == p.label; far = away[q].max()
        if far < 4 or (away[q] < 2.5).sum() > 5 or q.sum() > min(4 * (far - 1), .8 * t.sum()): continue
        rim = ndi.binary_dilation(q, structure=morphology.disk(2)) & ~ndi.binary_dilation(q) & (away > 2) & alone
        if rim.any() and (r[rim] < dark + .5 * C).mean() > .9: out |= q | ndi.binary_dilation(q, structure=morphology.disk(1)) & grown
    return ndi.binary_fill_holes(out)


def edges(img, lab, keep_axons=False, tell=None):
    """Axon edge = halfway from bright core to dark ring. Outer edge = first real dark-to-light step met when
    tracing outward from the axon, so grey cytoplasm, white space or a touching neighbour outside do not move it.
    shortcut: distances are in pixels for 60x (about 0.2 um/px), rescale them for other objectives"""
    img = img.astype(float); reach = 32  # px, thickest myelin followed (6.9 um)
    fine = filters.gaussian(img, .5, preserve_range=True)
    if not keep_axons: lab = whole(fine, lab)
    lab = lab.astype(np.int32); n = lab.max(); inner = np.zeros_like(lab); dark, core = np.zeros(n + 1), np.zeros(n + 1)
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        if sl is None: continue
        b = tuple(slice(max(q.start - 20, 0), q.stop + 20) for q in sl)  # room for a thin end
        m, r = lab[b] == i, fine[b]
        ring = ndi.binary_dilation(m, iterations=5) & (lab[b] == 0)
        dark[i] = np.percentile(r[ring], 20) if ring.any() else r[m].min()
        t = m
        if not keep_axons:
            near = ndi.binary_dilation(m) & ((lab[b] == 0) | m)
            t = ndi.binary_fill_holes(near & (r > (np.percentile(r[m], 75) + dark[i]) / 2))
            tl = measure.label(t, connectivity=1)
            if tl.max(): t = tl == np.argmax(np.bincount(tl.ravel())[1:]) + 1
            if t.sum() < .5 * m.sum(): t = m
        core[i] = np.percentile(r[t], 75)
        if not keep_axons: t = tail(r, t, m, (lab[b] == 0) & (inner[b] == 0) | m, dark[i], core[i] - dark[i])
        inner[b][t] = i
    joined = {}; box = ndi.find_objects(inner)
    for i, j in [] if keep_axons else halves(fine, inner, dark, core):
        i, j = joined.get(i, i), joined.get(j, j)
        if i == j: continue
        both = [slice(min(v.start, w.start), max(v.stop, w.stop)) for v, w in zip(box[i - 1], box[j - 1])]; b = tuple(slice(max(v.start - 4, 0), v.stop + 4) for v in both)
        hull, both = both, (inner[b] == i) | (inner[b] == j); both |= ndi.binary_closing(both, structure=morphology.disk(2)) & (inner[b] == 0)
        if measure.label(both, connectivity=1).max() > 1: continue
        inner[b][both] = i; box[i - 1] = hull; dark[i], core[i], core[j] = min(dark[i], dark[j]), max(core[i], core[j]), 0
        for v in [v for v, w in joined.items() if w == j] + [i, j]: joined[v] = i
    k = core > 0; usual = np.median(dark[k]) + .3 * np.median(core[k] - dark[k]) if k.any() else 0
    # share the space between touching fibres along the bright seam
    hidden = segmentation.expand_labels(inner, 2); hidden = np.where(hidden > 0, np.minimum(img, dark[hidden]), img)  # or tiny axons read as seams
    way = np.empty_like(img)
    for y in range(0, len(img), 1000):  # in strips, a whole nerve would not fit in memory
        a = max(y - 16, 0); way[y:y + 1000] = 12 * np.clip(filters.sato(hidden[a:y + 1016], sigmas=[1, 1.5], black_ridges=False)[y - a:y - a + 1000] / 6, 0, 1)
    del hidden; dist = ndi.distance_transform_edt(inner == 0); mask = dist < reach; way += dist; del dist
    terr = segmentation.watershed(way, inner, mask=mask); del way, mask
    unclear, rays = {}, {}; outer = np.zeros_like(inner); other = np.zeros_like(inner); steps = np.arange(0, reach, .25)
    places = ndi.find_objects(terr)
    for i, sl in enumerate(places, 1):
        if tell and 10 * i // len(places) > 10 * (i - 1) // len(places): tell(100 * i // len(places))
        if sl is None or not (inner[sl] == i).any(): continue
        b = tuple(slice(max(q.start - 1, 0), q.stop + 1) for q in sl); corner = [b[0].start, b[1].start]
        T, ax = terr[b] == i, inner[b] == i
        c = max(measure.find_contours(np.pad(ax, 1).astype(float), .5), key=len)[:-1] - 1 + corner
        c = ndi.gaussian_filter1d(c, 1.5, axis=0, mode='wrap')
        d = np.gradient(np.pad(c, ((1, 1), (0, 0)), mode='wrap'), axis=0)[1:-1]
        d /= np.linalg.norm(d, axis=1)[:, None] + 1e-9
        out = np.c_[d[:, 1], -d[:, 0]]
        if np.sum(c[:, 0] * np.roll(c[:, 1], -1) - c[:, 1] * np.roll(c[:, 0], -1)) < 0: out = -out
        yy, xx = c[:, :1] + out[:, :1] * steps, c[:, 1:] + out[:, 1:] * steps
        p = ndi.gaussian_filter1d(ndi.map_coordinates(fine, [yy, xx], order=1, mode='nearest'), 1.5, axis=0, mode='wrap')
        iy, ix = (np.clip(v.round().astype(int), 0, k - 1) for v, k in zip((yy, xx), img.shape)); iy, ix = iy.astype(np.int32), ix.astype(np.int32)
        left = (terr[iy, ix] != i) & (steps > 1.5)
        limit = np.where(left.any(1), left.argmax(1), len(steps) - 1)
        C = core[i] - dark[i]; g = np.gradient(p, .25, axis=1); mid = g[:, 1:-1]
        start = (p < dark[i] + .5 * C).argmax(1)
        step = (mid >= g[:, :-2]) & (mid > g[:, 2:]) & (mid > .04 * C)
        step &= ndi.maximum_filter1d(p, 13, axis=1, origin=-6)[:, 1:-1] > dark[i] + .17 * C  # light within 3 px, not myelin texture
        D = steps[limit].copy()
        for k in range(len(c)):
            j = np.where(step[k])[0] + 1; j = j[(j > start[k]) & (j <= limit[k] + 4)]
            if len(j): D[k] = min(D[k] + .5, steps[j[0]])
        D = ndi.median_filter(D, 9, mode='wrap')
        o = ax.copy(); q = np.argwhere(T & ~ax)
        if len(q):
            far, k_near = cKDTree(c).query(q + corner); o[tuple(q[far <= D[k_near]].T)] = True
        o = ndi.binary_opening(o, structure=morphology.disk(1)) | ax
        ol = measure.label(o, connectivity=1); o = ndi.binary_fill_holes(ol == ol[ax][0]) & T
        dim = (fine[b] < min(dark[i] + .19 * C, usual)) & (fine[b] > dark[i] - .15 * C)  # as dark as myelin: not cytoplasm, not a black fold
        o, vague, alt = complete(o, T, dim, fine[b] < dark[i] + .5 * C)
        grey = T & (fine[b] < dark[i] + .8 * C)  # not white tissue
        o |= ndi.binary_closing(np.pad(o, 4), structure=morphology.disk(3))[4:-4, 4:-4] & grey  # a pale dot or a crack at the rim
        o |= ndi.binary_closing(np.pad(o, 7), structure=morphology.disk(6))[7:-7, 7:-7] & T & (fine[b] < dark[i] + 0.45 * C)  # a notch in dark myelin
        gap = ndi.binary_fill_holes(o) & grey & ~o
        if gap.sum() < .15 * o.sum(): o |= gap  # a small pocket in the myelin, not the inside of a curled fibre
        o = no_spur(o, ax)
        outer[b][o] = i; other[b][alt] = i
        if vague: unclear[i] = 'unclear edge'
        if len(q): rays[i] = c, p, D, iy, ix, q + corner, far, k_near, b
    for i, (c, p, D, iy, ix, q, far, k, near) in rays.items():  # after every fibre has its place, or a neighbour looks like a second ring
        D2, share = second_ring(p, D, np.isin(outer[iy, ix], (0, i)) & (inner[iy, ix] == 0), dark[i], core[i] - dark[i])
        if share < .45: continue
        b = tuple(slice(max(v - 2, 0), w + 3) for v, w in zip(q.min(0), q.max(0))); o = outer[b] == i; u = o.copy()
        u[tuple((q[far <= D2[k]] - [v.start for v in b]).T)] = True
        u = ndi.binary_opening(u, structure=morphology.disk(2)) | o; ul = measure.label(u, connectivity=1)
        u = ndi.binary_fill_holes(ul == ul[o][0]) & np.isin(outer[b], (0, i)) & ((inner[b] == 0) | (inner[b] == i))
        if not 1.15 < u.sum() / o.sum() < 4 or measure.regionprops(u.astype(np.uint8))[0].solidity < .85: continue
        unclear[i] = 'split myelin'; big = share >= .7  # sure enough to move the line; a person confirms it either way
        other[near][other[near] == i] = 0; other[b][o if big else u] = i
        if big: outer[b][u] = i
    for i in set(joined.values()): unclear[i] = '; '.join(filter(None, ('narrow middle', unclear.get(i))))
    return inner, outer, unclear, other


def halves(r, inner, dark, core):
    """A fibre can be so narrow in the middle that it is found as two axons. They are one if they lie within 3 px of each other, the way
    between them is bright, and both are about equally bright, which an axon and a grey cell are not. Returns the pairs."""
    way = {}; h, w = inner.shape
    for dy in range(4):
        for dx in range(-3, 4):
            if (dy, dx) <= (0, 0): continue
            a, b = inner[:h - dy, max(-dx, 0):w - max(dx, 0)], inner[dy:, max(dx, 0):w - max(-dx, 0)]
            for y, x in np.argwhere((a != b) & (a > 0) & (b > 0)):
                t = np.linspace(0, 1, 7); low = r[np.round(y + t * dy).astype(int), np.round(x + max(-dx, 0) + t * dx).astype(int)].min()
                pair = tuple(sorted((int(a[y, x]), int(b[y, x])))); way[pair] = max(way.get(pair, 0), low)
    bright = lambda i, d: core[i] - d
    return [(i, j) for (i, j), low in sorted(way.items()) for d, e in [(min(dark[i], dark[j]), max(dark[i], dark[j]))]
            if min(bright(i, d), bright(j, d)) > .5 * max(bright(i, d), bright(j, d)) and low - e > .4 * (min(core[i], core[j]) - d)]


def second_ring(p, D, free, dark, C):
    """Myelin can split, with a grey or pale gap between its layers. Follow each ray from the axon (brightness p) past the first edge D:
    does it get dark again and then light, before it meets another fibre? Returns the outer end of that second ring per ray, and the
    share of the way round where there is one, counting the sides where both rings lie against each other."""
    n = len(p); far = np.full(n, np.nan)
    for k in range(n):
        a = int(D[k] * 4); stop = np.where(~free[k, a:])[0]; q = p[k, a:a + (stop[0] if len(stop) else p.shape[1])]
        if len(q) < 8: continue
        top = np.maximum.accumulate(q); back = np.where((q < dark + .3 * C) & (q < top - .12 * C) & (top < dark + C))[0]  # white space is outside the fibre
        if not len(back) or back[0] > 48: continue  # a gap of 12 px, about 2.6 um, at most
        rest = q[back[0]:]; low = rest[:16].argmin(); up = np.where(rest[low:] > rest[low] + .5 * max(rest[low:low + 16].max() - rest[low], .1 * C))[0]
        if len(up): far[k] = D[k] + (back[0] + low + up[0]) / 4
    i = np.where(~np.isnan(far))[0]
    if len(i) < .3 * n: return D, 0
    full = np.interp(np.arange(n), np.r_[i - n, i, i + n], np.tile(far[i], 3))
    return ndi.median_filter(np.maximum(full, D), 9, mode='wrap'), (~np.isnan(far) | (D > full - 3)).mean()


def no_spur(o, ax):
    """Myelin is about equally thick all round. A narrow piece that runs much further out is tissue between two neighbours, not this fibre."""
    k = 4; o, ax = np.pad(o, k), np.pad(ax, k); away = ndi.distance_transform_edt(~ax); usual = np.median(away[o & ~ndi.binary_erosion(o)])
    thin = measure.label(o & ~ndi.binary_opening(o, structure=morphology.disk(3)) & (away > usual), connectivity=1); out = o.copy()
    for p in measure.regionprops(thin):
        q = tuple(p.coords.T)
        if away[q].max() > 1.4 * usual: out[q] = False
    lab = measure.label(out, connectivity=1); return (lab == lab[ax][0])[k:-k, k:-k]


def complete(o, T, dim, half):
    """Fibres are not round: take in the dark myelin of this fibre that the line left out, in corners, tails and folds.
    A piece belongs to the fibre if it is joined to it by dark myelin about as wide as itself. Behind a pale streak it
    belongs only if the fibre does not turn into a figure of eight, because that would be a neighbour.
    Also returns True if a fair amount of joined dark material had to be refused (the edge is then unclear), and the other
    outline a person could prefer: without the pieces taken in, or with the piece refused."""
    k = 5; o, T, dim, half = (np.pad(v, k) for v in (o, T, dim, half)); first, refused, full = o, 0, None
    solid = lambda m: measure.regionprops(m.astype(np.uint8))[0].solidity
    for _ in range(4):
        lab = measure.label(ndi.binary_opening(T & dim & ~o, structure=morphology.disk(1)), connectivity=1); grew = False
        edge, near = ndi.binary_dilation(o), ndi.binary_dilation(o, structure=morphology.disk(3)); wide = ndi.distance_transform_edt(lab > 0)
        for q in np.argsort(-np.bincount(lab.ravel())[1:]) + 1:
            piece = lab == q
            if (piece & edge).sum() >= 1.2 * wide[piece].max():
                u = ndi.binary_fill_holes(o | piece) & T
                u &= ndi.binary_dilation(o | ndi.binary_opening(u, structure=morphology.disk(2)), structure=morphology.disk(3))  # sharp corners yes, long thin arms no
                if solid(u) < min(.8, solid(o)): full = u if piece.sum() > refused else full; refused = max(refused, piece.sum()); continue  # wraps around something else
                if (u & ~o).sum() < 3: continue
            elif (piece & near).any() and wide[piece].max() > 2:
                u = ndi.binary_fill_holes(ndi.binary_closing(o | piece, structure=morphology.disk(3)) & T)
                if solid(u) <= solid(o) - .02: continue
            else: continue
            o = u; grew = True
        if not grew: break
    o = o | ndi.binary_dilation(o & ~first) & T & half  # pieces end where myelin is still fully dark, the edge is halfway
    o = ndi.binary_opening(o, structure=morphology.disk(1)) | first
    vague = refused > .1 * o.sum() or o.sum() > 1.6 * first.sum() or (o.sum() > 1.05 * first.sum() and solid(o) < .85)
    other = first if o.sum() > 1.08 * first.sum() else full if refused > .1 * o.sum() else np.zeros_like(o)
    return o[k:-k, k:-k], vague, other[k:-k, k:-k]


def faint(img, inner, outer):
    """Axons with under 30% of the usual core-to-ring contrast: grey gaps, dirt, blur under a fold."""
    c = {}
    for i, sl in enumerate(ndi.find_objects(inner), 1):
        if sl is None: continue
        b = tuple(slice(max(q.start - 4, 0), q.stop + 4) for q in sl)
        m = inner[b] == i; ring = (outer[b] == i) & ~m & ndi.binary_dilation(m, iterations=4)
        c[i] = np.percentile(img[b][m], 75) - np.percentile(img[b][ring], 25) if ring.any() else 0
    return [i for i, v in c.items() if v < .3 * np.median(list(c.values()))]


def find_bundle(inner):
    """Where axons are dense. Patches holding under 10% of the axons (across a fold, in the sheath) are left out."""
    d = ndi.gaussian_filter((inner > 0).astype(float), 12, mode='nearest')
    lab = measure.label(d > .25 * np.median(d[inner > 0]))
    at = np.array([lab[int(p.centroid[0]), int(p.centroid[1])] for p in measure.regionprops(inner)])
    return ndi.binary_fill_holes(np.isin(lab, [i for i in np.unique(at) if i and (at == i).mean() >= .1]))


def sharpness(img, inner, outer):
    """Focus around each axon: share of the core-to-myelin contrast crossed in one pixel, median of the 15 nearest."""
    s = filters.gaussian(img.astype(float), .5, preserve_range=True); slope = np.hypot(*np.gradient(s))
    ids, v, at = [], [], []
    for i, sl in enumerate(ndi.find_objects(inner), 1):
        if sl is None: continue
        b = tuple(slice(max(q.start - 6, 0), q.stop + 6) for q in sl)
        m = inner[b] == i; ring = (outer[b] == i) & ~m
        if not ring.any(): continue
        contrast = np.percentile(img[b][m], 75) - np.percentile(img[b][ring], 20)
        ids.append(i); v.append(np.median(slope[b][m & ~ndi.binary_erosion(m)]) / max(contrast, 1))
        at.append([(q.start + q.stop) / 2 for q in sl])
    near = cKDTree(at).query(at, k=min(15, len(at)))[1].reshape(len(at), -1)
    return dict(zip(ids, np.median(np.array(v)[near], axis=1)))


def measure_fibres(img, inner, outer, region, px, focus={}, unclear={}):
    frame = np.pad(np.zeros(np.array(img.shape) - 2, bool), 1, constant_values=True)
    fa = np.bincount(outer.ravel(), minlength=inner.max() + 1)
    beyond = np.bincount(outer[~region], minlength=inner.max() + 1) > .25 * fa  # outline runs into a fold or the sheath
    cut = set(np.unique(outer[frame])) | set(np.unique(inner[frame])) | set(np.where(beyond)[0])
    props = measure.regionprops(inner, intensity_image=img)
    bright = np.median([p.intensity_mean for p in props]) if props else 0
    rows = []
    for p in props:
        d, D = p.equivalent_diameter_area * px, 2 * np.sqrt(fa[p.label] / np.pi) * px
        why = [w for w, hit in (('odd shape', p.solidity < .8), ('grey core', p.intensity_mean < .75 * bright),
                                ('odd g-ratio', not .25 < d / D < .92), (unclear.get(p.label), p.label in unclear)) if hit]
        # shortcut: .24 separates 6 sharp images from 1 blurry one so far, revisit with more images
        status = 'cut by edge' if p.label in cut else 'blurry' if focus.get(p.label, 1) < .24 else 'check' if why else 'normal'
        rows.append(dict(id=p.label, x=round(p.centroid[1]), y=round(p.centroid[0]), status=status, why='; '.join(why),
                         axon_diameter_um=round(d, 3), fibre_diameter_um=round(D, 3),
                         myelin_thickness_um=round((D - d) / 2, 3), g_ratio=round(d / D, 3)))
    return rows


def agreement(auto, truth):
    """How many of your corrected axons the automatic run had, and how many of its axons you removed."""
    both = (auto > 0) & (truth > 0)
    pair, n = np.unique(np.stack([auto[both], truth[both]]), axis=1, return_counts=True)
    A, T = np.bincount(auto.ravel()), np.bincount(truth.ravel())
    hit = n / (A[pair[0]] + T[pair[1]] - n) > .5
    nt, na = len(np.unique(truth)) - 1, len(np.unique(auto)) - 1
    return len(set(pair[1][hit])), nt, na - len(set(pair[0][hit]))


# ---------------------------------------------------------------- one image
def model(name, folder, sha):
    """Path of an AxonDeepSeg model. Downloads it if it is missing and stops if it is not the one this version was tested with."""
    import AxonDeepSeg  # it finds its models only in its own folder, setup carries them over when it updates
    d = os.path.join(os.path.dirname(AxonDeepSeg.__file__), 'models', folder); f = os.path.join(d, 'fold_all', 'checkpoint_final.pth')
    if not os.path.exists(f):
        import tempfile
        from AxonDeepSeg.download_model import download_model
        print(f'\ndownloading {folder}', flush=True); back = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:  # it unpacks into the current folder
            os.chdir(tmp)
            try: download_model(name, variant='light')
            finally: os.chdir(back)
    with open(f, 'rb') as h: got = hashlib.file_digest(h, 'sha256').hexdigest()
    if got != sha: sys.exit('An AxonDeepSeg model is not the one this version was tested with, so results could differ. Install AxonProof again.')
    return d


def doubtful(img, inner, region, axon, myelin, px):
    """Axons that only one of the two models has: labels of ours the second lacks, and outlines of its own that we lack."""
    second, _ = clean(img, axon, myelin, px)
    ours = [int(p.label) for p in measure.regionprops(inner) if (second[tuple(p.coords.T)] > 0).mean() < .2]; theirs = []
    for p in measure.regionprops(second):
        if (inner[tuple(p.coords.T)] > 0).mean() >= .2 or not region[int(p.centroid[0]), int(p.centroid[1])]: continue
        c = max(measure.find_contours(np.pad(p.image, 1).astype(float), .5), key=len)[:-1, ::-1] - .5 + [p.bbox[1], p.bbox[0]]
        theirs.append(dict(x=round(p.centroid[1] + .5, 1), y=round(p.centroid[0] + .5, 1), inner=c.round(2).tolist()))
    return dict(ours=ours, theirs=theirs)


def rim(lab):
    """segmentation.find_boundaries(lab, mode='inner'), with a fraction of the time and memory."""
    e = np.zeros(lab.shape, bool); d = lab[1:] != lab[:-1]; e[1:] |= d; e[:-1] |= d; d = lab[:, 1:] != lab[:, :-1]; e[:, 1:] |= d; e[:, :-1] |= d
    return e & (lab != 0)


def picture(img, inner, outer, region, col, bad=None):
    """The image with its lines, enlarged so that thin myelin stays visible. Whole nerves are not enlarged, no viewer opens them otherwise."""
    S = 3 if img.size < 9e6 else 2 if img.size < 2e7 else 1; big = lambda a: np.repeat(np.repeat(a, S, 0), S, 1)
    rgb = np.stack([big(img)] * 3, -1); rgb[rim(big(outer))] = (255, 220, 0)
    if bad is not None: rgb[rim(big(bad & region))] = (230, 40, 40)
    rgb[rim(big(region))] = (255, 0, 255)
    I = big(inner); e = rim(I); rgb[e] = col[I[e]]
    return rgb


def process(name, folder, px, tell=None):
    f = lambda s: os.path.join(folder, s)
    img = io.imread(f(name + '.png'))
    axon, myelin = (io.imread(f(f'{name}_seg-{k}.png')) > 0 for k in ('axon', 'myelin'))
    drawn = os.path.exists(f('region.roi'))  # optional: overrides the automatic bundle
    mine, table, fixed = f(name + '_axons.zip'), f(name + '_fibres.csv'), f('axons_fixed.zip')
    # saved over our file by mistake in Fiji: keep it as the correction instead of overwriting it
    if os.path.exists(mine) and os.path.exists(table) and os.path.getmtime(mine) > os.path.getmtime(table) + 2:
        if os.path.exists(fixed): raise ValueError(f'both axons_fixed.zip and {name}_axons.zip were edited; keep one as axons_fixed.zip')
        os.rename(mine, fixed)
    found, bad = clean(img, axon, myelin, px)
    if not found.any(): raise ValueError('no axons found')
    inner, outer, unclear, other = edges(img, found, tell=tell)
    weak = np.isin(inner, faint(img, inner, outer)); bad |= weak; bad &= ~(inner > 0) | weak; inner[weak] = 0
    region = fill(ImagejRoi.fromfile(f('region.roi')), img.shape) if drawn else find_bundle(inner)

    def inside(lab):
        for p in measure.regionprops(lab):
            if not region[int(p.centroid[0]), int(p.centroid[1])]: lab[p.slice][p.image] = 0
        return lab
    outside = len(np.unique(inner)); inside(inner); outside -= len(np.unique(inner)); outer[~np.isin(outer, np.unique(inner))] = 0
    note = ''
    if os.path.exists(fixed):
        truth = read_rois(fixed, img.shape)
        if drawn: inside(truth)
        else: region = find_bundle(truth)
        got, total, false = agreement(inner, truth)
        note = f'{got} of {total} found automatically, {false} false'
        inner, outer, unclear, other = edges(img, truth, keep_axons=True, tell=tell)
    rows = measure_fibres(img, inner, outer, region, px, sharpness(img, inner, outer) if inner.any() else {}, unclear)
    if not rows: raise ValueError('no axons found')
    io.imsave(f(name + '_region.png'), region.astype(np.uint8) * 255, check_contrast=False)
    ids = {r['id'] for r in rows}
    write_rois(mine, inner, ids); write_rois(f(name + '_outer.zip'), outer, ids); write_rois(f(name + '_other.zip'), other, ids)
    second = [f(f'second/{name}_seg-{k}.png') for k in ('axon', 'myelin')]
    if all(map(os.path.exists, second)):
        with open(f(name + '_doubtful.json'), 'w', encoding='utf-8') as h: json.dump(doubtful(img, inner, region, *(io.imread(s) > 0 for s in second), px), h)

    col = np.zeros((inner.max() + 1, 3), np.uint8)
    for r in rows: col[r['id']] = COLOURS[r['status']]
    io.imsave(f(name + '_overlay.png'), picture(img, inner, outer, region, col, None if note else bad), check_contrast=False)
    with open(table, 'w', newline='', encoding='utf-8') as h:  # written last: its date tells an edited ROI file apart
        w = csv.DictWriter(h, rows[0]); w.writeheader(); w.writerows(rows)

    c = Counter(r['status'] for r in rows); ok = [r for r in rows if r['status'] == 'normal']
    g, d, my = (np.array([r[k] for r in ok]) for k in ('g_ratio', 'axon_diameter_um', 'myelin_thickness_um'))
    size = {k: (d >= a) & (d < b) for k, a, b in (('under2', 0, 2), ('2to4', 2, 4), ('over4', 4, 99))}
    area = region.sum() * px ** 2 / 1e6; white = float((img[inner > 0] >= 254).mean())
    look = '; '.join(w for w, hit in (('BLURRY, do not use the g-ratio', c['blurry'] > .5 * len(rows)),
                                      ('OVEREXPOSED, do not use the g-ratio', white > .2),
                                      ('many odd axons', c['check'] > .25 * len(rows)),
                                      (f'{outside} axons outside the nerve edge', outside > max(20, .02 * len(rows)))) if hit)
    stat = lambda k, v: round(float(k(v)), 3) if len(v) else ''
    return dict(image=name, axons=len(rows), normal=c['normal'], check=c['check'], cut_by_edge=c['cut by edge'], split_myelin=sum('split myelin' in r['why'] for r in rows), joined=sum('narrow middle' in r['why'] for r in rows),
                median_g=stat(np.median, g), mean_g=stat(np.mean, g), sd_g=stat(np.std, g), median_axon_um=stat(np.median, d),
                **{f'median_g_{k}um': stat(np.median, g[m]) for k, m in size.items()}, **{f'n_{k}um': int(m.sum()) for k, m in size.items()},
                too_thin_to_measure_well=int((my < .7).sum()),
                bundle='drawn' if drawn else 'automatic', outside_nerve=outside, axons_per_mm2=round(len(rows) / area),
                blurry=c['blurry'], overexposed_percent=round(100 * white), warning=look,
                corrected_by_you='yes' if note else 'no', automatic_vs_you=note, pixel_um=round(px, 5), version=VERSION)


def overlaps(names, folder):
    """Images that show the same fibres: name -> text. The shift comes from the whole picture and must then put axons on axons.
    shortcut: does not see a picture that was rotated, mirrored or taken at another zoom, add that if it ever happens"""
    pics, at = [io.imread(os.path.join(folder, n, n + '.png')) for n in names], []
    for n in names:
        with open(os.path.join(folder, n, n + '_fibres.csv'), newline='', encoding='utf-8') as h: at.append(np.array([[float(r['y']), float(r['x'])] for r in csv.DictReader(h)]))
    size = fft.next_fast_len((max(max(p.shape) for p in pics) + 1) // 2, real=True); F = []; found = {n: [] for n in names}  # half resolution is enough and four times faster
    for p in pics:
        s = p[::2, ::2].astype(np.float32); s = ndi.gaussian_filter(s, 1) - ndi.gaussian_filter(s, 10); q = np.zeros((size, size), np.float32); q[:s.shape[0], :s.shape[1]] = s
        F.append(fft.rfft2(q, workers=-1))
    for i in range(len(names)):
        for j in range(i):
            c = fft.irfft2(F[i] * F[j].conj(), (size, size), workers=-1)
            near = cKDTree(at[i]); best = 0
            for move in ((a, b) for a in (0, size) for b in (0, size)):  # a shift and its wrap-around look the same
                there = at[j] + 2 * (np.unravel_index(c.argmax(), c.shape) - np.array(move)); inside = (there >= 0).all(1) & (there < pics[i].shape).all(1)
                n = int((near.query(there[inside])[0] < 6).sum()) if inside.any() else 0
                if n > .4 * inside.sum(): best = max(best, n)
            if best >= 20:
                for a, b in ((i, j), (j, i)): found[names[a]].append(f'{names[b]} ({100 * best / len(at[a]):.0f}% of the axons)')
    return {n: '; '.join(v) for n, v in found.items()}


def test():
    # same fibres in white space, with a grey collar, in grey tissue and packed: the g-ratio must not depend on that
    U, H = 4, 200; yy, xx = (np.mgrid[:H * U, :H * U] + .5) / U; Y, X = np.mgrid[:H, :H] + .5
    for name, tissue, gap in (('white', 245, 14), ('collar', 245, 14), ('grey', 150, 14), ('packed', 100, 1.5)):
        img = np.full((H * U, H * U), float(tissue)); lab = np.zeros((H, H), int); true = []; x = 30
        for i, (r, R) in enumerate([(8, 12), (14, 20), (8, 14)], 1):
            q = np.hypot(yy - 100, xx - x)
            if name == 'collar': img[q < R + 4] = np.minimum(img[q < R + 4], 140)
            img[q < R] = 62; img[q < r] = 205
            lab[np.hypot(Y - 100, X - x) < r + 1] = i; true.append(r / R); x += R + gap + (20 if i == 1 else 14)
        img = np.clip(ndi.gaussian_filter(img.reshape(H, U, H, U).mean((1, 3)), 1), 0, 255)
        a, f, *_ = edges(img, lab)
        got = np.array([r['g_ratio'] for r in measure_fibres(img, a, f, np.ones(img.shape, bool), .2167)])
        assert len(got) == 3 and abs(got - true).max() < .03, (name, got, true)
    small = a
    assert min(sharpness(img, a, f).values()) > .24 > max(sharpness(ndi.gaussian_filter(img, 2), a, f).values()), 'blur check'
    # thick myelin with a pale streak inside, axon off-centre and pointed, a grey cell and a black fold next to it
    Y, X = np.mgrid[:120, :120] + .5; q = np.hypot((Y - 60) / 24, (X - 60) / 30)
    thick = np.full((120, 120), 230.); thick[np.hypot(Y - 60, X - 101) < 11] = 120; thick[:33] = 15
    ax = (abs(Y - 60) < (X - 40) * .3) & (X < 62)
    thick[q < 1] = 62; thick[(abs(X - 68) < 1.5) & (abs(Y - 60) < 12)] = 110; thick[ax] = 205
    a, f, *_ = edges(np.clip(ndi.gaussian_filter(thick, 1), 0, 255), ax.astype(int))
    assert .93 < (f > 0).sum() / (q < 1).sum() < 1.07, ('thick myelin', (f > 0).sum() / (q < 1).sum())
    # a triangular fibre: the outer line must reach into the corners and must not take in a neighbour the model missed
    fibre = draw.polygon2mask((120, 120), [(20, 60), (85, 22), (85, 98)]); other = np.hypot(Y - 98, X - 60) < 10
    tri = np.full((120, 120), 230.); tri[fibre | other] = 62; q = np.hypot(Y - 64, X - 60); tri[q < 11] = 205
    _, f, vague, _ = edges(np.clip(ndi.gaussian_filter(tri, 1), 0, 255), (q < 10).astype(int))
    assert .93 < (f > 0).sum() / fibre.sum() < 1.05 and not vague and not f[98, 60], ('corners', (f > 0).sum() / fibre.sum())
    # a dark strip that runs from the fibre into the tissue is not myelin
    q = np.hypot(Y - 60, X - 60); arm = np.where(q < 16, 62., 170.); arm[(abs(Y - 60) < 2.5) & (X > 60) & (X < 92)] = 62; arm[q < 9] = 205
    a, f, *_ = edges(np.clip(ndi.gaussian_filter(arm, 1), 0, 255), (q < 9).astype(int)); assert .93 < (f > 0).sum() / (q < 16).sum() < 1.07, ('spur', (f > 0).sum() / (q < 16).sum())
    # one fibre with a narrow middle that was found as two axons, and two fibres that touch
    for gap, want in ((0, 1), (6, 2)):
        q = np.minimum(np.hypot(Y - 45, X - 60), np.hypot(Y - 77, X - 60)); bone = np.where(q < 15, 62., 230.); waist = (abs(X - 60) < 9) & (Y > 45) & (Y < 77)
        bone[waist] = 62; bone[(abs(X - 60) < 2) & (Y > 45) & (Y < 77) & (abs(Y - 61) >= gap)] = 185; bone[q < 8] = 205
        a, f, why, _ = edges(np.clip(ndi.gaussian_filter(bone, 1), 0, 255), ((q < 9) * (1 + (Y > 61))).astype(int))
        assert len(np.unique(a)) - 1 == want and (want == 2 or 'narrow middle' in why[1]), ('narrow middle', gap, len(np.unique(a)) - 1, why)
    # split myelin: a dark ring, a grey gap and a second dark ring; the same grey without a second ring is cytoplasm; a pale dot is neither
    q = np.hypot(Y - 60, X - 60)
    for ring, want in ((True, 22), (False, 13)):
        rings = np.full((120, 120), 230.); rings[q < 22] = 62 if ring else 130; rings[q < 18] = 130; rings[q < 13] = 62; rings[q < 8] = 205
        a, f, vague, o = edges(np.clip(ndi.gaussian_filter(rings, 1), 0, 255), (q < 8).astype(int))
        assert abs(np.sqrt((f > 0).sum() / np.pi) - want) < 1 and (vague.get(1) == 'split myelin') == ring, ('split myelin', ring, np.sqrt((f > 0).sum() / np.pi), vague)
    assert abs(np.sqrt(measure.label(np.isin(o, 1)).sum() / np.pi)) < 1, 'no second outline for cytoplasm'
    dot = np.where(q < 20, 62., 230.); dot[q < 11] = 205; dot[np.hypot(Y - 60, X - 77) < 2] = 190
    a, f, *_ = edges(np.clip(ndi.gaussian_filter(dot, 1), 0, 255), (q < 11).astype(int)); assert abs((f > 0).sum() / (q < 20).sum() - 1) < .04, ('pale dot', (f > 0).sum() / (q < 20).sum())
    # only half of an axon was filled in
    q = np.hypot(Y - 60, X - 60); half = np.where(q < 20, 62., 230.); half[q < 13] = 205; half = ndi.gaussian_filter(half, 1)
    a, f, *_ = edges(half, ((q < 12) & (X < 60)).astype(int))
    assert abs(np.sqrt((a > 0).sum() / (f > 0).sum()) - .65) < .03, 'half-filled axon'
    # an axon with a thin dim end, and a grey crescent of cytoplasm that is not axon
    q = np.hypot(Y - 45, X - 60); end = (abs(X - 60) < 1.8) & (Y > 45) & (Y < 72); long = np.full((120, 120), 230.)
    long[draw.polygon2mask((120, 120), [(28, 60), (45, 38), (84, 54), (84, 66), (45, 82)])] = 62; long[(q < 13) & (Y < 45)] = 110; long[end] = 165; long[q < 9] = 205
    a, *_ = edges(np.clip(ndi.gaussian_filter(long, 1), 0, 255), (q < 9).astype(int))
    assert a[68, 60] and not a[33, 60] and .85 < (a > 0).sum() / ((q < 9) | end).sum() < 1.15, ('thin end', (a > 0).sum() / ((q < 9) | end).sum())
    # 60 axons, a dark fold, 4 more axons: only the first group is the bundle
    grid = np.zeros((300, 420), int)
    for i, (y, x) in enumerate([(y, x) for y in range(20, 300, 50) for x in range(15, 260, 25)] + [(y, 390) for y in range(60, 260, 50)], 1):
        grid[draw.disk((y, x), 7, shape=grid.shape)] = i
    b = find_bundle(grid); assert b[150, 140] and not b[160, 390], 'bundle detection'
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        z = os.path.join(t, 'a.zip'); write_rois(z, small, {1, 2, 3})
        back = read_rois(z, small.shape)
    assert agreement(small, back) == (3, 3, 0) and abs((back > 0).sum() / (small > 0).sum() - 1) < .02
    # two pictures of one area, 60 and 40 px apart, and one from elsewhere
    with tempfile.TemporaryDirectory() as t:
        rng = np.random.default_rng(0); fields = [np.full((600, 600), 230.), np.full((600, 600), 230.)]; spots = [[], []]
        for k in (0, 1):
            for p in rng.integers(15, 585, (3000, 2)):
                if all(np.hypot(*(p - q)) > 27 for q in spots[k]):
                    r = rng.integers(5, 9); fields[k][draw.disk(p, r + 4, shape=(600, 600))] = 62; fields[k][draw.disk(p, r, shape=(600, 600))] = 205; spots[k].append(p)
        for n, k, y, x in (('a', 0, 0, 0), ('b', 0, 60, 40), ('c', 1, 0, 0)):
            os.makedirs(os.path.join(t, n)); io.imsave(os.path.join(t, n, n + '.png'), (fields[k][y:y + 400, x:x + 400] + rng.normal(0, 5, (400, 400))).clip(0, 255).astype(np.uint8), check_contrast=False)
            with open(os.path.join(t, n, n + '_fibres.csv'), 'w', encoding='utf-8') as h: h.write('y,x\n' + ''.join(f'{a - y},{b - x}\n' for a, b in spots[k] if 0 <= a - y < 400 and 0 <= b - x < 400))
        o = overlaps(['a', 'b', 'c'], t); assert o['a'].startswith('b (') and o['b'].startswith('a (') and not o['c'], ('overlap', o)
    # folders in folders, equal file names, results kept out of the images, and results of version 1.9 still valid
    with tempfile.TemporaryDirectory() as t:
        for f in ('WT/batch 1/003.ome.tif', 'WT/batch 2/003.tif', 'AxonProof/Samples/x.png', '.hidden/y.png', 'z.png'): os.makedirs(os.path.dirname(os.path.join(t, f)), exist_ok=True); open(os.path.join(t, f), 'w', encoding='utf-8').close()
        assert listing(t)[2] == ['z', 'WT_batch 1_003', 'WT_batch 2_003'] and places(t) == tuple(os.path.join(t, 'AxonProof', f).rstrip('/\\') for f in ('', 'Working files', 'Review')), listing(t)
        d = os.path.join(t, 'results', 'z'); os.makedirs(os.path.join(d, 'second')); io.imsave(os.path.join(d, 'z.png'), small.astype(np.uint8), check_contrast=False)
        for f in ('z_overlay.png', 'z_seg-axon.png', 'z_seg-myelin.png', 'z_fibres.csv', 'z_doubtful.json', 'second/z_seg-myelin.png'): open(os.path.join(d, f), 'w', encoding='utf-8').close()
        write_rois(os.path.join(d, 'z_axons.zip'), small, {1, 2, 3})
        for v, ok in (('1.9', True), ('1.8', False)):
            with open(os.path.join(t, 'results', 'summary.csv'), 'w', encoding='utf-8') as h: h.write(f'image,version,bundle,corrected_by_you\nz,{v},automatic,no\n')
            assert bool(finished(d, 'z')) == ok, v
        assert places(t)[0] == t and listing(t)[2] == ['z', 'WT_batch 1_003', 'WT_batch 2_003'], 'an older study keeps its place'
    flat = np.random.default_rng(0).normal(135, 15, (200, 200)).clip(90, 180); flat[0, :2] = 0, 255; full = np.linspace(0, 255, 40000).reshape(200, 200)
    assert np.ptp(np.percentile(to8(flat.astype(np.uint8)), (1, 99))) > 200 and np.array_equal(to8(full.astype(np.uint8)), full.astype(np.uint8))
    print('self-check ok: g-ratios within 0.03 of the known values in 4 kinds of tissue, ROI files read back correctly')


def compare(rows, path):
    """Example results against the ones stored in the repository. Computers round differently, so small limits are allowed."""
    with open(path, newline='', encoding='utf-8') as h: want = {r['image']: r for r in csv.DictReader(h)}
    bad = [] if {r['image'] for r in rows} == set(want) else ['different images']
    for r in rows:
        for k, limit in (('axons', 2), ('median_g', .005), ('median_g_under2um', .01), ('median_g_2to4um', .01), ('median_g_over4um', .01), ('median_axon_um', .05)):
            if r['image'] in want and abs(r[k] - float(want[r['image']][k])) > limit: bad.append(f"{r['image']} {k} is {r[k]}, expected {want[r['image']][k]}")
    if bad: sys.exit('EXAMPLE DIFFERS:\n  ' + '\n  '.join(bad))
    print('example ok: same results as the published version, within the stated limits')


OURS = {'results', 'review', 'pictures', 'masks', 'tables', 'Combined', 'Samples'}


def places(base):
    """Where a study keeps its results, its working files and its review. Studies measured before 2.2 keep the folders they have."""
    for top in (base, os.path.join(base, 'AxonProof')):
        if any(os.path.exists(os.path.join(top, 'results', f)) for f in ('summary.csv', 'last_run.txt')): return top, os.path.join(top, 'results'), os.path.join(top, 'review')
    return top, os.path.join(top, 'Working files'), os.path.join(top, 'Review')


def listing(base):
    """The images of a study, in its folder and all folders in it (or in its folder images, if there is one). Returns that folder, the
    files, and their names: WT/batch 1/003.tif is called WT_batch 1_003, so that equal file names in two folders stay apart."""
    src = os.path.join(base, 'images') if os.path.isdir(os.path.join(base, 'images')) else base; files = []
    def stop(e): raise e  # a folder that cannot be read must not look empty
    for d, inside, found in os.walk(src, onerror=stop):
        skip = {'AxonProof'} | (OURS if places(d)[0] == d else set())
        inside[:] = sorted(i for i in inside if i not in skip and not i.startswith('.'))
        files += [os.path.relpath(os.path.join(d, f), src) for f in sorted(found) if f.lower().endswith(('.tif', '.tiff', '.png')) and not f.startswith('.')]
    return src, files, [re.sub(r'(\.ome)?\.[^.]+$', '', f, flags=re.I).replace(os.sep, '_') for f in files]


def finished(folder, name):
    """The stored result of an image, or None if it has to be measured: never done, another version, or a file was changed since."""
    f = lambda s: os.path.join(folder, s); row = f(name + '_row.json')
    if os.path.exists(row):
        with open(row, encoding='utf-8') as h: r = json.load(h)
    else:  # version 1.9 kept its results only in the summary
        row = os.path.join(os.path.dirname(folder), 'summary.csv')
        if not os.path.exists(row): return None
        with open(row, newline='', encoding='utf-8') as h: r = next((r for r in csv.DictReader(h) if r['image'] == name), None)
        if not r: return None
    if r['version'] not in SAME or (r['bundle'] == 'drawn') != os.path.exists(f('region.roi')) or (r['corrected_by_you'] == 'yes') != os.path.exists(f('axons_fixed.zip')): return None
    used = [f(name + s) for s in ('_seg-axon.png', '_seg-myelin.png', '_fibres.csv', '_axons.zip', '_doubtful.json')] + [f(f'second/{name}_seg-myelin.png')]
    if not all(map(os.path.exists, used)): return None
    used += [q for q in (f('region.roi'), f('axons_fixed.zip')) if os.path.exists(q)]
    return r if max(map(os.path.getmtime, used)) <= os.path.getmtime(row) + 2 else None


def job(name, folder, px):
    print(f'\nmeasuring {name}', flush=True)  # on a line of its own, AxonDeepSeg may be writing at the same time
    r = process(name, folder, px, lambda p: print(f'\n{name} {p}%', flush=True))
    with open(os.path.join(folder, name + '_row.json'), 'w', encoding='utf-8') as h: json.dump(r, h, default=float)
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--folder', default=HERE); ap.add_argument('--pixel', type=float); ap.add_argument('--test', action='store_true')
    ap.add_argument('--example', action='store_true'); ap.add_argument('--models', action='store_true'); a = ap.parse_args()
    if a.test: return test()
    if a.models: return [model(*m) for m in MODELS] and None
    base = os.path.join(HERE, 'example') if a.example else os.path.abspath(a.folder)
    src, files, names = listing(base); res = places(base)[1]
    if not files: sys.exit(f'no images (.tif, .tiff or .png) in {src}')
    if len(set(names)) < len(names): sys.exit('two images would get the same name; rename one: ' + ', '.join(n for n, k in Counter(names).items() if k > 1))
    jobs, failed, seen, rows, size = [], [], {}, {}, {}
    for f, n in zip(files, names):
        try:
            img, px = load(os.path.join(src, f)); px = px or a.pixel
            if not px: raise ValueError('no pixel size in the file; run again with --pixel')
            if not .15 < px < .3: print(f'WARNING {n}: pixel size {px:.4f} um; this script was tuned at 0.217 (60x)')
            folder = os.path.join(res, n); os.makedirs(folder, exist_ok=True); png = os.path.join(folder, n + '.png')
            twin = seen.setdefault(hashlib.sha256(img.tobytes()).digest(), n)
            if twin != n: raise ValueError(f'same picture as {twin}; skipped so it is not counted twice, remove one')
            if not os.path.exists(png) or not np.array_equal(io.imread(png), img):  # new, or converted differently now
                for old in glob.glob(glob.escape(png[:-4]) + '_seg-*.png') + glob.glob(os.path.join(glob.escape(folder), 'second', '*.png')): os.remove(old)
                io.imsave(png, img, check_contrast=False)
            row = finished(folder, n)
            if row and float(row['pixel_um']) == round(px, 5): rows[n] = row; continue
            jobs.append((n, folder, px)); size[n] = img.size
            copy = os.path.join(folder, 'second', n + '.png')
            if not os.path.exists(copy[:-4] + '_seg-myelin.png'): os.makedirs(os.path.dirname(copy), exist_ok=True); shutil.copy(png, copy)
        except Exception as e: failed.append(f'{n}: {e}')
    if rows: print(f'{len(rows)} image(s) already measured with this version', flush=True)
    batches, room = [], 0
    for j in jobs:  # the first image alone, so that there is soon a result. AxonDeepSeg saves only at the end of a batch
        if len(batches) < 2 or room + size[j[0]] > 2.1e7: batches.append([]); room = 0
        batches[-1].append(j); room += size[j[0]]
    models = [model(*m) for m in MODELS] if jobs else []; done = {}
    # shortcut: assumes a computer with 16 GB, where one whole nerve or four small images fit at a time
    with ProcessPoolExecutor(max(1, min(4, (os.cpu_count() or 2) // 2, len(jobs), int(2.4e7 // max(size.values(), default=1))))) as pool:
        for batch in batches:
            for (name, _, _), path, sub in zip(MODELS, models, ('', 'second')):
                files = [p for n, folder, _ in batch for p in [os.path.join(folder, sub, n + '.png')] if not os.path.exists(p[:-4] + '_seg-myelin.png')]
                if not files: continue
                print(f'\nAxonDeepSeg {name}: {len(files)} image(s)', flush=True)  # the start screen looks for this line
                subprocess.run([os.path.join(os.path.dirname(sys.executable), 'ads_segment'), '--allow-large-images', '-m', path, '-i', *files], cwd=res)
            for n, folder, px in batch:
                if all(os.path.exists(os.path.join(folder, sub, n + '_seg-myelin.png')) for sub in ('', 'second')): done[pool.submit(job, n, folder, px)] = n
                else: failed.append(f'{n}: the AI step did not finish. The reason is in last_run.txt in the working files')
        for q, n in done.items():
            try:
                r = rows[n] = q.result()
                print(f"{n}: {r['axons']} axons ({r['check']} to check), median g-ratio {r['median_g']}" + (f"; {r['automatic_vs_you']}" if r['automatic_vs_you'] else '') + (f"  <-- {r['warning']}" if r['warning'] else ''), flush=True)
            except Exception as e: failed.append(f'{n}: {e}')
    rows = [rows[n] for n in names if n in rows]
    if rows:
        same = overlaps([r['image'] for r in rows], res)
        for r in rows:
            r['shares_fibres_with'] = same[r['image']]
            if same[r['image']]: print(f"SAME AREA: {r['image']} shares fibres with {same[r['image']]}. Do not count them as separate samples")
        with open(os.path.join(res, 'summary.csv'), 'w', newline='', encoding='utf-8') as h:
            w = csv.DictWriter(h, list(dict.fromkeys(k for r in rows for k in r))); w.writeheader(); w.writerows(rows)
        import review
        review.use(base)
        try: review.results(); print('saved ' + places(base)[0])
        except PermissionError as e: failed.append(f'the tables could not be written. Close {os.path.basename(e.filename2 or e.filename)} in Excel, then press View results')
    if failed: sys.exit('NOT DONE:\n  ' + '\n  '.join(failed))
    if a.example: compare(rows, os.path.join(base, 'expected.csv'))


if __name__ == '__main__':
    main()
