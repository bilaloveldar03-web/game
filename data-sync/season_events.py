"""Read the published managerial changes and English transfers tables from Wikipedia."""
import datetime as dt
import re
from html.parser import HTMLParser
from urllib.parse import quote

SEASONS = {'EPL':'Premier League','ENG2':'EFL Championship','BUND':'Bundesliga',
           'LALIGA':'La Liga','L1':'Ligue 1','SERIEA':'Serie A','ERED':'Eredivisie','POR':'Primeira Liga'}

class Tables(HTMLParser):
    def __init__(self):
        super().__init__(); self.depth=0; self.skip=0; self.cell=None; self.tables=[]

    def handle_starttag(self, name, attrs):
        if name=='table':
            self.depth+=1
            if self.depth==1:self.table=[]
        if self.depth!=1:return
        if name=='tr':self.row=[]
        if name in ('td','th'):
            self.cell=[]; self.span=int(dict(attrs).get('rowspan','1') or 1)
        if name=='sup':self.skip+=1
        if name=='br' and self.cell is not None:self.cell.append(' ')

    def handle_endtag(self,name):
        if self.depth==1:
            if name in ('td','th') and self.cell is not None:
                self.row.append((' '.join(''.join(self.cell).split()),self.span));self.cell=None
            if name=='tr' and self.row:self.table.append(self.row)
            if name=='sup':self.skip=max(0,self.skip-1)
            if name=='table':self.tables.append(self.table)
        if name=='table':self.depth-=1

    def handle_data(self,data):
        if self.depth==1 and self.cell is not None and not self.skip:self.cell.append(data)


def records(content, fields):
    parser=Tables();parser.feed(content.decode('utf-8'));found=False;output=[]
    for table in parser.tables:
        if not table:continue
        headers=[label.casefold().strip() for label,_ in table[0]]
        index={key:next((i for i,v in enumerate(headers) if v in variants),None) for key,variants in fields.items()}
        if any(v is None for v in index.values()):continue
        found=True; pending={}
        for raw in table[1:]:
            cols=[];cursor=iter(raw)
            for i in range(len(headers)):
                if i in pending:
                    value,left=pending.pop(i)
                else:
                    value,left=next(cursor,('',1))
                cols.append(value)
                if left>1:pending[i]=(value,left-1)
            output.append({key:cols[i] for key,i in index.items()})
    if not found:raise ValueError('published table not available')
    return output


def day(value, cutoff):
    try:
        match=re.search(r'\b(\d{1,2} [A-Za-z]+ 20\d\d)\b',value);d=dt.datetime.strptime(match[1],'%d %B %Y').date() if match else None
        if d and d<=cutoff:return d.isoformat()
    except ValueError:pass
    return None


def page(title):return 'https://en.wikipedia.org/wiki/'+quote(title.replace(' ','_'),safe='_')


def coaches(league,now,download):
    start=now.year if now.month>=7 else now.year-1
    url=page(f'{start}–{str(start+1)[-2:]} {SEASONS[league]}')
    fields={'club':['team','club'],'out':['outgoing manager','outgoing head coach'],'reason':['manner of departure','reason for departure'],
            'end':['date of vacancy','date of departure'],'incoming':['incoming manager','incoming head coach'],'start':['date of appointment']}
    events=[]
    for row in records(download(url),fields):
        for direction,name,date in [('depart','out','end'),('appoint','incoming','start')]:
            stamp=day(row[date],now.date()); person=row[name]
            if stamp and person and person.casefold() not in ('tbd','unknown','vacant','—','tba'):
                events.append({'league':league,'club':row['club'],'person':person,'action':direction,'date':stamp,
                               'reason':row['reason'] if direction=='depart' else '', 'url':url})
    return sorted(events,key=lambda e:e['date'],reverse=True)


def transfers(window,now,download):
    year=now.year if now.month>=7 else now.year-1
    period='summer '+str(year) if window=='summer' else 'winter '+str(year)+'–'+str(year+1)[-2:]
    url=page('List of English football transfers '+period)
    fields={'date':['date'],'player':['name','player'],'from':['moving from','from'],'to':['moving to','to']}
    rows=records(download(url),fields);out=[]
    for row in rows:
        date=day(row['date'],now.date()) or day(row['date']+' '+str(year if window=='summer' else year+1),now.date())
        if date and row['player'] and row['from'] and row['to']:out.append({**row,'date':date,'url':url})
    return sorted(out,key=lambda r:r['date'],reverse=True)
