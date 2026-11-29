import os, sys, tempfile, unittest, sqlite3
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import app as accounting

class AccountingCycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        accounting.DB_PATH=os.path.join(self.tmp.name,'test.sqlite3')
        accounting.init_db()
        self.client=accounting.app.test_client()
        self.accounts={r['code']:r['id'] for r in self.client.get('/api/accounts').get_json()}
        self.client.put('/api/business',json={'business_type':'Demonstration','name':'Demo Books','period_start':'2026-01-01','period_end':'2026-03-31'})

    def tearDown(self): self.tmp.cleanup()

    def entry(self,ref,desc,lines,typ='transaction'):
        return self.client.post('/api/entries',json={'date':'2026-01-15','description':desc,'reference':ref,'lines':lines})
    def line(self,code,debit=0,credit=0): return {'account_id':self.accounts[code],'debit':debit,'credit':credit}

    def test_end_to_end_accounting_cycle(self):
        cases=[
          ('T-001','Capital introduced',[self.line('1000',debit=10000),self.line('3000',credit=10000)]),
          ('T-002','Merchandise purchased',[self.line('5000',debit=2000),self.line('1000',credit=2000)]),
          ('T-003','Cash sales',[self.line('1000',debit=5000),self.line('4000',credit=5000)]),
          ('T-004','Rent paid',[self.line('6000',debit=500),self.line('1000',credit=500)]),
        ]
        for ref,desc,lines in cases:
            response=self.entry(ref,desc,lines); self.assertEqual(response.status_code,201,response.get_json())
        bad=self.entry('BAD','Unbalanced',[self.line('1000',debit=10),self.line('3000',credit=9)])
        self.assertEqual(bad.status_code,400)
        adj=self.client.post('/api/adjustments',json={'adjustment_type':'Closing Stock','date':'2026-03-31','description':'Instructor supplied stock adjustment','lines':[self.line('1200',debit=300),self.line('4120',credit=300)]})
        self.assertEqual(adj.status_code,201,adj.get_json())
        for key in ('trial-balance','adjusted-trial-balance'):
            report=self.client.get('/api/report/'+key).get_json()
            self.assertTrue(report['balanced']); self.assertAlmostEqual(report['totals']['debit'],report['totals']['credit'])
        trading=self.client.get('/api/report/trading').get_json(); self.assertAlmostEqual(trading['totals']['gross_profit'],3300)
        pl=self.client.get('/api/report/profit-loss').get_json(); self.assertAlmostEqual(pl['totals']['net_profit'],2800)
        bs=self.client.get('/api/report/balance-sheet').get_json(); self.assertTrue(bs['totals']['balanced']); self.assertAlmostEqual(bs['totals']['assets'],12800)
        close=self.client.post('/api/close'); self.assertEqual(close.status_code,200,close.get_json())
        self.assertEqual(self.client.post('/api/close').status_code,400)
        post=self.client.get('/api/report/post-closing').get_json(); self.assertTrue(post['balanced']); self.assertAlmostEqual(post['totals']['debit'],post['totals']['credit'])
        self.assertFalse(any('Sales Revenue' in r[1] or 'Rent Expense' in r[1] for r in post['rows']))
        for key in ('journal','ledger','trial-balance','adjusted-trial-balance','trading','profit-loss','balance-sheet','closing','post-closing'):
            pdf=self.client.get(f'/api/report/{key}/pdf')
            self.assertEqual(pdf.status_code,200,(key,pdf.status_code))
            self.assertTrue(pdf.data.startswith(b'%PDF'),key)
        ledger=self.client.get('/api/report/ledger').get_json()
        self.assertTrue(any(row[3]=='Opening balance' for row in ledger['rows']))
        self.assertTrue(any(row[3]=='Closing balance' for row in ledger['rows']))
        # A posted close locks source data. Reopening creates reversals and preserves original journals.
        self.assertEqual(self.entry('T-005','Additional capital',[self.line('1000',debit=50),self.line('3000',credit=50)]).status_code,400)
        close_rows=self.client.get('/api/report/closing').get_json()['rows']
        self.assertGreater(len(close_rows),0)
        reopened=self.client.post('/api/reset-closing',json={}).get_json()
        self.assertTrue(reopened['preserved_originals']); self.assertGreater(reopened['reversed_entries'],0)
        close_rows=self.client.get('/api/report/closing').get_json()['rows']
        self.assertTrue(any(row[2]=='Reversal' for row in close_rows))
        post=self.client.get('/api/report/post-closing').get_json(); self.assertEqual(post['status'],'not_closed'); self.assertFalse(post['balanced'])
        self.assertEqual(self.entry('T-005','Additional capital',[self.line('1000',debit=50),self.line('3000',credit=50)]).status_code,201)

    def test_csv_import_duplicate_and_validation(self):
        csv='date,description,account_code,debit,credit,reference\n2026-01-01,DEMO owner deposit,1000,100,0,IMP-1\n2026-01-01,DEMO owner deposit,3000,0,100,IMP-1\n'
        r=self.client.post('/api/import',json={'csv':csv}).get_json(); self.assertEqual(r['inserted'],1); self.assertEqual(r['errors'],[])
        r2=self.client.post('/api/import',json={'csv':csv}).get_json(); self.assertEqual(r2['inserted'],0); self.assertTrue(r2['errors'])
        outside=csv.replace('2026-01-01','2025-12-31').replace('IMP-1','OUT-1')
        r3=self.client.post('/api/import',json={'csv':outside}).get_json(); self.assertEqual(r3['inserted'],0); self.assertTrue(r3['errors'])

    def test_all_ten_adjustment_types_and_core_reports(self):
        business=self.client.get('/api/bootstrap').get_json()['business']
        self.assertEqual(business['period_start'],'2026-01-01')
        self.assertEqual(business['period_end'],'2026-03-31')
        self.assertEqual(self.entry('BASE-1','Owner capital',[self.line('1000',debit=1000),self.line('3000',credit=1000)]).status_code,201)
        cases=[
          ('Closing Stock','1200','4120'),
          ('Outstanding Expenses','6000','2100'),
          ('Outstanding Income','4110','4100'),
          ('Prepaid Expenses','1300','6000'),
          ('Income Received in Advance','4100','2200'),
          ('Depreciation','6030','1510'),
          ('Bad Debts','6040','1100'),
          ('Provision for Doubtful Debts','6050','1110'),
          ('Interest on Capital','6060','3000'),
          ('Interest on Drawings','3100','6070'),
        ]
        for n,(typ,dr,cr) in enumerate(cases,1):
            response=self.client.post('/api/adjustments',json={'adjustment_type':typ,'date':'2026-03-31','description':f'Test adjustment {typ}','reference':f'ADJ-{n:02d}','lines':[self.line(dr,debit=25),self.line(cr,credit=25)]})
            self.assertEqual(response.status_code,201,(typ,response.get_json()))
        all_adjustments=self.client.get('/api/adjustments').get_json()
        self.assertEqual(len(all_adjustments['rows']),10)
        journal=self.client.get('/api/report/journal').get_json()
        self.assertAlmostEqual(journal['totals']['debit'],journal['totals']['credit'])
        self.assertEqual(len(journal['rows']),22)
        ledger=self.client.get('/api/report/ledger').get_json()
        self.assertTrue(any(r[3]=='Opening balance' for r in ledger['rows']))
        self.assertTrue(any(r[3]=='Closing balance' for r in ledger['rows']))
        for key in ('trial-balance','adjusted-trial-balance'):
            result=self.client.get('/api/report/'+key).get_json()
            self.assertTrue(result['balanced'],result)
            self.assertAlmostEqual(result['totals']['debit'],result['totals']['credit'])
        trading=self.client.get('/api/report/trading').get_json()
        self.assertAlmostEqual(trading['totals']['gross_profit'],25)
        pl=self.client.get('/api/report/profit-loss').get_json()
        self.assertAlmostEqual(pl['totals']['net_profit'],-50)
        bs=self.client.get('/api/report/balance-sheet').get_json()
        self.assertTrue(bs['totals']['balanced'],bs['totals'])
        self.assertAlmostEqual(bs['totals']['assets'],bs['totals']['liabilities_equity'])
        close=self.client.post('/api/close',json={})
        self.assertEqual(close.status_code,200,close.get_json())
        stages=[r[2] for r in self.client.get('/api/report/closing').get_json()['rows']]
        self.assertIn('Drawings',stages)
        post=self.client.get('/api/report/post-closing').get_json()
        self.assertTrue(post['balanced'],post); self.assertAlmostEqual(post['totals']['debit'],post['totals']['credit'])
        # Printing is wired to the browser print dialog, and the UI exposes the print control.
        ui=self.client.get('/').get_data(as_text=True)
        js_response=self.client.get('/static/app.js'); js=js_response.get_data(as_text=True); js_response.close()
        self.assertIn('id="printReport"',js)
        self.assertIn('window.print()',js)
        self.assertEqual(ui[:15].lower().count('<!doctype html>'),1)

    def test_reopen_preserves_close_journals_and_reclose_allowed(self):
        self.entry('R-1','Owner capital',[self.line('1000',debit=1000),self.line('3000',credit=1000)])
        self.entry('R-2','Service income',[self.line('1000',debit=500),self.line('4000',credit=500)])
        close=self.client.post('/api/close',json={})
        self.assertEqual(close.status_code,200,close.get_json())
        self.assertGreaterEqual(len(close.get_json()['posted']),4)
        self.assertEqual(self.client.post('/api/close',json={}).status_code,400)
        before=self.client.get('/api/report/closing').get_json()['rows']
        self.assertTrue(any(r[2]=='Trading Accounts' for r in before))
        self.assertTrue(any(r[2]=='Trading Result' for r in before))
        self.assertTrue(any(r[2]=='Income Summary' for r in before))
        self.assertTrue(any(r[2]=='Capital Transfer' for r in before))
        stage_totals={}
        for row in before:
            stage_totals.setdefault(row[1],[0,0]); stage_totals[row[1]][0]+=row[5]; stage_totals[row[1]][1]+=row[6]
        for ref,(debit,credit) in stage_totals.items(): self.assertAlmostEqual(debit,credit,msg=ref)
        post=self.client.get('/api/report/post-closing').get_json()
        self.assertTrue(post['balanced']); self.assertTrue(post['closed'])
        names=[r[1] for r in post['rows']]
        self.assertNotIn('Sales Revenue',names); self.assertNotIn('Drawings',names); self.assertNotIn('Income Summary',names)
        reversed_result=self.client.post('/api/reset-closing',json={})
        self.assertEqual(reversed_result.status_code,200,reversed_result.get_json())
        self.assertTrue(reversed_result.get_json()['preserved_originals'])
        after=self.client.get('/api/report/closing').get_json()['rows']
        self.assertGreater(len(after),len(before))
        self.assertTrue(any(row[2]=='Reversal' for row in after))
        self.assertFalse(self.client.get('/api/report/post-closing').get_json()['closed'])
        # Source changes are allowed only after the reversal journals have reopened the books.
        self.assertEqual(self.entry('R-3','More owner capital',[self.line('1000',debit=100),self.line('3000',credit=100)]).status_code,201)

    def test_additive_migration_preserves_existing_closing_records(self):
        legacy_path=os.path.join(self.tmp.name,'legacy.sqlite3')
        old_schema=accounting.SCHEMA.replace("stage TEXT NOT NULL DEFAULT 'legacy', is_reversed INTEGER NOT NULL DEFAULT 0, posted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP","posted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP")
        db=sqlite3.connect(legacy_path); db.executescript(old_schema)
        db.execute('INSERT INTO business(id,name) VALUES(1,?)',('Preserved Business',))
        cur=db.execute('INSERT INTO entries(reference,entry_date,description,entry_type) VALUES(?,?,?,?)',('OLD-CLOSE','2026-03-31','Existing close','closing'))
        db.execute('INSERT INTO closing_entries(entry_id,closing_date) VALUES(?,?)',(cur.lastrowid,'2026-03-31'))
        db.commit(); db.close()
        previous=accounting.DB_PATH; accounting.DB_PATH=legacy_path
        try:
            accounting.init_db()
            db=sqlite3.connect(legacy_path)
            self.assertEqual(db.execute('SELECT count(*) FROM entries').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT reference FROM entries').fetchone()[0],'OLD-CLOSE')
            columns={r[1] for r in db.execute('PRAGMA table_info(closing_entries)')}
            self.assertIn('stage',columns); self.assertIn('is_reversed',columns)
            self.assertEqual(db.execute('SELECT stage,is_reversed FROM closing_entries').fetchone(),('legacy',0))
            self.assertEqual(db.execute('SELECT name FROM business').fetchone()[0],'Preserved Business')
            db.close()
        finally: accounting.DB_PATH=previous

    def test_rejects_duplicate_reference_and_negative_amount(self):
        first=self.entry('DUP-1','First',[self.line('1000',debit=10),self.line('3000',credit=10)])
        self.assertEqual(first.status_code,201)
        dup=self.entry('DUP-1','Duplicate',[self.line('1000',debit=10),self.line('3000',credit=10)])
        self.assertEqual(dup.status_code,400)
        neg=self.entry('NEG-1','Negative',[self.line('1000',debit=-1),self.line('3000',credit=1)])
        self.assertEqual(neg.status_code,400)

if __name__=='__main__': unittest.main(verbosity=2)
