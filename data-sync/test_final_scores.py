import datetime as dt
import unittest
from final_scores import merge_finals


class ScoreboardTest(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)
        self.names = {'arsenal': 0, 'bournemouth': 1}
        self.league = {
            'id': 'EPL', 'clubIds': [0, 1], 'source': 'https://example.org/table',
            'table': [{'club': 0, 'adjustment': -1}, {'club': 1}],
            'fixtures': [{'home': 0, 'away': 1, 'score': None, 'date': '2026-12-10', 'round': 15}]
        }
        self.final = dict(league='EPL', state='post', detail='FT', home='Arsenal',
                          away='AFC Bournemouth', score=[4, 1], kickoff='2026-12-13T21:00:00Z',
                          url='https://www.espn.com/soccer/match/_/gameId/123')

    def test_rescheduled_final_once_with_deduction(self):
        first, _ = merge_finals(self.league, [self.final]*2, self.names, self.now)
        self.assertEqual(len(first['fixtures']), 1)
        self.assertEqual(first['fixtures'][0]['round'], 15)
        self.assertEqual(first['dataAsOf'], '2026-12-13')
        self.assertEqual([row['pts'] for row in first['table']], [2, 0])
        self.assertEqual([row['gf'] for row in first['table']], [4, 1])
        self.assertIs(merge_finals(first, [self.final], self.names, self.now)[0], first)

    def test_ignore_unconfirmed_or_unmatched(self):
        for change in [dict(state='in'), dict(detail='Abandoned'), dict(league='L1'), dict(home='Unknown'),
                       dict(score=[True, 1]), dict(score=None), dict(kickoff='2026-12-16T14:00:00Z')]:
            self.assertIs(merge_finals(self.league, [{**self.final, **change}], self.names, self.now)[0], self.league)
