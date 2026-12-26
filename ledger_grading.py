#!/usr/bin/env python3
"""Extract retained SPCX originals and apply capture protocol version 7 offline."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
from fractions import Fraction
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from zoneinfo import ZoneInfo

NY = ZoneInfo('America/New_York')
LONDON = ZoneInfo('Europe/London')
UTC = dt.timezone.utc
PRICE_SOURCES = ('exchange', 'second', 'third')
SOURCES = (*PRICE_SOURCES, 'short_interest', 'results_release', 'finra_calendar', 'notice')
OUTCOMES = ('no fall', 'fall, recovered', 'fall, not recovered')
FINER = 'finer than a cent, not compared'
EXCEPTION_LISTS = ('results_releases', 'halts', 'corporate_actions', 'market_closures',
                   'calendar_changes', 'discretionary_releases')
SELECTIONS = {
    'Reference close, fall and recovery, as one bundle (D2 to D4)': 'bundle R',
    'The third price source (D6)': 'Yahoo Finance, for disputes only',
    'Checkpoints already passed (D9)': 'graded, with a label',
    'The roster (D10)': 'the ladder',
    'Registration (D11)': 'public registration',
    'Extraction and grading (4.5)': 'new code',
}


class Refusal(ValueError):
    """An input does not meet the frozen protocol or supported format."""


def require(condition, reason):
    if not condition:
        raise Refusal(reason)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'duplicate JSON key')
        result[key] = value
    return result


def reject_constant(value):
    raise Refusal('non-standard JSON constant')


def loads(data):
    return json.loads(data, object_pairs_hook=unique_pairs, parse_float=str,
                      parse_constant=reject_constant)


def load(path):
    return loads(Path(path).read_text(encoding='utf-8'))


def encoded(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def check_disclosure(value):
    text = json.dumps(value, ensure_ascii=False)
    require(not re.search(r'/(?:var/)?home/|[A-Za-z]:\\\\Users\\\\', text),
            'output contains a private absolute path')


def new_output(path, input_trees=()):
    path = Path(path)
    require(not path.exists() and not path.is_symlink(), 'existing output path refused')
    require(path.parent.is_dir(), 'output parent is not a directory')
    resolved = path.resolve()
    for tree in input_trees:
        require(not resolved.is_relative_to(Path(tree).resolve()), 'output inside read-only input tree')
    return path


def write_json(path, value):
    check_disclosure(value)
    with Path(path).open('xb') as stream:
        stream.write(encoded(value))


def iso_day(value):
    require(isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value), 'invalid ISO session date')
    day = dt.date.fromisoformat(value)
    require(day.year in (2026, 2027), 'date outside covered calendar years 2026 and 2027')
    return day


def utc_time(value):
    require(isinstance(value, str) and value.endswith('Z'), 'UTC timestamp must end in Z')
    stamp = dt.datetime.fromisoformat(value)
    require(stamp.tzinfo is not None and stamp.utcoffset() == dt.timedelta(0), 'invalid UTC timestamp')
    iso_day(stamp.date().isoformat())
    return stamp


def utc_text(value):
    return value.astimezone(UTC).isoformat().replace('+00:00', 'Z')


def row_date(value):
    require(isinstance(value, str), 'row date is not text')
    value = ' '.join(value.split())
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return iso_day(value).isoformat()
    for fmt in ('%m/%d/%Y', '%b %d, %Y', '%B %d, %Y'):
        try:
            day = dt.datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            continue
        iso_day(day)
        return day
    raise Refusal('unrecognised row date')


def numeric_text(value, field):
    require(isinstance(value, str), field + ' is not published text')
    text = value.strip()
    require(re.fullmatch(r'(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?', text) is not None,
            'invalid ' + field)
    return text.replace(',', '')


def price(value, source='price', session=''):
    if value is None:
        return None
    require(isinstance(value, str), source + ' close is not published text ' + session)
    text = value.strip()
    if text in ('', '-', '--', 'N/A'):
        return None
    text = text.removeprefix('$')
    try:
        text = numeric_text(text, 'close')
        require('.' not in text or len(text.split('.')[1]) <= 2, 'more than two decimal places')
    except Refusal:
        raise Refusal(source + ' invalid close or precision at ' + session) from None
    whole, _, decimals = text.partition('.')
    return str(int(whole)) + '.' + decimals.ljust(2, '0')


def finer_than_a_cent(value):
    """The published figure of a plain price with more than two decimals, unrounded, or None for any other value."""
    text = value.strip().removeprefix('$') if isinstance(value, str) else ''
    if re.fullmatch(r'(?:\d+|\d{1,3}(?:,\d{3})+)\.\d{3,}', text) is None:
        return None
    return text.replace(',', '')


def exact_text(value):
    value = Fraction(value)
    denominator = value.denominator
    twos = fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        return str(value)
    places = max(twos, fives)
    units = value.numerator * (10 ** places // value.denominator)
    sign = '-' if units < 0 else ''
    digits = str(abs(units)).zfill(places + 1)
    if not places:
        return sign + digits
    text = sign + digits[:-places] + '.' + digits[-places:]
    return text.rstrip('0').rstrip('.')


def two_places(value):
    value = Fraction(value) * 100
    units, remainder = divmod(value.numerator, value.denominator)
    if 2 * remainder > value.denominator or (2 * remainder == value.denominator and units % 2):
        units += 1
    return str(units // 100) + '.' + str(units % 100).zfill(2)


def check_bundle(reference, fall, recovery_first, recovery_last):
    require((reference, fall, recovery_first, recovery_last) == (-1, 1, 2, 11), 'only bundle R is permitted')


def adjudicate(exchange, second, third):
    values = [price(p, source) for p, source in zip((exchange, second, third), PRICE_SOURCES)]
    exchange_value, second_value, third_value = values
    if exchange_value is None and second_value is None:
        return {'agreement': 'missing', 'candidates': []}
    if exchange_value is None or second_value is None:
        original = exchange if exchange_value is not None else second
        return {'agreement': 'single_source', 'candidates': [original]}
    if Fraction(exchange_value) == Fraction(second_value):
        return {'agreement': 'corroborated', 'candidates': [exchange]}
    if third_value is not None and Fraction(third_value) == Fraction(exchange_value):
        return {'agreement': 'corroborated_third', 'candidates': [exchange]}
    candidates = {}
    for original, normalized in zip((exchange, second, third), values):
        if normalized is not None:
            candidates.setdefault(Fraction(normalized), original)
    return {'agreement': 'disputed', 'candidates': [candidates[v] for v in sorted(candidates)]}


def grade_closes(rows):
    require(isinstance(rows, list) and len(rows) == 13, 'bundle R requires 13 session rows')
    reference_offset, fall_offset = -1, 1
    recovery_offsets = list(range(2, 12))
    check_bundle(reference_offset, fall_offset, recovery_offsets[0], recovery_offsets[-1])
    agreements, candidates = {}, {}
    for offset, row in zip(range(-1, 12), rows):
        require(isinstance(row, dict) and set(('exchange', 'second', 'third', 'factor', 'halted')) <= set(row),
                'invalid core session row')
        require(type(row['halted']) is bool, 'halt flag must be a boolean')
        factor = Fraction(1) if row['factor'] is None else action_factor(row['factor'])
        require(offset != -1 or row['factor'] is None, 'a factor cannot apply to s-1')
        decision = adjudicate(row['exchange'], row['second'], row['third'])
        if row['halted']:
            decision = {'agreement': 'missing', 'candidates': []}
        agreements[str(offset)] = decision['agreement']
        candidates[offset] = [Fraction(price(v)) * factor for v in decision['candidates']]
    refs = candidates[reference_offset]
    if refs:
        reference_trials = refs
    else:
        boundaries = sorted({v for values in candidates.values() for v in values})
        reference_trials = ([boundaries[0] - 1, boundaries[-1] + 1] + boundaries +
                            [(a + b) / 2 for a, b in zip(boundaries, boundaries[1:])]) if boundaries else [Fraction(0)]
    possibilities = set()
    fall_values = candidates[fall_offset]
    for reference in reference_trials:
        no_fall_possible = not fall_values or max(fall_values) >= reference
        fall_possible = not fall_values or min(fall_values) < reference
        if no_fall_possible:
            possibilities.add('no fall')
        if fall_possible:
            if any(not candidates[o] or max(candidates[o]) >= reference for o in recovery_offsets):
                possibilities.add('fall, recovered')
            if all(not candidates[o] or min(candidates[o]) < reference for o in recovery_offsets):
                possibilities.add('fall, not recovered')
    possible_outcomes = [o for o in OUTCOMES if o in possibilities]
    outcome = possible_outcomes[0] if len(possible_outcomes) == 1 else None
    decisive = [reference_offset, fall_offset]
    rank = {'corroborated': 0, 'corroborated_third': 0, 'single_source': 1, 'disputed': 2, 'missing': 3}
    recovering = [o for o in recovery_offsets if refs and candidates[o] and min(candidates[o]) >= max(refs)]
    if outcome == 'fall, recovered':
        require(bool(recovering), 'invariant recovery has no decisive recovering close')
        decisive.append(min(recovering, key=lambda o: (rank[agreements[str(o)]], o)))
    elif outcome == 'fall, not recovered':
        decisive.extend(recovery_offsets)
    elif outcome is None and any(o.startswith('fall,') for o in possible_outcomes):
        if recovering:
            decisive.append(min(recovering, key=lambda o: (rank[agreements[str(o)]], o)))
        else:
            decisive.extend(recovery_offsets)
    if outcome is None:
        evidence_status = 'unresolved'
    else:
        worst = max(rank[agreements[str(o)]] for o in decisive)
        evidence_status = {0: 'corroborated', 1: 'single-source', 2: 'disputed, outcome unchanged', 3: 'unresolved'}[worst]
    return {'outcome': outcome, 'possible_outcomes': possible_outcomes, 'evidence_status': evidence_status,
            'decisive_offsets': decisive, 'agreement': agreements}


class Calendar:
    """Regular sessions derived from the supplied complete holiday lists."""

    def __init__(self, path, exceptions=None):
        self.record = load(path)
        require(self.record['covered_years'] == [2026, 2027], 'unsupported calendar coverage')
        self.closed = set(self.record['closed_days_used'])
        self.early = dict(self.record['early_closes'])
        self.regular_close = self.record['regular_close_new_york']
        self.opened = set()
        exceptions = exceptions or {}
        for item in exceptions.get('market_closures', []):
            iso_day(item['date'])
            self.closed.add(item['date'])
        changes = set()
        for item in exceptions.get('calendar_changes', []):
            day = iso_day(item['date']).isoformat()
            require(day not in changes, 'multiple calendar changes for one date are ambiguous')
            changes.add(day)
            require(item['kind'] in ('closed', 'open', 'early_close'), 'unknown calendar change kind')
            utc_time(item['recorded_at_utc'])
            if item['kind'] == 'closed':
                self.closed.add(day)
            elif item['kind'] == 'open':
                require(not any(c['date'] == day for c in exceptions.get('market_closures', [])),
                        'conflicting open and market closure')
                self.closed.discard(day)
                self.opened.add(day)
                if item.get('close_new_york'):
                    self.early[day] = item['close_new_york']
            else:
                require(day not in self.closed, 'early close on a closed day')
                self.early[day] = item['close_new_york']
        for day in self.closed | set(self.early) | self.opened:
            iso_day(day)
        for close in [self.regular_close, *self.early.values()]:
            require(isinstance(close, str) and re.fullmatch(r'\d{2}:\d{2}', close), 'invalid scheduled close')
            require(dt.time(9, 30) < dt.time.fromisoformat(close) <= dt.time(16), 'unsupported scheduled close')
        self.days = []
        day = dt.date(2026, 1, 1)
        while day.year <= 2027:
            text = day.isoformat()
            if text not in self.closed and (day.weekday() < 5 or text in self.opened):
                self.days.append(text)
            day += dt.timedelta(days=1)

    def require_session(self, day):
        iso_day(day)
        require(day in self.days, 'row date is not a calendar session: ' + day)
        return day

    def scheduled_close(self, day):
        self.require_session(day)
        return dt.datetime.combine(iso_day(day), dt.time.fromisoformat(self.early.get(day, self.regular_close)), NY)

    def fixed_s0(self, day):
        iso_day(day)
        options = [d for d in self.days if d >= day]
        require(bool(options), 'fixed release exceeds calendar')
        return options[0]

    def results_s0(self, released_at_utc):
        stamp = utc_time(released_at_utc)
        opens = [d for d in self.days if dt.datetime.combine(iso_day(d), dt.time(9, 30), NY) > stamp]
        require(len(opens) >= 2, 'results-linked release exceeds calendar')
        return opens[1]

    def window(self, s0):
        self.require_session(s0)
        index = self.days.index(s0)
        require(index >= 1 and index + 11 < len(self.days), 'checkpoint window exceeds calendar')
        return self.days[index - 1:index + 12]

    def as_of(self, timestamp):
        stamp = utc_time(timestamp)
        closed = [d for d in self.days if self.scheduled_close(d) < stamp]
        require(bool(closed), 'capture precedes first completed session')
        return closed[-1]


def guard_180(entry):
    require(entry['id'] != 'clause-e-180' or entry.get('release_date') == '2026-12-08',
            'clause (e) is fixed on 8 December 2026')


def make_dates(calendar, roster, exceptions):
    require(roster.get('schema') == 'ledger-roster-1', 'unsupported roster schema')
    cutoff = iso_day(roster['falsifier_cutoff']).isoformat()
    first = iso_day(roster['first_release_date']).isoformat()
    releases = {}
    for item in exceptions.get('results_releases', []):
        require(item['roster_id'] not in releases, 'duplicate results-release dating')
        releases[item['roster_id']] = item['released_at_utc']
    groups, undated, known_ids = {}, [], set()
    for entry in roster['entries']:
        identity = entry['id']
        require(isinstance(identity, str) and re.fullmatch(r'[a-zA-Z0-9_-]+', identity), 'unsafe checkpoint id')
        require(identity not in known_ids, 'duplicate roster id')
        known_ids.add(identity)
        guard_180(entry)
        require(identity not in ('clause-b', 'ipo-float') and
                not any(t['ladder_text'] == 'IPO float' or t['ladder_text'].startswith('clause (b)')
                        for t in entry['tranches']), 'clause (b) and IPO float are not checkpoints')
        require(entry['date_kind'] in ('fixed', 'results_linked'), 'unknown release date kind')
        tranches = []
        for tranche in entry['tranches']:
            require(type(tranche['ceiling_shares']) is int and tranche['ceiling_shares'] >= 0,
                    'invalid tranche ceiling')
            tranches.append({'name': entry['name'] if len(entry['tranches']) == 1 else tranche['ladder_text'],
                             'ceiling_shares': tranche['ceiling_shares']})
        if entry['date_kind'] == 'results_linked':
            s0 = calendar.results_s0(releases[identity]) if identity in releases else None
            release_date = s0
            rule = 'second regular session opening strictly after results release at 09:30 New York time'
        else:
            release_date = iso_day(entry['release_date']).isoformat()
            s0 = calendar.fixed_s0(release_date)
            rule = 'first regular session on or after fixed date'
        included = (first <= release_date <= cutoff) if release_date else identity != 'extended-f'
        included = included and identity != 'extended-f'
        member = {'id': identity, 'name': entry['name'], 'release_date': release_date,
                  'date_kind': entry['date_kind'], 's0_rule': rule, 'included': included,
                  'tranches': tranches, 'in_v2_table': entry['in_v2_table']}
        if s0 is None:
            undated.append(member)
        else:
            groups.setdefault(s0, []).append(member)
    require(set(releases) <= known_ids, 'results release names an unknown roster id')
    for item in exceptions.get('results_releases', []):
        entry = next(e for e in roster['entries'] if e['id'] == item['roster_id'])
        require(entry['date_kind'] == 'results_linked', 'results release cannot redate a fixed checkpoint')
    rows = []
    for s0, members in sorted(groups.items()):
        members.sort(key=lambda m: m['id'])
        window = calendar.window(s0)
        close = calendar.scheduled_close(window[0])
        row = {'id': '+'.join(m['id'] for m in members),
               'tranches': [t for m in members for t in m['tranches']],
               'release_date': min(m['release_date'] for m in members),
               'in_v2_table': any(m['in_v2_table'] for m in members),
               'date_kind': 'fixed' if any(m['date_kind'] == 'fixed' for m in members) else 'results_linked',
               's0_rule': '; '.join(dict.fromkeys(m['s0_rule'] for m in members)),
               'members': members, 'included': any(m['included'] for m in members),
               'label_deadline_utc': utc_text(close), 'label_deadline_new_york': close.isoformat(),
               'label_deadline_london': close.astimezone(LONDON).isoformat(),
               'overlaps': [], 'overlaps_undated': [m['id'] for m in undated]}
        row.update({key: window[offset + 1] for key, offset in (('s-1', -1), ('s0', 0), ('s+1', 1), ('s+10', 10), ('s+11', 11))})
        rows.append(row)
    for row in rows:
        row['overlaps'] = [{'session': other['s0'], 'tranche': m['name']}
                           for other in rows if other is not row and row['s-1'] <= other['s0'] <= row['s+11']
                           for m in other['members']]
        for item in exceptions.get('discretionary_releases', []):
            session = calendar.fixed_s0(item['date'])
            if row['s-1'] <= session <= row['s+11']:
                row['overlaps'].append({'session': session, 'tranche': item['note']})
        for item in exceptions.get('calendar_changes', []):
            if row['s-1'] <= item['date'] <= row['s+11']:
                start = dt.datetime.combine(iso_day(row['s-1']), dt.time(), NY)
                require(utc_time(item['recorded_at_utc']) < start, 'calendar change was not recorded before s-1')
    return {'rows': rows, 'undated': undated}


def label_for(reference_day, calendar, registration):
    deadline = calendar.scheduled_close(reference_day)
    if utc_time(registration['receipt']['push_time_utc']) < deadline:
        return 'pre-registered'
    if utc_time(registration['approval_time_utc']) < deadline:
        return 'pre-registered, internal only'
    return 'graded after the fact'


def action_factor(value):
    require(isinstance(value, str) and re.fullmatch(r'\d+(?:/\d+)?', value), 'invalid corporate-action factor')
    factor = Fraction(value)
    require(factor > 0, 'corporate-action factor must be positive')
    return factor


def factors_for(window, actions):
    result = []
    for action in actions:
        require(action['published_basis'] == 'as_traded', 'corporate action requires published_basis as_traded')
        iso_day(action['effective_session'])
        action_factor(action['new_shares_per_old'])
    for day in window:
        applies = [a for a in actions if window[0] < a['effective_session'] <= window[-1] and day >= a['effective_session']]
        factor = Fraction(1)
        for action in applies:
            factor *= action_factor(action['new_shares_per_old'])
        result.append(str(factor) if applies else None)
    return result


def retained_path(capture, name):
    require(isinstance(name, str) and name and not Path(name).is_absolute() and '..' not in Path(name).parts,
            'unsafe retained-original path')
    path = capture / name
    require(path.resolve().is_relative_to(capture.resolve()) and path.is_file(), 'retained original unavailable or outside capture')
    require(not any(p.is_symlink() for p in [path, *path.parents] if p.is_relative_to(capture)),
            'symlink in retained-original path')
    return path


def capture_inputs(capture):
    capture = Path(capture)
    require(capture.is_dir() and not capture.is_symlink(), 'capture is not a plain directory')
    log_path = retained_path(capture, 'CAPTURE_LOG.jsonl')
    lines = log_path.read_text(encoding='utf-8').splitlines()
    require(bool(lines) and all(l.strip() for l in lines), 'empty capture log or blank line')
    logs = [loads(line) for line in lines]
    good = {}
    not_reachable = []
    digests = set()
    for item in logs:
        require(item['source'] in SOURCES, 'unknown capture-log source')
        utc_time(item['requested_at_utc'])
        require(item['via'] in ('curl', 'agent_browser', 'hand_download'), 'unknown capture route')
        for field in ('url', 'url_effective', 'user_agent', 'note'):
            if item.get(field) is not None:
                check_disclosure(item[field])
        status = item['http_status']
        require(status is None or type(status) is int and 100 <= status <= 599, 'invalid HTTP status')
        if item.get('body_file') is not None:
            body = retained_path(capture, item['body_file'])
            require(isinstance(item['sha256'], str) and re.fullmatch(r'[0-9a-f]{64}', item['sha256']),
                    'invalid original digest')
            require(sha256(body) == item['sha256'], 'retained-original digest mismatch')
            require(item.get('size_download') is not None and int(item['size_download']) == body.stat().st_size,
                    'retained-original byte count mismatch')
            digests.add(item['sha256'])
        else:
            require(item.get('sha256') is None and status != 200, 'successful capture lacks original')
        if item.get('headers_file') is not None:
            retained_path(capture, item['headers_file'])
        require(status != 200 or item.get('headers_file') is not None, 'successful capture lacks response headers')
        if status == 200:
            good.setdefault(item['source'], []).append(item)
        else:
            not_reachable.append({k: item[k] for k in ('source', 'requested_at_utc', 'http_status')})
    require(len(good.get('exchange', [])) == 1, 'exchange requires exactly one successful response')
    for source in (*PRICE_SOURCES[1:], 'short_interest'):
        require(source == 'short_interest' or len(good.get(source, [])) <= 1,
                'multiple successful responses for ' + source)
        if source not in good and not any(i['source'] == source for i in not_reachable):
            not_reachable.append({'source': source, 'requested_at_utc': None, 'http_status': None})
    exceptions = {}
    if (capture / 'EXCEPTIONS.json').exists():
        exceptions = load(retained_path(capture, 'EXCEPTIONS.json'))
        require(exceptions.get('schema') == 'ledger-exceptions-1', 'unsupported exceptions schema')
        require(set(exceptions) <= {'schema', *EXCEPTION_LISTS}, 'unknown exceptions field')
        for name in EXCEPTION_LISTS:
            require(isinstance(exceptions.get(name, []), list), 'exception field must be a list')
            for item in exceptions.get(name, []):
                digest_key = 'notice_sha256' if name == 'market_closures' else 'source_sha256'
                require(item[digest_key] in digests, 'exception source digest not retained in capture log')
        check_disclosure(exceptions)
    return capture, good, not_reachable, exceptions


class PriceTables(HTMLParser):
    """Read table cells, preserving header words and nested inline text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.table = None
        self.row = None
        self.cell = None
        self.depth = 0

    def finish_cell(self):
        if self.cell is not None:
            self.row.append(self.cell)
            self.cell = None

    def finish_row(self):
        self.finish_cell()
        if self.row is not None:
            self.table.append(self.row)
            self.row = None

    def handle_starttag(self, tag, attrs):
        if tag == 'table':
            self.depth += 1
            require(self.depth == 1, 'nested price tables are unsupported')
            self.table = []
        elif self.depth and tag in ('tr', 'tbody', 'thead', 'tfoot'):
            self.finish_row()
            if tag == 'tr':
                self.row = []
        elif self.row is not None and tag in ('th', 'td'):
            self.finish_cell()
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ('th', 'td'):
            self.finish_cell()
        elif self.depth and tag in ('tr', 'tbody', 'thead', 'tfoot'):
            self.finish_row()
        elif tag == 'table' and self.depth:
            self.finish_row()
            self.tables.append(self.table)
            self.table = None
            self.depth -= 1


def parse_price_html(text, source):
    parser = PriceTables()
    parser.feed(text)
    parser.close()
    require(parser.depth == 0 and parser.cell is None and parser.row is None, 'unfinished HTML price table')
    matches = []
    for table in parser.tables:
        for index, cells in enumerate(table):
            header = [' '.join(''.join(cell).split()) for cell in cells]
            words = [next((piece.strip() for piece in cell if piece.strip()), '') for cell in cells] if source == 'third' else header
            closes = [i for i, word in enumerate(words) if (word == 'Close' if source == 'second'
                       else re.fullmatch(r'Close\**', word) is not None)]
            if 'Date' in words and closes:
                require(words.count('Date') == 1 and len(closes) == 1, 'ambiguous price table headers')
                column = ' '.join(piece.strip() for piece in cells[closes[0]] if piece.strip()) if source == 'third' else header[closes[0]]
                matches.append((table[index + 1:], words.index('Date'), closes[0], column, len(header)))
                break
    if not matches:
        return None
    require(len(matches) == 1, 'multiple matching price tables')
    data, date_column, close_column, column, width = matches[0]
    rows = []
    for row in data:
        require(len(row) == width, source + ' irregular price table row')
        rows.append(tuple(' '.join(''.join(row[i]).split()) for i in (date_column, close_column)))
    return rows, column


def parse_exchange(text):
    data = loads(text)
    require(data.get('status', {}).get('rCode') == 200, 'exchange status.rCode is not 200')
    body = data.get('data')
    require(isinstance(body, dict), 'exchange data is null or not an object')
    require(body.get('symbol') == 'SPCX', 'exchange symbol is not SPCX')
    rows = body['tradesTable']['rows']
    require(type(body['totalRecords']) is not bool, 'exchange totalRecords is a boolean')
    require(isinstance(rows, list) and int(body['totalRecords']) == len(rows), 'exchange response truncated: totalRecords differs')
    return [(row['date'], row['close']) for row in rows]


def parse_short_interest(text, calendar):
    data = loads(text)
    if 'status' in data:
        require(data['status'].get('rCode') in (200, '200'), 'short-interest status is not 200')
    rows = data['data']['shortInterestTable']['rows']
    require(isinstance(rows, list), 'invalid short-interest table')
    result = []
    seen = set()
    for row in rows:
        day = row_date(row['settlementDate'])
        calendar.require_session(day)
        require(day not in seen, 'duplicate short-interest settlement')
        seen.add(day)
        interest = numeric_text(row['interest'], 'short interest')
        volume = numeric_text(row['avgDailyShareVolume'], 'average daily volume')
        require('.' not in interest and '.' not in volume, 'share counts must be integers')
        days_to_cover = row['daysToCover']
        if type(days_to_cover) is int:
            days_to_cover = str(days_to_cover)
        result.append({'settlement_date': day, 'short_interest_shares': interest,
                       'avg_daily_volume': volume, 'days_to_cover': numeric_text(days_to_cover, 'days to cover')})
    return sorted(result, key=lambda r: r['settlement_date'])


def extraction(capture, calendar_path):
    capture, good, not_reachable, exceptions = capture_inputs(capture)
    calendar = Calendar(calendar_path, exceptions)
    for name, field in (('halts', 'session'), ('corporate_actions', 'effective_session')):
        for item in exceptions.get(name, []):
            calendar.require_session(item[field])
    for item in exceptions.get('corporate_actions', []):
        require(item['published_basis'] == 'as_traded', 'corporate action requires published_basis as_traded')
        action_factor(item['new_shares_per_old'])
    for item in exceptions.get('discretionary_releases', []):
        calendar.fixed_s0(item['date'])
    for item in exceptions.get('results_releases', []):
        utc_time(item['released_at_utc'])
    sources, all_rows, dropped, finer = {}, {}, [], []
    for source in PRICE_SOURCES:
        if source not in good:
            sources[source] = None
            continue
        item = good[source][0]
        text = retained_path(capture, item['body_file']).read_text(encoding='utf-8')
        if source == 'exchange':
            raw, column = parse_exchange(text), 'close'
        else:
            parsed = parse_price_html(text, source)
            require(parsed is not None, source + ' lacks Date and supported Close header')
            raw, column = parsed
        sources[source] = {k: item[k] for k in ('sha256', 'requested_at_utc', 'url', 'via')}
        sources[source]['column'] = column
        seen = set()
        for raw_day, published in raw:
            day = row_date(raw_day)
            calendar.require_session(day)
            require(day not in seen, source + ' duplicate session ' + day)
            seen.add(day)
            if calendar.scheduled_close(day) > utc_time(item['requested_at_utc']):
                dropped.append({'source': source, 'date': day, 'reason': 'scheduled close after the request'})
                continue
            normalized = finer_than_a_cent(published)
            if normalized is not None:
                finer.append({'source': source, 'date': day})
            else:
                normalized = price(published, source, day)
            if normalized is None:
                dropped.append({'source': source, 'date': day, 'reason': 'no published value'})
                continue
            all_rows.setdefault(day, {'session': day, **dict.fromkeys(PRICE_SOURCES)})[source] = normalized
    short_interest = []
    short_interest_error = None
    if 'short_interest' in good:
        item = good['short_interest'][0]
        sources['short_interest'] = {k: item[k] for k in ('sha256', 'requested_at_utc', 'url', 'via')}
        try:
            require(len(good['short_interest']) == 1, 'multiple successful responses for short_interest')
            short_interest = parse_short_interest(retained_path(capture, item['body_file']).read_text(encoding='utf-8'), calendar)
        except Refusal as exc:
            short_interest_error = 'short interest: ' + ' '.join(str(exc).split())
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, OSError) as exc:
            short_interest_error = 'short interest: malformed or unreadable response (' + type(exc).__name__ + ')'
    else:
        sources['short_interest'] = None
    capture_time = sources['exchange']['requested_at_utc']
    table = {'schema': 'ledger-table-1', 'capture_folder': capture.name, 'capture_time_utc': capture_time,
             'as_of_session': calendar.as_of(capture_time), 'sources': sources,
             'not_reachable': not_reachable, 'closes': [all_rows[d] for d in sorted(all_rows)],
             'dropped': dropped, 'short_interest': short_interest, 'short_interest_error': short_interest_error}
    if finer:
        table['finer_than_a_cent'] = finer
    check_disclosure(table)
    return table, calendar, exceptions


def bound_table(table_path, capture, calendar_path):
    table = load(table_path)
    require(table.get('schema') == 'ledger-table-1', 'unsupported extracted table schema')
    original_table, calendar, exceptions = extraction(capture, calendar_path)
    require(table == original_table, 'table does not reproduce from retained originals')
    return table, calendar, exceptions


def short_context(rows, s0, tranches):
    before = [r for r in rows if r['settlement_date'] <= s0]
    after = [r for r in rows if r['settlement_date'] > s0]
    last = max(before, key=lambda r: r['settlement_date']) if before else 'pending'
    first = min(after, key=lambda r: r['settlement_date']) if after else 'pending'
    ratios = []
    for settlement in (last, first):
        if settlement == 'pending':
            continue
        denominator = int(settlement['short_interest_shares'])
        for tranche in tranches:
            ratios.append({'tranche': tranche['name'], 'settlement_date': settlement['settlement_date'],
                           'ceiling_shares': tranche['ceiling_shares'], 'short_interest_shares': str(denominator),
                           'ratio_two_places': two_places(Fraction(tranche['ceiling_shares'], denominator)) if denominator else 'undefined'})
    return {'last_on_or_before_s0': last, 'first_after_s0': first, 'tranche_against_short_interest': ratios}


def session_rows(window, table, calendar, exceptions):
    indexed = {r['session']: r for r in table['closes']}
    factors = factors_for(window, exceptions.get('corporate_actions', []))
    halts = {i['session'] for i in exceptions.get('halts', [])}
    finer = {(i['date'], i['source']) for i in table.get('finer_than_a_cent', [])}
    result, core = [], []
    for offset, day, factor in zip(range(-1, 12), window, factors):
        values = {source: indexed.get(day, {}).get(source) for source in PRICE_SOURCES}
        marked = [source for source in PRICE_SOURCES if (day, source) in finer]
        require(offset == 0 or not marked, ' and '.join(marked) + ' close finer than a cent on a compared day ' + day)
        core.append({**(dict.fromkeys(PRICE_SOURCES) if marked else values), 'factor': factor, 'halted': day in halts})
        decision = {'agreement': FINER, 'candidates': []} if marked else adjudicate(**values)
        if day in halts:
            decision = {'agreement': 'missing', 'candidates': []}
        flags = []
        if day in calendar.early and calendar.early[day] != calendar.regular_close:
            flags.append('early close')
        if day in halts:
            flags.append('halt')
        if factor is not None:
            flags.append('corporate action')
        row = {'offset': offset, 'date': day, **decision,
               'adjusted': [exact_text(Fraction(v) * Fraction(factor)) for v in decision['candidates']] if factor is not None else None,
               'exceptions': flags}
        for source in PRICE_SOURCES:
            row[source] = {'close': values[source], 'original_sha256': table['sources'][source]['sha256']} if table['sources'][source] else None
        result.append(row)
    return result, core


def build_record(checkpoint, table, calendar, exceptions, registration, protocol_digest, table_digest):
    window = calendar.window(checkpoint['s0'])
    sessions, core = session_rows(window, table, calendar, exceptions)
    result = grade_closes(core)
    decisive = [r for r in sessions if r['offset'] in result['decisive_offsets']]
    singles = []
    for row in sessions:
        if row['agreement'] == 'single_source':
            source = 'exchange' if row['exchange'] is not None and row['exchange']['close'] is not None else 'second'
            singles.append({'offset': row['offset'], 'date': row['date'], 'source': source})
    return {
        'schema': 'ledger-grade-1', 'protocol_sha256': protocol_digest, 'receipt': registration['receipt'],
        'selections': registration['selections'], 'roster_decision': 'included' if checkpoint['included'] else 'reported separately',
        'checkpoint': {k: checkpoint[k] for k in ('id', 'tranches', 'release_date', 'date_kind', 's0_rule', 'members')},
        'sessions': sessions, 'bundle': 'R', 'outcome': result['outcome'], 'possible_outcomes': result['possible_outcomes'],
        'evidence_status': result['evidence_status'],
        'decisive_closes': [{'offset': r['offset'], 'date': r['date'], 'agreement': r['agreement'],
                             'values': r['adjusted'] if r['adjusted'] is not None else r['candidates']} for r in decisive],
        'single_source_closes': singles,
        'non_decisive_exceptions': [{'offset': r['offset'], 'date': r['date'], 'agreement': r['agreement']}
                                   for r in sessions if r['offset'] not in result['decisive_offsets'] and r['agreement'] in ('missing', 'disputed', FINER)],
        'overlaps': checkpoint['overlaps'], 'overlaps_undated': checkpoint['overlaps_undated'],
        'discretionary_releases': exceptions.get('discretionary_releases', []),
        'short_interest': {**short_context(table['short_interest'], checkpoint['s0'], checkpoint['tranches']),
                           'error': table['short_interest_error']},
        'label': label_for(window[0], calendar, registration), 'label_deadline_utc': checkpoint['label_deadline_utc'],
        'capture_time_utc': table['capture_time_utc'], 'errata': [],
        'tool': {'file': 'ledger_grading.py', 'sha256': sha256(__file__)}, 'table_sha256': table_digest,
    }


def falsifier(checkpoints, undated, outcomes, as_of_session):
    included = [c for c in checkpoints if c['included']]
    waiting = any(c['included'] for c in undated)
    end = max((c['s+11'] for c in included), default=None) if not waiting else None
    if waiting:
        met, reason = False, 'included checkpoint not dated'
    elif not included:
        met, reason = False, 'no included checkpoints'
    elif any(c['s+11'] > as_of_session for c in included):
        met, reason = False, 'included window open'
    elif any(c['id'] not in outcomes for c in included):
        met, reason = False, 'included checkpoint not graded'
    elif any(outcomes[c['id']] is None for c in included):
        met, reason = False, 'included checkpoint unresolved'
    elif any(outcomes[c['id']] == 'fall, not recovered' for c in included):
        met, reason = False, 'confirming checkpoint present'
    else:
        met, reason = True, 'every included window closed and graded without confirmation or unresolved evidence'
    return {'met': met, 'reason': reason, 'completes_after': end}


def registration_check(registration, protocol, roster, calendar):
    require(registration.get('schema') == 'ledger-registration-1', 'unsupported registration schema')
    require(registration['selections'] == SELECTIONS, 'registration selections differ from bundle R protocol')
    for field, path in (('protocol_sha256', protocol), ('roster_sha256', roster), ('calendar_sha256', calendar)):
        require(registration[field] == sha256(path), field + ' mismatch against registration')
    receipt = registration['receipt']
    require(set(receipt) == {'repository', 'commit', 'file', 'push_time_utc'}, 'incomplete registration receipt')
    require(re.fullmatch(r'[0-9a-f]{40}', receipt['commit']) is not None, 'invalid registration commit')
    utc_time(receipt['push_time_utc'])
    utc_time(registration['approval_time_utc'])
    require(registration['selections_record_sha256'] in Path(protocol).read_text(encoding='utf-8') and
            registration['template_sha256'] in Path(protocol).read_text(encoding='utf-8'),
            'protocol selection-record or template identity mismatch')
    check_bundle(-1, 1, 2, 11)


def grade_command(args):
    out = new_output(args.out, (args.capture,))
    registration = load(args.registration)
    registration_check(registration, args.protocol, args.roster, args.calendar)
    roster = load(args.roster)
    require(roster['source_session_record_sha256'] == sha256(args.calendar), 'roster calendar identity mismatch')
    table, calendar, exceptions = bound_table(args.table, args.capture, args.calendar)
    dates = make_dates(calendar, roster, exceptions)
    files, outcomes, graded, not_graded, separate = {}, {}, [], [], []
    for checkpoint in dates['rows']:
        identity = checkpoint['id']
        if not checkpoint['included']:
            separate.append(identity)
        if checkpoint['s+11'] > table['as_of_session']:
            not_graded.append({'id': identity, 'reason': 'window open'})
            continue
        record = build_record(checkpoint, table, calendar, exceptions, registration,
                              sha256(args.protocol), sha256(args.table))
        files['GRADE_' + identity + '.json'] = record
        outcomes[identity] = record['outcome']
        graded.append({'id': identity, 'outcome': record['outcome']})
    for entry in dates['undated']:
        not_graded.append({'id': entry['id'], 'reason': 'not dated'})
        if not entry['included']:
            separate.append(entry['id'])
    summary = {'graded': graded, 'confirming': [r['id'] for r in graded if r['outcome'] == 'fall, not recovered'],
               'unresolved': [r['id'] for r in graded if r['outcome'] is None], 'not_graded': not_graded,
               'reported_separately': separate,
               'falsifier': falsifier(dates['rows'], dates['undated'], outcomes, table['as_of_session'])}
    files['SUMMARY.json'] = summary
    for value in files.values():
        check_disclosure(value)
    out.mkdir()
    manifest = []
    for filename, value in sorted(files.items()):
        write_json(out / filename, value)
        manifest.append(sha256(out / filename) + '  ' + filename + '\n')
    with (out / 'MANIFEST.sha256').open('x', encoding='utf-8') as stream:
        stream.write(''.join(manifest))


def erratum_command(args):
    out = new_output(args.out, (args.capture,))
    record = load(args.record)
    require(record.get('schema') == 'ledger-grade-1' and record['bundle'] == 'R', 'unsupported grade record')
    table, calendar, exceptions = bound_table(args.table, args.capture, args.calendar)
    old = record['sessions']
    require(len(old) == 13 and [r['offset'] for r in old] == list(range(-1, 12)), 'invalid original session window')
    window = [r['date'] for r in old]
    require(calendar.window(window[1]) == window, 'correction changes calendar window; new adjudication required')
    require(window[-1] <= table['as_of_session'], 'corrected capture window open')
    sessions, core = session_rows(window, table, calendar, exceptions)
    result = grade_closes(core)
    changed = []
    for before, after in zip(old, sessions):
        for source in PRICE_SOURCES:
            old_value = before[source]['close'] if before[source] is not None else None
            new_value = after[source]['close'] if after[source] is not None else None
            if old_value != new_value:
                changed.append({'offset': after['offset'], 'date': after['date'], 'source': source,
                                'old': old_value, 'new': new_value})
        for field in ('exceptions', 'adjusted'):
            if before[field] != after[field]:
                changed.append({'offset': after['offset'], 'date': after['date'], 'source': field,
                                'old': before[field], 'new': after[field]})
    value = {'record_sha256': sha256(args.record), 'record_file': Path(args.record).name,
             'table_sha256': sha256(args.table), 'changed_closes': changed,
             'outcome': result['outcome'], 'possible_outcomes': result['possible_outcomes'],
             'evidence_status': result['evidence_status'], 'date': table['capture_time_utc'][:10]}
    write_json(out, value)


def csv_rows(path):
    with Path(path).open(encoding='utf-8', newline='') as stream:
        return list(csv.DictReader(line for line in stream if not line.startswith('#')))


def baseline_command(args):
    out = new_output(args.out, (args.v2,))
    directory = Path(args.v2)
    names = ('spcx_daily.csv', 'spcx_daily_secondsource.csv', 'spcx_lockup_schedule.csv', 'spcx_short_interest.csv', 'spcx_fetch.py')
    before = {name: sha256(directory / name) for name in names}
    calendar = Calendar(args.calendar)
    dates = make_dates(calendar, load(args.roster), {})
    a = next(r for r in dates['rows'] if r['id'] == 'clause-a')
    exchange_raw = csv_rows(directory / names[0])
    second_raw = csv_rows(directory / names[1])
    exchange = {row['date']: price(row['close'], 'exchange', row['date']) for row in exchange_raw}
    second = {row['date']: price(row['close'], 'second', row['date']) for row in second_raw}
    require(len(exchange) == len(exchange_raw) and len(second) == len(second_raw), 'duplicate baseline dates')
    for day in set(exchange) | set(second):
        iso_day(day)
    shared = sorted(set(exchange) & set(second))
    expected = [d for d in calendar.days if min(exchange) <= d <= max(exchange)]
    shorts = [{k: row[k] for k in ('settlement_date', 'short_interest_shares', 'avg_daily_volume', 'days_to_cover')}
              for row in csv_rows(directory / names[3])]
    denominator = next(row['short_interest_shares'] for row in shorts if row['settlement_date'] == '2026-07-31')
    ladder = csv_rows(directory / names[2])
    different, equal = [], 0
    for row in ladder:
        calculated = two_places(Fraction(int(row['shares_released']), int(denominator)))
        if Fraction(calculated) == Fraction(row['tranche_vs_si_31jul']):
            equal += 1
        else:
            different.append({'date': row['date'], 'tranche': row['tranche'], 'shares_released': row['shares_released'],
                              'short_interest_shares': denominator, 'calculated': calculated,
                              'tranche_vs_si_31jul': row['tranche_vs_si_31jul']})
    core = [{'exchange': exchange.get(d), 'second': second.get(d), 'third': None, 'factor': None, 'halted': False}
            for d in calendar.window(a['s0'])]
    reading = grade_closes(core)
    context = short_context(shorts, a['s0'], a['tranches'])
    value = {'baseline_not_a_grade': True, 'inputs': before, 'exchange_rows': len(exchange), 'second_rows': len(second),
             'shared': len(shared), 'closes_equal_at_the_cent': sum(exchange[d] == second[d] for d in shared),
             'exchange_only': sorted(set(exchange) - set(second)), 'second_only': sorted(set(second) - set(exchange)),
             'sessions_expected_by_calendar': len(expected), 'sessions_missing_from_exchange': sorted(set(expected) - set(exchange)),
             'rows_not_sessions': sorted((set(exchange) | set(second)) - set(calendar.days)),
             'ratio_rows': len(ladder), 'ratio_rows_equal': equal, 'ratio_rows_different': different,
             'clause_a': {'s-1': a['s-1'], 's+1': a['s+1'], 'reference': exchange.get(a['s-1']),
                          'fall_close': exchange.get(a['s+1']), 'second_reference': second.get(a['s-1']),
                          'second_fall': second.get(a['s+1']), 'reading_on_v2_closes': reading['outcome'],
                          'short_interest_on_or_before_s0': context['last_on_or_before_s0'],
                          'short_interest_after_s0': context['first_after_s0']},
             'inputs_unchanged': {name: sha256(directory / name) == before[name] for name in names}}
    require(all(value['inputs_unchanged'].values()), 'baseline input drift during read')
    write_json(out, value)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal('invalid command arguments')


def main(argv=None):
    parser = Parser(description=__doc__)
    subs = parser.add_subparsers(dest='command', required=True, parser_class=Parser)
    fields = {'dates': ('calendar', 'roster'), 'extract': ('capture', 'calendar'),
              'grade': ('table', 'capture', 'calendar', 'roster', 'registration', 'protocol'),
              'erratum': ('record', 'table', 'capture', 'calendar'), 'baseline': ('v2', 'calendar', 'roster')}
    for command, inputs in fields.items():
        sub = subs.add_parser(command)
        for field in (*inputs, 'out'):
            sub.add_argument('--' + field, type=Path, required=True)
        if command == 'dates':
            sub.add_argument('--exceptions', type=Path)
    try:
        args = parser.parse_args(argv)
        if args.command == 'dates':
            out = new_output(args.out)
            exceptions = load(args.exceptions) if args.exceptions else {}
            if args.exceptions:
                _, _, _, bound_exceptions = capture_inputs(args.exceptions.parent)
                require(exceptions == bound_exceptions, 'dates exceptions must be retained EXCEPTIONS.json')
            result = make_dates(Calendar(args.calendar, exceptions), load(args.roster), exceptions)
            write_json(out, result)
        elif args.command == 'extract':
            out = new_output(args.out, (args.capture,))
            result, _, _ = extraction(args.capture, args.calendar)
            write_json(out, result)
        elif args.command == 'grade':
            grade_command(args)
        elif args.command == 'erratum':
            erratum_command(args)
        else:
            baseline_command(args)
        return 0
    except Refusal as exc:
        print('refused: ' + ' '.join(str(exc).split()), file=sys.stderr)
    except OSError as exc:
        print('refused: file operation failed (' + (exc.strerror or 'unavailable') + ')', file=sys.stderr)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, UnicodeError, ZeroDivisionError):
        print('refused: malformed or unsupported input', file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
