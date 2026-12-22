#!/usr/bin/env python3
"""token_ledger.py: measure token spend from local Claude Code and Codex transcripts.

Reads (never writes) local transcripts and, when present, rloop and cfastlane records.
In project mode (--project NAME), writes one row per model call to <out>/ledger.csv, breakdowns by
provider/model, model tier, role, day, Run and bead, and <out>/report.md with an API list-price
estimate from prices.json. In unmapped audit mode (--unmapped-top N / --diagnose-unmapped), prints
the top unmapped working directories and project slugs ranked by API USD and call count, plus a
model-tier mix summary.

Usage: token_ledger.py --project NAME [--repo PATH] [--out DIR] [--since YYYY-MM-DD] [...]
       token_ledger.py --unmapped-top N [--projects-map FILE] [--since YYYY-MM-DD] [...]
"""
import argparse
import collections
import csv
import datetime as dt
import glob
import ipaddress
import json
import os
import re
import stat
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Project paths named in tool calls; group 1 is the top-level name under a project root. Under /var/tmp
# the compressed/ and fast/ volumes and rloop-units/ are containers, never project names themselves.
DEFAULT_REF_RE = (r'(?:/home/[^/\s"\']+/(?:p|projects)/|/var/tmp/(?:(?:compressed|fast)/)?(?:rloop-units/)?'
                  r'(?!(?:compressed|fast|rloop-units)(?![\w.-])))([A-Za-z][\w.-]*)')
VAR_TMP = Path('/var/tmp')
RUN_ID_RE = re.compile(r'\.rloop/runs/(\d{8}T\d{6}\.\d+Z-\d+)')
SKIP_PROMPT = ('<command-', '<local-command', '<system-reminder>', '[Request interrupted', '<task-notification')
CODEX_INJECTED = ('# AGENTS.md instructions', '<environment_context>', '<user_instructions>', '<permissions',
                  '<INSTRUCTIONS>', '<skills', '<turn_aborted>', '<recommended_plugins>')
# Roles that belong to an rloop Run: only these may be attributed to a Run by time window.
# Claude transcript entrypoints seen so far. Extend these from real transcripts; an unmapped value is
# reported and its sessions are classified by their prompt alone, never by a Run's time window.
INTERACTIVE_ENTRY = {'cli'}       # a session a person drives
HEADLESS_ENTRY = {'sdk-cli'}      # claude -p: Run seats, panel readers, probes
RUN_ROLES = {'rloop Manager', 'rloop Implementer', 'rloop Reviewer', 'rloop adviser', 'probe', 'other (repo cwd)'}
COLS = ['provider', 'model', 'role', 'seat', 'run', 'bead', 'attribution', 'day', 'ts', 'session',
        'input_uncached', 'cache_write_5m', 'cache_write_1h', 'cache_write_untiered', 'cache_read', 'output',
        'reasoning_in_output', 'fast', 'web_searches', 'long_context', 'weight', 'usd', 'effort']
NUM = COLS[10:17] + ['web_searches', 'weight', 'usd']
REVIEW_PROMPT = re.compile(r'^You are a code reviewer in a fast lane\. Read the review brief (.+?) in full first and follow it\.')
SESSION_ID = re.compile(r'^session id: *([A-Za-z0-9-]+)\s*$')
REVIEW_SEATS = ('opus', 'fable', 'sol', 'astra', 'grok', 'neon')

EMAIL_RE = re.compile(
    r'(?<![>A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@'
    r'(?:[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}|[A-Za-z0-9-]+)(?![A-Za-z0-9.])'
)
URL_CRED_RE = re.compile(r'(://)[^/@\s]+@')
URL_HOST_RE = re.compile(r'((?:https?|ssh|git|ftp|sftp)://(?:<redacted>@)?)(?:\[[^\]]+\]|[^/\s:@]+)', re.I)
IPV4_RE = re.compile(r'(?<![0-9.])\d{1,3}(?:\.\d{1,3}){3}(?![0-9.])')
IPV6_CAND_RE = re.compile(
    r'(?<![0-9A-Fa-f:])\[(?:[0-9A-Fa-f.]*:){2,}[0-9A-Fa-f.:]*(?:%[A-Za-z0-9_.-]+)?\]'
    r'|(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f.]*:){2,}[0-9A-Fa-f.:]*(?:%[A-Za-z0-9_.-]+)?(?![0-9A-Fa-f:])'
)
ENC_IPV4_RE = re.compile(r'(?<![0-9A-Za-z])(\d{1,3})-(\d{1,3})-(\d{1,3})-(\d{1,3})(?![0-9A-Za-z])')
ENC_IPV6_COMP_RE = re.compile(
    r'(?<![0-9A-Za-z])(?:[0-9a-fA-F]{1,4}(?:-[0-9a-fA-F]{1,4})*)?--(?:[0-9a-fA-F]{1,4}(?:-[0-9a-fA-F]{1,4})*)?(?![0-9A-Za-z])'
)
ENC_IPV6_FULL_RE = re.compile(r'(?<![0-9A-Za-z])(?:[0-9a-fA-F]{1,4}-){7}[0-9a-fA-F]{1,4}(?![0-9A-Za-z])')
DNS_HOST_RE = re.compile(
    r'(?<![<A-Za-z0-9.])(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z][A-Za-z0-9-]{0,61}\.?(?![A-Za-z0-9.])'
)
FILE_EXTS = frozenset({
    'py', 'js', 'jsx', 'ts', 'tsx', 'rs', 'go', 'c', 'h', 'cc', 'cpp', 'hpp', 'java', 'rb', 'bash', 'zsh',
    'md', 'txt', 'rst', 'json', 'jsonl', 'toml', 'yaml', 'yml', 'xml', 'html', 'css', 'scss', 'sql',
    'csv', 'tsv', 'ini', 'cfg', 'conf', 'env', 'lock', 'log', 'out', 'err', 'test', 'bak', 'tmp',
    'tar', 'gz', 'tgz', 'zip', 'xz', 'bz2', 'pdf', 'png', 'jpg', 'jpeg', 'svg', 'webp', 'epub', 'wasm', 'bin',
})
SECRET_TOKEN_RE = re.compile(
    r'\b(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}'
    r'|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{20,}|AKIA[0-9A-Z]{16})\b'
)
SECRET_KV_RE = re.compile(r'(?i)\b(token|secret|password|passwd|api[_-]?key|bearer)=([^/\s&]+)')
WIN_HOME_RE = re.compile(r'(?i)^[A-Za-z]:/Users/[^/]+(?=/|$)')
WIN_HOME_ANY_RE = re.compile(r'(?i)[A-Za-z]:[/\\]Users[/\\][^/\s\\]+(?=[/\\]|$)')
UNIX_HOME_RE = re.compile(r'(?i)^(?:/(?:home|Users)/[^/]+|/root)(?=/|$)')
NESTED_HOME_RE = re.compile(r'(?i)(/(?:home|Users)/)[^/\s]+(?=/|$)')
NESTED_ROOT_RE = re.compile(r'(?<=[^\s])/root(?=/|$)')
UNC_HOST_RE = re.compile(r'^//[^/]+')
ENC_HOME_PREFIX_RE = re.compile(r'(?i)^(?:[A-Za-z]--Users|-(?:home|Users))-(.+)$')
ENC_HOME_TOKEN_RE = re.compile(r'(?i)(?<![A-Za-z0-9])(?:[A-Za-z]--Users|-(?:home|Users))-[^\s/]+')
ENC_KNOWN_ROOT_RE = re.compile(
    r'-(p|projects|src|code|repos|work|var|tmp|opt|mnt|srv|Desktop|Documents|Downloads)(?=-|$)'
)
HOME_USER_RE = re.compile(r'(?i)(?:^|[/\\])(?:home|Users)[/\\]([^/\\]+)(?=[/\\]|$)')
FORMULA_PREFIXES = ('=', '+', '-', '@', '\t', '\r', '\n')
CODEX_USAGE_KEYS = ('input_tokens', 'cached_input_tokens', 'cache_write_input_tokens',
                    'output_tokens', 'reasoning_output_tokens', 'total_tokens')


def parse_bound(val, is_until=False, now=None):
    """Parse --since / --until as YYYY-MM-DD, ISO-8601 timestamp, or relative duration (e.g. 7d, 24h)."""
    s = (val or '').strip()
    if not s:
        raise ValueError('empty date bound')
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', s):
        d = dt.date.fromisoformat(s)
        if is_until:
            return dt.datetime(d.year, d.month, d.day, 23, 59, 59, 999999, tzinfo=dt.timezone.utc)
        return dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc)
    m = re.fullmatch(r'(\d+)([wdhmWDHM])', s)
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        if n <= 0:
            raise ValueError(f'duration must be positive: {val!r}')
        ref = now or dt.datetime.now(dt.timezone.utc)
        try:
            delta = {'w': dt.timedelta(weeks=n), 'd': dt.timedelta(days=n),
                     'h': dt.timedelta(hours=n), 'm': dt.timedelta(minutes=n)}[unit]
            return ref - delta
        except OverflowError:
            raise ValueError(f'duration out of range: {val!r}') from None
    if 'T' in s or ' ' in s:
        t = parse_ts(s)
        if t is not None:
            return t.astimezone(dt.timezone.utc)
    raise ValueError(f'expected YYYY-MM-DD, ISO-8601 timestamp, or relative duration (e.g. 7d, 24h): {val!r}')


def default_out(project):
    """/var/tmp/compressed/NAME-usage where that volume exists, else /var/tmp/NAME-usage."""
    base = VAR_TMP
    return (base / 'compressed' if (base / 'compressed').is_dir() else base) / f'{project}-usage'


def parse_args(argv):
    a = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    a.add_argument('--project', help='key matched (case-insensitive) in cwds and Claude project dir names')
    a.add_argument('--unmapped-top', type=int, default=None, metavar='N',
                   help='diagnostic mode: list top N unmapped directories and project slugs by API USD and calls')
    a.add_argument('--diagnose-unmapped', action='store_true',
                   help='diagnostic mode shorthand for --unmapped-top 20')
    a.add_argument('--projects-map', metavar='FILE',
                   help='TSV file mapping known projects to patterns (pattern<TAB>project, for --unmapped-top)')
    a.add_argument('--repo', action='append', default=[],
                   help='repo whose .rloop/runs and .beads to read (repeatable; default: every project dir that has .rloop/runs)')
    a.add_argument('--bead-re', help='regex for tracker ids (default: the id prefixes found in the repos\' .beads/issues.jsonl)')
    a.add_argument('--out', help='output dir (default: /var/tmp/compressed/NAME-usage when /var/tmp/compressed '
                                 'exists, else /var/tmp/NAME-usage in project mode; optional in diagnostic mode)')
    a.add_argument('--prices', default=str(HERE / 'prices.json'))
    a.add_argument('--claude-root', default='~/.claude/projects')
    a.add_argument('--codex-root', default='~/.codex/sessions')
    a.add_argument('--cfastlane-root', type=Path, action='append', default=[], metavar='DIR',
                   help='search this manager directory for packet-* records (repeatable, replaces default search)')
    a.add_argument('--mixed-dir', action='append',
                   help='Claude project dir holding sessions of many projects (default: the encoded $HOME)')
    a.add_argument('--assistant-share', type=float, default=0.5,
                   help='a mixed-dir session counts when at least this share of its project-path tool refs are NAME')
    a.add_argument('--include-session', action='append', default=[], help='count this mixed-dir session regardless')
    a.add_argument('--exclude-session', action='append', default=[], help='never count this session')
    a.add_argument('--ref-re', default=DEFAULT_REF_RE, help='regex for project paths in tool calls (group 1 = name)')
    a.add_argument('--since', help='start UTC bound: YYYY-MM-DD, ISO-8601 timestamp, or relative duration (e.g. 7d, 24h)')
    a.add_argument('--until', help='end UTC bound: YYYY-MM-DD, ISO-8601 timestamp, or relative duration (e.g. 24h)')
    o = a.parse_args(argv)
    if o.diagnose_unmapped and o.unmapped_top is None:
        o.unmapped_top = 20
    if o.unmapped_top is not None and o.unmapped_top <= 0:
        a.error('--unmapped-top must be a positive integer')
    if not o.project and o.unmapped_top is None:
        a.error('either --project or --unmapped-top / --diagnose-unmapped is required')
    if o.projects_map:
        pm = Path(os.path.expanduser(o.projects_map))
        if not pm.is_file():
            a.error(f'--projects-map file not found: {o.projects_map}')
        o.projects_map = pm
    now = dt.datetime.now(dt.timezone.utc)
    o.since_dt, o.until_dt = None, None
    if o.since is not None:
        try:
            o.since_dt = parse_bound(o.since, is_until=False, now=now)
        except (ValueError, OverflowError) as e:
            a.error(f'invalid --since: {e}')
    if o.until is not None:
        try:
            o.until_dt = parse_bound(o.until, is_until=True, now=now)
        except (ValueError, OverflowError) as e:
            a.error(f'invalid --until: {e}')
    if o.since_dt is not None and o.until_dt is not None and o.since_dt > o.until_dt:
        a.error('--since must not be after --until')
    o.key = o.project.lower() if o.project else ''
    o.out = Path(o.out) if o.out else (default_out(o.project) if o.project and o.unmapped_top is None else None)
    o.claude_root = Path(os.path.expanduser(o.claude_root))
    o.codex_root = Path(os.path.expanduser(o.codex_root))
    o.dir_key = re.sub(r'[^a-z0-9]', '-', o.key) if o.key else ''  # Claude names a project dir after its cwd, every non-alphanumeric as '-'
    o.mixed_dir = o.mixed_dir or [re.sub(r'[^a-zA-Z0-9]', '-', str(Path.home()))]
    o.custom_ref_re = o.ref_re != DEFAULT_REF_RE
    o.ref_re = re.compile(o.ref_re)
    return o


def utc_day(ts):
    """The UTC calendar day of a stamp (callers have checked that it parses)."""
    return parse_ts(ts).astimezone(dt.timezone.utc).strftime('%Y-%m-%d')


def in_window_dt(o, t):
    t = t.astimezone(dt.timezone.utc)
    if o.since_dt is not None and t < o.since_dt:
        return False
    if o.until_dt is not None and t > o.until_dt:
        return False
    return True


def in_window(o, ts):
    return in_window_dt(o, parse_ts(ts))


def text_of(c):
    if isinstance(c, str):
        return c
    return ' '.join(x.get('text', '') for x in c or [] if isinstance(x, dict) and x.get('type') in ('text', 'input_text'))


def parse_ts(s):
    """An aware datetime, or None for a missing or malformed stamp; a naive stamp is taken as UTC."""
    try:
        t = dt.datetime.fromisoformat(s.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def transcript_paths(paths, notes=None):
    """Keep pathname aliases for session IDs, with a direct pathname first where possible."""
    selected = {}
    for path in map(Path, paths):
        try:
            info = path.stat()
        except OSError:
            if notes is not None:
                notes['unreadable or dangling transcript files skipped'] += 1
            continue
        if not stat.S_ISREG(info.st_mode):
            continue
        key = (info.st_dev, info.st_ino)
        aliases = selected.setdefault(key, [])
        if aliases and aliases[0].resolve() != aliases[0].absolute() and path.resolve() == path.absolute():
            aliases.insert(0, path)
        else:
            aliases.append(path)
    return selected.values()


def reasoning_effort(*sources):
    for source in sources:
        for key in ('effort', 'reasoning_effort'):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value
        output_config = source.get('output_config')
        if isinstance(output_config, dict) and isinstance(output_config.get('effort'), str):
            return output_config['effort']
    return ''


# ---------- cfastlane packets ----------

def packet_configs(o):
    if o.cfastlane_root:
        roots = o.cfastlane_root
    else:
        roots = [root for base in (VAR_TMP, VAR_TMP / 'compressed', VAR_TMP / 'fast')
                 for root in base.glob('*-manager') if o.key in root.name.lower()]
    return sorted({path for root in roots for path in root.glob('packet-*/config.json')})


def session_id(log):
    try:
        with log.open(encoding='utf-8', errors='replace') as stream:
            return next((m[1] for line in stream if (m := SESSION_ID.match(line))), '')
    except OSError:
        return ''


def review_launches(packet):
    """Find the recorded output and prompt snapshot for each launch, including retries."""
    default_brief = packet / 'review-brief.md'
    try:
        default_prompt = default_brief.resolve()
    except (OSError, RuntimeError):
        default_prompt = default_brief
    outputs = {path.resolve(): default_prompt for path in (packet / 'review', *packet.glob('review-*'))
               if path.is_dir() and path.resolve().is_relative_to(packet)}
    try:
        lines = (packet / 'review-launches.jsonl').read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
            output = Path(row['out']).resolve()
            brief = Path(row.get('verified_brief') or default_brief)
            if brief.parent.resolve() == packet:
                outputs[output] = brief.resolve()
        except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError):
            continue
    return sorted(outputs.items())


class LaneRecords:
    def __init__(self, o):
        self.sessions = collections.defaultdict(set)
        self.briefs = collections.defaultdict(lambda: collections.defaultdict(list))
        self.neon = {}
        for config in packet_configs(o):
            try:
                worktree = json.loads(config.read_text(encoding='utf-8'))['worktree']
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if not isinstance(worktree, str) or o.key not in worktree.lower():
                continue
            packet = config.parent.resolve()
            for log in packet.glob('turns/*/session/err'):
                if sid := session_id(log):
                    self.sessions[sid].add(('cfastlane combined session', ''))
            for output, brief in review_launches(packet):
                for seat in REVIEW_SEATS:
                    folder = output / seat
                    try:
                        unit = (folder / 'unit').stat()
                    except OSError:
                        continue
                    if not stat.S_ISREG(unit.st_mode):
                        continue
                    if sid := session_id(folder / 'err'):
                        self.sessions[sid].add(('cfastlane reviewer', seat))
                    try:
                        ended = (folder / 'exit').stat().st_mtime
                    except OSError:
                        ended = float('inf')
                    self.briefs[brief][seat].append((sid, unit.st_mtime, ended))
                answer = output / 'neon' / 'answer.md'
                try:
                    info = answer.stat()
                except OSError:
                    continue
                mtime_dt = dt.datetime.fromtimestamp(info.st_mtime, dt.timezone.utc)
                day = mtime_dt.date().isoformat()
                if stat.S_ISREG(info.st_mode) and in_window_dt(o, mtime_dt):
                    self.neon[answer] = (day, info.st_size)

    def reviewer_from_prompt(self, prompt, model, provider, started):
        match = REVIEW_PROMPT.match(prompt.lstrip())
        if not match:
            return ''
        path = Path(match[1])
        seats = self.briefs.get(path)
        if seats is None:
            try:
                seats = self.briefs.get(path.resolve(), {})
            except (OSError, ValueError, RuntimeError):
                return ''
        provider_seats = ('opus', 'fable') if provider == 'claude' else ('sol', 'astra')
        compatible = [seat for seat in provider_seats if seat in seats]
        seat = compatible[0] if len(compatible) == 1 else seat_of(model)
        launches = seats[seat] if seat in compatible else []
        if len(launches) > 1:
            # Older launchers reused review-brief.md for retries. Match the transcript to its launch.
            start = parse_ts(started)
            if start is None:
                return ''
            stamp = start.timestamp()
            launches = [launch for launch in launches if launch[1] <= stamp <= launch[2]]
        return seat if len(launches) == 1 and not launches[0][0] else ''

    def role(self, sessions, prompt, model, provider, started):
        for sid in sessions:
            roles = self.sessions.get(sid)
            if roles:
                return next(iter(roles)) if len(roles) == 1 else ('', '')
        seat = self.reviewer_from_prompt(prompt, model, provider, started)
        return ('cfastlane reviewer', seat) if seat else ('', '')


# ---------- rloop Runs ----------

def discover(o, cwds):
    """Run repos (dirs with .rloop/runs) and tracker dirs (with .beads) among the project's cwds and their parents.
    Panel clones carry .beads but never .rloop, which git ignores, so they never count as Run repos."""
    runs_dirs, bead_dirs = set(), set()
    cands = set(cwds) | {os.path.expanduser(f'~/p/{o.project}'), os.path.expanduser(f'~/projects/{o.project}')}
    for c in cands | set(o.repo):
        p = Path(os.path.expanduser(c))
        while o.key in str(p).lower() and p != p.parent:
            if (p / '.beads' / 'issues.jsonl').is_file():
                bead_dirs.add(os.path.realpath(p))
            if (p / '.rloop' / 'runs').is_dir():
                runs_dirs.add(os.path.realpath(p))
                break
            p = p.parent
    if o.repo:
        runs_dirs = {os.path.realpath(os.path.expanduser(r)) for r in o.repo}
    return sorted(runs_dirs), sorted(bead_dirs | runs_dirs)


def tracker_ids(dirs):
    ids = set()
    for d in dirs:
        f = Path(d) / '.beads' / 'issues.jsonl'
        if f.is_file():
            for line in f.open(encoding='utf-8', errors='replace'):
                try:
                    ids.add(json.loads(line).get('id', ''))
                except ValueError:
                    pass
    ids.discard('')
    return ids


def load_runs(repos, find_bead):
    runs, seat_of_session = {}, {}
    for d in sorted(p for r in repos for p in (Path(r) / '.rloop' / 'runs').glob('*/')):
        rid, files = d.name, {p.name: p for p in d.iterdir() if p.is_file()}
        try:
            start = dt.datetime.strptime(rid[:15], '%Y%m%dT%H%M%S').replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
        end = max([dt.datetime.fromtimestamp(p.stat().st_mtime, dt.timezone.utc) for p in files.values()] or [start])
        bead = '(pick only; no brief)'
        if 'task-1.md' in files:
            t1 = files['task-1.md'].read_text(encoding='utf-8', errors='replace')
            first = t1.splitlines()[0] if t1 else ''
            bead = find_bead(first) or find_bead(t1) or 'no tracker id: ' + first.lstrip('# ')[:50]
        status = ''
        if 'finished.md' in files:
            status = files['finished.md'].read_text(encoding='utf-8', errors='replace').split('\n', 1)[0].replace('STATUS: ', '').strip()
        mgr = files['session'].read_text(encoding='utf-8', errors='replace').strip() if 'session' in files else ''
        err_tok = 0
        for name, p in files.items():
            if name.endswith('.err'):
                txt = p.read_text(encoding='utf-8', errors='replace')
                m = re.search(r'^session id: (\S+)', txt, re.M)
                if m:
                    seat_of_session[m.group(1)] = rid
                err_tok += sum(int(x.replace(',', '')) for x in re.findall(r'^tokens used\n([\d,]+)', txt, re.M))
        runs[rid] = dict(start=start, end=end, bead=bead, status=status, mgr=mgr, err_tok=err_tok,
                         repo=os.path.realpath(d.parent.parent.parent),
                         rounds=sum(1 for n in files if re.fullmatch(r'implementer-\d+\.out', n)))
    return runs, seat_of_session


def home_of(cwd):
    m = re.match(r'/home/[^/]+', cwd or '')
    return m.group(0) if m else ''


def window_run(runs, ts, cwd):
    """The one Run of the session's own repo whose window holds ts. Overlapping Runs are ambiguous: none."""
    t, rc = parse_ts(ts), os.path.realpath(cwd) if cwd else ''
    hit = [rid for rid, r in runs.items()
           if t and r['start'] <= t <= r['end'] and (rc == r['repo'] or rc.startswith(r['repo'] + '/'))]
    if len(hit) == 1:
        return hit[0], 'time window'
    return '', 'time window overlap (no Run)' if hit else ''


# ---------- roles ----------

def prompt_role(p, repo_cwd=True):
    head = p[:500]
    if 'You are the Manager of an rloop Run' in head:
        return 'rloop Manager'
    if p.startswith('/goal implement the task') or 'You are the Implementer of an rloop' in head:
        return 'rloop Implementer'
    if re.search(r'independent Reviewers? of an rloop Round', head):
        return 'rloop Reviewer'
    if p.strip() == '/usage' or re.match(r'\s*Reply with the single word', p):
        return 'probe'
    if 'manager-brief' in head:
        return 'delegate manager'
    if repo_cwd and re.search(r'\b(advis|consultation)', p[:200], re.I):  # rloop Consultations run in the repo
        return 'rloop adviser'
    return ''


SEATS = ('fable', 'opus', 'sonnet', 'haiku', 'mythos', 'astra', 'sol', 'gemini', 'grok')
SEAT_RES = tuple((s, re.compile(r'(?:^|[-_/.])' + re.escape(s) + r'(?:$|[-_/.0-9\[])')) for s in SEATS)


def seat_of(model):
    m = (model or '').replace(' [advisor]', '').lower()
    return next((s for s, rx in SEAT_RES if rx.search(m)), model)


def tier_of(model):
    m = (model or '').replace(' [advisor]', '').lower()
    return next((s for s, rx in SEAT_RES if rx.search(m)), 'other')


# ---------- path masking and projects.tsv ----------

def _mask_ipv4(m):
    parts = m.group(0).split('.')
    return '<ip>' if all(0 <= int(p) <= 255 for p in parts) else m.group(0)


def _mask_ipv6(m):
    raw = m.group(0)
    core = raw
    if core.startswith('[') and core.endswith(']'):
        core = core[1:-1]
    core = core.split('%', 1)[0]
    if ':' not in core:
        return raw
    try:
        ipaddress.IPv6Address(core)
        return '<ip>'
    except ValueError:
        return raw


def _mask_dns_host(m):
    raw = m.group(0)
    labels = raw.rstrip('.').split('.')
    if len(labels) == 2 and not raw.endswith('.') and labels[-1].lower() in FILE_EXTS:
        return raw
    return '<host>'


def _mask_enc_ipv4(m):
    return '<ip>' if all(0 <= int(g) <= 255 for g in m.groups()) else m.group(0)


def _mask_enc_ipv6(m):
    raw = m.group(0)
    if not any(ch.isdigit() for ch in raw):
        return raw
    cand = raw.replace('--', '::').replace('-', ':')
    try:
        ipaddress.IPv6Address(cand)
        return '<ip>'
    except ValueError:
        return raw


def _mask_encoded_home_seg(d):
    """Mask all Claude-encoded home directory markers inside one segment (including hyphenated usernames)."""
    enc_home = re.sub(r'[^a-zA-Z0-9]', '-', str(Path.home()))
    if enc_home and (d == enc_home or d.startswith(enc_home + '-')):
        d = '~' + d[len(enc_home):]
    else:
        m = ENC_HOME_PREFIX_RE.match(d)
        if m:
            rest = m.group(1)
            rm = ENC_KNOWN_ROOT_RE.search(rest)
            if rm:
                d = '~' + rest[rm.start():]
            elif '-' not in rest:
                d = '~'
            else:
                d = '~-<encoded>'
        elif d == '-root' or d.startswith('-root-'):
            d = '~' + d[5:]

    def _mask_embedded(m):
        rest = m.group(1)
        rm = ENC_KNOWN_ROOT_RE.search(rest)
        if rm:
            return '-~' + rest[rm.start():]
        return '-~' if '-' not in rest else '-~-<encoded>'

    while True:
        prev = d
        if enc_home and ('-' + enc_home.lstrip('-')) in d:
            needle = '-' + enc_home.lstrip('-')
            d = d.replace(needle + '-', '-~-').replace(needle, '-~')
        d = re.sub(r'(?i)-(?:home|Users)-([^/\s]+)', _mask_embedded, d)
        d = re.sub(r'(?i)-root(?=-|$)', '-~', d)
        if d == prev:
            break
    return sanitize_encoded_dir(d)


def sanitize_encoded_dir(d):
    """Redact dash-encoded IPv4 and IPv6 addresses inside encoded Claude project dir names."""
    if not d:
        return ''
    d = ENC_IPV6_FULL_RE.sub(_mask_enc_ipv6, d)
    d = ENC_IPV6_COMP_RE.sub(_mask_enc_ipv6, d)
    d = ENC_IPV4_RE.sub(_mask_enc_ipv4, d)
    return d


def sanitize_text(s):
    """Strip credentials, hostnames, emails, IPv4/IPv6 addresses, embedded home paths and secrets."""
    if not s:
        return ''
    s = URL_CRED_RE.sub(r'\1<redacted>@', s)
    s = URL_HOST_RE.sub(r'\1<host>', s)
    s = SECRET_KV_RE.sub(r'\1=<redacted>', s)
    s = EMAIL_RE.sub('<email>', s)
    s = IPV6_CAND_RE.sub(_mask_ipv6, s)
    s = IPV4_RE.sub(_mask_ipv4, s)
    s = DNS_HOST_RE.sub(_mask_dns_host, s)
    s = SECRET_TOKEN_RE.sub('<secret>', s)
    return s


def sanitize_label(s):
    """Mask any embedded home/UNC/encoded-home paths and redact sensitive identifiers in a label."""
    if not s:
        return ''
    p = s.strip()
    if p.startswith(('/', '\\', '~')) or re.match(r'^[A-Za-z]:[/\\]', p) or ENC_HOME_PREFIX_RE.match(p):
        return mask_path(p) if not ENC_HOME_PREFIX_RE.match(p) else mask_path('', p)
    t = WIN_HOME_ANY_RE.sub('~', s)
    t = NESTED_HOME_RE.sub(r'\1<user>', t)
    t = NESTED_ROOT_RE.sub('/<root>', t)
    t = ENC_HOME_TOKEN_RE.sub(lambda m: _mask_encoded_home_seg(m.group(0)), t)
    return sanitize_text(t)


def mask_path(cwd, fallback_dir=''):
    """Normalize a working directory or encoded project dir, stripping usernames and hostnames."""
    if cwd:
        p = cwd.strip().replace('\\', '/')
        if p.startswith('//'):
            p = UNC_HOST_RE.sub('//<host>', p)
        else:
            home = str(Path.home()).replace('\\', '/').rstrip('/')
            if home and (p == home or p.startswith(home + '/')):
                p = '~' + p[len(home):]
            else:
                p = WIN_HOME_RE.sub('~', p)
                p = UNIX_HOME_RE.sub('~', p)
        p = WIN_HOME_ANY_RE.sub('~', p)
        p = NESTED_HOME_RE.sub(r'\1<user>', p)
        p = NESTED_ROOT_RE.sub('/<root>', p)
        segs = p.split('/')
        for i, seg in enumerate(segs):
            if not seg:
                continue
            low = seg.lower()
            if (ENC_HOME_PREFIX_RE.match(seg) or '-home-' in low or '-users-' in low
                    or '--users-' in low or low == '-root' or '-root-' in low or low.endswith('-root')):
                segs[i] = _mask_encoded_home_seg(seg)
        p = '/'.join(segs)
        if len(p) > 1 and not p.startswith('//'):
            p = p.rstrip('/')
        elif p.startswith('//') and len(p) > 2:
            p = p.rstrip('/')
        if p == '~/':
            p = '~'
        return sanitize_text(p)
    if fallback_dir:
        d = _mask_encoded_home_seg(fallback_dir.strip())
        return sanitize_text(d)
    return '(unknown)'


def _sanitize_ref_slug(val, raw_cwd):
    """Sanitize a slug extracted by --ref-re through mask_path + sanitize_text and strip home usernames."""
    if not val:
        return ''
    home_users = {m.group(1) for m in HOME_USER_RE.finditer(raw_cwd or '') if m.group(1)}
    local_user = Path.home().name
    if local_user:
        home_users.add(local_user)
    s = val.strip()
    for u in sorted(home_users, key=len, reverse=True):
        if s.lower() == u.lower():
            return '<user>'
        s = re.sub(r'(?i)(?<![A-Za-z0-9_-])' + re.escape(u) + r'(?![A-Za-z0-9_-])', '<user>', s)
    if any(ch in s for ch in ('/', '\\')) or ENC_HOME_PREFIX_RE.match(s):
        return mask_path(s) if any(ch in s for ch in ('/', '\\')) else mask_path('', s)
    return sanitize_label(s)


def slug_of(raw_cwd, masked_cwd, ref_re, custom_ref_re=False):
    """Derive a concise project slug from a working directory for projects.tsv updates."""
    if custom_ref_re and raw_cwd:
        m = ref_re.search(raw_cwd)
        if m:
            return _sanitize_ref_slug(m.group(1), raw_cwd)
    if masked_cwd == '~':
        return '(home)'
    m = re.match(r'^~/(?:p|projects|src|code|repos|work)/([^/]+)', masked_cwd)
    if m:
        return sanitize_label(m.group(1))
    m = re.match(r'^/var/tmp/(?:(?:compressed|fast|rloop-units)/)?([^/]+)', masked_cwd)
    if m:
        return sanitize_label(m.group(1))
    m = re.match(r'^~-(?:p|projects|src|code|repos|work)-(.+)$', masked_cwd)
    if m:
        return sanitize_label(m.group(1))
    if raw_cwd:
        m = ref_re.search(raw_cwd)
        if m:
            return _sanitize_ref_slug(m.group(1), raw_cwd)
    parts = [p for p in masked_cwd.split('/') if p and p != '~']
    return sanitize_label(parts[-1]) if parts else '(unknown)'


def load_projects_map(path):
    """Parse projects.tsv into ordered (pattern_lower, project) literal substring rules.

    Matches project_map.py: splits each non-empty, non-comment line once on '\\t' without stripping
    pattern whitespace. Only skips an exact 'pattern\\tproject' or 'project\\tpattern' header row.
    """
    rules, reverse, saw_row = [], False, False
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    for line in text.splitlines():
        if not line.strip() or line.startswith('#') or '\t' not in line:
            continue
        c0, c1 = line.split('\t', 1)
        if not saw_row:
            saw_row = True
            pair = (c0, c1)
            if pair == ('pattern', 'project'):
                continue
            if pair == ('project', 'pattern'):
                reverse = True
                continue
        pat, proj = (c1, c0) if reverse else (c0, c1)
        if pat and proj:
            rules.append((pat.lower(), proj))
    return rules


def match_project(rules, raw_cwd, masked_cwd, claude_dir=''):
    """Return the first mapped project name using ordered case-insensitive literal substring match."""
    sources = [s.lower() for s in ((raw_cwd, masked_cwd) if raw_cwd else (claude_dir, masked_cwd)) if s]
    for pat, proj in rules:
        if any(pat in src for src in sources):
            return proj
    return ''


# ---------- Claude ----------

def claude_session(path, root):
    parts = path.relative_to(root).parts
    return parts[1] if 'subagents' in parts else path.stem


def scan_claude(o, lanes=None, all_dirs=False, notes=None):
    roots = []
    if o.claude_root.is_dir():
        try:
            roots = [d for d in os.listdir(o.claude_root) if (o.claude_root / d).is_dir()]
        except OSError:
            if notes is not None:
                notes['unreadable or dangling transcript files skipped'] += 1
            roots = []
    if all_dirs:
        dirs, mixed = sorted(roots), []
    else:
        dirs = [d for d in roots if o.dir_key in d.lower() and d not in o.mixed_dir]
        mixed = [d for d in o.mixed_dir if (o.claude_root / d).is_dir()]
    files, msgs, mains_by_path = {}, {}, {}
    paths = (f for d in dirs + mixed for f in sorted(glob.glob(f'{o.claude_root}/{d}/**/*.jsonl', recursive=True)))
    for aliases in transcript_paths(paths, notes=notes):
        f = aliases[0]
        identities = {p: claude_session(p, o.claude_root) for p in aliases}
        session_ids = set(identities.values())
        recorded = (session_ids & lanes.sessions.keys()) if lanes else set()
        if len(recorded) == 1 and identities[f] not in recorded:
            f = next(path for path, sid in identities.items() if sid in recorded)
        rel = os.path.relpath(f, o.claude_root)
        parts = rel.split('/')
        d, sub = parts[0], 'subagents' in parts
        tools_seen = set()
        last_cwd = ''
        meta = dict(rel=rel, dir=d, mixed=d in mixed, sub=sub, session=identities[f],
                    excluded=not session_ids.isdisjoint(o.exclude_session), included=not session_ids.isdisjoint(o.include_session),
                    entry='', first=None, queued=None, refs_key=0, refs_any=0, prompts_key=0, cwds=set(), start='', end='')
        try:
            with f.open(encoding='utf-8', errors='replace') as fh:
                files[rel] = meta
                for line in fh:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    ty, ts, m = r.get('type'), r.get('timestamp', ''), r.get('message') or {}
                    if ts:
                        meta['start'] = meta['start'] or ts
                        meta['end'] = ts
                    if r.get('cwd'):
                        last_cwd = r['cwd']
                        meta['cwds'].add(last_cwd)
                    meta['entry'] = meta['entry'] or r.get('entrypoint', '')
                    if not all_dirs and ty == 'queue-operation' and r.get('operation') == 'enqueue' and meta['queued'] is None:
                        meta['queued'] = r.get('content') if isinstance(r.get('content'), str) else None
                    if not all_dirs and ty == 'user' and not r.get('isMeta') and not r.get('toolUseResult'):
                        t = text_of(m.get('content', ''))
                        if t.strip() and not t.lstrip().startswith(SKIP_PROMPT):
                            meta['first'] = t if meta['first'] is None else meta['first']
                            meta['prompts_key'] += o.key in t.lower()
                    elif ty == 'assistant' and m.get('id') and m.get('usage'):
                        if not all_dirs:
                            for n, c in enumerate(m.get('content') or []):
                                if isinstance(c, dict) and c.get('type') == 'tool_use':
                                    tool = c.get('id') or (m['id'], n)  # a repeated record repeats its tool calls
                                    if tool in tools_seen:
                                        continue
                                    tools_seen.add(tool)
                                    for name in set(o.ref_re.findall(json.dumps(c.get('input', '')))):
                                        meta['refs_any'] += 1
                                        meta['refs_key'] += name.lower().startswith(o.key)
                        by_rel = msgs.setdefault(m['id'], {})
                        prev_effort = by_rel[rel][-1] if rel in by_rel else ''
                        effort = reasoning_effort(m, r, m['usage']) or prev_effort
                        rec_cwd = r.get('cwd') or last_cwd
                        # Keep per-file records so an excluded or duplicate fork never overwrites a retained call.
                        by_rel[rel] = (ts, m.get('model') or '', rec_cwd, m['usage'], effort)
        except OSError:
            if notes is not None:
                notes['unreadable or dangling transcript files skipped'] += 1
        finally:
            meta['first'] = meta['first'] or meta['queued'] or ''
        if not sub and rel in files:
            mains_by_path.update((os.path.relpath(path, o.claude_root), meta) for path in aliases)
    for f in files.values():
        if f['sub'] and (parent := mains_by_path.get(f"{f['dir']}/{f['session']}.jsonl")) is not None:
            f['parent'] = parent
            f['excluded'] |= parent['excluded']
    return files, msgs


def claude_usage_rows(usage, model, effort):
    """Yield a row for the message and each advisor iteration outside the top-level usage."""
    def counts(u):
        parts = [i for i in u.get('iterations') or [] if i.get('type') == 'message'] or [u]
        w5 = sum((i.get('cache_creation') or {}).get('ephemeral_5m_input_tokens') or 0 for i in parts)
        w1 = sum((i.get('cache_creation') or {}).get('ephemeral_1h_input_tokens') or 0 for i in parts)
        total_w = u.get('cache_creation_input_tokens', 0) or 0
        tiered = (w5 or 0) + (w1 or 0)
        return dict(input_uncached=u.get('input_tokens', 0) or 0, cache_write_5m=w5 or 0, cache_write_1h=w1 or 0,
                    cache_write_untiered=max(total_w - tiered, 0), cache_read=u.get('cache_read_input_tokens', 0) or 0,
                    output=u.get('output_tokens', 0) or 0, reasoning_in_output=0,
                    web_searches=(u.get('server_tool_use') or {}).get('web_search_requests', 0) or 0)
    yield model, 'main', counts(usage), usage.get('speed') == 'fast', effort
    for it in usage.get('iterations') or []:
        if it.get('type') == 'advisor_message':
            yield it.get('model', model), 'advisor', counts(it), False, reasoning_effort(it)


# ---------- Codex ----------

def _has_codex_usage(u):
    if not isinstance(u, dict):
        return False
    has_pos = False
    for k in CODEX_USAGE_KEYS:
        v = u.get(k)
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            return False
        if v > 0:
            has_pos = True
    return has_pos


def scan_codex(o, lanes=None, all_sessions=False, notes=None):
    sessions, calls, maybe, seen = {}, [], [], set()
    modern_seen, pending_legacy = set(), []
    for aliases in transcript_paths(sorted(glob.glob(f'{o.codex_root}/**/rollout-*.jsonl', recursive=True)), notes=notes):
        f = aliases[0]
        try:
            with f.open(encoding='utf-8', errors='replace') as fh:
                try:
                    meta = json.loads(fh.readline())['payload']
                except (ValueError, KeyError, TypeError):
                    continue
                cwd = meta.get('cwd') or ''
                cur_cwd = cwd
                sid = meta.get('id') or meta.get('session_id') or Path(f).stem
                start = meta.get('timestamp') or ''
                ours = all_sessions or (o.key in cwd.lower()) or bool(lanes and lanes.sessions.get(sid))
                prompt, model, effort = None, meta.get('model') or '', ''
                records, totals = [], []
                file_seen_rids, file_modern_seen = set(), set()
                # codex exec (Run seats, panels, sol managers) says originator codex_exec; a subagent's source is a dict
                interactive = meta.get('originator') not in (None, 'codex_exec')
                src = meta.get('source')  # a string ('exec', 'cli'), or a dict whose 'subagent' may be a string too
                sub = src.get('subagent') if isinstance(src, dict) else None
                spawn = sub.get('thread_spawn') if isinstance(sub, dict) else None
                for line in fh:
                    if not ours and '"user"' not in line and '"turn_context"' not in line:
                        continue
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    ty, p, ts = d.get('type'), d.get('payload') or {}, d.get('timestamp', '')
                    if ty == 'session_meta':
                        if p.get('cwd'):
                            cur_cwd = p['cwd']
                    elif ty == 'turn_context':
                        model = p.get('model') or model
                        effort = reasoning_effort(p)
                        if p.get('cwd'):
                            cur_cwd = p['cwd']
                    elif ty == 'response_item' and prompt is None:
                        prompt = codex_user_text(p)
                        if not ours and prompt is not None:
                            ours = not interactive and bool(lanes and lanes.reviewer_from_prompt(prompt, model, 'codex', start))
                            if not ours:
                                if o.key in prompt.lower():
                                    maybe.append([sid, cwd, f, prompt[:200].replace('\n', ' ')])
                                break
                    elif ty == 'token_usage_record':
                        if sid in o.exclude_session:
                            continue  # an excluded session never claims a shared response id
                        t_parsed = parse_ts(ts)
                        if t_parsed is None:
                            if notes is not None:
                                notes['calls with a missing or malformed timestamp (left out)'] += 1
                            continue
                        usage = p.get('usage')
                        if not _has_codex_usage(usage):
                            continue
                        file_modern_seen.add((sid, t_parsed.astimezone(dt.timezone.utc)))
                        rid = p.get('response_id')
                        if isinstance(rid, (str, int)) and not isinstance(rid, bool) and rid != '':
                            if rid in seen or rid in file_seen_rids:
                                continue
                            file_seen_rids.add(rid)
                        records.append((ts, p.get('model') or model, reasoning_effort(p) or effort, cur_cwd, usage))
                    elif ty == 'event_msg' and p.get('type') == 'token_count' and p.get('info'):
                        tot = p['info'].get('total_token_usage')
                        if isinstance(tot, dict):
                            totals.append((ts, model, effort, cur_cwd, tot))
        except OSError:
            if notes is not None:
                notes['unreadable or dangling transcript files skipped'] += 1
            continue
        if not ours:
            continue
        seen.update(file_seen_rids)
        modern_seen.update(file_modern_seen)
        if sid not in o.exclude_session and totals:
            pending_legacy.append((sid, totals))
        s = sessions.setdefault(sid, dict(cwd=cwd, start=start, first=prompt or '', files=0,
                                          interactive=interactive,
                                          parent=spawn.get('parent_thread_id') if isinstance(spawn, dict) else None))
        if start < s['start'] or not s['first']:  # role comes from the earliest rollout
            s.update(start=start, first=prompt or s['first'])
        s['files'] += 1
        calls += [(sid, ts, m, e, rcwd, u) for ts, m, e, rcwd, u in records]
    # Defer legacy running-total fallback until after scanning all rollouts: skip calls already captured by
    # valid modern records at the same (session, timestamp), while keeping distinct or unupgraded legacy calls.
    for sid, totals in pending_legacy:
        prev = {}
        for ts, m, e, rcwd, tot in totals:
            t_parsed = parse_ts(ts)
            if t_parsed is None:
                if notes is not None:
                    notes['calls with a missing or malformed timestamp (left out)'] += 1
                continue
            total = tot.get('total_tokens', 0)
            if total == prev.get('total_tokens', 0):
                continue  # the same total repeated
            base = prev if total > prev.get('total_tokens', 0) else {}  # a drop: the total restarted at this call
            t_utc = t_parsed.astimezone(dt.timezone.utc)
            if (sid, t_utc) not in modern_seen and (sid, t_utc, total) not in seen:
                seen.add((sid, t_utc, total))
                calls.append((sid, ts, m, e, rcwd, {k: tot.get(k, 0) - base.get(k, 0) for k in tot}))
            prev = tot
    return sessions, calls, maybe


def codex_user_text(p):
    if p.get('type') != 'message' or p.get('role') != 'user':
        return None
    t = text_of(p.get('content', []))
    return None if t.lstrip().startswith(CODEX_INJECTED) else t


# ---------- pricing ----------

def lookup(table, model):
    """Exact id, a dated snapshot (key-YYYYMMDD) or a bracketed tier (key[1m]). Never a bare prefix:
    claude-opus-5-6 is not claude-opus-5, and pricing it so would hide that it is unpriced."""
    m = model.replace(' [advisor]', '')
    keys = [k for k in table if m == k or re.fullmatch(re.escape(k) + r'(?:-\d{8}|\[[^\]]*\])', m)]
    return table[max(keys, key=len)] if keys else None


def price_claude(p, c, fast):
    if not p:
        return None
    mult = p.get('fast_multiplier', 1) if fast else 1
    usd = (c['input_uncached'] * p['input'] + c['cache_read'] * p['cache_read'] + c['output'] * p['output']
           + c['cache_write_5m'] * p['cache_write_5m'] + (c['cache_write_1h'] + c['cache_write_untiered']) * p['cache_write_1h'])
    return usd * mult / 1e6 + c['web_searches'] * p.get('web_search_per_request', 0)


def price_codex(p, c, total_in):
    if not p:
        return None, False
    lc = p.get('long_context')
    long = bool(lc and total_in > lc['threshold'])
    r = lc if long else p
    usd = (c['input_uncached'] * r['input'] + c['cache_read'] * r['cached_input'] + c['output'] * r['output']
           + c['cache_write_untiered'] * r.get('cache_write', r['input']))
    return usd / 1e6, long


def weight(c):
    """Price-independent ratio: input 1, cache write 1.25 (5m) / 2 (1h), cache read 0.1, output 5."""
    return (c['input_uncached'] + 1.25 * c['cache_write_5m'] + 2 * (c['cache_write_1h'] + c['cache_write_untiered'])
            + 0.1 * c['cache_read'] + 5 * c['output'])


# ---------- ledger ----------

def milestone(cwd, project):
    """Find a run and its launch times once per working directory."""
    if not cwd:
        return None
    path = Path(cwd).resolve()
    for folder in (path, *path.parents):
        if project not in str(folder).lower():
            break
        if not (folder / 'runs/log.md').is_file():
            continue
        launches = []
        state = Path.home() / '.local/state' / folder.name / 'state.txt'
        try:
            with state.open(encoding='utf-8', errors='replace') as lines:
                for line in lines:
                    fields = line.split(maxsplit=3)
                    if len(fields) < 3 or fields[1] != folder.name or not fields[2].endswith(':'):
                        continue
                    start = parse_ts(fields[0])
                    if start:
                        launches.append((start, fields[2][:-1]))
        except OSError:
            pass
        if not launches:
            units = [p.name[5:] for p in folder.glob('unit-*') if p.is_dir()]
            if len(units) == 1:
                launches.append((dt.datetime.min.replace(tzinfo=dt.timezone.utc), units[0]))
        return folder.name, sorted(launches, key=lambda item: item[0])
    return None


def build(o, lanes):
    milestones = {}
    prices = json.load(open(o.prices, encoding='utf-8'))
    ledger, notes = [], collections.Counter()
    files, msgs = scan_claude(o, lanes, notes=notes)
    sessions, calls, maybe = scan_codex(o, lanes, notes=notes)
    cwds = ({c for f in files.values() if not f['mixed'] for c in f['cwds']}
            | {s['cwd'] for s in sessions.values()} | {rcwd for _, _, _, _, rcwd, _ in calls if rcwd})
    repos, bead_dirs = discover(o, cwds)
    known = tracker_ids(bead_dirs)
    counts = collections.Counter(i.split('.')[0].rsplit('-', 1)[0] for i in known if '-' in i)
    prefixes = [k for k, _ in counts.most_common()] or [o.project]
    # longest first, so pv-long-name-abc is not cut short at pv-long
    bead_re = re.compile(o.bead_re or r'\b(?:' + '|'.join(map(re.escape, sorted(prefixes, key=len, reverse=True)))
                         + r')-[a-z0-9]{3,8}(?:\.\d+)*\b')

    def find_bead(text):  # the first id the tracker knows; with no tracker (and no --bead-re), none
        return next((m.group(0) for m in bead_re.finditer(text or '') if m.group(0) in known or (o.bead_re and not known)), '')

    runs, seat_runs = load_runs(repos, find_bead)
    by_mgr = {r['mgr']: rid for rid, r in runs.items() if r['mgr']}
    # epic ids (prefix-code) whose children are numbered; without a tracker, only Run labels that are ids count,
    # never a fallback label such as 'no tracker id: Fix config.toml loading'
    epics = {i.split('.')[0] for i in (known or {r['bead'] for r in runs.values() if bead_re.fullmatch(r['bead'])})
             if '.' in i and '-' in i.split('.')[0]}
    short_re = re.compile(r'(?<![a-z0-9])(' + '|'.join(re.escape(e.rsplit('-', 1)[1]) for e in sorted(epics)) + r')\.?(\d+)(?!\d)') \
        if epics else None
    epic_of = {e.rsplit('-', 1)[1]: e for e in epics}

    def bead_from(*texts):
        for t in texts:
            b = find_bead(t)
            if b:
                return b
        for t in texts:  # short forms in panel folder names, e.g. panel-abc56-r1
            for m in (short_re.finditer(t or '') if short_re else []):
                b = f'{epic_of[m.group(1)]}.{m.group(2)}'
                if not known or b in known:
                    return b
        return ''

    def in_repo(cwd):
        rc = os.path.realpath(cwd) if cwd else ''
        return any(rc == r or rc.startswith(r + '/') for r in repos)

    def attribute(role, session_ids, first, dirname, ts, cwd, window=True):
        if role not in RUN_ROLES and role != 'delegate manager':
            return '', ''
        for s in session_ids:
            if s in by_mgr:
                return by_mgr[s], 'run session file'
            if s in seat_runs:
                return seat_runs[s], 'session id in run .err'
        m = RUN_ID_RE.search(first or '')
        if m and m.group(1) in runs:
            return m.group(1), 'run path in prompt'
        if 'rloop-runs-' in dirname:
            rid = dirname.split('rloop-runs-')[1].replace('-', '.', 1)
            if rid in runs:
                return rid, 'run dir name'
        if role in RUN_ROLES and window:
            return window_run(runs, ts, cwd)
        return '', ''

    o.repos, o.prefixes = repos, prefixes[:3] + ([f'{len(prefixes) - 3} more'] if len(prefixes) > 3 else [])

    # Claude
    mains = {f['session']: f for f in files.values() if f['mixed'] and not f['sub']}
    counted = set(o.include_session)
    for s, f in mains.items():
        if f['excluded']:
            counted.discard(s)
        elif f['included'] or (f['refs_any'] and f['refs_key'] / f['refs_any'] >= o.assistant_share):
            counted.add(s)
    counted -= set(o.exclude_session)
    for by_rel in msgs.values():
        rels = [r for r in by_rel if r in files]
        if not rels:
            continue
        # an id in several files (a forked session): take the first eligible file with a valid timestamp
        eligible = [r for r in rels if not files[r]['excluded']
                    and (not files[r]['mixed'] or files[r]['session'] in counted)]
        chosen = next((r for r in eligible if parse_ts(by_rel[r][0]) is not None), eligible[0] if eligible else rels[-1])
        ts, model, cwd, usage, effort = by_rel[chosen]
        f = files[chosen]
        if f['excluded']:
            continue
        if parse_ts(ts) is None:
            notes['calls with a missing or malformed timestamp (left out)'] += 1
            continue
        if not in_window(o, ts) or model == '<synthetic>':
            continue
        mapped = True  # an unmapped entrypoint keeps explicit Run evidence but never the time window
        parent = f.get('parent', f)
        role, seat = lanes.role([parent['session']], parent['first'] if parent['entry'] not in INTERACTIVE_ENTRY else '',
                                model, 'claude', parent['start'])
        if role:
            f = parent
        elif f['mixed']:
            if f['session'] not in counted:
                continue
            role = ('delegate manager' if prompt_role(f['first']) == 'delegate manager' else 'assistant subagent') \
                if f['sub'] else 'assistant'
        else:
            if parent['entry'] in INTERACTIVE_ENTRY:  # an interactive session started in a project dir
                role = 'assistant (in project dir)' if not f['sub'] else (
                    'delegate manager' if prompt_role(f['first']) == 'delegate manager' else 'assistant subagent')
            elif parent['entry'] in HEADLESS_ENTRY:  # a Run seat, a panel reader or a probe; subagents inherit
                role = prompt_role(parent['first'], in_repo(cwd)) or ('other (repo cwd)' if in_repo(cwd) else 'panel reader')
                f = parent
            else:  # an unmapped entrypoint: only an explicit prompt decides, and it is reported
                mapped = False
                safe_entry = sanitize_label(parent['entry']) or '(none)'
                notes[f"claude calls with an unmapped entrypoint '{safe_entry}' (prompt only, no time window)"] += 1
                role = prompt_role(parent['first'], in_repo(cwd)) or 'unclassified session'
                f = parent
        run, how = attribute(role, [f['session']], f['first'], f['dir'], ts, cwd, window=mapped)
        # an assistant session spans many beads, so its first prompt names none of them reliably
        bead = runs[run]['bead'] if run else '' if role.startswith('assistant (') or role == 'assistant' else bead_from(f['first'], f['dir'])
        how = how if run else ('id in prompt or dir name' if bead else how)
        for m2, kind, c, fast, row_effort in claude_usage_rows(usage, model, effort):
            if not any(c[k] for k in ('input_uncached', 'cache_write_5m', 'cache_write_1h', 'cache_write_untiered', 'cache_read', 'output')):
                continue
            safe_m2 = sanitize_label(m2)
            name = safe_m2 + (' [advisor]' if kind == 'advisor' else '')
            usd = price_claude(lookup(prices['claude'], m2), c, fast)
            notes['claude cache writes without a tier (priced at 1h)'] += c['cache_write_untiered']
            notes['claude fast-mode calls'] += fast
            notes['claude web searches (unpriced unless prices.json sets web_search_per_request)'] += c['web_searches']
            notes['home ' + home_of(cwd)] += bool(home_of(cwd))
            ledger.append(dict(provider='claude', model=name, role=role,
                               seat=seat or (seat_of(safe_m2) if 'rloop' in role or role == 'panel reader' else ''),
                               run=run, bead=bead or 'unattributed', attribution=how, day=utc_day(ts), ts=ts, session=f['session'],
                               **c, fast=int(fast), long_context=0, weight=weight(c), usd=usd, effort=row_effort))

    # Codex
    for sid, ts, model, effort, call_cwd, u in calls:
        if parse_ts(ts) is None:
            notes['calls with a missing or malformed timestamp (left out)'] += 1
            continue
        if not in_window(o, ts):
            continue
        s = sessions[sid]
        if sid in o.exclude_session:
            continue
        eff_cwd = call_cwd or s['cwd']
        chain, root = [sid], s  # a subagent's role and Run come from the session that spawned it
        while root.get('parent') in sessions and root['parent'] not in chain:
            chain.append(root['parent'])
            root = sessions[root['parent']]
        role, seat = lanes.role(chain, root['first'] if not root['interactive'] else '', model, 'codex', root['start'])
        if not role:
            if root['interactive']:  # a child whose parent rollout is missing still knows it was spawned
                role = 'assistant (codex)' if root is s and not s['parent'] else 'assistant subagent (codex)'
            elif any(c in by_mgr for c in chain):
                role = 'rloop Manager'
            else:
                role = prompt_role(root['first'], in_repo(root['cwd'])) or ('other (repo cwd)' if in_repo(root['cwd']) else 'panel reader')
        run, how = attribute(role, chain, root['first'] + '\n' + s['first'], '', ts, eff_cwd)
        bead = runs[run]['bead'] if run else '' if role == 'assistant (codex)' else \
            bead_from(s['first'], eff_cwd) if role == 'assistant subagent (codex)' else bead_from(s['first'], root['first'], eff_cwd)
        how = how if run else ('id in prompt or dir name' if bead else how)
        if eff_cwd not in milestones:
            milestones[eff_cwd] = milestone(eff_cwd, o.key)
        step = ''
        if milestones[eff_cwd]:
            run, launches = milestones[eff_cwd]
            role, seat, how = 'run', '', 'run directory'
            when = parse_ts(ts)
            step = next((name for start, name in reversed(launches) if start <= when), 'unknown')
        # input_tokens includes the cached and cache-write parts (cache writes were 0 in every rollout seen so far)
        i, ca, cw = (u.get(k, 0) or 0 for k in ('input_tokens', 'cached_input_tokens', 'cache_write_input_tokens'))
        c = dict(input_uncached=i - ca - cw, cache_write_5m=0, cache_write_1h=0, cache_write_untiered=cw, cache_read=ca,
                 output=u.get('output_tokens', 0) or 0, reasoning_in_output=u.get('reasoning_output_tokens', 0) or 0,
                 web_searches=0)
        safe_model = sanitize_label(model)
        usd, long = price_codex(lookup(prices['codex'], model), c, i)
        notes['home ' + home_of(eff_cwd)] += bool(home_of(eff_cwd))
        ledger.append(dict(provider='codex', model=safe_model, role=role,
                           seat=seat or (seat_of(safe_model) if 'rloop' in role or role == 'panel reader' else ''),
                           run=run, step=step, bead=bead or 'unattributed', attribution=how, day=utc_day(ts), ts=ts, session=sid,
                           **c, fast=0, long_context=int(long), weight=weight(c), usd=usd, effort=effort))
    return ledger, runs, mains, counted, maybe, notes, prices


def csv_cell(v):
    """Neutralize spreadsheet formula triggers on text CSV cells while preserving numeric values."""
    if isinstance(v, str) and v:
        stripped = v.lstrip()
        if v[0] in FORMULA_PREFIXES or (stripped and stripped[0] in ('=', '+', '-', '@')):
            return "'" + v
    return v


def write_csv(path, header, rows):
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for row in rows:
            w.writerow([csv_cell(v) for v in row])


def aggregate(ledger, key):
    a = collections.defaultdict(lambda: collections.Counter())
    for L in ledger:
        acc = a[key(L)]
        for k in NUM:
            acc[k] += L[k] or 0
        acc['calls'] += 1
        acc['unpriced_calls'] += L['usd'] is None
    return sorted(a.items(), key=lambda kv: (-kv[1]['usd'], -kv[1]['calls'], kv[0]))


def money(x):
    return f'${x:,.0f}' if x >= 10 else f'${x:,.2f}'


def pct(part, whole):
    return f'{100 * part / whole:.1f}%' if whole > 0 else '0.0%'


def md_cell(s):
    return str(s).replace('|', '\\|').replace('\r', ' ').replace('\n', ' ')


def cost(group):
    if not group['unpriced_calls']:
        return money(group['usd'])
    return 'unpriced' if group['unpriced_calls'] == group['calls'] else f"{money(group['usd'])} priced subtotal"


def tokens(x):
    return f'{x / 1e6:,.1f}M' if x >= 1e5 else f'{x:,}'


def neon_sizes(neon):
    if not neon:
        return []
    return ['', '## Neon review answers', '', 'File sizes in bytes. No token or cost figures are available here.', '',
            '| Answer file | UTC day | Bytes |', '|---|---|---:|',
            *(f'| `{answer}` | {day} | {size:,} |' for answer, (day, size) in sorted(neon.items()))]


def usage_gaps(ledger):
    lines = []
    for title, rows, key in (
        ('Unmatched roles', (r for r in ledger if r['role'] in ('other (repo cwd)', 'unclassified session')), 'role'),
        ('Unpriced models', (r for r in ledger if r['usd'] is None), 'model'),
    ):
        groups = sorted(aggregate(rows, lambda r: (r['provider'], r[key] or '(unknown)')))
        if not groups:
            continue
        lines += ['', f'### {title}', '',
                  '| Provider | Name | Calls | Uncached input tokens | Cache write tokens | Cache read tokens | Output tokens |',
                  '|---|---|---:|---:|---:|---:|---:|']
        for (provider, name), v in groups:
            cw = v['cache_write_5m'] + v['cache_write_1h'] + v['cache_write_untiered']
            lines.append(f"| {provider} | {name} | {v['calls']:,} | {v['input_uncached']:,} | {cw:,} | "
                         f"{v['cache_read']:,} | {v['output']:,} |")
    return lines


def report(o, ledger, runs, mains, counted, maybe, notes, prices, neon):
    o.out.mkdir(parents=True, exist_ok=True)
    write_csv(o.out / 'ledger.csv', COLS + ['step'], [[L[k] for k in COLS] + [L.get('step', '')] for L in ledger])
    views = {'by_provider_model.csv': (['provider', 'model'], lambda L: (L['provider'], L['model'])),
             'by_tier.csv': (['tier', 'provider'], lambda L: (tier_of(L['model']), L['provider'])),
             'by_role.csv': (['provider', 'role', 'seat'], lambda L: (L['provider'], L['role'], L['seat'])),
             'by_day.csv': (['day', 'provider'], lambda L: (L['day'], L['provider'])),
             'by_bead.csv': (['bead', 'provider'], lambda L: (L['bead'], L['provider'])),
             'by_run.csv': (['run', 'provider'], lambda L: (L['run'] or '-', L['provider'])),
             'by_attribution.csv': (['attribution'], lambda L: (L['attribution'] or 'unattributed',))}
    for name, (hdr, key) in views.items():
        write_csv(o.out / name, hdr + NUM + ['calls', 'unpriced_calls'],
                  [[*k, *[round(v[n], 2) for n in NUM], v['calls'], v['unpriced_calls']] for k, v in aggregate(ledger, key)])
    write_csv(o.out / 'runs.csv', ['run', 'start', 'end', 'bead', 'rounds', 'status', 'codex_err_tokens_used'],
              [[rid, r['start'].isoformat(), r['end'].isoformat(), r['bead'], r['rounds'], r['status'], r['err_tok']]
               for rid, r in runs.items()])
    write_csv(o.out / 'assistant_sessions.csv', ['session', 'counted', 'start', 'end', 'project_refs', 'all_refs', 'first_prompt'],
              [[s, s in counted, f['start'], f['end'], f['refs_key'], f['refs_any'], f['first'][:120].replace('\n', ' ')]
               for s, f in sorted(mains.items()) if s in counted or f['refs_key'] or f['prompts_key']])
    write_csv(o.out / 'codex_maybe.csv', ['session', 'cwd', 'file', 'first_prompt'], maybe)

    if not ledger:
        out = [f'# Token ledger: {o.project}', '', 'No calls found.']
        gaps = [f'- {sanitize_label(k)}: {v:,}' for k, v in sorted(notes.items()) if v and not k.startswith('home ')]
        if gaps:
            out += ['', '## Gaps and caveats', ''] + gaps
        out += neon_sizes(neon)
        (o.out / 'report.md').write_text('\n'.join(out) + '\n', encoding='utf-8')
        return money(0)
    tsr = sorted(L['ts'] for L in ledger)
    out = [f'# Token ledger: {o.project}', '',
           f'Coverage {tsr[0][:16]}Z to {tsr[-1][:16]}Z; {len(ledger):,} calls. Prices: {prices.get("as_of", "?")} '
           f'list rates ({prices.get("unit", "USD per million tokens")}). The weight is a price-free ratio; never add '
           'weights across providers.', '',
           f"Run repos: {', '.join(o.repos) or 'none found'}. Tracker id prefixes: {', '.join(o.prefixes)}.", '']
    priced = sum(L['usd'] or 0 for L in ledger)
    total = cost(aggregate(ledger, lambda L: ())[0][1])
    out += [f'**Estimated API cost: {total}**', '', 'Only priced calls contribute to cost totals.', '', '## By provider', '',
            '| Provider | Uncached in | Cache write | Cache read | Output | Weight | API cost |', '|---|---|---|---|---|---|---|']
    for (prov,), v in aggregate(ledger, lambda L: (L['provider'],)):
        cw = v['cache_write_5m'] + v['cache_write_1h'] + v['cache_write_untiered']
        out.append(f"| {prov} | {tokens(v['input_uncached'])} | {tokens(cw)} | {tokens(v['cache_read'])} | "
                   f"{tokens(v['output'])} | {tokens(v['weight'])} | {cost(v)} |")
    out += ['', '## By model tier', '', '| Tier | Provider | Calls | Weight | Share | API cost |', '|---|---|---|---|---|---|']
    for (tier, prov), v in aggregate(ledger, lambda L: (tier_of(L['model']), L['provider'])):
        out.append(f"| {tier} | {prov} | {v['calls']:,} | {tokens(v['weight'])} | {pct(v['usd'], priced)} | {cost(v)} |")
    for title, key, n in (('By model', lambda L: (L['provider'], L['model']), 20),
                          ('By role', lambda L: (L['provider'], L['role'] + (f" ({L['seat']})" if L['seat'] else '')), 30)):
        out += ['', f'## {title}', '', '| Provider | Name | Calls | Weight | API cost |', '|---|---|---|---|---|']
        out += [f"| {k[0]} | {k[1] or '(unknown)'} | {v['calls']:,} | {tokens(v['weight'])} | {cost(v)} |"
                for k, v in aggregate(ledger, key)[:n]]
    beads = aggregate(ledger, lambda L: (L['bead'],))
    per = collections.defaultdict(collections.Counter)
    for L in ledger:
        per[L['bead']][L['provider']] += L['usd'] or 0
    rb = collections.defaultdict(lambda: [0, 0])
    for r in runs.values():
        rb[r['bead']][0] += 1
        rb[r['bead']][1] += r['rounds']
    out += ['', '## Top beads', '', '| Bead | Claude | Codex | Total | Runs | Rounds |', '|---|---|---|---|---|---|']
    out += [f"| {b} | {money(per[b]['claude'])} | {money(per[b]['codex'])} | {money(v['usd'])} | {rb[b][0]} | {rb[b][1]} |"
            for (b,), v in beads[:15]]
    weeks = collections.defaultdict(collections.Counter)
    for L in ledger:
        y, w, _ = dt.date.fromisoformat(L['day']).isocalendar()
        weeks[f'{y}-W{w:02d}'][L['provider']] += L['usd'] or 0
    out += ['', '## By week', '', '| Week | Claude | Codex |', '|---|---|---|']
    out += [f"| {w} | {money(c['claude'])} | {money(c['codex'])} |" for w, c in sorted(weeks.items())]
    att = aggregate(ledger, lambda L: (L['attribution'] or 'unattributed',))
    out += ['', '## How calls were attributed', '']
    out += [f"- {k[0]}: {cost(v)} ({v['calls']:,} calls)" for k, v in att]
    gaps = [f'- {sanitize_label(k)}: {v:,}' for k, v in sorted(notes.items()) if v and not k.startswith('home ')]
    homes = ', '.join(sorted(k[5:] for k, v in notes.items() if k.startswith('home ') and v))
    if homes:
        gaps.append(f'- Calls ran under {homes}; a second home dir usually means transcripts copied from another machine.')
    left = [s for s, f in mains.items() if s not in counted and (f['refs_key'] or f['prompts_key'])]
    out += ['', '## Gaps and caveats', '',
            f'- Mixed-dir sessions counted: {len(counted & set(mains))}; left out though they mention {o.project}: '
            f'{len(left)} (assistant_sessions.csv). Rule: at least {o.assistant_share:.0%} of a session\'s project-path tool refs.',
            f'- Other Codex sessions outside the project cwd whose first prompt mentions it: {len(maybe)} (codex_maybe.csv), not counted.',
            '- Tools without local token records (for example grok) are not in this ledger.',
            '- rloop prints "tokens used N" as uncached input plus output only; it understates real volume.',
            f"- Prices are list rates from prices.json as of {prices.get('as_of', '?')}, applied to all history (a price "
            'cut since then makes older work look cheaper than it was billed). Check the date and its `assumed` list before quoting.'] + gaps
    (o.out / 'report.md').write_text('\n'.join(out + usage_gaps(ledger) + neon_sizes(neon)) + '\n', encoding='utf-8')
    return total


# ---------- unmapped audit ----------

def build_unmapped(o):
    """Scan all local Claude and Codex transcripts, classify mapped vs unmapped paths and price calls."""
    prices = json.load(open(o.prices, encoding='utf-8'))
    rules = load_projects_map(o.projects_map) if o.projects_map else []
    if o.project:
        rules.append((o.project.lower(), o.project))
        if o.dir_key and o.dir_key != o.project.lower():
            rules.append((o.dir_key, o.project))
    rows, notes = [], collections.Counter()
    files, msgs = scan_claude(o, all_dirs=True, notes=notes)
    sessions, calls, _ = scan_codex(o, all_sessions=True, notes=notes)

    for by_rel in msgs.values():
        rels = [r for r in by_rel if r in files]
        if not rels:
            continue
        eligible = [r for r in rels if not files[r]['excluded']]
        chosen = next((r for r in eligible if parse_ts(by_rel[r][0]) is not None), eligible[0] if eligible else rels[-1])
        ts, model, cwd, usage, effort = by_rel[chosen]
        f = files[chosen]
        if f['excluded']:
            continue
        if parse_ts(ts) is None:
            notes['calls with a missing or malformed timestamp (left out)'] += 1
            continue
        if not in_window(o, ts) or model == '<synthetic>':
            continue
        raw_cwd = cwd
        masked = mask_path(raw_cwd, '' if raw_cwd else f['dir'])
        slug = slug_of(raw_cwd, masked, o.ref_re, o.custom_ref_re)
        proj = match_project(rules, raw_cwd, masked, '' if raw_cwd else f['dir'])
        for m2, kind, c, fast, _ in claude_usage_rows(usage, model, effort):
            if not any(c[k] for k in ('input_uncached', 'cache_write_5m', 'cache_write_1h', 'cache_write_untiered', 'cache_read', 'output')):
                continue
            safe_m2 = sanitize_label(m2)
            usd = price_claude(lookup(prices['claude'], m2), c, fast)
            notes['unpriced claude ' + safe_m2] += usd is None
            rows.append(dict(
                provider='claude', model=safe_m2 + (' [advisor]' if kind == 'advisor' else ''), tier=tier_of(m2),
                project=proj, slug=slug, directory=masked, ts=ts,
                input_uncached=c['input_uncached'],
                cache_write=c['cache_write_5m'] + c['cache_write_1h'] + c['cache_write_untiered'],
                cache_read=c['cache_read'], output=c['output'], weight=weight(c), usd=usd))

    for sid, ts, model, _, call_cwd, u in calls:
        if parse_ts(ts) is None:
            notes['calls with a missing or malformed timestamp (left out)'] += 1
            continue
        if not in_window(o, ts) or sid in o.exclude_session:
            continue
        raw_cwd = call_cwd or sessions[sid]['cwd']
        masked = mask_path(raw_cwd)
        slug = slug_of(raw_cwd, masked, o.ref_re, o.custom_ref_re)
        proj = match_project(rules, raw_cwd, masked, '')
        i, ca, cw = (u.get(k, 0) or 0 for k in ('input_tokens', 'cached_input_tokens', 'cache_write_input_tokens'))
        c = dict(input_uncached=i - ca - cw, cache_write_5m=0, cache_write_1h=0, cache_write_untiered=cw, cache_read=ca,
                 output=u.get('output_tokens', 0) or 0, reasoning_in_output=u.get('reasoning_output_tokens', 0) or 0,
                 web_searches=0)
        safe_model = sanitize_label(model)
        usd, _ = price_codex(lookup(prices['codex'], model), c, i)
        notes['unpriced codex ' + safe_model] += usd is None
        rows.append(dict(
            provider='codex', model=safe_model, tier=tier_of(model),
            project=proj, slug=slug, directory=masked, ts=ts,
            input_uncached=c['input_uncached'], cache_write=cw, cache_read=ca,
            output=c['output'], weight=weight(c), usd=usd))
    return rows, notes, prices


def _agg_unmapped(rows, key_fn, extra_fn=None):
    buckets = {}
    for r in rows:
        k = key_fn(r)
        b = buckets.setdefault(k, dict(providers=set(), extra=set(), calls=0, unpriced_calls=0,
                                       input_uncached=0, cache_write=0, cache_read=0, output=0, weight=0.0, usd=0.0))
        b['providers'].add(r['provider'])
        if extra_fn:
            b['extra'].add(extra_fn(r))
        b['calls'] += 1
        b['unpriced_calls'] += r['usd'] is None
        for col in ('input_uncached', 'cache_write', 'cache_read', 'output', 'weight'):
            b[col] += r[col] or 0
        b['usd'] += r['usd'] or 0
    return sorted(buckets.items(), key=lambda kv: (-kv[1]['usd'], -kv[1]['calls'], kv[0]))


def report_unmapped(o, rows, notes, prices):
    unmapped = [r for r in rows if not r['project']]
    by_dir = _agg_unmapped(unmapped, lambda r: (r['slug'], r['directory']))
    by_slug = _agg_unmapped(unmapped, lambda r: r['slug'], extra_fn=lambda r: r['directory'])
    tiers = {}
    for r in rows:
        b = tiers.setdefault(r['tier'], dict(providers=set(), calls=0, unpriced_calls=0, usd=0.0, unmapped_usd=0.0))
        b['providers'].add(r['provider'])
        b['calls'] += 1
        b['unpriced_calls'] += r['usd'] is None
        u = r['usd'] or 0
        b['usd'] += u
        if not r['project']:
            b['unmapped_usd'] += u
    by_tier = sorted(tiers.items(), key=lambda kv: (-kv[1]['usd'], -kv[1]['calls'], kv[0]))

    total_usd = sum(r['usd'] or 0 for r in rows)
    unmapped_usd = sum(r['usd'] or 0 for r in unmapped)
    mapped_usd = total_usd - unmapped_usd

    if not rows:
        out = ['# Token ledger: unmapped audit', '', 'No calls found.']
        gaps = [f'- {sanitize_label(k)}: {v:,}' for k, v in sorted(notes.items()) if v]
        if gaps:
            out += ['', '## Gaps and caveats', ''] + gaps
        text = '\n'.join(out) + '\n'
    else:
        times = sorted(parse_ts(r['ts']).astimezone(dt.timezone.utc) for r in rows)
        t0, t1 = times[0].strftime('%Y-%m-%dT%H:%MZ'), times[-1].strftime('%Y-%m-%dT%H:%MZ')
        out = [
            '# Token ledger: unmapped audit', '',
            f'Coverage {t0} to {t1}; {len(rows):,} calls ({len(rows) - len(unmapped):,} mapped, '
            f'{len(unmapped):,} unmapped). Prices: {prices.get("as_of", "?")} list rates '
            f'({prices.get("unit", "USD per million tokens")}).', '',
            f'**Total estimated API cost: {money(total_usd)} '
            f'(mapped {money(mapped_usd)}, unmapped {money(unmapped_usd)} / {pct(unmapped_usd, total_usd)})**',
            '', f'## Top unmapped working directories (top {min(o.unmapped_top, len(by_dir))} of {len(by_dir)})', '']
        if not by_dir:
            out.append('No unmapped working directories found.')
        else:
            out += ['| Slug | Directory | Providers | Calls | Unpriced | API cost |', '|---|---|---|---|---|---|']
            for (slug, directory), v in by_dir[:o.unmapped_top]:
                provs = ', '.join(sorted(v['providers']))
                out.append(f"| {md_cell(slug)} | {md_cell(directory)} | {provs} | {v['calls']:,} | "
                           f"{v['unpriced_calls']:,} | {money(v['usd'])} |")
        out += ['', f'## Top unmapped project slugs (top {min(o.unmapped_top, len(by_slug))} of {len(by_slug)})', '']
        if not by_slug:
            out.append('No unmapped project slugs found.')
        else:
            out += ['| Slug | Dirs | Providers | Calls | Unpriced | API cost |', '|---|---|---|---|---|---|']
            for slug, v in by_slug[:o.unmapped_top]:
                provs = ', '.join(sorted(v['providers']))
                out.append(f"| {md_cell(slug)} | {len(v['extra']):,} | {provs} | {v['calls']:,} | "
                           f"{v['unpriced_calls']:,} | {money(v['usd'])} |")
        out += ['', '## By model tier', '', '| Tier | Providers | Calls | Unpriced | API cost | Share | Unmapped |',
                '|---|---|---|---|---|---|---|']
        for tier, v in by_tier:
            provs = ', '.join(sorted(v['providers']))
            out.append(f"| {md_cell(tier)} | {provs} | {v['calls']:,} | {v['unpriced_calls']:,} | "
                       f"{money(v['usd'])} | {pct(v['usd'], total_usd)} | {money(v['unmapped_usd'])} |")
        gaps = [f'- {sanitize_label(k)}: {v:,}' for k, v in sorted(notes.items()) if v]
        if gaps:
            out += ['', '## Gaps and caveats', ''] + gaps
        text = '\n'.join(out) + '\n'

    if o.out:
        o.out.mkdir(parents=True, exist_ok=True)
        (o.out / 'unmapped_report.md').write_text(text, encoding='utf-8')
        write_csv(o.out / 'unmapped_dirs.csv',
                  ['slug', 'directory', 'providers', 'calls', 'unpriced_calls',
                   'input_uncached', 'cache_write', 'cache_read', 'output', 'weight', 'usd'],
                  [[slug, directory, ','.join(sorted(v['providers'])), v['calls'], v['unpriced_calls'],
                    v['input_uncached'], v['cache_write'], v['cache_read'], v['output'],
                    round(v['weight'], 2), round(v['usd'], 2)] for (slug, directory), v in by_dir[:o.unmapped_top]])
        write_csv(o.out / 'unmapped_slugs.csv',
                  ['slug', 'dirs', 'providers', 'calls', 'unpriced_calls',
                   'input_uncached', 'cache_write', 'cache_read', 'output', 'weight', 'usd'],
                  [[slug, len(v['extra']), ','.join(sorted(v['providers'])), v['calls'], v['unpriced_calls'],
                    v['input_uncached'], v['cache_write'], v['cache_read'], v['output'],
                    round(v['weight'], 2), round(v['usd'], 2)] for slug, v in by_slug[:o.unmapped_top]])
        write_csv(o.out / 'by_tier.csv',
                  ['tier', 'providers', 'calls', 'unpriced_calls', 'usd', 'share_pct', 'unmapped_usd'],
                  [[tier, ','.join(sorted(v['providers'])), v['calls'], v['unpriced_calls'],
                    round(v['usd'], 2), round(100 * v['usd'] / total_usd, 1) if total_usd > 0 else 0.0,
                    round(v['unmapped_usd'], 2)] for tier, v in by_tier])
    return text


def _write_stdout(text):
    if hasattr(sys.stdout, 'buffer'):
        sys.stdout.buffer.write(text.encode('utf-8'))
        sys.stdout.buffer.flush()
    else:
        sys.stdout.write(text)


def main(argv=None):
    o = parse_args(sys.argv[1:] if argv is None else argv)
    if o.unmapped_top is not None:
        rows, notes, prices = build_unmapped(o)
        _write_stdout(report_unmapped(o, rows, notes, prices))
        return
    lanes = LaneRecords(o)
    ledger, runs, mains, counted, maybe, notes, prices = build(o, lanes)
    total = report(o, ledger, runs, mains, counted, maybe, notes, prices, lanes.neon)
    print(f'{len(ledger):,} calls; estimated API cost {total}; report: {o.out / "report.md"}')


if __name__ == '__main__':
    main()
