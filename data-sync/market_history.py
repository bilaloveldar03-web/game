"""Bounded checks of publicly accessible valuation histories, subject to publisher robots rules."""
import datetime as dt
import json
import time
import urllib.robotparser
from urllib.error import HTTPError

BASE='https://www.transfermarkt.com'
AGENT='FNLManager'

def latest(body,now):
    points=[]
    for row in json.loads(body).get('list',[]):
        x,y=row.get('x'),row.get('y')
        if not isinstance(x,(int,float)) or not isinstance(y,int) or not 0<y<=1_000_000_000:continue
        day=dt.datetime.fromtimestamp(x/1000,dt.timezone.utc).date()
        if dt.date(1980,1,1)<=day<=now.date():points.append((day.isoformat(),y))
    if not points:raise ValueError('no dated valuation')
    return sorted(points)[-1]

def refresh(players,prior,now,download):
    rules=urllib.robotparser.RobotFileParser();rules.parse(download(BASE+'/robots.txt').decode('utf-8-sig').splitlines())
    stamp=now.isoformat();old={x['id']:x for x in prior.get('rows',[])};result=dict(old)
    # First sweep starts with the most valuable players. Later sweeps rotate by last attempt.
    candidates=sorted(players,key=lambda p:(old.get(p['id'],{}).get('attempt',''),-p['eur'],p['id']))
    count=0;delay=max(2,rules.crawl_delay(AGENT) or 0)
    if delay>30: return dict(prior,ok=False,reason='publisher crawl delay',rows=list(result.values()))
    selected=candidates[:8]
    for i,p in enumerate(selected):
        url=BASE+'/ceapi/marketValueDevelopment/graph/'+str(int(p['id']))
        if not rules.can_fetch(AGENT,url):return dict(prior,ok=False,reason='publisher robots policy',rows=list(result.values()))
        row={**old.get(p['id'],{}),'id':p['id'],'attempt':stamp};result[p['id']]=row
        try:
            date,amount=latest(download(url),now)
            row.update(valuedOn=date,eur=amount,observed=now.date().isoformat());count+=1
        except HTTPError as exc:
            if exc.code in (401,403,429):return dict(prior,ok=False,reason='HTTP '+str(exc.code),rows=list(result.values()))
        except (ValueError,OSError,OverflowError):pass
        if i+1<len(selected):time.sleep(delay)
    return {**prior,'ok':bool(count),**({'success':stamp} if count else {}),'rows':list(result.values())}
