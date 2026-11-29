import streamlit as st
import pandas as pd
import sqlite3
from datetime import date

# ---------------- DATABASE ----------------

DB = "accounting_data.db"

def connect():
    return sqlite3.connect(DB)

def setup():
    con = connect()
    cur = con.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entry_date TEXT,
            description TEXT,
            debit_account TEXT,
            credit_account TEXT,
            amount REAL,
            entry_type TEXT
        )
    """)
    con.commit()
    con.close()

setup()

# ---------------- ACCOUNTS ----------------

ACCOUNTS = {
    "Cash": "Asset",
    "Bank": "Asset",
    "Accounts Receivable": "Asset",
    "Inventory": "Asset",
    "Supplies": "Asset",
    "Prepaid Expenses": "Asset",
    "Equipment": "Asset",
    "Accumulated Depreciation": "Contra Asset",

    "Accounts Payable": "Liability",
    "Salaries Payable": "Liability",
    "Unearned Revenue": "Liability",

    "Owner's Capital": "Equity",
    "Owner's Drawings": "Drawings",

    "Sales Revenue": "Revenue",
    "Service Revenue": "Revenue",
    "Interest Income": "Revenue",

    "Rent Expense": "Expense",
    "Salaries Expense": "Expense",
    "Utilities Expense": "Expense",
    "Supplies Expense": "Expense",
    "Depreciation Expense": "Expense",
    "Other Expense": "Expense",
    "Insurance Expense": "Expense",
    "Interest Expense": "Expense"
}

# ---------------- SAMPLE TRANSACTIONS ----------------

SAMPLE_DATA = [
    ("2026-01-01", "Owner invested cash", "Cash", "Owner's Capital", 100000),
    ("2026-01-03", "Purchased goods for cash", "Inventory", "Cash", 15000),
    ("2026-01-04", "Purchased goods on credit", "Inventory", "Accounts Payable", 10000),
    ("2026-01-05", "Cash sales", "Cash", "Sales Revenue", 12000),
    ("2026-01-06", "Sold goods on credit", "Accounts Receivable", "Sales Revenue", 8000),
    ("2026-01-07", "Paid shop rent", "Rent Expense", "Cash", 5000),
    ("2026-01-08", "Paid salaries", "Salaries Expense", "Cash", 4000),
    ("2026-01-09", "Purchased supplies", "Supplies", "Bank", 2000),
    ("2026-01-10", "Received cash from customer", "Cash", "Accounts Receivable", 3000),
    ("2026-01-12", "Paid electricity bill", "Utilities Expense", "Cash", 1500),
    ("2026-01-13", "Owner withdrew cash", "Owner's Drawings", "Cash", 2000),
    ("2026-01-14", "Earned service revenue", "Cash", "Service Revenue", 6000),
    ("2026-01-15", "Purchased computer equipment", "Equipment", "Cash", 12000),
    ("2026-01-16", "Paid insurance in advance", "Prepaid Expenses", "Cash", 3000),
    ("2026-01-17", "Received advance from customer", "Cash", "Unearned Revenue", 5000),
    ("2026-01-18", "Paid transportation expense", "Other Expense", "Cash", 1000),
    ("2026-01-19", "Received interest income", "Cash", "Interest Income", 500),
    ("2026-01-20", "Paid internet bill", "Utilities Expense", "Cash", 1000),
    ("2026-01-21", "Purchased supplies on credit", "Supplies", "Accounts Payable", 1500),
    ("2026-01-22", "Paid salaries", "Salaries Expense", "Cash", 3000),
    ("2026-01-23", "Received cash from customer", "Cash", "Accounts Receivable", 2000),
    ("2026-01-24", "Paid miscellaneous expense", "Other Expense", "Cash", 1000),
    ("2026-01-25", "Paid outstanding rent", "Rent Expense", "Cash", 500),
    ("2026-01-26", "Purchased furniture for cash", "Equipment", "Cash", 20000)
]

def load_samples():
    con = connect()
    cur = con.cursor()
    cur.execute("SELECT COUNT(*) FROM entries")
    count = cur.fetchone()[0]

    if count == 0:
        for row in SAMPLE_DATA:
            cur.execute("""
                INSERT INTO entries
                (entry_date, description, debit_account,
                 credit_account, amount, entry_type)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (*row, "Normal"))
        con.commit()

    con.close()
    return count == 0

# ---------------- DATA FUNCTIONS ----------------

def load_entries():
    con = connect()
    df = pd.read_sql_query(
        "SELECT * FROM entries ORDER BY entry_date, id",
        con
    )
    con.close()
    return df

def add_entry(d, desc, debit, credit, amount, kind):
    con = connect()
    cur = con.cursor()
    cur.execute("""
        INSERT INTO entries
        (entry_date, description, debit_account,
         credit_account, amount, entry_type)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (str(d), desc, debit, credit, amount, kind))
    con.commit()
    con.close()

def delete_entry(entry_id):
    con = connect()
    cur = con.cursor()
    cur.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
    con.commit()
    con.close()

# ---------------- JOURNAL ----------------

def make_journal(df):
    rows = []

    for _, r in df.iterrows():
        rows.append({
            "Date": r["entry_date"],
            "Description": r["description"],
            "Account": r["debit_account"],
            "Debit": r["amount"],
            "Credit": 0,
            "Type": r["entry_type"]
        })

        rows.append({
            "Date": r["entry_date"],
            "Description": r["description"],
            "Account": r["credit_account"],
            "Debit": 0,
            "Credit": r["amount"],
            "Type": r["entry_type"]
        })

    return pd.DataFrame(rows)

# ---------------- TRIAL BALANCE ----------------

def make_trial_balance(journal):
    if journal.empty:
        return pd.DataFrame(
            columns=["Account", "Type", "Debit", "Credit"]
        )

    result = journal.groupby("Account").agg(
        Debit=("Debit", "sum"),
        Credit=("Credit", "sum")
    ).reset_index()

    result["Type"] = result["Account"].map(ACCOUNTS).fillna("Other")

    # Net debit-credit balance
    net = result["Debit"] - result["Credit"]

    result["Debit"] = net.clip(lower=0)
    result["Credit"] = (-net).clip(lower=0)

    result = result[
        ["Account", "Type", "Debit", "Credit"]
    ]

    return result[result["Debit"] + result["Credit"] > 0]

# ---------------- APP DESIGN ----------------

st.set_page_config(
    page_title="Computerized Accounting System",
    page_icon="📊",
    layout="wide"
)

st.title("📊 Computerized Accounting System")
st.caption("Financial Accounting Project | Journal • Ledger • Trial Balance • Statements")

df = load_entries()

# ---------------- SIDEBAR ----------------

st.sidebar.title("Navigation")

page = st.sidebar.radio(
    "Select Page",
    [
        "Dashboard",
        "Transaction Entry",
        "General Journal",
        "Ledger Accounts",
        "Trial Balance",
        "Adjusting Entries",
        "Financial Statements",
        "Manage Records"
    ]
)

# ---------------- DASHBOARD ----------------

if page == "Dashboard":

    st.header("Project Dashboard")

    total_transactions = len(df)
    total_adjustments = (
        len(df[df["entry_type"] == "Adjustment"])
        if not df.empty else 0
    )

    journal = make_journal(df)
    tb = make_trial_balance(journal)

    total_debit = journal["Debit"].sum() if not journal.empty else 0
    total_credit = journal["Credit"].sum() if not journal.empty else 0

    c1, c2, c3, c4 = st.columns(4)

    c1.metric("Total Transactions", total_transactions)
    c2.metric("Adjustments", total_adjustments)
    c3.metric("Total Debit", f"Rs. {total_debit:,.2f}")
    c4.metric("Total Credit", f"Rs. {total_credit:,.2f}")

    st.subheader("Project Information")
    st.write("Business: My Business")
    st.write("Accounting Period: 2026")

    if total_debit == total_credit:
        st.success("Debit and Credit are Equal.")
    else:
        st.error("Debit and Credit are not Equal.")

    st.subheader("Recent Transactions")
    st.dataframe(df.tail(5), use_container_width=True)

# ---------------- TRANSACTION ENTRY ----------------

elif page == "Transaction Entry":

    st.header("Add New Transaction")

    with st.form("transaction_form"):

        d = st.date_input("Date", date.today())

        desc = st.text_input("Description")

        debit = st.selectbox(
            "Debit Account",
            list(ACCOUNTS.keys())
        )

        credit = st.selectbox(
            "Credit Account",
            list(ACCOUNTS.keys())
        )

        amount = st.number_input(
            "Amount (Rs.)",
            min_value=0.01,
            step=100.0
        )

        kind = st.selectbox(
            "Transaction Type",
            ["Normal", "Adjustment"]
        )

        submit = st.form_submit_button("Save Transaction")

        if submit:
            if not desc.strip():
                st.error("Please enter a description.")
            elif debit == credit:
                st.error("Debit and Credit accounts must be different.")
            elif amount <= 0:
                st.error("Amount must be greater than zero.")
            else:
                add_entry(d, desc, debit, credit, amount, kind)
                st.success("Transaction saved successfully!")
                st.rerun()

# ---------------- GENERAL JOURNAL ----------------

elif page == "General Journal":

    st.header("General Journal")

    journal = make_journal(df)

    if journal.empty:
        st.info("No transactions available.")
    else:
        st.dataframe(journal, use_container_width=True)

        st.write("Total Debit:", f"Rs. {journal['Debit'].sum():,.2f}")
        st.write("Total Credit:", f"Rs. {journal['Credit'].sum():,.2f}")

# ---------------- LEDGER ----------------

elif page == "Ledger Accounts":

    st.header("Ledger Accounts")

    journal = make_journal(df)

    if not journal.empty:
        account = st.selectbox(
            "Select Account",
            sorted(journal["Account"].unique())
        )

        ledger = journal[journal["Account"] == account].copy()

        ledger["Balance"] = (
            ledger["Debit"] - ledger["Credit"]
        ).cumsum()

        st.subheader(account)
        st.dataframe(
            ledger[[
                "Date", "Description", "Debit",
                "Credit", "Balance"
            ]],
            use_container_width=True
        )
    else:
        st.info("No transactions available.")

# ---------------- TRIAL BALANCE ----------------

elif page == "Trial Balance":

    st.header("Trial Balance")

    journal = make_journal(df)
    tb = make_trial_balance(journal)

    if tb.empty:
        st.info("No transactions available.")
    else:
        st.dataframe(tb, use_container_width=True)

        total_debit = tb["Debit"].sum()
        total_credit = tb["Credit"].sum()
        difference = total_debit - total_credit

        c1, c2, c3 = st.columns(3)

        c1.metric("Total Debit", f"Rs. {total_debit:,.2f}")
        c2.metric("Total Credit", f"Rs. {total_credit:,.2f}")
        c3.metric("Difference", f"Rs. {abs(difference):,.2f}")

        if abs(difference) < 0.01:
            st.success("Trial Balance is Balanced!")
        else:
            st.error("Trial Balance is not Balanced. Please check entries.")

# ---------------- ADJUSTING ENTRIES ----------------

elif page == "Adjusting Entries":

    st.header("Adjusting Entries")

    adjustments = df[df["entry_type"] == "Adjustment"]

    if adjustments.empty:
        st.info("No adjusting entries available.")
    else:
        st.dataframe(adjustments, use_container_width=True)

    st.write("To add an adjustment, use Transaction Entry and select Adjustment.")

# ---------------- FINANCIAL STATEMENTS ----------------

elif page == "Financial Statements":

    st.header("Financial Statements")

    journal = make_journal(df)
    tb = make_trial_balance(journal)

    if tb.empty:
        st.info("No transactions available.")
    else:
        tb = tb.copy()
        tb["Net"] = tb["Debit"] - tb["Credit"]

        revenue = 0
        expenses = 0

        for _, r in tb.iterrows():
            typ = r["Type"]
            if typ == "Revenue":
                revenue += -r["Net"]
            elif typ == "Expense":
                expenses += r["Net"]

        net_income = revenue - expenses

        st.subheader("Income Statement")
        st.write("Total Revenue:", f"Rs. {revenue:,.2f}")
        st.write("Total Expenses:", f"Rs. {expenses:,.2f}")
        st.metric("Net Income", f"Rs. {net_income:,.2f}")

        st.subheader("Balance Sheet")

        assets = 0
        liabilities = 0
        capital = 0
        drawings = 0

        for _, r in tb.iterrows():
            typ = r["Type"]
            net = r["Net"]

            if typ == "Asset":
                assets += net
            elif typ == "Contra Asset":
                assets += net
            elif typ == "Liability":
                liabilities += -net
            elif typ == "Equity":
                capital += -net
            elif typ == "Drawings":
                drawings += net

        equity = capital - drawings + net_income

        st.write("Total Assets:", f"Rs. {assets:,.2f}")
        st.write("Total Liabilities:", f"Rs. {liabilities:,.2f}")
        st.write("Owner's Capital:", f"Rs. {capital:,.2f}")
        st.write("Owner's Drawings:", f"Rs. {drawings:,.2f}")
        st.write("Net Income:", f"Rs. {net_income:,.2f}")
        st.write("Total Equity:", f"Rs. {equity:,.2f}")
        st.write("Liabilities + Equity:", f"Rs. {liabilities + equity:,.2f}")

# ---------------- MANAGE RECORDS ----------------

elif page == "Manage Records":

    st.header("Manage Records")

    if df.empty:
        st.info("No records available.")
    else:
        st.dataframe(df, use_container_width=True)

        st.subheader("Delete Transaction")

        selected_id = st.selectbox(
            "Select Transaction ID",
            df["id"].tolist()
        )

        if st.button("Delete Selected Transaction"):
            delete_entry(selected_id)
            st.success("Transaction deleted successfully.")
            st.rerun()

    st.divider()
    st.subheader("Load 24 Sample Transactions")

    if df.empty:
        if st.button("Load Sample Data"):
            load_samples()
            st.success("24 sample transactions added successfully!")
            st.rerun()
    else:
        st.info("Sample Data can only be loaded when the database is empty.")
