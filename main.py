import sqlite3
import hashlib
import secrets
import json
import os
from datetime import datetime, date
from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

app = FastAPI(title="nEPCBSnp - T24 Grade Interest & Customer Master Edition")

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

def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def hash_pw(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

def shorten_name(name: str, max_len: int = 16) -> str:
    if not name:
        return ""
    name = " ".join(name.strip().upper().split())
    if len(name) <= max_len:
        return name
    words = name.split()
    if len(words) == 1:
        return name[:max_len - 1] + "."
    first = words[0]
    rest = " ".join(w[0] + "." for w in words[1:])
    cand = f"{first} {rest}".strip()
    return cand if len(cand) <= max_len else name[:max_len - 1].rstrip() + "."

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

    # CUSTOMER MASTER with all optional KYC fields
    cur.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            customer_id TEXT PRIMARY KEY,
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

    # SCHEME MASTER
    cur.execute("""
        CREATE TABLE IF NOT EXISTS schemes (
            scheme_code TEXT PRIMARY KEY,
            scheme_name TEXT NOT NULL,
            account_type TEXT NOT NULL DEFAULT 'SAVINGS',
            base_rate REAL NOT NULL DEFAULT 4.0,
            premium REAL NOT NULL DEFAULT 0.5,
            fixed_rate_flag INTEGER NOT NULL DEFAULT 0,
            tds_rate REAL NOT NULL DEFAULT 5.0,
            min_balance REAL DEFAULT 0.0,
            status TEXT DEFAULT 'ACTIVE'
        )
    """)

    # BASE RATE HISTORY (monthly AD change)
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
            holder_name TEXT NOT NULL,
            address TEXT DEFAULT '',
            sol_id TEXT NOT NULL,
            scheme_code TEXT NOT NULL,
            seq_no TEXT NOT NULL,
            account_type TEXT NOT NULL DEFAULT 'SAVINGS',
            balance REAL NOT NULL DEFAULT 0.0,
            opening_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            interest_rate REAL DEFAULT 0.0,
            fixed_interest_rate REAL DEFAULT NULL,
            category TEXT DEFAULT 'CUSTOMER',
            loan_principal REAL DEFAULT 0.0,
            loan_term_months INTEGER DEFAULT 0,
            maturity_date TEXT DEFAULT ''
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
            posted_by TEXT NOT NULL,
            approved_by TEXT DEFAULT 'SYSTEM',
            sol_id TEXT DEFAULT '',
            scheme_code TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS account_seq (
            sol_id TEXT NOT NULL,
            scheme_code TEXT NOT NULL,
            last_seq INTEGER NOT NULL DEFAULT -1,
            PRIMARY KEY (sol_id, scheme_code)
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

    # Seed branches
    cur.execute("SELECT COUNT(*) FROM branches")
    if cur.fetchone()[0] == 0:
        cur.executemany("INSERT INTO branches VALUES (?, ?, ?, ?)", [
            ("100001", "KATHMANDU MAIN BRANCH", "Kamaladi, Kathmandu", "NEPAL BANK LTD"),
            ("100002", "THAPATHALI BRANCH", "Thapathali, Kathmandu", "NEPAL BANK LTD"),
        ])

    # Seed users
    cur.execute("SELECT COUNT(*) FROM users")
    if cur.fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO users (user_id, password_hash, sol_id, branch_name, role, full_name, txn_limit, approval_limit, status, teller_cash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', 0)",
            [
                ("OPUSER",   hash_pw("op123"),      "100001", "KATHMANDU MAIN BRANCH", "OPUSER",  "SUPER ADMIN (OP USER)", 999999999, 999999999),
                ("ADMIN",    hash_pw("admin123"),   "100001", "KATHMANDU MAIN BRANCH", "ADMIN",   "BRANCH ADMIN",          500000,    500000),
                ("TELLER01", hash_pw("finacle123"), "100001", "KATHMANDU MAIN BRANCH", "MAKER",   "HEAD TELLER",           50000,     50000),
                ("TELLER02", hash_pw("finacle123"), "100002", "THAPATHALI BRANCH",     "MAKER",   "TELLER THAPATHALI",     50000,     50000),
                ("MANAGER1", hash_pw("admin123"),   "100001", "KATHMANDU MAIN BRANCH", "CHECKER", "BRANCH MANAGER",        500000,    500000),
            ]
        )

    # Seed base rate
    cur.execute("SELECT COUNT(*) FROM base_rate_history")
    if cur.fetchone()[0] == 0:
        cur.execute("INSERT INTO base_rate_history (month_key, base_rate, changed_by, changed_at) VALUES (?, ?, ?, ?)",
                    (month_key_ad(), 6.50, "SYSTEM", now_ad()))

    # Seed schemes
    cur.execute("SELECT COUNT(*) FROM schemes")
    if cur.fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO schemes VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE')",
            [
                ("5012", "SAVING ACCOUNT",         "SAVINGS", 6.50, 0.50, 0, 5.0, 100.0),
                ("5013", "SALARY ACCOUNT",         "SAVINGS", 6.50, 0.00, 0, 5.0, 0.0),
                ("5014", "SAVING PREMIUM ACCOUNT", "SAVINGS", 6.50, 1.50, 0, 5.0, 1000.0),
                ("5020", "CURRENT ACCOUNT",        "CURRENT", 6.50, 0.00, 0, 15.0, 5000.0),
                ("7001", "LOAN ACCOUNT",           "LOAN",    6.50, 4.00, 0, 15.0, 0.0),
                ("9999", "CASH VAULT (INTERNAL)",  "CASH",    0.0,  0.0,  1, 0.0, 0.0),
                ("8888", "RECONCILIATION",         "RECON",   0.0,  0.0,  1, 0.0, 0.0),
                ("7777", "NRB ACCOUNT",            "NRB",     0.0,  0.0,  1, 0.0, 0.0),
                ("6666", "TDS PAYABLE",            "TDS",     0.0,  0.0,  1, 0.0, 0.0),
            ]
        )

    # Seed day status
    cur.execute("SELECT COUNT(*) FROM day_status")
    if cur.fetchone()[0] == 0:
        cur.executemany("INSERT INTO day_status VALUES (?, 'OPEN', ?, '')", [("100001", now_ad()), ("100002", now_ad())])

    # Seed customers & accounts
    cur.execute("SELECT COUNT(*) FROM customers")
    if cur.fetchone()[0] == 0:
        cur.executemany("""
            INSERT INTO customers (customer_id, name, address, dob, citizenship_no, id_issue_office, district, phone, email, occupation, father_name, mother_name, sol_id, kyc_status, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'VERIFIED', 'SYSTEM', ?)
        """, [
            ("CUST001", "RAJU KHATRY", "KATHMANDU, NEPAL", "12-04-1988", "27-01-0088888", "DISTRICT ADMIN KTM", "KATHMANDU", "9841000001", "raju@mail.com", "SERVICE", "RAM KHATRY", "SITA KHATRY", "100001", now_ad()),
            ("CUST002", "SADHANA PATHAK", "LALITPUR, NEPAL", "05-09-1992", "27-01-0077777", "DISTRICT ADMIN LALITPUR", "LALITPUR", "9841000002", "sadhana@mail.com", "TEACHER", "HARI PATHAK", "GITA PATHAK", "100001", now_ad()),
            ("CUST003", "SHREEANSH NIRAULA", "BHAKTAPUR, NEPAL", "20-02-1985", "27-01-0066666", "DISTRICT ADMIN BHAKTAPUR", "BHAKTAPUR", "9841000003", "shreeansh@mail.com", "BUSINESS", "KRISHNA NIRAULA", "RADHA NIRAULA", "100001", now_ad()),
            ("CUST004", "UNNATI NIRAULA", "THAPATHALI, KTM", "15-11-1990", "27-01-0055555", "DISTRICT ADMIN KTM", "KATHMANDU", "9841000004", "unnati@mail.com", "ENGINEER", "MOHAN NIRAULA", "LAXMI NIRAULA", "100002", now_ad()),
        ])

    cur.execute("SELECT COUNT(*) FROM accounts")
    if cur.fetchone()[0] == 0:
        internal = [
            ("100001999900000", "INTERNAL", "KATHMANDU MAIN CASH VAULT", "KATHMANDU MAIN VAULT, NEPAL", "100001", "9999", "00000", "CASH", 5000000.00, BOD_DATE, "ACTIVE", 0.0, None, "INTERNAL", 0, 0, ""),
            ("100002999900000", "INTERNAL", "THAPATHALI CASH VAULT", "THAPATHALI, KATHMANDU", "100002", "9999", "00000", "CASH", 3000000.00, BOD_DATE, "ACTIVE", 0.0, None, "INTERNAL", 0, 0, ""),
            ("100001888800000", "INTERNAL", "RECONCILIATION ACCOUNT", "HEAD OFFICE, KATHMANDU", "100001", "8888", "00000", "RECON", 2500000.00, BOD_DATE, "ACTIVE", 0.0, None, "INTERNAL", 0, 0, ""),
            ("100001777700000", "INTERNAL", "NRB ACCOUNT", "NEPAL RASTRA BANK, KATHMANDU", "100001", "7777", "00000", "NRB", 8000000.00, BOD_DATE, "ACTIVE", 0.0, None, "INTERNAL", 0, 0, ""),
            ("100001666600000", "INTERNAL", "TDS PAYABLE ACCOUNT", "HEAD OFFICE, KATHMANDU", "100001", "6666", "00000", "TDS", 0.00, BOD_DATE, "ACTIVE", 0.0, None, "INTERNAL", 0, 0, ""),
        ]
        cur.executemany("""
            INSERT INTO accounts (account_id, customer_id, holder_name, address, sol_id, scheme_code, seq_no, account_type, balance, opening_date, status, interest_rate, fixed_interest_rate, category, loan_principal, loan_term_months, maturity_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, internal)

        cust_accounts = [
            ("100001501200000", "CUST001", "RAJU KHATRY", "KATHMANDU, NEPAL", "100001", "5012", "00000", "SAVINGS", 45000.00, BOD_DATE, "ACTIVE", 7.0, None, "CUSTOMER", 0, 0, ""),
            ("100001501200001", "CUST002", "SADHANA PATHAK", "LALITPUR, NEPAL", "100001", "5013", "00000", "SAVINGS", 25000.00, BOD_DATE, "ACTIVE", 6.5, None, "CUSTOMER", 0, 0, ""),
            ("100001501200002", "CUST003", "SHREEANSH NIRAULA", "BHAKTAPUR, NEPAL", "100001", "5014", "00000", "SAVINGS", 5000000.00, BOD_DATE, "ACTIVE", 8.0, None, "CUSTOMER", 0, 0, ""),
            ("100002501200000", "CUST004", "UNNATI NIRAULA", "THAPATHALI, KTM", "100002", "5012", "00000", "SAVINGS", 12000.00, BOD_DATE, "ACTIVE", 7.0, None, "CUSTOMER", 0, 0, ""),
        ]
        cur.executemany("""
            INSERT INTO accounts (account_id, customer_id, holder_name, address, sol_id, scheme_code, seq_no, account_type, balance, opening_date, status, interest_rate, fixed_interest_rate, category, loan_principal, loan_term_months, maturity_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, cust_accounts)

        for sol, sch, seq in [("100001","5012",1),("100001","5013",0),("100001","5014",0),("100002","5012",0),
                              ("100001","9999",0),("100002","9999",0),("100001","8888",0),("100001","7777",0),("100001","6666",0)]:
            cur.execute("INSERT INTO account_seq (sol_id, scheme_code, last_seq) VALUES (?, ?, ?)", (sol, sch, seq))

        initial_ledger = [
            ("S1001", BOD_DATE, "100001501200000", "CR", 45000.00, 45000.00, "OPENING BALANCE B/F", "SYSTEM", "SYSTEM", "100001", "5012", now_ad()),
            ("S1002", BOD_DATE, "100001501200001", "CR", 25000.00, 25000.00, "OPENING BALANCE B/F", "SYSTEM", "SYSTEM", "100001", "5013", now_ad()),
            ("S1003", BOD_DATE, "100001501200002", "CR", 5000000.00, 5000000.00, "OPENING BALANCE B/F", "SYSTEM", "SYSTEM", "100001", "5014", now_ad()),
            ("S1004", BOD_DATE, "100002501200000", "CR", 12000.00, 12000.00, "OPENING BALANCE B/F", "SYSTEM", "SYSTEM", "100002", "5012", now_ad()),
            ("S1005", BOD_DATE, "100001999900000", "CR", 5000000.00, 5000000.00, "VAULT OPENING", "SYSTEM", "SYSTEM", "100001", "9999", now_ad()),
            ("S1006", BOD_DATE, "100002999900000", "CR", 3000000.00, 3000000.00, "VAULT OPENING", "SYSTEM", "SYSTEM", "100002", "9999", now_ad()),
            ("S1007", BOD_DATE, "100001888800000", "CR", 2500000.00, 2500000.00, "RECONCILIATION OPENING", "SYSTEM", "SYSTEM", "100001", "8888", now_ad()),
            ("S1008", BOD_DATE, "100001777700000", "CR", 8000000.00, 8000000.00, "NRB OPENING", "SYSTEM", "SYSTEM", "100001", "7777", now_ad()),
        ]
        cur.executemany("""
            INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
    sol_id: str = "100001"

class SchemeCreateRequest(BaseModel):
    scheme_code: str
    scheme_name: str
    account_type: str = "SAVINGS"
    base_rate: float = 6.5
    premium: float = 0.5
    fixed_rate_flag: int = 0
    tds_rate: float = 5.0
    min_balance: float = 0.0

class BaseRateChangeRequest(BaseModel):
    base_rate: float
    month_key: str = ""  # optional, defaults to current MM-YYYY

class OpenAccountRequest(BaseModel):
    customer_id: str
    sol_id: str
    scheme_code: str
    account_type: str = "SAVINGS"
    loan_principal: float = 0.0
    loan_term_months: int = 0
    fixed_interest_rate: float = None

class TransactionRequest(BaseModel):
    dr_acc: str
    cr_acc: str
    amount: float
    particulars: str = ""

class DepositWithdrawRequest(BaseModel):
    account_id: str
    amount: float
    particulars: str = ""

class EditAccountRequest(BaseModel):
    account_id: str
    holder_name: str = None
    address: str = None
    status: str = None
    fixed_interest_rate: float = None

class EditSchemeRequest(BaseModel):
    scheme_code: str
    scheme_name: str = None
    base_rate: float = None
    premium: float = None
    fixed_rate_flag: int = None
    tds_rate: float = None
    status: str = None

class CloseAccountRequest(BaseModel):
    account_id: str
    reason: str = ""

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
    quarter_month: str  # "03", "06", "09", "12" or empty for current quarter


def verify_token(authorization: str = Header(None)):
    if not authorization or authorization not in ACTIVE_SESSIONS:
        raise HTTPException(status_code=401, detail="SESSION EXPIRED OR UNAUTHORIZED.")
    return ACTIVE_SESSIONS[authorization]

def require_roles(session, allowed_roles):
    if session["role"] not in allowed_roles:
        raise HTTPException(status_code=403, detail=f"ACCESS DENIED. REQUIRED ROLE: {', '.join(allowed_roles)}.")

def next_tran_id(cur):
    cur.execute("SELECT COUNT(*) FROM ledger")
    return f"S{2000 + cur.fetchone()[0]}"

def next_account_number(cur, sol_id: str, scheme_code: str):
    cur.execute("SELECT last_seq FROM account_seq WHERE sol_id = ? AND scheme_code = ?", (sol_id, scheme_code))
    row = cur.fetchone()
    if row:
        next_seq = row["last_seq"] + 1
        cur.execute("UPDATE account_seq SET last_seq = ? WHERE sol_id = ? AND scheme_code = ?", (next_seq, sol_id, scheme_code))
    else:
        next_seq = 0
        cur.execute("INSERT INTO account_seq (sol_id, scheme_code, last_seq) VALUES (?, ?, ?)", (sol_id, scheme_code, 0))
    seq_str = f"{next_seq:05d}"
    return f"{sol_id}{scheme_code}{seq_str}", seq_str

def next_customer_id(cur):
    cur.execute("SELECT COUNT(*) FROM customers")
    return f"CUST{cur.fetchone()[0] + 1:03d}"

def current_base_rate(cur):
    cur.execute("SELECT base_rate FROM base_rate_history ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    return round(row["base_rate"], 2) if row else 6.50

def effective_rate(cur, account):
    if account["fixed_interest_rate"] is not None:
        return round(account["fixed_interest_rate"], 2)
    cur.execute("SELECT base_rate, premium, fixed_rate_flag FROM schemes WHERE scheme_code = ?", (account["scheme_code"],))
    sch = cur.fetchone()
    if not sch:
        return round(account["interest_rate"] or 0.0, 2)
    if sch["fixed_rate_flag"]:
        return round(sch["base_rate"], 2)
    base = current_base_rate(cur)
    return round(base + sch["premium"], 2)

def queue_pending(cur, ptype, payload_json, requested_by):
    cur.execute("INSERT INTO pending_approvals (type, payload, requested_by, requested_at, status) VALUES (?, ?, ?, ?, 'PENDING')",
                (ptype, payload_json, requested_by, now_ad()))

def log_audit(cur, action, details, performed_by):
    cur.execute("INSERT INTO audit_log (action, details, performed_by, performed_at) VALUES (?, ?, ?, ?)",
                (action, details, performed_by, now_ad()))

def ensure_day_open(cur, sol_id):
    cur.execute("SELECT status FROM day_status WHERE sol_id = ?", (sol_id,))
    row = cur.fetchone()
    if row and row["status"] == "CLOSED":
        raise HTTPException(status_code=400, detail="DAY IS CLOSED. PERFORM DAY OPEN FIRST.")

def needs_approval_for(user):
    return user["role"] not in ("OPUSER",)


# ---------- Routes ----------

@app.get("/")
def serve_ui():
    return FileResponse("index.html")

@app.post("/api/login")
def login(req: LoginRequest):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ? AND password_hash = ? AND status = 'ACTIVE'",
                (req.user_id.upper(), hash_pw(req.password)))
    user = cur.fetchone()
    conn.close()
    if not user:
        raise HTTPException(status_code=401, detail="INVALID USER ID OR PASSWORD.")
    token = secrets.token_hex(16)
    session_data = {
        "user_id": user["user_id"], "sol_id": user["sol_id"], "branch_name": user["branch_name"],
        "role": user["role"], "full_name": user["full_name"], "txn_limit": user["txn_limit"],
        "approval_limit": user["approval_limit"], "bod_date": BOD_DATE
    }
    ACTIVE_SESSIONS[token] = session_data
    return {"token": token, "session": session_data}

@app.post("/api/logout")
def logout(authorization: str = Header(None)):
    if authorization in ACTIVE_SESSIONS:
        del ACTIVE_SESSIONS[authorization]
    return {"status": "LOGGED OUT"}

# ---------- CUSTOMER MASTER ----------

@app.get("/api/customers")
def list_customers(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM customers ORDER BY customer_id")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"customers": rows}

@app.post("/api/customers")
def create_customer(req: CustomerCreateRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="CUSTOMER NAME REQUIRED.")
    conn = get_db()
    cur = conn.cursor()
    cid = next_customer_id(cur)
    cur.execute("""
        INSERT INTO customers (customer_id, name, address, dob, citizenship_no, id_issue_office, district, phone, email, occupation, father_name, mother_name, sol_id, kyc_status, created_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'VERIFIED', ?, ?)
    """, (cid, req.name.upper(), req.address.upper(), req.dob, req.citizenship_no.upper(), req.id_issue_office.upper(),
          req.district.upper(), req.phone, req.email, req.occupation.upper(), req.father_name.upper(), req.mother_name.upper(),
          req.sol_id, user["user_id"], now_ad()))
    log_audit(cur, "CUSTOMER.CREATE", cid, user["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"CUSTOMER {cid} CREATED FOR {req.name.upper()}.", "customer_id": cid}

@app.get("/api/customers/{customer_id}")
def get_customer(customer_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id.upper(),))
    c = cur.fetchone()
    if not c:
        conn.close()
        raise HTTPException(status_code=404, detail="CUSTOMER NOT FOUND.")
    cur.execute("SELECT * FROM accounts WHERE customer_id = ? ORDER BY account_id", (customer_id.upper(),))
    accs = [dict(a) for a in cur.fetchall()]
    conn.close()
    return {"customer": dict(c), "accounts": accs}

# ---------- SCHEME MASTER & BASE RATE ----------

@app.get("/api/schemes")
def list_schemes(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM schemes ORDER BY scheme_code")
    schemes = [dict(r) for r in cur.fetchall()]
    base = current_base_rate(cur)
    conn.close()
    return {"schemes": schemes, "current_base_rate": base, "month_key": month_key_ad()}

@app.post("/api/schemes")
def create_scheme(req: SchemeCreateRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN"])
    code = req.scheme_code.strip().upper()
    if len(code) != 4:
        raise HTTPException(status_code=400, detail="SCHEME CODE MUST BE 4 CHARACTERS.")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM schemes WHERE scheme_code = ?", (code,))
    if cur.fetchone():
        conn.close()
        raise HTTPException(status_code=400, detail="SCHEME CODE EXISTS.")
    cur.execute("INSERT INTO schemes VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE')",
                (code, req.scheme_name.upper(), req.account_type.upper(), req.base_rate, req.premium, req.fixed_rate_flag, req.tds_rate, req.min_balance))
    log_audit(cur, "SCHEME.CREATE", code, user["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"SCHEME {code} - {req.scheme_name.upper()} CREATED."}

@app.post("/api/schemes/edit")
def edit_scheme(req: EditSchemeRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN"])
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM schemes WHERE scheme_code = ?", (req.scheme_code.upper(),))
    sch = cur.fetchone()
    if not sch:
        conn.close()
        raise HTTPException(status_code=404, detail="SCHEME NOT FOUND.")
    updates, params = [], []
    for field, val in [("scheme_name", req.scheme_name), ("base_rate", req.base_rate), ("premium", req.premium),
                       ("fixed_rate_flag", req.fixed_rate_flag), ("tds_rate", req.tds_rate), ("status", req.status)]:
        if val is not None:
            updates.append(f"{field} = ?")
            params.append(val.upper() if isinstance(val, str) else val)
    if not updates:
        conn.close()
        raise HTTPException(status_code=400, detail="NOTHING TO UPDATE.")
    params.append(req.scheme_code.upper())
    cur.execute(f"UPDATE schemes SET {', '.join(updates)} WHERE scheme_code = ?", params)
    log_audit(cur, "SCHEME.EDIT", req.scheme_code.upper(), user["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"SCHEME {req.scheme_code.upper()} UPDATED."}

@app.get("/api/base-rate")
def get_base_rate(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    rate = current_base_rate(cur)
    cur.execute("SELECT * FROM base_rate_history ORDER BY id DESC LIMIT 24")
    hist = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"current_base_rate": rate, "month_key": month_key_ad(), "history": hist}

@app.post("/api/base-rate")
def set_base_rate(req: BaseRateChangeRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN"])
    mk = req.month_key.strip() or month_key_ad()
    conn = get_db()
    cur = conn.cursor()
    cur.execute("INSERT INTO base_rate_history (month_key, base_rate, changed_by, changed_at) VALUES (?, ?, ?, ?)",
                (mk, req.base_rate, user["user_id"], now_ad()))
    log_audit(cur, "BASE_RATE.CHANGE", f"{mk} => {req.base_rate}%", user["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"BASE RATE FOR {mk} SET TO {req.base_rate:.2f}%."}

# ---------- DAY OPEN / CLOSE ----------

@app.get("/api/day-status/{sol_id}")
def get_day_status(sol_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM day_status WHERE sol_id = ?", (sol_id,))
    row = cur.fetchone()
    vault_id = sol_id + "999900000"
    cur.execute("SELECT balance FROM accounts WHERE account_id = ?", (vault_id,))
    v = cur.fetchone()
    vault_bal = round(v["balance"], 2) if v else 0.0
    conn.close()
    return {"sol_id": sol_id, "status": row["status"] if row else "OPEN", "last_open": row["last_open"] if row else "", "last_close": row["last_close"] if row else "", "vault_debit_balance": vault_bal}

@app.post("/api/day-open")
def day_open(authorization: str = Header(None)):
    user = verify_token(authorization)
    sol_id = user["sol_id"]
    conn = get_db()
    cur = conn.cursor()
    cur.execute("INSERT OR REPLACE INTO day_status (sol_id, status, last_open, last_close) VALUES (?, 'OPEN', ?, COALESCE((SELECT last_close FROM day_status WHERE sol_id=?), ''))",
                (sol_id, now_ad(), sol_id))
    log_audit(cur, "DAY_OPEN", f"SOL {sol_id}", user["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"DAY OPENED FOR SOL {sol_id} ({today_ad()})."}

@app.post("/api/day-close")
def day_close(authorization: str = Header(None)):
    user = verify_token(authorization)
    sol_id = user["sol_id"]
    conn = get_db()
    cur = conn.cursor()
    cur.execute("UPDATE users SET teller_cash = 0.0 WHERE sol_id = ?", (sol_id,))
    vault_id = sol_id + "999900000"
    nrb_id = sol_id + "777700000"
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (vault_id,))
    vault = cur.fetchone()
    if vault and vault["balance"] != 0:
        sweep = round(vault["balance"], 2)
        cur.execute("SELECT * FROM accounts WHERE account_id = ?", (nrb_id,))
        nrb = cur.fetchone()
        if nrb:
            new_nrb = round(nrb["balance"] + sweep, 2)
            cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_nrb, nrb_id))
            cur.execute("UPDATE accounts SET balance = 0.0 WHERE account_id = ?", (vault_id,))
            tid = next_tran_id(cur)
            cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (tid, today_ad(), vault_id, "CR", sweep, 0.0, "DAY CLOSE CASH SWEEP TO NRB", user["user_id"], "APPROVED", sol_id, "9999", now_ad()))
            cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (tid, today_ad(), nrb_id, "DR", sweep, new_nrb, "DAY CLOSE CASH FROM VAULT", user["user_id"], "APPROVED", sol_id, "7777", now_ad()))
    cur.execute("INSERT OR REPLACE INTO day_status (sol_id, status, last_open, last_close) VALUES (?, 'CLOSED', COALESCE((SELECT last_open FROM day_status WHERE sol_id=?), ''), ?)",
                (sol_id, sol_id, now_ad()))
    log_audit(cur, "DAY_CLOSE", f"SOL {sol_id}", user["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"DAY CLOSED FOR SOL {sol_id}. TELLER CASH / VAULT BALANCE = 0.00."}

@app.get("/api/teller-cash")
def get_teller_cash(authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    sol_id = user["sol_id"]
    vault_id = sol_id + "999900000"
    cur.execute("SELECT balance FROM accounts WHERE account_id = ?", (vault_id,))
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
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT SUM(balance) as total_deposits FROM accounts WHERE category='CUSTOMER' AND account_type IN ('SAVINGS','CURRENT')")
    total_deposits = cur.fetchone()["total_deposits"] or 0
    cur.execute("SELECT SUM(balance) as total_loans FROM accounts WHERE category='CUSTOMER' AND account_type='LOAN'")
    total_loans = cur.fetchone()["total_loans"] or 0
    cur.execute("SELECT SUM(balance) as total_cash FROM accounts WHERE account_type='CASH'")
    total_cash = cur.fetchone()["total_cash"] or 0
    cur.execute("SELECT SUM(balance) as total_tds FROM accounts WHERE account_type='TDS'")
    total_tds = cur.fetchone()["total_tds"] or 0
    cur.execute("SELECT COUNT(*) as cnt FROM pending_approvals WHERE status='PENDING'")
    pending = cur.fetchone()["cnt"]
    cur.execute("SELECT COUNT(*) as cnt FROM customers")
    total_customers = cur.fetchone()["cnt"]
    cur.execute("SELECT status FROM day_status WHERE sol_id = ?", (user["sol_id"],))
    ds = cur.fetchone()
    vault_id = user["sol_id"] + "999900000"
    cur.execute("SELECT balance FROM accounts WHERE account_id = ?", (vault_id,))
    v = cur.fetchone()
    vault_bal = round(v["balance"], 2) if v else 0.0
    base = current_base_rate(cur)
    conn.close()
    return {
        "total_deposits": round(total_deposits, 2),
        "total_loans": round(total_loans, 2),
        "total_cash": round(total_cash, 2),
        "total_tds": round(total_tds, 2),
        "pending_approvals": pending,
        "total_customers": total_customers,
        "day_status": ds["status"] if ds else "OPEN",
        "vault_debit_balance": vault_bal,
        "current_base_rate": base
    }

# ---------- TRANSFER / DEPOSIT / WITHDRAW ----------

def _execute_transfer(cur, dr_acc, cr_acc, amount, particulars, posted_by, sol_id):
    ensure_day_open(cur, sol_id)
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (dr_acc,))
    dr = cur.fetchone()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (cr_acc,))
    cr = cur.fetchone()
    if not dr or not cr:
        raise HTTPException(status_code=404, detail="INVALID DEBIT OR CREDIT ACCOUNT.")
    if dr["status"] != "ACTIVE" or cr["status"] != "ACTIVE":
        raise HTTPException(status_code=400, detail="ACCOUNT IS NOT ACTIVE.")
    if dr["balance"] < amount:
        raise HTTPException(status_code=400, detail=f"INSUFFICIENT FUNDS IN {dr['account_id']}.")

    dr_short = shorten_name(dr["holder_name"], 16)
    cr_short = shorten_name(cr["holder_name"], 16)
    auto_desc = f"FT FROM {dr['account_id']} ({dr_short}) TO {cr['account_id']} ({cr_short})"
    final_part = f"{particulars.upper()} | {auto_desc}" if particulars and particulars.strip() else auto_desc

    new_dr = round(dr["balance"] - amount, 2)
    new_cr = round(cr["balance"] + amount, 2)
    tid = next_tran_id(cur)
    td = today_ad()

    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_dr, dr["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_cr, cr["account_id"]))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, dr["account_id"], "DR", amount, new_dr, final_part, posted_by, "APPROVED", dr["sol_id"], dr["scheme_code"], now_ad()))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, cr["account_id"], "CR", amount, new_cr, final_part, posted_by, "APPROVED", cr["sol_id"], cr["scheme_code"], now_ad()))
    log_audit(cur, "FUND.TRANSFER", f"{dr_acc} -> {cr_acc} NPR {amount}", posted_by)
    return tid, {
        "tran_id": tid, "type": "FUND.TRANSFER",
        "from": {"account_id": dr["account_id"], "name": dr["holder_name"], "short_name": dr_short, "debit": round(amount, 2), "credit": 0.0, "new_balance": new_dr},
        "to": {"account_id": cr["account_id"], "name": cr["holder_name"], "short_name": cr_short, "debit": 0.0, "credit": round(amount, 2), "new_balance": new_cr},
        "description": final_part
    }

@app.post("/api/tm")
def post_transaction(req: TransactionRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")
    if req.dr_acc.upper() == req.cr_acc.upper():
        raise HTTPException(status_code=400, detail="DEBIT AND CREDIT ACCOUNTS CANNOT BE SAME.")
    conn = get_db()
    cur = conn.cursor()
    if needs_approval_for(user):
        payload = json.dumps({"dr_acc": req.dr_acc.upper(), "cr_acc": req.cr_acc.upper(), "amount": req.amount, "particulars": req.particulars.upper() if req.particulars else ""})
        queue_pending(cur, "TRANSFER", payload, user["user_id"])
        conn.commit(); conn.close()
        return {"message": f"FUND.TRANSFER NPR {req.amount:.2f} queued for CHECKER approval (INAU)."}
    try:
        tid, posting = _execute_transfer(cur, req.dr_acc.upper(), req.cr_acc.upper(), req.amount, req.particulars, user["user_id"], user["sol_id"])
    except HTTPException:
        conn.close(); raise
    conn.commit(); conn.close()
    return {"message": f"FUND.TRANSFER posted. Doc No {tid}.", "posting": posting}

def _execute_deposit(cur, account_id, amount, particulars, posted_by, sol_id):
    ensure_day_open(cur, sol_id)
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,))
    acc = cur.fetchone()
    if not acc:
        raise HTTPException(status_code=404, detail=f"ACCOUNT {account_id} NOT FOUND.")
    if acc["status"] != "ACTIVE":
        raise HTTPException(status_code=400, detail="ACCOUNT NOT ACTIVE.")
    vault_id = sol_id + "999900000"
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (vault_id,))
    vault = cur.fetchone()
    if not vault:
        raise HTTPException(status_code=404, detail=f"VAULT {vault_id} NOT FOUND.")
    new_acc = round(acc["balance"] + amount, 2)
    new_vault = round(vault["balance"] - amount, 2)
    tid = next_tran_id(cur)
    td = today_ad()
    part = particulars.upper() if particulars and particulars.strip() else "CASH DEPOSIT"
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_acc, acc["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault, vault_id))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, acc["account_id"], "CR", amount, new_acc, part, posted_by, "APPROVED", acc["sol_id"], acc["scheme_code"], now_ad()))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, vault_id, "DR", amount, new_vault, part, posted_by, "APPROVED", vault["sol_id"], vault["scheme_code"], now_ad()))
    log_audit(cur, "TELLER.DEPOSIT", f"{account_id} NPR {amount}", posted_by)
    return tid, {
        "tran_id": tid, "type": "DEPOSIT",
        "account": {"account_id": acc["account_id"], "name": acc["holder_name"], "short_name": shorten_name(acc["holder_name"], 16), "debit": 0.0, "credit": round(amount, 2), "new_balance": new_acc},
        "vault": {"account_id": vault_id, "name": vault["holder_name"], "short_name": shorten_name(vault["holder_name"], 16), "debit": round(amount, 2), "credit": 0.0, "new_balance": new_vault},
        "description": part
    }

@app.post("/api/deposit")
def deposit(req: DepositWithdrawRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")
    conn = get_db(); cur = conn.cursor()
    if needs_approval_for(user):
        payload = json.dumps({"account_id": req.account_id.upper(), "amount": req.amount, "particulars": req.particulars.upper() if req.particulars else "", "sol_id": user["sol_id"]})
        queue_pending(cur, "DEPOSIT", payload, user["user_id"])
        conn.commit(); conn.close()
        return {"message": f"TELLER.DEPOSIT NPR {req.amount:.2f} queued for CHECKER approval (INAU)."}
    try:
        tid, posting = _execute_deposit(cur, req.account_id.upper(), req.amount, req.particulars, user["user_id"], user["sol_id"])
    except HTTPException:
        conn.close(); raise
    conn.commit(); conn.close()
    return {"message": f"TELLER.DEPOSIT posted. Doc No {tid}.", "posting": posting}

def _execute_withdraw(cur, account_id, amount, particulars, posted_by, sol_id):
    ensure_day_open(cur, sol_id)
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,))
    acc = cur.fetchone()
    if not acc:
        raise HTTPException(status_code=404, detail=f"ACCOUNT {account_id} NOT FOUND.")
    if acc["status"] != "ACTIVE":
        raise HTTPException(status_code=400, detail="ACCOUNT NOT ACTIVE.")
    if acc["balance"] < amount:
        raise HTTPException(status_code=400, detail=f"INSUFFICIENT FUNDS IN {acc['account_id']}.")
    vault_id = sol_id + "999900000"
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (vault_id,))
    vault = cur.fetchone()
    if not vault:
        raise HTTPException(status_code=404, detail=f"VAULT {vault_id} NOT FOUND.")
    new_acc = round(acc["balance"] - amount, 2)
    new_vault = round(vault["balance"] + amount, 2)
    tid = next_tran_id(cur)
    td = today_ad()
    part = particulars.upper() if particulars and particulars.strip() else "CASH WITHDRAWAL"
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_acc, acc["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault, vault_id))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, acc["account_id"], "DR", amount, new_acc, part, posted_by, "APPROVED", acc["sol_id"], acc["scheme_code"], now_ad()))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, td, vault_id, "CR", amount, new_vault, part, posted_by, "APPROVED", vault["sol_id"], vault["scheme_code"], now_ad()))
    log_audit(cur, "TELLER.WITHDRAW", f"{account_id} NPR {amount}", posted_by)
    return tid, {
        "tran_id": tid, "type": "WITHDRAW",
        "account": {"account_id": acc["account_id"], "name": acc["holder_name"], "short_name": shorten_name(acc["holder_name"], 16), "debit": round(amount, 2), "credit": 0.0, "new_balance": new_acc},
        "vault": {"account_id": vault_id, "name": vault["holder_name"], "short_name": shorten_name(vault["holder_name"], 16), "debit": 0.0, "credit": round(amount, 2), "new_balance": new_vault},
        "description": part
    }

@app.post("/api/withdraw")
def withdraw(req: DepositWithdrawRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")
    conn = get_db(); cur = conn.cursor()
    if needs_approval_for(user):
        payload = json.dumps({"account_id": req.account_id.upper(), "amount": req.amount, "particulars": req.particulars.upper() if req.particulars else "", "sol_id": user["sol_id"]})
        queue_pending(cur, "WITHDRAW", payload, user["user_id"])
        conn.commit(); conn.close()
        return {"message": f"TELLER.WITHDRAW NPR {req.amount:.2f} queued for CHECKER approval (INAU)."}
    try:
        tid, posting = _execute_withdraw(cur, req.account_id.upper(), req.amount, req.particulars, user["user_id"], user["sol_id"])
    except HTTPException:
        conn.close(); raise
    conn.commit(); conn.close()
    return {"message": f"TELLER.WITHDRAW posted. Doc No {tid}.", "posting": posting}

# ---------- QUARTERLY INTEREST POSTING + TDS ----------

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
        raise HTTPException(status_code=400, detail="QUARTER MONTH MUST BE 03, 06, 09 OR 12 (MAR/JUN/SEP/DEC).")

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE category='CUSTOMER' AND account_type IN ('SAVINGS','CURRENT') AND status='ACTIVE'")
    accounts = cur.fetchall()
    date_str = quarter_end_date(qm)
    posted = []
    total_interest = 0.0
    total_tds = 0.0

    tds_acc = user["sol_id"] + "666600000"
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (tds_acc,))
    tds_row = cur.fetchone()
    tds_balance = tds_row["balance"] if tds_row else 0.0

    for acc in accounts:
        if acc["balance"] <= 0:
            continue
        rate = effective_rate(cur, acc)
        # quarterly interest = balance * rate% / 4
        gross = round(acc["balance"] * (rate / 100.0) / 4.0, 2)
        if gross <= 0:
            continue
        # TDS: 5% for savings; 15% for current/call/corporate
        cur.execute("SELECT tds_rate FROM schemes WHERE scheme_code = ?", (acc["scheme_code"],))
        sch = cur.fetchone()
        tds_rate = float(sch["tds_rate"]) if sch else (5.0 if acc["account_type"] == "SAVINGS" else 15.0)
        tds_amt = round(gross * (tds_rate / 100.0), 2)
        net_interest = round(gross - tds_amt, 2)

        # Post interest credit to customer
        new_bal = round(acc["balance"] + net_interest, 2)
        tid = next_tran_id(cur)
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_bal, acc["account_id"]))
        cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, date_str, acc["account_id"], "CR", net_interest, new_bal, f"QUARTERLY INTEREST @ {rate}% (GROSS {gross:.2f}, TDS {tds_amt:.2f})", user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], now_ad()))
        # TDS credit to TDS payable account
        if tds_amt > 0 and tds_row:
            tds_balance = round(tds_balance + tds_amt, 2)
            cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (tid, date_str, tds_acc, "CR", tds_amt, tds_balance, f"TDS {tds_rate}% ON INTEREST {acc['account_id']}", user["user_id"], "APPROVED", user["sol_id"], "6666", now_ad()))
        cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (tds_balance, tds_acc))

        total_interest += net_interest
        total_tds += tds_amt
        posted.append({"account_id": acc["account_id"], "holder": acc["holder_name"], "rate": rate, "gross": gross, "tds": tds_amt, "net": net_interest, "new_balance": new_bal})

    log_audit(cur, "INTEREST.POST", f"Quarter {qm} — {len(posted)} accounts — Net {total_interest:.2f}, TDS {total_tds:.2f}", user["user_id"])
    conn.commit()
    conn.close()
    return {
        "message": f"QUARTERLY INTEREST POSTED FOR {len(posted)} ACCOUNTS. NET: NPR {total_interest:.2f} | TDS: NPR {total_tds:.2f}",
        "quarter_month": qm,
        "posting_date": date_str,
        "total_interest": round(total_interest, 2),
        "total_tds": round(total_tds, 2),
        "posted": posted
    }

# ---------- SEARCH / ACCOUNTS / LEDGER ----------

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
        "account": dict(acc),
        "effective_rate": eff_rate,
        "last_transaction": dict(last) if last else None,
        "entries_count": cnt,
        "dr_balance": round(dr_bal, 2),
        "cr_balance": round(cr_bal, 2),
        "net_movement": net_display,
        "is_asset_account": is_asset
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

@app.get("/api/accounts")
def list_accounts(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts ORDER BY customer_id, account_id")
    rows = [dict(r) for r in cur.fetchall()]
    cur.execute("SELECT account_id, SUM(CASE WHEN dr_cr='DR' THEN amount ELSE 0 END) as dr, SUM(CASE WHEN dr_cr='CR' THEN amount ELSE 0 END) as cr FROM ledger GROUP BY account_id")
    drcr = {r["account_id"]: dict(r) for r in cur.fetchall()}
    for r in rows:
        d = drcr.get(r["account_id"], {"dr": 0, "cr": 0})
        dr_val = round(d["dr"] or 0, 2)
        cr_val = round(d["cr"] or 0, 2)
        r["dr_balance"] = dr_val
        r["cr_balance"] = cr_val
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
    if len(sol_id) != 6 or not sol_id.isdigit():
        raise HTTPException(status_code=400, detail="SOL ID MUST BE 6 DIGITS.")
    if len(scheme_code) != 4:
        raise HTTPException(status_code=400, detail="SCHEME CODE MUST BE 4 CHARS.")

    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM branches WHERE sol_id = ?", (sol_id,))
    if not cur.fetchone():
        conn.close(); raise HTTPException(status_code=400, detail=f"SOL ID {sol_id} NOT REGISTERED.")
    cur.execute("SELECT * FROM customers WHERE customer_id = ?", (req.customer_id.upper(),))
    cust = cur.fetchone()
    if not cust:
        conn.close(); raise HTTPException(status_code=400, detail=f"CUSTOMER {req.customer_id.upper()} NOT FOUND. CREATE CUSTOMER FIRST.")
    cur.execute("SELECT * FROM schemes WHERE scheme_code = ?", (scheme_code,))
    sch = cur.fetchone()
    if not sch:
        conn.close(); raise HTTPException(status_code=400, detail=f"SCHEME {scheme_code} NOT FOUND.")

    if needs_approval_for(user):
        payload = json.dumps({
            "customer_id": req.customer_id.upper(), "sol_id": sol_id, "scheme_code": scheme_code,
            "account_type": req.account_type.upper(), "loan_principal": req.loan_principal,
            "loan_term_months": req.loan_term_months, "fixed_interest_rate": req.fixed_interest_rate
        })
        queue_pending(cur, "OPEN_ACCOUNT", payload, user["user_id"])
        conn.commit(); conn.close()
        return {"message": f"ACCOUNT OPENING FOR {cust['name']} QUEUED FOR CHECKER APPROVAL (INAU)."}

    full_id, seq_str = next_account_number(cur, sol_id, scheme_code)
    eff_rate = req.fixed_interest_rate if req.fixed_interest_rate is not None else (sch["base_rate"] if sch["fixed_rate_flag"] else current_base_rate(cur) + sch["premium"])
    cur.execute("""
        INSERT INTO accounts (account_id, customer_id, holder_name, address, sol_id, scheme_code, seq_no, account_type, balance, opening_date, status, interest_rate, fixed_interest_rate, category, loan_principal, loan_term_months, maturity_date)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, 'CUSTOMER', ?, ?, ?)
    """, (full_id, req.customer_id.upper(), cust["name"], cust["address"], sol_id, scheme_code, seq_str,
          req.account_type.upper(), req.loan_principal, today_ad(), eff_rate, req.fixed_interest_rate,
          req.loan_principal, req.loan_term_months, ""))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("INIT", today_ad(), full_id, "CR", req.loan_principal, req.loan_principal, "ACCOUNT OPENED", user["user_id"], "SYSTEM", sol_id, scheme_code, now_ad()))
    log_audit(cur, "AC.OPEN", f"{full_id} for {cust['name']}", user["user_id"])
    conn.commit(); conn.close()
    return {"message": f"ACCOUNT {full_id} CREATED FOR {cust['name']} (Customer {req.customer_id.upper()}).", "account_id": full_id}

@app.post("/api/edit-account")
def edit_account(req: EditAccountRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN", "CHECKER"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    if not cur.fetchone():
        conn.close(); raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    updates, params = [], []
    for field, val in [("holder_name", req.holder_name), ("address", req.address), ("status", req.status), ("fixed_interest_rate", req.fixed_interest_rate)]:
        if val is not None:
            updates.append(f"{field} = ?")
            params.append(val.upper() if isinstance(val, str) else val)
    if not updates:
        conn.close(); raise HTTPException(status_code=400, detail="NOTHING TO UPDATE.")
    params.append(req.account_id.upper())
    cur.execute(f"UPDATE accounts SET {', '.join(updates)} WHERE account_id = ?", params)
    log_audit(cur, "AC.EDIT", req.account_id.upper(), user["user_id"])
    conn.commit(); conn.close()
    return {"message": f"ACCOUNT {req.account_id.upper()} UPDATED."}

@app.post("/api/close-account")
def close_account(req: CloseAccountRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN", "CHECKER"])
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    if acc["status"] == "CLOSED":
        conn.close(); raise HTTPException(status_code=400, detail="ALREADY CLOSED.")
    if acc["balance"] != 0:
        conn.close(); raise HTTPException(status_code=400, detail=f"BALANCE MUST BE ZERO (NPR {acc['balance']:.2f}).")
    cur.execute("UPDATE accounts SET status = 'CLOSED' WHERE account_id = ?", (req.account_id.upper(),))
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("CLOSE-" + req.account_id.upper(), today_ad(), req.account_id.upper(), "DR", 0.0, 0.0, f"ACCOUNT CLOSED — {req.reason.upper()}", user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], now_ad()))
    log_audit(cur, "AC.CLOSE", req.account_id.upper(), user["user_id"])
    conn.commit(); conn.close()
    return {"message": f"ACCOUNT {req.account_id.upper()} CLOSED."}

@app.get("/api/statement/{account_id}")
def get_statement(account_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close(); raise HTTPException(status_code=404, detail="ACCOUNT NOT FOUND.")
    cur.execute("SELECT tran_date, tran_id, particulars, dr_cr, amount, running_bal, posted_by FROM ledger WHERE account_id = ? ORDER BY id ASC", (account_id.upper(),))
    entries = [dict(r) for r in cur.fetchall()]
    eff_rate = effective_rate(cur, acc)
    conn.close()
    return {
        "account": {"account_id": acc["account_id"], "holder_name": acc["holder_name"], "address": acc["address"] or "",
                    "interest_rate": acc["interest_rate"] or 0.0, "effective_rate": eff_rate,
                    "account_type": acc["account_type"], "balance": acc["balance"], "customer_id": acc["customer_id"]},
        "entries": entries
    }

@app.get("/api/trial-balance")
def trial_balance(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT account_id, holder_name, account_type, balance, sol_id, scheme_code FROM accounts ORDER BY account_id")
    rows = [dict(r) for r in cur.fetchall()]
    cur.execute("SELECT SUM(amount) as total_dr FROM ledger WHERE dr_cr='DR'")
    total_dr = cur.fetchone()["total_dr"] or 0
    cur.execute("SELECT SUM(amount) as total_cr FROM ledger WHERE dr_cr='CR'")
    total_cr = cur.fetchone()["total_cr"] or 0
    conn.close()
    return {"accounts": rows, "total_balance": round(sum(r["balance"] for r in rows), 2), "total_debit": round(total_dr, 2), "total_credit": round(total_cr, 2)}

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
    require_roles(user, ["OPUSER", "ADMIN"])
    sol_id = req.sol_id.strip()
    if len(sol_id) != 6 or not sol_id.isdigit():
        raise HTTPException(status_code=400, detail="SOL ID MUST BE 6 DIGITS.")
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM branches WHERE sol_id = ?", (sol_id,))
    if cur.fetchone():
        conn.close(); raise HTTPException(status_code=400, detail="SOL EXISTS.")
    cur.execute("INSERT INTO branches (sol_id, branch_name, address, company) VALUES (?, ?, ?, ?)", (sol_id, req.branch_name.upper(), req.address.upper(), req.company.upper()))
    conn.commit(); conn.close()
    return {"message": f"BRANCH {sol_id} CREATED."}

@app.post("/api/update-branch")
def update_branch(req: UpdateBranchRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN"])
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
    cur.execute("INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("ADJ-" + req.account_id.upper(), today_ad(), req.account_id.upper(), "CR" if diff >= 0 else "DR", abs(diff), req.new_balance, f"BALANCE ADJUSTED BY {admin['user_id']}", admin["user_id"], "OPUSER", acc["sol_id"], acc["scheme_code"], now_ad()))
    conn.commit(); conn.close()
    return {"message": f"BALANCE SET TO NPR {req.new_balance:.2f}."}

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
            _execute_transfer(cur, payload["dr_acc"], payload["cr_acc"], payload["amount"], payload.get("particulars", ""), ap["requested_by"], user["sol_id"])
        elif ap["type"] == "DEPOSIT":
            _execute_deposit(cur, payload["account_id"], payload["amount"], payload.get("particulars", ""), ap["requested_by"], payload["sol_id"])
        elif ap["type"] == "WITHDRAW":
            _execute_withdraw(cur, payload["account_id"], payload["amount"], payload.get("particulars", ""), ap["requested_by"], payload["sol_id"])
        elif ap["type"] == "OPEN_ACCOUNT":
            cur.execute("SELECT * FROM customers WHERE customer_id = ?", (payload["customer_id"],))
            cust = cur.fetchone()
            cur.execute("SELECT * FROM schemes WHERE scheme_code = ?", (payload["scheme_code"],))
            sch = cur.fetchone()
            if cust and sch:
                full_id, seq_str = next_account_number(cur, payload["sol_id"], payload["scheme_code"])
                eff_rate = payload.get("fixed_interest_rate") if payload.get("fixed_interest_rate") is not None else (sch["base_rate"] if sch["fixed_rate_flag"] else current_base_rate(cur) + sch["premium"])
                cur.execute("""INSERT INTO accounts (account_id, customer_id, holder_name, address, sol_id, scheme_code, seq_no, account_type, balance, opening_date, status, interest_rate, fixed_interest_rate, category, loan_principal, loan_term_months, maturity_date)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, 'CUSTOMER', ?, ?, ?)""",
                    (full_id, payload["customer_id"], cust["name"], cust["address"], payload["sol_id"], payload["scheme_code"], seq_str,
                     payload["account_type"], payload.get("loan_principal", 0.0), today_ad(), eff_rate, payload.get("fixed_interest_rate"),
                     payload.get("loan_principal", 0.0), payload.get("loan_term_months", 0), ""))
    except HTTPException as ex:
        conn.close(); raise ex
    cur.execute("UPDATE pending_approvals SET status = 'APPROVED', reviewed_by = ?, review_note = ? WHERE id = ?", (user["user_id"], req.note, req.approval_id))
    conn.commit(); conn.close()
    return {"message": f"APPROVAL #{req.approval_id} APPROVED."}

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)