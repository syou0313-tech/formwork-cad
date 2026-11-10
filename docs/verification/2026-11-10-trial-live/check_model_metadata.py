"""Run inside the authorized CAD backend; emit public model fields only."""
import asyncio
import datetime
import hashlib
import json
from uuid import UUID

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.services.settings_service import SettingsService


async def main():
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"), echo=False)
    try:
        async with async_sessionmaker(engine)() as db:
            await db.execute(text("SET TRANSACTION READ ONLY"))
            key = await SettingsService.get_secret(db, UUID("0d78d371-6941-430b-a444-4bf818a7e233"), "anthropic_api_key")
            origin = "organization" if key else "authorized_environment"
            key = key or settings.ANTHROPIC_API_KEY
            assert key
            await db.rollback()
        records = []
        async with httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False) as client:
            for model in ("claude-fable-5-1", "claude-sonnet-5-5"):
                response = await client.get("https://api.anthropic.com/v1/models/" + model,
                    headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
                assert response.status_code == 200, "model metadata HTTP " + str(response.status_code)
                item = response.json()
                assert item["id"] == model and item["max_input_tokens"] == 1000000 and item["max_tokens"] == 128000
                records.append({"id": model, "status": response.status_code,
                    "max_input_tokens": item["max_input_tokens"], "max_tokens": item["max_tokens"],
                    "capabilities": item.get("capabilities"), "response_sha256": hashlib.sha256(response.content).hexdigest()})
        print(json.dumps({"checked_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                          "api_version": "2023-06-01", "key_scope": origin, "models": records, "inference_requests": 0}))
    finally:
        await engine.dispose()


asyncio.run(main())
