# -*- coding: utf-8 -*-
"""
Mizu Order Messenger
--------------------
Naya Shopify order aate hi uski detail template mein bhar deta hai.
Phir "Copy" karke paste karein, ya "WhatsApp par kholo" dabayein:
customer ki chat message likhi hui khul jayegi, aap sirf Send dabayein.

Sirf Python (python.org) chahiye. Koi extra package nahi.
"""

import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
import urllib.error
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox

APP_NAME = "Mizu Order Messenger"
API_VERSION = "2025-10"

BASE_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
STATE_FILE = os.path.join(BASE_DIR, "orders_state.json")

DEFAULT_TEMPLATE = (
    "Hi {name}!\n"
    "Thank you for shopping with Mizupk!\n"
    "We have received your order #{number}:\n"
    "📦 Item(s): {items}\n"
    "💰 Total Amount: Rs. {total} ({payment})\n"
    "📍 Shipping Address: {address}\n"
    "Please reply \"YES\" to confirm your order so we can dispatch it right away. Thank you!"
)

DEFAULT_SETTINGS = {
    "shop": "",               # e.g. mizupk.myshopify.com
    "access_token": "",       # purana shpat_ token (agar hai)
    "client_id": "",          # Dev Dashboard app
    "client_secret": "",
    "poll_seconds": 60,
    "template": DEFAULT_TEMPLATE,
    "whatsapp_mode": "desktop",   # desktop = WhatsApp app, web = WhatsApp Web
}


# ---------------------------------------------------------------- storage
def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(default, dict):
            merged = dict(default)
            merged.update(data)
            return merged
        return data
    except Exception:
        return json.loads(json.dumps(default))


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ---------------------------------------------------------------- helpers
def normalize_shop(shop):
    shop = (shop or "").strip().lower()
    shop = re.sub(r"^https?://", "", shop).strip("/")
    if shop and "." not in shop:
        shop += ".myshopify.com"
    return shop


def pk_phone(raw):
    """03xx... / +92 3xx / 0092... -> 923xx... (WhatsApp format)"""
    if not raw:
        return ""
    d = re.sub(r"\D", "", raw)
    if d.startswith("0092"):
        d = d[2:]
    if d.startswith("92"):
        return d
    if d.startswith("0") and len(d) == 11:
        return "92" + d[1:]
    if d.startswith("3") and len(d) == 10:
        return "92" + d
    return d


def money(v):
    try:
        f = float(v)
        return f"{f:,.0f}" if f == int(f) else f"{f:,.2f}"
    except Exception:
        return str(v or "")


def order_to_fields(o):
    ship = o.get("shipping_address") or {}
    bill = o.get("billing_address") or {}
    cust = o.get("customer") or {}

    name = (ship.get("name") or bill.get("name")
            or " ".join(x for x in [cust.get("first_name"), cust.get("last_name")] if x)
            or "Customer").strip()

    items = []
    for li in o.get("line_items", []):
        t = li.get("title", "")
        v = li.get("variant_title")
        if v and v != "Default Title":
            t += f" ({v})"
        q = li.get("quantity", 1)
        if q and q > 1:
            t += f" x{q}"
        items.append(t)

    addr_parts = [ship.get("address1"), ship.get("address2"),
                  " ".join(x for x in [ship.get("city"), ship.get("zip")] if x),
                  ship.get("province"), ship.get("country")]
    address = "\n".join(p.strip() for p in addr_parts if p and str(p).strip())

    phone = (ship.get("phone") or o.get("phone") or bill.get("phone")
             or cust.get("phone") or "")

    fin = (o.get("financial_status") or "").lower()
    payment = "Paid" if fin in ("paid", "partially_refunded") else "Cash on Delivery"

    number = str(o.get("order_number") or o.get("name", "")).lstrip("#")

    return {
        "name": name,
        "number": number,
        "items": ", ".join(items),
        "total": money(o.get("total_price")),
        "payment": payment,
        "address": address,
        "phone": phone,
        "city": ship.get("city") or "",
    }


def fill_template(template, fields):
    out = template
    for k, v in fields.items():
        out = out.replace("{" + k + "}", str(v))
    return out


# ---------------------------------------------------------------- shopify
class Shopify:
    def __init__(self, settings):
        self.s = settings
        self._token = None
        self._token_time = 0

    def token(self):
        if self.s.get("access_token"):
            return self.s["access_token"].strip()
        # Dev Dashboard app: client credentials -> token (24 ghante chalta hai)
        if self._token and time.time() - self._token_time < 20 * 3600:
            return self._token
        cid = self.s.get("client_id", "").strip()
        sec = self.s.get("client_secret", "").strip()
        if not (cid and sec):
            raise RuntimeError("Settings mein token ya Client ID + Secret daalein.")
        url = f"https://{normalize_shop(self.s['shop'])}/admin/oauth/access_token"
        body = urllib.parse.urlencode({
            "grant_type": "client_credentials",
            "client_id": cid,
            "client_secret": sec,
        }).encode()
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        })
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode())
        self._token = data["access_token"]
        self._token_time = time.time()
        return self._token

    def recent_orders(self, limit=30):
        shop = normalize_shop(self.s["shop"])
        if not shop:
            raise RuntimeError("Settings mein store ka address daalein.")
        q = urllib.parse.urlencode({
            "status": "any",
            "limit": limit,
            "order": "created_at desc",
            "fields": "id,name,order_number,created_at,total_price,financial_status,"
                      "cancelled_at,phone,customer,shipping_address,billing_address,line_items",
        })
        url = f"https://{shop}/admin/api/{API_VERSION}/orders.json?{q}"
        req = urllib.request.Request(url, headers={
            "X-Shopify-Access-Token": self.token(),
            "Accept": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode()).get("orders", [])
        except urllib.error.HTTPError as e:
            if e.code == 401:
                self._token = None
                raise RuntimeError("Shopify ne login reject kiya (401). Token / Client ID-Secret check karein.")
            if e.code == 403:
                raise RuntimeError("Permission nahi (403). App mein read_orders aur read_customers scope on karein.")
            raise RuntimeError(f"Shopify error {e.code}")


# ---------------------------------------------------------------- UI
class App:
    def __init__(self, root):
        self.root = root
        self.settings = load_json(SETTINGS_FILE, DEFAULT_SETTINGS)
        self.state = load_json(STATE_FILE, {"sent": {}, "seen": []})
        self.orders = {}          # id -> fields
        self.order_ids = []       # display order
        self.first_load = True
        self.stop = False
        self._force = False
        self._api = Shopify(self.settings)

        root.title(APP_NAME)
        root.geometry("1050x640")
        root.minsize(820, 500)

        style = ttk.Style()
        try:
            style.theme_use("vista" if sys.platform == "win32" else "clam")
        except Exception:
            pass
        style.configure("Treeview", rowheight=28, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))

        top = ttk.Frame(root, padding=(12, 10))
        top.pack(fill="x")
        ttk.Label(top, text=APP_NAME, font=("Segoe UI", 15, "bold")).pack(side="left")
        ttk.Button(top, text="⚙ Settings", command=self.open_settings).pack(side="right")
        ttk.Button(top, text="⟳ Abhi check karo", command=self.refresh_now).pack(side="right", padx=6)
        self.status = ttk.Label(top, text="", foreground="#666")
        self.status.pack(side="right", padx=12)

        body = ttk.PanedWindow(root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        left = ttk.Frame(body)
        cols = ("order", "name", "total", "status")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="browse")
        for c, t, w in [("order", "Order", 80), ("name", "Customer", 170),
                        ("total", "Total", 80), ("status", "Status", 90)]:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w")
        self.tree.tag_configure("new", background="#e8f7ee")
        self.tree.tag_configure("sent", foreground="#888")
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show_selected())
        body.add(left, weight=2)

        right = ttk.Frame(body, padding=(12, 0, 0, 0))
        self.phone_lbl = ttk.Label(right, text="Phone: —", font=("Segoe UI", 11, "bold"))
        self.phone_lbl.pack(anchor="w")
        ttk.Label(right, text="Message (yahan edit bhi kar sakte hain):",
                  foreground="#666").pack(anchor="w", pady=(6, 2))
        self.msg = tk.Text(right, wrap="word", font=("Segoe UI", 11), height=14,
                           relief="solid", borderwidth=1, padx=8, pady=8)
        self.msg.pack(fill="both", expand=True)

        btns = ttk.Frame(right)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="📋 Copy", command=self.copy_msg).pack(side="left")
        ttk.Button(btns, text="💬 WhatsApp par kholo", command=self.open_whatsapp).pack(side="left", padx=8)
        ttk.Button(btns, text="✔ Bhej diya", command=self.mark_sent).pack(side="left")
        body.add(right, weight=3)

        if not self.settings.get("shop"):
            root.after(300, self.open_settings)
        threading.Thread(target=self.poll_loop, daemon=True).start()
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------- polling
    def poll_loop(self):
        while not self.stop:
            if self.settings.get("shop"):
                self.fetch_once()
            wait = max(20, int(self.settings.get("poll_seconds", 60) or 60))
            for _ in range(wait):
                if self.stop or getattr(self, "_force", False):
                    break
                time.sleep(1)
            self._force = False

    def refresh_now(self):
        self._force = True
        self.set_status("Check ho raha hai…")

    def fetch_once(self):
        try:
            orders = self._api.recent_orders()
        except Exception as e:
            self.root.after(0, self.set_status, f"⚠ {e}")
            return
        self.root.after(0, self.apply_orders, orders)

    def apply_orders(self, orders):
        seen = set(self.state.get("seen", []))
        new_ones = []
        for o in reversed(orders):
            if o.get("cancelled_at"):
                continue
            oid = str(o["id"])
            self.orders[oid] = order_to_fields(o)
            if oid not in self.order_ids:
                self.order_ids.insert(0, oid)
            if oid not in seen:
                new_ones.append(oid)
                seen.add(oid)
        self.state["seen"] = list(seen)[-500:]
        save_json(STATE_FILE, self.state)
        self.render_list()

        if new_ones and not self.first_load:
            self.alert_new(new_ones)
        self.first_load = False
        self.set_status(f"Last check: {time.strftime('%I:%M %p')}")

    def alert_new(self, ids):
        f = self.orders[ids[0]]
        try:
            self.root.deiconify()
            self.root.attributes("-topmost", True)
            self.root.after(1500, lambda: self.root.attributes("-topmost", False))
            self.root.bell()
        except Exception:
            pass
        self.tree.selection_set(ids[0])
        self.tree.see(ids[0])
        self.root.title(f"🔔 Naya order #{f['number']} — {APP_NAME}")
        self.root.after(8000, lambda: self.root.title(APP_NAME))

    def render_list(self):
        sel = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        sent = self.state.get("sent", {})
        for oid in self.order_ids:
            f = self.orders[oid]
            is_sent = oid in sent
            self.tree.insert("", "end", iid=oid, values=(
                "#" + f["number"], f["name"], "Rs " + f["total"],
                "✔ Bhej diya" if is_sent else "● Baqi"),
                tags=("sent",) if is_sent else ("new",))
        if sel and self.tree.exists(sel[0]):
            self.tree.selection_set(sel[0])
        elif self.order_ids and not sel:
            first_pending = next((i for i in self.order_ids if i not in sent), self.order_ids[0])
            self.tree.selection_set(first_pending)

    # ---------- actions
    def current(self):
        sel = self.tree.selection()
        return (sel[0], self.orders.get(sel[0])) if sel else (None, None)

    def show_selected(self):
        oid, f = self.current()
        if not f:
            return
        num = pk_phone(f["phone"])
        self.phone_lbl.config(text=f"Phone: {f['phone'] or 'nahi mila'}" + (f"   →  +{num}" if num else ""))
        self.msg.delete("1.0", "end")
        self.msg.insert("1.0", fill_template(self.settings.get("template") or DEFAULT_TEMPLATE, f))

    def copy_msg(self):
        text = self.msg.get("1.0", "end").strip()
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.set_status("✔ Message copy ho gaya")

    def open_whatsapp(self):
        oid, f = self.current()
        if not f:
            return
        num = pk_phone(f["phone"])
        if not num:
            messagebox.showwarning(APP_NAME, "Is order mein phone number nahi hai. Copy karke khud bhej dein.")
            return
        text = urllib.parse.quote(self.msg.get("1.0", "end").strip())
        self.copy_msg()
        if self.settings.get("whatsapp_mode") == "web":
            url = f"https://web.whatsapp.com/send?phone={num}&text={text}"
        else:
            url = f"whatsapp://send?phone={num}&text={text}"
        try:
            if sys.platform == "win32" and url.startswith("whatsapp://"):
                os.startfile(url)
            else:
                webbrowser.open(url)
        except Exception:
            webbrowser.open(f"https://wa.me/{num}?text={text}")

    def mark_sent(self):
        oid, f = self.current()
        if not oid:
            return
        self.state.setdefault("sent", {})[oid] = int(time.time())
        save_json(STATE_FILE, self.state)
        self.render_list()
        nxt = next((i for i in self.order_ids if i not in self.state["sent"]), None)
        if nxt:
            self.tree.selection_set(nxt)

    def set_status(self, t):
        self.status.config(text=t)

    # ---------- settings window
    def open_settings(self):
        w = tk.Toplevel(self.root)
        w.title("Settings")
        w.geometry("620x620")
        w.transient(self.root)
        frm = ttk.Frame(w, padding=14)
        frm.pack(fill="both", expand=True)

        entries = {}

        def row(label, key, show=None, hint=None):
            ttk.Label(frm, text=label, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(8, 0))
            if hint:
                ttk.Label(frm, text=hint, foreground="#777").pack(anchor="w")
            e = ttk.Entry(frm, show=show)
            e.insert(0, str(self.settings.get(key, "")))
            e.pack(fill="x")
            entries[key] = e

        row("Store address", "shop", hint="jaise: mizupk.myshopify.com")
        row("Client ID", "client_id", hint="Shopify Dev Dashboard app → Settings")
        row("Client Secret", "client_secret", show="•")
        row("Ya purana Admin API token (shpat_…)", "access_token", show="•",
            hint="Agar pehle se hai to sirf ye daal dein, Client ID/Secret ki zaroorat nahi")
        row("Har kitne second baad check kare", "poll_seconds")

        ttk.Label(frm, text="WhatsApp kahan khule", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(8, 0))
        mode = tk.StringVar(value=self.settings.get("whatsapp_mode", "desktop"))
        mf = ttk.Frame(frm)
        mf.pack(anchor="w")
        ttk.Radiobutton(mf, text="WhatsApp / WhatsApp Business app", variable=mode, value="desktop").pack(side="left")
        ttk.Radiobutton(mf, text="WhatsApp Web (browser)", variable=mode, value="web").pack(side="left", padx=12)

        ttk.Label(frm, text="Template", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(8, 0))
        ttk.Label(frm, text="{name} {number} {items} {total} {payment} {address} {phone} {city}",
                  foreground="#777").pack(anchor="w")
        tpl = tk.Text(frm, height=9, wrap="word", font=("Segoe UI", 10), relief="solid", borderwidth=1)
        tpl.insert("1.0", self.settings.get("template") or DEFAULT_TEMPLATE)
        tpl.pack(fill="both", expand=True)

        def save():
            for k, e in entries.items():
                self.settings[k] = e.get().strip()
            self.settings["shop"] = normalize_shop(self.settings["shop"])
            try:
                self.settings["poll_seconds"] = int(self.settings["poll_seconds"])
            except Exception:
                self.settings["poll_seconds"] = 60
            self.settings["whatsapp_mode"] = mode.get()
            self.settings["template"] = tpl.get("1.0", "end").rstrip()
            save_json(SETTINGS_FILE, self.settings)
            self._api = Shopify(self.settings)
            w.destroy()
            self.show_selected()
            self.refresh_now()

        ttk.Button(frm, text="Save", command=save).pack(anchor="e", pady=(10, 0))

    def on_close(self):
        self.stop = True
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
