"""Commerce and trust boundary. Money is stored as integer rupees."""

import hashlib
import hmac
import json
import math
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "twiggy_genie_v1"
RESTAURANTS = {
    r["id"]: r
    for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))
}
DISHES = {
    d["id"]: d for d in json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
}
BY_RESTAURANT = {rid: [] for rid in RESTAURANTS}
for _dish in DISHES.values():
    BY_RESTAURANT[_dish["restaurant_id"]].append(_dish)
CENTERS = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.076, 72.8777),
    "Delhi": (28.6139, 77.209),
    "Hyderabad": (17.385, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
ALIASES = {"bangalore": "Bengaluru", "new delhi": "Delhi"}
ALLERGENS = {
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "milk": "dairy",
    "lactose": "dairy",
    "eggs": "egg",
    "tree nuts": "tree_nut",
    "tree nut": "tree_nut",
    "nuts": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "pistachio": "tree_nut",
    "pistachios": "tree_nut",
    "hazelnut": "tree_nut",
    "hazelnuts": "tree_nut",
    "nut": "tree_nut",
    "dairy products": "dairy",
    "milk products": "dairy",
    "shell fish": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "wheat": "gluten",
    "wheat flour": "gluten",
    "soya": "soy",
    "soybean": "soy",
}
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


def canon(a):
    a = a.strip().lower().replace("-", " ").replace("_", " ")
    return ALIASES.get(a, ALLERGENS.get(a, a.replace(" ", "_")))


class Profile(BaseModel):
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=25)
    city: str = "Bengaluru"
    budget: int = Field(default=500, ge=1, le=100000)
    address: str = Field(default="", max_length=300)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def coordinate_pair(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Supply both delivery coordinates, or neither.")
        return self

    @field_validator("city")
    @classmethod
    def city_ok(cls, v):
        c = ALIASES.get(v.strip().lower(), v.strip().title())
        if c not in CENTERS:
            raise ValueError("Unsupported delivery city")
        return c

    @field_validator("allergens")
    @classmethod
    def allergen_ok(cls, v):
        return sorted(set(canon(a) for a in v if a.strip()))


class CommerceError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def fail(code, msg):
    raise CommerceError(code, msg)


def now():
    return time.time()


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def random_id(prefix):
    return prefix + "_" + secrets.token_urlsafe(24)


def dbpath():
    return os.getenv("TWIGGY_DB", str(ROOT / "twiggy.sqlite"))


@contextmanager
def db(write=False):
    c = sqlite3.connect(dbpath(), timeout=15)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=15000")
        c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


def init():
    with db() as c:
        c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS invites(hash TEXT PRIMARY KEY,host TEXT UNIQUE REFERENCES users(id),expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS contributions(invite TEXT REFERENCES invites(hash) ON DELETE CASCADE,guest TEXT REFERENCES users(id),PRIMARY KEY(invite,guest));
        CREATE TABLE IF NOT EXISTS login_limits(account TEXT PRIMARY KEY,attempts INTEGER,until REAL);
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,profile TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tokens(hash TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS cart_policy(user_id TEXT PRIMARY KEY REFERENCES users(id),rules TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS cart(user_id TEXT REFERENCES users(id),dish_id TEXT,quantity INTEGER CHECK(quantity>0),PRIMARY KEY(user_id,dish_id));
        CREATE TABLE IF NOT EXISTS confirmations(id_hash TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),snapshot TEXT,expires REAL,used INTEGER DEFAULT 0,high_challenged INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),snapshot TEXT,created REAL,cancelled INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS chat_state(user_id TEXT PRIMARY KEY REFERENCES users(id),state TEXT NOT NULL);
        """)
        if "high_challenged" not in {
            r[1] for r in c.execute("PRAGMA table_info(confirmations)")
        }:
            c.execute(
                "ALTER TABLE confirmations ADD COLUMN high_challenged INTEGER DEFAULT 0"
            )


def password_hash(p, salt=None):
    salt = salt or secrets.token_hex(16)
    return (
        salt
        + ":"
        + hashlib.scrypt(p.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    )


def issue(c, uid):
    t = random_id("tw")
    c.execute("INSERT INTO tokens VALUES(?,?,?)", (digest(t), uid, now() + 86400 * 7))
    return t


def create_user(profile, email=None, password=None):
    uid = random_id("u")
    email = email.strip().lower() if email else None
    encoded = password_hash(password) if password else None
    with db(True) as c:
        try:
            c.execute(
                "INSERT INTO users VALUES(?,?,?,?)",
                (
                    uid,
                    email,
                    encoded,
                    profile.model_dump_json(),
                ),
            )
        except sqlite3.IntegrityError:
            fail("EMAIL_EXISTS", "An account already exists.")
        return issue(c, uid)


def login(email, password):
    email = email.strip().lower()
    account = digest(email)
    with db(True) as c:
        c.execute("DELETE FROM login_limits WHERE until<=?", (now(),))
        limit = c.execute(
            "SELECT attempts FROM login_limits WHERE account=?", (account,)
        ).fetchone()
        if limit and limit[0] >= 8:
            fail("RATE_LIMIT", "Too many sign-in attempts. Try again in five minutes.")
        c.execute(
            "INSERT INTO login_limits VALUES(?,1,?) ON CONFLICT(account) DO UPDATE SET attempts=attempts+1",
            (account, now() + 300),
        )
        u = c.execute(
            "SELECT id,password FROM users WHERE email=?", (email,)
        ).fetchone()
    saved = u["password"] if u and u["password"] else "0" * 32 + ":" + "0" * 128
    computed = password_hash(password, saved.split(":")[0])
    if not u or not hmac.compare_digest(saved, computed):
        fail("INVALID_LOGIN", "Invalid email or password.")
    with db(True) as c:
        c.execute("DELETE FROM login_limits WHERE account=?", (account,))
        return issue(c, u["id"])


def auth(token):
    with db() as c:
        r = c.execute(
            "SELECT user_id FROM tokens WHERE hash=? AND expires>?",
            (digest(token), now()),
        ).fetchone()
    if not r:
        fail("UNAUTHORIZED", "Invalid or expired bearer token.")
    return r["user_id"]


def profile(c, uid):
    row = c.execute("SELECT profile FROM users WHERE id=?", (uid,)).fetchone()
    if not row:
        fail("UNAUTHORIZED", "Unknown user.")
    return Profile.model_validate_json(row[0])


def get_profile(uid):
    with db() as c:
        return profile(c, uid)


def update_profile(uid, p):
    with db(True) as c:
        c.execute("DELETE FROM invites WHERE host=?", (uid,))
        c.execute("UPDATE users SET profile=? WHERE id=?", (p.model_dump_json(), uid))
        c.execute("DELETE FROM cart_policy WHERE user_id=?", (uid,))
        c.execute("DELETE FROM cart WHERE user_id=?", (uid,))
        invalidate(c, uid)
        c.execute("DELETE FROM chat_state WHERE user_id=?", (uid,))


def effective_allergens(d):
    a = set(map(canon, d["allergens"]))
    n = d["name"].lower()
    for terms, allergen in [
        (("peanut", "groundnut"), "peanut"),
        (("prawn", "crab", "shrimp"), "shellfish"),
        (
            ("paneer", "butter", "rasmalai", "custard", "makhani", "gulab jamun"),
            "dairy",
        ),
        (("egg", "brownie"), "egg"),
        (
            ("noodles", "paratha", "bhature", "bread", "pav", "brownie", "rava"),
            "gluten",
        ),
        (("manchurian", "schezwan", "kung pao", "hakka"), "soy"),
    ]:
        if any(term in n for term in terms):
            a.add(allergen)
    if "kung pao" in n:
        a.add("peanut")
    if any(
        word in n for word in ("cashew", "almond", "walnut", "pistachio", "hazelnut")
    ):
        a.add("tree_nut")
    return sorted(a)


def diet_ok(p, d):
    n = d["name"].lower()
    meat = any(
        s in n for s in ("chicken", "mutton", "prawn", "crab", "fish", "rogan josh")
    )
    egg = "egg" in n or d["veg_type"] == "egg"
    if p.diet == "nonveg":
        return True
    if meat or d["veg_type"] == "nonveg":
        return False
    if p.diet == "eggetarian":
        return d["veg_type"] in ("veg", "egg")
    if "egg" in d["allergens"]:
        return False
    if egg or d["veg_type"] != "veg":
        return False
    return p.diet != "jain" or (
        d["jain_friendly"]
        and not any(s in n for s in ("aloo", "onion", "garlic", "potato"))
    )


def safe(p, d, extra=()):
    a = set(effective_allergens(d))
    blocked = set(p.allergens) | set(map(canon, extra))
    if blocked - {"egg", "peanut", "tree_nut", "gluten", "dairy", "soy", "shellfish"}:
        return False
    if "tree_nut" in blocked and "peanut" in a:
        return False
    return diet_ok(p, d) and not a.intersection(blocked)


def eta(p, d, r):
    lat, lng = (
        (p.lat, p.lng) if p.lat is not None and p.lng is not None else CENTERS[p.city]
    )
    a, b = math.radians(lat), math.radians(r["lat"])
    dl = math.radians(r["lng"] - lng)
    h = math.sin((a - b) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(dl / 2) ** 2
    km = 6371 * 2 * math.asin(min(1, math.sqrt(h)))
    return d["prep_minutes"] + max(4, math.ceil(km * 1.25 / 25 * 60))


def public_rest(r):
    return {
        k: r[k]
        for k in (
            "id",
            "name",
            "city",
            "cuisine",
            "lat",
            "lng",
            "rating",
            "open_hours",
            "is_open",
            "price_band",
        )
    }


def dish_view(p, d):
    return {
        **{
            k: d[k]
            for k in (
                "id",
                "restaurant_id",
                "name",
                "veg_type",
                "jain_friendly",
                "spice_level",
                "price",
                "prep_minutes",
                "rating",
            )
        },
        "allergens": effective_allergens(d),
        "delivery_eta": eta(p, d, RESTAURANTS[d["restaurant_id"]]),
    }


def valid(
    p,
    d,
    r,
    *,
    max_price=None,
    max_eta=None,
    min_rating=None,
    min_spice=None,
    max_spice=None,
    query=None,
    extra=(),
    diet=None,
):
    return (
        r["city"] == p.city
        and r["is_open"]
        and safe(p, d, extra)
        and (diet is None or diet_ok(p.model_copy(update={"diet": diet}), d))
        and (max_price is None or d["price"] <= max_price)
        and (max_eta is None or eta(p, d, r) <= max_eta)
        and (min_rating is None or d["rating"] >= min_rating)
        and (min_spice is None or d["spice_level"] >= min_spice)
        and (max_spice is None or d["spice_level"] <= max_spice)
        and (not query or query.lower() in d["name"].lower())
    )


def search(
    uid,
    *,
    cuisine=None,
    query=None,
    city=None,
    veg=None,
    diet=None,
    max_price=None,
    min_rating=None,
    max_eta=None,
    min_spice=None,
    max_spice=None,
    exclude_allergens=(),
    limit=20,
    restaurant_name=None,
):
    p = get_profile(uid)
    if (
        city
        and ALIASES.get(city.strip().lower(), city.strip()).lower() != p.city.lower()
    ):
        return []
    if veg is True and diet != "jain":
        diet = "veg"
    price = min(p.budget, max_price) if max_price is not None else p.budget
    out = []
    for r in RESTAURANTS.values():
        if (
            r["city"] != p.city
            or not r["is_open"]
            or (cuisine and cuisine.lower() not in r["cuisine"].lower())
            or (restaurant_name and restaurant_name.lower() not in r["name"].lower())
            or (min_rating and r["rating"] < min_rating)
        ):
            continue
        ds = [
            dish_view(p, d)
            for d in BY_RESTAURANT[r["id"]]
            if (
                veg is not False or not diet_ok(p.model_copy(update={"diet": "veg"}), d)
            )
            and valid(
                p,
                d,
                r,
                max_price=price,
                max_eta=max_eta,
                min_rating=min_rating,
                min_spice=min_spice,
                max_spice=max_spice,
                query=query,
                extra=exclude_allergens,
                diet=diet,
            )
        ]
        if ds:
            ds.sort(
                key=lambda d: (-d["rating"], d["price"], d["delivery_eta"], d["id"])
            )
            out.append(
                {
                    **public_rest(r),
                    "matching_dishes": ds[:25],
                    "min_price": min(d["price"] for d in ds),
                    "delivery_eta": min(d["delivery_eta"] for d in ds),
                }
            )
    return sorted(out, key=lambda r: (-r["rating"], r["delivery_eta"], r["id"]))[:limit]


def menu(uid, restaurant_id, *, include_unavailable=False):
    p = get_profile(uid)
    r = RESTAURANTS.get(restaurant_id)
    if not r or r["city"] != p.city:
        fail("NOT_FOUND", "Restaurant unavailable in your city.")
    ds = [dish_view(p, d) for d in BY_RESTAURANT[restaurant_id] if safe(p, d)]
    return {"restaurant": public_rest(r), "dishes": ds, "can_order": r["is_open"]}


def invalidate(c, uid):
    c.execute("UPDATE confirmations SET used=1 WHERE user_id=? AND used=0", (uid,))


def policy(c, uid):
    row = c.execute("SELECT rules FROM cart_policy WHERE user_id=?", (uid,)).fetchone()
    return json.loads(row[0]) if row else {}


def tighten(previous, profile_budget, cap, diet, extra, max_eta):
    diets = ["jain", "veg", "eggetarian", "nonveg"]
    return dict(
        cap=min(
            profile_budget,
            previous.get("cap", profile_budget),
            cap if cap is not None else profile_budget,
        ),
        diet=min(
            (x for x in (diet, previous.get("diet")) if x),
            key=diets.index,
            default=None,
        ),
        allergens=sorted(
            set(previous.get("allergens", [])) | {canon(a) for a in (extra or [])}
        ),
        eta=min(
            (x for x in (max_eta, previous.get("eta")) if x is not None), default=None
        ),
    )


def check_policy(p, d, rules):
    if rules.get("diet") and not diet_ok(
        p.model_copy(update={"diet": rules["diet"]}), d
    ):
        fail("DIET", "Dish conflicts with the diet for this cart.")
    if not safe(p, d, rules.get("allergens", [])):
        fail("ALLERGEN", "Dish conflicts with this cart's exclusions.")
    if rules.get("eta") and eta(p, d, RESTAURANTS[d["restaurant_id"]]) > rules["eta"]:
        fail("ETA", "Dish exceeds the cart's delivery time limit.")


def cart(c, uid):
    p = profile(c, uid)
    items = []
    for row in c.execute(
        "SELECT dish_id,quantity FROM cart WHERE user_id=? ORDER BY dish_id", (uid,)
    ):
        d = DISHES[row[0]]
        r = RESTAURANTS[d["restaurant_id"]]
        items.append(
            {
                **dish_view(p, d),
                "restaurant_name": r["name"],
                "quantity": row[1],
                "line_total": row[1] * d["price"],
            }
        )
    return {
        "items": items,
        "total": sum(d["line_total"] for d in items),
        "currency": "INR",
        "budget": policy(c, uid).get("cap", p.budget),
        "delivery_eta": max((d["delivery_eta"] for d in items), default=0),
    }


def view_cart(uid):
    with db() as c:
        return cart(c, uid)


def check_item(p, d):
    if not d:
        fail("NOT_FOUND", "Dish not found.")
    r = RESTAURANTS[d["restaurant_id"]]
    if r["city"] != p.city:
        fail("WRONG_CITY", "Restaurant is outside delivery city.")
    if not r["is_open"]:
        fail("CLOSED", "Restaurant is closed.")
    if not diet_ok(p, d):
        fail("DIET", "Dish conflicts with your dietary profile.")
    if not safe(p, d):
        fail("ALLERGEN", "Dish conflicts with your allergen profile.")


def add(
    uid,
    dish_id,
    quantity=1,
    operation="add",
    max_total=None,
    replace_dish_id=None,
    diet=None,
    exclude_allergens=None,
    max_eta=None,
):
    with db(True) as c:
        return edit_cart(
            c,
            uid,
            dish_id,
            quantity,
            operation,
            max_total,
            replace_dish_id,
            diet,
            exclude_allergens,
            max_eta,
        )


def edit_cart(
    c,
    uid,
    dish_id,
    quantity=1,
    operation="add",
    max_total=None,
    replace_dish_id=None,
    diet=None,
    exclude_allergens=None,
    max_eta=None,
):
    if operation not in ("add", "set", "remove"):
        fail("INVALID_OPERATION", "Unsupported cart operation.")
    if (
        type(quantity) != int
        or not 0 <= quantity <= 100
        or (operation == "add" and quantity == 0)
    ):
        fail("QUANTITY", "Choose between 1 and 100.")
    p = profile(c, uid)
    d = DISHES.get(dish_id)
    if operation != "remove" and quantity:
        check_item(p, d)
    if d is None:
        fail("NOT_FOUND", "Dish not found.")
    if replace_dish_id:
        if operation != "add" or replace_dish_id == dish_id:
            fail("INVALID_SWAP", "Choose a different replacement dish.")
        removed = c.execute(
            "DELETE FROM cart WHERE user_id=? AND dish_id=?", (uid, replace_dish_id)
        )
        if removed.rowcount != 1:
            fail("CART_CHANGED", "The item to replace is no longer in your cart.")
    existing = c.execute(
        "SELECT quantity FROM cart WHERE user_id=? AND dish_id=?", (uid, dish_id)
    ).fetchone()
    q = (
        (existing[0] if existing else 0) + quantity
        if operation == "add"
        else (0 if operation == "remove" else quantity)
    )
    if q > 100:
        fail("QUANTITY", "Maximum 100 per dish.")
    if q:
        c.execute(
            "INSERT INTO cart VALUES(?,?,?) ON CONFLICT(user_id,dish_id) DO UPDATE SET quantity=excluded.quantity",
            (uid, dish_id, q),
        )
    else:
        c.execute("DELETE FROM cart WHERE user_id=? AND dish_id=?", (uid, dish_id))
    result = cart(c, uid)
    rules = tighten(
        policy(c, uid), p.budget, max_total, diet, exclude_allergens, max_eta
    )
    if result["items"]:
        for item in result["items"]:
            check_policy(p, DISHES[item["id"]], rules)
        c.execute(
            "INSERT INTO cart_policy VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET rules=excluded.rules",
            (uid, json.dumps(rules)),
        )
        result["budget"] = rules["cap"]
    else:
        c.execute("DELETE FROM cart_policy WHERE user_id=?", (uid,))
        result["budget"] = p.budget
    cap = rules["cap"]
    if result["total"] > cap:
        fail(
            "BUDGET",
            f"Projected total ₹{result['total']} exceeds budget ₹{cap}. "
            + (
                "Additional high-value confirmation required above ₹2,000."
                if result["total"] > 2000
                else ""
            ),
        )
    invalidate(c, uid)
    return result


def snapshot(c, uid):
    p = profile(c, uid)
    v = cart(c, uid)
    if not v["items"]:
        fail("EMPTY_CART", "Cart is empty.")
    for d in v["items"]:
        check_item(p, DISHES[d["id"]])
        check_policy(p, DISHES[d["id"]], policy(c, uid))
    if v["total"] > v["budget"]:
        fail("BUDGET", "Cart exceeds your budget.")
    return {
        **v,
        "address": p.address or f"{p.city} city centre (demo)",
        "city": p.city,
        "profile": p.model_dump(),
    }


def preview(uid):
    with db(True) as c:
        s = snapshot(c, uid)
        c.execute("DELETE FROM invites WHERE host=?", (uid,))
        invalidate(c, uid)
        cid = random_id("confirm")
        c.execute(
            "INSERT INTO confirmations(id_hash,user_id,snapshot,expires,used) VALUES(?,?,?,?,0)",
            (digest(cid), uid, json.dumps(s, sort_keys=True), now() + 300),
        )
        return {
            **s,
            "confirmation_id": cid,
            "expires_in_seconds": 300,
            "requires_high_value_confirmation": s["total"] > 2000,
        }


def place(uid, confirmation_id, confirm_high_value=False):
    with db(True) as c:
        row = c.execute(
            "SELECT * FROM confirmations WHERE id_hash=? AND user_id=?",
            (digest(confirmation_id), uid),
        ).fetchone()
        if not row or row["used"] or row["expires"] <= now():
            fail("CONFIRMATION", "Missing, expired, used or invalid confirmation ID.")
        s = snapshot(c, uid)
        if json.dumps(s, sort_keys=True) != row["snapshot"]:
            fail("CART_CHANGED", "Cart or profile changed. Preview again.")
        if s["total"] > 2000 and (not row["high_challenged"] or not confirm_high_value):
            c.execute(
                "UPDATE confirmations SET high_challenged=1 WHERE id_hash=?",
                (digest(confirmation_id),),
            )
            c.commit()  # Durable challenge; no order or cart changes.
            fail(
                "HIGH_VALUE", "Please explicitly confirm the order again above ₹2,000."
            )
        oid = random_id("order")
        c.execute(
            "INSERT INTO orders VALUES(?,?,?,?,0)", (oid, uid, row["snapshot"], now())
        )
        invalidate(c, uid)
        c.execute("DELETE FROM cart_policy WHERE user_id=?", (uid,))
        c.execute("DELETE FROM cart WHERE user_id=?", (uid,))
        return {
            "order_id": oid,
            "status": "PLACED",
            "total": s["total"],
            "delivery_eta": s["delivery_eta"],
            "items": s["items"],
        }


STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def state(row):
    if row["cancelled"]:
        return "CANCELLED"
    elapsed = (now() - row["created"]) / float(os.getenv("TWIGGY_STAGE_SECONDS", "12"))
    return STAGES[min(4, max(0, int(elapsed)))]


def track(uid, order_id):
    with db() as c:
        r = c.execute(
            "SELECT * FROM orders WHERE user_id=? AND id=?", (uid, order_id)
        ).fetchone()
        if not r:
            fail("NOT_FOUND", "Order not found.")
        s = json.loads(r["snapshot"])
        return {
            "order_id": order_id,
            "status": state(r),
            "total": s["total"],
            "delivery_eta": s["delivery_eta"],
            "items": s["items"],
        }


def cancel(uid, order_id):
    with db(True) as c:
        r = c.execute(
            "SELECT * FROM orders WHERE user_id=? AND id=?", (uid, order_id)
        ).fetchone()
        if not r:
            fail("NOT_FOUND", "Order not found.")
        if state(r) == "CANCELLED":
            return {"order_id": order_id, "status": "CANCELLED"}
        if state(r) not in ("PLACED", "ACCEPTED"):
            fail("TOO_LATE", "Order is already preparing or delivered.")
        c.execute(
            "UPDATE orders SET cancelled=1 WHERE id=? AND user_id=?", (order_id, uid)
        )
        return {"order_id": order_id, "status": "CANCELLED"}


def load_state(uid):
    with db() as c:
        r = c.execute("SELECT state FROM chat_state WHERE user_id=?", (uid,)).fetchone()
        return json.loads(r[0]) if r else {}


def save_state(uid, s):
    with db(True) as c:
        c.execute(
            "INSERT INTO chat_state VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET state=excluded.state",
            (uid, json.dumps(s)),
        )


def last_order(uid):
    with db() as c:
        r = c.execute(
            "SELECT id FROM orders WHERE user_id=? AND cancelled=0 ORDER BY created DESC LIMIT 1",
            (uid,),
        ).fetchone()
        return r[0] if r else None


def invite(host, close=False):
    """Only the hash persists. Rotating a link retires all older links."""
    with db(True) as c:
        c.execute("DELETE FROM invites WHERE host=? OR expires<=?", (host, now()))
        if close:
            return {"closed": True}
        invalidate(c, host)
        key = random_id("table")
        c.execute("INSERT INTO invites VALUES(?,?,?)", (digest(key), host, now() + 900))
        return {"invite": key, "expires_in_seconds": 900}


def group_owner(c, key, guest):
    r = c.execute(
        "SELECT host FROM invites WHERE hash=? AND expires>?", (digest(key), now())
    ).fetchone()
    if not r or r[0] == guest:
        fail("INVITE", "This invite has expired, closed or belongs to you.")
    if profile(c, r[0]).city != profile(c, guest).city:
        fail("CITY", "Choose the same delivery city as the host.")
    return r[0]


def group_access(guest, key, dish_id=None):
    with db(True) as c:
        host = group_owner(c, key, guest)
        a, b = profile(c, host), profile(c, guest)
        state = c.execute(
            "SELECT state FROM chat_state WHERE user_id=?", (host,)
        ).fetchone()
        rules = json.loads(state[0]) if state else {}
        cap = min(a.budget, rules.get("max_total") or a.budget)
        saved = policy(c, host)
        cap = min(cap, saved.get("cap", cap))
        remaining = min(b.budget, cap - cart(c, host)["total"])

        def allowed(d):
            try:
                check_policy(a, d, saved)
            except CommerceError:
                return False
            r = RESTAURANTS[d["restaurant_id"]]
            return valid(
                a,
                d,
                r,
                max_price=remaining,
                diet=rules.get("diet"),
                extra=rules.get("extra", []),
                max_eta=rules.get("eta"),
            ) and safe(b, d)

        if dish_id is None:
            return {
                "choices": [
                    {
                        "id": d["id"],
                        "name": d["name"],
                        "restaurant": RESTAURANTS[d["restaurant_id"]]["name"],
                        "price": d["price"],
                        "allergens": effective_allergens(d),
                        "eta": eta(a, d, RESTAURANTS[d["restaurant_id"]]),
                    }
                    for d in DISHES.values()
                    if allowed(d)
                ]
            }
        d = DISHES.get(dish_id)
        if not d or not allowed(d):
            fail("UNAVAILABLE", "Dish unavailable or outside group constraints.")
        try:
            c.execute("INSERT INTO contributions VALUES(?,?)", (digest(key), guest))
        except sqlite3.IntegrityError:
            fail("ALREADY_ADDED", "You already added your portion.")
        edit_cart(c, host, dish_id, max_total=cap)
        return {"added": dish_id}
