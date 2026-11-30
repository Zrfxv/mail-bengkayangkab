"""Validasi masukan. Semua pola memakai fullmatch dan ASCII agar baris baru tidak lolos."""
import re

LOCAL_RE = re.compile(r"[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?", re.ASCII)
TARGET_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?\.[A-Za-z]{2,24}", re.ASCII)
ADMIN_RE = re.compile(r"[a-z0-9][a-z0-9._-]{2,31}", re.ASCII)


def valid_local(s):
    return isinstance(s, str) and bool(LOCAL_RE.fullmatch(s)) and ".." not in s


def valid_email(s, domain):
    if not isinstance(s, str) or s.count("@") != 1:
        return False
    local, _, dom = s.partition("@")
    return valid_local(local) and dom == domain


def valid_target(s):
    return isinstance(s, str) and bool(TARGET_RE.fullmatch(s))


def valid_admin_name(s):
    return isinstance(s, str) and bool(ADMIN_RE.fullmatch(s))
