#!/usr/bin/env python3
# bot.py v2 — Telegram bot Buff TikTok
# Multi-provider (TikFollowers / TikFames / Leofame) + SolverCF + auto-fallback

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
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
COOLDOWN_OK = 15 * 60
COOLDOWN_FAIL = 5 * 60
NGƯỠNG_TOKEN = 0.0009

# ================== PROVIDERS ==================
PROVIDERS = {
    "tikfollowers": {
        "name": "TikFollowers",
        "short": "TF",
        "emoji": "⚡",
        "base": "https://tikfollowers.com",
        "landings": {
            "followers": "/free-tiktok-followers",
            "likes": "/free-tiktok-like",
            "views": "/free-tiktok-video-views",
            "saves": "/free-tiktok-video-saves",
            "shares": "/free-tiktok-video-shares",
            "comments": "/free-tiktok-comments",
        },
        "needs_turnstile": True,
        "default_sitekey": "0x4AAAAAAG_jpXIdDZYT0yVP",
        "kinds": ["followers", "likes", "views", "saves", "shares", "comments"],
    },
    "tikfames": {
        "name": "TikFames",
        "short": "FM",
        "emoji": "🔥",
        "base": "https://tikfames.com",
        "landings": {
            "followers": "/free-tiktok-fans",
            "likes": "/free-tiktok-likes",
            "views": "/free-tiktok-video-views",
        },
        "needs_turnstile": True,
        "default_sitekey": "",
        "kinds": ["followers", "likes", "views"],
    },
    "leofame": {
        "name": "Leofame",
        "short": "LF",
        "emoji": "🎭",
        "base": "https://leofame.com",
        "landings": {
            "followers": "/free-tiktok-followers",
            "likes": "/free-tiktok-likes",
            "views": "/free-tiktok-views",
        },
        "needs_turnstile": False,
        "default_sitekey": "",
        "kinds": ["followers", "likes", "views"],
    },
}

# ================== SERVICES ==================
DỊCH_VỤ = {
    "followers": ("followers", "/free-tiktok-followers",   "getUserDetails", "followers", "user",  "Tăng Follow"),
    "likes":     ("likes",     "/free-tiktok-like",        "videoDetails",   "likes",     "video", "Tăng Like"),
    "views":     ("views",     "/free-tiktok-video-views", "videoDetails",   "views",     "video", "Tăng View"),
    "saves":     ("saves",     "/free-tiktok-video-saves", "videoDetails",   "saves",     "video", "Tăng Lưu"),
    "shares":    ("shares",    "/free-tiktok-video-shares","videoDetails",   "shares",    "video", "Tăng Share"),
    "comments":  ("comments",  "/free-tiktok-comments",    "videoDetails",   "comments",  "video", "Tăng Comment"),
}

# ================== STATE ==================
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
    # NEW v2
    state.setdefault("provider", "tikfollowers")
    state.setdefault("auto_fallback", True)
    state.setdefault("sitekey_cache", {})
    print(f"📂 Data dir: {DATA_DIR} | targets={len(state['targets'])} proxies={len(state['proxies'])} provider={state['provider']} key={'có' if state['solver_key'] else 'trống'}")

def save_state():
    with save_lock:
        tmp = STATE_FILE + ".tmp"
        json.dump(state, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_FILE)

def add_log(msg):
    state["log"].append(f"{time.strftime('%H:%M:%S')} {msg}")
    state["log"] = state["log"][-50:]
    save_state()

# ================== PROVIDER HELPERS ==================
_provider_failures = {}  # {(prov, svc): until_ts}

def _mark_provider_failed(prov, svc, duration=300):
    _provider_failures[(prov, svc)] = time.time() + duration

def _provider_failed(prov, svc):
    return _provider_failures.get((prov, svc), 0) > time.time()

def _clear_provider_failed(prov, svc):
    _provider_failures.pop((prov, svc), None)

def _is_turnstile_sitekey(v):
    s = (v or "").strip()
    return s.startswith("0x4A") or s.startswith("0x1") or s.startswith("1x000")

def _sitekey_for(prov_key):
    cache = state.get("sitekey_cache", {})
    if cache.get(prov_key): return cache[prov_key]
    pconf = PROVIDERS.get(prov_key, {})
    return pconf.get("default_sitekey", "") or ""

def _cache_sitekey(prov_key, sitekey):
    if not sitekey: return
    cache = state.setdefault("sitekey_cache", {})
    if cache.get(prov_key) != sitekey:
        cache[prov_key] = sitekey
        save_state()

def _provider_chain(svc_key):
    current = state.get("provider") or "tikfollowers"
    auto_fb = state.get("auto_fallback", True)
    supporting = [p for p in PROVIDERS if svc_key in PROVIDERS[p]["kinds"]]
    chain = []
    if current in supporting:
        chain.append(current)
    if auto_fb:
        for p in supporting:
            if p not in chain:
                chain.append(p)
    filtered = [p for p in chain if not _provider_failed(p, svc_key)]
    return filtered if filtered else chain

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
            send_alert(f"🔁 <b>Tự chuyển key SolverCF</b> (key cũ hết lượt/lỗi)\n→ Key #{stt} <code>{_mask_key(nxt)}</code> ({len(còn)}/{len(ks)} còn lượt)")
        else:
            send_alert(f"🔁 <b>Đã chuyển key SolverCF</b>\n→ Key #{stt} <code>{_mask_key(nxt)}</code> ({len(còn)}/{len(ks)} còn lượt)")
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
            if _rotate_key(bad=key, reason="hết lượt ($%.4f)" % res):
                continue
            return False, "tất cả key đều hết lượt"
        if _key_err(res):
            if _rotate_key(bad=key, reason=str(res)[:80]):
                continue
            return False, "tất cả key đều lỗi/hết lượt"
        return False, res
    return False, "không còn key khả dụng"

def _giải_captcha(trang, proxy_solver, sitekey, base_url):
    task = {
        "type": "TurnstileTask",
        "websiteUrl": base_url + trang,
        "websiteKey": sitekey,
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

def _gọi_api(sess, base_url, trang, đường, dữ_liệu, proxy_solver, sitekey, prov_key=None):
    """Call /api/token → solve captcha → POST endpoint. Auto-cache sitekey."""
    for thử in range(3):
        rt = sess.get(base_url + "/api/token", params={"scope": "tools"},
                      headers={"Referer": base_url + trang}, timeout=20)
        # Sitekey from header (case-insensitive via .get)
        hc_hdr = rt.headers.get("X-Human-Check") or rt.headers.get("x-human-check") or ""
        if _is_turnstile_sitekey(hc_hdr) and hc_hdr != sitekey:
            sitekey = hc_hdr
            if prov_key: _cache_sitekey(prov_key, hc_hdr)
        thẻ = ""
        try: thẻ = rt.json().get("token", "")
        except: pass
        if not thẻ: return None, "không lấy được thẻ tạm"
        
        mã = ""
        if sitekey:
            try:
                mã = _giải_captcha(trang, proxy_solver, sitekey, base_url)
            except Exception as e:
                return None, f"captcha: {e}"
        
        headers = {
            "content-type": "application/json",
            "x-requested-with": "XMLHttpRequest",
            "X-Request-Token": thẻ,
            "Origin": base_url, "Referer": base_url + trang,
        }
        if mã: headers["X-Human-Check"] = mã
        
        r = sess.post(base_url + đường, json=dữ_liệu, headers=headers, timeout=30)
        
        # Sitekey from error response too
        hc_hdr2 = r.headers.get("X-Human-Check") or r.headers.get("x-human-check") or ""
        if _is_turnstile_sitekey(hc_hdr2) and hc_hdr2 != sitekey:
            sitekey = hc_hdr2
            if prov_key: _cache_sitekey(prov_key, hc_hdr2)
        
        if r.status_code == 200: return r, None
        mã_lỗi = ""
        try: mã_lỗi = str(r.json().get("code", ""))
        except: pass
        if mã_lỗi == "human_check" or mã_lỗi.startswith("token_"):
            continue
        if r.status_code == 429:
            time.sleep(4); continue
        return r, f"HTTP {r.status_code}: {r.text[:120]}"
    return None, "thử 3 lần vẫn lỗi"

def _làm_sạch(target, mode):
    target = target.strip()
    if mode == "user":
        m = re.search(r'tiktok\.com/@([A-Za-z0-9._]+)', target)
        return m.group(1) if m else target.lstrip("@")
    m = re.search(r'/video/(\d+)', target)
    return m.group(1) if m else target

def _parse_target_full(raw, mode):
    raw = raw.strip()
    username = ""
    aweme_id = ""
    if "tiktok.com" in raw.lower() or raw.startswith("http"):
        m_u = re.search(r'tiktok\.com/@([A-Za-z0-9._]+)', raw)
        if m_u: username = m_u.group(1)
        m_v = re.search(r'/video/(\d+)', raw)
        if m_v: aweme_id = m_v.group(1)
    else:
        if raw.isdigit() and len(raw) >= 10:
            aweme_id = raw
        else:
            username = raw.lstrip("@")
    return username, aweme_id

def _chạy_turnstile(prov_key, svc_key, target_gốc, proxy_line):
    pconf = PROVIDERS[prov_key]
    base_url = pconf["base"]
    loại, _, kiểu_search, tool, mode, _ = DỊCH_VỤ[svc_key]
    trang = pconf["landings"].get(svc_key, "")
    if not trang: return False, f"no landing for {svc_key}"
    
    proxy = _parse_proxy(proxy_line)
    if not proxy: return False, "proxy không hợp lệ"
    sid = "%08x" % random.getrandbits(32)
    proxy_http, proxy_solver = _sticky(proxy, sid)

    sess = requests.Session()
    sess.trust_env = False; sess.verify = False
    sess.proxies = {"http": proxy_http, "https": proxy_http}
    sess.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})

    sitekey = _sitekey_for(prov_key)
    
    # FAST PATH: direct /api/process
    username, aweme_id = _parse_target_full(target_gốc, mode)
    direct_payload = None
    if mode == "user" and username:
        direct_payload = {"type": loại, "username": username}
    elif mode == "video" and aweme_id:
        direct_payload = {"type": loại, "aweme_id": aweme_id}
        if username: direct_payload["username"] = username
    
    if direct_payload:
        r2, lỗi2 = _gọi_api(sess, base_url, trang, "/api/process", direct_payload,
                            proxy_solver, sitekey, prov_key)
        if r2 and r2.status_code == 200:
            return True, r2.text[:100]
        if r2 and r2.status_code == 400:
            try:
                j = r2.json()
                ec = str(j.get("code", "")).lower()
                em = str(j.get("message", "")).lower()
                if not ("ticket" in ec or "ticket" in em):
                    return False, f"process 400: {r2.text[:120]}"
            except: pass
        elif r2 is None:
            return False, "process: " + str(lỗi2)
    
    # OLD FLOW: search → process
    target = _làm_sạch(target_gốc, mode)
    sitekey = _sitekey_for(prov_key)
    r, lỗi = _gọi_api(sess, base_url, trang, "/api/search",
                      {"input": target, "type": kiểu_search, "tool": tool},
                      proxy_solver, sitekey, prov_key)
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

    sitekey = _sitekey_for(prov_key)
    r2, lỗi2 = _gọi_api(sess, base_url, trang, "/api/process", payload,
                        proxy_solver, sitekey, prov_key)
    if not r2: return False, "process: " + str(lỗi2)
    if r2.status_code == 200: return True, r2.text[:100]
    return False, f"process HTTP {r2.status_code}: {r2.text[:120]}"

def _chạy_leofame(prov_key, svc_key, target_gốc, proxy_line):
    pconf = PROVIDERS[prov_key]
    base_url = pconf["base"]
    trang = pconf["landings"].get(svc_key, "")
    if not trang: return False, f"Leofame không hỗ trợ {svc_key}"
    
    loại, _, _, _, mode, _ = DỊCH_VỤ[svc_key]
    raw = target_gốc.strip()
    
    if mode == "user":
        m = re.search(r'tiktok\.com/@([A-Za-z0-9._]+)', raw)
        link = m.group(1) if m else raw.lstrip("@")
        if not link: return False, "Leofame: thiếu username"
    else:
        if raw.startswith("http"):
            link = raw
        else:
            aweme = _làm_sạch(raw, "video")
            if aweme.isdigit() and len(aweme) >= 10:
                link = f"https://www.tiktok.com/@x/video/{aweme}"
            else:
                return False, "Leofame cần URL video"
    
    proxy = _parse_proxy(proxy_line)
    if not proxy: return False, "proxy không hợp lệ"
    sid = "%08x" % random.getrandbits(32)
    proxy_http, _ = _sticky(proxy, sid)
    
    sess = requests.Session()
    sess.trust_env = False; sess.verify = False
    sess.proxies = {"http": proxy_http, "https": proxy_http}
    sess.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    
    page_url = base_url + trang
    try:
        r = sess.get(page_url, timeout=(5.0, 20.0),
                     headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"})
    except Exception as e:
        return False, f"GET fail: {e}"
    if not r.ok: return False, f"GET HTTP {r.status_code}"
    
    m = re.search(r'name="token"\s+value="([0-9a-fA-F]+)"', r.text)
    if not m: m = re.search(r"var token\s*=\s*'([0-9a-fA-F]+)'", r.text)
    if not m: return False, "Leofame: không tìm thấy form token"
    form_token = m.group(1)
    
    data = {
        "token": form_token,
        "timezone_offset": "UTC+07:00",
        "timezone_offset_2": "abcd",
        "free_link": link,
        "quantity": "20",
    }
    
    post_url = base_url + trang + "?api=1&vip=1"
    try:
        r2 = sess.post(post_url, data=data,
                       headers={
                           "X-Requested-With": "XMLHttpRequest",
                           "Accept": "application/json, text/javascript, */*; q=0.01",
                           "Referer": page_url,
                           "Origin": base_url,
                           "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                       },
                       timeout=(5.0, 30.0))
    except Exception as e:
        return False, f"POST fail: {e}"
    
    try: j = r2.json()
    except: return False, f"Leofame non-json HTTP {r2.status_code}"
    
    if j.get("success"):
        return True, f"Leofame ok: {str(j)[:100]}"
    err = j.get("error") or j.get("message") or "unknown"
    return False, f"Leofame: {err}"

def chạy_1_provider(prov_key, svc_key, target_gốc, proxy_line):
    pconf = PROVIDERS[prov_key]
    if svc_key not in pconf["kinds"]:
        return False, f"{pconf['name']} không hỗ trợ {svc_key}"
    if pconf["needs_turnstile"]:
        return _chạy_turnstile(prov_key, svc_key, target_gốc, proxy_line)
    return _chạy_leofame(prov_key, svc_key, target_gốc, proxy_line)

def chạy_1_full(svc_key, target_gốc, proxy_line):
    chain = _provider_chain(svc_key)
    if not chain:
        return False, f"không provider nào hỗ trợ {svc_key}", "?"
    last_err = ""
    for prov in chain:
        try:
            ok, note = chạy_1_provider(prov, svc_key, target_gốc, proxy_line)
        except Exception as e:
            ok, note = False, f"{type(e).__name__}: {e}"
        if ok:
            _clear_provider_failed(prov, svc_key)
            return True, f"[{PROVIDERS[prov]['short']}] {note}", prov
        low = str(note).lower()
        if any(w in low for w in ("wait", "hour", "limit", "cooldown", "hết lượt")):
            _mark_provider_failed(prov, svc_key, 300)
        last_err = f"[{PROVIDERS[prov]['short']}] {note}"
    return False, last_err or "all providers failed", chain[-1]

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
    svc = state["service"]
    chain = _provider_chain(svc)
    if not chain:
        return False, f"Không provider nào hỗ trợ {svc}"
    needs_key = any(PROVIDERS[p]["needs_turnstile"] for p in chain)
    if needs_key and not state.get("solver_key"):
        return False, "Chưa có key SolverCF — vào 🔑 Solver key"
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
            ok, note, prov_used = chạy_1_full(state["service"], target, proxy)
        except Exception as e:
            ok, note, prov_used = False, f"{type(e).__name__}: {e}", "?"
        if ok:
            stats["ok"] += 1
            state["next_at"][target] = time.time() + COOLDOWN_OK
            add_log(f"✅ {target} [{prov_used}]: OK")
            send(ADMIN_ID, f"✅ <b>{target}</b>\n<code>{prov_used}</code> · {note[:150]}")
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

def download_telegram_file(file_id):
    try:
        info = tg("getFile", file_id=file_id)
        if not info.get("ok"): return None, "getFile failed"
        fp = info["result"]["file_path"]
        url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{fp}"
        r = requests.get(url, timeout=30)
        if not r.ok: return None, f"download HTTP {r.status_code}"
        return r.content, None
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"

def parse_keys_txt(text):
    keys = []
    seen = set()
    for line in text.splitlines():
        m = re.search(r'client[_\s]*key\s*:\s*([A-Za-z0-9_-]{20,})', line, re.I)
        if m:
            k = m.group(1).strip()
            if k not in seen:
                keys.append(k); seen.add(k)
    if keys: return keys
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#') or line.startswith('=') or line.startswith('-'): continue
        if re.match(r'^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$', line, re.I):
            if line not in seen: keys.append(line); seen.add(line)
        elif re.match(r'^[A-Za-z0-9_-]{16,}$', line):
            if line not in seen: keys.append(line); seen.add(line)
    return keys

def _import_keys(keys):
    ks = _solver_keys()
    dead = _key_dead()
    added = dup = 0
    for k in keys:
        k = k.strip()
        if not k: continue
        if k in ks: dup += 1; continue
        ks.append(k); dead.pop(k, None); added += 1
    if not state.get("solver_key") and ks:
        state["solver_key"] = ks[0]
    save_state()
    return added, dup

# ================== MENUS ==================
def kb_main():
    cur_prov = state.get("provider", "tikfollowers")
    prov_short = PROVIDERS[cur_prov]["short"]
    return [
        [{"text": "▶️ Chạy treo", "callback_data": "run"}, {"text": "⏹ Dừng", "callback_data": "stop"}],
        [{"text": "🔥 Buff 1 acc", "callback_data": "one"}, {"text": "📊 Trạng thái", "callback_data": "status"}],
        [{"text": "🎯 Loại buff", "callback_data": "service"}, {"text": f"⚡ Provider · {prov_short}", "callback_data": "providers"}],
        [{"text": "📋 Targets", "callback_data": "targets"}, {"text": "🌐 Proxy", "callback_data": "proxies"}],
        [{"text": "🔑 Solver key", "callback_data": "solver"}, {"text": "📜 Log", "callback_data": "log"}],
    ]

def menu_text():
    bal = state["balance_cache"].get("balance", 0)
    run_txt = "🟢 Đang chạy" if is_running() else "🔴 Tắt"
    cur_prov = state.get("provider", "tikfollowers")
    pconf = PROVIDERS.get(cur_prov, {})
    prov_name = pconf.get("name", cur_prov)
    prov_emoji = pconf.get("emoji", "?")
    svc_short = DỊCH_VỤ.get(state["service"], ("","","","","","?"))[5]
    fb = state.get("auto_fallback", True)
    keys = _solver_keys()
    dead = _key_dead()
    key_alive = len([k for k in keys if k not in dead])
    cur_target = stats['current'] or '—'
    if len(cur_target) > 32: cur_target = cur_target[:29] + "…"
    return "\n".join([
        "<b>⚡ BUFF TIKTOK</b>  <code>v2.0</code>",
        "<i>Multi-provider · Auto-fallback</i>",
        "",
        "━━━━━━━━━━━━━━━━━━━━",
        "<b>📊 STATUS</b>",
        f"├ Trạng thái: <b>{run_txt}</b>",
        f"├ Provider: <b>{prov_emoji} {prov_name}</b>",
        f"├ Loại buff: <b>{svc_short}</b>",
        f"├ Đã buff: <b>✅ {stats['ok']}</b> · <b>❌ {stats['fail']}</b>",
        f"└ Đang chạy: <code>{cur_target}</code>",
        "",
        "<b>💰 SOLVERCF</b>",
        f"├ Balance: <b>${bal:.4f}</b>",
        f"├ Token ước: <b>~{int(bal/NGƯỠNG_TOKEN)}</b>",
        f"└ Keys: <b>{key_alive}/{len(keys)}</b> còn lượt",
        "",
        "<b>📦 DATA</b>",
        f"├ Targets: <b>{len(state['targets'])}</b>",
        f"├ Proxies: <b>{len(state['proxies'])}</b>",
        f"└ Fallback: <b>{'🟢 BẬT' if fb else '🔴 TẮT'}</b>",
    ])

def kb_service():
    svc = state.get("service", "followers")
    kb = []
    row = []
    for k, v in DỊCH_VỤ.items():
        mark = "✅" if k == svc else "⚪"
        row.append({"text": f"{mark} {v[5]}", "callback_data": f"svc:{k}"})
        if len(row) == 2:
            kb.append(row); row = []
    if row: kb.append(row)
    kb.append([{"text": "🔙 Quay lại", "callback_data": "main"}])
    return kb

def kb_providers():
    cur = state.get("provider", "tikfollowers")
    fb = state.get("auto_fallback", True)
    kb = []
    for pkey, pconf in PROVIDERS.items():
        mark = "✅" if pkey == cur else "⚪"
        kb.append([{"text": f"{mark} {pconf['emoji']} {pconf['name']}", "callback_data": f"prov_set:{pkey}"}])
    kb.append([{"text": f"{'🟢' if fb else '🔴'} Auto-fallback: {'BẬT' if fb else 'TẮT'}", "callback_data": "prov_toggle_fallback"}])
    kb.append([{"text": "🔙 Quay lại", "callback_data": "main"}])
    return kb

def providers_screen_text():
    cur = state.get("provider", "tikfollowers")
    fb = state.get("auto_fallback", True)
    lines = ["<b>⚡ PROVIDERS</b>", "<i>Chọn nhà cung cấp buff</i>", "", "━━━━━━━━━━━━━━━━━━━━"]
    for pkey, pconf in PROVIDERS.items():
        mark = "✅" if pkey == cur else "⚪"
        needs = "🔐 Cần SolverCF" if pconf["needs_turnstile"] else "🚀 Miễn phí (form)"
        lines.append(f"{mark} <b>{pconf['emoji']} {pconf['name']}</b>")
        lines.append(f"   <i>{needs}</i>")
        lines.append(f"   <code>{', '.join(pconf['kinds'])}</code>")
    lines.append(""); lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"<b>🔄 Auto-fallback:</b> {'🟢 BẬT' if fb else '🔴 TẮT'}")
    lines.append("<i>Khi provider chính fail → tự chuyển sang provider khác</i>" if fb else "<i>Chỉ dùng provider đã chọn</i>")
    return "\n".join(lines)

def kb_solver():
    ks = _solver_keys()
    cur = state.get("solver_key") or ""
    kb = []
    for i, k in enumerate(ks[:10]):
        nhãn = " 👉" if k == cur else ""
        kb.append([{"text": f"🗑 {i+1}. {_mask_key(k)}{nhãn}", "callback_data": f"key_del:{i}"}])
    kb.append([{"text": "➕ Thêm key", "callback_data": "solver_add"}])
    kb.append([{"text": "📁 Import TXT", "callback_data": "keys_import"}])
    kb.append([{"text": "✏️ Đổi key", "callback_data": "solver_set"}, {"text": "🔁 Key kế", "callback_data": "solver_next"}])
    kb.append([{"text": "🗑 Xoá lẻ", "callback_data": "key_del_manual"}, {"text": "💥 Xoá ALL", "callback_data": "keys_clear_confirm"}])
    kb.append([{"text": "🔙 Quay lại", "callback_data": "main"}])
    return kb

def targets_screen_text():
    t = state["targets"]
    txt = f"<b>📋 Targets ({len(t)})</b>\n\n" + ("\n".join(f"{i+1}. <code>{x}</code>" for i, x in enumerate(t[:20])) or "<i>(trống)</i>")
    if len(t) > 20: txt += f"\n<i>... +{len(t)-20}</i>"
    return txt

def kb_targets():
    t = state["targets"]
    kb = []
    for i, x in enumerate(t[:20]):
        kb.append([{"text": f"🗑 {i+1}. {str(x)[:34]}", "callback_data": f"tgt_del:{i}"}])
    kb.append([{"text": "➕ Thêm", "callback_data": "tgt_add"}, {"text": "🗑 Xoá hết", "callback_data": "tgt_clear"}])
    kb.append([{"text": "🗑 Xoá lẻ", "callback_data": "tgt_del_manual"}, {"text": "🔙 Quay lại", "callback_data": "main"}])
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
        for x in đã: state["next_at"].pop(x, None)
        save_state()
    return đã, không

def xoá_key_solver(text):
    with key_lock:
        ks = _solver_keys()
        dead = _key_dead()
        phần = [p.strip() for p in re.split(r"[\s,;]+", text) if p.strip()]
        chọn, không = [], []
        for p in phần:
            k = None
            if p.isdigit() and 1 <= int(p) <= len(ks): k = ks[int(p) - 1]
            elif p in ks: k = p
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
    L = ["<b>🔑 Key SolverCF</b>", ""]
    L.append(f"Key đang dùng: <code>{_mask_key(cur) if cur else '(trống)'}</code>")
    if ok: L.append(f"Số dư: <b>${res:.4f}</b> (~<b>{int(res/NGƯỠNG_TOKEN)}</b> token)")
    else: L.append(f"⚠️ Lỗi: <code>{str(res)[:200]}</code>")
    L.append("")
    L.append(f"<b>📦 Danh sách: {len(ks)} key</b> · còn lượt <b>{len(còn)}</b>")
    for i, k in enumerate(ks[:10]):
        if k == cur: nhãn = "👉 đang dùng"
        elif k in dead: nhãn = "❌ hết lượt/lỗi"
        else: nhãn = "⚪ chờ"
        L.append(f"{i+1}. <code>{_mask_key(k)}</code> — {nhãn}")
    if len(ks) > 10: L.append(f"<i>... +{len(ks)-10} key nữa</i>")
    if len(ks) > 1: L.append("\n<i>Key hết lượt sẽ tự nhảy sang key kế.</i>")
    return "\n".join(L)

# ================== HANDLERS ==================
conv = {}

def handle_message(msg):
    cid = msg.get("chat", {}).get("id")
    if cid != ADMIN_ID: return
    if "document" in msg:
        _handle_document(cid, msg); return
    text = (msg.get("text") or "").strip()
    if text in ("/start", "/menu"):
        conv.pop(cid, None)
        send(cid, menu_text(), kb_main()); return
    c = conv.get(cid)
    if not c:
        send(cid, menu_text(), kb_main()); return
    w = c.get("waiting")
    if w == "buff_one_target":
        c["data"]["target"] = text
        c["waiting"] = "buff_one_service"
        send(cid, f"🎯 Target: <b>{text}</b>\nChọn loại buff:", kb_service()); return
    if w == "new_solver_key":
        ks = _solver_keys()
        if text and text not in ks: ks.append(text)
        if text: _key_dead().pop(text, None)
        state["solver_key"] = text
        save_state()
        ok, res = solver_balance()
        if ok: send(cid, f"✅ Đã lưu key. Số dư: <b>${res:.4f}</b>", kb_main())
        else: send(cid, f"❌ Đã lưu key nhưng lỗi:\n<code>{res}</code>", kb_main())
        conv.pop(cid, None); return
    if w == "add_solver_keys":
        if text.upper() in ("END", "XONG"):
            ks = _solver_keys()
            còn = [k for k in ks if k not in _key_dead()]
            send(cid, f"✅ Đã lưu. Tổng <b>{len(ks)}</b> key · còn lượt <b>{len(còn)}</b>.", kb_main())
            conv.pop(cid, None); return
        ks = _solver_keys()
        thêm = 0
        for k in re.split(r"[\s,;]+", text):
            k = k.strip()
            if k and k not in ks: ks.append(k); _key_dead().pop(k, None); thêm += 1
        if not state.get("solver_key") and ks: state["solver_key"] = ks[0]
        save_state()
        send(cid, f"➕ Đã thêm <b>{thêm}</b> key. Tổng: <b>{len(ks)}</b>.\nDán tiếp hoặc gõ <b>END</b>.")
        return
    if w == "import_keys_txt":
        if text.upper() == "END":
            buf = c["data"].get("buffer", "")
            if not buf:
                send(cid, "❌ Chưa có nội dung.", kb_main()); conv.pop(cid, None); return
            keys = parse_keys_txt(buf)
            if not keys:
                send(cid, "❌ Không tìm thấy key hợp lệ.", kb_main()); conv.pop(cid, None); return
            added, dup = _import_keys(keys)
            send(cid, f"✅ Đã thêm <b>{added}</b> key\n⏭ Bỏ qua <b>{dup}</b> trùng\n📦 Tổng: <b>{len(_solver_keys())}</b>", kb_main())
            conv.pop(cid, None); return
        buf = c["data"].get("buffer", "") + text + "\n"
        c["data"]["buffer"] = buf
        send(cid, f"📥 Đã nhận <b>{len(buf)}</b> ký tự... Gõ <b>END</b> khi xong.")
        return
    if w == "add_targets":
        if text.upper() == "END":
            send(cid, f"✅ Đã thêm. Tổng: <b>{len(state['targets'])}</b>", kb_main()); conv.pop(cid, None)
        else:
            if text not in state["targets"]: state["targets"].append(text); save_state()
            send(cid, f"➕ Đã thêm. Tổng: <b>{len(state['targets'])}</b>")
        return
    if w == "del_targets":
        if text.upper() in ("END", "XONG"):
            send(cid, f"✅ Xong. Còn <b>{len(state['targets'])}</b>.", kb_main()); conv.pop(cid, None); return
        đã, không = xoá_target(text)
        msg = f"🗑 Đã xoá <b>{len(đã)}</b>" + (": " + ", ".join(đã[:10]) if đã else "") + f"\nCòn <b>{len(state['targets'])}</b>."
        if không: msg += "\n❌ Không thấy: " + ", ".join(không[:10])
        msg += "\nGửi tiếp hoặc gõ <b>END</b>."
        send(cid, msg); return
    if w == "del_solver_keys":
        if text.upper() in ("END", "XONG"):
            send(cid, f"✅ Xong. Còn <b>{len(_solver_keys())}</b> key.", kb_main()); conv.pop(cid, None); return
        đã, không = xoá_key_solver(text)
        msg = f"🗑 Đã xoá <b>{len(đã)}</b> key" + (": " + ", ".join(_mask_key(k) for k in đã[:10]) if đã else "")
        if không: msg += "\n❌ Không thấy: " + ", ".join(không[:10])
        msg += f"\nCòn <b>{len(_solver_keys())}</b>. Gửi tiếp hoặc <b>END</b>."
        send(cid, msg); return
    if w == "add_proxies":
        if text.upper() == "END":
            send(cid, f"✅ Đã thêm. Tổng: <b>{len(state['proxies'])}</b>", kb_main()); conv.pop(cid, None)
        else:
            if _parse_proxy(text) and text not in state["proxies"]:
                state["proxies"].append(text); save_state()
            send(cid, f"➕ Đã thêm. Tổng: <b>{len(state['proxies'])}</b>")
        return
    send(cid, menu_text(), kb_main())

def _handle_document(cid, msg):
    doc = msg["document"]
    file_id = doc.get("file_id")
    file_name = doc.get("file_name", "file.txt")
    conv_state = conv.get(cid) or {}
    waiting = conv_state.get("waiting")
    if waiting == "import_keys_txt":
        send(cid, f"📥 Đang tải <code>{file_name}</code>...")
        content, err = download_telegram_file(file_id)
        if err:
            send(cid, f"❌ Lỗi: <code>{err}</code>", kb_main()); conv.pop(cid, None); return
        text = content.decode("utf-8", "replace")
        keys = parse_keys_txt(text)
        if not keys:
            send(cid, f"❌ Không có key hợp lệ trong <code>{file_name}</code>.", kb_main()); conv.pop(cid, None); return
        added, dup = _import_keys(keys)
        send(cid,
             f"✅ <b>Import hoàn tất</b>\n\n"
             f"📁 <code>{file_name}</code>\n"
             f"➕ Thêm: <b>{added}</b> key\n"
             f"⏭ Trùng: <b>{dup}</b>\n"
             f"📦 Tổng: <b>{len(_solver_keys())}</b>",
             kb_main())
        conv.pop(cid, None); return
    send(cid, "❓ Không có tác vụ chờ file.", kb_main())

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
        edit(cid, mid, menu_text() + f"\n\n<i>{msg}</i>", kb_main())
    elif data == "stop":
        stop_worker(); ack(cb_id, "Đang dừng...")
        edit(cid, mid, menu_text(), kb_main())
    elif data == "status":
        ack(cb_id); edit(cid, mid, menu_text(), kb_main())
    elif data == "service":
        ack(cb_id); edit(cid, mid, "🎯 <b>Chọn loại buff cho worker treo</b>:", kb_service())
    elif data == "one":
        conv[cid] = {"waiting": "buff_one_target", "data": {"service": None, "target": None}}
        ack(cb_id)
        edit(cid, mid, "🔥 <b>Buff 1 acc</b>\n\nNhập <b>username TikTok</b> hoặc <b>link video</b>:",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])
    elif data.startswith("svc:"):
        svc = data.split(":", 1)[1]
        if svc not in DỊCH_VỤ: ack(cb_id, "Loại không hợp lệ"); return
        c = conv.get(cid) or {}
        target = c.get("data", {}).get("target")
        if not target:
            chain = _provider_chain(svc)
            if not chain:
                ack(cb_id, f"Provider hiện tại không hỗ trợ {svc} — bật auto-fallback hoặc đổi provider")
                return
            state["service"] = svc; save_state()
            ack(cb_id, f"Đã chọn {DỊCH_VỤ[svc][5]}")
            edit(cid, mid, menu_text(), kb_main()); return
        ack(cb_id, "Đang chạy...")
        edit(cid, mid, f"⏳ Đang buff <b>{target}</b>\nLoại: {DỊCH_VỤ[svc][5]}\nChờ ~20s...", None)
        def run_now():
            if not state["proxies"]:
                send(cid, "❌ Chưa có proxy.", kb_main()); return
            chain = _provider_chain(svc)
            needs_key = any(PROVIDERS[p]["needs_turnstile"] for p in chain)
            if needs_key and not state.get("solver_key"):
                send(cid, "❌ Chưa có key SolverCF.", kb_main()); return
            try:
                ok, note, prov_used = chạy_1_full(svc, target, state["proxies"][0])
            except Exception as e:
                ok, note, prov_used = False, f"{type(e).__name__}: {e}", "?"
            if ok:
                stats["ok"] += 1
                state["next_at"][target] = time.time() + COOLDOWN_OK
                add_log(f"✅ {target} (1 acc) [{prov_used}]")
                save_state()
                send(cid, f"✅ <b>{target}</b>\n<code>{prov_used}</code> · {note[:200]}", kb_main())
            else:
                stats["fail"] += 1
                add_log(f"❌ {target} (1 acc): {note[:100]}")
                send(cid, f"❌ <b>{target}</b>\n{note[:200]}", kb_main())
        threading.Thread(target=run_now, daemon=True).start()
        conv.pop(cid, None)
    elif data == "targets":
        ack(cb_id); edit(cid, mid, targets_screen_text(), kb_targets())
    elif data.startswith("tgt_del:"):
        try: i = int(data.split(":", 1)[1])
        except ValueError: ack(cb_id, "Lỗi"); return
        t = state["targets"]
        if 0 <= i < len(t):
            x = t.pop(i); state["next_at"].pop(x, None); save_state()
            ack(cb_id, f"Đã xoá {x}"[:190])
        else: ack(cb_id, "Không tìm thấy")
        edit(cid, mid, targets_screen_text(), kb_targets())
    elif data == "tgt_del_manual":
        conv[cid] = {"waiting": "del_targets", "data": {}}
        ack(cb_id)
        edit(cid, mid, "🗑 <b>Xoá lẻ target</b>\n\nGửi username/link cần xoá.\nXong gõ <b>END</b>.",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])
    elif data == "tgt_add":
        conv[cid] = {"waiting": "add_targets", "data": {}}
        ack(cb_id)
        edit(cid, mid, "📋 <b>Thêm targets</b>\n\nDán mỗi dòng 1 username/link.\nXong gõ <b>END</b>.",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])
    elif data == "tgt_clear":
        state["targets"] = []; save_state()
        ack(cb_id, "Đã xoá hết"); edit(cid, mid, menu_text(), kb_main())
    elif data == "proxies":
        ack(cb_id)
        p = state["proxies"]
        txt = f"<b>🌐 Proxies ({len(p)})</b>\n\n" + ("\n".join(f"• <code>{x[:60]}</code>" for x in p[:10]) or "<i>(trống)</i>")
        kb = [
            [{"text": "➕ Thêm", "callback_data": "prx_add"}, {"text": "🗑 Xoá hết", "callback_data": "prx_clear"}],
            [{"text": "🧪 Test", "callback_data": "prx_test"}],
            [{"text": "🔙 Quay lại", "callback_data": "main"}],
        ]
        edit(cid, mid, txt, kb)
    elif data == "prx_add":
        conv[cid] = {"waiting": "add_proxies", "data": {}}
        ack(cb_id)
        edit(cid, mid, "🌐 <b>Thêm proxies</b>\n\nDán mỗi dòng <code>host:port:user:pass</code>.\nXong gõ <b>END</b>.",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])
    elif data == "prx_clear":
        state["proxies"] = []; save_state()
        ack(cb_id, "Đã xoá hết"); edit(cid, mid, menu_text(), kb_main())
    elif data == "prx_test":
        ack(cb_id, "Đang test...")
        def do_test():
            lines = [f"🧪 <b>Test ({len(state['proxies'])})</b>\n"]
            alive = 0
            for pl in state["proxies"]:
                p = _parse_proxy(pl)
                if not p: lines.append(f"❌ <code>{pl[:40]}</code>"); continue
                try:
                    purl, _ = _sticky(p, "%08x" % random.getrandbits(32))
                    r = requests.get("http://ip-api.com/json/?fields=query,countryCode",
                                     proxies={"http": purl, "https": purl}, timeout=15, verify=False)
                    j = r.json()
                    lines.append(f"✅ {p['host']} — IP {j.get('query')} ({j.get('countryCode')})")
                    alive += 1
                except Exception as e:
                    lines.append(f"❌ {p['host']} — {type(e).__name__}")
            lines.append(f"\n<b>Sống: {alive}/{len(state['proxies'])}</b>")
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
            if not (0 <= i < len(ks)): ack(cb_id, "Không thấy"); return
            k = ks.pop(i); _key_dead().pop(k, None)
            if state.get("solver_key") == k:
                còn = [x for x in ks if x not in _key_dead()]
                state["solver_key"] = còn[0] if còn else (ks[0] if ks else "")
            save_state()
        ack(cb_id, f"Đã xoá {_mask_key(k)}")
        ok, res = solver_balance()
        edit(cid, mid, solver_screen_text(ok, res), kb_solver())
    elif data == "key_del_manual":
        conv[cid] = {"waiting": "del_solver_keys", "data": {}}
        ack(cb_id)
        edit(cid, mid, "🗑 <b>Xoá lẻ key</b>\n\nGửi số thứ tự hoặc key cần xoá (cách nhau bằng dấu cách).\nXong gõ <b>END</b>.",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])
    elif data == "solver_add":
        conv[cid] = {"waiting": "add_solver_keys", "data": {}}
        ack(cb_id)
        edit(cid, mid, f"🔑 <b>Thêm nhiều key</b>\n\nDán mỗi dòng 1 key hoặc cách nhau bằng dấu phẩy.\nXong gõ <b>END</b>.\n\nĐang có: <b>{len(_solver_keys())}</b> key",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])
    elif data == "solver_next":
        if _rotate_key(reason=""):
            ack(cb_id, "Đã chuyển key kế")
            ok, res = solver_balance()
            edit(cid, mid, solver_screen_text(ok, res), kb_solver())
        else: ack(cb_id, "Không còn key khác")
    elif data == "solver_set":
        conv[cid] = {"waiting": "new_solver_key", "data": {}}
        ack(cb_id)
        edit(cid, mid, "🔑 <b>Nhập key SolverCF mới</b>:", [[{"text": "🔙 Huỷ", "callback_data": "main"}]])
    elif data == "log":
        ack(cb_id)
        log_txt = "\n".join(f"• <code>{x}</code>" for x in state.get("log", [])[-10:]) or "<i>(chưa có log)</i>"
        edit(cid, mid, f"<b>📜 Log gần nhất</b>\n\n{log_txt}", [[{"text": "🔙 Quay lại", "callback_data": "main"}]])
    elif data == "providers":
        ack(cb_id)
        edit(cid, mid, providers_screen_text(), kb_providers())
    elif data.startswith("prov_set:"):
        pkey = data.split(":", 1)[1]
        if pkey not in PROVIDERS: ack(cb_id, "Provider không hợp lệ"); return
        state["provider"] = pkey
        cur_svc = state.get("service", "followers")
        if cur_svc not in PROVIDERS[pkey]["kinds"]:
            avail = PROVIDERS[pkey]["kinds"]
            if avail:
                new_svc = avail[0]
                state["service"] = new_svc
                save_state()
                ack(cb_id, f"Đã chọn {PROVIDERS[pkey]['name']} · auto đổi loại → {DỊCH_VỤ[new_svc][5]}")
            else:
                save_state(); ack(cb_id, f"Đã chọn {PROVIDERS[pkey]['name']}")
        else:
            save_state(); ack(cb_id, f"Đã chọn {PROVIDERS[pkey]['name']}")
        edit(cid, mid, providers_screen_text(), kb_providers())
    elif data == "prov_toggle_fallback":
        state["auto_fallback"] = not state.get("auto_fallback", True)
        save_state()
        ack(cb_id, f"Auto-fallback: {'BẬT' if state['auto_fallback'] else 'TẮT'}")
        edit(cid, mid, providers_screen_text(), kb_providers())
    elif data == "keys_import":
        conv[cid] = {"waiting": "import_keys_txt", "data": {"buffer": ""}}
        ack(cb_id)
        edit(cid, mid,
             "📁 <b>Import keys từ TXT</b>\n\n"
             "<b>Cách 1:</b> Gửi file <code>solvercf_keys.txt</code>\n"
             "<b>Cách 2:</b> Paste nội dung, gõ <b>END</b> khi xong\n\n"
             "<i>Hỗ trợ cả block (client_key: xxx) và plain format.</i>",
             [[{"text": "🔙 Huỷ", "callback_data": "main"}]])
    elif data == "keys_clear_confirm":
        ks = _solver_keys()
        ack(cb_id)
        edit(cid, mid,
             f"💥 <b>Xoá ALL keys?</b>\n\n"
             f"Hiện có <b>{len(ks)}</b> key SolverCF.\n"
             f"<b>Không thể khôi phục!</b>\n\n"
             f"Bấm xác nhận để tiếp tục.",
             [
                 [{"text": "✅ XÁC NHẬN XOÁ ALL", "callback_data": "keys_clear_do"}],
                 [{"text": "🔙 Huỷ", "callback_data": "solver"}],
             ])
    elif data == "keys_clear_do":
        with key_lock:
            state["solver_keys"] = []
            state["key_dead"] = {}
            state["solver_key"] = ""
        save_state()
        ack(cb_id, "Đã xoá tất cả")
        edit(cid, mid, "💥 <b>Đã xoá toàn bộ keys.</b>\n\nThêm key mới để tiếp tục.", kb_main())
    else:
        ack(cb_id)

# ================== POLLING ==================
def poll_loop():
    print("▶ Bot polling...")
    while True:
        try:
            j = tg("getUpdates", offset=state.get("offset", 0), timeout=25)
            if not j.get("ok"): time.sleep(3); continue
            for u in j.get("result", []):
                state["offset"] = u["update_id"] + 1
                save_state()
                if "message" in u: handle_message(u["message"])
                elif "callback_query" in u: handle_callback(u["callback_query"])
        except Exception as e:
            print(f"[poll] lỗi: {e}"); time.sleep(3)

# ================== HEALTHCHECK ==================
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
    if not j.get("ok"): print("❌ BOT_TOKEN sai:", j); sys.exit(1)
    print(f"✅ Bot: @{j['result']['username']}")
    ok, bal = solver_balance()
    cur_prov = state.get("provider", "tikfollowers")
    prov_name = PROVIDERS.get(cur_prov, {}).get("name", cur_prov)
    msg = "🤖 <b>Bot đã online</b>\n\n"
    msg += f"Provider: <b>{prov_name}</b>\n"
    if ok: msg += f"SolverCF: <b>${bal:.4f}</b>\n"
    elif state.get("solver_key"): msg += f"⚠️ SolverCF lỗi: {str(bal)[:100]}\n"
    else: msg += "⚠️ Chưa có key SolverCF\n"
    _ks = _solver_keys(); _còn = [k for k in _ks if k not in _key_dead()]
    msg += f"Keys: <b>{len(_còn)}/{len(_ks)}</b> còn lượt\n"
    msg += f"Proxy: <b>{len(state['proxies'])}</b> · Targets: <b>{len(state['targets'])}</b>"
    send(ADMIN_ID, msg, kb_main())

if __name__ == "__main__":
    load_state()
    start_healthcheck()
    startup_check()
    poll_loop()
