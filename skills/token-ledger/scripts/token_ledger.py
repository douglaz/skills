#!/usr/bin/env python3
"""token_ledger.py: measure one project's token spend from local Claude Code and Codex transcripts.

Reads (never writes) local transcripts and, when present, rloop and cfastlane records.
Writes one row per model call to <out>/ledger.csv, breakdowns by provider/model, role, day, Run
and bead, and <out>/report.md with an API list-price estimate from prices.json.

Usage: token_ledger.py --project NAME [--repo PATH] [--out DIR] [--since YYYY-MM-DD] [...]
"""
import argparse
import collections
import csv
import datetime as dt
import glob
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


def default_out(project):
    """/var/tmp/compressed/NAME-usage where that volume exists, else /var/tmp/NAME-usage."""
    base = VAR_TMP
    return (base / 'compressed' if (base / 'compressed').is_dir() else base) / f'{project}-usage'


def parse_args(argv):
    a = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    a.add_argument('--project', required=True, help='key matched (case-insensitive) in cwds and Claude project dir names')
    a.add_argument('--repo', action='append', default=[],
                   help='repo whose .rloop/runs and .beads to read (repeatable; default: every project dir that has .rloop/runs)')
    a.add_argument('--bead-re', help='regex for tracker ids (default: the id prefixes found in the repos\' .beads/issues.jsonl)')
    a.add_argument('--out', help='output dir (default: /var/tmp/compressed/NAME-usage when /var/tmp/compressed '
                                 'exists, else /var/tmp/NAME-usage)')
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
    a.add_argument('--since', help='first UTC day to count, YYYY-MM-DD')
    a.add_argument('--until', help='last UTC day to count, YYYY-MM-DD')
    o = a.parse_args(argv)
    o.key = o.project.lower()
    o.out = Path(o.out) if o.out else default_out(o.project)
    o.claude_root = Path(os.path.expanduser(o.claude_root))
    o.codex_root = Path(os.path.expanduser(o.codex_root))
    o.dir_key = re.sub(r'[^a-z0-9]', '-', o.key)  # Claude names a project dir after its cwd, every non-alphanumeric as '-'
    o.mixed_dir = o.mixed_dir or [re.sub(r'[^a-zA-Z0-9]', '-', str(Path.home()))]
    o.ref_re = re.compile(o.ref_re)
    return o


def utc_day(ts):
    """The UTC calendar day of a stamp (callers have checked that it parses)."""
    return parse_ts(ts).astimezone(dt.timezone.utc).strftime('%Y-%m-%d')


def in_window(o, ts):
    day = utc_day(ts)
    return (not o.since or day >= o.since) and (not o.until or day <= o.until)


def text_of(c):
    if isinstance(c, str):
        return c
    return ' '.join(x.get('text', '') for x in c or [] if isinstance(x, dict) and x.get('type') in ('text', 'input_text'))


def parse_ts(s):
    """An aware datetime, or None for a missing or malformed stamp; a naive stamp is taken as UTC."""
    try:
        t = dt.datetime.fromisoformat(s.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def transcript_paths(paths):
    """Keep pathname aliases for session IDs, with a direct pathname first where possible."""
    selected = {}
    for path in map(Path, paths):
        try:
            info = path.stat()
        except OSError:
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
                day = dt.datetime.fromtimestamp(info.st_mtime, dt.timezone.utc).date().isoformat()
                if stat.S_ISREG(info.st_mode) and (not o.since or day >= o.since) and (not o.until or day <= o.until):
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


SEATS = ('fable', 'opus', 'sonnet', 'haiku', 'mythos', 'astra', 'sol', 'grok')


def seat_of(model):
    m = model.lower()
    return next((s for s in SEATS if s in m), model)


# ---------- Claude ----------

def claude_session(path, root):
    parts = path.relative_to(root).parts
    return parts[1] if 'subagents' in parts else path.stem


def scan_claude(o, lanes):
    roots = os.listdir(o.claude_root) if o.claude_root.is_dir() else []  # a Codex-only machine has none
    dirs = [d for d in roots if o.dir_key in d.lower() and d not in o.mixed_dir]
    mixed = [d for d in o.mixed_dir if (o.claude_root / d).is_dir()]
    files, msgs, mains_by_path = {}, {}, {}
    paths = (f for d in dirs + mixed for f in sorted(glob.glob(f'{o.claude_root}/{d}/**/*.jsonl', recursive=True)))
    for aliases in transcript_paths(paths):
        f = aliases[0]
        identities = {p: claude_session(p, o.claude_root) for p in aliases}
        session_ids = set(identities.values())
        recorded = session_ids & lanes.sessions.keys()
        if len(recorded) == 1 and identities[f] not in recorded:
            f = next(path for path, sid in identities.items() if sid in recorded)
        rel = os.path.relpath(f, o.claude_root)
        parts = rel.split('/')
        d, sub = parts[0], 'subagents' in parts
        tools_seen = set()
        meta = dict(rel=rel, dir=d, mixed=d in mixed, sub=sub, session=identities[f],
                    excluded=not session_ids.isdisjoint(o.exclude_session), included=not session_ids.isdisjoint(o.include_session),
                    entry='', first=None, queued=None, refs_key=0, refs_any=0, prompts_key=0, cwds=set(), start='', end='')
        with f.open(encoding='utf-8', errors='replace') as fh:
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
                    meta['cwds'].add(r['cwd'])
                meta['entry'] = meta['entry'] or r.get('entrypoint', '')
                if ty == 'queue-operation' and r.get('operation') == 'enqueue' and meta['queued'] is None:
                    meta['queued'] = r.get('content') if isinstance(r.get('content'), str) else None
                if ty == 'user' and not r.get('isMeta') and not r.get('toolUseResult'):
                    t = text_of(m.get('content', ''))
                    if t.strip() and not t.lstrip().startswith(SKIP_PROMPT):
                        meta['first'] = t if meta['first'] is None else meta['first']
                        meta['prompts_key'] += o.key in t.lower()
                elif ty == 'assistant' and m.get('id') and m.get('usage'):
                    for n, c in enumerate(m.get('content') or []):
                        if isinstance(c, dict) and c.get('type') == 'tool_use':
                            tool = c.get('id') or (m['id'], n)  # a repeated record repeats its tool calls
                            if tool in tools_seen:
                                continue
                            tools_seen.add(tool)
                            for name in set(o.ref_re.findall(json.dumps(c.get('input', '')))):
                                meta['refs_any'] += 1
                                meta['refs_key'] += name.lower().startswith(o.key)
                    previous = msgs.get(m['id'])
                    rels = previous[0] if previous else []
                    rels = rels if rel in rels else rels + [rel]  # a forked session repeats ids in another file
                    effort = reasoning_effort(m, r, m['usage']) or (previous[-1] if previous else '')
                    # last usage wins, preserving any explicit effort from an earlier record of the same message
                    msgs[m['id']] = (rels, ts, m.get('model') or '', r.get('cwd', ''), m['usage'], effort)
        meta['first'] = meta['first'] or meta['queued'] or ''
        files[rel] = meta
        if not sub:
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

def scan_codex(o, lanes):
    sessions, calls, maybe, seen = {}, [], [], set()
    for aliases in transcript_paths(sorted(glob.glob(f'{o.codex_root}/**/rollout-*.jsonl', recursive=True))):
        f = aliases[0]
        with f.open(encoding='utf-8', errors='replace') as fh:
            try:
                meta = json.loads(fh.readline())['payload']
            except (ValueError, KeyError, TypeError):
                continue
            cwd, sid = meta.get('cwd') or '', meta.get('id') or meta.get('session_id') or Path(f).stem
            start = meta.get('timestamp') or ''
            ours = o.key in cwd.lower() or bool(lanes.sessions.get(sid))
            prompt, model, effort = None, meta.get('model') or '', ''
            records, totals, has_records = [], [], False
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
                if ty == 'turn_context':
                    model = p.get('model') or model
                    effort = reasoning_effort(p)
                elif ty == 'response_item' and prompt is None:
                    prompt = codex_user_text(p)
                    if not ours and prompt is not None:
                        ours = not interactive and bool(lanes.reviewer_from_prompt(prompt, model, 'codex', start))
                        if not ours:
                            if o.key in prompt.lower():
                                maybe.append([sid, cwd, f, prompt[:200].replace('\n', ' ')])
                            break
                elif ty == 'token_usage_record':
                    has_records = True  # even when every record is a duplicate, this is no legacy file
                    if sid in o.exclude_session:
                        continue  # an excluded session never claims a shared response id
                    rid = p.get('response_id')
                    if rid is not None:
                        if rid in seen:
                            continue
                        seen.add(rid)
                    records.append((ts, p.get('model') or model, reasoning_effort(p) or effort, p.get('usage') or {}))
                elif ty == 'event_msg' and p.get('type') == 'token_count' and p.get('info'):
                    totals.append((ts, model, effort, p['info'].get('total_token_usage') or {}))
        if not ours:
            continue
        if not has_records and sid not in o.exclude_session:  # older rollouts: per-call usage = growth of the running total
            prev = {}
            for ts, m, e, tot in totals:
                total = tot.get('total_tokens', 0)
                if total == prev.get('total_tokens', 0):
                    continue  # the same total repeated
                base = prev if total > prev.get('total_tokens', 0) else {}  # a drop: the total restarted at this call
                if (sid, ts, total) not in seen:  # a copied legacy file counts once
                    seen.add((sid, ts, total))
                    records.append((ts, m, e, {k: tot.get(k, 0) - base.get(k, 0) for k in tot}))
                prev = tot
        s = sessions.setdefault(sid, dict(cwd=cwd, start=start, first=prompt or '', files=0,
                                          interactive=interactive,
                                          parent=spawn.get('parent_thread_id') if isinstance(spawn, dict) else None))
        if start < s['start'] or not s['first']:  # role comes from the earliest rollout
            s.update(start=start, first=prompt or s['first'])
        s['files'] += 1
        calls += [(sid, ts, m, e, u) for ts, m, e, u in records]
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
    files, msgs = scan_claude(o, lanes)
    sessions, calls, maybe = scan_codex(o, lanes)
    cwds = {c for f in files.values() if not f['mixed'] for c in f['cwds']} | {s['cwd'] for s in sessions.values()}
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

    ledger, notes = [], collections.Counter()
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
    for rels, ts, model, cwd, usage, effort in msgs.values():
        if parse_ts(ts) is None:
            notes['calls with a missing or malformed timestamp (left out)'] += 1
            continue
        if not in_window(o, ts) or model == '<synthetic>':
            continue
        # an id in several files (a forked session): take the first file whose session counts
        mapped = True  # an unmapped entrypoint keeps explicit Run evidence but never the time window
        f = files[next((r for r in rels if not files[r]['excluded']
                        and (not files[r]['mixed'] or files[r]['session'] in counted)), rels[-1])]
        if f['excluded']:
            continue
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
                notes[f"claude calls with an unmapped entrypoint '{parent['entry'] or '(none)'}' (prompt only, no time window)"] += 1
                role = prompt_role(parent['first'], in_repo(cwd)) or 'unclassified session'
                f = parent
        run, how = attribute(role, [f['session']], f['first'], f['dir'], ts, cwd, window=mapped)
        # an assistant session spans many beads, so its first prompt names none of them reliably
        bead = runs[run]['bead'] if run else '' if role.startswith('assistant (') or role == 'assistant' else bead_from(f['first'], f['dir'])
        how = how if run else ('id in prompt or dir name' if bead else how)
        for m2, kind, c, fast, row_effort in claude_usage_rows(usage, model, effort):
            if not any(c[k] for k in ('input_uncached', 'cache_write_5m', 'cache_write_1h', 'cache_write_untiered', 'cache_read', 'output')):
                continue
            name = m2 + (' [advisor]' if kind == 'advisor' else '')
            usd = price_claude(lookup(prices['claude'], m2), c, fast)
            notes['claude cache writes without a tier (priced at 1h)'] += c['cache_write_untiered']
            notes['claude fast-mode calls'] += fast
            notes['claude web searches (unpriced unless prices.json sets web_search_per_request)'] += c['web_searches']
            notes['home ' + home_of(cwd)] += bool(home_of(cwd))
            ledger.append(dict(provider='claude', model=name, role=role,
                               seat=seat or (seat_of(m2) if 'rloop' in role or role == 'panel reader' else ''),
                               run=run, bead=bead or 'unattributed', attribution=how, day=utc_day(ts), ts=ts, session=f['session'],
                               **c, fast=int(fast), long_context=0, weight=weight(c), usd=usd, effort=row_effort))

    # Codex
    for sid, ts, model, effort, u in calls:
        if parse_ts(ts) is None:
            notes['calls with a missing or malformed timestamp (left out)'] += 1
            continue
        if not in_window(o, ts):
            continue
        s = sessions[sid]
        if sid in o.exclude_session:
            continue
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
        run, how = attribute(role, chain, root['first'] + '\n' + s['first'], '', ts, s['cwd'])
        bead = runs[run]['bead'] if run else '' if role == 'assistant (codex)' else \
            bead_from(s['first'], s['cwd']) if role == 'assistant subagent (codex)' else bead_from(s['first'], root['first'], s['cwd'])
        how = how if run else ('id in prompt or dir name' if bead else how)
        cwd = s['cwd']
        if cwd not in milestones:
            milestones[cwd] = milestone(cwd, o.key)
        step = ''
        if milestones[cwd]:
            run, launches = milestones[cwd]
            role, seat, how = 'run', '', 'run directory'
            when = parse_ts(ts)
            step = next((name for start, name in reversed(launches) if start <= when), 'unknown')
        # input_tokens includes the cached and cache-write parts (cache writes were 0 in every rollout seen so far)
        i, ca, cw = (u.get(k, 0) or 0 for k in ('input_tokens', 'cached_input_tokens', 'cache_write_input_tokens'))
        c = dict(input_uncached=i - ca - cw, cache_write_5m=0, cache_write_1h=0, cache_write_untiered=cw, cache_read=ca,
                 output=u.get('output_tokens', 0) or 0, reasoning_in_output=u.get('reasoning_output_tokens', 0) or 0,
                 web_searches=0)
        usd, long = price_codex(lookup(prices['codex'], model), c, i)
        notes['home ' + home_of(s['cwd'])] += bool(home_of(s['cwd']))
        ledger.append(dict(provider='codex', model=model, role=role,
                           seat=seat or (seat_of(model) if 'rloop' in role or role == 'panel reader' else ''),
                           run=run, step=step, bead=bead or 'unattributed', attribution=how, day=utc_day(ts), ts=ts, session=sid,
                           **c, fast=0, long_context=int(long), weight=weight(c), usd=usd, effort=effort))
    return ledger, runs, mains, counted, maybe, notes, prices


def write_csv(path, header, rows):
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def aggregate(ledger, key):
    a = collections.defaultdict(lambda: collections.Counter())
    for L in ledger:
        acc = a[key(L)]
        for k in NUM:
            acc[k] += L[k] or 0
        acc['calls'] += 1
        acc['unpriced_calls'] += L['usd'] is None
    return sorted(a.items(), key=lambda kv: -kv[1]['usd'])


def money(x):
    return f'${x:,.0f}' if x >= 10 else f'${x:,.2f}'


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
        out = [f'# Token ledger: {o.project}', '', 'No calls found.', *neon_sizes(neon)]
        (o.out / 'report.md').write_text('\n'.join(out) + '\n', encoding='utf-8')
        return money(0)
    tsr = sorted(L['ts'] for L in ledger)
    out = [f'# Token ledger: {o.project}', '',
           f'Coverage {tsr[0][:16]}Z to {tsr[-1][:16]}Z; {len(ledger):,} calls. Prices: {prices.get("as_of", "?")} '
           f'list rates ({prices.get("unit", "USD per million tokens")}). The weight is a price-free ratio; never add '
           'weights across providers.', '',
           f"Run repos: {', '.join(o.repos) or 'none found'}. Tracker id prefixes: {', '.join(o.prefixes)}.", '']
    total = cost(aggregate(ledger, lambda L: ())[0][1])
    out += [f'**Estimated API cost: {total}**', '', 'Only priced calls contribute to cost totals.', '', '## By provider', '',
            '| Provider | Uncached in | Cache write | Cache read | Output | Weight | API cost |', '|---|---|---|---|---|---|---|']
    for (prov,), v in aggregate(ledger, lambda L: (L['provider'],)):
        cw = v['cache_write_5m'] + v['cache_write_1h'] + v['cache_write_untiered']
        out.append(f"| {prov} | {tokens(v['input_uncached'])} | {tokens(cw)} | {tokens(v['cache_read'])} | "
                   f"{tokens(v['output'])} | {tokens(v['weight'])} | {cost(v)} |")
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
    gaps = [f'- {k}: {v:,}' for k, v in sorted(notes.items()) if v and not k.startswith('home ')]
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


def main(argv=None):
    o = parse_args(sys.argv[1:] if argv is None else argv)
    lanes = LaneRecords(o)
    ledger, runs, mains, counted, maybe, notes, prices = build(o, lanes)
    total = report(o, ledger, runs, mains, counted, maybe, notes, prices, lanes.neon)
    print(f'{len(ledger):,} calls; estimated API cost {total}; report: {o.out / "report.md"}')


if __name__ == '__main__':
    main()
