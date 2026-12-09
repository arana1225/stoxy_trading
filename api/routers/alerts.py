from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from services.db.session import get_db
from services.db.models import Alert
from schemas.alert import AlertCreate, AlertResponse

router = APIRouter(prefix="/alerts", tags=["Alerts"])


@router.get("/")
def list_alerts(db: Session = Depends(get_db)):
    return db.query(Alert).all()


@router.get("/{symbol}", response_model=list[AlertResponse])
def get_alerts_for_symbol(symbol: str, db: Session = Depends(get_db)):
    return db.query(Alert).filter(Alert.symbol == symbol.upper()).all()


@router.post("/", response_model=AlertResponse)
def create_alert(payload: AlertCreate, db: Session = Depends(get_db)):
    a = Alert(symbol=payload.symbol.upper(), target_price=payload.target_price)
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


@router.delete("/{alert_id}")
def delete_alert(alert_id: int, db: Session = Depends(get_db)):
    a = db.query(Alert).filter(Alert.id == alert_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Alert not found")
    db.delete(a)
    db.commit()
    return {"deleted": alert_id}
