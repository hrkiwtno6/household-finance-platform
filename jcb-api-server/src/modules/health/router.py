from fastapi import APIRouter

from src.security.request_text import StorableTextRoute


router = APIRouter(route_class=StorableTextRoute, tags=["health"])


@router.get("/health")
def health():
    return {"status": "healthy"}
