import os
import hmac
import hashlib
import secrets
from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException, status, Request
from fastapi.responses import RedirectResponse
from starlette.config import Config
from authlib.integrations.starlette_client import OAuth, OAuthError
from dotenv import load_dotenv

# Ensure environment variables are loaded *before* initializing OAuth,
# because auth_routes.py is imported before main.py executes load_dotenv().
env_path = os.path.join(os.path.dirname(__file__), "..", ".env")
load_dotenv(env_path)


from auth import (
    verify_password,
    get_password_hash,
    create_access_token,
    ACCESS_TOKEN_EXPIRE_MINUTES,
)
from db_models import UserCreate, UserLogin, GoogleLogin, Token, LoginOTPResponse, VerifyOTPRequest, ResendOTPRequest
from database import users_collection
from email_service import send_otp_email

router = APIRouter()

config = Config(environ=os.environ)
oauth = OAuth(config)
oauth.register(
    name='google',
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={
        'scope': 'openid email profile'
    }
)
oauth.register(
    name='github',
    client_id=os.getenv("GITHUB_CLIENT_ID"),
    client_secret=os.getenv("GITHUB_CLIENT_SECRET"),
    access_token_url='https://github.com/login/oauth/access_token',
    access_token_params=None,
    authorize_url='https://github.com/login/oauth/authorize',
    authorize_params=None,
    api_base_url='https://api.github.com/',
    client_kwargs={'scope': 'read:user user:email'},
)


def _user_public_dict(user: dict) -> dict:
    """Strip sensitive fields before returning a user object to the client."""
    primary_provider = user.get("provider", "email")
    return {
        "id": str(user.get("_id")),
        "email": user.get("email"),
        "name": user.get("name"),
        "phone": user.get("phone"),
        "organization": user.get("organization"),
        "picture": user.get("picture"),
        "role": user.get("role", "researcher"),
        "is_active": user.get("is_active", True),
        "email_verified": user.get("email_verified", primary_provider in ("google", "github")),
        "provider": primary_provider,
        "providers": user.get("providers", [primary_provider]),
        "created_at": user.get("created_at"),
        "last_login": user.get("last_login"),
    }


@router.post("/register", response_model=LoginOTPResponse)
def register(payload: UserCreate):
    if users_collection is None:
        raise HTTPException(status_code=503, detail="Account database unavailable.")
    email = payload.email.strip().lower()
    if not payload.password.strip() or len(payload.password.encode("utf-8")) > 72:
        raise HTTPException(status_code=422, detail="Enter a password of up to 72 UTF-8 bytes.")
    existing = users_collection.find_one({"email": email})
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email already exists."
        )

    now = datetime.utcnow()
    otp = f"{secrets.randbelow(900000) + 100000}"
    otp_hash = hashlib.sha256(otp.encode("utf-8")).hexdigest()
    otp_expiry = now + timedelta(minutes=10)

    user_doc = {
        "email": email,
        "hashed_password": get_password_hash(payload.password),
        "name": payload.name,
        "phone": None,
        "organization": None,
        "picture": None,
        "role": "researcher",
        "is_active": True,
        "email_verified": False,
        "otp_hash": otp_hash,
        "otp_expiry": otp_expiry,
        "otp_attempts": 0,
        "provider": "email",
        "providers": ["email"],
        "created_at": now,
        "last_login": now,
        "saved_materials": [],
        "prediction_history": [],
    }
    result = users_collection.insert_one(user_doc)

    email_sent = send_otp_email(to_email=email, otp_code=otp, user_name=payload.name)
    if not email_sent:
        users_collection.delete_one({"_id": result.inserted_id})
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to deliver verification email. Please check SMTP configuration and try again.",
        )

    return LoginOTPResponse(
        status="otp_sent",
        message=f"A 6-digit verification code has been sent to {email}.",
        email=email,
    )


@router.post("/verify-otp", response_model=Token)
def verify_otp(payload: VerifyOTPRequest):
    if users_collection is None:
        raise HTTPException(status_code=503, detail="Account database unavailable.")
    email = payload.email.strip().lower()
    user = users_collection.find_one({"email": email})
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or session expired.",
        )

    stored_otp_hash = user.get("otp_hash")
    otp_expiry = user.get("otp_expiry")
    attempts = int(user.get("otp_attempts", 0))

    if not stored_otp_hash or not otp_expiry:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active verification code found. Please request a new code.",
        )

    if attempts >= 5:
        users_collection.update_one(
            {"_id": user["_id"]},
            {"$unset": {"otp_hash": "", "otp_expiry": "", "otp_attempts": ""}},
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed verification attempts. Please request a new code.",
        )

    if datetime.utcnow() > otp_expiry:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification code has expired. Please request a new one.",
        )

    candidate_hash = hashlib.sha256(payload.otp.strip().encode("utf-8")).hexdigest()
    if not hmac.compare_digest(stored_otp_hash, candidate_hash):
        users_collection.update_one(
            {"_id": user["_id"]},
            {"$inc": {"otp_attempts": 1}},
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incorrect verification code. Please check and try again.",
        )

    now = datetime.utcnow()
    users_collection.update_one(
        {"_id": user["_id"]},
        {
            "$unset": {"otp_hash": "", "otp_expiry": "", "otp_attempts": ""},
            "$set": {"email_verified": True, "last_login": now},
        },
    )
    user["email_verified"] = True
    user["last_login"] = now

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": email}, expires_delta=access_token_expires
    )
    return Token(
        access_token=access_token,
        token_type="bearer",
        user=_user_public_dict(user),
    )


@router.post("/resend-otp")
def resend_otp(payload: ResendOTPRequest):
    if users_collection is None:
        raise HTTPException(status_code=503, detail="Account database unavailable.")
    email = payload.email.strip().lower()
    user = users_collection.find_one({"email": email})
    if not user:
        return {"status": "otp_sent", "message": f"If an account exists, a verification code was sent to {email}."}

    otp = f"{secrets.randbelow(900000) + 100000}"
    otp_hash = hashlib.sha256(otp.encode("utf-8")).hexdigest()
    otp_expiry = datetime.utcnow() + timedelta(minutes=10)

    users_collection.update_one(
        {"_id": user["_id"]},
        {"$set": {"otp_hash": otp_hash, "otp_expiry": otp_expiry, "otp_attempts": 0}},
    )
    sent = send_otp_email(to_email=email, otp_code=otp, user_name=user.get("name"))
    if not sent:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to deliver verification email. Please check SMTP configuration.",
        )
    return {"status": "otp_sent", "message": f"A new verification code has been sent to {email}."}


@router.post("/login", response_model=Token)
def login(payload: UserLogin):
    if users_collection is None:
        raise HTTPException(status_code=503, detail="Account database unavailable.")
    email = payload.email.strip().lower()
    user = users_collection.find_one({"email": email})
    stored_hash = (user or {}).get("hashed_password") or (user or {}).get("password")
    if not user or not stored_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
        )

    if not user.get("is_active", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled.",
        )

    if not verify_password(payload.password, stored_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
        )

    if not user.get("email_verified", False):
        otp = f"{secrets.randbelow(900000) + 100000}"
        otp_hash = hashlib.sha256(otp.encode("utf-8")).hexdigest()
        otp_expiry = datetime.utcnow() + timedelta(minutes=10)
        users_collection.update_one(
            {"_id": user["_id"]},
            {"$set": {"otp_hash": otp_hash, "otp_expiry": otp_expiry, "otp_attempts": 0}},
        )
        email_sent = send_otp_email(to_email=email, otp_code=otp, user_name=user.get("name"))
        if not email_sent:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to deliver verification email. Please check SMTP configuration and try again.",
            )
        return LoginOTPResponse(
            status="otp_sent",
            message=f"Please verify your email. A 6-digit code was sent to {email}.",
            email=email,
        )

    now = datetime.utcnow()
    users_collection.update_one(
        {"_id": user["_id"]},
        {"$set": {"last_login": now}}
    )
    user["last_login"] = now

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": email}, expires_delta=access_token_expires
    )

    return Token(
        access_token=access_token,
        token_type="bearer",
        user=_user_public_dict(user),
    )


@router.get("/providers")
def configured_providers():
    """Only advertise OAuth providers configured on this API."""
    return {
        name: bool(os.getenv(name.upper() + "_CLIENT_ID") and os.getenv(name.upper() + "_CLIENT_SECRET"))
        for name in ("google", "github")
    }


@router.get("/google/login")
async def google_login(request: Request):
    """Redirects the user to Google's OAuth 2.0 consent screen."""
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/auth/google/callback")
    if not configured_providers()["google"]:
        raise HTTPException(status_code=503, detail="This login provider is not configured.")
    return await oauth.google.authorize_redirect(request, redirect_uri)


@router.get("/google/callback")
async def google_callback(request: Request):
    """Handles the callback from Google, verifies the user, and links accounts."""
    frontend_url = os.getenv("FRONTEND_URL", "http://localhost:5173")
    try:
        token = await oauth.google.authorize_access_token(request)
    except OAuthError as error:
        return RedirectResponse(f"{frontend_url}/signin?error=oauth_error")
        
    user_info = token.get('userinfo')
    if not user_info:
        return RedirectResponse(f"{frontend_url}/signin?error=missing_user_info")
        
    email = (user_info.get("email") or "").strip().lower()
    email_verified = user_info.get("email_verified", False)
    name = user_info.get("name")
    picture = user_info.get("picture")
    google_id = user_info.get("sub")
    
    if not email or not email_verified:
        return RedirectResponse(f"{frontend_url}/signin?error=unverified_email")
    if users_collection is None:
        return RedirectResponse(f"{frontend_url}/signin?error=db_unavailable")
        
    user = users_collection.find_one({"email": email})
    now = datetime.utcnow()
    
    if not user:
        user_doc = {
            "email": email,
            "hashed_password": None,
            "name": name,
            "phone": None,
            "organization": None,
            "picture": picture,
            "role": "researcher",
            "is_active": True,
            "email_verified": True,
            "provider": "google",
            "providers": ["google"],
            "google_id": google_id,
            "created_at": now,
            "last_login": now,
            "saved_materials": [],
            "prediction_history": [],
        }
        result = users_collection.insert_one(user_doc)
        user_doc["_id"] = result.inserted_id
        user = user_doc
    else:
        if not user.get("is_active", True):
            return RedirectResponse(f"{frontend_url}/signin?error=account_disabled")
        update_fields = {"last_login": now, "email_verified": True}
        
        providers = list(user.get("providers") or [user.get("provider", "email")])
        if "google" not in providers:
            providers.append("google")
            update_fields["providers"] = providers
            
        if not user.get("google_id"):
            update_fields["google_id"] = google_id
        if not user.get("name") and name:
            update_fields["name"] = name
        if not user.get("picture") and picture:
            update_fields["picture"] = picture
            
        users_collection.update_one(
            {"_id": user["_id"]},
            {"$set": update_fields}
        )
        user.update(update_fields)

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": email}, expires_delta=access_token_expires
    )
    
    # Redirect to frontend with token in fragment
    return RedirectResponse(f"{frontend_url}/signin#token={access_token}")


@router.get("/github/login")
async def github_login(request: Request):
    """Redirects the user to GitHub's OAuth 2.0 consent screen."""
    redirect_uri = os.getenv("GITHUB_REDIRECT_URI", "http://localhost:8000/api/auth/github/callback")
    if not configured_providers()["github"]:
        raise HTTPException(status_code=503, detail="This login provider is not configured.")
    return await oauth.github.authorize_redirect(request, redirect_uri)


@router.get("/github/callback")
async def github_callback(request: Request):
    """Handles the callback from GitHub, verifies the user, and links accounts."""
    frontend_url = os.getenv("FRONTEND_URL", "http://localhost:5173")
    try:
        token = await oauth.github.authorize_access_token(request)
    except OAuthError as error:
        return RedirectResponse(f"{frontend_url}/signin?error=oauth_error")
        
    resp = await oauth.github.get('user', token=token)
    if resp.status_code != 200:
        return RedirectResponse(f"{frontend_url}/signin?error=github_user_api_failure")
        
    user_info = resp.json()
    github_id = str(user_info.get("id"))
    name = user_info.get("name") or user_info.get("login")
    # GitHub profile email can be public without being verified. Always use the verified email endpoint.
    email = None
    email_resp = await oauth.github.get('user/emails', token=token)
    if email_resp.status_code == 200:
        emails = email_resp.json()
        primary_email = next((e for e in emails if e.get("primary") and e.get("verified")), None)
        if primary_email:
            email = primary_email.get("email")

    if not email:
        return RedirectResponse(f"{frontend_url}/signin?error=unverified_email")
    email = email.strip().lower()
    if users_collection is None:
        return RedirectResponse(f"{frontend_url}/signin?error=db_unavailable")
        
    user = users_collection.find_one({"email": email})
    now = datetime.utcnow()
    
    if not user:
        user_doc = {
            "email": email,
            "hashed_password": None,
            "name": name,
            "phone": None,
            "organization": None,
            "picture": user_info.get("avatar_url"),
            "role": "researcher",
            "is_active": True,
            "email_verified": True,
            "provider": "github",
            "providers": ["github"],
            "github_id": github_id,
            "created_at": now,
            "last_login": now,
            "saved_materials": [],
            "prediction_history": [],
        }
        result = users_collection.insert_one(user_doc)
        user_doc["_id"] = result.inserted_id
        user = user_doc
    else:
        if not user.get("is_active", True):
            return RedirectResponse(f"{frontend_url}/signin?error=account_disabled")
        update_fields = {"last_login": now, "email_verified": True}
        
        providers = list(user.get("providers") or [user.get("provider", "email")])
        if "github" not in providers:
            providers.append("github")
            update_fields["providers"] = providers
            
        if not user.get("github_id"):
            update_fields["github_id"] = github_id
        if not user.get("name") and name:
            update_fields["name"] = name
        if not user.get("picture") and user_info.get("avatar_url"):
            update_fields["picture"] = user_info.get("avatar_url")
            
        users_collection.update_one(
            {"_id": user["_id"]},
            {"$set": update_fields}
        )
        user.update(update_fields)

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": email}, expires_delta=access_token_expires
    )
    
    # Redirect to frontend with token in fragment
    return RedirectResponse(f"{frontend_url}/signin#token={access_token}")