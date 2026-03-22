"""
Trading router — выставление ордеров через MT5 API.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import Optional
from pydantic import BaseModel

from ..database import get_db
from ..models import Account, User
from ..auth import get_current_user

router = APIRouter(prefix="/trading", tags=["trading"])


def _login_account(mt5, account: Account) -> bool:
    """Логинится в MT5 под нужным аккаунтом."""
    if not mt5.initialize():
        raise HTTPException(status_code=503, detail=f"MT5 терминал недоступен: {mt5.last_error()}")
    if account.mt5_login and account.mt5_password:
        from ..encryption import decrypt
        ok = mt5.login(account.mt5_login, password=decrypt(account.mt5_password), server=account.mt5_server or "")
        if not ok:
            raise HTTPException(status_code=400, detail=f"MT5 login failed: {mt5.last_error()}")
    return True


def _get_mt5_account(account_id: int, user: User, db: Session) -> Account:
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Аккаунт не найден")
    if not account.mt5_login:
        raise HTTPException(status_code=400, detail="Аккаунт не подключён к MT5")
    return account


# ── Endpoints ──────────────────────────────────────────────────────────────────

@router.get("/accounts")
def get_mt5_accounts(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Список аккаунтов с MT5 кредсами."""
    accounts = db.query(Account).filter(
        Account.user_id == user.id,
        Account.mt5_login.isnot(None),
        Account.mt5_password.isnot(None),
    ).all()
    return [
        {"id": a.id, "name": a.name, "mt5_login": a.mt5_login,
         "currency": a.currency, "current_balance": a.current_balance,
         "current_equity": a.current_equity}
        for a in accounts
    ]


@router.get("/tick/{symbol}")
def get_tick(symbol: str, account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Текущий bid/ask по символу."""
    try:
        import MetaTrader5 as mt5
    except ImportError:
        raise HTTPException(status_code=503, detail="MetaTrader5 не установлен")

    account = _get_mt5_account(account_id, user, db)
    _login_account(mt5, account)

    tick = mt5.symbol_info_tick(symbol)
    if not tick:
        raise HTTPException(status_code=404, detail=f"Символ {symbol} не найден")

    info = mt5.symbol_info(symbol)
    return {
        "symbol": symbol,
        "bid": tick.bid,
        "ask": tick.ask,
        "spread": round((tick.ask - tick.bid) / (info.point if info else 0.00001), 1) if info else 0,
        "digits": info.digits if info else 5,
        "point": info.point if info else 0.00001,
        "tick_size": info.trade_tick_size if info else 0.00001,
        "tick_value": info.trade_tick_value if info else 1.0,
        "contract_size": info.trade_contract_size if info else 100000,
        "min_lot": info.volume_min if info else 0.01,
        "max_lot": info.volume_max if info else 100.0,
        "lot_step": info.volume_step if info else 0.01,
    }


@router.get("/symbols")
def get_symbols(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Список доступных символов."""
    try:
        import MetaTrader5 as mt5
    except ImportError:
        raise HTTPException(status_code=503, detail="MetaTrader5 не установлен")

    account = _get_mt5_account(account_id, user, db)
    _login_account(mt5, account)

    symbols = mt5.symbols_get()
    if not symbols:
        return []
    return [s.name for s in symbols if s.visible]


@router.get("/positions")
def get_positions(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Открытые позиции."""
    try:
        import MetaTrader5 as mt5
    except ImportError:
        raise HTTPException(status_code=503, detail="MetaTrader5 не установлен")

    account = _get_mt5_account(account_id, user, db)
    _login_account(mt5, account)

    positions = mt5.positions_get()
    if not positions:
        return []

    return [
        {
            "ticket": p.ticket,
            "symbol": p.symbol,
            "type": "buy" if p.type == 0 else "sell",
            "volume": p.volume,
            "open_price": p.price_open,
            "current_price": p.price_current,
            "sl": p.sl,
            "tp": p.tp,
            "profit": p.profit,
            "swap": p.swap,
            "open_time": p.time,
            "comment": p.comment,
        }
        for p in positions
    ]


@router.get("/orders")
def get_pending_orders(account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Активные отложенные ордера."""
    try:
        import MetaTrader5 as mt5
    except ImportError:
        raise HTTPException(status_code=503, detail="MetaTrader5 не установлен")

    account = _get_mt5_account(account_id, user, db)
    _login_account(mt5, account)

    orders = mt5.orders_get()
    if not orders:
        return []

    type_names = {
        2: "Buy Limit", 3: "Sell Limit",
        4: "Buy Stop", 5: "Sell Stop",
        6: "Buy Stop Limit", 7: "Sell Stop Limit",
    }
    return [
        {
            "ticket": o.ticket,
            "symbol": o.symbol,
            "type": type_names.get(o.type, str(o.type)),
            "volume": o.volume_initial,
            "price": o.price_open,
            "sl": o.sl,
            "tp": o.tp,
            "comment": o.comment,
        }
        for o in orders
    ]


# ── Place order ────────────────────────────────────────────────────────────────

class OrderRequest(BaseModel):
    account_id: int
    symbol: str
    order_type: str          # "buy" | "sell" | "buy_limit" | "sell_limit" | "buy_stop" | "sell_stop" | "buy_stop_limit" | "sell_stop_limit"
    volume: float
    price: Optional[float] = None       # для отложенных
    stop_limit_price: Optional[float] = None  # для stop limit
    sl: Optional[float] = None
    tp: Optional[float] = None
    comment: str = ""
    deviation: int = 20


@router.post("/order")
def place_order(data: OrderRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        import MetaTrader5 as mt5
    except ImportError:
        raise HTTPException(status_code=503, detail="MetaTrader5 не установлен")

    account = _get_mt5_account(data.account_id, user, db)
    _login_account(mt5, account)

    # Убеждаемся что символ виден
    mt5.symbol_select(data.symbol, True)

    ORDER_TYPES = {
        "buy":             (mt5.TRADE_ACTION_DEAL,    mt5.ORDER_TYPE_BUY),
        "sell":            (mt5.TRADE_ACTION_DEAL,    mt5.ORDER_TYPE_SELL),
        "buy_limit":       (mt5.TRADE_ACTION_PENDING, mt5.ORDER_TYPE_BUY_LIMIT),
        "sell_limit":      (mt5.TRADE_ACTION_PENDING, mt5.ORDER_TYPE_SELL_LIMIT),
        "buy_stop":        (mt5.TRADE_ACTION_PENDING, mt5.ORDER_TYPE_BUY_STOP),
        "sell_stop":       (mt5.TRADE_ACTION_PENDING, mt5.ORDER_TYPE_SELL_STOP),
        "buy_stop_limit":  (mt5.TRADE_ACTION_PENDING, mt5.ORDER_TYPE_BUY_STOP_LIMIT),
        "sell_stop_limit": (mt5.TRADE_ACTION_PENDING, mt5.ORDER_TYPE_SELL_STOP_LIMIT),
    }

    if data.order_type not in ORDER_TYPES:
        raise HTTPException(status_code=400, detail=f"Неизвестный тип ордера: {data.order_type}")

    action, otype = ORDER_TYPES[data.order_type]

    # Для маркет ордеров берём текущую цену
    tick = mt5.symbol_info_tick(data.symbol)
    if not tick:
        raise HTTPException(status_code=400, detail=f"Нет данных по символу {data.symbol}")

    if action == mt5.TRADE_ACTION_DEAL:
        price = tick.ask if "buy" in data.order_type else tick.bid
    else:
        if data.price is None:
            raise HTTPException(status_code=400, detail="Цена обязательна для отложенного ордера")
        price = data.price

    request = {
        "action":      action,
        "symbol":      data.symbol,
        "volume":      data.volume,
        "type":        otype,
        "price":       price,
        "sl":          data.sl or 0.0,
        "tp":          data.tp or 0.0,
        "deviation":   data.deviation,
        "comment":     data.comment,
        "type_time":   mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    if data.order_type in ("buy_stop_limit", "sell_stop_limit") and data.stop_limit_price:
        request["stoplimit"] = data.stop_limit_price

    result = mt5.order_send(request)

    if result is None:
        raise HTTPException(status_code=500, detail=f"MT5 вернул None: {mt5.last_error()}")

    if result.retcode != mt5.TRADE_RETCODE_DONE:
        # Попробуем другой filling mode
        if result.retcode == 10030:  # INVALID_FILL
            request["type_filling"] = mt5.ORDER_FILLING_FOK
            result = mt5.order_send(request)

        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            raise HTTPException(
                status_code=400,
                detail=f"Ошибка ордера [{result.retcode if result else '?'}]: {result.comment if result else mt5.last_error()}"
            )

    return {
        "ok": True,
        "ticket": result.order,
        "retcode": result.retcode,
        "comment": result.comment,
    }


@router.delete("/position/{ticket}")
def close_position(ticket: int, account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Закрывает открытую позицию по тикету."""
    try:
        import MetaTrader5 as mt5
    except ImportError:
        raise HTTPException(status_code=503, detail="MetaTrader5 не установлен")

    account = _get_mt5_account(account_id, user, db)
    _login_account(mt5, account)

    positions = mt5.positions_get(ticket=ticket)
    if not positions:
        raise HTTPException(status_code=404, detail="Позиция не найдена")

    pos = positions[0]
    tick = mt5.symbol_info_tick(pos.symbol)
    if not tick:
        raise HTTPException(status_code=400, detail="Нет данных по символу")

    close_type = mt5.ORDER_TYPE_SELL if pos.type == 0 else mt5.ORDER_TYPE_BUY
    price = tick.bid if pos.type == 0 else tick.ask

    request = {
        "action":       mt5.TRADE_ACTION_DEAL,
        "position":     ticket,
        "symbol":       pos.symbol,
        "volume":       pos.volume,
        "type":         close_type,
        "price":        price,
        "deviation":    20,
        "comment":      "close",
        "type_time":    mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    result = mt5.order_send(request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        raise HTTPException(
            status_code=400,
            detail=f"Ошибка закрытия [{result.retcode if result else '?'}]: {result.comment if result else mt5.last_error()}"
        )

    return {"ok": True, "ticket": ticket}


@router.delete("/order/{ticket}")
def cancel_order(ticket: int, account_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Отменяет отложенный ордер."""
    try:
        import MetaTrader5 as mt5
    except ImportError:
        raise HTTPException(status_code=503, detail="MetaTrader5 не установлен")

    account = _get_mt5_account(account_id, user, db)
    _login_account(mt5, account)

    request = {
        "action": mt5.TRADE_ACTION_REMOVE,
        "order":  ticket,
    }
    result = mt5.order_send(request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        raise HTTPException(
            status_code=400,
            detail=f"Ошибка отмены [{result.retcode if result else '?'}]: {result.comment if result else mt5.last_error()}"
        )

    return {"ok": True, "ticket": ticket}
