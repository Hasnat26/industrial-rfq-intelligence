"""HTTP API for the industrial procurement SaaS MVP."""

from industrial_rfq.api.app import app
from industrial_rfq.platform.assets import router as assets_router
from industrial_rfq.platform.billing import router as billing_router
from industrial_rfq.platform.commercial import router as commercial_router
from industrial_rfq.platform.lifecycle import router as lifecycle_router
from industrial_rfq.platform.lifecycle_costs import router as lifecycle_cost_router
from industrial_rfq.platform.lifecycle_intelligence import router as lifecycle_intelligence_router
from industrial_rfq.platform.procurement_memory import router as procurement_memory_router

app.include_router(procurement_memory_router)
app.include_router(billing_router)
app.include_router(commercial_router)

__all__ = ["app"]

app.include_router(lifecycle_router)
app.include_router(assets_router)

app.include_router(lifecycle_intelligence_router)
app.include_router(lifecycle_cost_router)
