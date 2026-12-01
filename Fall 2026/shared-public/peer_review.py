"""
peer_review.py: students rate the other teams' final presentations; each team sees its own results.

Lives next to group_project.py, final_submission.py and speaking_slots.py in 'Fall 2026/shared-public/'.

Students (GroupProject_PeerReview.ipynb):   peer_review()
    Their class and team come from the team wheel. Teams are listed in speaking order with their talk time. Each
    team shows its title, members, data set, key figure and the whole abstract, and, once you open ratings for it,
    five 0–10 scores (none chosen to start; all five needed to save) and an optional comment. A student can rate every team but their own, and change a rating
    until ratings close. At the top: their own team's averages and comments.

    The 5 characteristics: Presentation quality, Slide quality, Background, Statistical analysis, Conclusions.
    Comments are shown to the team they are about (with no name) and to the instructor. Ratings are kept in the
    shared folder like every other group-project file, so they are private from other students in the notebook,
    not locked away.

Instructor (dashboard):  reviews_board('08')                    speaking order, talk times, open/close per team, averages
                         open_reviews('08')  /  open_reviews('08', 'JAWN')     all teams, or one team after its talk
                         close_reviews('08')                    stop all rating (results stay visible to each team)
                         review_comments('08')                  every comment, with the rater's name
                         save_reviews('08')                     two CSVs: team averages, and every rating (participation)
                         canvas_reviews('08')                   the composite rating as a group grade, for Canvas import
                         peer_review(section='08', team='JAWN') preview the student page as JAWN sees it (nothing saved)
"""
import os, glob, csv, html, datetime

import ipywidgets as widgets
from IPython.display import display

import group_project as gp
from group_project import get_section, load_members, _norm_section, _read, _write, _now, _show, _box
from class_games import _slug, WHEEL_COLORS, CHERRY, GOLD
import final_submission as fs

__all__ = ['peer_review', 'reviews_board', 'open_reviews', 'close_reviews', 'review_comments', 'save_reviews',
           'canvas_reviews', 'CRITERIA']

CRITERIA = [('presentation', 'Presentation quality'), ('slides', 'Slide quality'), ('background', 'Background'),
            ('stats', 'Statistical analysis'), ('conclusions', 'Conclusions')]
COMMENT_LIMIT = 400


# ============================================================================ storage
def _team_dir(section, team):
    return gp._dir('reviews', _norm_section(section), _slug(team))


def _ratings(section, team):
    "Every saved rating of one team: [{'rater', 'name', 'rater_team', 'ratings', 'comment', 'at'}]."
    out = []
    for p in glob.glob(os.path.join(gp.ROOT, gp.TERM, 'reviews', _norm_section(section), _slug(team), '*.json')):
        r = _read(p)
        if r and isinstance(r.get('ratings'), dict):
            out.append(r)
    return sorted(out, key=lambda r: r.get('at', ''))


def _mine(section, team, player):
    return _read(os.path.join(_team_dir(section, team), f'{player}.json'))


def _summary(rows):
    "{'n', key: mean, ..., 'overall'} (means None when nobody has rated)."
    out = {'n': len(rows)}
    for key, _ in CRITERIA:
        vals = [float(r['ratings'][key]) for r in rows if r['ratings'].get(key) is not None]
        out[key] = sum(vals) / len(vals) if vals else None
    got = [out[k] for k, _ in CRITERIA if out[k] is not None]
    out['overall'] = sum(got) / len(got) if got else None
    return out


# ============================================================================ which teams, in which order
def _order(section):
    "[(team, talk time or '', color)] in speaking order (team order if no slots were drawn); teams with members."
    section = _norm_section(section)
    cfg = get_section(section) or {'teams': []}
    color = {t: WHEEL_COLORS[i % len(WHEEL_COLORS)] for i, t in enumerate(cfg['teams'])}
    have = {m['team'] for m in load_members(section)}
    try:
        from speaking_slots import load_schedule
        sched = load_schedule(section)
    except ImportError:
        sched = None
    if sched:
        rows = [(o['team'], o['time']) for o in sorted(sched['order'], key=lambda o: o['slot'])]
        rows += [(t, '') for t in cfg['teams'] if t in have and t not in {r[0] for r in rows}]
    else:
        rows = [(t, '') for t in cfg['teams'] if t in have]
    return [(t, when, color.get(t, CHERRY)) for t, when in rows]


def _open_for(section, team):
    cfg = get_section(section) or {}
    state = cfg.get('reviews_open')
    return state is True or (isinstance(state, list) and team in state)


# ============================================================================ instructor: open / close
def open_reviews(section, team=None):
    """Instructor: let students rate. open_reviews('08') opens every team; open_reviews('08', 'JAWN') opens one team
    (use it after each talk). Students see the change the next time they pick that team or click Refresh."""
    section = _norm_section(section)
    cfg = get_section(section)
    if not cfg:
        print(f'Class {section} has no teams yet.')
        return
    if team is None:
        cfg['reviews_open'] = True
        said = 'ratings are OPEN for every team.'
    else:
        if team not in cfg['teams']:
            print(f'No team {team!r} in class {section}: {", ".join(cfg["teams"])}')
            return
        state = cfg.get('reviews_open')
        if state is True:
            print(f'Class {section}: ratings are already open for every team.')
            return
        state = list(state) if isinstance(state, list) else []
        if team not in state:
            state.append(team)
        cfg['reviews_open'] = state
        said = f'ratings are OPEN for {team} ({len(state)} team(s) open).'
    gp._save_section(cfg)
    print(f'Class {section}: {said}')


def close_reviews(section):
    "Instructor: stop all rating in one class. Each team can still read its own results."
    section = _norm_section(section)
    cfg = get_section(section)
    if not cfg:
        print(f'Class {section} has no teams yet.')
        return
    cfg['reviews_open'] = False
    gp._save_section(cfg)
    print(f'Class {section}: ratings are CLOSED. Teams can still see their results.')


# ============================================================================ shared pieces of HTML
def _fmt(x):
    return '—' if x is None else f'{x:.1f}'


def _bar(x, color):
    w = 0 if x is None else max(0, min(100, x * 10))
    return (f'<div style="background:#EEE9E1;border-radius:4px;height:12px;width:100%;overflow:hidden">'
            f'<div style="background:{color};height:12px;width:{w:.0f}%"></div></div>')


def _project_html(section, team, when, color):
    "Title, members, data set, key figure and the whole abstract, like a slide but with nothing cut off."
    p = fs.load_final(section, team) or {}
    fig, png = fs._figure(section, team)
    members = html.escape(p.get('members', '')).replace('\n', ' · ')
    figure = (f'<div style="flex:1.2;min-width:300px">{fs._img_tag(png, style="border:1px solid #eee;border-radius:6px")}'
              f'<div style="font-size:13px;color:#555;margin-top:6px">{html.escape((fig or {}).get("caption", ""))}</div></div>'
              if png else '<div style="flex:1.2;min-width:300px;color:#aaa;padding:30px;text-align:center;'
                          'border:1px dashed #ddd;border-radius:6px">No key figure yet</div>')
    abstract = html.escape(p.get('abstract', '') or 'No abstract yet.')
    return (f'<div style="font-family:system-ui,sans-serif;max-width:1000px;background:#fff;border-radius:10px;'
            f'border-left:8px solid {color};box-shadow:0 1px 6px rgba(0,0,0,.06);padding:14px 18px;margin:6px 0">'
            f'<div style="font-size:12px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:{color}">'
            f'{html.escape(team)}{" · 🎤 " + html.escape(when) if when else ""}</div>'
            f'<div style="font-size:22px;font-weight:800;color:#1A1226;margin:4px 0">{html.escape(p.get("title") or "Untitled")}</div>'
            f'<div style="font-size:13px;color:#555">{members}{" · 📂 " + html.escape(p.get("dataset", "")) if p.get("dataset") else ""}</div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:18px;margin-top:12px">{figure}'
            f'<div style="flex:1;min-width:280px;font-size:14.5px;line-height:1.55;color:#222">'
            f'<div style="font-size:11px;font-weight:700;letter-spacing:.08em;color:#999;text-transform:uppercase">Abstract</div>'
            f'{abstract}</div></div></div>')


def _results_html(section, team, color, comments=True, names=False):
    rows = _ratings(section, team)
    s = _summary(rows)
    lines = ''.join(f'<tr><td style="padding:3px 10px 3px 0;white-space:nowrap">{label}</td>'
                    f'<td style="width:220px">{_bar(s[key], color)}</td>'
                    f'<td style="padding:3px 0 3px 10px;font-weight:700">{_fmt(s[key])}</td></tr>' for key, label in CRITERIA)
    notes = [r for r in rows if (r.get('comment') or '').strip()]
    said = ''
    if comments:
        said = (''.join(f'<div style="background:#F7F5F0;border-radius:6px;padding:6px 10px;margin:4px 0;font-size:13.5px">'
                        f'{html.escape(r["comment"].strip())}'
                        f'{" <span style=color:#999>— " + html.escape(r.get("name", "")) + " (" + html.escape(r.get("rater_team", "")) + ")</span>" if names else ""}'
                        f'</div>' for r in notes)
                or '<div style="color:#999;font-size:13px">No comments yet.</div>')
        said = f'<div style="margin-top:8px;font-size:12px;font-weight:700;color:#777">💬 Comments ({len(notes)})</div>{said}'
    return (f'<div style="font-family:system-ui,sans-serif;max-width:640px;font-size:14px">'
            f'<div style="margin-bottom:6px"><b style="font-size:18px">{_fmt(s["overall"])}</b> / 10 overall · '
            f'{s["n"]} rating{"s" if s["n"] != 1 else ""}</div><table style="border-collapse:collapse">{lines}</table>{said}</div>')


# ============================================================================ students
def peer_review(section=None, team=None):
    """Student: rate the other teams' final presentations (0–10 on five characteristics, plus an optional comment for
    that team), and see your own team's results. Run it again, or click Refresh, to see new ratings.

    Instructor preview: peer_review(section='08', team='JAWN') shows the page exactly as a JAWN student sees it, with
    the real titles, figures, abstracts and results. Every button works, but nothing is saved, and every team can be
    tried whether or not its ratings are open. team left out = the first team in speaking order."""
    preview = section is not None
    if preview:
        section = _norm_section(section)
        names = [t for t, _, _ in _order(section)]
        if not names:
            print(f'Class {section} has no teams with members yet.')
            return
        if team is not None and team not in names:
            print(f'No team {team!r} in class {section}: {", ".join(names)}')
            return
        rec = {'section': section, 'team': team or names[0], 'player': '__instructor_preview__', 'name': 'Instructor'}
    else:
        rec = gp._need_team()
        if not rec:
            return
    section, my_team, player = rec['section'], rec['team'], rec['player']
    is_open_for = (lambda t: True) if preview else (lambda t: _open_for(section, t))
    order = _order(section)
    color = {t: c for t, _, c in order}
    others = [(t, w, c) for t, w, c in order if t != my_team]

    if preview:
        _show(_box(f'👀 Instructor preview: what a {html.escape(my_team)} student sees in class {section}',
                   'Real titles, figures, abstracts and results. Every team can be tried, open or not; nothing you click is saved. '
                   f'Another team: peer_review(section={section!r}, team=...).', GOLD))
    _show(f'<div style="font-family:system-ui,sans-serif;background:linear-gradient(135deg,#1A1226,#2D1B3D);'
          f'border-left:6px solid {CHERRY};border-radius:10px;padding:14px 20px;max-width:1000px">'
          f'<div style="color:{GOLD};font-size:22px;font-weight:800">⭐ Peer ratings · class {section}</div>'
          f'<div style="color:#D9D2E0;font-size:14px;margin-top:4px">You are on <b>{html.escape(my_team)}</b>. '
          f'Rate every other team from 0 to 10 after its talk. Comments go to that team only, with no name.</div></div>')

    # ── my team's results
    mine_out = widgets.HTML()
    def show_mine(_=None):
        mine_out.value = (f'<div style="font-family:system-ui,sans-serif;font-size:15px;font-weight:800;margin:10px 0 4px">'
                          f'📊 How the class rated {html.escape(my_team)}</div>' + _results_html(section, my_team, color.get(my_team, CHERRY)))
    refresh = widgets.Button(description='🔄 Refresh my results', layout=widgets.Layout(width='190px'))
    refresh.on_click(show_mine)
    show_mine()
    display(widgets.VBox([mine_out, refresh]))

    if not others:
        _show(_box('No other teams yet.', 'Run this cell again later.'))
        return

    # ── rate the others
    def label(i, t, w):
        done = ' ✅ rated' if _mine(section, t, player) else ('' if is_open_for(t) else ' (not open yet)')
        return f'{i + 1} · {w + " · " if w else ""}{t}{done}'
    pick = widgets.Dropdown(options=[(label(i, t, w), t) for i, (t, w, _) in enumerate(others)],
                            description='Team:', layout=widgets.Layout(width='520px'))
    card = widgets.HTML()
    # 0–10 buttons that start with nothing chosen: a student has to click a score for every characteristic
    sliders = {key: widgets.ToggleButtons(options=list(range(11)), value=None,
                                          style={'button_width': '34px'}, layout=widgets.Layout(width='auto'))
               for key, _ in CRITERIA}
    rows = [widgets.HBox([widgets.HTML(f'<div style="font-family:sans-serif;font-size:14px;width:170px;padding-top:4px">'
                                       f'<b>{lab}</b></div>'), sliders[key]]) for key, lab in CRITERIA]
    comment = widgets.Textarea(placeholder=f'Optional: one thing that worked and one to improve (seen only by this team, '
                                           f'with no name; up to {COMMENT_LIMIT} characters)',
                               layout=widgets.Layout(width='520px', height='80px'))
    save = widgets.Button(description='💾 Save my rating', button_style='danger', layout=widgets.Layout(width='190px'))
    status = widgets.HTML()
    form = widgets.VBox(rows + [comment, widgets.HBox([save, status])])

    def load(_=None):
        t = pick.value
        w, c = next((w, c) for tt, w, c in others if tt == t)
        card.value = _project_html(section, t, w, c)
        prev = _mine(section, t, player)
        for key, _ in CRITERIA:
            v = (prev or {}).get('ratings', {}).get(key)
            sliders[key].value = int(v) if v is not None else None
        comment.value = (prev or {}).get('comment', '')
        is_open = is_open_for(t)
        for wdg in list(sliders.values()) + [comment, save]:
            wdg.disabled = not is_open
        if prev:
            status.value = f'<span style="color:#2E7D50">✅ You rated this team ({prev["at"][11:16]}). Change and save again any time.</span>'
        elif is_open:
            status.value = '<span style="color:#B26A00">Not rated yet: click a score from 0 to 10 for all five.</span>'
        else:
            status.value = '<span style="color:#888">Ratings for this team open after its talk. Pick it again then.</span>'

    def on_save(_):
        t = pick.value
        if not is_open_for(t):
            status.value = '<span style="color:#9E1B34">Ratings for this team are closed.</span>'
            return
        unset = [lab for key, lab in CRITERIA if sliders[key].value is None]
        if unset:
            status.value = (f'<span style="color:#9E1B34">Not saved: choose a score from 0 to 10 for '
                            f'{", ".join(unset)}.</span>')
            return
        if preview:
            status.value = (f'<span style="color:#2E7D50">✅ A student would see: “Saved your rating of {html.escape(t)}.” '
                            f'(Preview: nothing was saved.)</span>')
            return
        text = comment.value.strip()[:COMMENT_LIMIT]
        _write(os.path.join(_team_dir(section, t), f'{player}.json'),
               {'rater': player, 'name': rec.get('name', ''), 'rater_team': my_team, 'team': t,
                'ratings': {key: int(s.value) for key, s in sliders.items()}, 'comment': text, 'at': _now()})
        opts = [(label(k, tt, w), tt) for k, (tt, w, _) in enumerate(others)]
        pick.unobserve(load, 'value')
        pick.options, pick.value = opts, t
        pick.observe(load, 'value')
        status.value = f'<span style="color:#2E7D50">✅ Saved your rating of {html.escape(t)}. Next team: pick it above.</span>'

    pick.observe(load, 'value')
    save.on_click(on_save)
    load()
    _show('<div style="font-family:system-ui,sans-serif;font-size:15px;font-weight:800;margin:14px 0 4px">'
          '⭐ Rate the other teams, in speaking order</div>')
    display(widgets.VBox([pick, card, form]))


# ============================================================================ instructor
def _board_html(section):
    order = _order(section)
    members = load_members(section)
    size = {}
    for m in members:
        size[m['team']] = size.get(m['team'], 0) + 1
    head = ''.join(f'<th style="padding:6px 8px;font-size:12px">{lab}</th>' for _, lab in CRITERIA)
    body = ''
    for i, (t, w, c) in enumerate(order):
        s = _summary(_ratings(section, t))
        p = fs.load_final(section, t) or {}
        could = len(members) - size.get(t, 0)
        state = '🟢 open' if _open_for(section, t) else '⚪ closed'
        body += (f'<tr style="border-top:1px solid #eee"><td style="padding:6px 8px;color:#999">{i + 1}</td>'
                 f'<td style="padding:6px 8px;white-space:nowrap;font-weight:700;color:{CHERRY}">{html.escape(w) or "—"}</td>'
                 f'<td style="padding:6px 8px;border-left:5px solid {c}"><b>{html.escape(t)}</b>'
                 f'<div style="font-size:12px;color:#666;max-width:330px">{html.escape(p.get("title", ""))}</div></td>'
                 f'<td style="padding:6px 8px;white-space:nowrap">{state}</td>'
                 f'<td style="padding:6px 8px;text-align:center">{s["n"]} / {could}</td>'
                 + ''.join(f'<td style="padding:6px 8px;text-align:center">{_fmt(s[k])}</td>' for k, _ in CRITERIA)
                 + f'<td style="padding:6px 8px;text-align:center;font-size:17px;font-weight:800">{_fmt(s["overall"])}</td></tr>')
    stamp = datetime.datetime.now().strftime('%I:%M:%S %p').lstrip('0')
    return (f'<div style="font-family:system-ui,sans-serif;max-width:1150px">'
            f'<div style="background:linear-gradient(135deg,#1a1a2e,#2d0a16);color:#fff;border-radius:10px;padding:12px 18px;margin-bottom:8px">'
            f'<span style="color:{GOLD};font-size:20px;font-weight:800">⭐ Peer ratings · class {section}</span>'
            f'<span style="color:#B0A8B9;font-size:13px;margin-left:12px">speaking order · averages 0–10 · updated {stamp}</span></div>'
            f'<table style="border-collapse:collapse;font-size:14px;width:100%"><tr style="background:#F2F0EC">'
            f'<th>#</th><th style="text-align:left;padding:6px 8px">Talk</th><th style="text-align:left;padding:6px 8px">Team</th>'
            f'<th style="text-align:left;padding:6px 8px">Ratings</th><th style="padding:6px 8px;font-size:12px">Raters</th>{head}'
            f'<th style="padding:6px 8px">Overall</th></tr>{body}</table></div>')


def reviews_board(section):
    """Instructor: the class's teams in speaking order with their talk times, whether each is open for rating, how many
    students have rated it, and the average of each characteristic. Buttons open ratings for the team that just
    presented. It redraws when you click (no background refresh)."""
    section = _norm_section(section)
    if not get_section(section):
        print(f'Class {section} has no teams yet.')
        return
    out = widgets.HTML(_board_html(section))
    refresh = widgets.Button(description='🔄 Refresh', layout=widgets.Layout(width='120px'))
    refresh.on_click(lambda _: setattr(out, 'value', _board_html(section)))

    def opener(team):
        b = widgets.Button(description=f'▶ {team}'[:28], tooltip=f'Open ratings for {team}',
                           layout=widgets.Layout(width='auto'))
        def go(_):
            open_reviews(section, team)
            out.value = _board_html(section)
        b.on_click(go)
        return b
    all_btn = widgets.Button(description='Open all', button_style='success', layout=widgets.Layout(width='100px'))
    close_btn = widgets.Button(description='Close all', button_style='danger', layout=widgets.Layout(width='100px'))
    all_btn.on_click(lambda _: (open_reviews(section), setattr(out, 'value', _board_html(section))))
    close_btn.on_click(lambda _: (close_reviews(section), setattr(out, 'value', _board_html(section))))
    buttons = widgets.HBox([opener(t) for t, _, _ in _order(section)], layout=widgets.Layout(flex_flow='row wrap'))
    display(widgets.VBox([widgets.HBox([refresh, all_btn, close_btn]),
                          widgets.HTML('<span style="font-family:sans-serif;font-size:13px;color:#555">'
                                       'Open ratings for a team after its talk:</span>'), buttons, out]))


def review_comments(section, team=None):
    "Instructor: every comment (with the rater's name and team) and every team's averages; team='JAWN' for one team."
    section = _norm_section(section)
    for t, w, c in _order(section):
        if team and t != team:
            continue
        _show(f'<div style="font-family:system-ui,sans-serif;font-size:16px;font-weight:800;margin:14px 0 4px;color:{c}">'
              f'{html.escape(t)}{" · 🎤 " + html.escape(w) if w else ""}</div>' + _results_html(section, t, c, names=True))


def save_reviews(section):
    """Instructor: group_project_reviews_<section>.csv (one row per team: speaking order, talk time, raters, averages)
    and group_project_ratings_<section>.csv (every rating, with the rater's name: for participation credit).
    🔒 The second holds names and comments: keep it off GitHub."""
    section = _norm_section(section)
    keys = [k for k, _ in CRITERIA]
    labels = [lab for _, lab in CRITERIA]
    every = []
    p1 = f'group_project_reviews_{section}.csv'
    with open(p1, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['order', 'talk time', 'team', 'title', 'ratings'] + labels + ['overall'])
        for i, (t, when, _) in enumerate(_order(section)):
            rows = _ratings(section, t)
            every += rows
            s = _summary(rows)
            w.writerow([i + 1, when, t, (fs.load_final(section, t) or {}).get('title', ''), s['n']]
                       + [None if s[k] is None else round(s[k], 2) for k in keys]
                       + [None if s['overall'] is None else round(s['overall'], 2)])
    p2 = f'group_project_ratings_{section}.csv'
    with open(p2, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['rater', 'rater team', 'team rated'] + labels + ['comment', 'saved at'])
        for r in every:
            w.writerow([r.get('name', ''), r.get('rater_team', ''), r.get('team', '')]
                       + [r['ratings'].get(k) for k in keys] + [r.get('comment', ''), r.get('at', '')])
    print(f'💾 Saved {p1} (team averages) and {p2} ({len(every)} ratings, with names: for participation).')
    print('   🔒 The ratings file holds names and comments: keep it off GitHub.')
    return p1, p2


# ============================================================================ Canvas: the composite rating as a group grade
def canvas_reviews(section, points=10, assignment='Group Project Peer Rating', min_ratings=3, decimals=1,
                   no_team='', roster=None):
    """Instructor: write canvas_group_project_peer_rating_<section>.csv for Grades → Import in Canvas. Every roster
    student on a team gets the team's composite rating: the average of its five characteristic averages (0–10),
    scaled to `points`. Same matching to the roster as canvas_proposals (hub login, then name).

    points        the assignment's points possible (10 = the composite as is; 20 doubles it)
    min_ratings   a team with fewer ratings than this gets a blank (Canvas unchanged) and is flagged
    assignment    the Canvas column name; copy it exactly from a gradebook export to update an existing column,
                  e.g. 'Group Project Peer Rating (123456)'
    no_team       score for roster students on no team ('' = leave blank in Canvas; or 0)"""
    section = _norm_section(section)
    order = _order(section)
    if not order:
        print(f'Class {section} has no teams yet.')
        return
    team = {}
    for t, when, c in order:
        s = _summary(_ratings(section, t))
        score = ('' if s['overall'] is None or s['n'] < min_ratings
                 else round(s['overall'] / 10 * points, decimals))
        team[t] = {'when': when, 'color': c, 'n': s['n'], 'overall': s['overall'], 'score': score}
    r = gp._roster_match(section, roster)
    if r is None:
        return
    rows = [[st['full'], st['login'], st['sections'] or section, team.get(m['team'], {}).get('score', ''), m['team']]
            for st, m, how in r['on']]
    rows += [[st['full'], st['login'], st['sections'] or section, no_team, '(no team)'] for st in r['missing']]
    rows.sort(key=lambda x: (x[4] == '(no team)', x[4].lower(), x[0].lower()))
    path = f'canvas_group_project_peer_rating_{section}.csv'
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['Student', 'SIS Login ID', 'Section', assignment])
        w.writerows([row[:4] for row in rows])

    on_team = {}
    for st, m, _ in r['on']:
        on_team[m['team']] = on_team.get(m['team'], 0) + 1
    body = ''.join(
        f'<tr><td style="padding:5px 10px;color:{CHERRY};font-weight:700;white-space:nowrap">{html.escape(v["when"]) or "—"}</td>'
        f'<td style="padding:5px 10px;border-left:5px solid {v["color"]}"><b>{html.escape(t)}</b></td>'
        f'<td style="padding:5px 10px;text-align:center">{v["n"]}</td>'
        f'<td style="padding:5px 10px;text-align:center">{_fmt(v["overall"])}</td>'
        f'<td style="padding:5px 10px;text-align:center;font-size:16px"><b>{v["score"] if v["score"] != "" else "blank"}</b></td>'
        f'<td style="padding:5px 10px;text-align:center">{on_team.get(t, 0)}</td></tr>' for t, v in team.items())
    _show(f'<div style="font-family:system-ui,sans-serif;max-width:860px"><div style="font-size:15px;margin:4px 0 8px">'
          f'⭐ Peer-rating grades · class {section} · column <b>{html.escape(assignment)}</b><br>'
          f'<span style="color:#555;font-size:13px">Composite = average of the five characteristics (0–10) × {points}/10 · '
          f'blank if fewer than {min_ratings} ratings</span></div>'
          f'<table style="border-collapse:collapse;font-size:14px;width:100%"><tr style="background:#F2F0EC">'
          f'<th style="text-align:left;padding:5px 10px">Talk</th><th style="text-align:left;padding:5px 10px">Team</th>'
          f'<th>Ratings</th><th>Composite /10</th><th>Points /{points}</th><th>Students</th></tr>{body}</table></div>')
    thin = [t for t, v in team.items() if v['score'] == '']
    print(f'💾 Saved {path}: {len(r["on"])} students on teams'
          + (f', {len(r["missing"])} on no team ({"left blank" if no_team == "" else no_team})' if r['missing'] else '') + '.')
    if thin:
        print(f'   ⚠️ Left blank (fewer than {min_ratings} rating{"s" if min_ratings != 1 else ""}): {", ".join(thin)}.'
              + (' Wait for more ratings, or lower min_ratings.' if min_ratings > 1 else ''))
    if r['review']:
        print(f'   ⚠️ {len(r["review"])} team member(s) not matched to the roster: match them in roster_review({section!r}).')
    print('   In Canvas: Grades → Import → choose the file → check the preview → Upload Data. '
          '🔒 It holds names and logins: keep it off GitHub.')
    return path
