"""Completed league fixtures from Football-Data.co.uk's free seasonal CSVs."""
import csv
import datetime as dt
import io
from copy import deepcopy
from urllib.request import Request, urlopen

from football_data import _club_key, _club_names

FILES = {'EPL': 'E0', 'ENG2': 'E1', 'BUND': 'D1', 'LALIGA': 'SP1',
         'L1': 'F1', 'SERIEA': 'I1', 'ERED': 'N1', 'POR': 'P1'}
ALIASES = {
    'Brighton': 'Brighton & Hove Albion', 'Coventry': 'Coventry City', 'Hull': 'Hull City',
    'Ipswich': 'Ipswich Town', 'Leeds': 'Leeds United','Man City': 'Manchester City',
    'Man United': 'Manchester United', 'Newcastle': 'Newcastle United', "Nott'm Forest": 'Nottingham Forest',
    'Tottenham': 'Tottenham Hotspur','Birmingham':'Birmingham City','Blackburn':'Blackburn Rovers',
    'Bolton':'Bolton Wanderers','Cardiff':'Cardiff City','Charlton':'Charlton Athletic',
    'Derby':'Derby County','Lincoln':'Lincoln City','Norwich':'Norwich City','Preston':'Preston North End',
    'QPR':'Queens Park Rangers','Sheffield United':'Sheffield United','Stoke':'Stoke City',
    'Swansea':'Swansea City','West Brom':'West Bromwich Albion','West Ham':'West Ham United',
    'Wolves':'Wolverhampton Wanderers','Dortmund':'Borussia Dortmund','Leverkusen':'Bayer Leverkusen',
    'Freiburg':'SC Freiburg','Hamburg':'Hamburger SV','Mainz':'Mainz 05','Ein Frankfurt':'Eintracht Frankfurt',
    'FC Koln':'FC Koln','Stuttgart':'VfB Stuttgart','Schalke':'Schalke 04',
    "M'gladbach":'Borussia Monchengladbach','Ath Bilbao':'Athletic Club','Ath Madrid':'Atletico Madrid',
    'Betis':'Real Betis','Sociedad':'Real Sociedad','Espanol':'Espanyol','La Coruna':'Deportivo La Coruna',
    'Celta':'Celta Vigo','Santander':'Racing Santander','Vallecano':'Rayo Vallecano','Paris SG':'PSG',
    'Milan':'AC Milan','Sp Lisbon':'Sporting CP','Sp Braga':'Braga','Guimaraes':'Vitoria Guimaraes',
    'Estrela':'Estrela Amadora','Academico Viseu':'Académico de Viseu','AZ Alkmaar':'AZ Alkmaar',
    'Sparta Rotterdam':'Sparta Rotterdam','Graafschap':'De Graafschap','Nijmegen':'NEC Nijmegen',
    'For Sittard':'Fortuna Sittard','Den Haag':'ADO Den Haag','Zwolle':'PEC Zwolle','Go Ahead Eagles':'Go Ahead Eagles',
}
def csv_league(lg, config, catalog, old, today, compute, loader=None):
    year = config['season'].replace('-', '')[2:]
    url = f'https://www.football-data.co.uk/mmz4281/{year}/{FILES[lg]}.csv'
    if loader is None:
        with urlopen(Request(url, headers={'User-Agent':'FNLManager/1.0'}), timeout=12) as res:
            content = res.read(2_000_001)
    else:
        content = loader(url)
    if len(content)>2_000_000:
        raise ValueError('oversized CSV')
    names, ids = _club_names(lg, catalog, config)
    for alias, target in ALIASES.items():
        if _club_key(target) in names:
            names[_club_key(alias)] = names[_club_key(target)]
    pairs = {}
    for row in csv.DictReader(io.StringIO(content.decode('utf-8-sig',errors='replace'))):
        if not row.get('HomeTeam') or row.get('FTHG') in (None,'') or row.get('FTAG') in (None,''):
            continue
        def match_club(label):
            if _club_key(label) not in names:
                raise ValueError('unknown club '+label[:60])
            return names[_club_key(label)]
        h,a = match_club(row['HomeTeam']),match_club(row['AwayTeam'])
        rawdate=row['Date'].strip()
        day=dt.datetime.strptime(rawdate,'%d/%m/%Y' if len(rawdate)==10 else '%d/%m/%y').date().isoformat()
        pair=(h,a)
        if pair in pairs or day>today or h==a:
            raise ValueError('duplicate or invalid result')
        pairs[pair]={'home':h,'away':a,'score':[int(row['FTHG']),int(row['FTAG'])],
                     'date':day,'source':url,'status':'FT','round':0}
    latest=max(f['date'] for f in pairs.values())
    if latest < (old.get('dataAsOf') or '') or any((f['home'],f['away']) not in pairs for f in old['fixtures'] if f.get('score') is not None):
        raise ValueError('incomplete or older history')
    if latest==old.get('dataAsOf') and all(pairs.get((f['home'],f['away']),{}).get('score')==f['score'] for f in old['fixtures'] if f.get('score') is not None) and len(pairs)==sum(f.get('score') is not None for f in old['fixtures']):
        return None
    fixtures=deepcopy(pairs)
    for f in old['fixtures']:
        pair=f['home'],f['away']
        if pair not in fixtures:
            fixtures[pair]=deepcopy(f)
        elif f.get('round'):
            fixtures[pair]['round']=f['round']
    games=sorted(fixtures.values(),key=lambda f:(f['date'],f['home'],f['away']))
    rows=compute(games,ids,today)
    adjustments={r['club']:r.get('adjustment',0) for r in old['table']}
    for r in rows:
        r['adjustment']=adjustments.get(r['club'],0)
        r['pts']+=r['adjustment']
        r['group']=''
    rows.sort(key=lambda t:(-t['pts'],t['ga']-t['gf'],-t['gf'],t['club']))
    for pos,r in enumerate(rows,1):
        r['rank']=pos
    return {**old,'status':'ok','provider':'football-data.co.uk','source':url,'sources':[url],
            'checkedAt':today,'lastSuccess':today,'verifiedAt':dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
            'dataAsOf':latest,'fixtures':games,'table':rows,'tableKind':'calculated','notes':[],
            'missingPastResults':sum(f['date']<today and f['score'] is None for f in games)}
