import datetime as dt
import unittest
from unittest.mock import patch
from collector import standings
from public_results import csv_league
from season_events import records
from football_wire import scores, update, PUBLISHERS

NOW=dt.datetime(2026,12,10,tzinfo=dt.timezone.utc)

class WireTest(unittest.TestCase):
    def test_calendar_and_sanctions(self):
        config={'season':'2026-27'};catalog={'clubs':[{'id':i,'name':n,'league':'EPL'} for i,n in enumerate(['Chelsea','Arsenal'])]}
        old={'fixtures':[],'table':[{'club':0,'adjustment':-1}]}
        csv=b'Date,HomeTeam,AwayTeam,FTHG,FTAG\n09/12/2026,Chelsea,Arsenal,2,1\n'
        schedule=[{'Div':'E0','Date':'12/12/2026','HomeTeam':'Arsenal','AwayTeam':'Chelsea'}]
        table=csv_league('EPL',config,catalog,old,'2026-12-10',standings,lambda _:csv,upcoming=schedule)
        self.assertEqual([(r['score'],r['date']) for r in table['fixtures']],[([2,1],'2026-12-09'),(None,'2026-12-12')]);self.assertEqual(table['table'][0]['pts'],2)
        with self.assertRaises(ValueError):csv_league('EPL',config,catalog,table,'2026-12-10',standings,lambda _:csv.replace(b'Chelsea,Arsenal',b'Arsenal,Chelsea'))

    def test_shared_fields_in_wiki_table(self):
        body=b'<table><tr><th>Team</th><th>Player</th></tr><tr><td rowspan="2">Club</td><td>A<sup>1</sup></td></tr><tr><td>B</td></tr></table>'
        self.assertEqual(records(body,{'club':['team'],'name':['player']}),[{'club':'Club','name':'A'},{'club':'Club','name':'B'}])

    def test_market_previous_observation_and_failure(self):
        previous={'parts':{'valuations':{'ok':True,'success':'2026-10-15T00:00:00Z','rows':[{'id':7,'eur':300,'observed':'2026-10-14'}]},'injuries':{'rows':[{'id':1}],'success':'2026-12-09T05:00:00Z'}}}
        with patch('football_wire.download',side_effect=OSError('offline')),patch('football_wire.valuations',return_value=[{'id':7,'eur':400,'observed':'2026-12-09'}]),patch('builtins.print'):
            parts=update(previous,NOW)['parts']
        self.assertEqual(parts['valuations']['rows'][0]['previousEUR'],300);self.assertEqual(parts['injuries']['rows'],[{'id':1}]);self.assertFalse(parts['injuries']['ok']);self.assertEqual(parts['injuries']['success'],'2026-12-09T05:00:00Z')
