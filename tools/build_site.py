#!/usr/bin/env python3
"""Generate the HTML of the site from content/ into site/.

Usage:  python3 tools/build_site.py

* content/site.json            – settings: contacts, menu, home page sections, FAQ, albums …
* content/posts/*.html         – journal posts   (JSON front matter in a leading <!-- --> comment)
* content/pages/*.html         – regular pages
* content/events/*.html        – past events (listed in the journal)
* content/redirects.json       – old addresses that point somewhere else

Static files are not touched: site/assets/ (style.css, app.js, fonts) and
site/wp-content/ (photos). Every index.html under site/ is regenerated; old
addresses that are no longer pages become small redirect pages, so links keep working.
Standard library only.
"""
import base64, hashlib, html, json, os, re, shutil, struct
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
CONTENT, SITE = ROOT / 'content', ROOT / 'site'
STATIC_DIRS = {'assets', 'wp-content'}
CFG = json.loads((CONTENT / 'site.json').read_text(encoding='utf-8'))
MONTHS = ['януари', 'февруари', 'март', 'април', 'май', 'юни', 'юли', 'август', 'септември', 'октомври', 'ноември', 'декември']
CATS = {c[0]: c for c in CFG['categories']}
esc = html.escape


# ---------------------------------------------------------------- content

def load(kind):
    items = []
    for f in sorted((CONTENT / kind).glob('*.html')):
        raw = f.read_text(encoding='utf-8')
        m = re.match(r'\s*<!--(.*?)-->\s*', raw, re.S)
        meta = json.loads(m.group(1))
        meta['body'] = raw[m.end():]
        meta['kind'] = kind
        items.append(meta)
    return items


POSTS = load('posts') + load('events')
POSTS.sort(key=lambda p: p.get('date', ''), reverse=True)
PAGES = load('pages')


def human_date(d):
    if not d:
        return ''
    y, m, dd = (int(x) for x in d[:10].split('-'))
    return f'{dd} {MONTHS[m - 1]} {y}'


# ---------------------------------------------------------------- images

@lru_cache(None)
def file_version(path):
    return hashlib.sha256((SITE / path.lstrip('/')).read_bytes()).hexdigest()[:10]


@lru_cache(None)
def listdir(d):
    try:
        return tuple(os.listdir(d))
    except FileNotFoundError:
        return ()


@lru_cache(None)
def img_size(path):
    """(width, height) of a JPEG/PNG under site/, read from the file header."""
    p = SITE / path.lstrip('/')
    try:
        with open(p, 'rb') as f:
            head = f.read(26)
            if head[:8] == b'\x89PNG\r\n\x1a\n':
                return struct.unpack('>II', head[16:24])
            if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
                f.seek(12)
                chunk = f.read(4)
                f.seek(20)
                data = f.read(10)
                if chunk == b'VP8 ':
                    w, h = struct.unpack('<HH', data[6:10])
                    return w & 0x3FFF, h & 0x3FFF
                if chunk == b'VP8L':
                    b = int.from_bytes(data[1:5], 'little')
                    return (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
                if chunk == b'VP8X':
                    return int.from_bytes(data[4:7], 'little') + 1, int.from_bytes(data[7:10], 'little') + 1
                return None
            f.seek(2)
            while True:
                marker = f.read(2)
                if len(marker) < 2 or marker[0] != 0xFF:
                    return None
                if marker[1] in (0xC0, 0xC1, 0xC2):
                    f.read(3)
                    h, w = struct.unpack('>HH', f.read(4))
                    return w, h
                f.seek(struct.unpack('>H', f.read(2))[0] - 2, 1)
    except (OSError, struct.error):
        return None


def variants(path):
    """All stored sizes of an image as [(width, path)], smallest first."""
    d, name = path.rsplit('/', 1)
    stem, ext = os.path.splitext(name)
    out = []
    size = img_size(path)
    if size:
        out.append((size[0], path))
    for sub in ('m', 'l'):  # previews made by tools/make_thumbs.py
        preview = f'{stem}.webp'
        if preview in listdir(SITE / d.lstrip('/') / sub):
            ps = img_size(f'{d}/{sub}/{preview}')
            if ps:
                out.append((ps[0], f'{d}/{sub}/{preview}'))
    base = re.sub(r'-scaled$', '', stem)
    for f in listdir(SITE / d.lstrip('/')):
        m = re.fullmatch(re.escape(base) + r'-(\d+)x(\d+)' + re.escape(ext), f)
        if m and int(m.group(1)) >= 300:
            out.append((int(m.group(1)), f'{d}/{f}'))
    return sorted(set(out))


def pick(path, want=800):
    """Path of the smallest stored size that is at least `want` px wide."""
    vs = variants(path)
    for w, p in vs:
        if w >= want:
            return p
    return vs[-1][1] if vs else path


class Page:
    """Output location of one page; knows how to write links relative to itself."""

    def __init__(self, path):
        self.path = path.strip('/')
        self.pre = '../' * (self.path.count('/') + 1) if self.path else ''

    def link(self, target):
        target, _, frag = target.partition('#')
        target = target.strip('/')
        url = self.pre + (quote(target, safe='/') + '/' if target else '')
        url = url or './'
        return url + ('#' + frag if frag else '')

    def asset(self, path):
        return self.pre + quote(path.lstrip('/'), safe='/%')

    def versioned(self, path):  # ?v=<content hash>, so browsers fetch a changed file at once
        return self.asset(path) + '?v=' + file_version(path)

    def img(self, path, sizes='100vw', want=800, alt='', cls='', eager=False, extra=''):
        vs = variants(path)
        src = pick(path, want)
        srcset = ', '.join(f'{self.asset(p)} {w}w' for w, p in vs)
        wh = img_size(src)
        dims = f' width="{wh[0]}" height="{wh[1]}"' if wh else ''
        return (f'<img src="{self.asset(src)}"' + (f' srcset="{srcset}" sizes="{sizes}"' if len(vs) > 1 else '')
                + f'{dims} alt="{esc(alt)}"' + (f' class="{cls}"' if cls else '')
                + ('' if eager else ' loading="lazy" decoding="async"') + extra + '>')

    def rewrite(self, body):
        """Make root-relative URLs inside stored content relative to this page."""
        def one(u):
            return self.pre + u[1:] if u.startswith('/') and not u.startswith('//') else u
        body = re.sub(r'(href|src)="(/[^"]*)"', lambda m: f'{m.group(1)}="{one(m.group(2))}"', body)
        body = re.sub(r'srcset="([^"]*)"', lambda m: 'srcset="' + ', '.join(
            ' '.join([one(p.split()[0])] + p.split()[1:]) for p in m.group(1).split(',') if p.strip()) + '"', body)
        body = re.sub(r'sizes="[^"]*"', 'sizes="(max-width: 760px) 100vw, 720px"', body)
        return body


# ---------------------------------------------------------------- icons

def icon(name, size=22):
    paths = {
        'home': '<path d="M3 11 12 4l9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
        'courses': '<path d="M2 9l10-5 10 5-10 5z"/><path d="M6 11v5c3 2 9 2 12 0v-5"/>',
        'journal': '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/>',
        'gallery': '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="m21 17-5-5-9 8"/>',
        'contact': '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/>',
        'sun': '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
        'moon': '<path d="M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10z"/>',
        'globe': '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
        'menu': '<path d="M4 7h16M4 12h16M4 17h16"/>',
        'close': '<path d="M6 6l12 12M18 6 6 18"/>',
        'phone': '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"/>',
        'mail': '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
        'fb': '<path d="M14 8h3V4h-3a4 4 0 0 0-4 4v2H7v4h3v6h4v-6h3l1-4h-4V8z"/>',
        'arrow': '<path d="M5 12h14M13 6l6 6-6 6"/>',
        'left': '<path d="M15 6l-6 6 6 6"/>',
        'right': '<path d="M9 6l6 6-6 6"/>',
        'sound': '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12"/>',
        'mute': '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="m17 9 5 5M22 9l-5 5"/>',
    }
    return (f'<svg class="i" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{paths[name]}</svg>')


# ---------------------------------------------------------------- security

GOOGLE_TRANSLATE = 'https://translate.google.com https://translate.googleapis.com https://translate-pa.googleapis.com https://www.gstatic.com'
HCAPTCHA = 'https://hcaptcha.com https://*.hcaptcha.com'


def csp(translate=False, captcha=False):
    """Content-Security-Policy: only this site, the contact form and YouTube.
    Google Translate runs inline scripts in a hidden frame, so a visitor who has chosen
    another language gets a policy that also allows Google and inline scripts.
    The contact page also allows hCaptcha (the form's spam check)."""
    g = ' ' + GOOGLE_TRANSLATE if translate else ''
    h = ' ' + HCAPTCHA if captcha else ''
    return '; '.join([
        "default-src 'self'",
        "script-src 'self'" + (" 'unsafe-inline'" + g if translate else '') + h,
        "style-src 'self' 'unsafe-inline'" + g + h,
        "img-src 'self' data:" + (' https://*.gstatic.com https://*.googleapis.com https://*.google.com' if translate else ''),
        "font-src 'self'",
        "connect-src 'self' https://api.web3forms.com" + (' https://translate.googleapis.com https://translate-pa.googleapis.com' if translate else '') + h,
        "frame-src https://www.youtube-nocookie.com" + (" 'self' https://translate.google.com" if translate else '') + h,
        "form-action https://api.web3forms.com",
        "base-uri 'self'",
        "object-src 'none'",
    ])


def head_js(extra='', captcha=False):
    """The one inline script, run first: picks the security policy, then applies the saved theme."""
    return ("(function(d){var t=/googtrans=\\/bg\\/[a-z]/.test(d.cookie);"
            "d.write('<meta http-equiv=\"Content-Security-Policy\" content=\"'+(t?" + json.dumps(csp(True, captcha))
            + ":" + json.dumps(csp(False, captcha)) + ")+'\">');" + extra
            + "try{var m=localStorage.getItem('md-theme');if(m)d.documentElement.dataset.theme=m}catch(e){}})(document)")


EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')


def hide_emails(page_html):
    """Keep e-mail addresses out of the HTML that spam bots read; app.js puts them back for people."""
    head, sep, body = page_html.partition('<body')
    body = re.sub(r'href="mailto:([^"?]+)"', lambda m: f'href="#" data-e="{m.group(1)[::-1]}"', body)
    body = re.sub(r'>([^<]+)<', lambda m: '>' + EMAIL.sub(
        lambda e: f'<span class="notranslate" data-e="{e.group(0)[::-1]}">{e.group(0).replace("@", " [at] ")}</span>',
        m.group(1)) + '<', body)
    return head + sep + body


# ---------------------------------------------------------------- layout

def layout(pg, title, body, *, desc=None, image=None, tab='', home=False, solid=False, extra_js='', captcha=False):
    full_title = CFG['name'] if home else f'{title} — {CFG["name"]}'
    desc = EMAIL.sub(lambda e: e.group(0).replace('@', ' [at] '), desc or CFG['description'])
    canonical = CFG['url'] + '/' + (quote(pg.path) + '/' if pg.path else '')
    og = CFG['url'] + quote(image) if image else ''
    def nav_item(p, t):
        a = f'<a href="{pg.link(p)}"{" aria-current=page" if p == pg.path else ""}>{esc(t)}</a>'
        sub = CFG.get('nav_sub', {}).get(p)
        if not sub:
            return a
        links = ''.join(f'<a href="{pg.link(sp)}">{esc(st)}</a>' for sp, st in sub)
        return f'<div class="navdd">{a}<div class="dd"><div class="dd-in">{links}</div></div></div>'
    nav = ''.join(nav_item(p, t) for p, t in CFG['nav'])
    menu_gallery = ''.join(f'<a href="{pg.link(p)}">{esc(t)}</a>' for p, t in CFG.get('nav_sub', {}).get('gallery', []))
    langs = ''.join(f'<button type="button" data-lang="{c}"><b>{s}</b> {esc(n)}</button>' for c, s, n in CFG['languages'])
    tabs = ''.join(
        f'<a href="{pg.link(p)}"{" class=on" if k == tab else ""}>{icon(k)}<span>{esc(t)}</span></a>'
        for p, t, k in CFG['tabbar'])
    menu_links = ''.join(f'<a href="{pg.link(p)}">{esc(t)}</a>' for p, t in [('', 'Начало')] + CFG['nav'])
    menu_practices = ''.join(f'<a href="{pg.link(p)}">{esc(t)}</a>' for p, t in CFG['practices'])
    foot_practices = ''.join(f'<li><a href="{pg.link(p)}">{esc(t)}</a></li>' for p, t in CFG['practices'])
    foot_site = ''.join(f'<li><a href="{pg.link(p)}">{esc(t)}</a></li>' for p, t in CFG['nav'] + [('faq', 'Въпроси')])
    phone_href = 'tel:' + CFG['phone'].replace(' ', '')
    fed = CFG['federation']
    fed_btn = f'<a class="fed-btn notranslate" translate="no" href="{fed["url"]}" rel="noopener">{esc(fed["name"])}</a>'
    badge = f'<img class="logo-badge" src="{pg.asset("/assets/img/wyf-badge.webp")}" width="40" height="40" alt="">'
    return hide_emails(f'''<!DOCTYPE html>
<html lang="bg">
<head>
<meta charset="utf-8">
<script>{head_js(extra_js, captcha)}</script>
<meta name="referrer" content="strict-origin-when-cross-origin">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{esc(full_title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canonical}">
<meta property="og:type" content="{'website' if home else 'article'}">
<meta property="og:site_name" content="{esc(CFG['name'])}">
<meta property="og:title" content="{esc(full_title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canonical}">
{f'<meta property="og:image" content="{og}">' if og else ''}
<meta name="theme-color" content="#f5faf7" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0c1d1b" media="(prefers-color-scheme: dark)">
<link rel="icon" href="{pg.asset('/favicon.ico')}" sizes="any">
<link rel="icon" href="{pg.asset('/wp-content/uploads/2018/05/cropped-om-light-1-32x32.png')}" sizes="32x32" type="image/png">
<link rel="icon" href="{pg.asset('/wp-content/uploads/2018/05/cropped-om-light-1-192x192.png')}" sizes="192x192" type="image/png">
<link rel="apple-touch-icon" href="{pg.asset('/wp-content/uploads/2018/05/cropped-om-light-1-180x180.png')}">
<link rel="preload" href="{pg.asset('/assets/fonts/prata-cyrillic.woff2')}" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{pg.versioned('/assets/style.css')}">
</head>
<body class="{'home' if home else ''}{' solid-top' if solid else ''}">
<a class="skip" href="#main">Към съдържанието</a>
<header class="top" id="top">
  <a class="logo notranslate" translate="no" href="{pg.link('')}" aria-label="MerryDiAn — начало">{badge}Merry<span class="di">Di</span><span class="an">An</span></a>
  <nav class="mainnav" aria-label="Основно меню">{nav}</nav>
  <div class="tools">
    {fed_btn}
    <details class="lang">
      <summary aria-label="Език / Language">{icon('globe', 20)}<span data-lang-current>BG</span></summary>
      <div class="lang-menu notranslate" translate="no">{langs}</div>
    </details>
    <button class="iconbtn" type="button" data-theme-toggle aria-label="Светла / тъмна тема">{icon('moon', 20)}{icon('sun', 20)}</button>
    <a class="btn small cta-top" href="{pg.link('contact')}">Запиши се</a>
    <button class="iconbtn menu-btn" type="button" data-menu-open aria-label="Меню">{icon('menu', 22)}</button>
  </div>
</header>
<dialog class="menu" id="menu">
  <button class="iconbtn menu-close" type="button" data-menu-close aria-label="Затвори">{icon('close', 22)}</button>
  {fed_btn}
  <nav class="menu-main">{menu_links}</nav>
  <div class="menu-sub"><div class="eyebrow">Практики</div>{menu_practices}</div>
  <div class="menu-sub"><div class="eyebrow">Галерия</div>{menu_gallery}</div>
  <div class="menu-contact"><a href="{phone_href}">{icon('phone', 18)} {CFG['phone']}</a><a href="mailto:{CFG['email']}">{icon('mail', 18)} {CFG['email']}</a></div>
</dialog>
<main id="main">
{body}
</main>
<footer class="foot">
  <div class="wrap foot-grid">
    <div>
      <a class="logo notranslate" translate="no" href="{pg.link('')}">{badge}Merry<span class="di">Di</span><span class="an">An</span></a>
      <p>Йога, здраве и начин на живот с д-р Мария Дичева. Член на World Yoga Federation и официален посланик на Yoga Alliance International India.</p>
      <a class="fed-logo" href="{fed["url"]}" rel="noopener" aria-label="{esc(fed["name"])}"><img src="{pg.asset("/assets/img/wyf-logo.webp")}" width="220" height="81" alt="{esc(fed["name"])}" loading="lazy"></a>
    </div>
    <div><h3>Практики</h3><ul>{foot_practices}</ul></div>
    <div><h3>Сайт</h3><ul>{foot_site}</ul></div>
    <div><h3>Контакт</h3><ul>
      <li><a href="{phone_href}">{CFG['phone']}</a></li>
      <li><a href="mailto:{CFG['email']}">{CFG['email']}</a></li>
      <li><a href="{CFG['facebook']}" rel="noopener">Facebook</a></li>
    </ul></div>
  </div>
  <div class="wrap foot-bottom"><span>© {date.today().year} {esc(CFG['name'])}</span><span>Преводът на други езици е автоматичен (Google Translate).</span></div>
</footer>
<nav class="tabbar" aria-label="Бърза навигация">{tabs}</nav>
<dialog class="lightbox" id="lightbox" aria-label="Снимка">
  <button class="iconbtn lb-close" type="button" data-lb="close" aria-label="Затвори">{icon('close')}</button>
  <button class="iconbtn lb-prev" type="button" data-lb="prev" aria-label="Предишна">{icon('left')}</button>
  <figure><img alt=""><figcaption></figcaption></figure>
  <button class="iconbtn lb-next" type="button" data-lb="next" aria-label="Следваща">{icon('right')}</button>
</dialog>
<div id="gt-el" hidden></div>
<script src="{pg.versioned('/assets/app.js')}" defer></script>
</body>
</html>
''')


def page_hero(pg, title, *, eyebrow='', image=None, sub='', small=False):
    bg = pg.img(image, want=1600, cls='ph-bg', eager=True, extra=' fetchpriority="high"') if image else ''
    return f'''<section class="phero{' has-img' if image else ''}{' small' if small else ''}">
  {bg}
  <div class="wrap">
    {f'<div class="eyebrow">{eyebrow}</div>' if eyebrow else ''}
    <h1>{esc(title)}</h1>
    {f'<p class="sub">{sub}</p>' if sub else ''}
  </div>
</section>'''


def cta_band(pg):
    return f'''<section class="cta-band">
  <div class="wrap">
    <h2>Готов ли си за първата крачка?</h2>
    <p>Пиши ми за дати, цени и въпроси — отговарям лично.</p>
    <div class="btns"><a class="btn" href="{pg.link('contact')}">Пиши ми {icon('arrow', 18)}</a><a class="btn ghost" href="tel:{CFG['phone'].replace(' ', '')}">{icon('phone', 18)} Обади се</a></div>
  </div>
</section>'''


def card(pg, p):
    c = CATS.get(p.get('cat'), CATS['news'])
    img = pg.img(p['image'], sizes='(max-width: 700px) 92vw, 380px', want=600) if p.get('image') else \
        f'<div class="card-ph">{c[2]}</div>'
    return f'''<a class="card" href="{pg.link(p['path'])}" data-cat="{c[0]}">
  <div class="card-img">{img}</div>
  <div class="card-body">
    <div class="meta"><span class="chip">{c[2]} {c[1]}</span><time datetime="{p.get('date', '')}">{human_date(p.get('date'))}</time></div>
    <h3>{esc(p['title'])}</h3>
    <p>{esc(p.get('excerpt', ''))}</p>
  </div>
</a>'''


def chips(items, all_label='Всички', target=''):
    btns = f'<button type="button" aria-pressed="true" data-f="all">{all_label}</button>' + ''.join(
        f'<button type="button" aria-pressed="false" data-f="{k}">{esc(v)}</button>' for k, v in items)
    return f'<div class="chips" data-filter="{target}" role="toolbar" aria-label="Филтър">{btns}</div>'


def masonry(pg, photos, id_=''):
    """photos: [(path, caption, tag)]"""
    out = []
    for path, cap, tag in photos:
        full = pick(path, 1600)
        out.append(f'<a class="ph" href="{pg.asset(full)}" data-cat="{tag}" data-cap="{esc(cap)}">'
                   f'{pg.img(path, sizes="(max-width: 700px) 46vw, 300px", want=600, alt=cap)}<span>{esc(cap)}</span></a>')
    return f'<div class="masonry" data-lightbox{f" id={id_}" if id_ else ""}>{"".join(out)}</div>'


def video_cards(pg, videos):
    """Our own short films (site/media/video/<file>.mp4 + .jpg poster).
    Nothing is downloaded until the visitor presses play."""
    out = []
    for v in videos:
        base = f'/media/video/{v["file"]}'
        w, h = img_size(base + '.jpg') or (9, 16)
        shape = 'wide' if w > h else 'tall'
        dur = f'<span class="vdur notranslate">{v["dur"]}</span>' if v.get('dur') else ''
        out.append(f'''<figure class="vcard {shape}" data-cat="{v.get('cat', '')}">
  <div class="vbox">{dur}<video controls playsinline preload="none" poster="{pg.asset(base + '.jpg')}" width="{w}" height="{h}" title="{esc(v['title'])}"><source src="{pg.asset(base + '.mp4')}" type="video/mp4"></video></div>
  <figcaption><h3>{esc(v['title'])}</h3><p>{esc(v['text'])}</p></figcaption>
</figure>''')
    return ''.join(out)


def album_photos(album):
    d = SITE / 'wp-content' / 'gallery' / album['dir']
    names = sorted(f for f in listdir(d) if re.search(r'\.(jpe?g|png|webp)$', f, re.I))
    return [(f'/wp-content/gallery/{album["dir"]}/{n}', album['title'], album['dir']) for n in names]


def faq_list(items):
    return ''.join(f'<details{" open" if i == 0 else ""}><summary>{esc(q)}</summary><p>{esc(a)}</p></details>'
                   for i, (q, a) in enumerate(items))


# ---------------------------------------------------------------- pages

def build_home():
    pg = Page('')
    h, st = CFG['hero'], CFG['story']
    slides = []
    for i, (src, alt) in enumerate(h['slides']):
        im = pg.img(src, want=1600, alt=alt, eager=(i == 0), extra=' fetchpriority="high"' if i == 0 else '')
        if i:  # later slides load just before they are shown
            im = im.replace(' src=', ' data-src=').replace(' srcset=', ' data-srcset=').replace(' loading="lazy"', '')
        slides.append(im.replace('<img ', '<img class="on" ' if i == 0 else '<img ', 1))
    dots = ''.join(f'<i{" class=on" if i == 0 else ""}></i>' for i in range(len(slides)))
    nums = ''.join(
        f'<div><b{f" data-n={n}" if n.isdigit() else ""}>{"0" if n.isdigit() else esc(n)}</b>{f"<sup>{s}</sup>" if s else ""}<span>{esc(t)}</span></div>'
        for n, s, t in st['numbers'])
    courses = ''.join(f'''<a class="course rv" href="{pg.link(c['link'])}">
      {pg.img(c['image'], sizes='(max-width: 900px) 92vw, 400px', want=900)}
      <div class="eyebrow">{esc(c['eyebrow'])}</div><h3>{esc(c['title'])}</h3><p>{esc(c['text'])}</p>
      <div class="price"><span>{esc(c['price_label'])}</span><b>{esc(c['price'])}</b></div></a>''' for c in CFG['courses'])
    latest = ''.join(card(pg, p) for p in POSTS[:12])
    g = CFG['home_gallery']
    body = f'''
<section class="hero" aria-label="Въведение">
  <div class="slides" data-slides>{''.join(slides)}</div>
  <div class="hero-in wrap">
    <div class="eyebrow">{h['eyebrow']}</div>
    <h1>{h['title']}</h1>
    <p>{esc(h['text'])}</p>
    <div class="btns"><a class="btn" href="#courses">Виж обученията {icon('arrow', 18)}</a><a class="btn ghost light" href="#breathe">Поеми дъх</a></div>
  </div>
  <div class="dots" aria-hidden="true">{dots}</div>
  <a class="scrollhint" href="#story" aria-label="Надолу"></a>
</section>

<section class="sec" id="story">
  <div class="wrap story">
    <div class="portrait rv">{pg.img(st['image'], sizes='(max-width: 900px) 80vw, 420px', want=700, alt=st['image_alt'])}</div>
    <div class="rv">
      <div class="eyebrow">За мен</div>
      <blockquote>{esc(st['quote'])}</blockquote>
      <p class="lead">{esc(st['text'])}</p>
      <a class="link" href="{pg.link('about')}">Цялата история {icon('arrow', 18)}</a>
    </div>
  </div>
  <div class="wrap"><div class="nums rv">{nums}</div></div>
</section>

<section class="sec tint" id="courses">
  <div class="wrap">
    <div class="sec-head rv"><div><div class="eyebrow">Обучения</div><h2>Избери своя път</h2></div><a class="link" href="{pg.link('yoga-courses')}">Всички курсове {icon('arrow', 18)}</a></div>
    <div class="courses">{courses}</div>
  </div>
</section>

<section class="sec breathe" id="breathe">
  <div class="wrap">
    <div class="eyebrow">Пауза</div>
    <h2>Поеми една минута за себе си</h2>
    <p>Вдишай, докато кръгът расте, задръж дъха, после издишай бавно, докато се свива. Избери ритъм:</p>
    <div class="modes" role="group" aria-label="Ритъм на дишане">
      <button type="button" data-breath="4,4,8" aria-pressed="true"><b class="notranslate" translate="no">4 · 4 · 8</b><small>за начинаещи</small></button>
      <button type="button" data-breath="5,5,10" aria-pressed="false"><b class="notranslate" translate="no">5 · 5 · 10</b><small>за напреднали</small></button>
    </div>
    <div class="orb-box" aria-hidden="true"><div class="orb" data-orb></div><div class="orb-label" data-orb-label>готов?</div></div>
    <div class="count" data-orb-count aria-live="polite"></div>
    <div class="breath-btns">
      <button class="btn" type="button" data-orb-btn>Започни</button>
      <button class="iconbtn" type="button" data-sound aria-pressed="true" aria-label="Звук">{icon('sound', 20)}{icon('mute', 20)}</button>
    </div>
    <p class="breath-note">Със звук: кратък сигнал на всяка секунда и различен тон при всяка смяна.</p>
    <div class="vh" aria-hidden="true"><div data-t="ready">готов?</div><div data-t="in">вдишай</div><div data-t="hold">задръж</div><div data-t="out">издишай</div><div data-t="start">Започни</div><div data-t="stop">Спри</div><div data-t="done">Браво! Няколко минути само за теб 🙏</div></div>
  </div>
</section>

<section class="sec" id="journal">
  <div class="wrap">
    <div class="sec-head rv"><div><div class="eyebrow">Дневник</div><h2>Новини, пътувания и билки</h2></div><a class="link" href="{pg.link('recipes')}">Всички статии {icon('arrow', 18)}</a></div>
    {chips([(c[0], f'{c[2]} {c[1]}') for c in CFG['categories']], target='home-cards')}
    <div class="cards" id="home-cards" data-limit="6">{latest}</div>
  </div>
</section>

<section class="sec tint" id="gallery">
  <div class="wrap">
    <div class="sec-head rv"><div><div class="eyebrow">Галерия</div><h2>Моменти по пътя</h2></div><a class="link" href="{pg.link('gallery')}">Цялата галерия {icon('arrow', 18)}</a></div>
    {chips(g['tags'], target='home-photos')}
    {masonry(pg, g['photos'], 'home-photos')}
  </div>
</section>

<section class="sec" id="video">
  <div class="wrap">
    <div class="sec-head rv"><div><div class="eyebrow">Видео</div><h2>Йога в движение</h2><p class="muted">Кратки филми от курсовете, практиките край морето и в планината — гледай, дишай с мен и опитай сам.</p></div><a class="link" href="{pg.link('gallery-video')}">Всички видеа {icon('arrow', 18)}</a></div>
    <div class="vrow rv">{video_cards(pg, [v for v in CFG['videos'] if v.get('home')])}</div>
  </div>
</section>

<section class="sec" id="faq">
  <div class="wrap faq">
    <div class="rv"><div class="eyebrow">Въпроси</div><h2>Всичко, което искаш да знаеш</h2><p class="muted">Не намираш отговор? <a href="tel:{CFG['phone'].replace(' ', '')}">Обади ми се</a> или виж <a href="{pg.link('faq')}">всички въпроси</a>.</p></div>
    <div class="rv">{faq_list(CFG['faq'][:6])}</div>
  </div>
</section>

<section class="end" id="contact">
  {pg.img(CFG['end_image'], want=1600, cls='end-bg')}
  <div class="wrap">
    <div class="eyebrow">Следващата стъпка</div>
    <h2>Нека започнем.</h2>
    <div class="btns"><a class="btn" href="tel:{CFG['phone'].replace(' ', '')}">{icon('phone', 18)} {CFG['phone']}</a><a class="btn ghost light" href="{pg.link('contact')}">{icon('mail', 18)} Пиши ми</a></div>
    <small>или ми пиши във <a href="{CFG['facebook']}" rel="noopener">Facebook</a></small>
  </div>
</section>'''
    return pg, layout(pg, 'Начало', body, home=True, tab='home', image=h['slides'][0][0])


def build_article(item):
    pg = Page(item['path'])
    is_post = item['kind'] in ('posts', 'events')
    body_html = pg.rewrite(item['body'])
    # header photo: front matter "hero", else the featured image if it is big enough to fill the screen
    hero = item.get('hero')
    if not hero and item.get('image'):
        size = img_size(pick(item['image'], 1600))
        hero = item['image'] if size and size[0] >= 760 else None
    # the featured image is shown in the header; drop it from the top of the text
    if hero and hero == item.get('image'):
        name = re.escape(os.path.splitext(item['image'].rsplit('/', 1)[1])[0].replace('-scaled', ''))
        body_html = re.sub(r'^\s*<p>(<a [^>]*>)?<img [^>]*' + name + r'[^>]*>(</a>)?(<br/?>)?\s*', '<p>', body_html, count=1)
        body_html = re.sub(r'^<p>\s*</p>', '', body_html)
    eyebrow = ''
    if is_post:
        c = CATS.get(item.get('cat'), CATS['news'])
        eyebrow = f'<a href="{pg.link("recipes#" + c[0])}">{c[2]} {c[1]}</a> · {human_date(item.get("date"))}'
        if item['kind'] == 'events' and item.get('when'):
            eyebrow = f'<a href="{pg.link("recipes#" + c[0])}">{c[2]} {c[1]}</a> · {esc(item["when"])}'
    gallery = ''
    if item.get('gallery'):
        album = next(a for a in CFG['albums'] if a['dir'] == item['gallery'])
        gallery = f'<section class="sec"><div class="wrap"><h2 class="h-sec">Снимки</h2>{masonry(pg, album_photos(album))}</div></section>'
    related = ''
    if is_post:
        same = [p for p in POSTS if p.get('cat') == item.get('cat') and p['path'] != item['path']][:3]
        if same:
            related = (f'<section class="sec tint"><div class="wrap"><div class="sec-head"><div><div class="eyebrow">Още от дневника</div>'
                       f'<h2>Може да те заинтересува</h2></div><a class="link" href="{pg.link("recipes")}">Всички статии {icon("arrow", 18)}</a></div>'
                       f'<div class="cards">{"".join(card(pg, p) for p in same)}</div></div></section>')
    tab = 'journal' if is_post else ('courses' if item['path'] == 'yoga-courses' else '')
    body = (page_hero(pg, item['title'], eyebrow=eyebrow, image=hero)
            + f'<article class="sec"><div class="wrap prose" data-lightbox>{body_html}</div></article>'
            + gallery + related + cta_band(pg))
    return pg, layout(pg, item['title'], body, desc=item.get('excerpt'), image=item.get('image'), tab=tab)


def build_journal():
    pg = Page('recipes')
    cards = ''.join(card(pg, p) for p in POSTS)
    body = (page_hero(pg, 'Дневник', eyebrow='Новини · Пътувания · Билки',
                      sub='Курсове, йога приключения, рецепти от природата и новини — всичко на едно място.')
            + f'''<section class="sec"><div class="wrap">
  {chips([(c[0], f'{c[2]} {c[1]}') for c in CFG['categories']], target='all-cards')}
  <div class="cards" id="all-cards">{cards}</div>
</div></section>''' + cta_band(pg))
    return pg, layout(pg, 'Дневник', body, tab='journal')


def video_info(v):
    base = f'/media/video/{v["file"]}'
    w, h = img_size(base + '.jpg') or (9, 16)
    return base, w, h


def youtube_list(item):
    """[(id, title)] of the YouTube clips in content/pages/gallery-video.html"""
    return re.findall(r'embed/([\w-]+)" title="([^"]*)"', item['body'])


def build_video_page(item):
    """Видео галерия: a moving header, topic filters, my videos and the YouTube clips in one grid."""
    pg = Page(item['path'])
    vids, yt = CFG['videos'], youtube_list(item)
    total = sum(int(v['dur'].split(':')[0]) * 60 + int(v['dur'].split(':')[1]) for v in vids) // 60
    yt_cards = ''.join(f'''<figure class="vcard wide" data-cat="youtube">
  <div class="vbox"><iframe loading="lazy" allow="accelerometer; encrypted-media; gyroscope; picture-in-picture" allowfullscreen src="https://www.youtube-nocookie.com/embed/{i}" title="{esc(t)}"></iframe></div>
  <figcaption><h3>{esc(t)}</h3><p>YouTube</p></figcaption></figure>''' for i, t in yt)
    sub = f'{len(vids)} видеа и около {total} минути практика — от курсовете, морето и планината.'
    bg, _, _ = video_info(next(v for v in vids if v['file'] == 'joga-po-zalez'))
    body = (f'''<section class="phero has-img vhero">
  <video class="ph-bg" data-bgvideo autoplay muted loop playsinline preload="auto" poster="{pg.asset(bg + '.jpg')}" src="{pg.asset(bg + '.mp4')}" aria-hidden="true"></video>
  <div class="wrap"><div class="eyebrow">Йога в движение</div><h1>Видео галерия</h1><p class="sub">{sub}</p>
  <div class="btns"><a class="btn" href="#videos">Гледай</a></div></div>
</section>
<section class="sec" id="videos"><div class="wrap">
  <div class="sec-head"><div><div class="eyebrow">Моите видеа</div><h2>Избери тема</h2></div></div>
  {chips(CFG['video_cats'] + [('youtube', 'YouTube')], target='all-videos')}
  <div class="vgrid" id="all-videos">{video_cards(pg, vids)}{yt_cards}</div>
</div></section>''')
    return pg, layout(pg, 'Видео галерия', body + cta_band(pg), desc=sub, image=video_info(vids[0])[0] + '.jpg', tab='gallery')


def build_gallery_hub():
    pg = Page('gallery')
    albums, every = [], []
    for a in CFG['albums']:
        photos = album_photos(a)
        every += photos
        albums.append(f'''<a class="album" href="{pg.link(a['path'])}">
  {pg.img(photos[0][0], sizes='(max-width: 700px) 70vw, 300px', want=600)}
  <div><h3>{esc(a['title'])}</h3><span>{len(photos)} снимки</span></div></a>''')
    body = (page_hero(pg, 'Галерия', eyebrow=f'{len(every)} снимки', sub='Индия, планините, морето и усмивките по пътя.')
            + f'''<section class="sec" id="albums"><div class="wrap">
  <h2 class="h-sec">Албуми</h2>
  <div class="albums">{''.join(albums)}</div>
</div></section>
<section class="sec tint" id="photos"><div class="wrap">
  <div class="sec-head"><div><div class="eyebrow">Всички снимки</div><h2>Разгледай</h2></div><a class="link" href="{pg.link('gallery-video')}">Видео галерия {icon('arrow', 18)}</a></div>
  {chips([(a['dir'], a['title']) for a in CFG['albums']], target='all-photos')}
  {masonry(pg, every, 'all-photos')}
</div></section>''')
    return pg, layout(pg, 'Галерия', body, tab='gallery')


def build_album(a):
    pg = Page(a['path'])
    photos = album_photos(a)
    body = (page_hero(pg, a['title'], eyebrow=f'<a href="{pg.link("gallery")}">Галерия</a> · {len(photos)} снимки',
                      image=photos[0][0], small=True)
            + f'<section class="sec"><div class="wrap">{masonry(pg, photos)}</div></section>' + cta_band(pg))
    return pg, layout(pg, a['title'], body, tab='gallery', image=photos[0][0])


def build_contact(item):
    pg = Page('contact')
    phone_href = 'tel:' + CFG['phone'].replace(' ', '')
    topics = ['Курс за йога инструктори', 'Детска йога', 'Медитация', 'Онлайн йога', 'Йога приключение', 'Корпоративна йога', 'Друго']
    body = page_hero(pg, 'Контакт', eyebrow='Отговарям лично', sub='Обади се, пиши ми или попълни формата — ще се свържа с теб в рамките на деня.') + f'''
<section class="sec"><div class="wrap contact">
  <div class="contact-cards">
    <a class="ccard" href="{phone_href}">{icon('phone')}<div><b>Телефон</b><span>{CFG['phone']}</span></div></a>
    <a class="ccard" href="mailto:{CFG['email']}">{icon('mail')}<div><b>Имейл</b><span>{CFG['email']}</span></div></a>
    <a class="ccard" href="{CFG['facebook']}" rel="noopener">{icon('fb')}<div><b>Facebook</b><span>MerryDiAn Yoga &amp; Health</span></div></a>
  </div>
  <form class="form" action="https://api.web3forms.com/submit" method="POST" data-form>
    <input type="hidden" name="access_key" value="{CFG['web3forms_key']}">
    <input type="hidden" name="subject" value="Ново съобщение от merrydian.com">
    <input type="hidden" name="from_name" value="merrydian.com">
    <input type="checkbox" name="botcheck" class="hp" tabindex="-1" autocomplete="off">
    <div class="row2">
      <label>Име<input name="name" required maxlength="200" autocomplete="name"></label>
      <label><span>Телефон <small>(по желание)</small></span><input name="phone" type="tel" maxlength="40" autocomplete="tel"></label>
    </div>
    <label>Имейл<input name="email" type="email" required maxlength="200" autocomplete="email"></label>
    <label>Относно<select name="topic">{''.join(f'<option>{t}</option>' for t in topics)}</select></label>
    <label>Съобщение<textarea name="message" rows="6" required maxlength="3000"></textarea></label>
    <div class="h-captcha" data-sitekey="{CFG['hcaptcha_sitekey']}" data-hl="bg"></div>
    <button class="btn" type="submit">Изпрати {icon('arrow', 18)}</button>
    <p class="form-status" data-form-status role="status"></p>
  </form>
</div></section>''' + f'''<section class="sec tint"><div class="wrap faq">
  <div><div class="eyebrow">Въпроси</div><h2>Преди да пишеш</h2></div><div>{faq_list(CFG['faq'][:4])}</div>
</div></section>'''
    return pg, layout(pg, 'Контакт', body, tab='contact', captcha=True)


def build_faq():
    pg = Page('faq')
    body = (page_hero(pg, 'Често задавани въпроси', eyebrow='Въпроси', small=True)
            + f'<section class="sec"><div class="wrap narrow">{faq_list(CFG["faq"])}</div></section>' + cta_band(pg))
    return pg, layout(pg, 'Често задавани въпроси', body)


def build_404():
    pg = Page('')
    body = f'''<section class="phero"><div class="wrap"><div class="eyebrow">404</div><h1>Тази страница я няма</h1>
<p class="sub">Може би е преместена. Опитай от <a href="./">началната страница</a> или <a href="recipes/">дневника</a>.</p></div></section>'''
    # 404.html is served for any missing address, so resolve links from the site root
    base = r"""d.write('<base href="'+(location.pathname.match(/^\/merrydian\.com\//)?'/merrydian.com/':'/')+'">');"""
    return layout(pg, 'Страницата не е намерена', body, extra_js=base)


def redirect_page(src, target):
    pg = Page(src)
    url = pg.link(target)
    return (f'<!DOCTYPE html>\n<!-- redirect: {target} -->\n<html lang="bg"><head><meta charset="utf-8">'
            f'<title>Пренасочване…</title><meta name="robots" content="noindex">'
            f'<link rel="canonical" href="{CFG["url"]}/{quote(target.split("#")[0]) + "/" if target else ""}">'
            f'<meta http-equiv="refresh" content="0; url={url}"></head>'
            f'<body><p><a href="{url}">Страницата е преместена — продължи тук.</a></p></body></html>\n')


# ---------------------------------------------------------------- main

def main():
    # remember every address the site had, so none of them breaks
    old = {}
    for f in SITE.rglob('index.html'):
        rel = f.parent.relative_to(SITE).as_posix()
        rel = '' if rel == '.' else rel
        if rel.split('/')[0] in STATIC_DIRS:
            continue
        m = re.search(r'<!-- redirect: (.*?) -->', f.read_text(encoding='utf-8', errors='ignore')[:300])
        old[rel] = m.group(1) if m else None
        f.unlink()
    for d in sorted((p for p in SITE.rglob('*') if p.is_dir()), key=lambda p: -len(p.parts)):
        if d.relative_to(SITE).parts[0] not in STATIC_DIRS and not any(d.iterdir()):
            d.rmdir()

    pages = [build_home(), build_journal(), build_gallery_hub(), build_faq()]
    pages += [build_album(a) for a in CFG['albums'] if not any(a['path'] == p['path'] for p in PAGES)]
    for item in PAGES:
        if item['path'] == 'gallery-video':
            pages.append(build_video_page(item))
            continue
        pages.append(build_contact(item) if item['path'] == 'contact' else build_article(item))
    pages += [build_article(p) for p in POSTS]

    written = set()
    for pg, out in pages:
        dest = SITE / pg.path / 'index.html'
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(out, encoding='utf-8')
        written.add(pg.path)
    (SITE / '404.html').write_text(build_404(), encoding='utf-8')

    redirects = {**old, **json.loads((CONTENT / 'redirects.json').read_text(encoding='utf-8')), **CFG['redirects']}
    n_redirects = 0
    for src, target in redirects.items():
        if src in written:
            continue
        if target is None:  # nearest page above it, e.g. a gallery's old /nggallery/page/2/
            parts = src.split('/')
            target = next(('/'.join(parts[:i]) for i in range(len(parts) - 1, 0, -1) if '/'.join(parts[:i]) in written), '')
            if src.startswith('category/'):
                target = 'recipes'
        dest = SITE / src / 'index.html'
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(redirect_page(src, target), encoding='utf-8')
        n_redirects += 1

    urls = ''.join(f'<url><loc>{CFG["url"]}/{quote(p) + "/" if p else ""}</loc></url>\n' for p in sorted(written))
    (SITE / 'sitemap.xml').write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n', encoding='utf-8')
    (SITE / 'robots.txt').write_text(f'User-agent: *\nAllow: /\n\nSitemap: {CFG["url"]}/sitemap.xml\n', encoding='utf-8')
    (SITE / '.nojekyll').touch()
    print(f'{len(written)} pages, {n_redirects} redirects')


if __name__ == '__main__':
    main()
