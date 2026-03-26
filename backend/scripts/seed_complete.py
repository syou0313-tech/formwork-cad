#!/usr/bin/env python
"""
完全シードスクリプト - AI解析結果を模倣

翔理論準拠:
- ユーザー、組織、プロジェクト、階、通り芯、部材を一括作成
- AI図面解析が生成する detected_structure.json と同等のデータ構造

作成されるデータ:
- 組織: Default Org
- ユーザー: admin@example.com, test@example.com
- プロジェクト: 新栄1丁目 マンション新築工事 (AI Analysis Demo)
- 階: 1F, 2F
- 部材: 柱4本、壁4枚、梁4本、スラブ1枚 (各階)
"""
import asyncio
import os
import sys
from uuid import uuid4

from passlib.context import CryptContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

# DB接続
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork_db"
).replace("postgresql://", "postgresql+asyncpg://")

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


async def seed_complete():
    """完全シードデータを作成"""
    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        try:
            print("=== 完全シードデータ作成開始 ===")

            # 1. 組織作成
            result = await db.execute(text("SELECT id FROM organizations LIMIT 1"))
            org_id = result.scalar()
            if not org_id:
                org_id = uuid4()
                await db.execute(text("""
                    INSERT INTO organizations (id, name, slug)
                    VALUES (:id, 'Default Organization', 'default-org')
                """), {"id": org_id})
                print(f"✓ 組織作成: Default Organization ({org_id})")
            else:
                print(f"✓ 組織既存: {org_id}")

            # 2. ユーザー作成
            users = [
                ("admin@example.com", "password", "owner", "管理者"),
                ("test@example.com", "password123", "member", "テストユーザー"),
            ]
            for email, password, role, name in users:
                result = await db.execute(
                    text("SELECT id FROM users WHERE email = :email"),
                    {"email": email}
                )
                if not result.scalar():
                    await db.execute(text("""
                        INSERT INTO users (id, organization_id, email, hashed_password, role, full_name)
                        VALUES (:id, :org_id, :email, :hashed, :role, :name)
                    """), {
                        "id": uuid4(), "org_id": org_id, "email": email,
                        "hashed": pwd_context.hash(password), "role": role, "name": name
                    })
                    print(f"✓ ユーザー作成: {email}")
                else:
                    print(f"✓ ユーザー既存: {email}")

            # 3. プロジェクト作成
            project_name = "新栄1丁目 マンション新築工事 (AI Analysis)"
            result = await db.execute(
                text("SELECT id FROM projects WHERE name = :name"),
                {"name": project_name}
            )
            project_id = result.scalar()
            if not project_id:
                project_id = uuid4()
                await db.execute(text("""
                    INSERT INTO projects (id, name, description, organization_id)
                    VALUES (:id, :name, 'AI図面解析デモプロジェクト', :org_id)
                """), {"id": project_id, "name": project_name, "org_id": org_id})
                print(f"✓ プロジェクト作成: {project_name}")
            else:
                print(f"✓ プロジェクト既存: {project_name}")

            # 4. 階作成
            floors_data = [
                ("1F", 0.0),
                ("2F", 3.0),
            ]
            floor_ids = {}
            for floor_name, elevation in floors_data:
                result = await db.execute(
                    text("SELECT id FROM floors WHERE project_id = :pid AND name = :name"),
                    {"pid": project_id, "name": floor_name}
                )
                floor_id = result.scalar()
                if not floor_id:
                    floor_id = uuid4()
                    await db.execute(text("""
                        INSERT INTO floors (id, project_id, name, elevation)
                        VALUES (:id, :pid, :name, :elev)
                    """), {"id": floor_id, "pid": project_id, "name": floor_name, "elev": elevation})
                    print(f"✓ 階作成: {floor_name}")
                else:
                    print(f"✓ 階既存: {floor_name}")
                floor_ids[floor_name] = floor_id

            # 5. 部材作成 (AI解析結果を模倣)
            # 10m x 10m の建物、柱0.6m角、壁厚0.2m、梁0.4x0.6m
            for floor_name, floor_id in floor_ids.items():
                # 既存部材削除
                await db.execute(
                    text("DELETE FROM members WHERE floor_id = :fid"),
                    {"fid": floor_id}
                )

                members = [
                    # 柱 (COL) - 4隅
                    ("C1", "COL", 0.0, 0.0, 0.6, 0.6, 3.0),
                    ("C2", "COL", 10.0, 0.0, 0.6, 0.6, 3.0),
                    ("C3", "COL", 10.0, 10.0, 0.6, 0.6, 3.0),
                    ("C4", "COL", 0.0, 10.0, 0.6, 0.6, 3.0),
                    # 壁 (WAL) - 4辺
                    ("W1", "WAL", 5.0, 0.0, 9.4, 0.2, 3.0),   # 南壁
                    ("W2", "WAL", 10.0, 5.0, 0.2, 9.4, 3.0),  # 東壁
                    ("W3", "WAL", 5.0, 10.0, 9.4, 0.2, 3.0),  # 北壁
                    ("W4", "WAL", 0.0, 5.0, 0.2, 9.4, 3.0),   # 西壁
                    # 梁 (GIR/BEM) - X方向2本、Y方向2本
                    ("G1", "GIR", 5.0, 0.0, 9.4, 0.4, 0.6),   # 南梁
                    ("G2", "GIR", 5.0, 10.0, 9.4, 0.4, 0.6),  # 北梁
                    ("B1", "BEM", 0.0, 5.0, 0.4, 9.4, 0.6),   # 西梁
                    ("B2", "BEM", 10.0, 5.0, 0.4, 9.4, 0.6),  # 東梁
                    # スラブ (SLB) - 床
                    ("S1", "SLB", 5.0, 5.0, 10.0, 10.0, 0.15),
                ]

                for name, mtype, x, y, w, d, h in members:
                    # ジオメトリ (2D POLYGON)
                    minx, miny = x - w/2, y - d/2
                    maxx, maxy = x + w/2, y + d/2
                    wkt = f"POLYGON(({minx} {miny}, {maxx} {miny}, {maxx} {maxy}, {minx} {maxy}, {minx} {miny}))"

                    await db.execute(text("""
                        INSERT INTO members (id, floor_id, name, type, width, depth, height, pos_x, pos_y, pos_z, geometry)
                        VALUES (:id, :fid, :name, :type, :w, :d, :h, :x, :y, 0, ST_GeomFromText(:wkt, 0))
                    """), {
                        "id": uuid4(), "fid": floor_id, "name": name, "type": mtype,
                        "w": w, "d": d, "h": h, "x": x, "y": y, "wkt": wkt
                    })

                print(f"✓ {floor_name}: {len(members)}件の部材を作成")

            await db.commit()
            print("=== 完全シードデータ作成完了 ===")
            print(f"プロジェクトID: {project_id}")
            print("ログイン情報: admin@example.com / password")

        except Exception as e:
            print(f"エラー: {e}")
            import traceback
            traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(seed_complete())
