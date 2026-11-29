# Kelayakan di RAM 2 GB dan pemilihan stack

## Mailcow tidak layak di 2 GB

Mailcow menjalankan sekitar 15 kontainer (SOGo, ClamAV, Rspamd, MariaDB, Redis, Nginx, PHP-FPM, Dovecot, Postfix, Unbound, dan lain-lain). Kebutuhan resminya minimal sekitar 4 GB RAM, dan praktisnya 4 sampai 6 GB bila ClamAV aktif. Di 2 GB, mailcow akan sering kena OOM kill. Karena itu mailcow tidak dipakai.

## Stack yang dipilih

docker-mailserver (DMS) sebagai backend, Roundcube sebagai webmail terpisah, dan Caddy untuk HTTPS. Perkiraan pemakaian RAM:

| Komponen | RAM kira-kira | Batas di compose |
|---|---|---|
| mailserver (Postfix, Dovecot, Rspamd, Redis, fail2ban) | 400 sampai 700 MB | 1024 MB |
| Roundcube (Apache, PHP, SQLite) | 80 sampai 150 MB | 256 MB |
| Caddy | 20 sampai 40 MB | 96 MB |
| Sistem Ubuntu | 150 sampai 250 MB | |

Total sekitar 0,8 sampai 1,2 GB, sisanya cadangan dan cache. Batas dapat diubah di `.env` (`MEM_*`).

## Trade-off

- Tidak ada panel admin web. Akun dikelola lewat CLI atau CSV (`scripts/add-accounts-from-csv.sh`, `docker exec mailserver setup ...`).
- ClamAV mati. Tidak ada pemindaian virus di server. Rspamd tetap menyaring spam. Pengguna sebaiknya memakai antivirus di perangkat. Bila RAM dinaikkan ke 4 GB, set `ENABLE_CLAMAV: 1` di `docker-compose.yml`.
- Rspamd dipilih daripada SpamAssassin karena lebih hemat RAM dan sudah menangani DKIM, SPF, dan DMARC.
- Penggantian password lewat CLI: `docker exec mailserver setup email update user@bengkayangkab.go.id`. Roundcube tidak memiliki plugin ganti password.
- SQLite untuk Roundcube cukup untuk puluhan sampai ratusan akun. Untuk beban besar pertimbangkan PostgreSQL.

## Swap

Sediakan swap 2 GB. Di LXC, swap diatur dari host Proxmox (Resources > Swap), bukan dari dalam container. Setel juga `vm.swappiness=10` di host.

## Pengaturan LXC (Proxmox)

Container saat ini dibuat privileged (Unprivileged tidak dicentang), Ubuntu 22.04 atau 24.04.

### Mengaktifkan nesting dan keyctl

Pada wizard pembuatan container, kotak Nesting abu-abu dan mati selama Unprivileged tidak dicentang. Aktifkan sesudah container dibuat. Docker membutuhkan keduanya:

- Web Proxmox: pilih container, Options > Features > Edit, centang Nesting dan keyctl, lalu OK.
- Atau di shell host Proxmox: `pct set <CTID> --features nesting=1,keyctl=1`.
- Mulai ulang agar berlaku: `pct reboot <CTID>`.
- Periksa di host: `pct config <CTID> | grep features` harus menampilkan `features: keyctl=1,nesting=1`.
- Periksa di container: `docker run --rm hello-world`.

### Privileged atau unprivileged

| | Privileged (pilihan saat ini) | Unprivileged + nesting + keyctl (disarankan) | VM |
|---|---|---|---|
| Root di container | Sama dengan root di host (UID tidak dipetakan) | Dipetakan ke UID tinggi tanpa hak di host | Terpisah penuh |
| Bila Docker atau kontainer ditembus | Penyerang berpotensi menguasai host Proxmox dan container lain | Dampak lebih terbatas | Paling terbatas |
| Kemudahan | Paling sedikit kendala izin | Perlu penyesuaian kepemilikan folder bind mount | Sama seperti server biasa |

Rekomendasi: gunakan unprivileged + nesting + keyctl atau VM, karena server email terpapar internet pada port 25, 465, 587, 993, 80, dan 443. Jalur privileged tetap didukung dan didokumentasikan di sini karena itu pilihan yang dipakai. Bila tetap privileged, kurangi risikonya dengan: tidak berbagi container dengan layanan lain, membatasi akses SSH ke IP admin, menjaga host Proxmox dan kernel tetap terbarui, serta tidak menambahkan `lxc.apparmor.profile: unconfined` kecuali terpaksa.

Mengubah container yang sudah berisi data dari privileged ke unprivileged tidak dapat dilakukan lewat tombol. Caranya: backup dengan `scripts/backup.sh`, buat container unprivileged baru, pasang Docker, lalu pulihkan dengan `scripts/restore.sh` (lihat [PINDAH-SERVER.md](PINDAH-SERVER.md)). Kepemilikan folder `data/` mungkin perlu disesuaikan dengan pemetaan UID.

### Kendala umum Docker di LXC

- **AppArmor.** Kontainer gagal start dengan pesan seperti `AppArmor enabled on system but the docker-default profile could not be loaded` atau `permission denied` pada `runc`. Pastikan nesting aktif dan Ubuntu di host mendukung. Opsi terakhir di `/etc/pve/lxc/<CTID>.conf` pada host: `lxc.apparmor.profile: unconfined`. Ini melemahkan isolasi, terutama pada container privileged, sehingga pakai hanya bila perlu dan catat sebagai risiko sisa.
- **Sysctl ditolak.** Pesan `open sysctl net.ipv4.ip_unprivileged_port_start: permission denied` atau `sysctl ... read-only file system` saat kontainer dibuat. Penyebabnya LXC membatasi `/proc/sys`. Pastikan nesting aktif, lalu mulai ulang container. Bila masih muncul, setel nilai sysctl tersebut di host atau di `/etc/pve/lxc/<CTID>.conf` (misalnya `lxc.sysctl.net.ipv4.ip_unprivileged_port_start = 0`), bukan di compose.
- **fail2ban dan iptables.** fail2ban di dalam DMS butuh `NET_ADMIN` dan modul `ip_tables`, `iptable_filter`, `nf_conntrack` dari kernel host. Modul tidak dapat dimuat dari dalam container. Muat di host Proxmox: `modprobe ip_tables iptable_filter nf_conntrack` dan daftarkan di `/etc/modules-load.d/`. Bila tetap gagal, jalankan fail2ban di host atau matikan `ENABLE_FAIL2BAN` dan andalkan firewall host.
- **Modul kernel lain.** Kernel adalah kernel host Proxmox. Docker memakai overlay2, sehingga modul `overlay` harus tersedia di host (`modprobe overlay`).
- **Swap dan memori.** Diatur dari host (Resources > Memory dan Swap). Setelan `mem_limit` di compose tetap berfungsi bila cgroup v2 aktif di host.
- Pasang Docker Engine dan plugin compose dari repositori resmi Docker.

## Rencana disk 50 GB

| Pemakaian | Perkiraan |
|---|---|
| Sistem, Docker, image | 8 GB |
| Mailbox terpilih (dari total 2 GB di cPanel, sebagian saja) | 2 sampai 3 GB |
| Pertumbuhan 1 tahun | 3 sampai 5 GB |
| Backup lokal (retensi 14 hari) | 10 sampai 15 GB |
| Cadangan | sisanya |

Simpan juga salinan backup di luar server (rsync ke mesin lain atau NAS), karena backup di disk yang sama tidak melindungi dari kerusakan disk.
