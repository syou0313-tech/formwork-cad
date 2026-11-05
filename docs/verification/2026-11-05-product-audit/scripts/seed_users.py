"""監査用隔離DB（fwaudit-db）専用の合成アカウント作成。稼働DBには接続しない。"""
import uuid
import psycopg2
from src.core.security import get_password_hash

PW = "Audit-Local-2026!"
conn = psycopg2.connect(host="db", dbname="formwork_dev", user="postgres", password="fwaudit_local_only")
cur = conn.cursor()
cur.execute("select current_database(), inet_server_addr()")
print("target:", cur.fetchone())
orgs = {k: (f"監査用{k.upper()}社", f"audit-{k}") for k in "abcdefgh"}
org_ids = {}
for key, (name, slug) in orgs.items():
    cur.execute("select id from organizations where slug=%s", (slug,))
    row = cur.fetchone()
    if row:
        org_ids[key] = row[0]
    else:
        oid = str(uuid.uuid4())
        cur.execute("insert into organizations (id, name, slug, is_active) values (%s,%s,%s,true)", (oid, name, slug))
        org_ids[key] = oid
users = []
for k in "abcdefgh":
    users += [
        (k, f"owner-{k}@audit-{k}.example.com", "owner", f"監査 所有者{k.upper()}"),
        (k, f"admin-{k}@audit-{k}.example.com", "admin", f"監査 管理者{k.upper()}"),
        (k, f"member-{k}@audit-{k}.example.com", "member", f"監査 担当者{k.upper()}"),
    ]
hashed = get_password_hash(PW)
for okey, email, role, name in users:
    cur.execute("select id from users where email=%s", (email,))
    if cur.fetchone():
        continue
    cur.execute(
        "insert into users (id, organization_id, email, hashed_password, role, full_name, is_active) values (%s,%s,%s,%s,%s,%s,true)",
        (str(uuid.uuid4()), org_ids[okey], email, hashed, role, name),
    )
conn.commit()
cur.execute("select o.slug, u.email, u.role from users u join organizations o on o.id=u.organization_id order by 1,3")
for r in cur.fetchall():
    print(r)
