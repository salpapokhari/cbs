import sqlite3
import hashlib
import secrets
import json
import os
import math
from datetime import datetime, date, timedelta
from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

app = FastAPI(title="nEPCBSnp - Complete T24 Grade Banking Platform")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_NAME = os.environ.get("DB_NAME", "nepfosys.db")
ACTIVE_SESSIONS = {}

def today_ad():
    return datetime.now().strftime("%d-%m-%Y")

def now_ad():
    return datetime.now().strftime("%d-%m-%Y %H:%M:%S")

def month_key_ad():
    return datetime.now().strftime("%m-%Y")

BOD_DATE = today_ad()

def parse_ad_date(s: str):
    if not s:
        return None
    s = s.strip()
    for fmt in ("%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None

def days_between(d1: date, d2: date):
    return max(0, (d2 - d1).days)

def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def hash_pw(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

def shorten_name(name: str, max_len: int = 20) -> str:
    if not name:
        return ""
    raw = name.strip()
    words = raw.split()
    if not words:
        return ""
    titled = [w.capitalize() for w in words]
    if len(words) == 1:
        return titled[0][:max_len]
    first = titled[0]
    initials = " ".join(w[0].upper() + "." for w in titled[1:])
    cand = f"{first} {initials}".strip()
    if len(cand) <= max_len:
        return cand
    return f"{first[:max_len - len(initials) - 2]} {initials}"

def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS branches (
            sol_id TEXT PRIMARY KEY,
            branch_name TEXT NOT NULL,
            address TEXT DEFAULT '',
            company TEXT DEFAULT 'NEPAL BANK LTD'
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            password_hash TEXT NOT NULL,
            sol_id TEXT NOT NULL,
            branch_name TEXT NOT NULL,
            role TEXT NOT NULL,
            full_name TEXT DEFAULT '',
            txn_limit REAL DEFAULT 50000.0,
            approval_limit REAL DEFAULT 50000.0,
            status TEXT DEFAULT 'ACTIVE',
            teller_cash REAL DEFAULT 0.0
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            customer_id TEXT PRIMARY KEY,
            customer_no INTEGER UNIQUE,
            name TEXT NOT NULL,
            address TEXT DEFAULT '',
            dob TEXT DEFAULT '',
            citizenship_no TEXT DEFAULT '',
            id_issue_office TEXT DEFAULT '',
            district TEXT DEFAULT '',
            phone TEXT DEFAULT '',
            email TEXT DEFAULT '',
            occupation TEXT DEFAULT '',
            father_name TEXT DEFAULT '',
            mother_name TEXT DEFAULT '',
            sol_id TEXT NOT NULL,
            kyc_status TEXT DEFAULT 'VERIFIED',
            created_by TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS schemes (
            scheme_code TEXT PRIMARY KEY,
            scheme_name TEXT NOT NULL,
            scheme_category TEXT NOT NULL DEFAULT 'SAVINGS',
            fixed_rate REAL DEFAULT 0.0,
            premium REAL DEFAULT 0.0,
            tds_rate REAL DEFAULT 5.0,
            min_balance REAL DEFAULT 0.0,
            status TEXT DEFAULT 'ACTIVE'
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS base_rate_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            month_key TEXT NOT NULL,
            base_rate REAL NOT NULL,
            changed_by TEXT,
            changed_at TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            account_id TEXT PRIMARY KEY,
            customer_id TEXT DEFAULT '',
            customer_no INTEGER DEFAULT 0,
            holder_name TEXT NOT NULL,
            address TEXT DEFAULT '',
            sol_id TEXT NOT NULL,
            scheme_code TEXT NOT NULL,
            seq_no TEXT NOT NULL,
            account_type TEXT NOT NULL DEFAULT 'SAVINGS',
            currency TEXT DEFAULT 'NPR',
            balance REAL NOT NULL DEFAULT 0.0,
            opening_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            interest_rate REAL DEFAULT 0.0,
            category TEXT DEFAULT 'CUSTOMER',
            loan_principal REAL DEFAULT 0.0,
            loan_term_months INTEGER DEFAULT 0,
            maturity_date TEXT DEFAULT '',
            lien_amount REAL DEFAULT 0.0,
            remarks TEXT DEFAULT '',
            last_accrual_date TEXT DEFAULT '',
            accrued_interest REAL DEFAULT 0.0
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tran_id TEXT NOT NULL,
            tran_date TEXT NOT NULL,
            account_id TEXT NOT NULL,
            dr_cr TEXT NOT NULL,
            amount REAL NOT NULL,
            running_bal REAL NOT NULL,
            particulars TEXT NOT NULL,
            remarks TEXT DEFAULT '',
            posted_by TEXT NOT NULL,
            approved_by TEXT DEFAULT 'SYSTEM',
            sol_id TEXT DEFAULT '',
            scheme_code TEXT DEFAULT '',
            currency TEXT DEFAULT 'NPR',
            created_at TEXT DEFAULT ''
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS account_seq (
            sol_id TEXT NOT NULL,
            customer_no INTEGER NOT NULL,
            last_seq INTEGER NOT NULL DEFAULT 9,
            PRIMARY KEY (sol_id, customer_no)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS pending_approvals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,
            payload TEXT NOT NULL,
            requested_by TEXT NOT NULL,
            requested_at TEXT NOT NULL,
            status TEXT DEFAULT 'PENDING',
            reviewed_by TEXT DEFAULT '',
            review_note TEXT DEFAULT ''
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT NOT NULL,
            details TEXT,
            performed_by TEXT,
            performed_at TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS day_status (
            sol_id TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'OPEN',
            last_open TEXT DEFAULT '',
            last_close TEXT DEFAULT ''
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS cheque_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id TEXT NOT NULL,
            leaves INTEGER NOT NULL,
            start_no TEXT DEFAULT '',
            status TEXT DEFAULT 'REQUESTED',
            requested_by TEXT,
            requested_at TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS stop_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id TEXT NOT NULL,
            cheque_no TEXT NOT NULL,
            reason TEXT DEFAULT '',
            status TEXT DEFAULT 'ACTIVE',
            requested_by TEXT,
            requested_at TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS standing_instructions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_account TEXT NOT NULL,
            to_account TEXT NOT NULL,
            amount REAL NOT NULL,
            frequency TEXT NOT NULL,
            next_date TEXT NOT NULL,
            remarks TEXT DEFAULT '',
            status TEXT DEFAULT 'ACTIVE',
            created_by TEXT,
            created_at TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS alerts_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel TEXT DEFAULT 'SMS',
            target TEXT,
            message TEXT,
            status TEXT DEFAULT 'SENT',
            created_at TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS activity_track (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            role TEXT,
            action TEXT,
            target TEXT,
            details TEXT,
            ip TEXT DEFAULT '',
            created_at TEXT
        )
    """)

    # ---- Seed Branches ----
    cur.execute("SELECT COUNT(*) FROM branches")
    if cur.fetchone()[0] == 0:
        cur.executemany("INSERT INTO branches VALUES (?, ?, ?, ?)", [
            ("1001", "KATHMANDU MAIN BRANCH", "Kamaladi, Kathmandu", "NEPAL BANK LTD"),
            ("1002", "THAPATHALI BRANCH", "Thapathali, Kathmandu", "NEPAL BANK LTD"),
        ])

    # ---- Seed Users ----
    cur.execute("SELECT COUNT(*) FROM users")
    if cur.fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO users (user_id, password_hash, sol_id, branch_name, role, full_name, txn_limit, approval_limit, status, teller_cash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', 0)",
            [
                ("OPUSER",   hash_pw("op123"),      "1001", "KATHMANDU MAIN BRANCH", "OPUSER",  "SUPER ADMIN (OP USER)", 999999999, 999999999),
                ("ADMIN",    hash_pw("admin123"),   "1001", "KATHMANDU MAIN BRANCH", "ADMIN",   "BRANCH ADMIN",          500000,    500000),
                ("TELLER01", hash_pw("finacle123"), "1001", "KATHMANDU MAIN BRANCH", "MAKER",   "HEAD TELLER",           50000,     50000),
                ("TELLER02", hash_pw("finacle123"), "1002", "THAPATHALI BRANCH",     "MAKER",   "TELLER THAPATHALI",     50000,     50000),
                ("MANAGER1", hash_pw("admin123"),   "1001", "KATHMANDU MAIN BRANCH", "CHECKER", "BRANCH MANAGER",        500000,    500000),
            ]
        )

    # ---- Seed Base Rate ----
    cur.execute("SELECT COUNT(*) FROM base_rate_history")
    if cur.fetchone()[0] == 0:
        cur.execute("INSERT INTO base_rate_history (month_key, base_rate, changed_by, changed_at) VALUES (?, ?, ?, ?)",
                    (month_key_ad(), 8.50, "SYSTEM", now_ad()))

    # ---- Seed Schemes ----
    cur.execute("SELECT COUNT(*) FROM schemes")
    if cur.fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO schemes VALUES (?, ?, ?, ?, ?, ?, ?, 'ACTIVE')",
            [
                ("5012", "SAVING ACCOUNT",         "SAVINGS",  7.00, 0.0,  5.0, 100.0),
                ("5013", "SALARY ACCOUNT",         "SAVINGS",  7.50, 0.0,  5.0, 0.0),
                ("5014", "SAVING PREMIUM ACCOUNT", "SAVINGS",  8.25, 0.0,  5.0, 1000.0),
                ("5020", "CURRENT ACCOUNT",        "CURRENT",  0.00, 0.0, 15.0, 5000.0),
                ("7001", "HOME LOAN",              "LOAN",     0.00, 2.0, 15.0, 0.0),
                ("7002", "MORTGAGE LOAN",          "LOAN",     0.00, 3.0, 15.0, 0.0),
                ("7003", "AUTO LOAN",              "LOAN",     0.00, 2.5, 15.0, 0.0),
                ("7004", "PERSONAL LOAN",          "LOAN",     0.00, 4.0, 15.0, 0.0),
                ("8001", "FIXED DEPOSIT",          "FD",       0.00, 0.0,  5.0, 0.0),
                ("9999", "CASH VAULT (INTERNAL)",  "INTERNAL", 0.00, 0.0,  0.0, 0.0),
                ("8888", "RECONCILIATION",         "INTERNAL", 0.00, 0.0,  0.0, 0.0),
                ("7777", "NRB ACCOUNT",            "INTERNAL", 0.00, 0.0,  0.0, 0.0),
                ("6666", "TDS PAYABLE",            "INTERNAL", 0.00, 0.0,  0.0, 0.0),
            ]
        )

    cur.execute("SELECT COUNT(*) FROM day_status")
    if cur.fetchone()[0] == 0:
        cur.executemany("INSERT INTO day_status VALUES (?, 'OPEN', ?, '')", [("1001", now_ad()), ("1002", now_ad())])

    # ---- Seed Customers (IDs start with '1', 6 digits) ----
    cur.execute("SELECT COUNT(*) FROM customers")
    if cur.fetchone()[0] == 0:
        custs = [
            ("100001", 100001, "RAJU KHATRY",       "KATHMANDU, NEPAL", "12-04-1988", "27-01-0088888", "DISTRICT ADMIN KTM", "KATHMANDU", "9841000001", "raju@mail.com", "SERVICE", "RAM KHATRY", "SITA KHATRY", "1001"),
            ("100002", 100002, "SADHANA PATHAK",    "LALITPUR, NEPAL",  "05-09-1992", "27-01-0077777", "DISTRICT ADMIN LALITPUR", "LALITPUR", "9841000002", "sadhana@mail.com", "TEACHER", "HARI PATHAK", "GITA PATHAK", "1001"),
            ("100003", 100003, "SHREEANSH NIRAULA", "BHAKTAPUR, NEPAL", "20-02-1985", "27-01-0066666", "DISTRICT ADMIN BHAKTAPUR", "BHAKTAPUR", "9841000003", "shreeansh@mail.com", "BUSINESS", "KRISHNA NIRAULA", "RADHA NIRAULA", "1001"),
            ("100004", 100004, "UNNATI NIRAULA",    "THAPATHALI, KTM",  "15-11-1990", "27-01-0055555", "DISTRICT ADMIN KTM", "KATHMANDU", "9841000004", "unnati@mail.com", "ENGINEER", "MOHAN NIRAULA", "LAXMI NIRAULA", "1002"),
        ]
        for c in custs:
            cur.execute("""
                INSERT INTO customers (customer_id, customer_no, name, address, dob, citizenship_no, id_issue_office, district, phone, email, occupation, father_name, mother_name, sol_id, kyc_status, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'VERIFIED', 'SYSTEM', ?)
            """, (c[0], c[1], c[2], c[3], c[4], c[5], c[6], c[7], c[8], c[9], c[10], c[11], c[12], c[13], now_ad()))

    # ---- Seed Accounts with NEW Opening Balance Rules ----
    # NRB CREDIT = 100,000,000 | CASH IN VAULT DEBIT = 1,000,000 | Others = 0
    cur.execute("SELECT COUNT(*) FROM accounts")
    if cur.fetchone()[0] == 0:
        # Internal accounts
        internal = [
            # SOL 1001 NPR
            ("10019999990010", "INTERNAL", 0, "KATHMANDU MAIN CASH VAULT (NPR)", "KATHMANDU MAIN VAULT, NEPAL", "1001", "9999", "0010", "CASH", "NPR", 1000000.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", "", 0),
            ("10019999990011", "INTERNAL", 0, "RECONCILIATION ACCOUNT", "HEAD OFFICE, KATHMANDU", "1001", "8888", "0010", "RECON", "NPR", 0.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", "", 0),
            ("10019999990012", "INTERNAL", 0, "NRB ACCOUNT", "NEPAL RASTRA BANK, KATHMANDU", "1001", "7777", "0010", "NRB", "NPR", 100000000.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", "", 0),
            ("10019999990013", "INTERNAL", 0, "TDS PAYABLE ACCOUNT", "HEAD OFFICE, KATHMANDU", "1001", "6666", "0010", "TDS", "NPR", 0.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", "", 0),
            # SOL 1001 USD vault (for USD customer accounts)
            ("10019999990110", "INTERNAL", 0, "KATHMANDU MAIN CASH VAULT (USD)", "KATHMANDU MAIN VAULT, NEPAL", "1001", "9999", "0110", "CASH", "USD", 100000.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", "", 0),
            # SOL 1002 NPR
            ("10029999990010", "INTERNAL", 0, "THAPATHALI CASH VAULT (NPR)", "THAPATHALI, KATHMANDU", "1002", "9999", "0010", "CASH", "NPR", 1000000.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", "", 0),
            ("10029999990012", "INTERNAL", 0, "THAPATHALI NRB ACCOUNT", "NEPAL RASTRA BANK, KATHMANDU", "1002", "7777", "0010", "NRB", "NPR", 100000000.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", "", 0),
        ]
        cur.executemany("""
            INSERT INTO accounts (account_id, customer_id, customer_no, holder_name, address, sol_id, scheme_code, seq_no, account_type, currency, balance, opening_date, status, interest_rate, category, loan_principal, loan_term_months, maturity_date, lien_amount, remarks, last_accrual_date, accrued_interest)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, internal)

        # Customer accounts (all 0 balance as requested)
        customer_accounts = [
            ("10011000010010", "100001", 100001, "RAJU KHATRY", "KATHMANDU, NEPAL", "1001", "5012", "0010", "SAVINGS", "NPR", 0.00, BOD_DATE, "ACTIVE", 7.0, "CUSTOMER", 0, 0, "", 0, "", BOD_DATE, 0),
            ("10011000020010", "100002", 100002, "SADHANA PATHAK", "LALITPUR, NEPAL", "1001", "5013", "0010", "SAVINGS", "NPR", 0.00, BOD_DATE, "ACTIVE", 7.5, "CUSTOMER", 0, 0, "", 0, "", BOD_DATE, 0),
            ("10011000030010", "100003", 100003, "SHREEANSH NIRAULA", "BHAKTAPUR, NEPAL", "1001", "5014", "0010", "SAVINGS", "NPR", 0.00, BOD_DATE, "ACTIVE", 8.25, "CUSTOMER", 0, 0, "", 0, "", BOD_DATE, 0),
            ("10021000040010", "100004", 100004, "UNNATI NIRAULA", "THAPATHALI, KTM", "1002", "5012", "0010", "SAVINGS", "NPR", 0.00, BOD_DATE, "ACTIVE", 7.0, "CUSTOMER", 0, 0, "", 0, "", BOD_DATE, 0),
            # RAJU's loan account with 0 balance (they'll deposit then repay)
            ("10011000010011", "100001", 100001, "RAJU KHATRY", "KATHMANDU, NEPAL", "1001", "7001", "0011", "LOAN", "NPR", 0.00, BOD_DATE, "ACTIVE", 10.5, "CUSTOMER", 500000.0, 60, "", 0, "", BOD_DATE, 0),
            # USD account for RAJU
            ("10011000010110", "100001", 100001, "RAJU KHATRY", "KATHMANDU, NEPAL", "1001", "5012", "0110", "SAVINGS", "USD", 0.00, BOD_DATE, "ACTIVE", 2.5, "CUSTOMER", 0, 0, "", 0, "", BOD_DATE, 0),
        ]
        cur.executemany("""
            INSERT INTO accounts (account_id, customer_id, customer_no, holder_name, address, sol_id, scheme_code, seq_no, account_type, currency, balance, opening_date, status, interest_rate, category, loan_principal, loan_term_months, maturity_date, lien_amount, remarks, last_accrual_date, accrued_interest)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, customer_accounts)

        for sol, cno, seq in [("1001", 100001, 110), ("1001", 100002, 10), ("1001", 100003, 10), ("1002", 100004, 10)]:
            cur.execute("INSERT INTO account_seq (sol_id, customer_no, last_seq) VALUES (?, ?, ?)", (sol, cno, seq))
        for sol in ["1001", "1002"]:
            cur.execute("INSERT INTO account_seq (sol_id, customer_no, last_seq) VALUES (?, 0, 112)", (sol,))

        initial_ledger = [
            ("S1001", BOD_DATE, "10019999990010", "DR", 1000000.00, 1000000.00, "CASH IN VAULT OPENING (DEBIT)", "", "SYSTEM", "SYSTEM", "1001", "9999", "NPR", now_ad()),
            ("S1002", BOD_DATE, "10019999990012", "CR", 100000000.00, 100000000.00, "NRB ACCOUNT OPENING (CREDIT)", "", "SYSTEM", "SYSTEM", "1001", "7777", "NPR", now_ad()),
            ("S1003", BOD_DATE, "10019999990110", "DR", 100000.00, 100000.00, "USD CASH VAULT OPENING", "", "SYSTEM", "SYSTEM", "1001", "9999", "USD", now_ad()),
            ("S1004", BOD_DATE, "10029999990010", "DR", 1000000.00, 1000000.00, "CASH IN VAULT OPENING (DEBIT)", "", "SYSTEM", "SYSTEM", "1002", "9999", "NPR", now_ad()),
            ("S1005", BOD_DATE, "10029999990012", "CR", 100000000.00, 100000000.00, "NRB ACCOUNT OPENING (CREDIT)", "", "SYSTEM", "SYSTEM", "1002", "7777", "NPR", now_ad()),
        ]
        cur.executemany("""
            INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, initial_ledger)

    conn.commit()
    conn.close()

init_db()


# ---------- Models ----------

class LoginRequest(BaseModel):
    user_id: str
    password: str

class CustomerCreateRequest(BaseModel):
    name: str
    address: str = ""
    dob: str = ""
    citizenship_no: str = ""
    id_issue_office: str = ""
    district: str = ""
    phone: str = ""
    email: str = ""
    occupation: str = ""
    father_name: str = ""
    mother_name: str = ""
    sol_id: str = "1001"

class SchemeCreateRequest(BaseModel):
    scheme_code: str
    scheme_name: str
    scheme_category: str = "SAVINGS"
    fixed_rate: float = 7.0
    premium: float = 0.0
    tds_rate: float = 5.0
    min_balance: float = 0.0

class BaseRateChangeRequest(BaseModel):
    base_rate: float
    month_key: str = ""

class OpenAccountRequest(BaseModel):
    customer_id: str
    sol_id: str
    scheme_code: str
    account_type: str = "SAVINGS"
    currency: str = "NPR"
    loan_principal: float = 0.0
    loan_term_months: int = 0

class FDAccountRequest(BaseModel):
    customer_id: str
    sol_id: str
    principal: float
    tenure_months: int
    interest_rate: float

class TransactionRequest(BaseModel):
    dr_acc: str
    cr_acc: str
    amount: float
    remarks: str
    particulars: str = ""

class DepositWithdrawRequest(BaseModel):
    account_id: str
    amount: float
    remarks: str
    particulars: str = ""

class EditAccountRequest(BaseModel):
    account_id: str
    holder_name: str = None
    address: str = None
    status: str = None
    lien_amount: float = None

class EditSchemeRequest(BaseModel):
    scheme_code: str
    scheme_name: str = None
    fixed_rate: float = None
    premium: float = None
    tds_rate: float = None
    status: str = None

class CloseAccountRequest(BaseModel):
    account_id: str
    reason: str = ""

class LoanPayoffRequest(BaseModel):
    account_id: str
    source_account: str
    remarks: str = ""

class LoanRepayRequest(BaseModel):
    account_id: str
    amount: float
    remarks: str

class CreateBranchRequest(BaseModel):
    sol_id: str
    branch_name: str
    address: str = ""
    company: str = "NEPAL BANK LTD"

class UpdateBranchRequest(BaseModel):
    original_sol_id: str
    sol_id: str = None
    branch_name: str = None
    address: str = None
    company: str = None

class CreateUserRequest(BaseModel):
    user_id: str
    password: str
    sol_id: str
    role: str
    full_name: str = ""
    txn_limit: float = 50000.0
    approval_limit: float = 50000.0
    status: str = "ACTIVE"

class ChangePasswordRequest(BaseModel):
    target_user: str
    new_password: str

class SelfChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str

class UpdateUserRequest(BaseModel):
    target_user: str
    full_name: str = None
    sol_id: str = None
    branch_name: str = None
    role: str = None
    txn_limit: float = None
    approval_limit: float = None
    status: str = None

class UpdateOpeningBalanceRequest(BaseModel):
    account_id: str
    new_balance: float

class DeleteAccountRequest(BaseModel):
    account_id: str

class ApprovalActionRequest(BaseModel):
    approval_id: int
    action: str
    note: str = ""

class PostInterestRequest(BaseModel):
    quarter_month: str

class StatementRangeRequest(BaseModel):
    account_id: str
    from_date: str = ""
    to_date: str = ""

class BalanceCertificateRequest(BaseModel):
    account_id: str
    currency: str = "NPR"
    exchange_rate: float = 1.0

class ChequePrintRequest(BaseModel):
    account_id: str
    payee: str
    amount: float
    amount_words: str = ""
    cheque_no: str = ""
    cheque_date: str = ""
    bearer: bool = False

class ChequeRequestModel(BaseModel):
    account_id: str
    leaves: int
    start_no: str = ""

class StopPaymentModel(BaseModel):
    account_id: str
    cheque_no: str
    reason: str = ""

class StandingInstructionModel(BaseModel):
    from_account: str
    to_account: str
    amount: float
    frequency: str
    next_date: str
    remarks: str = ""

class DailyReportRequest(BaseModel):
    user_id: str = ""
    sol_id: str = ""
    date_str: str = ""


def verify_token(authorization: str = Header(None)):
    if not authorization or authorization not in ACTIVE_SESSIONS:
        raise HTTPException(status_code=401, detail="SESSION EXPIRED OR UNAUTHORIZED.")
    return ACTIVE_SESSIONS[authorization]

def require_roles(session, allowed_roles):
    if session["role"] not in allowed_roles:
        raise HTTPException(status_code=403, detail=f"ACCESS DENIED. REQUIRED ROLE: {', '.join(allowed_roles)}.")

def next_tran_id(cur):
    cur.execute("SELECT COUNT(*) FROM ledger")
    return f"S{5000 + cur.fetchone()[0]}"

def next_account_number(cur, sol_id: str, customer_no: int):
    cur.execute("SELECT last_seq FROM account_seq WHERE sol_id = ? AND customer_no = ?", (sol_id, customer_no))
    row = cur.fetchone()
    if row:
        next_seq = row["last_seq"] + 1
        cur.execute("UPDATE account_seq SET last_seq = ? WHERE sol_id = ? AND customer_no = ?", (next_seq, sol_id, customer_no))
    else:
        next_seq = 10
        cur.execute("INSERT INTO account_seq (sol_id, customer_no, last_seq) VALUES (?, ?, ?)", (sol_id, customer_no, 10))
    seq_str = f"{next_seq:04d}"
    cust_str = f"{customer_no:06d}"
    return f"{sol_id}{cust_str}{seq_str}", seq_str

def next_customer(cur):
    cur.execute("SELECT COALESCE(MAX(customer_no), 100000) as mx FROM customers")
    next_no = (cur.fetchone()["mx"] or 100000) + 1
    return next_no, f"{next_no:06d}"

def current_base_rate(cur):
    cur.execute("SELECT base_rate FROM base_rate_history ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    return round(row["base_rate"], 2) if row else 8.50

def effective_rate(cur, account):
    cur.execute("SELECT * FROM schemes WHERE scheme_code = ?", (account["scheme_code"],))
    sch = cur.fetchone()
    if not sch:
        return round(account["interest_rate"] or 0.0, 2)
    if sch["scheme_category"] == "LOAN":
        return round(current_base_rate(cur) + float(sch["premium"]), 2)
    return round(float(sch["fixed_rate"]), 2)

def queue_pending(cur, ptype, payload_json, requested_by):
    cur.execute("INSERT INTO pending_approvals (type, payload, requested_by, requested_at, status) VALUES (?, ?, ?, ?, 'PENDING')",
                (ptype, payload_json, requested_by, now_ad()))

def log_audit(cur, action, details, performed_by):
    cur.execute("INSERT INTO audit_log (action, details, performed_by, performed_at) VALUES (?, ?, ?, ?)",
                (action, details, performed_by, now_ad()))

def track_activity(cur, user, action, target, details):
    cur.execute("INSERT INTO activity_track (user_id, role, action, target, details, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user["user_id"], user["role"], action, target, details, now_ad()))

def ensure_day_open(cur, sol_id):
    cur.execute("SELECT status FROM day_status WHERE sol_id = ?", (sol_id,))
    row = cur.fetchone()
    if row and row["status"] == "CLOSED":
        raise HTTPException(status_code=400, detail="DAY IS CLOSED. PERFORM DAY OPEN FIRST.")

def needs_approval_for(user):
    return user["role"] not in ("OPUSER",)

def vault_for_currency(cur, sol_id: str, currency: str):
    """Find matching cash vault account for SOL + currency."""
    cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type = 'CASH' AND currency = ? AND status = 'ACTIVE' LIMIT 1", (sol_id, currency))
    v = cur.fetchone()
    if v:
        return v
    # fallback to NPR vault
    cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type = 'CASH' AND status = 'ACTIVE' LIMIT 1", (sol_id,))
    return cur.fetchone()


# ---------- Routes ----------

@app.get("/")
def serve_ui():
    return FileResponse("index.html")

@app.post("/api/login")
def login(req: LoginRequest):
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ? AND password_hash = ? AND status = 'ACTIVE'",
                (req.user_id.upper(), hash_pw(req.password)))
    user = cur.fetchone()
    if not user:
        conn.close()
        raise HTTPException(status_code=401, detail="INVALID USER ID OR PASSWORD.")
    token = secrets.token_hex(16)
    session_data = {
        "user_id": user["user_id"], "sol_id": user["sol_id"], "branch_name": user["branch_name"],
        "role": user["role"], "full_name": user["full_name"], "txn_limit": user["txn_limit"],
        "approval_limit": user["approval_limit"], "bod_date": BOD_DATE
    }
    ACTIVE_SESSIONS[token] = session_data
    track_activity(cur, session_data, "LOGIN", user["user_id"], f"Login from SOL {user['sol_id']}")
    conn.commit(); conn.close()
    return {"token": token, "session": session_data}

@app.post("/api/logout")
def logout(authorization: str = Header(None)):
    if authorization in ACTIVE_SESSIONS:
        sess = ACTIVE_SESSIONS[authorization]
        conn = get_db(); cur = conn.cursor()
        track_activity(cur, sess, "LOGOUT", sess["user_id"], "")
        conn.commit(); conn.close()
        del ACTIVE_SESSIONS[authorization]
    return {"status": "LOGGED OUT"}

@app.post("/api/change-my-password")
def change_my_password(req: SelfChangePasswordRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (user["user_id"],))
    row = cur.fetchone()
    if not row or row["password_hash"] != hash_pw(req.old_password):
        conn.close(); raise HTTPException(status_code=400, detail="OLD PASSWORD INCORRECT.")
    if len(req.new_password) < 4:
        conn.close(); raise HTTPException(status_code=400, detail="PASSWORD MUST BE >= 4 CHARS.")
    cur.execute("UPDATE users SET password_hash = ? WHERE user_id = ?", (hash_pw(req.new_password), user["user_id"]))
    log_audit(cur, "PASSWORD.SELF", user["user_id"], user["user_id"])
    track_activity(cur, user, "PASSWORD.CHANGE", user["user_id"], "Self password change")
    conn.commit(); conn.close()
    return {"message": "YOUR PASSWORD HAS BEEN CHANGED."}

# ---------- CUSTOMERS (Maker/Checker required) ----------

@app.get("/api/customers")
def list_customers(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM customers ORDER BY customer_no")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"customers": rows}

@app.post("/api/customers")
def create_customer(req: CustomerCreateRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="CUSTOMER NAME REQUIRED.")
    conn = get_db(); cur = conn.cursor()
    if needs_approval_for(user):
        cno, cid = next_customer(cur)
        payload = json.dumps({
            "customer_id": cid, "customer_no": cno, "name": req.name.upper(), "address": req.address.upper(),
            "dob": req.dob, "citizenship_no": req.citizenship_no.upper(), "id_issue_office": req.id_issue_office.upper(),
            "district": req.district.upper(), "phone": req.phone, "email": req.email, "occupation": req.occupation.upper(),
            "father_name": req.father_name.upper(), "mother_name": req.mother_name.upper(), "sol_id": req.sol_id
        })
        queue_pending(cur, "CREATE_CUSTOMER", payload, user["user_id"])
        track_activity(cur, user, "CUSTOMER.CREATE.REQUEST", cid, f"Queued for approval: {req.name.upper()}")
        conn.commit(); conn.close()
        return {"message": f"CUSTOMER CREATION FOR {req.name.upper()} QUEUED FOR CHECKER APPROVAL (INAU)."}
    cno, cid = next_customer(cur)
    cur.execute("""
        INSERT INTO customers (customer_id, customer_no, name, address, dob, citizenship_no, id_issue_office, district, phone, email, occupation, father_name, mother_name, sol_id, kyc_status, created_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'VERIFIED', ?, ?)
    """, (cid, cno, req.name.upper(), req.address.upper(), req.dob, req.citizenship_no.upper(), req.id_issue_office.upper(),
          req.district.upper(), req.phone, req.email, req.occupation.upper(), req.father_name.upper(), req.mother_name.upper(),
          req.sol_id, user["user_id"], now_ad()))
    log_audit(cur, "CUSTOMER.CREATE", f"{cid} - {req.name.upper()}", user["user_id"])
    track_activity(cur, user, "CUSTOMER.CREATE", cid, f"{req.name.upper()}")
    conn.commit(); conn.close()
    return {"message": f"CUSTOMER ID {cid} CREATED FOR {req.name.upper()}.", "customer_id": cid}

@app.get("/api/customers/{customer_id}")
def get_customer(customer_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id.upper(),))
    c = cur.fetchone()
    if not c:
        conn.close(); raise HTTPException(status_code=404, detail="CUSTOMER NOT FOUND.")
    cur.execute("SELECT * FROM accounts WHERE customer_id = ? ORDER BY account_id", (customer_id.upper(),))
    accs = [dict(a) for a in cur.fetchall()]
    # Loan past due summary
    past_due_total = 0.0
    for a in accs:
        if a["account_type"] == "LOAN" and a["balance"] > 0:
            # simple past due: if maturity date passed and balance > 0
            md = parse_ad_date(a.get("maturity_date") or "")
            if md and date.today() > md:
                past_due_total += a["balance"]
    conn.close()
    return {"customer": dict(c), "accounts": accs, "past_due_total": round(past_due_total, 2)}

# ---------- SCHEMES & BASE RATE ----------

@app.get("/api/schemes")
def list_schemes(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM schemes ORDER BY scheme_category, scheme_code")
    schemes = [dict(r) for r in cur.fetchall()]
    base = current_base_rate(cur)
    conn.close()
    return {"schemes": schemes, "current_base_rate": base, "month_key": month_key_ad()}

@app.post("/api/schemes")
def create_scheme(req: SchemeCreateRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER"])
    code = req.scheme_code.strip().upper()
    if len(code) != 4:
        raise HTTPException(status_code=400, detail="SCHEME CODE MUST BE 4 CHARACTERS.")
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM schemes WHERE scheme_code = ?", (code,))
    if cur.fetchone():
        conn.close(); raise HTTPException(status_code=400, detail="SCHEME CODE EXISTS.")
    cur.execute("INSERT INTO schemes VALUES (?, ?, ?, ?, ?, ?, ?, 'ACTIVE')",
                (code, req.scheme_name.upper(), req.scheme_category.upper(), req.fixed_rate, req.premium, req.tds_rate, req.min_balance))
    log_audit(cur, "SCHEME.CREATE", f"{code} - {req.scheme_name.upper()}", user["user_id"])
    track_activity(cur, user, "SCHEME.CREATE", code, req.scheme_name.upper())
    conn.commit(); conn.close()
    return {"message": f"SCHEME {code} - {req.scheme_name.upper()} CREATED."}

@app.post("/api/schemes/edit")
def edit_scheme(req: EditSchemeRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM schemes WHERE scheme_code = ?", (req.scheme_code.upper(),))
    if not cur.fetchone():
        conn.close(); raise HTTPException(status_code=404, detail="SCHEME NOT FOUND.")
    updates, params = [], []
    for field, val in [("scheme_name", req.scheme_name), ("fixed_rate", req.fixed_rate), ("premium", req.premium), ("tds_rate", req.tds_rate), ("status", req.status)]:
        if val is not None:
            updates.append(f"{field} = ?")
            params.append(val.upper() if isinstance(val, str) else val)
    if not updates:
        conn.close(); raise HTTPException(status_code=400, detail="NOTHING TO UPDATE.")
    params.append(req.scheme_code.upper())
    cur.execute(f"UPDATE schemes SET {', '.join(updates)} WHERE scheme_code = ?", params)
    log_audit(cur, "SCHEME.EDIT", req.scheme_code.upper(), user["user_id"])
    conn.commit(); conn.close()
    return {"message": f"SCHEME {req.scheme_code.upper()} UPDATED."}

@app.get("/api/base-rate")
def get_base_rate(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    rate = current_base_rate(cur)
    cur.execute("SELECT * FROM base_rate_history ORDER BY id DESC LIMIT 24")
    hist = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"current_base_rate": rate, "month_key": month_key_ad(), "history": hist}

@app.post("/api/base-rate")
def set_base_rate(req: BaseRateChangeRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER"])
    mk = req.month_key.strip() or month_key_ad()
    conn = get_db(); cur = conn.cursor()
    cur.execute("INSERT INTO base_rate_history (month_key, base_rate, changed_by, changed_at) VALUES (?, ?, ?, ?)",
                (mk, req.base_rate, user["user_id"], now_ad()))
    log_audit(cur, "BASE_RATE.CHANGE", f"{mk} => {req.base_rate}%", user["user_id"])
    conn.commit(); conn.close()
    return {"message": f"BASE RATE FOR {mk} SET TO {req.base_rate:.2f}%."}

# ---------- DAY OPEN / CLOSE with DAILY ACCRUAL ----------

@app.get("/api/day-status/{sol_id}")
def get_day_status(sol_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM day_status WHERE sol_id = ?", (sol_id,))
    row = cur.fetchone()
    cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type = 'CASH' AND currency = 'NPR' LIMIT 1", (sol_id,))
    v = cur.fetchone()
    vault_bal = round(v["balance"], 2) if v else 0.0
    conn.close()
    return {"sol_id": sol_id, "status": row["status"] if row else "OPEN", "last_open": row["last_open"] if row else "", "last_close": row["last_close"] if row else "", "vault_debit_balance": vault_bal}

@app.post("/api/day-open")
def day_open(authorization: str = Header(None)):
    user = verify_token(authorization)
    sol_id = user["sol_id"]
    conn = get_db(); cur = conn.cursor()
    cur.execute("INSERT OR REPLACE INTO day_status (sol_id, status, last_open, last_close) VALUES (?, 'OPEN', ?, COALESCE((SELECT last_close FROM day_status WHERE sol_id=?), ''))",
                (sol_id, now_ad(), sol_id))
    log_audit(cur, "DAY_OPEN", f"SOL {sol_id}", user["user_id"])
    track_activity(cur, user, "DAY.OPEN", sol_id, "")
    conn.commit(); conn.close()
    return {"message": f"DAY OPENED FOR SOL {sol_id} ({today_ad()})."}

@app.post("/api/day-close")
def day_close(authorization: str = Header(None)):
    user = verify_token(authorization)
    sol_id = user["sol_id"]
    conn = get_db(); cur = conn.cursor()
    cur.execute("UPDATE users SET teller_cash = 0.0 WHERE sol_id = ?", (sol_id,))
    # Daily interest accrual for all active customer accounts
    cur.execute("SELECT * FROM accounts WHERE category='CUSTOMER' AND status='ACTIVE'")
    accs = cur.fetchall()
    accrual_count = 0
    for acc in accs:
        if acc["balance"] <= 0 and acc["account_type"] != "LOAN":
            continue
        last_acc = parse_ad_date(acc["last_accrual_date"] or "")
        today = date.today()
        if last_acc:
            days = days_between(last_acc, today)
        else:
            days = 1
        if days <= 0:
            days = 1
        rate = effective_rate(cur, acc)
        if acc["account_type"] == "LOAN":
            # accrue interest on loan (adds to accrued_interest)
            daily = acc["balance"] * (rate / 100.0) / 365.0
            add = round(daily * days, 2)
            new_accr = round((acc["accrued_interest"] or 0) + add, 2)
            cur.execute("UPDATE accounts SET accrued_interest = ?, last_accrual_date = ? WHERE account_id = ?",
                        (new_accr, today_ad(), acc["account_id"]))
            accrual_count += 1
        elif acc["account_type"] in ("SAVINGS", "CURRENT"):
            daily = acc["balance"] * (rate / 100.0) / 365.0
            add = round(daily * days, 2)
            new_accr = round((acc["accrued_interest"] or 0) + add, 2)
            cur.execute("UPDATE accounts SET accrued_interest = ?, last_accrual_date = ? WHERE account_id = ?",
                        (new_accr, today_ad(), acc["account_id"]))
            accrual_count += 1
    # Sweep NPR cash vault to NRB
    cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type = 'CASH' AND currency = 'NPR' LIMIT 1", (sol_id,))
    vault = cur.fetchone()
    cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type = 'NRB' LIMIT 1", (sol_id,))
    nrb = cur.fetchone()
    if vault and vault["balance"] != 0 and nrb:
        sweep = round(vault["balance"], 2)
        new_nrb = round(nrb["balance"] + sweep, 2)
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_nrb, nrb["account_id"]))
        cur.execute("UPDATE accounts SET balance = 0.0 WHERE account_id = ?", (vault["account_id"],))
        tid = next_tran_id(cur)
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, today_ad(), vault["account_id"], "CR", sweep, 0.0, "DAY CLOSE CASH SWEEP TO NRB", "AUTO", user["user_id"], "APPROVED", sol_id, "9999", "NPR", now_ad()))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, today_ad(), nrb["account_id"], "DR", sweep, new_nrb, "DAY CLOSE CASH FROM VAULT", "AUTO", user["user_id"], "APPROVED", sol_id, "7777", "NPR", now_ad()))
    cur.execute("INSERT OR REPLACE INTO day_status (sol_id, status, last_open, last_close) VALUES (?, 'CLOSED', COALESCE((SELECT last_open FROM day_status WHERE sol_id=?), ''), ?)",
                (sol_id, sol_id, now_ad()))
    log_audit(cur, "DAY_CLOSE", f"SOL {sol_id} accrual {accrual_count} accounts", user["user_id"])
    track_activity(cur, user, "DAY.CLOSE", sol_id, f"Accrual posted for {accrual_count} accounts")
    conn.commit(); conn.close()
    return {"message": f"DAY CLOSED FOR SOL {sol_id}. Daily interest accrual posted for {accrual_count} accounts. Vault swept to NRB."}

@app.get("/api/teller-cash")
def get_teller_cash(authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    sol_id = user["sol_id"]
    cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type = 'CASH' AND currency = 'NPR' LIMIT 1", (sol_id,))
    v = cur.fetchone()
    vault_dr = round(v["balance"], 2) if v else 0.0
    cur.execute("SELECT teller_cash FROM users WHERE user_id = ?", (user["user_id"],))
    u = cur.fetchone()
    tc = round(u["teller_cash"], 2) if u else 0.0
    cur.execute("SELECT status FROM day_status WHERE sol_id = ?", (sol_id,))
    ds = cur.fetchone()
    conn.close()
    return {"vault_debit_balance": vault_dr, "teller_cash_debit_balance": tc, "day_status": ds["status"] if ds else "OPEN"}

# ---------- ROLE CENTER ----------

@app.get("/api/role-center")
def role_center(authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT SUM(balance) as total_deposits FROM accounts WHERE category='CUSTOMER' AND account_type IN ('SAVINGS','CURRENT')")
    total_deposits = cur.fetchone()["total_deposits"] or 0
    cur.execute("SELECT SUM(balance) as total_loans FROM accounts WHERE category='CUSTOMER' AND account_type='LOAN'")
    total_loans = cur.fetchone()["total_loans"] or 0
    cur.execute("SELECT SUM(balance) as total_fd FROM accounts WHERE category='CUSTOMER' AND account_type='FD'")
    total_fd = cur.fetchone()["total_fd"] or 0
    cur.execute("SELECT SUM(balance) as total_cash FROM accounts WHERE account_type='CASH'")
    total_cash = cur.fetchone()["total_cash"] or 0
    cur.execute("SELECT SUM(balance) as total_nrb FROM accounts WHERE account_type='NRB'")
    total_nrb = cur.fetchone()["total_nrb"] or 0
    cur.execute("SELECT SUM(balance) as total_tds FROM accounts WHERE account_type='TDS'")
    total_tds = cur.fetchone()["total_tds"] or 0
    cur.execute("SELECT COUNT(*) as cnt FROM pending_approvals WHERE status='PENDING'")
    pending = cur.fetchone()["cnt"]
    cur.execute("SELECT COUNT(*) as cnt FROM customers")
    total_customers = cur.fetchone()["cnt"]
    cur.execute("SELECT status FROM day_status WHERE sol_id = ?", (user["sol_id"],))
    ds = cur.fetchone()
    cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type = 'CASH' AND currency = 'NPR' LIMIT 1", (user["sol_id"],))
    v = cur.fetchone()
    vault_bal = round(v["balance"], 2) if v else 0.0
    base = current_base_rate(cur)
    conn.close()
    return {
        "total_deposits": round(total_deposits, 2), "total_loans": round(total_loans, 2),
        "total_fd": round(total_fd, 2), "total_cash": round(total_cash, 2),
        "total_nrb": round(total_nrb, 2), "total_tds": round(total_tds, 2),
        "pending_approvals": pending, "total_customers": total_customers,
        "day_status": ds["status"] if ds else "OPEN", "vault_debit_balance": vault_bal,
        "current_base_rate": base
    }

# ---------- TRANSACTIONS ----------

def _execute_transfer(cur, dr_acc, cr_acc, amount, remarks, particulars, posted_by, sol_id):
    ensure_day_open(cur, sol_id)
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (dr_acc,))
    dr = cur.fetchone()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (cr_acc,))
    cr = cur.fetchone()
    if not dr or not cr:
        raise HTTPException(status_code=404, detail="INVALID DEBIT OR CREDIT ACCOUNT.")
    if dr["status"] != "ACTIVE" or cr["status"] != "ACTIVE":
        raise HTTPException(status_code=400, detail="ACCOUNT IS NOT ACTIVE.")
    if dr["currency"] != cr["currency"]:
        raise HTTPException(status_code=400, detail=f"CURRENCY MISMATCH: {dr['currency']} vs {cr['currency']}.")
    if dr["balance"] < amount:
        raise HTTPException(status_code=400, detail=f"INSUFFICIENT FUNDS IN {dr['account_id']}.")
    dr_short = shorten_name(dr["holder_name"], 20)
    cr_short = shorten_name(cr["holder_name"], 20)
    auto_desc = f"FT FROM {dr['account_id']} ({dr_short}) TO {cr['account_id']} ({cr_short})"
    final_part = f"{particulars.upper()} | {auto_desc}" if particulars and particulars.strip() else auto_desc
    new_dr = round(dr["balance"] - amount, 2)
    new_cr = round(cr["balance"] + amount, 2)
    tid = next_tran_id(cur); td = today_ad()
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_dr, dr["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_cr, cr["account_id"]))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, dr["account_id"], "DR", amount, new_dr, final_part, remarks.upper(), posted_by, "APPROVED", dr["sol_id"], dr["scheme_code"], dr["currency"], now_ad()))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, cr["account_id"], "CR", amount, new_cr, final_part, remarks.upper(), posted_by, "APPROVED", cr["sol_id"], cr["scheme_code"], cr["currency"], now_ad()))
    log_audit(cur, "FUND.TRANSFER", f"{dr_acc} -> {cr_acc} {dr['currency']} {amount}", posted_by)
    return tid, {
        "tran_id": tid, "type": "FUND.TRANSFER", "currency": dr["currency"],
        "from": {"account_id": dr["account_id"], "name": dr["holder_name"], "short_name": dr_short, "debit": round(amount, 2), "credit": 0.0, "new_balance": new_dr},
        "to": {"account_id": cr["account_id"], "name": cr["holder_name"], "short_name": cr_short, "debit": 0.0, "credit": round(amount, 2), "new_balance": new_cr},
        "description": final_part, "remarks": remarks.upper()
    }

@app.post("/api/tm")
def post_transaction(req: TransactionRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")
    if not req.remarks or not req.remarks.strip():
        raise HTTPException(status_code=400, detail="REMARKS REQUIRED FOR EVERY TRANSACTION.")
    if req.dr_acc.upper() == req.cr_acc.upper():
        raise HTTPException(status_code=400, detail="DEBIT AND CREDIT ACCOUNTS CANNOT BE SAME.")
    conn = get_db(); cur = conn.cursor()
    if needs_approval_for(user):
        payload = json.dumps({"dr_acc": req.dr_acc.upper(), "cr_acc": req.cr_acc.upper(), "amount": req.amount, "remarks": req.remarks.upper(), "particulars": req.particulars.upper() if req.particulars else ""})
        queue_pending(cur, "TRANSFER", payload, user["user_id"])
        track_activity(cur, user, "TRANSFER.REQUEST", req.dr_acc.upper(), f"Queued for approval: {req.amount}")
        conn.commit(); conn.close()
        return {"message": f"FUND.TRANSFER {req.amount:,.2f} queued for CHECKER approval (INAU)."}
    try:
        tid, posting = _execute_transfer(cur, req.dr_acc.upper(), req.cr_acc.upper(), req.amount, req.remarks, req.particulars, user["user_id"], user["sol_id"])
    except HTTPException:
        conn.close(); raise
    track_activity(cur, user, "TRANSFER", req.dr_acc.upper(), f"{req.amount} -> {req.cr_acc.upper()}")
    conn.commit(); conn.close()
    return {"message": f"FUND.TRANSFER posted. Doc No {tid}.", "posting": posting}

def _execute_deposit(cur, account_id, amount, remarks, particulars, posted_by, sol_id):
    ensure_day_open(cur, sol_id)
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,))
    acc = cur.fetchone()
    if not acc:
        raise HTTPException(status_code=404, detail=f"ACCOUNT {account_id} NOT FOUND.")
    if acc["status"] != "ACTIVE":
        raise HTTPException(status_code=400, detail="ACCOUNT NOT ACTIVE.")
    # Match vault by currency
    vault = vault_for_currency(cur, sol_id, acc["currency"] or "NPR")
    if not vault:
        raise HTTPException(status_code=404, detail=f"NO VAULT FOUND FOR CURRENCY {acc['currency']} IN SOL {sol_id}.")
    new_acc = round(acc["balance"] + amount, 2)
    new_vault = round(vault["balance"] - amount, 2)
    tid = next_tran_id(cur); td = today_ad()
    part = particulars.upper() if particulars and particulars.strip() else "CASH DEPOSIT"
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_acc, acc["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault, vault["account_id"]))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, acc["account_id"], "CR", amount, new_acc, part, remarks.upper(), posted_by, "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, vault["account_id"], "DR", amount, new_vault, part, remarks.upper(), posted_by, "APPROVED", vault["sol_id"], vault["scheme_code"], vault["currency"], now_ad()))
    log_audit(cur, "TELLER.DEPOSIT", f"{account_id} {acc['currency']} {amount}", posted_by)
    return tid, {
        "tran_id": tid, "type": "DEPOSIT", "currency": acc["currency"],
        "account": {"account_id": acc["account_id"], "name": acc["holder_name"], "short_name": shorten_name(acc["holder_name"], 20), "debit": 0.0, "credit": round(amount, 2), "new_balance": new_acc},
        "vault": {"account_id": vault["account_id"], "name": vault["holder_name"], "short_name": shorten_name(vault["holder_name"], 20), "debit": round(amount, 2), "credit": 0.0, "new_balance": new_vault},
        "description": part, "remarks": remarks.upper()
    }

@app.post("/api/deposit")
def deposit(req: DepositWithdrawRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")
    if not req.remarks or not req.remarks.strip():
        raise HTTPException(status_code=400, detail="REMARKS REQUIRED FOR EVERY TRANSACTION.")
    conn = get_db(); cur = conn.cursor()
    if needs_approval_for(user):
        payload = json.dumps({"account_id": req.account_id.upper(), "amount": req.amount, "remarks": req.remarks.upper(), "particulars": req.particulars.upper() if req.particulars else "", "sol_id": user["sol_id"]})
        queue_pending(cur, "DEPOSIT", payload, user["user_id"])
        track_activity(cur, user, "DEPOSIT.REQUEST", req.account_id.upper(), f"Queued: {req.amount}")
        conn.commit(); conn.close()
        return {"message": f"TELLER.DEPOSIT {req.amount:,.2f} queued for CHECKER approval (INAU)."}
    try:
        tid, posting = _execute_deposit(cur, req.account_id.upper(), req.amount, req.remarks, req.particulars, user["user_id"], user["sol_id"])
    except HTTPException:
        conn.close(); raise
    track_activity(cur, user, "DEPOSIT", req.account_id.upper(), f"{req.amount}")
    conn.commit(); conn.close()
    return {"message": f"TELLER.DEPOSIT posted. Doc No {tid}.", "posting": posting}

def _execute_withdraw(cur, account_id, amount, remarks, particulars, posted_by, sol_id):
    ensure_day_open(cur, sol_id)
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,))
    acc = cur.fetchone()
    if not acc:
        raise HTTPException(status_code=404, detail=f"ACCOUNT {account_id} NOT FOUND.")
    if acc["status"] != "ACTIVE":
        raise HTTPException(status_code=400, detail="ACCOUNT NOT ACTIVE.")
    if acc["balance"] < amount:
        raise HTTPException(status_code=400, detail=f"INSUFFICIENT FUNDS IN {acc['account_id']}.")
    vault = vault_for_currency(cur, sol_id, acc["currency"] or "NPR")
    if not vault:
        raise HTTPException(status_code=404, detail=f"NO VAULT FOUND FOR CURRENCY {acc['currency']}.")
    new_acc = round(acc["balance"] - amount, 2)
    new_vault = round(vault["balance"] + amount, 2)
    tid = next_tran_id(cur); td = today_ad()
    part = particulars.upper() if particulars and particulars.strip() else "CASH WITHDRAWAL"
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_acc, acc["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault, vault["account_id"]))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, acc["account_id"], "DR", amount, new_acc, part, remarks.upper(), posted_by, "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, vault["account_id"], "CR", amount, new_vault, part, remarks.upper(), posted_by, "APPROVED", vault["sol_id"], vault["scheme_code"], vault["currency"], now_ad()))
    log_audit(cur, "TELLER.WITHDRAW", f"{account_id} {acc['currency']} {amount}", posted_by)
    return tid, {
        "tran_id": tid, "type": "WITHDRAW", "currency": acc["currency"],
        "account": {"account_id": acc["account_id"], "name": acc["holder_name"], "short_name": shorten_name(acc["holder_name"], 20), "debit": round(amount, 2), "credit": 0.0, "new_balance": new_acc},
        "vault": {"account_id": vault["account_id"], "name": vault["holder_name"], "short_name": shorten_name(vault["holder_name"], 20), "debit": 0.0, "credit": round(amount, 2), "new_balance": new_vault},
        "description": part, "remarks": remarks.upper()
    }

@app.post("/api/withdraw")
def withdraw(req: DepositWithdrawRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")
    if not req.remarks or not req.remarks.strip():
        raise HTTPException(status_code=400, detail="REMARKS REQUIRED FOR EVERY TRANSACTION.")
    conn = get_db(); cur = conn.cursor()
    if needs_approval_for(user):
        payload = json.dumps({"account_id": req.account_id.upper(), "amount": req.amount, "remarks": req.remarks.upper(), "particulars": req.particulars.upper() if req.particulars else "", "sol_id": user["sol_id"]})
        queue_pending(cur, "WITHDRAW", payload, user["user_id"])
        track_activity(cur, user, "WITHDRAW.REQUEST", req.account_id.upper(), f"Queued: {req.amount}")
        conn.commit(); conn.close()
        return {"message": f"TELLER.WITHDRAW {req.amount:,.2f} queued for CHECKER approval (INAU)."}
    try:
        tid, posting = _execute_withdraw(cur, req.account_id.upper(), req.amount, req.remarks, req.particulars, user["user_id"], user["sol_id"])
    except HTTPException:
        conn.close(); raise
    track_activity(cur, user, "WITHDRAW", req.account_id.upper(), f"{req.amount}")
    conn.commit(); conn.close()
    return {"message": f"TELLER.WITHDRAW posted. Doc No {tid}.", "posting": posting}

# ---------- LOAN REPAY / PAYOFF / SCHEDULE / PAST DUE ----------

@app.get("/api/loan/summary/{account_id}")
def loan_summary(account_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="LOAN ACCOUNT NOT FOUND.")
    if acc["account_type"] != "LOAN":
        conn.close(); raise HTTPException(status_code=400, detail="NOT A LOAN ACCOUNT.")
    rate = effective_rate(cur, acc)
    outstanding = round(acc["balance"], 2)
    accrued = round(acc["accrued_interest"] or 0, 2)
    total_payoff = round(outstanding + accrued, 2)
    # EMI
    term = acc["loan_term_months"] or 60
    r = rate / 12 / 100
    if r > 0 and term > 0 and outstanding > 0:
        emi = outstanding * r * math.pow(1 + r, term) / (math.pow(1 + r, term) - 1)
    else:
        emi = outstanding / term if term > 0 else 0
    emi = round(emi, 2)
    # Past due
    md = parse_ad_date(acc["maturity_date"] or "")
    past_due = 0.0
    if md and date.today() > md and outstanding > 0:
        past_due = outstanding
    # Amortization schedule
    schedule = []
    rem = outstanding
    for i in range(1, min(term, 360) + 1):
        if rem <= 0:
            break
        interest = round(rem * r, 2)
        principal = round(emi - interest, 2)
        if principal > rem:
            principal = rem
        rem = round(rem - principal, 2)
        schedule.append({"installment": i, "principal": principal, "interest": interest, "balance": rem})
        if rem <= 0:
            break
    conn.close()
    return {
        "account": dict(acc), "effective_rate": rate,
        "outstanding_principal": outstanding, "accrued_interest": accrued,
        "total_payoff": total_payoff, "monthly_installment": emi,
        "past_due": round(past_due, 2), "amortization_schedule": schedule
    }

@app.post("/api/loan/repay")
def loan_repay(req: LoanRepayRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")
    if not req.remarks or not req.remarks.strip():
        raise HTTPException(status_code=400, detail="REMARKS REQUIRED.")
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="LOAN ACCOUNT NOT FOUND.")
    if acc["account_type"] != "LOAN":
        conn.close(); raise HTTPException(status_code=400, detail="NOT A LOAN ACCOUNT.")
    if acc["balance"] <= 0:
        conn.close(); raise HTTPException(status_code=400, detail="LOAN ALREADY FULLY PAID.")
    pay = round(min(req.amount, acc["balance"]), 2)
    new_bal = round(acc["balance"] - pay, 2)
    vault = vault_for_currency(cur, user["sol_id"], acc["currency"] or "NPR")
    new_vault = round((vault["balance"] if vault else 0) + pay, 2)
    tid = next_tran_id(cur); td = today_ad()
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_bal, acc["account_id"]))
    if vault:
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault, vault["account_id"]))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, acc["account_id"], "DR", pay, new_bal, "LOAN REPAYMENT", req.remarks.upper(), user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
    if vault:
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, td, vault["account_id"], "CR", pay, new_vault, "LOAN REPAYMENT RECEIVED", req.remarks.upper(), user["user_id"], "APPROVED", vault["sol_id"], vault["scheme_code"], vault["currency"], now_ad()))
    log_audit(cur, "LOAN.REPAY", f"{acc['account_id']} {acc['currency']} {pay}", user["user_id"])
    track_activity(cur, user, "LOAN.REPAY", acc["account_id"], f"{pay}")
    conn.commit(); conn.close()
    return {"message": f"LOAN REPAYMENT POSTED. Doc {tid}. Paid {pay:,.2f}. Remaining {new_bal:,.2f}.",
            "posting": {"tran_id": tid, "type": "LOAN.REPAY", "currency": acc["currency"],
                        "account": {"account_id": acc["account_id"], "name": acc["holder_name"], "short_name": shorten_name(acc["holder_name"], 20), "debit": pay, "credit": 0.0, "new_balance": new_bal},
                        "vault": {"account_id": vault["account_id"] if vault else "VAULT", "name": vault["holder_name"] if vault else "VAULT", "short_name": "Vault", "debit": 0.0, "credit": pay, "new_balance": new_vault},
                        "description": "LOAN REPAYMENT", "remarks": req.remarks.upper()}}

@app.post("/api/loan/payoff")
def loan_payoff(req: LoanPayoffRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="LOAN ACCOUNT NOT FOUND.")
    if acc["account_type"] != "LOAN":
        conn.close(); raise HTTPException(status_code=400, detail="NOT A LOAN ACCOUNT.")
    if acc["status"] == "CLOSED":
        conn.close(); raise HTTPException(status_code=400, detail="LOAN ALREADY CLOSED.")
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.source_account.upper(),))
    src = cur.fetchone()
    if not src:
        conn.close(); raise HTTPException(status_code=404, detail="SOURCE ACCOUNT NOT FOUND.")
    if src["customer_id"] != acc["customer_id"]:
        conn.close(); raise HTTPException(status_code=400, detail="SOURCE ACCOUNT CUSTOMER ID MUST MATCH LOAN CUSTOMER ID.")
    if src["currency"] != acc["currency"]:
        conn.close(); raise HTTPException(status_code=400, detail="SOURCE ACCOUNT CURRENCY MUST MATCH LOAN CURRENCY.")
    rate = effective_rate(cur, acc)
    outstanding = round(acc["balance"], 2)
    accrued = round(acc["accrued_interest"] or 0, 2)
    payoff = round(outstanding + accrued, 2)
    if src["balance"] < payoff:
        conn.close(); raise HTTPException(status_code=400, detail=f"SOURCE ACCOUNT BALANCE {src['balance']:,.2f} INSUFFICIENT FOR PAYOFF {payoff:,.2f}.")
    tid = next_tran_id(cur); td = today_ad()
    # DR source account
    new_src = round(src["balance"] - payoff, 2)
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_src, src["account_id"]))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, src["account_id"], "DR", payoff, new_src, f"LOAN PAYOFF TRANSFER TO {acc['account_id']}", (req.remarks or "FULL SETTLEMENT").upper(), user["user_id"], "APPROVED", src["sol_id"], src["scheme_code"], src["currency"], now_ad()))
    # CR loan account (clears)
    cur.execute("UPDATE accounts SET balance = 0.0, accrued_interest = 0.0, status = 'CLOSED' WHERE account_id = ?", (acc["account_id"],))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, acc["account_id"], "CR", payoff, 0.0, f"LOAN PAYOFF — CLOSED @ {rate}% (P {outstanding} + I {accrued})", (req.remarks or "FULL SETTLEMENT").upper(), user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
    log_audit(cur, "LOAN.PAYOFF", f"{acc['account_id']} payoff {payoff}", user["user_id"])
    track_activity(cur, user, "LOAN.PAYOFF", acc["account_id"], f"Source {src['account_id']} payoff {payoff}")
    conn.commit(); conn.close()
    return {"message": f"LOAN {acc['account_id']} PAID OFF & CLOSED. Total {payoff:,.2f} debited from {src['account_id']}.",
            "tran_id": tid, "outstanding": outstanding, "accrued_interest": accrued, "total_payoff": payoff}

# ---------- ACCOUNT CLOSE WITH INTEREST CALC ----------

@app.post("/api/account/close-request")
def account_close_request(req: CloseAccountRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    if acc["status"] == "CLOSED":
        conn.close(); raise HTTPException(status_code=400, detail="ACCOUNT ALREADY CLOSED.")
    if acc["balance"] != 0:
        conn.close(); raise HTTPException(status_code=400, detail=f"BALANCE MUST BE ZERO (NPR {acc['balance']:,.2f}). WITHDRAW/TRANSFER FIRST.")
    # Compute daily accrued interest and credit before closing
    rate = effective_rate(cur, acc)
    accrued = round(acc["accrued_interest"] or 0, 2)
    if needs_approval_for(user):
        payload = json.dumps({"account_id": req.account_id.upper(), "reason": req.reason.upper() if req.reason else "CUSTOMER REQUEST", "accrued_interest": accrued, "rate": rate})
        queue_pending(cur, "CLOSE_ACCOUNT", payload, user["user_id"])
        track_activity(cur, user, "CLOSE.REQUEST", req.account_id.upper(), f"Queued: accrued={accrued}")
        conn.commit(); conn.close()
        return {"message": f"ACCOUNT CLOSE REQUEST FOR {req.account_id.upper()} QUEUED FOR CHECKER APPROVAL (INAU). Accrued interest to be credited: {accrued:,.2f}."}
    # Direct close (OPUSER)
    if accrued > 0 and acc["account_type"] in ("SAVINGS", "CURRENT"):
        tds_rate = 5.0 if acc["account_type"] == "SAVINGS" else 15.0
        tds = round(accrued * tds_rate / 100.0, 2)
        net = round(accrued - tds, 2)
        tid = next_tran_id(cur); td = today_ad()
        cur.execute("UPDATE accounts SET balance = ?, accrued_interest = 0.0 WHERE account_id = ?", (net, acc["account_id"]))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, td, acc["account_id"], "CR", net, net, f"FINAL INTEREST CREDIT @ {rate}% (GROSS {accrued}, TDS {tds})", "ACCOUNT CLOSE", user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
        tds_acc = user["sol_id"] + "9999990013"
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, td, tds_acc, "CR", tds, tds, f"TDS {tds_rate}% ON FINAL INTEREST {acc['account_id']}", "ACCOUNT CLOSE TDS", user["user_id"], "APPROVED", user["sol_id"], "6666", "NPR", now_ad()))
        cur.execute("UPDATE accounts SET balance = 0.0, accrued_interest = 0.0, status = 'CLOSED' WHERE account_id = ?", (acc["account_id"],))
    else:
        cur.execute("UPDATE accounts SET status = 'CLOSED', accrued_interest = 0.0 WHERE account_id = ?", (acc["account_id"],))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("CLOSE-" + req.account_id.upper(), today_ad(), req.account_id.upper(), "DR", 0.0, 0.0, f"ACCOUNT CLOSED — {(req.reason or 'CUSTOMER REQUEST').upper()}", (req.reason or "CUSTOMER REQUEST").upper(), user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
    log_audit(cur, "AC.CLOSE", req.account_id.upper(), user["user_id"])
    track_activity(cur, user, "AC.CLOSE", req.account_id.upper(), f"Interest credited: {accrued}")
    conn.commit(); conn.close()
    return {"message": f"ACCOUNT {req.account_id.upper()} CLOSED. Accrued interest credited: {accrued:,.2f}."}

# ---------- QUARTERLY INTEREST ----------

def quarter_end_date(qm: str):
    y = datetime.now().year
    m = int(qm)
    if m == 3: return f"31-03-{y}"
    if m == 6: return f"30-06-{y}"
    if m == 9: return f"30-09-{y}"
    if m == 12: return f"31-12-{y}"
    return today_ad()

@app.post("/api/post-interest")
def post_quarterly_interest(req: PostInterestRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN", "CHECKER"])
    qm = req.quarter_month.strip()
    if qm not in ("03", "06", "09", "12"):
        raise HTTPException(status_code=400, detail="QUARTER MONTH MUST BE 03, 06, 09 OR 12.")
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE category='CUSTOMER' AND account_type IN ('SAVINGS','CURRENT') AND status='ACTIVE'")
    accounts = cur.fetchall()
    date_str = quarter_end_date(qm)
    posted = []; total_interest = 0.0; total_tds = 0.0
    tds_acc = user["sol_id"] + "9999990013"
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (tds_acc,))
    tds_row = cur.fetchone()
    tds_balance = tds_row["balance"] if tds_row else 0.0
    for acc in accounts:
        if acc["balance"] <= 0: continue
        rate = effective_rate(cur, acc)
        gross = round(acc["balance"] * (rate / 100.0) / 4.0, 2)
        if gross <= 0: continue
        cur.execute("SELECT tds_rate FROM schemes WHERE scheme_code = ?", (acc["scheme_code"],))
        sch = cur.fetchone()
        tds_rate = float(sch["tds_rate"]) if sch else (5.0 if acc["account_type"] == "SAVINGS" else 15.0)
        tds_amt = round(gross * (tds_rate / 100.0), 2)
        net_interest = round(gross - tds_amt, 2)
        new_bal = round(acc["balance"] + net_interest, 2)
        tid = next_tran_id(cur)
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_bal, acc["account_id"]))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, date_str, acc["account_id"], "CR", net_interest, new_bal, f"QUARTERLY INTEREST @ {rate}% (GROSS {gross:.2f}, TDS {tds_amt:.2f})", "INTEREST POSTING", user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
        if tds_amt > 0 and tds_row:
            tds_balance = round(tds_balance + tds_amt, 2)
            cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (tid, date_str, tds_acc, "CR", tds_amt, tds_balance, f"TDS {tds_rate}% ON INTEREST {acc['account_id']}", "TDS ON INTEREST", user["user_id"], "APPROVED", user["sol_id"], "6666", "NPR", now_ad()))
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (tds_balance, tds_acc))
        total_interest += net_interest; total_tds += tds_amt
        posted.append({"account_id": acc["account_id"], "holder": acc["holder_name"], "rate": rate, "gross": gross, "tds": tds_amt, "net": net_interest, "new_balance": new_bal})
    log_audit(cur, "INTEREST.POST", f"Quarter {qm} — {len(posted)} accounts", user["user_id"])
    track_activity(cur, user, "INTEREST.POST", qm, f"Net {total_interest} TDS {total_tds}")
    conn.commit(); conn.close()
    return {"message": f"QUARTERLY INTEREST POSTED FOR {len(posted)} ACCOUNTS. NET: {total_interest:,.2f} | TDS: {total_tds:,.2f}",
            "quarter_month": qm, "posting_date": date_str, "total_interest": round(total_interest, 2), "total_tds": round(total_tds, 2), "posted": posted}

# ---------- SEARCH / ACCOUNTS / LEDGER / STATEMENT ----------

@app.get("/api/search-accounts")
def search_accounts(q: str, authorization: str = Header(None)):
    verify_token(authorization)
    q = q.strip().upper()
    if not q:
        return {"accounts": []}
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id LIKE ? OR holder_name LIKE ? OR customer_id LIKE ? ORDER BY account_id LIMIT 30",
                (f"%{q}%", f"%{q}%", f"%{q}%"))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"accounts": rows}

@app.get("/api/account/{account_id}")
def get_account(account_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail=f"ACCOUNT {account_id.upper()} NOT FOUND.")
    cur.execute("SELECT * FROM ledger WHERE account_id = ? ORDER BY id DESC LIMIT 1", (account_id.upper(),))
    last = cur.fetchone()
    cur.execute("SELECT COUNT(*) as cnt FROM ledger WHERE account_id = ?", (account_id.upper(),))
    cnt = cur.fetchone()["cnt"]
    cur.execute("SELECT SUM(amount) as dr FROM ledger WHERE account_id = ? AND dr_cr='DR'", (account_id.upper(),))
    dr_bal = cur.fetchone()["dr"] or 0
    cur.execute("SELECT SUM(amount) as cr FROM ledger WHERE account_id = ? AND dr_cr='CR'", (account_id.upper(),))
    cr_bal = cur.fetchone()["cr"] or 0
    eff_rate = effective_rate(cur, acc)
    is_asset = acc["account_type"] in ("CASH", "RECON", "NRB", "TDS")
    net_display = round(dr_bal - cr_bal, 2) if is_asset else round(cr_bal - dr_bal, 2)
    conn.close()
    return {
        "account": dict(acc), "effective_rate": eff_rate,
        "last_transaction": dict(last) if last else None, "entries_count": cnt,
        "dr_balance": round(dr_bal, 2), "cr_balance": round(cr_bal, 2),
        "net_movement": net_display, "is_asset_account": is_asset
    }

@app.get("/api/acli/{account_id}")
def get_ledger(account_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    cur.execute("SELECT * FROM ledger WHERE account_id = ? ORDER BY id ASC", (account_id.upper(),))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"account": dict(acc), "entries": rows}

@app.post("/api/statement-range")
def statement_range(req: StatementRangeRequest, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    cur.execute("SELECT * FROM ledger WHERE account_id = ? ORDER BY id ASC", (req.account_id.upper(),))
    all_entries = [dict(r) for r in cur.fetchall()]
    fd = parse_ad_date(req.from_date); td = parse_ad_date(req.to_date)
    filtered = []
    for e in all_entries:
        ed = parse_ad_date(e["tran_date"])
        if ed is None: continue
        if fd and ed < fd: continue
        if td and ed > td: continue
        filtered.append(e)
    conn.close()
    return {"account": dict(acc), "entries": filtered, "from_date": req.from_date, "to_date": req.to_date}

@app.get("/api/accounts")
def list_accounts(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts ORDER BY customer_no, account_id")
    rows = [dict(r) for r in cur.fetchall()]
    cur.execute("SELECT account_id, SUM(CASE WHEN dr_cr='DR' THEN amount ELSE 0 END) as dr, SUM(CASE WHEN dr_cr='CR' THEN amount ELSE 0 END) as cr FROM ledger GROUP BY account_id")
    drcr = {r["account_id"]: dict(r) for r in cur.fetchall()}
    for r in rows:
        d = drcr.get(r["account_id"], {"dr": 0, "cr": 0})
        dr_val = round(d["dr"] or 0, 2); cr_val = round(d["cr"] or 0, 2)
        r["dr_balance"] = dr_val; r["cr_balance"] = cr_val
        is_asset = r["account_type"] in ("CASH", "RECON", "NRB", "TDS")
        r["is_asset_account"] = is_asset
        r["net_display"] = round(dr_val - cr_val, 2) if is_asset else round(cr_val - dr_val, 2)
    conn.close()
    return {"accounts": rows}

@app.post("/api/oaac")
def open_account(req: OpenAccountRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    sol_id = req.sol_id.strip()
    scheme_code = req.scheme_code.strip().upper()
    currency = (req.currency or "NPR").upper()
    if len(sol_id) != 4 or not sol_id.isdigit():
        raise HTTPException(status_code=400, detail="SOL ID MUST BE 4 DIGITS.")
    if len(scheme_code) != 4:
        raise HTTPException(status_code=400, detail="SCHEME CODE MUST BE 4 CHARS.")
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM branches WHERE sol_id = ?", (sol_id,))
    if not cur.fetchone():
        conn.close(); raise HTTPException(status_code=400, detail=f"SOL ID {sol_id} NOT REGISTERED.")
    cur.execute("SELECT * FROM customers WHERE customer_id = ?", (req.customer_id.upper(),))
    cust = cur.fetchone()
    if not cust:
        conn.close(); raise HTTPException(status_code=400, detail=f"CUSTOMER {req.customer_id.upper()} NOT FOUND.")
    cur.execute("SELECT * FROM schemes WHERE scheme_code = ?", (scheme_code,))
    sch = cur.fetchone()
    if not sch:
        conn.close(); raise HTTPException(status_code=400, detail=f"SCHEME {scheme_code} NOT FOUND.")
    acct_type = "LOAN" if sch["scheme_category"] == "LOAN" else req.account_type.upper()
    if needs_approval_for(user):
        payload = json.dumps({
            "customer_id": req.customer_id.upper(), "sol_id": sol_id, "scheme_code": scheme_code,
            "account_type": acct_type, "currency": currency,
            "loan_principal": req.loan_principal, "loan_term_months": req.loan_term_months,
            "customer_name": cust["name"]
        })
        queue_pending(cur, "OPEN_ACCOUNT", payload, user["user_id"])
        track_activity(cur, user, "AC.OPEN.REQUEST", req.customer_id.upper(), f"Queued: {acct_type} {currency}")
        conn.commit(); conn.close()
        return {"message": f"ACCOUNT OPENING FOR {cust['name']} ({acct_type} {currency}) QUEUED FOR CHECKER APPROVAL (INAU)."}
    full_id, seq_str = next_account_number(cur, sol_id, cust["customer_no"])
    eff_rate = (current_base_rate(cur) + float(sch["premium"])) if sch["scheme_category"] == "LOAN" else float(sch["fixed_rate"])
    cur.execute("""
        INSERT INTO accounts (account_id, customer_id, customer_no, holder_name, address, sol_id, scheme_code, seq_no, account_type, currency, balance, opening_date, status, interest_rate, category, loan_principal, loan_term_months, maturity_date, lien_amount, remarks, last_accrual_date, accrued_interest)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, 'CUSTOMER', ?, ?, '', 0, '', ?, 0)
    """, (full_id, req.customer_id.upper(), cust["customer_no"], cust["name"], cust["address"], sol_id, scheme_code, seq_str,
          acct_type, currency, req.loan_principal, today_ad(), eff_rate, req.loan_principal, req.loan_term_months, today_ad()))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("INIT", today_ad(), full_id, "CR", req.loan_principal, req.loan_principal, "ACCOUNT OPENED", "ACCOUNT OPENING", user["user_id"], "SYSTEM", sol_id, scheme_code, currency, now_ad()))
    log_audit(cur, "AC.OPEN", f"{full_id} for {cust['name']}", user["user_id"])
    track_activity(cur, user, "AC.OPEN", full_id, f"{cust['name']} {acct_type} {currency}")
    conn.commit(); conn.close()
    return {"message": f"ACCOUNT {full_id} CREATED FOR {cust['name']} (Customer {req.customer_id.upper()}, {currency}).", "account_id": full_id}

# ---------- FD / BALANCE CERT / STATEMENT ----------

@app.post("/api/fd/open")
def open_fd(req: FDAccountRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    sol_id = req.sol_id.strip()
    if len(sol_id) != 4 or not sol_id.isdigit():
        raise HTTPException(status_code=400, detail="SOL ID MUST BE 4 DIGITS.")
    if req.principal <= 0 or req.tenure_months <= 0:
        raise HTTPException(status_code=400, detail="PRINCIPAL AND TENURE MUST BE > 0.")
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM customers WHERE customer_id = ?", (req.customer_id.upper(),))
    cust = cur.fetchone()
    if not cust:
        conn.close(); raise HTTPException(status_code=400, detail="CUSTOMER NOT FOUND.")
    full_id, seq_str = next_account_number(cur, sol_id, cust["customer_no"])
    mat_date = (datetime.now() + timedelta(days=30 * req.tenure_months)).strftime("%d-%m-%Y")
    cur.execute("""
        INSERT INTO accounts (account_id, customer_id, customer_no, holder_name, address, sol_id, scheme_code, seq_no, account_type, currency, balance, opening_date, status, interest_rate, category, loan_principal, loan_term_months, maturity_date, lien_amount, remarks, last_accrual_date, accrued_interest)
        VALUES (?, ?, ?, ?, ?, ?, '8001', ?, 'FD', 'NPR', ?, ?, 'ACTIVE', ?, 'CUSTOMER', 0, ?, ?, ?, 'FIXED DEPOSIT', ?, 0)
    """, (full_id, req.customer_id.upper(), cust["customer_no"], cust["name"], cust["address"], sol_id, seq_str,
          req.principal, today_ad(), req.interest_rate, req.tenure_months, mat_date, req.principal, today_ad()))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("FD-" + full_id, today_ad(), full_id, "CR", req.principal, req.principal, f"FD OPENING — TENURE {req.tenure_months}M @ {req.interest_rate}%", "FIXED DEPOSIT", user["user_id"], "SYSTEM", sol_id, "8001", "NPR", now_ad()))
    log_audit(cur, "FD.OPEN", f"{full_id} NPR {req.principal}", user["user_id"])
    track_activity(cur, user, "FD.OPEN", full_id, f"NPR {req.principal}")
    conn.commit(); conn.close()
    return {"message": f"FIXED DEPOSIT {full_id} OPENED. Maturity: {mat_date}.", "account_id": full_id, "maturity_date": mat_date}

EXCHANGE_RATES = {"NPR": 1.0, "USD": 133.50, "EUR": 144.20, "GBP": 169.80, "INR": 1.60, "AUD": 87.30, "CAD": 97.50, "JPY": 0.89, "CNY": 18.40}

@app.post("/api/balance-certificate")
def balance_certificate(req: BalanceCertificateRequest, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    currency = req.currency.upper()
    rate = req.exchange_rate if req.exchange_rate > 0 else EXCHANGE_RATES.get(currency, 1.0)
    npr_balance = round(acc["balance"], 2)
    foreign_balance = round(npr_balance / rate, 2) if rate > 0 else 0
    conn.close()
    return {"certificate_no": f"BC-{acc['account_id']}-{datetime.now().strftime('%Y%m%d%H%M%S')}",
            "issued_on": today_ad(), "account": dict(acc), "currency": currency, "exchange_rate": rate,
            "balance_npr": npr_balance, "balance_foreign": foreign_balance,
            "rate_note": f"1 {currency} = NPR {rate}" if currency != "NPR" else "1 NPR = 1 NPR"}

@app.get("/api/statement/{account_id}")
def get_statement(account_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    cur.execute("SELECT tran_date, tran_id, particulars, remarks, dr_cr, amount, running_bal, posted_by, currency FROM ledger WHERE account_id = ? ORDER BY id ASC", (account_id.upper(),))
    entries = [dict(r) for r in cur.fetchall()]
    eff_rate = effective_rate(cur, acc)
    conn.close()
    return {"account": {"account_id": acc["account_id"], "holder_name": acc["holder_name"], "address": acc["address"] or "",
                        "interest_rate": acc["interest_rate"] or 0.0, "effective_rate": eff_rate,
                        "account_type": acc["account_type"], "currency": acc["currency"] or "NPR",
                        "balance": acc["balance"], "customer_id": acc["customer_id"]},
            "entries": entries}

# ---------- TRIAL BALANCE / AUDIT / DAILY REPORT ----------

@app.get("/api/trial-balance")
def trial_balance(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT account_id, holder_name, account_type, currency, balance, sol_id, scheme_code FROM accounts ORDER BY account_id")
    rows = [dict(r) for r in cur.fetchall()]
    cur.execute("SELECT SUM(amount) as total_dr FROM ledger WHERE dr_cr='DR'")
    total_dr = cur.fetchone()["total_dr"] or 0
    cur.execute("SELECT SUM(amount) as total_cr FROM ledger WHERE dr_cr='CR'")
    total_cr = cur.fetchone()["total_cr"] or 0
    conn.close()
    return {"accounts": rows, "total_debit": round(total_dr, 2), "total_credit": round(total_cr, 2)}

@app.get("/api/audit-log")
def audit_log(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 200")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"logs": rows}

@app.post("/api/daily-report")
def daily_report(req: DailyReportRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    date_str = req.date_str.strip() or today_ad()
    query = "SELECT * FROM ledger WHERE tran_date = ?"
    params = [date_str]
    if req.user_id.strip():
        query += " AND posted_by = ?"
        params.append(req.user_id.strip().upper())
    if req.sol_id.strip():
        query += " AND sol_id = ?"
        params.append(req.sol_id.strip())
    query += " ORDER BY id ASC"
    cur.execute(query, params)
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"date": date_str, "filter_user": req.user_id.strip(), "filter_sol": req.sol_id.strip(), "transactions": rows}

@app.get("/api/activity-track")
def get_activity_track(authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM activity_track ORDER BY id DESC LIMIT 500")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"activities": rows}

@app.get("/api/exchange-rates")
def exchange_rates(authorization: str = Header(None)):
    verify_token(authorization)
    return {"base": "NPR", "rates": EXCHANGE_RATES, "updated": today_ad()}

# ---------- CHEQUE PRINT / OTHER SERVICES ----------

@app.post("/api/cheque-print")
def cheque_print(req: ChequePrintRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    cur.execute("SELECT * FROM customers WHERE customer_id = ?", (acc["customer_id"],))
    cust = cur.fetchone()
    conn.close()
    return {
        "cheque_no": req.cheque_no or f"CHQ-{datetime.now().strftime('%H%M%S')}",
        "cheque_date": req.cheque_date or today_ad(),
        "payee": req.payee.upper(),
        "amount": round(req.amount, 2),
        "amount_words": req.amount_words,
        "bearer": req.bearer,
        "account": dict(acc),
        "customer": dict(cust) if cust else None,
        "bank": "NEPAL BANK LTD",
        "branch": "KATHMANDU MAIN BRANCH",
        "printed_by": user["user_id"]
    }

@app.post("/api/cheque-request")
def cheque_request(req: ChequeRequestModel, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("INSERT INTO cheque_requests (account_id, leaves, start_no, requested_by, requested_at) VALUES (?, ?, ?, ?, ?)",
                (req.account_id.upper(), req.leaves, req.start_no.upper(), user["user_id"], now_ad()))
    log_audit(cur, "CHEQUE.REQUEST", f"{req.account_id} x{req.leaves}", user["user_id"])
    track_activity(cur, user, "CHEQUE.REQUEST", req.account_id.upper(), f"{req.leaves} leaves")
    conn.commit(); conn.close()
    return {"message": f"CHEQUE BOOK REQUEST SUBMITTED FOR {req.account_id.upper()} ({req.leaves} LEAVES)."}

@app.get("/api/cheque-requests")
def list_cheque_requests(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM cheque_requests ORDER BY id DESC")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"requests": rows}

@app.post("/api/stop-payment")
def stop_payment(req: StopPaymentModel, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("INSERT INTO stop_payments (account_id, cheque_no, reason, requested_by, requested_at) VALUES (?, ?, ?, ?, ?)",
                (req.account_id.upper(), req.cheque_no.upper(), req.reason.upper(), user["user_id"], now_ad()))
    log_audit(cur, "STOP.PAYMENT", f"{req.account_id} cheque {req.cheque_no}", user["user_id"])
    conn.commit(); conn.close()
    return {"message": f"STOP PAYMENT REGISTERED FOR CHEQUE {req.cheque_no.upper()}."}

@app.get("/api/stop-payments")
def list_stop_payments(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM stop_payments ORDER BY id DESC")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"stop_payments": rows}

@app.post("/api/standing-instruction")
def create_standing_instruction(req: StandingInstructionModel, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("INSERT INTO standing_instructions (from_account, to_account, amount, frequency, next_date, remarks, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (req.from_account.upper(), req.to_account.upper(), req.amount, req.frequency.upper(), req.next_date, req.remarks.upper(), user["user_id"], now_ad()))
    conn.commit(); conn.close()
    return {"message": "STANDING INSTRUCTION CREATED."}

@app.get("/api/standing-instructions")
def list_standing_instructions(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM standing_instructions ORDER BY id DESC")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"instructions": rows}

# ---------- BRANCHES / USERS / APPROVALS ----------

@app.get("/api/branches")
def list_branches(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM branches ORDER BY sol_id")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"branches": rows}

@app.post("/api/branches")
def create_branch(req: CreateBranchRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER"])
    sol_id = req.sol_id.strip()
    if len(sol_id) != 4 or not sol_id.isdigit():
        raise HTTPException(status_code=400, detail="SOL ID MUST BE 4 DIGITS.")
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM branches WHERE sol_id = ?", (sol_id,))
    if cur.fetchone():
        conn.close(); raise HTTPException(status_code=400, detail="SOL EXISTS.")
    cur.execute("INSERT INTO branches (sol_id, branch_name, address, company) VALUES (?, ?, ?, ?)", (sol_id, req.branch_name.upper(), req.address.upper(), req.company.upper()))
    log_audit(cur, "BRANCH.CREATE", sol_id, user["user_id"])
    conn.commit(); conn.close()
    return {"message": f"BRANCH {sol_id} CREATED."}

@app.post("/api/update-branch")
def update_branch(req: UpdateBranchRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM branches WHERE sol_id = ?", (req.original_sol_id.strip(),))
    br = cur.fetchone()
    if not br:
        conn.close(); raise HTTPException(status_code=404, detail="BRANCH NOT FOUND.")
    new_sol = (req.sol_id or br["sol_id"]).strip()
    new_name = (req.branch_name or br["branch_name"]).upper()
    new_addr = (req.address if req.address is not None else br["address"]).upper()
    new_comp = (req.company if req.company is not None else br["company"]).upper()
    cur.execute("UPDATE branches SET branch_name = ?, address = ?, company = ? WHERE sol_id = ?", (new_name, new_addr, new_comp, br["sol_id"]))
    if new_sol != br["sol_id"]:
        cur.execute("UPDATE branches SET sol_id = ? WHERE sol_id = ?", (new_sol, br["sol_id"]))
        cur.execute("UPDATE users SET sol_id = ? WHERE sol_id = ?", (new_sol, br["sol_id"]))
    cur.execute("UPDATE users SET branch_name = ? WHERE sol_id = ?", (new_name, new_sol))
    conn.commit(); conn.close()
    return {"message": f"BRANCH {new_sol} UPDATED."}

@app.get("/api/users")
def list_users(authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT user_id, sol_id, branch_name, role, full_name, txn_limit, approval_limit, status FROM users ORDER BY user_id")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"users": rows}

@app.post("/api/users")
def create_user(req: CreateUserRequest, authorization: str = Header(None)):
    admin = verify_token(authorization)
    require_roles(admin, ["OPUSER", "ADMIN"])
    user_id = req.user_id.strip().upper()
    sol_id = req.sol_id.strip()
    role = req.role.strip().upper()
    if role not in ["OPUSER", "ADMIN", "MAKER", "CHECKER"]:
        raise HTTPException(status_code=400, detail="INVALID ROLE.")
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    if cur.fetchone():
        conn.close(); raise HTTPException(status_code=400, detail="USER EXISTS.")
    cur.execute("SELECT * FROM branches WHERE sol_id = ?", (sol_id,))
    br = cur.fetchone()
    if not br:
        conn.close(); raise HTTPException(status_code=400, detail="SOL NOT REGISTERED.")
    cur.execute("INSERT INTO users (user_id, password_hash, sol_id, branch_name, role, full_name, txn_limit, approval_limit, status, teller_cash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0)",
                (user_id, hash_pw(req.password), sol_id, br["branch_name"], role, req.full_name.upper(), req.txn_limit, req.approval_limit, req.status.upper()))
    log_audit(cur, "USER.CREATE", user_id, admin["user_id"])
    conn.commit(); conn.close()
    return {"message": f"USER {user_id} CREATED."}

@app.post("/api/update-user")
def update_user(req: UpdateUserRequest, authorization: str = Header(None)):
    admin = verify_token(authorization)
    require_roles(admin, ["OPUSER", "ADMIN"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (req.target_user.upper(),))
    u = cur.fetchone()
    if not u:
        conn.close(); raise HTTPException(status_code=404, detail="USER NOT FOUND.")
    updates, params = [], []
    for field, val in [("full_name", req.full_name), ("sol_id", req.sol_id), ("branch_name", req.branch_name),
                       ("role", req.role), ("txn_limit", req.txn_limit), ("approval_limit", req.approval_limit), ("status", req.status)]:
        if val is not None:
            updates.append(f"{field} = ?")
            params.append(val.upper() if isinstance(val, str) else val)
    if not updates:
        conn.close(); raise HTTPException(status_code=400, detail="NOTHING TO UPDATE.")
    params.append(req.target_user.upper())
    cur.execute(f"UPDATE users SET {', '.join(updates)} WHERE user_id = ?", params)
    log_audit(cur, "USER.EDIT", req.target_user.upper(), admin["user_id"])
    conn.commit(); conn.close()
    return {"message": f"USER {req.target_user.upper()} UPDATED."}

@app.post("/api/change-password")
def change_password(req: ChangePasswordRequest, authorization: str = Header(None)):
    admin = verify_token(authorization)
    require_roles(admin, ["OPUSER", "ADMIN"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (req.target_user.upper(),))
    if not cur.fetchone():
        conn.close(); raise HTTPException(status_code=404, detail="USER NOT FOUND.")
    cur.execute("UPDATE users SET password_hash = ? WHERE user_id = ?", (hash_pw(req.new_password), req.target_user.upper()))
    log_audit(cur, "USER.PASSWORD", req.target_user.upper(), admin["user_id"])
    conn.commit(); conn.close()
    return {"message": f"PASSWORD CHANGED FOR {req.target_user.upper()}."}

@app.post("/api/opening-balance")
def update_opening_balance(req: UpdateOpeningBalanceRequest, authorization: str = Header(None)):
    admin = verify_token(authorization)
    require_roles(admin, ["OPUSER"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (req.new_balance, req.account_id.upper()))
    diff = req.new_balance - acc["balance"]
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("ADJ-" + req.account_id.upper(), today_ad(), req.account_id.upper(), "CR" if diff >= 0 else "DR", abs(diff), req.new_balance, f"BALANCE ADJUSTED BY {admin['user_id']}", "SUPER ADMIN ADJUSTMENT", admin["user_id"], "OPUSER", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
    conn.commit(); conn.close()
    return {"message": f"BALANCE SET TO {req.new_balance:,.2f}."}

@app.post("/api/delete-account")
def delete_account(req: DeleteAccountRequest, authorization: str = Header(None)):
    admin = verify_token(authorization)
    require_roles(admin, ["OPUSER"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    if acc["balance"] != 0:
        conn.close(); raise HTTPException(status_code=400, detail="BALANCE MUST BE ZERO.")
    cur.execute("DELETE FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    cur.execute("DELETE FROM ledger WHERE account_id = ?", (req.account_id.upper(),))
    conn.commit(); conn.close()
    return {"message": f"ACCOUNT {req.account_id.upper()} DELETED."}

@app.get("/api/approvals")
def list_approvals(authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "CHECKER", "ADMIN"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM pending_approvals ORDER BY id DESC")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"approvals": rows}

@app.post("/api/approvals/action")
def approval_action(req: ApprovalActionRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "CHECKER", "ADMIN"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM pending_approvals WHERE id = ?", (req.approval_id,))
    ap = cur.fetchone()
    if not ap or ap["status"] != "PENDING":
        conn.close(); raise HTTPException(status_code=400, detail="APPROVAL NOT FOUND OR ALREADY PROCESSED.")
    action = req.action.upper()
    if action == "REJECT":
        cur.execute("UPDATE pending_approvals SET status = 'REJECTED', reviewed_by = ?, review_note = ? WHERE id = ?", (user["user_id"], req.note, req.approval_id))
        conn.commit(); conn.close()
        return {"message": f"APPROVAL #{req.approval_id} REJECTED."}
    payload = json.loads(ap["payload"])
    try:
        if ap["type"] == "TRANSFER":
            _execute_transfer(cur, payload["dr_acc"], payload["cr_acc"], payload["amount"], payload.get("remarks", "APPROVED"), payload.get("particulars", ""), ap["requested_by"], user["sol_id"])
        elif ap["type"] == "DEPOSIT":
            _execute_deposit(cur, payload["account_id"], payload["amount"], payload.get("remarks", "APPROVED"), payload.get("particulars", ""), ap["requested_by"], payload["sol_id"])
        elif ap["type"] == "WITHDRAW":
            _execute_withdraw(cur, payload["account_id"], payload["amount"], payload.get("remarks", "APPROVED"), payload.get("particulars", ""), ap["requested_by"], payload["sol_id"])
        elif ap["type"] == "OPEN_ACCOUNT":
            cur.execute("SELECT * FROM customers WHERE customer_id = ?", (payload["customer_id"],))
            cust = cur.fetchone()
            cur.execute("SELECT * FROM schemes WHERE scheme_code = ?", (payload["scheme_code"],))
            sch = cur.fetchone()
            if cust and sch:
                full_id, seq_str = next_account_number(cur, payload["sol_id"], cust["customer_no"])
                acct_type = "LOAN" if sch["scheme_category"] == "LOAN" else payload["account_type"]
                eff_rate = (current_base_rate(cur) + float(sch["premium"])) if sch["scheme_category"] == "LOAN" else float(sch["fixed_rate"])
                cur.execute("""INSERT INTO accounts (account_id, customer_id, customer_no, holder_name, address, sol_id, scheme_code, seq_no, account_type, currency, balance, opening_date, status, interest_rate, category, loan_principal, loan_term_months, maturity_date, lien_amount, remarks, last_accrual_date, accrued_interest)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, 'CUSTOMER', ?, ?, '', 0, '', ?, 0)""",
                    (full_id, payload["customer_id"], cust["customer_no"], cust["name"], cust["address"], payload["sol_id"], payload["scheme_code"], seq_str,
                     acct_type, payload.get("currency", "NPR"), payload.get("loan_principal", 0.0), today_ad(), eff_rate,
                     payload.get("loan_principal", 0.0), payload.get("loan_term_months", 0), today_ad()))
        elif ap["type"] == "CREATE_CUSTOMER":
            cur.execute("""INSERT INTO customers (customer_id, customer_no, name, address, dob, citizenship_no, id_issue_office, district, phone, email, occupation, father_name, mother_name, sol_id, kyc_status, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'VERIFIED', ?, ?)""",
                (payload["customer_id"], payload["customer_no"], payload["name"], payload["address"], payload["dob"],
                 payload["citizenship_no"], payload["id_issue_office"], payload["district"], payload["phone"], payload["email"],
                 payload["occupation"], payload["father_name"], payload["mother_name"], payload["sol_id"], ap["requested_by"], now_ad()))
        elif ap["type"] == "CLOSE_ACCOUNT":
            cur.execute("SELECT * FROM accounts WHERE account_id = ?", (payload["account_id"],))
            acc = cur.fetchone()
            if acc:
                accrued = round(acc["accrued_interest"] or 0, 2)
                if accrued > 0 and acc["account_type"] in ("SAVINGS", "CURRENT"):
                    tds_rate = 5.0 if acc["account_type"] == "SAVINGS" else 15.0
                    tds = round(accrued * tds_rate / 100.0, 2)
                    net = round(accrued - tds, 2)
                    tid = next_tran_id(cur); td = today_ad()
                    cur.execute("UPDATE accounts SET balance = balance + ?, accrued_interest = 0.0, status = 'CLOSED' WHERE account_id = ?", (net, acc["account_id"]))
                    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                (tid, td, acc["account_id"], "CR", net, net, f"FINAL INTEREST @ {payload.get('rate',0)}% (GROSS {accrued}, TDS {tds})", "ACCOUNT CLOSE", ap["requested_by"], user["user_id"], acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
                    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                (tid, td, user["sol_id"] + "9999990013", "CR", tds, tds, f"TDS {tds_rate}% ON FINAL INTEREST {acc['account_id']}", "ACCOUNT CLOSE TDS", ap["requested_by"], user["user_id"], user["sol_id"], "6666", "NPR", now_ad()))
                else:
                    cur.execute("UPDATE accounts SET status = 'CLOSED', accrued_interest = 0.0 WHERE account_id = ?", (acc["account_id"],))
                cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            ("CLOSE-" + payload["account_id"], today_ad(), acc["account_id"], "DR", 0.0, 0.0, f"ACCOUNT CLOSED — {payload.get('reason','')}", payload.get("reason", ""), ap["requested_by"], user["user_id"], acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
    except HTTPException as ex:
        conn.close(); raise ex
    cur.execute("UPDATE pending_approvals SET status = 'APPROVED', reviewed_by = ?, review_note = ? WHERE id = ?", (user["user_id"], req.note, req.approval_id))
    track_activity(cur, user, "APPROVAL.APPROVE", ap["type"], f"#{req.approval_id} approved")
    conn.commit(); conn.close()
    return {"message": f"APPROVAL #{req.approval_id} ({ap['type']}) APPROVED."}

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)