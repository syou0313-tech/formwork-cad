"""試験用のデータベースで、案件・組織をまたいだ利用を防ぐことを確かめる。"""

import pytest


@pytest.mark.asyncio
async def test_pilot_is_opt_in_and_scoped_to_the_project_and_organization(
    real_client, auth_cookies, other_auth_cookies, monkeypatch,
):
    from uuid import UUID

    from src.config import settings

    real_client.cookies.update(auth_cookies)
    first = await real_client.post("/api/projects", json={"name": "開発用"})
    second = await real_client.post("/api/projects", json={"name": "通常用"})
    assert first.status_code == second.status_code == 200
    project_id, other_id = first.json()["id"], second.json()["id"]
    base = f"/api/projects/{project_id}/reading-v2-pilot"
    assert (await real_client.get(base)).status_code == 404

    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(settings, "MIGRATION_ENV", "development")
    monkeypatch.setattr(settings, "READING_V2_PILOT_PROJECT", UUID(project_id))
    monkeypatch.setattr(settings, "READING_V2_PILOT_REPLY", "/sample/reply.json")
    assert (await real_client.get(base)).json() == {"reading": None, "pilot": None}
    assert (await real_client.get(f"/api/projects/{project_id}")).json()["reading_v2_pilot"] is True
    assert (await real_client.get(f"/api/projects/{other_id}")).json()["reading_v2_pilot"] is False
    assert (await real_client.get(f"/api/projects/{other_id}/reading-v2-pilot")).status_code == 404

    real_client.cookies.update(other_auth_cookies)
    assert (await real_client.get(base)).status_code == 404
    assert (await real_client.post(f"{base}/answer", json={"revision": 1, "action": "confirm"})).status_code == 404

    real_client.cookies.update(auth_cookies)
    monkeypatch.setattr(settings, "DEBUG", False)
    assert (await real_client.get(base)).status_code == 404
