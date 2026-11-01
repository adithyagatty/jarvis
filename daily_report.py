"""Renders a day's activity summary (from activity.summarize) as a self-contained HTML report."""
import datetime
import html
import math

from activity import CATEGORY_ORDER, duration

CSS = """
:root { color-scheme: light; --page: #f9f9f7; --surface: #fcfcfb; --ink: #0b0b0b; --ink-2: #52514e;
  --muted: #898781; --grid: #e1e0d9; --base: #c3c2b7; --ring: rgba(11,11,11,0.10);
  --c1: #2a78d6; --c2: #eb6834; --c3: #1baf7a; --c4: #eda100; --c5: #e87ba4; --c6: #008300; --c7: #898781; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { color-scheme: dark; --page: #0d0d0d;
  --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781; --grid: #2c2c2a; --base: #383835;
  --ring: rgba(255,255,255,0.10); --c1: #3987e5; --c2: #d95926; --c3: #199e70; --c4: #c98500; --c5: #d55181;
  --c6: #008300; --c7: #6f6e69; } }
:root[data-theme="dark"] { color-scheme: dark; --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec;
  --ink-2: #c3c2b7; --muted: #898781; --grid: #2c2c2a; --base: #383835; --ring: rgba(255,255,255,0.10);
  --c1: #3987e5; --c2: #d95926; --c3: #199e70; --c4: #c98500; --c5: #d55181; --c6: #008300; --c7: #6f6e69; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 900px; margin: 0 auto; padding: 32px 16px 48px; }
.eyebrow { margin: 0; color: var(--muted); font-size: 12px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; }
h1 { margin: 4px 0 20px; font-size: 22px; font-weight: 600; }
h2 { margin: 0 0 14px; font-size: 15px; font-weight: 600; }
h3 { margin: 16px 0 6px; font-size: 12px; font-weight: 600; color: var(--ink-2); }
.hero { font-size: 48px; font-weight: 600; line-height: 1.1; }
.sub { margin: 6px 0 0; color: var(--ink-2); }
.card { background: var(--surface); border: 1px solid var(--ring); border-radius: 12px; padding: 20px; margin-top: 16px; }
.story { margin: 0; font-size: 15px; color: var(--ink); max-width: 70ch; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.grid2 > .card { margin-top: 16px; min-width: 0; }
@media (max-width: 720px) { .grid2 { grid-template-columns: 1fr; gap: 0; } .hero { font-size: 40px; } }
.swatch { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 8px; flex: none; }
.bars { display: grid; grid-template-columns: minmax(120px, 170px) 1fr; row-gap: 10px; align-items: center; }
.bar-label { display: flex; align-items: center; color: var(--ink); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bar-track { display: flex; align-items: center; gap: 8px; min-width: 0; }
.bar { height: 16px; min-width: 3px; border-radius: 0 4px 4px 0; }
.bar-value { color: var(--ink-2); white-space: nowrap; font-variant-numeric: tabular-nums; }
.tl { display: grid; grid-template-columns: minmax(120px, 170px) 1fr; row-gap: 6px; }
.lane-label { display: flex; align-items: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.lane { position: relative; height: 22px; background: linear-gradient(var(--grid), var(--grid)) 0 50% / 100% 1px no-repeat; }
.hour { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--grid); }
.seg { position: absolute; top: 3px; bottom: 3px; min-width: 3px; border-radius: 4px; box-shadow: 0 0 0 1px var(--surface); }
.axis { position: relative; height: 18px; color: var(--muted); font-size: 11px; font-variant-numeric: tabular-nums; }
.axis span { position: absolute; transform: translateX(-50%); white-space: nowrap; }
@media (max-width: 560px) { .bars, .tl { grid-template-columns: 1fr; row-gap: 4px; }
  .bar-label, .lane-label { margin-top: 6px; }
  .axis span:not(:nth-child(3n+1)) { display: none; } }
table { width: 100%; border-collapse: collapse; table-layout: fixed; }
td { padding: 5px 0; border-top: 1px solid var(--grid); vertical-align: top; }
td:first-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-right: 12px; }
td:last-child { width: 96px; text-align: right; color: var(--ink-2); font-variant-numeric: tabular-nums; white-space: nowrap; }
.empty { color: var(--muted); margin: 0; }
footer { margin-top: 24px; color: var(--muted); font-size: 12px; }
#tip { position: fixed; z-index: 10; pointer-events: none; padding: 6px 10px; border-radius: 8px; font-size: 12px;
  background: var(--ink); color: var(--surface); max-width: 320px; box-shadow: 0 4px 16px rgba(0,0,0,.2); }
[data-tip] { cursor: default; }
[data-tip]:focus-visible { outline: 2px solid var(--ink); outline-offset: 2px; }
"""

SCRIPT = """
const tip = document.getElementById('tip');
function show(el, x, y) {
  tip.textContent = el.dataset.tip; tip.hidden = false;
  const w = tip.offsetWidth, h = tip.offsetHeight;
  tip.style.left = Math.min(x + 12, innerWidth - w - 8) + 'px';
  tip.style.top = (y - h - 12 < 8 ? y + 16 : y - h - 12) + 'px';
}
document.querySelectorAll('[data-tip]').forEach(el => {
  el.addEventListener('mousemove', e => show(el, e.clientX, e.clientY));
  el.addEventListener('mouseleave', () => { tip.hidden = true; });
  el.addEventListener('focus', () => { const r = el.getBoundingClientRect(); show(el, r.left, r.top); });
  el.addEventListener('blur', () => { tip.hidden = true; });
});
"""


def _colour(category: str) -> str:
    index = CATEGORY_ORDER.index(category) if category in CATEGORY_ORDER else len(CATEGORY_ORDER) - 1
    return f"var(--c{index + 1})"


def _clock(moment: datetime.datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0")


def _table(rows, empty: str) -> str:
    if not rows:
        return f'<p class="empty">{html.escape(empty)}</p>'
    body = "".join(f'<tr><td title="{html.escape(name)}">{html.escape(name)}</td><td>{duration(seconds)}</td></tr>'
                   for name, seconds in rows)
    return f"<table>{body}</table>"


def _bars(summary: dict) -> str:
    total, cats = summary["total"], summary["categories"]
    largest = max(cats.values())
    rows = []
    for category, seconds in cats.most_common():
        share = round(100 * seconds / total)
        label = f"{duration(seconds)} · {share}%"
        rows.append(
            f'<div class="bar-label"><span class="swatch" style="background:{_colour(category)}"></span>'
            f'{html.escape(category)}</div>'
            f'<div class="bar-track"><div class="bar" tabindex="0" role="img" style="width:{78 * seconds / largest:.1f}%;'
            f'background:{_colour(category)}" data-tip="{html.escape(category)}: {label}" '
            f'aria-label="{html.escape(category)}: {label}"></div>'
            f'<span class="bar-value">{label}</span></div>')
    return f'<div class="bars">{"".join(rows)}</div>'


def _timeline(summary: dict) -> str:
    start = summary["first"].replace(minute=0, second=0, microsecond=0)
    end = summary["last"].replace(minute=0, second=0, microsecond=0) + datetime.timedelta(hours=1)
    hours = max(1, math.ceil((end - start).total_seconds() / 3600))
    span = hours * 3600
    step = 1 if hours <= 10 else 2
    where = lambda moment: 100 * (moment - start).total_seconds() / span
    ticks = [start + datetime.timedelta(hours=h) for h in range(0, hours + 1)]
    grid = "".join(f'<div class="hour" style="left:{where(t):.2f}%"></div>' for t in ticks)
    axis = "".join(f'<span style="left:{where(t):.2f}%">{t.strftime("%I %p").lstrip("0")}</span>'
                   for i, t in enumerate(ticks) if i % step == 0)
    lanes = []
    for category in [c for c in CATEGORY_ORDER if c in summary["periods"]]:
        tips = [f"{html.escape(category)} · {_clock(a)} to {_clock(b)} ({duration((b - a).total_seconds())})"
                for a, b in summary["periods"][category]]
        segments = "".join(
            f'<div class="seg" tabindex="0" role="img" style="left:{where(a):.2f}%;width:{where(b) - where(a):.2f}%;'
            f'background:{_colour(category)}" data-tip="{tip}" aria-label="{tip}"></div>'
            for (a, b), tip in zip(summary["periods"][category], tips))
        lanes.append(f'<div class="lane-label"><span class="swatch" style="background:{_colour(category)}"></span>'
                     f'{html.escape(category)}</div><div class="lane">{grid}{segments}</div>')
    return (f'<div class="tl">{"".join(lanes)}<div></div><div class="axis">{axis}</div></div>')


def render(summary: dict, story: str) -> str:
    day = summary["day"]
    title = f"{day:%A}, {day.day} {day:%B %Y}"
    story_card = f'<section class="card"><h2>Summary</h2><p class="story">{html.escape(story)}</p></section>' if story else ""
    coding = (f"<h3>Projects</h3>{_table(summary['projects'].most_common(6), '')}"
              f"<h3>Files</h3>{_table(summary['files'].most_common(8), '')}") if summary["projects"] else \
        '<p class="empty">No code editor time recorded.</p>'
    research = ""
    if summary["searches"]:
        research += f"<h3>Searches</h3>{_table(summary['searches'].most_common(8), '')}"
    research += f"<h3>Pages</h3>{_table(summary['pages'].most_common(8), 'No browsing recorded.')}"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Work report · {html.escape(title)}</title>
<style>{CSS}</style>
</head>
<body>
<main>
  <header>
    <p class="eyebrow">Work report</p>
    <h1>{html.escape(title)}</h1>
    <div class="hero">{duration(summary['total'])}</div>
    <p class="sub">active between {_clock(summary['first'])} and {_clock(summary['last'])}</p>
  </header>
  {story_card}
  <section class="card"><h2>Where the time went</h2>{_bars(summary)}</section>
  <section class="card"><h2>Your day</h2>{_timeline(summary)}</section>
  <div class="grid2">
    <section class="card"><h2>Coding</h2>{coding}</section>
    <section class="card"><h2>Research</h2>{research}</section>
  </div>
  <section class="card"><h2>Apps</h2>{_table(summary['apps'].most_common(10), '')}</section>
  <footer>Recorded by Jarvis while it was running, not counting time you were away. Only app names, window
    titles and times are kept, on this PC. Generated {_clock(datetime.datetime.now())}.</footer>
</main>
<div id="tip" role="tooltip" hidden></div>
<script>{SCRIPT}</script>
</body>
</html>
"""
