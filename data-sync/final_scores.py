"""Reconcile completed scoreboard events with the verified season data."""
import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

from collector import atomic_write, standings, summarize, validate_snapshot
from football_data import TIME_ZONES, _club_key, _club_names
from football_wire import LEAGUES, instant, scores
from public_results import ALIASES

ROOT = Path(__file__).resolve().parents[1]
EXTRA_NAMES = {
    'TSG Hoffenheim': 'Hoffenheim', 'Deportivo': 'Deportivo La Coruna',
    'Ajax Amsterdam': 'Ajax', 'Vitória de Guimarães': 'Vitoria Guimaraes',
    'Sporting Lisbon': 'Sporting CP', 'Sporting': 'Sporting CP',
    'Borussia Mönchengladbach': 'Borussia Monchengladbach',
    'Paris Saint-Germain': 'PSG', 'Eintracht Frankfurt': 'Eintracht Frankfurt',
    'Real Betis Balompie': 'Real Betis', 'Racing Santander': 'Racing Santander',
    'Bayern München': 'Bayern Munich', 'Athletic Bilbao': 'Athletic Club',
    'Hamburg SV': 'Hamburger SV', 'Schalke 04': 'Schalke 04',
    'Wolverhampton Wanderers': 'Wolverhampton Wanderers',
    'Stade Brestois 29': 'Brest', 'LOSC Lille': 'Lille', 'Paderborn 07': 'Paderborn',
    'Braga': 'Braga', 'Bologna': 'Bologna', 'AVS': 'AVS',
}


def club_lookup(lg, catalog, config):
    names, _ = _club_names(lg, catalog, config)
    for alias, target in {**ALIASES, **EXTRA_NAMES}.items():
        key = _club_key(target)
        if key in names:
            names.setdefault(_club_key(alias), names[key])
    return names


def merge_finals(league, events, names, now):
    lg = league['id']
    today = now.astimezone(ZoneInfo('Asia/Qyzylorda')).date().isoformat()
    fixtures = {(f['home'], f['away']): f for f in league['fixtures']}
    added, unmatched = [], set()
    for event in events:
        if event.get('league') != lg or event.get('state') != 'post' or event.get('detail') != 'FT':
            continue
        score = event.get('score')
        if not isinstance(score, list) or len(score) != 2 or any(type(n) is not int or not 0 <= n <= 30 for n in score):
            continue
        try:
            kickoff = instant(event['kickoff'])
            day = kickoff.astimezone(ZoneInfo(TIME_ZONES[lg])).date().isoformat()
        except (ValueError, KeyError, TypeError):
            continue
        if kickoff > now or not '2026-07-01' <= day < '2027-07-01':
            continue
        pair = tuple(names.get(_club_key(event[side])) for side in ('home', 'away'))
        if None in pair:
            unmatched.update(event[side] for side, club in zip(('home','away'), pair) if club is None)
            continue
        if pair[0] == pair[1] or fixtures.get(pair, {}).get('score') is not None:
            continue
        old = fixtures.get(pair, {})
        fixtures[pair] = dict(home=pair[0], away=pair[1], score=score, date=day, status='FT',
                              source=event['url'], round=old.get('round', 0), kickoff=event['kickoff'])
        added.append(event['url'])
    if not added:
        return league, unmatched
    games = sorted(fixtures.values(), key=lambda f: (f['date'], f['home'], f['away']))
    table = standings(games, league['clubIds'], today)
    adjustments = {r['club']:r.get('adjustment', 0) for r in league['table']}
    for row in table:
        row.update(group='', adjustment=adjustments[row['club']])
        row['pts'] += row['adjustment']
    table.sort(key=lambda t: (-t['pts'], t['ga']-t['gf'], -t['gf'], t['club']))
    for rank, row in enumerate(table, 1):
        row['rank'] = rank
    return {**league, 'fixtures':games, 'table':table, 'tableKind':'calculated', 'status':'ok',
            'dataAsOf':max(f['date'] for f in games if f['score'] is not None),
            'checkedAt':today, 'verifiedAt':now.isoformat(), 'lastSuccess':today,
            'missingPastResults':sum(f['date'] < today and f['score'] is None for f in games),
            'sources':list(dict.fromkeys([*(league.get('sources') or [league['source']]), *added]))}, unmatched


def main():
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    today = now.astimezone(ZoneInfo('Asia/Qyzylorda')).date()
    path = ROOT/'data/live.json'
    data = json.loads(path.read_text())
    wire = json.loads((ROOT/'data/football-wire.json').read_text())
    catalog = json.loads((ROOT/'data-sync/catalog.json').read_text())
    config = json.loads((ROOT/'data-sync/config.json').read_text())

    def recent(lg):
        events = list(wire['parts'][lg]['rows'])
        league = data['leagues'][lg]
        # Recover missed match days after a delayed run or a provider outage.
        start = today - dt.timedelta(days=7)
        for offset in (3, 6):
            day = today - dt.timedelta(days=offset)
            if league['dataAsOf'] > (day+dt.timedelta(days=1)).isoformat() and not any(
                f['score'] is None and start.isoformat() <= f['date'] < (today-dt.timedelta(days=1)).isoformat()
                for f in league['fixtures']):
                continue
            try:
                events.extend(scores(lg, now - dt.timedelta(days=offset)))
            except (OSError, ValueError, KeyError, TypeError) as error:
                print(lg, 'history unavailable', type(error).__name__)
        return lg, events

    data['scoreboardIssues'] = {}
    data['scoreboardNames'] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for lg, events in pool.map(recent, LEAGUES):
            names = club_lookup(lg, catalog, config)
            data['scoreboardNames'][lg] = names
            old = data['leagues'][lg]
            league, unmatched = merge_finals(old, events, names, now)
            if unmatched:
                data['scoreboardIssues'][lg] = sorted(unmatched)
            if league is old:
                continue
            validate_snapshot({**data, 'asOf':today.isoformat(), 'leagues':{lg:league}}, catalog, today.isoformat())
            data['leagues'][lg] = league
            data['asOf'] = max(data['asOf'], league['dataAsOf'])
            data['verifiedAt'] = now.isoformat()
    data['checkedAt'] = today.isoformat()
    data['scoreboardCheckedAt'] = now.isoformat()
    atomic_write(path, summarize(data))
    print(data['summary'], data['scoreboardIssues'])


if __name__ == '__main__':
    main()
