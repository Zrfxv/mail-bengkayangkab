"""Tampilan HTML. Setiap nilai dinamis melewati e() (html.escape)."""
import os
import re
import time
from html import escape
from urllib.parse import quote

from . import qr


def e(v):
    return escape(str(v), quote=True)


def fmt_bytes(n):
    if n is None:
        return "?"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            s = ("%.0f" % n) if unit == "B" else ("%.1f" % n)
            return s.replace(".", ",") + " " + unit
        n /= 1024


def fmt_quota(mb):
    """Kuota dalam MB sebagai teks; 0 berarti tanpa batas."""
    return "Tanpa batas" if not mb else fmt_bytes(mb * 1048576)


def pct(used, quota_mb):
    if used is None or not quota_mb:
        return None
    return min(999, int(used * 100 / (quota_mb * 1024 * 1024)))


def pct_exact(used, quota_mb):
    if used is None or not quota_mb:
        return None
    return used * 100.0 / (quota_mb * 1024 * 1024)


def num(x, digits=2):
    return ("%.*f" % (digits, x)).replace(".", ",")


def bar(p):
    if p is None:
        return '<span class="muted">tidak diketahui</span>'
    cls = "crit" if p >= 100 else "warn" if p >= 80 else "ok"
    return '<progress class="bar %s" value="%d" max="100">%d%%</progress> <span class="pct">%d%%</span>' % (
        cls, min(p, 100), p, p)


def csrf_field(ctx):
    return '<input type="hidden" name="csrf" value="%s">' % e(ctx["csrf"])


NAV = [("/", "Ringkasan", "any"), ("/accounts", "Akun", "any"), ("/aliases", "Alias", "super"),
       ("/holdqueue", "Antrean tahan", "super"), ("/audit", "Audit", "super")]
THEME_BTN = '<button type="button" class="btn small ghost theme" data-theme-toggle aria-label="Ganti tema terang atau gelap" title="Ganti tema">Tema</button>'


def app_version():
    """Versi dari berkas VERSION (ADMIN_VERSION_FILE, bawaan /srv/VERSION, lalu akar repositori); "tidak diketahui" bila tidak ada."""
    here = os.path.dirname(os.path.abspath(__file__))
    for path in (os.environ.get("ADMIN_VERSION_FILE"), "/srv/VERSION", os.path.join(here, "..", "..", "VERSION")):
        if not path:
            continue
        try:
            with open(path, encoding="utf-8") as f:
                v = f.read(64).strip()
        except OSError:
            continue
        if re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,31}", v):
            return v
    return "tidak diketahui"


def page(title, body, ctx, active="", actions="", center=False):
    if ctx.get("user"):
        links = "".join(
            '<a href="%s"%s>%s</a>' % (p, ' class="on"' if p == active else "", t)
            for p, t, need in NAV if need == "any" or ctx["role"] == "superadmin")
        menu = '<a href="/password">Kata sandi saya</a><a href="/recovery">Kode pemulihan 2FA</a><a href="/2fa/change">Ganti 2FA saya</a>'
        if ctx.get("trust_days"):
            menu += '<a href="/devices">Perangkat tepercaya</a>'
        if ctx["role"] == "superadmin":
            menu += '<a href="/admins">Kelola admin</a>'
        menu += '<form method="post" action="/logout">%s<button type="submit">Keluar</button></form>' % csrf_field(ctx)
        nav = ('<nav class="nav">%s</nav>%s<details class="user"><summary>%s <small>(%s)</small></summary>'
               '<div class="menu">%s</div></details>') % (links, THEME_BTN, e(ctx["user"]), e(ctx["role"]), menu)
    else:
        nav = '<span class="grow"></span>' + THEME_BTN
    # Laci menu: di layar sempit tombol hamburger membuka laci (app.js). Tanpa JS semua tautan tetap terlihat.
    # Sebelum masuk hanya ada tombol Tema, jadi tidak perlu laci.
    if ctx.get("user"):
        nav = ('<button type="button" class="navtoggle" data-nav-toggle aria-expanded="false" aria-controls="navdrawer" '
               'aria-label="Buka menu"><span class="bars" aria-hidden="true"></span></button>'
               '<div class="drawer" id="navdrawer" data-nav-drawer>%s</div>') % nav
    flash = ""
    for i, (kind, text, secret) in enumerate(ctx.get("flash", [])):
        sec = ""
        if secret:
            gid = "gp" if i == 0 else "gp%d" % i
            sec = (' <code id="%s" class="secret">%s</code> <button type="button" class="btn small" data-copy="%s">Salin</button>'
                   ' <span class="muted">Tampil sekali saja, catat sekarang.</span>') % (gid, e(secret), gid)
        flash += '<div class="flash %s" role="status">%s%s</div>' % (e(kind), e(text), sec)
    if ctx.get("warn"):
        flash += '<div class="flash err" role="alert">%s</div>' % e(ctx["warn"])
    return ('<!doctype html><html lang="id"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="color-scheme" content="light dark">'
            '<title>%s | Panel Admin Email Bengkayang</title>'
            '<link rel="icon" href="/static/favicon.ico"><link rel="stylesheet" href="/static/style.css">'
            '<script src="/static/theme.js"></script><script src="/static/app.js" defer></script></head><body>'
            '<header class="top"><div class="container head"><a class="brand" href="/">'
            '<img class="logo" src="/static/logo.png" alt="Lambang Kabupaten Bengkayang" width="40" height="56">'
            '<span>Panel Admin Email<small>Kabupaten Bengkayang</small></span></a>%s</div></header>'
            '<main class="container%s">%s<div class="pagehead"><h1>%s</h1>%s</div>%s</main>'
            '<footer class="foot"><div class="container">Pemerintah Kabupaten Bengkayang. Semua tindakan admin dicatat. <span class="ver">Versi %s</span></div></footer>'
            '</body></html>') % (e(title), nav, " center" if center else "", flash, e(title), actions, body, e(app_version()))


def login_page(ctx, error="", need_code=True):
    err = '<div class="flash err" role="alert">%s</div>' % e(error) if error else ""
    trust_box = ('<label class="check"><input type="checkbox" name="trust" value="1"> Percayai perangkat ini selama %d hari</label>'
                 '<p class="muted">Jangan dicentang di komputer bersama. Kata sandi tetap selalu diminta.</p>' % ctx["trust_days"]
                 ) if ctx.get("trust_days") else ""
    body = ('%s<form method="post" action="/login" class="card narrow" autocomplete="off">%s'
            '<label>Nama admin<input name="username" required maxlength="64" autocapitalize="none" autofocus></label>'
            '<label>Kata sandi<input name="password" type="password" required maxlength="256" autocomplete="current-password"></label>'
            '<label>Kode 2FA (6 digit) atau kode pemulihan<input name="code" maxlength="16" autocomplete="one-time-code"></label>'
            '<p class="muted">Pertama kali masuk atau 2FA baru direset? Kosongkan kolom kode 2FA, isi nama dan kata sandi, lalu daftarkan 2FA di halaman berikutnya.</p>'
            '%s'
            '<button class="btn" type="submit">Masuk</button></form>') % (err, csrf_field(ctx), trust_box)
    return page("Masuk", body, ctx, center=True)


def enroll_page(ctx, secret, uri, action="/enroll"):
    body = ('<div class="card narrow"><p>Buka aplikasi autentikator (Google Authenticator, Aegis, FreeOTP, dan sejenisnya), '
            'pilih tambah akun, lalu <strong>pindai kode QR</strong> ini:</p>'
            '<div class="qr">%s</div>'
            '<details><summary>Tidak bisa memindai? Masukkan kunci secara manual</summary>'
            '<p>Jenis berbasis waktu (TOTP), kunci:</p><p><code class="secret">%s</code></p>'
            '<p class="muted">URI: <code class="wrap-any">%s</code></p></details>'
            '<form method="post" action="%s">%s<label>Kode 6 digit dari aplikasi<input name="code" inputmode="numeric" '
            'maxlength="8" required autofocus autocomplete="one-time-code"></label>'
            '<button class="btn" type="submit">Konfirmasi</button></form></div>') % (
                qr.svg_for(uri, "M", "Kode QR untuk mendaftarkan 2FA"), e(secret), e(uri), e(action), csrf_field(ctx))
    return page("Daftarkan 2FA", body, ctx, center=True)


def change2fa_page(ctx):
    body = ('<form method="post" action="/2fa/change" class="card narrow" autocomplete="off">%s'
            '<p>Ganti perangkat autentikator. 2FA lama tetap berlaku sampai kode dari perangkat baru Anda terkonfirmasi. '
            'Setelah itu kode pemulihan lama diganti 10 kode baru dan sesi Anda di perangkat lain berakhir.</p>'
            '<label>Kata sandi<input name="password" type="password" required maxlength="256" autocomplete="current-password"></label>'
            '<label>Kode 2FA saat ini (atau kode pemulihan)<input name="code" required maxlength="32" autocomplete="one-time-code"></label>'
            '<button class="btn" type="submit">Lanjut ke perangkat baru</button></form>') % csrf_field(ctx)
    return page("Ganti 2FA saya", body, ctx, "/2fa/change")


def recovery_page(ctx, codes, first=False):
    items = "".join("<li><code class=\"secret\">%s</code></li>" % e(c) for c in codes)
    lead = "2FA aktif. " if first else ""
    body = ('<div class="card narrow"><p>%sSimpan kode pemulihan ini di tempat aman (mis. dicetak atau di pengelola kata sandi). '
            'Tiap kode hanya berlaku sekali, dipakai di kolom kode 2FA bila ponsel hilang. '
            'Kode ini <strong>tidak akan ditampilkan lagi</strong>.</p><ul class="codes">%s</ul>'
            '<p><a class="btn" href="/">Saya sudah menyimpannya</a></p></div>') % (lead, items)
    return page("Kode pemulihan 2FA", body, ctx, center=True)


def recovery_manage_page(ctx, left):
    body = ('<form method="post" action="/recovery" class="card narrow">%s<p>Kode pemulihan tersisa: <strong>%d</strong>.</p>'
            '<p class="muted">Membuat ulang kode membuat semua kode lama tidak berlaku. Masukkan kata sandi Anda untuk melanjutkan.</p>'
            '<label>Kata sandi<input name="password" type="password" required autocomplete="current-password"></label>'
            '<button class="btn" type="submit">Buat ulang kode pemulihan</button></form>') % (csrf_field(ctx), left)
    return page("Kode pemulihan 2FA", body, ctx, "/recovery")


def dashboard(ctx, d):
    disk = d["disk"]
    if disk:
        total, used, free = disk
        p = int(used * 100 / total) if total else 0
        disk_html = ('<div class="card"><h2>Penyimpanan server</h2>%s<p>Terpakai %s dari %s. Tersisa <strong>%s</strong>.</p></div>'
                     % (bar(p), e(fmt_bytes(used)), e(fmt_bytes(total)), e(fmt_bytes(free))))
    else:
        disk_html = '<div class="card"><h2>Penyimpanan server</h2><p class="muted">Tidak dapat dibaca.</p></div>'
    rows = "".join('<tr><td data-label="Domain">%s</td><td data-label="Akun">%d</td><td data-label="Terpakai">%s</td></tr>'
                   % (e(dom), n, e(fmt_bytes(b))) for dom, n, b in d["domains"])
    over = "".join('<tr><td data-label="Email"><a href="/account?email=%s">%s</a></td><td data-label="Pemakaian">%s</td></tr>'
                   % (quote(a), e(a), bar(p)) for a, p in d["over"]) or '<tr><td colspan="2" class="muted">Tidak ada.</td></tr>'
    body = ('<div class="grid">%s<div class="card"><h2>Akun</h2><p class="big">%d</p><p>akun terdaftar, %d dinonaktifkan.</p></div>'
            '<div class="card"><h2>Hampir penuh</h2><p class="big">%d</p><p>akun memakai 80%% kuota atau lebih.</p></div></div>'
            '<div class="card"><h2>Per domain</h2><table class="tbl"><thead><tr><th>Domain</th><th>Akun</th><th>Terpakai</th></tr></thead><tbody>%s</tbody></table></div>'
            '<div class="card"><h2>Akun di atas 80%%</h2><table class="tbl"><thead><tr><th>Email</th><th>Pemakaian</th></tr></thead><tbody>%s</tbody></table></div>'
            ) % (disk_html, d["count"], d["disabled"], len(d["over"]), rows, over)
    return page("Ringkasan", body, ctx, "/")


def _aurl(d, **over):
    v = {"q": d["q"], "filter": d["filter"], "sort": d["sort"], "dir": d["dir"], "page": d["page"]}
    v.update(over)
    return "/accounts?q=%s&amp;filter=%s&amp;sort=%s&amp;dir=%s&amp;page=%s" % (
        quote(str(v["q"])), e(v["filter"]), e(v["sort"]), e(v["dir"]), e(v["page"]))


def _storage(a):
    if a["pct_f"] is None:
        return '<span class="muted">tidak diketahui</span> <span class="pct">/ %s</span>' % e(fmt_quota(a["quota"]))
    return '<div class="stor">%s<span class="pct">%s / %s / %s%%</span></div>' % (
        bar(int(a["pct_f"])), e(fmt_bytes(a["used"])), e(fmt_quota(a["quota"])), e(num(a["pct_f"])))


def accounts_page(ctx, d):
    sup = ctx["role"] == "superadmin"
    rows = []
    for a in d["rows"]:
        st = a.get("state", "ok")
        badges = []
        if a["disabled"]:
            badges.append('<span class="tag off">Login diblokir</span>')
        if a.get("auto") and a.get("send") != "allow":
            badges.append('<span class="tag off" title="%s">Ditangguhkan otomatis</span>' % e(_auto_reason(a["auto"])))
        elif a.get("send") == "hold":
            badges.append('<span class="tag warn">Kirim ditahan</span>')
        elif a.get("send") == "suspend":
            badges.append('<span class="tag off">Kirim ditangguhkan</span>')
        if a.get("receive") == "suspend":
            badges.append('<span class="tag off">Terima ditangguhkan</span>')
        if st == "full":
            badges.append('<span class="tag off">Kuota penuh</span>')
        elif st == "near":
            badges.append('<span class="tag warn">Kuota hampir penuh</span>')
        restrict = " ".join(badges) or '<span class="muted">Tidak ada</span>'
        status = '<span class="tag off">nonaktif</span>' if a["disabled"] else '<span class="tag on">aktif</span>'
        aliases = ", ".join(e(x) for x in a["aliases"]) or "-"
        detail = ('<details class="detail"><summary>%s</summary><dl><dt>Kuota</dt><dd>%s</dd><dt>Status</dt><dd>%s</dd>'
                  '<dt>Login terakhir</dt><dd>%s</dd><dt>Alias menuju akun ini</dt><dd>%s</dd></dl></details>') % (
            e(a["email"]), e(fmt_quota(a["quota"])), status, e(a["last"] or "-"), aliases)
        chk = ('<td class="sel"><input type="checkbox" name="emails" value="%s" aria-label="Pilih %s" data-row-check></td>' % (e(a["email"]), e(a["email"]))) if sup else ""
        rows.append('<tr>%s<td data-label="Akun @ Domain">%s</td><td data-label="Pembatasan / Status">%s</td>'
                    '<td data-label="Penyimpanan">%s</td><td data-label="Login terakhir">%s</td>'
                    '<td class="act"><a class="btn small" href="/account?email=%s">Kelola</a></td></tr>' % (
                        chk, detail, restrict, _storage(a), e(a["last"] or "-"), quote(a["email"])))
    pager = ""
    if d["pages"] > 1:
        def lnk(n, label):
            return '<a class="btn small ghost" href="%s">%s</a>' % (_aurl(d, page=n), label)
        nums = "".join(
            ('<span class="btn small cur">%d</span>' if n == d["page"] else '<a class="btn small ghost" href="%s">%%d</a>' % _aurl(d, page=n)) % n
            for n in range(max(1, d["page"] - 2), min(d["pages"], d["page"] + 2) + 1))
        pager = '<div class="pager">%s%s%s<span class="muted">Halaman %d dari %d</span></div>' % (
            lnk(d["page"] - 1, "Sebelumnya") if d["page"] > 1 else "", nums,
            lnk(d["page"] + 1, "Berikutnya") if d["page"] < d["pages"] else "", d["page"], d["pages"])
    tabs = "".join('<a class="tab%s" href="%s">%s <span class="count">%d</span></a>' % (
        " on" if d["filter"] == k else "", _aurl(d, filter=k, page=1), label, d["counts"][k])
        for k, label in (("all", "Semua"), ("limited", "Terbatas"), ("off", "Nonaktif"), ("near", "Kuota hampir penuh"), ("full", "Kuota penuh")))
    flip = "asc" if d["dir"] == "desc" and d["sort"] == "email" else "desc"
    arrow = (" &#9650;" if d["dir"] == "asc" else " &#9660;") if d["sort"] == "email" else ""
    sel_h = '<th class="sel"><input type="checkbox" data-check-all aria-label="Pilih semua"></th>' if sup else ""
    cols = 6 if sup else 5
    table = ('<table class="tbl accounts"><thead><tr>%s<th><a class="sortlink" href="%s">Akun @ Domain%s</a></th><th>Pembatasan / Status</th>'
             '<th><a class="sortlink" href="%s">Penyimpanan%s</a></th><th>Login terakhir</th><th></th></tr></thead><tbody>%s</tbody></table>') % (
        sel_h, _aurl(d, sort="email", dir=flip, page=1), arrow, _aurl(d, sort="usage", dir="desc" if d["dir"] == "asc" or d["sort"] != "usage" else "asc", page=1),
        (" &#9650;" if d["dir"] == "asc" else " &#9660;") if d["sort"] == "usage" else "",
        "".join(rows) or '<tr><td colspan="%d" class="muted">Tidak ada akun.</td></tr>' % cols)
    if sup:
        table = ('<form method="post" action="/accounts/bulk-delete">%s%s<div class="bulk"><button class="btn small danger" type="submit">Hapus yang dipilih</button>'
                 '<span class="muted">Anda akan diminta konfirmasi sebelum akun dihapus.</span></div></form>') % (csrf_field(ctx), table)
    body = ('<div class="toolbar"><div class="countbox"><span class="big">%d</span><span>akun</span></div>'
            '<form method="get" action="/accounts" class="search"><input name="q" value="%s" placeholder="Cari sebagian nama email" maxlength="64" aria-label="Cari akun">'
            '<input type="hidden" name="filter" value="%s"><input type="hidden" name="sort" value="%s"><input type="hidden" name="dir" value="%s">'
            '<button class="btn" type="submit">Cari</button></form></div>'
            '<div class="tabs">%s</div>%s%s') % (d["counts"]["all"], e(d["q"]), e(d["filter"]), e(d["sort"]), e(d["dir"]), tabs, table, pager)
    add = '<a class="btn" href="/accounts/new">+ Tambah akun</a>' if sup else ""
    return page("Akun", body, ctx, "/accounts", actions=add)


def bulk_confirm_page(ctx, emails):
    items = "".join('<li>%s<input type="hidden" name="emails" value="%s"></li>' % (e(x), e(x)) for x in emails)
    body = ('<form method="post" action="/accounts/bulk-delete" class="card narrow">%s<input type="hidden" name="confirm" value="ya">'
            '<p>Hapus <strong>%d</strong> akun berikut secara permanen? Login, kuota, dan alias menuju akun dihapus. '
            'Data surel di disk tidak dihapus.</p><ul>%s</ul>'
            '<button class="btn danger" type="submit">Ya, hapus</button> <a class="btn ghost" href="/accounts">Batal</a></form>') % (
        csrf_field(ctx), len(emails), items)
    return page("Konfirmasi hapus akun", body, ctx, "/accounts")


def _pw_fields():
    return ('<label class="check"><input type="checkbox" name="generate" value="1" checked data-toggle-off="pwbox"> Buat kata sandi acak</label>'
            '<div id="pwbox"><label>Atau ketik kata sandi baru<input name="password" type="password" maxlength="128" autocomplete="new-password"></label>'
            '<label class="check"><input type="checkbox" data-show-pw> Tampilkan</label></div>')


def new_account_page(ctx, domain, default_quota, form=None):
    form = form or {}
    body = ('<form method="post" action="/accounts/new" class="card narrow">%s'
            '<label>Nama email<span class="inline"><input name="local" value="%s" required maxlength="64" autocapitalize="none" pattern="[a-z0-9._-]+">'
            '<span class="suffix">@%s</span></span></label>'
            '<label>Kuota (MB)<input name="quota_mb" type="number" min="10" max="102400" value="%s" required></label>'
            '<p class="muted">Bawaan 50 MB per pengguna. Untuk akun yang akan menerima migrasi, isi lebih besar dari ukuran kotak surel lama, bila tidak imapsync kena batas kuota dan surel baru ditolak.</p>%s'
            '<button class="btn" type="submit">Buat akun</button></form>') % (
        csrf_field(ctx), e(form.get("local", "")), e(domain), e(form.get("quota_mb", default_quota)), _pw_fields())
    return page("Tambah akun", body, ctx, "/accounts")


def fmt_mb(n):
    """Byte sebagai MB dengan 2 desimal, misalnya 71,57 MB."""
    return num((n or 0) / 1048576.0) + " MB"


QUOTA_LOW_WARN = ("Kuota yang dipilih lebih kecil dari pemakaian saat ini. Kotak surel hasil migrasi yang lebih besar dari kuota akan kena batas kuota "
                  "saat imapsync dan surel baru ke akun ini ditolak. Atur kuota lebih tinggi sebelum migrasi.")


def _quota_fields(quota):
    unit = "unlimited" if not quota else "gb" if quota % 1024 == 0 else "mb"
    val = "" if not quota else quota // 1024 if unit == "gb" else quota
    opts = "".join('<option value="%s"%s>%s</option>' % (v, " selected" if v == unit else "", t)
                   for v, t in (("mb", "MB"), ("gb", "GB"), ("unlimited", "Tanpa batas (Unlimited)")))
    return val, opts


RESTRICTIONS = (
    ("receive", "Menerima surel", (("allow", "Izinkan", "Surel masuk diterima seperti biasa."),
                                   ("suspend", "Tangguhkan", "Surel masuk ditolak sementara (kode 450). Server pengirim mencoba lagi nanti, surel tidak hilang."))),
    ("send", "Mengirim surel", (("allow", "Izinkan", "Akun boleh mengirim seperti biasa."),
                                ("suspend", "Tangguhkan", "Pengiriman ditolak dengan galat. Pakai bila akun diduga dibobol dan mengirim spam."),
                                ("hold", "Tahan", "Surel diterima server lalu ditahan di antrean untuk diperiksa admin (menu Antrean tahan)."))),
    ("login", "Login", (("allow", "Izinkan", "Pemilik bisa masuk ke webmail dan aplikasi surel."),
                        ("suspend", "Tangguhkan", "Akun tidak bisa masuk sama sekali (webmail, IMAP, SMTP). Surel masuk tetap diterima."))),
)
_STATE_TEXT = {"allow": "Diizinkan", "suspend": "Ditangguhkan", "hold": "Ditahan"}


def _auto_reason(r):
    why = {"jam": "melebihi batas per jam", "hari": "melebihi batas per 24 jam", "pesan": "terlalu banyak penerima dalam satu surel"}.get(r.get("reason"), "pengiriman tidak wajar")
    return "%s (%d penerima per jam, %d per 24 jam), tindakan %s" % (
        why, r.get("hour", 0), r.get("day", 0), "tahan" if r.get("action") == "hold" else "tangguhkan")


def _autosuspend_card(ctx, a, em):
    """Rekaman penangguhan otomatis (alasan, waktu, tombol Pulihkan) dan batas yang berlaku."""
    cfg = a.get("auto_cfg") or {}
    out = ""
    r = a.get("auto")
    if r and a.get("send") != "allow":
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r.get("ts", 0)))
        btn = ""
        if ctx["role"] == "superadmin":
            btn = ('<form method="post" action="/account/autosuspend/restore" class="inline" data-confirm="Pulihkan pengiriman akun ini? '
                   'Hitungan batas dimulai dari nol.">%s<input type="hidden" name="email" value="%s">'
                   '<button class="btn small" type="submit">Pulihkan</button></form>') % (csrf_field(ctx), em)
        out += ('<section class="card" aria-labelledby="h-auto"><h2 id="h-auto"><span class="tag off">Ditangguhkan otomatis</span></h2>'
                '<p>Alasan: %s.</p><p class="muted">Terdeteksi %s. Lihat surel tertahan di menu Antrean tahan sebelum memulihkan.</p>%s</section>') % (
            e(_auto_reason(r)), e(when), btn)
    if cfg.get("enabled"):
        hb, age = a.get("auto_hb") or ("missing", None)
        warn = ""
        if hb != "ok":
            warn = '<p class="flash err">Skrip deteksi di mailserver tidak terlihat aktif, penangguhan otomatis mungkin tidak berjalan. Lihat docs/AKUN-SPAM.md.</p>'
        lim = lambda n, unit: ("%d %s" % (n, unit)) if n else "mati"
        out += ('<section class="card autocfg" aria-labelledby="h-autocfg"><h2 id="h-autocfg">Batas penangguhan otomatis</h2>'
                '<p class="muted">Batas penangguhan otomatis: %s, %s, per surel %s. Tindakan: %s.%s</p>%s</section>' % (
            lim(cfg.get("hour", 0), "penerima/jam"), lim(cfg.get("day", 0), "penerima/24 jam"), lim(cfg.get("msg", 0), "penerima"),
            "tahan" if cfg.get("action") == "hold" else "tangguhkan",
            (" Dikecualikan: %s." % e(", ".join(cfg["exempt"]))) if cfg.get("exempt") else "", warn))
    return out


def _restrictions_card(ctx, a, em):
    cur = {"send": a.get("send", "allow"), "receive": a.get("receive", "allow"), "login": "suspend" if a["disabled"] else "allow"}
    badges = "".join('<span class="tag %s">%s: %s</span>' % ("on" if cur[key] == "allow" else "off", e(label), _STATE_TEXT[cur[key]])
                     for key, label, _o in RESTRICTIONS)
    summary = '<div class="restrict-now" aria-label="Status saat ini">%s</div>' % badges
    if ctx["role"] != "superadmin":
        return ('<section class="card" aria-labelledby="h-batas"><h2 id="h-batas">Pembatasan</h2>%s'
                '<p class="muted">Hanya superadmin yang dapat mengubah pembatasan.</p></section>' % summary)
    groups = []
    for key, label, opts in RESTRICTIONS:
        radios = "".join(
            '<label class="opt%s"><input type="radio" name="%s" value="%s"%s><span class="opt-text"><strong>%s</strong>'
            '<small>%s</small></span></label>' % (
                " danger" if v != "allow" else "", key, v, " checked" if cur[key] == v else "", t, e(d)) for v, t, d in opts)
        groups.append('<fieldset class="restrict"><legend>%s</legend><div class="opts">%s</div></fieldset>' % (label, radios))
    return ('<form method="post" action="/account/restrictions" class="card" data-confirm="Terapkan pembatasan ini ke akun?" aria-labelledby="h-batas">%s'
            '<input type="hidden" name="email" value="%s"><h2 id="h-batas">Pembatasan</h2>%s'
            '<p class="muted">Untuk menghentikan akun yang tiba-tiba mengirim spam: tangguhkan atau tahan pengiriman, lalu atur ulang kata sandi.</p>'
            '<div class="restrict-grid">%s</div><button class="btn" type="submit">Simpan pembatasan</button></form>') % (csrf_field(ctx), em, summary, "".join(groups))


def account_page(ctx, a):
    em = e(a["email"])
    sup = ctx["role"] == "superadmin"
    tags = ['<span class="tag %s">%s</span>' % (("off", "Login diblokir") if a["disabled"] else ("on", "Aktif"))]
    if a.get("auto") and a.get("send") != "allow":
        tags.append('<span class="tag off" title="%s">Ditangguhkan otomatis</span>' % e(_auto_reason(a["auto"])))
    elif a.get("send") == "hold":
        tags.append('<span class="tag warn">Kirim ditahan</span>')
    elif a.get("send") == "suspend":
        tags.append('<span class="tag off">Kirim ditangguhkan</span>')
    if a.get("receive") == "suspend":
        tags.append('<span class="tag off">Terima ditangguhkan</span>')
    url = a.get("webmail") or ""
    check = ('<a class="btn small ghost" href="%s" target="_blank" rel="noopener noreferrer">Cek Email</a>' % e(url)
             if url.startswith(("https://", "http://")) else "")
    out = ('<section class="card acct-head"><div><h2>%s</h2><p class="muted">Login terakhir: %s</p></div>'
           '<div class="acct-tags">%s %s</div></section>') % (em, e(a["last"] or "-"), " ".join(tags), check)
    out += ('<form method="post" action="/account/password" class="card" data-pwform autocomplete="off" aria-labelledby="h-aman">%s'
            '<input type="hidden" name="email" value="%s"><h2 id="h-aman">Keamanan</h2>'
            '<label for="pw">Kata sandi baru</label>'
            '<div class="pwrow"><input id="pw" name="password" type="password" maxlength="128" autocomplete="new-password" data-pw-input required>'
            '<button type="button" class="btn small ghost" data-pw-toggle aria-pressed="false">Tampilkan</button>'
            '<button type="button" class="btn small ghost" data-pw-generate>Buat kata sandi</button>'
            '<button type="button" class="btn small ghost" data-pw-copy hidden>Salin</button></div>'
            '<div class="meter" data-pw-meter data-level="0"><span class="meter-bar"><i></i><i></i><i></i><i></i></span>'
            '<span class="meter-text muted" aria-live="polite">Kekuatan: belum diisi</span></div>'
            '<p class="muted" data-pw-note>Kata sandi dibuat server (16 karakter acak) dan hanya tampil di layar ini. Catat sebelum menyimpan.</p>'
            '<button class="btn" type="submit">Simpan kata sandi</button></form>') % (csrf_field(ctx), em)
    if a["quota"]:
        p = pct_exact(a["used"], a["quota"])
        cls = "crit" if p is not None and p >= 90 else "warn" if p is not None and p >= 70 else "ok"
        usage = ('<p class="usage"><strong>%s</strong> / %s <span class="pct">%s%%</span></p>' % (
            e(fmt_mb(a["used"])), e(fmt_mb(a["quota"] * 1048576)), e(num(p)) if p is not None else "?"))
        meter = ('<progress class="bar wide %s" value="%d" max="100" aria-label="Pemakaian penyimpanan">%s%%</progress>' % (
            cls, min(100, int(p or 0)), e(num(p or 0)))) if p is not None else ""
    else:
        usage = '<p class="usage"><strong>%s</strong> / Tanpa batas</p>' % e(fmt_mb(a["used"]))
        meter = ""
    out_store = '<section class="card" aria-labelledby="h-simpan"><h2 id="h-simpan">Penyimpanan</h2>%s%s' % (usage, meter)
    if sup:
        val, opts = _quota_fields(a["quota"])
        used_mb = (a["used"] or 0) / 1048576.0
        used_attr = ' data-used-mb="%s"' % ("%.2f" % used_mb)
        low = bool(a["quota"]) and used_mb > a["quota"]
        out_store += ('<form method="post" action="/account/quota" data-quota-form%s>%s<input type="hidden" name="email" value="%s">'
                      '<label for="qv">Kuota yang dialokasikan</label>'
                      '<div class="pwrow"><input id="qv" name="quota_mb" type="number" min="1" max="102400" value="%s" inputmode="numeric" data-quota-num>'
                      '<select name="quota_unit" aria-label="Satuan kuota" data-quota-unit>%s</select></div>'
                      '<p class="muted">Pemakaian saat ini: %s. Pilih Tanpa batas untuk menghapus batas kuota. Pemakaian tidak terbatas bisa memenuhi disk server.</p>'
                      '<p class="flash err" role="alert" data-quota-warn%s>%s</p>'
                      '<button class="btn" type="submit">Simpan kuota</button></form>') % (
            used_attr, csrf_field(ctx), em, e(val), opts, e(fmt_mb(a["used"])), "" if low else " hidden", QUOTA_LOW_WARN)
    else:
        out_store += '<p class="muted">Kuota dialokasikan: %s. Hanya superadmin yang dapat mengubahnya.</p>' % e(fmt_quota(a["quota"]))
    out += out_store + "</section>"
    out += _autosuspend_card(ctx, a, em)
    out += _restrictions_card(ctx, a, em)
    if sup:
        out += ('<form method="post" action="/account/delete" class="card danger-zone" data-confirm="Hapus akun ini secara permanen?">%s'
                '<input type="hidden" name="email" value="%s"><h2>Hapus akun</h2>'
                '<p class="muted">Login, kuota, dan alias menuju akun dihapus. Data surel di disk tidak dihapus.</p>'
                '<label>Ketik <strong>%s</strong> untuk konfirmasi<input name="confirm" required autocomplete="off"></label>'
                '<button class="btn danger" type="submit">Hapus akun</button></form>') % (csrf_field(ctx), em, em)
    return page(a["email"], '<div class="manage">%s</div>' % out, ctx, "/accounts",
                actions='<a class="btn small ghost" href="/accounts">Kembali ke daftar</a>')


def aliases_page(ctx, aliases, domain):
    rows = "".join(
        '<tr><td data-label="Alias">%s</td><td data-label="Tujuan">%s</td><td><form method="post" action="/aliases/delete" data-confirm="Hapus alias ini?">%s'
        '<input type="hidden" name="source" value="%s"><button class="btn small danger" type="submit">Hapus</button></form></td></tr>'
        % (e(s), e(", ".join(t)), csrf_field(ctx), e(s)) for s, t in aliases) or '<tr><td colspan="3" class="muted">Belum ada alias.</td></tr>'
    body = ('<form method="post" action="/aliases/add" class="card narrow">%s<label>Alias<span class="inline"><input name="local" required maxlength="64" pattern="[a-z0-9._-]+">'
            '<span class="suffix">@%s</span></span></label><label>Tujuan (pisahkan dengan koma)<input name="targets" required maxlength="300"></label>'
            '<button class="btn" type="submit">Tambah alias</button></form>'
            '<table class="tbl"><thead><tr><th>Alias</th><th>Tujuan</th><th></th></tr></thead><tbody>%s</tbody></table>') % (csrf_field(ctx), e(domain), rows)
    return page("Alias dan penerusan", body, ctx, "/aliases")


def audit_page(ctx, entries):
    rows = "".join('<tr><td data-label="Waktu">%s</td><td data-label="Admin">%s</td><td data-label="IP">%s</td><td data-label="Aksi">%s</td>'
                   '<td data-label="Target">%s</td><td data-label="Hasil">%s</td></tr>' % tuple(
                       e(x.get(k, "")) for k in ("ts", "admin", "ip", "action", "target", "result")) for x in entries)
    body = ('<table class="tbl audit"><thead><tr><th>Waktu</th><th>Admin</th><th>IP</th><th>Aksi</th><th>Target</th><th>Hasil</th></tr></thead><tbody>%s</tbody></table>'
            % (rows or '<tr><td colspan="6" class="muted">Kosong.</td></tr>'))
    return page("Log audit", body, ctx, "/audit")


def admins_page(ctx, admins, me=""):
    def form(action, name, inner, confirm=""):
        return ('<form method="post" action="%s"%s>%s<input type="hidden" name="name" value="%s">%s</form>'
                % (action, (' data-confirm="%s"' % e(confirm)) if confirm else "", csrf_field(ctx), e(name), inner))

    def manage(a):
        n = a["name"]
        if n == me:
            return '<span class="muted">Akun Anda</span>'
        other = "helpdesk" if a["role"] == "superadmin" else "superadmin"
        parts = [
            form("/admins/role", n, '<input type="hidden" name="role" value="%s"><button class="btn small ghost" type="submit">Jadikan %s</button>' % (other, other),
                 "Ubah peran %s menjadi %s? Sesinya dicabut." % (n, other)),
            form("/admins/reset-password", n, '<button class="btn small ghost" type="submit">Reset kata sandi</button>',
                 "Buat kata sandi baru untuk %s? Sesi dan perangkat tepercayanya dicabut." % n),
            form("/admins/reset-totp", n, '<button class="btn small ghost" type="submit">Reset 2FA</button>',
                 "Reset 2FA admin ini? Semua sesi dan kode pemulihannya dicabut."),
            form("/admins/toggle", n, '<input type="hidden" name="disable" value="%s"><button class="btn small ghost" type="submit">%s</button>'
                 % ("0" if a["disabled"] else "1", "Aktifkan" if a["disabled"] else "Nonaktifkan"),
                 "" if a["disabled"] else "Nonaktifkan %s? Sesinya dicabut dan tidak bisa masuk." % n),
        ]
        if ctx.get("trust_days"):
            parts.append(form("/admins/revoke-devices", n, '<button class="btn small ghost" type="submit">Cabut perangkat tepercaya</button>',
                              "Cabut semua perangkat tepercaya admin ini?"))
        parts.append(form("/admins/delete", n, '<label class="muted">Ketik <b>%s</b> untuk menghapus<input name="confirm" required maxlength="64" autocomplete="off" autocapitalize="none"></label>'
                          '<button class="btn small danger" type="submit">Hapus admin</button>' % e(n)))
        return '<details class="adm-menu"><summary class="btn small">Kelola</summary><div class="adm-panel">%s</div></details>' % "".join(parts)

    rows = "".join(
        '<tr><td data-label="Admin">%s</td><td data-label="Peran">%s</td><td data-label="Status">%s</td><td data-label="2FA">%s</td><td class="act">%s</td></tr>' % (
            e(a["name"]), e(a["role"]), "nonaktif" if a["disabled"] else "aktif", "aktif" if a["enrolled"] else "belum", manage(a))
        for a in admins)
    body = '<table class="tbl"><thead><tr><th>Admin</th><th>Peran</th><th>Status</th><th>2FA</th><th></th></tr></thead><tbody>%s</tbody></table>' % rows
    return page("Admin panel", body, ctx, "", actions='<a class="btn" href="/admins/new">+ Tambah admin</a>')


def admin_new_page(ctx):
    body = ('<form method="post" action="/admins/new" class="card narrow">%s<label>Nama admin<input name="name" required maxlength="32" autocapitalize="none"></label>'
            '<label>Peran<select name="role"><option value="helpdesk">helpdesk (cari, lihat pemakaian, atur ulang kata sandi)</option><option value="superadmin">superadmin</option></select></label>%s'
            '<button class="btn" type="submit">Buat admin</button> <a class="btn ghost" href="/admins">Batal</a></form>') % (csrf_field(ctx), _pw_fields())
    return page("Tambah admin", body, ctx, "")


def devices_page(ctx, devs, current):
    def when(ts):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
    rows = "".join(
        '<tr><td data-label="Perangkat">%s%s</td><td data-label="Dibuat">%s</td><td data-label="Berlaku sampai">%s</td><td class="act">'
        '<form method="post" action="/devices/revoke">%s<input type="hidden" name="id" value="%s">'
        '<button class="btn small ghost" type="submit">Cabut</button></form></td></tr>' % (
            e(d["label"] or "-"), " <small>(perangkat ini)</small>" if d["id"] == current else "",
            when(d["created"]), when(d["exp"]), csrf_field(ctx), e(d["id"])) for d in devs)
    allbtn = ('<form method="post" action="/devices/revoke-all" data-confirm="Cabut semua perangkat tepercaya?">%s'
              '<button class="btn" type="submit">Cabut semua</button></form>' % csrf_field(ctx)) if devs else ""
    body = ('<p class="muted">Di perangkat ini kode 2FA tidak diminta saat masuk, tetapi kata sandi tetap diminta. '
            'Perangkat dicabut otomatis bila kata sandi, 2FA, atau kode pemulihan Anda diganti.</p>'
            '<table class="tbl"><thead><tr><th>Perangkat</th><th>Dibuat</th><th>Berlaku sampai</th><th></th></tr></thead>'
            '<tbody>%s</tbody></table>%s') % (rows or '<tr><td colspan="4" class="muted">Belum ada perangkat tepercaya.</td></tr>', allbtn)
    return page("Perangkat tepercaya", body, ctx, "/devices")


def mypassword_page(ctx):
    body = ('<form method="post" action="/password" class="card narrow" autocomplete="off">%s<label>Kata sandi lama<input name="old" type="password" required autocomplete="current-password"></label>'
            '<label>Kata sandi baru<input name="new" type="password" required minlength="12" autocomplete="new-password"></label>'
            '<label>Ulangi kata sandi baru<input name="new2" type="password" required minlength="12" autocomplete="new-password"></label>'
            '<button class="btn" type="submit">Ganti kata sandi</button></form>') % csrf_field(ctx)
    return page("Kata sandi saya", body, ctx, "/password")


def error_page(ctx, code, text):
    return page("Galat %d" % code, '<div class="card narrow"><p>%s</p><p><a href="/">Kembali</a></p></div>' % e(text), ctx)


def holdqueue_page(ctx, state, age, rows, by_sender, results):
    """Daftar surel tertahan (hold) dan tombol lepas/hapus. Permintaan dijalankan mailserver, bukan panel."""
    if state == "missing":
        note = ('<p class="flash err">Laporan antrean tahan belum ada. Pastikan mailserver berjalan dan folder data/holdq sudah dibuat '
                '(scripts/fix-permissions.sh). Lihat docs/ANTREAN-TAHAN.md.</p>')
    elif state == "stale":
        note = '<p class="flash err">Laporan terakhir diperbarui %d menit lalu, pemroses di mailserver mungkin berhenti.</p>' % (age // 60)
    else:
        note = '<p class="muted">Laporan diperbarui %d detik lalu.</p>' % age
    f = lambda action, field, val, label, cls="btn small", confirm="": (
        '<form method="post" action="/holdqueue/action" class="inline"%s>%s<input type="hidden" name="action" value="%s">'
        '<input type="hidden" name="%s" value="%s"><button class="%s" type="submit">%s</button></form>' % (
            ' data-confirm="%s"' % e(confirm) if confirm else "", csrf_field(ctx), action, field, e(val), cls, label))
    total = sum(by_sender.values())
    senders = "".join(
        '<tr><td data-label="Akun pengirim"><a href="/account?email=%s">%s</a></td><td data-label="Surel tertahan">%d</td><td class="act">%s %s</td></tr>' % (
            quote(s), e(s), n, f("release-sender", "sender", s, "Lepas semua", confirm="Lepas %d surel dari %s agar terkirim?" % (n, s)),
            f("delete-sender", "sender", s, "Hapus semua", "btn small danger", "Hapus permanen %d surel dari %s? Tidak bisa dibatalkan." % (n, s)))
        for s, n in sorted(by_sender.items(), key=lambda x: -x[1]))
    items = "".join(
        '<tr><td data-label="ID"><code>%s</code></td><td data-label="Pengirim">%s</td><td data-label="Ukuran">%s</td><td class="act">%s %s</td></tr>' % (
            e(q), e(sender), e(fmt_bytes(size)), f("release", "qid", q, "Lepas", confirm="Lepas surel ini agar terkirim?"),
            f("delete", "qid", q, "Hapus", "btn small danger", "Hapus permanen surel ini? Tidak bisa dibatalkan."))
        for q, size, sender in rows)
    res = "".join('<tr><td data-label="Waktu">%s</td><td data-label="Status">%s</td><td data-label="Pesan">%s</td></tr>' % (
        e(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))), e(st), e(msg)) for t, _id, st, msg in results)
    body = (note + '<div class="toolbar"><div class="countbox"><span class="big">%d</span><span>surel tertahan</span></div>' % total
            + '<form method="post" action="/holdqueue/action" class="inline">%s<input type="hidden" name="action" value="refresh">'
              '<button class="btn small ghost" type="submit">Perbarui laporan</button></form></div>' % csrf_field(ctx)
            + '<p class="muted">Surel di sini ditahan karena pengiriman akun diatur ke Tahan, atau ditahan oleh aturan lain. '
              'Lepas bila sah, hapus bila spam. Panduan: docs/ANTREAN-TAHAN.md.</p>'
            + '<h2>Per akun pengirim</h2><table class="tbl"><thead><tr><th>Akun</th><th>Jumlah</th><th></th></tr></thead><tbody>%s</tbody></table>' % (
                senders or '<tr><td colspan="3" class="muted">Kosong.</td></tr>')
            + '<h2>Surel tertahan</h2><table class="tbl"><thead><tr><th>ID</th><th>Pengirim</th><th>Ukuran</th><th></th></tr></thead><tbody>%s</tbody></table>' % (
                items or '<tr><td colspan="4" class="muted">Kosong.</td></tr>')
            + '<h2>Hasil permintaan terakhir</h2><table class="tbl"><thead><tr><th>Waktu</th><th>Status</th><th>Pesan</th></tr></thead><tbody>%s</tbody></table>' % (
                res or '<tr><td colspan="3" class="muted">Belum ada.</td></tr>'))
    return page("Antrean tahan", body, ctx, "/holdqueue")
