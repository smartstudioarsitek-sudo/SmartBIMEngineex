"""Halaman geoteknik: stabilitas lereng dan daya dukung pondasi."""
import io
import sys

import pandas as pd
import plotly.express as px

import streamlit as st


KOLOM_PIEZO = ["Tanggal", "Titik", "Tekanan_Air_Pori_kPa"]
KOLOM_INCLINO = ["Tanggal", "Titik", "Kedalaman_m", "Pergeseran_mm"]


def buat_template_sensor():
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame(columns=KOLOM_PIEZO).to_excel(w, sheet_name="Piezometer", index=False)
        pd.DataFrame(columns=KOLOM_INCLINO).to_excel(w, sheet_name="Inclinometer", index=False)
        pd.DataFrame({"Petunjuk": [
            "Satu baris per pembacaan. Sheet yang tidak dipakai boleh dikosongkan.",
            "Tanggal: hari/bulan/tahun. Titik: nama instrumen, misal P-1 atau INC-1.",
            "Pergeseran_mm: pergeseran kumulatif terhadap pembacaan awal. Jangan ubah judul kolom."]}).to_excel(
            w, sheet_name="Petunjuk", index=False)
    return buf.getvalue()


def baca_data_sensor(f):
    """Kembalikan (piezometer, inclinometer, catatan). Sheet kosong menjadi None."""
    buku = pd.read_excel(f, sheet_name=None)
    hasil, catatan = [], []
    for nama, kolom in (("Piezometer", KOLOM_PIEZO), ("Inclinometer", KOLOM_INCLINO)):
        df = buku.get(nama)
        if df is None or df.dropna(how="all").empty:
            hasil.append(None)
            continue
        df = df.dropna(how="all")
        kurang = [k for k in kolom if k not in df.columns]
        if kurang:
            raise ValueError(f"sheet {nama} tidak punya kolom {', '.join(kurang)}")
        df = df[kolom].copy()
        teks_tanggal = not pd.api.types.is_datetime64_any_dtype(df["Tanggal"])
        df["Tanggal"] = pd.to_datetime(df["Tanggal"], dayfirst=teks_tanggal, errors="coerce")
        for k in kolom[2:]:
            df[k] = pd.to_numeric(df[k].astype(str).str.replace(",", ".", regex=False), errors="coerce")
        bersih = df.dropna().copy()
        if len(bersih) < len(df):
            catatan.append(f"{len(df) - len(bersih)} baris di sheet {nama} tidak lengkap atau salah isi, diabaikan.")
        bersih["Titik"] = bersih["Titik"].astype(str)
        hasil.append(bersih.sort_values("Tanggal") if len(bersih) else None)
    if all(h is None for h in hasil):
        raise ValueError("tidak ada data pada sheet Piezometer atau Inclinometer")
    return hasil[0], hasil[1], catatan


def tampilkan_batas(judul, df, kolom, titik, batas, satuan):
    baris = df.loc[df[kolom].abs().idxmax()]
    nilai = abs(baris[kolom])
    st.metric(f"{judul} ({baris[titik]}, {baris['Tanggal']:%d-%m-%Y})", f"{nilai:g} {satuan}")
    if batas <= 0:
        st.info("Batas belum diisi, jadi tidak ada penilaian.")
    elif nilai > batas:
        st.error(f"Melewati batas yang diisi ({batas:g} {satuan}).")
    else:
        st.success(f"Masih di bawah batas yang diisi ({batas:g} {satuan}).")


def lereng():
    st.header("🪨 Analisis Geoteknik & Stabilitas Lereng")
    st.caption("Evaluasi Kestabilan Bendungan Urugan & Instrumen Keamanan (Dam Safety)")

    if 'libs_geoteknik' not in sys.modules:
        st.warning("⚠️ Modul `libs_geoteknik` belum dimuat oleh sistem.")
    else:
        geo_eng = sys.modules['libs_geoteknik'].Geotech_Engine()

        tab_bishop, tab_sensor = st.tabs(["⛰️ Analisis Stabilitas (Bishop)", "📡 Instrumentasi Dam Safety"])

        # =========================================================
        # TAB 1: ANALISIS BISHOP
        # =========================================================
        with tab_bishop:
            st.markdown("#### Metode Irisan Bishop Sederhana (Simplified Bishop)")
            st.write("Menghitung Safety Factor (FS) secara iteratif dan merender bidang gelincir kritis.")

            with st.expander("⚙️ Parameter Geometri & Tanah", expanded=True):
                c_geo1, c_geo2 = st.columns(2)
                tinggi_lereng = c_geo1.number_input("Tinggi Lereng / Bendungan (H) [m]", value=15.0, step=1.0)
                sudut_lereng = c_geo2.number_input("Sudut Kemiringan Lereng (\u03b2) [\u00b0]", value=35.0, step=1.0, help="Diukur dari bidang horizontal")

                st.markdown("**Properti Mekanika Tanah:**")
                c_geo3, c_geo4, c_geo5 = st.columns(3)
                kohesi_c = c_geo3.number_input("Kohesi (c) [kPa]", value=12.0, step=1.0)
                sudut_geser_phi = c_geo4.number_input("Sudut Geser Dalam (\u03c6) [\u00b0]", value=22.0, step=1.0)
                berat_volume_gamma = c_geo5.number_input("Berat Volume Tanah (\u03b3) [kN/m³]", value=18.5, step=0.5)

            if st.button("🚀 Iterasi & Temukan Bidang Gelincir", type="primary", use_container_width=True):
                with st.spinner("Melakukan iterasi numerik Bishop untuk mencari FS..."):
                    try:
                        # Panggil fungsi dari backend
                        hasil_bishop, fig_bishop = geo_eng.analisis_stabilitas_bishop(
                            tinggi_lereng, sudut_lereng, kohesi_c, sudut_geser_phi, berat_volume_gamma
                        )

                        st.success("✅ Iterasi Konvergen Selesai!")

                        # Tampilkan Metrik
                        m_fs1, m_fs2 = st.columns(2)
                        m_fs1.metric("Faktor Keamanan (Safety Factor - FS)", f"{hasil_bishop['Safety_Factor_FS']:.3f}",
                                     delta="Batas Aman: FS \u2265 1.5", delta_color="off")

                        status = hasil_bishop['Status_Keamanan']
                        if "AMAN" in status:
                            m_fs2.success(f"**STATUS: {status}**")
                        else:
                            m_fs2.error(f"**STATUS: {status}**")

                        # Render Grafik 2D Plotly Bidang Gelincir
                        st.plotly_chart(fig_bishop, use_container_width=True)
                    except Exception as e:
                        st.error(f"Terjadi kesalahan saat merender Bishop: {e}")

        # TAB 2: DATA INSTRUMENTASI (dari file pengguna)
        with tab_sensor:
            st.markdown("#### 📈 Data Piezometer & Inclinometer")
            st.caption("Upload pembacaan lapangan. Aplikasi hanya menampilkan data dan membandingkannya "
                       "dengan batas yang Anda isi; penilaian keamanan tetap oleh ahli geoteknik.")
            st.download_button("⬇️ Unduh template Excel", buat_template_sensor(), "template_instrumentasi.xlsx")
            f = st.file_uploader("Upload data instrumentasi (.xlsx)", type=["xlsx"], key="file_sensor")
            c1, c2 = st.columns(2)
            batas_p = c1.number_input("Batas tekanan air pori (kPa), 0 = belum ditetapkan", min_value=0.0, value=0.0)
            batas_i = c2.number_input("Batas pergeseran (mm), 0 = belum ditetapkan", min_value=0.0, value=0.0)
            if f:
                try:
                    piezo, inclino, catatan = baca_data_sensor(f)
                except Exception as e:
                    st.error(f"File tidak bisa dibaca: {e}")
                else:
                    for c in catatan:
                        st.warning(c)
                    if piezo is not None:
                        tampilkan_batas("Tekanan air pori tertinggi", piezo, "Tekanan_Air_Pori_kPa", "Titik", batas_p, "kPa")
                        st.plotly_chart(px.line(piezo, x="Tanggal", y="Tekanan_Air_Pori_kPa", color="Titik",
                                                markers=True, title="Piezometer terhadap waktu"), use_container_width=True)
                    if inclino is not None:
                        tampilkan_batas("Pergeseran terbesar", inclino, "Pergeseran_mm", "Titik", batas_i, "mm")
                        g = inclino.assign(Pembacaan=inclino["Titik"] + " " + inclino["Tanggal"].dt.strftime("%d-%m-%Y"))
                        fig = px.line(g.sort_values(["Pembacaan", "Kedalaman_m"]), x="Pergeseran_mm", y="Kedalaman_m",
                                      color="Pembacaan", markers=True, title="Inclinometer: pergeseran terhadap kedalaman")
                        fig.update_yaxes(autorange="reversed")
                        st.plotly_chart(fig, use_container_width=True)

def pondasi():
    st.header("🏗️ Analisis Kapasitas Daya Dukung Pondasi")
    st.caption("Evaluasi Pondasi Dalam (Bore Pile) dan Pondasi Dangkal (Telapak & Batu Kali)")

    if 'libs_geoteknik' not in sys.modules or 'libs_pondasi' not in sys.modules:
        st.warning("⚠️ Modul Geoteknik/Pondasi belum dimuat oleh sistem.")
    else:
        # Inisialisasi Engine
        geo_eng = sys.modules['libs_geoteknik'].Geotech_Engine()

        # Buat 3 Tab Khusus
        tab_borepile, tab_footplate, tab_batukali = st.tabs([
            "🕳️ Pondasi Dalam (Bore Pile)",
            "🔲 Pondasi Telapak (Footplate)",
            "🧱 Pondasi Menerus (Batu Kali)"
        ])

        # =========================================================
        # TAB 1: BORE PILE
        # =========================================================
        with tab_borepile:
            st.markdown("#### Analisis Kapasitas Bore Pile (Data N-SPT)")
            st.write("Menghitung tahanan ujung (End Bearing) dan gesekan selimut (Friction) berdasarkan empiris nilai N-SPT.")

            with st.expander("⚙️ Parameter Tiang & Tanah", expanded=True):
                c_bp1, c_bp2 = st.columns(2)
                diameter = c_bp1.number_input("Diameter Tiang (D) [m]", value=0.6, step=0.1)
                kedalaman = c_bp2.number_input("Kedalaman Tertanam (L) [m]", value=12.0, step=1.0)

                st.markdown("**Nilai N-SPT Lapangan:**")
                c_bp3, c_bp4 = st.columns(2)
                n_ujung = c_bp3.number_input("N-SPT Ujung Tiang (End Bearing)", value=40.0, step=5.0)
                n_selimut = c_bp4.number_input("N-SPT Rata-rata Selimut (Friction)", value=15.0, step=2.0)

            if st.button("🚀 Hitung Kapasitas Bore Pile", type="primary", use_container_width=True):
                with st.spinner("Mengkalkulasi tahanan ujung dan selimut..."):
                    # Memanggil fungsi 4-return dari libs_geoteknik.py
                    Qp, Qs, Q_ult, Q_allow = geo_eng.daya_dukung_bore_pile(diameter, kedalaman, n_ujung, n_selimut)

                    st.success("✅ Analisis Bore Pile Selesai!")

                    col_bp1, col_bp2, col_bp3 = st.columns(3)
                    col_bp1.metric("Tahanan Ujung (Qp)", f"{Qp:.2f} kN")
                    col_bp2.metric("Tahanan Selimut (Qs)", f"{Qs:.2f} kN")
                    col_bp3.metric("Kapasitas Ultimate (Q_ult)", f"{Q_ult:.2f} kN")

                    st.info(f"🛡️ **Kapasitas Izin (Q_allow) dengan SF 2.5:** **{Q_allow:.2f} kN** (Setara ~{Q_allow/9.81:.1f} Ton)")

        # =========================================================
        # TAB 2: PONDASI TELAPAK (FOOTPLATE)
        # =========================================================
        with tab_footplate:
            st.markdown("#### Desain & Cek Keamanan Pondasi Telapak")

            with st.expander("⚙️ Parameter Beban & Dimensi", expanded=True):
                c_beban1, c_beban2 = st.columns(2)
                sigma_tanah = c_beban1.number_input("Daya Dukung Izin Tanah (\u03c3) [kPa]", value=150.0, step=10.0, help="Contoh: 150 kPa untuk tanah sedang")
                beban_pu = c_beban2.number_input("Beban Aksial Kolom (Pu) [kN]", value=450.0, step=10.0)

                st.markdown("**Dimensi Rencana Pondasi (Cakar Ayam):**")
                c_fp1, c_fp2, c_fp3 = st.columns(3)
                lebar_b = c_fp1.number_input("Lebar (B) [m]", value=1.5, step=0.1)
                panjang_l = c_fp2.number_input("Panjang (L) [m]", value=1.5, step=0.1)
                tebal_h = c_fp3.number_input("Tebal / Tinggi (h) [mm]", value=300.0, step=50.0)

            if st.button("🛡️ Evaluasi Pondasi Telapak", type="primary", use_container_width=True):
                # Inisialisasi engine spesifik untuk footplate
                fdn_eng = sys.modules['libs_pondasi'].Foundation_Engine(sigma_tanah)
                res_fp = fdn_eng.hitung_footplate(beban_pu, lebar_b, panjang_l, tebal_h)

                if "AMAN" in res_fp['status']:
                    st.success(f"**STATUS: {res_fp['status']}** (Tegangan yang terjadi lebih kecil dari batas izin tanah)")
                else:
                    st.error(f"**STATUS: {res_fp['status']}**")

                c_res1, c_res2 = st.columns(2)
                c_res1.metric("Rasio Keamanan (Tegangan)", f"{res_fp['ratio_safety']:.2f}", delta="Harus > 1.0", delta_color="off")
                c_res2.metric("Volume Beton Kebutuhan", f"{res_fp['vol_beton']:.2f} m³")

                st.caption(f"Estimasi Volume Galian: **{res_fp['vol_galian']:.2f} m³** | Estimasi Pembesian (Praktis): **{res_fp['berat_besi']:.1f} kg**")

        # =========================================================
        # TAB 3: PONDASI BATU KALI
        # =========================================================
        with tab_batukali:
            st.markdown("#### Estimasi Volume Pondasi Menerus (Batu Kali)")

            with st.expander("⚙️ Parameter Geometri Pondasi", expanded=True):
                c_bk1, c_bk2 = st.columns(2)
                panjang_total = c_bk1.number_input("Total Panjang Pondasi Menerus [m]", value=50.0, step=5.0)
                tinggi_bk = c_bk2.number_input("Tinggi Pondasi (t) [m]", value=0.8, step=0.1)

                st.markdown("**Profil Melintang (Trapesium):**")
                c_bk3, c_bk4 = st.columns(2)
                lebar_atas = c_bk3.number_input("Lebar Atas (a) [m]", value=0.3, step=0.05)
                lebar_bawah = c_bk4.number_input("Lebar Bawah (b) [m]", value=0.6, step=0.1)

            if st.button("📏 Hitung Volume Batu Kali", type="primary", use_container_width=True):
                # Init engine statis (nilai sigma tidak dipakai untuk fungsi ini)
                fdn_eng_bk = sys.modules['libs_pondasi'].Foundation_Engine(100.0)
                res_bk = fdn_eng_bk.hitung_batu_kali(panjang_total, lebar_atas, lebar_bawah, tinggi_bk)

                st.success("✅ Perhitungan Ekstraksi Volume Selesai!")
                m_bk1, m_bk2 = st.columns(2)
                m_bk1.metric("Volume Pasangan Batu Kali", f"{res_bk['vol_pasangan']:.2f} m³")
                m_bk2.metric("Volume Galian Tanah", f"{res_bk['vol_galian']:.2f} m³", delta="Toleransi ruang kerja sisi bawah", delta_color="off")
