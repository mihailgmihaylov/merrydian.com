# merrydian.com

Website of **MerryDiAn Yoga & Health** — yoga courses, retreats, online classes and a journal.

The site is static: pages are generated from the files in `content/` and published with
GitHub Pages. There is no database, server code, user accounts or tracking.

## Layout

| Path | What |
| --- | --- |
| `content/site.json` | Settings and home page text: contacts, menu, hero photos, "За мен", course cards and prices, FAQ, gallery albums, languages, contact-form key. |
| `content/posts/` | Journal posts ("Дневник"), one HTML file each. |
| `content/pages/` | Regular pages (За мен, Онлайн йога, Курсове …). |
| `content/events/` | Past events, listed in the journal. |
| `content/redirects.json` | Short or retired addresses that point to another page. |
| `tools/build_site.py` | Generates every page of `site/` from `content/` (Python 3, no packages needed). |
| `tools/make_thumbs.py` | Creates the small WebP versions of photos (needs Pillow). |
| `site/assets/` | Design: `style.css` (colours are variables at the top), `app.js`, self-hosted fonts (Prata, Inter). |
| `site/wp-content/` | Photos. Gallery albums are the folders in `site/wp-content/gallery/`. |
| `.github/workflows/pages.yml` | On every push to `main`: runs the build and publishes `site/`. |

## Editing

Each file in `content/posts` and `content/pages` starts with a small settings block, then the text as HTML:

```html
<!--
{
  "title": "Копривата",
  "path": "nettle",                      ← address: merrydian.com/nettle/
  "date": "2020-07-21",                  ← posts only
  "cat": "herbs",                        ← courses | retreats | herbs | news
  "image": "/wp-content/uploads/2020/07/kopriva.jpg",
  "hero": "/wp-content/…",               ← optional: header photo (default: "image" if it is large)
  "gallery": "mira-mar-06-2018",         ← optional: show a gallery album under the text
  "excerpt": "Short text for the cards…"
}
-->
<p>Text …</p>
```

* **New post:** copy a file in `content/posts/`, change the settings and text, put photos in
  `site/wp-content/uploads/<year>/<month>/`.
* **Prices, FAQ, course cards, hero photos, contacts:** edit `content/site.json`.
* **New photos:** add them (gallery photos to a folder in `site/wp-content/gallery/`), then run
  `pip install Pillow && python3 tools/make_thumbs.py`. It makes small WebP versions
  (720 px for gallery photos, 1400 px for header photos) that pages load instead of the
  full-size originals. New albums are listed under `"albums"` in `content/site.json`.

Push to `main` and the site is rebuilt and published automatically. To see it locally first:

```bash
python3 tools/build_site.py && python3 -m http.server -d site 8000
```

## Features

* Full-screen photo slideshow, story with numbers, course cards with prices, breathing exercise,
  journal with category filters, photo gallery with albums and a full-screen viewer, FAQ.
* Light and dark theme (follows the device, switch in the header; remembered per visitor).
* Bottom navigation bar on phones.
* Translation into English, German, French and Greek via Google Translate. Nothing is loaded from
  Google until a visitor picks a language. The list is `"languages"` in `content/site.json`.
* Contact form that delivers messages by e-mail.

## Setup

1. **Contact form:** messages go through [Web3Forms](https://web3forms.com) to the inbox the
   access key was created with. The key is `"web3forms_key"` in `content/site.json` (it is meant
   to be public). To receive messages elsewhere, create a new key and replace it.
   The form has an hCaptcha spam check (required by the Web3Forms form settings); its public
   site key is `"hcaptcha_sitekey"`. hCaptcha loads only on the contact page.
2. **GitHub Pages:** repository *Settings → Pages → Build and deployment → Source: GitHub Actions*.
3. **Domain:** *Settings → Pages → Custom domain* → `merrydian.com`, with DNS:
   * apex `A` records → `185.199.108.153`, `185.199.109.153`, `185.199.110.153`, `185.199.111.153`
   * `www` `CNAME` → `<github-user>.github.io`

   Enable *Enforce HTTPS* once the certificate is issued.

## Privacy and security

* Photos are published without metadata (EXIF/XMP, including GPS).
* No analytics, cookies or third-party scripts are loaded by default. Google Translate loads
  only after a visitor chooses another language; YouTube videos use `youtube-nocookie.com`.
* Every page sets a Content-Security-Policy: scripts, styles, images and fonts only from the
  site itself, the form may only post to Web3Forms, frames only from YouTube (and hCaptcha
  on the contact page). Visitors who
  picked a translation get a policy that also allows Google Translate (it needs inline scripts).
  The policy is in `csp()` in `tools/build_site.py`.
* E-mail addresses are stored reversed in the HTML (`data-e`) and put back by `app.js`, so
  spam bots that read the HTML do not see them. Write addresses normally in `content/`;
  the build does this automatically.
* The deploy workflow pins each GitHub Action to an exact commit.
