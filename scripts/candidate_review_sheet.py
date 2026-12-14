"""
Candidate-event review sheet for a Walk Replay report (Section 3.7 classification by the analyst).

    python scripts/candidate_review_sheet.py <rec>_report.html [--draft draft.json] [--rater NAME]

Writes <rec>_candidate_review.html next to the report: one row per GNSS-flagged candidate (slowdown / GPS-speed
artefact) with the automatic IMU check, a link that opens the report at the candidate, a decision field and notes.
Decisions are kept in the browser (localStorage) and exported as CSV for the agreement check between raters.
The optional draft classification is hidden by default so a second rater classifies blind.
"""

from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

CLASSES = ["Corroborated behavioural event", "Probable sensor artefact", "Unresolved"]


def load_report_data(report: Path) -> dict:
    m = re.search(r'<script[^>]*id="walk-data"[^>]*>(.*?)</script>', report.read_text(encoding="utf8"), re.S)
    if not m:
        raise SystemExit(f"{report} has no embedded Walk Replay data")
    return json.loads(m.group(1))


def candidates(d: dict) -> list:
    """GNSS-flagged candidates (speed reductions and GPS stops) with the automatic IMU check, in time order."""
    out = []
    for e in d["events"]:
        if e["type"] not in ("slowdown", "gps_artifact", "stop"):
            continue
        x = e.get("details") or {}
        if "step_rate_ratio" not in x:
            continue
        is_red = "speed" in x
        out.append({"t": float(x.get("time", (e["t0"] + e["t1"]) / 2)),
                     "kind": "GNSS slowdown" if is_red else f"GNSS stop ({e['t1'] - e['t0']:.1f} s)",
                     "speed": f"{x['speed']:.2f} ({100 * x['speed_ratio']:.0f}%)" if is_red else "< 0.3",
                     "step_rate_pct": round(100 * x["step_rate_ratio"]), "rms_pct": round(100 * x["rms_ratio"]),
                     "supported": bool(x.get("confirmed")),
                     # RMS-only support (step rate unchanged) proved weak in the pilot video review
                     "basis": ("" if not x.get("confirmed") else "step rate" if x["step_rate_ratio"] <= 0.8 else "RMS only")})
    return sorted(out, key=lambda c: c["t"])


def build(report: Path, draft: dict, rater: str) -> Path:
    d = load_report_data(report)
    delta = (d["sources"]["gopro"].get("sync") or {}).get("delta_s")
    rows = []
    for i, c in enumerate(candidates(d), 1):
        t = c["t"]
        tv = f"{t + delta:.1f}" if delta is not None else "—"
        rows.append(
            f"<tr data-id='{t:.1f}'><td>{i}</td><td>{html.escape(c['kind'])}</td><td>{t:.1f}</td><td>{tv}</td>"
            f"<td>{c['speed']}</td><td>{c['step_rate_pct']}%</td>"
            f"<td>{c['rms_pct']}%</td><td>{'supported (' + c['basis'] + ')' if c['supported'] else 'not supported'}</td>"
            f"<td><a href='{html.escape(report.name)}#tab=timeline&t={t - 5:.1f}&w=20' target='replay'>open ▶</a></td>"
            f"<td class='draft'>{html.escape(draft.get(f'{t:.0f}', ''))}</td>"
            "<td><select><option value=''>—</option>" + "".join(f"<option>{c}</option>" for c in CLASSES) + "</select></td>"
            "<td><input type='text' placeholder='what the video shows'></td></tr>")
    rec = d["meta"]["recording_id"]
    out = report.with_name(report.name.replace("_report.html", "") + "_candidate_review.html")
    out.write_text(TEMPLATE.replace("%%REC%%", html.escape(f"{d['meta']['route_id']} · {rec}"))
                   .replace("%%KEY%%", json.dumps(f"review:{rec}")).replace("%%RATER%%", html.escape(rater))
                   .replace("%%ROWS%%", "\n".join(rows)).replace("%%N%%", str(len(rows))), encoding="utf8")
    return out


TEMPLATE = """<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><title>Candidate review %%REC%%</title>
<style>body{font-family:Segoe UI,Arial,sans-serif;margin:20px;color:#1e293b}table{border-collapse:collapse;width:100%;direction:ltr;font-size:14px}
th,td{border:1px solid #cbd5e1;padding:5px 7px;text-align:left}th{background:#f1f5f9}input[type=text]{width:98%}.draft{color:#7c3aed}
body:not(.showdraft) .draft{display:none}.box{background:#f8fafc;border:1px solid #e2e8f0;padding:10px 16px;border-radius:6px;margin-bottom:14px}
button{padding:6px 14px;margin-left:8px}</style></head><body>
<h2>סקירת אירועים מועמדים — %%REC%% (%%N%% מועמדים)</h2>
<div class="box"><b>כללי הכרעה (סעיף 3.7):</b><ul>
<li><b>Corroborated behavioural event</b> — בווידאו התמונה מפסיקה להתקדם (עמידה) או ההליכה מאטה בבירור, בהתאם ל-IMU.</li>
<li><b>Probable sensor artefact</b> — בווידאו התקדמות רציפה בקצב רגיל לאורך כל החלון (±3 s), וקצב הצעדים לא ירד.</li>
<li><b>Unresolved</b> — הווידאו לא מאפשר להכריע (מוסתר, חשוך, מחוץ לשדה הראייה), או שיש הקשר שבו האטה סבירה (מדרגות, שפת מדרכה, צפיפות) אבל לא IMU ולא וידאו מבססים אותה.</li></ul>
קישור "open" פותח את הדוח 5 שניות לפני המועמד בחלון של 20 שניות. צפו בווידאו לפחות 3 שניות לפני ואחרי, ורשמו מה רואים. ההחלטות נשמרות בדפדפן.</div>
<p>מסווג/ת: <input id="rater" value="%%RATER%%" style="width:160px"> <label><input type="checkbox" id="sd"> הצג טיוטת סיווג (להשאיר כבוי לסקירה עיוורת)</label>
<button id="csv">ייצוא CSV</button><button id="clear">ניקוי</button></p>
<table><thead><tr><th>#</th><th>kind</th><th>sensor t (s)</th><th>video t (s)</th><th>GNSS speed m/s (% mean)</th><th>IMU step rate</th><th>IMU RMS</th>
<th>automatic IMU check</th><th>replay</th><th class="draft">draft</th><th>decision</th><th>evidence / notes</th></tr></thead><tbody>
%%ROWS%%
</tbody></table>
<script>
const KEY = %%KEY%%, rows = [...document.querySelectorAll('tbody tr')], rater = document.getElementById('rater');
const load = () => JSON.parse(localStorage.getItem(KEY + ':' + rater.value) || '{}');
const save = () => { const s = {}; rows.forEach(r => s[r.dataset.id] = [r.querySelector('select').value, r.querySelector('input').value]);
  localStorage.setItem(KEY + ':' + rater.value, JSON.stringify(s)); };
const fill = () => { const s = load(); rows.forEach(r => { const v = s[r.dataset.id] || ['', ''];
  r.querySelector('select').value = v[0]; r.querySelector('input').value = v[1]; }); };
rows.forEach(r => r.addEventListener('change', save)); rater.addEventListener('change', fill); fill();
document.getElementById('sd').onchange = e => document.body.classList.toggle('showdraft', e.target.checked);
document.getElementById('clear').onclick = () => { if (confirm('Clear all decisions of this rater?')) { localStorage.removeItem(KEY + ':' + rater.value); fill(); } };
document.getElementById('csv').onclick = () => {
  const q = v => '"' + String(v).replace(/"/g, '""') + '"';
  const head = ['rater', 'n', 'kind', 'sensor_t', 'video_t', 'gnss_speed', 'imu_step_rate', 'imu_rms', 'imu_check', 'decision', 'notes'];
  const lines = rows.map(r => { const c = [...r.children].map(td => td.textContent.trim());
    return [rater.value, c[0], c[1], c[2], c[3], c[4], c[5], c[6], c[7], r.querySelector('select').value, r.querySelector('input').value].map(q).join(','); });
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['\\ufeff' + [head.join(','), ...lines].join('\\n')], {type: 'text/csv'}));
  a.download = `candidate_review_${rater.value || 'rater'}.csv`; a.click(); };
</script></body></html>"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("report", type=Path)
    ap.add_argument("--draft", type=Path, help="JSON {sensor time rounded to s: class} shown only on request")
    ap.add_argument("--rater", default="")
    a = ap.parse_args()
    draft = json.loads(a.draft.read_text(encoding="utf8")) if a.draft else {}
    print(build(a.report, draft, a.rater))


if __name__ == "__main__":
    main()
