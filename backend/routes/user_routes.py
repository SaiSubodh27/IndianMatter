from fastapi import APIRouter, Depends, HTTPException
from datetime import datetime
from bson.objectid import ObjectId

from auth import get_current_user
from db_models import PredictionHistory, SavedMaterial, MaterialSaveRequest, UserProfileUpdate
from database import users_collection

router = APIRouter()

def _serialize_profile(current_user: dict) -> dict:
    primary_provider = current_user.get("provider", "email")
    return {
        "id": current_user["_id"],
        "email": current_user.get("email"),
        "name": current_user.get("name"),
        "phone": current_user.get("phone"),
        "organization": current_user.get("organization"),
        "picture": current_user.get("picture"),
        "role": current_user.get("role", "researcher"),
        "is_active": current_user.get("is_active", True),
        "email_verified": current_user.get("email_verified", primary_provider in ("google", "github")),
        "provider": primary_provider,
        "providers": current_user.get("providers", [primary_provider]),
        "google_id": current_user.get("google_id"),
        "github_id": current_user.get("github_id"),
        "created_at": current_user.get("created_at"),
        "last_login": current_user.get("last_login"),
    }


@router.get("/profile")
def get_profile(current_user: dict = Depends(get_current_user)):
    return _serialize_profile(current_user)


@router.patch("/profile")
def update_profile(payload: UserProfileUpdate, current_user: dict = Depends(get_current_user)):
    if users_collection is None:
        raise HTTPException(status_code=503, detail="Account database unavailable.")
    updates = {}
    if payload.name is not None:
        updates["name"] = payload.name.strip()
    if payload.phone is not None:
        updates["phone"] = payload.phone.strip()
    if payload.organization is not None:
        updates["organization"] = payload.organization.strip()
    if not updates:
        return _serialize_profile(current_user)
    users_collection.update_one(
        {"_id": ObjectId(current_user["_id"])},
        {"$set": updates},
    )
    current_user.update(updates)
    return _serialize_profile(current_user)

@router.get("/dashboard")
def get_dashboard(current_user: dict = Depends(get_current_user)):
    return {
        "user": {
            "id": current_user["_id"],
            "email": current_user.get("email"),
            "name": current_user.get("name")
        },
        "recent_predictions": current_user.get("prediction_history", [])[-5:], # Fetch the most recent 5 predictions
        "saved_materials": current_user.get("saved_materials", [])
    }

@router.post("/predict")
def make_prediction(material_data: dict, current_user: dict = Depends(get_current_user)):
    """Simulates a prediction and appends it to user's history."""
    material_name = material_data.get("material", "Unknown Material")
    
    # Mocking inference output 
    prediction = PredictionHistory(
        material=material_name,
        Ea=0.46,
        conductivity=1.3e-3,
        timestamp=datetime.utcnow()
    )
    
    users_collection.update_one(
        {"_id": ObjectId(current_user["_id"])},
        {"$push": {"prediction_history": prediction.model_dump()}}
    )
    
    return {"message": "Prediction successful", "prediction": prediction.model_dump()}

@router.post("/save-material")
def save_user_material(save_req: MaterialSaveRequest, current_user: dict = Depends(get_current_user)):
    
    material = SavedMaterial(
        material=save_req.material,
        notes=save_req.notes,
        saved_at=datetime.utcnow()
    )

    users_collection.update_one(
        {"_id": ObjectId(current_user["_id"])},
        {"$push": {"saved_materials": material.model_dump()}}
    )

    return {"message": f"Material '{save_req.material}' saved successfully."}
