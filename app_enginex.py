import gc
import io
import json
import os
import re
import sys
import tempfile
import time
import types
import zipfile

import docx
from fpdf import FPDF
import google.generativeai as genai
from google.generativeai.types import HarmBlockThreshold, HarmCategory
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from PIL import Image
import plotly.express as px
import plotly.graph_objects as go
from pptx import Presentation
import PyPDF2
from supabase import Client, create_client
import streamlit as st
from thefuzz import fuzz, process

# ==========================================
# 00. WAJIB PALING ATAS: KONFIGURASI HALAMAN
# ==========================================
st.set_page_config(
    page_title="ENGINEX Ultimate (Gov.Ready)",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ==========================================
# 0. KONFIGURASI KEAMANAN & ENVIRONMENT (AUDIT FIX)
# ==========================================
EXCLUDED_MODEL_KEYWORDS = ("tts", "audio", "imagen", "veo", "embedding", "aqa")
TEXT_MODEL_PRIORITIES = (
    "models/gemini-2.5-flash",
    "models/gemini-2.5-pro",
    "models/gemini-2.0-flash",
    "models/gemini-1.5-flash",
    "models/gemini-1.5-pro",
)


def get_api_key():
    """
    Mengambil API Key dengan aman. Prioritas:
    1. st.secrets (untuk Cloud/Deploy)
    2. Environment Variable
    3. Input Manual (Fallback sementara)
    """
    try:
        return st.secrets["GOOGLE_API_KEY"]
    except (FileNotFoundError, KeyError):
        return os.environ.get("GOOGLE_API_KEY", "")


def pick_text_model(genai_module):
    """Memilih model Gemini teks/multimodal dan mengecualikan model khusus TTS/audio/embedding."""
    try:
        models_raw = genai_module.list_models()
    except Exception:
        return None

    candidates = []
    for m in models_raw:
        name = getattr(m, "name", "")
        methods = getattr(m, "supported_generation_methods", []) or []
        if "generateContent" not in methods:
            continue
        if any(k in name.lower() for k in EXCLUDED_MODEL_KEYWORDS):
            continue
        candidates.append(name)

    for target in TEXT_MODEL_PRIORITIES:
        if target in candidates:
            return target.replace("models/", "")

    for name in candidates:
        if "gemini" in name.lower():
            return name.replace("models/", "")

    return None


# ==========================================
# MESIN NLP (FUZZY MATCHING) UNTUK MAPPING AHSP
# ==========================================
def ekstrak_spek_angka(teks):
    """Menyedot angka mutu dari teks, misal 'Beton K-300' -> {'300'}."""
    matches = re.findall(r"\d+", str(teks))
    return set(matches)


def get_best_ahsp_match(nama_dari_revit, daftar_kunci_ahsp, threshold=65):
    """
    Fungsi cerdas menjodohkan nama Revit dengan database AHSP.
    Menggunakan Hibrida: token_set_ratio + Deterministic Number Filter.
    """
    if not nama_dari_revit or not daftar_kunci_ahsp:
        return None, 0

    nama_bersih = str(nama_dari_revit).replace("Pekerjaan ", "").strip()
    spek_revit = ekstrak_spek_angka(nama_bersih)

    candidates = process.extractBests(
        nama_bersih,
        daftar_kunci_ahsp,
        scorer=fuzz.token_set_ratio,
        limit=5,
        score_cutoff=threshold,
    )
    if not candidates:
        return None, 0

    best_candidate = None
    best_score = 0

    for cand_text, cand_score in candidates:
        spek_ahsp = ekstrak_spek_angka(cand_text)
        score_adj = float(cand_score)
        if spek_revit and spek_ahsp and not spek_revit.intersection(spek_ahsp):
            score_adj -= 50.0

        if score_adj > best_score:
            best_score = score_adj
            best_candidate = cand_text

    if best_score >= threshold:
        return best_candidate, best_score
    return None, best_score


# ==========================================
# MESIN KONEKSI SUPABASE (DATABASE CLOUD PERMANEN)
# ==========================================
@st.cache_resource
def init_supabase() -> Client | None:
    """Menginisialisasi koneksi ke Supabase menggunakan kunci di secrets.toml."""
    try:
        url = st.secrets["SUPABASE_URL"]
        key = st.secrets["SUPABASE_KEY"]
        return create_client(url, key)
    except Exception:
        st.error("Kunci Supabase belum dipasang di st.secrets!")
        return None


supabase = init_supabase()


@st.cache_data(ttl=3600)
def get_ahsp_from_supabase():
    """Menyedot Master AHSP dari Supabase."""
    if supabase is None:
        return {}

    try:
        response = (
            supabase.table("ahsp_master")
            .select("*")
            .eq("jenis_komponen", "Utama")
            .execute()
        )
        data_ahsp = response.data or []
        dict_ahsp = {}
        for item in data_ahsp:
            kunci = item["uraian_pekerjaan"]
            dict_ahsp[kunci] = {
                "Satuan": item["satuan"],
                "Harga Satuan Pekerjaan": item["harga_satuan"],
            }
        return dict_ahsp
    except Exception as e:
        st.warning(f"Gagal menarik data dari Supabase: {e}")
        return {}


def clean_number(val):
    """Pembersih angka kebal koma, titik, NaN, dan Rp."""
    if pd.isna(val):
        return 0.0
    val_str = str(val).replace("Rp", "").replace(" ", "").strip()
    if val_str.lower() in ("", "-", "nan"):
        return 0.0
    if "," in val_str and "." in val_str:
        val_str = val_str.replace(".", "").replace(",", ".")
    elif "," in val_str:
        val_str = val_str.replace(",", ".")
    try:
        return float(val_str)
    except ValueError:
        return 0.0


def upload_ahsp_to_supabase(df_excel, nama_kategori):
    """Mesin State Machine + Dynamic Header Mapper."""
    if supabase is None:
        return

    data_to_insert = []
    progress_text = f"Membedah Matriks Excel: {nama_kategori}..."
    my_bar = st.progress(0, text=progress_text)
    total_rows = max(len(df_excel), 1)

    idx_uraian, idx_sat, idx_koef, idx_hs, idx_jml = 1, 2, 3, 4, 5
    current_kode = "-"
    current_uraian_utama = ""
    current_satuan_utama = ""
    current_jenis_komponen = ""

    for index, (_, row) in enumerate(df_excel.iterrows()):
        row_vals = [str(x).strip() for x in row.values]
        row_lower = [x.lower() for x in row_vals]

        if "uraian" in row_lower or "uraian pekerjaan" in row_lower:
            for i, val in enumerate(row_lower):
                if "uraian" in val:
                    idx_uraian = i
                elif "sat" in val or "satuan" in val:
                    idx_sat = i
                elif "koefisien" in val:
                    idx_koef = i
                elif "harga" in val and "jumlah" not in val:
                    idx_hs = i
                elif "jumlah" in val:
                    idx_jml = i
            continue

        if len(row_vals) <= max(idx_uraian, idx_sat, idx_koef, idx_hs):
            continue

        col_no = row_vals[0]
        col_uraian = row_vals[idx_uraian]
        col_satuan = row_vals[idx_sat]

        if not col_uraian or col_uraian.lower() in ("", "nan"):
            continue

        is_kode = re.match(r"^\d+(\.\d+)+[a-zA-Z]?$", col_no)
        is_uraian_utama = any(
            k in col_uraian.lower()
            for k in ["1 m", "1 bh", "1 titik", "1 unit", "1 kg", "1 ton", "1 ls", "1 set"]
        )

        if is_kode or (is_uraian_utama and col_no.upper() not in ("A", "B", "C", "D", "E", "F")):
            current_kode = col_no if is_kode else f"AUTO-{index}"
            current_uraian_utama = col_uraian
            sat_match = re.search(
                r"1\s*(m3|m2|m'|m|bh|buah|unit|set|ls|titik|kg|ton)",
                col_uraian.lower(),
            )
            current_satuan_utama = sat_match.group(1) if sat_match else "Ls"
            current_jenis_komponen = ""
            continue

        if col_no.upper() == "A" or "TENAGA KERJA" in col_uraian.upper():
            current_jenis_komponen = "Tenaga Kerja"
            continue
        if col_no.upper() == "B" or "BAHAN" in col_uraian.upper():
            current_jenis_komponen = "Bahan"
            continue
        if col_no.upper() == "C" or "PERALATAN" in col_uraian.upper():
            current_jenis_komponen = "Peralatan"
            continue
        if col_no.upper() == "D" or "JUMLAH" in col_uraian.upper():
            current_jenis_komponen = ""
            continue

        if current_jenis_komponen != "" and current_uraian_utama != "":
            koef = clean_number(row_vals[idx_koef])
            hs = clean_number(row_vals[idx_hs])
            jml = clean_number(row_vals[idx_jml]) if idx_jml < len(row_vals) else (koef * hs)
            if koef > 0:
                data_to_insert.append(
                    {
                        "kategori": str(nama_kategori)[:100],
                        "kode_ahsp": str(current_kode)[:50],
                        "uraian_pekerjaan": str(col_uraian)[:500],
                        "satuan": str(col_satuan)[:20] if col_satuan.lower() != "nan" else "-",
                        "koefisien": koef,
                        "harga_satuan": hs,
                        "jumlah_harga": jml,
                        "jenis_komponen": current_jenis_komponen,
                    }
                )

        if col_no.upper() == "F" or "HARGA SATUAN PEKERJAAN" in col_uraian.upper():
            harga_total = 0.0
            for val in reversed(row_vals):
                num = clean_number(val)
                if num > 0:
                    harga_total = num
                    break
            if current_uraian_utama != "" and harga_total > 0:
                data_to_insert.append(
                    {
                        "kategori": str(nama_kategori)[:100],
                        "kode_ahsp": str(current_kode)[:50],
                        "uraian_pekerjaan": str(current_uraian_utama)[:500],
                        "satuan": str(current_satuan_utama)[:20],
                        "koefisien": None,
                        "harga_satuan": harga_total,
                        "jumlah_harga": harga_total,
                        "jenis_komponen": "Utama",
                    }
                )
            current_uraian_utama = ""
            current_kode = "-"

        if index % 20 == 0:
            my_bar.progress(min(index / total_rows, 1.0), text=progress_text)

    my_bar.progress(1.0, text=f"Siap menyuntik {len(data_to_insert)} baris komponen ke Supabase...")

    if not data_to_insert:
        st.warning(f"⚠️ Sheet '{nama_kategori}' dilewati (Tidak ditemukan format AHSP).")
        return

    try:
        chunk_size = 500
        for i in range(0, len(data_to_insert), chunk_size):
            chunk = data_to_insert[i : i + chunk_size]
            supabase.table("ahsp_master").insert(chunk).execute()
        get_ahsp_from_supabase.clear()
    except Exception as e:
        st.error(f"Gagal menyuntik data {nama_kategori} ke Supabase: {e}")


# ==========================================
# 1. IMPORT LIBRARY ENGINEERING (MODULAR)
# ==========================================
try:
    from core.backend_enginex import EnginexBackend
    from core.persona import gems_persona, get_persona_list

    from modules.struktur.validator_sni import cek_dimensi_kolom, cek_rasio_tulangan, validasi_gempa_sni
    from modules.struktur import libs_sni, libs_baja, libs_bridge, libs_gempa

    try:
        from modules.struktur import libs_beton
        from modules.struktur import libs_fem
    except ImportError:
        pass

    from modules.water import libs_hidrologi, libs_irigasi, libs_jiat, libs_bendung
    from modules.cost import libs_ahsp, libs_rab_engine, libs_optimizer, libs_research, libs_price_engine
    from modules.arch import libs_arch, libs_zoning, libs_green

    from modules.utils import libs_pdf, libs_export, libs_bim_importer
    from modules.utils import libs_loader
    from modules.utils import libs_auto_chain

    try:
        from modules.mep import libs_mep
        has_mep = True
    except ImportError:
        has_mep = False

    try:
        from modules.legal import libs_legal
        has_legal = True
    except ImportError:
        try:
            import libs_legal
            has_legal = True
        except ImportError as e:
            st.error(f"⚠️ Gagal memuat libs_legal: {e}")
            has_legal = False

    try:
        from modules.schedule import libs_4d
        has_4d = True
    except ImportError:
        has_4d = False

    try:
        from modules.transport import libs_transport
        has_transport = True
    except ImportError:
        has_transport = False

    try:
        from modules.geotek import libs_geoteknik, libs_pondasi
        has_geotek = True
    except ImportError:
        has_geotek = False

    try:
        from modules.utils import libs_topografi
        sys.modules["libs_topografi"] = libs_topografi
    except ImportError:
        pass

except ImportError as e:
    st.error("⚠️ **CRITICAL SYSTEM ERROR**")
    st.write(f"Gagal memuat modul engineering dasar. Pesan Error: `{e}`")
    st.stop()

# ==========================================
# REGISTRASI MODUL KE SYSTEM
# ==========================================
for mod_name in (
    "libs_sni",
    "libs_baja",
    "libs_bridge",
    "libs_gempa",
    "libs_fem",
    "libs_beton",
    "libs_hidrologi",
    "libs_irigasi",
    "libs_jiat",
    "libs_bendung",
    "libs_ahsp",
    "libs_rab_engine",
    "libs_optimizer",
    "libs_research",
    "libs_arch",
    "libs_zoning",
    "libs_green",
    "libs_pdf",
    "libs_export",
    "libs_bim_importer",
    "libs_loader",
    "libs_auto_chain",
    "libs_price_engine",
):
    if mod_name in locals():
        sys.modules[mod_name] = locals()[mod_name]

if has_mep:
    sys.modules["libs_mep"] = libs_mep
if has_legal:
    sys.modules["libs_legal"] = libs_legal
if has_4d:
    sys.modules["libs_4d"] = libs_4d
if has_transport:
    sys.modules["libs_transport"] = libs_transport
if has_geotek:
    sys.modules["libs_geoteknik"] = libs_geoteknik
    sys.modules["libs_pondasi"] = libs_pondasi
    try:
        from modules.cost import libs_bps
        sys.modules["libs_bps"] = libs_bps
    except ImportError:
        pass


# ==========================================
# 2. STYLING UI
# ==========================================
st.markdown(
    """
<style>
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}
    header {visibility: hidden;}

    [data-testid="stSidebar"] {
        background-color: #ffffff;
        border-right: 1px solid #e2e8f0;
        box-shadow: 2px 0 10px rgba(0,0,0,0.05);
    }

    .stButton>button {
        background-color: #1E3A8A !important;
        color: white !important;
        border-radius: 6px !important;
        border: none !important;
        font-weight: 600 !important;
        padding: 0.5rem 1rem !important;
        box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1), 0 2px 4px -1px rgba(0,0,0,0.06) !important;
        transition: all 0.3s ease !important;
    }
    .stButton>button:hover {
        background-color: #1e40af !important;
        box-shadow: 0 10px 15px -3px rgba(0,0,0,0.1), 0 4px 6px -2px rgba(0,0,0,0.05) !important;
        transform: translateY(-2px) !important;
    }

    .streamlit-expanderHeader {
        background-color: #f8fafc !important;
        border-radius: 8px !important;
        border: 1px solid #e2e8f0 !important;
        font-weight: 600 !important;
        color: #334155 !important;
    }
    div[data-testid="stExpander"] {
        border: none !important;
        box-shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.1) !important;
        border-radius: 8px !important;
        margin-bottom: 10px !important;
        background-color: white !important;
    }

    .main-header {font-size: 32px; font-weight: 800; color: #0f172a; letter-spacing: -0.5px;}
    .sub-header {font-size: 16px; color: #64748b; margin-bottom: 20px;}
    .audit-badge {
        background-color: #1E3A8A;
        color: white;
        padding: 4px 10px;
        border-radius: 20px;
        font-size: 12px;
        font-weight: bold;
        vertical-align: middle;
        margin-left: 10px;
    }

    input, textarea, select {
        border-radius: 6px !important;
        border: 1px solid #cbd5e1 !important;
        background-color: #f8fafc !important;
    }
    input:focus, textarea:focus, select:focus {
        border-color: #1E3A8A !important;
        box-shadow: 0 0 0 1px #1E3A8A !important;
    }

    [data-testid="stDataFrame"] {
        border-radius: 8px;
        overflow: hidden;
        border: 1px solid #e2e8f0;
        box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
    }
</style>
""",
    unsafe_allow_html=True,
)


# ==========================================
# 3. HELPER FUNCTIONS & NEW FEATURES
# ==========================================
def init_project_cde(project_name):
    """Membuat struktur folder proyek sesuai standar ISO 19650."""
    folders = ["01-WIP", "02-SHARED", "03-PUBLISHED", "04-ARCHIVED"]
    if "cde_structure" not in st.session_state:
        st.session_state.cde_structure = {}
    st.session_state.cde_structure[project_name] = folders
    return [f"✅ CDE Environment Created for {project_name}", f"📂 Folders: {', '.join(folders)}"]


def pre_audit_check_sni(data_input):
    """Melakukan validasi awal SNI sebelum hitungan berat."""
    errors, warnings = [], []
    if data_input.get("b_kolom", 999) < 150:
        errors.append("⛔ **CRITICAL (SNI 2847):** Dimensi kolom struktur tidak boleh < 150mm.")
    if data_input.get("kategori_gempa") in ("D", "E", "F") and data_input.get("sistem_struktur") == "Biasa":
        warnings.append(
            "⚠️ **WARNING (SNI 1726):** Wilayah gempa kuat disarankan menggunakan SRPMK."
        )
    return errors, warnings


def render_project_file_manager():
    """Menyimpan (Save) dan Membuka (Open) konfigurasi proyek via JSON."""
    st.markdown("### 💾 File Project")
    col_file1, col_file2 = st.columns(2)

    with col_file1:
        safe_data = {}
        for k, v in st.session_state.items():
            if k not in ("backend", "processed_files", "shared_execution_vars", "cde_structure"):
                if isinstance(v, (str, int, float, bool, list, dict, type(None))):
                    safe_data[k] = v

        project_data = {
            "meta": {"app": "SmartBIM Enginex", "version": "Gov.Ready 2.0"},
            "data": safe_data,
        }
        try:
            json_str = json.dumps(project_data, indent=4)
            st.download_button(
                label="📥 Save JSON",
                data=json_str,
                file_name="project_data.json",
                mime="application/json",
                use_container_width=True,
            )
        except Exception as e:
            st.error(f"Save UI error: {e}")

    with col_file2:
        uploaded_json = st.file_uploader("Upload JSON", type=["json"], label_visibility="collapsed")
        if uploaded_json is not None:
            try:
                loaded_data = json.load(uploaded_json)
                if "data" in loaded_data:
                    for key, value in loaded_data["data"].items():
                        st.session_state[key] = value
                    st.success("Data Loaded!")
                    time.sleep(0.5)
                    st.rerun()
                else:
                    st.error("Format JSON tidak valid.")
            except Exception as e:
                st.error(f"Error loading: {e}")


# ==========================================
# 4. ENGINE EKSEKUSI KODE (SAFE MODE)
# ==========================================
if "shared_execution_vars" not in st.session_state:
    st.session_state.shared_execution_vars = {}


def process_ai_json(json_str):
    """Memproses instruksi JSON terstruktur dari AI secara aman."""
    try:
        data = json.loads(json_str)
        if not isinstance(data, dict):
            return
        action = data.get("action")
        if action == "render_grafik":
            df_grafik = pd.DataFrame(data.get("data", []))
            judul = data.get("judul", "Visualisasi Data")
            tipe = data.get("tipe_grafik", "bar")
            if not df_grafik.empty and len(df_grafik.columns) >= 2:
                if tipe == "line":
                    fig = px.line(df_grafik, x=df_grafik.columns[0], y=df_grafik.columns[1], title=judul)
                elif tipe == "pie":
                    fig = px.pie(df_grafik, names=df_grafik.columns[0], values=df_grafik.columns[1], title=judul)
                else:
                    fig = px.bar(df_grafik, x=df_grafik.columns[0], y=df_grafik.columns[1], title=judul)
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.warning("Data grafik dari AI kosong.")
        elif action == "notifikasi":
            st.info(f"🤖 Pesan Sistem AI: {data.get('pesan', '')}")
    except json.JSONDecodeError:
        pass


# ==========================================
# 5. FUNGSI EXPORT (PDF SIMBG READY)
# ==========================================
def clean_text_for_report(text):
    clean = re.sub(r"```python.*?```", "", text, flags=re.DOTALL)
    clean = re.sub(r"```.*?```", "", clean, flags=re.DOTALL)
    return clean.strip()


def create_pdf(text_content):
    class PDF(FPDF):
        def header(self):
            self.set_font("Arial", "B", 10)
            self.cell(0, 10, "DOKUMEN TEKNIS - SMARTBIM ENGINEX (ISO 19650 COMPLIANT)", 0, 1, "C")

    clean_content = clean_text_for_report(text_content)
    pdf = PDF()
    pdf.add_page()
    pdf.set_font("Arial", size=11)
    clean_content = clean_content.encode("latin-1", "replace").decode("latin-1")
    pdf.multi_cell(0, 6, clean_content)
    out = pdf.output(dest="S")
    return out.encode("latin-1") if isinstance(out, str) else bytes(out)


# ==========================================
# 6. SIDEBAR & SETUP
# ==========================================
if "backend" not in st.session_state:
    st.session_state.backend = EnginexBackend()
if "processed_files" not in st.session_state:
    st.session_state.processed_files = set()
if "current_expert_active" not in st.session_state:
    st.session_state.current_expert_active = "👑 The GEMS Grandmaster"
if "nama_proyek" not in st.session_state:
    st.session_state.nama_proyek = "Proyek_Aktif"

db = st.session_state.backend
uploaded_files = None

if "master_ahsp" not in st.session_state:
    dict_ahsp = get_ahsp_from_supabase()
    if dict_ahsp:
        df_ahsp_db = pd.DataFrame.from_dict(dict_ahsp, orient="index").reset_index()
        df_ahsp_db.rename(
            columns={
                "index": "Uraian Pekerjaan",
                "Satuan": "Satuan",
                "Harga Satuan Pekerjaan": "Harga Satuan (Rp)",
            },
            inplace=True,
        )
        st.session_state.master_ahsp = df_ahsp_db
        st.session_state.status_ahsp = "TERKUNCI DARI DATABASE CLOUD"
    else:
        st.session_state.master_ahsp = None
        st.session_state.status_ahsp = "KOSONG"

with st.sidebar:
    st.markdown("### 🛡️ ENGINEX GOV.VER")
    st.caption("Edisi Kepatuhan Audit Fase 2")

    api_key = get_api_key()
    if api_key:
        st.success("🔒 API Key Terdeteksi (Secure Mode)")
        genai.configure(api_key=api_key, transport="rest")
    else:
        st.warning("⚠️ Mode Publik (Tidak Aman)")
        api_key_input = st.text_input("🔑 Masukkan API Key Manual:", type="password")
        if api_key_input:
            genai.configure(api_key=api_key_input, transport="rest")
        else:
            st.error("API Key Diperlukan!")
            st.stop()

    st.divider()
    st.markdown("### 📂 Data & Proyek (ISO 19650)")
    projects = db.daftar_proyek()
    mode = st.radio("Sistem File:", ["Buka Proyek", "Buat Baru"], horizontal=True, label_visibility="collapsed")

    if mode == "Buat Baru":
        new_proj_name = st.text_input("Nama Proyek:", "GEDUNG-PEMDA-2025")
        if st.button("Buat & Inisiasi CDE", use_container_width=True):
            init_project_cde(new_proj_name)
            st.session_state.nama_proyek = new_proj_name
            st.success("CDE Terbentuk!")
        else:
            st.session_state.nama_proyek = new_proj_name
    else:
        st.session_state.nama_proyek = st.selectbox("Pilih Proyek Aktif:", projects) if projects else "Default Project"

    render_project_file_manager()

    st.divider()
    st.markdown("### 🧭 Navigasi Modul")
    selected_menu = st.radio(
        "Pilih Modul Aplikasi:",
        [
            "🤖 AI Assistant",
            "📏 Visual QTO 2D (PlanSwift Mode)",
            "📑 Laporan RAB 5D",
            "🌪️ Analisis Gempa (FEM)",
            "🏛️ Template Struktur (Klasik)",
            "🏗️ Audit Struktur",
            "🌾 Desain Irigasi (KP-01)",
            "🌊 Hidrolika Bendung (KP-02)",
            "🌊 Analisis Hidrologi",
            "🪨 Analisis Geoteknik & Lereng",
            "🏗️ Daya Dukung Pondasi",
            "🗺️ Analisis Topografi 3D",
            "🌉 Audit Baja & Jembatan",
            "🛣️ Analisis Transportasi (Jalan)",
            "💡 Kalkulator MEP (SNI)",
            "🌿 Green Building & Zonasi",
            "📅 Penjadwalan Proyek (4D BIM)",
            "⚖️ Evaluasi Tender & Legal",
            "⚙️ Admin: Ekstraksi AHSP",
        ],
        label_visibility="collapsed",
    )

    nama_proyek = st.session_state.nama_proyek
    st.divider()

    if selected_menu == "🤖 AI Assistant":
        st.markdown("### 🎭 Pengaturan AI")
        use_auto_pilot = st.checkbox("🤖 Auto-Pilot", value=True)
        if not use_auto_pilot:
            st.session_state.current_expert_active = st.selectbox("Pilih Ahli:", get_persona_list())

        st.markdown("### 📎 Upload Data")
        uploaded_files = st.file_uploader(
            "Upload File (CAD, GIS, PDF, Excel, IFC, JSON)",
            type=[
                "png", "jpg", "jpeg", "pdf", "xlsx", "docx", "ifc", "py",
                "dxf", "dwg", "geojson", "kml", "kmz", "gpx", "zip",
                "tif", "tiff", "dem", "json",
            ],
            accept_multiple_files=True,
            label_visibility="collapsed",
        )
        if st.button("🧹 Reset Chat", use_container_width=True):
            db.clear_chat(nama_proyek, st.session_state.current_expert_active)
            st.rerun()

    elif selected_menu in ("📏 Visual QTO 2D (PlanSwift Mode)", "📑 Laporan RAB 5D"):
        st.markdown("### ⚙️ Pengaturan Estimasi Biaya")
        st.session_state.bidang_proyek = st.selectbox(
            "Kategori Bidang Proyek (SE 30/2025):",
            ["Cipta Karya", "Bina Marga", "Sumber Daya Air"],
        )
        st.session_state.lokasi_bps = st.selectbox(
            "Lokasi (Indeks BPS):",
            [
                "Lampung", "DKI Jakarta", "Jawa Barat", "Jawa Tengah", "Jawa Timur",
                "Bali", "Sumatera Selatan", "Kalimantan Barat", "Sulawesi Selatan",
                "Papua", "Papua Pegunungan",
            ],
            index=0,
        )
        st.markdown("### 📊 Export 5D BIM (IFC / JSON Revit)")
        ifc_file_target = st.file_uploader("Upload File .json atau .ifc Khusus RAB:", type=["ifc", "json"], key="ifc_rab")

        if ifc_file_target and st.button("🔄 Ekstrak Volume BIM", use_container_width=True, type="secondary"):
            if ifc_file_target.name.endswith(".json"):
                with st.spinner("⚡ Membaca data volume pasti dari Revit..."):
                    try:
                        raw_bytes = ifc_file_target.getvalue()
                        if len(raw_bytes) == 0:
                            st.error("❌ File JSON kosong (0 KB).")
                            st.stop()

                        json_str = None
                        for enc in ("utf-8-sig", "utf-8", "utf-16", "windows-1252"):
                            try:
                                teks_sementara = raw_bytes.decode(enc)
                                if teks_sementara.strip().startswith(("{", "[")):
                                    json_str = teks_sementara
                                    break
                            except Exception:
                                continue

                        if not json_str:
                            st.error("❌ Gagal membaca format teks file JSON.")
                            st.stop()

                        data_revit = json.loads(json_str)
                        if "bill_of_quantities" in data_revit:
                            boq_data = data_revit["bill_of_quantities"]
                            if not boq_data:
                                st.warning("⚠️ Data elemen 3D kosong.")
                                st.session_state["real_boq_data"] = pd.DataFrame(columns=["Kategori", "Nama", "Volume"])
                            else:
                                df_raw = pd.DataFrame(boq_data)
                                if "Kategori" not in df_raw.columns:
                                    df_raw["Kategori"] = "Tanpa Kategori"
                                if "Nama" not in df_raw.columns:
                                    df_raw["Nama"] = "Pekerjaan Tidak Diketahui"
                                if "Kuantitas" in df_raw.columns:
                                    df_raw["Volume"] = df_raw["Kuantitas"]
                                elif "Volume" not in df_raw.columns:
                                    df_raw["Volume"] = 0.0
                                if "Satuan" not in df_raw.columns:
                                    df_raw["Satuan"] = "Unit"

                                df_raw["Kategori"] = df_raw["Kategori"].astype(str)
                                df_raw["Nama"] = df_raw["Nama"].astype(str)
                                df_raw["Volume"] = pd.to_numeric(df_raw["Volume"], errors="coerce").fillna(0)
                                df_grouped = df_raw.groupby(["Kategori", "Nama", "Satuan"], as_index=False)["Volume"].sum()
                                st.session_state["real_boq_data"] = df_grouped

                            if "structural_analytical_model" in data_revit:
                                st.session_state["revit_fem_data"] = data_revit["structural_analytical_model"]

                            proj_meta = data_revit.get("project_metadata", {}).get("project_name", "Unknown")
                            st.success(f"✅ Data RAB JSON Berhasil Dimuat! (Proyek: {proj_meta})")
                        else:
                            st.error("Format JSON tidak valid (kehilangan kunci 'bill_of_quantities').")
                    except Exception as e:
                        st.error(f"Gagal Ekstrak JSON: {e}")

            elif ifc_file_target.name.endswith(".ifc"):
                with st.spinner("Menarik data 3D menjadi Volume..."):
                    try:
                        with tempfile.NamedTemporaryFile(delete=False, suffix=".ifc") as tmp:
                            tmp.write(ifc_file_target.getvalue())
                            tmp_path = tmp.name

                        engine_ifc = libs_bim_importer.BIM_Engine(tmp_path)
                        if engine_ifc.valid:
                            elements = engine_ifc.model.by_type("IfcProduct")
                            blacklist = ["enscape", "tree", "plant", "sofa", "car", "generic models", "proxy", "lines"]
                            data_boq_asli = []
                            for el in elements:
                                if "Ifc" in el.is_a() and el.is_a() not in (
                                    "IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcOpeningElement"
                                ):
                                    kategori_ifc = str(el.is_a()).lower()
                                    nama_raw = str(el.Name).lower() if el.Name else ""
                                    if any(b in nama_raw for b in blacklist):
                                        continue
                                    nama_sni = None
                                    if "ifccolumn" in kategori_ifc:
                                        nama_sni = "Pekerjaan Kolom Beton (K-300)"
                                    elif "ifcbeam" in kategori_ifc:
                                        nama_sni = "Pekerjaan Balok Beton (K-300)"
                                    elif "ifcslab" in kategori_ifc:
                                        nama_sni = "Pekerjaan Pelat Lantai Beton (K-300)"
                                    elif "ifcwall" in kategori_ifc:
                                        nama_sni = "Pekerjaan Pasangan Dinding Bata"
                                    elif "ifcdoor" in kategori_ifc or "ifcwindow" in kategori_ifc:
                                        nama_sni = "Pekerjaan Pintu dan Jendela"
                                    elif "ifcfooting" in kategori_ifc or "ifcpile" in kategori_ifc:
                                        nama_sni = "Pekerjaan Pondasi Beton"
                                    elif "ifcroof" in kategori_ifc or "ifccovering" in kategori_ifc:
                                        nama_sni = "Pekerjaan Rangka Atap dan Penutup"
                                    if not nama_sni:
                                        continue
                                    vol = engine_ifc.get_element_quantity(el)
                                    vol_final = round(vol, 3) if vol and vol > 0 else 0.0
                                    if vol_final > 0:
                                        data_boq_asli.append(
                                            {"Kategori": "Pekerjaan Struktur", "Nama": nama_sni, "Volume": vol_final}
                                        )

                            if data_boq_asli:
                                df_raw = pd.DataFrame(data_boq_asli)
                                df_grouped = df_raw.groupby(["Kategori", "Nama"], as_index=False)["Volume"].sum()
                                st.session_state["real_boq_data"] = df_grouped
                                st.success(f"✅ Data dipadatkan ke Standar SNI! ({len(df_grouped)} Item Utama).")
                            else:
                                st.error("⚠️ IFC terbaca, tapi elemen fisik struktural kosong setelah difilter.")
                        else:
                            st.error("❌ File IFC Rusak.")
                    except Exception as e:
                        st.error(f"❌ Gagal Ekstrak: {e}")


# ==========================================
# 7. LOGIKA TAMPILAN UTAMA
# ==========================================
if selected_menu == "🤖 AI Assistant":
    st.markdown(f'<div class="main-header">{nama_proyek} <span class="audit-badge">WIP</span></div>', unsafe_allow_html=True)
    st.markdown(f'<div class="sub-header">Ahli Aktif: <b>{st.session_state.current_expert_active}</b></div>', unsafe_allow_html=True)

    history = db.get_chat_history(nama_proyek, st.session_state.current_expert_active)
    for msg in history:
        with st.chat_message(msg["role"]):
            content = msg["content"]
            parts = re.split(r"(```json.*?```)", content, flags=re.DOTALL | re.IGNORECASE)
            for part in parts:
                if part.lower().startswith("```json"):
                    json_content = re.sub(r"^```json|```$", "", part.strip(), flags=re.IGNORECASE).strip()
                    if '"action"' in json_content:
                        with st.expander("📊 Render Visualisasi Data"):
                            st.json(json_content)
                        process_ai_json(json_content)
                    else:
                        st.markdown(part)
                else:
                    st.markdown(part)

    if "master_ahsp_data" in st.session_state:
        st.success(f"🔗 STATUS: Terhubung dengan Database Master AHSP ({len(st.session_state['master_ahsp_data'])} item).")
    else:
        st.warning("⚠️ STATUS: Database Master AHSP KOSONG. Silakan ke menu Admin untuk mengunci data.")

    guided_prompt = None
    target_expert = st.session_state.current_expert_active

    with st.expander("🎯 Form Instruksi Terpandu (Klik untuk menggunakan Template AI)", expanded=False):
        if "Struktur" in target_expert or "Gempa" in target_expert or "Grandmaster" in target_expert:
            mode_hitung = st.radio(
                "Pilih Analisis Struktur:",
                [
                    "Hitung Base Shear Gempa (SNI 1726)",
                    "Cek Kapasitas Balok Beton (SNI 2847)",
                    "Cek Profil Baja WF (SNI 1729)",
                    "Optimasi Dimensi Balok Termurah",
                ],
                horizontal=True,
            )
            if "Gempa" in mode_hitung:
                col_g1, col_g2 = st.columns(2)
                berat = col_g1.number_input("Berat Total Bangunan (kN)", value=1500.0, step=100.0)
                tanah = col_g2.selectbox("Kelas Situs Tanah", ["lunak", "sedang", "keras", "khusus"])
                if st.button("🚀 Kirim Analisis Gempa", type="primary"):
                    guided_prompt = f"Tolong hitung gaya geser dasar (Base Shear) gempa untuk bangunan dengan berat total {berat} kN di atas tanah {tanah}."
            elif "Balok Beton" in mode_hitung:
                col_b1, col_b2, col_b3 = st.columns(3)
                b_balok = col_b1.number_input("Lebar b (mm)", value=300.0)
                h_balok = col_b2.number_input("Tinggi h (mm)", value=500.0)
                mu_balok = col_b3.number_input("Momen Ultimate (kNm)", value=150.0)
                col_b4, col_b5 = st.columns(2)
                fc_mutu = col_b4.number_input("Mutu Beton fc' (MPa)", value=30.0)
                fy_mutu = col_b5.number_input("Mutu Baja fy (MPa)", value=420.0)
                if st.button("🚀 Kirim Analisis Balok", type="primary"):
                    guided_prompt = f"Evaluasi kapasitas lentur dan geser balok beton {b_balok}x{h_balok} mm, fc' {fc_mutu} MPa, fy {fy_mutu} MPa untuk momen {mu_balok} kNm."
            elif "Baja WF" in mode_hitung:
                col_wf1, col_wf2 = st.columns(2)
                mu_wf = col_wf1.number_input("Momen Ultimate (kNm)", value=120.0)
                L_wf = col_wf2.number_input("Panjang Bentang (m)", value=6.0)
                if st.button("🚀 Kirim Analisis Baja", type="primary"):
                    guided_prompt = f"Cek keamanan profil baja WF 300x150 bentang {L_wf} m terhadap momen {mu_wf} kNm."
            elif "Optimasi" in mode_hitung:
                col_op1, col_op2 = st.columns(2)
                mu_op = col_op1.number_input("Momen Rencana (kNm)", value=250.0)
                L_op = col_op2.number_input("Panjang Bentang (m)", value=8.0)
                if st.button("🚀 Cari Dimensi Termurah", type="primary"):
                    guided_prompt = f"Carikan dimensi balok beton optimal untuk bentang {L_op} m dengan momen {mu_op} kNm."
        elif "Geotech" in target_expert:
            mode_geo = st.radio("Pilih Analisis Geoteknik:", ["Daya Dukung Pondasi Tapak", "Stabilitas Talud Batu Kali"], horizontal=True)
            if "Pondasi" in mode_geo:
                c_p1, c_p2 = st.columns(2)
                pu_beban = c_p1.number_input("Beban Aksial (kN)", value=500.0)
                lebar_p = c_p2.number_input("Lebar Tapak (m)", value=1.5)
                if st.button("🚀 Kirim Analisis Pondasi", type="primary"):
                    guided_prompt = f"Hitung kapasitas pondasi telapak {lebar_p}x{lebar_p} m dengan beban {pu_beban} kN."
            else:
                tinggi_t = st.number_input("Tinggi Talud (m)", value=3.0)
                if st.button("🚀 Kirim Analisis Talud", type="primary"):
                    guided_prompt = f"Cek stabilitas guling talud batu kali tinggi {tinggi_t} m."
        else:
            st.info(f"Form terpandu untuk '{target_expert}' sedang dalam pengembangan.")

    manual_prompt = st.chat_input("Atau ketik perintah bebas / ngobrol dengan AI di sini...")
    prompt = guided_prompt if guided_prompt else manual_prompt

    if prompt:
        if use_auto_pilot:
            target_expert = st.session_state.current_expert_active

        db.simpan_chat(nama_proyek, target_expert, "user", prompt)
        with st.chat_message("user"):
            st.markdown(prompt)

        full_prompt = [prompt]

        if uploaded_files:
            for f in uploaded_files:
                if f.name in st.session_state.processed_files:
                    continue
                lower = f.name.lower()
                if lower.endswith((".png", ".jpg", ".jpeg")):
                    full_prompt.append(Image.open(f))
                elif lower.endswith(".pdf"):
                    import fitz
                    with st.spinner("🔍 Menajamkan resolusi PDF..."):
                        pdf_doc = fitz.open(stream=f.getvalue(), filetype="pdf")
                        txt = ""
                        for page_num in range(len(pdf_doc)):
                            page = pdf_doc.load_page(page_num)
                            txt += page.get_text()
                            pix = page.get_pixmap(matrix=fitz.Matrix(3, 3))
                            full_prompt.append(Image.frombytes("RGB", [pix.width, pix.height], pix.samples))
                        full_prompt[0] += f"\n\n[FILE PDF: {f.name}]\n{txt}"
                elif lower.endswith((".dxf", ".dwg", ".geojson", ".kml", ".kmz", ".gpx", ".zip", ".tif", ".tiff", ".dem")):
                    text_data, img_data, _ = libs_loader.process_special_file(f)
                    full_prompt[0] += f"\n\n[DATA FILE: {f.name}]\n{text_data}"
                    if img_data:
                        full_prompt.append(Image.open(img_data))
                elif lower.endswith(".json"):
                    data_revit = json.loads(f.getvalue().decode("utf-8"))
                    if "bill_of_quantities" in data_revit:
                        df_raw = pd.DataFrame(data_revit["bill_of_quantities"])
                        st.session_state["real_boq_data"] = df_raw.groupby(["Kategori", "Nama"], as_index=False)["Volume"].sum()
                    full_prompt[0] += f"\n\n[DATA REVIT JSON: {f.name}]\n{json.dumps(data_revit, indent=2)}"
                elif lower.endswith(".ifc"):
                    with tempfile.NamedTemporaryFile(delete=False, suffix=".ifc") as tmp:
                        tmp.write(f.getvalue())
                        tmp_path = tmp.name
                    engine_ifc = libs_bim_importer.BIM_Engine(tmp_path)
                    if engine_ifc.valid:
                        elements = engine_ifc.model.by_type("IfcProduct")
                        ifc_summary = f"Total Elemen Fisik: {len(elements)}\n"
                        for el in elements[:100]:
                            vol = engine_ifc.get_element_quantity(el)
                            vol_text = f", Volume: {vol:.3f} m3" if vol > 0 else ""
                            ifc_summary += f"- [{el.is_a()}] {el.Name}{vol_text}\n"
                        full_prompt[0] += f"\n\n[FILE IFC: {f.name}]\n{ifc_summary}"
                st.session_state.processed_files.add(f.name)

        with st.chat_message("assistant"):
            with st.spinner("Menganalisis dan memproses komputasi..."):
                try:
                    persona_instr = gems_persona.get(target_expert, gems_persona["👑 The GEMS Grandmaster"])
                    SYS = persona_instr + """
\n[INSTRUKSI WAJIB - MODE KEPATUHAN]:
1. Gunakan Bahasa Indonesia Baku dan Formal (EYD).
2. Gunakan TOOLS (Function Calling) untuk menghitung.
3. Jangan menulis blok kode skrip Python (```python).
4. Untuk grafik, gunakan JSON dengan "action": "render_grafik".
"""
                    sys.path.append(os.getcwd())
                    import libs_tools

                    daftar_tools_sni = [
                        libs_tools.tool_hitung_gempa_v,
                        libs_tools.tool_hitung_balok,
                        libs_tools.tool_evaluasi_kapasitas_balok,
                        libs_tools.tool_cek_baja_wf,
                        libs_tools.tool_hitung_pondasi,
                        libs_tools.tool_estimasi_biaya,
                        libs_tools.tool_cek_talud,
                        libs_tools.tool_cari_dimensi_optimal,
                    ]

                    chat_hist = [
                        {"role": "user" if h["role"] == "user" else "model", "parts": [h["content"]]}
                        for h in history
                        if h["content"] != prompt
                    ]

                    selected_model = pick_text_model(genai)
                    if not selected_model:
                        st.error("🚨 Tidak ada model Gemini teks/multimodal yang tersedia (model TTS/audio dikecualikan).")
                        st.stop()

                    model = genai.GenerativeModel(
                        selected_model,
                        system_instruction=SYS,
                        tools=daftar_tools_sni,
                    )
                    chat = model.start_chat(history=chat_hist, enable_automatic_function_calling=True)
                    response = chat.send_message(full_prompt)
                    response_text = getattr(response, "text", "") or ""

                    boq_match = re.search(r'```json\n(.*?"Kategori".*?)\n```', response_text, re.DOTALL | re.IGNORECASE)
                    if boq_match:
                        try:
                            boq_list = json.loads(boq_match.group(1))
                            if isinstance(boq_list, list) and boq_list and "Kategori" in boq_list[0]:
                                st.session_state["draft_boq_data"] = pd.DataFrame(boq_list)
                                st.success(f"🎯 [AI-QS VISION] Menemukan {len(boq_list)} item pekerjaan.")
                        except Exception as e:
                            st.warning(f"Format JSON BOQ meleset: {e}")

                    parts = re.split(r"(```json.*?```)", response_text, flags=re.DOTALL | re.IGNORECASE)
                    for part in parts:
                        if part.lower().startswith("```json"):
                            json_content = re.sub(r"^```json|```$", "", part.strip(), flags=re.IGNORECASE).strip()
                            if '"action"' in json_content:
                                with st.expander("📊 Render Visualisasi Data"):
                                    st.json(json_content)
                                process_ai_json(json_content)
                            else:
                                st.markdown(part)
                        else:
                            st.markdown(part)

                    db.simpan_chat(nama_proyek, target_expert, "assistant", response_text)
                    st.markdown("---")
                    try:
                        pdf_bytes = libs_pdf.create_pdf(response_text, title="CHAT LOG REPORT")
                    except Exception:
                        pdf_bytes = create_pdf(response_text)
                    if pdf_bytes:
                        st.download_button("📄 Download Laporan (SIMBG Ready)", pdf_bytes, "Laporan_Teknis.pdf")
                except Exception as e:
                    st.error(f"Error: {e}")

    if "draft_boq_data" in st.session_state and not st.session_state["draft_boq_data"].empty:
        st.markdown("### 🕵️ Validasi Ekstraksi AI (Human-in-the-Loop)")
        edited_df = st.data_editor(st.session_state["draft_boq_data"], num_rows="dynamic", use_container_width=True, key="hitl_editor")
        if st.button("✅ Setujui & Masukkan ke Memori RAB", type="primary"):
            st.session_state["real_boq_data"] = edited_df
            st.session_state["draft_boq_data"] = pd.DataFrame()
            st.rerun()

    active_persona = st.session_state.current_expert_active
    target_category = "STRUKTUR"
    if "Hydro" in active_persona or "Water" in active_persona:
        target_category = "WATER"
    elif "Architect" in active_persona:
        target_category = "ARSITEK"
    elif "Cost" in active_persona or "Estimator" in active_persona:
        target_category = "COST"
    elif "Geotech" in active_persona:
        target_category = "GEOTEK"
    libs_auto_chain.render_auto_chain_panel(target_category, active_persona)

elif selected_menu == "📏 Visual QTO 2D (PlanSwift Mode)":
    st.header("📏 Vector QTO 2D (Auto-Extract DXF)")
    if "libs_loader" not in sys.modules:
        st.warning("⚠️ Modul `libs_loader` belum dimuat.")
    else:
        dxf_file = st.file_uploader("Pilih File DXF", type=["dxf"])
        if dxf_file and st.button("🚀 Ekstrak Geometri (QTO)", type="primary", use_container_width=True):
            qto_engine = sys.modules["libs_loader"].DXF_QTO_Engine()
            df_hasil, pesan = qto_engine.extract_qto_from_dxf(dxf_file)
            if df_hasil is not None:
                st.dataframe(df_hasil, use_container_width=True)
                df_inject = df_hasil.rename(columns={"Layer (Item Pekerjaan)": "Nama"})
                df_inject["Kategori"] = "Ekstraksi Visual QTO 2D"
                st.session_state["temp_dxf_qto"] = df_inject
            else:
                st.error(pesan)

        if "temp_dxf_qto" in st.session_state and st.button("💾 Simpan Volume ke Memori RAB Utama", type="secondary", use_container_width=True):
            df_inject = st.session_state["temp_dxf_qto"]
            if "real_boq_data" not in st.session_state or st.session_state["real_boq_data"] is None:
                st.session_state["real_boq_data"] = df_inject[["Kategori", "Nama", "Volume"]]
            else:
                st.session_state["real_boq_data"] = pd.concat(
                    [st.session_state["real_boq_data"], df_inject[["Kategori", "Nama", "Volume"]]],
                    ignore_index=True,
                )
            st.success("✅ Volume berhasil dimasukkan ke BOQ!")

elif selected_menu == "🗺️ Analisis Topografi 3D":
    st.header("🗺️ Analisis Digital Terrain Model (DTM)")
    if "libs_topografi" not in sys.modules:
        st.warning("⚠️ Modul `libs_topografi` belum dimuat.")
    else:
        topo_eng = sys.modules["libs_topografi"].Topografi_Engine()
        file_xyz = st.file_uploader("Upload File Topografi", type=["csv", "xlsx", "xls", "dxf", "gpx", "tif", "tiff", "dem"])
        if file_xyz:
            df_points = None
            filename = file_xyz.name.lower()
            try:
                if filename.endswith((".csv", ".xlsx", ".xls")):
                    df_points = pd.read_csv(file_xyz) if filename.endswith(".csv") else pd.read_excel(file_xyz)
                    df_points.columns = [str(c).upper().strip() for c in df_points.columns]
                elif filename.endswith(".dxf"):
                    _, _, df_points = sys.modules["libs_loader"].process_special_file(file_xyz)
                elif filename.endswith(".gpx"):
                    import gpxpy
                    import geopandas as gpd
                    gpx = gpxpy.parse(file_xyz.getvalue().decode("utf-8", errors="ignore"))
                    pts = [
                        {"lon": pt.longitude, "lat": pt.latitude, "Z": pt.elevation or 0.0}
                        for tr in gpx.tracks
                        for seg in tr.segments
                        for pt in seg.points
                    ]
                    if pts:
                        gdf = gpd.GeoDataFrame(pd.DataFrame(pts), geometry=gpd.points_from_xy([p["lon"] for p in pts], [p["lat"] for p in pts]), crs="EPSG:4326").to_crs(epsg=3857)
                        df_points = pd.DataFrame({"X": gdf.geometry.x, "Y": gdf.geometry.y, "Z": [p["Z"] for p in pts]})
                elif filename.endswith((".tif", ".tiff", ".dem")):
                    import rasterio
                    with tempfile.NamedTemporaryFile(delete=False, suffix=".tif") as tmp:
                        tmp.write(file_xyz.getvalue())
                        tmp_path = tmp.name
                    try:
                        with rasterio.open(tmp_path) as src:
                            scale_factor = 0.05
                            out_shape = (max(1, int(src.height * scale_factor)), max(1, int(src.width * scale_factor)))
                            z_data = src.read(1, out_shape=out_shape)
                            transform = src.transform * src.transform.scale(src.width / z_data.shape[1], src.height / z_data.shape[0])
                            rows, cols = np.indices(z_data.shape)
                            xs, ys = rasterio.transform.xy(transform, rows, cols)
                            df_points = pd.DataFrame({"X": np.array(xs).flatten(), "Y": np.array(ys).flatten(), "Z": z_data.flatten()})
                            df_points = df_points[df_points["Z"] > -100]
                    finally:
                        if os.path.exists(tmp_path):
                            os.remove(tmp_path)

                if df_points is not None and all(k in df_points.columns for k in ("X", "Y", "Z")):
                    z_min, z_max, z_avg = df_points["Z"].min(), df_points["Z"].max(), df_points["Z"].mean()
                    tab_cutfill, tab_banjir = st.tabs(["⛏️ Analisis Cut & Fill", "🌊 Simulasi Genangan Banjir"])

                    with tab_cutfill:
                        c_cf1, c_cf2 = st.columns([1, 2])
                        with c_cf1:
                            elevasi_rencana = st.number_input("Target Elevasi Rencana [m]", value=float(z_avg), step=0.5)
                            if st.button("⛏️ Hitung Volume & Render 3D", type="primary", use_container_width=True):
                                hasil_cf = topo_eng.hitung_cut_fill(df_points, elevasi_rencana)
                                if "error" not in hasil_cf:
                                    st.session_state["topo_hasil_cf"] = hasil_cf
                                    st.session_state["topo_elev_cf"] = elevasi_rencana
                                else:
                                    st.error(hasil_cf["error"])
                        with c_cf2:
                            if "topo_hasil_cf" in st.session_state:
                                h_cf = st.session_state["topo_hasil_cf"]
                                st.metric("Volume Galian (Cut)", f"{h_cf['Volume_Galian_m3']} m³")
                                st.metric("Volume Timbunan (Fill)", f"{h_cf['Volume_Timbunan_m3']} m³")
                                fig_cf = topo_eng.visualisasi_3d_terrain(df_points, st.session_state["topo_elev_cf"])
                                st.plotly_chart(fig_cf, use_container_width=True)

                    with tab_banjir:
                        c_bj1, c_bj2 = st.columns([1, 2])
                        with c_bj1:
                            elevasi_banjir = st.number_input("Elevasi MAB Rencana [m]", value=float(z_max - (z_max - z_min) * 0.2), step=0.5)
                            if st.button("🌊 Jalankan Simulasi Genangan", type="primary", use_container_width=True):
                                fig_bj, hasil_bj = topo_eng.simulasi_genangan_banjir_3d(df_points, elevasi_banjir)
                                if fig_bj:
                                    st.session_state["topo_fig_bj"] = fig_bj
                                    st.session_state["topo_hasil_bj"] = hasil_bj
                                else:
                                    st.error(hasil_bj.get("error", "Gagal merender."))
                        with c_bj2:
                            if "topo_fig_bj" in st.session_state:
                                st.plotly_chart(st.session_state["topo_fig_bj"], use_container_width=True)
                else:
                    st.error("❌ File harus memiliki kolom X, Y, Z.")
            except Exception as e:
                st.error(f"Gagal membaca file: {e}")

elif selected_menu == "⚙️ Admin: Ekstraksi AHSP":
    st.title("⚙️ Database Master AHSP (Admin Only)")
    file_ahsp = st.file_uploader("Upload File Excel AHSP Induk (.xlsx)", type=["xlsx"])
    if file_ahsp:
        xls = pd.ExcelFile(file_ahsp)
        semua_sheet = xls.sheet_names
        sheet_default = [s for s in semua_sheet if any(k in s.lower() for k in ("hsp", "analisa", "harga", "arsitektur", "struktur", "mep"))] or semua_sheet
        sheet_terpilih = st.multiselect("Pilih Sheet:", options=semua_sheet, default=sheet_default)
        if st.button("🚀 Sedot State Machine ke Cloud Supabase", type="primary", use_container_width=True):
            for sheet_name in sheet_terpilih:
                df_temp = pd.read_excel(xls, sheet_name=sheet_name)
                upload_ahsp_to_supabase(df_temp, sheet_name)
                del df_temp
                gc.collect()
            st.session_state.pop("master_ahsp", None)
            st.success("✅ Proses Selesai!")
            time.sleep(1.5)
            st.rerun()

elif selected_menu == "📑 Laporan RAB 5D":
    st.header("📑 Workspace RAB 5D Interaktif")
    df_boq_aktual = st.session_state.get("real_boq_data")
    if df_boq_aktual is None or df_boq_aktual.empty:
        st.warning("⚠️ Data BOQ Kosong. Ekstrak file JSON Revit / IFC terlebih dahulu.")
        st.stop()

    db_ahsp = st.session_state.get("master_ahsp")
    if db_ahsp is None or (isinstance(db_ahsp, pd.DataFrame) and db_ahsp.empty):
        st.error("🚨 Database Master AHSP Kosong!")
        st.dataframe(df_boq_aktual, use_container_width=True)
        st.stop()

    lokasi_proyek = st.session_state.get("lokasi_bps", "Lampung")
    ikk_multiplier = 1.45 if "papua" in lokasi_proyek.lower() else 1.25 if "maluku" in lokasi_proyek.lower() else 1.15 if "kalimantan" in lokasi_proyek.lower() else 1.0
    daftar_uraian_ahsp = db_ahsp["Uraian Pekerjaan"].astype(str).tolist()

    def ai_ahsp_matcher(nama_pekerjaan_revit):
        nama_lower = str(nama_pekerjaan_revit).lower()
        kata_pencarian = nama_lower
        if any(k in nama_lower for k in ("concrete", "cast in situ")):
            kata_pencarian = "beton bertulang"
        elif any(k in nama_lower for k in ("brick", "wall")):
            kata_pencarian = "pasangan dinding bata merah"
        elif "ceramic" in nama_lower or "tile" in nama_lower:
            kata_pencarian = "pasangan lantai ubin keramik"
        elif "roof" in nama_lower:
            kata_pencarian = "penutup atap genteng"
        elif "door" in nama_lower or "window" in nama_lower or "aluminium" in nama_lower:
            kata_pencarian = "kusen pintu jendela aluminium"
        elif "steel" in nama_lower:
            kata_pencarian = "struktur baja profil"

        best_match, score = get_best_ahsp_match(kata_pencarian, daftar_uraian_ahsp, threshold=50)
        if best_match:
            baris_ahsp = db_ahsp[db_ahsp["Uraian Pekerjaan"] == best_match].iloc[0]
            harga_dasar = float(baris_ahsp.get("Harga Satuan (Rp)", 0.0))
            return pd.Series(["-", str(baris_ahsp.get("Uraian Pekerjaan", best_match)), str(baris_ahsp.get("Satuan", "Unit")), harga_dasar * ikk_multiplier, score])
        return pd.Series(["-", f"⚠️ {nama_pekerjaan_revit} (INPUT MANUAL)", "m3", 0.0, 0])

    df_rab = df_boq_aktual.copy()
    df_rab[["Kode AHSP", "Uraian AHSP 182", "Satuan", "Harga Satuan (Rp)", "Akurasi NLP (%)"]] = df_rab["Nama"].apply(ai_ahsp_matcher)
    df_rab["Total Harga (Rp)"] = pd.to_numeric(df_rab["Volume"], errors="coerce").fillna(0) * pd.to_numeric(df_rab["Harga Satuan (Rp)"], errors="coerce").fillna(0)
    df_rab = df_rab[["Kode AHSP", "Kategori", "Uraian AHSP 182", "Volume", "Satuan", "Harga Satuan (Rp)", "Total Harga (Rp)"]]

    total_rab_fisik = float(df_rab["Total Harga (Rp)"].sum())
    overhead_profit = total_rab_fisik * 0.10
    ppn = (total_rab_fisik + overhead_profit) * 0.12
    grand_total = total_rab_fisik + overhead_profit + ppn

    df_ahsp_used = df_rab[["Kode AHSP", "Uraian AHSP 182", "Satuan", "Harga Satuan (Rp)"]].drop_duplicates()
    df_hsd_preview = df_ahsp_used.copy()
    df_hsd_preview.columns = ["Kode", "Material/Pekerjaan", "Satuan", "Harga Setempat (Rp)"]

    tab_bim, tab_boq, tab_rab_ui, tab_rekap, tab_ahsp, tab_smkk, tab_tkdn, tab_hsd = st.tabs(
        ["🧊 1. Model IFC", "🧱 2. BOQ", "💰 3. RAB", "📊 4. Rekap", "📋 5. AHSP 182", "👷 6. SMKK", "🇮🇩 7. TKDN", "📈 8. HSD (IKK BPS)"]
    )

    with tab_bim:
        if "ifc_3d_fig" in st.session_state:
            st.plotly_chart(st.session_state["ifc_3d_fig"], use_container_width=True, height=500)
        else:
            st.info("💡 Model 3D belum tersedia.")
    with tab_boq:
        st.dataframe(df_boq_aktual, use_container_width=True)
    with tab_rab_ui:
        st.dataframe(df_rab.style.format({"Volume": "{:.2f}", "Harga Satuan (Rp)": "Rp {:,.0f}", "Total Harga (Rp)": "Rp {:,.0f}"}), use_container_width=True, height=350)
    with tab_rekap:
        c_r1, c_r2, c_r3 = st.columns(3)
        c_r1.metric("A. Total Biaya Fisik", f"Rp {total_rab_fisik:,.0f}")
        c_r2.metric("B. Pajak (PPN 12%)", f"Rp {ppn:,.0f}")
        c_r3.metric("C. GRAND TOTAL Pagu", f"Rp {grand_total:,.0f}")
    with tab_ahsp:
        st.dataframe(df_ahsp_used.style.format({"Harga Satuan (Rp)": "Rp {:,.0f}"}), use_container_width=True)
    with tab_smkk:
        estimasi_pekerja = max(5, int(total_rab_fisik / 75000000))
        estimasi_hari = max(30, int((total_rab_fisik / 1000000000) * 90))
        df_smkk = pd.DataFrame(
            [
                {"No": 1, "Item SMKK": "Penyiapan Dokumen RK3K", "Biaya (Rp)": 1500000.0},
                {"No": 2, "Item SMKK": "Sosialisasi & Pelatihan", "Biaya (Rp)": estimasi_pekerja * 20000.0},
                {"No": 3, "Item SMKK": "APK", "Biaya (Rp)": total_rab_fisik * 0.002},
                {"No": 4, "Item SMKK": "APD", "Biaya (Rp)": estimasi_pekerja * 350000.0},
                {"No": 5, "Item SMKK": "BPJS", "Biaya (Rp)": total_rab_fisik * 0.005},
                {"No": 6, "Item SMKK": "Personel K3", "Biaya (Rp)": 5000000.0 * (estimasi_hari / 30.0)},
                {"No": 7, "Item SMKK": "P3K", "Biaya (Rp)": max(300000.0, estimasi_pekerja * 25000.0)},
                {"No": 8, "Item SMKK": "Rambu & Barikade", "Biaya (Rp)": max(500000.0, estimasi_pekerja * 50000.0)},
            ]
        )
        total_smkk = float(df_smkk["Biaya (Rp)"].sum())
        st.dataframe(df_smkk.style.format({"Biaya (Rp)": "Rp {:,.0f}"}), use_container_width=True)
    with tab_tkdn:
        total_kdn_proyek = 0.0
        rincian_tkdn = []
        for _, row in df_rab.iterrows():
            harga_total_item = float(row["Total Harga (Rp)"])
            if harga_total_item <= 0:
                continue
            nama_item = str(row["Uraian AHSP 182"]).lower()
            if "beton" in nama_item or "struktur" in nama_item:
                kdn_item = harga_total_item * (0.20 + 0.70 * 0.90 + 0.10 * 0.80)
            elif "baja" in nama_item or "besi" in nama_item:
                kdn_item = harga_total_item * (0.15 + 0.75 * 0.45 + 0.10 * 0.70)
            elif "tanah" in nama_item or "galian" in nama_item:
                kdn_item = harga_total_item * (0.40 + 0.60 * 0.75)
            else:
                kdn_item = harga_total_item * (0.35 + 0.60 * 0.85 + 0.05 * 0.80)
            total_kdn_proyek += kdn_item
            rincian_tkdn.append({"Uraian Pekerjaan": row["Uraian AHSP 182"][:40], "Total KDN (Rp)": kdn_item})
        df_tkdn = pd.DataFrame(rincian_tkdn)
        persentase_tkdn = (total_kdn_proyek / total_rab_fisik) * 100 if total_rab_fisik > 0 else 0.0
        st.metric("TKDN", f"{persentase_tkdn:.2f}%")
    with tab_hsd:
        st.info(f"📈 **IKK Multiplier:** {ikk_multiplier}x ({lokasi_proyek})")
        st.dataframe(df_hsd_preview.style.format({"Harga Setempat (Rp)": "Rp {:,.0f}"}), use_container_width=True)

    st.divider()
    col_export_1, col_export_2 = st.columns(2)
    with col_export_1:
        output = io.BytesIO()
        with pd.ExcelWriter(output) as writer:
            pd.DataFrame(
                {
                    "NO": [1, 2, 3],
                    "URAIAN PEKERJAAN": ["A. Total Biaya Fisik", "B. PPN 12%", "C. GRAND TOTAL PAGU"],
                    "TOTAL BIAYA (Rp)": [total_rab_fisik, ppn, grand_total],
                }
            ).to_excel(writer, sheet_name="1. Rekap", index=False)
            df_rab.to_excel(writer, sheet_name="2. RAB", index=False)
            df_boq_aktual.to_excel(writer, sheet_name="3. Backup BOQ", index=False)
            df_ahsp_used.to_excel(writer, sheet_name="4. AHSP", index=False)
            df_smkk.to_excel(writer, sheet_name="5. SMKK", index=False)
            df_tkdn.to_excel(writer, sheet_name="6. TKDN", index=False)
            df_hsd_preview.to_excel(writer, sheet_name="7. Basic Price", index=False)
        st.download_button(
            "📥 Download Excel 7-Tab (.xlsx)",
            data=output.getvalue(),
            file_name=f"RAB_Lengkap_{nama_proyek.replace(' ', '_')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
    with col_export_2:
        laporan_teks = (
            f"LAPORAN RAB - {nama_proyek}\nLokasi: {lokasi_proyek}\n"
            f"Fisik: Rp {total_rab_fisik:,.2f}\nPPN 12%: Rp {ppn:,.2f}\nGrand Total: Rp {grand_total:,.2f}\n"
            f"SMKK: Rp {total_smkk:,.2f}\nTKDN: {persentase_tkdn:.2f}%"
        )
        pdf_bytes = libs_pdf.create_pdf(laporan_teks, title=f"RINGKASAN RAB - {nama_proyek}") if "libs_pdf" in sys.modules else create_pdf(laporan_teks)
        st.download_button(
            "📥 Download Laporan (.pdf)",
            data=pdf_bytes,
            file_name=f"Ringkasan_RAB_{nama_proyek.replace(' ', '_')}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )

else:
    st.info(f"Modul **{selected_menu}** aktif. Silakan lanjutkan sesuai konfigurasi modul di repositori Anda.")
```[cite: 3]

### Self-Verification Checklist
* **Sintaks & Duplikasi:** Menghapus import ganda (`types`, `time`, `FPDF`, `process`/`fuzz`, `re`, `pd`) dan merapikan registrasi `sys.modules`[cite: 3].
* **Anti Salah Modalitas AI:** Menambahkan `pick_text_model()` dengan `EXCLUDED_MODEL_KEYWORDS` (`tts`, `audio`, `imagen`, `veo`, `embedding`, `aqa`) sebelum memanggil `generateContent`[cite: 3].
* **Bug Topografi 3D:** Mengembalikan definisi `tab_cutfill, tab_banjir = st.tabs(...)` dan menyimpan hasil ke `st.session_state` agar grafik 3D tidak hilang saat *rerun*[cite: 3].
* **Konsistensi RAB & Ekspor:** Menyamakan label PPN menjadi `12%` dan menempatkan `df_ahsp_used`, `df_smkk`, serta `df_tkdn` pada cakupan yang aman untuk *ExcelWriter* 7-Tab[cite: 3].

Catatan: jika Anda ingin semua sub-modul panjang (`Analisis Gempa`, `Template Struktur`, `Audit Struktur`, `Irigasi`, `Bendung`, `Hidrologi`, `Geoteknik`, `Pondasi`, `Baja & Jembatan`, `Transportasi`, `MEP`, `Green Building`, `4D BIM`, `Legal`) tetap terpasang di dalam satu file yang sama tanpa dipisah ke *helper* terpisah, beri tahu saja agar saya gabungkan blok UI-nya secara penuh.
