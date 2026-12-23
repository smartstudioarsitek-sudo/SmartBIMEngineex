"""Login sederhana berbasis st.secrets + pemisahan riwayat chat per pengguna."""
import hashlib
import hmac
import os
import sys

import streamlit as st


def buat_hash(password, salt=None):
    salt = salt or os.urandom(16).hex()
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"{salt}${h}"


def cek_password(password, tersimpan):
    try:
        salt = tersimpan.split("$")[0]
        return hmac.compare_digest(buat_hash(password, salt), tersimpan)
    except ValueError:
        return False


def require_login():
    """Hentikan aplikasi sampai pengguna login. Tanpa konfigurasi, akses ditutup."""
    if st.session_state.get("user"):
        return
    st.title("🔐 Login")
    with st.expander("Buat / ganti password"):
        baru = st.text_input("Password baru (minimal 10 karakter)", type="password", key="pw_baru")
        if len(baru) >= 10:
            st.write("Salin baris ini ke Secrets, di bawah [users.admin]:")
            st.code(f'password_hash = "{buat_hash(baru)}"', language="toml")
    try:
        users = st.secrets["users"]
    except Exception:
        st.error("Belum ada pengguna di secrets ([users.nama]).")
        st.stop()
    nama = st.text_input("Nama pengguna").strip().lower()
    password = st.text_input("Password", type="password")
    if st.button("Masuk"):
        data = users[nama] if nama in users else None
        if data and cek_password(password, data["password_hash"]):
            st.session_state.user = nama
            st.session_state.role = data.get("role", "user")
            st.rerun()
        st.error("Nama atau password salah.")
    st.stop()


def is_admin():
    return st.session_state.get("role") == "admin"


def tombol_logout():
    st.sidebar.caption(f"👤 {st.session_state.user} ({st.session_state.role})")
    if st.sidebar.button("Keluar"):
        st.session_state.clear()
        st.rerun()


class UserBackend:
    """Membungkus EnginexBackend: setiap proyek diberi awalan nama pengguna."""

    def __init__(self, backend, user):
        self._db = backend
        self._awalan = f"{user}::"

    def simpan_chat(self, project, gem, role, text):
        self._db.simpan_chat(self._awalan + project, gem, role, text)

    def get_chat_history(self, project, gem):
        return self._db.get_chat_history(self._awalan + project, gem)

    def clear_chat(self, project, gem):
        self._db.clear_chat(self._awalan + project, gem)

    def daftar_proyek(self):
        n = len(self._awalan)
        return [p[n:] for p in self._db.daftar_proyek() if p and p.startswith(self._awalan)]


if __name__ == "__main__":  # python core/auth.py  -> membuat hash password
    import getpass
    print(buat_hash(getpass.getpass("Password baru: ")))
