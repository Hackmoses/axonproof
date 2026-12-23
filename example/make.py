"""Draws the example nerve, so the repository needs no unpublished tissue. True sizes are in truth.csv."""
import csv, os
import numpy as np, tifffile
from scipy import ndimage as ndi

HERE = os.path.dirname(os.path.abspath(__file__)); H, U, PX = 640, 4, .21667
rng = np.random.default_rng(7)
fine = np.full((H * U, H * U), 205.); yy, xx = np.mgrid[:H * U, :H * U] / U; placed = []
for size in np.sort(rng.lognormal(1.05, .42, 4000).clip(1, 9))[::-1]:  # axon diameters in um, large ones first
    a = size / 2 / PX; g = .5 + .025 * size + rng.normal(0, .03); R = a / g
    for _ in range(12):
        y, x = rng.uniform(20, H - 20, 2)
        if np.hypot(y - H / 2, x - H / 2) + R > H / 2 - 15 or any(np.hypot(y - q, x - p) < R + r + 1.5 for q, p, r, *_ in placed): continue
        placed.append((y, x, R, size, g)); break
nerve = np.hypot(yy - H / 2, xx - H / 2) < H / 2 - 8; fine[nerve] = 165
for y, x, R, size, g in placed:
    b = np.s_[max(int((y - 1.2 * R) * U), 0):int((y + 1.2 * R) * U), max(int((x - 1.2 * R) * U), 0):int((x + 1.2 * R) * U)]
    e, t = rng.uniform(1, 1.12), rng.uniform(0, np.pi); u, v = yy[b] - y, xx[b] - x
    q = np.hypot((u * np.cos(t) + v * np.sin(t)) * e, (v * np.cos(t) - u * np.sin(t)) / e) / R
    fine[b][q < 1] = 55 + rng.normal(0, 4); fine[b][q < g] = 200 + rng.normal(0, 6)
img = ndi.gaussian_filter(fine.reshape(H, U, H, U).mean((1, 3)), 1) + ndi.gaussian_filter(rng.normal(0, 8, (H, H)), 1) + rng.normal(0, 2, (H, H))
os.makedirs(os.path.join(HERE, 'images'), exist_ok=True)
tifffile.imwrite(os.path.join(HERE, 'images', 'drawn_nerve.ome.tif'), (img.clip(0, 255) * 16).astype(np.uint16), compression='zlib',
                 metadata={'axes': 'YX', 'PhysicalSizeX': PX, 'PhysicalSizeXUnit': 'µm', 'PhysicalSizeY': PX, 'PhysicalSizeYUnit': 'µm'})
with open(os.path.join(HERE, 'truth.csv'), 'w', newline='') as h:
    w = csv.writer(h); w.writerow(['x', 'y', 'axon_diameter_um', 'g_ratio'])
    w.writerows([round(x, 1), round(y, 1), round(s, 3), round(g, 3)] for y, x, R, s, g in placed)
print(len(placed), 'axons drawn')
