"""Top-level API router mounting all resource endpoints."""

from fastapi import APIRouter

from app.api.routes import (
    analytics,
    assistant,
    auth,
    cold_chain,
    consumption,
    facilities,
    health,
    inventory,
    medicines,
    notifications,
    procurement,
    redistribution,
    shipments,
    transfers,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(analytics.router)
api_router.include_router(assistant.router)
api_router.include_router(procurement.router)
api_router.include_router(redistribution.router)
api_router.include_router(transfers.router)
api_router.include_router(facilities.router)
api_router.include_router(medicines.router)
api_router.include_router(inventory.router)
api_router.include_router(consumption.router)
api_router.include_router(shipments.router)
api_router.include_router(cold_chain.router)
api_router.include_router(notifications.router)
