from fastapi import APIRouter, Depends, Request, Response, Form, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from database.connection import get_db
from database.models import User
from auth.service import (
    hash_password,
    authenticate_user,
    set_login_session,
    clear_login_session,
    get_current_user_from_request
)

router = APIRouter()
templates = Jinja2Templates(directory="templates")

@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_from_request(request, db)
    if user:
        return RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
    return templates.TemplateResponse(request=request, name="login.html", context={"error": None})

@router.post("/login", response_class=HTMLResponse)
def handle_login(
    request: Request,
    response: Response,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db)
):
    user = authenticate_user(db, username=username, password=password)
    if not user:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "帳號或密碼錯誤，請重新輸入"},
            status_code=status.HTTP_400_BAD_REQUEST
        )
    
    redirect = RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
    set_login_session(redirect, user)
    return redirect

@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_from_request(request, db)
    if user:
        return RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
    return templates.TemplateResponse(request=request, name="register.html", context={"error": None})

@router.post("/register", response_class=HTMLResponse)
def handle_register(
    request: Request,
    username: str = Form(...),
    full_name: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    db: Session = Depends(get_db)
):
    username = username.strip()
    full_name = full_name.strip()
    
    if len(username) < 3:
        return templates.TemplateResponse(request=request, name="register.html", context={"error": "帳號長度至少需 3 個字元"})
    if not full_name:
        return templates.TemplateResponse(request=request, name="register.html", context={"error": "請填寫同仁姓名"})
    if len(password) < 4:
        return templates.TemplateResponse(request=request, name="register.html", context={"error": "密碼長度至少需 4 個字元"})
    if password != confirm_password:
        return templates.TemplateResponse(request=request, name="register.html", context={"error": "兩次輸入的密碼不一致"})

    existing_user = db.query(User).filter(User.username == username).first()
    if existing_user:
        return templates.TemplateResponse(request=request, name="register.html", context={"error": "此帳號已被註冊，請直接登入或使用其他帳號"})

    new_user = User(
        username=username,
        full_name=full_name,
        password_hash=hash_password(password)
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    redirect = RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
    set_login_session(redirect, new_user)
    return redirect

@router.get("/logout")
def handle_logout():
    redirect = RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    clear_login_session(redirect)
    return redirect
