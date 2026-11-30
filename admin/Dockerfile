# Panel admin akun email. Hanya pustaka standar Python, tanpa dependensi pip.
# Tag dipatok ke seri minor Python dan versi Alpine (tag ada di Docker Hub, dicek November 2026).
# Lambang (static/logo.png) sudah ada di dalam admin/app/static, tidak perlu mount tambahan.
# Berkas VERSION di akar repositori dipasang ro ke /srv/VERSION oleh docker-compose.yml (footer panel).
FROM python:3.12-alpine3.23
RUN addgroup -S -g 10001 admin && adduser -S -u 10001 -G admin -H admin
WORKDIR /srv
COPY app /srv/app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080
USER 10001:10001
EXPOSE 8080
# /healthz hanya membalas 200 "ok", tanpa data. Alamat 127.0.0.1 dipakai karena cek berjalan di dalam kontainer.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8080'), timeout=3).read()"]
CMD ["python", "-m", "app"]
