#!/usr/bin/env python3
"""One-time import: turn the static WordPress export into clean content files.

Usage: extract_content.py SITE_DIR CONTENT_DIR

Reads the archived HTML pages (as produced by build_static.py) and writes one
file per post / page / event to CONTENT_DIR/{posts,pages,events}/. Each file
starts with a JSON front-matter block inside an HTML comment, followed by the
cleaned article HTML. Internal links and images are stored root-relative
("/wp-content/...") and are made relative again by build_site.py.

Requires beautifulsoup4 + lxml. Only needed again if the archive is re-imported.
"""
import json, re, sys
from pathlib import Path
from urllib.parse import urljoin, unquote, urlsplit
from bs4 import BeautifulSoup, Comment, NavigableString

SITE, OUT = Path(sys.argv[1]), Path(sys.argv[2])

KEEP_ATTRS = {
    'a': {'href', 'title'},
    'img': {'src', 'srcset', 'sizes', 'alt', 'width', 'height'},
    'iframe': {'src', 'title', 'allow', 'allowfullscreen', 'width', 'height'},
    'td': {'colspan', 'rowspan'}, 'th': {'colspan', 'rowspan'},
    'ol': {'start'},
}
UNWRAP = {'div', 'span', 'font', 'section', 'article', 'center', 'u', 'abbr', 'label'}
DROP_SEL = ['script', 'style', 'noscript', 'form', 'input', 'textarea', 'button',
            '.ngg-galleryoverview', '.slideshowlink', '.ngg-navigation', '.sharedaddy',
            'iframe.wp-embedded-content', '.tribe-events', '.screen-reader-text']

HERBS = r'кантарион|вино|равнец|смола|билка|коприва|гастрит'
COURSES = r'инструктор|курс|обучени|teacher|семинар|медитаци'
RETREATS = r'поход|уикенд|лагер|ритрийт|приключен|адвенч|retreat|релакс|diving|(?<![а-я])спа(?![а-я])'


def category(title):
    t = title.lower()
    for name, rx in (('herbs', HERBS), ('courses', COURSES), ('retreats', RETREATS)):
        if re.search(rx, t):
            return name
    return 'news'


def nice_title(t):
    """Sentence-case titles that were typed in ALL CAPS."""
    t = re.sub(r'\s+', ' ', t).strip()
    letters = [c for c in t if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.6:
        t = t[0] + t[1:].lower()
    else:  # shouted words inside an otherwise normal title ("БОРОВА СМОЛА като ...")
        t = re.sub(r'(?<=.)\b[А-ЯЁ]{3,}\b', lambda m: m.group(0).lower(), t)
        t = re.sub(r'(?<=[а-я] )[А-Я]{1,2}\b(?= [а-я])', lambda m: m.group(0).lower(), t)
        t = re.sub(r'^([А-ЯЁ])([А-ЯЁ]{2,})\b', lambda m: m.group(1) + m.group(2).lower(), t)
    for word in ('Yoga Alliance International India', 'Yoga Alliance International', 'Yoga Alliance',
                     'YAI', 'Long Beach Resort', 'SPA', 'СПА', 'Borovets Hills', 'Art of Living', 'FitStone',
                     'Мария Дичева', 'Родопа', 'Родопи', 'Тригард', 'Триград', 'Банско', 'Добринище',
                     'Рила', 'Смолян', 'Босна и Херцеговина', 'Шкорпиловци', 'Мира Мар', 'Каваците',
                     'Германския манастир', 'Свети Георги', 'Изток', 'South Park Gym', 'India'):
        t = re.sub(r'\b' + re.escape(word) + r'\b', word, t, flags=re.I)
    return t


def root_url(page_path, url):
    """Resolve a link found on page_path to a root-relative URL (or keep it external)."""
    if not url or url.startswith(('mailto:', 'tel:', '#', 'javascript:', 'data:')):
        return url
    if re.match(r'https?://(www\.)?merrydian\.com', url):
        url = re.sub(r'https?://(www\.)?merrydian\.com', '', url) or '/'
    if re.match(r'^[a-z]+:', url) or url.startswith('//'):
        return url
    return urljoin('/' + page_path, url)


def clean(node, page_path):
    for sel in DROP_SEL:
        for t in node.select(sel):
            t.decompose()
    for c in node.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    # oEmbed leftovers: <blockquote class="wp-embedded-content"><a>..</a></blockquote> -> plain link paragraph
    for bq in node.select('blockquote.wp-embedded-content'):
        bq.name = 'p'
    for h in node.find_all('h1'):
        h.name = 'h2'
    for t in node.find_all(True):
        if t.name in UNWRAP:
            t.unwrap()
    for t in node.find_all(True):
        keep = KEEP_ATTRS.get(t.name, set())
        for a in list(t.attrs):
            if a not in keep:
                del t[a]
        if t.name == 'a' and t.get('href'):
            t['href'] = root_url(page_path, t['href'].replace('#not-set:all', ''))
        if t.name in ('img', 'iframe') and t.get('src'):
            t['src'] = root_url(page_path, t['src'])
            if t.name == 'img':
                t['loading'] = 'lazy'
        if t.get('srcset'):
            t['srcset'] = ', '.join(
                ' '.join([root_url(page_path, p.split()[0])] + p.split()[1:])
                for p in t['srcset'].split(',') if p.strip())
    # drop empty paragraphs / headings and duplicate line breaks
    for t in node.find_all(['p', 'h2', 'h3', 'h4', 'strong', 'em', 'b', 'i', 'a']):
        if not t.get_text(strip=True).replace('\xa0', '') and not t.find(['img', 'iframe']):
            t.decompose()
    html = node.decode_contents()
    html = re.sub(r'(<br/?>\s*){2,}', '<br/>', html)
    html = re.sub(r'<p>\s*(<br/?>\s*)+', '<p>', html)
    html = re.sub(r'(<br/?>\s*)+</p>', '</p>', html)
    html = re.sub(r'\n{3,}', '\n\n', html)
    return html.strip()


def excerpt(html, n=220):
    text = re.sub(r'\s+', ' ', BeautifulSoup(html, 'lxml').get_text(' ')).strip()
    return text if len(text) <= n else text[:n].rsplit(' ', 1)[0] + '…'


def first_image(html):
    m = re.search(r'<img[^>]+src="([^"]+)"', html)
    return m.group(1) if m else None


def write(kind, name, meta, body):
    d = OUT / kind
    d.mkdir(parents=True, exist_ok=True)
    fm = json.dumps(meta, ensure_ascii=False, indent=2)
    (d / f'{name}.html').write_text(f'<!--\n{fm}\n-->\n{body}\n', encoding='utf-8')


# Pages whose content is replaced by the new templates or that were empty WordPress leftovers.
SKIP_PAGES = {'', 'faq', 'categories', 'tags', 'locations', 'събития', 'schedule',
              'gallery-yoga-practices', 'gallery/random-images'}
GALLERY_OF = {'yoga-for-adults': 'healthy-team-building-activities',
              'summer-trip-2017': 'summer-trip-2017',
              'йога-на-каваците-в-апартхотел-мира-мар': 'mira-mar-06-2018'}

seen_events = {}
redirects = {}
for f in sorted(SITE.glob('**/index.html')):
    rel = f.parent.relative_to(SITE).as_posix()
    rel = '' if rel == '.' else rel
    if rel.startswith(('_proto', 'wp-content', 'assets')) or '/nggallery' in rel or '/page/' in rel:
        continue
    soup = BeautifulSoup(f.read_text(encoding='utf-8'), 'lxml')
    body_cls = set(soup.body.get('class', []))
    page_path = rel + '/' if rel else ''
    slug = rel.split('/')[-1]

    if 'single-tribe_events' in body_cls:
        title = nice_title(soup.select_one('h1').get_text(' ', strip=True))
        if title in seen_events:
            redirects[rel] = seen_events[title]
            continue
        seen_events[title] = rel
        desc = soup.select_one('.tribe-events-single-event-description')
        start = soup.select_one('abbr.dtstart')
        end = soup.select_one('abbr.dtend')
        venue = soup.select_one('.tribe-venue')
        when = soup.select_one('.tribe-events-schedule')
        html = clean(desc, page_path) if desc else ''
        meta = {'title': title, 'path': rel, 'date': start['title'] if start else '',
                'end': end['title'] if end else '', 'when': when.get_text(' ', strip=True) if when else '',
                'venue': venue.get_text(' ', strip=True) if venue else '',
                'cat': category(title), 'image': first_image(html), 'excerpt': excerpt(html)}
        write('events', slug, meta, html)
        continue

    if 'single-post' in body_cls or ('page' in body_cls and 'home' not in body_cls):
        if rel in SKIP_PAGES:
            continue
        art = soup.select_one('#primary article') or soup.select_one('article')
        content = art.select_one('.entry-content') if art else None
        if content is None:
            continue
        title = nice_title(art.select_one('.entry-title').get_text(' ', strip=True))
        thumb = art.select_one('.entry-thumb img')
        image = None
        if thumb:
            src = thumb.get('src')
            if thumb.get('srcset'):  # largest candidate = original
                cands = [p.split() for p in thumb['srcset'].split(',') if p.strip()]
                src = max(cands, key=lambda c: int(c[1][:-1]) if len(c) > 1 else 0)[0]
            image = root_url(page_path, src)
        html = clean(content, page_path)
        image = image or first_image(html)
        meta = {'title': title, 'path': rel}
        if 'single-post' in body_cls:
            t = art.select_one('time.entry-date')
            meta.update({'date': t['datetime'][:10] if t else '', 'cat': category(title)})
            kind = 'posts'
        else:
            kind = 'pages'
        meta.update({'image': image, 'excerpt': excerpt(html)})
        if rel in GALLERY_OF:
            meta['gallery'] = GALLERY_OF[rel]
        write(kind, slug, meta, html)

# Events that duplicate a post or page point to it; the tiny 2017 studio listings
# (just a date and a price) point to the journal.
def front(p):
    return json.loads(p.read_text(encoding='utf-8').split('-->', 1)[0][4:])

by_title = {front(p)['title']: front(p)['path'] for k in ('posts', 'pages') for p in (OUT / k).glob('*.html')}
for p in list((OUT / 'events').glob('*.html')):
    m = front(p)
    target = by_title.get(m['title']) or (None if p.stat().st_size > 500 else 'recipes')
    if target:
        redirects[m['path']] = target
        p.unlink()
for k, v in list(redirects.items()):  # follow chains
    while v in redirects:
        v = redirects[v]
    redirects[k] = v

(OUT / 'redirects.json').write_text(json.dumps(redirects, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('done', {k.name: len(list(k.glob('*.html'))) for k in OUT.iterdir() if k.is_dir()}, 'dup events', len(redirects))
