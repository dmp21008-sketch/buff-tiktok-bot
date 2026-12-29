#!/usr/bin/env python3
# bot.py — Telegram bot Buff TikTok (self-contained, deploy Render + Persistent Disk)

import os, sys, re, json, time, random, threading, requests
from http.server import BaseHTTPRequestHandler, HTTPServer
requests.packages.urllib3.disable_warnings()

# ================== ENV ==================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))
PORT = int(os.environ.get("PORT", "8080"))
DATA_DIR = os.environ.get("DATA_DIR", "/data")
os.makedirs(DATA_DIR, exist_ok=True)

if not BOT_TOKEN: print("❌ Thiếu BOT_TOKEN"); sys.exit(1)
if not ADMIN_ID: print("❌ Thiếu ADMIN_ID"); sys.exit(1)

# ================== CONFIG ==================
DEFAULT_SOLVER_KEY = os.environ.get("SOLVER_KEY", "")
LINK_SOLVER = "https://solvercf.com/token/extension"
LINK_WEB    = "https://tikfollowers.com"
MÃ_SITEKEY  = "0x4AAAAAAG_jpXIdDZYT0yVP"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
COOLDOWN_OK = 15 * 60
COOLDOWN_FAIL = 5 * 60

DỊCH_VỤ = {
    "followers": ("followers", "/free-tiktok-followers",   "getUserDetails", "followers", "user",  "Tăng Follow"),
    "likes":     ("likes",     "/free-tiktok-like",        "videoDetails",   "likes",     "video", "Tăng Like"),
    "views":     ("views",     "/free-tiktok-video-views", "videoDetails",   "views",     "video", "Tăng View"),
    "saves":     ("saves",     "/free-tiktok-video-saves", "videoDetails",   "saves",     "video", "Tăng Lưu"),
    "shares":    ("shares",    "/free-tiktok-video-shares","videoDetails",   "shares",    "video", "Tăng Share"),
    "comments":  ("comments",  "/free-tiktok-comments",    "videoDetails",   "comments",  "video", "Tăng Comment"),
}

# ================== STATE (persistent disk) ==================
STATE_FILE = os.path.join(DATA_DIR, "bot_state.json")
state = {}
save_lock = threading.Lock()

def load_state():
    global state
    try: state = json.load(open(STATE_FILE, encoding="utf-8"))
    except Exception: state = {}
    state.setdefault("solver_key", DEFAULT_SOLVER_KEY)
    state.setdefault("solver_keys", [])
    state.setdefault("key_dead", {})
    if not isinstance(state["solver_keys"], list): state["solver_keys"] = []
    if not isinstance(state["key_dead"], dict): state["key_dead"] = {}
    _migrate_keys()
    state.setdefault("service", "followers")
    state.setdefault("targets", [])
    state.setdefault("proxies", [])
    state.setdefault("next_at", {})
    state.setdefault("offset", 0)
    state.setdefault("log", [])
    state.setdefault("balance_cache", {"ts": 0, "balance": 0})
    print(f"📂 Data dir: {DATA_DIR} | targets={len(state['targets'])} proxies={len(state['proxies'])} key={'có' if state['solver_key'] else 'trống'}")

def save_state():
    with save_lock:
        tmp = STATE_FILE + ".tmp"
        json.dump(state, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_FILE)

def add_log(msg):
    state["log"].append(f"{time.strftime('%H:%M:%S')} {msg}")
    state["log"] = state["log"][-50:]
    save_state()

# ================== BUFF LOGIC ==================
def _parse_proxy(line):
    line = line.strip()
    if not line or line.startswith("#"): return None
    if "://" in line: line = line.split("://", 1)[1]
    u = p = None
    if "@" in line:
        cred, line = line.rsplit("@", 1)
        u, p = cred.split(":", 1) if ":" in cred else (cred, None)
    parts = line.split(":")
    if len(parts) >= 4 and "@" not in line:
        host, port, u, p = parts[0], parts[1], parts[2], parts[3]
    else:
        host, port = parts[0], (parts[1] if len(parts) > 1 else "80")
    if not host: return None
    return {"host": host, "port": port, "user": u or "", "pwd": p or ""}

def _sticky(proxy, sid):
    u = proxy["user"]
    if u and "-session-" not in u: u = f"{u}-session-{sid}"
    url = f"http://{u}:{proxy['pwd']}@{proxy['host']}:{proxy['port']}" if u else f"http://{proxy['host']}:{proxy['port']}"
    solver = f"{proxy['host']}:{proxy['port']}:{u}:{proxy['pwd']}" if u else f"{proxy['host']}:{proxy['port']}"
    return url, solver

# ---------- NHIỀU KEY SOLVER: hết lượt tự nhảy sang key kế ----------
NGƯỠNG_TOKEN = 0.0009   # $/token — còn dưới mức này coi như key đã hết lượt
key_lock = threading.Lock()

def _migrate_keys():
    ks = state.setdefault("solver_keys", [])
    if not isinstance(ks, list): ks = state["solver_keys"] = []
    cur = state.get("solver_key") or ""
    if cur and cur not in ks: ks.insert(0, cur)
    if not cur and ks: state["solver_key"] = ks[0]

def _solver_keys():
    ks = state.setdefault("solver_keys", [])
    if not isinstance(ks, list): ks = state["solver_keys"] = []
    cur = state.get("solver_key") or ""
    if cur and cur not in ks: ks.insert(0, cur)
    if not cur and ks: state["solver_key"] = ks[0]
    return ks

def _key_dead():
    d = state.setdefault("key_dead", {})
    if not isinstance(d, dict): d = state["key_dead"] = {}
    return d

def _key_err(err):
    e = str(err or "").upper()
    return ("BALANCE" in e) or ("KEY" in e)

def _mask_key(k):
    k = str(k or "")
    return k if len(k) <= 10 else k[:10] + "..."

def _alert_all_dead():
    last = state.get("key_alert_ts") or 0
    if time.time() - last < 600: return
    state["key_alert_ts"] = time.time()
    save_state()
    send_alert("⚠️ <b>Hết sạch key SolverCF</b>\nTất cả key đều hết lượt / lỗi.\nVào 🔑 Solver key thêm key mới.")

def _rotate_key(bad=None, reason=""):
    """Chuyển key đang dùng sang key kế còn lượt. Trả về True nếu đã chuyển."""
    with key_lock:
        ks = _solver_keys()
        dead = _key_dead()
        if bad: dead[bad] = time.time()
        if not ks: return False
        cur = state.get("solver_key") or ""
        còn = [k for k in ks if k not in dead]
        if not còn:
            _alert_all_dead()
            return False
        try: i = ks.index(cur)
        except ValueError: i = -1
        nxt = None
        for bước in range(1, len(ks) + 1):
            k = ks[(i + bước) % len(ks)]
            if k in còn and k != cur:
                nxt = k; break
        if nxt is None:
            if cur in còn: return False
            nxt = còn[0]
        state["solver_key"] = nxt
        save_state()
        stt = ks.index(nxt) + 1
        add_log(f"🔁 chuyển key #{stt} ({len(còn)}/{len(ks)} key còn lượt)")
        if reason:
            send_alert(f"🔁 <b>Tự chuyển key SolverCF</b> (key cũ hết lượt/lỗi)\n→ Key #{stt} <code>{_mask_key(nxt)}</code> ({len(còn)}/{len(ks)} key còn lượt)")
        else:
            send_alert(f"🔁 <b>Đã chuyển key SolverCF</b>\n→ Key #{stt} <code>{_mask_key(nxt)}</code> ({len(còn)}/{len(ks)} key còn lượt)")
        return True

def _balance_key(key):
    if not key: return False, "chưa có key"
    try:
        r = requests.post(LINK_SOLVER + "/getBalance",
                          json={"clientKey": key}, timeout=15, verify=False)
        j = r.json()
        if j.get("errorId") == 0:
            return True, float(j.get("balance") or 0)
        return False, str(j.get("errorDescription") or "key lỗi")
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"

def solver_balance():
    ks = _solver_keys()
    if not ks: return False, "chưa có key"
    for _ in range(len(ks) + 2):
        key = state.get("solver_key") or ks[0]
        ok, res = _balance_key(key)
        if ok:
            state["balance_cache"] = {"ts": time.time(), "balance": res}
            _key_dead().pop(key, None)
            save_state()
            if res >= NGƯỠNG_TOKEN:
                return True, res
            # còn dưới 1 token → coi như hết lượt, nhảy key kế
            if _rotate_key(bad=key, reason="hết lượt ($%.4f)" % res):
                continue
            return False, "tất cả key đều hết lượt"
        if _key_err(res):
            if _rotate_key(bad=key, reason=str(res)[:80]):
                continue
            return False, "tất cả key đều lỗi/hết lượt"
        return False, res
    return False, "không còn key khả dụng"

def _giải_captcha(trang, proxy_solver):
    task = {
        "type": "TurnstileTask",
        "websiteUrl": LINK_WEB + trang,
        "websiteKey": MÃ_SITEKEY,
        "userAgent": UA,
        "action": "api",
        "pageAction": "api",
        "metadata": {"action": "api", "cdata": ""},
        "proxy": proxy_solver,
    }
    ks = _solver_keys()
    for _ in range(len(ks) + 2):
        key = state.get("solver_key") or ""
        if not key:
            if _rotate_key(): continue
            raise RuntimeError("SolverCF: chưa có key")
        j = requests.post(LINK_SOLVER + "/createTask",
                          json={"clientKey": key, "task": task},
                          timeout=30, verify=False).json()
        if j.get("errorId"):
            err = str(j.get("errorDescription") or j.get("errorCode"))
            # key hết lượt / key chết → tự nhảy key kế rồi thử lại task này luôn
            if _key_err(err) and _rotate_key(bad=key, reason=err[:80]):
                continue
            raise RuntimeError("SolverCF: " + err)
        tid = j["taskId"]
        hạn = time.time() + 120
        while time.time() < hạn:
            time.sleep(2)
            jj = requests.post(LINK_SOLVER + "/getTaskResult",
                               json={"clientKey": key, "taskId": tid},
                               timeout=20, verify=False).json()
            if jj.get("status") == "ready":
                sol = jj.get("solution") or {}
                mã = sol.get("token") or sol.get("cookie")
                if mã: return mã
                raise RuntimeError("solver trả solution rỗng")
            if jj.get("status") in ("failed", "expired"):
                raise RuntimeError("captcha " + jj.get("status"))
        raise RuntimeError("solver timeout")
    raise RuntimeError("SolverCF: hết key khả dụng")

def _gọi_api(sess, trang, đường, dữ_liệu, proxy_solver):
    for thử in range(3):
        rt = sess.get(LINK_WEB + "/api/token", params={"scope": "tools"},
                      headers={"Referer": LINK_WEB + trang}, timeout=20)
        thẻ = ""
        try: thẻ = rt.json().get("token", "")
        except: pass
        if not thẻ: return None, "không lấy được thẻ tạm"
        mã = _giải_captcha(trang, proxy_solver)
        r = sess.post(LINK_WEB + đường, json=dữ_liệu,
                      headers={
                          "content-type": "application/json",
                          "x-requested-with": "XMLHttpRequest",
                          "X-Request-Token": thẻ,
                          "X-Human-Check": mã,
                          "Origin": LINK_WEB, "Referer": LINK_WEB + trang,
                      }, timeout=30)
        if r.status_code == 200: return r, None
        mã_lỗi = ""
        try: mã_lỗi = str(r.json().get("code", ""))
        except: pass
        if mã_lỗi == "human_check" or mã_lỗi.startswith("token_"): continue
        if r.status_code == 429: time.sleep(4); continue
        return r, f"HTTP {r.status_code}: {r.text[:120]}"
    return None, "thử 3 lần vẫn lỗi"

def _làm_sạch(target, mode):
    target = target.strip()
    if mode == "user":
        m = re.search(r'tiktok\.com/@([A-Za-z0-9._]+)', target)
        return m.group(1) if m else target.lstrip("@")
    m = re.search(r'/video/(\d+)', target)
    return m.group(1) if m else target

def chạy_1(dịch_vụ_key, target_gốc, proxy_line):
    proxy = _parse_proxy(proxy_line)
    if not proxy: return False, "proxy không hợp lệ"
    loại, trang, kiểu_search, tool, mode, _ = DỊCH_VỤ[dịch_vụ_key]
    target = _làm_sạch(target_gốc, mode)

    sid = "%08x" % random.getrandbits(32)
    proxy_http, proxy_solver = _sticky(proxy, sid)

    sess = requests.Session()
    sess.trust_env = False; sess.verify = False
    sess.proxies = {"http": proxy_http, "https": proxy_http}
    sess.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})

    r, lỗi = _gọi_api(sess, trang, "/api/search",
                      {"input": target, "type": kiểu_search, "tool": tool},
                      proxy_solver)
    if not r or r.status_code != 200:
        return False, "search: " + str(lỗi)
    try: info = r.json()
    except: return False, "search non-json"

    if mode == "user":
        payload = {"type": loại,
                   "username": str(info.get("username", "")).lstrip("@"),
                   "user_id": str(info.get("user_id", ""))}
    else:
        payload = {"type": loại,
                   "aweme_id": str(info.get("aweme_id", "")),
                   "user_id": str(info.get("author_user_id", info.get("user_id", "")))}

    r2, lỗi2 = _gọi_api(sess, trang, "/api/process", payload, proxy_solver)
    if not r2: return False, "process: " + str(lỗi2)
    if r2.status_code == 200: return True, r2.text[:100]
    return False, f"process HTTP {r2.status_code}: {r2.text[:120]}"

# ================== WORKER ==================
worker_thread = None
worker_stop = threading.Event()
stats = {"ok": 0, "fail": 0, "current": ""}

def start_worker():
    global worker_thread
    if worker_thread and worker_thread.is_alive() and not worker_stop.is_set():
        return False, "Đang chạy rồi"
    if not state["targets"]: return False, "Chưa có target — vào 📋 Targets thêm"
    if not state["proxies"]: return False, "Chưa có proxy — vào 🌐 Proxy thêm"
    if not state.get("solver_key"): return False, "Chưa có key SolverCF — vào 🔑 Solver key"
    worker_stop.clear()
    stats["ok"] = 0; stats["fail"] = 0; stats["current"] = ""
    worker_thread = threading.Thread(target=_worker, daemon=True)
    worker_thread.start()
    return True, "Đã bắt đầu treo"

def stop_worker():
    worker_stop.set()
    return True, "Đã yêu cầu dừng"

def is_running():
    return bool(worker_thread and worker_thread.is_alive() and not worker_stop.is_set())

def _worker():
    idx = 0
    while not worker_stop.is_set():
        avail = [t for t in state["targets"] if time.time() >= state["next_at"].get(t, 0)]
        if not avail:
            soonest = min((state["next_at"].get(t, 0) for t in state["targets"]), default=0)
            wait = max(1, int(soonest - time.time()))
            if wait > 3600:
                send_alert("⚠️ Tất cả target trong cooldown dài — dừng worker")
                break
            worker_stop.wait(min(wait, 60))
            continue
        target = avail[0]
        stats["current"] = target
        proxy = state["proxies"][idx % len(state["proxies"])]; idx += 1
        try:
            ok, note = chạy_1(state["service"], target, proxy)
        except Exception as e:
            ok, note = False, f"{type(e).__name__}: {e}"
        if ok:
            stats["ok"] += 1
            state["next_at"][target] = time.time() + COOLDOWN_OK
            add_log(f"✅ {target}: OK")
            send(ADMIN_ID, f"✅ <b>{target}</b>\n{note[:150]}")
        else:
            stats["fail"] += 1
            state["next_at"][target] = time.time() + COOLDOWN_FAIL
            add_log(f"❌ {target}: {note[:100]}")
            send(ADMIN_ID, f"❌ <b>{target}</b>\n{note[:150]}")
        save_state()
        worker_stop.wait(2)
    stats["current"] = ""

# ================== TELEGRAM ==================
TG = f"https://api.telegram.org/bot{BOT_TOKEN}"
def tg(method, **p):
    try:
        r = requests.post(f"{TG}/{method}", json=p, timeout=40)
        return r.json()
    except Exception as e:
        print(f"[tg] {method}: {e}")
        return {"ok": False}

def send(cid, text, kb=None):
    p = {"chat_id": cid, "text": text, "parse_mode": "HTML"}
    if kb: p["reply_markup"] = {"inline_keyboard": kb}
    return tg("sendMessage", **p)

def edit(cid, mid, text, kb=None):
    p = {"chat_id": cid, "message_id": mid, "text": text, "parse_mode": "HTML"}
    if kb: p["reply_markup"] = {"inline_keyboard": kb}
    return tg("editMessageText", **p)

def ack(cb_id, text=""):
    return tg("answerCallbackQuery", callback_query_id=cb_id, text=text)

def send_alert(text):
    try: send(ADMIN_ID, text)
    except: pass

# ================== MENUS ==================
def kb_main():
    return [
        [{"text": "▶️ Chạy treo", "callback_data": "run"}, {"text": "⏹ Dừng", "callback_data": "stop"}],
        [{"text": "🔥 Buff 1 acc", "callback_data": "one"}, {"text": "📊 Trạng thái", "callback_data": "status"}],
        [{"text": "📋 Targets", "callback_data": "targets"}, {"text": "🌐 Proxy", "callback_data": "proxies"}],
        [{"text": "🔑 Solver key", "callback_data": "solver"}, {"text": "📜 Log", "callback_data": "log"}],
        [{"text": "🎯 Đổi loại buff", "callback_data": "service"}],
    ]

def menu_text():
    bal = state["balance_cache"].get("balance", 0)
    run = "🟢 Đang chạy" if is_running() else "🔴 Tắt"
    svc_short = DỊCH_VỤ.get(state["service"], ("","","","","","?"))[5]
    return (
        f"🎯 <b>BUFF TIKTOK BOT</b>\n"
        f"──────────────────\n"
        f"Trạng thái : <b>{run}</b>\n"
        f"Loại buff  : <b>{svc_short}</b>\n"
        f"Đã buff    : ✅ {stats['ok']} | ❌ {stats['fail']}\n"
        f"Hiện tại   : {stats['current'] or '—'}\n"
        f"SolverCF   : 💰 ${bal:.4f} (~{int(bal/0.0009)} token)\n"
        f"Keys       : {len([k for k in _solver_keys() if k not in _key_dead()])}/{len(_solver_keys())} key còn lượt\n"
        f"Proxy      : {len(state['proxies'])} cái\n"
        f"Targets    : {len(state['targets'])} acc\n"
    )

def kb_service():
    return [
        [{"text": "Tăng Follow", "callback_data": "svc:followers"}],
        [{"text": "Tăng Like", "callback_data": "svc:likes"}, {"text": "Tăng View", "callback_data": "svc:views"}],
        [{"text": "Tăng Lưu", "callback_data": "svc:saves"}, {"text": "Tăng Share", "callback_data": "svc:shares"}],
        [{"text": "Tăng Comment", "callback_data": "svc:comments"}],
        [{"text": "🔙 Quay lại", "callback_data": "main"}],
    ]

def kb_solver():
    ks = _solver_keys()
    cur = state.get("solver_key") or ""
    kb = []
    for i, k in enumerate(ks[:10]):
        nhãn = " 👉" if k == cur else ""
        kb.append([{"text": f"🗑 {i+1}. {_mask_key(k)}{nhãn}", "callback_data": f"key_del:{i}"}])
    kb.append([{"text": "➕ Thêm key", "callback_data": "solver_add"}])
    kb.append([{"text": "✏️ Đổi key", "callback_data": "solver_set"}, {"text": "🔁 Key kế", "callback_data": "solver_next"}])
    kb.append([{"text": "🗑 Xoá lẻ key (nhập số/key)", "callback_data": "key_del_manual"}])
    kb.append([{"text": "🔙 Quay lại", "callback_data": "main"}])
    return kb

# ---------- XOÁ LẺ TARGET / KEY (thêm mới, không đổi logic cũ) ----------
def targets_screen_text():
    t = state["targets"]
    txt = f"📋 <b>Targets ({len(t)})</b>\n\n" + ("\n".join(f"{i+1}. {x}" for i, x in enumerate(t[:20])) or "(trống)")
    if len(t) > 20: txt += f"\n... +{len(t)-20}"
    return txt

def kb_targets():
    t = state["targets"]
    kb = []
    for i, x in enumerate(t[:20]):
        kb.append([{"text": f"🗑 {i+1}. {str(x)[:34]}", "callback_data": f"tgt_del:{i}"}])
    kb.append([{"text": "➕ Thêm", "callback_data": "tgt_add"}, {"text": "🗑 Xoá hết", "callback_data": "tgt_clear"}])
    kb.append([{"text": "🗑 Xoá lẻ (nhập tên)", "callback_data": "tgt_del_manual"}, {"text": "🔙 Quay lại", "callback_data": "main"}])
    return kb

def _match_target(target, nhập):
    t = str(target or "").strip()
    q = str(nhập or "").strip()
    if not t or not q: return False
    if t == q or t.lower() == q.lower(): return True
    v_t = _làm_sạch(t, "video")
    là_video_t = ("/video/" in t) or t.isdigit()
    if "/video/" in q or (q.isdigit() and là_video_t and len(q) >= 6):
        v_q = _làm_sạch(q, "video")
        return bool(v_q and v_t and v_q == v_t and là_video_t)
    if là_video_t: return False
    u_q = _làm_sạch(q, "user").lower()
    u_t = _làm_sạch(t, "user").lower()
    return bool(u_q and u_t and u_q == u_t)

def xoá_target(text):
    """Xoá các target khớp text (mỗi dòng / dấu phẩy 1 target). Trả về (đã xoá, không khớp)."""
    phần = [p.strip() for p in re.split(r"[\n,;]+", text) if p.strip()]
    if not phần: return [], []
    đã, giữ, dùng = [], [], [False] * len(phần)
    for x in state["targets"]:
        hit = False
        for i, p in enumerate(phần):
            if _match_target(x, p):
                hit = True; dùng[i] = True; break
        if hit: đã.append(x)
        else: giữ.append(x)
    không = [p for i, p in enumerate(phần) if not dùng[i]]
    if đã:
        state["targets"] = giữ
        for x in đã:
            state["next_at"].pop(x, None)
        save_state()
    return đã, không

def xoá_key_solver(text):
    """Xoá key theo số thứ tự (1-based), key đầy đủ hoặc tiền tố (>=6 ký tự). Trả về (đã xoá, không tìm)."""
    with key_lock:
        ks = _solver_keys()
        dead = _key_dead()
        phần = [p.strip() for p in re.split(r"[\s,;]+", text) if p.strip()]
        chọn, không = [], []
        for p in phần:
            k = None
            if p.isdigit() and 1 <= int(p) <= len(ks):
                k = ks[int(p) - 1]
            elif p in ks:
                k = p
            else:
                khớp = [x for x in ks if x.startswith(p) and len(p) >= 6]
                if len(khớp) == 1: k = khớp[0]
            if k is None: không.append(p)
            elif k not in chọn: chọn.append(k)
        for k in chọn:
            if k in ks: ks.remove(k)
            dead.pop(k, None)
        if state.get("solver_key") in chọn:
            còn = [x for x in ks if x not in dead]
            state["solver_key"] = còn[0] if còn else (ks[0] if ks else "")
        save_state()
    return chọn, không

def solver_screen_text(ok, res):
    ks = _solver_keys()
    dead = _key_dead()
    cur = state.get("solver_key") or ""
    còn = [k for k in ks if k not in dead]
    L = ["🔑 <b>Key SolverCF</b>", ""]
    L.append(f"Key đang dùng: <code>{_mask_key(cur) if cur else '(trống)'}</code>")
    if ok:
        L.append(f"Số dư: 💰 <b>${res:.4f}</b> (~{int(res/NGƯỠNG_TOKEN)} token)")
    else:
        L.append(f"⚠️ Lỗi: <code>{str(res)[:200]}</code>")
    L.append("")
    L.append(f"📦 <b>Danh sách key: {len(ks)}</b> — còn lượt {len(còn)}")
    for i, k in enumerate(ks[:10]):
        if k == cur: nhãn = "👉 đang dùng"
        elif k in dead: nhãn = "❌ hết lượt/lỗi"
        else: nhãn = "⚪ chờ"
        L.append(f"{i+1}. <code>{_mask_key(k)}</code> — {nhãn}")
    if len(ks) > 10: L.append(f"... +{len(ks)-10} key nữa")
    if len(ks) > 1: L.append("\n<i>Key hết lượt sẽ tự nhảy sang key kế.</i>")
    return "\n".join(L)

# ================== HANDLERS ==================
conv = {}

def handle_message(msg):
    cid = msg.get("chat", {}).get("id")
    if cid != ADMIN_ID: return
    text = (msg.get("text") or "").strip()

    if text in ("/start", "/menu"):
        conv.pop(cid, None)
        send(cid, menu_text(), kb_main())
        return

    c = conv.get(cid)
    if not c:
        send(cid, menu_text(), kb_main())
        return

    w = c.get("waiting")

    if w == "buff_one_target":
        c["data"]["target"] = text
        c["waiting"] = "buff_one_service"
        send(cid, f"🎯 Target: <b>{text}</b>\nChọn loại buff:", kb_service())
        return

    if w == "new_solver_key":
        ks = _solver_keys()
        if text and text not in ks: ks.append(text)
        if text: _key_dead().pop(text, None)
        state["solver_key"] = text
        save_state()
        ok, res = solver_balance()
        if ok:
            send(cid, f"✅ Đã lưu key. Số dư: ${res:.4f} (~{int(res/0.0009)} token)", kb_main())
        else:
            send(cid, f"❌ Đã lưu key nhưng kiểm tra lỗi:\n<code>{res}</code>", kb_main())
        conv.pop(cid, None)
        return

    if w == "add_solver_keys":
        if text.upper() in ("END", "XONG"):
            ks = _solver_keys()
            còn = [k for k in ks if k not in _key_dead()]
            send(cid, f"✅ Đã lưu danh sách. Tổng <b>{len(ks)}</b> key, còn lượt <b>{len(còn)}</b>.\n"
                      f"Key đang dùng: <code>{_mask_key(state.get('solver_key'))}</code>", kb_main())
            conv.pop(cid, None)
            return
        ks = _solver_keys()
        thêm = 0
        for k in re.split(r"[\s,;]+", text):
            k = k.strip()
            if k and k not in ks:
                ks.append(k); _key_dead().pop(k, None); thêm += 1
        if not state.get("solver_key") and ks:
            state["solver_key"] = ks[0]
        save_state()
        send(cid, f"➕ Đã thêm {thêm} key. Tổng: {len(ks)} key.\nDán tiếp hoặc gõ <b>END</b>.")
        return

    if w == "add_targets":
        if text.upper() == "END":
            send(cid, f"✅ Đã thêm. Tổng: {len(state['targets'])} target", kb_main())
            conv.pop(cid, None)
        else:
            if text not in state["targets"]:
                state["targets"].append(text); save_state()
            send(cid, f"➕ Đã thêm. Tổng: {len(state['targets'])}")
        return

    if w == "del_targets":
        if text.upper() in ("END", "XONG"):
            send(cid, f"✅ Xong. Còn <b>{len(state['targets'])}</b> target.", kb_main())
            conv.pop(cid, None)
            return
        đã, không = xoá_target(text)
        msg = f"🗑 Đã xoá {len(đã)}" + (": " + ", ".join(đã[:10]) if đã else "") + f"\nCòn <b>{len(state['targets'])}</b> target."
        if không: msg += "\n❌ Không thấy: " + ", ".join(không[:10])
        msg += "\nGửi tiếp để xoá nữa, hoặc gõ <b>END</b>."
        send(cid, msg)
        return

    if w == "del_solver_keys":
        if text.upper() in ("END", "XONG"):
            send(cid, f"✅ Xong. Còn <b>{len(_solver_keys())}</b> key.", kb_main())
            conv.pop(cid, None)
            return
        đã, không = xoá_key_solver(text)
        msg = f"🗑 Đã xoá {len(đã)} key" + (": " + ", ".join(_mask_key(k) for k in đã[:10]) if đã else "")
        if không: msg += "\n❌ Không thấy: " + ", ".join(không[:10])
        msg += f"\nCòn <b>{len(_solver_keys())}</b> key. Gửi tiếp hoặc gõ <b>END</b>."
        send(cid, msg)
        return

    if w == "add_proxies":
        if text.upper() == "END":
            send(cid, f"✅ Đã thêm. Tổng: {len(state['proxies'])} proxy", kb_main())
            conv.pop(cid, None)
        else:
            if _parse_proxy(text) and text not in state["proxies"]:
                state["proxies"].append(text); save_state()
            send(cid, f"➕ Đã thêm. Tổng: {len(state['proxies'])}")
        return

    send(cid, menu_text(), kb_main())

def handle_callback(cb):
    cid = cb.get("from", {}).get("id")
    mid = cb.get("message", {}).get("message_id")
    data = cb.get("data", "")
    cb_id = cb.get("id")

    if cid != ADMIN_ID: ack(cb_id); return

    if data == "main":
        conv.pop(cid, None); ack(cb_id)
        edit(cid, mid, menu_text(), kb_main())

    elif data == "run":
        ok, msg = start_worker()
        ack(cb_id, msg if not ok else "Đã bắt đầu")
        edit(cid, mid, menu_text() + f"\n<b>{msg}</b>", kb_main())

    elif data == "stop":
        stop_worker(); ack(cb_id, "Đang dừng...")
        edit(cid, mid, menu_text(), kb_main())

    elif data == "status":
        ack(cb_id)
        edit(cid, mid, menu_text(), kb_main())

    elif data == "service":
        ack(cb_id)
        edit(cid, mid, "🎯 <b>Chọn loại buff cho worker treo</b>:", kb_service())

    elif data == "one":
        conv[cid] = {"waiting": "buff_one_target", "data": {"service": None, "target": None}}
        ack(cb_id)
        edit(cid, mid,
             "🔥 <b>Buff 1 acc</b>\n\nNhập <b>username TikTok</b> hoặc <b>link video</b>:",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])

    elif data.startswith("svc:"):
        svc = data.split(":", 1)[1]
        if svc not in DỊCH_VỤ: ack(cb_id, "Loại không hợp lệ"); return
        c = conv.get(cid) or {}
        d = c.get("data", {})
        target = d.get("target")
        if not target:
            state["service"] = svc
            save_state()
            ack(cb_id, f"Đã chọn {DỊCH_VỤ[svc][5]}")
            edit(cid, mid, menu_text(), kb_main())
            return
        ack(cb_id, "Đang chạy...")
        edit(cid, mid, f"⏳ Đang buff <b>{target}</b>\nLoại: {DỊCH_VỤ[svc][5]}\nChờ ~20s...", None)
        def run_now():
            if not state["proxies"]:
                send(cid, "❌ Chưa có proxy. Vào 🌐 Proxy thêm", kb_main()); return
            if not state.get("solver_key"):
                send(cid, "❌ Chưa có key SolverCF. Vào 🔑 Solver key", kb_main()); return
            try:
                ok, note = chạy_1(svc, target, state["proxies"][0])
            except Exception as e:
                ok, note = False, f"{type(e).__name__}: {e}"
            if ok:
                stats["ok"] += 1
                state["next_at"][target] = time.time() + COOLDOWN_OK
                add_log(f"✅ {target} (1 acc)")
                save_state()
                send(cid, f"✅ <b>{target}</b>\n{note[:200]}", kb_main())
            else:
                stats["fail"] += 1
                add_log(f"❌ {target} (1 acc): {note[:100]}")
                send(cid, f"❌ <b>{target}</b>\n{note[:200]}", kb_main())
        threading.Thread(target=run_now, daemon=True).start()
        conv.pop(cid, None)

    elif data == "targets":
        ack(cb_id)
        edit(cid, mid, targets_screen_text(), kb_targets())

    elif data.startswith("tgt_del:"):
        try: i = int(data.split(":", 1)[1])
        except ValueError: ack(cb_id, "Lỗi"); return
        t = state["targets"]
        if 0 <= i < len(t):
            x = t.pop(i)
            state["next_at"].pop(x, None)
            save_state()
            ack(cb_id, f"Đã xoá {x}"[:190])
        else:
            ack(cb_id, "Không tìm thấy target")
        edit(cid, mid, targets_screen_text(), kb_targets())

    elif data == "tgt_del_manual":
        conv[cid] = {"waiting": "del_targets", "data": {}}
        ack(cb_id)
        edit(cid, mid,
             "🗑 <b>Xoá lẻ target</b>\n\nGửi username / link cần xoá (nhiều cái thì mỗi dòng 1 cái).\nXong gõ <b>END</b>.",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])

    elif data == "tgt_add":
        conv[cid] = {"waiting": "add_targets", "data": {}}
        ack(cb_id)
        edit(cid, mid,
             "📋 <b>Thêm targets</b>\n\nDán nhiều dòng, mỗi dòng 1 username/link.\nXong gõ <b>END</b>.",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])

    elif data == "tgt_clear":
        state["targets"] = []; save_state()
        ack(cb_id, "Đã xoá hết")
        edit(cid, mid, menu_text(), kb_main())

    elif data == "proxies":
        ack(cb_id)
        p = state["proxies"]
        txt = f"🌐 <b>Proxies ({len(p)})</b>\n\n" + ("\n".join(f"• {x[:60]}" for x in p[:10]) or "(trống)")
        kb = [
            [{"text": "➕ Thêm", "callback_data": "prx_add"}, {"text": "🗑 Xoá hết", "callback_data": "prx_clear"}],
            [{"text": "🧪 Test", "callback_data": "prx_test"}],
            [{"text": "🔙 Quay lại", "callback_data": "main"}],
        ]
        edit(cid, mid, txt, kb)

    elif data == "prx_add":
        conv[cid] = {"waiting": "add_proxies", "data": {}}
        ack(cb_id)
        edit(cid, mid,
             "🌐 <b>Thêm proxies</b>\n\nDán mỗi dòng 1 proxy dạng <code>host:port:user:pass</code>.\nXong gõ <b>END</b>.",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])

    elif data == "prx_clear":
        state["proxies"] = []; save_state()
        ack(cb_id, "Đã xoá hết")
        edit(cid, mid, menu_text(), kb_main())

    elif data == "prx_test":
        ack(cb_id, "Đang test...")
        def do_test():
            lines = [f"🧪 <b>Test proxies ({len(state['proxies'])})</b>\n"]
            alive = 0
            for pl in state["proxies"]:
                p = _parse_proxy(pl)
                if not p:
                    lines.append(f"❌ {pl[:40]} — format lỗi"); continue
                try:
                    purl, _ = _sticky(p, "%08x" % random.getrandbits(32))
                    r = requests.get("http://ip-api.com/json/?fields=query,countryCode",
                                     proxies={"http": purl, "https": purl}, timeout=15, verify=False)
                    j = r.json()
                    lines.append(f"✅ {p['host']} — IP {j.get('query')} ({j.get('countryCode')})")
                    alive += 1
                except Exception as e:
                    lines.append(f"❌ {p['host']} — {type(e).__name__}")
            lines.append(f"\nSống: {alive}/{len(state['proxies'])}")
            if alive == 0:
                lines.append("⚠️ Hết proxy sống — thêm cái mới vào 🌐 Proxy")
            send(cid, "\n".join(lines), kb_main())
        threading.Thread(target=do_test, daemon=True).start()

    elif data == "solver":
        ack(cb_id, "Đang kiểm tra...")
        ok, res = solver_balance()
        edit(cid, mid, solver_screen_text(ok, res), kb_solver())

    elif data.startswith("key_del:"):
        try: i = int(data.split(":", 1)[1])
        except ValueError: ack(cb_id, "Lỗi"); return
        with key_lock:
            ks = _solver_keys()
            if not (0 <= i < len(ks)):
                ack(cb_id, "Không tìm thấy key"); return
            k = ks.pop(i)
            _key_dead().pop(k, None)
            if state.get("solver_key") == k:
                còn = [x for x in ks if x not in _key_dead()]
                state["solver_key"] = còn[0] if còn else (ks[0] if ks else "")
            save_state()
        ack(cb_id, f"Đã xoá key {_mask_key(k)}")
        ok, res = solver_balance()
        edit(cid, mid, solver_screen_text(ok, res), kb_solver())

    elif data == "key_del_manual":
        conv[cid] = {"waiting": "del_solver_keys", "data": {}}
        ack(cb_id)
        edit(cid, mid,
             "🗑 <b>Xoá lẻ key SolverCF</b>\n\n"
             "Gửi số thứ tự (vd: 2) hoặc key cần xoá — nhiều cái thì cách nhau bằng dấu cách / xuống dòng.\n"
             "Xong gõ <b>END</b>.",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])

    elif data == "solver_add":
        conv[cid] = {"waiting": "add_solver_keys", "data": {}}
        ack(cb_id)
        edit(cid, mid,
             "🔑 <b>Thêm nhiều key SolverCF</b>\n\n"
             "Dán mỗi dòng 1 key (hoặc cách nhau bằng dấu cách / dấu phẩy).\n"
             "Xong gõ <b>END</b>.\n\n"
             f"Đang có: <b>{len(_solver_keys())}</b> key",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])

    elif data == "solver_next":
        if _rotate_key(reason=""):
            ack(cb_id, "Đã chuyển key kế")
            ok, res = solver_balance()
            edit(cid, mid, solver_screen_text(ok, res), kb_solver())
        else:
            ack(cb_id, "Không còn key khác để chuyển")

    elif data == "solver_set":
        conv[cid] = {"waiting": "new_solver_key", "data": {}}
        ack(cb_id)
        edit(cid, mid, "🔑 <b>Nhập key SolverCF mới</b>:", [[{"text": "🔙 Huỷ", "callback_data": "main"}]])

    elif data == "log":
        ack(cb_id)
        log_txt = "\n".join(f"• {x}" for x in state.get("log", [])[-10:]) or "(chưa có log)"
        edit(cid, mid, f"📜 <b>Log gần nhất</b>\n\n{log_txt}", [[{"text": "🔙 Quay lại", "callback_data": "main"}]])

    else:
        ack(cb_id)

# ================== POLLING ==================
def poll_loop():
    print("▶ Bot polling...")
    while True:
        try:
            j = tg("getUpdates", offset=state.get("offset", 0), timeout=25)
            if not j.get("ok"):
                time.sleep(3); continue
            for u in j.get("result", []):
                state["offset"] = u["update_id"] + 1
                save_state()
                if "message" in u: handle_message(u["message"])
                elif "callback_query" in u: handle_callback(u["callback_query"])
        except Exception as e:
            print(f"[poll] lỗi: {e}")
            time.sleep(3)

# ================== HEALTHCHECK (Render) ==================
class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"ok")
    def log_message(self, *a): pass

def start_healthcheck():
    try:
        srv = HTTPServer(("0.0.0.0", PORT), Health)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        print(f"▶ Healthcheck on 0.0.0.0:{PORT}")
    except Exception as e:
        print(f"[health] lỗi: {e}")

# ================== START ==================
def startup_check():
    j = tg("getMe")
    if not j.get("ok"):
        print("❌ BOT_TOKEN sai:", j); sys.exit(1)
    print(f"✅ Bot: @{j['result']['username']}")
    ok, bal = solver_balance()
    msg = "🤖 <b>Bot đã online</b>\n\n"
    if ok: msg += f"SolverCF: 💰 ${bal:.4f} (~{int(bal/0.0009)} token)\n"
    elif state.get("solver_key"): msg += f"⚠️ SolverCF lỗi: {str(bal)[:100]}\n"
    else: msg += "⚠️ Chưa có key SolverCF — bấm 🔑 Solver key\n"
    _ks = _solver_keys(); _còn = [k for k in _ks if k not in _key_dead()]
    msg += f"Keys: {len(_còn)}/{len(_ks)} còn lượt\n"
    msg += f"Proxy: {len(state['proxies'])} cái\nTargets: {len(state['targets'])} acc"
    send(ADMIN_ID, msg, kb_main())

if __name__ == "__main__":
    load_state()
    start_healthcheck()
    startup_check()
    poll_loop()
