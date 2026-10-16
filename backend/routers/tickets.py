import html as html_mod
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, exists, or_
from sqlalchemy.orm import Session
from typing import List

from ..config import settings
from ..database import get_db
from ..email_service import send_email
from ..models import SupportTicket, TicketMessage, User
from ..schemas import TicketCreate, TicketMessageCreate, TicketOut, TicketListItem
from ..auth import get_current_user, check_not_demo
from ..ws_manager import notify_user_sync

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tickets", tags=["tickets"])

MAX_OPEN_PER_CATEGORY = 3


def _send_mail(to: str, subject: str, html_body: str) -> None:
    """Fire-and-forget send via the shared helper (Resend → Gmail fallback).
    Ticket creation shouldn't roll back just because email is down."""
    if not to:
        logger.info("Ticket email skipped — no recipient")
        return
    send_email(to, subject, html_body)


def notify_admin_new_ticket(user: User, ticket: SupportTicket, first_message: str) -> None:
    """Notify the support inbox that a new ticket was opened.

    Recipient falls back from SUPPORT_NOTIFY_EMAIL to CRYPTO_NOTIFY_EMAIL
    so solo operators don't have to set two identical env vars.
    """
    to = settings.SUPPORT_NOTIFY_EMAIL or settings.CRYPTO_NOTIFY_EMAIL
    if not to:
        return
    safe_user = html_mod.escape(user.username or "")
    safe_email = html_mod.escape(user.email or "")
    safe_subject = html_mod.escape(ticket.subject)
    safe_body = html_mod.escape(first_message).replace("\n", "<br>")
    html = f"""
    <div style="font-family:system-ui;max-width:560px;margin:0 auto;padding:24px;color:#222">
      <h2 style="margin:0 0 12px">New support ticket #{ticket.id}</h2>
      <table style="width:100%;border-collapse:collapse;font-size:14px">
        <tr><td style="padding:6px 0;color:#888;width:110px">User</td><td style="padding:6px 0"><strong>@{safe_user}</strong> ({safe_email})</td></tr>
        <tr><td style="padding:6px 0;color:#888">Category</td><td style="padding:6px 0">{html_mod.escape(ticket.category or 'support')}</td></tr>
        <tr><td style="padding:6px 0;color:#888">Subject</td><td style="padding:6px 0">{safe_subject}</td></tr>
      </table>
      <div style="margin-top:16px;padding:12px;background:#f5f5f5;border-radius:8px;font-size:13px">
        {safe_body}
      </div>
      <p style="color:#888;font-size:12px;margin-top:16px">Reply in DnevnikTrade Admin Panel.</p>
    </div>
    """
    _send_mail(to, f"[Support] {ticket.subject}", html)


_REPLY_COPY = {
    "ru": {
        "subject": "Ответ на ваш тикет: {subject}",
        "heading": "Мы ответили на ваш тикет",
        "body": "Здравствуйте! Мы ответили на ваше обращение «<strong>{subject}</strong>». Откройте раздел поддержки, чтобы прочитать ответ и, при необходимости, задать уточняющий вопрос.",
        "cta": "Открыть тикет",
        "footer": "DnevnikTrade Support",
    },
    "en": {
        "subject": "Reply to your ticket: {subject}",
        "heading": "We've replied to your ticket",
        "body": "Hi! We've replied to your request about «<strong>{subject}</strong>». Open the support section to read our answer and, if needed, ask a follow-up.",
        "cta": "Open ticket",
        "footer": "DnevnikTrade Support",
    },
}


def notify_user_ticket_reply(user: User, ticket: SupportTicket, app_url: str, lang: str = "ru") -> None:
    """Tell the user that we've answered their ticket. Called from the
    admin `notify-user` button rather than automatically on every reply so
    admins can batch replies without spamming.

    ``lang`` selects the RU or EN template; unknown codes fall back to RU.
    """
    if not user.email:
        return
    copy = _REPLY_COPY.get(lang.lower() if lang else "ru", _REPLY_COPY["ru"])
    safe_subject = html_mod.escape(ticket.subject)
    link = f"{app_url.rstrip('/')}/dashboard/support"
    body_html = copy["body"].format(subject=safe_subject)
    html = f"""
    <div style="font-family:system-ui;max-width:560px;margin:0 auto;padding:24px;color:#222">
      <h2 style="margin:0 0 12px">{copy["heading"]}</h2>
      <p style="font-size:14px;color:#444;line-height:1.55">{body_html}</p>
      <p style="margin-top:18px">
        <a href="{link}" style="display:inline-block;background:#111;color:#fff;text-decoration:none;padding:10px 18px;border-radius:8px;font-weight:600">{copy["cta"]}</a>
      </p>
      <p style="color:#888;font-size:12px;margin-top:16px">{copy["footer"]}</p>
    </div>
    """
    _send_mail(user.email, copy["subject"].format(subject=ticket.subject), html)


def _is_unread(ticket: SupportTicket) -> bool:
    if ticket.status in ("resolved", "closed"):
        return False
    msgs = ticket.messages
    if not msgs:
        return False
    last_admin = None
    for m in reversed(msgs):
        if m.sender == "admin":
            last_admin = m
            break
    if not last_admin:
        return False
    if not ticket.user_read_at:
        return True
    return last_admin.created_at > ticket.user_read_at


def is_admin_unread(ticket: SupportTicket) -> bool:
    """Admin-side twin of _is_unread: a user message newer than the last time
    an admin opened or answered the ticket. Keep in sync with admin_unread_clause."""
    if ticket.status in ("resolved", "closed"):
        return False
    last_user = next((m for m in reversed(ticket.messages) if m.sender == "user"), None)
    if not last_user:
        return False
    if not ticket.admin_read_at:
        return True
    return last_user.created_at > ticket.admin_read_at


def admin_unread_clause():
    """SQL twin of is_admin_unread, for counting without loading every thread."""
    return and_(
        SupportTicket.status.notin_(("resolved", "closed")),
        exists().where(
            TicketMessage.ticket_id == SupportTicket.id,
            TicketMessage.sender == "user",
            or_(
                SupportTicket.admin_read_at.is_(None),
                TicketMessage.created_at > SupportTicket.admin_read_at,
            ),
        ),
    )


def notify_admins_tickets_changed(db: Session) -> None:
    """Push a live refresh of the unread-ticket badge to every admin."""
    for (admin_id,) in db.query(User.id).filter(User.is_admin.is_(True)).all():
        notify_user_sync(admin_id, {"type": "update", "resource": "tickets"})


@router.get("/", response_model=List[TicketListItem])
def list_my_tickets(category: str = "", db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = db.query(SupportTicket).filter(SupportTicket.user_id == user.id)
    if category:
        query = query.filter(SupportTicket.category == category)
    tickets = query.order_by(SupportTicket.created_at.desc()).all()
    result = []
    for t in tickets:
        msgs = t.messages
        result.append(TicketListItem(
            id=t.id,
            user_id=t.user_id,
            subject=t.subject,
            category=t.category or "support",
            status=t.status,
            created_at=t.created_at,
            updated_at=t.updated_at,
            message_count=len(msgs),
            last_message=msgs[-1].body[:100] if msgs else None,
            unread=_is_unread(t),
        ))
    return result


@router.get("/unread-count")
def unread_count(category: str = "", db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = db.query(SupportTicket).filter(SupportTicket.user_id == user.id)
    if category:
        query = query.filter(SupportTicket.category == category)
    tickets = query.all()
    count = sum(1 for t in tickets if _is_unread(t))
    return {"count": count}


@router.post("/", response_model=TicketOut, status_code=201)
def create_ticket(data: TicketCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    cat = data.category or "support"
    # Check open ticket limit per category
    open_count = db.query(SupportTicket).filter(
        SupportTicket.user_id == user.id,
        SupportTicket.category == cat,
        SupportTicket.status.in_(["open", "in_progress"]),
    ).count()
    if open_count >= MAX_OPEN_PER_CATEGORY:
        raise HTTPException(status_code=400, detail=f"Maximum {MAX_OPEN_PER_CATEGORY} open tickets allowed")

    ticket = SupportTicket(user_id=user.id, subject=data.subject, category=cat)
    db.add(ticket)
    db.flush()

    msg = TicketMessage(
        ticket_id=ticket.id,
        sender="user",
        sender_name=user.username,
        body=data.message,
    )
    db.add(msg)
    db.commit()
    db.refresh(ticket)

    # Email the support inbox so new tickets don't sit unseen. Runs after
    # commit so a mail failure never rolls back the ticket.
    try:
        notify_admin_new_ticket(user, ticket, data.message)
    except Exception as e:
        logger.warning("notify_admin_new_ticket failed: %s", e)
    notify_admins_tickets_changed(db)

    return ticket


@router.get("/{ticket_id}", response_model=TicketOut)
def get_ticket(ticket_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ticket = db.query(SupportTicket).filter(
        SupportTicket.id == ticket_id,
        SupportTicket.user_id == user.id,
    ).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    ticket.user_read_at = datetime.now(timezone.utc)
    db.commit()
    return ticket


@router.post("/{ticket_id}/messages", response_model=TicketOut)
def add_message(ticket_id: int, data: TicketMessageCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    ticket = db.query(SupportTicket).filter(
        SupportTicket.id == ticket_id,
        SupportTicket.user_id == user.id,
    ).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    if ticket.status == "closed":
        raise HTTPException(status_code=400, detail="Ticket is closed")

    msg = TicketMessage(
        ticket_id=ticket.id,
        sender="user",
        sender_name=user.username,
        body=data.body,
    )
    db.add(msg)
    ticket.user_read_at = datetime.now(timezone.utc)
    if ticket.status == "resolved":
        ticket.status = "open"
    db.commit()
    db.refresh(ticket)
    notify_admins_tickets_changed(db)
    return ticket


@router.delete("/{ticket_id}", status_code=204)
def delete_ticket(ticket_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    ticket = db.query(SupportTicket).filter(
        SupportTicket.id == ticket_id,
        SupportTicket.user_id == user.id,
    ).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    db.delete(ticket)
    db.commit()
    notify_admins_tickets_changed(db)
