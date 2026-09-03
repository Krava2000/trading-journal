from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import or_
from typing import List
from ..database import get_db
from ..models import Tag, User
from ..schemas import TagOut
from ..auth import get_current_user, check_not_demo
from pydantic import BaseModel, Field

class TagCreate(BaseModel):
    name: str = Field(max_length=100)
    color: str = Field("#3B82F6", max_length=32)

router = APIRouter(prefix="/tags", tags=["tags"])

@router.get("/", response_model=List[TagOut])
def get_tags(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # User's tags + legacy global tags (user_id is NULL)
    return db.query(Tag).filter(or_(Tag.user_id == user.id, Tag.user_id.is_(None))).all()

@router.post("/", response_model=TagOut, status_code=201)
def create_tag(data: TagCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    if db.query(Tag).filter(Tag.name == data.name, or_(Tag.user_id == user.id, Tag.user_id.is_(None))).first():
        raise HTTPException(status_code=400, detail="Tag already exists")
    tag = Tag(name=data.name, color=data.color, user_id=user.id)
    db.add(tag)
    db.commit()
    db.refresh(tag)
    return tag

@router.delete("/{tag_id}", status_code=204)
def delete_tag(tag_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    # Own tags only. Legacy global tags (user_id IS NULL) are visible to everyone,
    # so letting any user delete them would remove them for everyone.
    tag = db.query(Tag).filter(Tag.id == tag_id, Tag.user_id == user.id).first()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")
    db.delete(tag)
    db.commit()
