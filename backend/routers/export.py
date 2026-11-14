"""Full personal-data export — the service shuts down on 2026-11-30.

``GET /api/export/all`` returns one ZIP with everything the signed-in user owns:
profile + subscription, accounts (no passwords / API keys / OAuth tokens),
every trade (CSV for Excel + full JSON) with its tags, setups, rule checks and
screenshots, the journal (JSON + one readable HTML page per day with its
images), rules, setups with checklists, tags, emotions, templates, support
tickets, feature requests, AI history and billing / partner records.

Always the caller's OWN data (``get_current_user``, never the mentor-viewed
student): a mentor's ``student_id`` query param is ignored here on purpose.
"""
from __future__ import annotations

import csv
import enum
import io
import json
import os
import re
import tempfile
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session, selectinload
from starlette.background import BackgroundTask

from ..auth import get_current_user
from ..database import get_db
from ..encryption import EncryptedString
from ..models import (
    Account, AIAnalysis, AIMentorMessage, Confluence, CryptoPayment,
    CustomEmotion, DailyNote, FeatureRequest, ImportTemplate, JournalTemplate,
    PartnerCommission, PartnerPayout, Rule, Subscription, SupportTicket, Tag,
    Trade, TradeConfluence, TradeRuleCheck, TradeSetupCheck, TradeTag, User,
)
from ..rate_limit import data_export_limiter, enforce_rate_limit_key, rate_limit_key

router = APIRouter(prefix="/export", tags=["export"])

UPLOADS_DIR = Path(__file__).parent.parent / "uploads"
JOURNAL_UPLOADS_DIR = UPLOADS_DIR / "journal"

# Never leave the server, whatever the table. EncryptedString columns (MT5
# password, exchange API keys, cTrader tokens) are dropped by type on top.
_ALWAYS_EXCLUDE = {"hashed_password", "user_id"}

# Trade CSV: the columns a spreadsheet user cares about, in reading order.
# Everything else (broker dedup IDs, missed-trade details) is in trades.json.
_CSV_COLUMNS = [
    "id", "account", "symbol", "direction", "status", "open_time_utc", "close_time_utc",
    "entry_price", "exit_price", "stop_loss", "take_profit", "lots",
    "profit_loss", "pnl_currency", "commission", "swap", "profit_loss_pips", "mfe",
    "setup", "setups", "tags", "rules", "emotion", "execution_score", "timeframe",
    "entry_quality", "exit_reason", "market_context", "session", "classification",
    "status_class", "is_missed", "source", "notes", "screenshots",
]

_README = """\
DnevnikTrade — экспорт ваших данных / your data export
=====================================================

Сервис закрывается 30 ноября 2026. Здесь всё, что вы хранили в дневнике.
The service shuts down on 30 November 2026. This is everything you kept in it.

trades.csv              Все сделки — открывается в Excel / Google Таблицах.
                        All trades — opens in Excel / Google Sheets.
trades.json             Все сделки со всеми полями / all trades, every field.
trade_images/           Скриншоты сделок (<id сделки>_<файл>) / trade screenshots.
journal/YYYY-MM-DD.html Дневник, одна страница на день (с картинками).
                        Journal, one page per day (with images).
journal/notes.json      Дневник в JSON / journal as JSON.
journal/templates.json  Шаблоны дневника / journal templates.
accounts.json           Счета — без паролей и API-ключей / accounts, no passwords or API keys.
rules.json, setups.json, tags.json, emotions.json, import_templates.json
                        Правила, сетапы с чек-листами, теги, эмоции, шаблоны импорта.
                        Rules, setups with checklists, tags, emotions, import templates.
support_tickets.json, feature_requests.json, ai/, billing/, partner/
                        Обращения в поддержку, предложения, история AI, платежи.
                        Support tickets, feature requests, AI history, payments.
profile.json            Профиль и подписка / profile and subscription.

Время везде в UTC / all times are UTC.
"""

# Characters that make Excel/LibreOffice treat a cell as a formula.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _value(v):
    if isinstance(v, enum.Enum):
        return v.value
    if isinstance(v, datetime):
        # SQLite hands DateTime(timezone=True) back as naive UTC.
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc).isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return v


def _row(obj, exclude: tuple[str, ...] = ()) -> dict:
    """Every mapped column of ``obj`` minus secrets and ``exclude``."""
    out = {}
    for attr in sa_inspect(type(obj)).column_attrs:
        col = attr.columns[0]
        if attr.key in _ALWAYS_EXCLUDE or attr.key in exclude or isinstance(col.type, EncryptedString):
            continue
        out[attr.key] = _value(getattr(obj, attr.key))
    return out


def _json_bytes(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")


def _csv_cell(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, str) and v.startswith(_FORMULA_PREFIXES):
        return "'" + v  # a note like "=HYPERLINK(...)" stays text in Excel
    return v


def _confined_file(root: Path, rel: str) -> Path | None:
    """``root/rel`` if it is an existing file inside ``root``, else None."""
    try:
        root = root.resolve()
        p = (root / rel).resolve()
    except (OSError, ValueError):
        return None
    if not p.is_relative_to(root) or not p.is_file():
        return None
    return p


def _safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s or "")[:80] or "file"


def _write_trades(zf: zipfile.ZipFile, db: Session, user: User) -> None:
    trades = (
        db.query(Trade)
        .join(Account, Account.id == Trade.account_id)
        .filter(Account.user_id == user.id)  # authoritative owner (Trade.user_id is a copy)
        .options(
            selectinload(Trade.account),
            selectinload(Trade.tags).selectinload(TradeTag.tag),
            selectinload(Trade.confluences).selectinload(TradeConfluence.confluence),
            selectinload(Trade.rule_checks).selectinload(TradeRuleCheck.rule),
            selectinload(Trade.setup_checks).selectinload(TradeSetupCheck.check_item),
            selectinload(Trade.images),
        )
        .order_by(Trade.open_time, Trade.id)
        .all()
    )

    records = []
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(_CSV_COLUMNS)
    for t in trades:
        shots = []
        for img in t.images:
            src = _confined_file(UPLOADS_DIR, img.file_path)
            if src is None:
                continue
            arc = f"trade_images/{t.id}_{_safe_name(Path(img.file_path).name)}"
            zf.write(src, arc, compress_type=zipfile.ZIP_STORED)  # already-compressed images
            shots.append({"file": arc, "caption": img.caption})

        tags = [tt.tag.name for tt in t.tags if tt.tag is not None]
        setups = [tc.confluence.name for tc in t.confluences if tc.confluence is not None]
        rules = [{"rule": rc.rule.name, "followed": rc.followed} for rc in t.rule_checks if rc.rule is not None]
        checks = [
            {"item": sc.check_item.name, "followed": sc.followed}
            for sc in t.setup_checks if sc.check_item is not None
        ]

        rec = _row(t)
        rec.update({
            "account": t.account.name if t.account else None,
            "pnl_currency": t.currency or t.account_currency,
            "tags": tags,
            "setups": setups,
            "rule_checks": rules,
            "setup_checks": checks,
            "screenshots": shots,
        })
        records.append(rec)

        flat = dict(rec)
        flat.update({
            "open_time_utc": rec.get("open_time"),
            "close_time_utc": rec.get("close_time"),
            "tags": "; ".join(tags),
            "setups": "; ".join(setups),
            "rules": "; ".join(f"{r['rule']}: {'yes' if r['followed'] else 'no'}" for r in rules),
            "screenshots": "; ".join(s["file"] for s in shots),
        })
        writer.writerow([_csv_cell(flat.get(c)) for c in _CSV_COLUMNS])

    # utf-8-sig: the BOM makes Excel read Cyrillic notes/symbols correctly.
    zf.writestr("trades.csv", buf.getvalue().encode("utf-8-sig"))
    zf.writestr("trades.json", _json_bytes(records))


def _journal_image_re(user_id: int) -> re.Pattern:
    # Owner-scoped by name: journal images are journal_<owner id>_<uuid>.<ext>
    # (see main._JOURNAL_OWNER_RE) — the trailing "_" keeps 1_ ≠ 11_.
    return re.compile(r"""(src\s*=\s*["'])[^"']*?/uploads/journal/(journal_%d_[0-9A-Za-z]+\.[A-Za-z0-9]+)(["'])""" % user_id)


def _write_journal(zf: zipfile.ZipFile, db: Session, user: User) -> None:
    img_re = _journal_image_re(user.id)
    written: set[str] = set()

    def _pack_images(html: str) -> str:
        """Copy the user's images referenced by ``html`` into the archive and
        point the HTML at the archived copies."""
        def _sub(m: re.Match) -> str:
            name = m.group(2)
            if name not in written:
                src = _confined_file(JOURNAL_UPLOADS_DIR, name)
                if src is None:
                    return m.group(0)  # missing file — leave the original link
                zf.write(src, f"journal/images/{name}", compress_type=zipfile.ZIP_STORED)
                written.add(name)
            return f"{m.group(1)}images/{name}{m.group(3)}"
        return img_re.sub(_sub, html or "")

    notes = db.query(DailyNote).filter(DailyNote.user_id == user.id).order_by(DailyNote.date).all()
    note_records = []
    for n in notes:
        rec = _row(n)
        try:
            rec["tags"] = json.loads(n.tags) if n.tags else []
        except ValueError:
            rec["tags"] = []
        note_records.append(rec)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", n.date or ""):
            mood = f"<p>Mood / настроение: {n.mood}/5</p>" if n.mood else ""
            page = (
                "<!doctype html><html><head><meta charset=\"utf-8\">"
                f"<title>{n.date}</title>"
                "<style>body{font-family:system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;line-height:1.5}"
                "img{max-width:100%;height:auto}</style></head><body>"
                f"<h1>{n.date}</h1>{mood}{_pack_images(n.content)}</body></html>"
            )
            zf.writestr(f"journal/{n.date}.html", page.encode("utf-8"))
    zf.writestr("journal/notes.json", _json_bytes(note_records))

    templates = db.query(JournalTemplate).filter(JournalTemplate.user_id == user.id).order_by(JournalTemplate.id).all()
    for t in templates:
        _pack_images(t.content)  # templates can embed images too
    zf.writestr("journal/templates.json", _json_bytes([_row(t) for t in templates]))


def _build_archive(path: str, db: Session, user: User) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("README.txt", _README.encode("utf-8"))

        sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
        zf.writestr("profile.json", _json_bytes({
            "user": _row(user, exclude=("stripe_customer_id", "referrer_id", "password_changed_at")),
            "subscription": _row(sub) if sub else None,
            "exported_at": datetime.now(timezone.utc).isoformat(),
        }))

        accounts = db.query(Account).filter(Account.user_id == user.id).order_by(Account.id).all()
        zf.writestr("accounts.json", _json_bytes([_row(a) for a in accounts]))

        _write_trades(zf, db, user)
        _write_journal(zf, db, user)

        def _own(model, order=None):
            q = db.query(model).filter(model.user_id == user.id)
            return q.order_by(order if order is not None else model.id).all()

        zf.writestr("tags.json", _json_bytes([_row(t) for t in _own(Tag)]))
        zf.writestr("rules.json", _json_bytes([_row(r) for r in _own(Rule, Rule.order_index)]))
        zf.writestr("emotions.json", _json_bytes([_row(e) for e in _own(CustomEmotion)]))
        zf.writestr("import_templates.json", _json_bytes([_row(t) for t in _own(ImportTemplate)]))
        zf.writestr("setups.json", _json_bytes([
            {**_row(c), "checklist": [_row(i) for i in c.check_items]}
            for c in db.query(Confluence).options(selectinload(Confluence.check_items))
            .filter(Confluence.user_id == user.id).order_by(Confluence.id).all()
        ]))
        zf.writestr("support_tickets.json", _json_bytes([
            {**_row(t, exclude=("user_read_at", "admin_read_at")), "messages": [_row(m) for m in t.messages]}
            for t in db.query(SupportTicket).options(selectinload(SupportTicket.messages))
            .filter(SupportTicket.user_id == user.id).order_by(SupportTicket.id).all()
        ]))
        zf.writestr("feature_requests.json", _json_bytes([_row(f) for f in _own(FeatureRequest)]))

        zf.writestr("ai/analyses.json", _json_bytes([_row(a) for a in _own(AIAnalysis)]))
        zf.writestr("ai/mentor_messages.json", _json_bytes([
            _row(m, exclude=("is_visible",))
            for m in db.query(AIMentorMessage)
            .filter(AIMentorMessage.user_id == user.id, AIMentorMessage.is_visible == True)  # noqa: E712 — hidden = deleted by the user
            .order_by(AIMentorMessage.id).all()
        ]))

        zf.writestr("billing/crypto_payments.json", _json_bytes(
            [_row(p, exclude=("admin_note",)) for p in _own(CryptoPayment)]
        ))

        commissions = (
            db.query(PartnerCommission).filter(PartnerCommission.partner_user_id == user.id)
            .order_by(PartnerCommission.id).all()
        )
        payouts = (
            db.query(PartnerPayout).filter(PartnerPayout.partner_user_id == user.id)
            .order_by(PartnerPayout.id).all()
        )
        if commissions or payouts:
            # The referral's user id and Stripe charge id belong to someone else.
            zf.writestr("partner/commissions.json", _json_bytes(
                [_row(c, exclude=("referral_user_id", "stripe_charge_id", "partner_user_id")) for c in commissions]
            ))
            zf.writestr("partner/payouts.json", _json_bytes(
                [_row(p, exclude=("partner_user_id", "admin_note")) for p in payouts]
            ))


def _unlink_quietly(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


@router.get("/all")
def export_all(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Download every piece of the caller's data as one ZIP."""
    enforce_rate_limit_key(data_export_limiter, rate_limit_key(user, request))

    fd, path = tempfile.mkstemp(prefix="dnevnik_export_", suffix=".zip")
    os.close(fd)
    try:
        _build_archive(path, db, user)
    except BaseException:
        _unlink_quietly(path)
        raise

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"dnevnik-trade-{_safe_name(user.username)}-{stamp}.zip",
        headers={"Cache-Control": "no-store"},
        background=BackgroundTask(_unlink_quietly, path),
    )
