#!/usr/bin/env python3
"""Sync checked Malaysian 4D boards, including recent gaps, using only stdlib."""
import datetime as dt
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import urllib.request

DEST = Path(__file__).resolve().parents[1] / 'data' / 'verified-results.json'
API = 'https://4dlivetoday.com/api/v1/latest'
MYT = dt.timezone(dt.timedelta(hours=8))
MAPPING = {'magnum': 'MAGNUM', 'toto': 'TOTO', 'damacai': 'DAMACAI'}
BACKUP = 'check4d.co + lotto4ds.com'
PAGES = {
    'MAGNUM': ('Magnum 4D', 'magnum/magnum-4d', 'Magnum 4D'),
    'DAMACAI': ('Damacai', 'damacai/damacai-1-3d', 'Damacai 1+3D'),
    'TOTO': ('Sports Toto', 'sportstoto/toto-4d', 'Toto 4D'),
}


def download(url):
    req = urllib.request.Request(url, headers={
        'User-Agent': 'BEAST-MODE-4D/4.43 (+https://github.com/ItsMrVic/beast-mode-4d)',
        'Accept': 'application/json' if url == API else 'text/html',
    })
    with urllib.request.urlopen(req, timeout=15) as response:
        return response.read(3000000).decode('utf-8')


def normalize(raw):
    if not isinstance(raw, dict) or raw.get('status') != 'checked':
        return
    op = MAPPING.get(str(raw.get('operator')))
    date = raw.get('date')
    try:
        day = dt.date.fromisoformat(date)
    except (ValueError, TypeError):
        return
    if not op or day.isoformat() != date or day > dt.datetime.now(MYT).date():
        return
    groups = ([raw.get(k) for k in ('first', 'second', 'third')],
              raw.get('special'), raw.get('consolation'))
    for group, size in zip(groups, (3, 10, 10)):
        if not isinstance(group, list) or len(group) != size:
            return
        if not all(isinstance(x, str) and re.fullmatch('[0-9]{4}', x) for x in group):
            return
    return dict(operator=op, date=date, top3=groups[0], special=groups[1],
                consolation=groups[2], source='4dlivetoday.com', status='checked')


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'svg', 'template', 'noscript'):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'svg', 'template', 'noscript') and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def visible(html):
    parser = VisibleText()
    parser.feed(html)
    parser.close()
    return ' '.join(' '.join(parser.parts).split())


def parse_board(html, op, day, check):
    """Pin the page date and game before reading its first full prize table."""
    text = visible(html)
    heading, _, game = PAGES[op]
    date = f'{day.day} {day:%B %Y}'
    if check:
        if day.strftime('%d/%m/%Y') not in text[:1800] and date not in text[:1800]:
            raise ValueError('archive date mismatch')
        # Exclude the summary table and unrelated regional games.
        text = text.split('West Malaysia')[-1]
        start = re.search(re.escape(heading) + r'.{0,100}?Draw\s*[\d/]+\s*1st', text, re.I)
    else:
        start = re.search(re.escape(game) + r' results for [A-Za-z]+, 0?' +
                          re.escape(date) + r'\b', text, re.I)
    if not start:
        raise ValueError('missing dated operator section')
    table = text[start.start():start.start()+1100]
    if not check:
        # Skip the introductory sentence, which repeats the first three prizes.
        table = re.split(r'Draw number\s*[\d/]+', table, maxsplit=1, flags=re.I)[-1]
    number = r'(?<![0-9])([0-9]{4})(?![0-9])'
    label = r'[^0-9]{0,32}'
    match = re.search(r'1st' + label + number + r'\D{0,12}2nd' + label + number +
                      r'\D{0,12}3rd' + label + number +
                      r'.{0,55}?(?:Special|Starter)(.{1,190}?)Consolation'
                      r'([^a-zA-Z]{1,190}?)(?=\s+(?:1\s*\+\s*3D|[a-zA-Z])|$)', table, re.I)
    if not match:
        raise ValueError('missing prize table')
    first, second, third, special, consolation = match.groups()
    def prizes(section):
        # Reject interrupted lists and malformed lengths. Keep leading zeros.
        numbers = re.findall(r'[0-9]+', section)
        if len(numbers) != 10 or any(len(n) != 4 for n in numbers):
            raise ValueError('incomplete prize category')
        return numbers
    row = normalize(dict(operator=op.lower(), date=day.isoformat(), status='checked',
                         first=first, second=second, third=third, special=prizes(special),
                         consolation=prizes(consolation)))
    if not row:
        raise ValueError('invalid board')
    row['source'] = BACKUP
    return row


def same(a, b):
    return (a['top3'] == b['top3'] and
            all(sorted(a[k]) == sorted(b[k]) for k in ('special', 'consolation')))


def merge(previous, incoming):
    saved = {(r['operator'], r['date']): r for r in previous}
    conflicts = []
    for row in incoming:
        key = row['operator'], row['date']
        if key in saved:
            if not same(saved[key], row):
                conflicts.append(key)
            continue
        saved[key] = row
    return sorted(saved.values(), key=lambda r: (r['date'], r['operator']), reverse=True)[:120], conflicts


def missing_boards(rows, now):
    known = {(r['operator'], r['date']) for r in rows}
    for delta in range(5):
        day = now.date() - dt.timedelta(days=delta)
        if not delta and now.hour < 19:
            continue
        # Tue special draws, Wed, Sat, Sun and partially published extra draws.
        missing = [op for op in PAGES if (op, day.isoformat()) not in known]
        if not missing or (day.weekday() not in (1, 2, 5, 6) and len(missing) == 3):
            continue
        try:
            archive = download(f'https://check4d.co/malaysia-4d-results/{day}/')
        except (OSError, ValueError) as exc:
            print(f'{day}: no backup archive ({exc})')
            continue
        for op in missing:
            try:
                a = parse_board(archive, op, day, True)
                page = download(f'https://lotto4ds.com/{PAGES[op][1]}/{day}')
                b = parse_board(page, op, day, False)
                if not same(a, b):
                    raise ValueError('sources disagree')
                print(f'{day} {op}: all 23 backup prizes matched')
                yield a
            except (OSError, ValueError) as exc:
                print(f'{day} {op}: backup skipped ({exc})')


def main():
    now = dt.datetime.now(MYT)
    old = json.loads(DEST.read_text())['draws'] if DEST.exists() else []
    incoming = []
    try:
        raw = json.loads(download(API))['data']['results']
        if not isinstance(raw, list):
            raise ValueError('invalid results')
        incoming = [row for item in raw if (row := normalize(item))]
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f'Primary unavailable ({exc})', file=sys.stderr)
    print('Primary checked:', [(r['operator'], r['date']) for r in incoming])
    extra = list(missing_boards(old + incoming, now))
    merged, conflicts = merge(old, incoming + extra)
    if conflicts:
        print('Conflicts preserved for review:', conflicts, file=sys.stderr)
    if not incoming and not extra:
        raise RuntimeError('No verified response. Existing results preserved.')
    if merged != old:
        payload = dict(schema=1, source='https://4dlivetoday.com',
                       attribution='4dlivetoday.com (CC BY 4.0). Backup boards matched on check4d.co and lotto4ds.com.',
                       draws=merged)
        DEST.parent.mkdir(parents=True, exist_ok=True)
        DEST.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + '\n')
    print(f'Backup {len(extra)}; stored {len(merged)}; newest {merged[0]["date"]}')


if __name__ == '__main__':
    main()
