"""Tampilan HTML. Setiap nilai dinamis melewati e() (html.escape)."""
from html import escape
from urllib.parse import quote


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


def pct(used, quota_mb):
    if used is None or not quota_mb:
        return None
    return min(999, int(used * 100 / (quota_mb * 1024 * 1024)))


def bar(p):
    if p is None:
        return '<span class="muted">tidak diketahui</span>'
    cls = "crit" if p >= 95 else "warn" if p >= 80 else "ok"
    return '<progress class="bar %s" value="%d" max="100">%d%%</progress> <span class="pct">%d%%</span>' % (
        cls, min(p, 100), p, p)


def csrf_field(ctx):
    return '<input type="hidden" name="csrf" value="%s">' % e(ctx["csrf"])


NAV = [
    ("/", "Ringkasan", "any"), ("/accounts", "Akun", "any"), ("/accounts/new", "Tambah akun", "super"),
    ("/aliases", "Alias", "super"), ("/admins", "Admin", "super"), ("/audit", "Audit", "super"),
    ("/password", "Kata sandi saya", "any"),
]


def page(title, body, ctx, active=""):
    if ctx.get("user"):
        links = "".join(
            '<a href="%s"%s>%s</a>' % (p, ' class="on"' if p == active else "", t)
            for p, t, need in NAV if need == "any" or ctx["role"] == "superadmin")
        nav = ('<nav class="nav">%s</nav><form method="post" action="/logout" class="logout">%s'
               '<span class="who">%s (%s)</span><button class="btn ghost" type="submit">Keluar</button></form>') % (
            links, csrf_field(ctx), e(ctx["user"]), e(ctx["role"]))
    else:
        nav = ""
    flash = ""
    for kind, text, secret in ctx.get("flash", []):
        sec = ""
        if secret:
            sec = (' <code id="gp" class="secret">%s</code> <button type="button" class="btn small" data-copy="gp">Salin</button>'
                   ' <span class="muted">Tampil sekali saja, catat sekarang.</span>') % e(secret)
        flash += '<div class="flash %s" role="status">%s%s</div>' % (e(kind), e(text), sec)
    if ctx.get("warn"):
        flash += '<div class="flash err" role="alert">%s</div>' % e(ctx["warn"])
    return ('<!doctype html><html lang="id"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="color-scheme" content="light dark">'
            '<title>%s | Panel Admin Email Bengkayang</title>'
            '<link rel="icon" href="/static/favicon.ico"><link rel="stylesheet" href="/static/style.css">'
            '<script src="/static/app.js" defer></script></head><body>'
            '<header class="top"><a class="brand" href="/"><img src="/static/logo.png" alt="" width="40" height="40">'
            '<span>Panel Admin Email<small>Kabupaten Bengkayang</small></span></a>%s</header>'
            '<main class="wrap">%s<h1>%s</h1>%s</main>'
            '<footer class="foot">Pemerintah Kabupaten Bengkayang. Semua tindakan admin dicatat.</footer>'
            '</body></html>') % (e(title), nav, flash, e(title), body)


def login_page(ctx, error="", need_code=True):
    err = '<div class="flash err" role="alert">%s</div>' % e(error) if error else ""
    body = ('%s<form method="post" action="/login" class="card narrow" autocomplete="off">%s'
            '<label>Nama admin<input name="username" required maxlength="64" autocapitalize="none" autofocus></label>'
            '<label>Kata sandi<input name="password" type="password" required maxlength="256" autocomplete="current-password"></label>'
            '<label>Kode 2FA (6 digit)<input name="code" inputmode="numeric" pattern="[0-9 ]*" maxlength="8" autocomplete="one-time-code"></label>'
            '<p class="muted">Pertama kali masuk? Kosongkan kode 2FA, Anda akan diminta mendaftarkan aplikasi autentikator.</p>'
            '<button class="btn" type="submit">Masuk</button></form>') % (err, csrf_field(ctx))
    return page("Masuk", body, ctx)


def enroll_page(ctx, secret, uri):
    body = ('<div class="card narrow"><p>Daftarkan autentikator (Google Authenticator, Aegis, FreeOTP, dan sejenisnya) '
            'dengan memasukkan kunci ini secara manual, jenis berbasis waktu:</p>'
            '<p><code class="secret">%s</code></p><p class="muted">URI: <code class="wrap-any">%s</code></p>'
            '<form method="post" action="/enroll">%s<label>Kode 6 digit dari aplikasi<input name="code" inputmode="numeric" '
            'maxlength="8" required autofocus autocomplete="one-time-code"></label>'
            '<button class="btn" type="submit">Konfirmasi</button></form></div>') % (e(secret), e(uri), csrf_field(ctx))
    return page("Daftarkan 2FA", body, ctx)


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


def accounts_page(ctx, d):
    rows = []
    for a in d["rows"]:
        rows.append(
            '<tr><td data-label="Email"><a href="/account?email=%s">%s</a></td>'
            '<td data-label="Terpakai">%s</td><td data-label="Kuota">%s MB</td><td data-label="Pemakaian">%s</td>'
            '<td data-label="Status">%s</td><td data-label="Login terakhir">%s</td></tr>' % (
                quote(a["email"]), e(a["email"]), e(fmt_bytes(a["used"])), e(a["quota"]), bar(a["pct"]),
                '<span class="tag off">nonaktif</span>' if a["disabled"] else '<span class="tag on">aktif</span>',
                e(a["last"] or "-")))
    pager = ""
    if d["pages"] > 1:
        def lnk(n, label):
            return '<a class="btn small ghost" href="/accounts?q=%s&amp;sort=%s&amp;page=%d">%s</a>' % (quote(d["q"]), e(d["sort"]), n, label)
        pager = '<div class="pager">%s<span>Halaman %d dari %d</span>%s</div>' % (
            lnk(d["page"] - 1, "Sebelumnya") if d["page"] > 1 else "", d["page"], d["pages"],
            lnk(d["page"] + 1, "Berikutnya") if d["page"] < d["pages"] else "")
    sel = lambda v: " selected" if d["sort"] == v else ""
    body = ('<form method="get" action="/accounts" class="search"><input name="q" value="%s" placeholder="Cari sebagian nama email" maxlength="64">'
            '<select name="sort"><option value="email"%s>Urut nama</option><option value="usage"%s>Urut pemakaian</option></select>'
            '<button class="btn" type="submit">Cari</button></form><p class="muted">%d akun ditemukan.</p>'
            '<table class="tbl"><thead><tr><th>Email</th><th>Terpakai</th><th>Kuota</th><th>Pemakaian</th><th>Status</th><th>Login terakhir</th></tr></thead>'
            '<tbody>%s</tbody></table>%s') % (e(d["q"]), sel("email"), sel("usage"), d["total"],
                                                "".join(rows) or '<tr><td colspan="6" class="muted">Tidak ada akun.</td></tr>', pager)
    return page("Akun", body, ctx, "/accounts")


def _pw_fields():
    return ('<label class="check"><input type="checkbox" name="generate" value="1" checked data-toggle-off="pwbox"> Buat kata sandi acak</label>'
            '<div id="pwbox"><label>Atau ketik kata sandi baru<input name="password" type="password" maxlength="128" autocomplete="new-password"></label>'
            '<label class="check"><input type="checkbox" data-show-pw> Tampilkan</label></div>')


def new_account_page(ctx, domain, default_quota, form=None):
    form = form or {}
    body = ('<form method="post" action="/accounts/new" class="card narrow">%s'
            '<label>Nama email<span class="inline"><input name="local" value="%s" required maxlength="64" autocapitalize="none" pattern="[a-z0-9._-]+">'
            '<span class="suffix">@%s</span></span></label>'
            '<label>Kuota (MB)<input name="quota_mb" type="number" min="10" max="102400" value="%s" required></label>%s'
            '<button class="btn" type="submit">Buat akun</button></form>') % (
        csrf_field(ctx), e(form.get("local", "")), e(domain), e(form.get("quota_mb", default_quota)), _pw_fields())
    return page("Tambah akun", body, ctx, "/accounts/new")


def account_page(ctx, a):
    em = e(a["email"])
    f = lambda action, inner, extra="": ('<form method="post" action="%s" class="card" %s>%s<input type="hidden" name="email" value="%s">%s</form>'
                                        % (action, extra, csrf_field(ctx), em, inner))
    info = ('<div class="card"><h2>%s</h2><p>Status: %s</p><p>Terpakai %s dari %s MB</p>%s<p class="muted">Login terakhir: %s</p></div>' % (
        em, "nonaktif" if a["disabled"] else "aktif", e(fmt_bytes(a["used"])), e(a["quota"]), bar(a["pct"]), e(a["last"] or "-")))
    out = info + f("/account/password", "<h2>Atur ulang kata sandi</h2>" + _pw_fields() + '<button class="btn" type="submit">Simpan kata sandi</button>')
    if ctx["role"] == "superadmin":
        out += f("/account/quota", '<h2>Ubah kuota</h2><label>Kuota (MB)<input name="quota_mb" type="number" min="10" max="102400" value="%s" required></label>'
                 '<button class="btn" type="submit">Simpan kuota</button>' % e(a["quota"]))
        out += f("/account/toggle", '<h2>%s akun</h2><input type="hidden" name="state" value="%s"><button class="btn ghost" type="submit">%s</button>' % (
            "Aktifkan" if a["disabled"] else "Nonaktifkan", "enable" if a["disabled"] else "disable",
            "Aktifkan" if a["disabled"] else "Nonaktifkan"), 'data-confirm="Ubah status akun ini?"')
        out += f("/account/delete", '<h2>Hapus akun</h2><p class="muted">Login, kuota, dan alias menuju akun dihapus. Data surel di disk tidak dihapus.</p>'
                 '<label>Ketik <strong>%s</strong> untuk konfirmasi<input name="confirm" required autocomplete="off"></label>'
                 '<button class="btn danger" type="submit">Hapus akun</button>' % em, 'data-confirm="Hapus akun ini secara permanen?"')
    return page(a["email"], out, ctx, "/accounts")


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
    body = ('<table class="tbl"><thead><tr><th>Waktu</th><th>Admin</th><th>IP</th><th>Aksi</th><th>Target</th><th>Hasil</th></tr></thead><tbody>%s</tbody></table>'
            % (rows or '<tr><td colspan="6" class="muted">Kosong.</td></tr>'))
    return page("Log audit", body, ctx, "/audit")


def admins_page(ctx, admins):
    rows = "".join('<tr><td data-label="Admin">%s</td><td data-label="Peran">%s</td><td data-label="2FA">%s</td><td>'
                   '<form method="post" action="/admins/reset-totp" data-confirm="Reset 2FA admin ini?">%s<input type="hidden" name="name" value="%s">'
                   '<button class="btn small ghost" type="submit">Reset 2FA</button></form></td></tr>' % (
                       e(n), e(r), "aktif" if en else "belum", csrf_field(ctx), e(n)) for n, r, en in admins)
    body = ('<form method="post" action="/admins/new" class="card narrow">%s<label>Nama admin<input name="name" required maxlength="32" autocapitalize="none"></label>'
            '<label>Peran<select name="role"><option value="helpdesk">helpdesk (cari, lihat pemakaian, atur ulang kata sandi)</option><option value="superadmin">superadmin</option></select></label>%s'
            '<button class="btn" type="submit">Buat admin</button></form>'
            '<table class="tbl"><thead><tr><th>Admin</th><th>Peran</th><th>2FA</th><th></th></tr></thead><tbody>%s</tbody></table>') % (csrf_field(ctx), _pw_fields(), rows)
    return page("Admin panel", body, ctx, "/admins")


def mypassword_page(ctx):
    body = ('<form method="post" action="/password" class="card narrow" autocomplete="off">%s<label>Kata sandi lama<input name="old" type="password" required autocomplete="current-password"></label>'
            '<label>Kata sandi baru<input name="new" type="password" required minlength="12" autocomplete="new-password"></label>'
            '<label>Ulangi kata sandi baru<input name="new2" type="password" required minlength="12" autocomplete="new-password"></label>'
            '<button class="btn" type="submit">Ganti kata sandi</button></form>') % csrf_field(ctx)
    return page("Kata sandi saya", body, ctx, "/password")


def error_page(ctx, code, text):
    return page("Galat %d" % code, '<div class="card narrow"><p>%s</p><p><a href="/">Kembali</a></p></div>' % e(text), ctx)
