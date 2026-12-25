from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..auth import require_admin
from ..config import settings
from ..db import get_db
from ..models import (
    CategoryAgentRoute,
    CategoryManagerRoute,
    Department,
    RuntimeSetting,
    SupportCategory,
    User,
)
from ..schemas import CaprModeUpdate, CategoryAgentRouteUpdate, ManagerRouteUpdate

router = APIRouter(tags=["Department routing"])


@router.get("/capr-mode")
def get_capr_mode(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    del admin
    saved = db.get(RuntimeSetting, "capr_mode")
    mode = saved.value if saved and saved.value in {"sequential", "active", "observe"} else settings.capr_mode
    return {"mode": mode, "source": "database" if saved else "environment default"}


@router.put("/capr-mode")
def set_capr_mode(body: CaprModeUpdate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    mode = body.mode
    saved = db.get(RuntimeSetting, "capr_mode")
    previous = saved.value if saved else settings.capr_mode
    if saved is None:
        saved = RuntimeSetting(key="capr_mode", value=mode)
        db.add(saved)
    else:
        saved.value = mode
    record_audit(db, admin, "routing.capr_mode_changed", "runtime_setting", "capr_mode", {
        "before": previous, "after": mode,
    })
    db.commit()
    return {"mode": mode, "source": "database"}


@router.get("/category-routing")
def list_category_routing(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    del admin
    routes = db.scalars(select(CategoryAgentRoute).order_by(CategoryAgentRoute.category, CategoryAgentRoute.id))
    return [{
        "id": route.id,
        "category": route.category,
        "manager_id": route.manager_id,
        "manager": route.manager.name,
        "manager_email": route.manager.email,
        "manager_available": route.manager.manager_available,
        "manager_capacity": route.manager.manager_capacity,
        "manager_skills": [value.strip() for value in (route.manager.manager_skills or "").split(",") if value.strip()],
    } for route in routes]


@router.put("/category-routing")
def set_category_routing(
    body: CategoryAgentRouteUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    category = body.category.strip()
    if category != "*" and db.scalar(select(SupportCategory.id).where(
        SupportCategory.name == category, SupportCategory.is_active.is_(True)
    )) is None:
        raise HTTPException(status_code=422, detail="Choose an active ticket category or the default route.")
    manager = db.get(User, body.manager_id)
    if manager is None or manager.role != "manager" or not manager.is_active:
        raise HTTPException(status_code=400, detail="Choose an active ticket administrator.")
    route = db.scalar(select(CategoryAgentRoute).where(
        CategoryAgentRoute.category == category,
        CategoryAgentRoute.manager_id == manager.id,
    ))
    if route is None:
        route = CategoryAgentRoute(category=category, manager_id=manager.id)
        db.add(route)
        record_audit(db, admin, "category_route.candidate_added", "category_route", category, {
            "category": category, "manager_id": manager.id,
        })
        db.commit()
    return {"status": "saved"}


@router.delete("/category-routing/{route_id}", status_code=204)
def remove_category_routing(route_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    route = db.get(CategoryAgentRoute, route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="Category route not found.")
    record_audit(db, admin, "category_route.candidate_removed", "category_route", route.id, {
        "category": route.category, "manager_id": route.manager_id,
    })
    db.delete(route)
    db.commit()

@router.get("/routing")
def list_routing(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    routes = db.scalars(
        select(CategoryManagerRoute)
        .join(Department)
        .order_by(Department.name, CategoryManagerRoute.category)
    )
    return [
        {
            "id": route.id,
            "department_id": route.department_id,
            "department": route.department.name,
            "programme_id": route.department_id,
            "programme": route.department.name,
            "programme_active": route.department.is_programme,
            "category": route.category,
            "manager_id": route.manager_id,
            "manager": route.manager.name,
            "manager_email": route.manager.email,
            "manager_available": route.manager.manager_available,
            "manager_capacity": route.manager.manager_capacity,
            "manager_skills": [item.strip() for item in (route.manager.manager_skills or "").split(",") if item.strip()],
        }
        for route in routes
    ]


@router.put("/routing")
def set_routing(
    body: ManagerRouteUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if body.category != "*":
        category = db.scalar(select(SupportCategory).where(
            SupportCategory.name == body.category,
            SupportCategory.is_active.is_(True),
        ))
        if category is None:
            raise HTTPException(status_code=422, detail="Choose an active ticket category or the default route.")
    programme = db.get(Department, body.department_id)
    if programme is None or not programme.is_programme:
        raise HTTPException(status_code=404, detail="That active department does not exist.")
    manager = db.get(User, body.manager_id)
    if manager is None or manager.role != "manager" or manager.department_id != body.department_id:
        raise HTTPException(status_code=400, detail="Choose a manager assigned to this department.")

    route = db.scalar(
        select(CategoryManagerRoute).where(
            CategoryManagerRoute.department_id == body.department_id,
            CategoryManagerRoute.category == body.category,
            CategoryManagerRoute.manager_id == manager.id,
        )
    )
    if route is None:
        route = CategoryManagerRoute(
            department_id=body.department_id,
            category=body.category,
            manager_id=manager.id,
        )
        db.add(route)
        record_audit(db, admin, "route.candidate_added", "department_route", body.department_id, {
            "department": programme.name, "category": body.category,
            "manager_id": manager.id, "manager_email": manager.email,
        })
    # Routes are candidate lists. Saving a second manager adds an eligible
    # candidate instead of silently replacing the existing owner.
    db.commit()
    return {"status": "saved"}


@router.delete("/routing/{route_id}", status_code=204)
def remove_routing(route_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    route = db.get(CategoryManagerRoute, route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="Routing rule not found.")
    if route.department.is_programme and route.category == "*":
        remaining = db.scalar(select(CategoryManagerRoute.id).where(
            CategoryManagerRoute.department_id == route.department_id,
            CategoryManagerRoute.category == "*",
            CategoryManagerRoute.id != route.id,
        ).limit(1))
        if remaining is None:
            raise HTTPException(status_code=400, detail="Keep at least one default backup owner for each programme.")
    record_audit(db, admin, "route.candidate_removed", "department_route", route.id, {
        "department": route.department.name, "category": route.category,
        "manager_id": route.manager_id,
    })
    db.delete(route)
    db.commit()
