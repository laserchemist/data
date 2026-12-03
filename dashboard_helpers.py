"""
dashboard_helpers.py
====================
Backend for instructor_dashboard.ipynb.
Place in course root alongside lab_submit.py.

All data loading, chart building, and export logic lives here.
The notebook stays clean — just configuration and widget calls.
"""

import json, os, re, glob, warnings, unicodedata, difflib
from functools import lru_cache
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import matplotlib.dates as mdates
import ipywidgets as widgets
from IPython.display import display, clear_output

# Suppress emoji/glyph font warnings
warnings.filterwarnings("ignore", message="Glyph.*missing from.*font")

# ── configuration (set in notebook, overrides these defaults) ─────────────────
SHEET_ID    = "1JTlIyJCAGE7obspq04ERJkQHOku_d8jZn1sxmIedWJU"
CREDS_PATH  = "/home/jovyan/shared/nordic-knowledge-6598a7fdb7c8.json"
LOCAL_JSON  = os.path.expanduser("~/shared-public/submissions.json")
ROSTERS_DIR = os.path.expanduser("~/data/rosters")
QUIZ_ATTEMPTS_DIR = os.path.expanduser("~/shared-public/quiz_attempts")
EMAIL_DOMAIN = "@temple.edu"   # appended to Canvas 'SIS Login ID' to match hub usernames

# Office-visit meetings, captured by the Microsoft Forms -> Power Automate
# flow into its own separate Sheet (not the submissions Sheet above).
OFFICE_VISITS_SHEET_ID = "1P8-e_bM6sOjyiJf9Q3ESnQSVPYiReGJDLU7Kcbd6ddU"

# Preferred source (since Nov 2026): meetings.json, rewritten by the Power Automate flow on every
# form submission and shared as "Anyone with the link can view". The link is a SECRET (anyone
# holding it can read student names): it is read from the MEETINGS_JSON_URL environment variable,
# or from this one-line text file, and is never printed. If neither exists, the Sheet above is used.
# Looked up in this order: env var, then the user's PRIVATE home file (anyone can create it), then an
# optional admin-managed copy next to the credentials (that folder is read-only for most users and may
# be readable by every hub user, so prefer the home file for a secret).
MEETINGS_JSON_URL_FILE = os.path.expanduser("~/.meetings_json_url")
MEETINGS_JSON_URL_SHARED_FILE = os.path.join(os.path.dirname(CREDS_PATH), "meetings_json_url.txt")


# quiz_id prefix marking Course-Assistant onboarding quizzes (CA_Quiz1_...,
# CA_Onboarding, ...). These are staff completion records, not student
# grades, so they're kept out of every student-facing submission view and
# reported separately (see load_all()'s df_ca / the CA Onboarding tab).
# Applies to BOTH sources: stemds_quiz.py attempts AND checked-notebook
# submissions (e.g. CA_Quiz1_CodingPolicies submitted via lab_submit.py).
CA_QUIZ_PREFIX = "CA_"

# Every row carries a 'kind' column: "lab" (checked-notebook submissions from
# Sheets/local JSON) or "quiz" (stemds_quiz.py attempts). Quizzes get their
# own dashboard tab. Anything submitted as a notebook but that is really a
# quiz can be listed here to force it into the Quizzes tab.
FORCE_QUIZ_IDS = {"Lab02C"}

# ── time zone ────────────────────────────────────────────────────────────────
# The hub server runs on UTC, so lab_submit.py / stemds_quiz.py timestamps are
# written in UTC (GMT). Everything is converted to DISPLAY_TZ on load so
# tables, charts and semester boundaries all read in local (Philadelphia) time.
DISPLAY_TZ = "America/New_York"
# The Student Meetings Sheet records date/time in local (Eastern) time — its
# in-person visits cluster at 1-2 PM office hours — so no conversion. Set
# True only if a future flow stamps it in UTC instead.
OFFICE_VISITS_UTC = False


def to_local(values):
    """Parse timestamps (naive = UTC, or with an explicit offset/'Z') and
    return naive datetimes in DISPLAY_TZ. Unparseable values become NaT."""
    ts = pd.to_datetime(pd.Series(values), format="mixed", utc=True, errors="coerce")
    return ts.dt.tz_convert(DISPLAY_TZ).dt.tz_localize(None)


def _localize_timestamp_col(df, mask=None, col="timestamp"):
    """Rewrite df[col] (in place) as a local-time 'YYYY-MM-DD HH:MM:SS'
    string for the rows in mask (default: all). Rows that don't parse keep
    their original text. ISO strings still sort chronologically."""
    if df.empty or col not in df.columns:
        return df
    mask = pd.Series(True, index=df.index) if mask is None else mask
    local = to_local(df.loc[mask, col]).set_axis(df.index[mask])
    ok = local.notna()
    df.loc[ok[ok].index, col] = local[ok].dt.strftime("%Y-%m-%d %H:%M:%S")
    return df


def now_local():
    """Current time in DISPLAY_TZ (the hub's own clock is UTC)."""
    return pd.Timestamp.now(tz=DISPLAY_TZ)


# ── help links (shown in the dashboard header) ───────────────────────────────
# Setup guide for instructors. The local copy is dashboard_setup_guide.html
# sitting next to this file (opened through the hub's /files/ route, so it
# works in both JupyterLab and Voila). HELP_URL is the online copy — other
# instructors can only open it once it has been shared with them.
SETUP_GUIDE_FILE = "dashboard_setup_guide.html"
HELP_URL = "https://claude.ai/artifact/9qA1TixPUYZhz3fgEcRDww"


def help_links_html():
    """HTML links to the setup guide: the copy on the hub (if present) and
    the online copy (if HELP_URL is set)."""
    from urllib.parse import quote
    links = []
    local = os.path.join(os.path.dirname(os.path.abspath(__file__)), SETUP_GUIDE_FILE)
    if os.path.exists(local):
        rel = os.path.relpath(local, os.path.expanduser("~"))
        if not rel.startswith(".."):
            prefix = os.environ.get("JUPYTERHUB_SERVICE_PREFIX", "/")
            links.append(f"<a href='{prefix.rstrip('/')}/files/{quote(rel)}' target='_blank'>"
                         f"📘 Setup guide</a>")
    if HELP_URL:
        links.append(f"<a href='{HELP_URL}' target='_blank'>"
                     f"{'online copy' if links else '📘 Setup guide (online)'}</a>")
    return " · ".join(links)


# Weekly JupyterHub hours + office visits per student, written every Monday by
# the forms repo's GitHub Action (student_activity.py). Read-only here; share
# the Sheet (Viewer) with the dashboard's service account (service_account_email()).
ACTIVITY_SHEET_ID = "1h6nc6cdT8Y0vru0pX-_dYEjWhFzZaBM05MZlSufPHrI"
ACTIVITY_TAB      = "Weekly activity"


# Semester date ranges, used to filter out prior-semester data (e.g. office
# visits from before the current term). End is exclusive; None = open-ended
# (through now). Add a new term here each semester.
SEMESTERS = {
    "Fall 2026":   ("2026-08-24", None),
    "Spring 2026": ("2026-01-12", "2026-08-24"),
}
DEFAULT_SEMESTER = "Fall 2026"


def filter_by_semester(df, ts_col, semester):
    """Keep only rows whose ts_col falls within the given semester's range.
    semester="All" (or one not in SEMESTERS) returns df unfiltered.
    Rows with an unparseable/missing timestamp are dropped when a specific
    semester is selected, since they can't be placed in any term."""
    if semester not in SEMESTERS or df.empty or ts_col not in df.columns:
        return df
    start, end = SEMESTERS[semester]
    ts = pd.to_datetime(df[ts_col], format="mixed", errors="coerce")
    mask = ts >= pd.Timestamp(start)
    if end:
        mask &= ts < pd.Timestamp(end)
    return df[mask]

# Columns kept from a raw Canvas gradebook export. Everything else — every
# score/grade column — is stripped the first time a file is processed, since
# rosters/ lives inside the shared course repo that students can read.
ROSTER_KEEP_COLS = ["Student", "SIS Login ID", "Section", "Class Time", "Instructor"]

# Roster files may be Canvas gradebook CSVs or Banner "Universal Class List"
# .xlsx files (e.g. the Honors section). An .xlsx is converted to a sanitized
# CSV beside it, and the original — which holds TUIDs, majors and grade
# columns — is MOVED here, out of the student-readable rosters/ folder.
ROSTER_ORIGINALS_DIR = os.path.expanduser("~/roster_originals")

# Files with no Section column (Banner lists) get their section from the
# filename: 'SCTC-1913-001_CRN_60679_2026_Fall.xlsx' -> 'SCTC-1913-001'.
# Override here by filename substring if needed, e.g. {"CRN_60679": "Honors"}.
ROSTER_SECTION_LABELS = {}

# Optional per-section details written into master_roster.csv. Class Time is
# the label students pick on the meetings form, so office visits can be
# checked against the right section. Anything left out is learned from the
# office-visit data. e.g.
#   {"SCTC-1913-001": {"class_time": "Honors T/R 9:30", "instructor": "Dr. Nyquist"}}
SECTION_INFO = {"004": {"class_time": "T/R 5:30 PM"},
                "005": {"class_time": "M/W 5:30 PM"},
                "007": {"class_time": "MWF 12:00 PM"}}
MASTER_ROSTER_NAME = "master_roster.csv"

# ── colours ────────────────────────────────────────────────────────────────────
BLUE   = "#5DABB5"
RED    = "#E05C5C"
CHERRY = "#9B2335"
NAVY   = "#1a3a5c"
GREEN  = "#1a6e2e"


def _find_col(df, *keywords):
    """First column whose name contains all keywords (case-insensitive).
    Used where the exact header text from an external Sheet can't be
    guaranteed (e.g. Power Automate's auto-generated column names)."""
    for col in df.columns:
        low = col.lower()
        if all(k.lower() in low for k in keywords):
            return col
    return None

# ══════════════════════════════════════════════════════════════════════════════
#  ROSTER / SECTION LOOKUP
# ══════════════════════════════════════════════════════════════════════════════

def _parse_export_timestamp(filename):
    """
    Canvas export filenames start with 'YYYY-MM-DDTHHMM_...'. Parse that so
    that when a student appears in more than one roster file (moved
    sections, re-exported gradebook, etc.), the most recently exported file
    wins. Falls back to file modification time if the filename doesn't
    match the expected pattern.
    """
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{4})", os.path.basename(filename))
    if m:
        try:
            return pd.to_datetime(m.group(1), format="%Y-%m-%dT%H%M")
        except ValueError:
            pass
    return pd.Timestamp(os.path.getmtime(filename), unit="s")


_NAME_COLS  = ("student", "student name", "name", "full name")
_LOGIN_COLS = ("sis login id", "login id", "username", "accessnet", "login", "user")


def _section_from_filename(path):
    base = os.path.basename(path)
    for key, label in ROSTER_SECTION_LABELS.items():
        if key in base:
            return label
    m = re.search(r"([A-Za-z]{2,5})[-_ ]?(\d{4})[-_ ]?(\d{3})", base)
    return f"{m.group(1).upper()}-{m.group(2)}-{m.group(3)}" if m else os.path.splitext(base)[0]


def _normalize_roster(df, path):
    """
    Map a roster table (Canvas gradebook export, Banner class list, or a
    plain name/email list) onto ROSTER_KEEP_COLS. Returns None if no name +
    login/email columns can be found. Locates the header row by content, so
    title rows above it (Banner's 'Universal Class List') are fine.
    """
    def cols_of(row):
        return [str(c).strip().lower() for c in row]

    def has_header(cols):
        return (any(c in _NAME_COLS or c in ("first name", "last name") for c in cols)
                and any(c in _LOGIN_COLS or "email" in c for c in cols))

    if not has_header(cols_of(df.columns)):
        hdr = next((i for i in range(min(15, len(df))) if has_header(cols_of(df.iloc[i]))), None)
        if hdr is None:
            return None
        df = df.iloc[hdr + 1:].set_axis([str(c).strip() for c in df.iloc[hdr]], axis=1)
    low = {str(c).strip().lower(): c for c in df.columns}

    def col(*names):
        return next((low[n] for n in names if n in low), None)

    out = pd.DataFrame(index=df.index)
    name_c = col(*_NAME_COLS)
    if name_c is not None:
        out["Student"] = df[name_c]
    elif col("first name") is not None and col("last name") is not None:
        out["Student"] = df[col("last name")].str.strip() + ", " + df[col("first name")].str.strip()
    else:
        return None

    login_c = col(*_LOGIN_COLS)
    email_c = next((c for k, c in low.items() if "email" in k), None)
    if login_c is not None:
        out["SIS Login ID"] = df[login_c]
    elif email_c is not None:
        out["SIS Login ID"] = df[email_c].str.split("@").str[0]
    else:
        return None

    sect_c = col("section")
    out["Section"] = df[sect_c] if sect_c is not None else _section_from_filename(path)
    for keep, src in (("Class Time", col("class time")), ("Instructor", col("instructor"))):
        if src is not None:
            out[keep] = df[src]

    out = out.apply(lambda c: c.astype(str).str.strip()).replace({"nan": "", "None": ""})
    bad = (out["Student"].str.lower().isin(["", "points possible", "student, test", "test student"])
           | (out["SIS Login ID"] == ""))
    return out[~bad].reset_index(drop=True)


def sanitize_roster_file(path):
    """
    Strip a roster file down to ROSTER_KEEP_COLS. Rosters live in the shared
    course repo (readable by every hub user), so a raw export sitting there
    would leak grades / TUIDs — this must run before a file is left on disk.

      .csv  -> rewritten in place
      .xlsx -> sanitized <name>.csv written beside it; original moved to
               ROSTER_ORIGINALS_DIR (it holds TUIDs and grade columns)

    Returns False if already clean, True if a CSV was rewritten,
    "converted" for an xlsx, or "moved (unreadable)" if an xlsx couldn't be
    parsed (moved out anyway, so it doesn't leak).
    """
    if path.lower().endswith((".xlsx", ".xls")):
        os.makedirs(ROSTER_ORIGINALS_DIR, exist_ok=True)
        dest = os.path.join(ROSTER_ORIGINALS_DIR, os.path.basename(path))
        if os.path.exists(dest):
            stem, ext = os.path.splitext(dest)
            dest = f"{stem}_{pd.Timestamp.now():%Y%m%d%H%M%S}{ext}"
        out = None
        for sheet in pd.read_excel(path, sheet_name=None, header=None, dtype=str).values():
            out = _normalize_roster(sheet, path)
            if out is not None and not out.empty:
                break
        if out is None or out.empty:
            os.replace(path, dest)
            return "moved (unreadable)"
        out.to_csv(os.path.splitext(path)[0] + ".csv", index=False)
        os.replace(path, dest)
        return "converted"

    df = pd.read_csv(path, dtype=str)
    if set(df.columns) <= set(ROSTER_KEEP_COLS):
        return False   # already sanitized
    out = _normalize_roster(df, path)
    if out is None:    # unrecognized layout: fall back to keeping known columns only
        out = df[[c for c in ROSTER_KEEP_COLS if c in df.columns]]
    out.to_csv(path, index=False)
    return True


def sanitize_all_rosters(rosters_dir=None):
    """Sanitize every .xlsx/.xls/.csv in rosters_dir (spreadsheets first, so
    their converted CSVs are picked up). Returns [(filename, result)]."""
    rosters_dir = rosters_dir or ROSTERS_DIR
    paths = (glob.glob(os.path.join(rosters_dir, "*.xlsx"))
             + glob.glob(os.path.join(rosters_dir, "*.xls"))
             + glob.glob(os.path.join(rosters_dir, "*.csv")))
    results = []
    for path in paths:
        if os.path.basename(path).startswith(("~$", ".")):
            continue   # Excel lock files / hidden files
        try:
            results.append((os.path.basename(path), sanitize_roster_file(path)))
        except Exception as e:
            results.append((os.path.basename(path), f"error: {e}"))
    return results


ROSTER_COLS = ["user", "name", "section", "class_time", "instructor", "as_of", "source_file"]


def load_roster(rosters_dir=None):
    """
    Sanitize and merge all roster files in rosters_dir into one
    user -> section lookup. If a student (by hub username) appears in
    multiple files, the file with the latest export timestamp wins.

    Returns (df_roster, messages). df_roster columns: ROSTER_COLS.
    """
    rosters_dir = rosters_dir or ROSTERS_DIR
    messages = []

    if not os.path.isdir(rosters_dir):
        messages.append(f"–  Rosters folder not found: {rosters_dir}")
        return pd.DataFrame(columns=ROSTER_COLS), messages

    results = sanitize_all_rosters(rosters_dir)
    n_stripped = sum(1 for _, r in results if r is True)
    if results:
        messages.append(f"🧹 Sanitized {n_stripped}/{len(results)} roster file(s) "
                        f"(stripped grade columns)")
    for fname, r in results:
        if r == "converted":
            messages.append(f"🧹 {fname} → sanitized CSV; original (TUIDs, grades) moved to "
                            f"{ROSTER_ORIGINALS_DIR}")
        elif isinstance(r, str):
            messages.append(f"⚠️  {fname}: {r}")

    rows = []
    for path in glob.glob(os.path.join(rosters_dir, "*.csv")):
        try:
            df = pd.read_csv(path, dtype=str).fillna("")
        except Exception as e:
            messages.append(f"❌ Could not read {os.path.basename(path)}: {e}")
            continue
        if "SIS Login ID" not in df.columns:
            messages.append(f"⚠️  {os.path.basename(path)} has no 'SIS Login ID' column — skipped")
            continue

        as_of = _parse_export_timestamp(path)
        for _, r in df.iterrows():
            login = str(r.get("SIS Login ID", "")).strip()
            if not login or login.lower() == "nan":
                continue
            rows.append({
                "user":        f"{login}{EMAIL_DOMAIN}",
                "name":        str(r.get("Student", "")).strip(),
                "section":     str(r.get("Section", "")).replace("Section: ", "").strip(),
                "class_time":  str(r.get("Class Time", "")).strip(),
                "instructor":  str(r.get("Instructor", "")).strip(),
                "as_of":       as_of,
                "source_file": os.path.basename(path),
            })

    if not rows:
        messages.append(f"–  No usable roster rows found in {rosters_dir}")
        return pd.DataFrame(columns=ROSTER_COLS), messages

    df_roster = pd.DataFrame(rows, columns=ROSTER_COLS)
    df_roster = (df_roster.sort_values("as_of")
                          .drop_duplicates(subset="user", keep="last")
                          .reset_index(drop=True))

    n_sections = df_roster["section"].nunique()
    messages.append(f"✅ Roster: {len(df_roster)} student(s) across {n_sections} section(s)")
    return df_roster, messages


# ══════════════════════════════════════════════════════════════════════════════
#  QUIZ RESULTS (stemds_quiz.py's ~/shared-public/quiz_attempts/*_state.json)
# ══════════════════════════════════════════════════════════════════════════════

def _is_correct(item):
    """True/False/None for one per-question record in a quiz state file."""
    if isinstance(item, dict):
        for k in ("correct", "is_correct", "graded_correct"):
            if k in item and item[k] is not None:
                return bool(item[k])
        for k in ("points", "earned", "score"):
            if isinstance(item.get(k), (int, float)):
                return item[k] > 0
    if isinstance(item, bool):
        return item
    return None


def _is_answered(item):
    if isinstance(item, dict):
        for k in ("answer", "response", "selected", "value"):
            if k in item:
                return item[k] not in (None, "", [], {})
        return _is_correct(item) is not None
    return item not in (None, "", [], {})


def _quiz_progress(rec):
    """
    Score-so-far for a quiz state record, submitted or not. Uses the saved
    'score' when present; otherwise tallies per-question results from
    whichever of answers/responses/results/questions/graded the file keeps.
    Returns (correct, answered) — answered is None when it can't be told.
    """
    for key in ("results", "graded", "answers", "responses", "questions"):
        items = rec.get(key)
        if isinstance(items, dict):
            items = list(items.values())
        if isinstance(items, list) and items:
            flags = [_is_correct(i) for i in items]
            if any(f is not None for f in flags):
                answered = sum(1 for i in items if _is_answered(i))
                correct  = sum(1 for f in flags if f)
                saved = rec.get("score")
                return (saved if isinstance(saved, (int, float)) else correct), answered
    for key in ("score", "current_score", "correct_count", "n_correct"):
        if isinstance(rec.get(key), (int, float)):
            return rec[key], rec.get("answered")
    return 0, rec.get("answered")


def _quiz_expiry(rec):
    """Expiry time (naive, DISPLAY_TZ) for an attempt, or NaT if the file
    doesn't record one. Accepts an explicit expires_at/deadline, or a start
    time plus a time limit in minutes."""
    for k in ("expires_at", "expiry", "deadline", "end_time", "ends_at"):
        if rec.get(k):
            return to_local([rec[k]]).iloc[0]
    start = rec.get("started_at") or rec.get("start_time")
    limit = next((rec[k] for k in ("time_limit_min", "time_limit", "duration_min",
                                   "duration") if isinstance(rec.get(k), (int, float))), None)
    if start and limit:
        return to_local([start]).iloc[0] + pd.Timedelta(minutes=limit)
    return pd.NaT


def load_quiz_scores(attempts_dir=None, require_submitted=True):
    """
    Read every *_state.json written by stemds_quiz.py's open_quiz() and turn
    it into rows with the same shape as a lab submission, so quizzes flow
    through every existing filter/chart/export for free. Each quiz_id
    becomes its own 'lab' value (e.g. "Lab02C") in the resulting rows.

    require_submitted=True (default) returns only finalized attempts — the
    existing behavior for student grading, where an in-progress attempt
    isn't "the" grade yet. Pass False to also include in-progress attempts
    (each row's 'submitted' column says which) — used for the CA
    Onboarding view, where an instructor needs to see who's started but
    not finished, not just who's done.

    Returns (df_quiz, messages). df_quiz columns match submission rows,
    plus 'submitted':
        lab, name, user, timestamp, score_pct, correct, total, notebook,
        answers, submitted
    """
    attempts_dir = attempts_dir or QUIZ_ATTEMPTS_DIR
    messages = []
    cols = ["lab", "name", "user", "timestamp", "score_pct", "correct", "total",
            "notebook", "answers", "submitted", "kind", "source",
            "answered", "expires_at"]

    if not os.path.isdir(attempts_dir):
        messages.append(f"–  Quiz attempts folder not found: {attempts_dir}")
        return pd.DataFrame(columns=cols), messages

    rows = []
    n_unsubmitted = 0
    for path in glob.glob(os.path.join(attempts_dir, "*_state.json")):
        try:
            with open(path) as f:
                rec = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue   # corrupted/partial file — skip rather than crash

        submitted       = bool(rec.get("submitted"))
        score, answered = _quiz_progress(rec)   # live score, even mid-attempt
        total           = rec.get("total") or 0

        if not submitted:
            n_unsubmitted += 1
            if require_submitted:
                continue   # only count finalized attempts as "the" grade

        rows.append({
            "lab":        rec.get("quiz_id", "UnknownQuiz"),
            "name":       rec.get("name", ""),
            "user":       rec.get("user", ""),
            "timestamp":  (rec.get("submitted_at") or rec.get("updated_at")
                           or rec.get("last_saved") or rec.get("timestamp", "")),
            "score_pct":  round(100 * score / total, 1) if total else 0.0,
            "correct":    score,
            "total":      total,
            "notebook":   "(quiz)",
            "answers":    {},
            "submitted":  submitted,
            "kind":       "quiz",
            "source":     "quiz attempt",
            "answered":   answered,
            "expires_at": _quiz_expiry(rec),
        })

    n_submitted_rows = sum(1 for r in rows if r["submitted"])
    if n_unsubmitted:
        note = " — not counted" if require_submitted else " (included, marked in-progress)"
        messages.append(f"ℹ️  {n_unsubmitted} quiz attempt(s) in progress but not yet "
                        f"submitted{note}")
    if rows:
        messages.append(f"✅ Quizzes: {n_submitted_rows} submitted attempt(s)"
                        + (f", {len(rows)-n_submitted_rows} in-progress" if not require_submitted else "")
                        + f" across {len({r['lab'] for r in rows})} quiz(zes)")
    else:
        messages.append(f"–  No quiz attempts found in {attempts_dir}")

    df_quiz = pd.DataFrame(rows, columns=cols)
    _localize_timestamp_col(df_quiz)          # UTC -> DISPLAY_TZ
    return df_quiz, messages


def attempt_status(df):
    """Status label per attempt: submitted, in progress, or expired without
    being submitted (only knowable when the state file records a limit)."""
    now = now_local().tz_localize(None)
    exp = pd.to_datetime(df.get("expires_at"), errors="coerce") \
        if "expires_at" in df.columns else pd.Series(pd.NaT, index=df.index)
    sub = df["submitted"].fillna(True).astype(bool)
    return pd.Series(
        ["✅ Submitted" if s else ("⌛ Expired (not submitted)" if pd.notna(e) and e < now
                                  else "⏳ In progress")
         for s, e in zip(sub, exp)], index=df.index)


# ══════════════════════════════════════════════════════════════════════════════
#  OFFICE VISITS (Student Meetings Google Sheet -> fuzzy-matched to Canvas roster)
# ══════════════════════════════════════════════════════════════════════════════
# The meetings Sheet has only first/last name + the class-time label the
# student picked ("T/R 9:30 AM"), not an email, so each visit is matched to
# the Canvas roster by name, with the section as an identity cross-check.
# Every visit gets: user (hub email), roster_name, roster_section,
# match_score (0-100), match_quality, match_note.

# Expected Sheet columns, used when the header row can't be found.
OFFICE_VISIT_COLUMNS = ["date", "time", "Student First Name", "Student Last Name",
                        "Course Section", "Meeting person", "Meeting Type", "Topic",
                        "rating", "__PowerAppsId__"]

# Class-time label in the Sheet -> Canvas 'Section' value. Optional: anything
# left out is learned automatically from visits whose name matches exactly
# (see infer_section_map). Fill in to pin a label down, e.g.
#   {"T/R 9:30 AM": "001", "Honors T/R 9:30": "701"}
OFFICE_SECTION_MAP = {"T/R 5:30 PM": "004", "M/W 5:30 PM": "005",
                      "MWF 12:00 PM": "007"}

# Scores at/above MATCH_HIGH are trusted; MATCH_ACCEPT..MATCH_HIGH are
# attached but flagged "review"; below MATCH_ACCEPT no student is attached.
MATCH_HIGH   = 90
MATCH_ACCEPT = 75

# Manual fixes for names the fuzzy match can't resolve. Lives in a SUBFOLDER
# of rosters/ — sanitize_all_rosters() strips any *.csv directly in rosters/
# down to Student/SIS Login ID/Section. Columns:
#   first, last, sis_login_id        (sis_login_id blank = "not a student")
VISIT_OVERRIDES_CSV = os.path.join(ROSTERS_DIR, "overrides", "visit_name_overrides.csv")

# Sheet rows whose name matches this are dropped (form tests).
TEST_NAME_PATTERN = r"\btest\b"


def service_account_email(creds_path=None):
    """The address to share a Google Sheet with (as Viewer) so the
    dashboard can read it."""
    with open(creds_path or CREDS_PATH) as f:
        return json.load(f).get("client_email")


def _norm_name(s):
    """Lowercase ASCII; accents/apostrophes removed; '-' and '/' kept as
    separators. 'A’Lanna' -> 'alanna', 'Zoë' -> 'zoe'."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    s = re.sub(r"['`]", "", s.lower())
    s = re.sub(r"[^a-z/\- ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _name_tokens(s):
    return [t for t in re.split(r"[\s/\-]+", _norm_name(s)) if t]


def _split_roster_name(name):
    """Canvas exports 'Last, First Middle' (sortable name); fall back to
    'First ... Last' if there's no comma."""
    name = str(name).strip()
    if "," in name:
        last, first = name.split(",", 1)
    else:
        parts = name.split()
        first, last = " ".join(parts[:-1]), (parts[-1] if parts else "")
    return first.strip(), last.strip()


@lru_cache(maxsize=None)
def _part_score(sheet_part, roster_part):
    """0-1 similarity of one name part (first OR last). Handles alternates
    typed with '/' ('Zhiling / Lucas'), hyphenated/compound names (matches
    any piece), middle names on the roster, short forms ('Alex'/'Alexis'),
    and typos (difflib ratio)."""
    r_full = _norm_name(roster_part).replace("-", " ")
    r_toks = set(_name_tokens(roster_part))
    if not r_full:
        return 0.0
    best = 0.0
    for alt in _norm_name(sheet_part).split("/"):
        a_full = alt.replace("-", " ").strip()
        a_toks = set(_name_tokens(alt))
        if not a_full:
            continue
        if a_full.replace(" ", "") == r_full.replace(" ", ""):
            return 1.0
        best = max(best, difflib.SequenceMatcher(
            None, a_full.replace(" ", ""), r_full.replace(" ", "")).ratio())
        if a_toks & r_toks:
            best = max(best, 0.92)                 # shared piece / middle name
        for at in a_toks:
            for rt in r_toks:
                if min(len(at), len(rt)) >= 3 and (rt.startswith(at) or at.startswith(rt)):
                    best = max(best, 0.85)         # short form
                best = max(best, 0.95 * difflib.SequenceMatcher(None, at, rt).ratio())
    return best


def _name_score(first, last, r_first, r_last):
    """0-100. Last name weighted a bit more (fewer nicknames); also tries
    first/last swapped, at a small discount."""
    straight = 0.45 * _part_score(first, r_first) + 0.55 * _part_score(last, r_last)
    swapped  = 0.45 * _part_score(first, r_last) + 0.55 * _part_score(last, r_first)
    return round(100 * max(straight, 0.95 * swapped), 1)


def _load_visit_overrides(path=None):
    path = path or VISIT_OVERRIDES_CSV
    if not os.path.exists(path):
        return {}
    df = pd.read_csv(path, dtype=str).fillna("")
    return {(_norm_name(r["first"]), _norm_name(r["last"])): r["sis_login_id"].strip()
            for _, r in df.iterrows()}


def infer_section_map(visits, roster):
    """Learn class-time label -> Canvas section from visits whose full name
    matches exactly one roster student. A label is mapped once >=2 such
    visits agree at least 70% of the time. OFFICE_SECTION_MAP overrides."""
    key = roster["_first"].map(_norm_name) + "|" + roster["_last"].map(_norm_name)
    uniq = key.value_counts()
    lookup = dict(zip(key[key.map(uniq) == 1], roster.loc[key.map(uniq) == 1, "section"]))
    pairs = []
    for _, v in visits.iterrows():
        sec = lookup.get(_norm_name(v["_first"]) + "|" + _norm_name(v["_last"]))
        if sec is not None and v["_label"]:
            pairs.append((v["_label"], sec))
    learned = {}
    if pairs:
        ct = pd.DataFrame(pairs, columns=["label", "section"]).value_counts()
        for label, grp in ct.groupby(level=0):
            top_sec, n = grp.idxmax()[1], grp.max()
            if n >= 2 and n / grp.sum() >= 0.7:
                learned[label] = top_sec
    # A 'Class Time' column (master_roster.csv) pins label -> section exactly
    from_roster = {}
    if "class_time" in roster.columns:
        ct = roster[roster["class_time"].astype(str).str.strip() != ""]
        for label, secs in ct.groupby("class_time")["section"]:
            if secs.nunique() == 1:
                from_roster[label] = secs.iloc[0]
    return {**learned, **from_roster, **OFFICE_SECTION_MAP}


def match_visits_to_roster(df, df_roster, first_col, last_col, label_col=None,
                           overrides_path=None):
    """
    Add roster identity + match-quality columns to the visits frame:
      user, roster_name, roster_section, match_score, match_quality, match_note
    match_quality is one of:
      exact   - same name (after normalizing), only one such student, section agrees
      manual  - from the overrides CSV
      high    - score >= MATCH_HIGH and not ambiguous
      review  - attached, but check it (MATCH_ACCEPT <= score < MATCH_HIGH,
                section mismatch, or two students nearly tied)
      none    - no roster student close enough; user left blank
    """
    out_cols = ["user", "roster_name", "roster_section", "match_score",
                "match_quality", "match_note"]
    df = df.copy()
    for c in out_cols:
        df[c] = None
    if df_roster.empty:
        df["match_quality"], df["match_score"] = "none", 0.0
        df["match_note"] = "no roster loaded"
        return df, {}

    roster = df_roster.copy()
    roster[["_first", "_last"]] = roster["name"].apply(
        lambda n: pd.Series(_split_roster_name(n)))
    by_login = {u.replace(EMAIL_DOMAIN, "").lower(): i for i, u in roster["user"].items()}

    df["_first"] = df[first_col].astype(str).str.strip()
    df["_last"]  = df[last_col].astype(str).str.strip()
    df["_label"] = df[label_col].astype(str).str.strip() if label_col else ""
    sect_map  = infer_section_map(df, roster)
    overrides = _load_visit_overrides(overrides_path)

    # Score each distinct (first, last, label) once — repeat visitors are common
    results = {}
    for key in df[["_first", "_last", "_label"]].drop_duplicates().itertuples(index=False):
        first, last, label = key
        ov = overrides.get((_norm_name(first), _norm_name(last)))
        if ov is not None:
            i = by_login.get(ov.lower())
            results[key] = ((roster.loc[i, "user"], roster.loc[i, "name"],
                             roster.loc[i, "section"], 100.0, "manual", "overrides CSV")
                            if i is not None else
                            (None, None, None, 0.0, "none",
                             "overrides CSV: not a student" if not ov else
                             f"overrides CSV: {ov} not in roster"))
            continue

        scores = roster.apply(lambda r: _name_score(first, last, r["_first"], r["_last"]),
                              axis=1).sort_values(ascending=False)
        exp_sec = sect_map.get(label)
        # Section agreement nudges the ranking (+3 / -8) without overriding a clear name match
        adj = scores + roster.loc[scores.index, "section"].map(
            lambda s: 0 if exp_sec is None else (3 if s == exp_sec else -8))
        adj = adj.sort_values(ascending=False)
        i_best, raw = adj.index[0], float(scores[adj.index[0]])
        runner = float(adj.iloc[1]) if len(adj) > 1 else -1
        sec = roster.loc[i_best, "section"]

        notes = []
        if exp_sec is None:
            notes.append(f"section not checked ('{label}' not mapped)" if label else "no section given")
        elif sec == exp_sec:
            notes.append("section ✓")
        else:
            notes.append(f"section ✗ (form '{label}' ≈ {exp_sec}, roster {sec})")
        ambiguous = adj.iloc[0] - runner < 3
        if ambiguous:
            notes.append(f"near-tie with {roster.loc[adj.index[1], 'name']}")

        if raw < MATCH_ACCEPT:
            results[key] = (None, None, None, raw, "none",
                            f"closest: {roster.loc[i_best, 'name']} ({raw:.0f}) — "
                            "not a student, a nickname, or roster not loaded?")
            continue
        if raw == 100 and not ambiguous and exp_sec in (None, sec):
            quality = "exact"
        elif raw >= MATCH_HIGH and not ambiguous and exp_sec in (None, sec):
            quality = "high"
        else:
            quality = "review"
        results[key] = (roster.loc[i_best, "user"], roster.loc[i_best, "name"], sec,
                        raw, quality, "; ".join(notes))

    keys = list(zip(df["_first"], df["_last"], df["_label"]))
    df[out_cols] = pd.DataFrame([results[k] for k in keys], index=df.index, columns=out_cols)
    df["match_score"] = df["match_score"].astype(float)
    return df.drop(columns=["_first", "_last", "_label"]), sect_map


def _frame_from_values(values):
    """
    Build a DataFrame from a Sheet's raw cell grid. The header row is located
    by content rather than assumed to be row 1 — sorting the Sheet with the
    header included (e.g. by 'Meeting person') moves it into the middle,
    which makes gspread's get_all_records() mis-read every column.
    """
    def is_header(row):
        low = [str(c).strip().lower() for c in row]
        return "date" in low and any("first" in c and "name" in c for c in low)

    hdr_i = next((i for i, r in enumerate(values) if is_header(r)), None)
    header = (list(values[hdr_i]) if hdr_i is not None else list(OFFICE_VISIT_COLUMNS))
    header = [h.strip() or f"col{j}" for j, h in enumerate(header)]
    rows = [list(r) + [""] * (len(header) - len(r))
            for i, r in enumerate(values) if i != hdr_i and any(str(c).strip() for c in r)]
    return pd.DataFrame([r[:len(header)] for r in rows], columns=header), hdr_i


def _meetings_json_url():
    url = (os.getenv("MEETINGS_JSON_URL") or "").strip()
    for path in (MEETINGS_JSON_URL_FILE, MEETINGS_JSON_URL_SHARED_FILE):
        if not url and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                url = f.read().strip()
    return url


MEETINGS_JSON_CACHE = os.path.expanduser("~/.meetings_json_cache")
_JSON_STATUS = ""
_BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/124.0 Safari/537.36")


def _download_json_with_retries(url, tries=3):
    """GET the share link (cookie-aware, retried on throttling/5xx). Returns (parsed, raw_bytes).
    Errors name the HTTP status but never the link."""
    import http.cookiejar, urllib.request, urllib.error, time
    last = "unknown error"
    for attempt in range(tries):
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        opener.addheaders = [("User-Agent", _BROWSER_UA), ("Accept", "application/json,text/plain,*/*")]
        retry = True
        try:
            with opener.open(url, timeout=90) as r:
                raw = r.read()
            return json.loads(raw.decode("utf-8-sig")), raw
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            retry = e.code in (429, 500, 502, 503, 504)
        except ValueError:
            last, retry = "not JSON (sign-in page, or the file is empty)", False
        except Exception as e:
            last = type(e).__name__
        if not retry or attempt == tries - 1:
            break
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(last) from None


def _values_from_meetings_json(url):
    """Download meetings.json and return it as a cell grid (header row + rows), like a Sheet."""
    import http.cookiejar, urllib.request
    from datetime import datetime, timedelta
    if re.search(r"(sharepoint\.com|1drv\.ms|onedrive\.live\.com)", url, re.I) and "download=1" not in url:
        url += ("&" if "?" in url else "?") + "download=1"
    global _JSON_STATUS
    try:
        obj, raw = _download_json_with_retries(url)
        try:                                   # keep the last good copy (private) for hiccups
            fd = os.open(MEETINGS_JSON_CACHE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
        except OSError:
            pass
        _JSON_STATUS = ""
    except RuntimeError as e:
        if os.path.exists(MEETINGS_JSON_CACHE):
            when = datetime.fromtimestamp(os.path.getmtime(MEETINGS_JSON_CACHE)).strftime("%b %d %I:%M %p")
            with open(MEETINGS_JSON_CACHE, "rb") as f:
                obj = json.loads(f.read().decode("utf-8-sig"))
            _JSON_STATUS = (f"⚠️  meetings.json could not be read ({e}) — showing the last good copy "
                            f"saved {when}. Refresh again; if it keeps failing, check the share link.")
        else:
            raise RuntimeError(f"meetings.json could not be read ({e}) - check the share link is "
                               "'Anyone with the link can view'") from None
    if isinstance(obj, dict):
        obj = obj.get("value", obj.get("rows", []))
    if not isinstance(obj, list):
        raise RuntimeError("meetings.json must be a list of rows")
    df = pd.DataFrame(obj)
    if df.empty:
        return [list(OFFICE_VISIT_COLUMNS[:9])]
    df = df[[c for c in df.columns if not str(c).startswith(("@", "ItemInternalId"))]]
    df.columns = [str(c).replace("_x0020_", " ").strip() for c in df.columns]
    if df.columns.duplicated().any():     # same field spelled two ways -> merge, keep non-empty
        df = df.replace("", pd.NA).T.groupby(level=0, sort=False).first().T
    df = df.fillna("").astype(str)

    def _date(v):                         # Excel serial numbers / ISO -> MM/DD/YYYY
        v = v.strip()
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", v)
        if m:
            return f"{m[2]}/{m[3]}/{m[1]}"
        if re.match(r"^\d+(\.\d+)?$", v) and 30000 < float(v) < 70000:
            return (datetime(1899, 12, 30) + timedelta(days=int(float(v)))).strftime("%m/%d/%Y")
        return v
    for c in df.columns:
        if c.lower() == "date":
            df[c] = df[c].map(_date)
    return [list(df.columns)] + df.values.tolist()


def load_office_visits(sheet_id=None, creds_path=None, rosters_dir=None, csv_path=None):
    """
    Load the Student Meetings Sheet (or a CSV export of it, via csv_path),
    parse date/time, and fuzzy-match each visit to a Canvas roster student.

    Returns (df_visits, messages). df_visits gains: student_name,
    timestamp_dt, section (the class-time label the student picked), plus
    the match columns from match_visits_to_roster().
    """
    sheet_id   = sheet_id   or OFFICE_VISITS_SHEET_ID
    creds_path = creds_path or CREDS_PATH
    messages = []

    try:
        if csv_path:
            import csv
            with open(csv_path, newline="", encoding="utf-8-sig") as f:
                values = list(csv.reader(f))
        else:
            json_url = _meetings_json_url()
            if json_url:
                values = _values_from_meetings_json(json_url)
                messages.append("ℹ️  Office visits source: meetings.json (Power Automate)")
                if _JSON_STATUS:
                    messages.append(_JSON_STATUS)
            else:
                import gspread
                gc = gspread.service_account(filename=creds_path)
                values = gc.open_by_key(sheet_id).sheet1.get_all_values()
    except FileNotFoundError as e:
        messages.append(f"❌ Office visits: file not found ({e.filename})")
        return pd.DataFrame(), messages
    except Exception as e:
        hint = ""
        if "PermissionError" in type(e).__name__ or "403" in str(e):
            try:
                hint = f" — share the Sheet (Viewer) with {service_account_email(creds_path)}"
            except Exception:
                pass
        messages.append(f"❌ Office visits Sheet: {type(e).__name__}: {e}{hint}")
        return pd.DataFrame(), messages

    df, hdr_i = _frame_from_values(values)
    if hdr_i not in (None, 0):
        messages.append(f"ℹ️  Office visits: header found on row {hdr_i+1}, not row 1 "
                        f"(Sheet was probably sorted with the header included) — handled")
    if df.empty:
        messages.append("–  Office visits: Sheet is empty")
        return df, messages

    date_col  = _find_col(df, "date")
    time_col  = _find_col(df, "time")
    first_col = _find_col(df, "first", "name")
    last_col  = _find_col(df, "last", "name")
    sect_col  = _find_col(df, "section")
    if not (first_col and last_col):
        messages.append(f"❌ Office visits: no first/last name columns in {list(df.columns)}")
        return pd.DataFrame(), messages

    # Drop form tests ("Test jonathan Smith")
    is_test = (df[first_col] + " " + df[last_col]).str.contains(
        TEST_NAME_PATTERN, case=False, regex=True)
    if is_test.any():
        messages.append(f"ℹ️  Office visits: dropped {int(is_test.sum())} test row(s)")
    df = df[~is_test].reset_index(drop=True)

    df["student_name"] = (df[first_col].str.strip() + " " + df[last_col].str.strip())

    if date_col and time_col:
        df["timestamp_dt"] = pd.to_datetime(df[date_col] + " " + df[time_col],
                                            format="mixed", errors="coerce")
    elif date_col:
        df["timestamp_dt"] = pd.to_datetime(df[date_col], format="mixed", errors="coerce")
    else:
        df["timestamp_dt"] = pd.NaT
    if OFFICE_VISITS_UTC and df["timestamp_dt"].notna().any():
        df["timestamp_dt"] = to_local(df["timestamp_dt"]).values

    df["section"] = (df[sect_col].str.strip().replace("", "Unknown")
                     if sect_col else "Unknown")

    df_roster, _ = load_roster(rosters_dir)
    df, sect_map = match_visits_to_roster(df, df_roster, first_col, last_col, sect_col)

    q = df["match_quality"].value_counts()
    messages.append(f"✅ Office visits: {len(df)} record(s) — matched to roster: "
                    + ", ".join(f"{q.get(k, 0)} {k}" for k in
                                ["exact", "manual", "high", "review", "none"]))
    if sect_col:
        unmapped = sorted(set(df["section"]) - set(sect_map) - {"Unknown"})
        if unmapped:
            n = int(df["section"].isin(unmapped).sum())
            messages.append(f"ℹ️  {n} visit(s) with class time {unmapped} matched by name only "
                            f"(too few exact matches yet to learn their Canvas section). To add "
                            f"the section check, set them in OFFICE_SECTION_MAP, e.g. "
                            f"{{'{unmapped[0]}': '<Canvas section>'}}")
    return df, messages


# ══════════════════════════════════════════════════════════════════════════════
#  DATA LOADING
# ══════════════════════════════════════════════════════════════════════════════

def load_all(sheet_id=None, creds_path=None, local_json=None, rosters_dir=None,
             attempts_dir=None):
    """
    Load submissions from Google Sheets and/or local JSON plus stemds_quiz.py
    attempts, then join in section from the roster CSVs.

    Returns a tuple (df_all, df_latest, df_ca, df_quiz_status, messages):
      df_all         every student submission; 'kind' column is "lab" or "quiz"
      df_latest      one row per student + lab/quiz (most recent submission)
      df_ca          Course-Assistant onboarding (every CA_* item, from notebook
                     submissions AND quiz attempts, in-progress included)
      df_quiz_status every student quiz attempt, submitted AND in-progress,
                     for the Quizzes tab's completion summary
    """
    sheet_id     = sheet_id     or SHEET_ID
    creds_path   = creds_path   or CREDS_PATH
    local_json   = local_json   or LOCAL_JSON
    rosters_dir  = rosters_dir  or ROSTERS_DIR
    attempts_dir = attempts_dir or QUIZ_ATTEMPTS_DIR

    records  = []
    messages = []

    def _as_lab(recs):
        """Tag checked-notebook submissions so they can be told apart from
        quiz attempts even when the two share an id (e.g. 'Lab02C')."""
        return [{**r, "kind": "lab", "source": "notebook", "submitted": True}
                for r in recs if isinstance(r, dict)]

    # Google Sheets — primary
    try:
        import gspread
        gc   = gspread.service_account(filename=creds_path)
        ws   = gc.open_by_key(sheet_id).sheet1
        rows = ws.get_all_records()
        records.extend(_as_lab(rows))
        messages.append(f"✅ Google Sheets: {len(rows)} record(s)")
    except FileNotFoundError:
        messages.append(f"❌ Credentials not found: {creds_path}")
    except Exception as e:
        messages.append(f"❌ Google Sheets: {e}")

    # Local JSON fallback
    if os.path.exists(local_json):
        try:
            with open(local_json) as f:
                data = json.load(f)
            local_records = data if isinstance(data, list) else [data]
            records.extend(_as_lab(local_records))
            messages.append(f"✅ Local JSON: {len(local_records)} record(s)")
        except Exception as e:
            messages.append(f"❌ Local JSON: {e}")
    else:
        messages.append(f"–  Local JSON not found: {local_json}")

    # Quiz results (stemds_quiz.py) — loaded WITHOUT the submitted-only filter
    # so in-progress attempts can be shown on the Quizzes and CA tabs; only
    # submitted attempts are merged into the scored student rows.
    df_quiz_raw, quiz_messages = load_quiz_scores(attempts_dir, require_submitted=False)
    messages.extend(quiz_messages)
    df_quiz_status = pd.DataFrame()
    ca_parts = []
    if not df_quiz_raw.empty:
        is_ca = df_quiz_raw["lab"].astype(str).str.startswith(CA_QUIZ_PREFIX)
        ca_parts.append(df_quiz_raw[is_ca])
        df_quiz_status = df_quiz_raw[~is_ca].reset_index(drop=True)
        df_quiz = df_quiz_status[df_quiz_status["submitted"] == True]
        if not df_quiz.empty:
            records.extend(df_quiz.to_dict("records"))

    if not records:
        df_ca = (pd.concat(ca_parts, ignore_index=True) if ca_parts else pd.DataFrame())
        return pd.DataFrame(), pd.DataFrame(), df_ca, df_quiz_status, messages

    df = pd.json_normalize(records).drop_duplicates()
    df["kind"] = df["kind"].fillna("lab")
    # Quiz rows were converted to local time in load_quiz_scores(); convert
    # the notebook submissions here (and only here, so nothing shifts twice).
    _localize_timestamp_col(df, mask=(df["source"] == "notebook"))
    df.loc[df["lab"].astype(str).isin(FORCE_QUIZ_IDS), "kind"] = "quiz"

    # Course-Assistant items can also arrive as checked-notebook submissions
    # (CA_Quiz1_CodingPolicies, CA_Quiz2_StatsTeaching, ...) — pull those out
    # of the student rows too, so every CA_* item lives only in df_ca.
    is_ca = df["lab"].astype(str).str.startswith(CA_QUIZ_PREFIX)
    ca_parts.append(df[is_ca])
    df = df[~is_ca].reset_index(drop=True)
    ca_parts = [p for p in ca_parts if not p.empty]
    df_ca = pd.concat(ca_parts, ignore_index=True) if ca_parts else pd.DataFrame()
    if not df_ca.empty:
        n_done = int(df_ca["submitted"].astype(bool).sum())
        messages.append(f"ℹ️  {len(df_ca)} Course Assistant onboarding record(s) kept "
                        f"separate ({n_done} submitted, {len(df_ca)-n_done} in progress) "
                        f"— see CA Onboarding tab")

    if df.empty:
        return df, df.copy(), df_ca, df_quiz_status, messages

    # Coerce types
    if "score_pct" in df.columns:
        df["score_pct"] = pd.to_numeric(df["score_pct"], errors="coerce").fillna(0)
    if "timestamp" in df.columns:
        # format="mixed": pandas infers one format from the first value and
        # applies it to the whole column, silently turning any row in a
        # different (but still valid) format into NaT — a real risk here
        # since timestamps come from Sheets, local JSON, and quiz state
        # files, which don't all necessarily write the same string format.
        df["timestamp_dt"] = pd.to_datetime(df["timestamp"], format="mixed", errors="coerce")

    # 'kind' is part of the key so a quiz and a lab that happen to share an
    # id never overwrite each other's "latest" row.
    df_latest = (df.sort_values("timestamp")
                   .drop_duplicates(subset=["user", "lab", "kind"], keep="last")
                   .reset_index(drop=True))

    labs    = sorted(df.loc[df["kind"] == "lab",  "lab"].dropna().astype(str).unique())
    quizzes = sorted(df.loc[df["kind"] == "quiz", "lab"].dropna().astype(str).unique())
    messages.append(f"\n{len(df)} total submission(s) | "
                    f"{len(df_latest)} unique student-item pair(s)")
    messages.append(f"Labs: {labs}")
    messages.append(f"Quizzes: {quizzes}")
    messages.append(f"Students: {df['user'].nunique()}")

    # ── join in section from roster CSVs ─────────────────────────────────────
    df_roster, roster_messages = load_roster(rosters_dir)
    messages.extend(roster_messages)
    targets = [df, df_latest] + ([df_quiz_status] if not df_quiz_status.empty else [])
    if not df_roster.empty:
        sect_lookup = df_roster.set_index("user")["section"]
        for t in targets:
            t["section"] = t["user"].map(sect_lookup).fillna("Unknown")
        n_unmatched = (df_latest["section"] == "Unknown").sum()
        if n_unmatched:
            messages.append(f"⚠️  {n_unmatched} student-item pair(s) not found in any "
                            f"roster (shown as 'Unknown' section)")
    else:
        for t in targets:
            t["section"] = "Unknown"

    # ── auto-export to CSV on every load ─────────────────────────────────────
    if not df_latest.empty:
        try:
            csv_path = os.path.join(os.getcwd(), "submissions_all.csv")
            df_latest.to_csv(csv_path, index=False)
            messages.append(f"✅ submissions_all.csv updated ({len(df_latest)} rows)")
        except Exception as e:
            messages.append(f"⚠️  Could not write submissions_all.csv: {e}")

    return df, df_latest, df_ca, df_quiz_status, messages


# ══════════════════════════════════════════════════════════════════════════════
#  CHARTS
# ══════════════════════════════════════════════════════════════════════════════
# Per-student bar charts only stay legible up to roughly this many rows; past
# that, names on a y-axis are unreadable no matter the figure size, so a
# ranked scatter without labels (plus a text list of who needs review) is
# used instead.
BAR_CHART_LIMIT = 40

FONT = dict(labelsize=11, ticksize=10, titlesize=13)


def _style_axes(ax, grid_axis="y", integer_ticks=False):
    """Consistent, readable styling applied to every chart: a light grid
    behind the data, clean spines, visible tick marks. This is the fix for
    charts that otherwise look sparse/hard-to-read at a glance."""
    ax.grid(axis=grid_axis, color="#e3e3e3", linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color("#999")
    ax.spines["bottom"].set_color("#999")
    ax.tick_params(colors="#444", labelsize=FONT["ticksize"])
    if integer_ticks:
        ax.yaxis.set_major_locator(ticker.MaxNLocator(integer=True))


def _score_histogram(ax, scores, title="Score distribution"):
    bins = [0,10,20,30,40,50,60,70,80,90,100.1]
    ax.hist(scores, bins=bins, color=BLUE, edgecolor="white", linewidth=0.8, zorder=3)
    ax.axvline(80, color=RED, linestyle="--", linewidth=1.4, label="80% pass", zorder=4)
    ax.set_xlabel("Score (%)", fontsize=FONT["labelsize"])
    ax.set_ylabel("Students", fontsize=FONT["labelsize"])
    ax.set_title(title, fontsize=FONT["titlesize"])
    ax.set_xlim(0, 100)
    ax.xaxis.set_major_locator(ticker.MultipleLocator(20))
    ax.xaxis.set_minor_locator(ticker.MultipleLocator(10))
    ax.legend(fontsize=10)
    _style_axes(ax, integer_ticks=True)


def _score_bars(ax, filt, title="Score per student"):
    """Readable up to BAR_CHART_LIMIT students — one labeled bar each."""
    by_s   = filt.sort_values("score_pct", ascending=True)
    colors = [BLUE if s >= 80 else RED for s in by_s["score_pct"].astype(float)]
    bars   = ax.barh(range(len(by_s)), by_s["score_pct"].astype(float),
                     color=colors, edgecolor="white", height=0.7, zorder=3)
    ax.set_yticks(range(len(by_s)))
    ax.set_yticklabels([str(n)[:22] for n in by_s["name"]], fontsize=FONT["ticksize"])
    ax.axvline(80, color=RED, linestyle="--", linewidth=1.2, zorder=4)
    ax.set_xlim(0, 112)
    ax.xaxis.set_major_locator(ticker.MultipleLocator(20))
    ax.set_xlabel("Score (%)", fontsize=FONT["labelsize"])
    ax.set_title(title, fontsize=FONT["titlesize"])
    for i, (_, val) in enumerate(zip(bars, by_s["score_pct"].astype(float))):
        ax.text(val + 1.5, i, f"{val:.0f}%", va="center", fontsize=9)
    _style_axes(ax, grid_axis="x")


def _score_rank_plot(ax, filt, title="Score per student"):
    """
    Used instead of _score_bars once there are too many students for a
    labeled bar chart to stay readable. Every student is still one point —
    sorted by score, colored pass/review — just without a name label
    crammed onto a y-axis with hundreds of others. Use the "Needs review"
    table (or the sortable data table below) to find a specific student.
    """
    by_s = filt.sort_values("score_pct", ascending=True).reset_index(drop=True)
    scores = by_s["score_pct"].astype(float)
    colors = [BLUE if s >= 80 else RED for s in scores]
    ax.scatter(range(len(by_s)), scores, c=colors, s=22, edgecolor="white", linewidth=0.4, zorder=3)
    ax.axhline(80, color=RED, linestyle="--", linewidth=1.2, label="80% pass", zorder=4)
    ax.set_xlabel(f"Students, ranked by score (n={len(by_s)})", fontsize=FONT["labelsize"])
    ax.set_ylabel("Score (%)", fontsize=FONT["labelsize"])
    ax.set_title(title, fontsize=FONT["titlesize"])
    ax.set_ylim(-2, 108)
    ax.yaxis.set_major_locator(ticker.MultipleLocator(20))
    ax.legend(fontsize=10, loc="lower right")
    _style_axes(ax)


def _summary_panel(ax, filt):
    ax.axis("off")
    scores = filt["score_pct"].astype(float)
    n_pass = (scores >= 80).sum()
    stats  = [
        ("Submissions",      len(filt)),
        ("Mean score",       f"{scores.mean():.1f}%"),
        ("Median score",     f"{scores.median():.1f}%"),
        ("Highest",          f"{scores.max():.1f}%"),
        ("Lowest",           f"{scores.min():.1f}%"),
        ("Pass (>=80%)",     f"{n_pass} / {len(filt)}"),
        ("Review (<80%)",    f"{len(filt)-n_pass} / {len(filt)}"),
    ]
    y = 0.95
    for label, val in stats:
        color = GREEN if "Pass" in label else (RED if "Review" in label else "#222")
        ax.text(0.05, y, label, transform=ax.transAxes, fontsize=12, color="#555")
        ax.text(0.62, y, str(val), transform=ax.transAxes,
                fontsize=12, fontweight="bold", color=color)
        y -= 0.13
    ax.set_title("Summary", fontsize=FONT["titlesize"])


def _submission_trend(ax, df_all, lab):
    """Line chart of cumulative submissions over time."""
    src = df_all if lab == "All" else df_all[df_all["lab"] == lab]
    if "timestamp_dt" not in src.columns or src["timestamp_dt"].isna().all():
        ax.axis("off")
        ax.text(0.5, 0.5, "No timestamp data", ha="center", va="center",
                transform=ax.transAxes, color="#888")
        return

    ts = src["timestamp_dt"].dropna().sort_values()
    cumulative = range(1, len(ts) + 1)
    ax.plot(ts, cumulative, color=CHERRY, linewidth=2, marker="o",
            markersize=4, markerfacecolor="white", markeredgecolor=CHERRY, zorder=3)
    ax.set_xlabel("Date", fontsize=FONT["labelsize"])
    ax.set_ylabel("Cumulative submissions", fontsize=FONT["labelsize"])
    ax.set_title("Submission trend", fontsize=FONT["titlesize"])
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax.xaxis.set_major_locator(mdates.AutoDateLocator())
    plt.setp(ax.xaxis.get_majorticklabels(), rotation=30, ha="right", fontsize=9)
    _style_axes(ax, integer_ticks=True)


def _needs_review_table(filt, threshold=80, max_rows=15):
    """
    A plain, always-readable list of the lowest scorers — this is the
    practical "who do I need to follow up with" view, and it scales to any
    N (unlike trying to cram every name onto a chart).
    """
    low = (filt[filt["score_pct"].astype(float) < threshold]
              .sort_values("score_pct")
              .head(max_rows))
    cols = [c for c in ["name","user","section","lab","score_pct"] if c in low.columns]
    if low.empty:
        print(f"✅ No students below {threshold}% in this view.")
    else:
        n_total_low = (filt["score_pct"].astype(float) < threshold).sum()
        print(f"⚠️  Needs review (below {threshold}%) — "
              f"showing {len(low)} of {n_total_low}:")
        display(low[cols].reset_index(drop=True))


def _recent_submissions(ax, df_all, n=8):
    """Table of the N most recent submissions."""
    ax.axis("off")
    recent = (df_all.sort_values("timestamp", ascending=False)
                    .head(n)
                    .reset_index(drop=True))
    if recent.empty:
        ax.text(0.5, 0.5, "No submissions", ha="center", va="center",
                transform=ax.transAxes)
        return

    cols   = ["name", "lab", "score_pct", "timestamp"]
    cols   = [c for c in cols if c in recent.columns]
    data   = [[str(recent.loc[i, c])[:22] for c in cols] for i in range(len(recent))]
    table  = ax.table(
        cellText  = data,
        colLabels = [c.replace("_pct","(%)").replace("_"," ").title() for c in cols],
        cellLoc   = "left",
        loc       = "center",
        bbox      = [0, 0, 1, 1],
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8)
    for (row, col), cell in table.get_celld().items():
        cell.set_edgecolor("#ddd")
        if row == 0:
            cell.set_facecolor(CHERRY)
            cell.set_text_props(color="white", fontweight="bold")
        elif row % 2 == 0:
            cell.set_facecolor("#f9f9f9")
    ax.set_title(f"Last {n} submissions", pad=12)


def show_lab_overview(df_all, item_label="lab"):
    """
    Bar chart + table of submission counts by lab — the top-level 'how many
    came in for each lab/quiz' view, shown once above the interactive
    per-student filters rather than requiring a dropdown to see it.
    """
    if df_all.empty or "lab" not in df_all.columns:
        return
    counts = df_all["lab"].value_counts().sort_index()

    fig, ax = plt.subplots(figsize=(max(6, 0.9 * len(counts)), 4))
    bars = ax.bar(counts.index.astype(str), counts.values, color=BLUE,
                  edgecolor="white", zorder=3)
    ax.set_ylabel("Submissions", fontsize=FONT["labelsize"])
    ax.set_title(f"Submissions by {item_label}", fontsize=FONT["titlesize"])
    plt.setp(ax.get_xticklabels(), rotation=35, ha="right", fontsize=9)
    for rect, val in zip(bars, counts.values):
        ax.text(rect.get_x() + rect.get_width() / 2, val + max(counts.values) * 0.015,
                str(val), ha="center", fontsize=9)
    _style_axes(ax, integer_ticks=True)
    plt.tight_layout()
    plt.show()

    display(counts.rename("submissions").to_frame())


# ══════════════════════════════════════════════════════════════════════════════
#  OFFICE VISIT CHARTS
# ══════════════════════════════════════════════════════════════════════════════

def _visits_by_section(ax, df_visits):
    counts = df_visits["section"].value_counts().sort_values()
    ax.barh(counts.index.astype(str), counts.values, color=CHERRY,
            edgecolor="white", height=0.6, zorder=3)
    ax.set_xlabel("Visits", fontsize=FONT["labelsize"])
    ax.set_title("Office visits by section", fontsize=FONT["titlesize"])
    for i, v in enumerate(counts.values):
        ax.text(v + max(counts.values) * 0.015, i, str(v), va="center", fontsize=9)
    _style_axes(ax, grid_axis="x", integer_ticks=False)
    ax.xaxis.set_major_locator(ticker.MaxNLocator(integer=True))


def _visits_trend(ax, df_visits):
    ts = df_visits["timestamp_dt"].dropna().sort_values()
    if ts.empty:
        ax.axis("off")
        ax.text(0.5, 0.5, "No timestamp data", ha="center", va="center",
                transform=ax.transAxes, color="#888")
        return
    cumulative = range(1, len(ts) + 1)
    ax.plot(ts, cumulative, color=NAVY, linewidth=2, marker="o",
            markersize=4, markerfacecolor="white", markeredgecolor=NAVY, zorder=3)
    ax.set_xlabel("Date", fontsize=FONT["labelsize"])
    ax.set_ylabel("Cumulative visits", fontsize=FONT["labelsize"])
    ax.set_title("Office visit trend", fontsize=FONT["titlesize"])
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax.xaxis.set_major_locator(mdates.AutoDateLocator())
    plt.setp(ax.xaxis.get_majorticklabels(), rotation=30, ha="right", fontsize=9)
    _style_axes(ax, integer_ticks=True)


def _visits_weekly_last4(ax, df_visits):
    """Bar chart of visit counts for the last 4 calendar weeks (Mon-Sun)."""
    ts = df_visits["timestamp_dt"].dropna()
    if ts.empty:
        ax.axis("off")
        ax.text(0.5, 0.5, "No timestamp data", ha="center", va="center",
                transform=ax.transAxes, color="#888")
        return
    weekly = ts.dt.to_period("W-SUN").value_counts().sort_index()
    last4 = weekly.tail(4)
    labels = [f"{p.start_time:%b %d}" for p in last4.index]
    ymax = max(last4.values) if len(last4) else 1
    bars = ax.bar(labels, last4.values, color=CHERRY, edgecolor="white", zorder=3)
    ax.set_ylabel("Visits", fontsize=FONT["labelsize"])
    ax.set_title("Visits — last 4 weeks", fontsize=FONT["titlesize"])
    ax.set_xlabel("Week of", fontsize=FONT["labelsize"])
    for rect, val in zip(bars, last4.values):
        ax.text(rect.get_x() + rect.get_width() / 2, val + ymax * 0.03,
                str(val), ha="center", fontsize=9)
    _style_axes(ax, integer_ticks=True)


def make_office_visits_dashboard(df_visits, section_value="All"):
    """Render the office-visits view for the selected section."""
    if df_visits.empty:
        print("No office-visit data loaded.")
        return

    filt = (df_visits if section_value == "All"
            else df_visits[df_visits["section"] == section_value])
    if filt.empty:
        print("No visits for this selection.")
        return

    fig, axes = plt.subplots(1, 3, figsize=(19, 4.2))
    fig.suptitle(f"Office Visits — {len(filt)} visit(s)",
                 fontsize=15, y=1.03, color=NAVY, fontweight="bold")
    _visits_by_section(axes[0], df_visits if section_value == "All" else filt)
    _visits_weekly_last4(axes[1], filt)
    _visits_trend(axes[2], filt)
    plt.tight_layout()
    plt.show()

    # ── roster match quality ──────────────────────────────────────────────
    if "match_quality" in filt.columns:
        order = ["exact", "manual", "high", "review", "none"]
        q = filt["match_quality"].value_counts().reindex(order, fill_value=0)
        print("Roster match:  " + "   ".join(f"{k}: {v}" for k, v in q.items()))

        resolved = filt["match_note"].astype(str).str.startswith("overrides CSV")
        review = (filt[filt["match_quality"].isin(["review", "none"]) & ~resolved]
                  .groupby(["student_name", "section"], as_index=False)
                  .agg(visits=("match_score", "size"), match_quality=("match_quality", "first"),
                       match_score=("match_score", "first"), roster_name=("roster_name", "first"),
                       user=("user", "first"), match_note=("match_note", "first"))
                  .sort_values("match_score"))
        if not review.empty:
            acc = widgets.Accordion(children=[widgets.Output()])
            acc.set_title(0, f"🔎 {len(review)} name(s) to check — add fixes to "
                             f"{os.path.relpath(VISIT_OVERRIDES_CSV, os.path.expanduser('~'))}")
            acc.selected_index = None
            with acc.children[0]:
                display(review.reset_index(drop=True))
            display(acc)

        # Visits per matched student — joins cleanly to lab/quiz data on 'user'
        per = (filt[filt["user"].notna()]
               .groupby(["user", "roster_name", "roster_section"], as_index=False)
               .agg(visits=("timestamp_dt", "size"), last_visit=("timestamp_dt", "max"))
               .sort_values(["visits", "last_visit"], ascending=False))
        if not per.empty:
            acc2 = widgets.Accordion(children=[widgets.Output()])
            acc2.set_title(0, f"👥 Visits per student ({len(per)} matched student(s))")
            acc2.selected_index = None
            with acc2.children[0]:
                display(per.reset_index(drop=True))
            display(acc2)

    show_cols = [c for c in
        ["student_name", "roster_name", "user", "match_quality", "match_score",
         "section", "timestamp_dt"]
        + [c for c in filt.columns if c.lower() in
           ("meeting person", "meeting type", "topic")]
        if c in filt.columns]
    print()
    display(filt[show_cols].sort_values("timestamp_dt", ascending=False)
                            .reset_index(drop=True))


def build_office_visits_ui(df_visits):
    """Section dropdown + the office-visits dashboard, refreshable in place."""
    if df_visits.empty:
        print("No office-visit data loaded — check messages above.")
        return

    section_options = ["All"] + sorted(
        s for s in df_visits["section"].unique().tolist() if s != "Unknown"
    ) + (["Unknown"] if (df_visits["section"] == "Unknown").any() else [])

    section_dd = widgets.Dropdown(options=section_options, description="Section:",
                                  layout=widgets.Layout(width="200px"))
    out = widgets.Output()

    def _refresh(change=None):
        with out:
            clear_output(wait=True)
            make_office_visits_dashboard(df_visits, section_dd.value)

    section_dd.observe(_refresh, names="value")
    display(widgets.HBox([section_dd]))
    display(out)
    _refresh()


# ══════════════════════════════════════════════════════════════════════════════
#  STUDENT ACTIVITY (weekly hub hours + office visits, from the activity Sheet)
# ══════════════════════════════════════════════════════════════════════════════

HUB_DEFINITION = ("Hub hours = time a student's JupyterHub server was running that week "
                  "(Mon–Sun, sampled every 5 minutes). The hub shuts idle servers down, so this "
                  "measures time with the hub open — engagement, not effort. 0 h = never opened it.")
_HUB_BINS   = [0, 1e-9, 2, 4, 6, 8, 10, 15, 20, float("inf")]
_HUB_LABELS = ["0", "0–2", "2–4", "4–6", "6–8", "8–10", "10–15", "15–20", "20+"]
ORANGE = "#E08A1E"


def _week_from_label(label, today=None):
    """'Oct 12' -> Timestamp(2026-10-12). Year from today; a month far ahead of
    today belongs to last year (a Spring view of December weeks)."""
    today = today or now_local().tz_localize(None)
    ts = pd.to_datetime(f"{label} {today.year}", format="%b %d %Y", errors="coerce")
    if pd.notna(ts) and ts > today + pd.Timedelta(days=31):
        ts = ts.replace(year=today.year - 1)
    return ts


def load_student_activity(sheet_id=None, creds_path=None, tab=None):
    """
    Read the 'Weekly activity' tab written by student_activity.py.
    Returns (df_long, messages). df_long: one row per student per week —
      user, name, section, class_time, week (Monday), hub_hours, visits
    plus df_long.attrs['updated'] (the Sheet's 'Updated …' note).
    """
    sheet_id   = sheet_id   or ACTIVITY_SHEET_ID
    creds_path = creds_path or CREDS_PATH
    tab        = tab        or ACTIVITY_TAB
    cols = ["user", "name", "section", "class_time", "week", "hub_hours", "visits"]
    messages = []
    if not sheet_id:
        return pd.DataFrame(columns=cols), ["–  Student activity: ACTIVITY_SHEET_ID not set"]
    try:
        import gspread
        gc = gspread.service_account(filename=creds_path)
        values = gc.open_by_key(sheet_id).worksheet(tab).get_all_values()
    except Exception as e:
        hint = ""
        if "403" in str(e) or "PermissionError" in type(e).__name__:
            try:
                hint = f" — share the activity Sheet (Viewer) with {service_account_email(creds_path)}"
            except Exception:
                pass
        elif "WorksheetNotFound" in type(e).__name__:
            hint = f" — no '{tab}' tab yet (run the Weekly reports workflow once)"
        messages.append(f"❌ Student activity Sheet: {type(e).__name__}: {e}{hint}")
        return pd.DataFrame(columns=cols), messages

    # row 1 = "… Updated <stamp>" note, row 2 = header (located by content to be safe)
    hdr = next((i for i, r in enumerate(values[:5]) if "Email" in r and "Student" in r), None)
    if hdr is None:
        messages.append("❌ Student activity Sheet: header row (Student, Email, …) not found")
        return pd.DataFrame(columns=cols), messages
    note = values[0][0] if hdr > 0 and values[0] else ""
    wide = pd.DataFrame(values[hdr + 1:], columns=values[hdr])
    wide = wide[wide["Email"].str.strip() != ""]

    long_rows = []
    week_cols = {}
    for c in wide.columns:
        m = re.match(r"^(\w{3} \d{1,2}) (hrs|visits)$", str(c).strip())
        if m:
            week_cols.setdefault(m.group(1), {})[m.group(2)] = c
    for label, pair in week_cols.items():
        wk = _week_from_label(label)
        if pd.isna(wk) or "hrs" not in pair:
            continue
        part = pd.DataFrame({
            "user":       wide["Email"].str.strip().str.lower(),
            "name":       wide["Student"].str.strip(),
            "section":    wide.get("Section", "").astype(str).str.strip(),
            "class_time": wide.get("Class time", "").astype(str).str.strip(),
            "week":       wk,
            "hub_hours":  pd.to_numeric(wide[pair["hrs"]], errors="coerce").fillna(0.0),
            "visits":     pd.to_numeric(wide[pair.get("visits", pair["hrs"])], errors="coerce").fillna(0)
                          if "visits" in pair else 0,
        })
        long_rows.append(part)
    df = pd.concat(long_rows, ignore_index=True) if long_rows else pd.DataFrame(columns=cols)
    df["visits"] = df["visits"].astype(int)
    df.attrs["updated"] = re.sub(r"^.*Updated\s*", "Updated ", note) if "Updated" in note else ""
    messages.append(f"✅ Student activity: {wide['Email'].nunique()} student(s) × "
                    f"{len(week_cols)} week(s) {('· ' + df.attrs['updated']) if df.attrs['updated'] else ''}")
    return df, messages


def filter_activity_by_semester(df, semester):
    """Keep weeks whose Monday falls in the semester (same rule as filter_by_semester)."""
    if df.empty or semester not in SEMESTERS:
        return df
    start, end = SEMESTERS[semester]
    start_monday = pd.Timestamp(start) - pd.Timedelta(days=pd.Timestamp(start).weekday())
    mask = df["week"] >= start_monday
    if end:
        mask &= df["week"] < pd.Timestamp(end)
    out = df[mask]
    out.attrs = df.attrs
    return out


def _hub_hist(ax, hours, title):
    bins = pd.cut(hours, _HUB_BINS, labels=_HUB_LABELS, include_lowest=True)
    counts = bins.value_counts().reindex(_HUB_LABELS, fill_value=0)
    colors = [ORANGE if lab == "0" else BLUE for lab in _HUB_LABELS]
    bars = ax.bar(range(len(counts)), counts.values, color=colors, edgecolor="white", zorder=3)
    ymax = max(1, counts.max())
    for rect, v in zip(bars, counts.values):
        if v:
            ax.text(rect.get_x() + rect.get_width() / 2, v + ymax * 0.02, int(v), ha="center", fontsize=9)
    ax.set_xticks(range(len(counts)))
    ax.set_xticklabels([f"{lab} h" for lab in _HUB_LABELS], fontsize=9)
    ax.set_ylim(0, ymax * 1.18)
    ax.set_xlabel("Hub hours that week (orange = not on the hub)", fontsize=FONT["labelsize"])
    ax.set_ylabel("Students", fontsize=FONT["labelsize"])
    ax.set_title(title, fontsize=FONT["titlesize"], loc="left")
    _style_axes(ax, integer_ticks=True)


def _hub_trend(ax, df, current_week):
    """Median hub hours (students who used it) and % of students on the hub, per week."""
    g = df.groupby("week")
    med = g["hub_hours"].apply(lambda h: h[h > 0].median() if (h > 0).any() else 0.0)
    share = g["hub_hours"].apply(lambda h: 100 * (h > 0).mean())
    x = range(len(med))
    colors = [CHERRY if w == current_week else BLUE for w in med.index]
    ax.bar(x, med.values, color=colors, edgecolor="white", zorder=3, label="Median hub hours (active)")
    ax.set_xticks(list(x))
    ax.set_xticklabels([w.strftime("%b %d").replace(" 0", " ") for w in med.index], rotation=35,
                       ha="right", fontsize=9)
    ax.set_ylabel("Median hours (active students)", fontsize=FONT["labelsize"])
    ax.set_title("Weekly trend", fontsize=FONT["titlesize"], loc="left")
    _style_axes(ax)
    ax2 = ax.twinx()
    ax2.plot(list(x), share.values, color=NAVY, marker="o", lw=2, zorder=4, label="% of students on the hub")
    ax2.set_ylim(0, 105)
    ax2.set_ylabel("% on the hub", color=NAVY, fontsize=FONT["labelsize"])
    ax2.spines["top"].set_visible(False)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, fontsize=8, frameon=False, loc="upper left")


def _week_in_progress(week):
    """True if the Mon–Sun week starting `week` hasn't ended yet (ET)."""
    return pd.Timestamp(week) + pd.Timedelta(days=7) > now_local().tz_localize(None)


def make_student_activity_view(df_act, df_all, section="All", week=None):
    """Render the Student Activity tab body for one section/week selection.
    Returns the per-student table shown (for export)."""
    df = df_act if section == "All" else df_act[df_act["section"] == section]
    if df.empty:
        print("No activity data for this selection.")
        return pd.DataFrame()
    weeks = sorted(df["week"].unique())
    week = pd.Timestamp(week) if week is not None else weeks[-1]
    wk = df[df["week"] == week]
    wk_label = f"week of {week:%b %d}".replace(" 0", " ")
    if _week_in_progress(week):
        wk_label += " (in progress)"

    n = wk["user"].nunique()
    active = wk[wk["hub_hours"] > 0]
    quiet = wk[(wk["hub_hours"] == 0) & (wk["visits"] == 0)]
    med = f"{active['hub_hours'].median():.1f} h" if len(active) else "–"
    display(widgets.HTML(
        f"<div style='display:flex;gap:10px;flex-wrap:wrap;margin:4px 0 8px;'>"
        + "".join(f"<div style='background:#f6f8fb;border:1px solid #e3e8ef;padding:8px 14px;min-width:140px;'>"
                  f"<div style='font-size:22px;font-weight:bold;color:{c};'>{v}</div>"
                  f"<div style='font-size:12px;color:#555;'>{lab}</div></div>"
                  for v, lab, c in [(f"{len(active)}/{n}", f"On the hub, {wk_label}", GREEN),
                                    (med, "Median hours (active)", BLUE),
                                    (int(wk["visits"].sum()), "Office visits", NAVY),
                                    (len(quiet), "No hub time & no visit", ORANGE if len(quiet) else GREEN)])
        + f"</div><div style='font-size:12px;color:#555;max-width:900px;'>{HUB_DEFINITION} "
          f"{df_act.attrs.get('updated', '')} (refreshed by the Monday workflow)</div>"))

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fig, axes = plt.subplots(1, 2, figsize=(17, 4.4), gridspec_kw={"width_ratios": [1, 1.15]})
        _hub_hist(axes[0], wk["hub_hours"], f"Hub hours, {wk_label} — {n} students")
        _hub_trend(axes[1], df, week)
        plt.tight_layout()
        plt.show()

    # live lab submissions from the dashboard's own data
    labs = pd.Series(dtype=int)
    if df_all is not None and not df_all.empty and "user" in df_all.columns:
        sub = df_all[df_all.get("kind", "lab") == "lab"] if "kind" in df_all.columns else df_all
        labs = sub.groupby(sub["user"].str.lower())["lab"].nunique()

    tot = df.groupby("user").agg(total_hours=("hub_hours", "sum"), total_visits=("visits", "sum"),
                                 weeks_on_hub=("hub_hours", lambda h: int((h > 0).sum())))
    table = (wk.set_index("user")[["name", "section", "class_time", "hub_hours", "visits"]]
               .join(tot).reset_index())
    table["labs_submitted"] = table["user"].map(labs).fillna(0).astype(int)
    table = table.rename(columns={"name": "Student", "user": "Email", "section": "Section",
                                  "class_time": "Class time", "hub_hours": f"Hub hrs ({wk_label})",
                                  "visits": f"Visits ({wk_label})", "total_hours": "Hub hrs (semester)",
                                  "total_visits": "Visits (semester)", "weeks_on_hub": "Weeks on hub",
                                  "labs_submitted": "Labs submitted"})
    table = table[["Student", "Email"] + [c for c in table.columns if c not in ("Student", "Email")]]
    table = table.sort_values([f"Hub hrs ({wk_label})", "Hub hrs (semester)", "Student"]).reset_index(drop=True)
    table["Hub hrs (semester)"] = table["Hub hrs (semester)"].round(1)

    if len(quiet):
        q = table[table["Email"].isin(quiet["user"])]
        acc = widgets.Accordion(children=[widgets.Output()])
        acc.set_title(0, f"⚠️ {len(q)} student(s) with no hub time and no office visit, {wk_label}")
        acc.selected_index = None
        with acc.children[0]:
            display(q[["Student", "Email", "Section", "Hub hrs (semester)", "Weeks on hub",
                       "Labs submitted"]].reset_index(drop=True))
        display(acc)
    print()
    display(table)
    return table


def export_student_activity(df_act, df_all=None, section="All", wide=True, fname=None):
    """CSV of the activity data (every week) for a section or All.
    wide=True: one row per student, a hrs/visits column pair per week (like the Sheet).
    wide=False: one row per student per week (for pivot tables / plotting)."""
    df = df_act if section == "All" else df_act[df_act["section"] == section]
    if df.empty:
        print("No activity data to export.")
        return None
    labs = pd.Series(dtype=int)
    if df_all is not None and not df_all.empty and "user" in df_all.columns:
        sub = df_all[df_all["kind"] == "lab"] if "kind" in df_all.columns else df_all
        labs = sub.groupby(sub["user"].str.lower())["lab"].nunique()
    if wide:
        base = (df.groupby(["user", "name", "section", "class_time"])
                  .agg(hub_hours_total=("hub_hours", "sum"), visits_total=("visits", "sum"),
                       weeks_on_hub=("hub_hours", lambda h: int((h > 0).sum())))
                  .reset_index())
        base["hub_hours_total"] = base["hub_hours_total"].round(1)
        base["labs_submitted"] = base["user"].map(labs).fillna(0).astype(int)
        for wk in sorted(df["week"].unique(), reverse=True):
            lab = pd.Timestamp(wk).strftime("%Y-%m-%d")
            w = df[df["week"] == wk].set_index("user")
            base[f"{lab} hrs"] = base["user"].map(w["hub_hours"]).fillna(0.0)
            base[f"{lab} visits"] = base["user"].map(w["visits"]).fillna(0).astype(int)
        out, kind = base.sort_values(["section", "name"]), "by_student"
    else:
        out = df.assign(week=df["week"].dt.strftime("%Y-%m-%d")).sort_values(["section", "name", "week"])
        kind = "by_week"
    fname = fname or f"student_activity_{kind}_{_safe(section).lower()}.csv"
    out.to_csv(fname, index=False)
    print(f"Saved {len(out)} rows -> {os.path.abspath(fname)}")
    print(f"ℹ️  {HUB_DEFINITION}")
    return fname


def build_student_activity_ui(df_act, df_all=None):
    """Student Activity tab: section + week filters, charts, table, CSV export."""
    if df_act is None or df_act.empty:
        print("No student-activity data loaded — check the status lines above. The weekly "
              f"'{ACTIVITY_TAB}' tab is written every Monday by the Weekly reports workflow.")
        return
    sections = ["All"] + sorted(s for s in df_act["section"].dropna().unique() if s)
    weeks = sorted(df_act["week"].unique(), reverse=True)
    week_opts = [(f"Week of {pd.Timestamp(w):%b %d}".replace(" 0", " ")
                  + (" (in progress)" if _week_in_progress(w) else ""), pd.Timestamp(w)) for w in weeks]
    # default to the latest COMPLETE week — a week that started this morning would
    # show nearly everyone as inactive
    full = [v for _, v in week_opts if not _week_in_progress(v)]
    default_week = full[0] if full else week_opts[0][1]

    sec_dd  = widgets.Dropdown(options=sections, description="Section:",
                               layout=widgets.Layout(width="230px"))
    week_dd = widgets.Dropdown(options=week_opts, value=default_week, description="Week:",
                               layout=widgets.Layout(width="290px"))
    shape_dd = widgets.Dropdown(options=[("One row per student", True), ("One row per student-week", False)],
                                description="Export:", layout=widgets.Layout(width="270px"))
    exp_btn = widgets.Button(description="📤 Export CSV", button_style="success",
                             layout=widgets.Layout(width="150px"))
    out, exp_out = widgets.Output(), widgets.Output()

    def _refresh(change=None):
        with out:
            clear_output(wait=True)
            make_student_activity_view(df_act, df_all, sec_dd.value, week_dd.value)

    def _export(b=None):
        with exp_out:
            clear_output(wait=True)
            export_student_activity(df_act, df_all, sec_dd.value, wide=shape_dd.value)

    sec_dd.observe(_refresh, names="value")
    week_dd.observe(_refresh, names="value")
    exp_btn.on_click(_export)
    display(widgets.HBox([sec_dd, week_dd]))
    display(widgets.HBox([shape_dd, exp_btn]))
    display(exp_out)
    display(out)
    _refresh()


# ══════════════════════════════════════════════════════════════════════════════
#  CA ONBOARDING (Course Assistant / Fellow quiz completion — staff, not students)
# ══════════════════════════════════════════════════════════════════════════════

def build_ca_onboarding_ui(df_ca):
    """
    Completion log for Course Assistant / Fellow onboarding items — every
    CA_* id, whether it came in as a stemds_quiz.py attempt or as a checked
    notebook (CA_Quiz1_CodingPolicies, ...). Kept separate from student data
    by load_all(). Includes in-progress quiz attempts, so an instructor can
    see who's started but not yet submitted.
    """
    if df_ca.empty:
        print("No Course Assistant onboarding records yet.")
        return

    df = df_ca.copy()
    df["submitted"] = df["submitted"].fillna(True).astype(bool)
    if "source" not in df.columns:
        df["source"] = "quiz attempt"
    df["source"] = df["source"].fillna("notebook")

    # Per-item completion summary: who's done vs. still working
    summary = (df.assign(done=df["submitted"], started=~df["submitted"])
                 .groupby("lab")
                 .agg(submitted=("done", "sum"), in_progress=("started", "sum"),
                      people=("user", "nunique"))
                 .rename_axis("item"))
    print("Completion by onboarding item:")
    display(summary)
    print()

    df["status"] = attempt_status(df)
    # In-progress attempts show their score so far (correct / total out of
    # the whole quiz), so it can only go up as they keep answering.
    df["progress"] = [
        (f"{int(a)}/{int(t)} answered" if pd.notna(a) and t else "")
        if not s else "done"
        for a, t, s in zip(df.get("answered", pd.Series(index=df.index, dtype=float)),
                           df.get("total",    pd.Series(index=df.index, dtype=float)).fillna(0),
                           df["submitted"])]
    cols = [c for c in ["name", "user", "lab", "source", "status", "score_pct",
                        "correct", "total", "progress", "timestamp", "expires_at"]
            if c in df.columns]
    if "expires_at" in df.columns and df["expires_at"].isna().all():
        cols.remove("expires_at")
    sort_by = [c for c in ["status", "timestamp"] if c in cols]
    display(
        df[cols]
        .sort_values(sort_by, ascending=[True, False][:len(sort_by)])
        .rename(columns={"lab": "item", "score_pct": "score % (so far)",
                         "timestamp": "last activity (ET)"})
        .reset_index(drop=True)
    )


# ══════════════════════════════════════════════════════════════════════════════
#  QUIZZES (stemds_quiz.py in-notebook quizzes — student grades, own tab)
# ══════════════════════════════════════════════════════════════════════════════

def build_quiz_ui(df_all, df_latest, df_quiz_status):
    """
    Quizzes tab: a completion summary (submitted vs. still in progress, per
    quiz), the list of students who've started but not submitted, then the
    same interactive score dashboard the Labs tab uses. df_all/df_latest are
    the kind == "quiz" slices; df_quiz_status is load_all()'s every-attempt
    table (in-progress included).
    """
    if not df_quiz_status.empty:
        st = df_quiz_status.copy()
        st["submitted"] = st["submitted"].astype(bool)
        summary = (st.assign(done=st["submitted"], started=~st["submitted"])
                     .groupby("lab")
                     .agg(submitted=("done", "sum"), in_progress=("started", "sum"))
                     .rename_axis("quiz"))
        print("Completion by quiz:")
        display(summary)

        pending = st[~st["submitted"]].copy()
        if not pending.empty:
            pending["status"] = attempt_status(pending)
            cols = [c for c in ["name", "user", "section", "lab", "status", "score_pct",
                                "answered", "total", "timestamp"]
                    if c in pending.columns]
            acc = widgets.Accordion(children=[widgets.Output()])
            acc.set_title(0, f"⏳ {len(pending)} attempt(s) started but not submitted")
            acc.selected_index = None
            with acc.children[0]:
                pending["answered"] = pd.to_numeric(pending["answered"],
                                                    errors="coerce").astype("Int64")
                display(pending[cols].rename(columns={"lab": "quiz",
                                                      "score_pct": "score % (so far)",
                                                      "timestamp": "last activity (ET)"})
                                     .sort_values(["quiz", "name"])
                                     .reset_index(drop=True))
            display(acc)
        print()

    build_dashboard(df_all, df_latest, item_label="Quiz")


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN DASHBOARD
# ══════════════════════════════════════════════════════════════════════════════

def make_dashboard(df_all, df_latest, lab_value, view_value, section_value="All",
                    needs_review_only=False):
    """Render the full dashboard for the selected lab/view/section."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")

        src  = df_latest if view_value == "Latest only" else df_all
        filt = src if lab_value == "All" else src[src["lab"] == lab_value]
        if section_value != "All" and "section" in filt.columns:
            filt = filt[filt["section"] == section_value]
        if needs_review_only:
            filt = filt[filt["score_pct"].astype(float) < 80]

        if filt.empty:
            print("No submissions for this selection.")
            return

        # Row 1: histogram | per-student view | summary
        fig, axes = plt.subplots(1, 3, figsize=(19, 5))
        fig.suptitle(f"{lab_value}  —  {len(filt)} submission(s)",
                     fontsize=15, y=1.03, color=NAVY, fontweight="bold")

        _score_histogram(axes[0], filt["score_pct"].astype(float))
        if len(filt) <= BAR_CHART_LIMIT:
            _score_bars(axes[1], filt)
        else:
            _score_rank_plot(axes[1], filt)
        _summary_panel(axes[2], filt)

        plt.tight_layout()
        plt.show()

        # Needs-review list — always readable regardless of N
        print()
        _needs_review_table(filt)

        # Row 2: trend | recent submissions
        fig2, axes2 = plt.subplots(1, 2, figsize=(19, 4.2))
        _submission_trend(axes2[0], df_all, lab_value)
        _recent_submissions(axes2[1], df_all)
        plt.tight_layout()
        plt.show()

        # Submission table
        show_cols = [c for c in
            ["name","user","section","lab","timestamp","score_pct","correct","total"]
            if c in filt.columns]
        print()
        display(filt[show_cols]
                .sort_values("score_pct", ascending=False)
                .reset_index(drop=True))

        # Open-ended answers — only when the view is narrow enough to be
        # readable; across "All" labs or large N this used to dump pages of
        # text with no way to scan it.
        ans_cols = [c for c in filt.columns
                    if c.startswith("answers.") or
                       (c.startswith("open") and not c.endswith("_label"))]
        MAX_OPEN_ENDED_ROWS = 20
        if ans_cols:
            if lab_value == "All":
                print(f"\n{'─'*60}\nOpen-ended responses hidden — pick a specific lab "
                      f"from the dropdown to view them.")
            elif len(filt) > MAX_OPEN_ENDED_ROWS:
                print(f"\n{'─'*60}\nOpen-ended responses hidden — {len(filt)} submissions "
                      f"is too many to show inline (limit {MAX_OPEN_ENDED_ROWS}). "
                      f"Filter by section to narrow it down.")
            else:
                print(f"\n{'─'*60}\nOpen-ended responses:")
                for _, row in filt.iterrows():
                    print(f"\n── {row.get('name','')}  ({row.get('user','')}) ──")
                    for col in ans_cols:
                        val = str(row.get(col,"")).strip()
                        if val and val.lower() not in ("nan","answer",""):
                            q = (col.replace("answers.","")
                                    .replace("open","Q").replace("_"," "))
                            print(f"  {q}:\n    {val[:300]}")


# ══════════════════════════════════════════════════════════════════════════════
#  WIDGET UI (moved out of the notebook so it stays a one-line call)
# ══════════════════════════════════════════════════════════════════════════════

def build_dashboard(df_all, df_latest, item_label="Lab"):
    """
    Build and display the full interactive dashboard: Lab (or Quiz) /
    Section / Show dropdowns, a one-click "Needs review only" toggle, a Reset
    button, and the output area. Used for both the Labs and Quizzes tabs —
    pass the matching slice of df_all/df_latest and item_label.
    """
    if df_all.empty:
        print(f"No {item_label.lower()} submissions yet — check messages above.")
        return

    show_lab_overview(df_all, item_label.lower())
    print()

    lab_options = ["All"] + sorted(df_all["lab"].astype(str).unique().tolist())
    section_options = (["All"]
        + sorted(s for s in df_all["section"].unique().tolist() if s != "Unknown")
        + (["Unknown"] if (df_all["section"] == "Unknown").any() else []))

    lab_dd     = widgets.Dropdown(options=lab_options, description=f"{item_label}:",
                                  layout=widgets.Layout(width="220px"))
    section_dd = widgets.Dropdown(options=section_options, description="Section:",
                                  layout=widgets.Layout(width="200px"))
    view_dd    = widgets.Dropdown(options=["Latest only", "All submissions"],
                                  description="Show:",
                                  layout=widgets.Layout(width="220px"))
    review_btn = widgets.ToggleButton(value=False, description="⚠️ Needs review only",
                                      layout=widgets.Layout(width="200px"))
    reset_btn  = widgets.Button(description="🔄 Reset filters",
                                layout=widgets.Layout(width="160px"))
    out = widgets.Output()

    def _refresh(change=None):
        with out:
            clear_output(wait=True)
            make_dashboard(df_all, df_latest, lab_dd.value, view_dd.value,
                          section_dd.value, needs_review_only=review_btn.value)

    def _reset(b=None):
        lab_dd.value, section_dd.value, view_dd.value = "All", "All", "Latest only"
        review_btn.value = False   # triggers _refresh via observe below

    lab_dd.observe(_refresh, names="value")
    section_dd.observe(_refresh, names="value")
    view_dd.observe(_refresh, names="value")
    review_btn.observe(_refresh, names="value")
    reset_btn.on_click(_reset)

    display(widgets.HBox([lab_dd, section_dd, view_dd, review_btn, reset_btn]))
    display(out)
    _refresh()


def export_visits_csv(df_visits, section="All", per_student=False, fname=None):
    """
    Save office visits to CSV (in the notebook's folder, like export()).
    per_student=False: one row per visit, with the roster match columns.
    per_student=True:  one row per matched student — visit count, last visit.
    section: a class-time label from the Sheet (e.g. "T/R 9:30 AM") or "All".
    """
    if df_visits is None or df_visits.empty:
        print("No office-visit data loaded.")
        return None
    src = df_visits if section == "All" else df_visits[df_visits["section"] == section]
    if per_student:
        src = (src[src["user"].notna()]
               .groupby(["user", "roster_name", "roster_section"], as_index=False)
               .agg(visits=("timestamp_dt", "size"), first_visit=("timestamp_dt", "min"),
                    last_visit=("timestamp_dt", "max"))
               .sort_values(["roster_section", "roster_name"]))
        kind = "per_student"
    else:
        cols = [c for c in ["timestamp_dt", "student_name", "roster_name", "user",
                            "roster_section", "section", "match_quality", "match_score",
                            "match_note"] if c in src.columns]
        cols += [c for c in src.columns if c.lower() in
                 ("meeting person", "meeting type", "topic", "rating")]
        src = (src[cols].rename(columns={"timestamp_dt": "visit_time (ET)",
                                         "section": "class_time (form)"})
                        .sort_values("visit_time (ET)"))
        kind = "all"
    fname = fname or f"office_visits_{kind}_{_safe(section).lower()}.csv"
    src.to_csv(fname, index=False)
    print(f"Saved {len(src)} rows -> {os.path.abspath(fname)}")
    return fname


def build_export_ui(df_latest, df_visits=None):
    """
    Plain CSV downloads: lab/quiz scores, and office visits (every visit or
    one row per student). Files are written next to the notebook — right-click
    one in the file browser and choose Download.
    """
    display(widgets.HTML("<h3 style='margin:4px 0'>⬇️ Download data as CSV</h3>"
                         "<p style='color:#555;margin:0 0 6px'>Files are saved next to this "
                         "notebook — right-click one in the file browser → Download.</p>"))
    # ── labs / quizzes ──
    if df_latest.empty:
        print("No lab/quiz data loaded.")
    else:
        lab_dd = widgets.Dropdown(
            options=["all"] + sorted(df_latest["lab"].astype(str).unique().tolist()),
            description="Lab/Quiz:", layout=widgets.Layout(width="240px"))
        export_btn = widgets.Button(description="📤 Export scores", button_style="success",
                                    layout=widgets.Layout(width="170px"))
        out = widgets.Output()

        def _do_export(b=None):
            with out:
                clear_output(wait=True)
                export(df_latest, lab_dd.value)
        export_btn.on_click(_do_export)
        display(widgets.HBox([lab_dd, export_btn]))
        display(out)

    # ── office visits ──
    if df_visits is None:
        df_visits = _visits_fallback()
    if df_visits is None or df_visits.empty:
        print("No office-visit data loaded — check the status lines above.")
        return
    sec_opts = ["All"] + sorted(s for s in df_visits["section"].dropna().unique() if s != "Unknown")
    sec_dd  = widgets.Dropdown(options=sec_opts, description="Visits:",
                               layout=widgets.Layout(width="240px"))
    kind_dd = widgets.Dropdown(options=[("Every visit", False), ("Visits per student", True)],
                               description="Rows:", layout=widgets.Layout(width="230px"))
    v_btn   = widgets.Button(description="📤 Export visits", button_style="success",
                             layout=widgets.Layout(width="170px"))
    v_out   = widgets.Output()

    def _do_visits(b=None):
        with v_out:
            clear_output(wait=True)
            export_visits_csv(df_visits, sec_dd.value, per_student=kind_dd.value)
    v_btn.on_click(_do_visits)
    display(widgets.HBox([sec_dd, kind_dd, v_btn]))
    display(v_out)


_VISITS_CACHE = {}


def _visits_fallback():
    """For a notebook older than the Export-tab office-visit support (which
    never passed df_visits in): load visits once here, current semester."""
    if "df" not in _VISITS_CACHE:
        df, _ = load_office_visits()
        _VISITS_CACHE["df"] = filter_by_semester(df, "timestamp_dt", DEFAULT_SEMESTER)
        print("ℹ️  Loaded office visits for export here — update instructor_dashboard.ipynb "
              "to the latest version so this tab uses the dashboard's own data.")
    return _VISITS_CACHE["df"]


def build_export_tab(df_latest, df_visits, df_all=None):
    """Whole Export tab: CSV downloads, then Canvas imports + master roster."""
    build_export_ui(df_latest, df_visits)
    display(widgets.HTML("<hr style='margin:14px 0'><h3 style='margin:4px 0'>🎓 Canvas grade "
                         "imports</h3><p style='color:#555;margin:0 0 6px'>One file per section, "
                         "written to <code>data/rosters/canvas_export/</code>.</p>"))
    build_canvas_export_ui(df_latest, df_visits, df_all)


# ══════════════════════════════════════════════════════════════════════════════
#  CANVAS GRADE IMPORT EXPORT
# ══════════════════════════════════════════════════════════════════════════════
# Lives in its own subfolder of rosters/ — NOT the rosters/ folder itself —
# because sanitize_all_rosters() sweeps every *.csv directly in ROSTERS_DIR
# and strips it down to Student/SIS Login ID/Section. A grade-bearing file
# sitting there would get its score column silently stripped on next refresh.
CANVAS_EXPORT_DIR = os.path.join(ROSTERS_DIR, "canvas_export")


def export_for_canvas(df_latest, lab, rosters_dir=None, score_col="correct",
                      output_dir=None):
    """
    Build one Canvas-grade-import-ready CSV per section for the given lab:
    Student, SIS Login ID, Section, and one column named after the lab
    containing the score. Written to CANVAS_EXPORT_DIR, one file per section
    (e.g. lab01_s001.csv), so each can be uploaded separately if your Canvas
    course shells are split by section.

    score_col: 'correct' (raw points — matches this lab's own `total`, the
    default) or 'score_pct' (0-100). This MUST match how the Canvas
    assignment itself is configured (Points vs Percentage) or the import
    will silently misgrade students — Canvas does not auto-convert.

    Students with no roster/section match are excluded and reported, since
    there's no way to know which section's file they belong in.

    Returns the list of file paths written.
    """
    rosters_dir = rosters_dir or ROSTERS_DIR
    output_dir  = output_dir  or CANVAS_EXPORT_DIR
    os.makedirs(output_dir, exist_ok=True)

    df_roster, _ = load_roster(rosters_dir)
    if df_roster.empty:
        print("No roster loaded — cannot build a Canvas import file without "
              "SIS Login IDs / sections. Add a CSV to", rosters_dir)
        return []

    lab_rows = df_latest[df_latest["lab"] == lab].drop(columns=["section"], errors="ignore")
    if lab_rows.empty:
        print(f"No submissions found for lab '{lab}'.")
        return []
    if score_col not in lab_rows.columns:
        print(f"Column '{score_col}' not found — use 'correct' or 'score_pct'.")
        return []

    # lab_rows may already carry its own 'name'/'section' (from load_all()'s
    # earlier roster join, 'Unknown'-filled) — drop both before merging so
    # the roster's canonical values are unambiguous, not silently shadowed.
    merged = lab_rows.drop(columns=["name"], errors="ignore").merge(
        df_roster[["user", "name", "section"]], on="user", how="left")

    n_unmatched = merged["section"].isna().sum()
    merged = merged.dropna(subset=["section", "name"])
    if n_unmatched:
        print(f"⚠️  {n_unmatched} submission(s) excluded — no roster/section match")

    written = []
    for section, group in merged.groupby("section"):
        out = pd.DataFrame({
            "Student":       group["name"],
            "SIS Login ID":  group["user"].str.replace(EMAIL_DOMAIN, "", regex=False),
            "Section":       f"Section: {section}",
            lab:             group[score_col],
        })
        fname = f"{lab.lower()}_s{_safe(section)}.csv"
        path  = os.path.join(output_dir, fname)
        out.to_csv(path, index=False)
        written.append(path)
        print(f"Saved {len(out)} row(s) -> {path}  (score column: '{score_col}')")

    return written


def _safe(text):
    """Filename-safe version of a section label ('SCTC-1913-001', 'T/R 9:30')."""
    return re.sub(r"[^\w.-]+", "_", str(text)).strip("_")


def export_visits_for_canvas(df_visits, column="Office Visits", rosters_dir=None,
                             qualities=("exact", "manual", "high"), include_zero=False,
                             output_dir=None):
    """
    One Canvas-grade-import CSV per section with each student's office-visit
    COUNT in a column named `column` (name it exactly like the Canvas
    assignment to update an existing one; a new name creates a new column).

    Only visits matched to the roster at one of `qualities` are counted —
    'review' matches are left out (and reported) unless you add "review".
    include_zero=True also writes 0 for roster students with no visits; off
    by default so an import never overwrites a grade with 0 by accident.
    """
    rosters_dir = rosters_dir or ROSTERS_DIR
    output_dir  = output_dir  or CANVAS_EXPORT_DIR
    os.makedirs(output_dir, exist_ok=True)
    df_roster, _ = load_roster(rosters_dir)
    if df_roster.empty:
        print("No roster loaded — add roster files to", rosters_dir)
        return []
    if df_visits.empty or "match_quality" not in df_visits.columns:
        print("No matched office-visit data loaded.")
        return []

    used = df_visits[df_visits["match_quality"].isin(qualities) & df_visits["user"].notna()]
    skipped = df_visits[~df_visits.index.isin(used.index)]
    if len(skipped):
        print(f"⚠️  {len(skipped)} visit(s) not counted (match quality not in {list(qualities)}) "
              f"— see the 🔎 list on the Office Visits tab")
    counts = used.groupby("user").size().rename(column)
    merged = df_roster.merge(counts, left_on="user", right_index=True, how="left")
    merged[column] = merged[column].fillna(0).astype(int)
    if not include_zero:
        merged = merged[merged[column] > 0]

    written = []
    for section, group in merged.groupby("section"):
        out = pd.DataFrame({
            "Student":      group["name"],
            "SIS Login ID": group["user"].str.replace(EMAIL_DOMAIN, "", regex=False),
            "Section":      section,
            column:         group[column],
        })
        path = os.path.join(output_dir, f"{_safe(column).lower()}_s{_safe(section)}.csv")
        out.to_csv(path, index=False)
        written.append(path)
        print(f"Saved {len(out)} row(s) -> {path}")
    return written


def build_master_roster(df_visits=None, rosters_dir=None, path=None):
    """
    Write ONE shareable roster — Student, SIS Login ID, Section, Class Time,
    Instructor — merged from every roster file in rosters/ (Canvas exports
    and Banner .xlsx alike). Another instructor drops this single file into
    their own ~/data/rosters/ and their dashboard can join sections, match
    office visits (Class Time = the meetings-form label) and build Canvas
    imports, with no other roster setup.

    Class Time / Instructor come from SECTION_INFO, else from existing
    roster values, else (Class Time only) learned from confidently-matched
    office visits.
    """
    rosters_dir = rosters_dir or ROSTERS_DIR
    path = path or os.path.join(rosters_dir, MASTER_ROSTER_NAME)
    df_roster, _ = load_roster(rosters_dir)
    if df_roster.empty:
        print("No roster loaded — add Canvas exports / class lists to", rosters_dir)
        return pd.DataFrame()

    def mode(series):
        series = series[series.astype(str).str.strip() != ""]
        return series.mode().iloc[0] if not series.empty else ""

    time_by_sec = df_roster.groupby("section")["class_time"].agg(mode).to_dict()
    inst_by_sec = df_roster.groupby("section")["instructor"].agg(mode).to_dict()
    if df_visits is not None and not df_visits.empty and "match_quality" in df_visits.columns:
        good = df_visits[df_visits["match_quality"].isin(["exact", "manual", "high"])]
        for sec, labels in good.groupby("roster_section")["section"]:
            if not time_by_sec.get(sec):
                top = labels.value_counts()
                if top.iloc[0] >= 2 and top.iloc[0] / top.sum() >= 0.7:
                    time_by_sec[sec] = top.index[0]
    for sec, info in SECTION_INFO.items():
        time_by_sec[sec] = info.get("class_time", time_by_sec.get(sec, ""))
        inst_by_sec[sec] = info.get("instructor", inst_by_sec.get(sec, ""))

    master = pd.DataFrame({
        "Student":      df_roster["name"],
        "SIS Login ID": df_roster["user"].str.replace(EMAIL_DOMAIN, "", regex=False),
        "Section":      df_roster["section"],
        "Class Time":   df_roster["section"].map(time_by_sec).fillna(""),
        "Instructor":   df_roster["section"].map(inst_by_sec).fillna(""),
    }).sort_values(["Section", "Student"]).reset_index(drop=True)
    master.to_csv(path, index=False)

    summary = (master.groupby(["Section", "Class Time", "Instructor"], dropna=False)
                     .size().rename("students").reset_index())
    print(f"✅ Wrote {len(master)} student(s) -> {path}")
    display(summary)
    missing = summary[summary["Class Time"] == ""]["Section"].tolist()
    if missing:
        print(f"ℹ️  No class time known for {missing} — add them to "
              f"dashboard_helpers.SECTION_INFO so office visits can be section-checked.")
    return master


def best_of_scores(df_latest, items, best_n, mode="avg_pct", missing_as_zero=False,
                   rosters_dir=None, scale_to=100, attempt="latest", df_all=None):
    """
    Combine several labs/quizzes into one grade per student: keep each
    student's best `best_n` of `items` (ranked by percentage, so quizzes with
    different point totals compare fairly) and drop the rest.

    mode:
      'avg_pct'    average percentage of the kept items, scaled to `scale_to`
                   (default 100 -> Canvas column out of 100; 10 -> out of 10, etc.)
      'sum_points' total raw points of the kept items           (Canvas column out of the
                                                                  sum of those items' totals)
    attempt: 'latest' (default) uses each student's most recent submitted attempt of an item;
      'best' uses their highest-scoring attempt (needs df_all, the every-attempt table).
    missing_as_zero: an item a student never submitted counts as 0% (it is
      dropped first if they have more than best_n items). If False, students
      are graded on what they submitted (best_n of those, or fewer).

    Returns (table, messages). table has one row per roster student with
    user, name, section, a % column per item, kept/dropped item lists,
    n_submitted and 'score'. Students with no submissions are included only
    when missing_as_zero is True (they get 0).
    """
    rosters_dir = rosters_dir or ROSTERS_DIR
    msgs = []
    items = list(items)
    if len(items) < 2:
        return pd.DataFrame(), ["Pick at least two labs/quizzes."]
    best_n = int(best_n)
    if not 1 <= best_n <= len(items):
        return pd.DataFrame(), [f"'Best' must be between 1 and {len(items)}."]

    df_roster, _ = load_roster(rosters_dir)
    if df_roster.empty:
        return pd.DataFrame(), [f"No roster loaded — add roster files to {rosters_dir}"]

    use_best = attempt == "best"
    if use_best and (df_all is None or df_all.empty):
        msgs.append("ℹ️  Every-attempt data not available — using each student's latest attempt.")
        use_best = False

    def _prep(src):
        r = src[src["lab"].astype(str).isin(items)].copy()
        r["score_pct"] = pd.to_numeric(r["score_pct"], errors="coerce").fillna(0.0)
        r["correct"] = pd.to_numeric(r.get("correct", 0), errors="coerce").fillna(0.0)
        r["total"] = pd.to_numeric(r.get("total", 0), errors="coerce").fillna(0.0)
        if "kind" in r.columns and r["kind"].nunique() > 1:
            # a quiz and a lab sharing an id: keep the quiz row for that student
            r = r.sort_values("kind").drop_duplicates(["user", "lab"], keep="last")
        return r

    rows = _prep(df_latest)
    if use_best:
        allr = _prep(df_all)
        # one row per student+item: the highest percentage (ties -> more points, then the later one)
        sort_cols = ["score_pct", "correct"] + (["timestamp"] if "timestamp" in allr.columns else [])
        best_rows = allr.sort_values(sort_cols).drop_duplicates(["user", "lab"], keep="last")
        chk = best_rows.merge(rows[["user", "lab", "score_pct"]], on=["user", "lab"],
                              how="left", suffixes=("", "_latest"))
        n_up = int((chk["score_pct"] > chk["score_pct_latest"].fillna(-1) + 1e-9).sum())
        msgs.append(f"ℹ️  Best attempt used: {n_up} student-item pair(s) score higher than their latest attempt.")
        rows = best_rows

    totals = rows.groupby("lab")["total"].max().reindex(items)
    if mode == "sum_points" and totals.dropna().nunique() > 1:
        msgs.append("⚠️  These items have different point totals "
                    f"({', '.join(f'{i}: {t:g}' for i, t in totals.items() if pd.notna(t))}), so a "
                    "points total depends on WHICH ones a student kept. Consider 'Average %' instead.")

    pct = rows.pivot_table(index="user", columns="lab", values="score_pct", aggfunc="max").reindex(columns=items)
    pts = rows.pivot_table(index="user", columns="lab", values="correct", aggfunc="max").reindex(columns=items)

    users = df_roster["user"] if missing_as_zero else pd.Index(pct.index).intersection(df_roster["user"])
    pct, pts = pct.reindex(users), pts.reindex(users)
    n_sub = pct.notna().sum(axis=1)

    out_rows = []
    for user in pct.index:
        p = pct.loc[user]
        cand = p.fillna(0.0) if missing_as_zero else p.dropna()
        # best first; ties broken by item order so the result is reproducible
        order = sorted(cand.index, key=lambda i: (-cand[i], items.index(i)))
        kept = order[:best_n]
        if mode == "sum_points":
            score = float(pts.loc[user, kept].fillna(0).sum()) if kept else 0.0
        else:
            score = float(cand[kept].mean()) * float(scale_to) / 100.0 if kept else 0.0
        out_rows.append({"user": user, "kept": ", ".join(kept),
                         "dropped": ", ".join(i for i in items if i not in kept),
                         "score": round(score, 2)})
    res = pd.DataFrame(out_rows)
    if res.empty:
        return pd.DataFrame(), ["No submissions for the selected items from roster students."]
    detail = pct.round(1).add_suffix(" %").reset_index()
    detail["n_submitted"] = detail["user"].map(n_sub).fillna(0).astype(int)
    table = (df_roster[["user", "name", "section"]].merge(detail, on="user")
                                                  .merge(res, on="user")
                                                  .sort_values(["section", "name"]).reset_index(drop=True))

    off_roster = set(rows["user"]) - set(df_roster["user"])
    if off_roster:
        msgs.append(f"⚠️  {len(off_roster)} submitter(s) not on any roster were left out")
    short = int((table["n_submitted"] < best_n).sum())
    if short:
        msgs.append(f"ℹ️  {short} student(s) submitted fewer than {best_n} of these — "
                    + ("missing ones count as 0%" if missing_as_zero else "graded on what they submitted"))
    return table, msgs


def export_best_of_for_canvas(df_latest, items, best_n, mode="avg_pct", missing_as_zero=False,
                              column=None, rosters_dir=None, output_dir=None, scale_to=100,
                              attempt="latest", df_all=None):
    """Write one Canvas import CSV per section with the best-N grade, plus a
    _details.csv (every item's %, what was kept/dropped) for checking — the
    details file is NOT for uploading. Returns the list of paths written."""
    output_dir = output_dir or CANVAS_EXPORT_DIR
    os.makedirs(output_dir, exist_ok=True)
    table, msgs = best_of_scores(df_latest, items, best_n, mode, missing_as_zero, rosters_dir,
                                 scale_to, attempt, df_all)
    for m in msgs:
        print(m)
    if table.empty:
        return []
    dropped_n = len(items) - int(best_n)
    column = column or (f"Quiz average (drop {dropped_n}, out of {scale_to:g})" if mode == "avg_pct"
                        else f"Quiz points (drop {dropped_n})")
    stem = _safe(column).lower()
    written = []
    for section, g in table.groupby("section"):
        out = pd.DataFrame({"Student": g["name"],
                            "SIS Login ID": g["user"].str.replace(EMAIL_DOMAIN, "", regex=False),
                            "Section": f"Section: {section}",
                            column: g["score"]})
        path = os.path.join(output_dir, f"{stem}_s{_safe(section)}.csv")
        out.to_csv(path, index=False)
        written.append(path)
        print(f"Saved {len(out)} row(s) -> {path}")
    details = os.path.join(output_dir, f"{stem}_details.csv")
    table.to_csv(details, index=False)
    unit = f"average scaled to {scale_to:g}" if mode == "avg_pct" else "raw points"
    print(f"ℹ️  Column '{column}' = best {best_n} of {len(items)} ({', '.join(items)}; "
          f"{dropped_n} lowest dropped; {attempt} attempt), {unit}. "
          f"Checking file (do NOT upload): {details}")
    return written


def _best_of_ui(df_latest, df_all=None):
    """Widgets for 'average of several quizzes, dropping the lowest N, scaled to a value' -> Canvas.
    Build one group at a time and Export it, or add several groups to a batch and export them together."""
    names = sorted(df_latest["lab"].astype(str).unique().tolist())
    quizzes = sorted(df_latest.loc[df_latest.get("kind", pd.Series("lab", index=df_latest.index)) == "quiz",
                                   "lab"].astype(str).unique()) if "kind" in df_latest.columns else []
    pick = widgets.SelectMultiple(options=names, value=tuple(quizzes), rows=min(8, max(4, len(names))),
                                  description="Items:", layout=widgets.Layout(width="300px"))
    drop = widgets.BoundedIntText(value=1 if len(quizzes) > 1 else 0, min=0, max=max(0, len(quizzes) - 1),
                                  description="Drop lowest:", layout=widgets.Layout(width="190px"))
    scale = widgets.BoundedFloatText(value=100, min=0.01, max=1000, step=1, description="Scale to:",
                                     layout=widgets.Layout(width="190px"))
    mode = widgets.Dropdown(options=[("Average % (scaled to the value at left)", "avg_pct"),
                                     ("Total raw points", "sum_points")],
                            description="Grade as:", layout=widgets.Layout(width="330px"))
    zero = widgets.Checkbox(value=False, description="Missing = 0%", indent=False,
                            tooltip="Off (default): an item a student never submitted is ignored, and a student "
                                    "with no submissions gets no grade. On: it counts as 0%.",
                            layout=widgets.Layout(width="140px"))
    attempt = widgets.Dropdown(options=[("Latest attempt", "latest"), ("Best attempt", "best")],
                               value="latest", description="Attempt:", layout=widgets.Layout(width="250px"),
                               disabled=df_all is None or df_all.empty)
    col = widgets.Text(description="Column:", layout=widgets.Layout(width="420px"),
                       placeholder="Canvas assignment name")
    prev_btn = widgets.Button(description="👀 Preview", layout=widgets.Layout(width="110px"))
    exp_btn = widgets.Button(description="📤 Export this group", button_style="success",
                             layout=widgets.Layout(width="190px"))
    add_btn = widgets.Button(description="➕ Add to batch", layout=widgets.Layout(width="140px"))
    clr_btn = widgets.Button(description="🗑 Clear batch", layout=widgets.Layout(width="130px"))
    expb_btn = widgets.Button(description="📤 Export whole batch", button_style="success",
                              layout=widgets.Layout(width="190px"))
    batch, batch_html, out = [], widgets.HTML(), widgets.Output()

    def _auto_name():
        n = len(pick.value)
        return (f"Quiz average (drop {drop.value}, out of {scale.value:g})" if mode.value == "avg_pct"
                else f"Quiz points (drop {drop.value})") if n else ""

    def _sync(change=None):
        n = len(pick.value)
        drop.max = max(0, n - 1)
        if drop.value > drop.max:
            drop.value = drop.max
        scale.disabled = mode.value != "avg_pct"
        if not col.value or col.value.startswith(("Quiz average (", "Quiz points (")):
            col.value = _auto_name()
    for w in (pick, drop, scale, mode):
        w.observe(_sync, names="value")
    _sync()

    def _cfg():
        n = len(pick.value)
        return dict(items=list(pick.value), best_n=n - int(drop.value), mode=mode.value,
                    missing_as_zero=zero.value, scale_to=float(scale.value),
                    attempt=attempt.value, column=col.value.strip() or None)

    def _show_batch():
        batch_html.value = ("<b>Batch:</b> " + ("(empty)" if not batch else "<br>".join(
            f"{k}. <code>{c['column'] or 'auto'}</code> — {', '.join(c['items'])} "
            f"(drop {len(c['items']) - c['best_n']}"
            + (f", out of {c['scale_to']:g}" if c['mode'] == 'avg_pct' else ", raw points")
            + f", {c['attempt']} attempt)"
            for k, c in enumerate(batch, 1))))

    def _preview(b=None):
        with out:
            clear_output(wait=True)
            c = _cfg()
            table, msgs = best_of_scores(df_latest, c["items"], c["best_n"], c["mode"],
                                         c["missing_as_zero"], scale_to=c["scale_to"],
                                         attempt=c["attempt"], df_all=df_all)
            for m in msgs:
                print(m)
            if table.empty:
                return
            sc = table["score"]
            print(f"{len(table)} student(s) · mean {sc.mean():.2f} · median {sc.median():.2f} · "
                  f"min {sc.min():.2f} · max {sc.max():.2f}")
            display(table.drop(columns=["user"]).head(25))
            if len(table) > 25:
                print(f"… {len(table) - 25} more in the details file after export")

    def _export(b=None):
        with out:
            clear_output(wait=True)
            export_best_of_for_canvas(df_latest, df_all=df_all, **_cfg())

    def _add(b=None):
        c = _cfg()
        if len(c["items"]) < 2:
            with out:
                clear_output(wait=True)
                print("Pick at least two items first.")
            return
        batch.append(c)
        _show_batch()

    def _clear(b=None):
        batch.clear()
        _show_batch()

    def _export_batch(b=None):
        with out:
            clear_output(wait=True)
            if not batch:
                print("Batch is empty — pick items and click ➕ Add to batch.")
                return
            for k, c in enumerate(batch, 1):
                print(f"── group {k} of {len(batch)} ──")
                export_best_of_for_canvas(df_latest, df_all=df_all, **c)
    prev_btn.on_click(_preview)
    exp_btn.on_click(_export)
    add_btn.on_click(_add)
    clr_btn.on_click(_clear)
    expb_btn.on_click(_export_batch)
    _show_batch()

    display(widgets.HTML("<br><b>Average of several quizzes → Canvas</b> "
                         "<span style='color:#666'>(⌘/Ctrl-click to pick items; each student's lowest "
                         "scores are dropped, ranked by %; scaled to the value you choose; "
                         "missing quizzes are ignored unless 'Missing = 0%' is ticked)</span>"))
    display(widgets.HBox([pick, widgets.VBox([widgets.HBox([drop, scale, zero]), widgets.HBox([mode, attempt]), col,
                                              widgets.HBox([prev_btn, exp_btn]),
                                              widgets.HBox([add_btn, clr_btn, expb_btn])])]))
    display(batch_html)
    display(out)


def build_canvas_export_ui(df_latest, df_visits=None, df_all=None):
    """Export tab, Canvas part: lab/quiz grades per section, office-visit
    counts per section, and the shareable master roster."""
    # ── lab / quiz scores ──
    if df_latest.empty:
        print("No lab/quiz data loaded.")
    else:
        lab_dd = widgets.Dropdown(
            options=sorted(df_latest["lab"].astype(str).unique().tolist()),
            description="Lab/Quiz:", layout=widgets.Layout(width="240px"))
        score_dd = widgets.Dropdown(
            options=[("Raw points (correct)", "correct"), ("Percentage (score_pct)", "score_pct")],
            description="Score as:", layout=widgets.Layout(width="230px"))
        lab_btn = widgets.Button(description="📤 Export for Canvas", button_style="success",
                                 layout=widgets.Layout(width="200px"))
        lab_out = widgets.Output()

        def _lab(b=None):
            with lab_out:
                clear_output(wait=True)
                export_for_canvas(df_latest, lab_dd.value, score_col=score_dd.value)
        lab_btn.on_click(_lab)
        display(widgets.HTML("<b>Lab / quiz grades → Canvas</b> (one file per section)"))
        display(widgets.HBox([lab_dd, score_dd, lab_btn]))
        display(lab_out)
        _best_of_ui(df_latest, df_all)

    # ── office visits ──
    if df_visits is None:
        df_visits = _visits_fallback()
    if df_visits is None or df_visits.empty:
        display(widgets.HTML("<br><b>Office-visit counts → Canvas</b>: no office-visit data "
                             "loaded — check the status lines above."))
    else:
        col_txt  = widgets.Text(value="Office Visits", description="Column:",
                                layout=widgets.Layout(width="260px"))
        rev_cb   = widgets.Checkbox(value=False, description="count 'review' matches")
        zero_cb  = widgets.Checkbox(value=False, description="write 0 for no visits")
        v_btn    = widgets.Button(description="📤 Export visits", button_style="success",
                                  layout=widgets.Layout(width="170px"))
        v_out    = widgets.Output()

        def _visits(b=None):
            with v_out:
                clear_output(wait=True)
                q = ("exact", "manual", "high") + (("review",) if rev_cb.value else ())
                export_visits_for_canvas(df_visits, column=col_txt.value.strip() or "Office Visits",
                                         qualities=q, include_zero=zero_cb.value)
        v_btn.on_click(_visits)
        display(widgets.HTML("<br><b>Office-visit counts → Canvas</b> (one file per section)"))
        display(widgets.HBox([col_txt, rev_cb, zero_cb, v_btn]))
        display(v_out)

    # ── master roster ──
    m_btn = widgets.Button(description="📋 Build master roster", button_style="info",
                           layout=widgets.Layout(width="210px"))
    m_out = widgets.Output()

    def _master(b=None):
        with m_out:
            clear_output(wait=True)
            build_master_roster(df_visits)
    m_btn.on_click(_master)
    display(widgets.HTML(f"<br><b>Shareable master roster</b> — writes "
                         f"<code>{MASTER_ROSTER_NAME}</code> to the rosters folder for "
                         f"other instructors"))
    display(m_btn)
    display(m_out)


# ══════════════════════════════════════════════════════════════════════════════
#  EXPORT
# ══════════════════════════════════════════════════════════════════════════════

def export(df_latest, lab="all"):
    """
    Export latest submissions to CSV. Includes quiz results, since they're
    merged into df_latest as ordinary rows (lab = quiz_id) by load_all().
    Usage: export(df_latest, 'Lab04')  or  export(df_latest)
    """
    if df_latest.empty:
        print("No data loaded.")
        return
    src   = df_latest if lab == "all" else df_latest[df_latest["lab"] == lab]
    fname = f"submissions_{lab}.csv"
    src.to_csv(fname, index=False)
    print(f"Saved {len(src)} rows -> {fname}")


# ══════════════════════════════════════════════════════════════════════════════
#  ONE-CALL ENTRY POINTS  (the notebook only needs:  import dashboard_helpers as dh; dh.dashboard())
# ══════════════════════════════════════════════════════════════════════════════
def dashboard(semester=None):
    """The whole Instructor Dashboard: Refresh button, Semester menu, status lines and the six tabs."""
    try:                                            # inline plots, plain styling (as the notebook did)
        import matplotlib
        matplotlib.use("module://matplotlib_inline.backend_inline")
        plt.style.use("default")
    except Exception:
        pass

    header = widgets.HTML()
    refresh_btn = widgets.Button(description="🔄 Refresh all data", button_style="primary",
                                 layout=widgets.Layout(width="200px"))
    semester_dd = widgets.Dropdown(options=list(SEMESTERS.keys()),
                                   value=semester if semester in SEMESTERS else DEFAULT_SEMESTER,
                                   description="Semester:", layout=widgets.Layout(width="220px"))
    status_out = widgets.Output()
    tabs_out = widgets.Output()
    _raw = {}   # unfiltered data from the last fetch — semester changes filter this, no re-fetch

    def fetch(_=None):
        """Hit Sheets/disk once, cache the unfiltered result, then render."""
        with status_out:
            clear_output(wait=True)
            df_all, df_latest, df_ca, df_quiz_status, messages = load_all()
            df_visits, visit_messages = load_office_visits()
            df_act, act_messages = load_student_activity()
            _raw.update(df_all=df_all, df_latest=df_latest, df_ca=df_ca,
                        df_quiz_status=df_quiz_status, df_visits=df_visits, df_act=df_act)
            for m in messages + visit_messages + act_messages:
                print(m)
        render()

    def render(_=None):
        """Filter the cached data to the selected semester and rebuild the tabs (no network/disk)."""
        if not _raw:
            return
        sem = semester_dd.value
        df_all     = filter_by_semester(_raw["df_all"],     "timestamp",    sem)
        df_latest  = filter_by_semester(_raw["df_latest"],  "timestamp",    sem)
        df_ca      = filter_by_semester(_raw["df_ca"],      "timestamp",    sem)
        df_visits  = filter_by_semester(_raw["df_visits"],  "timestamp_dt", sem)
        df_qstatus = filter_by_semester(_raw["df_quiz_status"], "timestamp", sem)
        df_act     = filter_activity_by_semester(_raw["df_act"], sem)

        def _kind(df, k):
            return df[df["kind"] == k] if "kind" in df.columns else df.iloc[0:0]
        labs_all,  labs_latest = _kind(df_all, "lab"),  _kind(df_latest, "lab")
        quiz_all,  quiz_latest = _kind(df_all, "quiz"), _kind(df_latest, "quiz")

        help_links = help_links_html()
        header.value = (
            f"<h1 style='margin-bottom:0;color:{NAVY};'>📊 Instructor Dashboard</h1>"
            f"<p style='color:#666;margin-top:2px;'>{sem} · last refreshed "
            f"{now_local():%b %d, %Y %I:%M %p} (ET)"
            + (f" · {help_links}" if help_links else "") + "</p>"
            f"<div style='background:#f4f7fa;border-left:4px solid {CHERRY};"
            f"padding:8px 12px;margin:6px 0 4px;color:#333;'>"
            f"<b>How to use:</b> 🔄 <b>Refresh all data</b> pulls the newest submissions, quizzes and "
            f"office visits (plus weekly hub hours) · read the ✅/⚠️ status lines · then pick a <b>tab</b> "
            f"below and narrow it with its <b>Section</b> menu.</div>")

        with tabs_out:
            clear_output(wait=True)
            outs = [widgets.Output() for _ in range(6)]
            tab = widgets.Tab(children=outs)
            for i, title in enumerate(["📚 Labs", "📝 Quizzes", "🏫 Office Visits",
                                       "👥 Student Activity", "🎓 CA Onboarding", "📤 Export"]):
                tab.set_title(i, title)
            display(tab)
            with outs[0]:
                build_dashboard(labs_all, labs_latest, item_label="Lab")
            with outs[1]:
                build_quiz_ui(quiz_all, quiz_latest, df_qstatus)
            with outs[2]:
                build_office_visits_ui(df_visits)
            with outs[3]:
                build_student_activity_ui(df_act, df_all)
            with outs[4]:
                build_ca_onboarding_ui(df_ca)
            with outs[5]:
                build_export_tab(df_latest, df_visits, df_all)

    refresh_btn.on_click(fetch)
    semester_dd.observe(render, names="value")
    display(widgets.VBox([header, widgets.HBox([refresh_btn, semester_dd]), status_out, tabs_out]))
    fetch()


def export_quiz(semester=None):
    """Quiz → Canvas export on its own: average of several quizzes (or labs), drop the lowest N,
    scale to any value, one group or a batch.  Loads the data itself — just call  dh.export_quiz()."""
    sem = semester if semester in SEMESTERS else DEFAULT_SEMESTER
    df_all, df_latest, df_ca, df_quiz_status, messages = load_all()
    for m in messages:                              # only things that need attention
        if m.lstrip().startswith(("❌", "⚠️")):
            print(m)
    if df_latest is None or df_latest.empty:
        print("No quiz/lab data loaded — check the messages above.")
        return
    df_latest = filter_by_semester(df_latest, "timestamp", sem)
    df_all = filter_by_semester(df_all, "timestamp", sem)
    if df_latest.empty:
        print(f"No submissions in {sem}.")
        return
    n_q = df_latest.loc[df_latest.get("kind", "") == "quiz", "lab"].nunique() if "kind" in df_latest.columns else 0
    display(widgets.HTML(f"<h3 style='color:{NAVY};margin-bottom:0'>📝 Quiz grades → Canvas "
                         f"<span style='font-weight:normal;color:#666'>· {sem} · {n_q} quiz(zes), "
                         f"{df_latest['user'].nunique()} student(s) · files go to <code>{CANVAS_EXPORT_DIR}</code></span></h3>"))
    _best_of_ui(df_latest, df_all)
