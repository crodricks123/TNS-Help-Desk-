from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..auth import get_current_user, require_admin
from ..audit import record_audit
from ..config import PRIORITIES, STATUSES, settings
from ..db import get_db
from ..models import Department, SupportCategory, User
from ..schemas import DepartmentCreate, MeUpdate, MyProfileUpdate, SupportCategoryCreate, SupportCategoryUpdate
from .common import user_dict

router = APIRouter(tags=["System and profile"])

@router.get("/auth/config")
def auth_config():
    return {
        "auth_mode": settings.auth_mode,
        "recovery_url": "/forgot-password.html",
        "password_reset_email_enabled": bool(settings.smtp_user and settings.smtp_password and settings.mail_sender),
        "ai_enabled": settings.ai_enabled,
    }


@router.get("/auth/programmes")
@router.get("/auth/departments", include_in_schema=False)
def public_programmes(db: Session = Depends(get_db)):
    """List organization departments for the account request form."""
    return [{"id": item.id, "name": item.name} for item in db.scalars(
        select(Department).where(Department.is_programme.is_(True)).order_by(Department.name)
    )]


@router.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("select 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="The ticket database is temporarily unavailable.") from exc
    # Keep the unauthenticated liveness response free of operational counts and
    # integration configuration. Detailed diagnostics live behind admin APIs.
    return {"status": "ok"}


@router.get("/dev/users")
def dev_users(db: Session = Depends(get_db)):
    """People the local sign-in picker can switch between. Local use only."""
    if settings.auth_mode != "dev":
        raise HTTPException(status_code=404, detail="Not found.")
    users = db.scalars(select(User).order_by(User.role, User.name))
    return [
        user_dict(user)
        for user in users
        if user.is_active and (user.role == "admin"
        or (user.role == "director" and user.department is None)
        or user.role in {"manager", "supervisor"}
        or (user.department is not None and user.department.is_programme))
    ]


@router.get("/options")
def options(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    categories = db.scalars(select(SupportCategory.name).where(
        SupportCategory.is_active.is_(True)
    ).order_by(SupportCategory.name))
    return {"statuses": STATUSES, "priorities": PRIORITIES, "categories": list(categories)}


@router.get("/admin/categories")
def list_support_categories(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [{"id": item.id, "name": item.name, "is_active": item.is_active}
            for item in db.scalars(select(SupportCategory).order_by(SupportCategory.name))]


@router.post("/admin/categories", status_code=201)
def create_support_category(body: SupportCategoryCreate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    category = db.scalar(select(SupportCategory).where(
        func.lower(SupportCategory.name) == body.name.lower()
    ))
    if category is not None:
        if category.is_active:
            raise HTTPException(status_code=409, detail="That category already exists.")
        category.is_active = True
        action = "category.reactivated"
    else:
        category = SupportCategory(name=body.name)
        db.add(category)
        db.flush()
        action = "category.created"
    record_audit(db, admin, action, "category", category.id, {"name": category.name})
    db.commit()
    return {"id": category.id, "name": category.name, "is_active": category.is_active}


@router.patch("/admin/categories/{category_id}")
def set_support_category_active(category_id: int, body: SupportCategoryUpdate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    category = db.get(SupportCategory, category_id)
    if category is None:
        raise HTTPException(status_code=404, detail="Ticket category not found.")
    if category.is_active != body.is_active:
        category.is_active = body.is_active
        record_audit(db, admin, "category.activated" if body.is_active else "category.deactivated",
                     "category", category.id, {"name": category.name})
        db.commit()
    return {"id": category.id, "name": category.name, "is_active": category.is_active}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return user_dict(user)


@router.patch("/me/profile")
def update_my_profile(
    body: MyProfileUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role == "employee" and (not body.employee_id or not body.designation):
        raise HTTPException(status_code=422, detail="Users must provide an employee ID and designation.")
    before = {"name": user.name, "employee_id": user.employee_id, "designation": user.designation}
    user.name = body.name
    user.employee_id = body.employee_id
    user.designation = body.designation
    record_audit(db, user, "profile.updated", "user", user.id, {
        "before": before,
        "after": {"name": user.name, "employee_id": user.employee_id, "designation": user.designation},
    })
    db.commit()
    db.refresh(user)
    return user_dict(user)


@router.patch("/me")
def set_my_department(body: MeUpdate, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    department = db.get(Department, body.department_id)
    if department is None:
        raise HTTPException(status_code=404, detail="That department does not exist.")
    if not department.is_programme:
        raise HTTPException(status_code=400, detail="Choose an active organization department.")
    user.department_id = body.department_id
    db.commit()
    db.refresh(user)
    return user_dict(user)


@router.get("/programmes")
@router.get("/departments", include_in_schema=False)
def list_programmes(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [{"id": item.id, "name": item.name, "department": item.name, "programme": item.name} for item in db.scalars(
        select(Department).where(Department.is_programme.is_(True)).order_by(Department.name)
    )]


@router.post("/programmes", status_code=201)
@router.post("/departments", status_code=201, include_in_schema=False)
def add_programme(body: DepartmentCreate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    name = body.name.strip()
    department = db.scalar(select(Department).where(Department.name.ilike(name)))
    if department and department.is_programme:
        raise HTTPException(status_code=409, detail="That organization department already exists.")
    if department:
        department.is_programme = True
        action = "department.activated"
    else:
        department = Department(name=name, is_programme=True)
        db.add(department)
        db.flush()
        action = "department.created"
    record_audit(db, admin, action, "department", department.id, {"name": department.name})
    db.commit()
    return {"id": department.id, "name": department.name, "department": department.name, "programme": department.name}
