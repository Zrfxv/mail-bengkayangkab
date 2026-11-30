# Mengganti IP publik (server tetap sama)

Panduan ini untuk keadaan: server (CT atau VM, `/opt/mail`) tidak berpindah, tetapi alamat IP publiknya berganti, misalnya karena ISP memberi IP Astinet baru, pindah gedung, atau pindah ISP. Bila server ikut pindah, baca [PINDAH-SERVER.md](PINDAH-SERVER.md).

Di panduan ini `IP_LAMA` adalah IP publik sekarang (mis. `36.67.17.107`) dan `IP_BARU` adalah IP publik baru. Ganti `bengkayangkab.go.id` bila domain Anda berbeda.

## Ringkasan

| Perlu diubah | Tidak perlu diubah |
|---|---|
| Rekaman DNS `A mail`, `A admin-mail`, `A mta-sts` | Rekaman `MX` (tetap `10 mail.bengkayangkab.go.id.`) |
| SPF: `ip4:IP_LAMA` menjadi `ip4:IP_BARU` | DKIM (`mail._domainkey`), DMARC, `_mta-sts`, `_smtp._tls`, CAA |
| PTR (diminta ke ISP) untuk `IP_BARU` | Isi `.env` (kecuali `ADMIN_ALLOW`, lihat bagian 4) |
| Port forwarding di router jalur baru | Kontainer, image, data, sertifikat |
| `ADMIN_ALLOW` bila isinya memuat IP lama | Backup dan restore |

Tidak ada kontainer yang perlu dibangun ulang. Satu-satunya kemungkinan perintah di server adalah `sudo docker compose up -d caddy` bila `ADMIN_ALLOW` diubah.

## 1. Persiapan (beberapa hari sebelumnya)

1. **Turunkan TTL** rekaman yang akan berubah (`A mail`, `A admin-mail`, `A mta-sts`, SPF TXT) ke 300 detik, **24 sampai 48 jam** sebelum hari penggantian. Di cPanel: Zone Editor, ubah kolom TTL tiap rekaman. Tanpa ini, sebagian pengirim masih memakai IP lama selama TTL lama (mis. 4 jam sampai 1 hari).
2. **Pastikan IP baru statis dan publik.** Tanyakan ke ISP: apakah IP statis (bukan dinamis), dan bukan CGNAT. Bila `ip` di antarmuka WAN router berbeda dengan hasil `curl https://api.ipify.org`, jalur Anda di belakang NAT operator dan server tidak bisa menerima koneksi dari luar.
3. **Minta PTR (reverse DNS) untuk `IP_BARU`** menjadi `mail.bengkayangkab.go.id`. Prosesnya bisa memakan beberapa hari, jadi ajukan sekarang. Contoh permintaan:

   > Mohon dibuatkan PTR (reverse DNS) untuk IP `IP_BARU` menjadi `mail.bengkayangkab.go.id`.

   Format permintaan dan alasannya sama dengan [DNS-PINDAH-RECORD.md](DNS-PINDAH-RECORD.md#permintaan-ptr-rdns-ke-isp).
4. **Periksa reputasi `IP_BARU`**. IP bekas pelanggan lain bisa sudah masuk daftar hitam:
   - [Spamhaus IP and Domain Reputation Checker](https://check.spamhaus.org/)
   - [MXToolbox Blacklist Check](https://mxtoolbox.com/blacklists.aspx)

   Bila IP terdaftar, minta ISP mengganti IP atau ajukan delisting sebelum memakai IP itu untuk surel.
5. **Pastikan port 25 keluar dan masuk tidak diblokir di jalur baru.** Sebagian paket ISP memblokir port 25. Tanyakan ke ISP, dan uji setelah jalur baru terpasang (bagian 3 dan 5).
6. **Catat kondisi sekarang** (untuk rollback): tangkapan layar Zone Editor, dan nilai lama:

   ```bash
   # [komputer lain di luar server]
   dig +short A mail.bengkayangkab.go.id
   dig +short A admin-mail.bengkayangkab.go.id
   dig +short A mta-sts.bengkayangkab.go.id
   dig +short TXT bengkayangkab.go.id
   dig +short -x IP_LAMA
   ```

7. **Siapkan backup segar**: `sudo scripts/backup.sh` di `/opt/mail` dan pastikan hasilnya ada (`ls -lh backups/`). Tidak ada data yang berubah dalam penggantian IP, tetapi cadangan murah dibuat.

## 2. Mencari tempat yang menyimpan IP di repo dan server

Hasil pemeriksaan pada repo (`grep` seluruh `config/`, `docker-compose.yml`, `.env.example`, `scripts/`, dan `admin/app`):

| Tempat | Apakah menyimpan IP publik server | Keterangan |
|---|---|---|
| `.env` dan `.env.example` | Tidak | `MAIL_HOSTNAME` berupa nama, bukan IP |
| `docker-compose.yml` | Tidak | Hanya subnet internal `172.28.0.0/24` dan publikasi port |
| `config/caddy/Caddyfile` | Tidak | Hanya membaca `ADMIN_ALLOW` (daftar IP **pengguna** yang boleh membuka panel) |
| `config/caddy/mta-sts.txt` | Tidak | Berisi nama host MX |
| `config/dms/*` (Postfix, Dovecot, Rspamd, fail2ban) | Tidak | `fail2ban-jail.cf` hanya mengecualikan `127.0.0.1/8`, `::1`, dan `172.28.0.0/24`. DKIM terikat ke domain, bukan IP |
| `config/fail2ban-host/` | Tidak | `ignoreip` hanya localhost |
| `scripts/setup.sh`, `scripts/print-dns.sh` | Tidak disimpan | Mendeteksi IP saat dijalankan lewat `curl https://api.ipify.org`. `print-dns.sh --ip IP_BARU` memakai IP yang Anda berikan |
| Dokumentasi | Hanya contoh | `36.67.17.107` muncul di [UJI-SETELAH-CUTOVER.md](UJI-SETELAH-CUTOVER.md), [DNS-PINDAH-RECORD.md](DNS-PINDAH-RECORD.md), [PEMELIHARAAN-JANGKA-PANJANG.md](PEMELIHARAAN-JANGKA-PANJANG.md), dan [README.md](../README.md) sebagai nilai contoh. Tidak mengubah perilaku |

Jadi tidak ada konfigurasi aplikasi yang memuat IP publik server. Satu-satunya pengecualian adalah `ADMIN_ALLOW` bila Anda mengisinya dengan IP **kantor** yang ikut berganti (bagian 4). Periksa di server:

```bash
# [server]
cd /opt/mail
sudo grep -nE '^(ADMIN_ALLOW|ADMIN_BASIC_USER|MAIL_HOSTNAME|ADMIN_HOSTNAME)=' .env
sudo grep -rnF '36.67.17.107' .env config docker-compose.yml   # ganti dengan IP lama Anda. Tidak boleh ada hasil, selain komentar
```

Pemeriksaan di atas hanya mencakup berkas di server ini. Periksa juga hal-hal di luar repo: aturan firewall di router atau Proxmox (`ufw status`, firewall datacenter Proxmox) yang menyebut `IP_LAMA`, dan allowlist di sisi pihak lain yang mengizinkan IP server lama (mis. layanan eksternal yang membatasi akses ke IP Anda).

## 3. Hari penggantian

### 3.1 Router dan jalur baru

1. Pasang jalur baru. Bila memungkinkan, biarkan jalur lama menyala berdampingan sampai pengujian selesai.
2. Di router jalur baru, teruskan port ke IP lokal server (IP lokal tetap, reservasi DHCP atau statis):

   | Port publik | Tujuan | Fungsi |
   |---|---|---|
   | 25/tcp | IP_LOKAL_SERVER:25 | SMTP antar server |
   | 80/tcp | IP_LOKAL_SERVER:80 | HTTP, tantangan Let's Encrypt |
   | 443/tcp | IP_LOKAL_SERVER:443 | Webmail, panel admin, MTA-STS |
   | 465/tcp | IP_LOKAL_SERVER:465 | SMTPS |
   | 587/tcp | IP_LOKAL_SERVER:587 | Submission |
   | 993/tcp | IP_LOKAL_SERVER:993 | IMAPS |

   Jangan meneruskan 143, 110, 995, 4190, 2019, dan 22 ke internet ([PANDUAN-DEPLOY.md bagian 10](PANDUAN-DEPLOY.md#10-jaringan-port-forwarding-port-25-ptr)).
3. Pastikan server memakai gateway jalur baru (bila router berganti, gateway default CT juga). Dari server:

   ```bash
   # [server]
   curl -fsS https://api.ipify.org; echo        # harus IP_BARU
   nc -vz -w 5 gmail-smtp-in.l.google.com 25    # port 25 keluar harus "succeeded"
   ```

   Bila `api.ipify.org` menampilkan IP yang berbeda dari `IP_BARU` (mis. jalur keluar masih lewat jalur lama), surel keluar tetap memakai IP itu dan SPF gagal. Perbaiki rute keluar dahulu.

### 3.2 Uji server di IP baru sebelum DNS diubah

Bila jalur lama dan baru menyala bersamaan, uji dengan file hosts di komputer penguji (cara di [PANDUAN-DEPLOY.md bagian 9](PANDUAN-DEPLOY.md#9-uji-dengan-file-hosts-swaks-dan-openssl)):

```
IP_BARU  mail.bengkayangkab.go.id admin-mail.bengkayangkab.go.id
```

Dari komputer di luar jaringan kantor (mis. data seluler), pastikan port terbuka:

```bash
# [komputer di luar jaringan kantor]
nc -vz -w 5 IP_BARU 25
nc -vz -w 5 IP_BARU 443
nc -vz -w 5 IP_BARU 587
nc -vz -w 5 IP_BARU 993
```

Hapus baris hosts setelah uji.

### 3.3 Ubah DNS di cPanel Zone Editor

1. **A**: ubah alamat `mail.bengkayangkab.go.id`, `admin-mail.bengkayangkab.go.id`, dan `mta-sts.bengkayangkab.go.id` ke `IP_BARU`. TTL 300.
2. **SPF**: ubah rekaman TXT yang sudah ada di tempat (jangan membuat rekaman SPF kedua, dua rekaman membuat hasil `permerror`). Format bawaan stack ini:

   ```
   Lama : v=spf1 mx a:mail.bengkayangkab.go.id ip4:IP_LAMA ~all
   Baru : v=spf1 mx a:mail.bengkayangkab.go.id ip4:IP_BARU ~all
   ```

   Bila rekaman Anda memuat mekanisme lain (mis. `include:` cPanel), pertahankan, ganti hanya bagian `ip4:`. Pilihan masa transisi: pasang **keduanya** (`ip4:IP_LAMA ip4:IP_BARU`) saat jalur lama masih bisa mengirim, lalu hapus `ip4:IP_LAMA` setelah jalur lama dipastikan tidak dipakai lagi (setelah beberapa hari). `ip4:` tidak dihitung dalam batas 10 pencarian DNS SPF. Bila server mengirim surel dari IP baru sementara SPF hanya memuat IP lama, surel keluar gagal SPF.
3. **Tidak diubah**: `MX`, `mail._domainkey`, `_dmarc`, `_mta-sts`, `_smtp._tls`, `CAA`. Nilai `id` di `_mta-sts` hanya berubah bila isi kebijakan `config/caddy/mta-sts.txt` berubah, dan itu tidak terjadi di sini.
4. Cetak nilai yang seharusnya sebagai pembanding:

   ```bash
   # [server]
   cd /opt/mail
   sudo scripts/print-dns.sh --ip IP_BARU
   ```

   Skrip ini hanya mencetak, tidak mengubah apa pun. Tabel nilai dan kolom cPanel ada di [DNS-PINDAH-RECORD.md](DNS-PINDAH-RECORD.md#tabel-rekaman).
5. Bila jalur lama dimatikan pada saat yang sama, lakukan langkah 1 dan 2 tepat setelah jalur baru bekerja. Dengan TTL 300, DNS menyebar dalam beberapa menit. Pengirim yang masih memakai IP lama tidak tersambung dan mencoba lagi nanti, jadi surel tidak hilang.

## 4. Pengaturan di server

```bash
# [server]
cd /opt/mail
sudo grep -n '^ADMIN_ALLOW=' .env
```

- `ADMIN_ALLOW` bawaan `0.0.0.0/0 ::/0` (terbuka). Bila Anda membatasinya ke IP kantor atau rumah dan IP itu ikut berganti, panel admin menjawab **403** dari IP baru. Ubah nilainya ke IP baru, lalu `sudo docker compose up -d caddy`. Bila memakai VPN, tidak ada yang berubah.
- Tidak perlu `docker compose up -d --build`, tidak perlu mengubah `MAIL_HOSTNAME`, dan tidak perlu menjalankan `scripts/setup.sh`.
- Sertifikat Let's Encrypt tetap berlaku karena terikat ke nama host, bukan IP.
- fail2ban tidak menyimpan IP server. Blokir lama tidak mengganggu.

## 5. Verifikasi

Jalankan dari komputer di luar server dan di luar jaringan kantor bila bisa. Tunggu TTL lama habis (sampai 1 hari bila TTL belum sempat diturunkan).

```bash
# DNS
dig +short A mail.bengkayangkab.go.id            # IP_BARU
dig +short A admin-mail.bengkayangkab.go.id      # IP_BARU
dig +short A mta-sts.bengkayangkab.go.id         # IP_BARU
dig +short MX bengkayangkab.go.id                # 10 mail.bengkayangkab.go.id.
dig +short TXT bengkayangkab.go.id               # satu rekaman v=spf1 yang memuat ip4:IP_BARU
dig +short TXT mail._domainkey.bengkayangkab.go.id
dig @8.8.8.8 +short A mail.bengkayangkab.go.id   # dari resolver publik
dig +short -x IP_BARU                            # mail.bengkayangkab.go.id. (setelah ISP selesai)
nslookup mail.bengkayangkab.go.id                # alternatif bila dig tidak ada (Windows)
```

```bash
# [server] IP keluar dan kesehatan
curl -fsS https://api.ipify.org; echo            # harus IP_BARU, sama dengan A mail
cd /opt/mail && sudo scripts/healthcheck.sh
```

Uji port 25 **masuk** dari luar. Dari komputer di luar kantor:

```bash
nc -vz -w 5 mail.bengkayangkab.go.id 25
swaks --server mail.bengkayangkab.go.id --port 25 --tls --from uji@example.org --to nama@bengkayangkab.go.id --quit-after RCPT
```

Alternatif tanpa komputer luar: pakai [MXToolbox SMTP Test](https://mxtoolbox.com/diagnostic.aspx) (pilih SMTP, isi `mail.bengkayangkab.go.id`) yang menguji dari internet dan menampilkan sertifikat, banner, dan hasil relay. `--quit-after RCPT` menghentikan sesi sebelum surel dikirim.

Uji surel **keluar** ke Gmail:

1. Kirim dari webmail (atau `swaks` di [PANDUAN-DEPLOY.md bagian 9.3](PANDUAN-DEPLOY.md#93-kirim-surel-dengan-swaks)) ke akun Gmail pribadi.
2. Buka surel itu di Gmail, **titik tiga > Show original**. Harus tampil `SPF: PASS` dengan IP `IP_BARU`, `DKIM: PASS` dengan `d=bengkayangkab.go.id s=mail`, dan `DMARC: PASS`.
3. Kirim balasan dari Gmail, pastikan sampai di Kotak Masuk.
4. Jalankan daftar uji lengkap di [UJI-SETELAH-CUTOVER.md](UJI-SETELAH-CUTOVER.md) (ganti `36.67.17.107` di contohnya dengan `IP_BARU`).

Sertifikat: Caddy memperbarui sekitar 30 hari sebelum habis lewat HTTP-01 di port 80, jadi port 80 jalur baru **wajib** diteruskan dan `A mail`, `A admin-mail`, `A mta-sts` harus menunjuk ke `IP_BARU`. Setelah DNS pindah, periksa `sudo docker compose logs --tail=50 caddy` dan masa berlaku:

```bash
echo | openssl s_client -connect mail.bengkayangkab.go.id:443 -servername mail.bengkayangkab.go.id 2>/dev/null | openssl x509 -noout -dates
```

## 6. Setelah penggantian

1. Hapus `ip4:IP_LAMA` dari SPF setelah jalur lama benar-benar tidak dipakai (beberapa hari).
2. Naikkan TTL kembali (mis. 3600) setelah stabil beberapa hari.
3. Pastikan PTR `IP_BARU` sudah selesai (`dig +short -x IP_BARU`). Bila belum, surel ke Gmail dan penyedia lain lebih mudah ditolak atau masuk spam.
4. Perbarui catatan internal dan contoh IP di dokumentasi bila perlu (README dan beberapa dokumen menyebut `36.67.17.107` sebagai contoh).
5. Pemanasan reputasi: IP baru belum punya reputasi, sehingga surel ke Gmail, Yahoo, dan Outlook bisa masuk spam pada awalnya. Kirim volume normal saja pada minggu pertama, jangan mengirim surel massal, dan jangan menaikkan batas `AUTO_SUSPEND_*`. Pantau pantulan (bounce) di antrean `sudo docker exec mailserver postqueue -p` dan log `sudo docker compose logs --tail=100 mailserver`, serta surel laporan DMARC dan TLS-RPT ke `ADMIN_EMAIL`. Bila ada penolakan oleh satu penyedia, baca kode penolakannya (mis. `5.7.1` atau `5.7.26`) dan ikuti anjuran di pesan itu.
6. Backup tetap berjalan seperti biasa. Tidak ada yang perlu direstore.

## 7. Rollback

Jalur lama masih menyala: kembalikan `A mail`, `A admin-mail`, `A mta-sts`, dan SPF ke `IP_LAMA` dari tangkapan layar di bagian 1, dan arahkan port forwarding ke jalur lama. Surel yang masuk saat DNS bercampur tetap tersimpan di server yang sama, tidak ada data yang perlu dipindahkan.

## 8. Pemecahan masalah

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| Gmail menolak dengan `550-5.7.26` atau header `SPF: FAIL` | SPF belum memuat `ip4:IP_BARU`, atau DNS belum menyebar | `dig +short TXT bengkayangkab.go.id`, pastikan satu rekaman `v=spf1` dengan `ip4:IP_BARU`. Tunggu TTL |
| `SPF: PASS` untuk IP lain, bukan `IP_BARU` | IP keluar server berbeda dari yang diteruskan | `curl https://api.ipify.org` dari server. Atur rute keluar agar memakai `IP_BARU` |
| Surel keluar masuk Spam | PTR belum ada, IP baru tanpa reputasi, atau IP di blocklist | `dig +short -x IP_BARU`, cek [Spamhaus](https://check.spamhaus.org/) dan [MXToolbox](https://mxtoolbox.com/blacklists.aspx), kirim volume kecil dan normal |
| Surel keluar tertahan, log menyebut `Connection timed out` ke port 25 | ISP memblokir port 25 keluar | Minta ISP membuka port 25 keluar. `nc -vz -w 5 gmail-smtp-in.l.google.com 25` harus berhasil |
| Pengirim luar tidak bisa mengirim, `nc -vz IP_BARU 25` timeout | Port forwarding 25 belum benar, firewall ISP, atau CGNAT | Periksa aturan di router jalur baru, IP lokal server, dan apakah IP WAN publik |
| Webmail terbuka tetapi sertifikat berubah atau peringatan | DNS `A mail` masih ke IP lama (cache), atau uji lewat hosts salah | `dig @8.8.8.8 +short A mail.bengkayangkab.go.id`, bersihkan cache DNS komputer |
| Panel admin menjawab 403 | `ADMIN_ALLOW` masih berisi IP lama | Bagian 4 |
| Dari dalam kantor webmail tidak terbuka, dari luar terbuka | Router tidak mendukung hairpin NAT | Pakai DNS lokal atau file hosts ke IP lokal server untuk komputer kantor |
| Perpanjangan sertifikat gagal | Port 80 tidak diteruskan, atau A mengarah ke IP lama | Teruskan port 80, periksa `sudo docker compose logs caddy` |
| Gmail Postmaster atau MXToolbox menampilkan PTR tidak cocok | PTR belum diproses ISP | Tagih ISP, pastikan nama PTR sama dengan A `mail` |
| `dig` dari luar menampilkan IP baru, tetapi sebagian pengirim masih ke IP lama | TTL lama belum habis | Tunggu. Pengirim yang gagal tersambung mencoba lagi |
