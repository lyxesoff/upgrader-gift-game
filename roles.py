"""Staff assignments by Telegram ID. Only the configured owner can change staff."""
import time

DDL = """CREATE TABLE IF NOT EXISTS staff_roles (
    uid bigint PRIMARY KEY CHECK(uid > 0),
    role text NOT NULL CHECK(role IN ('owner','admin','moderator')),
    assigned_by bigint NOT NULL, assigned_at bigint NOT NULL
)"""
INDEX = "CREATE UNIQUE INDEX IF NOT EXISTS one_owner ON staff_roles(role) WHERE role='owner'"


def role(db, uid):
    row = db.execute("SELECT role FROM staff_roles WHERE uid=?", (uid,)).fetchone()
    return row[0] if row else "user"


def bootstrap(db, owner):
    row = db.execute("SELECT uid FROM staff_roles WHERE role='owner'").fetchone()
    if row:
        if row[0] != owner:
            raise RuntimeError("ADMIN_ID differs from the registered owner")
        return
    if not 0 < owner < 2**63:
        raise RuntimeError("Invalid owner ID")
    db.execute("INSERT INTO staff_roles VALUES(?,?,?,?)", (owner,"owner",owner,int(time.time())))


def assign(db, actor, uid, name):
    if role(db, actor) != "owner":
        raise PermissionError("Только владелец может менять роли")
    if not 0 < uid < 2**63 or name not in ("admin", "moderator", "user") or actor == uid:
        raise ValueError("Недопустимый ID или роль")
    if name == "user":
        db.execute("DELETE FROM staff_roles WHERE uid=? AND role<>'owner'", (uid,))
    else:
        db.execute("""INSERT INTO staff_roles VALUES(?,?,?,?) ON CONFLICT(uid) DO UPDATE
            SET role=excluded.role, assigned_at=excluded.assigned_at, assigned_by=excluded.assigned_by
            WHERE staff_roles.role<>'owner'""", (uid,name,actor,int(time.time())))


def staff(db):
    return db.execute("SELECT uid,role FROM staff_roles ORDER BY role,uid").fetchall()
