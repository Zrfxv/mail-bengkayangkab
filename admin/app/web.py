"""Server HTTP kecil (http.server, berutas) dengan sesi, CSRF, lockout, dan header keamanan."""
import datetime
import email.policy
import email.parser
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

from . import auth, sha512crypt, trust, validators, views
from .audit import AuditLog
from .config import Config
from .fsutil import atomic_write
from .dms_store import DmsStore, StoreError, UNLIMITED, SEND_STATES, RECEIVE_STATES
from .holdq import HoldQueue, HoldError
from . import pensiun_export
from . import employees
from . import employees_import
from .employees import EmployeeError, EmployeeStore
from .deleted import DeletedStore
from .mailops import MailOps, MailOpsError
from .autosuspend import AutoSuspend
from .lastlogin import LastLogin, fmt_epoch
from .trust import TrustStore
from .usage import Usage

CSP = ("default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; font-src 'self'; "
       "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
SEC_HEADERS = [
    ("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
    ("Cross-Origin-Opener-Policy", "same-origin"), ("Cross-Origin-Resource-Policy", "same-origin"),
    ("X-Frame-Options", "DENY"), ("X-Robots-Tag", "noindex, nofollow"),
]
PAGE_SIZE = 25
PENSIUN_PAGE_SIZE = 50
STATIC_FILES = {"style.css", "app.js", "theme.js", "logo.png", "favicon.ico"}
FILTERS = ("all", "off", "near", "full", "limited", "pensiun_segera", "sudah_pensiun", "kontrak", "belum_diisi", "tidak_aktif")
SORTS = ("email", "usage", "pensiun")
PENSIUN_FILTERS = ("all", "pensiun_segera", "sudah_pensiun", "kontrak", "belum_diisi")
IMPORT_PATH = "/pensiun/import"
IMPORT_MAX = 512 * 1024          # batas isi unggahan CSV (hanya rute impor)
IMPORT_BODY_MAX = IMPORT_MAX + 8192  # ditambah ruang untuk pembatas multipart dan kolom form
IMPORT_TTL = 900                 # pratinjau berlaku 15 menit
IMPORT_ID_RE = re.compile(r"[0-9a-f]{32}", re.ASCII)


class Request:
    def __init__(self, method, path, query, form, headers, cookies, ip, files=None, bad_body=False):
        self.method, self.path, self.query, self.form = method, path, query, form
        self.headers, self.cookies, self.ip = headers, cookies, ip
        self.files = files or {}      # nama kolom -> bytes (hanya multipart rute impor)
        self.bad_body = bad_body      # multipart rusak

    def q(self, name, default=""):
        v = self.query.get(name)
        return v[0] if v else default

    def f(self, name, default=""):
        v = self.form.get(name)
        return v[0] if v else default


class Response:
    def __init__(self, status=200, body=b"", ctype="text/html; charset=utf-8", headers=None, dynamic=True):
        self.status, self.ctype, self.dynamic = status, ctype, dynamic
        self.body = body.encode("utf-8") if isinstance(body, str) else body
        self.headers = list(headers or [])


def redirect(url, headers=None):
    return Response(303, b"", headers=[("Location", url)] + list(headers or []))


class Session:
    def __init__(self, user=None, role=None, enroll=False):
        self.sid = secrets.token_urlsafe(32)
        self.csrf = secrets.token_urlsafe(32)
        self.user, self.role, self.enroll = user, role, enroll
        self.gen = 0            # generasi 2FA admin saat login; berubah bila 2FA direset
        self.change = False     # True setelah kata sandi dan kode 2FA saat ini terbukti (ganti 2FA sendiri)
        self.created = self.last = time.monotonic()
        self.flash = []


class Sessions:
    MAX_ANON = 1000

    def __init__(self, idle, absolute, clock=time.monotonic):
        self.idle, self.absolute, self.clock = idle, absolute, clock
        self._s = {}
        self._lock = threading.Lock()

    def create(self, user=None, role=None, enroll=False):
        s = Session(user, role, enroll)
        s.created = s.last = self.clock()
        with self._lock:
            self._purge()
            if user is None:
                anon = [k for k, v in self._s.items() if v.user is None]
                for k in anon[:max(0, len(anon) - self.MAX_ANON + 1)]:
                    del self._s[k]
            self._s[s.sid] = s
        return s

    def _purge(self):
        now = self.clock()
        for k in [k for k, v in self._s.items() if now - v.last > self.idle or now - v.created > self.absolute]:
            del self._s[k]

    def get(self, sid):
        if not sid:
            return None
        with self._lock:
            s = self._s.get(sid)
            if s is None:
                return None
            now = self.clock()
            if now - s.last > self.idle or now - s.created > self.absolute:
                del self._s[sid]
                return None
            s.last = now
            return s

    def destroy(self, sid):
        with self._lock:
            self._s.pop(sid, None)

    def destroy_user(self, user):
        with self._lock:
            for k in [k for k, v in self._s.items() if v.user == user]:
                del self._s[k]


class Lockout:
    """5 kegagalan bebas, lalu kunci 30 detik yang berlipat dua tiap kegagalan berikutnya (maks 15 menit).

    Kunci dihitung dari string yang dikirim klien, bukan dari ada atau tidaknya akun, jadi nama yang tidak
    ada diperlakukan sama persis dengan nama yang ada (tanpa enumerasi). Dengan path, keadaan disimpan di
    berkas (kunci di-hash) agar tetap berlaku setelah kontainer dimulai ulang. Hitungan kegagalan
    dilupakan setelah DECAY detik tanpa kegagalan baru."""
    FREE = 5
    DECAY = 24 * 3600
    MAX_ENTRIES = 2000
    SAVE_EVERY = 5

    def __init__(self, clock=time.time, path=None):
        self.clock = clock
        self.path = path
        self._d = {}
        self._saved = 0.0
        self._lock = threading.Lock()
        if path:
            try:
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)
                self._d = {k: tuple(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, list) and len(v) == 3
                           and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)}
            except (OSError, ValueError, TypeError, AttributeError) as ex:
                if not isinstance(ex, FileNotFoundError):
                    sys.stderr.write("PERINGATAN: %s tidak dapat dibaca (%s), hitungan kegagalan login dimulai dari nol\n"
                                     % (os.path.basename(path), type(ex).__name__))
                self._d = {}

    def _k(self, key):
        return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:32] if self.path else key

    def _save(self):
        if not self.path:
            return
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            atomic_write(self.path, json.dumps({k: list(v) for k, v in self._d.items()}), 0o600)
        except OSError as ex:
            sys.stderr.write("PERINGATAN: gagal menyimpan %s (%s)\n" % (os.path.basename(self.path), type(ex).__name__))

    def remaining(self, key):
        with self._lock:
            rec = self._d.get(self._k(key))
            return max(0.0, rec[1] - self.clock()) if rec else 0.0

    def count(self, key):
        with self._lock:
            rec = self._d.get(self._k(key))
            return rec[0] if rec else 0

    def fail(self, key):
        """Catat kegagalan. Kembalikan detik kunci yang baru berlaku (0 bila belum terkunci)."""
        with self._lock:
            now = self.clock()
            if len(self._d) > self.MAX_ENTRIES:
                # Hanya entri yang tidak sedang mengunci boleh dibuang (yang tertua lebih dulu).
                idle = sorted(((k, v) for k, v in self._d.items() if v[1] <= now), key=lambda kv: kv[1][2])
                for k, _ in idle[:max(len(idle) // 2, len(self._d) - self.MAX_ENTRIES)]:
                    del self._d[k]
            k = self._k(key)
            if k not in self._d and len(self._d) > self.MAX_ENTRIES * 2:
                return 0  # tabel penuh oleh kunci aktif: jangan tumbuh tanpa batas
            n, _until, last = self._d.get(k, (0, 0, 0))
            if now - last > self.DECAY:
                n = 0
            n += 1
            wait = min(900, 30 * 2 ** (n - self.FREE)) if n >= self.FREE else 0
            self._d[k] = (n, now + wait if wait else 0, now)
            # Kunci baru ditulis segera; kegagalan biasa paling sering tiap SAVE_EVERY detik
            if wait or now - self._saved >= self.SAVE_EVERY:
                self._save()
                self._saved = now
            return wait

    def success(self, key):
        with self._lock:
            if self._d.pop(self._k(key), None) is not None:
                self._save()


ROUTES = {}  # (method, path) -> (func name, access)


def route(method, path, access):
    def deco(fn):
        ROUTES[(method, path)] = (fn.__name__, access)
        return fn
    return deco


def emp_mask(rec):
    """NIP tersamar (4 digit pertama) untuk helpdesk."""
    return employees.mask_nip((rec or {}).get("nip", ""))


class App:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.store = DmsStore(cfg.dms_dir, cfg.data_dir, cfg.domain, cfg.default_quota_mb)
        self.admins = auth.AdminStore(cfg.data_dir, cfg.domain, cfg.enroll_ttl)
        self.audit = AuditLog(cfg.data_dir, cfg.audit_retention_days)
        self._prune_audit()
        self.usage = Usage(cfg.mail_dir, cfg.domain, background=True, report=cfg.usage_report)
        self.last = LastLogin(cfg.mail_log, cfg.lastlogin_file)
        self.holdq = HoldQueue(cfg.holdq_dir)
        self.employees = EmployeeStore(cfg.data_dir)
        self.mailops = MailOps(cfg.mailops_dir, cfg.domain)
        self.deleted = DeletedStore(cfg.data_dir)
        self.autosuspend = AutoSuspend(cfg, self.store, self.audit, self.holdq)
        self.sessions = Sessions(cfg.idle_timeout, cfg.absolute_timeout)
        self.lock_user = Lockout(path=os.path.join(cfg.data_dir, "lockout-user.json"))
        self.lock_ip = Lockout(path=os.path.join(cfg.data_dir, "lockout-ip.json"))
        self._alert_lock = threading.Lock()
        self._alert_last = {}      # (ip, aksi) -> waktu catat terakhir, agar banjir percobaan tidak memenuhi audit
        self._fail_window = (0, 0)  # (menit, jumlah baris login_gagal) per menit
        self.cookie = "__Host-sid" if cfg.secure_cookie else "sid"
        self.trust = TrustStore(cfg.data_dir, cfg.trust_days)
        self.trust_cookie = "__Host-trust" if cfg.secure_cookie else "trust"

    # ---- pemeliharaan ----------------------------------------------
    def _prune_audit(self):
        try:
            n = self.audit.prune()
            if n:
                self.audit.log("-", "", "-", "audit_pangkas", "%d entri > %d hari" % (n, self.cfg.audit_retention_days))
        except OSError as ex:
            sys.stderr.write("pemangkasan audit gagal: %s\n" % type(ex).__name__)

    def export_pensiun(self):
        """Tulis status.tsv untuk ringkasan bulanan. Dipanggil saat start, tiap perubahan akun/pegawai, dan tiap jam.
        Tidak pernah melempar: kegagalan hanya dicatat ke stderr tanpa data pribadi."""
        try:
            accounts = [e for e, _ in self.store.list_accounts()]
            pensiun_export.tulis_status(self.cfg, accounts, self.employees)
            return True
        except Exception as ex:  # noqa: BLE001 - ekspor tidak boleh menjatuhkan panel
            sys.stderr.write("ekspor status pensiun gagal: %s\n" % type(ex).__name__)
            return False

    def maintenance_loop(self, interval=3600, stop=None, tick=300):
        """Utas latar serve(). Tiap `tick` detik buang pratinjau impor yang kedaluwarsa (berisi NIP dan tanggal lahir,
        tidak boleh menumpuk di disk bila tidak pernah diterapkan). Tiap `interval` detik ekspor status pensiun,
        dan sekali sehari pangkas audit. Saat mulai: buang pratinjau lama dan ekspor."""
        tick = max(1, min(tick, interval))
        per_export = max(1, interval // tick)
        last = time.time()
        n = 0
        self._import_purge()
        self.export_pensiun()
        while not (stop and stop.is_set()):
            time.sleep(tick) if stop is None else stop.wait(tick)
            if stop and stop.is_set():
                break
            self._import_purge()
            n += 1
            if n % per_export:
                continue
            self.export_pensiun()
            self.prune_deleted()
            if time.time() - last >= 86400:
                last = time.time()
                self._prune_audit()

    def alert(self, ip, action, who="-", target="", result="ok", every=60):
        """Tulis peringatan ke audit paling sering sekali per `every` detik per (ip, aksi)."""
        now = time.time()
        with self._alert_lock:
            if now - self._alert_last.get((ip, action), 0) < every:
                return False
            self._alert_last[(ip, action)] = now
            if len(self._alert_last) > 5000:
                self._alert_last = {k: v for k, v in self._alert_last.items() if now - v < every}
        self.audit.log(who, "", ip, action, target, result)
        return True

    # ---- inti ------------------------------------------------------
    def client_ip(self, peer, headers):
        try:
            if ipaddress.ip_address(peer) in self.cfg.proxy_net():
                real = headers.get("X-Real-IP", "").strip()
                if real:
                    return str(ipaddress.ip_address(real))
        except ValueError:
            pass
        return peer

    def handle(self, req: Request) -> Response:
        if req.method == "GET" and req.path == "/healthz":
            return Response(200, "ok\n", "text/plain; charset=utf-8", dynamic=False)
        if req.method == "GET" and req.path.startswith("/static/"):
            return self.static(req.path[8:])
        sess = self.sessions.get(req.cookies.get(self.cookie))
        new_cookie = None
        if sess is None:
            sess = self.sessions.create()
            new_cookie = sess
        ctx = {"user": sess.user, "role": sess.role, "csrf": sess.csrf, "flash": [], "trust_days": self.cfg.trust_days}
        entry = ROUTES.get((req.method, req.path))
        if entry is None:
            known = any(p == req.path for (_m, p) in ROUTES)
            resp = self.err(ctx, 405 if known else 404, "Metode tidak diizinkan." if known else "Halaman tidak ditemukan.")
        else:
            name, access = entry
            resp = self.dispatch(req, sess, ctx, name, access)
        if new_cookie is not None:
            resp.headers.append(("Set-Cookie", self.cookie_header(new_cookie.sid)))
        return resp

    def cookie_header(self, sid, clear=False):
        v = "%s=%s; Path=/; HttpOnly; SameSite=Strict" % (self.cookie, "" if clear else sid)
        if self.cfg.secure_cookie:
            v += "; Secure"
        return v + ("; Max-Age=0" if clear else "")

    def trust_cookie_header(self, token, clear=False):
        """Cookie perangkat tepercaya: __Host- (Secure, Path=/, tanpa Domain), HttpOnly, SameSite=Strict."""
        v = "%s=%s; Path=/; HttpOnly; SameSite=Strict" % (self.trust_cookie, "" if clear else token)
        if self.cfg.secure_cookie:
            v += "; Secure"
        return v + ("; Max-Age=0" if clear else "; Max-Age=%d" % self.trust.ttl())

    def revoke_trust(self, who, role, ip, user, reason):
        """Cabut semua perangkat tepercaya `user` dan catat bila ada (tanpa token)."""
        n = self.trust.revoke_user(user)
        if n:
            self.audit.log(who, role, ip, "trust_dicabut", "%s: %d perangkat (%s)" % (user, n, reason))
        return n

    def dispatch(self, req, sess, ctx, name, access):
        if req.method == "POST":
            origin = req.headers.get("Origin")
            if origin and urlsplit(origin).netloc != req.headers.get("Host", ""):
                return self.err(ctx, 403, "Asal permintaan ditolak.")
            if not hmac.compare_digest(req.f("csrf").encode(), sess.csrf.encode()):
                return self.err(ctx, 403, "Token keamanan tidak valid. Muat ulang halaman lalu coba lagi.")
        if access != "public":
            if not sess.user:
                return redirect("/login")
            if self.admins.generation(sess.user) != sess.gen:   # 2FA direset atau admin dihapus
                self.sessions.destroy(sess.sid)
                return redirect("/login", [("Set-Cookie", self.cookie_header("", clear=True))])
            if sess.enroll and not self.admins.enroll_pending(sess.user):   # pendaftaran 2FA kedaluwarsa
                self.audit.log(sess.user, sess.role, req.ip, "enroll_2fa_kedaluwarsa", "", "ditolak")
                self.sessions.destroy(sess.sid)
                return redirect("/login", [("Set-Cookie", self.cookie_header("", clear=True))])
            if sess.enroll and name not in ("enroll_get", "enroll_post", "logout"):
                return redirect("/enroll")
            if access == "super" and sess.role != "superadmin":
                self.audit.log(sess.user, sess.role, req.ip, "akses_ditolak", req.path, "403")
                return self.err(ctx, 403, "Peran Anda tidak diizinkan melakukan ini.")
        ctx["flash"], sess.flash = sess.flash, []
        try:
            return getattr(self, name)(req, sess, ctx)
        except StoreError as ex:
            return self.back(sess, req, "err", str(ex))

    def err(self, ctx, code, text):
        return Response(code, views.error_page(ctx, code, text))

    def back(self, sess, req, kind, text, secret=None, to=None):
        sess.flash.append((kind, text, secret))
        return redirect(to or "/")

    def static(self, name):
        if name not in STATIC_FILES:
            return Response(404, "tidak ditemukan", "text/plain; charset=utf-8", dynamic=False)
        with open(os.path.join(self.cfg.static_dir, name), "rb") as f:
            data = f.read()
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if name.endswith(".css") or name.endswith(".js"):
            ctype += "; charset=utf-8"
        return Response(200, data, ctype, [("Cache-Control", "public, max-age=3600")], dynamic=False)

    def log(self, sess, req, action, target="", result="ok"):
        self.audit.log(sess.user or "-", sess.role, req.ip, action, target, result)

    # ---- login -----------------------------------------------------
    @route("GET", "/login", "public")
    def login_get(self, req, sess, ctx):
        if sess.user:
            return redirect("/")
        return Response(200, views.login_page(ctx))

    @route("POST", "/login", "public")
    def login_post(self, req, sess, ctx):
        username = req.f("username").strip().lower()[:64]
        password = req.f("password")[:256]
        ku, ki = "u:" + username, "i:" + req.ip
        generic = "Nama admin, kata sandi, atau kode 2FA salah."
        if self.lock_user.remaining(ku) > 0 or self.lock_ip.remaining(ki) > 0:
            self.alert(req.ip, "login_terkunci", username or "-", "", "ditolak")
            return Response(429, views.login_page(ctx, "Terlalu banyak percobaan. Coba lagi beberapa saat lagi."))
        before = self.lock_user.count(ku)
        old_trust = req.cookies.get(self.trust_cookie, "")
        ver = self.admins.trust_version(username)
        trusted = bool(ver) and self.trust.valid(old_trust, username, ver[0], ver[1])
        res = self.admins.authenticate(username, password, req.f("code"), trusted=trusted)
        if res is None:
            wait = max(self.lock_user.fail(ku), self.lock_ip.fail(ki))
            self.log_failed_login(req, username)
            if wait:
                self.audit.log(username or "-", "", req.ip, "lockout_mulai", "%ds" % wait, "terkunci")
            return Response(401, views.login_page(ctx, generic))
        self.lock_user.success(ku)
        self.lock_ip.success(ki)
        self.sessions.destroy(sess.sid)  # rotasi sesi
        state, role = res
        new = self.sessions.create(username, role, enroll=(state == "enroll"))
        new.gen = self.admins.generation(username) or 0
        self.audit.log(username, role, req.ip, "login", "", {"ok": "ok", "enroll": "perlu_2fa", "recovery": "kode_pemulihan",
                                                                          "trusted": "perangkat_tepercaya"}[state])
        extra = []
        if state == "enroll":
            self.audit.log(username, role, req.ip, "enroll_2fa_mulai", "kata sandi benar, 2FA belum ada")
        if state == "trusted":
            self.audit.log(username, role, req.ip, "trust_dipakai", self.trust.id_of(old_trust))
        elif state in ("ok", "recovery") and req.f("trust") == "1" and self.trust.enabled:
            ver = self.admins.trust_version(username)
            tok = self.trust.grant(username, trust.device_label(req.headers.get("User-Agent", "")), ver[0], ver[1],
                                   replace_token=old_trust)
            extra.append(("Set-Cookie", self.trust_cookie_header(tok)))
            self.audit.log(username, role, req.ip, "trust_diberikan", "%s, %d hari" % (self.trust.id_of(tok), self.cfg.trust_days))
        if before >= 3:
            self.audit.log(username, role, req.ip, "login_ok_setelah_gagal", "%d gagal sebelumnya" % before, "waspada")
        if state == "recovery":
            new.flash.append(("err", "Anda masuk dengan kode pemulihan (sisa %d). Buat ulang kode di menu Kode pemulihan 2FA bila perlu."
                              % self.admins.recovery_left(username), None))
        return redirect("/enroll" if state == "enroll" else "/", [("Set-Cookie", self.cookie_header(new.sid))] + extra)

    def log_failed_login(self, req, username):
        """Baris audit login_gagal (dicocokkan fail2ban) plus baris ke stderr kontainer. Dibatasi per menit."""
        minute = int(time.time() // 60)
        with self._alert_lock:
            m, n = self._fail_window
            n = n + 1 if m == minute else 1
            self._fail_window = (minute, n)
        sys.stderr.write("ADMIN_LOGIN_FAILED ip=%s\n" % req.ip)
        if n <= 120:
            self.audit.log(username or "-", "", req.ip, "login_gagal", "", "gagal")
        elif n == 121:
            self.audit.log("-", "", req.ip, "login_gagal_banjir", ">120 per menit, baris berikutnya dilewati", "waspada")

    @route("POST", "/logout", "any")
    def logout(self, req, sess, ctx):
        self.log(sess, req, "logout")
        self.sessions.destroy(sess.sid)
        return redirect("/login", [("Set-Cookie", self.cookie_header("", clear=True))])

    @route("GET", "/enroll", "any")
    def enroll_get(self, req, sess, ctx):
        if not sess.enroll:
            return redirect("/")
        secret = self.admins.get(sess.user)["totp"]
        return Response(200, views.enroll_page(ctx, secret, auth.otpauth_uri(sess.user, secret)))

    @route("POST", "/enroll", "any")
    def enroll_post(self, req, sess, ctx):
        if not sess.enroll:
            return redirect("/")
        ke = "e:" + sess.user    # terpisah dari kunci login agar tidak ikut direset oleh login yang berhasil
        if self.lock_user.remaining(ke) > 0 or self.lock_ip.remaining("i:" + req.ip) > 0:
            return self.back(sess, req, "err", "Terlalu banyak percobaan. Coba lagi beberapa saat lagi.", to="/enroll")
        codes = self.admins.confirm_enroll(sess.user, req.f("code"))
        if codes:
            sess.enroll = False
            self.lock_user.success(ke)
            self.log(sess, req, "enroll_2fa_selesai")
            return Response(200, views.recovery_page(ctx, codes, first=True))
        wait = max(self.lock_user.fail(ke), self.lock_ip.fail("i:" + req.ip))
        self.log(sess, req, "enroll_2fa_selesai", "", "gagal")
        if wait:
            self.audit.log(sess.user, sess.role, req.ip, "lockout_mulai", "enroll %ds" % wait, "terkunci")
            self.sessions.destroy(sess.sid)
            return redirect("/login", [("Set-Cookie", self.cookie_header("", clear=True))])
        return self.back(sess, req, "err", "Kode salah.", to="/enroll")

    # ---- ganti 2FA sendiri ----------------------------------------
    @route("GET", "/2fa/change", "any")
    def change2fa_get(self, req, sess, ctx):
        return Response(200, views.change2fa_page(ctx))

    @route("POST", "/2fa/change", "any")
    def change2fa_post(self, req, sess, ctx):
        # Kunci terpisah dari login, sama seperti /recovery
        ku, ki = "r:" + sess.user, "r:" + req.ip
        if self.lock_user.remaining(ku) > 0 or self.lock_ip.remaining(ki) > 0:
            return self.back(sess, req, "err", "Terlalu banyak percobaan. Coba lagi beberapa saat lagi.", to="/2fa/change")
        if not (self.admins.verify_password(sess.user, req.f("password")[:256])
                and self.admins.verify_second_factor(sess.user, req.f("code")[:32])):
            self.lock_user.fail(ku)
            self.lock_ip.fail(ki)
            self.log(sess, req, "ganti_2fa", "", "gagal")
            return self.back(sess, req, "err", "Kata sandi atau kode 2FA salah.", to="/2fa/change")
        self.lock_user.success(ku)
        self.lock_ip.success(ki)
        try:
            self.admins.start_change(sess.user)
        except ValueError as ex:
            return self.back(sess, req, "err", str(ex), to="/2fa/change")
        sess.change = True
        self.log(sess, req, "ganti_2fa", "", "mulai")
        return redirect("/2fa/change/confirm")

    @route("GET", "/2fa/change/confirm", "any")
    def change2fa_confirm_get(self, req, sess, ctx):
        secret = self.admins.pending_secret(sess.user) if sess.change else None
        if not secret:
            return redirect("/2fa/change")
        return Response(200, views.enroll_page(ctx, secret, auth.otpauth_uri(sess.user, secret), action="/2fa/change/confirm"))

    @route("POST", "/2fa/change/confirm", "any")
    def change2fa_confirm_post(self, req, sess, ctx):
        if not sess.change:
            return redirect("/2fa/change")
        codes = self.admins.confirm_change(sess.user, req.f("code"))
        if not codes:
            self.log(sess, req, "ganti_2fa", "", "kode_baru_salah")
            return self.back(sess, req, "err", "Kode salah.", to="/2fa/change/confirm")
        sess.change = False
        sess.gen = self.admins.generation(sess.user)
        self.revoke_trust(sess.user, sess.role, req.ip, sess.user, "ganti 2FA")
        self.log(sess, req, "ganti_2fa", "", "selesai")
        return Response(200, views.recovery_page(ctx, codes, first=True))

    @route("GET", "/recovery", "any")
    def recovery_get(self, req, sess, ctx):
        return Response(200, views.recovery_manage_page(ctx, self.admins.recovery_left(sess.user)))

    @route("POST", "/recovery", "any")
    def recovery_post(self, req, sess, ctx):
        # Kunci terpisah dari login: sesi curian tidak dapat mengunci admin dari halaman masuk
        ku, ki = "r:" + sess.user, "r:" + req.ip
        if self.lock_user.remaining(ku) > 0 or self.lock_ip.remaining(ki) > 0:
            return self.back(sess, req, "err", "Terlalu banyak percobaan. Coba lagi beberapa saat lagi.", to="/recovery")
        if not self.admins.verify_password(sess.user, req.f("password")[:256]):
            self.lock_user.fail(ku)
            self.lock_ip.fail(ki)
            self.log(sess, req, "buat_ulang_kode_pemulihan", "", "gagal")
            return self.back(sess, req, "err", "Kata sandi salah.", to="/recovery")
        self.lock_user.success(ku)
        self.lock_ip.success(ki)
        try:
            codes = self.admins.regenerate_recovery(sess.user)
        except ValueError as ex:
            return self.back(sess, req, "err", str(ex), to="/recovery")
        self.log(sess, req, "buat_ulang_kode_pemulihan")
        self.revoke_trust(sess.user, sess.role, req.ip, sess.user, "kode pemulihan dibuat ulang")
        return Response(200, views.recovery_page(ctx, codes))

    # ---- ringkasan dan akun ---------------------------------------
    def employee_data(self):
        """(db, kategori, peringatan). Tidak pernah melempar: berkas rusak dianggap kosong dan diberi peringatan."""
        cats = employees.load_categories(self.cfg.data_dir)
        warn = []
        if cats.warning:
            warn.append(cats.warning)
        try:
            db = self.employees.all()
        except EmployeeError as ex:
            db = {}
            warn.append(str(ex))
        return db, cats, warn

    def rows(self, edata=None):
        quotas = self.store.quotas()
        self.autosuspend.poll()
        restr = self.store.restrictions()
        auto = self.autosuspend.records(restr)
        last = self.last.get()
        now = time.time()
        db, cats, _w = edata or self.employee_data()
        today = datetime.date.today()
        out = []
        for email, disabled in self.store.list_accounts():
            local = email.split("@")[0]
            used = self.usage.user_bytes(local)
            q = quotas.get(email, self.cfg.default_quota_mb)
            rs = restr.get(email, {})
            e_rec = db.get(email) or {}
            st = employees.status(e_rec, today, self.cfg, cats)
            cat = cats.get(e_rec.get("kategori")) if e_rec.get("kategori") else None
            out.append({"email": email, "disabled": disabled, "used": used, "quota": q,
                        "send": rs.get("send", "allow"), "receive": rs.get("receive", "allow"),
                        "pct": views.pct(used, q), "pct_f": views.pct_exact(used, q), "last": fmt_epoch(last.get(email)) or None,
                        "last_ts": last.get(email), "inactive": self.last.inactive(email, now, self.cfg.inactive_days), "aliases": [],
                        "auto": auto.get(email),
                        "nama": e_rec.get("nama", ""), "jenis": e_rec.get("jenis", ""), "nip": e_rec.get("nip", ""),
                        "kategori": cat["label"] if cat else "", "bup": employees.bup_effective(e_rec, cats),
                        "flags": st["flags"], "pensiun": st["pensiun"], "kontrak": st["kontrak"], "sortdate": st["sort"]})
        return out

    def usage_warning(self):
        """Teks peringatan bila laporan pemakaian dari mailserver tidak ada atau macet, selain itu None."""
        state, age = self.usage.report_state()
        if state == "missing":
            return ("Laporan pemakaian dari mailserver belum ada atau tidak terbaca, sehingga pemakaian tampil \"tidak diketahui\". "
                    "Jalankan scripts/check-usage-report.sh di server, lalu buat ulang kontainer mailserver "
                    "(docker compose up -d --force-recreate mailserver). Lihat PANDUAN-DEPLOY bagian 15.")
        if state == "stale":
            return ("Laporan pemakaian terakhir diperbarui %d menit lalu (seharusnya tiap 5 menit), angka di bawah bisa usang. "
                    "Jalankan scripts/check-usage-report.sh di server." % (age // 60))
        return None

    @route("GET", "/", "any")
    def dashboard(self, req, sess, ctx):
        ctx["warn"] = self.usage_warning()
        rows = self.rows()
        total_used = sum(r["used"] or 0 for r in rows)
        d = {"disk": self.usage.disk(), "count": len(rows), "disabled": sum(1 for r in rows if r["disabled"]),
             "domains": [(self.cfg.domain, len(rows), total_used)],
             "over": sorted(((r["email"], r["pct"]) for r in rows if r["pct"] is not None and r["pct"] >= 80), key=lambda x: -x[1])[:50]}
        return Response(200, views.dashboard(ctx, d))

    @staticmethod
    def row_state(r):
        """'off', 'full', 'near' atau 'ok' (kuota penuh = pemakaian sudah 100% atau lebih)."""
        if r["disabled"]:
            return "off"
        p = r["pct_f"]
        if p is None:
            return "ok"
        return "full" if p >= 100 else "near" if p >= 80 else "ok"

    @staticmethod
    def is_limited(r):
        """Terbatas: ada pembatasan kirim/terima, atau login diblokir."""
        return r["send"] != "allow" or r["receive"] != "allow" or r["disabled"]

    @staticmethod
    def match_filter(r, flt):
        f = r["flags"]
        if flt == "off":
            return r["disabled"]
        if flt == "limited":
            return App.is_limited(r)
        if flt in ("near", "full"):
            return r["state"] == flt
        if flt == "pensiun_segera":
            return "pensiun_segera" in f
        if flt == "sudah_pensiun":
            return "sudah_pensiun" in f
        if flt == "kontrak":
            return "kontrak_segera" in f or "kontrak_berakhir" in f
        if flt == "belum_diisi":
            return "belum_diisi" in f
        if flt == "tidak_aktif":
            return r["inactive"] is True
        return True

    @staticmethod
    def pensiun_key(r):
        d = r["sortdate"]
        return (d is None, d or datetime.date.max, r["email"])

    @route("GET", "/accounts", "any")
    def accounts(self, req, sess, ctx):
        ctx["warn"] = self.usage_warning()
        sup = sess.role == "superadmin"
        q = req.q("q").strip().lower()[:64]
        flt = req.q("filter") if req.q("filter") in FILTERS else "all"
        sort = req.q("sort") if req.q("sort") in SORTS else "email"
        desc = req.q("dir") == "desc"
        edata = self.employee_data()
        all_rows = self.rows(edata)

        def hit(r):
            if not q:
                return True
            # NIP hanya dicocokkan untuk superadmin dan tidak pernah ditampilkan di daftar
            return q in r["email"] or q in r["nama"].lower() or (sup and q.isdigit() and q in r["nip"])
        rows = [r for r in all_rows if hit(r)]
        counts = {"all": len(rows)}
        for r in rows:
            r["state"] = self.row_state(r)
        for k in FILTERS[1:]:
            counts[k] = sum(1 for r in rows if self.match_filter(r, k))
        if flt != "all":
            rows = [r for r in rows if self.match_filter(r, flt)]
        if sort == "usage":
            rows.sort(key=lambda r: (r["pct_f"] is None, r["pct_f"] or 0), reverse=desc)
        elif sort == "pensiun":
            rows.sort(key=self.pensiun_key)
            if desc:
                rows = [r for r in reversed(rows) if r["sortdate"] is not None] + [r for r in rows if r["sortdate"] is None]
        else:
            rows.sort(key=lambda r: r["email"], reverse=desc)
        total = len(rows)
        pages = max(1, -(-total // PAGE_SIZE))
        try:
            page = min(max(1, int(req.q("page", "1"))), pages)
        except ValueError:
            page = 1
        shown = rows[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
        amap = {}
        for src, targets in self.store.list_aliases():
            for t in targets:
                amap.setdefault(t.lower(), []).append(src)
        for r in shown:
            r["aliases"] = amap.get(r["email"], [])
            r["nip"] = ""   # NIP tidak pernah dikirim ke tampilan daftar
        d = {"rows": shown, "q": q, "sort": sort, "dir": "desc" if desc else "asc", "filter": flt, "counts": counts,
             "total": total, "pages": pages, "page": page, "size": PAGE_SIZE, "notes": edata[2],
             "inactive_days": self.cfg.inactive_days, "last_state": self.last.state(), "last_since": fmt_epoch(self.last.since()),
             "inactive_unknown": sum(1 for r in all_rows if r["inactive"] is None)}
        return Response(200, views.accounts_page(ctx, d))

    @route("GET", "/pensiun", "any")
    def pensiun_get(self, req, sess, ctx):
        flt = req.q("filter") if req.q("filter") in PENSIUN_FILTERS else "all"
        q = req.q("q").strip().lower()[:64]
        sup = sess.role == "superadmin"
        edata = self.employee_data()
        rows = self.rows(edata)

        def hit(r):
            if not q:
                return True
            # NIP hanya dicocokkan untuk superadmin (helpdesk tidak boleh menebak NIP lewat pencarian)
            return (q in r["email"] or q in r["nama"].lower() or q in (r["kategori"] or "").lower()
                    or (sup and q.isdigit() and q in r["nip"]))
        rows = [r for r in rows if hit(r)]
        for r in rows:
            r["nip"] = ""
        counts = {"all": sum(1 for r in rows if r["sortdate"] is not None)}
        for k in PENSIUN_FILTERS[1:]:
            counts[k] = sum(1 for r in rows if self.match_filter(r, k))
        if flt == "all":
            rows = [r for r in rows if r["sortdate"] is not None]
        else:
            rows = [r for r in rows if self.match_filter(r, flt)]
        rows.sort(key=self.pensiun_key)
        total = len(rows)
        pages = max(1, -(-total // PENSIUN_PAGE_SIZE))
        try:
            page = min(max(1, int(req.q("page", "1"))), pages)
        except ValueError:
            page = 1
        notes = list(edata[2])
        if not os.path.exists(self.employees.path):
            notes.append("Belum ada data pegawai (berkas employees.json belum dibuat). Isi lewat tombol Kelola di tiap akun atau impor dari CSV.")
        d = {"rows": rows[(page - 1) * PENSIUN_PAGE_SIZE: page * PENSIUN_PAGE_SIZE], "filter": flt, "q": q, "counts": counts, "total": total, "pages": pages, "page": page,
             "notes": notes, "cats": edata[1].ordered(), "cats_source": edata[1].source,
             "convention": self.cfg.pensiun_convention, "warn_months": self.cfg.pensiun_warn_months,
             "contract_days": self.cfg.pensiun_contract_warn_days, "today": datetime.date.today()}
        return Response(200, views.pensiun_page(ctx, d))

    # ---- impor CSV pegawai (dua tahap) ---------------------------------
    def _import_path(self, iid):
        return os.path.join(self.cfg.data_dir, "import-%s.json" % iid)

    def _import_purge(self, now=None):
        """Buang berkas pratinjau yang sudah kedaluwarsa (saat pratinjau baru dibuat dan oleh maintenance_loop tiap beberapa menit)."""
        now = time.time() if now is None else now
        try:
            names = os.listdir(self.cfg.data_dir)
        except OSError:
            return
        for n in names:
            if not re.fullmatch(r"import-[0-9a-f]{32}\.json", n, re.ASCII):
                continue
            path = os.path.join(self.cfg.data_dir, n)
            try:
                if now - os.stat(path).st_mtime > IMPORT_TTL:
                    os.unlink(path)
            except OSError:
                pass

    @route("GET", IMPORT_PATH, "super")
    def import_get(self, req, sess, ctx):
        return Response(200, views.import_page(ctx))

    @route("POST", IMPORT_PATH, "super")
    def import_post(self, req, sess, ctx):
        if req.bad_body or "berkas" not in req.files:
            self.log(sess, req, "impor_pegawai_pratinjau", "", "gagal")
            return Response(400, views.import_page({**ctx, "flash": [("err", "Unggahan tidak terbaca. Pilih berkas CSV lalu coba lagi.", None)]}))
        data = req.files["berkas"]
        if not data.strip():
            self.log(sess, req, "impor_pegawai_pratinjau", "", "gagal")
            return Response(400, views.import_page({**ctx, "flash": [("err", "Berkas kosong. Pilih berkas CSV.", None)]}))
        db, cats, _w = self.employee_data()
        accounts = set(e for e, _ in self.store.list_accounts())
        res = employees_import.parse(data, self.cfg.domain, accounts)
        employees_import.preview(res, self.employees, cats, sess.user)
        self._import_purge()
        iid = None
        if not res.fatal and res.rows:
            iid = secrets.token_hex(16)
            atomic_write(self._import_path(iid), json.dumps({
                "user": sess.user, "exp": int(time.time()) + IMPORT_TTL, "rows": [[n, em, f] for n, em, f in res.rows],
                "errors": [[n, m] for n, m in res.errors]}), 0o600)
        self.log(sess, req, "impor_pegawai_pratinjau", "%d valid, %d galat, %d dilewati" % (len(res.rows), len(res.errors), res.skipped),
                 "gagal" if res.fatal else "ok")
        return Response(200, views.import_page(ctx, {"res": res, "id": iid, "ttl": IMPORT_TTL // 60}))

    @route("POST", IMPORT_PATH + "/apply", "super")
    def import_apply(self, req, sess, ctx):
        iid = req.f("id")
        fail = lambda text: self.back(sess, req, "err", text, to=IMPORT_PATH)
        if not IMPORT_ID_RE.fullmatch(iid):
            return fail("Pratinjau tidak ditemukan. Unggah berkas lagi.")
        path = self._import_path(iid)
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            return fail("Pratinjau tidak ditemukan atau sudah dipakai. Unggah berkas lagi.")
        finally:
            try:
                os.unlink(path)    # dipakai sekali: dikonsumsi apa pun hasilnya
            except OSError:
                pass
        if not isinstance(raw, dict) or raw.get("user") != sess.user:
            self.log(sess, req, "impor_pegawai", "", "ditolak")
            return fail("Pratinjau ini bukan milik sesi Anda. Unggah berkas lagi.")
        if int(raw.get("exp", 0)) < time.time():
            self.log(sess, req, "impor_pegawai", "", "kedaluwarsa")
            return fail("Pratinjau kedaluwarsa (lebih dari 15 menit). Unggah berkas lagi.")
        accounts = set(e for e, _ in self.store.list_accounts())
        res = employees_import.ImportResult()
        res.errors = [(int(n), str(m)) for n, m in raw.get("errors", [])]
        for n, em, f in raw.get("rows", []):
            if em in accounts:
                res.rows.append((int(n), em, {k: v for k, v in f.items() if k in employees.FIELDS}))
            else:
                res.errors.append((int(n), "Akun %s sudah tidak ada." % em))
        _db, cats, _w = self.employee_data()
        skip = req.f("skip") == "1"
        try:
            applied, errors = employees_import.apply(res, self.employees, cats, sess.user, skip_errors=skip)
        except EmployeeError as ex:
            self.log(sess, req, "impor_pegawai", "", "gagal")
            return fail(str(ex))
        if errors and not skip:
            self.log(sess, req, "impor_pegawai", "%d galat" % len(errors), "gagal")
            return fail("Ada %d baris bergalat, tidak ada data yang ditulis. Perbaiki CSV atau centang lewati baris galat, lalu unggah lagi." % len(errors))
        self.log(sess, req, "impor_pegawai", "%d baris, %d dilewati" % (applied, len(errors)))
        self.export_pensiun()
        msg = "Impor selesai: %d akun diperbarui" % applied
        return self.back(sess, req, "ok", msg + (", %d baris galat dilewati." % len(errors) if errors else "."), to="/pensiun")

    @route("POST", "/account/employee", "super")
    def account_employee(self, req, sess, ctx):
        email = self.need_account(req.f("email"))
        to = "/account?email=" + quote(email)
        fields = {k: req.f(k).strip() for k in employees.FIELDS}
        clear = tuple(k for k in employees.FIELDS if not fields[k])
        _db, cats, _w = self.employee_data()
        try:
            before = self.employees.get(email) or {}
            rec = self.employees.set(email, fields, sess.user, cats, clear=clear)
            if not any(rec.get(k) for k in employees.FIELDS):
                self.employees.delete(email)
        except EmployeeError as ex:
            self.log(sess, req, "ubah_pegawai", email, "gagal")
            return self.back(sess, req, "err", str(ex), to=to)
        changed = [k for k in employees.FIELDS if before.get(k, "") != rec.get(k, "")] if rec else []
        self.log(sess, req, "ubah_pegawai", "%s: %s" % (email, ",".join(changed) or "tanpa perubahan"))
        self.export_pensiun()
        return self.back(sess, req, "ok", "Data pegawai %s disimpan." % email, to=to)

    # ---- arsip dan pembersihan -------------------------------------------
    @route("GET", "/mailops", "super")
    def mailops_get(self, req, sess, ctx):
        self.prune_deleted()
        q = req.q("q").strip().lower()[:64]
        status = req.q("status") if req.q("status") in views.JOB_FILTERS else "all"

        def num(name, pages):
            try:
                return min(max(1, int(req.q(name, "1"))), pages)
            except ValueError:
                return 1

        all_jobs, all_arch = self.mailops.jobs(), self.mailops.archives()
        jobs = [j for j in all_jobs if (status == "all" or j.state == views.JOB_FILTERS[status])
                and (not q or q in j.email.lower() or q in views.JOB_STATE.get(j.state, ("", j.state))[1].lower())]
        arch = [a for a in all_arch if not q or q in a.file.lower() or q in a.email.lower() or q in views._when(a.epoch)]
        jpages = max(1, -(-len(jobs) // PAGE_SIZE))
        apages = max(1, -(-len(arch) // PAGE_SIZE))
        jp, ap = num("jp", jpages), num("ap", apages)
        d = {"state": self.mailops.state(), "age": self.mailops.age(),
             "jobs": jobs[(jp - 1) * PAGE_SIZE: jp * PAGE_SIZE], "archives": arch[(ap - 1) * PAGE_SIZE: ap * PAGE_SIZE],
             "q": q, "status": status, "jp": jp, "jpages": jpages, "ap": ap, "apages": apages,
             "jtotal": len(jobs), "atotal": len(arch), "jall": len(all_jobs), "aall": len(all_arch),
             "results": self.mailops.results()[:15],
             "purge": self.cfg.purge_enabled, "grace": self.cfg.purge_grace_days, "now": int(time.time())}
        return Response(200, views.mailops_page(ctx, d))

    @route("POST", "/mailops", "super")
    def mailops_refresh(self, req, sess, ctx):
        try:
            self.mailops.submit_refresh()
        except MailOpsError as ex:
            self.log(sess, req, "mailops_perbarui", "", "gagal")
            return self.back(sess, req, "err", str(ex), to="/mailops")
        self.log(sess, req, "mailops_perbarui")
        return self.back(sess, req, "ok", "Permintaan pembaruan laporan dikirim. Muat ulang halaman beberapa detik lagi.", to="/mailops")

    @route("POST", "/mailops/cancel", "super")
    def mailops_cancel(self, req, sess, ctx):
        email = req.f("email").strip().lower()
        if not validators.valid_email(email, self.cfg.domain):
            return self.back(sess, req, "err", "Alamat surel tidak valid.", to="/mailops")
        try:
            self.mailops.submit_cancel(email)
        except MailOpsError as ex:
            self.log(sess, req, "pembersihan_batal", email, "gagal")
            return self.back(sess, req, "err", str(ex), to="/mailops")
        self.log(sess, req, "pembersihan_batal", email)
        return self.back(sess, req, "ok", "Permintaan pembatalan pembersihan %s dikirim. Muat ulang halaman beberapa detik lagi." % email, to="/mailops")

    RESTORABLE = ("waiting", "archiving", "failed", "cancelled")

    def restore_check(self, email):
        """(email, pekerjaan, cuplikan). Lempar StoreError dengan pesan jelas bila akun tidak bisa dipulihkan."""
        email = (email or "").strip().lower()
        if not validators.valid_email(email, self.cfg.domain):
            raise StoreError("Alamat surel tidak valid.")
        if self.store.has_account(email):
            raise StoreError("Akun %s sudah ada. Tidak ada yang perlu dipulihkan." % email)
        job = next((j for j in self.mailops.jobs() if j.email == email), None)
        if job is None:
            raise StoreError("Tidak ada pekerjaan pembersihan untuk %s di laporan. Buat akun lewat + Tambah akun." % email)
        if job.state == "purged":
            raise StoreError("Data surel %s sudah dibersihkan dan tidak bisa dikembalikan dari panel. Bila ada arsip, pulihkan dari arsip atau cadangan "
                             "(lihat docs/PENSIUN-DAN-ARSIP.md)." % email)
        if job.state not in self.RESTORABLE:
            raise StoreError("Pekerjaan pembersihan %s berstatus %s, tidak bisa dipulihkan dari sini." % (email, job.state))
        return email, job, self.deleted.get(email)

    @route("GET", "/mailops/restore", "super")
    def restore_get(self, req, sess, ctx):
        try:
            email, job, snap = self.restore_check(req.q("email"))
        except StoreError as ex:
            return self.back(sess, req, "err", str(ex), to="/mailops")
        quota = (snap or {}).get("quota_mb")
        return Response(200, views.restore_page(ctx, {"email": email, "job": job, "has_snap": snap is not None, "emp": (snap or {}).get("employee") or {},
                                                      "quota": self.store.default_quota_mb if quota is None else quota}))

    @route("POST", "/mailops/restore", "super")
    def restore_post(self, req, sess, ctx):
        raw = req.f("email").strip().lower()
        to = "/mailops/restore?email=" + quote(raw)
        try:
            email, job, snap = self.restore_check(raw)
        except StoreError as ex:
            self.log(sess, req, "pulihkan_akun", raw[:64], "gagal")
            return self.back(sess, req, "err", str(ex), to="/mailops")
        try:
            mb = self.parse_quota(req.f("quota_mb"), req.f("quota_unit", "mb"))
            pw, show = self.pick_password(req, email.split("@")[0])
        except StoreError as ex:
            self.log(sess, req, "pulihkan_akun", email, "gagal")
            return self.back(sess, req, "err", str(ex), to=to)
        warns = []
        # Batalkan pembersihan lebih dulu. Pekerja tetap memeriksa ulang akun di bawah kunci tepat sebelum menghapus,
        # jadi akun yang dibuat ulang selalu menang walau permintaan ini terlambat dibaca.
        try:
            self.mailops.submit_cancel(email)
        except MailOpsError:
            warns.append("Permintaan pembatalan pembersihan gagal dikirim, tetapi akun yang sudah ada mencegah penghapusan data.")
        try:
            self.store.add_account(email, sha512crypt.hash_password(pw), mb)
        except StoreError as ex:
            self.log(sess, req, "pulihkan_akun", email, "gagal")
            return self.back(sess, req, "err", str(ex), to=to)
        emp_note = "tanpa data pegawai"
        if snap is None:
            emp_text = "Cuplikan data pegawai tidak ada (akun dihapus sebelum versi 1.1.1), jadi data pegawai perlu diisi ulang lewat tombol Kelola."
        elif snap.get("employee"):
            try:
                self.employees.restore(email, snap["employee"])
                emp_note = "data pegawai dipulihkan"
                emp_text = "Data pegawai dipulihkan."
            except (EmployeeError, OSError):
                emp_text = "Data pegawai belum bisa dipulihkan (employees.json bermasalah), isi lewat tombol Kelola."
        else:
            emp_text = "Akun ini tidak punya data pegawai."
        for key, setter in (("send", self.store.set_send), ("receive", self.store.set_receive)):
            if (snap or {}).get(key) in ("suspend", "hold"):
                try:
                    setter(email, snap[key])
                except StoreError:
                    pass
        if (snap or {}).get("login") == "suspend":
            self.store.set_disabled(email, True)
        self.log(sess, req, "pulihkan_akun", "%s kuota=%s, %s" % (email, self.store.format_quota(mb), emp_note))
        self.deleted.remove(email)
        self.export_pensiun()
        text = "Akun %s dipulihkan. Surel lama akan muncul kembali di kotak surelnya setelah masuk. %s" % (email, emp_text)
        if (snap or {}).get("login") == "suspend" or (snap or {}).get("send") in ("suspend", "hold") or (snap or {}).get("receive") == "suspend":
            text += " Pembatasan sebelumnya ikut dipulihkan, periksa di bagian Pembatasan."
        for w in warns:
            sess.flash.append(("err", w, None))
        return self.back(sess, req, "ok", text, pw if show else None, "/account?email=" + quote(email))

    def grace_text(self):
        d = self.cfg.purge_grace_days
        return "setelah masa tenggang %d hari" % d if d else "segera"

    def snapshot_account(self, email):
        """Cuplikan akun SEBELUM dihapus: kuota, pembatasan, dan data pegawai (untuk tombol Pulihkan akun)."""
        rs = self.store.get_restrictions(email)
        try:
            emp = self.employees.get(email)
        except EmployeeError:
            emp = None
        return {"deleted_at": int(time.time()), "quota_mb": self.store.quota_mb(email), "send": rs["send"], "receive": rs["receive"],
                "login": "suspend" if dict(self.store.list_accounts()).get(email) else "allow", "employee": emp}

    def prune_deleted(self, now=None):
        """Buang cuplikan akun yang pekerjaan pembersihannya sudah selesai. Hanya bila laporan pekerja segar."""
        now = time.time() if now is None else now
        try:
            if self.mailops.state(now) != "ok":
                return []
            jobs = {j.email: j.state for j in self.mailops.jobs()}
            return self.deleted.prune(jobs, self.store.has_account, now)
        except OSError:
            return []

    def finish_delete(self, sess, req, emails, archive, snaps=None):
        """Setelah akun terhapus: hapus data pegawai, kirim permintaan arsip/pembersihan (design.md bagian 5).
        Akun sudah terhapus lebih dulu; kegagalan kirim hanya memberi peringatan. Mengembalikan (jenis flash, teks)."""
        failed, emp_fail = [], False
        for em in emails:
            if snaps and em in snaps and (self.cfg.purge_enabled or archive):
                try:
                    self.deleted.put(em, snaps[em])
                except OSError:
                    pass   # tanpa cuplikan, tombol Pulihkan tetap jalan tetapi tanpa data pegawai
            try:
                if self.employees.delete(em):
                    self.log(sess, req, "hapus_pegawai", em)
            except EmployeeError:
                emp_fail = True
            if not (self.cfg.purge_enabled or archive):
                continue
            try:
                self.mailops.submit_retire(em, archive)
            except MailOpsError:
                failed.append(em)
                self.log(sess, req, "bersihkan_gagal", em, "gagal")
                continue
            if archive:
                self.log(sess, req, "arsip_diminta", em)
            if self.cfg.purge_enabled:
                self.log(sess, req, "pembersihan_diminta", em, "grace %d hari" % self.cfg.purge_grace_days)
        self.export_pensiun()
        n = len(emails)
        head = "Akun %s dihapus." % emails[0] if n == 1 else "%d akun dihapus." % n
        if not self.cfg.purge_enabled and not archive:
            text = head + " Data surel di disk perlu dibersihkan manual."
        elif self.cfg.purge_enabled and archive:
            text = head + " Isi kotak surel akan diarsipkan, lalu data surel dibersihkan %s." % self.grace_text()
        elif self.cfg.purge_enabled:
            text = head + " Data surel dibersihkan otomatis %s (batalkan di menu Arsip & pembersihan)." % self.grace_text()
        else:
            text = head + " Isi kotak surel akan diarsipkan. Pembersihan otomatis dimatikan (MAILBOX_PURGE_ENABLED=0), data surel di disk tetap perlu dibersihkan manual."
        if failed:
            sess.flash.append(("err", "Peringatan: permintaan arsip/pembersihan gagal dikirim untuk %s. Akun tetap terhapus dan data surelnya masih di disk. "
                               "Periksa folder mailops dan mailserver, lalu bersihkan manual (docs/PENSIUN-DAN-ARSIP.md)." % ", ".join(failed[:5]), None))
        if emp_fail:
            sess.flash.append(("err", "Peringatan: data pegawai tidak bisa dihapus karena employees.json bermasalah.", None))
        return "ok", text

    @route("POST", "/accounts/bulk-delete", "super")
    def bulk_delete(self, req, sess, ctx):
        emails = []
        for raw in self.emails_from(req):
            try:
                em = self.need_account(raw)
            except StoreError:
                continue
            if em not in emails:
                emails.append(em)
        if not emails:
            return self.back(sess, req, "err", "Tidak ada akun yang dipilih.", to="/accounts")
        archive = req.f("archive") == "1"
        if req.f("confirm") != "ya":
            return Response(200, views.bulk_confirm_page(ctx, emails, self.delete_info()))
        snaps = {em: self.snapshot_account(em) for em in emails}
        for em in emails:
            self.store.delete_account(em)
            self.log(sess, req, "hapus_akun", em + (" arsip" if archive else ""))
        kind, text = self.finish_delete(sess, req, emails, archive, snaps)
        return self.back(sess, req, kind, text, to="/accounts")

    def delete_info(self):
        return {"purge": self.cfg.purge_enabled, "grace": self.cfg.purge_grace_days}

    @staticmethod
    def emails_from(req):
        return (req.form.get("emails") or [])[:100]

    def need_account(self, email):
        email = (email or "").strip().lower()
        if not validators.valid_email(email, self.cfg.domain) or not self.store.has_account(email):
            raise StoreError("Akun tidak ditemukan.")
        return email

    @route("GET", "/account", "any")
    def account_get(self, req, sess, ctx):
        try:
            email = self.need_account(req.q("email"))
        except StoreError as ex:
            return self.err(ctx, 404, str(ex))
        used = self.usage.user_bytes(email.split("@")[0])
        q = self.store.quota_mb(email)
        dis = dict(self.store.list_accounts()).get(email, False)
        self.autosuspend.poll()
        rs = self.store.get_restrictions(email)
        auto = self.autosuspend.records().get(email)
        hb = self.autosuspend.heartbeat() if self.cfg.auto_suspend else ("off", None)
        db, cats, notes = self.employee_data()
        rec = db.get(email) or {}
        if sess.role != "superadmin":   # helpdesk: NIP dan tanggal lahir disamarkan di server, tidak hanya di tampilan
            rec = {k: v for k, v in rec.items() if k not in ("nip", "tgl_lahir")}
            rec["nip_mask"] = emp_mask(db.get(email))
            rec["tgl_mask"] = "****-**-**" if (db.get(email) or {}).get("tgl_lahir") else ""
        st = employees.status(db.get(email) or {}, datetime.date.today(), self.cfg, cats)
        return Response(200, views.account_page(ctx, {"email": email, "emp": rec, "emp_status": st, "cats": cats.ordered(), "emp_notes": notes,
                                                      "grace": self.cfg.purge_grace_days, "purge": self.cfg.purge_enabled,
                                                      "inactive": self.last.inactive(email, time.time(), self.cfg.inactive_days),
                                                      "auto": auto, "auto_cfg": self.autosuspend_cfg(), "auto_hb": hb, "used": used, "quota": q, "pct": views.pct(used, q),
                                                      "disabled": dis, "last": fmt_epoch(self.last.get().get(email)) or None,
                                                      "send": rs["send"], "receive": rs["receive"],
                                                      "webmail": self.cfg.webmail_url}))

    def autosuspend_cfg(self):
        c = self.cfg
        return {"enabled": c.auto_suspend, "hour": c.as_per_hour, "day": c.as_per_day, "msg": c.as_max_rcpt,
                "action": c.as_action, "exempt": list(c.as_exempt)}

    def pick_password(self, req, username):
        """Kembalikan (kata sandi, tampilkan_sekali). Lempar StoreError bila tidak lolos kebijakan."""
        if req.f("generate"):
            return auth.generate_password(16), True
        pw = req.f("password")
        err = auth.check_password(pw, username, self.cfg.domain)
        if err:
            raise StoreError(err)
        return pw, False

    @route("GET", "/accounts/new", "super")
    def new_get(self, req, sess, ctx):
        return Response(200, views.new_account_page(ctx, self.cfg.domain, self.cfg.default_quota_mb, cats=self.employee_data()[1].ordered()))

    def parse_quota(self, text, unit="mb"):
        """MB dari isian kuota. unit: mb | gb | unlimited (0 = tanpa batas, Dovecot quota_storage_size 0)."""
        unit = (unit or "mb").strip().lower()
        if unit == "unlimited":
            return UNLIMITED
        if unit not in ("mb", "gb"):
            raise StoreError("Satuan kuota harus MB, GB, atau Tanpa batas.")
        try:
            n = int((text or "").strip())
        except ValueError:
            raise StoreError("Kuota harus berupa angka bulat (%s)." % unit.upper())
        mb = n * 1024 if unit == "gb" else n
        if not self.cfg.quota_min_mb <= mb <= self.cfg.quota_max_mb:
            raise StoreError("Kuota harus antara %d MB dan %d MB (%d GB)." % (
                self.cfg.quota_min_mb, self.cfg.quota_max_mb, self.cfg.quota_max_mb // 1024))
        return mb

    @staticmethod
    def quota_text(mb):
        return "tanpa batas" if mb == UNLIMITED else ("%d GB" % (mb // 1024) if mb % 1024 == 0 else "%d MB" % mb)

    @route("POST", "/accounts/new", "super")
    def new_post(self, req, sess, ctx):
        local = req.f("local").strip().lower()
        try:
            if not validators.valid_local(local):
                raise StoreError("Nama email hanya boleh huruf kecil, angka, titik, garis bawah, dan strip (tanpa @).")
            email = "%s@%s" % (local, self.cfg.domain)
            mb = self.parse_quota(req.f("quota_mb"), req.f("quota_unit", "mb"))
            pw, show = self.pick_password(req, local)
            # Data pegawai divalidasi penuh SEBELUM akun dibuat agar tidak ada akun setengah jadi
            efields = {k: req.f(k).strip() for k in employees.FIELDS}
            has_emp = any(efields.values())
            _db, cats, _w = self.employee_data()
            if has_emp:
                try:
                    employees.merge_record(self.employees.all(), email, efields, sess.user, cats, datetime.date.today())
                except EmployeeError as ex:
                    raise StoreError(str(ex))
            self.store.add_account(email, sha512crypt.hash_password(pw), mb)
        except StoreError as ex:
            self.log(sess, req, "tambah_akun", local[:64], "gagal")
            keep = {"local": local, "quota_mb": req.f("quota_mb")}
            keep.update({k: req.f(k).strip() for k in employees.FIELDS})
            return Response(400, views.new_account_page({**ctx, "flash": [("err", str(ex), None)]}, self.cfg.domain,
                                                         self.cfg.default_quota_mb, keep, cats=self.employee_data()[1].ordered()))
        self.log(sess, req, "tambah_akun", email)
        warn_emp = ""
        if has_emp:
            try:
                rec = self.employees.set(email, efields, sess.user, cats)
                self.log(sess, req, "ubah_pegawai", "%s: %s" % (email, ",".join(k for k in employees.FIELDS if rec.get(k))))
            except EmployeeError:
                warn_emp = " Data pegawai belum tersimpan, isi lewat tombol Kelola."
        self.export_pensiun()
        return self.back(sess, req, "ok", "Akun %s dibuat.%s" % (email, warn_emp), pw if show else None, "/account?email=" + quote(email))

    @route("POST", "/account/password", "any")
    def account_password(self, req, sess, ctx):
        email = self.need_account(req.f("email"))
        to = "/account?email=" + quote(email)
        try:
            pw, show = self.pick_password(req, email)
        except StoreError as ex:
            return self.back(sess, req, "err", str(ex), to=to)
        self.store.set_password(email, sha512crypt.hash_password(pw))
        self.log(sess, req, "reset_password", email)
        return self.back(sess, req, "ok", "Kata sandi %s diubah." % email, pw if show else None, to)

    @route("POST", "/account/quota", "super")
    def account_quota(self, req, sess, ctx):
        email = self.need_account(req.f("email"))
        to = "/account?email=" + quote(email)
        try:
            mb = self.parse_quota(req.f("quota_mb"), req.f("quota_unit", "mb"))
        except StoreError as ex:
            self.log(sess, req, "ubah_kuota", email, "gagal")
            return self.back(sess, req, "err", str(ex), to=to)
        self.store.set_quota(email, mb)
        self.log(sess, req, "ubah_kuota", "%s=%s" % (email, self.store.format_quota(mb)))
        return self.back(sess, req, "ok", "Kuota %s menjadi %s." % (email, self.quota_text(mb)), to=to)

    @route("POST", "/account/restrictions", "super")
    def account_restrictions(self, req, sess, ctx):
        """Kirim (allow|suspend|hold), terima (allow|suspend), login (allow|suspend = nonaktifkan akun).
        Hanya kolom yang dikirim yang diubah. Semua divalidasi dulu sebelum ada yang ditulis."""
        email = self.need_account(req.f("email"))
        to = "/account?email=" + quote(email)
        want = {}
        for key, allowed in (("send", SEND_STATES), ("receive", RECEIVE_STATES), ("login", ("allow", "suspend"))):
            v = req.f(key).strip().lower()
            if v and v not in allowed:
                self.log(sess, req, "batasi_" + key, email, "gagal")
                return self.back(sess, req, "err", "Nilai %s tidak valid." % key, to=to)
            if v:
                want[key] = v
        cur = self.store.get_restrictions(email)
        cur["login"] = "suspend" if dict(self.store.list_accounts()).get(email) else "allow"
        changed = []
        for key in ("send", "receive", "login"):
            if key in want and want[key] != cur[key]:
                if key == "send" and want[key] == "allow" and self.cfg.auto_suspend:
                    self.autosuspend.restore(email)   # catat juga titik awal hitungan di mailserver, ada rekaman atau tidak
                elif key == "send":
                    self.store.set_send(email, want[key])
                elif key == "receive":
                    self.store.set_receive(email, want[key])
                else:
                    self.store.set_disabled(email, want[key] == "suspend")
                self.log(sess, req, "batasi_" + key, "%s: %s->%s" % (email, cur[key], want[key]))
                changed.append(key)
        if not changed:
            return self.back(sess, req, "ok", "Tidak ada perubahan pembatasan untuk %s." % email, to=to)
        return self.back(sess, req, "ok", "Pembatasan %s diperbarui (%s)." % (email, ", ".join(changed)), to=to)

    @route("POST", "/account/autosuspend/restore", "super")
    def autosuspend_restore(self, req, sess, ctx):
        """Pulihkan akun yang ditangguhkan otomatis: izinkan kirim lagi dan mulai hitungan dari nol."""
        email = self.need_account(req.f("email"))
        to = "/account?email=" + quote(email)
        if self.store.get_restrictions(email)["send"] == "allow":
            return self.back(sess, req, "ok", "Pengiriman %s sudah diizinkan." % email, to=to)
        noted = self.autosuspend.restore(email)
        self.log(sess, req, "pulihkan_otomatis", email)
        msg = "Pengiriman %s dipulihkan. Hitungan batas dimulai dari nol." % email
        if not noted:
            msg += " Permintaan ke mailserver gagal ditulis, akun bisa terdeteksi lagi bila masih di atas batas (lihat docs/AKUN-SPAM.md)."
        return self.back(sess, req, "ok", msg, to=to)

    @route("POST", "/password/generate", "any")
    def password_generate(self, req, sess, ctx):
        """Kata sandi kuat buatan server, dikirim sekali sebagai JSON dan tidak disimpan. Admin lalu memakainya di
        isian kata sandi. Tidak pernah masuk audit atau log."""
        self.log(sess, req, "buat_password")
        body = json.dumps({"password": auth.generate_password(16)})
        return Response(200, body.encode(), "application/json; charset=utf-8", [("Cache-Control", "no-store")])

    # ---- antrean tahan -------------------------------------------------
    @route("GET", "/holdqueue", "super")
    def holdqueue(self, req, sess, ctx):
        state, age, rows = self.holdq.report()
        return Response(200, views.holdqueue_page(ctx, state, age, rows[:500], self.holdq.counts_by_sender(), self.holdq.results()[:10]))

    @route("POST", "/holdqueue/action", "super")
    def holdqueue_action(self, req, sess, ctx):
        action = req.f("action").strip()
        arg = req.f("sender" if action.endswith("-sender") else "qid").strip()
        try:
            rid = self.holdq.submit(action, arg)
        except HoldError as ex:
            self.log(sess, req, "antrean_" + action[:20], arg[:80], "gagal")
            return self.back(sess, req, "err", str(ex), to="/holdqueue")
        self.log(sess, req, "antrean_" + action, arg or "-")
        return self.back(sess, req, "ok", "Permintaan dikirim ke mailserver (id %s). Muat ulang halaman beberapa detik lagi." % rid[:8],
                         to="/holdqueue")

    @route("POST", "/account/toggle", "super")
    def account_toggle(self, req, sess, ctx):
        email = self.need_account(req.f("email"))
        disable = req.f("state") == "disable"
        self.store.set_disabled(email, disable)
        self.log(sess, req, "nonaktifkan" if disable else "aktifkan", email)
        return self.back(sess, req, "ok", "Akun %s %s." % (email, "dinonaktifkan" if disable else "diaktifkan"),
                         to="/account?email=" + quote(email))

    @route("POST", "/account/delete", "super")
    def account_delete(self, req, sess, ctx):
        email = self.need_account(req.f("email"))
        if req.f("confirm").strip().lower() != email:
            return self.back(sess, req, "err", "Konfirmasi tidak cocok. Akun tidak dihapus.", to="/account?email=" + quote(email))
        archive = req.f("archive") == "1"
        snaps = {email: self.snapshot_account(email)}
        self.store.delete_account(email)
        self.log(sess, req, "hapus_akun", email + (" arsip" if archive else ""))
        kind, text = self.finish_delete(sess, req, [email], archive, snaps)
        return self.back(sess, req, kind, text, to="/accounts")

    # ---- alias -----------------------------------------------------
    @route("GET", "/aliases", "super")
    def aliases(self, req, sess, ctx):
        return Response(200, views.aliases_page(ctx, self.store.list_aliases(), self.cfg.domain))

    @route("POST", "/aliases/add", "super")
    def alias_add(self, req, sess, ctx):
        local = req.f("local").strip().lower()
        if not validators.valid_local(local):
            return self.back(sess, req, "err", "Nama alias tidak valid.", to="/aliases")
        src = "%s@%s" % (local, self.cfg.domain)
        targets = [t.strip() for t in req.f("targets").split(",") if t.strip()]
        self.store.add_alias(src, targets)
        self.log(sess, req, "tambah_alias", src)
        return self.back(sess, req, "ok", "Alias %s ditambahkan." % src, to="/aliases")

    @route("POST", "/aliases/delete", "super")
    def alias_delete(self, req, sess, ctx):
        src = req.f("source").strip().lower()
        if not validators.valid_email(src, self.cfg.domain):
            return self.back(sess, req, "err", "Alias tidak valid.", to="/aliases")
        self.store.delete_alias(src)
        self.log(sess, req, "hapus_alias", src)
        return self.back(sess, req, "ok", "Alias %s dihapus." % src, to="/aliases")

    # ---- audit dan admin ------------------------------------------
    @route("GET", "/audit", "super")
    def audit_view(self, req, sess, ctx):
        return Response(200, views.audit_page(ctx, self.audit.tail(200)))

    @route("GET", "/admins", "super")
    def admins_get(self, req, sess, ctx):
        return Response(200, views.admins_page(ctx, self.admins.overview(), sess.user))

    @route("GET", "/admins/new", "super")
    def admins_new_get(self, req, sess, ctx):
        return Response(200, views.admin_new_page(ctx))

    @route("POST", "/admins/new", "super")
    def admins_new(self, req, sess, ctx):
        name = req.f("name").strip().lower()
        try:
            pw, show = self.pick_password(req, name)
            self.admins.create(name, pw, req.f("role"))
        except (StoreError, ValueError) as ex:
            self.log(sess, req, "tambah_admin", name[:32], "gagal")
            return self.back(sess, req, "err", str(ex), to="/admins/new")
        self.log(sess, req, "tambah_admin", "%s (%s)" % (name, req.f("role")))
        if show:
            sess.flash.append(("ok", "Kata sandi awal admin %s:" % name, pw))
        return self.back(sess, req, "ok", "Admin %s dibuat. Serahkan kata sandi awal lewat jalur aman. Saat pertama masuk, admin mengosongkan kolom 2FA lalu mendaftarkan 2FA sendiri. Segera suruh admin masuk, karena siapa pun yang tahu kata sandi awal sebelum itu dapat mendaftarkan 2FA lebih dulu." % name,
                         None, "/admins")

    @route("POST", "/admins/reset-totp", "super")
    def admins_reset(self, req, sess, ctx):
        name = req.f("name").strip().lower()
        if name == sess.user:
            return self.back(sess, req, "err", "Untuk 2FA Anda sendiri pakai menu Ganti 2FA saya.", to="/admins")
        try:
            self.admins.reset_totp(name)
        except ValueError as ex:
            return self.back(sess, req, "err", str(ex), to="/admins")
        self.sessions.destroy_user(name)
        self.log(sess, req, "reset_2fa", name)
        self.revoke_trust(sess.user, sess.role, req.ip, name, "reset 2FA")
        return self.back(sess, req, "ok", "2FA %s direset. Admin itu mendaftar ulang 2FA saat masuk berikutnya (kolom 2FA dikosongkan, cukup kata sandi). Tidak ada token yang perlu diserahkan." % name,
                         None, "/admins")

    def _admin_target(self, req, sess, self_msg=None):
        """Nama admin dari form. Kembalikan (nama, None) atau (None, respons galat)."""
        name = req.f("name").strip().lower()[:64]
        if self.admins.get(name) is None:
            return None, self.back(sess, req, "err", "Admin tidak ditemukan.", to="/admins")
        if self_msg and name == sess.user:
            return None, self.back(sess, req, "err", self_msg, to="/admins")
        return name, None

    @route("POST", "/admins/role", "super")
    def admins_role(self, req, sess, ctx):
        name, bad = self._admin_target(req, sess, "Anda tidak dapat mengubah peran Anda sendiri.")
        if bad:
            return bad
        role = req.f("role")
        try:
            self.admins.set_role(name, role)
        except ValueError as ex:
            self.log(sess, req, "ubah_peran_admin", name, "gagal")
            return self.back(sess, req, "err", str(ex), to="/admins")
        self.sessions.destroy_user(name)
        self.log(sess, req, "ubah_peran_admin", "%s -> %s" % (name, role))
        return self.back(sess, req, "ok", "Peran %s diubah menjadi %s. Sesi admin itu dicabut." % (name, role), to="/admins")

    @route("POST", "/admins/reset-password", "super")
    def admins_reset_password(self, req, sess, ctx):
        name, bad = self._admin_target(req, sess, "Untuk kata sandi Anda sendiri pakai menu Kata sandi saya.")
        if bad:
            return bad
        pw = auth.generate_password(16)
        try:
            self.admins.reset_password(name, pw)
        except ValueError as ex:
            self.log(sess, req, "reset_sandi_admin", name, "gagal")
            return self.back(sess, req, "err", str(ex), to="/admins")
        self.sessions.destroy_user(name)
        self.revoke_trust(sess.user, sess.role, req.ip, name, "reset kata sandi")
        self.log(sess, req, "reset_sandi_admin", name)
        sess.flash.append(("ok", "Kata sandi baru admin %s (tampil sekali):" % name, pw))
        return self.back(sess, req, "ok", "Kata sandi %s direset. Serahkan lewat jalur aman. 2FA admin itu tidak berubah." % name, None, "/admins")

    @route("POST", "/admins/toggle", "super")
    def admins_toggle(self, req, sess, ctx):
        name, bad = self._admin_target(req, sess, "Anda tidak dapat menonaktifkan akun Anda sendiri.")
        if bad:
            return bad
        disable = req.f("disable") == "1"
        try:
            self.admins.set_disabled(name, disable)
        except ValueError as ex:
            self.log(sess, req, "nonaktifkan_admin" if disable else "aktifkan_admin", name, "gagal")
            return self.back(sess, req, "err", str(ex), to="/admins")
        if disable:
            self.sessions.destroy_user(name)
            self.revoke_trust(sess.user, sess.role, req.ip, name, "dinonaktifkan")
        self.log(sess, req, "nonaktifkan_admin" if disable else "aktifkan_admin", name)
        return self.back(sess, req, "ok", "Admin %s %s." % (name, "dinonaktifkan" if disable else "diaktifkan"), to="/admins")

    @route("POST", "/admins/delete", "super")
    def admins_delete(self, req, sess, ctx):
        name, bad = self._admin_target(req, sess, "Anda tidak dapat menghapus akun Anda sendiri.")
        if bad:
            return bad
        if req.f("confirm").strip().lower() != name:
            self.log(sess, req, "hapus_admin", name, "gagal")
            return self.back(sess, req, "err", "Konfirmasi tidak cocok. Ketik nama admin %s persis untuk menghapus." % name, to="/admins")
        try:
            self.admins.delete(name)
        except ValueError as ex:
            self.log(sess, req, "hapus_admin", name, "gagal")
            return self.back(sess, req, "err", str(ex), to="/admins")
        self.sessions.destroy_user(name)
        self.revoke_trust(sess.user, sess.role, req.ip, name, "admin dihapus")
        self.log(sess, req, "hapus_admin", name)
        return self.back(sess, req, "ok", "Admin %s dihapus." % name, to="/admins")

    # ---- perangkat tepercaya --------------------------------------
    @route("GET", "/devices", "any")
    def devices_get(self, req, sess, ctx):
        cur = self.trust.id_of(req.cookies.get(self.trust_cookie, ""))
        return Response(200, views.devices_page(ctx, self.trust.list(sess.user), cur))

    @route("POST", "/devices/revoke", "any")
    def devices_revoke(self, req, sess, ctx):
        if self.trust.revoke(sess.user, req.f("id")[:16]):
            self.log(sess, req, "trust_dicabut", "%s: 1 perangkat (dicabut sendiri)" % sess.user)
            return self.back(sess, req, "ok", "Perangkat dicabut.", to="/devices")
        return self.back(sess, req, "err", "Perangkat tidak ditemukan.", to="/devices")

    @route("POST", "/devices/revoke-all", "any")
    def devices_revoke_all(self, req, sess, ctx):
        n = self.revoke_trust(sess.user, sess.role, req.ip, sess.user, "dicabut sendiri")
        resp = self.back(sess, req, "ok", "%d perangkat dicabut." % n, to="/devices")
        resp.headers.append(("Set-Cookie", self.trust_cookie_header("", clear=True)))
        return resp

    @route("POST", "/admins/revoke-devices", "super")
    def admins_revoke_devices(self, req, sess, ctx):
        name = req.f("name").strip().lower()
        if self.admins.get(name) is None:
            return self.back(sess, req, "err", "Admin tidak ditemukan.", to="/admins")
        n = self.revoke_trust(sess.user, sess.role, req.ip, name, "dicabut superadmin")
        return self.back(sess, req, "ok", "%d perangkat tepercaya %s dicabut." % (n, name), to="/admins")

    @route("GET", "/password", "any")
    def mypassword_get(self, req, sess, ctx):
        return Response(200, views.mypassword_page(ctx))

    @route("POST", "/password", "any")
    def mypassword_post(self, req, sess, ctx):
        if req.f("new") != req.f("new2"):
            return self.back(sess, req, "err", "Pengulangan kata sandi tidak sama.", to="/password")
        try:
            self.admins.change_password(sess.user, req.f("old"), req.f("new"))
        except ValueError as ex:
            self.log(sess, req, "ganti_password_admin", sess.user, "gagal")
            return self.back(sess, req, "err", str(ex), to="/password")
        self.log(sess, req, "ganti_password_admin", sess.user)
        self.revoke_trust(sess.user, sess.role, req.ip, sess.user, "kata sandi diganti")
        self.sessions.destroy_user(sess.user)
        return redirect("/login", [("Set-Cookie", self.cookie_header("", clear=True))])


def parse_multipart(ctype, body):
    """Urai multipart/form-data dengan paket email pustaka standar (cgi dihapus di Python 3.13).

    Mengembalikan (form, files, rusak). Bagian dengan filename menjadi berkas (bytes), selain itu kolom teks.
    Maksimal 8 bagian; cacat struktur (defects) atau bagian tanpa nama membuat seluruh unggahan dianggap rusak."""
    try:
        msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
            b"Content-Type: " + ctype.encode("latin-1", "replace") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
        if not msg.is_multipart() or msg.defects:
            return {}, {}, True
        form, files = {}, {}
        for i, part in enumerate(msg.iter_parts()):
            if i >= 8 or part.defects:
                return {}, {}, True
            name = part.get_param("name", header="content-disposition")
            if not name or part.get_content_disposition() != "form-data":
                return {}, {}, True
            data = part.get_payload(decode=True) or b""
            if part.get_filename() is not None:
                files[name] = data
            else:
                form.setdefault(name, []).append(data.decode("utf-8", errors="replace"))
        return form, files, False
    except Exception:  # noqa: BLE001 - unggahan rusak apa pun bentuknya ditolak dengan 400, bukan 500
        return {}, {}, True


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "AdminPanel"
        sys_version = ""
        protocol_version = "HTTP/1.1"
        timeout = 15  # klien yang macet tidak boleh menahan thread selamanya

        def log_message(self, fmt, *args):  # tanpa query string dan tanpa isi permintaan
            sys.stderr.write("%s %s %s\n" % (self.client_address[0], self.command, urlsplit(self.path).path))

        def _send(self, resp):
            self.send_response(resp.status)
            self.send_header("Content-Type", resp.ctype)
            self.send_header("Content-Length", str(len(resp.body)))
            for k, v in SEC_HEADERS:
                self.send_header(k, v)
            if resp.dynamic:
                self.send_header("Cache-Control", "no-store")
            for k, v in resp.headers:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(resp.body)

        def _run(self):
            parts = urlsplit(self.path)
            cookies = {}
            for item in self.headers.get("Cookie", "").split(";"):
                k, _, v = item.strip().partition("=")
                if k:
                    cookies[k] = v
            form, files, bad = {}, {}, False
            if self.command == "POST":
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    n = -1
                multipart = parts.path == IMPORT_PATH   # satu-satunya rute dengan unggahan berkas
                if n < 0 or n > (IMPORT_BODY_MAX if multipart else app.cfg.max_body):
                    self.close_connection = True
                    return self._send(Response(413, "Permintaan terlalu besar.", "text/plain; charset=utf-8"))
                ctype = self.headers.get("Content-Type", "")
                if multipart and ctype.split(";")[0].strip().lower() == "multipart/form-data":
                    form, files, bad = parse_multipart(ctype, self.rfile.read(n))
                    if bad:
                        return self._send(Response(400, "Unggahan tidak terbaca.", "text/plain; charset=utf-8"))
                elif multipart or ctype.split(";")[0].strip() != "application/x-www-form-urlencoded":
                    return self._send(Response(415, "Tipe konten tidak didukung.", "text/plain; charset=utf-8"))
                else:
                    raw = self.rfile.read(n).decode("utf-8", errors="replace")
                    form = parse_qs(raw, keep_blank_values=True, max_num_fields=130)
            req = Request(self.command, parts.path, parse_qs(parts.query, keep_blank_values=True, max_num_fields=30),
                          form, self.headers, cookies, app.client_ip(self.client_address[0], self.headers), files, bad)
            try:
                resp = app.handle(req)
            except Exception as ex:  # jangan bocorkan detail ke klien, tetapi catat jejak lengkap ke stderr
                sys.stderr.write("galat internal pada %s %s: %s\n%s" % (
                    req.method, req.path, type(ex).__name__, traceback.format_exc()))
                sys.stderr.flush()
                resp = Response(500, "Terjadi galat internal.", "text/plain; charset=utf-8")
            self._send(resp)

        do_GET = do_POST = _run

        def _other(self):
            self._send(Response(405, "Metode tidak diizinkan.", "text/plain; charset=utf-8"))
        do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _other

    return Handler


def check_data_dir(cfg):
    """Daftar masalah izin pada direktori data (teks Indonesia tanpa rahasia). Kosong bila semuanya baik."""
    d = cfg.data_dir
    uid, gid = os.geteuid(), os.getegid()
    fix = "Perbaiki di host: sudo chown -R %d:%d data/admin (atau scripts/setup.sh), lalu docker compose restart admin." % (uid, gid)
    try:
        os.makedirs(d, exist_ok=True)
    except OSError as ex:
        return ["Direktori data %s tidak dapat dibuat (%s). Panel berjalan sebagai UID %d. %s" % (d, ex.strerror or type(ex).__name__, uid, fix)]
    probs = []
    if not os.path.isdir(d) or not os.access(d, os.R_OK | os.W_OK | os.X_OK):
        probs.append("Direktori data %s tidak dapat dibaca atau ditulis oleh UID %d GID %d." % (d, uid, gid))
    else:
        try:
            fd, tmp = tempfile.mkstemp(dir=d, prefix=".cek-")
            os.close(fd)
            os.unlink(tmp)
        except OSError as ex:
            probs.append("Tidak dapat membuat berkas di %s (%s)." % (d, ex.strerror or type(ex).__name__))
    for name in ("admins.json", "trusted-devices.json", "lockout-user.json", "lockout-ip.json", "audit.log"):
        path = os.path.join(d, name)
        if os.path.exists(path) and not os.access(path, os.R_OK | os.W_OK):
            try:
                owner = "UID %d GID %d" % (os.stat(path).st_uid, os.stat(path).st_gid)
            except OSError:
                owner = "tidak diketahui"
            probs.append("Berkas %s tidak dapat dibaca atau ditulis oleh UID %d (pemilik berkas: %s)." % (name, uid, owner))
    if probs:
        probs.append(fix)
    return probs


class LimitedServer(ThreadingHTTPServer):
    """Batasi sambungan serentak. Kontainer punya pids_limit 64: tanpa batas, puluhan sambungan lambat
    (slowloris yang lolos dari Caddy) menghabiskan utas dan membuat healthcheck gagal. Sambungan di atas batas
    ditutup tanpa jawaban; klien sah mencoba lagi. Utas pemangkas audit dan deteksi memakai sebagian sisa pids."""
    max_connections = 40

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._slots = threading.BoundedSemaphore(self.max_connections)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def serve(cfg: Config):
    probs = check_data_dir(cfg)
    if probs:
        sys.stderr.write("GALAT: panel admin tidak dapat memakai direktori data.\n" + "".join("  - %s\n" % p for p in probs))
        sys.stderr.flush()
        raise SystemExit(1)
    app = App(cfg)
    srv = LimitedServer((cfg.bind, cfg.port), make_handler(app))
    srv.daemon_threads = True
    threading.Thread(target=app.maintenance_loop, daemon=True, name="audit-prune").start()
    if cfg.auto_suspend:
        threading.Thread(target=app.autosuspend.run, daemon=True, name="autosuspend").start()
    return srv
