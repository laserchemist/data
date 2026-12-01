"""
survey_showdown.py — 📊 Survey Showdown: an in-class survey, then a team race to test it against earlier classes.

Lives next to group_project.py, team_challenges.py and class_games.py in 'Fall 2026/shared-public/',
with survey_history.csv (the Fall 2021 first-day survey and the Fall 2023 mid-semester survey, anonymous and coded).

1. 📝 The survey. Every student answers the same questions the earlier classes answered, word for word.
   Answers are shared with the class WITHOUT names: no name, no team, rows shuffled.
2. 🔒 The instructor closes the survey. The answers are frozen, so every notebook analyzes the same table.
3. 🏁 The race. Six permutation tests (this class vs. Fall 2023 or Fall 2021). A test is done for the team as soon as
   any teammate has the right observed difference, p-value and decision. First team to finish all six wins.

    Students:   survey_form()     survey = survey_data()     survey_check()     survey_conclude()
    Instructor: survey_control('08')   survey_light('08')   survey_board('08')   survey_key('08')   survey_export()
                survey_conclusions('08')   (each team's conclusion for each test; reveal=True marks them against the key)
                survey_reset('08', confirm='08')
    Testing:    survey_practice('08') in the student notebook: no team needed, no start light, nothing saved
                (answers stay in the notebook, check-ins are not written). Before the real survey closes, the data is
                a made-up class of 24; after, the real one. survey_practice(on=False) ends it.

💾 Keeping the data. survey_export() writes every closed class's answers (anonymous, coded, one row per student) to
    survey_showdown_<TERM>.csv                   this term only, with Section and Date columns
    survey_history_with_<TERM>.csv               survey_history.csv plus this term: put it in the course repo as
                                                 survey_history.csv, and next term's classes are compared with this one
It runs by itself whenever the survey closes or survey_key runs from a folder that holds the class rosters
(master_roster.csv or class_NN.csv: the instructor's folder), so the export never lands where students work.

Saved in /home/jovyan/shared-public/group_project/<TERM>/challenges/survey_showdown/<section>/
    state.json   responses/<player>.json   snapshot.json   checkins/<player>.json   conclusions/<player>.json
"""
import os, re, glob, html, json, shutil, datetime, io, base64, csv, functools

import warnings
import numpy as np

warnings.filterwarnings('ignore', message='Mean of empty slice')     # np.nanmean of a question a class was not asked

import class_games as cg
import group_project as gp
from group_project import _dir, _read, _write, _now, _ns, _box, _show, _my_record, load_members, get_section
from class_games import _player, _live, _norm_section, WHEEL_COLORS, CHERRY, GOLD, MEDALS

__all__ = ['survey_form', 'survey_data', 'survey_check', 'THIS_TERM', 'TESTS', 'QUESTIONS',
           'survey_control', 'survey_light', 'survey_board', 'survey_key', 'survey_reset', 'survey_scores', 'survey_export',
           'survey_practice', 'survey_conclude', 'survey_conclusions', 'team_conclusions', 'right_conclusion']


def _term_label(term):
    "'Fall2026' -> 'Fall 2026'."
    m = re.match(r'([A-Za-z]+)\s*(\d{4})$', str(term).strip())
    return f'{m.group(1).capitalize()} {m.group(2)}' if m else str(term)


THIS_TERM = _term_label(gp.TERM)
HISTORY = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'survey_history.csv')
REPS = 20000                 # simulations behind the answer key
TOLERANCE = 0.035            # a p-value this close to the key counts (2000 repetitions land well inside it)
CUTOFF = 0.05
CHOOSE = '— choose —'

# ---------------------------------------------------------------------------- the questions
# (column, question as the earlier class saw it, options, which earlier survey asked it)
QUESTIONS = [
    ('Confidence', 'Rate your current confidence coding in Python.',
     ['1 (not confident)', '2', '3', '4', '5 (very confident)'], 'Fall 2023'),
    ('Skills', 'How would you rate your programming skills?', ['Poor', 'Basic', 'Fair', 'Good'], 'Fall 2021'),
    ('Anxiety', 'Rate your anxiety level about using computer programming as a tool to analyze data.',
     ['0 (not anxious)', '1', '2', '3', '4', '5 (very anxious)'], 'Fall 2021'),
    ('Prior ability', 'Prior to starting the course, I rate my coding ability as...',
     ['No coding experience', 'Beginning', 'Average', 'Good'], 'Fall 2023'),
    ('Ability now', 'At this point in the course, I rate my coding ability as...',
     ['Beginning', 'Average', 'Good'], 'Fall 2023'),
    ('Quiz grade', 'If we had a comprehensive quiz on the course material tomorrow, my expected grade would be?',
     ['A', 'B', 'C', 'D or lower'], 'Fall 2023'),
    ('Recommend', 'How likely are you to recommend this class to a friend or colleague? (0 = not at all, 10 = extremely)',
     [str(i) for i in range(11)], 'Fall 2023'),
    ('Career', 'How likely are you to pursue a career in Data Science?',
     ['Very unlikely', 'Somewhat unlikely', 'Neither likely nor unlikely', 'Somewhat likely', 'Very likely'], 'Fall 2021'),
    ('Data story', 'How confident are you at taking a data set and manipulating it to tell a story?',
     ['Extremely not confident', 'Somewhat not confident', 'Neutral', 'Somewhat confident', 'Extremely confident'], 'Fall 2021'),
    ('CA hours', 'How often do you visit Course Assistant office hours?', ['Never', '1-2 times so far', 'Weekly'], 'Fall 2023'),
    ('Instructor hours', 'How often do you attend Instructor office hours?', ['Never', '1-2 times so far', 'Weekly'], 'Fall 2023'),
    ('Year', 'What class year are you?', ['1st year', 'Sophomore', 'Junior', 'Senior', '5th year or more'], 'both'),
    # `backticks` show as code in the form, so the Python stands apart from the sentence (the wording is the 2021 wording)
    ('Power quiz', 'In Python, what would be the output of `6**2 + 3**2` ?', ['18', '45', 'Error', '13'], 'Fall 2021'),
    ('Concat quiz', 'In Python, what would be the output of `"Flag" + "pole"` ?',
     ['Flagpole', 'Flag pole', 'flagpole', 'Flag+pole', 'Error'], 'Fall 2021'),
    ('Index quiz', "In Python, what would be the index of the character `'a'` in `\"Flagpole\"` ?",
     ['2', '3', '4', 'none of the above'], 'Fall 2021'),
    ('String quiz', 'In Python, what is the correct way of converting an integer to a string?',
     ['convert_to_string(integer)', 'str(integer)', 'string(integer)', 'change_to_string(integer)'], 'Fall 2021'),
]
ANSWERS = {'Power quiz': '45', 'Concat quiz': 'Flagpole', 'Index quiz': '2', 'String quiz': 'str(integer)'}
SCALES = {'Skills': {'Poor': 1, 'Basic': 2, 'Fair': 3, 'Good': 4},
          'Career': {o: i + 1 for i, o in enumerate(QUESTIONS[7][2])},
          'Data story': {o: i + 1 for i, o in enumerate(QUESTIONS[8][2])}}
GRADE_POINTS = {'A': 4, 'B': 3, 'C': 2, 'D or lower': 1}
NUMERIC = ['Confidence', 'Skills', 'Anxiety', 'Quiz points', 'Recommend', 'Career', 'Data story',
           'Power quiz', 'Concat quiz', 'Index quiz', 'String quiz']
COLUMNS = ['Semester', 'Year', 'Confidence', 'Skills', 'Anxiety', 'Prior ability', 'Ability now', 'Quiz grade', 'Quiz points',
           'Recommend', 'Career', 'Data story', 'CA hours', 'Instructor hours', 'Power quiz', 'Concat quiz', 'Index quiz',
           'String quiz']
# the columns kept in survey_history.csv and in the export (Quiz points is worked out from Quiz grade)
SAVED_COLUMNS = ['Semester', 'Section', 'Date'] + [c for c in COLUMNS if c not in ('Semester', 'Quiz points')]

# ---------------------------------------------------------------------------- the six tests
# tail: 'two' = |difference| at least as big · 'greater' = at least as big · 'less' = at least as small
TESTS = [
    dict(column='Confidence', other='Fall 2023', tail='two', short='Confidence',
         question='Is our coding confidence different from the Fall 2023 class?'),
    dict(column='Skills', other='Fall 2021', tail='greater', short='Skills',
         question='Do we rate our programming skills higher than the Fall 2021 class did on its first day?'),
    dict(column='Anxiety', other='Fall 2021', tail='less', short='Anxiety',
         question='Are we less anxious about programming than the Fall 2021 class was on its first day?'),
    dict(column='Recommend', other='Fall 2023', tail='two', short='Recommend',
         question='Would we recommend the class differently from the Fall 2023 class?'),
    dict(column='Power quiz', other='Fall 2021', tail='greater', short='6**2 + 3**2',
         question='Do more of us get 6**2 + 3**2 right than the Fall 2021 class did? (1 = right, 0 = wrong)'),
    dict(column='Quiz points', other='Fall 2023', tail='two', short='Quiz grade',
         question='Is the grade we expect on a quiz tomorrow different from Fall 2023? (A = 4, B = 3, C = 2, D or lower = 1)'),
]
TAIL_WORDS = {'two': 'at least as far from 0 as obs, in either direction: abs(diffs) >= abs(obs)',
              'greater': 'at least as big as obs: diffs >= obs',
              'less': 'at least as small as obs: diffs <= obs'}


def _game(section):
    "The start-light name for one class's race (it starts on red)."
    game = f'survey_showdown_{_norm_section(section)}'
    cg.GATED_GAMES.add(game)
    return game


# ============================================================================ storage
def _folder(section, *more):
    return _dir('challenges', 'survey_showdown', _norm_section(section), *more)


def _path(section, *more):
    return os.path.join(gp.ROOT, gp.TERM, 'challenges', 'survey_showdown', _norm_section(section), *more)


def _state(section):
    st = _read(_path(section, 'state.json'))
    return st if st and 'phase' in st else {'phase': 'waiting'}


def _set_state(section, phase, **more):
    _write(os.path.join(_folder(section), 'state.json'), dict(more, phase=phase, at=_now()))


def _responses(section):
    out = []
    for p in glob.glob(_path(section, 'responses', '*.json')):
        rec = _read(p)
        if rec and rec.get('answers'):
            out.append(rec)
    return out


def _snapshot(section):
    return _read(_path(section, 'snapshot.json'))


# ============================================================================ the data
def _number(text):
    try:
        return float(str(text).split()[0])
    except (ValueError, IndexError):
        return np.nan


def _coded(answers, semester):
    "One response (the raw answers) -> one row of the class table."
    row = {c: '' for c in COLUMNS}
    row['Semester'] = semester
    for col in ('Year', 'Prior ability', 'Ability now', 'Quiz grade', 'CA hours', 'Instructor hours'):
        row[col] = answers.get(col, '')
    for col in ('Confidence', 'Anxiety', 'Recommend'):
        row[col] = _number(answers.get(col))
    for col, scale in SCALES.items():
        row[col] = scale.get(answers.get(col), np.nan)
    for col, right in ANSWERS.items():
        row[col] = float(answers.get(col) == right) if answers.get(col) else np.nan
    return row


def _history_rows():
    out = []
    with open(HISTORY, newline='', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            if r.get('Semester') == THIS_TERM:          # this term comes from the live survey, never twice
                continue
            row = {c: r.get(c, '') for c in COLUMNS}
            for c in NUMERIC:
                row[c] = float(row[c]) if row.get(c, '') not in ('', None) else np.nan
            out.append(row)
    return out


def _rows(section):
    "Every row of the class table: the earlier surveys, then this class (frozen, in shuffled order)."
    rows = _history_rows() + [_coded(a, THIS_TERM) for a in _class_answers(section)]
    for row in rows:
        row['Quiz points'] = float(GRADE_POINTS[row['Quiz grade']]) if row['Quiz grade'] in GRADE_POINTS else np.nan
    return rows


def _table(rows):
    from datascience import Table
    return Table().with_columns(*[x for c in COLUMNS for x in (c, np.array([r[c] for r in rows],
                                                                             dtype=float if c in NUMERIC else object))])


# ============================================================================ the answer key
def _arrays(section, k):
    "Test k: (values, is_now) for this class and the earlier class it is compared with."
    t = TESTS[k - 1]
    rows = [r for r in _rows(section) if r['Semester'] in (THIS_TERM, t['other']) and not np.isnan(r[t['column']])]
    return (np.array([r[t['column']] for r in rows], dtype=float), np.array([r['Semester'] == THIS_TERM for r in rows]))


def _p_value(diffs, obs, tail):
    if tail == 'two':
        return np.count_nonzero(np.abs(diffs) >= abs(obs) - 1e-9) / len(diffs)
    if tail == 'greater':
        return np.count_nonzero(diffs >= obs - 1e-9) / len(diffs)
    return np.count_nonzero(diffs <= obs + 1e-9) / len(diffs)


@functools.lru_cache(maxsize=64)
def _key_cached(section, stamp, k):
    values, now = _arrays(section, k)
    if now.sum() == 0 or (~now).sum() == 0:
        return None
    obs = values[now].mean() - values[~now].mean()
    rng = np.random.RandomState(1013 + k)
    diffs = np.empty(REPS)
    for i in range(REPS):
        mix = rng.permutation(now)
        diffs[i] = values[mix].mean() - values[~mix].mean()
    p = _p_value(diffs, obs, TESTS[k - 1]['tail'])
    return {'obs': float(obs), 'p': float(p), 'reject': bool(p < CUTOFF), 'diffs': diffs,
            'n_now': int(now.sum()), 'n_then': int((~now).sum()),
            'mean_now': float(values[now].mean()), 'mean_then': float(values[~now].mean())}


def _stamp(section):
    "What the answer key depends on: the frozen snapshot, or (practice) the made-up class and the practice answers."
    snap = _snapshot(section)
    if snap:
        return snap.get('at', '')
    return 'practice:' + json.dumps(_class_answers(section), sort_keys=True)


def _key(section, k):
    return _key_cached(_norm_section(section), _stamp(section), k)


# ============================================================================ practice mode (instructor testing)
_PRACTICE = {}          # {'section', 'team', 'answers'} while practice mode is on; never written to disk


def survey_practice(section='01', on=True):
    """Instructor: try the whole Survey Showdown from the student notebook without a team and without saving anything.
    The form keeps your answers in this notebook only; survey_data() gives the real class once its survey is closed,
    and until then a made-up class of 24 (plus your practice answers); survey_check() ignores the start light and
    writes no check-in, so no team's score changes. survey_practice(on=False) ends it."""
    _PRACTICE.clear()
    if not on:
        _show(_box('🧪 Practice mode is off.', 'The notebook is back to normal: a team and the start light are needed again.'))
        return
    section = _norm_section(section)
    _PRACTICE.update(section=section, team='🧪 Practice', answers=None)
    real = bool(_snapshot(section))
    _show(_box(f'🧪 Practice mode · class {section}',
               'Nothing you do is saved: no answers in the class data, no check-ins on any team, no exports. '
               + ('This class\'s survey is closed, so survey_data() gives its real data.' if real else
                  'This class\'s survey is not closed yet, so survey_data() gives a made-up class of 24 (plus your answers).')
               + ' survey_practice(on=False) ends it.', GOLD))


def _made_up_class(section):
    "24 made-up answers for practice, the same every time for a class."
    rng = np.random.RandomState(int(section) if str(section).isdigit() else 0)
    out = []
    for _ in range(24):
        ans = {}
        for col, _, options, _ in QUESTIONS:
            w = np.ones(len(options))
            if col in ANSWERS:                           # most of the class knows its Python by now
                w[options.index(ANSWERS[col])] = 4 * (len(options) - 1)
            elif col in ('Confidence', 'Skills', 'Data story', 'Recommend'):
                w = np.arange(1, len(options) + 1, dtype=float)   # leaning toward the top of the scale
            ans[col] = options[rng.choice(len(options), p=w / w.sum())]
        out.append(ans)
    return out


def _class_answers(section):
    "This term's answers for a class: the frozen snapshot, or in practice mode a made-up class (plus the practice answers)."
    snap = _snapshot(section)
    if snap:
        return snap.get('answers', [])
    if _PRACTICE.get('section') == _norm_section(section):
        return _made_up_class(section) + ([_PRACTICE['answers']] if _PRACTICE.get('answers') else [])
    return []


# ============================================================================ student side
_CODE = ('<code style="background:#F3EEE4;color:#9E1B34;padding:1px 6px;border-radius:4px;'
         'font-family:Menlo,Consolas,monospace;font-size:14px;font-weight:700">')


def _marked(text):
    "Question text for the form: `backticks` become highlighted code."
    return re.sub(r'`([^`]+)`', lambda m: _CODE + m.group(1) + '</code>', html.escape(text, quote=False))


def _need_team():
    if _PRACTICE:
        return {'player': 'practice', 'name': 'Instructor (practice)', 'section': _PRACTICE['section'], 'team': _PRACTICE['team']}
    rec = _my_record()
    if not rec or not rec.get('team'):
        _show(_box('🎡 You are not on a team yet.', 'Open GroupProject_Teams, sign in and spin first; then run this cell again.', CHERRY))
        return None
    return rec


def survey_form():
    """Student: the class survey. Your answers go into the class data WITHOUT your name or team.
    You can change them until your instructor closes the survey."""
    import ipywidgets as widgets
    from IPython.display import display
    rec = _need_team()
    if not rec:
        return
    section = rec['section']
    st = {'phase': 'open'} if _PRACTICE else _state(section)
    if st['phase'] == 'waiting':
        _show(_box('⏳ The survey is not open yet.', 'Run this cell again when your instructor opens it.'))
        return
    if st['phase'] == 'closed':
        _show(_box('🔒 The survey is closed.', 'Your class\'s answers are frozen. Go on to Part 2: load the data!'))
        return
    path = os.path.join(_folder(section, 'responses'), f'{_player()}.json')
    old = (_PRACTICE.get('answers') or {}) if _PRACTICE else (_read(path) or {}).get('answers', {})
    picks, rows = {}, []
    for i, (col, text, options, _) in enumerate(QUESTIONS, start=1):
        picks[col] = widgets.Dropdown(options=[CHOOSE] + options, value=old.get(col) if old.get(col) in options else CHOOSE,
                                      layout=widgets.Layout(width='300px'))
        rows.append(widgets.HBox([widgets.HTML(f'<div style="font-family:sans-serif;font-size:14px;width:470px">'
                                               f'<b>{i}.</b> {_marked(text)}</div>'), picks[col]],
                                 layout=widgets.Layout(align_items='center', margin='3px 0')))
    send = widgets.Button(description='📤 Submit my answers', layout=widgets.Layout(width='220px', height='38px'),
                          style={'button_color': CHERRY, 'text_color': 'white', 'font_weight': 'bold'})
    said = widgets.HTML()

    def on_send(_):
        missing = [i for i, (col, *_) in enumerate(QUESTIONS, start=1) if picks[col].value == CHOOSE]
        if missing:
            said.value = f'<b style="color:{CHERRY}">⚠️ Answer every question first (still blank: {", ".join(map(str, missing))}).</b>'
            return
        if _PRACTICE:
            _PRACTICE['answers'] = {col: w.value for col, w in picks.items()}
            said.value = '<b style="color:#B8860B">🧪 Practice: your answers are kept in this notebook only (not in the class data).</b>'
            return
        if _state(section)['phase'] != 'open':
            said.value = f'<b style="color:{CHERRY}">🔒 The survey just closed. Your earlier answers (if any) were kept.</b>'
            return
        _write(path, {'answers': {col: w.value for col, w in picks.items()}, 'at': _now()})
        said.value = ('<b style="color:#2E7D50">✅ Saved! You can change your answers and submit again until the survey closes.</b>')

    send.on_click(on_send)
    head = widgets.HTML(f'<div style="font-family:sans-serif;max-width:800px"><div style="background:linear-gradient(135deg,#1a1a2e,#2d0a16);'
                        f'color:{GOLD};padding:10px 16px;border-radius:10px;font-weight:900;font-size:18px">📝 Class survey · section {section}'
                        f'</div><div style="color:#555;margin:8px 0">Answer honestly: these are the same questions earlier classes answered, '
                        f'so your class can be compared with them. Your answers are shared with the class <b>without your name or team</b>. '
                        + ('<b>You already answered</b>; change anything and submit again.' if old else '') + '</div></div>')
    display(widgets.VBox([head] + rows + [widgets.HBox([send, said], layout=widgets.Layout(align_items='center', gap='10px',
                                                                                         margin='8px 0 0 0'))]))


def survey_data():
    """Student: the class survey table — the Fall 2021 and Fall 2023 classes plus your class (no names), one row per student.
    It unlocks when your instructor closes the survey."""
    rec = _need_team()
    if not rec:
        return None
    if _PRACTICE:
        if not _snapshot(rec['section']):
            _show(_box('🧪 Practice data', f'A made-up class of 24 stands in for {THIS_TERM} until the real survey closes.', GOLD))
        return _table(_rows(rec['section']))
    if _state(rec['section'])['phase'] != 'closed' or not _snapshot(rec['section']):
        _show(_box('🔒 The data unlocks when your instructor closes the survey.', 'Answer the survey above, then run this cell again.'))
        return None
    return _table(_rows(rec['section']))


def _checks(section, ns):
    "[(solved, hint), ...] for the six tests, read from the notebook's variables."
    out = []

    def val(name):
        v = ns.get(name)
        return None if v is Ellipsis else v

    def number(v):
        return isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, (bool, np.bool_)) and np.isfinite(v)

    for k, t in enumerate(TESTS, start=1):
        key = _key(section, k)
        obs, p, rej = val(f'obs_{k}'), val(f'p_{k}'), val(f'reject_{k}')
        if key is None:
            out.append((False, 'no data for this test yet'))
            continue
        if not number(obs):
            out.append((False, f'obs_{k} should be a number: the {THIS_TERM} average {t["column"]} minus the {t["other"]} average'))
        elif not np.isclose(obs, key['obs'], atol=1e-9):
            if np.isclose(obs, -key['obs'], atol=1e-9):
                hint = f'obs_{k} has the wrong sign: subtract in the order {THIS_TERM} − {t["other"]}'
            else:
                hint = (f'obs_{k} is not the difference of averages. Keep only the {THIS_TERM} and {t["other"]} rows, '
                        f'and the {t["column"]!r} column')
            out.append((False, hint))
        elif not number(p) or not 0 <= p <= 1:
            out.append((False, f'p_{k} should be a proportion between 0 and 1: the share of simulated differences '
                               f'{TAIL_WORDS[t["tail"]]}'))
        elif abs(p - key['p']) > TOLERANCE:
            out.append((False, f'p_{k} is off. Count the simulated differences {TAIL_WORDS[t["tail"]]}; '
                               'use 2000 repetitions'))
        elif not isinstance(rej, (bool, np.bool_)) or bool(rej) != bool(p < CUTOFF):
            out.append((False, f'reject_{k} should be True or False: do you reject the null hypothesis at the 5% cutoff?'))
        else:
            out.append((True, ''))
    return out


def _load_checkins(section):
    return [r for r in (_read(p) for p in glob.glob(_path(section, 'checkins', '*.json'))) if r and r.get('team')]


def _team_progress(section):
    "Each team's tests: {'team', 'solved': {k: (time, name)}, 'n', 'reached', 'done_at', 'players'}, best first."
    section = _norm_section(section)
    cfg = get_section(section) or {'teams': []}
    team_of = {m['player']: m['team'] for m in load_members(section)}
    teams = {t: {'team': t, 'solved': {}, 'players': 0} for t in cfg['teams']}
    for rec in _load_checkins(section):
        team = team_of.get(rec.get('player'), rec['team'])
        t = teams.setdefault(team, {'team': team, 'solved': {}, 'players': 0})
        t['players'] += 1
        for k, when in (rec.get('solved') or {}).items():
            if k not in t['solved'] or when < t['solved'][k][0]:
                t['solved'][k] = (when, rec.get('name', '?'))
    for t in teams.values():
        t['n'] = len(t['solved'])
        t['reached'] = max((w for w, _ in t['solved'].values()), default='')
        t['done_at'] = t['reached'] if t['n'] == len(TESTS) else ''
    return sorted(teams.values(), key=lambda t: (-t['n'], t['reached'] or '9'))


def survey_check():
    """Student: check every test you have finished and add it to your team's score.
    Run it as often as you like; a test, once done, stays done."""
    rec = _need_team()
    if not rec:
        return
    section, team = rec['section'], rec['team']
    if _PRACTICE:
        rows = ''.join(f'<tr><td style="padding:3px 8px;font-size:18px">{"✅" if ok else "⬜"}</td>'
                       f'<td style="padding:3px 8px"><b>Test {k}</b> · {html.escape(TESTS[k - 1]["short"])} vs {TESTS[k - 1]["other"]}</td>'
                       f'<td style="padding:3px 8px;color:{"#2E7D50" if ok else CHERRY}">{html.escape(hint)}</td></tr>'
                       for k, (ok, hint) in enumerate(_checks(section, _ns()), start=1))
        _show(f'<div style="font-family:sans-serif;max-width:820px"><div style="font-size:1.35em;font-weight:900;color:#B8860B;'
              f'margin:6px 0">🧪 Practice check · class {section} · not saved</div>'
              f'<table style="border-collapse:collapse;font-size:1.02em">{rows}</table></div>')
        return
    if not _snapshot(section):
        _show(_box('🔒 The data is not out yet.', 'Your instructor closes the survey first.'))
        return
    gate = cg._gate(_game(section))
    if gate:
        _show(gate)
        return
    checks = _checks(section, _ns())
    path = os.path.join(_folder(section, 'checkins'), f'{_player()}.json')
    old = _read(path) or {}
    solved = dict(old.get('solved') or {})
    now, new = _now(), []
    for k, (ok, _) in enumerate(checks, start=1):
        if ok and str(k) not in solved:
            solved[str(k)] = now
            new.append(k)
    _write(path, {'player': _player(), 'name': rec.get('name', ''), 'team': team, 'section': section,
                  'solved': solved, 'checkins': int(old.get('checkins', 0)) + 1, 'updated': now})
    mine = next((t for t in _team_progress(section) if t['team'] == team), {'solved': {}, 'n': len(solved)})
    rows = ''
    for k, (ok, hint) in enumerate(checks, start=1):
        by = mine['solved'].get(str(k))
        if ok or str(k) in solved:
            mark, note = '✅', ('🆕 done!' if k in new else '')
        elif by:
            mark, note = '🤝', f'done for your team by {html.escape(by[1])}'
        else:
            mark, note = '⬜', html.escape(hint)
        rows += (f'<tr><td style="padding:3px 8px;font-size:18px">{mark}</td><td style="padding:3px 8px;white-space:nowrap">'
                 f'<b>Test {k}</b> · {html.escape(TESTS[k - 1]["short"])} vs {TESTS[k - 1]["other"]}</td>'
                 f'<td style="padding:3px 8px;color:{"#2E7D50" if mark != "⬜" else CHERRY}">{note}</td></tr>')
    n, total = mine['n'], len(TESTS)
    banner = (f'🏆 {html.escape(team)} finished all {total} tests!' if n == total
              else f'{html.escape(team)}: {n} of {total} tests done' + (' — nice one!' if new else ''))
    left = [str(k) for k in range(1, total + 1) if str(k) not in mine['solved']]
    tip = ('Now talk it over: which results surprised you, and why might two classes differ besides the course itself?'
           if not left else f'Still open: Test {", ".join(left)}. Split them up with your teammates!')
    _show(f'<div style="font-family:sans-serif;max-width:820px"><div style="font-size:1.35em;font-weight:900;color:{CHERRY};'
          f'margin:6px 0">{banner}</div><table style="border-collapse:collapse;font-size:1.02em">{rows}</table>'
          f'<div style="color:#666;margin-top:6px">✅ you · 🤝 a teammate · ⬜ still open. {tip}</div></div>')


# ============================================================================ instructor
def survey_control(section, pool=None):
    """Instructor: open the survey, then close it to freeze the answers and release the data.
    pool=['01', '03'] also adds those classes' answers to this class's data (for a small class)."""
    import ipywidgets as widgets
    from IPython.display import display
    section = _norm_section(section)
    size = dict(height='42px', flex='0 0 auto')
    b_open = widgets.Button(description='📝 Open the survey', layout=widgets.Layout(width='190px', **size),
                            style={'button_color': '#2E7D50', 'text_color': 'white', 'font_weight': 'bold'})
    b_close = widgets.Button(description='🔒 Close & release the data', layout=widgets.Layout(width='240px', **size),
                             style={'button_color': CHERRY, 'text_color': 'white', 'font_weight': 'bold'})
    b_reopen = widgets.Button(description='↩️ Reopen', layout=widgets.Layout(width='120px', **size))
    b_count = widgets.Button(description='🔄 Count', tooltip='Update the answer count', layout=widgets.Layout(width='110px', **size))
    status = widgets.HTML()
    sources = [section] + [_norm_section(s) for s in (pool or []) if _norm_section(s) != section]

    def refresh():
        st = _state(section)
        n = sum(len(_responses(s)) for s in sources)
        snap = _snapshot(section)
        b_open.disabled = st['phase'] != 'waiting'
        b_close.disabled = st['phase'] != 'open'
        b_reopen.disabled = st['phase'] != 'closed'
        said = {'waiting': 'Not open yet. Click <b>📝 Open the survey</b> when the class is ready.',
                'open': f'🟢 The survey is <b>OPEN</b> (so Open is greyed out) · <b>{n}</b> answers so far' + (f' (from classes {", ".join(sources)})' if len(sources) > 1 else '')
                        + '. Close it to release the data.',
                'closed': f'🔒 Closed · <b>{len((snap or {}).get("answers", []))}</b> answers frozen in the data. '
                          'Now start the race with survey_light. ↩️ Reopen lets students answer again.'}[st['phase']]
        if st['phase'] != 'waiting':
            said += (f'<div style="color:#888;font-size:12px;margin-top:2px">To start this class over from the beginning: '
                     f'survey_reset({section!r}, confirm={section!r}) (files are archived, not deleted).</div>')
        if st['phase'] == 'open' and 0 < n < 8:
            said += ' ⚠️ With so few answers the tests have little power: think about pool=[...].'
        status.value = f'<div style="font-family:system-ui,sans-serif;font-size:15px;margin:6px 0 0 2px"><b>Class {section}</b> · {said}</div>'

    def on_open(_):
        if _state(section)['phase'] == 'waiting':
            _folder(section, 'responses')
            _set_state(section, 'open')
        refresh()

    def on_close(_):
        if _state(section)['phase'] == 'open':
            answers = [r['answers'] for s in sources for r in _responses(s)]
            np.random.shuffle(answers)                     # no order to link a row back to a student
            _write(os.path.join(_folder(section), 'snapshot.json'), {'answers': answers, 'sections': sources, 'at': _now()})
            _set_state(section, 'closed', sections=sources)
        refresh()
        saved = _auto_export()
        if saved:
            status.value += (f'<div style="font-family:system-ui,sans-serif;font-size:13px;color:#2E7D50;margin:2px 0 0 2px">'
                             f'💾 Saved {html.escape(saved)}</div>')

    def on_reopen(_):
        if _state(section)['phase'] == 'closed':
            snap = _path(section, 'snapshot.json')
            if os.path.exists(snap):
                archive = os.path.join(_dir('_archive'), f'survey_snapshot_{section}_{datetime.datetime.now():%Y%m%d-%H%M%S}')
                os.makedirs(archive, exist_ok=True)
                shutil.move(snap, archive)
            _set_state(section, 'open')
        refresh()

    b_open.on_click(on_open)
    b_close.on_click(on_close)
    b_reopen.on_click(on_reopen)
    b_count.on_click(lambda _: refresh())
    refresh()
    display(widgets.VBox([widgets.HBox([b_open, b_close, b_reopen, b_count], layout=widgets.Layout(gap='10px', flex_flow='row wrap')),
                          status]))


def survey_light(section):
    "Instructor: the start light for the race. Check-ins count only on green; GO starts the clock."
    cg.stoplight(_game(section))


def _bars(values, labels, color):
    "A tiny inline bar chart (HTML) of counts."
    counts = [int(np.count_nonzero(values == lab)) for lab in labels]
    top = max(counts + [1])
    return ''.join(f'<div style="display:flex;align-items:center;gap:6px;font-size:13px;margin:2px 0">'
                   f'<div style="width:130px;text-align:right;color:#555">{html.escape(str(lab))}</div>'
                   f'<div style="background:{color};height:14px;width:{220 * c / top:.0f}px;border-radius:3px"></div>'
                   f'<div style="color:#888">{c}</div></div>' for lab, c in zip(labels, counts))


def _survey_board_html(section):
    section = _norm_section(section)
    st = _state(section)
    game = _game(section)
    head = (f'<div style="background:linear-gradient(135deg,#1a1a2e 0%,#2d0a16 100%);padding:18px 24px;border-radius:12px;'
            f'margin-bottom:14px"><div style="color:{GOLD};font-size:2em;font-weight:900;letter-spacing:2px">📊 SURVEY SHOWDOWN'
            f'<span style="float:right;color:#fff;font-size:.6em;margin-top:10px">Class {section}</span></div><div style="color:#ddd">@SUB@</div></div>')
    if st['phase'] != 'closed':
        n = len(_responses(section))
        sub = '⏳ The survey opens soon' if st['phase'] == 'waiting' else '📝 The survey is open: answer it in your notebook'
        big = (f'<div style="background:#fff;border:1px solid #E0DDD6;border-radius:12px;padding:30px;text-align:center">'
               f'<div style="font-size:90px;font-weight:900;color:{CHERRY};line-height:1">{n}</div>'
               f'<div style="font-size:22px;color:#555">answer{"s" if n != 1 else ""} so far</div>'
               f'<div style="font-size:16px;color:#888;margin-top:12px">Then the race: six tests of your class against Fall 2021 and Fall 2023.</div></div>')
        return f'<div style="font-family:system-ui,sans-serif">{head.replace("@SUB@", sub)}{big}</div>'
    teams = _team_progress(section)
    cfg = get_section(section) or {'teams': []}
    rows = ''
    for i, t in enumerate(teams):
        color = (WHEEL_COLORS[cfg['teams'].index(t['team']) % len(WHEEL_COLORS)] if t['team'] in cfg['teams']
                 else WHEEL_COLORS[i % len(WHEEL_COLORS)])
        rank = (('🏆' if i == 0 else MEDALS[i] if i < 3 else '✅') if t['done_at']
                else MEDALS[i] if i < 3 and t['n'] else f'<span style="color:#999">{i + 1}</span>')
        cells = ''
        for k, test in enumerate(TESTS, start=1):
            hit = t['solved'].get(str(k))
            cells += (f'<div style="flex:1;min-width:0;text-align:center;border-radius:8px;padding:5px 2px;'
                      f'background:{"#2E7D50" if hit else "#ECE8E1"};color:{"#fff" if hit else "#999"}">'
                      f'<div style="font-size:20px;line-height:1.1">{"✅" if hit else "📊"}</div>'
                      f'<div style="font-size:11px;font-weight:700">{html.escape(test["short"])}</div>'
                      f'<div style="font-size:10px">vs {test["other"][-4:]}</div>'
                      f'<div style="font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">'
                      f'{html.escape(hit[1]) if hit else "&nbsp;"}</div></div>')
        right = (f'<div style="color:#2E7D50;font-weight:900;font-size:16px">🏁 ALL DONE</div>'
                 f'<div style="color:#2E7D50;font-weight:700">{cg._since_go(t["done_at"], game)}</div>' if t['done_at'] else
                 f'<div style="font-size:30px;font-weight:900;color:{color}">{t["n"]}<span style="font-size:14px;color:#888">'
                 f'/{len(TESTS)}</span></div>')
        rows += (f'<div style="display:flex;gap:14px;align-items:center;background:#fff;border:3px solid '
                 f'{"#2E7D50" if t["done_at"] else color};border-radius:12px;padding:10px 14px;margin-bottom:10px">'
                 f'<div style="font-size:28px;width:42px;text-align:center">{rank}</div>'
                 f'<div style="flex:1;min-width:0"><div style="display:flex;justify-content:space-between;align-items:baseline">'
                 f'<span style="font-size:20px;font-weight:900;color:{color}">{html.escape(t["team"])}</span>'
                 f'<span style="font-size:13px;color:#666">{t["players"]} checked in</span></div>'
                 f'<div style="display:flex;gap:5px;margin-top:6px">{cells}</div></div>'
                 f'<div style="width:140px;text-align:center">{right}</div></div>')
    winners = [t for t in teams if t['done_at']]
    banner = (f'<div style="background:#2E7D50;color:#fff;border-radius:12px;padding:14px 20px;margin-bottom:12px;font-size:24px;'
              f'font-weight:900">🏆 {html.escape(winners[0]["team"])} wins — all {len(TESTS)} tests, '
              f'{cg._since_go(winners[0]["done_at"], game)}!</div>' if winners else '')
    n = len((_snapshot(section) or {}).get('answers', []))
    sub = (f'{cg._light_chip(game)} · {n} answers from this class, frozen · a test is done for the team when <b>any</b> teammate '
           f'has the right difference, p-value and decision · first team to finish all {len(TESTS)} wins')
    return f'<div style="font-family:system-ui,sans-serif">{head.replace("@SUB@", sub)}{banner}{rows}</div>'


def survey_board(section, interval=6):
    "Instructor: the live board — the answer count while the survey is open, then each team's six tests."
    section = _norm_section(section)
    _folder(section)
    _live(lambda: _survey_board_html(section), interval, f'Survey Showdown · class {section}', f'survey_showdown_{section}.html')


@functools.lru_cache(maxsize=64)
def _key_image(section, stamp, k):
    from matplotlib.figure import Figure
    key, t = _key_cached(section, stamp, k), TESTS[k - 1]
    fig = Figure(figsize=(5.6, 2.6), dpi=100)
    ax = fig.subplots()
    ax.hist(key['diffs'], bins=40, color='#4A78B0', edgecolor='white')
    for x in ([key['obs'], -key['obs']] if t['tail'] == 'two' else [key['obs']]):
        ax.axvline(x, color='#C8102E', linewidth=2.5 if x == key['obs'] else 1.2, linestyle='-' if x == key['obs'] else '--')
    ax.set_xlabel(f'{THIS_TERM} − {t["other"]} average {t["column"]}, labels shuffled', fontsize=9)
    ax.set_yticks([])
    for side in ('top', 'right', 'left'):
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format='png')
    return f'<img style="max-width:100%" src="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}">'


def survey_key(section):
    """Instructor: the answer key for the debrief — each test's averages, observed difference, p-value (from 20,000
    shuffles) and decision, with the null histogram; then this class's answers to every question."""
    section = _norm_section(section)
    snap = _snapshot(section)
    if not snap:
        print(f'Class {section}: close the survey first (survey_control).')
        return
    saved = _auto_export()
    if saved:
        print(f'💾 Saved {saved}')
    parts = [f'<div style="font-family:system-ui,sans-serif;max-width:1000px"><div style="font-size:1.4em;font-weight:900;color:{CHERRY}">'
             f'🔑 Survey Showdown · answer key · class {section}</div><div style="color:#555;margin-bottom:8px">'
             f'{len(snap["answers"])} answers this term · p-values from {REPS:,} shuffles; students\' p-values within '
             f'{TOLERANCE} count.</div>']
    for k, t in enumerate(TESTS, start=1):
        key = _key(section, k)
        if key is None:
            continue
        parts.append(f'<div style="display:flex;flex-wrap:wrap;gap:16px;border-top:1px solid #E0DDD6;padding:10px 0">'
                     f'<div style="flex:1 1 360px"><b>Test {k} · {html.escape(t["question"])}</b><br>'
                     f'{THIS_TERM}: {key["mean_now"]:.3f} (n = {key["n_now"]}) · {t["other"]}: {key["mean_then"]:.3f} (n = {key["n_then"]})<br>'
                     f'obs_{k} = <b>{key["obs"]:.4f}</b> · p_{k} ≈ <b>{key["p"]:.4f}</b> ({t["tail"]}-sided: {TAIL_WORDS[t["tail"]].split(":")[1]}) · '
                     f'reject_{k} = <b>{key["reject"]}</b></div><div style="flex:1 1 420px">'
                     f'{_key_image(section, snap.get("at", ""), k)}</div></div>')
    now = [a for a in snap['answers']]
    parts.append('<div style="font-size:1.15em;font-weight:900;color:#1a1a2e;margin-top:12px">This class\'s answers</div>'
                 '<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(420px,1fr));gap:14px">')
    for col, text, options, _ in QUESTIONS:
        vals = np.array([a.get(col) for a in now], dtype=object)
        parts.append(f'<div><div style="font-size:13px;font-weight:700;margin-bottom:3px">{_marked(text)}</div>'
                     f'{_bars(vals, options, "#2E7D50" if ANSWERS.get(col) is None else "#4A78B0")}'
                     + (f'<div style="font-size:12px;color:#888">right answer: {html.escape(ANSWERS[col])}</div>' if col in ANSWERS else '')
                     + '</div>')
    _show(''.join(parts) + '</div></div>')


def survey_reset(section, confirm=''):
    "Instructor: start one class's Survey Showdown over (survey, data and race). Files are archived, not deleted."
    section = _norm_section(section)
    if confirm != section:
        print(f"Nothing changed. To clear class {section}, run survey_reset('{section}', confirm='{section}').")
        return
    folder = _folder(section)
    light = cg._light_path(_game(section))
    archive = os.path.join(_dir('_archive'), f'survey_showdown_{section}_{datetime.datetime.now():%Y%m%d-%H%M%S}')
    os.makedirs(archive, exist_ok=True)
    for name in os.listdir(folder):
        shutil.move(os.path.join(folder, name), archive)
    if os.path.exists(light):
        shutil.move(light, archive)
    print(f'Class {section}: Survey Showdown cleared; the light is back to 🔴. Archived in {archive}.')


def survey_scores(section):
    "team -> one short line for the team boards, e.g. '📊 Survey Showdown 6/6 (1st)'."
    teams = [t for t in _team_progress(section) if t['n']]
    out = {}
    for t in teams:
        place = next(j for j, x in enumerate(teams) if (x['n'], x['reached']) == (t['n'], t['reached'])) + 1
        suffix = {1: 'st', 2: 'nd', 3: 'rd'}.get(place if place < 20 else place % 10, 'th')
        out[t['team']] = f'📊 Survey Showdown {t["n"]}/{len(TESTS)} ({place}{suffix})'
    return out


# ============================================================================ instructor: keeping the data
def _closed_sections():
    base = os.path.join(gp.ROOT, gp.TERM, 'challenges', 'survey_showdown')
    out = []
    for d in sorted(glob.glob(os.path.join(base, '*'))):
        sec = os.path.basename(d)
        if os.path.isdir(d) and _state(sec)['phase'] == 'closed':
            out.append(sec)
    return out


def _saved_row(answers, section, date):
    row = _coded(answers, THIS_TERM)
    row.update(Section=section, Date=date)
    return row


def _cell(v):
    if isinstance(v, float):
        return '' if np.isnan(v) else (int(v) if v.is_integer() else v)
    return v


def survey_export(sections='all', folder='.', quiet=False):
    """Instructor: save this term's survey answers for later study, anonymous (no name, team or login; rows shuffled).
    Each student counts once, in their own class, even if a class was pooled with another for its race.
    sections: 'all' (every class whose survey is closed) or a list like ['01', '03'].
    Writes, in folder:
        survey_showdown_<TERM>.csv           this term: Semester, Section, Date, then every question (coded as in the history)
        survey_history_with_<TERM>.csv       the earlier classes plus this term. To compare next term's classes with
                                             this one, put it in the course repo as shared-public/survey_history.csv
    Safe to run again: both files are rewritten from the saved answers. Returns the two paths."""
    secs = _closed_sections() if sections == 'all' else [_norm_section(s) for s in sections]
    rows = []
    for sec in secs:
        resp = _responses(sec)
        np.random.shuffle(resp)                          # no order to link a row back to a student
        rows += [_saved_row(r['answers'], sec, str(r.get('at', ''))[:10]) for r in resp]
    term = gp.TERM
    here = os.path.join(folder, f'survey_showdown_{term}.csv')
    both = os.path.join(folder, f'survey_history_with_{term}.csv')
    with open(here, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(SAVED_COLUMNS)
        w.writerows([[_cell(r.get(c, '')) for c in SAVED_COLUMNS] for r in rows])
    with open(HISTORY, newline='', encoding='utf-8') as f:
        old = [r for r in csv.DictReader(f) if r.get('Semester') != THIS_TERM]
    with open(both, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(SAVED_COLUMNS)
        w.writerows([[r.get(c, '') for c in SAVED_COLUMNS] for r in old])
        w.writerows([[_cell(r.get(c, '')) for c in SAVED_COLUMNS] for r in rows])
    if not quiet:
        print(f'💾 Saved {here}: {len(rows)} answers from class{"es" if len(secs) != 1 else ""} {", ".join(secs) or "(none closed yet)"}.')
        print(f'💾 Saved {both}: {len(old)} earlier answers + this term.')
        print('   Next term: put that second file in the course repo as shared-public/survey_history.csv '
              '(and keep the newest copy somewhere safe: shared-public is writable by every student).')
    return here, both


def _in_roster_folder():
    "True when this notebook runs in the instructor's folder: the one that holds the class rosters."
    return os.path.exists(gp.MASTER_ROSTER) or bool(glob.glob('class_[0-9]*.csv'))


def _auto_export():
    "survey_export() when running from the roster folder; the saved file's name, or '' (never breaks a class)."
    if not _in_roster_folder():
        return ''
    try:
        here, _ = survey_export(quiet=True)
        return f'{os.path.basename(here)} and survey_history_with_{gp.TERM}.csv in this folder'
    except Exception:
        return ''


# ============================================================================ 📣 conclusions
MIN_WORDS = 3
WORDS_LIMIT = 200


def _choices(k):
    "Test k's pulldown: [(label, code)]."
    other = TESTS[k - 1]['other']
    return [(f'{THIS_TERM} (our class) is statistically higher', 'now'),
            ("Not statistically different (we can't reject the null hypothesis)", 'same'),
            (f'{other} is statistically higher', 'then')]


def _choice_label(k, code):
    return dict((c, lab) for lab, c in _choices(k)).get(code, '')


def right_conclusion(section, k):
    "The conclusion the answer key supports for test k: 'now', 'same' or 'then'."
    key = _key(section, k)
    if key is None:
        return None
    if not key['reject']:
        return 'same'
    return 'now' if key['obs'] > 0 else 'then'


def _load_conclusions(section):
    return [r for r in (_read(p) for p in glob.glob(_path(section, 'conclusions', '*.json'))) if r and r.get('team')]


def team_conclusions(section):
    "team -> {test number: {'pick', 'words', 'by', 'at'}}: for each test, the newest conclusion any teammate saved."
    section = _norm_section(section)
    team_of = {m['player']: m['team'] for m in load_members(section)}
    out = {}
    for rec in _load_conclusions(section):
        team = team_of.get(rec.get('player'), rec['team'])
        mine = out.setdefault(team, {})
        for k, c in (rec.get('tests') or {}).items():
            if c.get('pick') and (k not in mine or c.get('at', '') > mine[k].get('at', '')):
                mine[k] = dict(c, by=rec.get('name', '?'))
    return {team: {int(k): v for k, v in tests.items()} for team, tests in out.items()}


def _conclusion_score(section):
    "team -> (correct conclusions, time of the newest one), for the teams that saved any."
    out = {}
    right = {k: right_conclusion(section, k) for k in range(1, len(TESTS) + 1)}
    for team, tests in team_conclusions(section).items():
        n = sum(1 for k, c in tests.items() if c['pick'] == right.get(k))
        out[team] = (n, max(c.get('at', '') for c in tests.values()), len(tests))
    return out


def survey_conclude():
    """Student: your team's conclusion for each test — a choice from the pulldown and a few words on why.
    Any teammate can save; everyone on the team sees the newest one (click Refresh). Your instructor sees them all."""
    import ipywidgets as widgets
    from IPython.display import display
    rec = _need_team()
    if not rec:
        return
    section, team = rec['section'], rec['team']
    if not _PRACTICE and not _snapshot(section):
        _show(_box('🔒 The data is not out yet.', 'Conclusions open when your instructor closes the survey.'))
        return
    path = os.path.join(_folder(section, 'conclusions'), f'{_player()}.json') if not _PRACTICE else None
    picks, words, notes, lines = {}, {}, {}, []
    for k, t in enumerate(TESTS, start=1):
        picks[k] = widgets.Dropdown(options=[(CHOOSE, '')] + _choices(k), layout=widgets.Layout(width='430px'))
        words[k] = widgets.Text(placeholder='A few words: what did you find, and how do you know? (e.g. "p = 0.03, below 5%")',
                                layout=widgets.Layout(width='430px'))
        notes[k] = widgets.HTML()
        lines.append(widgets.VBox([
            widgets.HTML(f'<div style="font-family:sans-serif;font-size:14px;margin-top:8px"><b>Test {k}</b> · '
                         f'{html.escape(t["question"])}</div>'),
            widgets.HBox([picks[k], words[k]], layout=widgets.Layout(gap='8px', flex_flow='row wrap')), notes[k]]))
    save = widgets.Button(description='📣 Save our conclusions', layout=widgets.Layout(width='230px', height='38px', flex='0 0 auto'),
                          style={'button_color': CHERRY, 'text_color': 'white', 'font_weight': 'bold'})
    again = widgets.Button(description='🔄 Refresh', layout=widgets.Layout(width='110px', height='38px', flex='0 0 auto'))
    said = widgets.HTML()

    def team_now():
        if _PRACTICE:
            return {k: dict(c, by='you (practice)') for k, c in (_PRACTICE.get('conclusions') or {}).items()}
        return team_conclusions(section).get(team, {})

    def refresh(_=None):
        saved = team_now()
        for k in picks:
            c = saved.get(k)
            if c:
                picks[k].value, words[k].value = c['pick'], c.get('words', '')
                notes[k].value = (f'<span style="font-family:sans-serif;font-size:12px;color:#2E7D50">✔ saved by '
                                  f'{html.escape(c.get("by", "?"))} at {html.escape(c.get("at", "")[11:16])}</span>')
            else:
                notes[k].value = '<span style="font-family:sans-serif;font-size:12px;color:#999">not saved yet</span>'

    def on_save(_):
        ready, short = {}, []
        for k in picks:
            if not picks[k].value:
                continue
            text = ' '.join(words[k].value.split())[:WORDS_LIMIT]
            if len(text.split()) < MIN_WORDS:
                short.append(str(k))
                continue
            ready[k] = {'pick': picks[k].value, 'words': text, 'at': _now()}
        if short:
            said.value = (f'<b style="color:{CHERRY}">⚠️ Add a few words (at least {MIN_WORDS}) for Test {", ".join(short)}. '
                          'Nothing was saved.</b>')
            return
        if not ready:
            said.value = f'<b style="color:{CHERRY}">⚠️ Choose a conclusion for at least one test.</b>'
            return
        saved = team_now()
        ready = {k: c for k, c in ready.items() if (saved.get(k) or {}).get('pick') != c['pick']
                 or (saved.get(k) or {}).get('words') != c['words']}           # only what changed gets a new time
        if _PRACTICE:
            _PRACTICE.setdefault('conclusions', {}).update(ready)
            said.value = '<b style="color:#B8860B">🧪 Practice: kept in this notebook only.</b>'
        else:
            old = _read(path) or {}
            tests = dict(old.get('tests') or {})
            tests.update({str(k): c for k, c in ready.items()})
            _write(path, {'player': _player(), 'name': rec.get('name', ''), 'team': team, 'section': section,
                          'tests': tests, 'updated': _now()})
            said.value = (f'<b style="color:#2E7D50">✅ Saved {len(ready)} conclusion{"s" if len(ready) != 1 else ""} for '
                          f'{html.escape(team)}.</b>' if ready else '<b style="color:#2E7D50">Nothing changed.</b>')
        refresh()

    save.on_click(on_save)
    again.on_click(refresh)
    refresh()
    head = widgets.HTML(f'<div style="font-family:sans-serif;max-width:900px"><div style="background:linear-gradient(135deg,#1a1a2e,#2d0a16);'
                        f'color:{GOLD};padding:10px 16px;border-radius:10px;font-weight:900;font-size:18px">📣 {html.escape(team)} · '
                        f'our conclusions</div><div style="color:#555;margin:8px 0 0 0">For each test, choose what your p-value lets you '
                        f'conclude at the 5% cutoff, and say why in a few words. Any teammate can save; the newest save counts for the '
                        f'team. Your instructor sees every team\'s conclusions.</div></div>')
    display(widgets.VBox([head] + lines + [widgets.HBox([save, again, said], layout=widgets.Layout(gap='10px', align_items='center',
                                                                                                 margin='10px 0 0 0'))]))


def _conclusions_html(section, reveal=False):
    section = _norm_section(section)
    cfg = get_section(section) or {'teams': []}
    found = team_conclusions(section)
    teams = list(cfg['teams']) + sorted(t for t in found if t not in cfg['teams'])
    score = _conclusion_score(section) if reveal else {}
    head = (f'<div style="background:linear-gradient(135deg,#1a1a2e 0%,#2d0a16 100%);padding:18px 24px;border-radius:12px;'
            f'margin-bottom:14px"><div style="color:{GOLD};font-size:2em;font-weight:900;letter-spacing:2px">📣 OUR CONCLUSIONS'
            f'<span style="float:right;color:#fff;font-size:.6em;margin-top:10px">Class {section}</span></div>'
            f'<div style="color:#ddd">{sum(len(v) for v in found.values())} conclusions from {len(found)} team'
            f'{"s" if len(found) != 1 else ""} · '
            + ('✅ / ❌ against the answer key' if reveal else 'the answer key is hidden: survey_conclusions(section, reveal=True) shows it')
            + '</div></div>')
    if reveal and score:
        chips = ''.join(f'<span style="display:inline-block;margin:3px 6px 0 0;padding:4px 12px;border-radius:14px;background:#F7F5F0;'
                        f'font-size:14px"><b>{html.escape(t)}</b> {n}/{len(TESTS)} right</span>'
                        for t, (n, _, _) in sorted(score.items(), key=lambda kv: (-kv[1][0], kv[1][1])))
        head += f'<div style="margin-bottom:10px">{chips}</div>'
    body = ''
    for k, t in enumerate(TESTS, start=1):
        right = right_conclusion(section, k) if reveal else None
        key = _key(section, k) if reveal else None
        rows = ''
        for i, team in enumerate(teams):
            color = WHEEL_COLORS[cfg['teams'].index(team) % len(WHEEL_COLORS)] if team in cfg['teams'] else WHEEL_COLORS[i % len(WHEEL_COLORS)]
            c = found.get(team, {}).get(k)
            mark = ('' if not (reveal and c) else '✅ ' if c['pick'] == right else '❌ ')
            pick = (f'{mark}<b>{html.escape(_choice_label(k, c["pick"]))}</b>' if c else '<span style="color:#bbb">—</span>')
            why = (f'“{html.escape(c.get("words", ""))}” <span style="color:#999;font-size:11px">· {html.escape(c.get("by", ""))}</span>'
                   if c else '')
            rows += (f'<tr style="border-top:1px solid #F0EDE8"><td style="padding:5px 10px;font-weight:800;color:{color};'
                     f'white-space:nowrap">{html.escape(team)}</td><td style="padding:5px 10px;font-size:14px">{pick}</td>'
                     f'<td style="padding:5px 10px;font-size:13px;color:#444">{why}</td></tr>')
        answer = (f'<div style="font-size:13px;color:#2E7D50;margin-top:2px">🔑 {html.escape(_choice_label(k, right))} · '
                  f'obs = {key["obs"]:.3f}, p ≈ {key["p"]:.3f}</div>' if reveal and key else '')
        body += (f'<div style="background:#fff;border:1px solid #E0DDD6;border-radius:12px;padding:10px 14px;margin-bottom:12px">'
                 f'<div style="font-size:17px;font-weight:900;color:{CHERRY}">Test {k} · {html.escape(t["question"])}</div>{answer}'
                 f'<table style="width:100%;border-collapse:collapse;margin-top:6px;table-layout:fixed">'
                 f'<colgroup><col style="width:20%"><col style="width:42%"><col style="width:38%"></colgroup>{rows}</table></div>')
    return f'<div style="font-family:system-ui,sans-serif">{head}{body}</div>'


def survey_conclusions(section, reveal=False, interval=10):
    """Instructor: every team's conclusion for every test, with their few words, live.
    reveal=True marks each one ✅ / ❌ against the answer key and shows the key (for the debrief)."""
    section = _norm_section(section)
    _folder(section, 'conclusions')
    _live(lambda: _conclusions_html(section, reveal), interval, f'Survey Showdown conclusions · class {section}',
          f'survey_showdown_{section}_conclusions{"_key" if reveal else ""}.html')
