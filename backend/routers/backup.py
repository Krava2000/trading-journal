import io
import json
import zipfile
import shutil
import logging
from pathlib import Path
from datetime import datetime, timezone, date
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import (
    Account, Trade, Tag, TradeTag, Confluence, TradeConfluence,
    TradeImage, DailyNote, Rule, TradeRuleCheck, Goal, User,
)
from ..auth import get_current_user, check_not_demo
from ..plan_utils import enforce_import_limits, MAX_IMAGES_PER_TRADE
from ..rate_limit import backup_import_limiter, enforce_rate_limit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/backup", tags=["backup"])

UPLOADS_DIR = Path(__file__).parent.parent / "uploads"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _json_serial(obj):
    """JSON serializer for objects not serializable by default json code."""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError(f"Type {type(obj)} not serializable")


def model_to_dict(obj, exclude=None):
    exclude = exclude or set()
    data = {}
    for c in obj.__table__.columns:
        if c.name in exclude:
            continue
        val = getattr(obj, c.name)
        if isinstance(val, (datetime, date)):
            val = val.isoformat()
        elif hasattr(val, "value"):
            # Handle enums
            val = val.value
        data[c.name] = val
    return data


def _parse_dt(val):
    """Parse an ISO datetime string back to a datetime, or return None."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val
    try:
        return datetime.fromisoformat(val)
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# EXPORT
# ---------------------------------------------------------------------------

@router.get("/export")
def export_backup(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user_id = current_user.id

    # Collect all user data
    accounts = db.query(Account).filter(Account.user_id == user_id).all()
    account_ids = [a.id for a in accounts]

    trades = (
        db.query(Trade)
        .filter(Trade.account_id.in_(account_ids))
        .all() if account_ids else []
    )
    trade_ids = [t.id for t in trades]

    tags = db.query(Tag).filter(Tag.user_id == user_id).all()
    tag_ids = [t.id for t in tags]

    trade_tags = (
        db.query(TradeTag)
        .filter(TradeTag.trade_id.in_(trade_ids))
        .all() if trade_ids else []
    )

    confluences = db.query(Confluence).filter(Confluence.user_id == user_id).all()

    trade_confluences = (
        db.query(TradeConfluence)
        .filter(TradeConfluence.trade_id.in_(trade_ids))
        .all() if trade_ids else []
    )

    rules = db.query(Rule).filter(Rule.user_id == user_id).all()

    trade_rule_checks = (
        db.query(TradeRuleCheck)
        .filter(TradeRuleCheck.trade_id.in_(trade_ids))
        .all() if trade_ids else []
    )

    goals = db.query(Goal).filter(Goal.user_id == user_id).all()

    daily_notes = db.query(DailyNote).filter(DailyNote.user_id == user_id).all()

    trade_images = (
        db.query(TradeImage)
        .filter(TradeImage.trade_id.in_(trade_ids))
        .all() if trade_ids else []
    )

    # Build JSON payload
    exclude_account = {"mt5_password", "bybit_api_key", "bybit_api_secret", "user_id"}
    data = {
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "accounts": [model_to_dict(a, exclude=exclude_account) for a in accounts],
        "trades": [model_to_dict(t) for t in trades],
        "tags": [model_to_dict(t, exclude={"user_id"}) for t in tags],
        "trade_tags": [{"trade_id": tt.trade_id, "tag_id": tt.tag_id} for tt in trade_tags],
        "confluences": [model_to_dict(c, exclude={"user_id"}) for c in confluences],
        "trade_confluences": [
            {"trade_id": tc.trade_id, "confluence_id": tc.confluence_id}
            for tc in trade_confluences
        ],
        "rules": [model_to_dict(r, exclude={"user_id"}) for r in rules],
        "trade_rule_checks": [
            {"trade_id": trc.trade_id, "rule_id": trc.rule_id, "followed": trc.followed}
            for trc in trade_rule_checks
        ],
        "goals": [model_to_dict(g, exclude={"user_id"}) for g in goals],
        "daily_notes": [model_to_dict(dn, exclude={"user_id"}) for dn in daily_notes],
        "trade_images": [model_to_dict(ti) for ti in trade_images],
    }

    # Create ZIP in memory
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("data.json", json.dumps(data, default=_json_serial, ensure_ascii=False, indent=2))

        # Add trade image files
        for img in trade_images:
            # file_path in DB might be "1_abc.png" or "uploads/1_abc.png"
            raw = img.file_path.lstrip("/")
            # Try multiple locations
            candidates = [
                UPLOADS_DIR / raw,
                UPLOADS_DIR / Path(raw).name,
                UPLOADS_DIR.parent / raw,
            ]
            for file_path in candidates:
                if file_path.exists():
                    zf.write(str(file_path), f"uploads/{raw}")
                    break

        # Add journal images
        journal_dir = UPLOADS_DIR / "journal"
        if journal_dir.exists():
            for f in journal_dir.iterdir():
                if f.is_file():
                    zf.write(str(f), f"uploads/journal/{f.name}")

    buf.seek(0)
    filename = f"trading_journal_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ---------------------------------------------------------------------------
# IMPORT
# ---------------------------------------------------------------------------

@router.post("/import")
async def import_backup(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    check_not_demo(current_user)
    enforce_rate_limit(backup_import_limiter, current_user.id)
    user_id = current_user.id

    if not file.filename or not file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only ZIP files are accepted")

    # Limit upload size to 100MB to prevent OOM / zip bombs
    MAX_BACKUP_SIZE = 100 * 1024 * 1024
    contents = await file.read(MAX_BACKUP_SIZE + 1)
    if len(contents) > MAX_BACKUP_SIZE:
        raise HTTPException(status_code=400, detail="Backup file too large (max 100MB)")
    try:
        zf = zipfile.ZipFile(io.BytesIO(contents))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Invalid ZIP file")

    if "data.json" not in zf.namelist():
        raise HTTPException(status_code=400, detail="ZIP must contain data.json")

    try:
        data = json.loads(zf.read("data.json"))
    except (json.JSONDecodeError, KeyError) as e:
        raise HTTPException(status_code=400, detail=f"Invalid data.json: {e}")

    summary = {
        "accounts": 0, "trades": 0, "tags": 0, "confluences": 0,
        "rules": 0, "trade_tags": 0, "trade_confluences": 0,
        "trade_rule_checks": 0, "goals": 0, "daily_notes": 0,
        "images": 0,
    }

    # ID mappings: old_id -> new_id
    account_map = {}
    tag_map = {}
    confluence_map = {}
    rule_map = {}
    trade_map = {}

    try:
        # 1. Accounts (skip duplicates by name)
        existing_accounts = {
            a.name: a.id
            for a in db.query(Account).filter(Account.user_id == user_id).all()
        }
        for acc_data in data.get("accounts", []):
            old_id = acc_data.pop("id", None)
            acc_data.pop("user_id", None)
            acc_data.pop("created_at", None)
            # Legacy backups predate the per-account timezone field — default
            # to UTC so the resulting account looks identical to a pre-feature one.
            if not acc_data.get("timezone"):
                acc_data["timezone"] = "UTC"
            name = acc_data.get("name", "")
            if name in existing_accounts:
                if old_id is not None:
                    account_map[old_id] = existing_accounts[name]
                continue
            account = Account(user_id=user_id, **acc_data)
            db.add(account)
            db.flush()
            if old_id is not None:
                account_map[old_id] = account.id
            existing_accounts[name] = account.id
            summary["accounts"] += 1

        # 2. Tags (skip duplicates by name)
        existing_tags = {
            t.name: t.id
            for t in db.query(Tag).filter(Tag.user_id == user_id).all()
        }
        for tag_data in data.get("tags", []):
            old_id = tag_data.pop("id", None)
            tag_data.pop("user_id", None)
            tag_data.pop("created_at", None)
            name = tag_data.get("name", "")
            if name in existing_tags:
                if old_id is not None:
                    tag_map[old_id] = existing_tags[name]
                continue
            tag = Tag(user_id=user_id, **tag_data)
            db.add(tag)
            db.flush()
            if old_id is not None:
                tag_map[old_id] = tag.id
            existing_tags[name] = tag.id
            summary["tags"] += 1

        # 3. Confluences (skip duplicates by name)
        existing_confluences = {
            c.name: c.id
            for c in db.query(Confluence).filter(Confluence.user_id == user_id).all()
        }
        for conf_data in data.get("confluences", []):
            old_id = conf_data.pop("id", None)
            conf_data.pop("user_id", None)
            conf_data.pop("created_at", None)
            name = conf_data.get("name", "")
            if name in existing_confluences:
                if old_id is not None:
                    confluence_map[old_id] = existing_confluences[name]
                continue
            conf = Confluence(user_id=user_id, **conf_data)
            db.add(conf)
            db.flush()
            if old_id is not None:
                confluence_map[old_id] = conf.id
            existing_confluences[name] = conf.id
            summary["confluences"] += 1

        # 4. Rules (skip duplicates by name)
        existing_rules = {
            r.name: r.id
            for r in db.query(Rule).filter(Rule.user_id == user_id).all()
        }
        for rule_data in data.get("rules", []):
            old_id = rule_data.pop("id", None)
            rule_data.pop("user_id", None)
            rule_data.pop("created_at", None)
            name = rule_data.get("name", "")
            if name in existing_rules:
                if old_id is not None:
                    rule_map[old_id] = existing_rules[name]
                continue
            rule = Rule(user_id=user_id, **rule_data)
            db.add(rule)
            db.flush()
            if old_id is not None:
                rule_map[old_id] = rule.id
            existing_rules[name] = rule.id
            summary["rules"] += 1

        # 5. Trades
        # Apply the same per-import cap + free-plan trade cap as CSV imports
        # so a 100 MB backup ZIP can't bypass the protections by carrying a
        # JSON-encoded million-row trades array.
        enforce_import_limits(db, user_id, len(data.get("trades", [])))
        for trade_data in data.get("trades", []):
            old_id = trade_data.pop("id", None)
            old_account_id = trade_data.pop("account_id", None)
            trade_data.pop("created_at", None)
            trade_data.pop("updated_at", None)

            new_account_id = account_map.get(old_account_id)
            if new_account_id is None:
                continue  # skip trades with unmapped accounts

            # Parse datetime fields
            for dt_field in ("open_time", "close_time"):
                trade_data[dt_field] = _parse_dt(trade_data.get(dt_field))

            # Skip trades that already exist for THIS user's accounts.
            # Uniqueness is now scoped per user, so there is no need to null
            # out IDs that collide with other users — such collisions no
            # longer happen at the DB level.
            user_account_ids = list(account_map.values())
            mt5_ticket = trade_data.get("mt5_ticket")
            if mt5_ticket is not None:
                existing = db.query(Trade).filter(
                    Trade.mt5_ticket == mt5_ticket,
                    Trade.account_id.in_(user_account_ids),
                ).first()
                if existing:
                    if old_id is not None:
                        trade_map[old_id] = existing.id
                    continue

            bybit_order_id = trade_data.get("bybit_order_id")
            if bybit_order_id is not None:
                existing = db.query(Trade).filter(
                    Trade.bybit_order_id == bybit_order_id,
                    Trade.account_id.in_(user_account_ids),
                ).first()
                if existing:
                    if old_id is not None:
                        trade_map[old_id] = existing.id
                    continue

            # Skip trades that match by symbol + open_time + entry_price + lots (manual duplicates)
            open_time = trade_data.get("open_time")
            if open_time:
                dup = db.query(Trade).filter(
                    Trade.account_id == new_account_id,
                    Trade.symbol == trade_data.get("symbol"),
                    Trade.open_time == open_time,
                    Trade.entry_price == trade_data.get("entry_price"),
                    Trade.lots == trade_data.get("lots"),
                ).first()
                if dup:
                    if old_id is not None:
                        trade_map[old_id] = dup.id
                    continue

            # Filter to only valid Trade columns
            valid_cols = {c.name for c in Trade.__table__.columns} - {"id", "account_id", "user_id", "created_at", "updated_at"}
            trade_data = {k: v for k, v in trade_data.items() if k in valid_cols}
            trade = Trade(account_id=new_account_id, user_id=user_id, **trade_data)
            db.add(trade)
            db.flush()
            if old_id is not None:
                trade_map[old_id] = trade.id
            summary["trades"] += 1

        db.flush()  # Ensure all trades are visible for association queries

        # Build sets of existing associations for fast lookup
        existing_tt = set(
            (r.trade_id, r.tag_id)
            for r in db.query(TradeTag).filter(TradeTag.trade_id.in_(list(trade_map.values()))).all()
        ) if trade_map else set()
        existing_tc = set(
            (r.trade_id, r.confluence_id)
            for r in db.query(TradeConfluence).filter(TradeConfluence.trade_id.in_(list(trade_map.values()))).all()
        ) if trade_map else set()
        existing_trc = set(
            (r.trade_id, r.rule_id)
            for r in db.query(TradeRuleCheck).filter(TradeRuleCheck.trade_id.in_(list(trade_map.values()))).all()
        ) if trade_map else set()

        # 6. TradeTag associations (skip duplicates)
        for tt_data in data.get("trade_tags", []):
            new_trade_id = trade_map.get(tt_data["trade_id"])
            new_tag_id = tag_map.get(tt_data["tag_id"])
            if new_trade_id and new_tag_id:
                key = (new_trade_id, new_tag_id)
                if key not in existing_tt:
                    db.add(TradeTag(trade_id=new_trade_id, tag_id=new_tag_id))
                    existing_tt.add(key)
                    summary["trade_tags"] += 1

        # 7. TradeConfluence associations (skip duplicates)
        for tc_data in data.get("trade_confluences", []):
            new_trade_id = trade_map.get(tc_data["trade_id"])
            new_conf_id = confluence_map.get(tc_data["confluence_id"])
            if new_trade_id and new_conf_id:
                key = (new_trade_id, new_conf_id)
                if key not in existing_tc:
                    db.add(TradeConfluence(trade_id=new_trade_id, confluence_id=new_conf_id))
                    existing_tc.add(key)
                    summary["trade_confluences"] += 1

        # 8. TradeRuleCheck associations (skip duplicates)
        for trc_data in data.get("trade_rule_checks", []):
            new_trade_id = trade_map.get(trc_data["trade_id"])
            new_rule_id = rule_map.get(trc_data["rule_id"])
            if new_trade_id and new_rule_id:
                key = (new_trade_id, new_rule_id)
                if key not in existing_trc:
                    db.add(TradeRuleCheck(trade_id=new_trade_id, rule_id=new_rule_id, followed=trc_data.get("followed", True)))
                    existing_trc.add(key)
                    summary["trade_rule_checks"] += 1

        # 9. Goals (skip duplicates by title + period)
        existing_goals = {
            (g.title, g.period)
            for g in db.query(Goal).filter(Goal.user_id == user_id).all()
        }
        for goal_data in data.get("goals", []):
            goal_data.pop("id", None)
            goal_data.pop("user_id", None)
            goal_data.pop("created_at", None)
            old_account_id = goal_data.pop("account_id", None)
            key = (goal_data.get("title"), goal_data.get("period"))
            if key in existing_goals:
                continue
            new_account_id = account_map.get(old_account_id) if old_account_id else None
            goal = Goal(user_id=user_id, account_id=new_account_id, **goal_data)
            db.add(goal)
            existing_goals.add(key)
            summary["goals"] += 1

        # 10. DailyNotes (skip duplicates by date)
        existing_dates = {
            dn.date
            for dn in db.query(DailyNote).filter(DailyNote.user_id == user_id).all()
        }
        for dn_data in data.get("daily_notes", []):
            dn_data.pop("id", None)
            dn_data.pop("user_id", None)
            dn_data.pop("created_at", None)
            dn_data.pop("updated_at", None)
            note_date = dn_data.get("date")
            if note_date in existing_dates:
                continue
            dn = DailyNote(user_id=user_id, **dn_data)
            db.add(dn)
            existing_dates.add(note_date)
            summary["daily_notes"] += 1

        db.flush()

        # 11. Restore image files and update TradeImage records (skip duplicates)
        # Per-trade image counts so a crafted backup can't attach unlimited
        # images to one trade (mirrors the upload-endpoint cap). Seeded from the
        # DB on first sight of a trade, then tracked in-memory as we add.
        images_per_trade: dict[int, int] = {}
        for img_data in data.get("trade_images", []):
            old_trade_id = img_data.get("trade_id")
            new_trade_id = trade_map.get(old_trade_id)
            if new_trade_id is None:
                continue

            old_file_path = img_data.get("file_path", "")
            caption = img_data.get("caption")

            # Skip if this image already exists for this trade
            exists = db.query(TradeImage).filter(
                TradeImage.trade_id == new_trade_id,
                TradeImage.file_path == old_file_path,
            ).first()
            if exists:
                continue

            # Enforce the per-trade image cap (disk-fill guard).
            count = images_per_trade.get(new_trade_id)
            if count is None:
                count = db.query(TradeImage).filter(TradeImage.trade_id == new_trade_id).count()
            if count >= MAX_IMAGES_PER_TRADE:
                continue

            # Try to extract the file from the ZIP
            safe_name = Path(old_file_path).name  # strip directory components to prevent path traversal
            zip_path = "uploads/" + old_file_path.lstrip("/")
            file_restored = False
            if zip_path in zf.namelist():
                dest = UPLOADS_DIR / safe_name
                dest.parent.mkdir(parents=True, exist_ok=True)
                # Verify resolved path stays within UPLOADS_DIR
                if dest.resolve().is_relative_to(UPLOADS_DIR.resolve()):
                    with zf.open(zip_path) as src, open(str(dest), "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    file_restored = True
                else:
                    logger.warning("Path traversal attempt blocked: %s", old_file_path)

            trade_image = TradeImage(
                trade_id=new_trade_id,
                file_path=old_file_path,
                caption=caption,
            )
            db.add(trade_image)
            images_per_trade[new_trade_id] = count + 1
            if file_restored:
                summary["images"] += 1

        # Restore journal images from ZIP
        journal_prefix = "uploads/journal/"
        for name in zf.namelist():
            if name.startswith(journal_prefix) and not name.endswith("/"):
                dest = UPLOADS_DIR / "journal" / Path(name).name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(name) as src, open(str(dest), "wb") as dst:
                    shutil.copyfileobj(src, dst)

        db.commit()

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.exception("Backup import failed")
        raise HTTPException(status_code=500, detail=f"Import failed: {str(e)}")
    finally:
        zf.close()

    return summary
