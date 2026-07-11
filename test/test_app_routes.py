from httpx import ASGITransport, AsyncClient

from src.main import app


async def test_root_exposes_api_discovery():
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "name": app.title,
        "status": "ok",
        "docs": "/docs",
        "health": "/health",
        "chat": "/api/v1/chat",
    }
