#!/usr/bin/env python3
"""Turn a wget crawl of the WordPress site into a clean static site.

Usage:
    build_static.py CRAWL_DIR WP_ROOT OUT_DIR

CRAWL_DIR  directory produced by wget (the one containing index.html)
WP_ROOT    extracted WordPress install (used to copy theme/plugin assets
           that the crawl skipped because they carry ?ver= query strings)
OUT_DIR    destination for the static site (recreated)

What it does:
  * copies crawled pages/media, dropping junk and dynamic-only pages
  * removes WordPress internals (REST/oEmbed/xmlrpc links, generator tags,
    ajax endpoints, nonces), analytics, reCAPTCHA, Akismet, Facebook SDK
  * replaces Contact Form 7 forms with a Web3Forms form
  * replaces WordPress search with a DuckDuckGo site search
  * rewrites every internal URL to a relative one, stripping query strings,
    and pulls any referenced asset (plus CSS url() dependencies) from WP_ROOT
"""
import os
import posixpath
import re
import shutil
import sys
import urllib.parse
import urllib.request

from bs4 import BeautifulSoup, Comment

SITE = "merrydian.com"
CANONICAL = "https://merrydian.com"
WEB3FORMS_KEY = "YOUR_WEB3FORMS_ACCESS_KEY"

# Pages that make no sense on a static site or are junk.
DROP_DIRS = {
    "author",  # /author/admin/ redirects home; wget stored the homepage there
    "my-bookings", "thank-you-for-booking", "wpbc-booking", "wpbc-booking-received",
} | {"x"} | {f"x-{i}" for i in range(2, 13)}

HOST_RE = re.compile(r"^(?:https?:)?//(?:www\.)?merrydian\.com(?=/|$)", re.I)

# Script src fragments to drop entirely.
DROP_SCRIPT_SRC = [
    "recaptcha", "turnstile", "contact-form-7", "akismet", "connect.facebook.net",
    "facebook-pagelike-widget", "googletagmanager", "google-analytics", "gtag",
    "exactmetrics", "monsterinsights",
    "wp-fullcalendar", "admin-ajax", "wp-polyfill", "/dist/hooks", "/dist/i18n",
    "wp-embed",
    # Events Calendar view JS only drives AJAX navigation; pages are pre-rendered
    "the-events-calendar/build/js/views/",
]
# Inline script content markers to drop.
DROP_INLINE = [
    "admin-ajax", "wp-json", "nonce", "recaptcha", "wpcf7", "ak_js", "gtag(",
    "GoogleAnalyticsObject", "_gaq", "fbq(", "WPFC",
    "wp.i18n", "speculationrules", "tribe_l10n", "uiBackCompat",
]
DROP_LINK_REL = {"pingback", "EditURI", "wlwmanifest", "https://api.w.org/", "shortlink",
                 "https://theeventscalendar.com/", "profile", "dns-prefetch", "preconnect"}
DROP_STYLE_HREF = ["contact-form-7", "facebook-pagelike-widget", "wp-fullcalendar",
                   "jquery-ui/smoothness"]
DROP_META_NAMES = {"generator", "et-api-version", "et-api-origin", "tec-api-version",
                   "tec-api-origin", "twitter:label1", "twitter:data1", "twitter:label2",
                   "twitter:data2", "author", "msvalidate.01", "google-site-verification"}

missing_assets = set()
broken_links = {}


def log_broken(page, url):
    broken_links.setdefault(url, set()).add(page)


class Builder:
    def __init__(self, crawl, wproot, out):
        self.crawl = os.path.abspath(crawl)
        self.wproot = os.path.abspath(wproot)
        self.out = os.path.abspath(out)
        self.pages = set()  # site-relative dirs that have index.html, '' for root
        self.src_base = {}  # page -> directory the crawled file lived in (for relative links)

    # ---------- copying ----------
    def copy_crawl(self):
        if os.path.exists(self.out):
            shutil.rmtree(self.out)
        for root, dirs, files in os.walk(self.crawl):
            rel = os.path.relpath(root, self.crawl)
            rel = "" if rel == "." else rel
            top = rel.split(os.sep)[0] if rel else ""
            if top in DROP_DIRS:
                continue
            for f in files:
                if "?" in f or f.endswith(".orig"):
                    continue
                src = os.path.join(root, f)
                if f.endswith(".html") and f != "index.html" and top not in ("wp-content", "wp-includes"):
                    # wget saved "/a/b" as "a/b.html"; serve it as "/a/b/"
                    rel_page = os.path.join(rel, f[:-5])
                    dst = os.path.join(self.out, rel_page, "index.html")
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(src, dst)
                    self.pages.add(rel_page.replace(os.sep, "/"))
                    self.src_base[rel_page.replace(os.sep, "/")] = rel.replace(os.sep, "/")
                    continue
                dst = os.path.join(self.out, rel, f)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
                if f == "index.html":
                    self.pages.add(rel.replace(os.sep, "/"))

    def ensure_asset(self, path):
        """path: site-absolute decoded path like /wp-content/x.css. Returns True if present."""
        dst = os.path.join(self.out, path.lstrip("/"))
        if os.path.isfile(dst):
            return True
        src = os.path.join(self.wproot, path.lstrip("/"))
        if os.path.isfile(src) and not src.endswith(".php"):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        else:
            # last resort: fetch from the live site (only static file types)
            if not re.search(r"\.(css|js|png|jpe?g|gif|svg|webp|woff2?|ttf|eot|otf|ico|mp4|webm)$", path, re.I):
                return False
            try:
                url = CANONICAL + urllib.parse.quote(path)
                req = urllib.request.Request(url, headers={"User-Agent": "static-export"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    data = r.read()
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as fh:
                    fh.write(data)
            except Exception:
                missing_assets.add(path)
                return False
        if dst.endswith(".css"):
            self.process_css(path)
        elif dst.endswith(".js"):
            with open(dst, encoding="utf-8", errors="replace") as fh:
                js = fh.read()
            new = re.sub(r"https?://(?:www\.)?merrydian\.com/wp-admin/admin-ajax\.php", "", js)
            new = re.sub(r"https?://(?:www\.)?merrydian\.com/?", "/", new)
            new = re.sub(r"//# sourceMappingURL=\S+", "", new)
            if new != js:
                with open(dst, "w", encoding="utf-8") as fh:
                    fh.write(new)
        return True

    def process_css(self, css_path):
        dst = os.path.join(self.out, css_path.lstrip("/"))
        with open(dst, encoding="utf-8", errors="replace") as fh:
            css = fh.read()
        base = posixpath.dirname(css_path)

        def fix(m):
            raw = m.group(2).strip()
            if raw.startswith("data:") or raw.startswith("#"):
                return m.group(0)
            if HOST_RE.match(raw):
                raw = HOST_RE.sub("", raw)
            elif re.match(r"^[a-z]+:", raw, re.I) or raw.startswith("//"):
                return m.group(0)
            parsed = urllib.parse.urlsplit(raw)
            p = urllib.parse.unquote(parsed.path)
            absp = p if p.startswith("/") else posixpath.normpath(posixpath.join(base, p))
            self.ensure_asset(absp)
            rel = posixpath.relpath(absp, base)
            frag = ("#" + parsed.fragment) if parsed.fragment else ""
            return f"url({m.group(1)}{rel}{frag}{m.group(1)})"

        new = re.sub(r"url\(\s*(['\"]?)([^'\")]+)\1\s*\)", fix, css)
        new = re.sub(r"/\*# sourceMappingURL=.*?\*/", "", new)
        if new != css:
            with open(dst, "w", encoding="utf-8") as fh:
                fh.write(new)

    # ---------- URL rewriting ----------
    def rewrite_url(self, url, page_dir, keep_absolute=False):
        return self._rewrite(url, page_dir, keep_absolute)

    def _rewrite(self, url, page_dir, keep_absolute=False):
        """Return rewritten url, or None if the link target does not exist."""
        if not url:
            return url
        u = url.strip()
        if not HOST_RE.match(u):
            if u.startswith("/") and not u.startswith("//"):
                u = CANONICAL + u
            elif re.match(r"^[a-z][a-z0-9+.-]*:", u, re.I) or u.startswith(("//", "#")) or not u:
                return url  # external/anchor/mailto/javascript: leave alone
            else:
                # relative link (wget --convert-links): resolve against this page
                sb = self.src_base.get(page_dir, page_dir)
                base = "/" + sb + "/" if sb else "/"
                sp = urllib.parse.urlsplit(u)
                absp = posixpath.normpath(posixpath.join(base, urllib.parse.unquote(sp.path)))
                if sp.path.endswith("/") and not absp.endswith("/"):
                    absp += "/"
                u = CANONICAL + urllib.parse.quote(absp) + (("?" + sp.query) if sp.query else "") + (("#" + sp.fragment) if sp.fragment else "")
        path_qs = HOST_RE.sub("", u) or "/"
        parsed = urllib.parse.urlsplit(path_qs)
        path = urllib.parse.unquote(parsed.path) or "/"
        if path.startswith("/author/"):
            path = "/"  # author archives redirect to the homepage on the live site
        if not path.startswith(("/wp-content/", "/wp-includes/")):
            if path.endswith("/index.html"):
                path = path[: -len("index.html")]
            elif path.endswith(".html"):
                path = path[:-5] + "/"
        frag = ("#" + parsed.fragment) if parsed.fragment else ""
        if keep_absolute:
            return CANONICAL + urllib.parse.quote(path) + frag
        if path.startswith(("/wp-content/", "/wp-includes/")):
            if not self.ensure_asset(path):
                return None
            target = path
        else:
            d = path.strip("/")
            if parsed.query and not d:
                return None
            if d not in self.pages:
                return None
            target = "/" + d + "/" if d else "/"
        base = "/" + page_dir + "/" if page_dir else "/"
        rel = posixpath.relpath(target, base)
        if target.endswith("/") and rel != ".":
            rel += "/"
        elif rel == ".":
            rel = "./"
        return urllib.parse.quote(rel) + frag

    # ---------- HTML processing ----------
    def process_page(self, page_dir):
        fpath = os.path.join(self.out, page_dir, "index.html")
        with open(fpath, encoding="utf-8") as fh:
            soup = BeautifulSoup(fh.read(), "html.parser")

        for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
            c.extract()

        # head cleanup
        for link in soup.find_all("link"):
            rel = " ".join(link.get("rel", []))
            href = link.get("href", "")
            typ = link.get("type", "")
            if rel in DROP_LINK_REL or any(r in DROP_LINK_REL for r in link.get("rel", [])):
                link.decompose(); continue
            if rel == "alternate" and ("json" in typ or "xml" in typ or "rss" in typ or "calendar" in typ):
                link.decompose(); continue
            if rel == "stylesheet" and any(s in href for s in DROP_STYLE_HREF):
                link.decompose(); continue
        for meta in soup.find_all("meta"):
            if meta.get("name") in DROP_META_NAMES:
                meta.decompose()
        for s in soup.find_all("script"):
            if s.get("type") == "speculationrules" or s.get("data-js") == "tribe-events-view-nonce-data":
                s.decompose(); continue
            src = s.get("src", "")
            if src:
                if any(x in src for x in DROP_SCRIPT_SRC):
                    s.decompose()
                continue
            txt = s.string or s.get_text() or ""
            if s.get("type") == "application/ld+json":
                s.string = self.clean_jsonld(txt)
                continue
            if "var photocrati_ajax" in txt:
                # NextGEN scripts expect this object; give them an inert stub
                s.string = PHOTOCRATI_STUB
                continue
            if any(x in txt for x in DROP_INLINE):
                s.decompose()
        for st in soup.find_all("style"):
            if st.string and "recaptcha" in st.string:
                st.decompose()
        for n in soup.select(".akismet-fields-container, .grecaptcha-badge, .fb-page, .fb_iframe_widget, #fb-root"):
            n.decompose()
        # facebook page widget -> plain link
        for w in soup.select("aside.widget_facebook_widget, aside[id^=fbw_id]"):
            w.decompose()
        # login/meta widgets, comment forms, rss links
        for w in soup.select("aside.widget_meta, #respond, .comment-respond, aside.widget_rss"):
            w.decompose()
        # The Events Calendar export links / subscribe buttons rely on iCal endpoints
        for n in soup.select(".tribe-events-c-subscribe-dropdown__container, .tribe-events-cal-links, .tribe-events-ical, .tribe-events-gcal"):
            n.decompose()

        # WordPress self-embeds: drop the iframe, the blockquote fallback is a plain link
        for n in soup.select("iframe.wp-embedded-content"):
            n.decompose()
        for n in soup.select("blockquote.wp-embedded-content"):
            n.attrs.pop("style", None)
            n.attrs.pop("data-secret", None)

        # Events Calendar search bar / datepicker / view switcher need the server
        for n in soup.select(".tribe-events-header__events-bar, .tribe-events-c-top-bar__datepicker, "
                             ".tribe-events-c-top-bar__today-button, .tribe-events-c-top-bar__nav"):
            n.decompose()
        # The Events Calendar AJAX view navigation -> plain links
        for n in soup.select("[data-view-rest-url]"):
            for a in ("data-view-rest-url", "data-view-rest-method", "data-view-rest-nonce",
                      "data-view-manage-url", "data-view-breakpoint-pointer"):
                n.attrs.pop(a, None)
        # Akismet notice, Facebook emoji images, commenter website links
        # author bylines expose the WordPress login name
        for n in soup.select(".byline, .posted-by, .entry-meta .author, .tribe-events-meta-group-organizer-admin"):
            n.decompose()
        for n in soup.select(".akismet_comment_form_privacy_notice"):
            n.decompose()
        for img in soup.find_all("img", src=re.compile(r"fbcdn\.net")):
            img.decompose()
        for a in soup.select(".comment-author a.url, a.url[rel~=ugc], .comment-author-link a"):
            a.unwrap()
        # Google Maps embeds carrying an API key -> keyless embed
        for fr in soup.find_all("iframe", src=re.compile(r"google\.com/maps/embed/v1/")):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(fr["src"]).query).get("q", [""])[0]
            fr["src"] = "https://maps.google.com/maps?output=embed&q=" + urllib.parse.quote_plus(q)

        self.replace_cf7(soup)
        self.replace_search(soup)

        # gravatars (they encode commenter e-mail hashes)
        for img in soup.find_all("img"):
            if "gravatar.com" in (img.get("src", "") + img.get("srcset", "")):
                img.decompose()

        # rewrite URLs
        absolute_meta_props = {"og:url", "og:image", "og:image:secure_url", "twitter:image"}
        for meta in soup.find_all("meta"):
            if meta.get("property") in absolute_meta_props or meta.get("name") in absolute_meta_props:
                if meta.get("content"):
                    meta["content"] = self.rewrite_url(meta["content"], page_dir, keep_absolute=True)
        for link in soup.find_all("link", rel="canonical"):
            link["href"] = self.rewrite_url(link["href"], page_dir, keep_absolute=True)

        for tag in soup.find_all(True):
            if tag.attrs is None or tag.decomposed:
                continue
            for attr in ("href", "src", "data-src", "data-lazy-src", "poster", "action",
                         "data-thumbnail", "data-image", "data-fullsize", "data-bg", "data-ngg-captions-id"):
                if attr not in tag.attrs or (tag.name == "link" and tag.get("rel") == ["canonical"]):
                    continue
                val = tag[attr]
                if not isinstance(val, str):
                    continue
                new = self.rewrite_url(val, page_dir)
                if new is None and tag.name == "a" and re.search(r"/wp-(admin|login)", val):
                    tag.decompose(); break
                if new is None:
                    log_broken(page_dir, val)
                    nav = tag.find_parent(class_=["nav-previous", "nav-next"]) if tag.name == "a" else None
                    if nav is not None:
                        nav.decompose(); break
                    if tag.name == "a" and attr == "href":
                        tag.unwrap() if tag.get_text(strip=True) or tag.find("img") else tag.decompose()
                        break
                    elif tag.name in ("link", "script", "img", "source"):
                        tag.decompose(); break
                    else:
                        del tag[attr]
                elif new != val:
                    tag[attr] = new
            else:
                for attr in ("srcset", "data-srcset", "data-lazy-srcset"):
                    if attr in tag.attrs:
                        parts = []
                        for cand in tag[attr].split(","):
                            bits = cand.strip().split()
                            if not bits:
                                continue
                            new = self.rewrite_url(bits[0], page_dir)
                            if new:
                                parts.append(" ".join([new] + bits[1:]))
                        if parts:
                            tag[attr] = ", ".join(parts)
                        else:
                            del tag[attr]
                if "style" in tag.attrs and "url(" in tag["style"]:
                    tag["style"] = re.sub(
                        r"url\(\s*(['\"]?)([^'\")]+)\1\s*\)",
                        lambda m: f"url({m.group(1)}{self.rewrite_url(m.group(2), page_dir) or m.group(2)}{m.group(1)})",
                        tag["style"])
        for st in soup.find_all("style"):
            if st.string and "url(" in st.string:
                st.string = re.sub(
                    r"url\(\s*(['\"]?)([^'\")]+)\1\s*\)",
                    lambda m: f"url({m.group(1)}{self.rewrite_url(m.group(2), page_dir) or m.group(2)}{m.group(1)})",
                    st.string)

        # site theme (tools/theme/theme.css), loaded last so it wins the cascade
        if soup.head is not None:
            href = posixpath.relpath("/assets/theme.css", "/" + page_dir if page_dir else "/")
            soup.head.append(soup.new_tag("link", attrs={"rel": "stylesheet", "id": "site-theme", "href": href}))

        html = str(soup)
        # Remaining absolute self-references inside inline JSON etc.
        html = html.replace("https:\\/\\/merrydian.com\\/wp-json\\/", "")
        with open(fpath, "w", encoding="utf-8") as fh:
            fh.write(html)

    @staticmethod
    def _strip_admin_urls(node):
        if isinstance(node, dict):
            for k in list(node):
                v = node[k]
                if isinstance(v, str) and re.search(r"/wp-(admin|json|login)", v):
                    del node[k]
                else:
                    Builder._strip_admin_urls(v)
        elif isinstance(node, list):
            for v in node:
                Builder._strip_admin_urls(v)

    @staticmethod
    def clean_jsonld(txt):
        import json
        try:
            data = json.loads(txt)
        except Exception:
            return txt
        if isinstance(data, list):
            for node in data:
                Builder._strip_admin_urls(node)
            return json.dumps(data, ensure_ascii=False)
        Builder._strip_admin_urls(data)
        graph = data.get("@graph", [])
        keep = []
        for node in graph:
            t = node.get("@type")
            if t == "Person" or (isinstance(t, list) and "Person" in t):
                continue
            node.pop("author", None)
            Builder._strip_admin_urls(node)
            node.pop("potentialAction", None) if t == "WebSite" else None
            keep.append(node)
        data["@graph"] = keep
        return json.dumps(data, ensure_ascii=False)

    def replace_cf7(self, soup):
        for wrap in soup.select("div.wpcf7"):
            form = wrap.find("form")
            new = BeautifulSoup(WEB3FORM_HTML, "html.parser")
            # keep the same field labels where we can
            wrap.replace_with(new)
        for leftover in soup.select(".wpcf7-response-output"):
            leftover.decompose()

    def replace_search(self, soup):
        for form in soup.select("form.search-form, form[role=search]"):
            form["action"] = "https://duckduckgo.com/"
            form["method"] = "get"
            form["target"] = "_blank"
            inp = form.find("input", attrs={"name": "s"})
            if inp:
                inp["name"] = "q"
            for h in form.find_all("input", type="hidden"):
                h.decompose()
            hidden = soup.new_tag("input", attrs={"type": "hidden", "name": "sites", "value": SITE})
            form.append(hidden)

    def sanitize_images(self, max_side=2048):
        """Strip EXIF/XMP/IPTC (GPS, camera serials, ...) and downscale huge originals."""
        from PIL import Image, ImageOps
        count = 0
        for root, _, files in os.walk(self.out):
            for f in files:
                low = f.lower()
                if not low.endswith((".jpg", ".jpeg", ".png", ".webp")):
                    continue
                p = os.path.join(root, f)
                try:
                    im = Image.open(p)
                    im.load()
                except Exception:
                    continue
                fmt = im.format
                icc = im.info.get("icc_profile")
                im = ImageOps.exif_transpose(im)
                im.info = {}  # otherwise Pillow writes the original EXIF/XMP back
                extra = {"icc_profile": icc} if icc else {}
                if max(im.size) > max_side:
                    im.thumbnail((max_side, max_side), Image.LANCZOS)
                if fmt in ("JPEG", "MPO"):
                    if im.mode not in ("RGB", "L"):
                        im = im.convert("RGB")
                    im.save(p, "JPEG", quality=82, optimize=True, progressive=True, exif=b"", **extra)
                elif fmt == "PNG":
                    im.save(p, "PNG", optimize=True, **extra)
                elif fmt == "WEBP":
                    im.save(p, "WEBP", quality=82, exif=b"", **extra)
                count += 1
        print(f"images sanitized: {count}")

    def synth_video_gallery(self):
        """The live /gallery-video/ page crashes (plugin fatal error); rebuild it
        from the real videos stored in the video-gallery plugin's DB table."""
        if "gallery-video" in self.pages:
            return
        tpl = os.path.join(self.out, "gallery-yoga-practices", "index.html")
        with open(tpl, encoding="utf-8") as fh:
            soup = BeautifulSoup(fh.read(), "html.parser")
        title = "Видео Галерия"
        soup.title.string = f"{title} - MerryDiAn Yoga & Health"
        for m in soup.find_all("meta", property=re.compile("^og:(title|url|description)$")):
            m.decompose()
        for m in soup.find_all("meta", attrs={"name": "description"}):
            m.decompose()
        for l in soup.find_all("link", rel="canonical"):
            l["href"] = CANONICAL + "/gallery-video/"
        for sc in soup.find_all("script", type="application/ld+json"):
            sc.decompose()
        art = soup.select_one("article")
        art.attrs = {"class": ["page", "type-page", "hentry"]}
        items = "".join(
            f'<figure class="video-item" style="margin:0 0 40px">'
            f'<div style="position:relative;padding-bottom:56.25%;height:0;overflow:hidden">'
            f'<iframe src="https://www.youtube-nocookie.com/embed/{vid}" title="{name}" loading="lazy" '
            f'style="position:absolute;top:0;left:0;width:100%;height:100%;border:0" '
            f'allow="accelerometer; encrypted-media; gyroscope; picture-in-picture" allowfullscreen></iframe></div>'
            f'<figcaption style="margin-top:8px">{name}</figcaption></figure>'
            for name, vid in VIDEOS)
        art.clear()
        art.append(BeautifulSoup(
            f'<div class="content-inner"><header class="entry-header"><h1 class="title-post entry-title">{title}</h1></header>'
            f'<div class="entry-content">{items}</div></div>', "html.parser"))
        dst = os.path.join(self.out, "gallery-video", "index.html")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write(str(soup))
        self.pages.add("gallery-video")
        # relative links in the template were relative to its own dir; same depth, so fine
        self.src_base["gallery-video"] = "gallery-video"

    def run(self):
        self.copy_crawl()
        self.synth_video_gallery()
        for p in sorted(self.pages):
            self.process_page(p)
        self.sanitize_images()
        theme_src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "theme")
        shutil.copytree(theme_src, os.path.join(self.out, "assets"), dirs_exist_ok=True)
        # site extras
        open(os.path.join(self.out, ".nojekyll"), "w").close()
        with open(os.path.join(self.out, "robots.txt"), "w") as fh:
            fh.write("User-agent: *\nAllow: /\nSitemap: %s/sitemap.xml\n" % CANONICAL)
        self.write_sitemap()
        print(f"pages: {len(self.pages)}")
        if missing_assets:
            print("missing assets:")
            for a in sorted(missing_assets):
                print("  ", a)
        if broken_links:
            print("unresolved internal links:")
            for u, ps in sorted(broken_links.items()):
                print("  ", u, "<-", len(ps), "page(s)")

    def write_sitemap(self):
        rows = []
        for p in sorted(self.pages):
            loc = CANONICAL + "/" + (urllib.parse.quote(p) + "/" if p else "")
            rows.append(f"  <url><loc>{loc}</loc></url>")
        with open(os.path.join(self.out, "sitemap.xml"), "w", encoding="utf-8") as fh:
            fh.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                     '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                     + "\n".join(rows) + "\n</urlset>\n")


# Real videos from the wp_huge_it_videogallery_videos table (demo entries and
# videos no longer available on YouTube skipped).
VIDEOS = [
    ("Surya Namaskar", "5Cy3V-LzVoE"),
    ("Ashtanga", "mMGcf8yaT10"),
    ("Ashtanga complex", "31IbIGV_lag"),
]

PHOTOCRATI_STUB = ('var photocrati_ajax = {"url":"","rest_url":"","wp_home_url":"","wp_site_url":"",'
                   '"wp_root_url":"","wp_plugins_url":"","wp_content_url":"","wp_includes_url":"",'
                   '"ngg_param_slug":"nggallery","rest_nonce":""};')

WEB3FORM_HTML = f"""
<form class="static-contact-form" action="https://api.web3forms.com/submit" method="POST">
  <input type="hidden" name="access_key" value="{WEB3FORMS_KEY}">
  <input type="hidden" name="subject" value="Ново съобщение от merrydian.com">
  <input type="hidden" name="from_name" value="merrydian.com">
  <input type="checkbox" name="botcheck" class="hidden" style="display:none" tabindex="-1" autocomplete="off">
  <p><label>Вашето име (задължително)<br><input type="text" name="name" required maxlength="400"></label></p>
  <p><label>Вашият имейл (задължително)<br><input type="email" name="email" required maxlength="400"></label></p>
  <p><label>Относно<br><input type="text" name="topic" maxlength="400"></label></p>
  <p><label>Вашето съобщение<br><textarea name="message" rows="10" maxlength="2000" required></textarea></label></p>
  <p><input type="submit" value="Изпращане"></p>
</form>
"""


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    Builder(*sys.argv[1:]).run()
