import sqlite3
import hashlib
import secrets
import json
from datetime import datetime
from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

app = FastAPI(title="nEpfosys CBS - Complete Banking & Accounting")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_NAME = "nepfosys.db"
ACTIVE_SESSIONS = {}


def today_ad():
    return datetime.now().strftime("%d-%m-%Y")


def now_ad():
    return datetime.now().strftime("%d-%m-%Y %H:%M:%S")


BOD_DATE = today_ad()


def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def hash_pw(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS branches (
            sol_id TEXT PRIMARY KEY,
            branch_name TEXT NOT NULL,
            address TEXT DEFAULT ''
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
            status TEXT DEFAULT 'ACTIVE'
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            account_id TEXT PRIMARY KEY,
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
            maturity_date TEXT DEFAULT '',
            loan_principal REAL DEFAULT 0.0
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
        CREATE TABLE IF NOT EXISTS standing_instructions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_account TEXT NOT NULL,
            to_account TEXT NOT NULL,
            amount REAL NOT NULL,
            frequency TEXT NOT NULL,
            next_date TEXT NOT NULL,
            status TEXT DEFAULT 'ACTIVE',
            created_by TEXT,
            created_at TEXT
        )
    """)

    cur.execute("SELECT COUNT(*) FROM branches")
    if cur.fetchone()[0] == 0:
        branches = [
            ("100001", "PUNJAB NATIONAL BANK KTM", "Kathmandu Main Branch"),
            ("100002", "THAPATHALI BRANCH", "Thapathali, Kathmandu"),
        ]
        cur.executemany("INSERT INTO branches VALUES (?, ?, ?)", branches)

    cur.execute("SELECT COUNT(*) FROM users")
    if cur.fetchone()[0] == 0:
        users = [
            ("OPUSER",   hash_pw("op123"),      "100001", "PUNJAB NATIONAL BANK KTM", "OPUSER",  "SUPER ADMIN (OP USER)", 999999999, 999999999),
            ("ADMIN",    hash_pw("admin123"),   "100001", "PUNJAB NATIONAL BANK KTM", "ADMIN",   "BRANCH ADMIN",          500000,    500000),
            ("TELLER01", hash_pw("finacle123"), "100001", "PUNJAB NATIONAL BANK KTM", "MAKER",   "HEAD TELLER",           50000,     50000),
            ("TELLER02", hash_pw("finacle123"), "100002", "THAPATHALI BRANCH",        "MAKER",   "TELLER THAPATHALI",     50000,     50000),
            ("MANAGER1", hash_pw("admin123"),   "100001", "PUNJAB NATIONAL BANK KTM", "CHECKER", "BRANCH MANAGER",        500000,    500000),
        ]
        cur.executemany(
            "INSERT INTO users (user_id, password_hash, sol_id, branch_name, role, full_name, txn_limit, approval_limit, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE')",
            users
        )

    cur.execute("SELECT COUNT(*) FROM accounts")
    if cur.fetchone()[0] == 0:
        # CASH VAULT, RECONCILIATION, NRB accounts (with initial CR for positive balances, but shown as DR in vault section)
        vault_accounts = [
            ("100001999900000", "KATHMANDU MAIN CASH VAULT", "KATHMANDU MAIN VAULT, NEPAL", "100001", "9999", "00000", "CASH", 5000000.00, BOD_DATE, "ACTIVE", 0.0, "", 0),
            ("100002999900000", "THAPATHALI CASH VAULT",     "THAPATHALI, KATHMANDU",       "100002", "9999", "00000", "CASH", 3000000.00, BOD_DATE, "ACTIVE", 0.0, "", 0),
            ("100001888800000", "RECONCILIATION ACCOUNT",    "HEAD OFFICE, KATHMANDU",      "100001", "8888", "00000", "RECON", 2500000.00, BOD_DATE, "ACTIVE", 0.0, "", 0),
            ("100001777700000", "NRB ACCOUNT",               "NEPAL RASTRA BANK, KATHMANDU","100001", "7777", "00000", "NRB",   8000000.00, BOD_DATE, "ACTIVE", 0.0, "", 0),
        ]
        cur.executemany(
            "INSERT INTO accounts (account_id, holder_name, address, sol_id, scheme_code, seq_no, account_type, balance, opening_date, status, interest_rate, maturity_date, loan_principal) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            vault_accounts
        )

        demo_accounts = [
            ("100001501200000", "RAJU KHATRY",       "KATHMANDU, NEPAL", "100001", "5012", "00000", "SAVINGS", 45000.00, BOD_DATE, "ACTIVE", 4.5, "", 0),
            ("100001501200001", "SADHANA PATHAK",    "LALITPUR, NEPAL",  "100001", "5012", "00001", "SAVINGS", 25000.00, BOD_DATE, "ACTIVE", 4.5, "", 0),
            ("100001999900001", "SHREEANSH NIRAULA", "BHAKTAPUR, NEPAL", "100001", "5012", "00002", "SAVINGS", 5000000.00, BOD_DATE, "ACTIVE", 4.5, "", 0),
            ("100002501200000", "UNNATI NIRAULA",    "THAPATHALI, KTM",  "100002", "5012", "00000", "SAVINGS", 12000.00, BOD_DATE, "ACTIVE", 4.5, "", 0),
        ]
        cur.executemany(
            "INSERT INTO accounts (account_id, holder_name, address, sol_id, scheme_code, seq_no, account_type, balance, opening_date, status, interest_rate, maturity_date, loan_principal) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            demo_accounts
        )

        # Sequence counters
        cur.execute("INSERT INTO account_seq (sol_id, scheme_code, last_seq) VALUES ('100001','5012',2)")
        cur.execute("INSERT INTO account_seq (sol_id, scheme_code, last_seq) VALUES ('100001','9999',0)")
        cur.execute("INSERT INTO account_seq (sol_id, scheme_code, last_seq) VALUES ('100001','8888',0)")
        cur.execute("INSERT INTO account_seq (sol_id, scheme_code, last_seq) VALUES ('100001','7777',0)")
        cur.execute("INSERT INTO account_seq (sol_id, scheme_code, last_seq) VALUES ('100002','5012',0)")
        cur.execute("INSERT INTO account_seq (sol_id, scheme_code, last_seq) VALUES ('100002','9999',0)")

        initial_ledger = [
            ("S1001", BOD_DATE, "100001501200000", "CR", 45000.00, 45000.00, "OPENING BALANCE B/F", "SYSTEM", "SYSTEM", "100001", "5012", now_ad()),
            ("S1002", BOD_DATE, "100001501200001", "CR", 25000.00, 25000.00, "OPENING BALANCE B/F", "SYSTEM", "SYSTEM", "100001", "5012", now_ad()),
            ("S1003", BOD_DATE, "100001999900001", "CR", 5000000.00, 5000000.00, "OPENING BALANCE B/F", "SYSTEM", "SYSTEM", "100001", "5012", now_ad()),
            ("S1004", BOD_DATE, "100002501200000", "CR", 12000.00, 12000.00, "OPENING BALANCE B/F", "SYSTEM", "SYSTEM", "100002", "5012", now_ad()),
            ("S1005", BOD_DATE, "100001999900000", "CR", 5000000.00, 5000000.00, "VAULT OPENING", "SYSTEM", "SYSTEM", "100001", "9999", now_ad()),
            ("S1006", BOD_DATE, "100002999900000", "CR", 3000000.00, 3000000.00, "VAULT OPENING", "SYSTEM", "SYSTEM", "100002", "9999", now_ad()),
            ("S1007", BOD_DATE, "100001888800000", "CR", 2500000.00, 2500000.00, "RECONCILIATION OPENING", "SYSTEM", "SYSTEM", "100001", "8888", now_ad()),
            ("S1008", BOD_DATE, "100001777700000", "CR", 8000000.00, 8000000.00, "NRB OPENING", "SYSTEM", "SYSTEM", "100001", "7777", now_ad()),
        ]
        cur.executemany(
            "INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            initial_ledger
        )

    conn.commit()
    conn.close()


init_db()


# ---------- MODELS ----------

class LoginRequest(BaseModel):
    user_id: str
    password: str
    sol_id: str
    language: str = "INFENG"


class TransactionRequest(BaseModel):
    dr_acc: str
    cr_acc: str
    amount: float
    particulars: str


class OpenAccountRequest(BaseModel):
    holder_name: str
    address: str = ""
    sol_id: str
    scheme_code: str
    account_type: str = "SAVINGS"
    interest_rate: float = 4.5


class DepositWithdrawRequest(BaseModel):
    account_id: str
    amount: float
    particulars: str


class EditAccountRequest(BaseModel):
    account_id: str
    holder_name: str = None
    address: str = None
    account_type: str = None
    scheme_code: str = None
    sol_id: str = None
    status: str = None
    interest_rate: float = None


class CloseAccountRequest(BaseModel):
    account_id: str
    reason: str = ""


class CreateBranchRequest(BaseModel):
    sol_id: str
    branch_name: str
    address: str = ""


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


class StandingInstructionRequest(BaseModel):
    from_account: str
    to_account: str
    amount: float
    frequency: str
    next_date: str


def verify_token(authorization: str = Header(None)):
    if not authorization or authorization not in ACTIVE_SESSIONS:
        raise HTTPException(status_code=401, detail="SESSION EXPIRED OR UNAUTHORIZED.")
    return ACTIVE_SESSIONS[authorization]


def require_roles(session, allowed_roles):
    if session["role"] not in allowed_roles:
        raise HTTPException(status_code=403, detail=f"ACCESS DENIED. REQUIRED ROLE: {', '.join(allowed_roles)}.")


def next_tran_id(cur):
    cur.execute("SELECT COUNT(*) FROM ledger")
    return f"S{1009 + cur.fetchone()[0]}"


def next_account_number(cur, sol_id: str, scheme_code: str):
    cur.execute("SELECT last_seq FROM account_seq WHERE sol_id = ? AND scheme_code = ?", (sol_id, scheme_code))
    row = cur.fetchone()
    if row:
        next_seq = row["last_seq"] + 1
        cur.execute("UPDATE account_seq SET last_seq = ? WHERE sol_id = ? AND scheme_code = ?",
                    (next_seq, sol_id, scheme_code))
    else:
        next_seq = 0
        cur.execute("INSERT INTO account_seq (sol_id, scheme_code, last_seq) VALUES (?, ?, ?)",
                    (sol_id, scheme_code, 0))
    seq_str = f"{next_seq:05d}"
    return f"{sol_id}{scheme_code}{seq_str}", seq_str


def queue_pending(cur, ptype, payload_json, requested_by):
    cur.execute(
        "INSERT INTO pending_approvals (type, payload, requested_by, requested_at, status) VALUES (?, ?, ?, ?, 'PENDING')",
        (ptype, payload_json, requested_by, now_ad())
    )


def log_audit(cur, action, details, performed_by):
    cur.execute("INSERT INTO audit_log (action, details, performed_by, performed_at) VALUES (?, ?, ?, ?)",
                (action, details, performed_by, now_ad()))


# ---------- ROUTES ----------

@app.get("/")
def serve_ui():
    return FileResponse("index.html")


@app.post("/api/login")
def login(req: LoginRequest):
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT * FROM users WHERE user_id = ? AND password_hash = ? AND sol_id = ? AND status = 'ACTIVE'",
        (req.user_id.upper(), hash_pw(req.password), req.sol_id.upper())
    )
    user = cur.fetchone()
    conn.close()

    if not user:
        raise HTTPException(status_code=401, detail="INVALID USER ID, PASSWORD, OR SOL ID.")

    token = secrets.token_hex(16)
    session_data = {
        "user_id": user["user_id"],
        "sol_id": user["sol_id"],
        "branch_name": user["branch_name"],
        "role": user["role"],
        "full_name": user["full_name"],
        "txn_limit": user["txn_limit"],
        "approval_limit": user["approval_limit"],
        "language": req.language,
        "bod_date": BOD_DATE
    }
    ACTIVE_SESSIONS[token] = session_data
    return {"token": token, "session": session_data}


@app.post("/api/logout")
def logout(authorization: str = Header(None)):
    if authorization in ACTIVE_SESSIONS:
        del ACTIVE_SESSIONS[authorization]
    return {"status": "LOGGED OUT"}


# ---------- ROLE CENTER ----------

@app.get("/api/role-center")
def role_center(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT SUM(balance) as total_deposits FROM accounts WHERE account_type IN ('SAVINGS','CURRENT')")
    total_deposits = cur.fetchone()["total_deposits"] or 0
    cur.execute("SELECT SUM(balance) as total_cash FROM accounts WHERE account_type = 'CASH'")
    total_cash = cur.fetchone()["total_cash"] or 0
    cur.execute("SELECT SUM(balance) as total_recon FROM accounts WHERE account_type = 'RECON'")
    total_recon = cur.fetchone()["total_recon"] or 0
    cur.execute("SELECT SUM(balance) as total_nrb FROM accounts WHERE account_type = 'NRB'")
    total_nrb = cur.fetchone()["total_nrb"] or 0
    cur.execute("SELECT SUM(balance) as total_loans FROM accounts WHERE account_type = 'LOAN'")
    total_loans = cur.fetchone()["total_loans"] or 0
    cur.execute("SELECT COUNT(*) as cnt FROM pending_approvals WHERE status = 'PENDING'")
    pending = cur.fetchone()["cnt"]
    cur.execute("SELECT COUNT(*) as cnt FROM ledger WHERE tran_date = ?", (today_ad(),))
    today_txns = cur.fetchone()["cnt"]
    cur.execute("SELECT COUNT(*) as cnt FROM accounts WHERE status='ACTIVE'")
    total_accounts = cur.fetchone()["cnt"]
    cur.execute("SELECT COUNT(*) as cnt FROM users WHERE status = 'ACTIVE'")
    active_users = cur.fetchone()["cnt"]
    cur.execute("SELECT SUM(amount) as total_dr FROM ledger WHERE dr_cr='DR'")
    total_dr = cur.fetchone()["total_dr"] or 0
    cur.execute("SELECT SUM(amount) as total_cr FROM ledger WHERE dr_cr='CR'")
    total_cr = cur.fetchone()["total_cr"] or 0
    conn.close()
    return {
        "total_deposits": round(total_deposits, 2),
        "total_cash": round(total_cash, 2),
        "total_recon": round(total_recon, 2),
        "total_nrb": round(total_nrb, 2),
        "total_loans": round(total_loans, 2),
        "pending_approvals": pending,
        "today_transactions": today_txns,
        "total_accounts": total_accounts,
        "active_users": active_users,
        "total_dr": round(total_dr, 2),
        "total_cr": round(total_cr, 2),
        "net_position": round(total_dr - total_cr, 2)
    }


# ---------- TRANSACTIONS ----------

def _execute_transfer(cur, dr_acc, cr_acc, amount, particulars, posted_by):
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (dr_acc,))
    dr = cur.fetchone()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (cr_acc,))
    cr = cur.fetchone()
    if not dr or not cr:
        raise HTTPException(status_code=404, detail="INVALID DEBIT OR CREDIT ACCOUNT ID.")
    if dr["status"] != "ACTIVE" or cr["status"] != "ACTIVE":
        raise HTTPException(status_code=400, detail="ACCOUNT IS NOT ACTIVE.")
    if dr["balance"] < amount:
        raise HTTPException(status_code=400, detail=f"INSUFFICIENT FUNDS IN {dr['account_id']}.")
    new_dr_bal = round(dr["balance"] - amount, 2)
    new_cr_bal = round(cr["balance"] + amount, 2)
    tran_id = next_tran_id(cur)
    tran_date = today_ad()
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_dr_bal, dr["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_cr_bal, cr["account_id"]))
    cur.execute(
        "INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (tran_id, tran_date, dr["account_id"], "DR", amount, new_dr_bal, particulars.upper(), posted_by, "APPROVED", dr["sol_id"], dr["scheme_code"], now_ad())
    )
    cur.execute(
        "INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (tran_id, tran_date, cr["account_id"], "CR", amount, new_cr_bal, particulars.upper(), posted_by, "APPROVED", cr["sol_id"], cr["scheme_code"], now_ad())
    )
    log_audit(cur, "TRANSFER", f"{dr_acc} -> {cr_acc} NPR {amount}", posted_by)
    return tran_id, dr["account_id"], cr["account_id"]


@app.post("/api/tm")
def post_transaction(req: TransactionRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="AMOUNT MUST BE GREATER THAN ZERO.")
    if req.dr_acc.upper() == req.cr_acc.upper():
        raise HTTPException(status_code=400, detail="DEBIT AND CREDIT ACCOUNTS CANNOT BE SAME.")

    needs_approval = False
    if user["role"] not in ("OPUSER", "ADMIN"):
        if req.amount > float(user["txn_limit"]):
            needs_approval = True

    conn = get_db()
    cur = conn.cursor()

    if needs_approval:
        payload = json.dumps({
            "dr_acc": req.dr_acc.upper(),
            "cr_acc": req.cr_acc.upper(),
            "amount": req.amount,
            "particulars": req.particulars.upper()
        })
        queue_pending(cur, "TRANSFER", payload, user["user_id"])
        conn.commit()
        conn.close()
        return {"message": f"Transfer NPR {req.amount:.2f} sent for approval."}

    try:
        tran_id, dr_id, cr_id = _execute_transfer(cur, req.dr_acc.upper(), req.cr_acc.upper(), req.amount, req.particulars, user["user_id"])
    except HTTPException:
        conn.close()
        raise
    conn.commit()
    conn.close()
    return {"message": f"Transfer posted. Doc No {tran_id}. From {dr_id} to {cr_id} NPR {req.amount:.2f}"}


def _execute_deposit(cur, account_id, amount, particulars, posted_by, sol_id):
    """Deposit: CR Customer Account, DR Cash Vault"""
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,))
    acc = cur.fetchone()
    if not acc:
        raise HTTPException(status_code=404, detail=f"ACCOUNT {account_id} NOT FOUND.")
    if acc["status"] != "ACTIVE":
        raise HTTPException(status_code=400, detail="ACCOUNT IS NOT ACTIVE.")
    vault_id = sol_id + "999900000"
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (vault_id,))
    vault = cur.fetchone()
    if not vault:
        raise HTTPException(status_code=404, detail=f"VAULT {vault_id} NOT FOUND.")
    if vault["balance"] < amount:
        raise HTTPException(status_code=400, detail="INSUFFICIENT VAULT CASH.")
    new_acc_bal = round(acc["balance"] + amount, 2)
    new_vault_bal = round(vault["balance"] - amount, 2)
    tran_id = next_tran_id(cur)
    tran_date = today_ad()
    part = particulars.upper() if particulars else "CASH DEPOSIT"
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_acc_bal, acc["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault_bal, vault_id))
    # CR customer account
    cur.execute(
        "INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (tran_id, tran_date, acc["account_id"], "CR", amount, new_acc_bal, part, posted_by, "APPROVED", acc["sol_id"], acc["scheme_code"], now_ad())
    )
    # DR cash vault
    cur.execute(
        "INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (tran_id, tran_date, vault_id, "DR", amount, new_vault_bal, part, posted_by, "APPROVED", vault["sol_id"], vault["scheme_code"], now_ad())
    )
    log_audit(cur, "DEPOSIT", f"{account_id} NPR {amount}", posted_by)
    return tran_id, new_acc_bal


@app.post("/api/deposit")
def deposit(req: DepositWithdrawRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")

    needs_approval = False
    if user["role"] not in ("OPUSER", "ADMIN"):
        if req.amount > float(user["txn_limit"]):
            needs_approval = True

    conn = get_db()
    cur = conn.cursor()

    if needs_approval:
        payload = json.dumps({
            "account_id": req.account_id.upper(),
            "amount": req.amount,
            "particulars": req.particulars.upper(),
            "sol_id": user["sol_id"]
        })
        queue_pending(cur, "DEPOSIT", payload, user["user_id"])
        conn.commit()
        conn.close()
        return {"message": f"Deposit NPR {req.amount:.2f} sent for approval."}

    try:
        tran_id, new_bal = _execute_deposit(cur, req.account_id.upper(), req.amount, req.particulars, user["user_id"], user["sol_id"])
    except HTTPException:
        conn.close()
        raise
    conn.commit()
    conn.close()
    return {"message": f"Deposit posted. Doc No {tran_id}. CR Customer + DR Vault. New balance NPR {new_bal:.2f}"}


def _execute_withdraw(cur, account_id, amount, particulars, posted_by, sol_id):
    """Withdraw: DR Customer Account, CR Cash Vault"""
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,))
    acc = cur.fetchone()
    if not acc:
        raise HTTPException(status_code=404, detail=f"ACCOUNT {account_id} NOT FOUND.")
    if acc["status"] != "ACTIVE":
        raise HTTPException(status_code=400, detail="ACCOUNT IS NOT ACTIVE.")
    if acc["balance"] < amount:
        raise HTTPException(status_code=400, detail=f"INSUFFICIENT FUNDS IN {acc['account_id']}.")
    vault_id = sol_id + "999900000"
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (vault_id,))
    vault = cur.fetchone()
    if not vault:
        raise HTTPException(status_code=404, detail=f"VAULT {vault_id} NOT FOUND.")
    new_acc_bal = round(acc["balance"] - amount, 2)
    new_vault_bal = round(vault["balance"] + amount, 2)
    tran_id = next_tran_id(cur)
    tran_date = today_ad()
    part = particulars.upper() if particulars else "CASH WITHDRAWAL"
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_acc_bal, acc["account_id"]))
    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?", (new_vault_bal, vault_id))
    # DR customer
    cur.execute(
        "INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (tran_id, tran_date, acc["account_id"], "DR", amount, new_acc_bal, part, posted_by, "APPROVED", acc["sol_id"], acc["scheme_code"], now_ad())
    )
    # CR vault
    cur.execute(
        "INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (tran_id, tran_date, vault_id, "CR", amount, new_vault_bal, part, posted_by, "APPROVED", vault["sol_id"], vault["scheme_code"], now_ad())
    )
    log_audit(cur, "WITHDRAW", f"{account_id} NPR {amount}", posted_by)
    return tran_id, new_acc_bal


@app.post("/api/withdraw")
def withdraw(req: DepositWithdrawRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="AMOUNT MUST BE > 0.")

    needs_approval = False
    if user["role"] not in ("OPUSER", "ADMIN"):
        if req.amount > float(user["txn_limit"]):
            needs_approval = True

    conn = get_db()
    cur = conn.cursor()

    if needs_approval:
        payload = json.dumps({
            "account_id": req.account_id.upper(),
            "amount": req.amount,
            "particulars": req.particulars.upper(),
            "sol_id": user["sol_id"]
        })
        queue_pending(cur, "WITHDRAW", payload, user["user_id"])
        conn.commit()
        conn.close()
        return {"message": f"Withdrawal NPR {req.amount:.2f} sent for approval."}

    try:
        tran_id, new_bal = _execute_withdraw(cur, req.account_id.upper(), req.amount, req.particulars, user["user_id"], user["sol_id"])
    except HTTPException:
        conn.close()
        raise
    conn.commit()
    conn.close()
    return {"message": f"Withdrawal posted. Doc No {tran_id}. DR Customer + CR Vault. New balance NPR {new_bal:.2f}"}


# ---------- ACCOUNT DR/CR BREAKDOWN & SEARCH ----------

@app.get("/api/search-accounts")
def search_accounts(q: str, authorization: str = Header(None)):
    verify_token(authorization)
    q = q.strip().upper()
    if not q:
        return {"accounts": []}
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT * FROM accounts WHERE account_id LIKE ? OR holder_name LIKE ? ORDER BY account_id LIMIT 20",
        (f"%{q}%", f"%{q}%")
    )
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"accounts": rows}


@app.get("/api/account/{account_id}")
def get_account(account_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close()
        raise HTTPException(status_code=404, detail=f"ACCOUNT {account_id.upper()} NOT FOUND.")
    cur.execute("SELECT * FROM ledger WHERE account_id = ? ORDER BY id DESC LIMIT 1", (account_id.upper(),))
    last = cur.fetchone()
    cur.execute("SELECT COUNT(*) as cnt FROM ledger WHERE account_id = ?", (account_id.upper(),))
    cnt = cur.fetchone()["cnt"]
    cur.execute("SELECT SUM(amount) as dr FROM ledger WHERE account_id = ? AND dr_cr='DR'", (account_id.upper(),))
    dr_bal = cur.fetchone()["dr"] or 0
    cur.execute("SELECT SUM(amount) as cr FROM ledger WHERE account_id = ? AND dr_cr='CR'", (account_id.upper(),))
    cr_bal = cur.fetchone()["cr"] or 0
    conn.close()
    # For vault/recon/nrb accounts, show debit as positive (asset), for customer accounts credit as positive (liability)
    is_asset = acc["account_type"] in ("CASH", "RECON", "NRB")
    net_display = round(dr_bal - cr_bal, 2) if is_asset else round(cr_bal - dr_bal, 2)
    return {
        "account": dict(acc),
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
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close()
        raise HTTPException(status_code=404, detail=f"ACCOUNT {account_id.upper()} NOT FOUND.")
    cur.execute("SELECT * FROM ledger WHERE account_id = ? ORDER BY id ASC", (account_id.upper(),))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"account": dict(acc), "entries": rows}


@app.get("/api/accounts")
def list_accounts(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM accounts ORDER BY account_id")
    rows = [dict(r) for r in cur.fetchall()]
    cur.execute("SELECT account_id, SUM(CASE WHEN dr_cr='DR' THEN amount ELSE 0 END) as dr, SUM(CASE WHEN dr_cr='CR' THEN amount ELSE 0 END) as cr FROM ledger GROUP BY account_id")
    drcr = {r["account_id"]: dict(r) for r in cur.fetchall()}
    for r in rows:
        d = drcr.get(r["account_id"], {"dr": 0, "cr": 0})
        dr_val = round(d["dr"] or 0, 2)
        cr_val = round(d["cr"] or 0, 2)
        r["dr_balance"] = dr_val
        r["cr_balance"] = cr_val
        is_asset = r["account_type"] in ("CASH", "RECON", "NRB")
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
        raise HTTPException(status_code=400, detail="SOL ID MUST BE EXACTLY 6 DIGITS.")
    if len(scheme_code) != 4:
        raise HTTPException(status_code=400, detail="SCHEME CODE MUST BE EXACTLY 4 CHARACTERS.")

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM branches WHERE sol_id = ?", (sol_id,))
    if not cur.fetchone():
        conn.close()
        raise HTTPException(status_code=400, detail=f"SOL ID {sol_id} NOT REGISTERED.")

    if user["role"] in ("OPUSER", "ADMIN"):
        full_id, seq_str = next_account_number(cur, sol_id, scheme_code)
        cur.execute(
            "INSERT INTO accounts (account_id, holder_name, address, sol_id, scheme_code, seq_no, account_type, balance, opening_date, status, interest_rate) VALUES (?, ?, ?, ?, ?, ?, ?, 0.0, ?, 'ACTIVE', ?)",
            (full_id, req.holder_name.upper(), req.address.upper(), sol_id, scheme_code, seq_str, req.account_type.upper(), today_ad(), req.interest_rate)
        )
        cur.execute(
            "INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("INIT", today_ad(), full_id, "CR", 0.0, 0.0, "ACCOUNT OPENED", user["user_id"], "SYSTEM", sol_id, scheme_code, now_ad())
        )
        log_audit(cur, "OPEN_ACCOUNT", f"{full_id} for {req.holder_name.upper()}", user["user_id"])
        conn.commit()
        conn.close()
        return {"message": f"Account {full_id} created for {req.holder_name.upper()}.", "account_id": full_id}
    else:
        payload = json.dumps({
            "holder_name": req.holder_name.upper(),
            "address": req.address.upper(),
            "sol_id": sol_id,
            "scheme_code": scheme_code,
            "account_type": req.account_type.upper(),
            "interest_rate": req.interest_rate
        })
        queue_pending(cur, "OPEN_ACCOUNT", payload, user["user_id"])
        conn.commit()
        conn.close()
        return {"message": f"Account opening for {req.holder_name.upper()} sent for approval."}


# ---------- EDIT ACCOUNT ----------

@app.post("/api/edit-account")
def edit_account(req: EditAccountRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN", "CHECKER"])

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close()
        raise HTTPException(status_code=404, detail=f"ACCOUNT {req.account_id.upper()} NOT FOUND.")

    updates = []
    params = []
    if req.holder_name is not None:
        updates.append("holder_name = ?"); params.append(req.holder_name.upper())
    if req.address is not None:
        updates.append("address = ?"); params.append(req.address.upper())
    if req.account_type is not None:
        updates.append("account_type = ?"); params.append(req.account_type.upper())
    if req.scheme_code is not None:
        updates.append("scheme_code = ?"); params.append(req.scheme_code.upper())
    if req.sol_id is not None:
        updates.append("sol_id = ?"); params.append(req.sol_id.strip())
    if req.status is not None:
        updates.append("status = ?"); params.append(req.status.upper())
    if req.interest_rate is not None:
        updates.append("interest_rate = ?"); params.append(req.interest_rate)

    if not updates:
        conn.close()
        raise HTTPException(status_code=400, detail="NOTHING TO UPDATE.")

    params.append(req.account_id.upper())
    cur.execute(f"UPDATE accounts SET {', '.join(updates)} WHERE account_id = ?", params)
    log_audit(cur, "EDIT_ACCOUNT", f"{req.account_id.upper()} updated by {user['user_id']}", user["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"Account {req.account_id.upper()} updated."}


# ---------- CLOSE ACCOUNT ----------

@app.post("/api/close-account")
def close_account(req: CloseAccountRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN", "CHECKER"])

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close()
        raise HTTPException(status_code=404, detail=f"ACCOUNT {req.account_id.upper()} NOT FOUND.")
    if acc["status"] == "CLOSED":
        conn.close()
        raise HTTPException(status_code=400, detail="ACCOUNT ALREADY CLOSED.")
    if acc["balance"] != 0:
        conn.close()
        raise HTTPException(status_code=400, detail=f"CANNOT CLOSE ACCOUNT WITH NON-ZERO BALANCE (NPR {acc['balance']:.2f}). WITHDRAW BALANCE FIRST.")

    cur.execute("UPDATE accounts SET status = 'CLOSED' WHERE account_id = ?", (req.account_id.upper(),))
    cur.execute(
        "INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("CLOSE-" + req.account_id.upper(), today_ad(), req.account_id.upper(), "DR", 0.0, 0.0,
         f"ACCOUNT CLOSED — {req.reason.upper()}", user["user_id"], "APPROVED", acc["sol_id"], acc["scheme_code"], now_ad())
    )
    log_audit(cur, "CLOSE_ACCOUNT", f"{req.account_id.upper()} closed — {req.reason}", user["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"Account {req.account_id.upper()} closed."}


# ---------- STATEMENT (Print) ----------

@app.get("/api/statement/{account_id}")
def get_statement(account_id: str, authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close()
        raise HTTPException(status_code=404, detail=f"ACCOUNT {account_id.upper()} NOT FOUND.")
    cur.execute("SELECT tran_date, tran_id, particulars, dr_cr, amount, running_bal, posted_by FROM ledger WHERE account_id = ? ORDER BY id ASC", (account_id.upper(),))
    entries = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {
        "account": {
            "account_id": acc["account_id"],
            "holder_name": acc["holder_name"],
            "address": acc["address"] or "",
            "interest_rate": acc["interest_rate"] or 0.0,
            "account_type": acc["account_type"],
            "balance": acc["balance"]
        },
        "entries": entries
    }


# ---------- TRIAL BALANCE / INCOME STATEMENT ----------

@app.get("/api/trial-balance")
def trial_balance(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT account_id, holder_name, account_type, balance, sol_id, scheme_code FROM accounts ORDER BY account_id")
    rows = [dict(r) for r in cur.fetchall()]
    total_bal = sum(r["balance"] for r in rows)
    cur.execute("SELECT SUM(amount) as total_dr FROM ledger WHERE dr_cr='DR'")
    total_dr = cur.fetchone()["total_dr"] or 0
    cur.execute("SELECT SUM(amount) as total_cr FROM ledger WHERE dr_cr='CR'")
    total_cr = cur.fetchone()["total_cr"] or 0
    conn.close()
    return {
        "accounts": rows,
        "total_balance": round(total_bal, 2),
        "total_debit": round(total_dr, 2),
        "total_credit": round(total_cr, 2)
    }


@app.get("/api/income-statement")
def income_statement(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT SUM(balance) as deposits FROM accounts WHERE account_type IN ('SAVINGS','CURRENT')")
    deposits = cur.fetchone()["deposits"] or 0
    cur.execute("SELECT SUM(balance) as loans FROM accounts WHERE account_type = 'LOAN'")
    loans = cur.fetchone()["loans"] or 0
    cur.execute("SELECT SUM(balance) as cash FROM accounts WHERE account_type = 'CASH'")
    cash = cur.fetchone()["cash"] or 0
    cur.execute("SELECT SUM(balance) as recon FROM accounts WHERE account_type = 'RECON'")
    recon = cur.fetchone()["recon"] or 0
    cur.execute("SELECT SUM(balance) as nrb FROM accounts WHERE account_type = 'NRB'")
    nrb = cur.fetchone()["nrb"] or 0
    cur.execute("SELECT COUNT(*) as cnt FROM pending_approvals WHERE status='PENDING'")
    pending = cur.fetchone()["cnt"]
    conn.close()
    return {
        "total_deposits": round(deposits, 2),
        "total_loans": round(loans, 2),
        "total_cash": round(cash, 2),
        "total_recon": round(recon, 2),
        "total_nrb": round(nrb, 2),
        "pending_approvals": pending
    }


# ---------- DAILY TRANSACTION REPORT ----------

@app.get("/api/daily-report")
def daily_report(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM ledger WHERE tran_date = ? ORDER BY id DESC", (today_ad(),))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"date": today_ad(), "transactions": rows}


# ---------- AUDIT LOG ----------

@app.get("/api/audit-log")
def audit_log(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 100")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"logs": rows}


# ---------- STANDING INSTRUCTIONS ----------

@app.get("/api/standing-instructions")
def list_standing_instructions(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM standing_instructions ORDER BY id DESC")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"instructions": rows}


@app.post("/api/standing-instructions")
def create_standing_instruction(req: StandingInstructionRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO standing_instructions (from_account, to_account, amount, frequency, next_date, status, created_by, created_at) VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?, ?)",
        (req.from_account.upper(), req.to_account.upper(), req.amount, req.frequency.upper(), req.next_date, user["user_id"], now_ad())
    )
    log_audit(cur, "STANDING_INSTRUCTION", f"{req.from_account} -> {req.to_account} NPR {req.amount}", user["user_id"])
    conn.commit()
    conn.close()
    return {"message": "Standing instruction created."}


# ---------- BRANCHES ----------

@app.get("/api/branches")
def list_branches(authorization: str = Header(None)):
    verify_token(authorization)
    conn = get_db()
    cur = conn.cursor()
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
        raise HTTPException(status_code=400, detail="SOL ID MUST BE EXACTLY 6 DIGITS.")

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM branches WHERE sol_id = ?", (sol_id,))
    if cur.fetchone():
        conn.close()
        raise HTTPException(status_code=400, detail=f"SOL ID {sol_id} ALREADY EXISTS.")

    cur.execute("INSERT INTO branches (sol_id, branch_name, address) VALUES (?, ?, ?)",
                (sol_id, req.branch_name.upper(), req.address.upper()))
    log_audit(cur, "CREATE_BRANCH", f"{sol_id} - {req.branch_name.upper()}", user["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"Branch {sol_id} - {req.branch_name.upper()} created."}


# ---------- USERS ----------

@app.get("/api/users")
def list_users(authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "ADMIN"])
    conn = get_db()
    cur = conn.cursor()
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
    allowed_roles = ["OPUSER", "ADMIN", "MAKER", "CHECKER"]
    if role not in allowed_roles:
        raise HTTPException(status_code=400, detail=f"ROLE MUST BE ONE OF {allowed_roles}.")
    if not user_id or len(req.password) < 4:
        raise HTTPException(status_code=400, detail="USER ID REQUIRED AND PASSWORD MUST BE >= 4 CHARS.")

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    if cur.fetchone():
        conn.close()
        raise HTTPException(status_code=400, detail=f"USER {user_id} ALREADY EXISTS.")

    cur.execute("SELECT * FROM branches WHERE sol_id = ?", (sol_id,))
    br = cur.fetchone()
    if not br:
        conn.close()
        raise HTTPException(status_code=400, detail=f"SOL ID {sol_id} NOT REGISTERED.")

    cur.execute(
        "INSERT INTO users (user_id, password_hash, sol_id, branch_name, role, full_name, txn_limit, approval_limit, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, hash_pw(req.password), sol_id, br["branch_name"], role, req.full_name.upper(), req.txn_limit, req.approval_limit, req.status.upper())
    )
    log_audit(cur, "CREATE_USER", f"{user_id} ({role}) in SOL {sol_id}", admin["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"User {user_id} created with role {role} in SOL {sol_id}. Limit NPR {req.txn_limit:.2f}"}


@app.post("/api/update-user")
def update_user(req: UpdateUserRequest, authorization: str = Header(None)):
    admin = verify_token(authorization)
    require_roles(admin, ["OPUSER", "ADMIN"])

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (req.target_user.upper(),))
    if not cur.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail=f"USER {req.target_user.upper()} NOT FOUND.")

    updates = []
    params = []
    if req.full_name is not None:
        updates.append("full_name = ?"); params.append(req.full_name.upper())
    if req.sol_id is not None:
        updates.append("sol_id = ?"); params.append(req.sol_id.strip())
        cur.execute("SELECT branch_name FROM branches WHERE sol_id = ?", (req.sol_id.strip(),))
        br = cur.fetchone()
        if br:
            updates.append("branch_name = ?"); params.append(br["branch_name"])
    if req.role is not None:
        updates.append("role = ?"); params.append(req.role.upper())
    if req.txn_limit is not None:
        updates.append("txn_limit = ?"); params.append(req.txn_limit)
    if req.approval_limit is not None:
        updates.append("approval_limit = ?"); params.append(req.approval_limit)
    if req.status is not None:
        updates.append("status = ?"); params.append(req.status.upper())

    if not updates:
        conn.close()
        raise HTTPException(status_code=400, detail="NOTHING TO UPDATE.")

    params.append(req.target_user.upper())
    cur.execute(f"UPDATE users SET {', '.join(updates)} WHERE user_id = ?", params)
    log_audit(cur, "UPDATE_USER", f"{req.target_user.upper()} by {admin['user_id']}", admin["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"User {req.target_user.upper()} updated by {admin['user_id']}."}


@app.post("/api/change-password")
def change_password(req: ChangePasswordRequest, authorization: str = Header(None)):
    admin = verify_token(authorization)
    require_roles(admin, ["OPUSER", "ADMIN"])

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (req.target_user.upper(),))
    if not cur.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail=f"USER {req.target_user.upper()} NOT FOUND.")
    cur.execute("UPDATE users SET password_hash = ? WHERE user_id = ?",
                (hash_pw(req.new_password), req.target_user.upper()))
    log_audit(cur, "CHANGE_PASSWORD", f"{req.target_user.upper()}", admin["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"Password for {req.target_user.upper()} changed by {admin['user_id']}."}


# ---------- SUPER ADMIN OPS ----------

@app.post("/api/opening-balance")
def update_opening_balance(req: UpdateOpeningBalanceRequest, authorization: str = Header(None)):
    admin = verify_token(authorization)
    require_roles(admin, ["OPUSER"])

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close()
        raise HTTPException(status_code=404, detail=f"ACCOUNT {req.account_id.upper()} NOT FOUND.")

    cur.execute("UPDATE accounts SET balance = ? WHERE account_id = ?",
                (req.new_balance, req.account_id.upper()))
    diff = req.new_balance - acc["balance"]
    cur.execute(
        "INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("ADJ-" + req.account_id.upper(), today_ad(), req.account_id.upper(), "CR" if diff >= 0 else "DR",
         abs(diff), req.new_balance,
         f"OPENING BALANCE ADJUSTED BY {admin['user_id']}", admin["user_id"], "OPUSER", acc["sol_id"], acc["scheme_code"], now_ad())
    )
    log_audit(cur, "ADJUST_BALANCE", f"{req.account_id.upper()} to NPR {req.new_balance}", admin["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"Opening balance for {req.account_id.upper()} set to NPR {req.new_balance:.2f}."}


@app.post("/api/delete-account")
def delete_account(req: DeleteAccountRequest, authorization: str = Header(None)):
    admin = verify_token(authorization)
    require_roles(admin, ["OPUSER"])

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    acc = cur.fetchone()
    if not acc:
        conn.close()
        raise HTTPException(status_code=404, detail=f"ACCOUNT {req.account_id.upper()} NOT FOUND.")
    if acc["balance"] != 0:
        conn.close()
        raise HTTPException(status_code=400, detail=f"CANNOT DELETE ACCOUNT WITH NON-ZERO BALANCE (NPR {acc['balance']:.2f}).")

    cur.execute("DELETE FROM accounts WHERE account_id = ?", (req.account_id.upper(),))
    cur.execute("DELETE FROM ledger WHERE account_id = ?", (req.account_id.upper(),))
    log_audit(cur, "DELETE_ACCOUNT", f"{req.account_id.upper()}", admin["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"Account {req.account_id.upper()} deleted."}


# ---------- APPROVALS ----------

@app.get("/api/approvals")
def list_approvals(authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "CHECKER", "ADMIN"])
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM pending_approvals ORDER BY id DESC")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"approvals": rows}


@app.post("/api/approvals/action")
def approval_action(req: ApprovalActionRequest, authorization: str = Header(None)):
    user = verify_token(authorization)
    require_roles(user, ["OPUSER", "CHECKER", "ADMIN"])

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM pending_approvals WHERE id = ?", (req.approval_id,))
    ap = cur.fetchone()
    if not ap:
        conn.close()
        raise HTTPException(status_code=404, detail=f"APPROVAL ID {req.approval_id} NOT FOUND.")
    if ap["status"] != "PENDING":
        conn.close()
        raise HTTPException(status_code=400, detail=f"APPROVAL {req.approval_id} ALREADY {ap['status']}.")

    action = req.action.upper()
    if action not in ("APPROVE", "REJECT"):
        conn.close()
        raise HTTPException(status_code=400, detail="ACTION MUST BE APPROVE OR REJECT.")

    if action == "REJECT":
        cur.execute("UPDATE pending_approvals SET status = 'REJECTED', reviewed_by = ?, review_note = ? WHERE id = ?",
                    (user["user_id"], req.note, req.approval_id))
        log_audit(cur, "REJECT_APPROVAL", f"#{req.approval_id}", user["user_id"])
        conn.commit()
        conn.close()
        return {"message": f"Approval #{req.approval_id} rejected by {user['user_id']}."}

    payload = json.loads(ap["payload"])

    try:
        if ap["type"] == "TRANSFER":
            tran_id, dr_id, cr_id = _execute_transfer(
                cur, payload["dr_acc"], payload["cr_acc"], payload["amount"],
                payload["particulars"], ap["requested_by"]
            )
            result_msg = f"Transfer approved. Doc No {tran_id} posted."
        elif ap["type"] == "DEPOSIT":
            tran_id, new_bal = _execute_deposit(
                cur, payload["account_id"], payload["amount"], payload["particulars"],
                ap["requested_by"], payload["sol_id"]
            )
            result_msg = f"Deposit approved. Doc No {tran_id}. New balance NPR {new_bal:.2f}"
        elif ap["type"] == "WITHDRAW":
            tran_id, new_bal = _execute_withdraw(
                cur, payload["account_id"], payload["amount"], payload["particulars"],
                ap["requested_by"], payload["sol_id"]
            )
            result_msg = f"Withdrawal approved. Doc No {tran_id}. New balance NPR {new_bal:.2f}"
        elif ap["type"] == "OPEN_ACCOUNT":
            full_id, seq_str = next_account_number(cur, payload["sol_id"], payload["scheme_code"])
            cur.execute(
                "INSERT INTO accounts (account_id, holder_name, address, sol_id, scheme_code, seq_no, account_type, balance, opening_date, status, interest_rate) VALUES (?, ?, ?, ?, ?, ?, ?, 0.0, ?, 'ACTIVE', ?)",
                (full_id, payload["holder_name"], payload.get("address", ""), payload["sol_id"], payload["scheme_code"], seq_str, payload["account_type"], today_ad(), payload.get("interest_rate", 4.5))
            )
            cur.execute(
                "INSERT INTO ledger (tran_id, tran_date, account_id, dr_cr, amount, running_bal, particulars, posted_by, approved_by, sol_id, scheme_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("INIT", today_ad(), full_id, "CR", 0.0, 0.0, "ACCOUNT OPENED (APPROVED)", ap["requested_by"], user["user_id"], payload["sol_id"], payload["scheme_code"], now_ad())
            )
            result_msg = f"Account opening approved: {full_id} for {payload['holder_name']}."
        else:
            conn.close()
            raise HTTPException(status_code=400, detail=f"UNKNOWN APPROVAL TYPE {ap['type']}.")
    except HTTPException as ex:
        conn.close()
        raise ex

    cur.execute("UPDATE pending_approvals SET status = 'APPROVED', reviewed_by = ?, review_note = ? WHERE id = ?",
                (user["user_id"], req.note, req.approval_id))
    log_audit(cur, "APPROVE_ACTION", f"#{req.approval_id} {ap['type']}", user["user_id"])
    conn.commit()
    conn.close()
    return {"message": f"Approval #{req.approval_id} {result_msg}"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)