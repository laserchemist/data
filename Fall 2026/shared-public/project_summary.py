"""
project_summary.py: the Group Project, team by team, from start to finish.

Lives next to group_project.py, final_submission.py, peer_review.py and speaking_slots.py in 'Fall 2026/shared-public/'.
Nothing new is saved: every part is read from what the other notebooks already saved.

Each team's summary:
    the team         members and roles, data set, talk time
    🏅 accolades     Fix the Bug, P-value Poker and Survey Showdown results (with 🏆 for a class win), proposal and
                     final submission handed in, and peer-rating honors (class favorite, best in a characteristic)
    📝 proposal      its title and status
    🏁 final         title, key figure with caption, and the whole abstract
    ⭐ peer ratings  the class's averages on the five characteristics, the team's place in the class, and the comments

Students (GroupProject_Summary.ipynb):   team_summary()                 their own team, with its comments
Instructor (dashboard):                  team_summary(section='08', team='JAWN')    any team, as its students see it
                                         class_summary('08')            every team in speaking order (comments shown)
                                         summary_page('08')             group_project_summary_08.html: one page for
                                                                        the whole class (no comments unless comments=True)
"""
import os, html, datetime

import group_project as gp
from group_project import get_section, load_members, _norm_section, _show, _box, team_sheet
from class_games import WHEEL_COLORS, CHERRY, GOLD
import final_submission as fs
import peer_review as pr

__all__ = ['team_summary', 'class_summary', 'summary_page']

COURSE = 'SCTC 1013 · Elements of Data Science'


# ============================================================================ gathering
def _safe(fn, default):
    "Every part is optional: a missing module or an unplayed game never breaks a summary."
    try:
        return fn()
    except Exception:
        return default


def _games(section):
    "team -> [accolade text, ...] from the three team competitions."
    out = {}
    lines = _safe(lambda: gp._game_lines(section), {})                  # Fix the Bug, P-value Poker (team_challenges)
    for team, text in lines.items():
        out.setdefault(team, []).extend(x.strip() for x in str(text).split('·') if x.strip())
    try:
        import survey_showdown as ss
    except Exception:
        return out
    survey = _safe(lambda: ss.survey_scores(section), {})
    for team, text in survey.items():
        if not any('Survey' in x for x in out.get(team, [])):
            out.setdefault(team, []).append(text)
    concl = _safe(lambda: ss._conclusion_score(section), {})
    for team, (n, _, _) in concl.items():
        out.setdefault(team, []).append(f'📣 Survey conclusions {n}/{len(ss.TESTS)} right')
    return out


def _peer(section, order):
    "team -> summary of its peer ratings, with its place in the class and its honors."
    summ = {t: pr._summary(pr._ratings(section, t)) for t, _, _ in order}
    rated = sorted([t for t, s in summ.items() if s['overall'] is not None], key=lambda t: -summ[t]['overall'])
    out = {}
    for t, s in summ.items():
        honors = []
        if rated and s['overall'] is not None:
            place = 1 + sum(1 for u in rated if summ[u]['overall'] > s['overall'] + 1e-9)
            s = dict(s, place=place, of=len(rated))
            if place == 1:
                honors.append('🌟 Class favorite (highest peer rating)')
            for key, label in pr.CRITERIA:
                vals = [summ[u][key] for u in rated if summ[u][key] is not None]
                if vals and s[key] is not None and s[key] >= max(vals) - 1e-9 and len(rated) > 1:
                    honors.append(f'⭐ Best {label.lower()}')
        out[t] = (s, honors)
    return out


def _order(section):
    return pr._order(section)          # [(team, talk time, color)] in speaking order


# ============================================================================ one team's card
def _chip(text, strong=False):
    gold = strong or '1st' in text or '🏆' in text or 'favorite' in text
    return (f'<span style="display:inline-block;margin:3px 6px 3px 0;padding:5px 12px;border-radius:16px;font-size:13.5px;'
            f'background:{"#FFF4D6" if gold else "#F2F0EC"};border:1px solid {"#E8C547" if gold else "#E0DDD6"};'
            f'font-weight:{700 if gold else 500}">{"🏆 " if "1st" in text and "🏆" not in text else ""}{html.escape(text)}</span>')


def _section_title(icon, text):
    return (f'<div style="font-size:12px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:#888;'
            f'margin:16px 0 6px">{icon} {text}</div>')


def _card(section, team, when, color, games, peer, comments=True):
    sheet = _safe(lambda: team_sheet(section, team), {'members': [], 'project': None, 'proposal': None})
    final = fs.load_final(section, team) or {}
    fig, png = _safe(lambda: fs._figure(section, team), (None, None))
    prop = sheet.get('proposal') or {}
    s, honors = peer.get(team, ({'n': 0, 'overall': None}, []))

    members = ''.join(f'<span style="display:inline-block;background:#F7F5F0;border-radius:14px;padding:3px 11px;'
                      f'margin:3px 4px 0 0;font-size:14px">{html.escape(m["name"])}'
                      + (f' <span style="color:#888;font-size:12px">· {html.escape(m["role"])}</span>' if m.get('role') else '')
                      + '</span>' for m in sorted(sheet['members'], key=lambda m: m['name'].lower()))
    dataset = (sheet.get('project') or {}).get('dataset') or final.get('dataset', '')

    acc = list(games.get(team, []))
    if prop.get('status') == 'submitted':
        acc.append('📝 Proposal submitted')
    if final.get('status') == 'submitted':
        acc.append('🏁 Final submission handed in')
    acc += honors
    accolades = ''.join(_chip(a) for a in acc) or '<span style="color:#aaa;font-size:13px">None yet</span>'

    proposal = (f'<div style="font-size:15px"><b>{html.escape(prop.get("title") or "Untitled")}</b> '
                f'<span style="color:#888;font-size:13px">· {html.escape(str(prop.get("status", "")))}</span></div>'
                if prop else '<div style="color:#aaa;font-size:13px">No proposal saved.</div>')

    figure = (f'<div style="flex:1.2;min-width:300px">{fs._img_tag(png, style="border:1px solid #eee;border-radius:6px")}'
              f'<div style="font-size:13px;color:#555;margin-top:6px">{html.escape((fig or {}).get("caption", ""))}</div></div>'
              if png else '<div style="flex:1.2;min-width:300px;color:#aaa;padding:30px;text-align:center;'
                          'border:1px dashed #ddd;border-radius:6px">No key figure</div>')
    final_html = (f'<div style="font-size:20px;font-weight:800;color:#1A1226;margin-bottom:8px">'
                  f'{html.escape(final.get("title") or "No final title yet")}</div>'
                  f'<div style="display:flex;flex-wrap:wrap;gap:18px">{figure}'
                  f'<div style="flex:1;min-width:280px;font-size:14.5px;line-height:1.55;color:#222">'
                  f'{html.escape(final.get("abstract") or "No abstract yet.")}</div></div>')

    place = (f' · <b>#{s["place"]}</b> of {s["of"]} rated teams' if s.get('place') else '')
    ratings = (f'<div style="font-size:13px;color:#555;margin-bottom:4px">Rated by the class{place}</div>'
               + pr._results_html(section, team, color, comments=comments))

    return (f'<div style="font-family:system-ui,sans-serif;max-width:1000px;background:#fff;border:3px solid {color};'
            f'border-radius:12px;overflow:hidden;margin:10px 0 22px">'
            f'<div style="background:{color};color:#fff;padding:10px 16px;font-weight:900;font-size:21px">{html.escape(team)}'
            f'<span style="float:right;font-size:14px;font-weight:600;margin-top:4px">section {section}'
            f'{" · 🎤 " + html.escape(when) if when else ""}</span></div><div style="padding:6px 18px 18px">'
            f'{_section_title("👥", "The team")}{members or "<i style=color:#aaa>no members</i>"}'
            + (f'<div style="font-size:14px;margin-top:6px">📂 {html.escape(dataset)}</div>' if dataset else '')
            + f'{_section_title("🏅", "Accolades")}{accolades}'
            + f'{_section_title("📝", "Proposal")}{proposal}'
            + f'{_section_title("🏁", "Final submission")}{final_html}'
            + f'{_section_title("⭐", "Peer ratings")}{ratings}</div></div>')


def _header(section, sub):
    return (f'<div style="font-family:system-ui,sans-serif;background:linear-gradient(135deg,#1A1226,#2D1B3D);'
            f'border-left:6px solid {CHERRY};border-radius:10px;padding:16px 22px;max-width:1000px">'
            f'<div style="color:{GOLD};font-size:24px;font-weight:800">🏅 Group Project summary · class {section}</div>'
            f'<div style="color:#D9D2E0;font-size:14px;margin-top:4px">{sub}</div></div>')


# ============================================================================ students and instructor
def team_summary(section=None, team=None):
    """Student: your team's whole project in one place: members, accolades from the competitions, proposal, final
    title / figure / abstract, and how the class rated your presentation (with the comments, which only your team sees).
    Instructor: team_summary(section='08', team='JAWN') shows any team as its students see it."""
    if section is None:
        rec = gp._need_team()
        if not rec:
            return
        section, team = rec['section'], rec['team']
    else:
        section = _norm_section(section)
    order = _order(section)
    names = [t for t, _, _ in order]
    if team is None:
        team = names[0] if names else None
    if team not in names:
        print(f'No team {team!r} with members in class {section}: {", ".join(names)}')
        return
    when, color = next((w, c) for t, w, c in order if t == team)
    _show(_header(section, f'{html.escape(team)} · {fs._semester()} · everything your team did, in one place'))
    _show(_card(section, team, when, color, _games(section), _peer(section, order), comments=True))


def class_summary(section, comments=True):
    """Instructor: every team's summary in speaking order (accolades, proposal, final, peer ratings and comments).
    comments=False to project it in class."""
    section = _norm_section(section)
    order = _order(section)
    if not order:
        print(f'Class {section} has no teams with members yet.')
        return
    games, peer = _games(section), _peer(section, order)
    _show(_header(section, f'{len(order)} teams in speaking order · {fs._semester()}'
                  + (' · comments shown (instructor view)' if comments else '')))
    for t, w, c in order:
        _show(_card(section, t, w, c, games, peer, comments=comments))


def summary_page(section, comments=False):
    """Instructor: group_project_summary_<section>.html: every team's summary on one page, to keep, print or share
    with the class. Comments are left out unless comments=True. 🔒 It holds students' names: keep it off GitHub."""
    section = _norm_section(section)
    order = _order(section)
    if not order:
        print(f'Class {section} has no teams with members yet.')
        return
    games, peer = _games(section), _peer(section, order)
    cards = ''.join(_card(section, t, w, c, games, peer, comments=comments) for t, w, c in order)
    doc = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
           f'initial-scale=1"><title>Group Project summary · Section {section} · {fs._semester()}</title></head>'
           f'<body style="margin:0;padding:24px;background:#F5F2EC">'
           f'{_header(section, f"{COURSE} · {fs._semester()} · {len(order)} teams in speaking order")}{cards}'
           f'<p style="font-family:sans-serif;color:#999;font-size:12px;text-align:center">Made {datetime.date.today():%B %d, %Y}</p>'
           f'</body></html>')
    path = f'group_project_summary_{section}.html'
    with open(path, 'w', encoding='utf-8') as f:
        f.write(doc)
    print(f'💾 Saved {path}: {len(order)} teams' + (' (with comments)' if comments else ' (no comments)') + '.')
    print('   Right-click it → Open in New Browser Tab. 🔒 It holds students\' names: keep it off GitHub.')
    return path
