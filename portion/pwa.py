"""Public PWA metadata. Never read a profile, database, session or upload here."""

from fastapi import HTTPException, Response
from fastapi.responses import FileResponse, JSONResponse

from .pwa_icons import ICONS

MANIFEST = {
    "id": "/",
    "name": "Порция · Дневник питания",
    "short_name": "Порция",
    "description": "Личный дневник питания",
    "lang": "ru",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "background_color": "#f6f7f1",
    "theme_color": "#183c31",
    "icons": [
        {"src": "/pwa/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "/pwa/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": "/pwa/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
}


def pwa_routes(app, assets):
    @app.get("/manifest.webmanifest")
    def manifest():
        return JSONResponse(MANIFEST, media_type="application/manifest+json")

    @app.get("/pwa/{icon}.png")
    def launcher_icon(icon: str):
        if icon not in ICONS:
            raise HTTPException(404)
        return Response(ICONS[icon], media_type="image/png")

    @app.get("/sw.js")
    def service_worker():
        return FileResponse(assets / "pwa" / "worker.js", media_type="application/javascript")
