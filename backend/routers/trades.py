import math
import csv
import io
import uuid
import shutil
from pathlib import Path
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from sqlalchemy.orm import Session, joinedload, subqueryload
from sqlalchemy import func
from typing import List, Optional
from ..database import get_db
from ..models import Trade, Account, Tag, TradeTag, TradeConfluence, TradeImage, User
from ..schemas import TradeCreate, TradeUpdate, TradeOut, TradeImageOut, PaginatedTrades, AnalyticsSummary
from ..auth import get_current_user

UPLOADS_DIR = Path(__file__).parent.parent / "uploads"
UPLOADS_DIR.mkdir(exist_ok=True)

router = APIRouter(prefix="/trades", tags=["trades"])

def get_user_account_ids(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[int]:
    return [a.id for a in db.query(Account.id).filter(Account.user_id == user.id).all()]

def _check_account(account_id: int, user: User, db: Session) -> Account:
    account = db.query(Account).filter(Account.id == account_id, Account.user_id == user.id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return account

_SORT_COLUMNS = {
    "symbol": Trade.symbol,
    "direction": Trade.direction,
    "entry_price": Trade.entry_price,
    "exit_price": Trade.exit_price,
    "lots": Trade.lots,
    "profit_loss": Trade.profit_loss,
    "open_time": Trade.open_time,
    "setup": Trade.setup,
}

@router.get("/", response_model=PaginatedTrades)
def get_trades(
    account_id: Optional[int] = Query(None),
    symbol: Optional[str] = Query(None),
    setup: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    include_cancelled: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(15, ge=1, le=50000),
    sort_by: str = Query("open_time"),
    sort_dir: str = Query("desc"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    user_account_ids: list[int] = Depends(get_user_account_ids),
):

    # Base filter query (no relations loaded — for count + ID pagination)
    base_q = db.query(Trade).filter(Trade.account_id.in_(user_account_ids))
    if account_id:
        base_q = base_q.filter(Trade.account_id == account_id)
    if symbol:
        base_q = base_q.filter(Trade.symbol.ilike(f"%{symbol}%"))
    if setup:
        base_q = base_q.filter(Trade.setup.ilike(f"%{setup}%"))
    if status:
        base_q = base_q.filter(Trade.status == status)
    elif not include_cancelled:
        base_q = base_q.filter(Trade.status != "cancelled")

    total = base_q.count()

    sort_col = _SORT_COLUMNS.get(sort_by, Trade.open_time)
    ordered = base_q.order_by(sort_col.asc() if sort_dir == "asc" else sort_col.desc())

    # Paginate by ID first, then load relations separately (avoids joinedload LIMIT bug)
    ids = [r.id for r in ordered.with_entities(Trade.id).offset((page - 1) * page_size).limit(page_size).all()]

    if not ids:
        return PaginatedTrades(items=[], total=total, page=page, pages=max(1, math.ceil(total / page_size)))

    items = (
        db.query(Trade)
        .options(
            subqueryload(Trade.tags).subqueryload(TradeTag.tag),
            subqueryload(Trade.confluences).subqueryload(TradeConfluence.confluence),
            subqueryload(Trade.images),
        )
        .filter(Trade.id.in_(ids))
        .order_by(sort_col.asc() if sort_dir == "asc" else sort_col.desc())
        .all()
    )

    return PaginatedTrades(items=items, total=total, page=page, pages=max(1, math.ceil(total / page_size)))

@router.post("/", response_model=TradeOut, status_code=201)
def create_trade(data: TradeCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_account(data.account_id, user, db)

    tag_ids = data.tag_ids or []
    confluence_ids = data.confluence_ids or []
    trade_data = data.model_dump(exclude={"tag_ids", "confluence_ids"})
    trade = Trade(**trade_data)
    db.add(trade)
    db.flush()

    for tag_id in tag_ids:
        db.add(TradeTag(trade_id=trade.id, tag_id=tag_id))
    for conf_id in confluence_ids:
        db.add(TradeConfluence(trade_id=trade.id, confluence_id=conf_id))

    db.commit()
    db.refresh(trade)
    return trade

@router.get("/analytics", response_model=AnalyticsSummary)
def get_analytics(
    account_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    user_account_ids: list[int] = Depends(get_user_account_ids),
):

    q = db.query(Trade).filter(
        Trade.account_id.in_(user_account_ids),
        Trade.profit_loss.isnot(None),
    )
    if account_id:
        q = q.filter(Trade.account_id == account_id)

    trades = q.all()
    if not trades:
        return AnalyticsSummary(
            total_trades=0, winning_trades=0, losing_trades=0,
            win_rate=0, total_profit_loss=0, avg_profit=0, avg_loss=0,
            profit_factor=0, best_trade=0, worst_trade=0, avg_rr=None,
        )

    profits = [t.profit_loss for t in trades if t.profit_loss > 0]
    losses = [t.profit_loss for t in trades if t.profit_loss < 0]
    total_pl = sum(t.profit_loss for t in trades)
    gross_profit = sum(profits) if profits else 0
    gross_loss = abs(sum(losses)) if losses else 0

    rr_values = []
    for t in trades:
        if t.stop_loss and t.take_profit and t.entry_price:
            risk = abs(t.entry_price - t.stop_loss)
            reward = abs(t.take_profit - t.entry_price)
            if risk > 0:
                rr_values.append(reward / risk)

    return AnalyticsSummary(
        total_trades=len(trades),
        winning_trades=len(profits),
        losing_trades=len(losses),
        win_rate=round(len(profits) / len(trades) * 100, 2),
        total_profit_loss=round(total_pl, 2),
        avg_profit=round(gross_profit / len(profits), 2) if profits else 0,
        avg_loss=round(sum(losses) / len(losses), 2) if losses else 0,
        profit_factor=round(gross_profit / gross_loss, 2) if gross_loss > 0 else 0,
        best_trade=max(t.profit_loss for t in trades),
        worst_trade=min(t.profit_loss for t in trades),
        avg_rr=round(sum(rr_values) / len(rr_values), 2) if rr_values else None,
    )

@router.get("/{trade_id}", response_model=TradeOut)
def get_trade(trade_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), user_account_ids: list[int] = Depends(get_user_account_ids)):
    trade = db.query(Trade).options(
        joinedload(Trade.tags).joinedload(TradeTag.tag),
        joinedload(Trade.confluences).joinedload(TradeConfluence.confluence),
        joinedload(Trade.images),
    ).filter(Trade.id == trade_id, Trade.account_id.in_(user_account_ids)).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found")
    return trade

@router.patch("/{trade_id}", response_model=TradeOut)
def update_trade(trade_id: int, data: TradeUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user), user_account_ids: list[int] = Depends(get_user_account_ids)):
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.account_id.in_(user_account_ids)).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found")

    update_data = data.model_dump(exclude_none=True)
    tag_ids = update_data.pop("tag_ids", None)
    confluence_ids = update_data.pop("confluence_ids", None)

    for field, value in update_data.items():
        setattr(trade, field, value)

    if tag_ids is not None:
        db.query(TradeTag).filter(TradeTag.trade_id == trade.id).delete()
        for tag_id in tag_ids:
            db.add(TradeTag(trade_id=trade.id, tag_id=tag_id))


    if confluence_ids is not None:
        db.query(TradeConfluence).filter(TradeConfluence.trade_id == trade.id).delete()
        for conf_id in confluence_ids:
            db.add(TradeConfluence(trade_id=trade.id, confluence_id=conf_id))

    db.commit()
    db.refresh(trade)
    return trade

@router.delete("/{trade_id}", status_code=204)
def delete_trade(trade_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), user_account_ids: list[int] = Depends(get_user_account_ids)):
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.account_id.in_(user_account_ids)).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found")
    db.delete(trade)
    db.commit()


# ── CSV Import ─────────────────────────────────────────────────────────────────

def _parse_mt5_date(s: str) -> datetime | None:
    if not s or not s.strip():
        return None
    s = s.strip()
    for fmt in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _norm(h: str) -> str:
    """Normalize header string to a simple key."""
    return h.strip().lower().replace(" ", "_").replace("/", "_").replace(".", "").replace("\\", "")


_HEADER_MAP = {
    # EN position format
    "position": "position", "symbol": "symbol", "type": "type",
    "volume": "volume", "open_price": "open_price", "open_time": "open_time",
    "close_time": "close_time", "close_price": "close_price",
    "s___l": "sl", "t___p": "tp", "s_l": "sl", "t_p": "tp",
    "commission": "commission", "swap": "swap", "profit": "profit", "comment": "comment",
    # EN deals format
    "time": "time", "deal": "deal", "direction": "direction",
    "price": "price", "order": "order", "balance": "balance",
    # RU position format
    "позиция": "position", "символ": "symbol", "тип": "type",
    "объём": "volume", "объем": "volume",
    "цена_открытия": "open_price", "время_открытия": "open_time",
    "время_закрытия": "close_time", "цена_закрытия": "close_price",
    "с_л": "sl", "т_п": "tp", "комиссия": "commission",
    "своп": "swap", "прибыль": "profit", "комментарий": "comment",
    # RU deals format
    "время": "time", "сделка": "deal", "направление": "direction",
    "цена": "price", "ордер": "order", "баланс": "balance",
}


def _map_headers(raw_headers: list[str]) -> dict[str, int]:
    """Returns {canonical_name: column_index}"""
    result = {}
    for i, h in enumerate(raw_headers):
        key = _HEADER_MAP.get(_norm(h))
        if key and key not in result:
            result[key] = i
    return result


def _detect_delimiter(text: str) -> str:
    first_line = text.split("\n")[0]
    return "\t" if first_line.count("\t") > first_line.count(",") else ","


def _parse_xlsx_mt5(content: bytes, account_id: int) -> list[dict]:
    """
    Parse MT5 xlsx history report (Отчет торговой истории).
    The file has multiple sections in one sheet: Позиции, Ордера, Сделки, etc.
    We import:
      - Позиции → closed trades (status=closed)
      - Ордера  → cancelled orders (status=cancelled), only 'canceled' state rows
    """
    import io as _io
    import openpyxl
    from ..models import TradeDirection, TradeStatus

    wb = openpyxl.load_workbook(_io.BytesIO(content), data_only=True)
    ws = wb.active
    all_rows = [[cell.value for cell in row] for row in ws.iter_rows()]

    def _val(v) -> str:
        return str(v).strip() if v is not None else ""

    def _flt(v) -> float | None:
        if v is None:
            return None
        try:
            return float(str(v).split("/")[0].strip().replace(",", "."))
        except (ValueError, AttributeError):
            return None

    def _dt(v) -> datetime | None:
        if v is None:
            return None
        if isinstance(v, datetime):
            return v.replace(tzinfo=timezone.utc)
        return _parse_mt5_date(str(v))

    # Find sections by scanning for single-cell rows with known section names
    # Maps both Russian and English titles to canonical keys
    SECTION_TITLE_MAP = {
        "позиции": "positions", "positions": "positions",
        "ордера": "orders", "orders": "orders",
        "сделки": "deals", "deals": "deals",
        "открытые позиции": "open_positions", "open positions": "open_positions",
        "рабочие ордера": "working_orders", "working orders": "working_orders",
    }

    sections: dict[str, int] = {}  # canonical_key -> row index of its header (columns row)
    for i, row in enumerate(all_rows):
        non_empty = [v for v in row if v is not None]
        if len(non_empty) == 1:
            title = str(non_empty[0]).strip().lower()
            canonical = SECTION_TITLE_MAP.get(title)
            if canonical and i + 1 < len(all_rows):
                sections[canonical] = i + 1  # header row index

    trades: list[dict] = []

    # ── Позиции (closed trades) ───────────────────────────────────────────────
    if "positions" in sections:
        hdr_idx = sections["positions"]
        # Columns by position index (duplicate headers "Время"/"Цена"):
        # 0:open_time 1:position 2:symbol 3:type 4:volume 5:open_price
        # 6:sl 7:tp 8:close_time 9:close_price 10:commission 11:swap 12:profit
        for row in all_rows[hdr_idx + 1:]:
            if not any(v is not None for v in row):
                break
            non_empty = [v for v in row if v is not None]
            if len(non_empty) <= 1:
                break  # next section title

            symbol = _val(row[2] if len(row) > 2 else None)
            if not symbol:
                continue

            type_raw = _val(row[3] if len(row) > 3 else None).lower()
            dir_val = "buy" if "buy" in type_raw or "покуп" in type_raw else "sell"

            pos_id = row[1] if len(row) > 1 else None
            mt5_ticket = int(pos_id) if pos_id and str(pos_id).isdigit() else None

            sl = _flt(row[6] if len(row) > 6 else None)
            tp = _flt(row[7] if len(row) > 7 else None)

            trades.append({
                "account_id": account_id,
                "symbol": symbol,
                "direction": TradeDirection(dir_val),
                "status": TradeStatus.closed,
                "open_time": _dt(row[0] if len(row) > 0 else None),
                "entry_price": _flt(row[5] if len(row) > 5 else None),
                "stop_loss": sl if sl and sl != 0 else None,
                "take_profit": tp if tp and tp != 0 else None,
                "lots": _flt(row[4] if len(row) > 4 else None),
                "close_time": _dt(row[8] if len(row) > 8 else None),
                "exit_price": _flt(row[9] if len(row) > 9 else None),
                "commission": _flt(row[10] if len(row) > 10 else None) or 0,
                "swap": _flt(row[11] if len(row) > 11 else None) or 0,
                "profit_loss": _flt(row[12] if len(row) > 12 else None),
                "mt5_ticket": mt5_ticket,
            })

    # ── Ордера (cancelled orders) ─────────────────────────────────────────────
    if "orders" in sections:
        hdr_idx = sections["orders"]
        # 0:open_time 1:order_id 2:symbol 3:type 4:volume 5:price 6:sl 7:tp 8:time 9:status ...
        ORDER_TYPE_MAP = {
            "buy limit": "Buy Limit", "sell limit": "Sell Limit",
            "buy stop": "Buy Stop", "sell stop": "Sell Stop",
            "buy stop limit": "Buy Stop Limit", "sell stop limit": "Sell Stop Limit",
        }
        for row in all_rows[hdr_idx + 1:]:
            if not any(v is not None for v in row):
                break
            non_empty = [v for v in row if v is not None]
            if len(non_empty) <= 1:
                break

            status_raw = _val(row[9] if len(row) > 9 else None).lower()
            if "cancel" not in status_raw and "отмен" not in status_raw:
                continue

            symbol = _val(row[2] if len(row) > 2 else None)
            if not symbol:
                continue

            type_raw = _val(row[3] if len(row) > 3 else None).lower()
            dir_val = "buy" if type_raw.startswith("buy") or "покуп" in type_raw else "sell"

            order_id = row[1] if len(row) > 1 else None
            mt5_ticket = int(order_id) if order_id and str(order_id).isdigit() else None

            sl = _flt(row[6] if len(row) > 6 else None)
            tp = _flt(row[7] if len(row) > 7 else None)

            trades.append({
                "account_id": account_id,
                "symbol": symbol,
                "direction": TradeDirection(dir_val),
                "status": TradeStatus.cancelled,
                "open_time": _dt(row[0] if len(row) > 0 else None),
                "entry_price": _flt(row[5] if len(row) > 5 else None),
                "stop_loss": sl if sl and sl != 0 else None,
                "take_profit": tp if tp and tp != 0 else None,
                "lots": _flt(row[4] if len(row) > 4 else None),
                "close_time": None,
                "exit_price": None,
                "commission": 0,
                "swap": 0,
                "profit_loss": None,
                "setup": ORDER_TYPE_MAP.get(type_raw, type_raw.title()),
                "mt5_ticket": mt5_ticket,
            })

    return trades


def _rows_from_html(content: bytes) -> list[list[str]]:
    """Parse MT5 HTML report — find the table with most columns (deals/positions table)."""
    from html.parser import HTMLParser

    class _P(HTMLParser):
        def __init__(self):
            super().__init__()
            self.tables: list[list[list[str]]] = []
            self._cur_table: list[list[str]] = []
            self._cur_row: list[str] = []
            self._cur_cell = ""
            self._in_cell = False
            self._depth = 0

        def handle_starttag(self, tag, attrs):
            if tag == "table":
                self._depth += 1
                if self._depth == 1:
                    self._cur_table = []
            elif tag == "tr":
                self._cur_row = []
            elif tag in ("td", "th"):
                self._in_cell = True
                self._cur_cell = ""

        def handle_endtag(self, tag):
            if tag == "table":
                if self._depth == 1 and self._cur_table:
                    self.tables.append(self._cur_table)
                self._depth -= 1
            elif tag == "tr":
                if self._cur_row:
                    self._cur_table.append(self._cur_row[:])
            elif tag in ("td", "th"):
                self._in_cell = False
                self._cur_row.append(self._cur_cell.strip())

        def handle_data(self, data):
            if self._in_cell:
                self._cur_cell += data

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1251", errors="replace")

    p = _P()
    p.feed(text)
    if not p.tables:
        return []
    # Pick the table with the most columns in its header row
    best = max(p.tables, key=lambda t: max((len(r) for r in t), default=0))
    return best


def _rows_from_xml(content: bytes) -> list[list[str]]:
    """Parse MT5 SpreadsheetML XML (Open XML MS Office Excel 2007 export)."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return []

    # SpreadsheetML namespace
    ns = "urn:schemas-microsoft-com:office:spreadsheet"
    rows: list[list[str]] = []

    for row_el in root.iter(f"{{{ns}}}Row"):
        cells = []
        for cell_el in row_el.iter(f"{{{ns}}}Cell"):
            data_el = cell_el.find(f"{{{ns}}}Data")
            cells.append(data_el.text.strip() if data_el is not None and data_el.text else "")
        rows.append(cells)

    return rows


def _get(row: list[str], hmap: dict, key: str) -> str:
    idx = hmap.get(key)
    if idx is None or idx >= len(row):
        return ""
    return row[idx].strip()


def _parse_float(s: str) -> float | None:
    if not s:
        return None
    try:
        return float(s.replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def _parse_deals_format(rows: list[list[str]], hmap: dict, account_id: int) -> list[dict]:
    """
    MT5 Deals export: each row = one deal (buy/sell + in/out).
    Pairs in+out deals for same symbol FIFO to build complete trades.
    """
    from ..models import TradeDirection, TradeStatus

    # open_stack[symbol] = list of open deal rows (waiting for close)
    open_stack: dict[str, list] = {}
    trades = []

    for row in rows:
        direction_raw = _get(row, hmap, "direction").lower()
        symbol = _get(row, hmap, "symbol")
        if not symbol:
            continue

        if direction_raw == "in" or direction_raw == "вход":
            open_stack.setdefault(symbol, []).append(row)
        elif direction_raw == "out" or direction_raw == "выход":
            opens = open_stack.get(symbol)
            if not opens:
                continue  # no matching open
            open_row = opens.pop(0)  # FIFO

            type_raw = _get(open_row, hmap, "type").lower()
            dir_val = "buy" if ("buy" in type_raw or "покуп" in type_raw) else "sell"

            open_time = _parse_mt5_date(_get(open_row, hmap, "time"))
            close_time = _parse_mt5_date(_get(row, hmap, "time"))
            open_price = _parse_float(_get(open_row, hmap, "price"))
            close_price = _parse_float(_get(row, hmap, "price"))
            volume = _parse_float(_get(open_row, hmap, "volume"))
            commission = (_parse_float(_get(open_row, hmap, "commission")) or 0) + \
                         (_parse_float(_get(row, hmap, "commission")) or 0)
            swap = _parse_float(_get(row, hmap, "swap")) or 0
            profit = _parse_float(_get(row, hmap, "profit"))

            # Use open deal ID as mt5_ticket (position_id in MT5 == opening deal ticket)
            deal_id_str = _get(open_row, hmap, "deal")
            mt5_ticket = int(deal_id_str) if deal_id_str.isdigit() else None

            trades.append({
                "account_id": account_id,
                "symbol": symbol,
                "direction": TradeDirection(dir_val),
                "status": TradeStatus.closed,
                "entry_price": open_price,
                "exit_price": close_price,
                "lots": volume,
                "profit_loss": profit,
                "commission": commission,
                "swap": swap,
                "open_time": open_time,
                "close_time": close_time,
                "mt5_ticket": mt5_ticket,
            })

    return trades


def _parse_positions_format(rows: list[list[str]], hmap: dict, account_id: int) -> list[dict]:
    """
    MT5 Position history: each row = complete closed trade.
    Columns: Position, Symbol, Type, Volume, Open Price, Open Time, S/L, T/P,
             Close Time, Close Price, Commission, Swap, Profit
    """
    from ..models import TradeDirection, TradeStatus

    trades = []
    for row in rows:
        symbol = _get(row, hmap, "symbol")
        if not symbol:
            continue

        type_raw = _get(row, hmap, "type").lower()
        dir_val = "buy" if ("buy" in type_raw or "покуп" in type_raw) else "sell"

        position_str = _get(row, hmap, "position")
        mt5_ticket = int(position_str) if position_str.isdigit() else None

        sl_val = _parse_float(_get(row, hmap, "sl"))
        tp_val = _parse_float(_get(row, hmap, "tp"))

        trades.append({
            "account_id": account_id,
            "symbol": symbol,
            "direction": TradeDirection(dir_val),
            "status": TradeStatus.closed,
            "entry_price": _parse_float(_get(row, hmap, "open_price")),
            "exit_price": _parse_float(_get(row, hmap, "close_price")),
            "stop_loss": sl_val if sl_val and sl_val != 0 else None,
            "take_profit": tp_val if tp_val and tp_val != 0 else None,
            "lots": _parse_float(_get(row, hmap, "volume")),
            "profit_loss": _parse_float(_get(row, hmap, "profit")),
            "commission": _parse_float(_get(row, hmap, "commission")) or 0,
            "swap": _parse_float(_get(row, hmap, "swap")) or 0,
            "open_time": _parse_mt5_date(_get(row, hmap, "open_time")),
            "close_time": _parse_mt5_date(_get(row, hmap, "close_time")),
            "mt5_ticket": mt5_ticket,
        })

    return trades


@router.post("/import-csv")
async def import_csv(
    account_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Импорт сделок из MT5 — xlsx отчёт, HTML или XML."""
    _check_account(account_id, user, db)

    content = await file.read()
    fname = (file.filename or "").lower()

    # xlsx — direct parser (multi-section structure)
    if fname.endswith(".xlsx") or fname.endswith(".xls"):
        trades = _parse_xlsx_mt5(content, account_id)
        if not trades:
            raise HTTPException(status_code=400, detail="Не найдено сделок в файле")
        from ..db_utils import upsert, count_existing
        from ..models import Trade as TradeModel
        with_ticket = [t for t in trades if t.get("mt5_ticket")]
        without_ticket = [t for t in trades if not t.get("mt5_ticket")]
        inserted = 0
        if with_ticket:
            existing = count_existing(db, TradeModel, TradeModel.mt5_ticket, [t["mt5_ticket"] for t in with_ticket])
            upsert(db, TradeModel, with_ticket, "mt5_ticket",
                   ["exit_price", "close_time", "profit_loss", "commission", "swap", "status"])
            inserted += len(with_ticket) - existing
        for t in without_ticket:
            db.add(TradeModel(**t))
            inserted += 1
        db.commit()
        return {"ok": True, "imported": inserted, "total": len(trades)}

    if fname.endswith(".html") or fname.endswith(".htm") or content.lstrip()[:5].lower() in (b"<html", b"<!doc"):
        all_rows = _rows_from_html(content)
    elif fname.endswith(".xml") or content.lstrip()[:5] == b"<?xml":
        all_rows = _rows_from_xml(content)
    else:
        # CSV / TSV fallback
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1251", errors="replace")
        delimiter = _detect_delimiter(text)
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        all_rows = [r for r in reader if any(c.strip() for c in r)]

    all_rows = [r for r in all_rows if any(c.strip() for c in r)]

    if not all_rows:
        raise HTTPException(status_code=400, detail="Файл пустой")

    # Find header row — skip comment/metadata rows at top
    header_idx = 0
    hmap: dict = {}
    for i, row in enumerate(all_rows):
        hmap = _map_headers(row)
        if len(hmap) >= 3:
            header_idx = i
            break

    if len(hmap) < 3:
        raise HTTPException(status_code=400, detail="Не удалось распознать заголовки. Поддерживаются форматы MT5: HTML отчёт и XML (Excel).")

    data_rows = all_rows[header_idx + 1:]
    data_rows = [r for r in data_rows if any(c.strip() for c in r)]

    is_deals = "deal" in hmap and "direction" in hmap
    if is_deals:
        trades = _parse_deals_format(data_rows, hmap, account_id)
    else:
        trades = _parse_positions_format(data_rows, hmap, account_id)

    if not trades:
        raise HTTPException(status_code=400, detail="Не найдено сделок в файле")

    from ..db_utils import upsert, insert_ignore
    from ..models import Trade as TradeModel

    # Separate trades with and without mt5_ticket
    with_ticket = [t for t in trades if t.get("mt5_ticket")]
    without_ticket = [t for t in trades if not t.get("mt5_ticket")]

    inserted = 0
    if with_ticket:
        from ..db_utils import count_existing
        existing = count_existing(db, TradeModel, TradeModel.mt5_ticket, [t["mt5_ticket"] for t in with_ticket])
        upsert(db, TradeModel, with_ticket, "mt5_ticket",
               ["exit_price", "close_time", "profit_loss", "commission", "swap", "status"])
        inserted += len(with_ticket) - existing

    for t in without_ticket:
        obj = TradeModel(**t)
        db.add(obj)
        inserted += 1

    db.commit()
    return {"ok": True, "imported": inserted, "total": len(trades)}


# ── Trade Images ───────────────────────────────────────────────────────────────

def _get_trade_for_user(trade_id: int, user: User, db: Session) -> Trade:
    user_account_ids = [a.id for a in db.query(Account.id).filter(Account.user_id == user.id).all()]
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.account_id.in_(user_account_ids)).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found")
    return trade


@router.post("/{trade_id}/images", response_model=List[TradeImageOut])
async def upload_trade_images(
    trade_id: int,
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _get_trade_for_user(trade_id, user, db)

    from ..config import settings
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    saved = []
    for file in files:
        if not file.content_type or not file.content_type.startswith("image/"):
            raise HTTPException(status_code=400, detail=f"Only images allowed, got {file.content_type}")
        data = await file.read()
        if len(data) > max_bytes:
            raise HTTPException(status_code=400, detail=f"File too large (max {settings.MAX_UPLOAD_SIZE_MB}MB)")
        ext = Path(file.filename or "img").suffix.lower()
        if ext not in {".jpg", ".jpeg", ".png", ".gif", ".webp"}:
            ext = ".jpg"
        filename = f"{trade_id}_{uuid.uuid4().hex}{ext}"
        dest = UPLOADS_DIR / filename
        dest.write_bytes(data)
        img = TradeImage(trade_id=trade_id, file_path=filename)
        db.add(img)
        db.flush()
        saved.append(img)

    db.commit()
    for img in saved:
        db.refresh(img)
    return saved


@router.delete("/{trade_id}/images/{image_id}", status_code=204)
def delete_trade_image(
    trade_id: int,
    image_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _get_trade_for_user(trade_id, user, db)
    img = db.query(TradeImage).filter(TradeImage.id == image_id, TradeImage.trade_id == trade_id).first()
    if not img:
        raise HTTPException(status_code=404, detail="Image not found")
    file_path = UPLOADS_DIR / img.file_path
    if file_path.exists():
        file_path.unlink()
    db.delete(img)
    db.commit()
