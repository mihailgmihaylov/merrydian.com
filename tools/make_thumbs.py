#!/usr/bin/env python3
"""Create 720 px previews for gallery photos (site/wp-content/gallery/<album>/m/).

Run after adding photos to an album:  pip install Pillow && python3 tools/make_thumbs.py
Existing previews are kept. Metadata (EXIF/GPS) is never copied.
"""
from pathlib import Path
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent / 'site' / 'wp-content' / 'gallery'
EXT = {'.jpg', '.jpeg', '.png', '.webp'}
made = 0
for img in sorted(ROOT.glob('*/*')):
    if img.suffix.lower() not in EXT:
        continue
    out = img.parent / 'm' / img.name
    if out.exists():
        continue
    out.parent.mkdir(exist_ok=True)
    with Image.open(img) as im:
        im = ImageOps.exif_transpose(im).convert('RGB')
        im.thumbnail((720, 720 * 3))
        im.save(out, 'JPEG', quality=78, optimize=True, progressive=True)
    made += 1
print(f'{made} previews created')
