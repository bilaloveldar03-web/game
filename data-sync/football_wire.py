"""Small public match and newsroom feed. All dates in the exported file carry provenance."""
import csv
import datetime as dt
import email.utils
import html
import io
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

from collector import atomic_write
from football_data import TIME_ZONES
from zoneinfo import ZoneInfo
from season_events import coaches, transfers
from market_history import refresh as refresh_histories

LEAGUES = {'EPL':'eng.1','ENG2':'eng.2','BUND':'ger.1','LALIGA':'esp.1',
           'L1':'fra.1','SERIEA':'ita.1','ERED':'ned.1','POR':'por.1'}
ESPN='https://site.api.espn.com/apis/site/v2/sports/soccer/'
FPL='https://fantasy.premierleague.com/api/bootstrap-static/'
MARKET='https://raw.githubusercontent.com/delta96040/dugout/main/data/reference/transfermarkt_squads.csv'
PUBLISHERS={'Transfermarkt':'https://www.transfermarkt.com/rss/news','BBC Sport':'https://feeds.bbci.co.uk/sport/football/rss.xml',
            'Sky Sports':'https://www.skysports.com/rss/11095',
            'Football wages':'https://news.google.com/rss/search?'+urllib.parse.urlencode({'q':'("Premier League" OR "La Liga" OR "Bundesliga" OR "Serie A" OR "Ligue 1") ("wages" OR "salary" OR "pay cut" OR "pay rise") when:30d','hl':'en-GB','gl':'GB','ceid':'GB:en'})}
KEYWORDS={
 'coaches':r'\b(sack(?:ed|s|ing)?|dismiss(?:ed|al)?|steps? down|resigns?|head coach|new manager|managerial|appoint(?:s|ed|ment)?)\b',
 'wages':r'\b(wages?|salary|salaries|pay rise|pay cut|pay deal|pay packet)\b',
 'market':r'\b(market values?|valuation|most valuable|value update)\b',
 'injuries':r'\b(injur\w*|hamstring|acl|ruled out|surgery|knee ligament|out for the season)\b',
 'transfers':r'\b(sign(?:s|ing|ed|ings)?|transfers?|moves? to|joins?|joined|loan(?:ed)?|arrivals?|departures?)\b',
}

def download(url):
    with urlopen(Request(url,headers={'User-Agent':'FNLManager/1.0 (+https://github.com/bilaloveldar03-web/game)'}),timeout=15) as res:
        data=res.read(6_000_001)
    if len(data)>6_000_000: raise ValueError('oversized response')
    return data

def instant(value):
    return dt.datetime.fromisoformat(value.replace('Z','+00:00')).astimezone(dt.timezone.utc)

def clean(value):
    return ' '.join(html.unescape(re.sub('<[^>]+>',' ',str(value or ''))).split())

def safe_link(url):
    p=urllib.parse.urlsplit(url)
    return p.scheme=='https' and p.hostname and not p.username and not p.password

def scores(lg,now):
    zone=ZoneInfo(TIME_ZONES[lg])
    day=now.astimezone(zone).date()
    span=(day-dt.timedelta(days=1)).strftime('%Y%m%d')+'-'+(day+dt.timedelta(days=1)).strftime('%Y%m%d')
    base=ESPN+LEAGUES[lg]+'/scoreboard?dates='
    def events(dates):
        data=json.loads(download(base+dates))
        if not isinstance(data.get('events'),list) or not data.get('leagues'):raise ValueError('unrecognized scoreboard')
        return data['events']
    try:
        match_events=events(span)
    except (ValueError,OSError):
        try:
            match_events=[]
            for days in (-1,0,1):match_events.extend(events((day+dt.timedelta(days=days)).strftime('%Y%m%d')))
        except (ValueError,OSError):
            if lg=='EPL':return fpl_scores(now)
            raise
    out=[]
    for event in {str(e['id']):e for e in match_events}.values():
        c=event['competitions'][0]
        teams={x['homeAway']:x for x in c['competitors']}
        state=event['status']['type']
        kickoff=instant(event['date'])
        if abs((kickoff.astimezone(zone).date()-day).days)>1:continue
        row={'id':str(event['id']),'provider':'ESPN','league':lg,'home':teams['home']['team']['displayName'],
             'away':teams['away']['team']['displayName'],'kickoff':kickoff.isoformat(),
             'state':state['state'],'detail':'FT' if state.get('completed') and state.get('name')=='STATUS_FULL_TIME' else state.get('shortDetail',state['name']),
             'url':'https://www.espn.com/soccer/match/_/gameId/'+str(int(event['id']))}
        if state['state'] in ('in','post'):
            values=[teams[side].get('score') for side in ('home','away')]
            if all(str(n).isdigit() for n in values):
                row['score']=[int(n) for n in values]
        out.append(row)
    return out

def fpl_scores(now):
    teams={t['id']:t['name'] for t in json.loads(download(FPL))['teams']}
    matches=json.loads(download('https://fantasy.premierleague.com/api/fixtures/'))
    if len(teams)!=20 or not isinstance(matches,list) or len(matches)<100:raise ValueError('incomplete FPL fixtures')
    tz=ZoneInfo('Europe/London');today=now.astimezone(tz).date();rows=[]
    for f in matches:
        if not f.get('kickoff_time') or abs((instant(f['kickoff_time']).astimezone(tz).date()-today).days)>1:continue
        state='post' if f['finished'] else 'in' if f['started'] else 'pre'
        row={'id':str(f['id']),'league':'EPL','provider':'Fantasy Premier League','home':teams[f['team_h']],'away':teams[f['team_a']],
             'state':state,'kickoff':f['kickoff_time'],'detail':str(f['minutes'])+"'" if state=='in' else ('FT' if state=='post' else ''),
             'url':'https://fantasy.premierleague.com/fixtures'}
        if state!='pre' and all(isinstance(f[k],int) for k in ('team_h_score','team_a_score')):row['score']=[f['team_h_score'],f['team_a_score']]
        rows.append(row)
    return rows

def injuries(now):
    data=json.loads(download(FPL))
    teams={t['id']:t['name'] for t in data['teams']}
    if len(teams)!=20 or len(data.get('elements',[]))<200:raise ValueError('incomplete FPL')
    return [{'id':p['code'],'player':p['first_name']+' '+p['second_name'],'club':teams[p['team']],
             'status':p['status'],'news':clean(p['news'])[:450],'reported':p.get('news_added'),
             'url':'https://fantasy.premierleague.com/player-list'}
            for p in data['elements'] if p['status'] in ('i','d') and p.get('news')]

def valuations(now):
    rows={}
    for p in csv.DictReader(io.StringIO(download(MARKET).decode('utf-8-sig'))):
        date=p.get('scraped_on','')
        if not p.get('market_value_eur','').isdigit() or not p.get('tm_player_id','').isdigit():continue
        amount=int(p['market_value_eur'])
        if not (0<amount<=1_000_000_000 and dt.date.fromisoformat(date)<=now.date() and p['season']=='2026-27'):continue
        key=p['tm_player_id']
        record={'id':int(key),'player':p['name'],'club':p['club_name'],'dob':p.get('birth_date'),
                'eur':amount,'observed':date,'url':'https://www.transfermarkt.com/-/profil/spieler/'+key}
        if key not in rows or date>rows[key]['observed']: rows[key]=record
    if not rows: raise ValueError('no dated market observations')
    return sorted(rows.values(),key=lambda r:r['player'])

def headlines(publisher,now):
    root=ET.fromstring(download(PUBLISHERS[publisher]))
    entries=root.findall('.//item')
    if not entries: raise ValueError('not an RSS news feed')
    rows=[]
    for item in entries:
        title=clean(item.findtext('title'))[:240]
        desc=clean(item.findtext('description'))[:400]
        url=(item.findtext('link') or '').strip()
        if publisher=='Sky Sports' and '/football/' not in url:continue
        try:
            date=email.utils.parsedate_to_datetime(item.findtext('pubDate') or '').astimezone(dt.timezone.utc)
        except (ValueError,TypeError,OverflowError):
            continue
        if not safe_link(url) or not now-dt.timedelta(days=35)<=date<=now+dt.timedelta(minutes=5):continue
        kinds=[kind for kind,r in KEYWORDS.items() if re.search(r,title+' '+desc,re.I)]
        outlet=publisher
        if publisher=='Football wages':
            outlet=clean(item.findtext('source'))
            if not outlet or not re.search(r'BBC|Sky Sports|ESPN|Guardian|Reuters|Independent|Athletic|Telegraph|Sport Bild|Marca|L.Équipe|football.london|Evening Standard|Goal.com',outlet,re.I):continue
            kinds=['wages'] if 'wages' in kinds else []
        if kinds:rows.append({'title':title,'url':url,'date':date.isoformat(),'kinds':kinds,'publisher':outlet})
    return rows

def update(previous,now):
    tasks={lg:(lambda lg=lg:scores(lg,now)) for lg in LEAGUES}
    tasks.update({'coaches-'+lg:(lambda lg=lg:coaches(lg,now,download)) for lg in LEAGUES})
    tasks.update({'moves-'+w:(lambda w=w:transfers(w,now,download)) for w in ('summer','winter')})
    tasks.update({'injuries':lambda:injuries(now),'valuations':lambda:valuations(now)})
    tasks.update({n:(lambda n=n:headlines(n,now)) for n in PUBLISHERS})
    def run(pair):
        key,job=pair
        old=previous.get('parts',{}).get(key,{})
        try:
            rows=job()
            if key=='valuations':
                prior={p['id']:p for p in old.get('rows',[])}
                for row in rows:
                    before=prior.get(row['id'])
                    if before and before['observed']>row['observed']:
                        row.update(before)
                    elif before and before['eur']!=row['eur'] and before['observed']<row['observed']:
                        row.update(previousEUR=before['eur'],previousDate=before['observed'])
                    elif before and before['eur']==row['eur'] and 'previousEUR' in before:
                        row.update(previousEUR=before['previousEUR'],previousDate=before['previousDate'])
            if key in PUBLISHERS:
                recent=[r for r in old.get('rows',[]) if instant(r['date'])>=now-dt.timedelta(days=30) and (key!='Sky Sports' or '/football/' in r['url'])]
                by_url={r['url'].strip():{**r,'url':r['url'].strip()} for r in recent+rows}
                rows=sorted(by_url.values(),key=lambda r:r['date'],reverse=True)[:150]
            return key,{'ok':True,'success':now.isoformat(),'rows':rows}
        except Exception as exc:
            print(key, type(exc).__name__, str(exc)[:160])
            return key,{**old,'ok':False,'reason':str(exc)[:155],'rows':old.get('rows',[])}
    with ThreadPoolExecutor(max_workers=5) as pool:
        parts=dict(pool.map(run,tasks.items()))
    prior=previous.get('parts',{}).get('valueHistory',{})
    try:
        history=refresh_histories(parts['valuations']['rows'],prior,now,download) if parts['valuations']['rows'] else prior
    except (OSError,ValueError) as exc:history={**prior,'ok':False,'rows':prior.get('rows',[]),'reason':str(exc)[:155]}
    parts['valueHistory']=history
    known={r['id']:r for r in history.get('rows',[]) if r.get('valuedOn')}
    for p in parts['valuations']['rows']:
        r=known.get(p['id'])
        if not r or r['observed']<p['observed'] or (r['eur']!=p['eur'] and r['valuedOn']<p['observed']):continue
        if p['eur']!=r['eur']:p.update(previousEUR=p['eur'],previousDate=p['observed'])
        p.update(eur=r['eur'],valuedOn=r['valuedOn'],observed=r['observed'])
    return {'version':1,'checked':now.isoformat(),'parts':parts}

if __name__=='__main__':
    path=Path(__file__).resolve().parents[1]/'data/football-wire.json'
    previous=json.loads(path.read_text()) if path.exists() else {}
    output=update(previous,dt.datetime.now(dt.timezone.utc).replace(microsecond=0))
    atomic_write(path,output)
    print({k:(p['ok'],len(p['rows'])) for k,p in output['parts'].items()})
