"""Halaman sumber daya air: Irigasi, Bendung, Hidrologi."""
import io
import sys

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st


CONTOH_HUJAN = "85.5, 92.1, 105.4, 78.2, 115.0, 99.5, 88.0, 140.2, 110.5, 95.0"


def buat_template_hujan():
    """Template Excel: satu baris per tahun."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame({"Tahun": range(2016, 2026), "Curah_Hujan_Maks_mm": [None] * 10}).to_excel(
            w, sheet_name="Data", index=False)
        pd.DataFrame({"Petunjuk": [
            "Isi sheet Data: curah hujan HARIAN MAKSIMUM (mm) untuk setiap tahun. Ubah tahunnya bila perlu.",
            "Minimal 10 tahun disarankan. Baris kosong diabaikan.",
            "Alternatif data harian: ganti judul kolom menjadi Tanggal dan Curah_Hujan_mm.",
            "Kode BMKG 8888 (tidak terukur) dan 9999 (tidak ada data) diabaikan.",
            "Catat nama stasiun dan sumber data untuk laporan."]}).to_excel(
            w, sheet_name="Petunjuk", index=False)
    return buf.getvalue()


def baca_data_hujan(f):
    """Kembalikan (daftar hujan harian maksimum tahunan, catatan)."""
    if f.name.lower().endswith(".csv"):
        df = pd.read_csv(f, sep=None, engine="python")
    else:
        df = pd.read_excel(f)
    df.columns = [str(c).strip().lower() for c in df.columns]
    catatan = []

    def angka(kolom):
        teks = df[kolom].astype(str).str.strip().str.replace(",", ".", regex=False)
        v = pd.to_numeric(teks, errors="coerce")
        isi = df[kolom].notna() & ~teks.isin(["", "-"])
        if (isi & v.isna()).any():
            catatan.append("Ada isian yang bukan angka dan diabaikan.")
        return v.where((v >= 0) & ~v.isin([8888, 9999]))

    if {"tahun", "curah_hujan_maks_mm"} <= set(df.columns):
        df["v"] = angka("curah_hujan_maks_mm")
        d = df.dropna(subset=["tahun", "v"])
        if d["tahun"].duplicated().any():
            raise ValueError("ada tahun yang tertulis dua kali")
        hasil = d.sort_values("tahun")["v"]
    elif {"tanggal", "curah_hujan_mm"} <= set(df.columns):
        df["v"] = angka("curah_hujan_mm")
        df["tgl"] = pd.to_datetime(df["tanggal"], dayfirst=not pd.api.types.is_datetime64_any_dtype(df["tanggal"]),
                                   errors="coerce")
        d = df.dropna(subset=["tgl", "v"])
        g = d.groupby(d["tgl"].dt.year)["v"]
        hasil = g.max()
        kurang = [str(t) for t, jml in g.count().items() if jml < 330]
        if kurang:
            catatan.append("Data harian tidak lengkap pada tahun: " + ", ".join(kurang) +
                           ". Nilai maksimumnya bisa terlalu kecil.")
    else:
        raise ValueError("judul kolom harus Tahun & Curah_Hujan_Maks_mm, atau Tanggal & Curah_Hujan_mm")

    nilai = [float(v) for v in hasil if v > 0]
    if len(nilai) < 2:
        raise ValueError("data kurang dari 2 tahun")
    if len(nilai) < 10:
        catatan.append(f"Hanya {len(nilai)} tahun data. Disarankan minimal 10 tahun.")
    return nilai, catatan


def irigasi():
    st.header("🌾 Desain Jaringan Irigasi & Nomenklatur (KP-01)")

    if 'libs_irigasi' not in sys.modules:
        st.warning("⚠️ Modul `libs_irigasi` belum dimuat oleh sistem.")
    else:
        # Inisialisasi Engine
        irigasi_eng = sys.modules['libs_irigasi'].Irrigation_Engine()

        # Buat 2 Tab agar UI tetap bersih
        tab_saluran, tab_jaringan = st.tabs(["📐 Desain Penampang Hidrolis", "🕸️ Skema & Nomenklatur Jaringan"])

        # =========================================================
        # TAB 1: DESAIN PENAMPANG SALURAN EKONOMIS
        # =========================================================
        with tab_saluran:
            st.markdown("#### Desain Dimensi Saluran Ekonomis (Metode fsolve)")
            with st.expander("⚙️ Parameter Hidrolika Saluran Terbuka", expanded=True):
                c_ir1, c_ir2 = st.columns(2)
                q_desain = c_ir1.number_input("Debit Rencana (Q) [m3/s]", value=2.5, step=0.1)
                kemiringan_m = c_ir2.number_input("Kemiringan Talud (m) [1:m]", value=1.0, step=0.1, help="Misal 1.0 untuk saluran tanah")

                c_ir3, c_ir4 = st.columns(2)
                kemiringan_dasar = c_ir3.number_input("Kemiringan Dasar Saluran (S)", value=0.0005, format="%.5f", step=0.0001)
                manning_n = c_ir4.number_input("Angka Kekasaran Manning (n)", value=0.025, format="%.3f", help="0.025 untuk saluran tanah biasa, 0.015 untuk beton")

            if st.button("🚀 Hitung & Gambar Saluran", type="primary", use_container_width=True):
                with st.spinner("Menghitung resolusi numerik dimensi optimal..."):
                    try:
                        # Panggil fungsi yang mengembalikan figur Matplotlib dan data dimensi
                        fig_saluran, data_dim = irigasi_eng.hitung_dan_gambar_saluran(
                            Q=q_desain, S=kemiringan_dasar, n=manning_n, m=kemiringan_m
                        )

                        st.success("✅ Desain Penampang Selesai!")

                        # Tampilkan Metrik Hasil
                        m1, m2, m3, m4 = st.columns(4)
                        m1.metric("Lebar Dasar (b)", f"{data_dim['b']} m")
                        m2.metric("Kedalaman Air (h)", f"{data_dim['h']} m")
                        m3.metric("Tinggi Jagaan (w)", f"{data_dim['w']} m")
                        m4.metric("Tinggi Total (H)", f"{data_dim['H']} m")

                        # Render Gambar Potongan Melintang
                        st.pyplot(fig_saluran)
                    except Exception as e:
                        st.error(f"Terjadi kesalahan komputasi: {e}")

        # =========================================================
        # TAB 2: SKEMA JARINGAN & NOMENKLATUR (NETWORKX)
        # =========================================================
        with tab_jaringan:
            st.markdown("#### Generator Nomenklatur & Skema Jaringan (Standar KP-01)")

            nama_di = st.text_input("Nama Daerah Irigasi (DI):", value="Way Sekampung")

            st.markdown("**Data Saluran Sekunder & Petak Tersier:**")
            st.caption("Silakan edit tabel di bawah ini untuk menambahkan saluran sekunder dan jumlah boks sadap tersiernya.")

            # Gunakan Data Editor bawaan Streamlit agar user bisa menambah/menghapus baris
            df_sekunder_template = pd.DataFrame([
                {"nama": "Natar", "jumlah_tersier": 3},
                {"nama": "Jati Agung", "jumlah_tersier": 2},
                {"nama": "Tegineneng", "jumlah_tersier": 4}
            ])

            df_input = st.data_editor(df_sekunder_template, num_rows="dynamic", use_container_width=True)

            if st.button("🕸️ Generate Skema & Nomenklatur", type="primary"):
                with st.spinner("Menyusun hierarki graf jaringan..."):
                    try:
                        # Ubah DataFrame menjadi list of dicts sesuai kebutuhan backend
                        data_sekunder_list = df_input.to_dict('records')

                        # Panggil fungsi backend
                        fig_network, df_nomenklatur = irigasi_eng.generate_skema_jaringan_kp01(
                            nama_daerah_irigasi=nama_di,
                            data_sekunder=data_sekunder_list
                        )

                        # Render Grafik Hierarki NetworkX - Plotly
                        st.plotly_chart(fig_network, use_container_width=True)

                        # Tampilkan Tabel Nomenklatur
                        st.markdown(f"**Tabel Rekapitulasi Nomenklatur D.I. {nama_di}**")
                        st.dataframe(df_nomenklatur, use_container_width=True)

                    except Exception as e:
                        st.error(f"Gagal menyusun skema: {e}")


def bendung():
    st.header("🌊 Analisis Hidrolika Bendung & Kantong Lumpur")
    st.caption("Standard Perencanaan Irigasi KP-02 (Bangunan Utama)")

    if 'libs_bendung' not in sys.modules:
        st.warning("⚠️ Modul `libs_bendung` belum dimuat oleh sistem.")
    else:
        bendung_eng = sys.modules['libs_bendung'].Bendung_Engine()

        tab_mercu, tab_rembesan, tab_lumpur = st.tabs(["🌊 Hidrolika Mercu", "💧 Analisis Rembesan (Piping)", "🪨 Kantong Lumpur"])

        # =========================================================
        # TAB 1: HIDROLIKA MERCU
        # =========================================================
        with tab_mercu:
            st.markdown("#### Dimensi Efektif Mercu & Muka Air Banjir (Hd)")
            with st.expander("⚙️ Parameter Sungai & Bendung", expanded=True):
                c1, c2 = st.columns(2)
                Q_banjir = c1.number_input("Debit Banjir Rencana (Q) [m3/s]", value=150.0, step=10.0)
                B_sungai = c2.number_input("Lebar Sungai Rata-rata (B) [m]", value=30.0, step=1.0)

                c3, c4, c5 = st.columns(3)
                n_pilar = c3.number_input("Jumlah Pilar Pembilas", value=2, step=1)
                lebar_pilar = c4.number_input("Lebar Pilar [m]", value=1.0, step=0.1)
                Cd = c5.number_input("Koefisien Debit (Cd)", value=2.1, format="%.2f")

            if st.button("🚀 Hitung Hidrolika Mercu", type="primary", use_container_width=True):
                with st.spinner("Mengkalkulasi dimensi efektif..."):
                    Be = bendung_eng.hitung_lebar_efektif(B_sungai, n_pilar, lebar_pilar)
                    Hd = bendung_eng.hitung_tinggi_muka_air_banjir(Q_banjir, Be, Cd)

                    st.success("✅ Perhitungan Selesai!")
                    m1, m2 = st.columns(2)
                    m1.metric("Lebar Efektif Bendung (Be)", f"{Be:.2f} m", delta=f"Lebar Total: {B_sungai} m", delta_color="off")
                    m2.metric("Tinggi Energi di atas Mercu (Hd)", f"{Hd:.3f} m")
                    st.info(f"💡 **Interpretasi:** Untuk melewatkan debit banjir {Q_banjir} m3/s, muka air akan naik setinggi {Hd:.3f} meter dari elevasi puncak mercu bendung.")

        # =========================================================
        # TAB 2: ANALISIS REMBESAN (PIPING)
        # =========================================================
        with tab_rembesan:
            st.markdown("#### Kontrol Stabilitas Rembesan (Metode Lane)")
            st.write("Mencegah terjadinya gejala *Piping* (pembawaan partikel tanah di bawah pondasi bendung).")

            with st.expander("⚙️ Parameter Geoteknik & Rayapan", expanded=True):
                dH = st.number_input("Beda Tinggi Muka Air Hulu-Hilir (\u0394H) [m]", value=5.0, step=0.5)
                jenis_tanah = st.selectbox("Jenis Tanah Dasar Pondasi", [
                    "pasir sangat halus", "pasir halus", "pasir sedang",
                    "pasir kasar", "kerikil halus", "kerikil kasar", "lempung keras"
                ], index=1)

                st.markdown("**Panjang Jalur Rayapan (Creep Line):**")
                c_lv, c_lh = st.columns(2)
                lv_str = c_lv.text_input("Rayapan Vertikal (Lv) [m]", value="2.0, 3.0, 2.0", help="Kedalaman Sheetpile/Cut-off (pisahkan dengan koma)")
                lh_str = c_lh.text_input("Rayapan Horizontal (Lh) [m]", value="5.0, 10.0, 5.0", help="Panjang lantai muka/kolam olak (pisahkan dengan koma)")

            if st.button("🛡️ Cek Keamanan Rembesan", type="primary", use_container_width=True):
                try:
                    # Konversi string ke list of floats
                    lv_list = [float(x.strip()) for x in lv_str.split(",")]
                    lh_list = [float(x.strip()) for x in lh_str.split(",")]

                    res_lane = bendung_eng.cek_rembesan_lane(dH, lv_list, lh_list, jenis_tanah)

                    if "Error" in res_lane.get("Status", ""):
                        st.error(res_lane["Status"])
                    else:
                        if "AMAN" in res_lane["Status"]:
                            st.success(f"**{res_lane['Status']}**")
                        else:
                            st.error(f"**{res_lane['Status']}**")

                        # Tampilkan Rincian
                        st.json({
                            "Total Rayapan Lane (Lw)": f"{res_lane['Panjang_Rayapan_Lane_Lw_m']} m",
                            "Angka Rembesan Aktual (Cw)": res_lane['Angka_Rembesan_Aktual_Cw'],
                            "Syarat Cw Minimum KP-02": res_lane['Angka_Rembesan_Izin_Min']
                        })
                except Exception as e:
                    st.error("❌ Format input Lv/Lh salah. Pastikan menggunakan angka yang dipisah koma (contoh: 2.5, 3.0).")

        # =========================================================
        # TAB 3: KANTONG LUMPUR (SEDIMENT TRAP)
        # =========================================================
        with tab_lumpur:
            st.markdown("#### Desain Dimensi Kantong Lumpur")
            st.write("Berdasarkan kecepatan jatuh sedimen (w) dan kecepatan aliran (v).")

            with st.expander("⚙️ Parameter Hidrolis Kantong Lumpur", expanded=True):
                c_k1, c_k2, c_k3 = st.columns(3)
                Q_normal = c_k1.number_input("Debit Pengambilan Normal [m3/s]", value=2.5, step=0.1)
                w_endap = c_k2.number_input("Kecepatan Endap Partikel (w) [m/s]", value=0.040, format="%.3f", help="0.04 m/s umum untuk pasir halus")
                v_aliran = c_k3.number_input("Kecepatan Aliran Izin (v) [m/s]", value=0.30, format="%.2f", help="Batas kecepatan agar lumpur mengendap (biasanya < 0.4 m/s)")

            if st.button("📏 Hitung Dimensi Kantong Lumpur", type="primary", use_container_width=True):
                with st.spinner("Menghitung proporsi sediment trap..."):
                    res_lumpur = bendung_eng.dimensi_kantong_lumpur(Q_normal, w_endap, v_aliran)

                    st.success("✅ Estimasi Dimensi Selesai!")
                    col_res1, col_res2, col_res3 = st.columns(3)
                    col_res1.metric("Lebar Efektif (B)", f"{res_lumpur['Lebar_B_m']} m")
                    col_res2.metric("Kedalaman Air (h)", f"{res_lumpur['Kedalaman_Air_h_m']} m")
                    col_res3.metric("Panjang Saluran (L)", f"{res_lumpur['Panjang_L_m']} m", delta="+20% Turbulensi", delta_color="off")

                    st.info(f"**Luas Permukaan Minimum yang Dibutuhkan:** {res_lumpur['Luas_Permukaan_m2']} m²")


def hidrologi():
    st.header("🌊 Analisis Sumber Daya Air & JIAT")

    if 'libs_hidrologi' not in sys.modules or 'libs_jiat' not in sys.modules:
        st.warning("⚠️ Modul Hidrologi/JIAT belum dimuat.")
    else:
        hydro = sys.modules['libs_hidrologi'].Hidrologi_Engine()
        jiat_eng = sys.modules['libs_jiat'].JIAT_Engine()

        # Membuat 2 Tab untuk merapikan UI
        tab_banjir, tab_jiat = st.tabs(["📊 Debit Banjir (HSS Nakayasu)", "🚰 Audit Pompa JIAT (Kurva Head-Discharge)"])


        # =========================================================
        # TAB 1: HIDROLOGI BANJIR (KODE SEBELUMNYA DIAMANKAN DI SINI)
        # =========================================================
        with tab_banjir:
            st.markdown("Evaluasi Debit Banjir Rencana (SNI 2415:2016)")

            st.markdown("#### 📄 Data Curah Hujan")
            st.caption("Data tidak diambil otomatis. Unduh atau minta data resmi ke BMKG "
                       "(dataonline.bmkg.go.id / ptsp.bmkg.go.id) atau instansi SDA, lalu isi template.")
            st.download_button("⬇️ Unduh template Excel", buat_template_hujan(), "template_curah_hujan.xlsx")
            file_hujan = st.file_uploader("Upload data hujan (template di atas, atau CSV)",
                                          type=["xlsx", "csv"], key="file_hujan")
            data_terpilih, sumber_data = CONTOH_HUJAN, "contoh"
            if file_hujan:
                try:
                    nilai, catatan = baca_data_hujan(file_hujan)
                    data_terpilih, sumber_data = ", ".join(f"{v:g}" for v in nilai), "file"
                    st.success(f"✅ {len(nilai)} tahun data terbaca dari {file_hujan.name}.")
                    for c in catatan:
                        st.warning(c)
                except Exception as e:
                    sumber_data, data_terpilih = "gagal", ""
                    st.error(f"File tidak bisa dibaca: {e}")
            if sumber_data == "contoh":
                st.warning("⚠️ Angka di kotak di bawah hanya DATA CONTOH. Jangan dipakai untuk desain.")

            with st.expander("⚙️ Parameter DAS & Data Hujan", expanded=True):
                col1, col2 = st.columns([1, 1])
                with col1:
                    hujan_input = st.text_area(
                        "Data Curah Hujan Harian Maksimum (mm):",
                        value=data_terpilih, height=100,
                        help="Dipisah koma, satu angka per tahun. Terisi otomatis dari file."
                    )
                    try: data_hujan = [float(x.strip()) for x in hujan_input.split(',')]
                    except: data_hujan = []; st.error("Format input salah!")

                with col2:
                    c_das1, c_das2 = st.columns(2)
                    luas_das = c_das1.number_input("Luas DAS (km²)", value=25.5, step=1.0)
                    panjang_sungai = c_das2.number_input("Panjang Sungai (km)", value=8.5, step=0.5)

                    cn_options = {"Hutan (55)": 55, "Pertanian (75)": 75, "Perumahan (85)": 85, "Beton/Aspal (98)": 98}
                    pilihan_cn = st.selectbox("Tutupan Lahan (Curve Number)", list(cn_options.keys()), index=2)
                    cn_val = cn_options[pilihan_cn]
                    periode_ulang = st.selectbox("Periode Ulang (Tahun)", [2, 5, 10, 25, 50, 100], index=4)

            if st.button("🚀 Eksekusi Hidrologi & Buat Kurva", type="primary", use_container_width=True,
                         disabled=len(data_hujan) < 2):
                # (SISA KODE DI BAWAHNYA TETAP SAMA SEPERTI SEBELUMNYA)
                hasil_stat = hydro.analisis_frekuensi_hujan(data_hujan)


                st.subheader("1. Komparasi Distribusi Frekuensi")
                df_hujan = pd.DataFrame({
                    "Periode Ulang": [f"{t} Tahun" for t in [2, 5, 10, 25, 50, 100]],
                    "Gumbel Tipe I (mm)": list(hasil_stat['Curah_Hujan_Gumbel_mm'].values()),
                    "Log Pearson Tipe III (mm)": list(hasil_stat['Curah_Hujan_LP3_mm'].values())
                })
                st.dataframe(df_hujan, use_container_width=True)

                r_design = hasil_stat['Curah_Hujan_LP3_mm'][f'R{periode_ulang}']
                pe = hydro.hitung_hujan_efektif_cn(r_design, cn_val)
                df_hss, params = hydro.hitung_hss_nakayasu(luas_das, panjang_sungai, R0_mm=pe)

                st.subheader(f"2. Hidrograf Nakayasu (Periode {periode_ulang} Tahun)")
                c_m1, c_m2, c_m3 = st.columns(3)
                c_m1.metric("Hujan Efektif (Pe)", f"{pe} mm", delta=f"Dari P={r_design}mm")
                c_m2.metric("Waktu Puncak (Tp)", params['Time Peak (Tp)'])
                c_m3.metric("Debit Puncak (Qp)", params['Debit Puncak (Qp)'], delta_color="off")

                fig_hss = px.area(df_hss, x="Waktu (Jam)", y="Debit (m3/s)", title="Kurva HSS Nakayasu")
                fig_hss.update_traces(line_color='#0ea5e9', fillcolor='rgba(14, 165, 233, 0.25)', line_width=3)
                tp_val = float(params['Time Peak (Tp)'].split(' ')[0])
                fig_hss.add_vline(x=tp_val, line_dash="dash", line_color="red")
                st.plotly_chart(fig_hss, use_container_width=True)

        # =========================================================
        # TAB 2: AUDIT POMPA JIAT (FITUR BARU)
        # =========================================================
        with tab_jiat:
            st.markdown("Kalibrasi **Sistem Head (Hazen-Williams)** vs **Kinerja Pompa (Performance Curve)**")

            with st.expander("⚙️ Parameter Jaringan Irigasi Air Tanah (JIAT)", expanded=True):
                c_j1, c_j2, c_j3 = st.columns(3)
                q_target = c_j1.number_input("Debit Kebutuhan Irigasi (L/s)", value=15.0, step=1.0)
                h_statik = c_j2.number_input("Head Statis / Elevasi (m)", value=45.0, step=5.0)
                l_pipa = c_j3.number_input("Panjang Jalur Pipa (m)", value=1200.0, step=50.0)

                c_j4, c_j5, c_j6 = st.columns(3)
                d_pipa = c_j4.number_input("Diameter Pipa Dalam (mm)", value=100.0, step=10.0)
                c_hazen = c_j5.number_input("Koef. Hazen-Williams (C)", value=130, step=5)
                sf_pompa = c_j6.number_input("Safety Factor Pompa (%)", value=15, step=5)

            if st.button("🚀 Render Kurva Kalibrasi Pompa", type="primary", use_container_width=True):
                with st.spinner("Menghitung intersepsi matriks hidrolika..."):

                    # 1. Eksekusi Engine JIAT
                    df_pump, h_target = jiat_eng.generate_pump_system_curve(q_target, h_statik, l_pipa, d_pipa, c_hazen)
                    rek_pompa = jiat_eng.rekomendasi_pompa(q_target, h_statik, l_pipa, d_pipa)

                    st.divider()
                    st.subheader("📊 Metrik Evaluasi Hidraulika")

                    m_p1, m_p2, m_p3 = st.columns(3)
                    m_p1.metric("Head Statik Murni", f"{h_statik} m")
                    m_p2.metric("Total Dynamic Head (TDH)", f"{rek_pompa['Head_Total_m']} m", delta=f"+ {rek_pompa['Head_Total_m'] - h_statik:.2f} m (Friction Loss)", delta_color="inverse")
                    m_p3.metric("Kebutuhan Daya Pompa", f"{rek_pompa['Power_kW']} kW", delta=f"{rek_pompa['Power_HP']} HP", delta_color="off")

                    st.subheader("📈 Kurva Operasi Pompa (Operating/Duty Point)")

                    # 2. Visualisasi Kurva Ganda dengan Plotly
                    fig_pump = go.Figure()

                    # A. Plot System Head Curve (Kurva Sistem Pipa - Eksponensial Naik)
                    fig_pump.add_trace(go.Scatter(
                        x=df_pump["Debit (L/s)"], y=df_pump["System Head (m)"],
                        mode='lines', name='Kurva Sistem (Friction)',
                        line=dict(color='blue', width=3)
                    ))

                    # B. Plot Pump Performance Curve (Kurva Kinerja Pompa - Parabola Turun)
                    fig_pump.add_trace(go.Scatter(
                        x=df_pump["Debit (L/s)"], y=df_pump["Pump Head (m)"],
                        mode='lines', name='Kurva Kapasitas Pompa',
                        line=dict(color='red', width=3)
                    ))

                    # C. Tandai Titik Kerja (Duty Point)
                    # Menambahkan margin sesuai input Safety Factor
                    q_duty = q_target * (1 + (sf_pompa/100))
                    h_duty = h_target * (1 + (sf_pompa/100))

                    fig_pump.add_trace(go.Scatter(
                        x=[q_target], y=[h_target],
                        mode='markers+text', name='Titik Kebutuhan Dasar',
                        marker=dict(color='orange', size=10, symbol='diamond'),
                        text=[f"Q:{q_target} L/s<br>H:{h_target:.1f} m"], textposition="bottom right"
                    ))

                    fig_pump.add_trace(go.Scatter(
                        x=[q_duty], y=[h_duty],
                        mode='markers+text', name='Titik Operasi (Duty Point)',
                        marker=dict(color='green', size=14, symbol='star'),
                        text=[f"Duty Point<br>Q:{q_duty:.1f} L/s<br>H:{h_duty:.1f} m"], textposition="top right"
                    ))

                    fig_pump.update_layout(
                        title="Perpotongan Karakteristik Sistem Pipa vs Kapasitas Pompa Sentrifugal",
                        xaxis_title="Kapasitas Debit - Q (Liter / Detik)",
                        yaxis_title="Total Head - H (Meter)",
                        hovermode="x unified",
                        legend=dict(yanchor="top", y=0.99, xanchor="left", x=0.01)
                    )

                    st.plotly_chart(fig_pump, use_container_width=True)

                    st.success(f"**Kesimpulan Audit TPA:** Pompa JIAT wajib dikalibrasi untuk beroperasi pada Titik Kerja (Duty Point) di kapasitas **{q_duty:.1f} L/s** dengan dorongan Head **{h_duty:.1f} meter** untuk mengakomodasi kerugian gesekan pipa sepanjang {l_pipa} meter dan Safety Factor {sf_pompa}%.")
