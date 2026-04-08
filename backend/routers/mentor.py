import secrets
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User, MentorLink, MentorConnection, Subscription
from ..schemas import MentorLinkOut, MentorLinkGenerated, MentorConnectRequest, MentorStudentOut
from ..auth import get_current_user, hash_password, verify_password, check_not_demo

router = APIRouter(prefix="/mentor", tags=["mentor"])


@router.post("/generate-link", response_model=MentorLinkGenerated)
def generate_link(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    check_not_demo(user)
    # Delete existing link
    db.query(MentorLink).filter(MentorLink.user_id == user.id).delete()
    db.flush()

    token = secrets.token_urlsafe(12)
    password = secrets.token_urlsafe(6)
    link = MentorLink(
        user_id=user.id,
        token=token,
        hashed_password=hash_password(password),
    )
    db.add(link)
    db.commit()
    return MentorLinkGenerated(token=token, password=password)


@router.get("/my-link")
def get_my_link(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    link = db.query(MentorLink).filter(MentorLink.user_id == user.id).first()
    if not link:
        return {"link": None, "connected_mentors": []}

    mentors = (
        db.query(MentorConnection, User)
        .join(User, User.id == MentorConnection.mentor_user_id)
        .filter(MentorConnection.student_user_id == user.id)
        .all()
    )
    return {
        "link": {
            "token": link.token,
            "is_active": link.is_active,
            "created_at": link.created_at.isoformat() if link.created_at else None,
        },
        "connected_mentors": [
            {"mentor_user_id": conn.mentor_user_id, "username": u.username, "connected_at": conn.connected_at.isoformat() if conn.connected_at else None}
            for conn, u in mentors
        ],
    }


@router.delete("/my-link", status_code=204)
def revoke_link(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    check_not_demo(user)
    db.query(MentorConnection).filter(MentorConnection.student_user_id == user.id).delete()
    link = db.query(MentorLink).filter(MentorLink.user_id == user.id).first()
    if link:
        link.is_active = False
    db.commit()


@router.post("/connect")
def connect_as_mentor(body: MentorConnectRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    check_not_demo(user)
    link = db.query(MentorLink).filter(MentorLink.token == body.token, MentorLink.is_active == True).first()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found or inactive")

    if not verify_password(body.password, link.hashed_password):
        raise HTTPException(status_code=401, detail="Wrong password")

    if link.user_id == user.id:
        raise HTTPException(status_code=400, detail="Cannot connect to yourself")

    # Check max 2 mentors
    mentor_count = db.query(MentorConnection).filter(MentorConnection.student_user_id == link.user_id).count()
    if mentor_count >= 2:
        raise HTTPException(status_code=400, detail="Student already has 2 mentors")

    # Check duplicate
    existing = db.query(MentorConnection).filter(
        MentorConnection.mentor_user_id == user.id,
        MentorConnection.student_user_id == link.user_id,
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Already connected")

    conn = MentorConnection(mentor_user_id=user.id, student_user_id=link.user_id)
    db.add(conn)
    db.commit()
    student = db.query(User).filter(User.id == link.user_id).first()
    return {"ok": True, "student_username": student.username if student else "unknown"}


@router.get("/students", response_model=list[MentorStudentOut])
def get_students(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    connections = (
        db.query(MentorConnection, User)
        .join(User, User.id == MentorConnection.student_user_id)
        .filter(MentorConnection.mentor_user_id == user.id)
        .all()
    )
    results = []
    for conn, student in connections:
        sub = db.query(Subscription).filter(Subscription.user_id == student.id).first()
        results.append(MentorStudentOut(
            student_user_id=student.id,
            username=student.username,
            connected_at=conn.connected_at,
            plan=sub.plan if sub else "free",
        ))
    return results


@router.delete("/students/{student_id}", status_code=204)
def disconnect_student(student_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    deleted = db.query(MentorConnection).filter(
        MentorConnection.mentor_user_id == user.id,
        MentorConnection.student_user_id == student_id,
    ).delete()
    if not deleted:
        raise HTTPException(status_code=404, detail="Connection not found")
    db.commit()
