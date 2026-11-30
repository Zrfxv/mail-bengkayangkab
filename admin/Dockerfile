# Panel admin akun email. Hanya pustaka standar Python, tanpa dependensi pip.
FROM python:3.12-alpine
RUN addgroup -S -g 10001 admin && adduser -S -u 10001 -G admin -H admin
WORKDIR /srv
COPY app /srv/app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080
USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "app"]
