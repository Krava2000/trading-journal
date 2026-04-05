from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from ..database import get_db
from ..models import SupportTicket, TicketMessage, User
from ..schemas import TicketCreate, TicketMessageCreate, TicketOut, TicketListItem
from ..auth import get_current_user

router = APIRouter(prefix="/tickets", tags=["tickets"])


def _is_unread(ticket: SupportTicket) -> bool:
    """Ticket is unread if it's not closed AND has admin messages after user_read_at."""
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


@router.get("/", response_model=List[TicketListItem])
def list_my_tickets(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    tickets = (
        db.query(SupportTicket)
        .filter(SupportTicket.user_id == user.id)
        .order_by(SupportTicket.created_at.desc())
        .all()
    )
    result = []
    for t in tickets:
        msgs = t.messages
        result.append(TicketListItem(
            id=t.id,
            user_id=t.user_id,
            subject=t.subject,
            status=t.status,
            created_at=t.created_at,
            updated_at=t.updated_at,
            message_count=len(msgs),
            last_message=msgs[-1].body[:100] if msgs else None,
            unread=_is_unread(t),
        ))
    return result


@router.get("/unread-count")
def unread_count(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    tickets = db.query(SupportTicket).filter(SupportTicket.user_id == user.id).all()
    count = sum(1 for t in tickets if _is_unread(t))
    return {"count": count}


@router.post("/", response_model=TicketOut, status_code=201)
def create_ticket(data: TicketCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ticket = SupportTicket(user_id=user.id, subject=data.subject)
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
    return ticket


@router.get("/{ticket_id}", response_model=TicketOut)
def get_ticket(ticket_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ticket = db.query(SupportTicket).filter(
        SupportTicket.id == ticket_id,
        SupportTicket.user_id == user.id,
    ).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    # Mark as read
    ticket.user_read_at = datetime.now(timezone.utc)
    db.commit()
    return ticket


@router.post("/{ticket_id}/messages", response_model=TicketOut)
def add_message(ticket_id: int, data: TicketMessageCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ticket = db.query(SupportTicket).filter(
        SupportTicket.id == ticket_id,
        SupportTicket.user_id == user.id,
    ).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    if ticket.status in ("resolved", "closed"):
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
    return ticket
