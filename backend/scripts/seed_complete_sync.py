#!/usr/bin/env python
"""
完全シードスクリプト (同期版) - AI解析結果を模倣

翔理論準拠:
- psycopg2を使用した同期接続
- ユーザー、組織、プロジェクト、階、部材を一括作成
"""
import uuid
import psycopg2
from passlib.context import CryptContext

# DB接続 (Dockerホストから)
DSN = "host=localhost port=5432 dbname=formwork_db user=postgres password=postgres"

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def seed_complete():
    """完全シードデータを作成"""
    conn = psycopg2.connect(DSN)
    conn.autocommit = False
    cur = conn.cursor()

    try:
        print("=== 完全シードデータ作成開始 ===")

        # 1. 組織作成
        cur.execute("SELECT id FROM organizations LIMIT 1")
        row = cur.fetchone()
        if row:
            org_id = row[0]
            print(f"✓ 組織既存: {org_id}")
        else:
            org_id = uuid.uuid4()
            cur.execute(
                "INSERT INTO organizations (id, name, slug) "
                "VALUES (%s, %s, %s)",
                (str(org_id), "Default Organization", "default-org")
            )
            print(f"✓ 組織作成: Default Organization ({org_id})")

        # 2. ユーザー作成
        users = [
            ("admin@example.com", "password", "owner", "管理者"),
            ("test@example.com", "password123", "member", "テストユーザー"),
        ]
        for email, password, role, name in users:
            cur.execute("SELECT id FROM users WHERE email = %s", (email,))
            if not cur.fetchone():
                cur.execute(
                    "INSERT INTO users "
                    "(id, organization_id, email, hashed_password, role, full_name) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (str(uuid.uuid4()), str(org_id), email,
                     pwd_context.hash(password), role, name)
                )
                print(f"✓ ユーザー作成: {email}")
            else:
                print(f"✓ ユーザー既存: {email}")

        # 3. プロジェクト作成
        project_name = "新栄1丁目 マンション新築工事 (AI Analysis)"
        cur.execute("SELECT id FROM projects WHERE name = %s", (project_name,))
        row = cur.fetchone()
        if row:
            project_id = row[0]
            print(f"✓ プロジェクト既存: {project_name}")
        else:
            project_id = uuid.uuid4()
            cur.execute(
                "INSERT INTO projects (id, name, description, organization_id) "
                "VALUES (%s, %s, %s, %s)",
                (str(project_id), project_name,
                 "AI図面解析デモプロジェクト", str(org_id))
            )
            print(f"✓ プロジェクト作成: {project_name}")

        # 4. 階作成
        floors_data = [("1F", 0.0), ("2F", 3.0)]
        floor_ids = {}
        for floor_name, elevation in floors_data:
            cur.execute(
                "SELECT id FROM floors WHERE project_id = %s AND name = %s",
                (str(project_id), floor_name)
            )
            row = cur.fetchone()
            if row:
                floor_id = row[0]
                print(f"✓ 階既存: {floor_name}")
            else:
                floor_id = uuid.uuid4()
                cur.execute(
                    "INSERT INTO floors (id, project_id, name, elevation) "
                    "VALUES (%s, %s, %s, %s)",
                    (str(floor_id), str(project_id), floor_name, elevation)
                )
                print(f"✓ 階作成: {floor_name}")
            floor_ids[floor_name] = floor_id

        # 5. 部材作成 (AI解析結果を模倣)
        # 10m x 10m の建物、柱0.6m角、壁厚0.2m、梁0.4x0.6m
        for floor_name, floor_id in floor_ids.items():
            # 既存部材削除
            cur.execute(
                "DELETE FROM members WHERE floor_id = %s",
                (str(floor_id),)
            )

            members = [
                # 柱 (COL) - 4隅
                ("C1", "COL", 0.0, 0.0, 0.6, 0.6, 3.0),
                ("C2", "COL", 10.0, 0.0, 0.6, 0.6, 3.0),
                ("C3", "COL", 10.0, 10.0, 0.6, 0.6, 3.0),
                ("C4", "COL", 0.0, 10.0, 0.6, 0.6, 3.0),
                # 壁 (WAL) - 4辺
                ("W1", "WAL", 5.0, 0.0, 9.4, 0.2, 3.0),
                ("W2", "WAL", 10.0, 5.0, 0.2, 9.4, 3.0),
                ("W3", "WAL", 5.0, 10.0, 9.4, 0.2, 3.0),
                ("W4", "WAL", 0.0, 5.0, 0.2, 9.4, 3.0),
                # 梁 (GIR/BEM)
                ("G1", "GIR", 5.0, 0.0, 9.4, 0.4, 0.6),
                ("G2", "GIR", 5.0, 10.0, 9.4, 0.4, 0.6),
                ("B1", "BEM", 0.0, 5.0, 0.4, 9.4, 0.6),
                ("B2", "BEM", 10.0, 5.0, 0.4, 9.4, 0.6),
                # スラブ (SLB)
                ("S1", "SLB", 5.0, 5.0, 10.0, 10.0, 0.15),
            ]

            for name, mtype, x, y, w, d, h in members:
                # ジオメトリ (2D POLYGON)
                minx, miny = x - w / 2, y - d / 2
                maxx, maxy = x + w / 2, y + d / 2
                wkt = (f"POLYGON(({minx} {miny}, {maxx} {miny}, "
                       f"{maxx} {maxy}, {minx} {maxy}, {minx} {miny}))")

                cur.execute(
                    "INSERT INTO members "
                    "(id, floor_id, name, type, width, depth, height, "
                    "pos_x, pos_y, pos_z, geometry) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 0, "
                    "ST_GeomFromText(%s, 0))",
                    (str(uuid.uuid4()), str(floor_id), name, mtype,
                     w, d, h, x, y, wkt)
                )

            print(f"✓ {floor_name}: {len(members)}件の部材を作成")

        conn.commit()
        print("=== 完全シードデータ作成完了 ===")
        print(f"プロジェクトID: {project_id}")
        print("ログイン情報: admin@example.com / password")

    except Exception as e:
        conn.rollback()
        print(f"エラー: {e}")
        import traceback
        traceback.print_exc()
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    seed_complete()
