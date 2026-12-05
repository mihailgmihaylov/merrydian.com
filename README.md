# merrydian.com

Static archive of the MerryDiAn Yoga & Health website, formerly running on WordPress,
now served from GitHub Pages.

## Layout

| Path | What |
| --- | --- |
| `site/` | The published static site (deployed as-is by GitHub Actions). |
| `tools/build_static.py` | Script that turned a crawl of the WordPress site into `site/`. |
| `tools/theme/` | "Sand" design layer (`theme.css` + self-hosted fonts), copied to `site/assets/` and linked from every page. |
| `.github/workflows/pages.yml` | Deploys `site/` to GitHub Pages on every push to `main`. |

## What was changed compared to the WordPress site

* All pages, posts, events, galleries and media were exported as plain HTML.
* WordPress internals removed: REST API / oEmbed / XML-RPC links, generator tags,
  AJAX endpoints and nonces, login/admin links, comment forms, RSS/iCal links.
* Tracking removed: Google Analytics, reCAPTCHA, Facebook SDK and page widget.
  The GTranslate language switcher is kept.
* Every image had its metadata (EXIF/XMP, including GPS location) stripped and
  originals larger than 2048 px were downscaled.
* Booking pages and empty placeholder posts were dropped.
* Site search now opens a DuckDuckGo search restricted to merrydian.com.
* The contact form posts to [Web3Forms](https://web3forms.com) (free, 250 messages/month).

No database content, credentials, user accounts or server files are part of this repository.

## One-time setup

1. **Contact form:** get a free access key at <https://web3forms.com> (enter the e-mail
   address that should receive messages), then replace `YOUR_WEB3FORMS_ACCESS_KEY` in
   the site (`grep -rl YOUR_WEB3FORMS_ACCESS_KEY site/`). The key is meant to be public.
2. **GitHub Pages:** repository *Settings → Pages → Build and deployment → Source:
   GitHub Actions*.
3. **Custom domain:** *Settings → Pages → Custom domain* → `merrydian.com`, then point DNS:
   * apex `A` records → `185.199.108.153`, `185.199.109.153`, `185.199.110.153`, `185.199.111.153`
   * `www` `CNAME` → `<github-user>.github.io`
   Enable *Enforce HTTPS* once the certificate is issued.

Links inside the site are relative, so it also works under
`https://<github-user>.github.io/merrydian.com/` before the domain is moved.

## Design

The original Sydney theme is kept, with a modern, mobile-first layer on top
(`site/assets/theme.css`): warm sand palette, Cormorant Garamond headings, Inter text,
card layouts, a slim sticky header and a full-height hero on phones. Colours and fonts are
CSS variables at the top of the file. Edit `tools/theme/theme.css` and copy it to
`site/assets/theme.css` (or rerun the build). Fonts are served from the site itself, so
pages make no requests to Google Fonts.

## Editing content

Edit the HTML under `site/` directly and push to `main`. Pages are stored as
`site/<slug>/index.html` (slugs are Cyrillic for most posts).

## Rebuilding from WordPress (only if ever needed)

```bash
wget --mirror --page-requisites --convert-links --adjust-extension \
  --restrict-file-names=nocontrol -e robots=off --domains=merrydian.com \
  --reject-regex '(/wp-admin|/wp-json|/feed/|xmlrpc|wp-login|\?|/comments/|/embed/|ical)' \
  https://merrydian.com/
pip install beautifulsoup4 lxml Pillow
python3 tools/build_static.py merrydian.com /path/to/extracted/wordpress site
```

## Local preview

```bash
python3 -m http.server -d site 8000
```
