#!/usr/bin/env python3
"""Create fast WebP previews of photos.

    pip install Pillow && python3 tools/make_thumbs.py

* every gallery photo (site/wp-content/gallery/<album>/)  -> <album>/m/<name>.webp, 720 px wide
* every photo used as a full-screen/header image (hero slides, course cards, page "hero"
  and "image" in content/)                                -> <folder>/l/<name>.webp, 1400 px wide

build_site.py adds these to each image's srcset, so browsers download the smallest
size that is sharp enough. Existing previews are kept; metadata (EXIF/GPS) is never copied.
"""
import json, re
from pathlib import Path
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / 'site'
EXT = {'.jpg', '.jpeg', '.png', '.webp'}


def preview(src, sub, width):
    out = src.parent / sub / (src.stem + '.webp')
    if out.exists():
        return 0
    with Image.open(src) as im:
        if im.width <= width and sub == 'l':
            return 0  # already small enough
        im = ImageOps.exif_transpose(im).convert('RGB')
        im.thumbnail((width, width * 3))
        out.parent.mkdir(exist_ok=True)
        im.save(out, 'WEBP', quality=76, method=6)
    return 1


made = 0
for img in sorted((SITE / 'wp-content' / 'gallery').glob('*/*')):
    if img.suffix.lower() in EXT:
        made += preview(img, 'm', 720)

# large images: every photo path mentioned in site.json or as "hero"/"image" in content files
text = (ROOT / 'content' / 'site.json').read_text(encoding='utf-8')
for f in (ROOT / 'content').glob('*/*.html'):
    head = f.read_text(encoding='utf-8').split('-->', 1)[0]
    text += '\n' + '\n'.join(re.findall(r'"(?:hero|image)": "([^"]+)"', head))
for path in sorted(set(re.findall(r'/wp-content/[^"\s]+\.(?:jpe?g|png)', text, re.I))):
    src = SITE / path.lstrip('/')
    if src.exists():
        made += preview(src, 'l', 1400)
print(f'{made} previews created')
