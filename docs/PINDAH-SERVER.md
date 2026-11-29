# Pindah server, backup, dan restore

## Backup

```bash
scripts/backup.sh
```

Menghasilkan `backups/mail-AAAAMMDD-JJMMSS.tar.gz.age` (atau `.gpg`) berisi `.env`, `config/`, data surel, state, database Roundcube, dan data Caddy (sertifikat). Arsip selalu terenkripsi dan berizin 600, dan layanan tidak dihentikan. Arsip lama dihapus setelah `BACKUP_RETENTION_DAYS` hari (default 14).

### Menyiapkan kunci enkripsi (sekali saja)

Backup dienkripsi dengan kunci publik. Server hanya menyimpan kunci publik, jadi pencuri yang menguasai server tidak dapat membuka backup lama. Kunci privat disimpan di luar server.

```bash
# Di komputer admin (bukan server). Pasang age: apt install age
age-keygen -o kunci-backup.txt
# Catat baris "Public key: age1..." lalu isi di .env server:
#   BACKUP_AGE_RECIPIENT=age1...
```

- Simpan `kunci-backup.txt` di tempat aman dan terpisah (pengelola kata sandi instansi, brankas fisik), minimal dua salinan. Jangan simpan di server atau di folder `backups/`. Tanpa kunci ini backup tidak dapat dipulihkan.
- Alternatif gpg: impor kunci publik ke keyring root server, lalu isi `BACKUP_GPG_RECIPIENT` di `.env`.
- Tanpa penerima, `scripts/backup.sh` menolak berjalan. `BACKUP_ALLOW_PLAIN=1` memaksa backup tanpa enkripsi dan tidak disarankan.
- Server perlu paket `age` (`apt install age`).

### Jadwal dengan cron

```
30 2 * * * /opt/mail/scripts/backup.sh >> /var/log/mail-backup.log 2>&1
```

### Jadwal dengan systemd timer

`/etc/systemd/system/mail-backup.service`:

```
[Service]
Type=oneshot
ExecStart=/opt/mail/scripts/backup.sh
```

`/etc/systemd/system/mail-backup.timer`:

```
[Timer]
OnCalendar=*-*-* 02:30:00
Persistent=true
[Install]
WantedBy=timers.target
```

Aktifkan: `systemctl enable --now mail-backup.timer`.

Salin backup ke luar server secara berkala, mis. `rsync -a backups/ user@backup-host:/backup/mail/`.

## Restore

```bash
RESTORE_AGE_IDENTITY=/jalur/aman/kunci-backup.txt scripts/restore.sh backups/mail-AAAAMMDD-JJMMSS.tar.gz.age
scripts/healthcheck.sh
```

## Pindah ke server lain

1. Server lama: `scripts/backup.sh`.
2. Server baru: pasang Docker, salin repo ke `/opt/mail`, `rsync -avP server-lama:/opt/mail/backups/mail-XXXX.tar.gz.age /opt/mail/backups/`.
3. Server baru: `RESTORE_AGE_IDENTITY=/jalur/kunci-backup.txt scripts/restore.sh backups/mail-XXXX.tar.gz.age`. Tidak perlu `setup.sh`. Arsip lama `.tar.gz` tanpa enkripsi tetap dapat dipulihkan. Skrip menolak arsip yang berisi jalur berbahaya.
4. Uji lewat file hosts (lihat MIGRASI-CUTOVER.md langkah 4). Sertifikat dari backup tetap berlaku, tetapi Caddy akan memperbarui sendiri setelah DNS mengarah ke IP baru.
5. Turunkan TTL 300 detik sehari sebelumnya.
6. Di jendela pemeliharaan: backup ulang di server lama, restore ulang di server baru (data terbaru), ubah rekaman A `mail` dan SPF ke IP baru, minta PTR baru.
7. Pertahankan server lama beberapa hari untuk rollback (kembalikan A ke IP lama).
