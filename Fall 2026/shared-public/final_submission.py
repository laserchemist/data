"""
final_submission.py — the Group Project final submission: final title, abstract (250 words or less) and the team's
key data figure, written by each team in GroupProject_Final. Instructor pages: a gallery web page and a slide show.

Lives next to group_project.py and proposals.py in 'Fall 2026/shared-public/'. The title (from the proposal), members
and roles, and the claimed data set are pre-filled; the team can edit all of them. One set of files per team:

    /home/jovyan/shared-public/group_project/<TERM>/finals/<section>/<team>.json          title, members, dataset, abstract
    /home/jovyan/shared-public/group_project/<TERM>/finals/<section>/<team>__figure.png   the key figure
    /home/jovyan/shared-public/group_project/<TERM>/finals/<section>/<team>__figure.json  its caption, checks, who saved it
    .../finals/<section>/_history/                                                       every earlier version

The key figure must be made by the team's own code from their data: final_figure() saves the matplotlib figure from
the same cell AND the code of that cell, and checks that the code plots (scatter, plot, hist, bar, ...), does not
load a picture file, and that the figure shows data with labeled axes. So a photo or a topic picture can't be
submitted, and the code that made the figure travels with it (shown on the board, the web page and in the CSV).

Students:   final_figure("caption")   team_final()
Instructor: finals_board('08')   finals_page('08')   finals_slideshow('08')   save_finals('08')
            close_finals('08')   open_finals('08')   team_final(section='08', team='JAWN')
            final_figure("caption", section='08', team='JAWN')   (save a figure for a team, from your own notebook)
"""
import os, re, csv, html, base64, random, datetime

import group_project as gp
from group_project import _dir, _read, _write, _now, _box, _show, _my_record, _team_card, _team_claim, _flag, get_section, load_members
from class_games import _slug, _live, _norm_section, WHEEL_COLORS, CHERRY, GOLD

__all__ = ['final_figure', 'team_final', 'finals_board', 'finals_page', 'finals_slideshow', 'save_finals',
           'close_finals', 'open_finals', 'load_final', 'MAX_WORDS']

MAX_WORDS, MIN_WORDS = 250, 50       # abstract length
CAPTION_WORDS = 60                   # figure caption length
COURSE = 'SCTC 1013 · Elements of Data Science'


# ============================================================================ storage
def _folder(section, *more):
    return _dir('finals', _norm_section(section), *more)


def _paths(section, team):
    base = os.path.join(gp.ROOT, gp.TERM, 'finals', _norm_section(section), _slug(team))
    return base + '.json', base + '__figure.png', base + '__figure.json'


def load_final(section, team):
    "A team's saved final submission (None if nothing is saved yet)."
    return _read(_paths(section, team)[0])


def _figure(section, team):
    "(figure record, PNG bytes) — (None, None) if the team has no figure yet."
    _, png, meta = _paths(section, team)
    rec = _read(meta)
    if not rec or not os.path.exists(png):
        return None, None
    with open(png, 'rb') as f:
        return rec, f.read()


def _semester():
    "'Fall2026' -> 'Fall 2026'."
    return re.sub(r'([A-Za-z])(\d)', r'\1 \2', gp.TERM)


def _words(text):
    return len(re.findall(r"\S+", text or ''))


def _members_text(section, team):
    return '\n'.join(m.get('name', '') + (f' — {m["role"]}' if m.get('role') else '')
                     for m in sorted(load_members(section), key=lambda m: m.get('name', '').lower()) if m['team'] == team)


def _prefill(section, team):
    "What a new final submission starts with: the proposal's title, the team's members and roles, the claimed data set."
    title = ''
    try:
        import proposals
        title = (proposals.load_proposal(section, team) or {}).get('title', '')
    except Exception:
        pass
    claim = _team_claim(section, team)
    return {'title': title, 'members': _members_text(section, team), 'dataset': claim['dataset'] if claim else '',
            'abstract': '', 'version': 0}


def _missing(rec, fig):
    "What a final submission still needs before it can be submitted."
    out = []
    if len((rec.get('title') or '').strip()) < 5:
        out.append('a final title')
    if not (rec.get('members') or '').strip():
        out.append('the group members')
    if not (rec.get('dataset') or '').strip():
        out.append('the data set')
    n = _words(rec.get('abstract'))
    if n < MIN_WORDS:
        out.append(f'an abstract of at least {MIN_WORDS} words (you have {n})')
    elif n > MAX_WORDS:
        out.append(f'a shorter abstract: {MAX_WORDS} words or less (you have {n})')
    if not fig:
        out.append('your key figure (run final_figure("caption") in the cell that draws it)')
    elif len((fig.get('caption') or '').strip()) < 10:
        out.append('a caption for your figure')
    return out


def _save(section, team, fields, status, by, loaded_version):
    """Save a team's final submission. Returns (True, record) or (False, the newer record a teammate saved)."""
    section = _norm_section(section)
    path = _paths(section, team)[0]
    old = _read(path)
    if old and old.get('version', 0) != loaded_version:
        return False, old
    _folder(section)
    rec = dict(fields, section=section, team=team, status=status, version=(old or {}).get('version', 0) + 1,
               saved_by=by, saved_at=_now())
    rec['submitted_at'] = rec['saved_at'] if status == 'submitted' else ''
    if old:
        _write(os.path.join(_folder(section, '_history'), f'{_slug(team)}__v{old.get("version", 0)}.json'), old)
    _write(path, rec)
    return True, rec


# ============================================================================ the key figure
_PLOT_CALL = re.compile(r'\.(scatter|plot|hist|histogram|bar|barh|boxplot|errorbar|fill_between|step|pie|hexbin|'
                        r'violinplot|stem|stackplot|imshow|pcolormesh|contourf?)\s*\(')
_PICTURE = re.compile(r'(imread|Image\.open|IPython\.display\.Image|display\.Image|\bImage\s*\(|urlopen|requests\.get)')


def _cell_code():
    "The source of the cell that is running now ('' outside a notebook)."
    try:
        from IPython import get_ipython
        cells = get_ipython().user_ns.get('In') or []
        return cells[-1] if cells else ''
    except Exception:
        return ''


def _check_code(code):
    "Problems with the code of the cell that drew the figure."
    if not code.strip():
        return []                                           # not in a notebook (e.g. the instructor's tests)
    body = '\n'.join(l for l in code.splitlines() if not l.strip().startswith('#') and 'final_figure' not in l)
    out = []
    if _PICTURE.search(body):
        out.append('this cell loads a picture or a file from the web. Your key figure must be DRAWN by your code from '
                   'your data, not an image.')
    if not _PLOT_CALL.search(body):
        out.append('this cell has no plotting code (scatter, plot, hist, bar, ...). Put final_figure(...) at the end of '
                   'the SAME cell that draws your figure from your data.')
    return out


def _check_figure(fig, allow_image=False):
    "(problems, notes) for a matplotlib figure: it must plot data and label its axes."
    problems, notes = [], []
    plot_axes, image_only = [], []
    for ax in fig.axes:
        if not ax.get_visible() or getattr(ax, '_colorbar', None) is not None or ax.get_label() == '<colorbar>':
            continue
        data = len(ax.lines) + len(ax.collections) + len(ax.patches) + len(getattr(ax, 'containers', []))
        if data:
            plot_axes.append(ax)
        elif ax.images:
            image_only.append(ax)
    if not plot_axes and not (allow_image and image_only):
        if image_only:
            problems.append('this looks like a picture (an image), not a plot of your data. Your key figure must show '
                            'your data: a scatter plot, line, bar chart or histogram made by your code. (A heatmap of '
                            'your own data? Ask your instructor.)')
        else:
            problems.append('the figure has no plotted data. Put final_figure(...) at the END of the cell that draws '
                            'your figure, in the same cell (after the plot, before plt.show()).')
        return problems, notes
    for i, ax in enumerate(plot_axes or image_only, 1):
        which = f'panel {i}: ' if len(plot_axes or image_only) > 1 else ''
        if not ax.get_xlabel().strip():
            problems.append(f'{which}an x-axis label (what is on the x-axis, with units)')
        if not ax.get_ylabel().strip():
            problems.append(f'{which}a y-axis label (what is on the y-axis, with units)')
    if not any(ax.get_title().strip() for ax in plot_axes) and not (fig._suptitle and fig._suptitle.get_text().strip()):
        notes.append('no title: a short title helps on the slide')
    for ax in plot_axes:
        series = len(ax.lines) + len(ax.collections)
        if series > 1 and ax.get_legend() is None:
            notes.append('several groups on one plot but no legend: add plt.legend() so viewers can tell them apart')
            break
    return problems, notes


def final_figure(caption='', fig=None, section=None, team=None, allow_image=False):
    """Student: save your team's KEY DATA FIGURE for the final submission. Put it at the end of the cell that draws
    the figure, e.g.

        tbl.scatter('Rainfall (mm)', 'Discharge (cfs)')
        plt.title('Discharge rises with rainfall')
        final_figure('Daily stream discharge vs. rainfall at Pennypack Creek, 2015–2024. Each point is one day.')

    It checks the figure plots your data with labeled axes, then saves it for your whole team (the newest one
    replaces the old). Instructor: final_figure('caption', section='08', team='JAWN') saves a figure for a team."""
    import matplotlib.pyplot as plt
    from IPython.display import display, HTML
    if section and team:
        section, me = _norm_section(section), 'instructor'
    else:
        rec = _my_record()
        if not rec or not rec.get('team'):
            _show(_box('🎡 You are not on a team yet.', 'Open GroupProject_Teams, sign in and spin first.', CHERRY))
            return
        section, team, me = rec['section'], rec['team'], rec.get('name', '')
    if not (get_section(section) or {}).get('finals_open', True) and me != 'instructor':
        _show(_box('🔒 Final submissions are closed.', 'Ask your instructor if you need to make a change.', CHERRY))
        return
    fig = fig or plt.gcf()
    code = _cell_code()
    problems = [] if allow_image else _check_code(code)
    more, notes = _check_figure(fig, allow_image)
    problems += more
    caption = ' '.join(str(caption or '').split())
    if _words(caption) > CAPTION_WORDS:
        problems.append(f'a shorter caption: {CAPTION_WORDS} words or less (yours has {_words(caption)})')
    if problems:
        _show(_box('⚠️ Figure not saved yet. Still needed:', '<br>'.join('• ' + html.escape(p) for p in problems), CHERRY))
        return
    _folder(section)
    _, png, meta = _paths(section, team)
    old, _ = _figure(section, team)
    if old:
        stamp = old.get('saved_at', '').replace(':', '').replace('-', '')
        hist = _folder(section, '_history')
        try:
            with open(png, 'rb') as src, open(os.path.join(hist, f'{_slug(team)}__figure_{stamp}.png'), 'wb') as dst:
                dst.write(src.read())
        except OSError:
            pass
    tmp = f'{png}.{os.getpid()}.tmp.png'
    fig.savefig(tmp, dpi=150, bbox_inches='tight', facecolor='white')
    os.replace(tmp, png)
    try:
        os.chmod(png, 0o666)
    except PermissionError:
        pass
    _write(meta, {'caption': caption, 'saved_by': me, 'saved_at': _now(), 'notes': notes,
                  'panels': len([a for a in fig.axes if a.get_visible()]), 'code': code[:20000]})
    tip = ('<br>💡 ' + '<br>💡 '.join(html.escape(n) for n in notes)) if notes else ''
    need_cap = '' if len(caption) >= 10 else '<br>✏️ Add a caption: final_figure("One or two sentences on what the figure shows.")'
    _show(_box(f'📊 Key figure saved for {html.escape(team)}.',
               'Every teammate sees it, with the code of this cell, in the final submission form below. '
               'Running this again replaces it.' + need_cap + tip,
               '#2E7D50'))


# ============================================================================ student form
_F = {}


def _code_html(fig, open_=False):
    code = (fig or {}).get('code', '').strip()
    if not code:
        return ''
    return (f'<details{" open" if open_ else ""} style="margin-top:6px"><summary style="cursor:pointer;font-size:12px;color:#555">'
            f'🐍 Code that made the figure</summary><pre style="background:#F7F5F0;border:1px solid #E0DDD6;border-radius:6px;'
            f'padding:8px 10px;font-size:11.5px;line-height:1.45;overflow-x:auto;white-space:pre;margin:4px 0 0">'
            f'{html.escape(code)}</pre></details>')


def _img_tag(png, width='100%', style=''):
    return (f'<img src="data:image/png;base64,{base64.b64encode(png).decode()}" '
            f'style="max-width:{width};height:auto;{style}" alt="key figure">')


def team_final(section=None, team=None):
    """Student: your team's final submission: final title, group members, data set, abstract (≤ 250 words) and the
    key figure saved with final_figure(). Everything is pre-filled from your team and proposal, and editable.
    Instructor: team_final(section='08', team='JAWN') opens a team's form, to enter or fix it for them."""
    import ipywidgets as widgets
    from IPython.display import display, HTML, clear_output
    if section and team:
        section, me = _norm_section(section), 'instructor'
        if team not in (get_section(section) or {}).get('teams', []):
            print(f'Class {section} teams are:', ', '.join((get_section(section) or {}).get('teams', [])) or '(none)')
            return
    else:
        rec = _my_record()
        if not rec or not rec.get('team'):
            _show(_box('🎡 You are not on a team yet.', 'Open GroupProject_Teams, sign in and spin first; then run this cell again.', CHERRY))
            return
        section, team, me = rec['section'], rec['team'], rec.get('name', '')
    key = (section, team)
    if key not in _F:
        w = {'title': widgets.Text(layout=widgets.Layout(width='780px')),
             'members': widgets.Textarea(layout=widgets.Layout(width='780px', height='110px')),
             'dataset': widgets.Text(layout=widgets.Layout(width='780px')),
             'abstract': widgets.Textarea(layout=widgets.Layout(width='780px', height='230px'),
                                          placeholder='The question, the data, what you did (which tests or models), '
                                                      'what you found (with the key numbers), and what it means.'),
             'version': 0}
        _F[key] = w
        _fill(w, load_final(section, team) or _prefill(section, team))
    w = _F[key]
    head, count, figbox, status, out = (widgets.HTML() for _ in range(5))
    out = widgets.Output()
    save = widgets.Button(description='💾 Save draft', layout=widgets.Layout(width='150px', height='38px'))
    submit = widgets.Button(description='🚀 Submit final', layout=widgets.Layout(width='170px', height='38px'),
                            style={'button_color': CHERRY, 'text_color': 'white', 'font_weight': 'bold'})
    latest = widgets.Button(description='⬇️ Load the latest saved version', layout=widgets.Layout(width='260px', height='38px'))
    refill = widgets.Button(description='↺ Refill members & data set', layout=widgets.Layout(width='230px', height='30px'),
                            tooltip='Replace the members and data set boxes with what your team saved in GroupProject_Teams')

    def show_count(_=None):
        n = _words(w['abstract'].value)
        color = CHERRY if n > MAX_WORDS else '#2E7D50' if n >= MIN_WORDS else '#888888'
        count.value = (f'<div style="font-family:sans-serif;font-size:13px;color:{color};max-width:780px;text-align:right">'
                       f'{n} / {MAX_WORDS} words{"  · too long" if n > MAX_WORDS else ""}</div>')
    w['abstract'].observe(show_count, names='value')

    def show_figure():
        fig, png = _figure(section, team)
        if not fig:
            figbox.value = ('<div style="font-family:sans-serif;max-width:780px;border:2px dashed #ccc;border-radius:8px;'
                            'padding:14px;color:#777">No key figure yet. In the cell that draws your figure, add '
                            '<code>final_figure("your caption")</code> at the end, run it, then click '
                            '<b>⬇️ Load the latest saved version</b> here.</div>')
        else:
            figbox.value = (f'<div style="font-family:sans-serif;max-width:780px;border:1px solid #ddd;border-radius:8px;padding:10px">'
                            f'{_img_tag(png)}<div style="font-size:13px;color:#444;margin-top:6px"><b>Caption:</b> '
                            f'{html.escape(fig.get("caption") or "(none yet)")}</div><div style="font-size:11px;color:#999">'
                            f'saved by {html.escape(fig.get("saved_by", ""))} · {fig.get("saved_at", "")[5:16].replace("T", " ")}'
                            f' · to change it, rerun final_figure(...)</div>{_code_html(fig)}</div>')

    def show_status():
        p = load_final(section, team)
        head.value = _team_card(section, team, me)
        if not p:
            text = '📝 Nothing saved yet. Edit together, and save a draft as you go.'
        elif p['status'] == 'submitted':
            text = (f'✅ <b>Submitted</b> by {html.escape(p.get("saved_by", ""))} on {p.get("submitted_at", "")[5:16].replace("T", " ")} '
                    f'(version {p.get("version")}). You can still improve it and submit again.')
        else:
            text = (f'📝 <b>Draft</b> saved by {html.escape(p.get("saved_by", ""))} on {p.get("saved_at", "")[5:16].replace("T", " ")} '
                    f'(version {p.get("version")}). Not submitted yet.')
        if p and p.get('version', 0) != w['version']:
            text += (f'<br><b style="color:{CHERRY}">⚠️ A teammate saved a newer version. Click "Load the latest saved version" '
                     'to see it (copy anything you typed that you want to keep first).</b>')
        is_open = (get_section(section) or {}).get('finals_open', True)
        if not is_open:
            text += f'<br><b style="color:{CHERRY}">🔒 Final submissions are closed. Ask your instructor if you need a change.</b>'
        save.disabled = submit.disabled = not is_open and me != 'instructor'
        status.value = f'<div style="font-family:sans-serif;font-size:14px;margin:8px 0;max-width:780px">{text}</div>'
        show_figure()
        show_count()

    def say(text, good):
        with out:
            clear_output(wait=True)
            display(HTML(f'<div style="font-family:sans-serif;font-weight:bold;max-width:780px;color:{"#2E7D50" if good else CHERRY}">{text}</div>'))

    def store(state):
        if not (get_section(section) or {}).get('finals_open', True) and me != 'instructor':
            say('🔒 Final submissions are closed.', False)
            return show_status()
        f = {'title': ' '.join(w['title'].value.split())[:200],
             'members': '\n'.join(' '.join(x.split()) for x in w['members'].value.splitlines() if x.strip())[:1500],
             'dataset': ' '.join(w['dataset'].value.split())[:300],
             'abstract': w['abstract'].value.strip()[:4000]}
        fig, _ = _figure(section, team)
        need = _missing(f, fig) if state == 'submitted' else []
        if need:
            state = 'draft'
        was = (load_final(section, team) or {}).get('status')
        ok, rec = _save(section, team, f, state, me, w['version'])
        if not ok:
            say(f'⚠️ Not saved: {html.escape(rec.get("saved_by", "a teammate"))} saved a newer version. Copy anything you '
                'typed that you want to keep, click "Load the latest saved version", then add it back.', False)
        else:
            w['version'] = rec['version']
            if need:
                say('⚠️ Not submitted yet. Still needed: ' + html.escape('; '.join(need))
                    + f'. Your work was saved as a draft (version {rec["version"]}).', False)
            elif state == 'submitted':
                say(f'🚀 Submitted! {html.escape(team)}\'s final title, abstract and figure are in (version {rec["version"]}).', True)
            elif was == 'submitted':
                say(f'💾 Saved as a draft (version {rec["version"]}). It is no longer marked as submitted: '
                    'click Submit final when your changes are done.', False)
            else:
                say(f'💾 Draft saved (version {rec["version"]}).', True)
        show_status()

    def on_latest(_):
        _fill(w, load_final(section, team) or _prefill(section, team))
        say('⬇️ Loaded the latest saved version and figure.', True)
        show_status()

    def on_refill(_):
        pre = _prefill(section, team)
        w['members'].value, w['dataset'].value = pre['members'], pre['dataset']
        say('↺ Members and data set refilled from your team. Save to keep them.', True)

    save.on_click(lambda _: store('draft'))
    submit.on_click(lambda _: store('submitted'))
    latest.on_click(on_latest)
    refill.on_click(on_refill)
    show_status()

    def label(title, hint):
        return widgets.HTML(f'<div style="font-family:sans-serif;max-width:780px;margin-top:12px"><div style="font-weight:800;'
                            f'color:{CHERRY};font-size:15px">{title}</div><div style="color:#666;font-size:13px">{hint}</div></div>')

    display(widgets.VBox([
        head,
        label('📌 Final title', 'Pre-filled from your proposal. Make it say what you found, if you can.'), w['title'],
        label('👥 Group members', 'One per line, as you want them shown: name — role. Pre-filled from your team.'), w['members'],
        refill,
        label('📂 Data set', 'Pre-filled with your project data set. Add any other data you used.'), w['dataset'],
        label(f'📝 Abstract ({MAX_WORDS} words or less)', 'One paragraph: your question, your data, what you did, what you '
              'found (with the key numbers: a p-value, a slope and its confidence interval, an accuracy), and what it means.'),
        w['abstract'], count,
        label('📊 Key figure', 'A figure from YOUR analysis that shows your main result: made by your code from your data '
              '(not a photo or a picture of the topic). Saved with final_figure(...); it shows here.'), figbox,
        status, widgets.HBox([save, submit, latest], layout=widgets.Layout(gap='10px')), out]))


def _fill(w, p):
    for k in ('title', 'members', 'dataset', 'abstract'):
        w[k].value = p.get(k, '') or ''
    w['version'] = p.get('version', 0)


# ============================================================================ instructor: open / close, board
def close_finals(section):
    "Instructor: stop teams from saving or submitting finals (the deadline). Their work stays saved."
    _flag(section, 'finals_open', False, 'final submissions are CLOSED. Teams can read theirs but not change it.')


def open_finals(section):
    "Instructor: let teams save and submit finals again (they are open unless you close them)."
    _flag(section, 'finals_open', True, 'final submissions are OPEN.')


def _rows(section):
    "[(team, color, final or None, figure record or None, png or None)] for one class, in team order."
    section = _norm_section(section)
    out = []
    for i, t in enumerate((get_section(section) or {'teams': []})['teams']):
        fig, png = _figure(section, t)
        out.append((t, WHEEL_COLORS[i % len(WHEEL_COLORS)], load_final(section, t), fig, png))
    return out


def _members_html(text):
    return ' · '.join(html.escape(x) for x in (text or '').splitlines() if x.strip()) or '<em>no members listed</em>'


def _board_html(section):
    section = _norm_section(section)
    rows = _rows(section)
    cfg = get_section(section) or {}
    n_sub = sum(1 for _, _, p, _, _ in rows if p and p['status'] == 'submitted')
    n_draft = sum(1 for _, _, p, _, _ in rows if p and p['status'] != 'submitted')
    chips = ''.join(f'<span style="display:inline-block;margin:4px 6px 0 0;padding:4px 11px;border-radius:14px;font-size:13px;'
                    f'background:{"#2E7D50" if p and p["status"] == "submitted" else "#F0C27A" if p or png else "#ECE8E1"};'
                    f'color:{"#fff" if p and p["status"] == "submitted" else "#222"}">{html.escape(t)}'
                    f'{" 📊" if png else ""}</span>' for t, _, p, _, png in rows)
    head = (f'<div style="background:linear-gradient(135deg,#1a1a2e 0%,#2d0a16 100%);padding:18px 24px;border-radius:12px;'
            f'margin-bottom:14px"><div style="color:{GOLD};font-size:2em;font-weight:900;letter-spacing:2px">🏁 FINAL SUBMISSIONS'
            f'<span style="float:right;color:#fff;font-size:.6em;margin-top:10px">{_semester()} · Class {section}</span></div>'
            f'<div style="color:#ddd">✅ {n_sub} submitted · 📝 {n_draft} drafts · ⬜ {len(rows) - n_sub - n_draft} not started · '
            f'{"🔓 open" if cfg.get("finals_open", True) else "🔒 closed"} · 📊 = figure saved</div>{chips}</div>')
    cards = []
    for t, color, p, fig, png in rows:
        p = p or {}
        state = ('✅ submitted' if p.get('status') == 'submitted' else '📝 draft' if p else '⬜ not started')
        need = _missing(p, fig) if p and p.get('status') != 'submitted' else []
        cards.append(
            f'<div style="border:2px solid {color};border-radius:10px;margin-bottom:14px;overflow:hidden;background:#fff">'
            f'<div style="background:{color};color:#fff;padding:8px 12px;font-weight:800">{html.escape(t)}'
            f'<span style="float:right;font-weight:400">{state} · {_words(p.get("abstract"))} words</span></div>'
            f'<div style="display:flex;gap:14px;padding:10px 12px;flex-wrap:wrap">'
            f'<div style="flex:1 1 300px;min-width:0"><div style="font-size:17px;font-weight:800">{html.escape(p.get("title") or "untitled")}</div>'
            f'<div style="font-size:12px;color:#666;margin:2px 0 6px">{_members_html(p.get("members"))}<br>📂 {html.escape(p.get("dataset", ""))}</div>'
            f'<div style="font-size:13px;color:#333">{html.escape(p.get("abstract", ""))}</div>'
            + (f'<div style="font-size:12px;color:{CHERRY};margin-top:6px">⚠️ Still needed: {html.escape("; ".join(need))}</div>' if need else '')
            + f'</div><div style="flex:0 1 340px;min-width:0">'
            + (_img_tag(png) + f'<div style="font-size:11px;color:#555">{html.escape(fig.get("caption", ""))}</div>' + _code_html(fig) if png
               else '<div style="color:#aaa;font-style:italic">no figure yet</div>')
            + '</div></div></div>')
    return f'<div style="font-family:system-ui,sans-serif">{head}{"".join(cards)}</div>'


def finals_board(section, interval=15):
    "Instructor: the live board of one class's final submissions: titles, abstracts, figures, drafts and submissions."
    section = _norm_section(section)
    _live(lambda: _board_html(section), interval, f'Final Submissions · class {section}', f'group_project_finals_{section}_live.html')


# ============================================================================ instructor: gallery page and slide show
def _collect(section, submitted_only):
    "[(section, team, color, final, figure, png)] for one class or 'all', keeping teams with something to show."
    secs = gp.SECTIONS if str(section).lower() == 'all' else [_norm_section(section)]
    out = []
    for s in secs:
        for t, color, p, fig, png in _rows(s):
            if p and (p.get('status') == 'submitted' or not submitted_only):
                out.append((s, t, color, p, fig, png))
    return out


def _label(section):
    return 'All sections' if str(section).lower() == 'all' else f'Section {_norm_section(section)}'


def finals_page(section, semester=None, submitted_only=True, title=None, show_code=True):
    """Instructor: one web page of a class's final projects: group_project_finals_<section>.html. A header with the course,
    semester and section, then each team: title, members, data set, key figure with caption, and abstract.
    section='all' puts every class on one page. submitted_only=False also includes drafts. The figures are inside the
    file, so it works offline, can be emailed, or opened from the file browser (right-click → Open in New Browser Tab).
    show_code=False leaves out the (collapsed) code under each figure."""
    items = _collect(section, submitted_only)
    if not items:
        print(f'No {"submitted " if submitted_only else ""}final projects for {_label(section).lower()} yet.'
              + (' Use submitted_only=False to include drafts.' if submitted_only else ''))
        return
    sem = semester or _semester()
    title = title or 'Final Projects'
    tag = 'all' if str(section).lower() == 'all' else _norm_section(section)
    cards = ''.join(
        f'<article style="background:#fff;border-radius:12px;box-shadow:0 2px 10px rgba(0,0,0,.07);margin:0 0 26px;overflow:hidden">'
        f'<div style="height:6px;background:{color}"></div><div style="padding:20px 24px">'
        f'<div style="font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:{color};font-weight:700">'
        f'{html.escape(t)}{" · section " + s if tag == "all" else ""}</div>'
        f'<h2 style="margin:6px 0 6px;font-size:24px;line-height:1.25;color:#1A1226">{html.escape(p.get("title") or "untitled")}</h2>'
        f'<div style="font-size:14px;color:#555">{_members_html(p.get("members"))}</div>'
        f'<div style="font-size:13px;color:#777;margin:4px 0 14px">📂 {html.escape(p.get("dataset", ""))}</div>'
        + (f'<figure style="margin:0 0 14px">{_img_tag(png, style="display:block;margin:0 auto;border:1px solid #eee")}'
           f'<figcaption style="font-size:13px;color:#555;margin-top:6px"><b>Figure.</b> {html.escape(fig.get("caption", ""))}</figcaption>'
           f'{_code_html(fig) if show_code else ""}</figure>'
           if png else '')
        + f'<h3 style="font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:#888;margin:0 0 4px">Abstract</h3>'
          f'<p style="font-size:15px;line-height:1.6;color:#222;margin:0">{html.escape(p.get("abstract", ""))}</p></div></article>'
        for s, t, color, p, fig, png in items)
    doc = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
           f'<title>{html.escape(title)} · {html.escape(sem)} · {_label(section)}</title></head>'
           f'<body style="margin:0;background:#F5F2EC;font-family:system-ui,-apple-system,Segoe UI,Arial,sans-serif">'
           f'<header style="background:linear-gradient(135deg,#1A1226,#2D1B3D);border-bottom:6px solid {CHERRY};padding:34px 24px">'
           f'<div style="max-width:900px;margin:0 auto"><div style="color:#B0A8B9;font-size:14px;letter-spacing:.08em;'
           f'text-transform:uppercase">{COURSE}</div><h1 style="color:{GOLD};font-size:38px;margin:8px 0 6px">{html.escape(title)}</h1>'
           f'<div style="color:#fff;font-size:20px">{html.escape(sem)} · {_label(section)}</div>'
           f'<div style="color:#B0A8B9;font-size:13px;margin-top:6px">{len(items)} team project{"s" if len(items) != 1 else ""}</div></div></header>'
           f'<main style="max-width:900px;margin:28px auto;padding:0 16px">{cards}</main>'
           f'<footer style="text-align:center;color:#999;font-size:12px;padding:0 0 30px">Temple University · {COURSE} · '
           f'{datetime.datetime.now():%B %d, %Y}</footer></body></html>')
    path = f'group_project_finals_{tag}.html'
    with open(path, 'w', encoding='utf-8') as f:
        f.write(doc)
    print(f'💾 Saved {path}: {len(items)} team(s). Right-click it → Open in New Browser Tab, or download it.')
    print('   🔒 It holds students\' names: fine for your class and Canvas, but keep it off GitHub.')
    return path


_SLIDES_JS = r"""
<script>
(function(){
  var s=[].slice.call(document.querySelectorAll('.slide')), i=0, n=document.getElementById('n');
  function fit(el){ var b=el.querySelector('.abs'); if(!b) return; var f=17; b.style.fontSize=f+'px';
    while(b.scrollHeight>b.clientHeight && f>9){ f-=0.5; b.style.fontSize=f+'px'; } }
  function show(k){ i=Math.max(0,Math.min(s.length-1,k)); s.forEach(function(e,j){ e.hidden=(j!==i); });
    fit(s[i]); n.textContent=(i+1)+' / '+s.length; location.hash='s'+(i+1); }
  document.addEventListener('keydown',function(e){
    if(['ArrowRight','PageDown',' '].indexOf(e.key)>=0){ show(i+1); e.preventDefault(); }
    else if(['ArrowLeft','PageUp'].indexOf(e.key)>=0){ show(i-1); e.preventDefault(); }
    else if(e.key==='Home') show(0); else if(e.key==='End') show(s.length-1);
    else if(e.key==='f'||e.key==='F'){ if(!document.fullscreenElement) document.documentElement.requestFullscreen().catch(function(){});
                                       else document.exitFullscreen(); } });
  document.getElementById('deck').addEventListener('click',function(e){ show(e.clientX>innerWidth/2? i+1 : i-1); });
  var h=parseInt((location.hash||'').replace('#s',''),10); show(isNaN(h)?0:h-1);
  window.addEventListener('load',function(){ fit(s[i]); }); window.addEventListener('resize',function(){ fit(s[i]); });
})();
</script>"""


def finals_slideshow(section, semester=None, submitted_only=True, shuffle=False, title=None):
    """Instructor: a slide show of a class's final projects: group_project_finals_<section>_slides.html.
    A title slide with the course, semester and section, then one slide per team: title, members, data set,
    the key figure with its caption, and the abstract. section='all' for every class; shuffle=True for random order.
    Teams come in speaking order (with their time) when the class has drawn slots with speaking_wheel.
    To present: right-click the file → Open in New Browser Tab. ← → (or click) to move, F for full screen."""
    items = _collect(section, submitted_only)
    if not items:
        print(f'No {"submitted " if submitted_only else ""}final projects for {_label(section).lower()} yet.'
              + (' Use submitted_only=False to include drafts.' if submitted_only else ''))
        return
    slot = {}
    if shuffle:
        random.shuffle(items)
    else:                               # speaking order, when the class has drawn its slots (speaking_wheel)
        try:
            from speaking_slots import load_schedule
            for sec in {it[0] for it in items}:
                for k, o in enumerate(sorted((load_schedule(sec) or {}).get('order', []), key=lambda o: o['slot'])):
                    slot[(sec, o['team'])] = (k, o['time'])
            items.sort(key=lambda it: (it[0], slot.get((it[0], it[1]), (99, ''))[0]))
        except ImportError:
            pass
    sem = semester or _semester()
    title = title or 'Final Projects'
    tag = 'all' if str(section).lower() == 'all' else _norm_section(section)
    bar = (f'<div class="bar"><span>{COURSE}</span><span>{html.escape(sem)} · {_label(section)}</span></div>')
    slides = [f'<section class="slide title-slide">{bar}<div class="tbody"><div class="kicker">{COURSE}</div>'
              f'<h1>{html.escape(title)}</h1><div class="sem">{html.escape(sem)} · {_label(section)}</div>'
              f'<div class="count">{len(items)} team project{"s" if len(items) != 1 else ""}</div>'
              f'<div class="teams">' + ''.join(f'<span style="border-color:{c}">{html.escape(t)}</span>' for _, t, c, _, _, _ in items)
              + '</div></div></section>']
    for s, t, color, p, fig, png in items:
        figure = (f'<figure>{_img_tag(png)}<figcaption>{html.escape(fig.get("caption", ""))}</figcaption></figure>' if png
                  else '<figure class="nofig">No key figure</figure>')
        slides.append(
            f'<section class="slide" hidden>{bar}<div class="top" style="border-left-color:{color}">'
            f'<div class="team" style="color:{color}">{html.escape(t)}{" · section " + s if tag == "all" else ""}'
            f'{" · 🎤 " + html.escape(slot[(s, t)][1]) if (s, t) in slot else ""}</div>'
            f'<h2>{html.escape(p.get("title") or "untitled")}</h2>'
            f'<div class="who">{_members_html(p.get("members"))} &nbsp;·&nbsp; 📂 {html.escape(p.get("dataset", ""))}</div></div>'
            f'<div class="body">{figure}<div class="abs"><div class="lab">Abstract</div>{html.escape(p.get("abstract", ""))}</div></div>'
            f'</section>')
    css = f"""
    *{{box-sizing:border-box}} html,body{{margin:0;height:100%;background:#0f0b16}}
    body{{font-family:system-ui,-apple-system,"Segoe UI",Arial,sans-serif;color:#1A1226}}
    #deck{{position:fixed;inset:0;display:flex;align-items:center;justify-content:center}}
    .slide{{width:min(100vw,177.78vh);height:min(56.25vw,100vh);background:#F7F5F0;display:flex;flex-direction:column;overflow:hidden}}
    .slide[hidden]{{display:none}}
    .bar{{display:flex;justify-content:space-between;background:#1A1226;color:#B0A8B9;font-size:1.6vh;letter-spacing:.06em;
         text-transform:uppercase;padding:1.1vh 2.4vh;border-bottom:.5vh solid {CHERRY}}}
    .bar span:last-child{{color:{GOLD};font-weight:700}}
    .top{{padding:2vh 3vh 1.2vh;border-left:1.2vh solid;margin:1.6vh 2.4vh 0;background:#fff;border-radius:.8vh}}
    .team{{font-size:1.8vh;font-weight:800;text-transform:uppercase;letter-spacing:.08em}}
    h2{{font-size:3.6vh;line-height:1.15;margin:.5vh 0 .6vh}}
    .who{{font-size:1.8vh;color:#555}}
    .body{{flex:1;display:flex;gap:2.4vh;padding:1.8vh 2.4vh 2.4vh;min-height:0}}
    figure{{flex:1.15;margin:0;background:#fff;border-radius:.8vh;padding:1.2vh;display:flex;flex-direction:column;min-width:0;min-height:0}}
    figure img{{flex:1;min-height:0;width:100%;object-fit:contain}}
    figcaption{{font-size:1.6vh;color:#444;margin-top:.8vh}}
    .nofig{{align-items:center;justify-content:center;color:#aaa;font-size:2.2vh}}
    .abs{{flex:1;background:#fff;border-radius:.8vh;padding:1.6vh 2vh;overflow-y:auto;line-height:1.5;font-size:17px;min-width:0}}
    .lab{{font-size:1.5vh;text-transform:uppercase;letter-spacing:.08em;color:#999;font-weight:700;margin-bottom:.6vh}}
    .title-slide{{background:linear-gradient(135deg,#1A1226,#2D1B3D)}}
    .tbody{{flex:1;display:flex;flex-direction:column;justify-content:center;padding:0 8vh}}
    .kicker{{color:#B0A8B9;font-size:2.2vh;letter-spacing:.1em;text-transform:uppercase}}
    .title-slide h1{{color:{GOLD};font-size:8vh;margin:1.5vh 0 1vh}}
    .sem{{color:#fff;font-size:3.6vh}} .count{{color:#B0A8B9;font-size:2.2vh;margin-top:1vh}}
    .teams{{margin-top:4vh;display:flex;flex-wrap:wrap;gap:1vh}}
    .teams span{{color:#fff;border:.3vh solid;border-radius:3vh;padding:.6vh 1.6vh;font-size:1.9vh}}
    #n{{position:fixed;right:1.5vh;bottom:1vh;color:#888;font-size:1.5vh}}
    """
    doc = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)} · {html.escape(sem)} · '
           f'{_label(section)}</title><style>{css}</style></head><body><div id="deck">{"".join(slides)}</div>'
           f'<div id="n"></div>{_SLIDES_JS}</body></html>')
    path = f'group_project_finals_{tag}_slides.html'
    with open(path, 'w', encoding='utf-8') as f:
        f.write(doc)
    print(f'💾 Saved {path}: a title slide + {len(items)} team slide(s).')
    print('   To present: right-click it → Open in New Browser Tab. ← → or click to move, F for full screen.')
    return path


def save_finals(section):
    "Instructor: one class's final submissions as a spreadsheet: group_project_finals_<section>.csv (one row per team)."
    section = _norm_section(section)
    path = f'group_project_finals_{section}.csv'
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['section', 'team', 'status', 'title', 'members', 'dataset', 'abstract', 'abstract words',
                    'figure caption', 'figure code', 'figure saved by', 'still needed', 'saved by', 'saved at', 'version'])
        for t, _, p, fig, _ in _rows(section):
            p = p or {}
            need = '; '.join(_missing(p, fig)) if p.get('status') != 'submitted' else ''
            w.writerow([section, t, p.get('status', 'not started'), p.get('title', ''),
                        '; '.join(x for x in (p.get('members') or '').splitlines() if x.strip()), p.get('dataset', ''),
                        p.get('abstract', ''), _words(p.get('abstract')), (fig or {}).get('caption', ''), (fig or {}).get('code', ''),
                        (fig or {}).get('saved_by', ''), need if p else 'everything', p.get('saved_by', ''),
                        p.get('saved_at', '').replace('T', ' '), p.get('version', '')])
    print(f'💾 Saved {path}. 🔒 It holds students\' names: keep it off GitHub.')
    return path
