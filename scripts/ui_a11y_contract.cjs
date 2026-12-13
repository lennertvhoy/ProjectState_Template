#!/usr/bin/env node
/**
 * Reusable zero-blind-spot Playwright UI & Accessibility contract blueprint (IDEA-72 / UIUX-21).
 *
 * Captures the six contract assertions that close the blind spots documented in UIUX-21:
 *   1. Static asset Cache-Control headers (e.g. .avif, .webp, .woff2, .css, .js).
 *   2. Expanded disclosure / mobile menu / modal text contrast (>= 4.5:1 normal, >= 3:1 large),
 *      explicitly covering active & non-active links inside toggled <details> nav menus.
 *   3. Mobile viewport (<= 480px) horizontal overflow & scrollHeight guard.
 *   4. Full-document heading hierarchy (no arbitrary cap), single <h1>, zero nested <main>,
 *      and zero nested interactive controls (<summary><a>, <a><button>, etc.).
 *   5. Deep keyboard tab-walk (up to 500 stops with focus-loop/trap detection) and
 *      modal Escape-close-and-reopen idempotency.
 *   6. Navbar/header + main touch-target sizing (>= 24x24 AA, >= 44x44 primary),
 *      control overlap, and localized copy leak detection across all roles (including staff/admin).
 *
 * Usage (standalone CLI):
 *   node scripts/ui_a11y_contract.cjs --url http://127.0.0.1:8000/ \
 *     [--viewport 390x844,1440x900] [--max-mobile-height 4800] \
 *     [--max-tab-stops 500] [--modal-trigger SEL] [--modal-dialog SEL] \
 *     [--cache-exts .avif,.webp] [--forbidden-words Login,Logout]
 *
 * Or import individual assertions in a project Playwright test:
 *   const contract = require('./scripts/ui_a11y_contract.cjs');
 */
'use strict';

const assert = require('node:assert/strict');

const DEFAULT_MAX_MOBILE_HEIGHT = 4800;
const DEFAULT_MAX_TAB_STOPS = 500;
const DEFAULT_CACHE_EXTS = ['.avif'];

function parseArgs(argv) {
  const args = {
    url: null,
    viewports: ['390x844', '1440x900'],
    maxMobileHeight: DEFAULT_MAX_MOBILE_HEIGHT,
    maxTabStops: DEFAULT_MAX_TAB_STOPS,
    modalTrigger: null,
    modalDialog: 'dialog[open]',
    cacheExts: DEFAULT_CACHE_EXTS,
    forbiddenWords: [],
  };
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    if (k === '--url') args.url = argv[++i];
    else if (k === '--viewport') args.viewports = argv[++i].split(',').map((s) => s.trim()).filter(Boolean);
    else if (k === '--max-mobile-height') args.maxMobileHeight = Number(argv[++i]);
    else if (k === '--max-tab-stops') args.maxTabStops = Number(argv[++i]);
    else if (k === '--modal-trigger') args.modalTrigger = argv[++i];
    else if (k === '--modal-dialog') args.modalDialog = argv[++i];
    else if (k === '--cache-exts') args.cacheExts = argv[++i].split(',').map((s) => s.trim().toLowerCase()).filter(Boolean);
    else if (k === '--forbidden-words') args.forbiddenWords = argv[++i].split(',').map((s) => s.trim().toLowerCase()).filter(Boolean);
    else if (k === '--help' || k === '-h') {
      console.log('Usage: node scripts/ui_a11y_contract.cjs --url URL [--viewport 390x844,1440x900] [--max-mobile-height 4800] [--max-tab-stops 500]');
      process.exit(0);
    } else {
      throw new Error(`Unknown argument: ${k}`);
    }
  }
  if (!args.url) throw new Error('--url is required');
  return args;
}

// 1. Track response Cache-Control headers for static asset extensions (e.g. .avif).
function attachAssetCacheTracker(page, extensions = DEFAULT_CACHE_EXTS) {
  const records = [];
  const exts = extensions.map((e) => (e.startsWith('.') ? e.toLowerCase() : '.' + e.toLowerCase()));
  page.on('response', (response) => {
    if (response.status() !== 200) return;
    let pathname = '';
    try {
      pathname = new URL(response.url()).pathname.toLowerCase();
    } catch {
      return;
    }
    const contentType = (response.headers()['content-type'] || '').toLowerCase();
    const matched = exts.some((ext) => pathname.endsWith(ext))
      || (exts.includes('.avif') && contentType.startsWith('image/avif'));
    if (matched) {
      records.push({
        url: pathname,
        cacheControl: (response.headers()['cache-control'] || '').trim(),
      });
    }
  });
  return {
    records,
    verify() {
      const missing = records.filter((r) => !r.cacheControl);
      return { ok: missing.length === 0, checked: records.length, missing };
    },
  };
}

// 2. Contrast inside expanded <details>, mobile nav panels, dropdown menus, and open modals.
async function checkExpandedMenuContrast(page) {
  return page.evaluate(() => {
    const parse = (c) => {
      const m = (c || '').match(/rgba?\(([^)]+)\)/);
      if (!m) return null;
      const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
      return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
    };
    const blend = (f, b) => ({
      r: f.r * f.a + b.r * (1 - f.a),
      g: f.g * f.a + b.g * (1 - f.a),
      b: f.b * f.a + b.b * (1 - f.a),
      a: 1,
    });
    const lum = (c) => {
      const f = (v) => {
        v /= 255;
        return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
      };
      return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
    };
    const ratio = (a, b) => {
      const x = lum(a), y = lum(b);
      return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
    };
    const bgOf = (el) => {
      const stack = [];
      for (let e = el; e; e = e.parentElement) {
        const cs = getComputedStyle(e);
        if (cs.backgroundImage && cs.backgroundImage !== 'none') return null;
        const c = parse(cs.backgroundColor);
        if (c && c.a > 0) {
          stack.push(c);
          if (c.a >= 1) break;
        }
      }
      let base = { r: 255, g: 255, b: 255, a: 1 };
      for (let i = stack.length - 1; i >= 0; i--) base = blend(stack[i], base);
      return base;
    };
    const isVisible = (el) => {
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
    };

    const failures = [];
    let checked = 0;
    const scanRoot = (root, surfaceLabel) => {
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        const text = (node.nodeValue || '').replace(/\s+/g, ' ').trim();
        if (!text) continue;
        const el = node.parentElement;
        if (!el || el.closest('script,style,noscript,svg,template,[aria-hidden="true"],[inert]')) continue;
        if (!isVisible(el)) continue;
        const cs = getComputedStyle(el);
        const fg = parse(cs.color);
        const bg = bgOf(el);
        if (!fg || !bg) continue;
        const eff = blend({ r: fg.r, g: fg.g, b: fg.b, a: fg.a * (parseFloat(cs.opacity) || 1) }, bg);
        const size = parseFloat(cs.fontSize);
        const bold = parseInt(cs.fontWeight, 10) >= 700;
        const need = (size >= 24 || (size >= 18.66 && bold)) ? 3.0 : 4.5;
        const r = ratio(eff, bg);
        checked++;
        if (r < need) {
          failures.push({
            surface: surfaceLabel,
            tag: el.tagName.toLowerCase(),
            active: el.classList.contains('active') || el.hasAttribute('aria-current'),
            ratio: Math.round(r * 100) / 100,
            need,
            color: cs.color,
            bg: `rgb(${Math.round(bg.r)}, ${Math.round(bg.g)}, ${Math.round(bg.b)})`,
            text: text.slice(0, 40),
          });
        }
      }
    };

    for (const details of Array.from(document.querySelectorAll('details')).slice(0, 32)) {
      const summary = details.querySelector(':scope > summary');
      if (!summary || !isVisible(summary)) continue;
      const wasOpen = details.open;
      if (!wasOpen) details.open = true;
      scanRoot(details, 'details');
      if (!wasOpen) details.open = false;
    }
    for (const surface of document.querySelectorAll('dialog[open], .modal.show, .dropdown-menu.show, [role="menu"]')) {
      if (isVisible(surface)) scanRoot(surface, surface.tagName.toLowerCase());
    }
    return { ok: failures.length === 0, checked, failures: failures.slice(0, 20) };
  });
}

// 3. Mobile viewport horizontal overflow + scrollHeight guard.
async function checkViewportGeometry(page, viewportWidth, maxMobileHeight = DEFAULT_MAX_MOBILE_HEIGHT) {
  const geom = await page.evaluate(() => ({
    innerWidth: window.innerWidth,
    scrollWidth: document.documentElement.scrollWidth,
    scrollHeight: document.documentElement.scrollHeight,
  }));
  const noHScroll = geom.scrollWidth <= geom.innerWidth;
  const mobileHeightOk = viewportWidth > 480 || (geom.scrollHeight > 0 && geom.scrollHeight <= maxMobileHeight);
  return {
    ok: noHScroll && mobileHeightOk,
    noHScroll,
    mobileHeightOk,
    maxMobileHeight: viewportWidth <= 480 ? maxMobileHeight : null,
    ...geom,
  };
}

// 4. Full-document heading hierarchy (no cap), single h1, no nested <main>, no nested interactive controls.
async function checkStructureAndHeadings(page) {
  return page.evaluate(() => {
    const isVisible = (el) => {
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden'
        && !el.closest('[aria-hidden="true"], [inert]');
    };
    const headings = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6,[role="heading"]'))
      .filter(isVisible)
      .map((el) => ({
        level: el.tagName.startsWith('H') ? Number(el.tagName[1]) : Number(el.getAttribute('aria-level') || 2),
        text: (el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60),
      }))
      .filter((h) => h.text !== '');

    const h1Count = headings.filter((h) => h.level === 1).length;
    const skips = [];
    let prev = 0;
    const startIdx = Math.max(0, headings.findIndex((h) => h.level === 1));
    for (let i = startIdx; i < headings.length; i++) {
      const h = headings[i];
      if (i > startIdx && prev && h.level > prev + 1) {
        skips.push(`h${prev} -> h${h.level} "${h.text}"`);
      }
      prev = h.level;
    }

    const nestedMain = Array.from(document.querySelectorAll('main, [role="main"]'))
      .filter((el) => isVisible(el) && el.parentElement && el.parentElement.closest('main, [role="main"]'))
      .map((el) => el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).trim().split(/\s+/)[0] : ''));

    const nestedInteractive = Array.from(
      document.querySelectorAll('summary a[href], summary button, a[href] a[href], a[href] button, button a[href], button button'),
    )
      .filter(isVisible)
      .map((el) => ({ tag: el.tagName.toLowerCase(), text: (el.innerText || '').trim().slice(0, 40) }));

    return {
      ok: h1Count === 1 && skips.length === 0 && nestedMain.length === 0 && nestedInteractive.length === 0,
      h1Count,
      totalHeadings: headings.length,
      skips,
      nestedMain,
      nestedInteractive,
    };
  });
}

// 5a. Deep keyboard tab-walk (up to 500 stops) with focus-loop/trap detection.
async function checkKeyboardTabWalk(page, maxStops = DEFAULT_MAX_TAB_STOPS) {
  await page.evaluate(() => {
    if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
    document.body.setAttribute('tabindex', '-1');
    document.body.focus();
    document.body.removeAttribute('tabindex');
  });
  let first = null;
  let last = null;
  let stuck = 0;
  let wrapped = false;
  let trap = false;
  let stops = 0;
  const seenCounts = new Map();
  for (let i = 0; i < maxStops; i++) {
    await page.keyboard.press('Tab');
    const id = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body || el === document.documentElement) return null;
      const r = el.getBoundingClientRect();
      return `${el.tagName}#${el.id || ''}.${String(el.className || '').slice(0, 24)}|${Math.round(r.x)},${Math.round(r.y)}`;
    });
    if (!id) {
      if (i > 3) break;
      continue;
    }
    stops++;
    if (first === null) first = id;
    else if (id === first) { wrapped = true; break; }
    if (id === last) {
      stuck++;
      if (stuck >= 3) { trap = true; break; }
    } else {
      stuck = 0;
    }
    const visits = (seenCounts.get(id) || 0) + 1;
    seenCounts.set(id, visits);
    if (visits >= 3) { trap = true; break; }
    last = id;
  }
  return { ok: !trap && stops > 0, stops, maxStops, wrapped, trap };
}

// 5b. Modal Escape-close-and-reopen idempotency check (non-destructive).
async function checkModalEscapeReopen(page, triggerSelector, dialogSelector = 'dialog[open]') {
  if (!triggerSelector) return { ok: true, skipped: true };
  const trigger = page.locator(triggerSelector).first();
  if (!(await trigger.count()) || !(await trigger.isVisible().catch(() => false))) {
    return { ok: true, present: false };
  }
  const issues = [];
  await trigger.click();
  await page.waitForTimeout(100);
  const opened1 = await page.locator(dialogSelector).count();
  if (!opened1) issues.push(`modal ${dialogSelector} did not open on first click`);

  await page.keyboard.press('Escape');
  await page.waitForTimeout(100);
  const closedAfterEsc = (await page.locator(dialogSelector).count()) === 0;
  if (!closedAfterEsc) issues.push(`Escape did not close modal ${dialogSelector}`);

  await trigger.click();
  await page.waitForTimeout(100);
  const opened2 = await page.locator(dialogSelector).count();
  if (!opened2) issues.push(`modal ${dialogSelector} did not reopen after Escape`);

  await page.keyboard.press('Escape');
  await page.waitForTimeout(80);
  return { ok: issues.length === 0, present: true, issues };
}

// 6. Navbar/header touch targets (>=24px AA, >=44px primary), control overlap, and localized copy leak scan.
async function checkHeaderTargetsAndCopy(page, forbiddenWords = []) {
  return page.evaluate((words) => {
    const isVisible = (el) => {
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden'
        && !el.closest('.dropdown-menu:not(.show), [aria-hidden="true"], [inert]');
    };
    const primaryNavSel = '.navbar-toggler, [data-toggler="drawers"], [data-toggle="drawer"], .drawer-toggler, .bmu-catalogue-nav__icon';
    const controls = Array.from(document.querySelectorAll('header a[href], header button, header summary, .navbar a[href], .navbar button, .navbar summary'))
      .filter(isVisible);

    const undersized = [];
    for (const el of controls) {
      const r = el.getBoundingClientRect();
      const min = el.matches(primaryNavSel) ? 44 : 24;
      if (r.width < min - 0.5 || r.height < min - 0.5) {
        undersized.push({
          tag: el.tagName.toLowerCase(),
          text: (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 40),
          size: `${Math.round(r.width)}x${Math.round(r.height)}`,
          min,
        });
      }
    }

    const overlaps = [];
    const rects = controls.map((el) => ({ el, r: el.getBoundingClientRect() }));
    for (let i = 0; i < rects.length; i++) {
      for (let j = i + 1; j < rects.length; j++) {
        const A = rects[i], B = rects[j];
        if (A.el.contains(B.el) || B.el.contains(A.el)) continue;
        const ix = Math.min(A.r.right, B.r.right) - Math.max(A.r.left, B.r.left);
        const iy = Math.min(A.r.bottom, B.r.bottom) - Math.max(A.r.top, B.r.top);
        if (ix > 2 && iy > 2) {
          overlaps.push({
            a: (A.el.innerText || A.el.tagName).trim().slice(0, 30),
            b: (B.el.innerText || B.el.tagName).trim().slice(0, 30),
            overlap: `${Math.round(ix)}x${Math.round(iy)}`,
          });
        }
      }
    }

    const copyLeaks = [];
    const wordSet = new Set(words.map((w) => w.toLowerCase()));
    const scanNodes = Array.from(document.querySelectorAll('header a, header button, .navbar a, .navbar button, main h1, main h2, main h3, main a, main button, main label, main th'))
      .filter(isVisible);
    for (const el of scanNodes) {
      const text = (el.innerText || '').replace(/\s+/g, ' ').trim();
      if (!text) continue;
      if (/\[\[[a-z0-9_]+\]\]/i.test(text)) copyLeaks.push({ reason: 'placeholder', text: text.slice(0, 50) });
      else if (/\w\((s|en|len)\)/i.test(text)) copyLeaks.push({ reason: 'stock-plural', text: text.slice(0, 50) });
      else if (wordSet.size && wordSet.has(text.toLowerCase())) copyLeaks.push({ reason: 'forbidden-word', text: text.slice(0, 50) });
    }

    return {
      ok: undersized.length === 0 && overlaps.length === 0 && copyLeaks.length === 0,
      checkedControls: controls.length,
      undersized,
      overlaps,
      copyLeaks: copyLeaks.slice(0, 20),
    };
  }, forbiddenWords);
}

async function runContract(page, opts = {}) {
  const viewportWidth = opts.viewportWidth || (page.viewportSize() ? page.viewportSize().width : 1440);
  const results = {
    assetCache: opts.cacheTracker ? opts.cacheTracker.verify() : { ok: true, skipped: true },
    expandedContrast: await checkExpandedMenuContrast(page),
    viewportGeometry: await checkViewportGeometry(page, viewportWidth, opts.maxMobileHeight || DEFAULT_MAX_MOBILE_HEIGHT),
    structureAndHeadings: await checkStructureAndHeadings(page),
    keyboardTabWalk: await checkKeyboardTabWalk(page, opts.maxTabStops || DEFAULT_MAX_TAB_STOPS),
    modalEscapeReopen: await checkModalEscapeReopen(page, opts.modalTrigger, opts.modalDialog),
    headerTargetsAndCopy: await checkHeaderTargetsAndCopy(page, opts.forbiddenWords || []),
  };
  results.ok = Object.values(results).every((r) => typeof r !== 'object' || r.ok !== false);
  return results;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const { chromium } = require(
    process.env.PLAYWRIGHT_MODULE
      || (process.env.HOME + '/.local/share/mise/installs/playwright/latest/node_modules/playwright'),
  );
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM || '/usr/bin/chromium',
    args: ['--no-sandbox'],
  });
  const report = { url: args.url, viewports: [], ok: true };
  try {
    for (const vp of args.viewports) {
      const [width, height] = vp.split('x').map(Number);
      assert(Number.isInteger(width) && Number.isInteger(height) && width > 0 && height > 0, `Invalid viewport: ${vp}`);
      const ctx = await browser.newContext({ viewport: { width, height } });
      const page = await ctx.newPage();
      const cacheTracker = attachAssetCacheTracker(page, args.cacheExts);
      const resp = await page.goto(args.url, { waitUntil: 'networkidle', timeout: 60000 });
      assert(resp && resp.status() < 400, `HTTP failure loading ${args.url}: ${resp ? resp.status() : 'no response'}`);
      const checks = await runContract(page, {
        viewportWidth: width,
        maxMobileHeight: args.maxMobileHeight,
        maxTabStops: args.maxTabStops,
        modalTrigger: args.modalTrigger,
        modalDialog: args.modalDialog,
        forbiddenWords: args.forbiddenWords,
        cacheTracker,
      });
      report.viewports.push({ viewport: vp, checks });
      if (!checks.ok) report.ok = false;
      await ctx.close();
    }
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(report, null, 2));
  process.exit(report.ok ? 0 : 1);
}

module.exports = {
  DEFAULT_MAX_MOBILE_HEIGHT,
  DEFAULT_MAX_TAB_STOPS,
  DEFAULT_CACHE_EXTS,
  attachAssetCacheTracker,
  checkExpandedMenuContrast,
  checkViewportGeometry,
  checkStructureAndHeadings,
  checkKeyboardTabWalk,
  checkModalEscapeReopen,
  checkHeaderTargetsAndCopy,
  runContract,
};

if (require.main === module) {
  main().catch((err) => {
    console.error(err);
    process.exit(2);
  });
}
