"""The least a production configuration needs (app/core/config.py refuses anything less)."""

PROD = {
    "_env_file": None,
    "env": "prod",
    "jwt_secret": "x" * 40,
    "trusted_proxies": ("172.28.0.0/24",),
    "tilmate_published_only": True,
    "public_base_url": "https://api.example.kz",
    "database_url": "postgresql+asyncpg://uyren:secret@postgres:5432/uyren",
    "google_client_ids": ("example.apps.googleusercontent.com",),
}
