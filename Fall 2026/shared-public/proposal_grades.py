"""
proposal_grades.py — Canvas grades for the Group Project research proposal.

Lives next to proposals.py and group_project.py in 'Fall 2026/shared-public/'. One score per TEAM, given to every
roster student on that team:

    submitted (every part there)          FULL points            (default 6)
    draft or unfinished proposal          3–5 points, by how many of the 8 parts are done (PARTIAL_TIERS)
    nothing saved                         NOT_STARTED            (default 0; '' leaves Canvas unchanged)

The 8 parts are the ones Submit checks: title, research question, literature, research plan, data sources,
data wrangling, planned tests, toolbox. Literature with 1–2 complete citations (of the 3 needed) counts as half a part.

Students are matched to teams exactly as roster_check() / canvas_groups() do (hub login, then name), using
master_roster.csv (or class_<section>.csv) in the notebook's folder.

Instructor:  canvas_proposals('08')
             canvas_proposals('08', full=10, tiers=[(6, 8), (4, 6), (0.5, 4)])     other point values
             canvas_proposals('08', not_started='')                               leave no-proposal teams blank
             canvas_proposals('08', assignment='Project Proposal (123456)')       update an existing Canvas column
"""
import csv, html, re

import group_project as gp
from proposals import _rows, _missing, PARTS, MIN_CITES, MIN_SOURCES

__all__ = ['canvas_proposals', 'proposal_scores', 'FULL', 'PARTIAL_TIERS', 'NOT_STARTED']

FULL = 6
# (at least this many parts done, points) — checked top to bottom; anything above 0 parts gets at least the last tier
PARTIAL_TIERS = [(6, 5), (4, 4), (0.5, 3)]
NOT_STARTED = 0
N_PARTS = 8
COURSE = '1013'     # roster sections naming another course (e.g. SCTC-1913-001, Honors) are not this class


def _other_course(sections, course=COURSE):
    """True when every section listed for a roster student names a different course number,
    e.g. 'SCTC-1913-001' while grading SCTC 1013. A plain '001' has no course number and is kept."""
    if not course:
        return False
    parts = [x for x in re.split(r'[;,|/]\s*', str(sections or '')) if x.strip()]
    if not parts:
        return False
    nums = [re.findall(r'(?<!\d)(\d{4})(?!\d)', x) for x in parts]
    return all(n and str(course) not in n for n in nums)


def _parts(p):
    """(parts done out of 8, [(part, credit 0 / 0.5 / 1)]) for a saved proposal, using the same thresholds as Submit."""
    lit = sum(1 for c in p.get('literature', [])
              if len(c.get('citation', '').strip()) >= 20 and len(c.get('why', '').strip()) >= 10)
    got = [('title', 1.0 if p.get('title', '').strip() else 0.0)]
    got += [(head.split(' ', 1)[1].lower(), 1.0 if len(p.get(key, '').strip()) >= 15 else 0.0) for key, head, _, _ in PARTS]
    got.append(('data sources', 1.0 if sum(1 for s in p.get('sources', []) if s.get('name', '').strip()) >= MIN_SOURCES else 0.0))
    got.append((f'literature ({lit}/{MIN_CITES})', 1.0 if lit >= MIN_CITES else 0.5 if lit else 0.0))
    got.append(('toolbox', 1.0 if p.get('toolbox') else 0.0))
    return sum(c for _, c in got), got


def _score(p, full, tiers, not_started, complete_drafts):
    "(points, status label, parts done, what is missing) for one team's proposal (or None)."
    if not p:
        return not_started, 'not started', 0.0, 'everything'
    done, got = _parts(p)
    missing = ', '.join(name for name, c in got if c < 1) or ''
    if p.get('status') == 'submitted' and not _missing(p):
        return full, 'submitted', done, ''
    if complete_drafts and not _missing(p):
        return full, 'complete draft', done, ''
    status = 'complete, not submitted' if not _missing(p) else 'draft'
    if done <= 0:
        return not_started, 'empty draft', 0.0, missing or 'everything'
    for at_least, points in tiers:
        if done >= at_least:
            return points, status, done, missing
    return tiers[-1][1], status, done, missing


def proposal_scores(section, full=FULL, tiers=PARTIAL_TIERS, not_started=NOT_STARTED, complete_drafts=False):
    "[{team, status, parts, missing, points, members}] for one class, in team order (no roster needed)."
    out = []
    for team, _, p, members in _rows(section):
        pts, status, done, missing = _score(p, full, tiers, not_started, complete_drafts)
        out.append({'team': team, 'status': status, 'parts': done, 'missing': missing, 'points': pts,
                    'members': [m['name'] for m in members], 'title': (p or {}).get('title', '')})
    return out


def canvas_proposals(section, full=FULL, tiers=PARTIAL_TIERS, not_started=NOT_STARTED, complete_drafts=False,
                     assignment='Group Project Proposal', no_team='', roster=None, course=COURSE):
    """Instructor: write canvas_group_project_proposal_<section>.csv for Grades → Import in Canvas.
    Every roster student on a team gets their team's proposal score (see the top of this file).

    full / tiers / not_started   the points (tiers: [(at least N of 8 parts done, points), ...], highest first)
    complete_drafts=True         give full points to a draft that has every part but was never submitted
    no_team                      score for roster students on no team ('' = leave unchanged in Canvas; or 0)
    assignment                   the Canvas column name; copy it exactly from a gradebook export to update an
                                 existing assignment, e.g. 'Project Proposal (123456)'
    roster                       a roster file other than master_roster.csv / class_<section>.csv
    course                       roster students whose section names a different course (SCTC-1913-001 when
                                 grading 1013) are left out unless they joined a team here; course=None keeps everyone
    Also writes group_project_proposal_scores_<section>.csv: one row per team, with what each is missing."""
    section = gp._norm_section(section)
    teams = {t['team']: t for t in proposal_scores(section, full, tiers, not_started, complete_drafts)}
    if not teams:
        print(f'Class {section} has no teams yet.')
        return
    r = gp._roster_match(section, roster)
    if r is None:
        return

    # A section like SCTC-1913-001 (Honors) also reduces to class '01': leave those students out unless they joined a team here.
    other_course = [st for st in r['missing'] if _other_course(st.get('sections'), course)]
    missing = [st for st in r['missing'] if not _other_course(st.get('sections'), course)]
    joined_other = [st for st, _, _ in r['on'] if _other_course(st.get('sections'), course)]

    rows = []
    for st, m, how in r['on']:
        t = teams.get(m['team'])
        rows.append([st['full'], st['login'], st['sections'] or section, t['points'] if t else not_started,
                     m['team'], how])
    for st in missing:
        rows.append([st['full'], st['login'], st['sections'] or section, no_team, '(no team)', ''])
    rows.sort(key=lambda x: (x[4] == '(no team)', x[4].lower(), x[0].lower()))

    path = f'canvas_group_project_proposal_{section}.csv'
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['Student', 'SIS Login ID', 'Section', assignment])
        w.writerows([row[:4] for row in rows])
    tpath = f'group_project_proposal_scores_{section}.csv'
    with open(tpath, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['team', 'points', 'status', 'parts done (of 8)', 'missing', 'title', 'members'])
        for t in teams.values():
            w.writerow([t['team'], t['points'], t['status'], t['parts'], t['missing'], t['title'], '; '.join(t['members'])])

    # ── the check-before-import report ──
    colors = {'submitted': '#2E7D50', 'complete draft': '#2E7D50', 'complete, not submitted': '#B26A00',
              'draft': '#B26A00', 'empty draft': '#999999', 'not started': '#999999'}
    on_team = {}
    for st, m, how in r['on']:
        on_team[m['team']] = on_team.get(m['team'], 0) + 1
    body = ''.join(
        f'<tr><td style="padding:5px 10px"><b>{html.escape(t["team"])}</b></td>'
        f'<td style="padding:5px 10px;text-align:center;font-size:16px"><b>{t["points"] if t["points"] != "" else "—"}</b></td>'
        f'<td style="padding:5px 10px;color:{colors.get(t["status"], "#333")};font-weight:bold">{t["status"]}</td>'
        f'<td style="padding:5px 10px;text-align:center">{t["parts"]:g} / {N_PARTS}</td>'
        f'<td style="padding:5px 10px;text-align:center">{on_team.get(t["team"], 0)}</td>'
        f'<td style="padding:5px 10px;color:#666;font-size:13px">{html.escape(t["missing"])}</td></tr>'
        for t in teams.values())
    rule = (f'Full: <b>{full}</b> (submitted) · partial: '
            + ', '.join(f'<b>{p}</b> for ≥{n:g} parts' for n, p in tiers)
            + f' · nothing saved: <b>{not_started if not_started != "" else "blank"}</b>')
    gp._show(f'<div style="font-family:sans-serif;max-width:900px"><div style="font-size:15px;margin:4px 0 8px">'
             f'📝 Proposal grades · class {section} · column <b>{html.escape(assignment)}</b><br>'
             f'<span style="color:#555;font-size:13px">{rule}</span></div>'
             f'<table style="border-collapse:collapse;font-size:14px;width:100%">'
             f'<tr style="background:#F2F0EC"><th style="padding:5px 10px;text-align:left">Team</th><th>Points</th>'
             f'<th style="text-align:left;padding:5px 10px">Status</th><th>Parts</th><th>Students</th>'
             f'<th style="text-align:left;padding:5px 10px">Missing</th></tr>{body}</table></div>')

    n_scored = sum(1 for row in rows if row[3] != '')
    print(f'💾 Saved {path}: {len(rows)} students · {len(r["on"])} on teams'
          + (f', {len(missing)} on no team ({"left blank" if no_team == "" else no_team})' if missing else '')
          + f' · {n_scored} scores.')
    if other_course:
        secs = ', '.join(sorted({str(st.get('sections')) for st in other_course}))
        print(f'   Left out {len(other_course)} roster student(s) from another course ({secs}).')
    if joined_other:
        print(f'   ⚠️ {len(joined_other)} student(s) listed under another course joined a team here and are included: '
              + ', '.join(sorted(st['full'] for st in joined_other)))
    print(f'   Team summary for your records: {tpath}')
    by_name = sum(1 for _, _, how in r['on'] if how == 'name')
    if by_name:
        print(f'   {by_name} student(s) were matched to a team by name only: check them in roster_review({section!r}).')
    if r['review']:
        names = ', '.join(sorted(m.get('name', '?') for m, _ in r['review']))
        print(f'   ⚠️ Not in the file: {len(r["review"])} team member(s) not matched to the roster ({names}). '
              f'Match them in roster_review({section!r}), then run this again.')
    if r['other']:
        print(f'   ⚠️ {len(r["other"])} roster student(s) spun in another class and are not in this file: '
              + ', '.join(sorted(st['full'] for st, _ in r['other'])))
    print('   In Canvas: Grades → Import → choose the file → check the preview → Upload Data. '
          '🔒 It holds names and logins: keep it off GitHub.')
    return path
