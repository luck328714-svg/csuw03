from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from auth.service import (
    authenticate_user,
    clear_login_session,
    get_current_user_from_request,
    hash_password,
    set_login_session,
)
from database.connection import get_db
from database.models import User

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
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = authenticate_user(db, username=username, password=password)
    if not user:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "帳號或密碼錯誤，請重新輸入"},
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if user.status == "pending":
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "此帳號尚在「待審核」中，請等待管理員核准後再登入"},
            status_code=status.HTTP_403_FORBIDDEN,
        )

    if user.status == "disabled":
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "此帳號已被管理員停用，如有疑問請聯繫管理員"},
            status_code=status.HTTP_403_FORBIDDEN,
        )

    redirect = RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
    set_login_session(redirect, user)
    return redirect


@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_from_request(request, db)
    if user:
        return RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
    return templates.TemplateResponse(
        request=request,
        name="register.html",
        context={"error": None, "success": None},
    )


@router.post("/register", response_class=HTMLResponse)
def handle_register(
    request: Request,
    username: str = Form(...),
    full_name: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    db: Session = Depends(get_db),
):
    username = username.strip()
    full_name = full_name.strip()

    if len(username) < 3:
        return templates.TemplateResponse(
            request=request,
            name="register.html",
            context={"error": "帳號長度至少需 3 個字元", "success": None},
        )
    if not full_name:
        return templates.TemplateResponse(
            request=request,
            name="register.html",
            context={"error": "請填寫同仁姓名", "success": None},
        )
    if len(password) < 4:
        return templates.TemplateResponse(
            request=request,
            name="register.html",
            context={"error": "密碼長度至少需 4 個字元", "success": None},
        )
    if password != confirm_password:
        return templates.TemplateResponse(
            request=request,
            name="register.html",
            context={"error": "兩次輸入的密碼不一致", "success": None},
        )

    existing_user = db.query(User).filter(User.username == username).first()
    if existing_user:
        return templates.TemplateResponse(
            request=request,
            name="register.html",
            context={"error": "此帳號已被註冊，請直接登入或使用其他帳號", "success": None},
        )

    is_first_user = db.query(User).count() == 0
    new_user = User(
        username=username,
        full_name=full_name,
        password_hash=hash_password(password),
        role="admin" if is_first_user else "user",
        status="active" if is_first_user else "pending",
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    if is_first_user:
        redirect = RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
        set_login_session(redirect, new_user)
        return redirect

    return templates.TemplateResponse(
        request=request,
        name="register.html",
        context={
            "error": None,
            "success": "註冊申請已送出！你是第 2 位之後的成員，目前狀態為「待審核」，請等待管理員核准後即可登入。",
        },
    )


@router.get("/logout")
def handle_logout():
    redirect = RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    clear_login_session(redirect)
    return redirect


@router.get("/admin/users", response_class=HTMLResponse)
def admin_users_page(request: Request, db: Session = Depends(get_db)):
    current_user = get_current_user_from_request(request, db)
    if not current_user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if current_user.role != "admin":
        return RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)

    users = db.query(User).order_by(User.created_at.asc()).all()
    from tools import get_registered_tools

    return templates.TemplateResponse(
        request=request,
        name="admin_users.html",
        context={
            "user": current_user,
            "users": users,
            "all_tools": get_registered_tools(),
        },
    )


@router.post("/admin/users/{target_id}/status")
def admin_update_user_status(
    target_id: int,
    request: Request,
    new_status: str = Form(...),
    db: Session = Depends(get_db),
):
    current_user = get_current_user_from_request(request, db)
    if not current_user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if current_user.role != "admin":
        return RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)

    if new_status not in ("active", "disabled"):
        return RedirectResponse(url="/admin/users", status_code=status.HTTP_302_FOUND)

    target = db.query(User).filter(User.id == target_id).first()
    if target and target.id != current_user.id:
        target.status = new_status
        db.commit()

    return RedirectResponse(url="/admin/users", status_code=status.HTTP_302_FOUND)
