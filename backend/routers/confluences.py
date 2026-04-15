from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List
from ..database import get_db
from ..models import Confluence, User
from ..schemas import ConfluenceCreate, ConfluenceUpdate, ConfluenceOut
from ..auth import get_current_user, get_effective_user, check_not_demo

router = APIRouter(prefix="/confluences", tags=["confluences"])


@router.get("/", response_model=List[ConfluenceOut])
def get_confluences(db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    return db.query(Confluence).filter(Confluence.user_id == user.id).order_by(Confluence.name).all()


@router.post("/", response_model=ConfluenceOut, status_code=201)
def create_confluence(data: ConfluenceCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    confluence = Confluence(**data.model_dump(), user_id=user.id)
    db.add(confluence)
    db.commit()
    db.refresh(confluence)
    return confluence


@router.patch("/{confluence_id}", response_model=ConfluenceOut)
def update_confluence(confluence_id: int, data: ConfluenceUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    confluence = db.query(Confluence).filter(Confluence.id == confluence_id, Confluence.user_id == user.id).first()
    if not confluence:
        raise HTTPException(status_code=404, detail="Confluence not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(confluence, field, value)
    db.commit()
    db.refresh(confluence)
    return confluence


@router.delete("/{confluence_id}", status_code=204)
def delete_confluence(confluence_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    confluence = db.query(Confluence).filter(Confluence.id == confluence_id, Confluence.user_id == user.id).first()
    if not confluence:
        raise HTTPException(status_code=404, detail="Confluence not found")
    db.delete(confluence)
    db.commit()
