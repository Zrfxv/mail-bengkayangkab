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

- Container privileged, Ubuntu 22.04 atau 24.04.
- Features: `nesting=1` dan `keyctl=1` (Options > Features, atau `pct set <id> -features nesting=1,keyctl=1`).
- Jika Docker gagal memulai kontainer karena AppArmor, tambahkan di `/etc/pve/lxc/<id>.conf`: `lxc.apparmor.profile: unconfined`. Gunakan hanya bila diperlukan, karena melemahkan isolasi.
- fail2ban di dalam DMS memerlukan modul iptables dari host. Bila tidak berfungsi, pasang fail2ban di host Proxmox atau matikan `ENABLE_FAIL2BAN`.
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
