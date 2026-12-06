/* MerryDiAn — small, dependency-free site script. */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const root = document.documentElement;
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  root.classList.add('js');

  /* ---------- e-mail addresses (stored reversed so spam bots cannot read them) ---------- */
  const unflip = s => s.split('').reverse().join('');
  $$('[data-e]').forEach(el => {
    const e = unflip(el.dataset.e);
    if (el.tagName === 'A') el.href = 'mailto:' + e;
    else el.textContent = e;
  });
  const OFFICE = unflip('moc.naidyrrem@eciffo');

  /* ---------- light / dark theme ---------- */
  const darkNow = () => root.dataset.theme ? root.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  $$('[data-theme-toggle]').forEach(b => b.addEventListener('click', () => {
    const t = darkNow() ? 'light' : 'dark';
    const swap = () => { root.dataset.theme = t; try { localStorage.setItem('md-theme', t); } catch (e) {} };
    document.startViewTransition && !reduce ? document.startViewTransition(swap) : swap();
  }));

  /* ---------- header: solid after scrolling, tab bar hides while scrolling down ---------- */
  const top = $('#top'), tabbar = $('.tabbar');
  let lastY = scrollY;
  const onScroll = () => {
    const y = scrollY;
    top.classList.toggle('solid', y > 40);
    if (tabbar) tabbar.classList.toggle('hide', y > lastY + 4 && y > 300);
    if (y < lastY - 4) tabbar && tabbar.classList.remove('hide');
    lastY = y;
  };
  addEventListener('scroll', onScroll, { passive: true });
  onScroll();

  /* ---------- mobile menu ---------- */
  const menu = $('#menu');
  $$('[data-menu-open]').forEach(b => b.addEventListener('click', () => menu.showModal()));
  $$('[data-menu-close]').forEach(b => b.addEventListener('click', () => menu.close()));
  menu && menu.addEventListener('click', e => { if (e.target.closest('a')) menu.close(); });

  /* ---------- language (Google Translate, loaded only when a language is chosen) ---------- */
  const cookieLang = () => (document.cookie.match(/(?:^|;\s*)googtrans=\/bg\/([a-z-]+)/i) || [])[1] || 'bg';
  const lang = cookieLang();
  $$('[data-lang-current]').forEach(el => { el.textContent = lang.toUpperCase(); });
  $$('[data-lang]').forEach(b => {
    if (b.dataset.lang === lang) b.setAttribute('aria-current', 'true');
    b.addEventListener('click', () => {
      const l = b.dataset.lang, host = location.hostname;
      const value = l === 'bg' ? '' : `/bg/${l}`;
      const expires = l === 'bg' ? '; expires=Thu, 01 Jan 1970 00:00:00 GMT' : '';
      for (const d of ['', host, '.' + host.replace(/^www\./, '')]) {
        document.cookie = `googtrans=${value}; path=/${d ? '; domain=' + d : ''}${expires}`;
      }
      location.reload();
    });
  });
  if (lang !== 'bg') {
    const codes = $$('[data-lang]').map(b => b.dataset.lang).filter(c => c !== 'bg').join(',');
    window.mdTranslateInit = () => new google.translate.TranslateElement({ pageLanguage: 'bg', includedLanguages: codes, autoDisplay: false }, 'gt-el');
    const s = document.createElement('script');
    s.src = 'https://translate.google.com/translate_a/element.js?cb=mdTranslateInit';
    document.head.append(s);
  }
  document.addEventListener('click', e => {  // close the language menu when clicking elsewhere
    $$('details.lang[open]').forEach(d => { if (!d.contains(e.target)) d.open = false; });
  });

  /* ---------- hero slideshow ---------- */
  const slides = $$('[data-slides] img'), dots = $$('.dots i');
  const load = img => {
    if (img.dataset.srcset) { img.srcset = img.dataset.srcset; delete img.dataset.srcset; }
    if (img.dataset.src) { img.src = img.dataset.src; delete img.dataset.src; }
  };
  if (slides.length > 1 && !reduce) {
    let i = 0;
    setTimeout(() => load(slides[1]), 2500);
    setInterval(() => {
      slides[i].classList.remove('on'); dots[i] && dots[i].classList.remove('on');
      i = (i + 1) % slides.length;
      load(slides[i]); load(slides[(i + 1) % slides.length]);
      slides[i].classList.add('on'); dots[i] && dots[i].classList.add('on');
    }, 6500);
  }

  /* ---------- reveal on scroll + counting numbers ---------- */
  const io = new IntersectionObserver(entries => entries.forEach(e => {
    if (!e.isIntersecting) return;
    e.target.classList.add('in');
    io.unobserve(e.target);
    $$('[data-n]', e.target).forEach(el => {
      const n = +el.dataset.n, t0 = performance.now();
      if (reduce) { el.textContent = n; return; }
      const step = t => {
        const p = Math.min(1, (t - t0) / 1400);
        el.textContent = Math.round(n * (1 - Math.pow(1 - p, 3)));
        if (p < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    });
  }), { threshold: 0.12 });
  $$('.rv').forEach(el => io.observe(el));

  /* ---------- breathing exercise: inhale / hold / exhale, optional sound ---------- */
  const orb = $('[data-orb]');
  if (orb) {
    const label = $('[data-orb-label]'), count = $('[data-orb-count]'), btn = $('[data-orb-btn]');
    const soundBtn = $('[data-sound]'), modes = $$('[data-breath]');
    // the words live in the page (visually hidden), so Google Translate translates them too
    const t = k => { const el = $(`[data-t="${k}"]`); return el ? el.textContent.trim() : k; };
    let rhythm = [4, 4, 8], running = false, timer = null, sound = true, ctx = null;
    try { sound = localStorage.getItem('md-breath-sound') !== 'off'; } catch (e) {}
    const showSound = () => soundBtn && soundBtn.setAttribute('aria-pressed', sound);
    showSound();
    const beep = (freq, dur = 0.08, vol = 0.12) => {
      if (!sound) return;
      try {
        ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
        if (ctx.state === 'suspended') ctx.resume();
        const o = ctx.createOscillator(), g = ctx.createGain(), now = ctx.currentTime;
        o.type = 'sine'; o.frequency.value = freq;
        g.gain.setValueAtTime(0.0001, now);
        g.gain.exponentialRampToValueAtTime(vol, now + 0.015);
        g.gain.exponentialRampToValueAtTime(0.0001, now + dur);
        o.connect(g).connect(ctx.destination); o.start(now); o.stop(now + dur + 0.02);
      } catch (e) {}
    };
    const TONE = { in: 660, hold: 520, out: 392 };
    const stop = msg => {
      running = false; clearTimeout(timer);
      orb.style.transitionDuration = ''; orb.classList.remove('in');
      label.textContent = t('ready'); count.textContent = msg || ''; btn.textContent = t('start');
    };
    const run = () => {
      const cycles = rhythm[0] >= 5 ? 6 : 8;   // about two minutes either way
      const phases = [['in', rhythm[0]], ['hold', rhythm[1]], ['out', rhythm[2]]];
      let cycle = 0, p = 0, left = 0;
      const startPhase = () => {
        const [name, secs] = phases[p];
        left = secs;
        if (name !== 'hold') { orb.style.transitionDuration = reduce ? '0s' : secs + 's'; orb.classList.toggle('in', name === 'in'); }
        label.textContent = t(name);
        beep(TONE[name], 0.35, 0.16);
        count.textContent = `· ${left} ·`;
        timer = setTimeout(tick, 1000);
      };
      const tick = () => {
        if (!running) return;
        left -= 1;
        if (left > 0) { count.textContent = `· ${left} ·`; beep(880, 0.06, 0.07); timer = setTimeout(tick, 1000); return; }
        p = (p + 1) % phases.length;
        if (p === 0 && ++cycle >= cycles) { beep(523, 0.6, 0.14); return stop(t('done')); }
        startPhase();
      };
      startPhase();
    };
    btn.addEventListener('click', () => {
      if (running) return stop();
      running = true; btn.textContent = t('stop');
      run();
    });
    modes.forEach(m => m.addEventListener('click', () => {
      rhythm = m.dataset.breath.split(',').map(Number);
      modes.forEach(x => x.setAttribute('aria-pressed', x === m));
      if (running) { stop(); running = true; btn.textContent = t('stop'); run(); }
    }));
    soundBtn && soundBtn.addEventListener('click', () => {
      sound = !sound; showSound();
      try { localStorage.setItem('md-breath-sound', sound ? 'on' : 'off'); } catch (e) {}
      if (sound) beep(660, 0.12, 0.12);
    });
  }

  /* ---------- videos: one at a time ---------- */
  document.addEventListener('play', e => {
    if (e.target.tagName !== 'VIDEO') return;
    $$('video').forEach(v => { if (v !== e.target && !v.paused) v.pause(); });
  }, true);

  /* ---------- moving header video: still for reduced motion ---------- */
  $$('[data-bgvideo]').forEach(v => { if (reduce) { v.removeAttribute('autoplay'); v.pause(); } });

  /* ---------- category chips ---------- */
  $$('.chips[data-filter]').forEach(bar => {
    const box = document.getElementById(bar.dataset.filter);
    if (!box) return;
    const items = [...box.children], limit = +box.dataset.limit || 0;
    const apply = f => {
      let shown = 0;
      $$('button', bar).forEach(b => {
        b.setAttribute('aria-pressed', b.dataset.f === f);
        if (b.dataset.f === f) bar.scrollLeft = b.offsetLeft - bar.offsetLeft - 20;
      });
      items.forEach(el => {
        const ok = (f === 'all' || el.dataset.cat === f) && (!limit || shown < limit);
        if (ok) shown++;
        el.classList.toggle('hide', !ok);
      });
    };
    bar.addEventListener('click', e => {
      const b = e.target.closest('button');
      if (!b) return;
      const go = () => apply(b.dataset.f);
      document.startViewTransition && !reduce && items.length < 80 ? document.startViewTransition(go) : go();
      if (!limit) history.replaceState(null, '', b.dataset.f === 'all' ? location.pathname : '#' + b.dataset.f);
    });
    const fromHash = location.hash.slice(1);
    apply(!limit && $$('button', bar).some(b => b.dataset.f === fromHash) ? fromHash : 'all');
  });

  /* ---------- lightbox ---------- */
  const lb = $('#lightbox');
  if (lb) {
    const img = $('img', lb), cap = $('figcaption', lb);
    let list = [], idx = 0;
    const show = i => {
      idx = (i + list.length) % list.length;
      const a = list[idx];
      img.src = a.href;
      img.alt = cap.textContent = a.dataset.cap || a.querySelector('img')?.alt || '';
    };
    document.addEventListener('click', e => {
      const a = e.target.closest('[data-lightbox] a');
      if (!a || !/\.(jpe?g|png|webp|gif)$/i.test(a.pathname)) return;
      e.preventDefault();
      const box = a.closest('[data-lightbox]');
      list = $$('a', box).filter(x => /\.(jpe?g|png|webp|gif)$/i.test(x.pathname) && !x.classList.contains('hide'));
      show(list.indexOf(a));
      lb.showModal();
    });
    lb.addEventListener('click', e => {
      const act = e.target.closest('[data-lb]')?.dataset.lb;
      if (act === 'prev') show(idx - 1);
      else if (act === 'next') show(idx + 1);
      else if (act === 'close' || e.target === lb || e.target.tagName === 'FIGURE') lb.close();
    });
    lb.addEventListener('keydown', e => {
      if (e.key === 'ArrowLeft') show(idx - 1);
      if (e.key === 'ArrowRight') show(idx + 1);
    });
    let x0 = null;
    lb.addEventListener('touchstart', e => { x0 = e.touches[0].clientX; }, { passive: true });
    lb.addEventListener('touchend', e => {
      if (x0 === null) return;
      const dx = e.changedTouches[0].clientX - x0;
      if (Math.abs(dx) > 50) show(idx + (dx < 0 ? 1 : -1));
      x0 = null;
    });
  }

  /* ---------- contact form (Web3Forms) ---------- */
  const form = $('[data-form]');
  if (form) {
    const status = $('[data-form-status]', form);
    const cap = $('.h-captcha', form);
    if (cap) {  // spam check required by Web3Forms; loaded only on this page
      cap.dataset.theme = darkNow() ? 'dark' : 'light';
      const s = document.createElement('script');
      s.src = 'https://js.hcaptcha.com/1/api.js?recaptchacompat=off&hl=bg';
      s.async = true;
      document.head.append(s);
    }
    const resetCaptcha = () => { try { window.hcaptcha && hcaptcha.reset(); } catch (err) {} };
    form.addEventListener('submit', async e => {
      e.preventDefault();
      if (form.access_key.value.startsWith('YOUR_')) {
        status.className = 'form-status err';
        status.textContent = 'Формата още не е свързана. Моля, пиши на ' + OFFICE + ' или се обади.';
        return;
      }
      if (cap && !(form.elements['h-captcha-response'] || {}).value) {
        status.className = 'form-status err';
        status.textContent = 'Моля, потвърди, че не си робот (отметката над бутона).';
        return;
      }
      const btn = $('button[type=submit]', form);
      btn.disabled = true;
      status.className = 'form-status';
      status.textContent = 'Изпращане…';
      try {
        const r = await fetch(form.action, { method: 'POST', headers: { Accept: 'application/json' }, body: new FormData(form) });
        const j = await r.json();
        if (!j.success) throw new Error(j.message);
        form.reset();
        resetCaptcha();
        status.className = 'form-status ok';
        status.textContent = 'Благодаря! Съобщението е изпратено — ще ти отговоря скоро.';
      } catch (err) {
        console.warn('Contact form:', err.message);
        resetCaptcha();
        status.className = 'form-status err';
        status.textContent = 'Нещо се обърка. Опитай пак или пиши на ' + OFFICE + '.';
      } finally {
        btn.disabled = false;
      }
    });
  }
})();
