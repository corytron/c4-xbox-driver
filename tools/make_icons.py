#!/usr/bin/env python3
"""Draw the driver's icons: a faceted, hard-edged pixel-art console tower.

Original art: a tall dark box seen three-quarters from above, three flat
facets (front, side, top), a round vent on the top with a green glow, a
power light. No logo. Every size is drawn natively on a pixel grid (no
smoothing), so the edges stay sharp at 16 px and at 1024 px.
"""
import os
import sys
from concurrent.futures import ProcessPoolExecutor

from PIL import Image, ImageDraw

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                    "src", "xbox_series_x", "www")

FRONT = (24, 26, 29, 255)
SIDE = (44, 47, 52, 255)
TOP = (66, 71, 78, 255)
EDGE = (120, 128, 138, 255)
VENT = (8, 9, 10, 255)
GLOW = (16, 124, 16, 255)
GLOW_HI = (92, 200, 70, 255)
LIGHT = (235, 240, 245, 255)
SLOT = (10, 11, 12, 255)

# Normalised geometry on a 0..1 square.
FRONT_F = [(0.19, 0.31), (0.57, 0.31), (0.57, 0.95), (0.19, 0.95)]
SIDE_F = [(0.57, 0.31), (0.81, 0.17), (0.81, 0.81), (0.57, 0.95)]
TOP_F = [(0.19, 0.31), (0.43, 0.17), (0.81, 0.17), (0.57, 0.31)]


def grid(size):
	"""Pixel art grid: 16 cells for the tree icon, 32 for the rest."""
	return 16 if size <= 16 else 32


def draw(size):
	cells = grid(size)
	img = Image.new("RGBA", (cells, cells), (0, 0, 0, 0))
	d = ImageDraw.Draw(img)

	def pts(poly):
		return [(round(x * cells), round(y * cells)) for x, y in poly]

	d.polygon(pts(FRONT_F), fill=FRONT)
	d.polygon(pts(SIDE_F), fill=SIDE)
	d.polygon(pts(TOP_F), fill=TOP)

	# The vent: the top facet inset twice about its centre, a green ring of
	# glow around a dark core; flat facets like the box itself.
	cx = sum(x for x, _ in TOP_F) / 4
	cy = sum(y for _, y in TOP_F) / 4

	def inset(k):
		return [(cx + (x - cx) * k, cy + (y - cy) * k) for x, y in TOP_F]

	d.polygon(pts(inset(0.72)), fill=GLOW)
	if cells >= 32:
		d.polygon(pts(inset(0.46)), fill=VENT)
		d.line(pts(inset(0.72)[1:3]), fill=GLOW_HI)

	# The edge highlight where front meets side and top: one clean line.
	e = pts([(0.57, 0.31), (0.57, 0.95)])
	d.line(e, fill=EDGE)
	d.line(pts([(0.19, 0.31), (0.57, 0.31)]), fill=EDGE)
	d.line(pts([(0.57, 0.31), (0.81, 0.17)]), fill=EDGE)

	# Front details: a power light near the top, a disc slot down the left.
	px, py = round(0.26 * cells), round(0.37 * cells)
	d.point((px, py), fill=LIGHT)
	if cells >= 32:
		d.point((px + 1, py), fill=LIGHT)
		d.line([(round(0.25 * cells), round(0.50 * cells)),
		        (round(0.25 * cells), round(0.86 * cells))], fill=SLOT)

	return img.resize((size, size), Image.NEAREST)


TARGETS = [("images/devices_sm/xbox_series_x_16.png", 16),
           ("images/devices_lg/xbox_series_x_32.png", 32)] + [
	("icons/xbox_series_x_%d.png" % s, s) for s in (70, 90, 300, 512, 1024)]


def render(target):
	rel, size = target
	path = os.path.join(ROOT, rel)
	os.makedirs(os.path.dirname(path), exist_ok=True)
	# 96 DPI, which the Composer tree icons require (Fundamentals 19/_1).
	draw(size).save(path, dpi=(96, 96), optimize=True)
	return rel


if __name__ == "__main__":
	with ProcessPoolExecutor(int(os.environ.get("JOBS", os.cpu_count()))) as ex:
		for rel in ex.map(render, TARGETS):
			print(rel)
	sys.exit(0)
