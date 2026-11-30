# Kelayakan di RAM 2 GB dan 4 GB, dan pemilihan stack

## Mailcow tidak layak di 2 GB

Mailcow menjalankan sekitar 15 kontainer (SOGo, ClamAV, Rspamd, MariaDB, Redis, Nginx, PHP-FPM, Dovecot, Postfix, Unbound, dan lain-lain). Dokumentasi resminya menyebut minimum 6 GiB RAM ditambah 1 GiB swap, dan melarang pemasangan di LXC (rincian di [MAILCOW-VS-STACK-INI.md](MAILCOW-VS-STACK-INI.md)). Di 2 GB mailcow akan sering kena OOM kill, dan di server produksi ini (4 GB, LXC) syarat resminya juga tidak terpenuhi. Karena itu mailcow tidak dipakai.

## Stack yang dipilih

docker-mailserver (DMS) sebagai backend, Roundcube sebagai webmail terpisah, dan Caddy untuk HTTPS. Perkiraan pemakaian RAM dan batas di compose (diatur lewat `.env`):

| Komponen | RAM kira-kira | Batas 2 GB (ClamAV mati) | Batas 4 GB (ClamAV hidup) |
|---|---|---|---|
| mailserver (Postfix, Dovecot, Rspamd, Valkey, fail2ban) | 400 sampai 700 MB, +1,2 sampai 1,5 GB dengan ClamAV | 1024 MB | 2048 MB |
| Roundcube (Apache, PHP 8.4, SQLite) | 80 sampai 200 MB | 256 MB | 384 MB |
| Caddy | 20 sampai 40 MB | 96 MB | 128 MB |
| Sistem Ubuntu | 150 sampai 250 MB | | |

Di 2 GB total sekitar 0,8 sampai 1,2 GB. Di 4 GB dengan ClamAV total sekitar 2,2 sampai 2,8 GB, sisanya cadangan, cache, dan swap.

`scripts/setup.sh` memilih otomatis saat `.env` dibuat: bila RAM host 3,5 GB atau lebih, `ENABLE_CLAMAV=1` dan batas memori 4 GB dipakai. Untuk mengubah belakangan, edit `ENABLE_CLAMAV` dan `MEM_*` di `.env` lalu `docker compose up -d`. ClamAV mengunduh basis data virus saat start pertama dan butuh beberapa menit sebelum mailserver healthy.

## Trade-off

- Pengelolaan akun lewat panel admin web buatan sendiri (`admin/`, lihat [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md)), bukan panel bawaan seperti Mailcow. CLI dan CSV (`scripts/add-accounts-from-csv.sh`, `docker exec mailserver setup ...`) tetap bisa dipakai bersama panel.
- ClamAV mati di host 2 GB (tidak ada pemindaian virus di server, Rspamd tetap menyaring spam). Di host 4 GB (produksi) ClamAV dihidupkan lewat `ENABLE_CLAMAV=1` di `.env`. Bila RAM ternyata kurang (cek `docker stats` dan `dmesg | grep -i oom`), kembalikan ke `0`.
- Rspamd dipilih daripada SpamAssassin karena lebih hemat RAM dan sudah menangani DKIM, SPF, dan DMARC.
- Penggantian password: ubah baris pengguna di CSV lalu jalankan `scripts/add-accounts-from-csv.sh` (password tidak tampil di daftar proses), atau `docker exec -it mailserver setup email update user@bengkayangkab.go.id` (interaktif, tanpa mengetik password di perintah). Plugin `password` Roundcube sengaja tidak diaktifkan (alasan: [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md#8-mengapa-pengguna-belum-bisa-ganti-password-sendiri-di-webmail)).
- SQLite untuk Roundcube cukup untuk puluhan sampai ratusan akun. Untuk beban besar pertimbangkan PostgreSQL.

## Swap

Sediakan swap 2 GB. Di LXC, swap diatur dari host Proxmox (Resources > Swap), bukan dari dalam container. Setel juga `vm.swappiness=10` di host.

## Pengaturan LXC (Proxmox)

Produksi memakai CT 104 unprivileged dengan nesting dan keyctl, Ubuntu 26.04 ([PANDUAN-DEPLOY.md](PANDUAN-DEPLOY.md#1-persiapan-di-proxmox)). Bagian di bawah juga menjelaskan jalur privileged untuk pembanding.

### Mengaktifkan nesting dan keyctl

Pada container unprivileged kotak Nesting dapat dicentang di wizard. Pada container privileged kotak itu abu-abu dan mati, jadi aktifkan sesudah container dibuat. Docker membutuhkan keduanya:

- Web Proxmox: pilih container, Options > Features > Edit, centang Nesting dan keyctl, lalu OK.
- Atau di shell host Proxmox: `pct set <CTID> --features nesting=1,keyctl=1`.
- Mulai ulang agar berlaku: `pct reboot <CTID>`.
- Periksa di host: `pct config <CTID> | grep features` harus menampilkan `features: keyctl=1,nesting=1`.
- Periksa di container: `docker run --rm hello-world`.

### Privileged atau unprivileged

| | Privileged (tidak dipakai) | Unprivileged + nesting + keyctl (dipakai produksi) | VM |
|---|---|---|---|
| Root di container | Sama dengan root di host (UID tidak dipetakan) | Dipetakan ke UID tinggi tanpa hak di host | Terpisah penuh |
| Bila Docker atau kontainer ditembus | Penyerang berpotensi menguasai host Proxmox dan container lain | Dampak lebih terbatas | Paling terbatas |
| Kemudahan | Paling sedikit kendala izin | Perlu penyesuaian kepemilikan folder bind mount | Sama seperti server biasa |

Rekomendasi: gunakan unprivileged + nesting + keyctl atau VM, karena server email terpapar internet pada port 25, 465, 587, 993, 80, dan 443. Jalur privileged tetap berfungsi tetapi tidak dipakai di produksi. Bila suatu saat tetap memakai privileged, kurangi risikonya dengan: tidak berbagi container dengan layanan lain, membatasi akses SSH ke IP admin, menjaga host Proxmox dan kernel tetap terbarui, serta tidak menambahkan `lxc.apparmor.profile: unconfined` kecuali terpaksa.

Mengubah container yang sudah berisi data dari privileged ke unprivileged tidak dapat dilakukan lewat tombol. Caranya: backup dengan `scripts/backup.sh`, buat container unprivileged baru, pasang Docker, lalu pulihkan dengan `scripts/restore.sh` (lihat [PINDAH-SERVER.md](PINDAH-SERVER.md)). Kepemilikan folder `data/` mungkin perlu disesuaikan dengan pemetaan UID.

### Kendala umum Docker di LXC

- **AppArmor.** Kontainer gagal start dengan pesan seperti `AppArmor enabled on system but the docker-default profile could not be loaded` atau `permission denied` pada `runc`. Pastikan nesting aktif dan Ubuntu di host mendukung. Opsi terakhir di `/etc/pve/lxc/<CTID>.conf` pada host: `lxc.apparmor.profile: unconfined`. Ini melemahkan isolasi, terutama pada container privileged, sehingga pakai hanya bila perlu dan catat sebagai risiko sisa.
- **Sysctl ditolak.** Pesan `open sysctl net.ipv4.ip_unprivileged_port_start: permission denied` atau `sysctl ... read-only file system` saat kontainer dibuat. Penyebabnya LXC membatasi `/proc/sys`. Pastikan nesting aktif, lalu mulai ulang container. Bila masih muncul, setel nilai sysctl tersebut di host atau di `/etc/pve/lxc/<CTID>.conf` (misalnya `lxc.sysctl.net.ipv4.ip_unprivileged_port_start = 0`), bukan di compose.
- **fail2ban dan nftables.** fail2ban di dalam DMS (v17) memakai nftables (`banaction = nftables-allports`) dan butuh `NET_ADMIN`. Modul kernel `nf_tables`, `nft_ct`, `nft_chain_nat`, `nf_conntrack` (dan `ip_tables` untuk Docker) harus dimuat di host Proxmox, tidak bisa dari dalam container: `modprobe nf_tables nft_ct nf_conntrack ip_tables` dan daftarkan di `/etc/modules-load.d/`. Bila tetap gagal, jalankan fail2ban di host atau matikan `ENABLE_FAIL2BAN` dan andalkan firewall host.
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
