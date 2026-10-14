from fastapi import APIRouter

from . import admin, authentication, routing, system, tickets

router = APIRouter(prefix="/api")
for route_group in (authentication.router, system.router, routing.router, tickets.router, admin.router):
    router.include_router(route_group)

__all__ = ["router"]
