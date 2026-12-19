import os
import json
import math
import hashlib
import secrets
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

# ============ DATABASE LAYER (Neon Postgres if DATABASE_URL, else SQLite) ============
DATABASE_URL = os.environ.get("DATABASE_URL", "")
DB_NAME = os.environ.get("DB_NAME", "nepfosys.db")
USE_POSTGRES = bool(DATABASE_URL)

if USE_POSTGRES:
    import psycopg2
    def get_db():
        return psycopg2.connect(DATABASE_URL)
else:
    import sqlite3
    def get_db():
        conn = sqlite3.connect(DB_NAME)
        conn.row_factory = sqlite3.Row
        return conn

AUTO_PK = "SERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"

class DBC:
    """Unified cursor: works for both sqlite3 and psycopg2. Translates ? -> %s."""
    def __init__(self, conn):
        self.conn = conn
        self.cur = conn.cursor()
    def execute(self, sql, params=()):
        if USE_POSTGRES:
            sql = sql.replace("?", "%s")
        self.cur.execute(sql, params)
        return self.cur
    def fetchone(self):
        row = self.cur.fetchone()
        if row is None:
            return None
        if USE_POSTGRES:
            cols = [d[0] for d in self.cur.description]
            return dict(zip(cols, row))
        return dict(row)
    def fetchall(self):
        rows = self.cur.fetchall()
        if USE_POSTGRES:
            cols = [d[0] for d in self.cur.description]
            return [dict(zip(cols, r)) for r in rows]
        return [dict(r) for r in rows]
    def commit(self):
        self.conn.commit()
    def close(self):
        try: self.cur.close()
        finally: self.conn.close()

ACTIVE_SESSIONS = {}

def today_ad(): return datetime.now().strftime("%d-%m-%Y")
def now_ad(): return datetime.now().strftime("%d-%m-%Y %H:%M:%S")
def month_key_ad(): return datetime.now().strftime("%m-%Y")
BOD_DATE = today_ad()

def parse_ad_date(s: str):
    if not s: return None
    s = s.strip()
    for fmt in ("%d-%m-%Y", "%Y-%m-%d"):
        try: return datetime.strptime(s, fmt).date()
        except ValueError: pass
    return None

def days_between(d1: date, d2: date): return max(0, (d2 - d1).days)
def hash_pw(pw: str) -> str: return hashlib.sha256(pw.encode()).hexdigest()

def shorten_name(name: str, max_len: int = 20) -> str:
    if not name: return ""
    words = name.strip().split()
    if not words: return ""
    titled = [w.capitalize() for w in words]
    if len(words) == 1: return titled[0][:max_len]
    first = titled[0]
    initials = " ".join(w[0].upper() + "." for w in titled[1:])
    cand = f"{first} {initials}".strip()
    return cand if len(cand) <= max_len else f"{first[:max_len - len(initials) - 2]} {initials}"


# ============ INIT DB ============
def init_db():
    conn = get_db()
    cur = DBC(conn)
    try:
        cur.execute("""CREATE TABLE IF NOT EXISTS branches (
            sol_id TEXT PRIMARY KEY, branch_name TEXT NOT NULL,
            address TEXT DEFAULT '', company TEXT DEFAULT 'NEPAL BANK LTD')""")
        cur.execute("""CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY, password_hash TEXT NOT NULL,
            sol_id TEXT NOT NULL, branch_name TEXT NOT NULL, role TEXT NOT NULL,
            full_name TEXT DEFAULT '', txn_limit REAL DEFAULT 50000.0,
            approval_limit REAL DEFAULT 50000.0, status TEXT DEFAULT 'ACTIVE',
            teller_cash REAL DEFAULT 0.0)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS customers (
            customer_id TEXT PRIMARY KEY, customer_no INTEGER UNIQUE,
            name TEXT NOT NULL, address TEXT DEFAULT '', dob TEXT DEFAULT '',
            citizenship_no TEXT DEFAULT '', id_issue_office TEXT DEFAULT '',
            district TEXT DEFAULT '', phone TEXT DEFAULT '', email TEXT DEFAULT '',
            occupation TEXT DEFAULT '', father_name TEXT DEFAULT '',
            mother_name TEXT DEFAULT '', sol_id TEXT NOT NULL,
            kyc_status TEXT DEFAULT 'VERIFIED', created_by TEXT DEFAULT '',
            created_at TEXT DEFAULT '')""")
        cur.execute("""CREATE TABLE IF NOT EXISTS schemes (
            scheme_code TEXT PRIMARY KEY, scheme_name TEXT NOT NULL,
            scheme_category TEXT NOT NULL DEFAULT 'SAVINGS',
            fixed_rate REAL DEFAULT 0.0, premium REAL DEFAULT 0.0,
            tds_rate REAL DEFAULT 5.0, min_balance REAL DEFAULT 0.0,
            status TEXT DEFAULT 'ACTIVE')""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS base_rate_history (
            id {AUTO_PK}, month_key TEXT NOT NULL, base_rate REAL NOT NULL,
            changed_by TEXT, changed_at TEXT)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS accounts (
            account_id TEXT PRIMARY KEY, customer_id TEXT DEFAULT '',
            customer_no INTEGER DEFAULT 0, holder_name TEXT NOT NULL,
            address TEXT DEFAULT '', sol_id TEXT NOT NULL, scheme_code TEXT NOT NULL,
            seq_no TEXT NOT NULL, account_type TEXT NOT NULL DEFAULT 'SAVINGS',
            currency TEXT DEFAULT 'NPR', balance REAL NOT NULL DEFAULT 0.0,
            opening_date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ACTIVE',
            interest_rate REAL DEFAULT 0.0, category TEXT DEFAULT 'CUSTOMER',
            loan_principal REAL DEFAULT 0.0, loan_term_months INTEGER DEFAULT 0,
            maturity_date TEXT DEFAULT '', lien_amount REAL DEFAULT 0.0,
            remarks TEXT DEFAULT '', last_accrual_date TEXT DEFAULT '',
            accrued_interest REAL DEFAULT 0.0)""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS ledger (
            id {AUTO_PK}, tran_id TEXT NOT NULL, tran_date TEXT NOT NULL,
            account_id TEXT NOT NULL, dr_cr TEXT NOT NULL, amount REAL NOT NULL,
            running_bal REAL NOT NULL, particulars TEXT NOT NULL,
            remarks TEXT DEFAULT '', posted_by TEXT NOT NULL,
            approved_by TEXT DEFAULT 'SYSTEM', sol_id TEXT DEFAULT '',
            scheme_code TEXT DEFAULT '', currency TEXT DEFAULT 'NPR',
            created_at TEXT DEFAULT '')""")
        cur.execute("""CREATE TABLE IF NOT EXISTS account_seq (
            sol_id TEXT NOT NULL, customer_no INTEGER NOT NULL,
            last_seq INTEGER NOT NULL DEFAULT 9,
            PRIMARY KEY (sol_id, customer_no))""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS pending_approvals (
            id {AUTO_PK}, type TEXT NOT NULL, payload TEXT NOT NULL,
            requested_by TEXT NOT NULL, requested_at TEXT NOT NULL,
            status TEXT DEFAULT 'PENDING', reviewed_by TEXT DEFAULT '',
            review_note TEXT DEFAULT '')""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS audit_log (
            id {AUTO_PK}, action TEXT NOT NULL, details TEXT,
            performed_by TEXT, performed_at TEXT)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS day_status (
            sol_id TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'OPEN',
            last_open TEXT DEFAULT '', last_close TEXT DEFAULT '')""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS cheque_requests (
            id {AUTO_PK}, account_id TEXT NOT NULL, leaves INTEGER NOT NULL,
            start_no TEXT DEFAULT '', status TEXT DEFAULT 'REQUESTED',
            requested_by TEXT, requested_at TEXT)""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS stop_payments (
            id {AUTO_PK}, account_id TEXT NOT NULL, cheque_no TEXT NOT NULL,
            reason TEXT DEFAULT '', status TEXT DEFAULT 'ACTIVE',
            requested_by TEXT, requested_at TEXT)""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS standing_instructions (
            id {AUTO_PK}, from_account TEXT NOT NULL, to_account TEXT NOT NULL,
            amount REAL NOT NULL, frequency TEXT NOT NULL, next_date TEXT NOT NULL,
            remarks TEXT DEFAULT '', status TEXT DEFAULT 'ACTIVE',
            created_by TEXT, created_at TEXT)""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS activity_track (
            id {AUTO_PK}, user_id TEXT, role TEXT, action TEXT,
            target TEXT, details TEXT, ip TEXT DEFAULT '', created_at TEXT)""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS alerts_log (
            id {AUTO_PK}, channel TEXT DEFAULT 'SMS', target TEXT,
            message TEXT, status TEXT DEFAULT 'SENT', created_at TEXT)""")
        cur.commit()

        # ---- Seed branches ----
        if cur.execute("SELECT COUNT(*) as c FROM branches").fetchone()["c"] == 0:
            for b in [("1001", "KATHMANDU MAIN BRANCH", "Kamaladi, Kathmandu", "NEPAL BANK LTD"),
                      ("1002", "THAPATHALI BRANCH", "Thapathali, Kathmandu", "NEPAL BANK LTD")]:
                cur.execute("INSERT INTO branches VALUES (?,?,?,?)", b)
            cur.commit()

        # ---- Seed users ----
        if cur.execute("SELECT COUNT(*) as c FROM users").fetchone()["c"] == 0:
            users = [
                ("OPUSER", hash_pw("op123"), "1001", "KATHMANDU MAIN BRANCH", "OPUSER", "SUPER ADMIN (OP USER)", 999999999, 999999999, "ACTIVE", 0),
                ("ADMIN", hash_pw("admin123"), "1001", "KATHMANDU MAIN BRANCH", "ADMIN", "BRANCH ADMIN", 500000, 500000, "ACTIVE", 0),
                ("TELLER01", hash_pw("finacle123"), "1001", "KATHMANDU MAIN BRANCH", "MAKER", "HEAD TELLER", 50000, 50000, "ACTIVE", 0),
                ("TELLER02", hash_pw("finacle123"), "1002", "THAPATHALI BRANCH", "MAKER", "TELLER THAPATHALI", 50000, 50000, "ACTIVE", 0),
                ("MANAGER1", hash_pw("admin123"), "1001", "KATHMANDU MAIN BRANCH", "CHECKER", "BRANCH MANAGER", 500000, 500000, "ACTIVE", 0),
            ]
            for u in users:
                cur.execute("INSERT INTO users (user_id, password_hash, sol_id, branch_name, role, full_name, txn_limit, approval_limit, status, teller_cash) VALUES (?,?,?,?,?,?,?,?,?,?)", u)
            cur.commit()

        # ---- Seed base rate ----
        if cur.execute("SELECT COUNT(*) as c FROM base_rate_history").fetchone()["c"] == 0:
            cur.execute("INSERT INTO base_rate_history (month_key, base_rate, changed_by, changed_at) VALUES (?,?,?,?)", (month_key_ad(), 8.50, "SYSTEM", now_ad()))
            cur.commit()

        # ---- Seed schemes ----
        if cur.execute("SELECT COUNT(*) as c FROM schemes").fetchone()["c"] == 0:
            schemes = [
                ("5012", "SAVING ACCOUNT", "SAVINGS", 7.0, 0, 5.0, 100.0),
                ("5013", "SALARY ACCOUNT", "SAVINGS", 7.5, 0, 5.0, 0.0),
                ("5014", "SAVING PREMIUM ACCOUNT", "SAVINGS", 8.25, 0, 5.0, 1000.0),
                ("5020", "CURRENT ACCOUNT", "CURRENT", 0, 0, 15.0, 5000.0),
                ("7001", "HOME LOAN", "LOAN", 0, 2.0, 15.0, 0),
                ("7002", "MORTGAGE LOAN", "LOAN", 0, 3.0, 15.0, 0),
                ("7003", "AUTO LOAN", "LOAN", 0, 2.5, 15.0, 0),
                ("7004", "PERSONAL LOAN", "LOAN", 0, 4.0, 15.0, 0),
                ("8001", "FIXED DEPOSIT", "FD", 0, 0, 5.0, 0),
                ("9999", "CASH VAULT (INTERNAL)", "INTERNAL", 0, 0, 0, 0),
                ("8888", "RECONCILIATION", "INTERNAL", 0, 0, 0, 0),
                ("7777", "NRB ACCOUNT", "INTERNAL", 0, 0, 0, 0),
                ("6666", "TDS PAYABLE", "INTERNAL", 0, 0, 0, 0),
            ]
            for s in schemes:
                cur.execute("INSERT INTO schemes VALUES (?,?,?,?,?,?,?, 'ACTIVE')", s)
            cur.commit()

        # ---- Seed day_status ----
        if cur.execute("SELECT COUNT(*) as c FROM day_status").fetchone()["c"] == 0:
            cur.execute("INSERT INTO day_status VALUES (?, 'OPEN', ?, '')", ("1001", now_ad()))
            cur.execute("INSERT INTO day_status VALUES (?, 'OPEN', ?, '')", ("1002", now_ad()))
            cur.commit()

        # ---- Seed accounts: NRB 100,000,000 CR, Vault 1,000,000 DR ----
        if cur.execute("SELECT COUNT(*) as c FROM accounts").fetchone()["c"] == 0:
            internals = [
                ("10019999990010", "INTERNAL", 0, "KATHMANDU MAIN CASH VAULT (NPR)", "KATHMANDU MAIN VAULT, NEPAL", "1001", "9999", "0010", "CASH", "NPR", 1000000.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", BOD_DATE, 0),
                ("10019999990011", "INTERNAL", 0, "RECONCILIATION ACCOUNT", "HEAD OFFICE, KATHMANDU", "1001", "8888", "0010", "RECON", "NPR", 0.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", BOD_DATE, 0),
                ("10019999990012", "INTERNAL", 0, "NRB ACCOUNT", "NEPAL RASTRA BANK, KATHMANDU", "1001", "7777", "0010", "NRB", "NPR", 100000000.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", BOD_DATE, 0),
                ("10019999990013", "INTERNAL", 0, "TDS PAYABLE ACCOUNT", "HEAD OFFICE, KATHMANDU", "1001", "6666", "0010", "TDS", "NPR", 0.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", BOD_DATE, 0),
                ("10019999990110", "INTERNAL", 0, "KATHMANDU MAIN CASH VAULT (USD)", "KATHMANDU MAIN VAULT, NEPAL", "1001", "9999", "0110", "CASH", "USD", 100000.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", BOD_DATE, 0),
                ("10029999990010", "INTERNAL", 0, "THAPATHALI CASH VAULT (NPR)", "THAPATHALI, KATHMANDU", "1002", "9999", "0010", "CASH", "NPR", 1000000.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", BOD_DATE, 0),
                ("10029999990012", "INTERNAL", 0, "THAPATHALI NRB ACCOUNT", "NEPAL RASTRA BANK, KATHMANDU", "1002", "7777", "0010", "NRB", "NPR", 100000000.00, BOD_DATE, "ACTIVE", 0.0, "INTERNAL", 0, 0, "", 0, "", BOD_DATE, 0),
            ]
            for a in internals:
                cur.execute("""INSERT INTO accounts (account_id, customer_id, customer_no, holder_name, address, sol_id, scheme_code, seq_no, account_type, currency, balance, opening_date, status, interest_rate, category, loan_principal, loan_term_months, maturity_date, lien_amount, remarks, last_accrual_date, accrued_interest) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", a)

            initial_ledger = [
                ("S1001", BOD_DATE, "10019999990010", "DR", 1000000.00, 1000000.00, "CASH IN VAULT OPENING (DEBIT)", "", "SYSTEM", "SYSTEM", "1001", "9999", "NPR", now_ad()),
                ("S1002", BOD_DATE, "10019999990012", "CR", 100000000.00, 100000000.00, "NRB ACCOUNT OPENING (CREDIT)", "", "SYSTEM", "SYSTEM", "1001", "7777", "NPR", now_ad()),
                ("S1003", BOD_DATE, "10019999990110", "DR", 100000.00, 100000.00, "USD CASH VAULT OPENING", "", "SYSTEM", "SYSTEM", "1001", "9999", "USD", now_ad()),
                ("S1004", BOD_DATE, "10029999990010", "DR", 1000000.00, 1000000.00, "CASH IN VAULT OPENING (DEBIT)", "", "SYSTEM", "SYSTEM", "1002", "9999", "NPR", now_ad()),
                ("S1005", BOD_DATE, "10029999990012", "CR", 100000000.00, 100000000.00, "NRB ACCOUNT OPENING (CREDIT)", "", "SYSTEM", "SYSTEM", "1002", "7777", "NPR", now_ad()),
            ]
            for e in initial_ledger:
                cur.execute("""INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", e)
            cur.commit()
        cur.commit()
    finally:
        cur.close()

init_db()

# ============ MODELS ============
class LoginRequest(BaseModel):
    user_id: str; password: str

class CustomerCreateRequest(BaseModel):
    name: str; address: str = ""; dob: str = ""; citizenship_no: str = ""
    id_issue_office: str = ""; district: str = ""; phone: str = ""
    email: str = ""; occupation: str = ""; father_name: str = ""
    mother_name: str = ""; sol_id: str = "1001"

class SchemeCreateRequest(BaseModel):
    scheme_code: str; scheme_name: str; scheme_category: str = "SAVINGS"
    fixed_rate: float = 7.0; premium: float = 0.0
    tds_rate: float = 5.0; min_balance: float = 0.0

class BaseRateChangeRequest(BaseModel):
    base_rate: float; month_key: str = ""

class OpenAccountRequest(BaseModel):
    customer_id: str; sol_id: str; scheme_code: str
    account_type: str = "SAVINGS"; currency: str = "NPR"
    loan_principal: float = 0.0; loan_term_months: int = 0

class FDAccountRequest(BaseModel):
    customer_id: str; sol_id: str; principal: float
    tenure_months: int; interest_rate: float

class DepositWithdrawRequest(BaseModel):
    account_id: str; amount: float; remarks: str; particulars: str = ""

class TransactionRequest(BaseModel):
    dr_acc: str; cr_acc: str; amount: float; remarks: str; particulars: str = ""

class LoanRepayRequest(BaseModel):
    account_id: str; amount: float; remarks: str

class LoanPayoffRequest(BaseModel):
    account_id: str; source_account: str; remarks: str

class CloseAccountRequest(BaseModel):
    account_id: str; reason: str = ""

class ApprovalActionRequest(BaseModel):
    approval_id: int; action: str; note: str = ""

class PostInterestRequest(BaseModel):
    quarter_month: str

class StatementRangeRequest(BaseModel):
    account_id: str; from_date: str = ""; to_date: str = ""

class BalanceCertificateRequest(BaseModel):
    account_id: str; currency: str = "NPR"; exchange_rate: float = 1.0

class ChequePrintRequest(BaseModel):
    account_id: str; payee: str; amount: float
    amount_words: str = ""; cheque_no: str = ""
    cheque_date: str = ""; bearer: bool = False

class ChequeRequestModel(BaseModel):
    account_id: str; leaves: int; start_no: str = ""

class StopPaymentModel(BaseModel):
    account_id: str; cheque_no: str; reason: str = ""

class StandingInstructionModel(BaseModel):
    from_account: str; to_account: str; amount: float
    frequency: str; next_date: str; remarks: str = ""

class DailyReportRequest(BaseModel):
    user_id: str = ""; sol_id: str = ""; date_str: str = ""

class CreateBranchRequest(BaseModel):
    sol_id: str; branch_name: str; address: str = ""; company: str = "NEPAL BANK LTD"

class UpdateBranchRequest(BaseModel):
    original_sol_id: str; sol_id: str = None; branch_name: str = None
    address: str = None; company: str = None

class CreateUserRequest(BaseModel):
    user_id: str; password: str; sol_id: str; role: str
    full_name: str = ""; txn_limit: float = 50000.0
    approval_limit: float = 50000.0; status: str = "ACTIVE"

class UpdateUserRequest(BaseModel):
    target_user: str; full_name: str = None; sol_id: str = None
    branch_name: str = None; role: str = None; txn_limit: float = None
    approval_limit: float = None; status: str = None

class ChangePasswordRequest(BaseModel):
    target_user: str; new_password: str

class SelfChangePasswordRequest(BaseModel):
    old_password: str; new_password: str

class UpdateOpeningBalanceRequest(BaseModel):
    account_id: str; new_balance: float

class DeleteAccountRequest(BaseModel):
    account_id: str

# ============ HELPERS ============
def verify_token(authorization: str = Header(None)):
    if not authorization or authorization not in ACTIVE_SESSIONS:
        raise HTTPException(status_code=401, detail="SESSION EXPIRED OR UNAUTHORIZED.")
    return ACTIVE_SESSIONS[authorization]

def require_roles(session, allowed_roles):
    if session["role"] not in allowed_roles:
        raise HTTPException(status_code=403, detail=f"ACCESS DENIED. REQUIRED ROLE: {', '.join(allowed_roles)}.")

def next_tran_id(cur):
    row = cur.execute("SELECT COUNT(*) as c FROM ledger").fetchone()
    return f"S{5000 + row['c']}"

def next_account_number(cur, sol_id: str, customer_no: int):
    row = cur.execute("SELECT last_seq FROM account_seq WHERE sol_id = ? AND customer_no = ?", (sol_id, customer_no)).fetchone()
    if row:
        next_seq = row["last_seq"] + 1
        cur.execute("UPDATE account_seq SET last_seq = ? WHERE sol_id = ? AND customer_no = ?", (next_seq, sol_id, customer_no))
    else:
        next_seq = 10
        cur.execute("INSERT INTO account_seq (sol_id, customer_no, last_seq) VALUES (?, ?, ?)", (sol_id, customer_no, 10))
    seq_str = f"{next_seq:04d}"
    return f"{sol_id}{customer_no:06d}{seq_str}", seq_str

def next_customer(cur):
    row = cur.execute("SELECT COALESCE(MAX(customer_no), 100000) as mx FROM customers").fetchone()
    next_no = (row["mx"] or 100000) + 1
    return next_no, f"{next_no:06d}"

def current_base_rate(cur):
    row = cur.execute("SELECT base_rate FROM base_rate_history ORDER BY id DESC LIMIT 1").fetchone()
    return round(row["base_rate"], 2) if row else 8.50

def effective_rate(cur, account):
    sch = cur.execute("SELECT * FROM schemes WHERE scheme_code = ?", (account["scheme_code"],)).fetchone()
    if not sch:
        return round(account["interest_rate"] or 0.0, 2)
    if sch["scheme_category"] == "LOAN":
        return round(current_base_rate(cur) + float(sch["premium"]), 2)
    return round(float(sch["fixed_rate"]), 2)

def queue_pending(cur, ptype, payload_json, requested_by):
    cur.execute("INSERT INTO pending_approvals (type, payload, requested_by, requested_at, status) VALUES (?,?,?,?,'PENDING')", (ptype, payload_json, requested_by, now_ad()))

def log_audit(cur, action, details, performed_by):
    cur.execute("INSERT INTO audit_log (action, details, performed_by, performed_at) VALUES (?,?,?,?)", (action, details, performed_by, now_ad()))

def track_activity(cur, user, action, target, details):
    cur.execute("INSERT INTO activity_track (user_id, role, action, target, details, created_at) VALUES (?,?,?,?,?,?)", (user["user_id"], user["role"], action, target, details, now_ad()))

def ensure_day_open(cur, sol_id):
    row = cur.execute("SELECT status FROM day_status WHERE sol_id = ?", (sol_id,)).fetchone()
    if row and row["status"] == "CLOSED":
        raise HTTPException(status_code=400, detail="DAY IS CLOSED. PERFORM DAY OPEN FIRST.")

def needs_approval_for(user):
    return user["role"] not in ("OPUSER",)

def vault_for_currency(cur, sol_id: str, currency: str):
    v = cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type = 'CASH' AND currency = ? AND status = 'ACTIVE' LIMIT 1", (sol_id, currency)).fetchone()
    if v: return v
    return cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type = 'CASH' AND status = 'ACTIVE' LIMIT 1", (sol_id,)).fetchone()

# ============ ROUTES ============
@app.get("/")
def serve_ui(): return FileResponse("index.html")

@app.post("/api/login")
def login(req: LoginRequest):
    conn = get_db(); cur = DBC(conn)
    try:
        user = cur.execute("SELECT * FROM users WHERE user_id = ? AND password_hash = ? AND status = 'ACTIVE'", (req.user_id.upper(), hash_pw(req.password))).fetchone()
        if not user:
            raise HTTPException(status_code=401, detail="INVALID USER ID OR PASSWORD.")
        token = secrets.token_hex(16)
        sess = {"user_id": user["user_id"], "sol_id": user["sol_id"], "branch_name": user["branch_name"],
                "role": user["role"], "full_name": user["full_name"], "txn_limit": user["txn_limit"],
                "approval_limit": user["approval_limit"], "bod_date": BOD_DATE}
        ACTIVE_SESSIONS[token] = sess
        track_activity(cur, sess, "LOGIN", user["user_id"], f"Login from SOL {user['sol_id']}")
        cur.commit()
        return {"token": token, "session": sess}
    finally:
        cur.close()

@app.post("/api/logout")
def logout(authorization: str = Header(None)):
    if authorization in ACTIVE_SESSIONS:
        sess = ACTIVE_SESSIONS[authorization]
        conn = get_db(); cur = DBC(conn)
        track_activity(cur, sess, "LOGOUT", sess["user_id"], "")
        cur.commit(); cur.close()
        del ACTIVE_SESSIONS[authorization]
    return {"status": "LOGGED OUT"}

@app.post("/api/change-my-password")
def change_my_password(req: SelfChangePasswordRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        row = cur.execute("SELECT * FROM users WHERE user_id = ?", (user["user_id"],)).fetchone()
        if not row or row["password_hash"] != hash_pw(req.old_password):
            raise HTTPException(status_code=400, detail="OLD PASSWORD INCORRECT.")
        cur.execute("UPDATE users SET password_hash = ? WHERE user_id = ?", (hash_pw(req.new_password), user["user_id"]))
        track_activity(cur, user, "PASSWORD.CHANGE", user["user_id"], "Self password change")
        cur.commit()
        return {"message": "YOUR PASSWORD HAS BEEN CHANGED."}
    finally:
        cur.close()

# ---------- CUSTOMERS ----------
@app.get("/api/customers")
def list_customers(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        rows = cur.execute("SELECT * FROM customers ORDER BY customer_no").fetchall()
        return {"customers": rows}
    finally:
        cur.close()

@app.post("/api/customers")
def create_customer(req: CustomerCreateRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if not req.name.strip(): raise HTTPException(status_code=400, detail="CUSTOMER NAME REQUIRED.")
    conn = get_db(); cur = DBC(conn)
    try:
        cno, cid = next_customer(cur)
        if needs_approval_for(user):
            payload = json.dumps({"customer_id": cid, "customer_no": cno, "name": req.name.upper(), "address": req.address.upper(),
                "dob": req.dob, "citizenship_no": req.citizenship_no.upper(), "id_issue_office": req.id_issue_office.upper(),
                "district": req.district.upper(), "phone": req.phone, "email": req.email, "occupation": req.occupation.upper(),
                "father_name": req.father_name.upper(), "mother_name": req.mother_name.upper(), "sol_id": req.sol_id})
            queue_pending(cur, "CREATE_CUSTOMER", payload, user["user_id"])
            track_activity(cur, user, "CUSTOMER.CREATE.REQUEST", cid, f"Queued: {req.name.upper()}")
            cur.commit()
            return {"message": f"CUSTOMER CREATION FOR {req.name.upper()} QUEUED FOR CHECKER APPROVAL (INAU)."}
        cur.execute("""INSERT INTO customers (customer_id, customer_no, name, address, dob, citizenship_no, id_issue_office, district, phone, email, occupation, father_name, mother_name, sol_id, kyc_status, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'VERIFIED',?,?)""",
            (cid, cno, req.name.upper(), req.address.upper(), req.dob, req.citizenship_no.upper(), req.id_issue_office.upper(),
             req.district.upper(), req.phone, req.email, req.occupation.upper(), req.father_name.upper(), req.mother_name.upper(),
             req.sol_id, user["user_id"], now_ad()))
        track_activity(cur, user, "CUSTOMER.CREATE", cid, req.name.upper())
        cur.commit()
        return {"message": f"CUSTOMER ID {cid} CREATED FOR {req.name.upper()}.", "customer_id": cid}
    finally:
        cur.close()

@app.get("/api/customers/{customer_id}")
def get_customer(customer_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        c = cur.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id.upper(),)).fetchone()
        if not c: raise HTTPException(status_code=404, detail="CUSTOMER NOT FOUND.")
        accs = cur.execute("SELECT * FROM accounts WHERE customer_id = ? ORDER BY account_id", (customer_id.upper(),)).fetchall()
        return {"customer": c, "accounts": accs}
    finally:
        cur.close()

# ---------- SCHEMES & BASE RATE ----------
@app.get("/api/schemes")
def list_schemes(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        schemes = cur.execute("SELECT * FROM schemes ORDER BY scheme_category, scheme_code").fetchall()
        return {"schemes": schemes, "current_base_rate": current_base_rate(cur), "month_key": month_key_ad()}
    finally:
        cur.close()

@app.post("/api/schemes")
def create_scheme(req: SchemeCreateRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER"])
    code = req.scheme_code.strip().upper()
    if len(code) != 4: raise HTTPException(status_code=400, detail="SCHEME CODE MUST BE 4 CHARS.")
    conn = get_db(); cur = DBC(conn)
    try:
        if cur.execute("SELECT 1 FROM schemes WHERE scheme_code = ?", (code,)).fetchone():
            raise HTTPException(status_code=400, detail="SCHEME EXISTS.")
        cur.execute("INSERT INTO schemes VALUES (?,?,?,?,?,?,?,'ACTIVE')",
                    (code, req.scheme_name.upper(), req.scheme_category.upper(), req.fixed_rate, req.premium, req.tds_rate, req.min_balance))
        cur.commit()
        return {"message": f"SCHEME {code} CREATED."}
    finally:
        cur.close()

@app.get("/api/base-rate")
def get_base_rate(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        hist = cur.execute("SELECT * FROM base_rate_history ORDER BY id DESC LIMIT 24").fetchall()
        return {"current_base_rate": current_base_rate(cur), "month_key": month_key_ad(), "history": hist}
    finally:
        cur.close()

@app.post("/api/base-rate")
def set_base_rate(req: BaseRateChangeRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER"])
    mk = req.month_key.strip() or month_key_ad()
    conn = get_db(); cur = DBC(conn)
    try:
        cur.execute("INSERT INTO base_rate_history (month_key, base_rate, changed_by, changed_at) VALUES (?,?,?,?)", (mk, req.base_rate, user["user_id"], now_ad()))
        cur.commit()
        return {"message": f"BASE RATE FOR {mk} SET TO {req.base_rate:.2f}%."}
    finally:
        cur.close()

# ---------- DAY OPEN/CLOSE + DAILY ACCRUAL ----------
@app.get("/api/day-status/{sol_id}")
def get_day_status(sol_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        row = cur.execute("SELECT * FROM day_status WHERE sol_id = ?", (sol_id,)).fetchone()
        v = vault_for_currency(cur, sol_id, "NPR")
        return {"sol_id": sol_id, "status": row["status"] if row else "OPEN",
                "last_open": row["last_open"] if row else "", "last_close": row["last_close"] if row else "",
                "vault_debit_balance": round(v["balance"], 2) if v else 0.0}
    finally:
        cur.close()

@app.post("/api/day-open")
def day_open(authorization: str = Header(None)):
    user = verify_token(authorization)
    sol = user["sol_id"]
    conn = get_db(); cur = DBC(conn)
    try:
        cur.execute("INSERT OR REPLACE INTO day_status (sol_id, status, last_open, last_close) VALUES (?, 'OPEN', ?, COALESCE((SELECT last_close FROM day_status WHERE sol_id=?), ''))", (sol, now_ad(), sol))
        track_activity(cur, user, "DAY.OPEN", sol, "")
        cur.commit()
        return {"message": f"DAY OPENED FOR SOL {sol} ({today_ad()})."}
    finally:
        cur.close()

@app.post("/api/day-close")
def day_close(authorization: str = Header(None)):
    user = verify_token(authorization)
    sol = user["sol_id"]
    conn = get_db(); cur = DBC(conn)
    try:
        accs = cur.execute("SELECT * FROM accounts WHERE category='CUSTOMER' AND status='ACTIVE'").fetchall()
        cnt = 0
        for acc in accs:
            if acc["balance"] <= 0 and acc["account_type"] != "LOAN": continue
            last_acc = parse_ad_date(acc["last_accrual_date"] or "")
            today = date.today()
            days = days_between(last_acc, today) if last_acc else 1
            if days <= 0: days = 1
            rate = effective_rate(cur, acc)
            daily = acc["balance"] * (rate / 100.0) / 365.0
            add = round(daily * days, 2)
            new_accr = round((acc["accrued_interest"] or 0) + add, 2)
            cur.execute("UPDATE accounts SET accrued_interest = ?, last_accrual_date = ? WHERE account_id = ?", (new_accr, today_ad(), acc["account_id"]))
            cnt += 1
        # sweep NPR vault to NRB
        vault = vault_for_currency(cur, sol, "NPR")
        nrb = cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type = 'NRB' LIMIT 1", (sol,)).fetchone()
        if vault and vault["balance"] != 0 and nrb:
            sweep = round(vault["balance"], 2)
            new_nrb = round(nrb["balance"] + sweep, 2)
            cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_nrb, nrb["account_id"]))
            cur.execute("UPDATE accounts SET balance = 0.0 WHERE account_id = ?", (vault["account_id"],))
            tid = next_tran_id(cur)
            cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (tid, today_ad(), vault["account_id"], "CR", sweep, 0.0, "DAY CLOSE SWEEP TO NRB", "AUTO", user["user_id"], "APPROVED", sol, "9999", "NPR", now_ad()))
            cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (tid, today_ad(), nrb["account_id"], "DR", sweep, new_nrb, "DAY CLOSE FROM VAULT", "AUTO", user["user_id"], "APPROVED", sol, "7777", "NPR", now_ad()))
        cur.execute("INSERT OR REPLACE INTO day_status (sol_id, status, last_open, last_close) VALUES (?, 'CLOSED', COALESCE((SELECT last_open FROM day_status WHERE sol_id=?), ''), ?)", (sol, sol, now_ad()))
        track_activity(cur, user, "DAY.CLOSE", sol, f"Accrual {cnt} accounts")
        cur.commit()
        return {"message": f"DAY CLOSED FOR SOL {sol}. Daily interest accrual posted for {cnt} accounts. Vault swept to NRB."}
    finally:
        cur.close()

@app.get("/api/teller-cash")
def get_teller_cash(authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        v = vault_for_currency(cur, user["sol_id"], "NPR")
        ds = cur.execute("SELECT status FROM day_status WHERE sol_id = ?", (user["sol_id"],)).fetchone()
        return {"vault_debit_balance": round(v["balance"], 2) if v else 0.0,
                "teller_cash_debit_balance": 0.0,
                "day_status": ds["status"] if ds else "OPEN"}
    finally:
        cur.close()

# ---------- ROLE CENTER ----------
@app.get("/api/role-center")
def role_center(authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        total_deposits = cur.execute("SELECT SUM(balance) as t FROM accounts WHERE category='CUSTOMER' AND account_type IN ('SAVINGS','CURRENT')").fetchone()["t"] or 0
        total_loans = cur.execute("SELECT SUM(balance) as t FROM accounts WHERE category='CUSTOMER' AND account_type='LOAN'").fetchone()["t"] or 0
        total_fd = cur.execute("SELECT SUM(balance) as t FROM accounts WHERE category='CUSTOMER' AND account_type='FD'").fetchone()["t"] or 0
        total_cash = cur.execute("SELECT SUM(balance) as t FROM accounts WHERE account_type='CASH'").fetchone()["t"] or 0
        total_nrb = cur.execute("SELECT SUM(balance) as t FROM accounts WHERE account_type='NRB'").fetchone()["t"] or 0
        total_tds = cur.execute("SELECT SUM(balance) as t FROM accounts WHERE account_type='TDS'").fetchone()["t"] or 0
        pending = cur.execute("SELECT COUNT(*) as c FROM pending_approvals WHERE status='PENDING'").fetchone()["c"]
        total_customers = cur.execute("SELECT COUNT(*) as c FROM customers").fetchone()["c"]
        ds = cur.execute("SELECT status FROM day_status WHERE sol_id = ?", (user["sol_id"],)).fetchone()
        v = vault_for_currency(cur, user["sol_id"], "NPR")
        return {
            "total_deposits": round(total_deposits, 2), "total_loans": round(total_loans, 2),
            "total_fd": round(total_fd, 2), "total_cash": round(total_cash, 2),
            "total_nrb": round(total_nrb, 2), "total_tds": round(total_tds, 2),
            "pending_approvals": pending, "total_customers": total_customers,
            "day_status": ds["status"] if ds else "OPEN",
            "vault_debit_balance": round(v["balance"], 2) if v else 0.0,
            "current_base_rate": current_base_rate(cur)
        }
    finally:
        cur.close()

# ---------- TRANSACTIONS: TRANSFER / DEPOSIT / WITHDRAW ----------
def _execute_transfer(cur, dr_acc, cr_acc, amount, remarks, particulars, posted_by, sol_id):
    ensure_day_open(cur, sol_id)
    dr = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (dr_acc,)).fetchone()
    cr = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (cr_acc,)).fetchone()
    if not dr or not cr: raise HTTPException(status_code=404, detail="INVALID ACCOUNTS.")
    if dr["balance"] < amount: raise HTTPException(status_code=400, detail="INSUFFICIENT FUNDS.")
    dr_short, cr_short = shorten_name(dr["holder_name"], 20), shorten_name(cr["holder_name"], 20)
    auto_desc = f"FT FROM {dr['account_id']} ({dr_short}) TO {cr['account_id']} ({cr_short})"
    final_part = f"{particulars.upper()} | {auto_desc}" if particulars and particulars.strip() else auto_desc
    new_dr = round(dr["balance"] - amount, 2)
    new_cr = round(cr["balance"] + amount, 2)
    tid = next_tran_id(cur); td = today_ad()
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_dr, dr["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_cr, cr["account_id"]))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, td, dr["account_id"], "DR", amount, new_dr, final_part, remarks.upper(), posted_by, "APPROVED", dr["sol_id"], dr["scheme_code"], dr["currency"], now_ad()))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, td, cr["account_id"], "CR", amount, new_cr, final_part, remarks.upper(), posted_by, "APPROVED", cr["sol_id"], cr["scheme_code"], cr["currency"], now_ad()))
    log_audit(cur, "FUND.TRANSFER", f"{dr_acc} -> {cr_acc} {amount}", posted_by)
    return tid, {"tran_id": tid, "type": "FUND.TRANSFER", "currency": dr["currency"],
        "from": {"account_id": dr["account_id"], "name": dr["holder_name"], "debit": amount, "credit": 0, "new_balance": new_dr},
        "to": {"account_id": cr["account_id"], "name": cr["holder_name"], "debit": 0, "credit": amount, "new_balance": new_cr},
        "description": final_part, "remarks": remarks.upper()}

@app.post("/api/tm")
def post_transaction(req: TransactionRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0: raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")
    if not req.remarks or not req.remarks.strip(): raise HTTPException(status_code=400, detail="REMARKS REQUIRED.")
    conn = get_db(); cur = DBC(conn)
    try:
        if needs_approval_for(user):
            payload = json.dumps({"dr_acc": req.dr_acc.upper(), "cr_acc": req.cr_acc.upper(), "amount": req.amount, "remarks": req.remarks.upper(), "particulars": req.particulars.upper() if req.particulars else ""})
            queue_pending(cur, "TRANSFER", payload, user["user_id"])
            cur.commit()
            return {"message": f"FUND.TRANSFER {req.amount:,.2f} queued for CHECKER approval (INAU)."}
        tid, posting = _execute_transfer(cur, req.dr_acc.upper(), req.cr_acc.upper(), req.amount, req.remarks, req.particulars, user["user_id"], user["sol_id"])
        cur.commit()
        return {"message": f"FUND.TRANSFER posted. Doc No {tid}.", "posting": posting}
    finally:
        cur.close()

def _execute_deposit(cur, account_id, amount, remarks, particulars, posted_by, sol_id):
    ensure_day_open(cur, sol_id)
    acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,)).fetchone()
    if not acc: raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    vault = vault_for_currency(cur, sol_id, acc["currency"] or "NPR")
    if not vault: raise HTTPException(status_code=404, detail="NO VAULT FOR CURRENCY.")
    new_acc = round(acc["balance"] + amount, 2)
    new_vault = round(vault["balance"] - amount, 2)
    tid = next_tran_id(cur); td = today_ad()
    part = particulars.upper() if particulars and particulars.strip() else "CASH DEPOSIT"
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_acc, acc["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault, vault["account_id"]))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, td, acc["account_id"], "CR", amount, new_acc, part, remarks.upper(), posted_by, "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, td, vault["account_id"], "DR", amount, new_vault, part, remarks.upper(), posted_by, "APPROVED", vault["sol_id"], vault["scheme_code"], vault["currency"], now_ad()))
    return tid, {"tran_id": tid, "type": "DEPOSIT", "currency": acc["currency"],
        "account": {"account_id": acc["account_id"], "name": acc["holder_name"], "debit": 0, "credit": amount, "new_balance": new_acc},
        "vault": {"account_id": vault["account_id"], "name": vault["holder_name"], "debit": amount, "credit": 0, "new_balance": new_vault},
        "description": part, "remarks": remarks.upper()}

@app.post("/api/deposit")
def deposit(req: DepositWithdrawRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0: raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")
    if not req.remarks or not req.remarks.strip(): raise HTTPException(status_code=400, detail="REMARKS REQUIRED.")
    conn = get_db(); cur = DBC(conn)
    try:
        if needs_approval_for(user):
            payload = json.dumps({"account_id": req.account_id.upper(), "amount": req.amount, "remarks": req.remarks.upper(), "particulars": req.particulars.upper() if req.particulars else "", "sol_id": user["sol_id"]})
            queue_pending(cur, "DEPOSIT", payload, user["user_id"])
            cur.commit()
            return {"message": f"TELLER.DEPOSIT {req.amount:,.2f} queued for CHECKER approval (INAU)."}
        tid, posting = _execute_deposit(cur, req.account_id.upper(), req.amount, req.remarks, req.particulars, user["user_id"], user["sol_id"])
        cur.commit()
        return {"message": f"TELLER.DEPOSIT posted. Doc No {tid}.", "posting": posting}
    finally:
        cur.close()

def _execute_withdraw(cur, account_id, amount, remarks, particulars, posted_by, sol_id):
    ensure_day_open(cur, sol_id)
    acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,)).fetchone()
    if not acc: raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    if acc["balance"] < amount: raise HTTPException(status_code=400, detail="INSUFFICIENT FUNDS.")
    vault = vault_for_currency(cur, sol_id, acc["currency"] or "NPR")
    new_acc = round(acc["balance"] - amount, 2)
    new_vault = round(vault["balance"] + amount, 2)
    tid = next_tran_id(cur); td = today_ad()
    part = particulars.upper() if particulars and particulars.strip() else "CASH WITHDRAWAL"
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_acc, acc["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault, vault["account_id"]))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, td, acc["account_id"], "DR", amount, new_acc, part, remarks.upper(), posted_by, "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, td, vault["account_id"], "CR", amount, new_vault, part, remarks.upper(), posted_by, "APPROVED", vault["sol_id"], vault["scheme_code"], vault["currency"], now_ad()))
    return tid, {"tran_id": tid, "type": "WITHDRAW", "currency": acc["currency"],
        "account": {"account_id": acc["account_id"], "name": acc["holder_name"], "debit": amount, "credit": 0, "new_balance": new_acc},
        "vault": {"account_id": vault["account_id"], "name": vault["holder_name"], "debit": 0, "credit": amount, "new_balance": new_vault},
        "description": part, "remarks": remarks.upper()}

@app.post("/api/withdraw")
def withdraw(req: DepositWithdrawRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0: raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")
    if not req.remarks or not req.remarks.strip(): raise HTTPException(status_code=400, detail="REMARKS REQUIRED.")
    conn = get_db(); cur = DBC(conn)
    try:
        if needs_approval_for(user):
            payload = json.dumps({"account_id": req.account_id.upper(), "amount": req.amount, "remarks": req.remarks.upper(), "particulars": req.particulars.upper() if req.particulars else "", "sol_id": user["sol_id"]})
            queue_pending(cur, "WITHDRAW", payload, user["user_id"])
            cur.commit()
            return {"message": f"TELLER.WITHDRAW {req.amount:,.2f} queued for CHECKER approval (INAU)."}
        tid, posting = _execute_withdraw(cur, req.account_id.upper(), req.amount, req.remarks, req.particulars, user["user_id"], user["sol_id"])
        cur.commit()
        return {"message": f"TELLER.WITHDRAW posted. Doc No {tid}.", "posting": posting}
    finally:
        cur.close()

# ---------- LOAN REPAY / PAYOFF / SUMMARY ----------
@app.get("/api/loan/summary/{account_id}")
def loan_summary(account_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),)).fetchone()
        if not acc: raise HTTPException(status_code=404, detail="LOAN ACCOUNT NOT FOUND.")
        if acc["account_type"] != "LOAN": raise HTTPException(status_code=400, detail="NOT A LOAN ACCOUNT.")
        rate = effective_rate(cur, acc)
        outstanding = round(acc["balance"], 2)
        accrued = round(acc["accrued_interest"] or 0, 2)
        total_payoff = round(outstanding + accrued, 2)
        term = acc["loan_term_months"] or 60
        r = rate / 12 / 100
        emi = outstanding * r * math.pow(1 + r, term) / (math.pow(1 + r, term) - 1) if r > 0 and term > 0 and outstanding > 0 else 0
        emi = round(emi, 2)
        schedule = []
        rem = outstanding
        for i in range(1, min(term, 360) + 1):
            if rem <= 0: break
            interest = round(rem * r, 2)
            principal = round(emi - interest, 2)
            if principal > rem: principal = rem
            rem = round(rem - principal, 2)
            schedule.append({"installment": i, "principal": principal, "interest": interest, "balance": rem})
        return {"account": acc, "effective_rate": rate, "outstanding_principal": outstanding, "accrued_interest": accrued,
                "total_payoff": total_payoff, "monthly_installment": emi, "past_due": 0.0, "amortization_schedule": schedule}
    finally:
        cur.close()

@app.post("/api/loan/repay")
def loan_repay(req: LoanRepayRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0: raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")
    if not req.remarks or not req.remarks.strip(): raise HTTPException(status_code=400, detail="REMARKS REQUIRED.")
    conn = get_db(); cur = DBC(conn)
    try:
        acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),)).fetchone()
        if not acc: raise HTTPException(status_code=404, detail="LOAN ACCOUNT NOT FOUND.")
        if acc["account_type"] != "LOAN": raise HTTPException(status_code=400, detail="NOT A LOAN ACCOUNT.")
        pay = round(min(req.amount, acc["balance"]), 2)
        new_bal = round(acc["balance"] - pay, 2)
        vault = vault_for_currency(cur, user["sol_id"], acc["currency"] or "NPR")
        new_vault = round(vault["balance"] + pay, 2)
        tid = next_tran_id(cur); td = today_ad()
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_bal, acc["account_id"]))
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault, vault["account_id"]))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (tid, td, acc["account_id"], "DR", pay, new_bal, "LOAN REPAYMENT", req.remarks.upper(), user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (tid, td, vault["account_id"], "CR", pay, new_vault, "LOAN REPAYMENT RECEIVED", req.remarks.upper(), user["user_id"], "APPROVED", vault["sol_id"], vault["scheme_code"], vault["currency"], now_ad()))
        cur.commit()
        return {"message": f"LOAN REPAYMENT POSTED. Doc {tid}. Remaining {new_bal:,.2f}."}
    finally:
        cur.close()

@app.post("/api/loan/payoff")
def loan_payoff(req: LoanPayoffRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),)).fetchone()
        if not acc or acc["account_type"] != "LOAN": raise HTTPException(status_code=404, detail="LOAN ACCOUNT NOT FOUND.")
        src = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.source_account.upper(),)).fetchone()
        if not src: raise HTTPException(status_code=404, detail="SOURCE ACCOUNT NOT FOUND.")
        if src["customer_id"] != acc["customer_id"]: raise HTTPException(status_code=400, detail="SOURCE CUSTOMER ID MUST MATCH LOAN CUSTOMER ID.")
        rate = effective_rate(cur, acc)
        outstanding = round(acc["balance"], 2)
        accrued = round(acc["accrued_interest"] or 0, 2)
        payoff = round(outstanding + accrued, 2)
        if src["balance"] < payoff: raise HTTPException(status_code=400, detail="SOURCE ACCOUNT INSUFFICIENT.")
        tid = next_tran_id(cur); td = today_ad()
        new_src = round(src["balance"] - payoff, 2)
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_src, src["account_id"]))
        cur.execute("UPDATE accounts SET balance = 0.0, accrued_interest = 0.0, status = 'CLOSED' WHERE account_id = ?", (acc["account_id"],))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (tid, td, src["account_id"], "DR", payoff, new_src, f"LOAN PAYOFF TO {acc['account_id']}", (req.remarks or "FULL SETTLEMENT").upper(), user["user_id"], "APPROVED", src["sol_id"], src["scheme_code"], src["currency"], now_ad()))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (tid, td, acc["account_id"], "CR", payoff, 0.0, f"LOAN PAYOFF — CLOSED @ {rate}%", (req.remarks or "FULL SETTLEMENT").upper(), user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
        cur.commit()
        return {"message": f"LOAN {acc['account_id']} PAID OFF & CLOSED.", "tran_id": tid, "total_payoff": payoff}
    finally:
        cur.close()

# ---------- ACCOUNT CLOSE ----------
@app.post("/api/account/close-request")
def account_close_request(req: CloseAccountRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),)).fetchone()
        if not acc: raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
        if acc["status"] == "CLOSED": raise HTTPException(status_code=400, detail="ALREADY CLOSED.")
        if acc["balance"] != 0: raise HTTPException(status_code=400, detail="BALANCE MUST BE ZERO.")
        if needs_approval_for(user):
            payload = json.dumps({"account_id": req.account_id.upper(), "reason": req.reason.upper() if req.reason else "CUSTOMER REQUEST"})
            queue_pending(cur, "CLOSE_ACCOUNT", payload, user["user_id"])
            cur.commit()
            return {"message": f"ACCOUNT CLOSE REQUEST QUEUED FOR APPROVAL (INAU)."}
        cur.execute("UPDATE accounts SET status = 'CLOSED' WHERE account_id = ?", (req.account_id.upper(),))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("CLOSE-" + req.account_id.upper(), today_ad(), req.account_id.upper(), "DR", 0, 0, f"ACCOUNT CLOSED — {(req.reason or 'CUSTOMER REQUEST').upper()}", (req.reason or "CUSTOMER REQUEST").upper(), user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
        cur.commit()
        return {"message": f"ACCOUNT {req.account_id.upper()} CLOSED."}
    finally:
        cur.close()

# ---------- SEARCH / ACCOUNTS / LEDGER / STATEMENT ----------
@app.get("/api/search-accounts")
def search_accounts(q: str, authorization: str = Header(None)):
    verify_token(authorization)
    q = q.strip().upper()
    if not q: return {"accounts": []}
    conn = get_db(); cur = DBC(conn)
    try:
        rows = cur.execute("SELECT * FROM accounts WHERE account_id LIKE ? OR holder_name LIKE ? OR customer_id LIKE ? ORDER BY account_id LIMIT 30", (f"%{q}%", f"%{q}%", f"%{q}%")).fetchall()
        return {"accounts": rows}
    finally:
        cur.close()

@app.get("/api/account/{account_id}")
def get_account(account_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),)).fetchone()
        if not acc: raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
        dr = cur.execute("SELECT SUM(amount) as s FROM ledger WHERE account_id = ? AND dr_cr='DR'", (account_id.upper(),)).fetchone()["s"] or 0
        cr = cur.execute("SELECT SUM(amount) as s FROM ledger WHERE account_id = ? AND dr_cr='CR'", (account_id.upper(),)).fetchone()["s"] or 0
        return {"account": acc, "effective_rate": effective_rate(cur, acc), "dr_balance": round(dr, 2), "cr_balance": round(cr, 2), "net_movement": round(cr - dr, 2)}
    finally:
        cur.close()

@app.get("/api/acli/{account_id}")
def get_ledger(account_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),)).fetchone()
        if not acc: raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
        rows = cur.execute("SELECT * FROM ledger WHERE account_id = ? ORDER BY id ASC", (account_id.upper(),)).fetchall()
        return {"account": acc, "entries": rows}
    finally:
        cur.close()

@app.get("/api/accounts")
def list_accounts(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        rows = cur.execute("SELECT * FROM accounts ORDER BY customer_no, account_id").fetchall()
        return {"accounts": rows}
    finally:
        cur.close()

# ---------- APPROVALS ----------
@app.get("/api/approvals")
def list_approvals(authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "CHECKER", "ADMIN"])
    conn = get_db(); cur = DBC(conn)
    try:
        rows = cur.execute("SELECT * FROM pending_approvals ORDER BY id DESC").fetchall()
        return {"approvals": rows}
    finally:
        cur.close()

@app.post("/api/approvals/action")
def approval_action(req: ApprovalActionRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "CHECKER", "ADMIN"])
    conn = get_db(); cur = DBC(conn)
    try:
        ap = cur.execute("SELECT * FROM pending_approvals WHERE id = ?", (req.approval_id,)).fetchone()
        if not ap or ap["status"] != "PENDING": raise HTTPException(status_code=400, detail="APPROVAL NOT FOUND.")
        if req.action.upper() == "REJECT":
            cur.execute("UPDATE pending_approvals SET status = 'REJECTED', reviewed_by = ?, review_note = ? WHERE id = ?", (user["user_id"], req.note, req.approval_id))
            cur.commit()
            return {"message": f"APPROVAL #{req.approval_id} REJECTED."}
        payload = json.loads(ap["payload"])
        if ap["type"] == "TRANSFER":
            _execute_transfer(cur, payload["dr_acc"], payload["cr_acc"], payload["amount"], payload.get("remarks","APPROVED"), payload.get("particulars",""), ap["requested_by"], user["sol_id"])
        elif ap["type"] == "DEPOSIT":
            _execute_deposit(cur, payload["account_id"], payload["amount"], payload.get("remarks","APPROVED"), payload.get("particulars",""), ap["requested_by"], payload["sol_id"])
        elif ap["type"] == "WITHDRAW":
            _execute_withdraw(cur, payload["account_id"], payload["amount"], payload.get("remarks","APPROVED"), payload.get("particulars",""), ap["requested_by"], payload["sol_id"])
        cur.execute("UPDATE pending_approvals SET status = 'APPROVED', reviewed_by = ?, review_note = ? WHERE id = ?", (user["user_id"], req.note, req.approval_id))
        cur.commit()
        return {"message": f"APPROVAL #{req.approval_id} APPROVED."}
    finally:
        cur.close()

# ---------- TRACK ACTIVITY / AUDIT / DAILY REPORT ----------
@app.get("/api/activity-track")
def get_activity_track(authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER"])
    conn = get_db(); cur = DBC(conn)
    try:
        rows = cur.execute("SELECT * FROM activity_track ORDER BY id DESC LIMIT 500").fetchall()
        return {"activities": rows}
    finally:
        cur.close()

@app.post("/api/daily-report")
def daily_report(req: DailyReportRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        date_str = req.date_str.strip() or today_ad()
        sql = "SELECT * FROM ledger WHERE tran_date = ?"
        params = [date_str]
        if req.user_id.strip():
            sql += " AND posted_by = ?"; params.append(req.user_id.strip().upper())
        if req.sol_id.strip():
            sql += " AND sol_id = ?"; params.append(req.sol_id.strip())
        sql += " ORDER BY id ASC"
        rows = cur.execute(sql, params).fetchall()
        return {"date": date_str, "transactions": rows}
    finally:
        cur.close()

@app.get("/api/trial-balance")
def trial_balance(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        rows = cur.execute("SELECT account_id, holder_name, account_type, currency, balance, sol_id, scheme_code FROM accounts ORDER BY account_id").fetchall()
        dr = cur.execute("SELECT SUM(amount) as s FROM ledger WHERE dr_cr='DR'").fetchone()["s"] or 0
        cr = cur.execute("SELECT SUM(amount) as s FROM ledger WHERE dr_cr='CR'").fetchone()["s"] or 0
        return {"accounts": rows, "total_debit": round(dr, 2), "total_credit": round(cr, 2)}
    finally:
        cur.close()

# ---------- BRANCHES / USERS ----------
@app.get("/api/branches")
def list_branches(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        return {"branches": cur.execute("SELECT * FROM branches ORDER BY sol_id").fetchall()}
    finally:
        cur.close()

@app.post("/api/branches")
def create_branch(req: CreateBranchRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER"])
    sol = req.sol_id.strip()
    if len(sol) != 4 or not sol.isdigit(): raise HTTPException(status_code=400, detail="SOL ID MUST BE 4 DIGITS.")
    conn = get_db(); cur = DBC(conn)
    try:
        if cur.execute("SELECT 1 FROM branches WHERE sol_id = ?", (sol,)).fetchone():
            raise HTTPException(status_code=400, detail="SOL EXISTS.")
        cur.execute("INSERT INTO branches VALUES (?,?,?,?)", (sol, req.branch_name.upper(), req.address.upper(), req.company.upper()))
        cur.commit()
        return {"message": f"BRANCH {sol} CREATED."}
    finally:
        cur.close()

@app.get("/api/users")
def list_users(authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN"])
    conn = get_db(); cur = DBC(conn)
    try:
        return {"users": cur.execute("SELECT user_id, sol_id, branch_name, role, full_name, txn_limit, approval_limit, status FROM users ORDER BY user_id").fetchall()}
    finally:
        cur.close()

@app.post("/api/users")
def create_user(req: CreateUserRequest, authorization: str = Header(None)):
    admin = verify_token(authorization)
    require_roles(admin, ["OPUSER", "ADMIN"])
    conn = get_db(); cur = DBC(conn)
    try:
        cur.execute("INSERT INTO users (user_id, password_hash, sol_id, branch_name, role, full_name, txn_limit, approval_limit, status, teller_cash) VALUES (?,?,?,?,?,?,?,?,?,0)", (req.user_id.upper(), hash_pw(req.password), req.sol_id.strip(), "MAIN", req.role.upper(), req.full_name.upper(), req.txn_limit, req.approval_limit, req.status.upper()))
        cur.commit()
        return {"message": f"USER {req.user_id.upper()} CREATED."}
    finally:
        cur.close()

@app.post("/api/opening-balance")
def update_opening_balance(req: UpdateOpeningBalanceRequest, authorization: str = Header(None)):
    admin = verify_token(authorization)
    require_roles(admin, ["OPUSER"])
    conn = get_db(); cur = DBC(conn)
    try:
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (req.new_balance, req.account_id.upper()))
        cur.commit()
        return {"message": f"BALANCE SET TO {req.new_balance:,.2f}."}
    finally:
        cur.close()

# ============ RUN SERVER ============
if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
