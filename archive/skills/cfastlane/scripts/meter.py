#!/usr/bin/env python3
"""Measure packet usage without limiting it.

  meter.py PKT [--phase session|review] [--assistant-transcript FILE] [--until ISO_UTC]
               [--cost-line] [--prices FILE]
  meter.py --claude-transcript FILE [--since ISO_UTC] [--until ISO_UTC] [--prices FILE]

New tokens are uncached input (including cache writes) plus output. Total adds
cached reads. Codex prices and counts one turn per distinct response usage
record. Older rollouts infer calls from cumulative counters, counting a nonzero
snapshot after a restart from zero. The legacy fields preserve the final snapshot.
Model responses can include a call the snapshot missed, so the reading shows both.

A Claude turn is one assistant message ID with usage, excluding synthetic
records. The final record in the time window wins.

The combined session is selected by the ID in turns/*/session/err and is
excluded from review. Transcripts are selected as before by modification time
(meter-start or review-start) and packet roots or Claude projects for the worktree and review snapshots.
Assistant usage uses message timestamps, from meter-start through --until
(inclusive, defaults to now). JSON readings go to meter.json or review-meter.json.
The cost line reads both phases and includes the assistant when supplied.
The session reading and cost line identify any packet turns recorded at xhigh.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from typing import NamedTuple

CODEX_SESSIONS = Path(os.environ.get('CFASTLANE_CODEX_SESSIONS', Path.home() / '.codex' / 'sessions'))
CLAUDE_PROJECTS = Path(os.environ.get('CFASTLANE_CLAUDE_PROJECTS', Path.home() / '.claude' / 'projects'))
DEFAULT_PRICES = Path(__file__).resolve().parents[2] / 'token-ledger' / 'scripts' / 'prices.json'
COUNTS = ('uncached_input', 'cached_input', 'cache_write', 'output', 'new', 'total',
          'measured_new', 'measured_total', 'turns')
REVIEW_PROMPT = re.compile(r'^You are a code reviewer in a fast lane\. Read the review brief '
                           r'(.+)/(?:[0-9]+-[a-z0-9_]+-)?review-brief\.md in full first and follow it\.')


class ReviewLaunch(NamedTuple):
    output: Path
    seat: str
    session: str | None
    started: float
    ended: float
    brief_dir: Path
    snapshot: Path | None


def config(pkt):
    cfg = json.loads((pkt / 'config.json').read_text())
    cfg.setdefault('roots', [str(pkt), cfg['worktree']])
    return cfg


def timestamp(iso):
    dt = datetime.fromisoformat(iso.replace('Z', '+00:00'))
    return dt.replace(tzinfo=timezone.utc).timestamp() if dt.tzinfo is None else dt.timestamp()


def record_time(iso):
    try:
        return timestamp(iso) if iso else None
    except ValueError:
        return None


def records(path):
    with path.open(encoding='utf-8', errors='replace') as f:
        for line in f:
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def price_entry(table, model):
    if model in table:
        return table[model]
    base = re.sub(r'(?:-\d{8}|\[[^\]]*\])$', '', model)
    return table.get(base)


def token_counts(uncached, cached, written, output, total=None, turns=0):
    new = uncached + output
    total = new + cached if total is None else total
    return dict(uncached_input=uncached, cached_input=cached, cache_write=written,
                output=output, new=new, total=total, measured_new=new, measured_total=total, turns=turns)


def codex_counts(u, turns=0):
    cached = u.get('cached_input_tokens', 0)
    return token_counts(u['input_tokens'] - cached, cached, u.get('cache_write_input_tokens', 0),
                        u['output_tokens'], u.get('total_tokens'), turns)


def codex_usd(rate, u):
    n = codex_counts(u)
    long = rate.get('long_context')
    if long and u['input_tokens'] > long['threshold']:
        rate = long
    written = n['cache_write']
    return ((n['uncached_input'] - written) * rate['input'] + n['cached_input'] * rate['cached_input']
            + written * rate.get('cache_write', rate['input']) + n['output'] * rate['output']) / 1e6


def claude_counts(u):
    written = u.get('cache_creation_input_tokens') or 0
    return token_counts((u.get('input_tokens') or 0) + written, u.get('cache_read_input_tokens') or 0,
                        written, u.get('output_tokens') or 0, turns=1)


def claude_usd(rate, u):
    n = claude_counts(u)
    parts = [i for i in u.get('iterations') or [] if i.get('type') == 'message'] or [u]
    write_5m = sum((p.get('cache_creation') or {}).get('ephemeral_5m_input_tokens') or 0 for p in parts)
    # Use the ledger's 1h rate for the 1h and untiered portions of the recorded writes.
    written = n['cache_write']
    write_5m = min(write_5m, written)
    usd = ((n['uncached_input'] - written) * rate['input'] + n['cached_input'] * rate['cache_read']
           + write_5m * rate['cache_write_5m'] + (written - write_5m) * rate['cache_write_1h']
           + n['output'] * rate['output']) / 1e6
    return usd * rate.get('fast_multiplier', 1) if u.get('speed') == 'fast' else usd


def prices_for_calls(prices, kind, calls):
    price_call = codex_usd if kind == 'codex' else claude_usd
    usd, priced, unpriced = 0.0, False, set()
    models = set()
    for model, usage in calls:
        if model:
            models.add(model)
        rate = price_entry(prices[kind], model)
        if rate is None:
            unpriced.add(model or 'unknown model')
        else:
            usd += price_call(rate, usage)
            priced = True
    return dict(cost_usd=usd if priced and not unpriced else None,
                priced_cost_usd=usd if priced else None, prices_as_of=prices['as_of'],
                models=sorted(models), unpriced_models=sorted(unpriced))


def codex_usage(stream, meta, prices):
    responses, increases = [], []
    seen_responses = set()
    snapshot = {}
    model = meta.get('model') or ''
    for row in stream:
        kind, p = row.get('type'), row.get('payload') or {}
        if kind == 'turn_context':
            model = p.get('model') or model
        elif kind == 'token_usage_record' and p.get('usage'):
            response_id = p.get('response_id')
            if response_id and response_id in seen_responses:
                continue
            if response_id:
                seen_responses.add(response_id)
            responses.append((p.get('model') or model, p['usage']))
        elif kind == 'event_msg' and p.get('type') == 'token_count':
            current = (p.get('info') or {}).get('total_token_usage')
            if not current:
                continue
            if not responses:
                total = current['total_tokens']
                previous_total = snapshot.get('total_tokens', 0)
                if total != previous_total and total > 0:
                    baseline = snapshot if total > previous_total else {}
                    increases.append((model, {k: value - baseline.get(k, 0) for k, value in current.items()}))
            snapshot = current
    calls = responses or increases
    if not calls:
        return None
    counts = sum_counts(codex_counts(usage, turns=1) for _, usage in calls)
    if snapshot:
        legacy = codex_counts(snapshot)
        counts.update(new=legacy['new'], total=legacy['total'])
    return dict(**counts, **prices_for_calls(prices, 'codex', calls))


def review_prompt_dir(row):
    if row.get('type') != 'user':
        return None
    content = (row.get('message') or {}).get('content') or []
    texts = [content] if isinstance(content, str) else [part.get('text', '') for part in content]
    for text in texts:
        match = REVIEW_PROMPT.match(text)
        if match:
            return Path(match[1]).resolve()
    return None


def claude_priced_calls(messages):
    for model, usage in messages:
        yield model, usage
        for iteration in usage.get('iterations') or []:
            if iteration.get('type') == 'advisor_message':
                yield iteration.get('model') or model, iteration


def claude_usage(path, prices, since=None, until=None, scan_review=False):
    """Use the last record inside the inclusive window for each assistant message ID."""
    started = None
    brief_dir = None
    seen = {}
    for row in records(path):
        ts = record_time(row.get('timestamp'))
        if ts is not None and (started is None or ts < started):
            started = ts
        if scan_review and brief_dir is None:
            brief_dir = review_prompt_dir(row)
        if since is not None and (ts is None or ts < since):
            continue
        if until is not None and (ts is None or ts > until):
            continue
        msg = row.get('message') or {}
        if (row.get('type') == 'assistant' and msg.get('id') and msg.get('usage')
                and msg.get('model') != '<synthetic>'):
            seen[msg['id']] = (msg.get('model') or '', msg['usage'])
    counts = sum_counts(claude_counts(u) for _, u in seen.values())
    costs = prices_for_calls(prices, 'claude', claude_priced_calls(seen.values()))
    costs['models'] = sorted({model for model, _ in seen.values() if model})
    return started, brief_dir, dict(**counts, **costs)


def sum_counts(rows):
    counts = dict.fromkeys(COUNTS, 0)
    for row in rows:
        for key in counts:
            counts[key] += row[key]
    return counts


def session_id(log):
    try:
        with log.open(encoding='utf-8', errors='replace') as f:
            for line in f:
                match = re.match(r'^session id: *([A-Za-z0-9-]+)', line)
                if match:
                    return match[1]
    except OSError:
        pass
    return None


def codex_rows(roots, since, combined_id, phase, prices):
    for path in sorted(CODEX_SESSIONS.glob('*/*/*/*.jsonl')):
        try:
            mtime = path.stat().st_mtime
            if mtime < since:
                continue
            stream = records(path)
            meta = next(stream, {}).get('payload') or {}
            sid = meta.get('id')
            if (sid == combined_id) != (phase == 'session'):
                continue
            cwd = Path(meta.get('cwd') or '/nonexistent').resolve()
            if not any(cwd == r or r in cwd.parents for r in roots):
                continue
            usage = codex_usage(stream, meta, prices)
        except OSError:
            continue
        if usage:
            start = record_time(meta.get('timestamp'))
            yield sid, start if start is not None else mtime, None, dict(
                kind='codex', session=path.name, cwd=str(cwd), **usage)


def claude_rows(worktree, since, combined_id, phase, prices, assistant, seen_reviews):
    folder = CLAUDE_PROJECTS / re.sub(r'[^A-Za-z0-9]', '-', str(worktree))
    for path in sorted(folder.glob('*.jsonl')):
        # A Claude transcript is named by its session ID.
        if (path.stem == combined_id) != (phase == 'session'):
            continue
        if phase == 'review':
            # Distinct snapshot paths can map to the same Claude project directory.
            transcript = path.resolve()
            if transcript == assistant or transcript in seen_reviews:
                continue
            seen_reviews.add(transcript)
        try:
            mtime = path.stat().st_mtime
            if mtime < since:
                continue
            start, brief_dir, usage = claude_usage(path, prices, scan_review=phase == 'review')
        except OSError:
            continue
        if usage['turns']:
            yield path.stem, start if start is not None else mtime, brief_dir, dict(
                kind='claude', session=path.name, cwd=str(worktree), **usage)


def review_outputs(pkt):
    outputs = {pkt / 'review', *pkt.glob('review-*')}
    try:
        for launch in records(pkt / 'review-launches.jsonl'):
            if out := launch.get('out'):
                outputs.add(pkt / out)
    except FileNotFoundError:
        pass
    return sorted({out.resolve() for out in outputs})


def review_seats(pkt):
    """Each launch and failed probe is separate, including retries."""
    launches, missing = [], []
    for out in review_outputs(pkt):
        record = out / 'snapshot.json'
        snapshot = Path(json.loads(record.read_text())['snapshot']).resolve() if record.is_file() else None
        for unit in sorted(out.glob('*/unit')):
            folder = unit.parent
            if folder.name == 'snapshot' or folder.name.endswith('-probe') or not unit.is_file():
                continue
            finished = folder / 'exit'
            # The wait record preserves the original location when taking a reading from a packet copy.
            record = folder / 'record'
            original = Path(record.read_text().strip()).parent if record.is_file() else pkt
            launches.append(ReviewLaunch(out, folder.name, session_id(folder / 'err'), unit.stat().st_mtime,
                                         finished.stat().st_mtime if finished.is_file() else float('inf'),
                                         snapshot.parent if snapshot else original, snapshot))
        for probe in sorted(out.glob('*-missing')):
            if probe.is_file():
                missing.append((out, probe.name.removesuffix('-missing')))
    return launches, missing


def model_seat(models):
    seats = {seat for model in models for seat in ('opus', 'fable', 'sol', 'astra')
             if seat in re.split(r'[-\[]', model)}
    return next(iter(seats)) if len(seats) == 1 else None


def review_rows(rows, launches, missing, worktree):
    matches = []
    for sid, start, brief_dir, row in rows:
        exact = [launch for launch in launches if launch.session and sid == launch.session]
        # Claude's plain reader output lacks a session ID. Confirm the packet
        # or frozen output from the launcher prompt before matching the seat and launch interval.
        seat = model_seat(row['models'])
        eligible = [launch for launch in launches
                    if not launch.session and brief_dir == launch.brief_dir
                    and launch.started <= start <= launch.ended and launch.seat in ('opus', 'fable')
                    and (not seat or launch.seat == seat)]
        candidates = exact or eligible
        matches.append((row, seat, candidates[0] if len(candidates) == 1 else None))

    counts = Counter(match for _, _, match in matches)
    measured = set()
    result = []
    for row, fallback, match in matches:
        seat = fallback if not launches else None
        if match and (match.session or counts[match] == 1):
            seat = match.seat
            measured.add(match)
            row['review_output'] = match.output.name
            if row['kind'] == 'claude':
                row['cwd'] = str(match.snapshot or worktree)
        result.append(dict(row, seat=seat))
    for launch in launches:
        if launch not in measured:
            result.append(unmeasured(launch.output, launch.seat, 'not measured'))
    result.extend(unmeasured(out, seat, 'missing seat') for out, seat in missing)
    return result


def unmeasured(out, seat, status):
    return dict(kind='reviewer', session=None, cwd=None, **dict.fromkeys(COUNTS), seat=seat,
                review_output=out.name, status=status, cost_usd=None, priced_cost_usd=None,
                models=[], unpriced_models=[])


def summary(rows, date):
    counts = sum_counts(row for row in rows if row['turns'] is not None)
    amounts = [row['priced_cost_usd'] for row in rows if row['priced_cost_usd'] is not None]
    subtotal = sum(amounts) if amounts else None
    missing = sum(row['turns'] is None for row in rows)
    models = sorted({model for row in rows for model in row['unpriced_models']})
    return dict(**counts, cost_usd=None if missing or models else subtotal, priced_cost_usd=subtotal,
                prices_as_of=date, unpriced_models=models, unmeasured_participants=missing)


def phase_result(cfg, phase, rows, prices):
    totals = summary(rows, prices['as_of'])
    return dict(packet=cfg['name'], phase=phase, new_tokens=totals['new'], total_diagnostic=totals['total'],
                participants=rows, **totals, measurement='Totals cover measured transcripts.')


def xhigh_turns(pkt):
    turns = []
    for effort in pkt.glob('turns/*/session/effort'):
        number = effort.parent.parent.name
        if number.isdecimal() and effort.read_text().strip() == 'xhigh':
            turns.append(int(number))
    return sorted(turns)


def reading(pkt, cfg, phase, prices, assistant):
    stamp = pkt / ('meter-start' if phase == 'session' else 'review-start')
    launches, missing = review_seats(pkt) if phase == 'review' else ([], [])
    worktree = Path(cfg['worktree']).resolve()
    if phase == 'review' and not stamp.exists() and not launches:
        return phase_result(cfg, phase, review_rows([], launches, missing, worktree), prices)
    since = float(stamp.read_text().strip())
    combined_id = next((sid for log in sorted(pkt.glob('turns/*/session/err')) if (sid := session_id(log))), None)
    if combined_id is None:
        sys.exit('combined session id unavailable: cannot separate session and reviewer tokens')
    roots = {Path(r).resolve() for r in cfg['roots']}
    roots.update(launch.snapshot for launch in launches if launch.snapshot)
    rows = list(codex_rows(roots, since, combined_id, phase, prices))
    claude_workdirs = {worktree}
    claude_workdirs.update(launch.snapshot for launch in launches
                           if launch.snapshot and launch.seat in ('opus', 'fable'))
    seen_reviews = set()
    for workdir in sorted(claude_workdirs):
        rows.extend(claude_rows(workdir, since, combined_id, phase, prices, assistant, seen_reviews))
    participants = (review_rows(rows, launches, missing, worktree) if phase == 'review'
                    else [row for _, _, _, row in rows])
    result = phase_result(cfg, phase, participants, prices)
    if phase == 'session' and (turns := xhigh_turns(pkt)):
        result['xhigh_turns'] = turns
    return result


def write_reading(pkt, result):
    out = pkt / ('meter.json' if result['phase'] == 'session' else 'review-meter.json')
    tmp = out.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(result, indent=2) + '\n')
    tmp.replace(out)


def format_cost(row):
    parts = []
    price = row['priced_cost_usd']
    if price is not None:
        coverage = '' if row['cost_usd'] is not None else ' priced subtotal'
        amount = f'{price:.9f}'.rstrip('0')
        whole, fraction = amount.split('.')
        parts.append(f'${whole}.{fraction.ljust(6, "0")}{coverage} (prices {row["prices_as_of"]})')
    if row['unpriced_models']:
        parts.append('unpriced: ' + ', '.join(row['unpriced_models']))
    return ', '.join(parts) if parts else 'cost unavailable'


def format_counts(row):
    turns = row['turns']
    unit = 'turn' if turns == 1 else 'turns'
    tokens = f'{row["measured_new"]:,} new, {row["measured_total"]:,} total'
    if (row['new'], row['total']) != (row['measured_new'], row['measured_total']):
        tokens += f' (snapshot {row["new"]:,} new, {row["total"]:,} total)'
    return f'{tokens}, {turns:,} {unit}, {format_cost(row)}'


def cost_line(session, review, assistant):
    parts = ['session ' + (format_counts(session) if session['turns'] else 'not measured')]
    seats = {}
    for row in review['participants']:
        name = row.get('seat') or f'{row["kind"]} (seat unknown)'
        if row.get('status'):
            parts.append(f'{name} {row["status"]} ({row["review_output"]})')
        else:
            seats.setdefault(name, []).append(row)
    parts.extend(f'{seat} {format_counts(summary(rows, review["prices_as_of"]))}'
                 for seat, rows in sorted(seats.items()))
    if assistant:
        parts.append('assistant ' + (format_counts(assistant) if assistant['turns'] else 'not measured'))
    if turns := session.get('xhigh_turns'):
        parts.append('xhigh: ' + ', '.join(f'turn {number}' for number in turns))
    return f'Cost for {session["packet"]} | ' + ' | '.join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('packet', nargs='?', type=Path)
    parser.add_argument('--phase', choices=('session', 'review'), default='session')
    parser.add_argument('--claude-transcript', type=Path)
    parser.add_argument('--since')
    parser.add_argument('--assistant-transcript', type=Path)
    parser.add_argument('--until', type=timestamp)
    parser.add_argument('--cost-line', action='store_true')
    parser.add_argument('--prices', type=Path, default=DEFAULT_PRICES)
    args = parser.parse_args()
    prices = json.loads(args.prices.read_text())
    if args.claude_transcript:
        since = args.since or ''
        _, _, usage = claude_usage(args.claude_transcript, prices, timestamp(since) if since else None, args.until)
        print(json.dumps(dict(since=since, messages=usage['turns'], **usage)))
        return
    if not args.packet:
        parser.error('provide PKT or --claude-transcript FILE')
    pkt = args.packet.resolve()
    cfg = config(pkt)
    assistant = None
    path = args.assistant_transcript.resolve() if args.assistant_transcript else None
    if path:
        since = float((pkt / 'meter-start').read_text().strip())
        until = args.until if args.until is not None else datetime.now(timezone.utc).timestamp()
        _, _, usage = claude_usage(path, prices, since, until)
        row = dict(kind='claude', session=path.name, cwd=None, **usage)
        assistant = dict(phase_result(cfg, 'assistant', [row], prices), since=since, until=until)
    if args.cost_line:
        session = reading(pkt, cfg, 'session', prices, path)
        review = reading(pkt, cfg, 'review', prices, path)
        if assistant:
            session['assistant'] = assistant
        write_reading(pkt, session)
        write_reading(pkt, review)
        print(cost_line(session, review, assistant))
        return
    result = reading(pkt, cfg, args.phase, prices, path)
    if assistant:
        result['assistant'] = assistant
    write_reading(pkt, result)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
