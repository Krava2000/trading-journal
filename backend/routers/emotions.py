from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List
from pydantic import BaseModel, Field
from ..database import get_db
from ..models import CustomEmotion, User
from ..auth import get_current_user, check_not_demo

router = APIRouter(prefix="/emotions", tags=["emotions"])


class EmotionIn(BaseModel):
    name: str = Field(max_length=100)


class EmotionOut(BaseModel):
    id: int
    name: str
    model_config = {"from_attributes": True}


@router.get("/", response_model=List[EmotionOut])
def list_emotions(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return db.query(CustomEmotion).filter(CustomEmotion.user_id == user.id).order_by(CustomEmotion.name).all()


@router.post("/", response_model=EmotionOut, status_code=201)
def create_emotion(data: EmotionIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name required")
    if db.query(CustomEmotion).filter(CustomEmotion.user_id == user.id, CustomEmotion.name == name).first():
        raise HTTPException(status_code=400, detail="Emotion already exists")
    count = db.query(CustomEmotion).filter(CustomEmotion.user_id == user.id).count()
    if count >= 20:
        raise HTTPException(status_code=400, detail="Maximum 20 custom emotions")
    emo = CustomEmotion(user_id=user.id, name=name)
    db.add(emo)
    db.commit()
    db.refresh(emo)
    return emo


@router.delete("/{emotion_id}", status_code=204)
def delete_emotion(emotion_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    emo = db.query(CustomEmotion).filter(CustomEmotion.id == emotion_id, CustomEmotion.user_id == user.id).first()
    if not emo:
        raise HTTPException(status_code=404, detail="Emotion not found")
    db.delete(emo)
    db.commit()
