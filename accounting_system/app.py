from flask import Flask, jsonify, request, send_file, render_template
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
import csv, sqlite3, os
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get('ACCOUNTING_DB', os.path.join(BASE, 'accounting.sqlite3'))
app = Flask(__name__, template_folder='templates', static_folder='static')

SCHEMA = '''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS business (
 id INTEGER PRIMARY KEY CHECK(id=1), business_type TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '',
 contact TEXT NOT NULL DEFAULT '', location TEXT NOT NULL DEFAULT '', period_start TEXT NOT NULL DEFAULT '2026-01-01',
 period_end TEXT NOT NULL DEFAULT '2026-03-31', allow_outside_period INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS accounts (
 id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
 account_type TEXT NOT NULL CHECK(account_type IN ('Asset','Liability','Equity','Revenue','Expense','Drawings')),
 category TEXT NOT NULL DEFAULT 'other', normal_balance TEXT NOT NULL CHECK(normal_balance IN ('debit','credit')),
 is_temporary INTEGER NOT NULL DEFAULT 0, is_active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS entries (
 id INTEGER PRIMARY KEY AUTOINCREMENT, reference TEXT UNIQUE NOT NULL, entry_date TEXT NOT NULL,
 description TEXT NOT NULL, entry_type TEXT NOT NULL DEFAULT 'transaction' CHECK(entry_type IN ('transaction','adjustment','closing','opening')),
 source_hash TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS entry_lines (
 id INTEGER PRIMARY KEY AUTOINCREMENT, entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
 account_id INTEGER NOT NULL REFERENCES accounts(id), memo TEXT NOT NULL DEFAULT '', debit NUMERIC NOT NULL DEFAULT 0,
 credit NUMERIC NOT NULL DEFAULT 0, CHECK(debit >= 0 AND credit >= 0), CHECK(NOT(debit > 0 AND credit > 0)), CHECK(debit > 0 OR credit > 0)
);
CREATE TABLE IF NOT EXISTS adjustments (
 id INTEGER PRIMARY KEY AUTOINCREMENT, entry_id INTEGER NOT NULL UNIQUE REFERENCES entries(id) ON DELETE CASCADE,
 adjustment_type TEXT NOT NULL, notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS accounting_periods (
 id INTEGER PRIMARY KEY AUTOINCREMENT, start_date TEXT NOT NULL, end_date TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1,
 CHECK(end_date >= start_date)
);
CREATE TABLE IF NOT EXISTS closing_entries (
 entry_id INTEGER PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE, closing_date TEXT NOT NULL,
 stage TEXT NOT NULL DEFAULT 'legacy', is_reversed INTEGER NOT NULL DEFAULT 0, posted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE VIEW IF NOT EXISTS journal_entries AS SELECT * FROM entries;
CREATE VIEW IF NOT EXISTS transactions AS SELECT * FROM entries WHERE entry_type IN ('transaction','opening');
CREATE INDEX IF NOT EXISTS idx_entries_date ON entries(entry_date);
CREATE INDEX IF NOT EXISTS idx_lines_account ON entry_lines(account_id);
'''

DEFAULT_ACCOUNTS = [
('1000','Cash','Asset','cash','debit',0),('1010','Bank','Asset','cash','debit',0),('1100','Accounts Receivable / Debtors','Asset','debtors','debit',0),
('1200','Inventory / Closing Stock','Asset','closing_stock','debit',0),('1300','Prepaid Expenses','Asset','current_asset','debit',0),('1500','Equipment','Asset','noncurrent_asset','debit',0),
('1510','Accumulated Depreciation','Asset','contra_asset','credit',0),('2000','Accounts Payable / Creditors','Liability','creditors','credit',0),('2100','Outstanding Expenses','Liability','outstanding_expenses','credit',0),
('2200','Income Received in Advance','Liability','current_liability','credit',0),('2300','Other Liabilities','Liability','other_liability','credit',0),
('3000','Owner Capital','Equity','capital','credit',0),('3100','Drawings','Drawings','drawings','debit',1),('3200','Income Summary','Equity','income_summary','credit',1),
('3210','Trading Account','Equity','trading_summary','credit',1),('3220','Profit and Loss Account','Equity','profit_loss_summary','credit',1),('1110','Provision for Doubtful Debts','Asset','contra_asset','credit',0),
('4000','Sales Revenue','Revenue','sales','credit',1),('4010','Sales Returns','Revenue','sales_returns','debit',1),('4100','Other Income','Revenue','other_income','credit',1),('4110','Outstanding Income Receivable','Asset','current_asset','debit',0),
('5000','Purchases','Expense','purchases','debit',1),('5010','Purchase Returns','Expense','purchase_returns','credit',1),('5100','Opening Stock','Expense','opening_stock','debit',1),
('5200','Direct Expenses','Expense','direct_expense','debit',1),('6000','Rent Expense','Expense','indirect_expense','debit',1),('6010','Salaries Expense','Expense','indirect_expense','debit',1),
('6020','Utilities Expense','Expense','indirect_expense','debit',1),('6030','Depreciation Expense','Expense','indirect_expense','debit',1),('6040','Bad Debts Expense','Expense','indirect_expense','debit',1),
('6050','Doubtful Debts Expense','Expense','indirect_expense','debit',1),('6060','Interest on Capital Expense','Expense','indirect_expense','debit',1),
('6070','Interest on Drawings Income','Revenue','other_income','credit',1),('6080','Other Expenses','Expense','indirect_expense','debit',1),('4120','Closing Stock Adjustment','Revenue','closing_stock_offset','credit',1)
]


def connect():
    conn=sqlite3.connect(DB_PATH)
    conn.row_factory=sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    return conn

def init_db():
    conn=connect(); conn.executescript(SCHEMA)
    # Additive, data-preserving migration for close-stage audit and reversal tracking.
    close_cols={r['name'] for r in conn.execute('PRAGMA table_info(closing_entries)')}
    if 'stage' not in close_cols: conn.execute("ALTER TABLE closing_entries ADD COLUMN stage TEXT NOT NULL DEFAULT 'legacy'")
    if 'is_reversed' not in close_cols: conn.execute('ALTER TABLE closing_entries ADD COLUMN is_reversed INTEGER NOT NULL DEFAULT 0')
    conn.execute("INSERT OR IGNORE INTO business(id) VALUES(1)")
    if not conn.execute('SELECT 1 FROM accounting_periods LIMIT 1').fetchone():
        b=conn.execute('SELECT period_start,period_end FROM business WHERE id=1').fetchone()
        conn.execute('INSERT INTO accounting_periods(start_date,end_date,is_active) VALUES(?,?,1)',(b['period_start'],b['period_end']))
    for a in DEFAULT_ACCOUNTS:
        conn.execute('INSERT OR IGNORE INTO accounts(code,name,account_type,category,normal_balance,is_temporary) VALUES(?,?,?,?,?,?)',a)
    conn.commit(); conn.close()


def err(msg, status=400): return jsonify({'error':msg}), status

def money(v):
    try:
        d=Decimal(str(v or '0')).quantize(Decimal('0.01'))
        if not d.is_finite() or d < 0: raise ValueError()
        return float(d)
    except (InvalidOperation, ValueError, TypeError): raise ValueError('Amounts must be valid non-negative numbers.')

def period(conn):
    r=conn.execute('SELECT start_date AS period_start,end_date AS period_end FROM accounting_periods WHERE is_active=1 ORDER BY id DESC LIMIT 1').fetchone()
    if r:
        b=conn.execute('SELECT allow_outside_period FROM business WHERE id=1').fetchone()
        return {'period_start':r['period_start'],'period_end':r['period_end'],'allow_outside_period':b['allow_outside_period']}
    return conn.execute('SELECT period_start,period_end,allow_outside_period FROM business WHERE id=1').fetchone()

def validate_date(conn, ds):
    try: d=date.fromisoformat(ds)
    except Exception: raise ValueError('Enter a valid transaction date (YYYY-MM-DD).')
    p=period(conn)
    if not p['allow_outside_period'] and not (p['period_start'] <= ds <= p['period_end']):
        raise ValueError(f"Date must be within the accounting period ({p['period_start']} to {p['period_end']}).")
    return d.isoformat()

def account_map(conn): return {r['id']:dict(r) for r in conn.execute('SELECT * FROM accounts')}

def post_entry(conn, payload, entry_type='transaction', existing_id=None):
    ref=(payload.get('reference') or '').strip()
    ds=(payload.get('date') or '').strip(); desc=(payload.get('description') or '').strip()
    lines=payload.get('lines')
    if not desc: raise ValueError('Description is required.')
    if not isinstance(lines,list) or len(lines)<2: raise ValueError('An entry needs at least two account lines.')
    validate_date(conn,ds)
    amap=account_map(conn); checked=[]; deb=Decimal('0'); cred=Decimal('0')
    for line in lines:
        try: aid=int(line.get('account_id'))
        except Exception: raise ValueError('Select a valid account for every line.')
        if aid not in amap or not amap[aid]['is_active']: raise ValueError('An account is missing or inactive.')
        d=Decimal(str(money(line.get('debit',0)))); c=Decimal(str(money(line.get('credit',0))))
        if d and c: raise ValueError('A line cannot contain both a debit and a credit.')
        if not d and not c: raise ValueError('Each line must have a debit or a credit amount.')
        deb+=d; cred+=c
        checked.append((aid,(line.get('memo') or '').strip(),float(d),float(c)))
    if deb<=0 or deb!=cred: raise ValueError(f'Entry is not balanced. Debits {deb:.2f}; credits {cred:.2f}.')
    if not ref: ref=f'{"ADJ" if entry_type=="adjustment" else "TXN"}-{datetime.now():%Y%m%d%H%M%S}-{os.urandom(2).hex().upper()}'
    # Closed periods are locked: preserve the source and closing journals until the user explicitly reopens.
    if entry_type in ('transaction','opening','adjustment') and conn.execute("SELECT 1 FROM closing_entries WHERE is_reversed=0 AND stage!='reversal' LIMIT 1").fetchone():
        raise ValueError('This accounting period is closed. Reopen it first; existing closing entries will be preserved and reversed, not deleted.')
    if existing_id:
        conn.execute('UPDATE entries SET reference=?,entry_date=?,description=? WHERE id=?',(ref,ds,desc,existing_id))
        conn.execute('DELETE FROM entry_lines WHERE entry_id=?',(existing_id,))
        entry_id=existing_id
    else:
        cur=conn.execute('INSERT INTO entries(reference,entry_date,description,entry_type) VALUES(?,?,?,?)',(ref,ds,desc,entry_type)); entry_id=cur.lastrowid
    conn.executemany('INSERT INTO entry_lines(entry_id,account_id,memo,debit,credit) VALUES(?,?,?,?,?)',[(entry_id,*line) for line in checked])
    return entry_id,ref

def get_entries(conn, types=None):
    q='SELECT e.*,l.id line_id,l.account_id,l.memo,l.debit,l.credit,a.code account_code,a.name account_name,a.account_type,a.category,a.normal_balance FROM entries e JOIN entry_lines l ON e.id=l.entry_id JOIN accounts a ON a.id=l.account_id'
    params=[]
    if types:
        q+=' WHERE e.entry_type IN ('+','.join('?' for _ in types)+')'; params.extend(types)
    q+=' ORDER BY e.entry_date,e.id,l.id'
    return [dict(r) for r in conn.execute(q,params)]

def balances(conn, types=None, start=None, end=None):
    accs=account_map(conn); bal={i:0.0 for i in accs}
    q='SELECT l.account_id, SUM(l.debit) d, SUM(l.credit) c FROM entries e JOIN entry_lines l ON e.id=l.entry_id WHERE 1=1'; p=[]
    if types:
        q+=' AND e.entry_type IN ('+','.join('?' for _ in types)+')'; p.extend(types)
    if start: q+=' AND e.entry_date>=?'; p.append(start)
    if end: q+=' AND e.entry_date<=?'; p.append(end)
    q+=' GROUP BY l.account_id'
    for r in conn.execute(q,p):
        a=accs[r['account_id']]; net=float(r['d'] or 0)-float(r['c'] or 0)
        bal[r['account_id']]=net if a['normal_balance']=='debit' else -net
    return accs,bal

def tb_rows(accs, bal, include_temporary=True):
    rows=[]
    for i,a in accs.items():
        if not include_temporary and (a['is_temporary'] or a['account_type'] not in ('Asset','Liability','Equity') or a['category'] in ('drawings','income_summary','trading_summary','profit_loss_summary')): continue
        v=round(bal.get(i,0),2)
        if abs(v)<0.005: continue
        debit = v if (v > 0 and a['normal_balance']=='debit') else (-v if v < 0 and a['normal_balance']=='credit' else 0)
        credit = v if (v > 0 and a['normal_balance']=='credit') else (-v if v < 0 and a['normal_balance']=='debit' else 0)
        rows.append({'account_id':i,'code':a['code'],'account':a['name'],'type':a['account_type'],'category':a['category'],'debit':round2(debit),'credit':round2(credit)})
    rows.sort(key=lambda x:x['code'])
    return rows

def totals(rows, debit='debit', credit='credit'):
    return {'debit':round(sum(r.get(debit,0) for r in rows),2),'credit':round(sum(r.get(credit,0) for r in rows),2)}
def get_business(conn): return dict(conn.execute('SELECT * FROM business WHERE id=1').fetchone())
def signed_for(accs,bal,category):
    # balances() stores the normal-side amount as positive.
    return sum(bal.get(i,0) for i,a in accs.items() if a['category']==category)
def abs_category(accs,bal,category): return round2(signed_for(accs,bal,category))
def round2(x): return round(float(x or 0),2)


def report_data(conn, key):
    biz=get_business(conn)
    title_map={'journal':'General Journal','ledger':'Ledger Accounts','trial-balance':'Trial Balance','adjusted-trial-balance':'Adjusted Trial Balance','trading':'Trading Account','profit-loss':'Profit and Loss Account','balance-sheet':'Balance Sheet','closing':'Closing Entries','post-closing':'Post-Closing Trial Balance'}
    if key not in title_map: raise ValueError('Unknown report.')
    if key=='journal':
        rows=get_entries(conn)
        return {'title':title_map[key],'business':biz,'columns':['Date','Reference','Particulars','Account','Debit','Credit','Type'],'rows':[[r['entry_date'],r['reference'],r['description'],f"{r['account_code']} · {r['account_name']}",round2(r['debit']),round2(r['credit']),r['entry_type'].title()] for r in rows], 'totals':{'debit':round2(sum(r['debit'] for r in rows)),'credit':round2(sum(r['credit'] for r in rows))}}
    if key=='ledger':
        entries=get_entries(conn); accs=account_map(conn); rows=[]; pstart=period(conn)['period_start']; pend=period(conn)['period_end']
        grouped={i:{'opening':0.0,'details':[]} for i in accs}
        for r in entries:
            a=accs[r['account_id']]; signed=(r['debit']-r['credit'])*(1 if a['normal_balance']=='debit' else -1)
            if r['entry_type']=='opening' or r['entry_date']<pstart: grouped[a['id']]['opening']+=signed
            else: grouped[a['id']]['details'].append((r,signed))
        for aid,a in sorted(accs.items(),key=lambda item:item[1]['code']):
            ledger=grouped[aid]
            if not ledger['opening'] and not ledger['details']: continue
            label=a['code']+' · '+a['name']; running=ledger['opening']
            rows.append([label,pstart,'','Opening balance',0,0,round2(running),a['normal_balance'].title()])
            for r,signed in ledger['details']:
                running+=signed
                rows.append([label,r['entry_date'],r['reference'],r['description'],round2(r['debit']),round2(r['credit']),round2(running),a['normal_balance'].title()])
            rows.append([label,pend,'','Closing balance',0,0,round2(running),a['normal_balance'].title()])
        return {'title':title_map[key],'business':biz,'columns':['Account','Date','Reference','Particulars','Debit','Credit','Running Balance','Balance Side'],'rows':rows}
    if key in ('trial-balance','adjusted-trial-balance','post-closing'):
        types={'trial-balance':['transaction','opening'],'adjusted-trial-balance':['transaction','opening','adjustment'],'post-closing':['transaction','opening','adjustment','closing']}[key]
        accs,b=balances(conn,types); rows=tb_rows(accs,b, key!='post-closing')
        if key=='post-closing': rows=tb_rows(accs,b,False)
        total=totals(rows); balanced=abs(total['debit']-total['credit'])<0.01
        active_close=bool(conn.execute("SELECT 1 FROM closing_entries WHERE is_reversed=0 AND stage!='reversal' LIMIT 1").fetchone())
        return {'title':title_map[key],'business':biz,'columns':['Code','Account Name','Debit Balance','Credit Balance'],'rows':[[r['code'],r['account'],r['debit'],r['credit']] for r in rows], 'totals':total,'balanced':balanced if key!='post-closing' else (balanced and active_close),'closed':active_close if key=='post-closing' else None,'status':'balanced' if balanced and (key!='post-closing' or active_close) else ('not_closed' if key=='post-closing' and not active_close else 'not_balanced')}
    # Statements are prepared from all ordinary and adjustment postings, never closing entries.
    accs,b=balances(conn,['transaction','opening','adjustment'])
    if key=='trading':
        opening=abs_category(accs,b,'opening_stock'); purchases=abs_category(accs,b,'purchases'); returns=abs_category(accs,b,'purchase_returns'); direct=abs_category(accs,b,'direct_expense'); stock=abs_category(accs,b,'closing_stock')
        sales=abs_category(accs,b,'sales'); sales_returns=abs_category(accs,b,'sales_returns')
        net_sales= sales-sales_returns; cogs=opening+purchases-returns+direct-stock; gp=net_sales-cogs
        rows=[['Net Sales',net_sales],['Opening Stock',opening],['Purchases',purchases],['Less: Purchase Returns',-returns],['Direct Expenses',direct],['Less: Closing Stock',-stock],['Cost of Goods Sold',cogs],['Gross Profit' if gp>=0 else 'Gross Loss',abs(round2(gp))]]
        return {'title':title_map[key],'business':biz,'columns':['Particulars','Amount'],'rows':rows,'totals':{'net_sales':round2(net_sales),'cogs':round2(cogs),'gross_profit':round2(gp)}}
    if key=='profit-loss':
        sales=abs_category(accs,b,'sales')-abs_category(accs,b,'sales_returns'); cogs=abs_category(accs,b,'opening_stock')+abs_category(accs,b,'purchases')-abs_category(accs,b,'purchase_returns')+abs_category(accs,b,'direct_expense')-abs_category(accs,b,'closing_stock')
        gp=sales-cogs; other=abs_category(accs,b,'other_income'); expense=abs_category(accs,b,'indirect_expense'); net=gp+other-expense
        rows=[['Gross Profit' if gp>=0 else 'Gross Loss',abs(round2(gp))],['Other Incomes',other],['Indirect Expenses',expense],['Net Profit' if net>=0 else 'Net Loss',abs(round2(net))]]
        return {'title':title_map[key],'business':biz,'columns':['Particulars','Amount'],'rows':rows,'totals':{'gross_profit':round2(gp),'other_income':round2(other),'indirect_expenses':round2(expense),'net_profit':round2(net)}}
    if key=='balance-sheet':
        net=calc_profit(accs,b); capital=abs_category(accs,b,'capital'); drawings=abs_category(accs,b,'drawings')
        assetcats=['cash','debtors','closing_stock','current_asset','noncurrent_asset','other_asset','contra_asset']
        liabilitycats=['creditors','outstanding_expenses','current_liability','other_liability']
        asset_rows=[]; liability_rows=[]; asset_total=0; liability_total=0
        for i,a in accs.items():
            amount=b.get(i,0)
            if not amount: continue
            val=round2(-amount if a['category']=='contra_asset' else amount)
            if a['account_type']=='Asset':
                # Contra assets normally have credit balances and reduce assets.
                asset_rows.append([a['name'],val]); asset_total+=val
            elif a['account_type']=='Liability':
                liability_rows.append([a['name'],abs(val)]); liability_total+=abs(val)
        equity=capital+net-drawings
        rows=[['ASSETS',None]]+asset_rows+[['Total Assets',round2(asset_total)],['LIABILITIES',None]]+liability_rows+[['Total Liabilities',round2(liability_total)],['OWNER EQUITY',None],['Capital',round2(capital)],['Add: Net Profit' if net>=0 else 'Less: Net Loss',round2(abs(net))],['Less: Drawings',round2(drawings)],['Total Owner Equity',round2(equity)],['Total Liabilities + Owner Equity',round2(liability_total+equity)]]
        return {'title':title_map[key],'business':biz,'columns':['Particulars','Amount'],'rows':rows,'totals':{'assets':round2(asset_total),'liabilities':round2(liability_total),'equity':round2(equity),'liabilities_equity':round2(liability_total+equity),'balanced':abs(asset_total-liability_total-equity)<0.01}}
    if key=='closing':
        entries=list(conn.execute('SELECT e.*,COALESCE(c.stage,\'legacy\') stage,COALESCE(c.is_reversed,0) is_reversed FROM entries e LEFT JOIN closing_entries c ON c.entry_id=e.id WHERE e.entry_type=\'closing\' ORDER BY e.id'))
        rows=[]
        for e in entries:
            stage=('Reversal' if e['stage']=='reversal' else e['stage'].replace('_',' ').title()) + (' · reversed' if e['is_reversed'] else '')
            for l in conn.execute('SELECT a.code,a.name,l.debit,l.credit FROM entry_lines l JOIN accounts a ON a.id=l.account_id WHERE l.entry_id=? ORDER BY l.id',(e['id'],)):
                rows.append([e['entry_date'],e['reference'],stage,e['description'],l['code']+' · '+l['name'],round2(l['debit']),round2(l['credit'])])
        active=bool(conn.execute("SELECT 1 FROM closing_entries WHERE is_reversed=0 AND stage!='reversal' LIMIT 1").fetchone())
        return {'title':title_map[key],'business':biz,'columns':['Date','Reference','Closing Stage','Particulars','Account','Debit','Credit'],'rows':rows,'totals':{'debit':round2(sum(r[5] for r in rows)),'credit':round2(sum(r[6] for r in rows))},'closed':active}
    raise ValueError('Report is not available.')

def calc_profit(accs,b):
    sales=abs_category(accs,b,'sales')-abs_category(accs,b,'sales_returns')
    cogs=abs_category(accs,b,'opening_stock')+abs_category(accs,b,'purchases')-abs_category(accs,b,'purchase_returns')+abs_category(accs,b,'direct_expense')-abs_category(accs,b,'closing_stock')
    return round2(sales-cogs+abs_category(accs,b,'other_income')-abs_category(accs,b,'indirect_expense'))

@app.route('/')
def home(): return render_template('index.html')
@app.get('/api/bootstrap')
def bootstrap():
    conn=connect(); accs=[dict(r) for r in conn.execute('SELECT * FROM accounts ORDER BY code')]; biz=get_business(conn)
    entries=list(conn.execute('SELECT * FROM entries ORDER BY entry_date DESC,id DESC'))
    allacc,b=balances(conn,['transaction','opening','adjustment']); p=calc_profit(allacc,b)
    inc=abs_category(allacc,b,'sales')-abs_category(allacc,b,'sales_returns')+abs_category(allacc,b,'other_income')
    exp=abs_category(allacc,b,'purchases')-abs_category(allacc,b,'purchase_returns')+abs_category(allacc,b,'opening_stock')+abs_category(allacc,b,'direct_expense')+abs_category(allacc,b,'indirect_expense')
    asset=sum(round2(-b[i] if a['category']=='contra_asset' else b[i]) for i,a in allacc.items() if a['account_type']=='Asset')
    liability=sum(abs(round2(b[i])) for i,a in allacc.items() if a['account_type']=='Liability')
    cash=sum(round2(b[i]) for i,a in allacc.items() if a['category']=='cash')
    month=[]
    for m in range(1,4):
        start=f'{biz["period_start"][:4]}-{m:02d}-01'; end=f'{biz["period_start"][:4]}-{m:02d}-31'
        _,mb=balances(conn,['transaction','opening','adjustment'],start,end)
        month.append({'month':date.fromisoformat(start).strftime('%b'),'income':round2(abs_category(allacc,mb,'sales')-abs_category(allacc,mb,'sales_returns')+abs_category(allacc,mb,'other_income')),'expenses':round2(abs_category(allacc,mb,'purchases')-abs_category(allacc,mb,'purchase_returns')+abs_category(allacc,mb,'opening_stock')+abs_category(allacc,mb,'direct_expense')+abs_category(allacc,mb,'indirect_expense'))})
    conn.close()
    return jsonify({'business':biz,'accounts':accs,'entry_count':len(entries),'transaction_count':sum(1 for e in entries if e['entry_type'] in ('transaction','opening')),'income':round2(inc),'expenses':round2(exp),'gross_profit':round2(inc-abs_category(allacc,b,'other_income')-(abs_category(allacc,b,'opening_stock')+abs_category(allacc,b,'purchases')-abs_category(allacc,b,'purchase_returns')+abs_category(allacc,b,'direct_expense')-abs_category(allacc,b,'closing_stock'))),'net_profit':p,'assets':round2(asset),'liabilities':round2(liability),'cash':round2(cash),'monthly':month,'closing_posted':bool(conn_closed())})

def conn_closed():
    c=connect(); v=c.execute("SELECT EXISTS(SELECT 1 FROM closing_entries WHERE is_reversed=0 AND stage!='reversal')").fetchone()[0]; c.close(); return v

@app.put('/api/business')
def save_business():
    x=request.get_json(force=True); fields=['business_type','name','contact','location','period_start','period_end']
    if not x.get('name','').strip(): return err('Business name is required.')
    try:
        s=date.fromisoformat(x.get('period_start','')); e=date.fromisoformat(x.get('period_end',''))
        if e<s: raise ValueError()
    except Exception: return err('Enter a valid accounting period; the end date must not precede the start date.')
    c=connect()
    active=period(c)
    closed=c.execute("SELECT 1 FROM closing_entries WHERE is_reversed=0 AND stage!='reversal' LIMIT 1").fetchone()
    if closed and (active['period_start']!=s.isoformat() or active['period_end']!=e.isoformat()):
        c.close(); return err('The period is closed. Reopen it before changing accounting-period dates; no entries were changed.')
    c.execute('UPDATE business SET business_type=?,name=?,contact=?,location=?,period_start=?,period_end=?,allow_outside_period=? WHERE id=1',tuple(x.get(k,'').strip() for k in fields)+(1 if x.get('allow_outside_period') else 0,))
    if active['period_start']!=s.isoformat() or active['period_end']!=e.isoformat():
        c.execute('UPDATE accounting_periods SET is_active=0 WHERE is_active=1'); c.execute('INSERT INTO accounting_periods(start_date,end_date,is_active) VALUES(?,?,1)',(s.isoformat(),e.isoformat()))
    c.commit(); c.close(); return jsonify({'ok':True})

@app.get('/api/accounts')
def accounts():
    c=connect(); rows=[dict(r) for r in c.execute('SELECT * FROM accounts ORDER BY code')]; c.close(); return jsonify(rows)
@app.post('/api/accounts')
def create_account():
    x=request.get_json(force=True); typ=x.get('account_type'); normal=x.get('normal_balance') or ('debit' if typ in ('Asset','Expense','Drawings') else 'credit')
    if not x.get('code') or not x.get('name') or typ not in ('Asset','Liability','Equity','Revenue','Expense','Drawings') or normal not in ('debit','credit'): return err('Code, name, valid account type and normal balance are required.')
    c=connect()
    try:
        cur=c.execute('INSERT INTO accounts(code,name,account_type,category,normal_balance,is_temporary) VALUES(?,?,?,?,?,?)',(x['code'].strip(),x['name'].strip(),typ,x.get('category','other'),normal,1 if x.get('is_temporary') else 0)); c.commit(); return jsonify({'id':cur.lastrowid})
    except sqlite3.IntegrityError: return err('Account code already exists.')
    finally: c.close()
@app.delete('/api/accounts/<int:aid>')
def remove_account(aid):
    c=connect()
    if c.execute('SELECT 1 FROM entry_lines WHERE account_id=?',(aid,)).fetchone(): c.close(); return err('This account has posted activity and cannot be deleted. Mark it inactive instead.')
    c.execute('UPDATE accounts SET is_active=0 WHERE id=?',(aid,)); c.commit(); c.close(); return jsonify({'ok':True})

@app.get('/api/entries')
def entries_api():
    c=connect(); rows=get_entries(c); c.close()
    start=request.args.get('start'); end=request.args.get('end'); q=(request.args.get('q') or '').lower()
    filtered=[r for r in rows if (not start or r['entry_date']>=start) and (not end or r['entry_date']<=end) and (not q or q in r['description'].lower() or q in r['reference'].lower())]
    grouped={}
    for r in filtered:
        e=grouped.setdefault(r['id'],{'id':r['id'],'reference':r['reference'],'date':r['entry_date'],'description':r['description'],'entry_type':r['entry_type'],'lines':[]})
        e['lines'].append({'account_id':r['account_id'],'account_name':r['account_name'],'debit':round2(r['debit']),'credit':round2(r['credit']),'memo':r['memo']})
    return jsonify(list(grouped.values()))
@app.post('/api/entries')
def add_entry():
    c=connect()
    try:
        payload=request.get_json(force=True); entry_type=payload.get('entry_type','transaction')
        if entry_type not in ('transaction','opening'): raise ValueError('Entry type must be transaction or opening balance.')
        with c: eid,ref=post_entry(c,payload,entry_type=entry_type)
        return jsonify({'id':eid,'reference':ref}),201
    except ValueError as e: return err(str(e))
    except sqlite3.IntegrityError as e: return err('Reference already exists or entry violates database rules.')
    finally: c.close()
@app.put('/api/entries/<int:eid>')
def edit_entry(eid):
    c=connect()
    try:
        if not c.execute('SELECT id FROM entries WHERE id=? AND entry_type IN ("transaction","opening")',(eid,)).fetchone(): return err('Only transaction or opening entries can be edited.')
        with c: post_entry(c,request.get_json(force=True),existing_id=eid)
        return jsonify({'ok':True})
    except ValueError as e: return err(str(e))
    except sqlite3.IntegrityError: return err('Reference already exists.')
    finally: c.close()
@app.delete('/api/entries/<int:eid>')
def delete_entry(eid):
    c=connect()
    if c.execute("SELECT 1 FROM closing_entries WHERE is_reversed=0 AND stage!='reversal' LIMIT 1").fetchone(): c.close(); return err('This accounting period is closed. Reopen it before changing source transactions.')
    cur=c.execute('DELETE FROM entries WHERE id=? AND entry_type IN ("transaction","opening")',(eid,)); c.commit(); c.close()
    if not cur.rowcount: return err('Only transaction or opening entries can be deleted.')
    return jsonify({'ok':True})

@app.post('/api/import')
def import_csv():
    x=request.get_json(force=True); content=x.get('csv','')
    if not content.strip(): return err('Choose a CSV file with the required accounting columns.')
    c=connect(); inserted=0; problems=[]
    try:
        reader=csv.DictReader(StringIO(content)); required={'date','description','account_code','debit','credit','reference'}
        if not reader.fieldnames or not required.issubset({f.strip().lower() for f in reader.fieldnames}): return err('CSV headers required: date, description, account_code, debit, credit, reference.')
        data={}; invalid_refs=set()
        for n,row in enumerate(reader,2):
            r={k.strip().lower(): (v or '').strip() for k,v in row.items() if k}
            ref=r.get('reference')
            if not ref: problems.append(f'Row {n}: reference is required.'); continue
            if ref not in data: data[ref]={'date':r.get('date'),'description':r.get('description'),'reference':ref,'lines':[]}
            elif data[ref]['date']!=r.get('date') or data[ref]['description']!=r.get('description'):
                invalid_refs.add(ref); problems.append(f'Row {n}: reference {ref} has inconsistent dates or descriptions; the whole entry was skipped.')
            account=c.execute('SELECT id FROM accounts WHERE code=? AND is_active=1',(r.get('account_code'),)).fetchone()
            if not account: problems.append(f'Row {n}: account code {r.get("account_code")} not found.'); continue
            data[ref]['lines'].append({'account_id':account['id'],'debit':r.get('debit') or '0','credit':r.get('credit') or '0','memo':''})
        for ref,payload in data.items():
            if ref in invalid_refs: continue
            if c.execute('SELECT 1 FROM entries WHERE reference=?',(ref,)).fetchone(): problems.append(f'{ref}: duplicate reference; skipped.'); continue
            c.execute('SAVEPOINT import_entry')
            try:
                post_entry(c,payload,'transaction')
                c.execute('RELEASE import_entry'); inserted+=1
            except (ValueError,sqlite3.IntegrityError) as e:
                c.execute('ROLLBACK TO import_entry'); c.execute('RELEASE import_entry')
                problems.append(f'{ref}: {e}')
        c.commit()
        return jsonify({'inserted':inserted,'errors':problems})
    finally: c.close()

@app.get('/api/report/<key>')
def report(key):
    c=connect()
    try: data=report_data(c,key); return jsonify(data)
    except ValueError as e: return err(str(e),404)
    finally: c.close()
@app.get('/api/report/<key>/pdf')
def report_pdf(key):
    c=connect()
    try: data=report_data(c,key)
    except ValueError as e: c.close(); return err(str(e),404)
    c.close(); buf=BytesIO(); doc=SimpleDocTemplate(buf,pagesize=landscape(letter),rightMargin=32,leftMargin=32,topMargin=30,bottomMargin=30)
    styles=getSampleStyleSheet(); story=[Paragraph(data['business']['name'] or 'Business name not configured',styles['Title']),Paragraph(data['title'],styles['Heading2']),Paragraph(f"Accounting period: {data['business']['period_start']} to {data['business']['period_end']} · Generated {date.today().isoformat()}",styles['Normal']),Spacer(1,12)]
    grid=[data['columns']]+[[str(v) if v is not None else '' for v in row] for row in data['rows']]
    if len(data['columns'])>0:
        t=Table(grid,repeatRows=1,hAlign='LEFT'); t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#10223d')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),.35,colors.HexColor('#d4dce6')),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f3f6fa')]),('ALIGN',(1,1),(-1,-1),'RIGHT'),('FONTSIZE',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),6),('TOPPADDING',(0,0),(-1,-1),6)])); story.append(t)
    if data.get('totals'): story.extend([Spacer(1,8),Paragraph('Totals: '+ ' · '.join(f'{k.replace("_"," ").title()}: {v}' for k,v in data['totals'].items()),styles['Heading3'])])
    doc.build(story); buf.seek(0); return send_file(buf,mimetype='application/pdf',as_attachment=True,download_name=f'{key}.pdf')

ADJ_TYPES=['Closing Stock','Outstanding Expenses','Outstanding Income','Prepaid Expenses','Income Received in Advance','Depreciation','Bad Debts','Provision for Doubtful Debts','Interest on Capital','Interest on Drawings']
@app.get('/api/adjustments')
def adjustments():
    c=connect(); rows=[]
    for r in c.execute('SELECT e.id,e.reference,e.entry_date,e.description,a.adjustment_type,a.notes FROM entries e JOIN adjustments a ON a.entry_id=e.id ORDER BY e.entry_date,e.id'):
        lines=[dict(x) for x in c.execute('SELECT a.name account_name,a.code,l.debit,l.credit FROM entry_lines l JOIN accounts a ON a.id=l.account_id WHERE l.entry_id=?',(r['id'],))]
        rows.append({**dict(r),'lines':lines})
    c.close(); return jsonify({'types':ADJ_TYPES,'rows':rows})
@app.post('/api/adjustments')
def add_adjustment():
    x=request.get_json(force=True); typ=x.get('adjustment_type')
    if typ not in ADJ_TYPES: return err('Choose one of the supported adjustment types.')
    c=connect()
    try:
        with c:
            eid,ref=post_entry(c,{'date':x.get('date'),'description':x.get('description') or typ,'reference':x.get('reference'),'lines':x.get('lines')},'adjustment')
            c.execute('INSERT INTO adjustments(entry_id,adjustment_type,notes) VALUES(?,?,?)',(eid,typ,(x.get('notes') or '').strip()))
        return jsonify({'id':eid,'reference':ref}),201
    except ValueError as e: return err(str(e))
    except sqlite3.IntegrityError: return err('Adjustment reference already exists.')
    finally: c.close()

@app.get('/api/dashboard')
def dashboard(): return bootstrap()
@app.post('/api/close')
def close_period():
    """Post a staged, auditable closing cycle. Every stage is its own balanced journal."""
    c=connect()
    try:
        if c.execute("SELECT 1 FROM closing_entries WHERE is_reversed=0 AND stage!='reversal' LIMIT 1").fetchone():
            return err('Closing entries are already posted for this period. Reopen with a reversing journal before closing again.')
        accs,source_bal=balances(c,['transaction','opening','adjustment'])
        ids_by_category={}
        for aid,a in accs.items(): ids_by_category.setdefault(a['category'],[]).append(aid)
        def one_category(category):
            matches=ids_by_category.get(category,[])
            if not matches: raise ValueError(f'Required account category is missing: {category}.')
            return matches[0]
        trading_id=one_category('trading_summary'); pnl_id=one_category('profit_loss_summary')
        income_id=one_category('income_summary'); capital_id=one_category('capital')
        p=period(c); closing_date=p['period_end']; posted=[]
        trading_categories={'sales','sales_returns','purchases','purchase_returns','opening_stock','direct_expense','closing_stock_offset'}

        def transfer_lines(source_id,target_id,balance,source_normal):
            """Clear a normal-side signed balance from source into target."""
            if abs(balance)<0.005: return []
            amount=round2(abs(balance))
            source_debit=(source_normal=='credit' and balance>0) or (source_normal=='debit' and balance<0)
            if source_debit:
                return [{'account_id':source_id,'debit':amount,'credit':0},{'account_id':target_id,'debit':0,'credit':amount}]
            return [{'account_id':source_id,'debit':0,'credit':amount},{'account_id':target_id,'debit':amount,'credit':0}]

        def post_stage(stage,description,lines):
            if not lines: return None
            reference=f'CLOSE-{closing_date}-{stage[:3].upper()}-{os.urandom(2).hex().upper()}'
            eid,ref=post_entry(c,{'date':closing_date,'description':description,'reference':reference,'lines':lines},'closing')
            c.execute('INSERT INTO closing_entries(entry_id,closing_date,stage,is_reversed) VALUES(?,?,?,0)',(eid,closing_date,stage))
            posted.append({'id':eid,'reference':ref,'stage':stage})
            return eid

        # 1. Close Trading Account components: sales/returns, inventory purchases, opening stock,
        # direct expenses, and the closing-stock adjustment offset.
        trading_lines=[]
        for aid,a in accs.items():
            if a['account_type'] not in ('Revenue','Expense') or a['category'] not in trading_categories: continue
            trading_lines.extend(transfer_lines(aid,trading_id,source_bal.get(aid,0),a['normal_balance']))
        post_stage('trading_accounts','Close Trading Account revenue and expense accounts',trading_lines)

        # 2. Transfer gross profit/loss from Trading Account into Profit and Loss Account.
        running_accs,running_bal=balances(c,['transaction','opening','adjustment','closing'])
        trading_balance=running_bal[trading_id]
        trading_result=round2(trading_balance)
        post_stage('trading_result','Transfer Trading Account gross result to Profit and Loss Account',
                   transfer_lines(trading_id,pnl_id,trading_balance,running_accs[trading_id]['normal_balance']))

        # 3. Close all remaining temporary revenue/expense accounts (other income and indirect expenses)
        # into Profit and Loss. This also closes any correctly mapped custom temporary P&L account.
        pnl_lines=[]
        for aid,a in accs.items():
            if a['account_type'] not in ('Revenue','Expense') or a['category'] in trading_categories: continue
            pnl_lines.extend(transfer_lines(aid,pnl_id,source_bal.get(aid,0),a['normal_balance']))
        post_stage('profit_loss_accounts','Close Profit and Loss revenue and expense accounts',pnl_lines)

        # 4. P&L net result is closed into Income Summary.
        running_accs,running_bal=balances(c,['transaction','opening','adjustment','closing'])
        pnl_balance=round2(running_bal[pnl_id])
        expected=calc_profit(accs,source_bal)
        if abs(pnl_balance-expected)>0.01:
            c.rollback()
            return err(f'Closing stopped: staged Profit and Loss result ({pnl_balance:.2f}) does not agree with the calculated statement result ({expected:.2f}). Check account statement mappings and closing-stock adjustment entries.')
        post_stage('income_summary','Close Profit and Loss Account into Income Summary',
                   transfer_lines(pnl_id,income_id,pnl_balance,running_accs[pnl_id]['normal_balance']))

        # 5. Transfer net profit/loss from Income Summary to Owner Capital.
        running_accs,running_bal=balances(c,['transaction','opening','adjustment','closing'])
        net_result=round2(running_bal[income_id])
        post_stage('capital_transfer','Transfer net profit or loss to Owner Capital',
                   transfer_lines(income_id,capital_id,net_result,running_accs[income_id]['normal_balance']))

        # 6. Close Drawings directly to Capital, leaving all permanent accounts open.
        drawings_lines=[]
        for aid,a in accs.items():
            if a['account_type']=='Drawings' or a['category']=='drawings':
                drawings_lines.extend(transfer_lines(aid,capital_id,source_bal.get(aid,0),a['normal_balance']))
        post_stage('drawings','Close Drawings into Owner Capital',drawings_lines)

        if not posted:
            c.rollback(); return err('No temporary account balances are available to close.')
        c.commit()
        return jsonify({'posted':posted,'net_profit':net_result,'gross_profit':trading_result,'closing_date':closing_date,'balanced':True})
    except (ValueError,sqlite3.IntegrityError,StopIteration) as e:
        c.rollback(); return err(str(e) or 'Could not create closing entries.')
    finally: c.close()

@app.post('/api/reset-closing')
def reset_closing():
    """Reopen by reversing each active closing journal; originals remain permanently auditable."""
    c=connect()
    try:
        active=list(c.execute("SELECT e.*,ce.stage,ce.closing_date FROM entries e JOIN closing_entries ce ON ce.entry_id=e.id WHERE e.entry_type='closing' AND ce.is_reversed=0 AND ce.stage!='reversal' ORDER BY e.id"))
        if not active: return err('There are no active closing entries to reverse.')
        reversed_count=0
        with c:
            for entry in active:
                source_lines=list(c.execute('SELECT account_id,debit,credit,memo FROM entry_lines WHERE entry_id=? ORDER BY id',(entry['id'],)))
                reversed_lines=[{'account_id':line['account_id'],'debit':round2(line['credit']),'credit':round2(line['debit']),'memo':'Reversal: '+(line['memo'] or '')} for line in source_lines]
                ref=f"REV-{entry['reference']}-{os.urandom(2).hex().upper()}"
                reverse_id,_=post_entry(c,{'date':entry['closing_date'],'description':f'Reversal of {entry["reference"]}: {entry["description"]}','reference':ref,'lines':reversed_lines},'closing')
                c.execute("INSERT INTO closing_entries(entry_id,closing_date,stage,is_reversed) VALUES(?,?,'reversal',0)",(reverse_id,entry['closing_date']))
                c.execute('UPDATE closing_entries SET is_reversed=1 WHERE entry_id=?',(entry['id'],))
                reversed_count+=1
        return jsonify({'ok':True,'reversed_entries':reversed_count,'preserved_originals':True})
    except (ValueError,sqlite3.IntegrityError) as e:
        c.rollback(); return err(str(e))
    finally: c.close()

@app.get('/api/health')
def health(): return jsonify({'status':'ok'})

init_db()

if __name__=='__main__':
    app.run(host='0.0.0.0',port=int(os.environ.get('PORT',5000)),debug=False)
