"""
speaking_slots.py: the Presentation Slot Spinner for the Group Project, run from the instructor dashboard.

Lives next to group_project.py in 'Fall 2026/shared-public/'. The teams come from the class's saved setup (teams with
at least one member), so nothing is typed in. Each team in turn spins the wheel and lands on one of the open time slots.

The draw is made in Python when the cell runs (random.sample, one slot per team) and saved, so a page reload, a
second run of the cell, or a kernel restart never changes anyone's slot. The wheel then spins to those slots one team
at a time, for the class to watch. To draw again: redraw=True (the old schedule is archived, not deleted).

Instructor:  speaking_wheel('08', start='9:30')                          8 teams in an 80-minute class at 9:30
             speaking_wheel('08', start='17:30', duration=80, minutes=9) 9-minute talks (None = share the time equally)
             speaking_wheel('08', start='9:30', date='Wed Dec 9')        the day, shown on the schedule page
             speaking_wheel('08')  (again)                               spins again to the SAME saved slots
             speaking_wheel('08', start='9:30', redraw=True)             a new draw (the old one is archived)
             speaking_wheel('08', start='9:30', fixed={'JAWN': 1})       JAWN goes 1st; everyone else is drawn
             speaking_wheel('08', start='9:30', fixed={'JAWN': 1, 'Data Owls': -1})   ... and Data Owls goes last
             move_slot('08', 'JAWN', 1)                                  after the draw: JAWN swaps into slot 1
             speaking_schedule('08')                                     the saved schedule, and the projector page
The schedule page: group_project_schedule_<section>.html in the notebook's folder.
finals_slideshow() puts the teams in their speaking order when a class has a schedule.
"""
import os, json, html, random, datetime, shutil

import group_project as gp
from group_project import get_section, load_members, _norm_section

__all__ = ['speaking_wheel', 'speaking_schedule', 'load_schedule', 'move_slot']

COURSE = 'SCTC 1013 · Elements of Data Science'
# slice colours: distinct, white text readable on each
SLOT_COLORS = ['#D85A30', '#1D9E75', '#378ADD', '#BA7517', '#993556', '#534AB7', '#639922', '#A32D2D',
               '#0F7C8C', '#7A5C2E', '#C2410C', '#4B5563']


# ============================================================================ storage
def _path(section):
    return os.path.join(gp._dir('schedule'), f'{_norm_section(section)}.json')


def load_schedule(section):
    """The saved speaking schedule for one class, or None:
    {'section', 'date', 'minutes', 'slots': [label, ...], 'order': [{'team', 'slot', 'time'}, ...] in spin order}."""
    return gp._read(_path(section))


def _archive(section):
    p = _path(section)
    if os.path.exists(p):
        dest = gp._dir('_history', 'schedule')
        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        shutil.copy2(p, os.path.join(dest, f'{_norm_section(section)}_{stamp}.json'))
        return os.path.join(dest, f'{_norm_section(section)}_{stamp}.json')


# ============================================================================ time slots
def _clock(t):
    """'9:30', '17:30', '5:30 PM' -> datetime on a dummy day. With no AM/PM, 1:00–7:59 is read as afternoon
    (no class starts at 3:30 in the morning): '3:30' is 3:30 PM, '9:30' is 9:30 AM."""
    t = str(t).strip().upper().replace('.', '')
    for fmt in ('%H:%M', '%I:%M %p', '%I:%M%p', '%I %p', '%I%p'):
        try:
            d = datetime.datetime.strptime(t, fmt)
            if fmt == '%H:%M' and 1 <= d.hour <= 7:
                d += datetime.timedelta(hours=12)
            return d
        except ValueError:
            pass
    raise ValueError(f"start={t!r}: use a time like '9:30', '17:30' or '5:30 PM'")


def _hm(d):
    return d.strftime('%I:%M').lstrip('0')


def _slot_labels(n, start, duration, setup, wrap_up, minutes):
    "(labels, minutes per team, warning or '')."
    avail = duration - setup - wrap_up
    each = minutes or max(1, avail // n)
    t0 = _clock(start) + datetime.timedelta(minutes=setup)
    labels = []
    for i in range(n):
        s = t0 + datetime.timedelta(minutes=i * each)
        e = s + datetime.timedelta(minutes=each)
        same = s.strftime('%p') == e.strftime('%p')
        labels.append(f'{_hm(s)}–{_hm(e)} {e.strftime("%p")}' if same
                      else f'{_hm(s)} {s.strftime("%p")}–{_hm(e)} {e.strftime("%p")}')
    warn = ''
    if n * each > avail:
        warn = (f'{n} teams × {each} min = {n * each} min, but the class has {avail} min after setup and wrap-up: '
                f'the last talks run past the end of class.')
    return labels, each, warn


def _teams(section):
    "The class's teams with at least one member, in the order the class set them up."
    cfg = get_section(section)
    if not cfg:
        return []
    have = {m['team'] for m in load_members(section)}
    return [t for t in cfg['teams'] if t in have]


# ============================================================================ the wheel
_WHEEL = r"""
<div id="pw-root-%%UID%%" style="font-family:system-ui,'Segoe UI',Arial,sans-serif;max-width:900px;border-radius:12px;overflow:hidden;margin:8px 0;box-shadow:0 2px 12px rgba(0,0,0,.08);border:1px solid #E0DDD6">
  <div style="background:linear-gradient(135deg,#1A1226,#2D1B3D);padding:14px 22px;border-left:6px solid #9E1B34;display:flex;align-items:center;gap:14px">
    <div style="font-size:28px">🎡</div>
    <div><div style="font-size:20px;font-weight:800;color:#F0C040">Presentation Slot Spinner</div>
      <div id="pw-course-%%UID%%" style="font-size:13px;color:#D9D2E0"></div></div>
  </div>
  <div style="display:flex;flex-wrap:wrap;background:#FBFAF7">
    <div style="padding:20px;flex:0 0 auto;text-align:center;border-right:1px solid #EEE9E1">
      <div style="background:#fff;border:1px solid #E8E3DA;border-radius:8px;padding:10px 18px;margin-bottom:16px;min-width:400px">
        <div style="font-size:11px;color:#9A93A3;text-transform:uppercase;letter-spacing:2px;margin-bottom:3px">now spinning for</div>
        <div id="pw-team-%%UID%%" style="font-size:22px;font-weight:800;color:#1A1226">&#8212;</div>
      </div>
      <div style="position:relative;display:inline-block;margin-bottom:12px">
        <div style="position:absolute;top:-16px;left:50%;transform:translateX(-50%);font-size:26px;color:#9E1B34;z-index:5;line-height:1">&#9660;</div>
        <canvas id="pw-canvas-%%UID%%" width="440" height="440" style="display:block;border-radius:50%;border:1px solid #ddd"></canvas>
      </div>
      <div><button id="pw-btn-%%UID%%" style="background:#9E1B34;color:#fff;border:none;padding:12px 44px;font-size:17px;font-weight:700;border-radius:26px;cursor:pointer">Spin!</button></div>
      <div id="pw-status-%%UID%%" style="font-size:15px;color:#4A4453;margin-top:10px;min-height:20px;font-weight:600"></div>
    </div>
    <div style="padding:20px;flex:1;min-width:300px">
      <div style="font-size:11px;font-weight:700;color:#9A93A3;text-transform:uppercase;letter-spacing:2px;padding-bottom:8px;border-bottom:1px solid #EEE9E1;margin-bottom:10px">Class schedule</div>
      <div id="pw-list-%%UID%%" style="display:flex;flex-direction:column;gap:6px"></div>
      <div id="pw-done-%%UID%%" style="display:none;margin-top:14px;font-size:13px;color:#2E7D50;font-weight:600"></div>
    </div>
  </div>
</div>
<script>
(function () {
  var DATA = %%DATA%%, UID = DATA.uid;
  function init() {
    var canvas = document.getElementById('pw-canvas-' + UID);
    if (!canvas) { setTimeout(init, 80); return; }
    var groups = DATA.groups, slots = DATA.slots, colors = DATA.colors, targets = DATA.targets;
    var n = slots.length, TWO_PI = Math.PI * 2, slice = TWO_PI / n;
    var angle = 0, spinning = false, currentIdx = 0, usedSlots = new Set(), assignments = {};
    var ctx = canvas.getContext('2d'), cx = canvas.width / 2, cy = canvas.height / 2, R = Math.min(cx, cy) - 6;
    var teamEl = document.getElementById('pw-team-' + UID), statusEl = document.getElementById('pw-status-' + UID);
    var listEl = document.getElementById('pw-list-' + UID), doneEl = document.getElementById('pw-done-' + UID);
    var spinBtn = document.getElementById('pw-btn-' + UID);
    document.getElementById('pw-course-' + UID).textContent = DATA.course;
    teamEl.textContent = groups[0];
    drawWheel(0); renderList();
    spinBtn.addEventListener('click', spin);

    function drawWheel(a) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      for (var i = 0; i < n; i++) {
        var s = -Math.PI / 2 + a + i * slice, e = s + slice, taken = usedSlots.has(i);
        ctx.beginPath(); ctx.moveTo(cx, cy); ctx.arc(cx, cy, R, s, e); ctx.closePath();
        ctx.fillStyle = taken ? '#d5d5d5' : colors[i]; ctx.fill();
        ctx.strokeStyle = '#fff'; ctx.lineWidth = 2.5; ctx.stroke();
        ctx.save(); ctx.translate(cx, cy); ctx.rotate(s + slice / 2);
        ctx.textAlign = 'right'; ctx.fillStyle = taken ? '#999' : '#fff';
        ctx.font = '700 ' + (n <= 6 ? 17 : n <= 9 ? 14 : 12) + 'px system-ui,"Segoe UI",Arial,sans-serif';
        ctx.fillText(slots[i], R - 10, 5); ctx.restore();
      }
      ctx.beginPath(); ctx.arc(cx, cy, 18, 0, TWO_PI); ctx.fillStyle = '#fff'; ctx.fill();
      ctx.strokeStyle = '#ccc'; ctx.lineWidth = 1; ctx.stroke();
      ctx.fillStyle = '#9E1B34'; ctx.font = '14px serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText('★', cx, cy); ctx.textBaseline = 'alphabetic';
    }

    function spin() {
      if (spinning || currentIdx >= groups.length) return;
      var target = targets[currentIdx];                      /* drawn and saved in Python */
      var tAngle = -((target + 0.5) * slice);
      while (tAngle <= angle) tAngle += TWO_PI;
      tAngle += (6 + Math.floor(Math.random() * 4)) * TWO_PI + (Math.random() - 0.5) * slice * 0.4;
      spinning = true; spinBtn.disabled = true; spinBtn.style.opacity = '0.4';
      statusEl.textContent = 'Spinning…';
      var t0 = angle, t1 = tAngle, dur = 3500 + Math.random() * 700, tStart = performance.now();
      function frame(now) {
        var p = Math.min((now - tStart) / dur, 1);
        angle = t0 + (t1 - t0) * (1 - Math.pow(1 - p, 5)); drawWheel(angle);
        if (p < 1) { requestAnimationFrame(frame); return; }
        spinning = false; usedSlots.add(target); drawWheel(angle);
        assignments[groups[currentIdx]] = { slot: slots[target], color: colors[target] };
        statusEl.textContent = groups[currentIdx] + '  →  ' + slots[target];
        currentIdx++; renderList();
        if (currentIdx < groups.length) {
          teamEl.textContent = groups[currentIdx];
          setTimeout(function () { spinBtn.disabled = false; spinBtn.style.opacity = '1'; statusEl.textContent = ''; }, 900);
        } else {
          teamEl.textContent = 'All teams have a slot!'; spinBtn.style.display = 'none';
          doneEl.style.display = 'block'; doneEl.textContent = DATA.done;
        }
      }
      requestAnimationFrame(frame);
    }

    function renderList() {
      listEl.innerHTML = '';
      groups.forEach(function (g, i) {
        var a = assignments[g], isNext = (i === currentIdx);
        var row = document.createElement('div');
        row.style.cssText = 'display:flex;justify-content:space-between;align-items:center;gap:10px;padding:8px 12px;border-radius:6px;' +
          'background:' + (a ? a.color + '14' : '#fff') + ';border:1px solid ' + (a ? a.color + '44' : isNext ? '#bbb' : '#EEE9E1') +
          ';border-left:4px solid ' + (a ? a.color : isNext ? '#9E1B34' : '#E5E0D8') + ';';
        var nameD = document.createElement('div');
        nameD.style.cssText = 'font-size:15px;font-weight:' + (a || isNext ? '700' : '400') + ';color:' + (a || isNext ? '#1A1226' : '#9A93A3');
        nameD.textContent = (isNext ? '▶  ' : '') + g;
        var slotD = document.createElement('div');
        slotD.style.cssText = 'font-size:14px;font-weight:700;white-space:nowrap;color:' + (a ? a.color : '#B5AEBD');
        slotD.textContent = a ? a.slot : (isNext ? 'spinning next…' : 'pending');
        row.appendChild(nameD); row.appendChild(slotD); listEl.appendChild(row);
      });
    }
  }
  setTimeout(init, 50);
})();
</script>
"""


def _show_wheel(sched):
    uid = str(random.randint(100000, 999999))
    slots = sched['slots']
    target = {o['team']: o['slot'] for o in sched['order']}
    groups = [o['team'] for o in sched['order']]
    data = {'groups': groups, 'slots': slots, 'colors': (SLOT_COLORS * 4)[:len(slots)],
            'targets': [target[g] for g in groups], 'uid': uid,
            'course': f'{COURSE} · {_semester()} · Section {sched["section"]}' + (f' · {sched["date"]}' if sched.get('date') else ''),
            'done': f'Saved. Projector page: group_project_schedule_{sched["section"]}.html (right-click → Open in New Browser Tab).'}
    js = json.dumps(data).replace('<', r'<').replace('>', r'>').replace('&', r'&')
    gp._show(_WHEEL.replace('%%UID%%', uid).replace('%%DATA%%', js))


def _semester():
    import re
    return re.sub(r'([A-Za-z])(\d)', r'\1 \2', gp.TERM)


def speaking_wheel(section, start='9:30', duration=80, setup=5, wrap_up=5, minutes=None, date='',
                   redraw=False, replay=False, teams=None, fixed=None):
    """Instructor: the Presentation Slot Spinner for one class. Each team (in the class's team order) spins once and
    lands on an open time slot. The slots are drawn when this cell runs and saved; the wheel reveals them.

    start      class start time: '9:30', '17:30' or '5:30 PM'      duration   class length in minutes
    setup      minutes before the first talk                       wrap_up    minutes kept free at the end
    minutes    minutes per team (None = share the time equally)    date       the day, e.g. 'Wed Dec 9' (for the page)
    replay     spin again to the SAME saved slots                  redraw     a new draw (old one archived)
    teams      a list of team names instead of every team with members
    fixed      {team: position} pinned before the draw: 1 = first talk, 2 = second, ..., -1 = last, -2 = second to last.
               The other teams are drawn at random into the open slots. The wheel still spins for a pinned team and
               lands on its slot."""
    section = _norm_section(section)
    saved = load_schedule(section)
    if saved and not redraw:
        # the slots are saved: the wheel spins again and every team lands on the slot it already has.
        # New times (start, length, setup, wrap-up, minutes or date)? Keep the order and re-time it.
        timing = {'start': str(start), 'duration': duration, 'setup': setup, 'wrap_up': wrap_up, 'date': date}
        old = {k: saved.get(k) for k in timing}
        changed = (any(str(old[k]) != str(v) for k, v in timing.items() if k != 'date' or v)
                   or (minutes is not None and minutes != saved.get('minutes')))
        if changed:
            labels, each, warn = _slot_labels(len(saved['slots']), start, duration, setup, wrap_up, minutes)
            _archive(section)
            saved.update(timing, minutes=each, slots=labels, retimed_at=gp._now())
            if not date:
                saved['date'] = old['date'] or ''
            for o in saved['order']:
                o['time'] = labels[o['slot']]
            gp._write(_path(section), saved)
            _page(saved)
            print(f'Class {section}: same speaking order, new times: {labels[0]} to {labels[-1]} ({each} min each).'
                  + (f'\n⚠️ {warn}' if warn else ''))
        _show_wheel(saved)
        print(f'Class {section}: spinning to the saved slots (drawn {saved.get("drawn_at", "")[:16].replace("T", " ")}); '
              f'nothing changes. The table: speaking_schedule({section!r}). A new draw: '
              f'speaking_wheel({section!r}, start=..., redraw=True).')
        return
    names = list(teams) if teams else _teams(section)
    if not names:
        print(f'Class {section} has no teams with members yet.')
        return
    labels, each, warn = _slot_labels(len(names), start, duration, setup, wrap_up, minutes)
    pinned = _pinned(fixed, names, len(labels))
    if pinned is None:
        return
    free = random.sample([k for k in range(len(labels)) if k not in pinned.values()], len(names) - len(pinned))
    free_iter = iter(free)
    picks = [pinned[t] if t in pinned else next(free_iter) for t in names]
    sched = {'section': section, 'date': date, 'start': str(start), 'duration': duration, 'setup': setup,
             'wrap_up': wrap_up, 'minutes': each, 'slots': labels, 'drawn_at': gp._now(),
             'order': [{'team': t, 'slot': k, 'time': labels[k]} for t, k in zip(names, picks)]}
    old = _archive(section) if saved else None
    gp._write(_path(section), sched)
    _page(sched)
    _show_wheel(sched)
    print(f'{len(names)} teams × {each} min · setup {setup} min · wrap-up {wrap_up} min · class {duration} min'
          + (f'\n⚠️ {warn}' if warn else '')
          + (f'\n   The earlier draw was archived: {old}' if old else ''))


def _pinned(fixed, names, n):
    "{team: slot index} from {team: position}; None (with a message) if a team or position is not right."
    out = {}
    for team, pos in (fixed or {}).items():
        if team not in names:
            print(f'fixed: no team {team!r} here: {", ".join(names)}')
            return None
        if not isinstance(pos, int) or pos == 0 or abs(pos) > n:
            print(f'fixed: {team!r} → {pos!r}: use 1 to {n} (1 = first), or -1 for last.')
            return None
        k = pos - 1 if pos > 0 else n + pos
        if k in out.values():
            print(f'fixed: two teams were given position {pos}.')
            return None
        out[team] = k
    return out


def move_slot(section, team, position):
    """Instructor: after the draw, put one team in a given speaking position (1 = first, -1 = last). The team that had
    that slot takes the moved team's old slot (a swap), so nobody else moves. The projector page is rewritten."""
    section = _norm_section(section)
    sched = load_schedule(section)
    if not sched:
        print(f'Class {section} has no speaking slots yet: speaking_wheel({section!r}, start=..., fixed={{{team!r}: {position}}}).')
        return
    n = len(sched['slots'])
    pin = _pinned({team: position}, [o['team'] for o in sched['order']], n)
    if pin is None:
        return
    k = pin[team]
    mine = next(o for o in sched['order'] if o['team'] == team)
    other = next((o for o in sched['order'] if o['slot'] == k), None)
    if other is mine:
        print(f'{team} already has slot {k + 1} ({mine["time"]}).')
        return
    if other:
        other['slot'], other['time'] = mine['slot'], mine['time']
    mine['slot'], mine['time'] = k, sched['slots'][k]
    sched['moved_at'] = gp._now()
    _archive(section)
    gp._write(_path(section), sched)
    print(f'{team} now speaks at {mine["time"]}' + (f'; {other["team"]} moves to {other["time"]}.' if other else '.'))
    speaking_schedule(section)


# ============================================================================ the schedule
def _sorted(sched):
    return sorted(sched['order'], key=lambda o: o['slot'])


def _page(sched):
    "group_project_schedule_<section>.html: the projector / Canvas page, in speaking order."
    s = sched['section']
    rows = _sorted(sched)
    colors = (SLOT_COLORS * 4)[:len(sched['slots'])]
    bar = '<div class="gap"></div>'.join(
        f'<div style="flex:1;background:{colors[o["slot"]]}">{html.escape(o["team"])}</div>' for o in rows)
    cards = ''.join(
        f'<div class="card" style="border-left:6px solid {colors[o["slot"]]};animation-delay:{i * 0.15:.2f}s">'
        f'<div class="n">{i + 1}</div><div><div class="time">{html.escape(o["time"])}</div>'
        f'<div class="name">{html.escape(o["team"])}</div></div></div>' for i, o in enumerate(rows))
    day = f' · {html.escape(sched["date"])}' if sched.get('date') else ''
    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Presentation schedule · Section {s}</title><style>
@keyframes rise{{from{{opacity:0;transform:translateY(22px)}}}}
body{{font-family:system-ui,'Segoe UI',Arial,sans-serif;background:#F5F2EC;margin:0;padding:28px;color:#1A1226}}
.hdr{{background:linear-gradient(135deg,#1A1226,#2D1B3D);border-left:6px solid #9E1B34;border-radius:12px;padding:24px 30px;margin-bottom:24px}}
.hdr h1{{color:#F0C040;margin:0;font-size:2em}} .hdr p{{color:#D9D2E0;margin:6px 0 0;font-size:1.05em}}
.timeline{{display:flex;height:44px;border-radius:8px;overflow:hidden;margin-bottom:26px}}
.timeline div{{display:flex;align-items:center;justify-content:center;color:#fff;font-weight:700;font-size:13px;padding:0 6px;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis}} .timeline .gap{{flex:0 0 2px;background:#F5F2EC;padding:0}}
.cards{{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:16px}}
.card{{background:#fff;border-radius:10px;padding:18px 20px;box-shadow:0 2px 8px rgba(0,0,0,.06);display:flex;gap:16px;align-items:center;
  animation:rise .55s ease both}}
.n{{font-size:2em;font-weight:800;color:#C9C2D0;min-width:1.2em;text-align:center}}
.time{{font-size:15px;font-weight:700;color:#9E1B34;margin-bottom:4px}} .name{{font-size:21px;font-weight:800}}
.foot{{margin-top:28px;font-size:12px;color:#999;text-align:center}}</style></head><body>
<div class="hdr"><h1>🎤 Final presentations</h1><p>{COURSE} · {_semester()} · Section {s}{day} · {sched['minutes']} min per team</p></div>
<div class="timeline">{bar}</div><div class="cards">{cards}</div>
<p class="foot">Slots drawn with the Presentation Slot Spinner</p></body></html>"""
    path = f'group_project_schedule_{s}.html'
    with open(path, 'w', encoding='utf-8') as f:
        f.write(doc)
    return path


def speaking_schedule(section):
    """Instructor: the saved speaking order for one class, and the projector page group_project_schedule_<section>.html
    (right-click it in the file browser → Open in New Browser Tab; or paste it into a Canvas page with the HTML editor)."""
    section = _norm_section(section)
    sched = load_schedule(section)
    if not sched:
        print(f'Class {section} has no speaking slots yet: speaking_wheel({section!r}, start=...) draws them.')
        return
    colors = (SLOT_COLORS * 4)[:len(sched['slots'])]
    rows = ''.join(f'<tr><td style="padding:5px 12px;text-align:center;color:#888;width:40px">{i + 1}</td>'
                   f'<td style="padding:5px 12px;text-align:left;font-weight:700;color:{colors[o["slot"]]};white-space:nowrap">{html.escape(o["time"])}</td>'
                   f'<td style="padding:5px 12px;text-align:left;font-weight:700">{html.escape(o["team"])}</td></tr>'
                   for i, o in enumerate(_sorted(sched)))
    day = f' · {html.escape(sched["date"])}' if sched.get('date') else ''
    gp._show(f'<div style="font-family:system-ui,sans-serif;max-width:640px"><div style="font-size:15px;margin:4px 0 8px">'
             f'🎤 Speaking order · class {section}{day} · {sched["minutes"]} min per team</div>'
             f'<table style="border-collapse:collapse;font-size:15px;width:auto;min-width:420px"><tr style="background:#F2F0EC">'
             f'<th style="padding:5px 12px;text-align:center">#</th><th style="text-align:left;padding:5px 12px">Time</th><th style="text-align:left;padding:5px 12px">Team</th></tr>'
             f'{rows}</table></div>')
    print(f'Projector page: {_page(sched)} (right-click → Open in New Browser Tab).')


def speaking_order(section):
    "[team, ...] in speaking order, or [] if the class has no schedule (used by finals_slideshow)."
    sched = load_schedule(section)
    return [o['team'] for o in _sorted(sched)] if sched else []


def slot_of(section, team):
    "The team's time label, or ''."
    sched = load_schedule(section) or {}
    return next((o['time'] for o in sched.get('order', []) if o['team'] == team), '')
