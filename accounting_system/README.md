# Development of a Computerized Accounting System

A local, single-user accounting-cycle application built with **Python Flask, SQLite, HTML, CSS and JavaScript**. It records double-entry journals and calculates ledger balances and reports from posted journal lines. PDF export is generated locally with ReportLab. Charts use a local copy of Chart.js; icons use locally bundled Font Awesome. No paid API or cloud service is used.

> **Important source-data note:** the student's original 24 practical transactions and the instructor's adjustment figures were not attached to the request. This project does **not** invent or silently substitute them. Enter the actual transactions in the UI or import them from CSV. The separate `DEMONSTRATION_DATA.csv` is clearly marked, contains only two demonstration entries, and is never loaded automatically.

## Features

- Business profile, contact/location, editable period (default **1 January 2026–31 March 2026**) and optional date-range override.
- Seeded, editable-by-extension chart of accounts with financial-statement mappings and account normal sides.
- Manual journal entry and opening-balance entry; multiple debit/credit lines; edit/delete transactions; validation and unique references.
- CSV import groups lines into journal entries by `reference`, rejects duplicate references, validates account codes, dates and balancing, and reports skipped-entry reasons.
- General journal, individual account ledger with running balance, unadjusted and adjusted trial balances.
- Ten adjustment types, no invented amounts. Each adjustment posts to the same general journal/ledger.
- Trading account, profit and loss account, balance sheet, closing journals and post-closing trial balance, generated dynamically from posted journal lines.
- Print-friendly reports and downloadable PDF reports, business header and reporting period.
- Dashboard figures and four charts derived from database balances.
- SQLite transactions and foreign keys; a closed period locks source-entry changes. Explicit reopening posts reversing journals and retains the original closings for audit; the period can then be closed again.
- Automated validation and accounting-cycle tests.

## Requirements

- Windows 10/11
- Python 3.10 or newer (Python 3.11+ recommended)
- VS Code (optional, for editing)
- No database server, paid service or API key

## Windows installation and run

1. Extract this project folder and open it in VS Code (or Command Prompt).
2. Open a terminal in the folder containing `app.py`.
3. Create and activate a virtual environment:

   ```bat
   py -m venv .venv
   .venv\Scripts\activate
   ```

4. Install the free Python dependencies:

   ```bat
   python -m pip install -r requirements.txt
   ```

5. Initialize the SQLite database and default chart of accounts:

   ```bat
   python init_db.py
   ```

6. Start the application:

   ```bat
   python app.py
   ```

7. Open **http://127.0.0.1:5000** in a browser. Keep the terminal window open while using the app.

The database is created as `accounting.sqlite3` beside `app.py`. Back it up by copying that file while the application is stopped. The first launch initializes a blank book and a standard chart of accounts; no sample transactions are seeded.

## Enter your actual practical transactions

### Manual entry

- Set up the business under **Business Information**.
- If your practical includes opening balances, choose **Opening balance** in Transaction Entry and enter the balancing account line(s) as your source records require.
- Enter each original business transaction with its actual date, description and account lines. A journal entry may have multiple debit and credit lines but must balance to the cent.
- The application assigns a reference when one is omitted. Keep each practical transaction as one entry.

### CSV import

Download the blank `static/transactions_template.csv` from **Settings & Import**. It expects these headers:

```text
date,description,account_code,debit,credit,reference
```

Use one CSV row per account line. Put the same `reference`, date and description on every line belonging to a journal entry. Use account codes from the Chart of Accounts. Amounts are non-negative decimal amounts; use `0` on the unused debit/credit side. Save as UTF-8 CSV. The import process validates each grouped entry and skips duplicate references.

A separate `DEMONSTRATION_DATA.csv` may be used only for a clearly isolated demonstration. Do not import it into the assignment book unless your instructor specifically requests demonstration records. It is not the student's 24-transaction set.

## Adjustments and accounting conventions

- Enter **only the actual adjustment amounts supplied by the instructor**. Each adjustment must be an equal debit and credit.
- Select the appropriate accounts according to your course's chart and the actual transaction. For a conventional closing-stock adjustment, debit **Inventory / Closing Stock (1200)** and credit **Closing Stock Adjustment (4120)**. The special credit account is mapped into trading profit and is excluded from a second “other income” count. Do not credit Purchases as well unless your course's source entry requires that treatment.
- Common mappings are available for outstanding expenses, outstanding income, prepaid expenses, income received in advance, depreciation, bad debts, doubtful-debt provision and interest on capital/drawings. The app does not guess the instructor's amount or debit/credit account choice.
- Account mappings used by the statements: `sales`, `sales_returns`, `purchases`, `purchase_returns`, `opening_stock`, `direct_expense`, `closing_stock`, `closing_stock_offset`, `other_income`, `indirect_expense`, cash, receivables, liabilities and capital. Add custom accounts in Chart of Accounts and choose the correct category/normal side. Correct mapping is essential for financial statement presentation.
- The application derives balances as debit minus credit for debit-normal accounts and credit minus debit for credit-normal accounts. Asset, expense and drawings increases are debits; liability, capital and revenue increases are credits.
- The standard balance-sheet equity presentation is capital + current-period net profit (or minus net loss) − drawings. It uses current ledger balances and the adjusted income statement.
- Closing Entries posts a sequence of balanced period-end journals: trading-related revenue/expense accounts close to Trading Account; the gross result transfers to Profit and Loss Account; other revenue/expense accounts close to Profit and Loss; the P&L result transfers to Income Summary; Income Summary transfers net profit/loss to Capital; Drawings close to Capital. Permanent accounts are not closed. A duplicate close is blocked. Source entries are locked while closed. Explicit reopening posts equal-and-opposite reversal journals and marks the original closing records reversed; originals are never deleted.

## Reports and export

The Reports area links to General Journal, Ledger Accounts, Trial Balance, Adjusted Trial Balance, Trading Account, Profit and Loss Account, Balance Sheet, Closing Entries and Post-Closing Trial Balance. Each report has a print action and PDF download. A report will show no activity until journal entries are posted.

## Tests

Run all automated tests from this folder:

```bat
.venv\Scripts\activate
python -m unittest discover -s tests -v
```

The six-test suite uses temporary SQLite databases and clearly separate demonstration entries. It checks an additive migration with existing close data, all 10 adjustment types, balanced/unbalanced journals, duplicate references, date validation, CSV import, General Journal and Ledger reports, Trial Balance and Adjusted Trial Balance agreement, Trading and Profit & Loss calculations, the Balance Sheet equation, staged closing, permanent-only Post-Closing Trial Balance, safe reversal/reclose, and PDF generation for all nine reports. The print handler is also verified in the UI and in a browser check. These tests do not replace or claim to test the student's missing 24 original transactions; enter those records and verify the resulting books against your instructor's source material.

## Project structure

```text
accounting_system/
├── app.py                         Flask API, SQLite schema and accounting engine
├── init_db.py                     Initialize local DB and default accounts
├── requirements.txt               Free Python dependencies
├── accounting.sqlite3             Initialized local SQLite file; contains no practical transactions
├── templates/index.html           Responsive application shell
├── static/app.js                  Vanilla JavaScript interface and charts
├── static/styles.css              Responsive navy/white interface
├── static/vendor/                 Local Chart.js, Font Awesome and fonts
├── static/transactions_template.csv
├── DEMONSTRATION_DATA.csv         Optional, explicitly separate demonstration data
├── COMPLETION_REPORT.md           Requirement-by-requirement verification report
└── tests/test_accounting.py       Local accounting-cycle tests
```

## Data model

The SQLite schema includes business information, accounting periods, chart of accounts, journal entries, journal entry lines, adjustment metadata and closing-entry metadata. The `transactions` view filters normal/opening entries and the `journal_entries` view exposes the shared entry register. Ledger balances and report totals are **calculated dynamically from journal lines**; they are not manually stored as the source of truth.
