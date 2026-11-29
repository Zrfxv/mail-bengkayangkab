# Pindah server, backup, dan restore

## Backup

```bash
scripts/backup.sh
```

Menghasilkan `backups/mail-AAAAMMDD-JJMMSS.tar.gz` berisi `.env`, `config/`, data surel, state, database Roundcube, dan data Caddy (sertifikat). Layanan tidak dihentikan. Arsip lama dihapus setelah `BACKUP_RETENTION_DAYS` hari (default 14).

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
scripts/restore.sh backups/mail-AAAAMMDD-JJMMSS.tar.gz
scripts/healthcheck.sh
```

## Pindah ke server lain

1. Server lama: `scripts/backup.sh`.
2. Server baru: pasang Docker, salin repo ke `/opt/mail`, `rsync -avP server-lama:/opt/mail/backups/mail-XXXX.tar.gz /opt/mail/backups/`.
3. Server baru: `scripts/restore.sh backups/mail-XXXX.tar.gz`. Tidak perlu `setup.sh`.
4. Uji lewat file hosts (lihat MIGRASI-CUTOVER.md langkah 4). Sertifikat dari backup tetap berlaku, tetapi Caddy akan memperbarui sendiri setelah DNS mengarah ke IP baru.
5. Turunkan TTL 300 detik sehari sebelumnya.
6. Di jendela pemeliharaan: backup ulang di server lama, restore ulang di server baru (data terbaru), ubah rekaman A `mail` dan SPF ke IP baru, minta PTR baru.
7. Pertahankan server lama beberapa hari untuk rollback (kembalikan A ke IP lama).
