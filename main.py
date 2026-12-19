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

app = FastAPI(title="nEPCBSnp - Commercial Bank Grade CBS")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DATABASE_URL = os.environ.get("DATABASE_URL", "")
DB_NAME = os.environ.get("DB_NAME", "nepfosys.db")
USE_POSTGRES = bool(DATABASE_URL)

if USE_POSTGRES:
    import psycopg2
    def get_db(): return psycopg2.connect(DATABASE_URL)
else:
    import sqlite3
    def get_db():
        conn = sqlite3.connect(DB_NAME)
        conn.row_factory = sqlite3.Row
        return conn

AUTO_PK = "SERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"

class DBC:
    def __init__(self, conn):
        self.conn = conn
        self.cur = conn.cursor()
    def execute(self, sql, params=()):
        if USE_POSTGRES: sql = sql.replace("?", "%s")
        self.cur.execute(sql, params)
        return self.cur
    def fetchone(self):
        row = self.cur.fetchone()
        if row is None: return None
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
    def commit(self): self.conn.commit()
    def close(self):
        try: self.cur.close()
        finally: self.conn.close()

ACTIVE_SESSIONS = {}

def today_ad(): return datetime.now().strftime("%d-%m-%Y")
def now_ad(): return datetime.now().strftime("%d-%m-%Y %H:%M:%S")
def month_key_ad(): return datetime.now().strftime("%m-%Y")
BOD_DATE = today_ad()

def parse_ad_date(s):
    if not s: return None
    for fmt in ("%d-%m-%Y", "%Y-%m-%d"):
        try: return datetime.strptime(s.strip(), fmt).date()
        except ValueError: pass
    return None

def days_between(d1, d2): return max(0, (d2 - d1).days)
def hash_pw(pw): return hashlib.sha256(pw.encode()).hexdigest()

def shorten_name(name, max_len=20):
    if not name: return ""
    words = name.strip().split()
    if not words: return ""
    titled = [w.capitalize() for w in words]
    if len(words) == 1: return titled[0][:max_len]
    first = titled[0]
    initials = " ".join(w[0].upper() + "." for w in titled[1:])
    cand = f"{first} {initials}".strip()
    return cand if len(cand) <= max_len else f"{first[:max_len - len(initials) - 2]} {initials}"

# ============ BANK GL ACCOUNTS (System Accounts) ============
SYSTEM_ACCOUNTS = {
    "CASH": "10019999990010",
    "RECON": "10019999990011",
    "NRB": "10019999990012",
    "TDS_PAYABLE": "10019999990013",
    "LOAN_INTEREST_INCOME": "10019999990014",
    "SAVINGS_INTEREST_EXPENSE": "10019999990015",
    "PAID_UP_CAPITAL": "10019999990016",
    "LOAN_DISBURSEMENT_GL": "10019999990017"
}

def init_db():
    conn = get_db(); cur = DBC(conn)
    try:
        # Tables
        cur.execute("""CREATE TABLE IF NOT EXISTS branches (sol_id TEXT PRIMARY KEY, branch_name TEXT NOT NULL, address TEXT DEFAULT '', company TEXT DEFAULT 'NEPAL BANK LTD')""")
        cur.execute("""CREATE TABLE IF NOT EXISTS users (user_id TEXT PRIMARY KEY, password_hash TEXT NOT NULL, sol_id TEXT NOT NULL, branch_name TEXT NOT NULL, role TEXT NOT NULL, full_name TEXT DEFAULT '', txn_limit REAL DEFAULT 50000.0, approval_limit REAL DEFAULT 50000.0, status TEXT DEFAULT 'ACTIVE', teller_cash REAL DEFAULT 0.0)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS customers (customer_id TEXT PRIMARY KEY, customer_no INTEGER UNIQUE, name TEXT NOT NULL, address TEXT DEFAULT '', dob TEXT DEFAULT '', citizenship_no TEXT DEFAULT '', id_issue_office TEXT DEFAULT '', district TEXT DEFAULT '', phone TEXT DEFAULT '', email TEXT DEFAULT '', occupation TEXT DEFAULT '', father_name TEXT DEFAULT '', mother_name TEXT DEFAULT '', sol_id TEXT NOT NULL, kyc_status TEXT DEFAULT 'VERIFIED', created_by TEXT DEFAULT '', created_at TEXT DEFAULT '')""")
        cur.execute("""CREATE TABLE IF NOT EXISTS schemes (scheme_code TEXT PRIMARY KEY, scheme_name TEXT NOT NULL, scheme_category TEXT NOT NULL DEFAULT 'SAVINGS', fixed_rate REAL DEFAULT 0.0, premium REAL DEFAULT 0.0, tds_rate REAL DEFAULT 5.0, min_balance REAL DEFAULT 0.0, status TEXT DEFAULT 'ACTIVE')""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS base_rate_history (id {AUTO_PK}, month_key TEXT NOT NULL, base_rate REAL NOT NULL, changed_by TEXT, changed_at TEXT)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS accounts (account_id TEXT PRIMARY KEY, customer_id TEXT DEFAULT '', customer_no INTEGER DEFAULT 0, holder_name TEXT NOT NULL, address TEXT DEFAULT '', sol_id TEXT NOT NULL, scheme_code TEXT NOT NULL, seq_no TEXT NOT NULL, account_type TEXT NOT NULL DEFAULT 'SAVINGS', currency TEXT DEFAULT 'NPR', balance REAL NOT NULL DEFAULT 0.0, opening_date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ACTIVE', interest_rate REAL DEFAULT 0.0, category TEXT DEFAULT 'CUSTOMER', loan_principal REAL DEFAULT 0.0, loan_term_months INTEGER DEFAULT 0, maturity_date TEXT DEFAULT '', lien_amount REAL DEFAULT 0.0, remarks TEXT DEFAULT '', last_accrual_date TEXT DEFAULT '', accrued_interest REAL DEFAULT 0.0, loan_limit REAL DEFAULT 0.0, disbursed_amount REAL DEFAULT 0.0, installment_frequency TEXT DEFAULT 'MONTHLY', disbursement_account TEXT DEFAULT '', installment_account TEXT DEFAULT '')""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS ledger (id {AUTO_PK}, tran_id TEXT NOT NULL, tran_date TEXT NOT NULL, account_id TEXT NOT NULL, dr_cr TEXT NOT NULL, amount REAL NOT NULL, running_bal REAL NOT NULL, particulars TEXT NOT NULL, remarks TEXT DEFAULT '', posted_by TEXT NOT NULL, approved_by TEXT DEFAULT 'SYSTEM', sol_id TEXT DEFAULT '', scheme_code TEXT DEFAULT '', currency TEXT DEFAULT 'NPR', created_at TEXT DEFAULT '')""")
        cur.execute("""CREATE TABLE IF NOT EXISTS account_seq (sol_id TEXT NOT NULL, customer_no INTEGER NOT NULL, last_seq INTEGER NOT NULL DEFAULT 9, PRIMARY KEY (sol_id, customer_no))""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS pending_approvals (id {AUTO_PK}, type TEXT NOT NULL, payload TEXT NOT NULL, requested_by TEXT NOT NULL, requested_at TEXT NOT NULL, status TEXT DEFAULT 'PENDING', reviewed_by TEXT DEFAULT '', review_note TEXT DEFAULT '')""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS audit_log (id {AUTO_PK}, action TEXT NOT NULL, details TEXT, performed_by TEXT, performed_at TEXT)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS day_status (sol_id TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'OPEN', last_open TEXT DEFAULT '', last_close TEXT DEFAULT '')""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS activity_track (id {AUTO_PK}, user_id TEXT, role TEXT, action TEXT, target TEXT, details TEXT, ip TEXT DEFAULT '', created_at TEXT)""")

        # Seed branches & users as before
        if cur.execute("SELECT COUNT(*) as c FROM branches").fetchone()["c"] == 0:
            for b in [("1001", "KATHMANDU MAIN BRANCH", "Kamaladi, Kathmandu", "NEPAL BANK LTD"), ("1002", "THAPATHALI BRANCH", "Thapathali, Kathmandu", "NEPAL BANK LTD")]:
                cur.execute("INSERT INTO branches VALUES (?,?,?,?)", b)
            cur.commit()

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

        if cur.execute("SELECT COUNT(*) as c FROM base_rate_history").fetchone()["c"] == 0:
            cur.execute("INSERT INTO base_rate_history (month_key, base_rate, changed_by, changed_at) VALUES (?,?,?,?)", (month_key_ad(), 8.50, "SYSTEM", now_ad()))
            cur.commit()

        if cur.execute("SELECT COUNT(*) as c FROM schemes").fetchone()["c"] == 0:
            schemes = [
                ("5012","SAVING ACCOUNT","SAVINGS",7.0,0,5.0,100.0),
                ("5013","SALARY ACCOUNT","SAVINGS",7.5,0,5.0,0.0),
                ("5014","SAVING PREMIUM","SAVINGS",8.25,0,5.0,1000.0),
                ("5020","CURRENT ACCOUNT","CURRENT",0,0,15.0,5000.0),
                ("7001","HOME LOAN","LOAN",0,2.0,15.0,0),
                ("7002","MORTGAGE LOAN","LOAN",0,3.0,15.0,0),
                ("7003","AUTO LOAN","LOAN",0,2.5,15.0,0),
                ("7004","PERSONAL LOAN","LOAN",0,4.0,15.0,0),
                ("8001","FIXED DEPOSIT","FD",0,0,5.0,0),
                ("9999","CASH VAULT","INTERNAL",0,0,0,0),
                ("8888","RECONCILIATION","INTERNAL",0,0,0,0),
                ("7777","NRB ACCOUNT","INTERNAL",0,0,0,0),
                ("6666","TDS PAYABLE","INTERNAL",0,0,0,0),
                ("5555","LOAN INTEREST INCOME","INTERNAL",0,0,0,0),
                ("4444","SAVINGS INTEREST EXPENSE","INTERNAL",0,0,0,0),
                ("3333","PAID UP CAPITAL","INTERNAL",0,0,0,0),
                ("2222","LOAN DISBURSEMENT GL","INTERNAL",0,0,0,0),
            ]
            for s in schemes:
                cur.execute("INSERT INTO schemes VALUES (?,?,?,?,?,?,?,'ACTIVE')", s)
            cur.commit()

        if cur.execute("SELECT COUNT(*) as c FROM day_status").fetchone()["c"] == 0:
            cur.execute("INSERT INTO day_status VALUES (?, 'OPEN', ?, '')", ("1001", now_ad()))
            cur.execute("INSERT INTO day_status VALUES (?, 'OPEN', ?, '')", ("1002", now_ad()))
            cur.commit()

        # Seed system GL accounts + PAID UP CAPITAL 100M + CASH VAULT 1M DR
        if cur.execute("SELECT COUNT(*) as c FROM accounts").fetchone()["c"] == 0:
            system_accs = [
                ("10019999990010","INTERNAL",0,"CASH VAULT NPR","KATHMANDU","1001","9999","0010","CASH","NPR",1000000.00,BOD_DATE,"ACTIVE",0.0,"INTERNAL",0,0,"",0,"","",0,0,0,"MONTHLY","",""),
                ("10019999990011","INTERNAL",0,"RECONCILIATION","HEAD OFFICE","1001","8888","0010","RECON","NPR",0.0,BOD_DATE,"ACTIVE",0.0,"INTERNAL",0,0,"",0,"","",0,0,0,"MONTHLY","",""),
                ("10019999990012","INTERNAL",0,"NRB ACCOUNT","NRB KTM","1001","7777","0010","NRB","NPR",100000000.00,BOD_DATE,"ACTIVE",0.0,"INTERNAL",0,0,"",0,"","",0,0,0,"MONTHLY","",""),
                ("10019999990013","INTERNAL",0,"TDS PAYABLE","HO","1001","6666","0010","TDS","NPR",0.0,BOD_DATE,"ACTIVE",0.0,"INTERNAL",0,0,"",0,"","",0,0,0,"MONTHLY","",""),
                ("10019999990014","INTERNAL",0,"LOAN INTEREST INCOME","HO","1001","5555","0010","INCOME","NPR",0.0,BOD_DATE,"ACTIVE",0.0,"INTERNAL",0,0,"",0,"","",0,0,0,"MONTHLY","",""),
                ("10019999990015","INTERNAL",0,"SAVINGS INTEREST EXPENSE","HO","1001","4444","0010","EXPENSE","NPR",0.0,BOD_DATE,"ACTIVE",0.0,"INTERNAL",0,0,"",0,"","",0,0,0,"MONTHLY","",""),
                ("10019999990016","INTERNAL",0,"PAID UP CAPITAL","HO","1001","3333","0010","EQUITY","NPR",100000000.00,BOD_DATE,"ACTIVE",0.0,"INTERNAL",0,0,"",0,"","",0,0,0,"MONTHLY","",""),
                ("10019999990017","INTERNAL",0,"LOAN DISBURSEMENT GL","HO","1001","2222","0010","LOAN_GL","NPR",0.0,BOD_DATE,"ACTIVE",0.0,"INTERNAL",0,0,"",0,"","",0,0,0,"MONTHLY","",""),
            ]
            for a in system_accs:
                cur.execute("""INSERT INTO accounts (account_id, customer_id, customer_no, holder_name, address, sol_id, scheme_code, seq_no, account_type, currency, balance, opening_date, status, interest_rate, category, loan_principal, loan_term_months, maturity_date, lien_amount, remarks, last_accrual_date, accrued_interest, loan_limit, disbursed_amount, installment_frequency, disbursement_account, installment_account) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", a)
            cur.commit()
        cur.commit()
    finally:
        cur.close()

init_db()

# ============ MODELS ============
class LoginRequest(BaseModel): user_id: str; password: str
class CustomerCreateRequest(BaseModel):
    name: str; address: str = ""; dob: str = ""; citizenship_no: str = ""
    id_issue_office: str = ""; district: str = ""; phone: str = ""
    email: str = ""; occupation: str = ""; father_name: str = ""
    mother_name: str = ""; sol_id: str = "1001"

class LoanOpenRequest(BaseModel):
    customer_id: str; sol_id: str; scheme_code: str
    loan_limit: float; loan_term_months: int
    installment_frequency: str = "MONTHLY"
    disbursement_account: str; installment_account: str

class LoanDisburseRequest(BaseModel):
    loan_account: str; amount: float; remarks: str

class LoanRepayRequest(BaseModel):
    loan_account: str; amount: float; remarks: str

class LoanPayoffRequest(BaseModel):
    loan_account: str; source_account: str; remarks: str

class DepositWithdrawRequest(BaseModel):
    account_id: str; amount: float; remarks: str; particulars: str = ""

class TransactionRequest(BaseModel):
    dr_acc: str; cr_acc: str; amount: float; remarks: str; particulars: str = ""

class ApprovalActionRequest(BaseModel):
    approval_id: int; action: str; note: str = ""

class OpenAccountRequest(BaseModel):
    customer_id: str; sol_id: str; scheme_code: str
    account_type: str = "SAVINGS"; currency: str = "NPR"

class CloseAccountRequest(BaseModel):
    account_id: str; reason: str = ""

class BaseRateChangeRequest(BaseModel):
    base_rate: float; month_key: str = ""

class PostInterestRequest(BaseModel):
    quarter_month: str

class CreateBranchRequest(BaseModel):
    sol_id: str; branch_name: str; address: str = ""; company: str = "NEPAL BANK LTD"

class CreateUserRequest(BaseModel):
    user_id: str; password: str; sol_id: str; role: str
    full_name: str = ""; txn_limit: float = 50000.0
    approval_limit: float = 50000.0; status: str = "ACTIVE"

class ChangePasswordRequest(BaseModel):
    target_user: str; new_password: str

class SelfChangePasswordRequest(BaseModel):
    old_password: str; new_password: str

class UpdateOpeningBalanceRequest(BaseModel):
    account_id: str; new_balance: float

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

def next_account_number(cur, sol_id, customer_no):
    row = cur.execute("SELECT last_seq FROM account_seq WHERE sol_id = ? AND customer_no = ?", (sol_id, customer_no)).fetchone()
    if row:
        next_seq = row["last_seq"] + 1
        cur.execute("UPDATE account_seq SET last_seq = ? WHERE sol_id = ? AND customer_no = ?", (next_seq, sol_id, customer_no))
    else:
        next_seq = 10
        cur.execute("INSERT INTO account_seq (sol_id, customer_no, last_seq) VALUES (?,?,?)", (sol_id, customer_no, 10))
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
    if not sch: return round(account["interest_rate"] or 0.0, 2)
    if sch["scheme_category"] == "LOAN": return round(current_base_rate(cur) + float(sch["premium"]), 2)
    return round(float(sch["fixed_rate"]), 2)

def queue_pending(cur, ptype, payload, requested_by):
    cur.execute("INSERT INTO pending_approvals (type, payload, requested_by, requested_at, status) VALUES (?,?,?,?,'PENDING')", (ptype, payload, requested_by, now_ad()))

def track_activity(cur, user, action, target, details):
    cur.execute("INSERT INTO activity_track (user_id, role, action, target, details, created_at) VALUES (?,?,?,?,?,?)", (user["user_id"], user["role"], action, target, details, now_ad()))

def ensure_day_open(cur, sol_id):
    row = cur.execute("SELECT status FROM day_status WHERE sol_id = ?", (sol_id,)).fetchone()
    if row and row["status"] == "CLOSED": raise HTTPException(status_code=400, detail="DAY IS CLOSED. PERFORM DAY OPEN FIRST.")

def needs_approval(user): return user["role"] not in ("OPUSER",)

def vault_for_currency(cur, sol_id, currency):
    v = cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type = 'CASH' AND currency = ? AND status='ACTIVE' LIMIT 1", (sol_id, currency)).fetchone()
    return v if v else cur.execute("SELECT * FROM accounts WHERE sol_id = ? AND account_type='CASH' AND status='ACTIVE' LIMIT 1", (sol_id,)).fetchone()

# ============ ROUTES ============
@app.get("/")
def serve_ui(): return FileResponse("index.html")

@app.post("/api/login")
def login(req: LoginRequest):
    conn = get_db(); cur = DBC(conn)
    try:
        user = cur.execute("SELECT * FROM users WHERE user_id = ? AND password_hash = ? AND status='ACTIVE'", (req.user_id.upper(), hash_pw(req.password))).fetchone()
        if not user: raise HTTPException(status_code=401, detail="INVALID CREDENTIALS.")
        token = secrets.token_hex(16)
        sess = {"user_id": user["user_id"], "sol_id": user["sol_id"], "branch_name": user["branch_name"], "role": user["role"], "full_name": user["full_name"], "txn_limit": user["txn_limit"], "approval_limit": user["approval_limit"], "bod_date": BOD_DATE}
        ACTIVE_SESSIONS[token] = sess
        track_activity(cur, sess, "LOGIN", user["user_id"], f"SOL {user['sol_id']}")
        cur.commit()
        return {"token": token, "session": sess}
    finally:
        cur.close()

@app.post("/api/logout")
def logout(authorization: str = Header(None)):
    if authorization in ACTIVE_SESSIONS: del ACTIVE_SESSIONS[authorization]
    return {"status": "LOGGED OUT"}

# ---------- CUSTOMERS ----------
@app.get("/api/customers")
def list_customers(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try: return {"customers": cur.execute("SELECT * FROM customers ORDER BY customer_no").fetchall()}
    finally: cur.close()

@app.post("/api/customers")
def create_customer(req: CustomerCreateRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        cno, cid = next_customer(cur)
        if needs_approval(user):
            payload = json.dumps({"customer_id": cid, "customer_no": cno, "name": req.name.upper(), "address": req.address.upper(), "dob": req.dob, "citizenship_no": req.citizenship_no.upper(), "id_issue_office": req.id_issue_office.upper(), "district": req.district.upper(), "phone": req.phone, "email": req.email, "occupation": req.occupation.upper(), "father_name": req.father_name.upper(), "mother_name": req.mother_name.upper(), "sol_id": req.sol_id})
            queue_pending(cur, "CREATE_CUSTOMER", payload, user["user_id"])
            cur.commit()
            return {"message": f"CUSTOMER {req.name.upper()} QUEUED FOR APPROVAL."}
        cur.execute("""INSERT INTO customers (customer_id, customer_no, name, address, dob, citizenship_no, id_issue_office, district, phone, email, occupation, father_name, mother_name, sol_id, kyc_status, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'VERIFIED',?,?)""", (cid, cno, req.name.upper(), req.address.upper(), req.dob, req.citizenship_no.upper(), req.id_issue_office.upper(), req.district.upper(), req.phone, req.email, req.occupation.upper(), req.father_name.upper(), req.mother_name.upper(), req.sol_id, user["user_id"], now_ad()))
        cur.commit()
        return {"message": f"CUSTOMER {cid} CREATED.", "customer_id": cid}
    finally: cur.close()

# ---------- ACCOUNTS / SEARCH ----------
@app.get("/api/accounts")
def list_accounts(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try: return {"accounts": cur.execute("SELECT * FROM accounts ORDER BY customer_no, account_id").fetchall()}
    finally: cur.close()

@app.get("/api/search-accounts")
def search_accounts(q: str, authorization: str = Header(None)):
    verify_token(authorization)
    q = q.strip().upper()
    conn = get_db(); cur = DBC(conn)
    try:
        return {"accounts": cur.execute("SELECT * FROM accounts WHERE account_id LIKE ? OR holder_name LIKE ? OR customer_id LIKE ? ORDER BY account_id LIMIT 30", (f"%{q}%", f"%{q}%", f"%{q}%")).fetchall()}
    finally: cur.close()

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
    finally: cur.close()

@app.get("/api/acli/{account_id}")
def get_ledger(account_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),)).fetchone()
        if not acc: raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
        return {"account": acc, "entries": cur.execute("SELECT * FROM ledger WHERE account_id = ? ORDER BY id ASC", (account_id.upper(),)).fetchall()}
    finally: cur.close()

# ---------- DEPOSIT / WITHDRAW ----------
@app.post("/api/deposit")
def deposit(req: DepositWithdrawRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0 or not req.remarks.strip(): raise HTTPException(status_code=400, detail="INVALID INPUT.")
    conn = get_db(); cur = DBC(conn)
    try:
        if needs_approval(user):
            queue_pending(cur, "DEPOSIT", json.dumps(req.dict()), user["user_id"])
            cur.commit()
            return {"message": "DEPOSIT QUEUED FOR APPROVAL."}
        acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),)).fetchone()
        vault = vault_for_currency(cur, user["sol_id"], acc["currency"])
        new_acc = round(acc["balance"] + req.amount, 2)
        new_vault = round(vault["balance"] - req.amount, 2)
        tid = next_tran_id(cur); td = today_ad()
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_acc, acc["account_id"]))
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault, vault["account_id"]))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (tid, td, acc["account_id"], "CR", req.amount, new_acc, "CASH DEPOSIT", req.remarks.upper(), user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (tid, td, vault["account_id"], "DR", req.amount, new_vault, "CASH DEPOSIT", req.remarks.upper(), user["user_id"], "APPROVED", vault["sol_id"], vault["scheme_code"], vault["currency"], now_ad()))
        cur.commit()
        return {"message": f"DEPOSIT SUCCESS. New balance {new_acc}"}
    finally: cur.close()

@app.post("/api/withdraw")
def withdraw(req: DepositWithdrawRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0 or not req.remarks.strip(): raise HTTPException(status_code=400, detail="INVALID INPUT.")
    conn = get_db(); cur = DBC(conn)
    try:
        if needs_approval(user):
            queue_pending(cur, "WITHDRAW", json.dumps(req.dict()), user["user_id"])
            cur.commit()
            return {"message": "WITHDRAW QUEUED FOR APPROVAL."}
        acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),)).fetchone()
        if acc["balance"] < req.amount: raise HTTPException(status_code=400, detail="INSUFFICIENT FUNDS.")
        vault = vault_for_currency(cur, user["sol_id"], acc["currency"])
        new_acc = round(acc["balance"] - req.amount, 2)
        new_vault = round(vault["balance"] + req.amount, 2)
        tid = next_tran_id(cur); td = today_ad()
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_acc, acc["account_id"]))
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault, vault["account_id"]))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (tid, td, acc["account_id"], "DR", req.amount, new_acc, "CASH WITHDRAWAL", req.remarks.upper(), user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], acc["currency"], now_ad()))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (tid, td, vault["account_id"], "CR", req.amount, new_vault, "CASH WITHDRAWAL", req.remarks.upper(), user["user_id"], "APPROVED", vault["sol_id"], vault["scheme_code"], vault["currency"], now_ad()))
        cur.commit()
        return {"message": f"WITHDRAW SUCCESS. New balance {new_acc}"}
    finally: cur.close()

# ---------- LOAN LIFECYCLE (Limit -> Disbursement -> Interest -> Installment -> Payoff) ----------
@app.post("/api/loan/open")
def open_loan(req: LoanOpenRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.loan_limit <= 0: raise HTTPException(status_code=400, detail="LOAN LIMIT MUST BE > 0.")
    conn = get_db(); cur = DBC(conn)
    try:
        cust = cur.execute("SELECT * FROM customers WHERE customer_id = ?", (req.customer_id.upper(),)).fetchone()
        if not cust: raise HTTPException(status_code=404, detail="CUSTOMER NOT FOUND.")
        sch = cur.execute("SELECT * FROM schemes WHERE scheme_code = ?", (req.scheme_code.upper(),)).fetchone()
        if not sch or sch["scheme_category"] != "LOAN": raise HTTPException(status_code=400, detail="INVALID LOAN SCHEME.")
        if needs_approval(user):
            queue_pending(cur, "OPEN_LOAN", json.dumps(req.dict()), user["user_id"])
            cur.commit()
            return {"message": "LOAN OPENING QUEUED FOR APPROVAL."}
        full_id, seq = next_account_number(cur, req.sol_id, cust["customer_no"])
        eff_rate = current_base_rate(cur) + float(sch["premium"])
        cur.execute("""INSERT INTO accounts (account_id, customer_id, customer_no, holder_name, address, sol_id, scheme_code, seq_no, account_type, currency, balance, opening_date, status, interest_rate, category, loan_principal, loan_term_months, maturity_date, lien_amount, remarks, last_accrual_date, accrued_interest, loan_limit, disbursed_amount, installment_frequency, disbursement_account, installment_account) VALUES (?,?,?,?,?,?,?,?, 'LOAN', 'NPR', 0, ?, 'ACTIVE', ?, 'CUSTOMER', ?, ?, ?, 0, ?, ?, 0, ?, 0, ?, ?, ?)""", (full_id, req.customer_id.upper(), cust["customer_no"], cust["name"], cust["address"], req.sol_id, req.scheme_code.upper(), seq, today_ad(), eff_rate, req.loan_limit, req.loan_term_months, "", "LOAN CREATED", today_ad(), req.loan_limit, req.installment_frequency.upper(), req.disbursement_account.upper(), req.installment_account.upper()))
        cur.commit()
        return {"message": f"LOAN ACCOUNT {full_id} CREATED WITH LIMIT {req.loan_limit:,.2f}.", "loan_account": full_id}
    finally: cur.close()

@app.post("/api/loan/disburse")
def disburse_loan(req: LoanDisburseRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0 or not req.remarks.strip(): raise HTTPException(status_code=400, detail="INVALID DISBURSEMENT.")
    conn = get_db(); cur = DBC(conn)
    try:
        loan = cur.execute("SELECT * FROM accounts WHERE account_id = ? AND account_type='LOAN'", (req.loan_account.upper(),)).fetchone()
        if not loan: raise HTTPException(status_code=404, detail="LOAN ACCOUNT NOT FOUND.")
        if loan["disbursed_amount"] + req.amount > loan["loan_limit"]: raise HTTPException(status_code=400, detail="EXCEEDS LOAN LIMIT.")
        disb_acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (loan["disbursement_account"],)).fetchone()
        if not disb_acc: raise HTTPException(status_code=404, detail="DISBURSEMENT ACCOUNT NOT FOUND.")
        new_disbursed = round(loan["disbursed_amount"] + req.amount, 2)
        new_loan_bal = round(loan["balance"] + req.amount, 2)
        new_disb_acc_bal = round(disb_acc["balance"] + req.amount, 2)
        tid = next_tran_id(cur); td = today_ad()
        cur.execute("UPDATE accounts SET disbursed_amount = ?, balance = ? WHERE account_id = ?", (new_disbursed, new_loan_bal, loan["account_id"]))
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_disb_acc_bal, disb_acc["account_id"]))
        # DR Loan account (outstanding), CR disbursement account
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (tid, td, loan["account_id"], "DR", req.amount, new_loan_bal, "LOAN DISBURSEMENT", req.remarks.upper(), user["user_id"], "APPROVED", loan["sol_id"], loan["scheme_code"], loan["currency"], now_ad()))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (tid, td, disb_acc["account_id"], "CR", req.amount, new_disb_acc_bal, f"LOAN DISBURSEMENT FROM {loan['account_id']}", req.remarks.upper(), user["user_id"], "APPROVED", disb_acc["sol_id"], disb_acc["scheme_code"], disb_acc["currency"], now_ad()))
        cur.commit()
        return {"message": f"DISBURSED {req.amount:,.2f} TO {disb_acc['account_id']}. OUTSTANDING {new_loan_bal:,.2f}."}
    finally: cur.close()

@app.get("/api/loan/summary/{loan_account}")
def loan_summary(loan_account: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        loan = cur.execute("SELECT * FROM accounts WHERE account_id = ? AND account_type='LOAN'", (loan_account.upper(),)).fetchone()
        if not loan: raise HTTPException(status_code=404, detail="LOAN ACCOUNT NOT FOUND.")
        rate = effective_rate(cur, loan)
        outstanding = round(loan["balance"], 2)
        accrued = round(loan["accrued_interest"] or 0, 2)
        total_payoff = round(outstanding + accrued, 2)
        term = loan["loan_term_months"] or 60
        freq = loan["installment_frequency"] or "MONTHLY"
        periods = term if freq == "MONTHLY" else max(1, term // 3)
        r = (rate / 12 / 100) if freq == "MONTHLY" else (rate / 4 / 100)
        emi = outstanding * r * math.pow(1 + r, periods) / (math.pow(1 + r, periods) - 1) if r > 0 and periods > 0 and outstanding > 0 else 0
        emi = round(emi, 2)
        schedule = []
        rem = outstanding
        for i in range(1, periods + 1):
            if rem <= 0: break
            interest = round(rem * r, 2)
            principal = round(emi - interest, 2)
            if principal > rem: principal = rem
            rem = round(rem - principal, 2)
            schedule.append({"installment": i, "principal": principal, "interest": interest, "balance": rem})
        return {"account": loan, "effective_rate": rate, "outstanding_principal": outstanding, "accrued_interest": accrued, "total_payoff": total_payoff, "monthly_installment": emi, "past_due": 0.0, "amortization_schedule": schedule}
    finally: cur.close()

@app.post("/api/loan/repay")
def loan_repay(req: LoanRepayRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0 or not req.remarks.strip(): raise HTTPException(status_code=400, detail="INVALID REPAYMENT.")
    conn = get_db(); cur = DBC(conn)
    try:
        loan = cur.execute("SELECT * FROM accounts WHERE account_id = ? AND account_type='LOAN'", (req.loan_account.upper(),)).fetchone()
        if not loan: raise HTTPException(status_code=404, detail="LOAN ACCOUNT NOT FOUND.")
        inst_acc = cur.execute("SELECT * FROM accounts WHERE account_id = ?", (loan["installment_account"],)).fetchone()
        if not inst_acc: raise HTTPException(status_code=404, detail="INSTALLMENT ACCOUNT NOT FOUND.")
        if inst_acc["balance"] < req.amount: raise HTTPException(status_code=400, detail="INSUFFICIENT FUNDS IN INSTALLMENT ACCOUNT.")
        new_loan_bal = round(loan["balance"] - req.amount, 2)
        new_inst_bal = round(inst_acc["balance"] - req.amount, 2)
        tid = next_tran_id(cur); td = today_ad()
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_loan_bal, loan["account_id"]))
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_inst_bal, inst_acc["account_id"]))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (tid, td, loan["account_id"], "CR", req.amount, new_loan_bal, "LOAN INSTALLMENT", req.remarks.upper(), user["user_id"], "APPROVED", loan["sol_id"], loan["scheme_code"], loan["currency"], now_ad()))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (tid, td, inst_acc["account_id"], "DR", req.amount, new_inst_bal, f"LOAN INSTALLMENT TO {loan['account_id']}", req.remarks.upper(), user["user_id"], "APPROVED", inst_acc["sol_id"], inst_acc["scheme_code"], inst_acc["currency"], now_ad()))
        cur.commit()
        return {"message": f"REPAYMENT POSTED. OUTSTANDING {new_loan_bal:,.2f}."}
    finally: cur.close()

# ---------- DAY CLOSE WITH DAILY ACCRUAL (Bank GL postings) ----------
@app.post("/api/day-close")
def day_close(authorization: str = Header(None)):
    user = verify_token(authorization)
    sol = user["sol_id"]
    conn = get_db(); cur = DBC(conn)
    try:
        accs = cur.execute("SELECT * FROM accounts WHERE category='CUSTOMER' AND status='ACTIVE'").fetchall()
        for acc in accs:
            if acc["balance"] <= 0 and acc["account_type"] != "LOAN": continue
            last = parse_ad_date(acc["last_accrual_date"] or "")
            today = date.today()
            days = days_between(last, today) if last else 1
            if days <= 0: days = 1
            rate = effective_rate(cur, acc)
            daily = acc["balance"] * (rate / 100.0) / 365.0
            add = round(daily * days, 2)
            new_accr = round((acc["accrued_interest"] or 0) + add, 2)
            cur.execute("UPDATE accounts SET accrued_interest = ?, last_accrual_date = ? WHERE account_id = ?", (new_accr, today_ad(), acc["account_id"]))
            # Post to GL: Loan interest income (CR), Savings interest expense (DR)
            if acc["account_type"] == "LOAN":
                gl = SYSTEM_ACCOUNTS["LOAN_INTEREST_INCOME"]
                cur.execute("UPDATE accounts SET balance = balance + ? WHERE account_id = ?", (add, gl))
                tid = next_tran_id(cur)
                cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (tid, today_ad(), gl, "CR", add, add, f"INTEREST INCOME {acc['account_id']}", "ACCRUAL", user["user_id"], "APPROVED", sol, "5555", "NPR", now_ad()))
            elif acc["account_type"] in ("SAVINGS", "CURRENT"):
                gl = SYSTEM_ACCOUNTS["SAVINGS_INTEREST_EXPENSE"]
                cur.execute("UPDATE accounts SET balance = balance + ? WHERE account_id = ?", (add, gl))
                tid = next_tran_id(cur)
                cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, remarks, posted_by, approved_by, sol_id, scheme_code, currency, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (tid, today_ad(), gl, "DR", add, add, f"INTEREST EXPENSE {acc['account_id']}", "ACCRUAL", user["user_id"], "APPROVED", sol, "4444", "NPR", now_ad()))
        cur.execute("INSERT OR REPLACE INTO day_status (sol_id, status, last_open, last_close) VALUES (?, 'CLOSED', COALESCE((SELECT last_open FROM day_status WHERE sol_id=?), ''), ?)", (sol, sol, now_ad()))
        cur.commit()
        return {"message": "DAY CLOSED. Daily accrual posted to GL accounts."}
    finally: cur.close()

@app.post("/api/day-open")
def day_open(authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        cur.execute("INSERT OR REPLACE INTO day_status (sol_id, status, last_open, last_close) VALUES (?, 'OPEN', ?, COALESCE((SELECT last_close FROM day_status WHERE sol_id=?), ''))", (user["sol_id"], now_ad(), user["sol_id"]))
        cur.commit()
        return {"message": "DAY OPENED."}
    finally: cur.close()

@app.get("/api/role-center")
def role_center(authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db(); cur = DBC(conn)
    try:
        total_deposits = cur.execute("SELECT SUM(balance) as s FROM accounts WHERE category='CUSTOMER' AND account_type IN ('SAVINGS','CURRENT')").fetchone()["s"] or 0
        total_loans = cur.execute("SELECT SUM(balance) as s FROM accounts WHERE category='CUSTOMER' AND account_type='LOAN'").fetchone()["s"] or 0
        total_cash = cur.execute("SELECT SUM(balance) as s FROM accounts WHERE account_type='CASH'").fetchone()["s"] or 0
        total_nrb = cur.execute("SELECT SUM(balance) as s FROM accounts WHERE account_type='NRB'").fetchone()["s"] or 0
        total_tds = cur.execute("SELECT SUM(balance) as s FROM accounts WHERE account_type='TDS'").fetchone()["s"] or 0
        pending = cur.execute("SELECT COUNT(*) as c FROM pending_approvals WHERE status='PENDING'").fetchone()["c"]
        return {"total_deposits": round(total_deposits, 2), "total_loans": round(total_loans, 2), "total_cash": round(total_cash, 2), "total_nrb": round(total_nrb, 2), "total_tds": round(total_tds, 2), "pending_approvals": pending}
    finally: cur.close()

# ============ RUN SERVER ============
if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
