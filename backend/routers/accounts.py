from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List
from ..database import get_db
from ..models import Account, User
from ..schemas import AccountCreate, AccountUpdate, AccountOut
from ..auth import get_current_user
from ..encryption import encrypt, decrypt

router = APIRouter(prefix="/accounts", tags=["accounts"])


def _encrypt_sensitive(data: dict) -> dict:
    """Шифрует чувствительные поля перед сохранением в БД."""
    for field in ("mt5_password", "bybit_api_key", "bybit_api_secret"):
        if field in data and data[field] is not None:
            data[field] = encrypt(data[field])
    return data


def _decrypt_for_display(account: Account) -> Account:
    """Маскирует bybit_api_key для отображения без изменения значения в ORM сессии."""
    if account.bybit_api_key:
        raw = decrypt(account.bybit_api_key)
        masked = (raw[:4] + "****" + raw[-4:]) if raw and len(raw) > 4 else "****"
        # Use object.__setattr__ to bypass SQLAlchemy change tracking
        object.__setattr__(account, "bybit_api_key", masked)
    return account


@router.get("/", response_model=List[AccountOut])
def get_accounts(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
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
        _decrypt_for_display(acc)
    return accounts


@router.post("/", response_model=AccountOut, status_code=201)
def create_account(data: AccountCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # Если указаны MT5-кредсы — проверяем что они реально работают
    if data.mt5_login and data.mt5_password and data.mt5_server:
        try:
            import MetaTrader5 as mt5
            if not mt5.initialize():
                raise HTTPException(status_code=400, detail="MT5 терминал не запущен или недоступен")
            ok = mt5.login(int(data.mt5_login), password=data.mt5_password, server=data.mt5_server)
            if not ok:
                err = mt5.last_error()
                raise HTTPException(status_code=400, detail="Не удалось подключиться к MT5")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=400, detail="Ошибка MT5: не удалось подключиться")

    dump = _encrypt_sensitive(data.model_dump())
    account = Account(**dump, user_id=user.id)
    db.add(account)
    db.commit()
    db.refresh(account)
    _decrypt_for_display(account)
    return account


@router.get("/sync-status", status_code=200)
def get_sync_status(user: User = Depends(get_current_user)):
    from .. import mt5_sync, bybit_sync
    mt5 = mt5_sync.get_status()
    bybit = bybit_sync.get_status()
    state = "syncing" if (mt5["state"] == "syncing" or bybit["state"] == "syncing") else "idle"
    if mt5["state"] == "error" or bybit["state"] == "error":
        state = "error"
    return {
        "state": state,
        "current_account": mt5["current_account"] or bybit["current_account"],
        "accounts_done": mt5["accounts_done"] + bybit["accounts_done"],
        "accounts_total": mt5["accounts_total"] + bybit["accounts_total"],
        "error": mt5.get("error") or bybit.get("error"),
    }


@router.get("/{account_id}", response_model=AccountOut)
def get_account(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    _decrypt_for_display(account)
    return account


@router.patch("/{account_id}", response_model=AccountOut)
def update_account(account_id: int, data: AccountUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    dump = _encrypt_sensitive(data.model_dump(exclude_none=True))
    for field, value in dump.items():
        setattr(account, field, value)
    db.commit()
    db.refresh(account)
    _decrypt_for_display(account)
    return account


@router.delete("/{account_id}", status_code=204)
def delete_account(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    import traceback, logging
    from sqlalchemy import text as sql_text
    try:
        exists = db.execute(
            sql_text("SELECT id FROM accounts WHERE id = :aid AND user_id = :uid"),
            {"aid": account_id, "uid": user.id}
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Account not found")
        db.execute(sql_text("DELETE FROM accounts WHERE id = :aid AND user_id = :uid"), {"aid": account_id, "uid": user.id})
        db.commit()
    except HTTPException:
        raise
    except Exception as e:
        logging.error(f"delete_account error: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/sync-all", status_code=200)
def sync_all(user: User = Depends(get_current_user)):
    """Немедленно запускает синк всех аккаунтов (MT5 + Bybit)."""
    from .. import mt5_sync, bybit_sync
    mt5_sync.force_sync()
    bybit_sync.force_sync()
    return {"ok": True, "message": "Синк всех аккаунтов запущен"}


@router.post("/{account_id}/connect-mt5", status_code=200)
def connect_mt5(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Немедленно запускает синк для конкретного аккаунта."""
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    if not account.mt5_login and not account.bybit_api_key:
        raise HTTPException(status_code=400, detail="Нет MT5 или Bybit credentials")

    from .. import mt5_sync, bybit_sync
    mt5_sync.force_sync()
    bybit_sync.force_sync()
    return {"ok": True, "message": "Синк запущен"}
