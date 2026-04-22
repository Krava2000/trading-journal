from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List
from ..database import get_db
from ..models import Account, User
from ..schemas import AccountCreate, AccountUpdate, AccountOut
from ..auth import get_current_user, get_effective_user, check_not_demo
from ..encryption import encrypt, decrypt

router = APIRouter(prefix="/accounts", tags=["accounts"])


def _encrypt_sensitive(data: dict) -> dict:
    """Шифрует чувствительные поля перед сохранением в БД."""
    for field in ("mt5_password", "bybit_api_key", "bybit_api_secret", "binance_api_key", "binance_api_secret"):
        if field in data and data[field] is not None:
            data[field] = encrypt(data[field])
    return data


def _mask_key(encrypted_value: str | None) -> str | None:
    """Маскирует API ключ для отображения (first 4 + last 4)."""
    if not encrypted_value:
        return None
    raw = decrypt(encrypted_value)
    if not raw or len(raw) <= 8:
        return "****"
    return raw[:4] + "****" + raw[-4:]


def _decrypt_for_display(account: Account) -> Account:
    """Маскирует API ключи для отображения без изменения значения в ORM сессии."""
    if account.bybit_api_key:
        object.__setattr__(account, "bybit_api_key", _mask_key(account.bybit_api_key))
    if account.binance_api_key:
        object.__setattr__(account, "binance_api_key", _mask_key(account.binance_api_key))
    return account


def _recompute_manual_balance(db, account: Account) -> None:
    """Recompute current_balance for manual/file-import accounts on read.
    Sync-based accounts (MT5/Bybit/Binance/cTrader) get current_balance from
    the broker API, so we leave those alone. Manual accounts have no such
    update path — reflect the imported trades' cumulative P&L instead."""
    from sqlalchemy import func
    from ..models import Trade
    has_sync = bool(
        account.mt5_login or account.bybit_api_key
        or account.binance_api_key or account.ctrader_account_id
    )
    if has_sync:
        return
    pnl_sum = db.query(
        func.coalesce(func.sum(
            func.coalesce(Trade.profit_loss, 0)
            + func.coalesce(Trade.commission, 0)
            + func.coalesce(Trade.swap, 0)
        ), 0)
    ).filter(
        Trade.account_id == account.id,
        Trade.profit_loss.isnot(None),
    ).scalar() or 0
    account.current_balance = float(account.initial_balance or 0) + float(pnl_sum)


@router.get("/", response_model=List[AccountOut])
def get_accounts(db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    from sqlalchemy import func
    from ..models import Trade
    accounts = db.query(Account).filter(Account.user_id == user.id).all()
    counts = dict(
        db.query(Trade.account_id, func.count(Trade.id))
        .filter(Trade.account_id.in_([a.id for a in accounts]))
        .group_by(Trade.account_id)
        .all()
    )
    for acc in accounts:
        acc.trade_count = counts.get(acc.id, 0)
        _recompute_manual_balance(db, acc)
        _decrypt_for_display(acc)
    return accounts


@router.post("/", response_model=AccountOut, status_code=201)
def create_account(data: AccountCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    # Check account limit by plan
    from ..models import Subscription
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    plan = sub.plan if sub else "free"
    limits = {"free": 1, "pro": 999, "gold": 999, "max": 999}
    current_count = db.query(Account).filter(Account.user_id == user.id).count()
    if current_count >= limits.get(plan, 1):
        raise HTTPException(status_code=403, detail=f"Account limit reached for {plan} plan ({limits[plan]} max)")

    dump = _encrypt_sensitive(data.model_dump())
    account = Account(**dump, user_id=user.id)
    db.add(account)
    db.commit()
    db.refresh(account)
    _decrypt_for_display(account)
    return account


@router.get("/sync-status", status_code=200)
def get_sync_status(user: User = Depends(get_current_user)):
    from .. import mt5_sync, bybit_sync, ctrader_sync
    mt5 = mt5_sync.get_status()
    bybit = bybit_sync.get_status()
    ctrader = ctrader_sync.get_status()
    any_syncing = any(s["state"] == "syncing" for s in (mt5, bybit, ctrader))
    any_error = any(s["state"] == "error" for s in (mt5, bybit, ctrader))
    state = "syncing" if any_syncing else ("error" if any_error else "idle")
    return {
        "state": state,
        "current_account": mt5["current_account"] or bybit["current_account"] or ctrader["current_account"],
        "accounts_done": mt5["accounts_done"] + bybit["accounts_done"] + ctrader["accounts_done"],
        "accounts_total": mt5["accounts_total"] + bybit["accounts_total"] + ctrader["accounts_total"],
        "error": mt5.get("error") or bybit.get("error") or ctrader.get("error"),
        "account_errors": mt5.get("account_errors", {}),
    }


@router.get("/{account_id}", response_model=AccountOut)
def get_account(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    _recompute_manual_balance(db, account)
    _decrypt_for_display(account)
    return account


@router.patch("/{account_id}", response_model=AccountOut)
async def update_account(account_id: int, data: AccountUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    # exclude_unset so explicit nulls clear fields (e.g. removing broker,
    # credentials, or a prop-firm override); omitted fields stay untouched.
    dump = _encrypt_sensitive(data.model_dump(exclude_unset=True))
    for field, value in dump.items():
        setattr(account, field, value)
    db.commit()
    db.refresh(account)
    # Notify connected tabs so analytics/accounts/trades caches refresh —
    # changing initial_balance rebuilds the drawdown/equity curves.
    from ..ws_manager import manager
    await manager.notify_user(user.id, {"type": "update", "resource": "all"})
    _decrypt_for_display(account)
    return account


@router.delete("/{account_id}", status_code=204)
def delete_account(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    import traceback, logging
    try:
        account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
        if not account:
            raise HTTPException(status_code=404, detail="Account not found")
        # ORM delete cascades to trades → trade_tags / trade_confluences / trade_rule_checks / trade_images
        db.delete(account)
        db.commit()
    except HTTPException:
        raise
    except Exception:
        logging.error(f"delete_account error: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/sync-all", status_code=200)
def sync_all(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Синк всех MT5 аккаунтов текущего юзера."""
    check_not_demo(user)
    import threading
    from .. import mt5_sync
    accounts = db.query(Account).filter(
        Account.user_id == user.id,
        Account.mt5_login.isnot(None),
        Account.mt5_password.isnot(None),
        Account.is_active == True,
    ).all()
    if not accounts:
        return {"ok": True, "message": "No MT5 accounts to sync"}
    # Limit by plan
    from ..models import Subscription
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    plan = sub.plan if sub else "free"
    limit = 999 if plan in ("pro", "gold", "max") else 1
    ids = [a.id for a in accounts[:limit]]
    threading.Thread(target=mt5_sync.sync_accounts_now, args=(ids,), kwargs={"user_id": user.id}, daemon=True).start()

    # Also sync Binance accounts
    from .. import binance_sync
    binance_accs = db.query(Account).filter(
        Account.user_id == user.id,
        Account.binance_api_key.isnot(None),
        Account.binance_api_secret.isnot(None),
        Account.is_active == True,
    ).all()
    if binance_accs:
        binance_ids = [a.id for a in binance_accs[:limit]]
        threading.Thread(target=binance_sync.sync_accounts_now, args=(binance_ids, 30), daemon=True).start()

    # Also sync Bybit accounts
    from .. import bybit_sync
    bybit_accs = db.query(Account).filter(
        Account.user_id == user.id,
        Account.bybit_api_key.isnot(None),
        Account.bybit_api_secret.isnot(None),
        Account.is_active == True,
    ).all()
    if bybit_accs:
        bybit_ids = [a.id for a in bybit_accs[:limit]]
        threading.Thread(target=bybit_sync.sync_accounts_now, args=(bybit_ids, 30), daemon=True).start()

    # Also sync cTrader accounts
    from .. import ctrader_sync
    ctrader_accs = db.query(Account).filter(
        Account.user_id == user.id,
        Account.ctrader_account_id.isnot(None),
        Account.ctrader_refresh_token.isnot(None),
        Account.ctrader_needs_reauth.is_(False),
        Account.is_active == True,
    ).all()
    if ctrader_accs:
        ctrader_ids = [a.id for a in ctrader_accs[:limit]]
        threading.Thread(target=ctrader_sync.sync_accounts_now, args=(ctrader_ids,), daemon=True).start()

    return {"ok": True, "message": "Синк запущен"}


@router.post("/{account_id}/connect-mt5", status_code=200)
def connect_mt5(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Синк конкретного аккаунта."""
    check_not_demo(user)
    import threading
    from .. import mt5_sync
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    if not account.mt5_login:
        raise HTTPException(status_code=400, detail="No MT5 credentials")
    # Check if account is within plan limit
    from ..models import Subscription
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    plan = sub.plan if sub else "free"
    limit = 999 if plan in ("pro", "gold", "max") else 1
    allowed_ids = [a.id for a in db.query(Account).filter(Account.user_id == user.id).order_by(Account.id.asc()).limit(limit).all()]
    if account_id not in allowed_ids:
        raise HTTPException(status_code=403, detail="Account exceeds plan limit. Upgrade to sync more accounts.")
    threading.Thread(target=mt5_sync.sync_accounts_now, args=([account_id],), kwargs={"user_id": user.id}, daemon=True).start()
    return {"ok": True, "message": "Синк запущен"}


@router.post("/{account_id}/connect-binance", status_code=200)
def connect_binance(account_id: int, days: int = 30, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Sync a specific Binance account. days=how many days of history to pull."""
    check_not_demo(user)
    import threading
    from .. import binance_sync
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    if not account.binance_api_key or not account.binance_api_secret:
        raise HTTPException(status_code=400, detail="No Binance credentials")
    from ..models import Subscription
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    plan = sub.plan if sub else "free"
    limit = 999 if plan in ("pro", "gold", "max") else 1
    allowed_ids = [a.id for a in db.query(Account).filter(Account.user_id == user.id).order_by(Account.id.asc()).limit(limit).all()]
    if account_id not in allowed_ids:
        raise HTTPException(status_code=403, detail="Account exceeds plan limit. Upgrade to sync more accounts.")
    days = min(max(days, 7), 735)  # clamp 7 days — ~2 years
    threading.Thread(target=binance_sync.sync_accounts_now, args=([account_id], days), daemon=True).start()
    return {"ok": True, "message": f"Binance sync started ({days} days)"}


@router.post("/{account_id}/connect-bybit", status_code=200)
def connect_bybit(account_id: int, days: int = 30, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Sync a specific Bybit account. days=how many days of history to pull."""
    check_not_demo(user)
    import threading
    from .. import bybit_sync
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    if not account.bybit_api_key or not account.bybit_api_secret:
        raise HTTPException(status_code=400, detail="No Bybit credentials")
    from ..models import Subscription
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    plan = sub.plan if sub else "free"
    limit = 999 if plan in ("pro", "gold", "max") else 1
    allowed_ids = [a.id for a in db.query(Account).filter(Account.user_id == user.id).order_by(Account.id.asc()).limit(limit).all()]
    if account_id not in allowed_ids:
        raise HTTPException(status_code=403, detail="Account exceeds plan limit. Upgrade to sync more accounts.")
    days = min(max(days, 7), 735)
    threading.Thread(target=bybit_sync.sync_accounts_now, args=([account_id], days), daemon=True).start()
    return {"ok": True, "message": f"Bybit sync started ({days} days)"}


@router.post("/{account_id}/connect-ctrader", status_code=200)
def connect_ctrader(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Manual sync for a cTrader account. Runs the same logic as the background
    loop but only against this one account."""
    check_not_demo(user)
    import threading
    from .. import ctrader_sync
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    if not account.ctrader_account_id or not account.ctrader_refresh_token:
        raise HTTPException(status_code=400, detail="No cTrader credentials")
    if account.ctrader_needs_reauth:
        raise HTTPException(status_code=400, detail="cTrader account needs re-auth — reconnect it via the Accounts page")
    from ..models import Subscription
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    plan = sub.plan if sub else "free"
    limit = 999 if plan in ("pro", "gold", "max") else 1
    allowed_ids = [a.id for a in db.query(Account).filter(Account.user_id == user.id).order_by(Account.id.asc()).limit(limit).all()]
    if account_id not in allowed_ids:
        raise HTTPException(status_code=403, detail="Account exceeds plan limit. Upgrade to sync more accounts.")
    threading.Thread(target=ctrader_sync.sync_accounts_now, args=([account_id],), daemon=True).start()
    return {"ok": True, "message": "cTrader sync started"}
