"""Run with python3 -m unittest discover -s tests."""
import datetime as dt
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

sync = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/sync-results.py'))
day = dt.date(2026, 12, 19)
now = dt.datetime(2026, 12, 20, 10, tzinfo=sync['MYT'])
def sequence(start):
    return ' '.join(f'{i:04d}' for i in range(start, start + 10))

archive = f"""19/12/2026 West Malaysia <h3>Magnum 4D</h3> Draw 464/26
1st首奖<b>3400</b>2nd二奖<b>7170</b>3rd三奖<b>2502</b>
Special 特别奖 {sequence(1)} Consolation 安慰奖 {sequence(11)} Jackpot 1"""
other = f"""Magnum 4D results for Saturday, 19 December 2026
Draw number 464/26 Magnum 4D 1st Prize 3400 2nd Prize 7170 3rd Prize 2502
Special {' '.join(reversed(sequence(1).split()))} Consolation {sequence(11)} Updated at 7pm"""


class TestSync(unittest.TestCase):
    def backed_up(self, second=other):
        def download(url):
            if '2026-12-19' not in url:
                raise OSError('absent')
            return archive if 'check4d.co' in url else second
        fn = sync['missing_boards']
        with patch.dict(fn.__globals__, download=download):
            return list(fn([], now))

    def test_cross_check(self):
        row, = self.backed_up()
        self.assertEqual(row['date'], day.isoformat())
        self.assertEqual(row['special'][0], '0001')
        self.assertEqual(row['source'], sync['BACKUP'])

    def test_reject(self):
        for old, new in [('3400', '0000'), ('0001', '1'), ('0011', ''),
                         ('19 December', '16 December'), ('Magnum', 'Toto')]:
            with self.subTest(old=old):
                self.assertFalse(self.backed_up(other.replace(old, new)))

    def test_preserve(self):
        row, = self.backed_up()
        changed = dict(row, top3=['0000', '1111', '2222'])
        data, conflicts = sync['merge']([row], [row, changed])
        self.assertEqual(data, [row])
        self.assertEqual(conflicts, [('MAGNUM', '2026-12-19')])
