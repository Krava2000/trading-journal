from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List
from ..database import get_db
from ..models import Account, User
from ..schemas import AccountCreate, AccountUpdate, AccountOut
from ..auth import get_current_user, get_effective_user, check_not_demo
from ..plan_utils import get_user_plan, account_limit, require_pro
from .. import sync_guard

router = APIRouter(prefix="/accounts", tags=["accounts"])


def _mask(value: str | None) -> str | None:
    """Mask a credential string as ``first4****last4`` for API responses.
    Returns ``None`` for null and ``"****"`` for short values."""
    if not value:
        return None
    if len(value) <= 8:
        return "****"
    return value[:4] + "****" + value[-4:]


def _mask_for_response(account: Account) -> Account:
    """Replace API keys on the in-memory model with their masked form so the
    response schema serializes only the mask. Mutates the object — call only
    right before returning from the endpoint, after which the request ends
    and the ORM session closes without committing the masked values back.

    Operates on already-decrypted plaintext (the EncryptedString column type
    handles decryption on load). Bybit + Binance keys are masked; passwords
    and secrets are never returned to the client at all (the schema omits
    them). cTrader tokens are also never exposed."""
    if account.bybit_api_key:
        object.__setattr__(account, "bybit_api_key", _mask(account.bybit_api_key))
    if account.binance_api_key:
        object.__setattr__(account, "binance_api_key", _mask(account.binance_api_key))
    return account


def _account_has_sync(account: Account) -> bool:
    """True if the account is fed by a broker sync (so its balance comes from the
    broker, not from imported-trade P&L)."""
    return bool(
        account.mt5_login or account.bybit_api_key
        or account.binance_api_key or account.ctrader_account_id
    )


def _manual_pnl_by_account(db, accounts: list[Account]) -> dict[int, float]:
    """Net P&L of the manual (non-sync) accounts' trades, each converted into its
    own account's currency. One GROUP BY over (account, trade currency) for all
    of them — a trade stored with an explicit foreign currency (e.g. a USD trade
    on a CNY account) is converted instead of being added raw."""
    from sqlalchemy import func
    from ..models import Trade
    from .. import fx_rates
    manual = {a.id: (a.currency or "USD") for a in accounts if not _account_has_sync(a)}
    if not manual:
        return {}
    rows = (
        db.query(
            Trade.account_id,
            Trade.currency,
            func.coalesce(func.sum(
                func.coalesce(Trade.profit_loss, 0)
                + func.coalesce(Trade.commission, 0)
                + func.coalesce(Trade.swap, 0)
            ), 0),
        )
        .filter(Trade.account_id.in_(list(manual)), Trade.profit_loss.isnot(None))
        .group_by(Trade.account_id, Trade.currency)
        .all()
    )
    rates = None
    out: dict[int, float] = {}
    for aid, cur, total in rows:
        target = manual[aid]
        src = cur or target
        if src == target:
            f = 1.0
        else:
            rates = rates or fx_rates.get_rates()
            f = fx_rates.factor(src, target, rates)
        out[aid] = out.get(aid, 0.0) + float(total) * f
    return out


def _recompute_manual_balance(db, account: Account) -> None:
    """Recompute current_balance for manual/file-import accounts on read.
    Sync-based accounts (MT5/Bybit/Binance/cTrader) get current_balance from
    the broker API, so we leave those alone. Manual accounts have no such
    update path — reflect the imported trades' cumulative P&L instead."""
    if _account_has_sync(account):
        return
    pnl = _manual_pnl_by_account(db, [account]).get(account.id, 0.0)
    account.current_balance = float(account.initial_balance or 0) + pnl


@router.get("/", response_model=List[AccountOut])
def get_accounts(db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    from sqlalchemy import func
    from ..models import Trade
    # Stable creation order. Without ORDER BY, Postgres returns rows in
    # seq-scan order, which shifts whenever a sync UPDATEs an account row —
    # making the cards reshuffle on the dashboard after every sync.
    accounts = db.query(Account).filter(Account.user_id == user.id).order_by(Account.id.asc()).all()
    account_ids = [a.id for a in accounts]
    counts = dict(
        db.query(Trade.account_id, func.count(Trade.id))
        .filter(Trade.account_id.in_(account_ids))
        .group_by(Trade.account_id)
        .all()
    )
    # Batch the manual-balance P&L sums for ALL non-sync accounts into one
    # GROUP BY, mirroring the counts query above — instead of one SUM round-trip
    # per account (N+1 on an endpoint refetched after every sync/edit).
    pnl_sums = _manual_pnl_by_account(db, accounts)
    for acc in accounts:
        acc.trade_count = counts.get(acc.id, 0)
        if not _account_has_sync(acc):
            acc.current_balance = float(acc.initial_balance or 0) + pnl_sums.get(acc.id, 0.0)
        _mask_for_response(acc)
    return accounts


@router.post("/", response_model=AccountOut, status_code=201)
def create_account(data: AccountCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    if data.is_backtest:
        require_pro(db, user.id, feature="Backtest")
    # Check account limit by plan. Backtest accounts don't count toward the
    # cap — they're a Pro feature and tracked separately.
    plan = get_user_plan(db, user.id)
    limit = account_limit(plan)
    current_count = (
        db.query(Account)
        .filter(Account.user_id == user.id, Account.is_backtest.is_(False))
        .count()
    )
    if not data.is_backtest and current_count >= limit:
        raise HTTPException(status_code=403, detail=f"Account limit reached for {plan} plan ({limit} max)")

    # Sensitive fields (mt5_password, *_api_key, *_api_secret) are encrypted
    # transparently by the EncryptedString column type — we hand it plaintext.
    account = Account(**data.model_dump(), user_id=user.id)
    db.add(account)
    db.commit()
    db.refresh(account)
    _mask_for_response(account)
    return account


def _scope_sync_status(status: dict, user_id: int, own_account_ids: set[int]) -> dict:
    """Hide another user's sync details from a process-global status dict.

    The engines keep ONE status per broker for the whole process (single shared
    MT5 terminal, one worker), so ``state`` is legitimately shared — a user does
    wait behind someone else's MT5 run. But the account name being synced and
    the error messages belong to whoever launched that run and must not be
    shown to anyone else. ``user_id`` is stamped by the engines at run start;
    a missing stamp (legacy/idle) is treated as visible.
    """
    s = dict(status)
    owner = s.get("user_id")
    if owner is not None and owner != user_id:
        s["current_account"] = None
        s["error"] = None
        s["account_errors"] = {}
    else:
        s["account_errors"] = {
            aid: err for aid, err in (s.get("account_errors") or {}).items()
            if aid in own_account_ids
        }
    return s


@router.get("/sync-status", status_code=200)
def get_sync_status(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    from .. import mt5_sync, bybit_sync, ctrader_sync, binance_sync
    own_ids = {a.id for a in db.query(Account.id).filter(Account.user_id == user.id).all()}
    mt5 = _scope_sync_status(mt5_sync.get_status(), user.id, own_ids)
    bybit = _scope_sync_status(bybit_sync.get_status(), user.id, own_ids)
    ctrader = _scope_sync_status(ctrader_sync.get_status(), user.id, own_ids)
    binance = _scope_sync_status(binance_sync.get_status(), user.id, own_ids)
    statuses = (mt5, bybit, ctrader, binance)
    any_syncing = any(s["state"] == "syncing" for s in statuses)
    any_error = any(s["state"] == "error" for s in statuses)
    state = "syncing" if any_syncing else ("error" if any_error else "idle")
    return {
        "state": state,
        "current_account": mt5["current_account"] or bybit["current_account"] or ctrader["current_account"] or binance["current_account"],
        "accounts_done": mt5["accounts_done"] + bybit["accounts_done"] + ctrader["accounts_done"] + binance["accounts_done"],
        "accounts_total": mt5["accounts_total"] + bybit["accounts_total"] + ctrader["accounts_total"] + binance["accounts_total"],
        "error": mt5.get("error") or bybit.get("error") or ctrader.get("error") or binance.get("error"),
        "account_errors": mt5.get("account_errors", {}),
        # Per-broker errors so the UI can surface only the broker it actually synced.
        # Each module keeps its last error stickily, so the collapsed `error` above
        # has no broker attribution — syncing one broker would re-show another's stale error.
        "errors_by_broker": {
            "bybit": bybit.get("error"),
            "binance": binance.get("error"),
            "ctrader": ctrader.get("error"),
        },
    }


@router.get("/{account_id}", response_model=AccountOut)
def get_account(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    _recompute_manual_balance(db, account)
    _mask_for_response(account)
    return account


@router.patch("/{account_id}", response_model=AccountOut)
async def update_account(account_id: int, data: AccountUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    # exclude_unset so explicit nulls clear fields (e.g. removing broker,
    # credentials, or a prop-firm override); omitted fields stay untouched.
    # Sensitive fields are encrypted transparently on commit.
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(account, field, value)
    db.commit()
    db.refresh(account)
    # Notify connected tabs so analytics/accounts/trades caches refresh —
    # changing initial_balance rebuilds the drawdown/equity curves.
    from ..ws_manager import manager
    await manager.notify_user(user.id, {"type": "update", "resource": "all"})
    _mask_for_response(account)
    return account


@router.delete("/{account_id}/trades", status_code=204)
def delete_all_trades(
    account_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Bulk-delete all trades for an account in one transaction.

    Used by the Backtest "Reset" button — previously the frontend looped
    ``DELETE /trades/{id}`` per trade, which fan-outs hundreds of concurrent
    requests on a long backtest session. One DB round-trip here keeps the
    server quiet.

    Returns 204 on success (idempotent — deleting an empty account is fine).
    """
    check_not_demo(user)
    from ..models import (
        Trade, TradeTag, TradeConfluence, TradeImage, TradeRuleCheck,
        TradeSetupCheck,
    )
    account = db.query(Account).filter(
        Account.id == account_id, Account.user_id == user.id,
    ).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    # Explicit child cleanup before deleting trades. The Trade child FKs are
    # declared with ``ON DELETE CASCADE``, so Postgres would handle this for
    # free — but SQLite's FK enforcement is per-connection PRAGMA and has
    # bitten us in test suites where a stray connection was left with FK=OFF.
    # Doing the cleanup explicitly here makes the endpoint behave the same
    # on every backend regardless of FK state. The bulk_delete-of-trades at
    # the end stays one statement (the hot path); the few child-deletes are
    # cheap (indexed on trade_id, scoped to a single account's trades).
    from sqlalchemy import select
    from .. import upload_cleanup
    # Screenshot files are not removed by the row deletes below — collect their
    # paths first, then unlink after the rows are gone (post-commit).
    image_files = upload_cleanup.trade_image_paths_for_accounts(db, [account_id])
    trade_ids_select = select(Trade.id).where(Trade.account_id == account_id)
    for child in (TradeTag, TradeConfluence, TradeImage, TradeRuleCheck, TradeSetupCheck):
        db.query(child).filter(child.trade_id.in_(trade_ids_select)).delete(
            synchronize_session=False,
        )
    db.query(Trade).filter(Trade.account_id == account_id).delete(synchronize_session=False)
    db.commit()
    upload_cleanup.remove_files(image_files)


@router.delete("/{account_id}", status_code=204)
def delete_account(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    import traceback, logging
    try:
        account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
        if not account:
            raise HTTPException(status_code=404, detail="Account not found")
        from .. import upload_cleanup
        # ORM delete cascades to trades → trade_tags / trade_confluences / trade_rule_checks / trade_images
        # rows, but not the screenshot files — collect them first, unlink after commit.
        image_files = upload_cleanup.trade_image_paths_for_accounts(db, [account_id])
        db.delete(account)
        db.commit()
        upload_cleanup.remove_files(image_files)
    except HTTPException:
        raise
    except Exception:
        logging.error(f"delete_account error: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/sync-all", status_code=200)
def sync_all(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Синк всех MT5 аккаунтов текущего юзера."""
    check_not_demo(user)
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
    plan = get_user_plan(db, user.id)
    limit = account_limit(plan)
    ids = [a.id for a in accounts[:limit]]
    sync_guard.spawn_sync(mt5_sync.sync_accounts_now, ids, user_id=user.id)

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
        sync_guard.spawn_sync(binance_sync.sync_accounts_now, binance_ids, 30)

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
        sync_guard.spawn_sync(bybit_sync.sync_accounts_now, bybit_ids, 30)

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
        sync_guard.spawn_sync(ctrader_sync.sync_accounts_now, ctrader_ids)

    return {"ok": True, "message": "Синк запущен"}


@router.post("/{account_id}/connect-mt5", status_code=200)
def connect_mt5(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Синк конкретного аккаунта."""
    check_not_demo(user)
    from .. import mt5_sync
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    if not account.mt5_login:
        raise HTTPException(status_code=400, detail="No MT5 credentials")
    # Check if account is within plan limit
    plan = get_user_plan(db, user.id)
    limit = account_limit(plan)
    allowed_ids = [a.id for a in db.query(Account).filter(Account.user_id == user.id).order_by(Account.id.asc()).limit(limit).all()]
    if account_id not in allowed_ids:
        raise HTTPException(status_code=403, detail="Account exceeds plan limit. Upgrade to sync more accounts.")
    sync_guard.spawn_sync(mt5_sync.sync_accounts_now, [account_id], user_id=user.id)
    return {"ok": True, "message": "Синк запущен"}


@router.post("/{account_id}/connect-binance", status_code=200)
def connect_binance(account_id: int, days: int = 30, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Sync a specific Binance account. days=how many days of history to pull."""
    check_not_demo(user)
    from .. import binance_sync
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    if not account.binance_api_key or not account.binance_api_secret:
        raise HTTPException(status_code=400, detail="No Binance credentials")
    plan = get_user_plan(db, user.id)
    limit = account_limit(plan)
    allowed_ids = [a.id for a in db.query(Account).filter(Account.user_id == user.id).order_by(Account.id.asc()).limit(limit).all()]
    if account_id not in allowed_ids:
        raise HTTPException(status_code=403, detail="Account exceeds plan limit. Upgrade to sync more accounts.")
    days = min(max(days, 7), 735)  # clamp 7 days — ~2 years
    sync_guard.spawn_sync(binance_sync.sync_accounts_now, [account_id], days)
    return {"ok": True, "message": f"Binance sync started ({days} days)"}


@router.post("/{account_id}/connect-bybit", status_code=200)
def connect_bybit(account_id: int, days: int = 30, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Sync a specific Bybit account. days=how many days of history to pull."""
    check_not_demo(user)
    from .. import bybit_sync
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    if not account.bybit_api_key or not account.bybit_api_secret:
        raise HTTPException(status_code=400, detail="No Bybit credentials")
    plan = get_user_plan(db, user.id)
    limit = account_limit(plan)
    allowed_ids = [a.id for a in db.query(Account).filter(Account.user_id == user.id).order_by(Account.id.asc()).limit(limit).all()]
    if account_id not in allowed_ids:
        raise HTTPException(status_code=403, detail="Account exceeds plan limit. Upgrade to sync more accounts.")
    days = min(max(days, 7), 735)
    sync_guard.spawn_sync(bybit_sync.sync_accounts_now, [account_id], days)
    return {"ok": True, "message": f"Bybit sync started ({days} days)"}


@router.post("/{account_id}/connect-ctrader", status_code=200)
def connect_ctrader(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Manual sync for a cTrader account. Runs the same logic as the background
    loop but only against this one account."""
    check_not_demo(user)
    from .. import ctrader_sync
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    if not account.ctrader_account_id or not account.ctrader_refresh_token:
        raise HTTPException(status_code=400, detail="No cTrader credentials")
    if account.ctrader_needs_reauth:
        raise HTTPException(status_code=400, detail="cTrader account needs re-auth — reconnect it via the Accounts page")
    plan = get_user_plan(db, user.id)
    limit = account_limit(plan)
    allowed_ids = [a.id for a in db.query(Account).filter(Account.user_id == user.id).order_by(Account.id.asc()).limit(limit).all()]
    if account_id not in allowed_ids:
        raise HTTPException(status_code=403, detail="Account exceeds plan limit. Upgrade to sync more accounts.")
    sync_guard.spawn_sync(ctrader_sync.sync_accounts_now, [account_id])
    return {"ok": True, "message": "cTrader sync started"}
