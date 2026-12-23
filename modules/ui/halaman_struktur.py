"""Halaman struktur: gempa, template, audit beton, baja & jembatan."""
import sys

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st


def gempa():
    st.header("🌪️ Analisis Gempa Dinamis (FEM Engine)")
    from modules.struktur.peta_gempa_indo import get_data_kota, hitung_respon_spektrum

    # --- 1. DATA LOKASI & TANAH ---
    with st.expander("🌍 Lokasi & Data Gempa (SNI 1726:2019)", expanded=True):
        c_loc1, c_loc2 = st.columns(2)
        with c_loc1:
            db_kota = get_data_kota()
            pilihan_kota = st.selectbox("📍 Pilih Lokasi Proyek", list(db_kota.keys()), index=8, key="fem_kota")
            data_gempa = db_kota[pilihan_kota]
            is_manual = (pilihan_kota == "Pilih Manual")
            Ss_input = st.number_input("Parameter Ss (0.2 detik)", value=data_gempa['Ss'], disabled=not is_manual, format="%.2f", key="fem_ss")
            S1_input = st.number_input("Parameter S1 (1.0 detik)", value=data_gempa['S1'], disabled=not is_manual, format="%.2f", key="fem_s1")

        with c_loc2:
            kelas_situs = st.selectbox("🪨 Kelas Situs Tanah", ["SA (Batuan Keras)", "SB (Batuan)", "SC (Tanah Keras)", "SD (Tanah Sedang)", "SE (Tanah Lunak)"], key="fem_kelas_tanah")
            kode_situs = kelas_situs.split()[0]
            hasil_gempa = hitung_respon_spektrum(Ss_input, S1_input, kode_situs)
            st.info(f"📊 **Parameter Desain:**\n\n**SDS = {hasil_gempa['SDS']:.3f} g**\n\n**SD1 = {hasil_gempa['SD1']:.3f} g**")

    st.divider()

    # --- FITUR BARU: INTEGRASI BIM KE FEM ---
    st.subheader("🔗 Ekstraksi BIM (IFC -> OpenSees)")
    ifc_fem_file = st.file_uploader("Upload File .ifc:", type=['ifc'], key="ifc_fem")

    if ifc_fem_file and st.button("🚀 Ekstrak Geometri & Hitung Getaran", type="primary", use_container_width=True):
        import tempfile
        with st.spinner("1️⃣ Membaca File IFC..."):
            with tempfile.NamedTemporaryFile(delete=False, suffix=".ifc") as tmp:
                tmp.write(ifc_fem_file.getvalue())
                tmp_path = tmp.name
            engine_ifc = sys.modules['libs_bim_importer'].BIM_Engine(tmp_path)

        if engine_ifc.valid:
            with st.spinner("2️⃣ Mengekstrak Garis As..."):
                elements = engine_ifc.model.by_type("IfcProduct")
                analytical_data = [engine_ifc.get_analytical_nodes(el) for el in elements if engine_ifc.get_analytical_nodes(el)]
            st.success(f"✅ {len(analytical_data)} garis diekstrak!")

            with st.spinner("3️⃣ Menghitung Eigenvalue & Partisipasi Massa..."):
                engine_fem = sys.modules['libs_fem'].OpenSeesEngine()
                if engine_fem.build_model_from_ifc(analytical_data, fc_mutu=30):
                    df_modal = engine_fem.run_modal_analysis(num_modes=10) # Ditingkatkan jadi 10 mode

                    # Tampilkan Grafik Respons Spektrum
                    st.subheader("📈 Kurva Respons Spektrum & Posisi Mode Getar")
                    T_vals = np.linspace(0, 4, 100)
                    Sa_vals = [hasil_gempa['SDS'] * (0.4 + 0.6*t/hasil_gempa['T0']) if t < hasil_gempa['T0'] else hasil_gempa['SDS'] if t < hasil_gempa['Ts'] else hasil_gempa['SD1']/t if t > 0 else 0 for t in T_vals]

                    fig_rsa = px.line(x=T_vals, y=Sa_vals, title=f"Respons Spektrum ({pilihan_kota} - {kode_situs})")
                    fig_rsa.update_traces(line_color='#2563eb', line_width=3, fill='tozeroy', fillcolor='rgba(37, 99, 235, 0.1)')
                    fig_rsa.update_layout(xaxis_title="Periode T (detik)", yaxis_title="Percepatan Spektral Sa (g)")

                    colors = ['#ef4444', '#f59e0b', '#10b981', '#3b82f6', '#8b5cf6']
                    for index, row in df_modal.head(5).iterrows(): # Tampilkan 5 mode pertama di grafik
                        fig_rsa.add_vline(x=row['Period (T) [s]'], line_dash="dash", line_color=colors[index % 5], line_width=2, annotation_text=f"M{int(row['Mode'])}")
                    st.plotly_chart(fig_rsa, use_container_width=True)

                    # Tampilkan Tabel Partisipasi Massa
                    st.markdown("**Tabel Waktu Getar Alami & Partisipasi Massa (Target $\ge 90\%$)**")
                    def style_modal(val):
                        if isinstance(val, str):
                            if '✅' in val: return 'color: #155724; background-color: #d4edda; font-weight: bold;'
                            elif '⚠️' in val: return 'color: #856404; background-color: #fff3cd;'
                        return ''
                    st.dataframe(df_modal.style.map(style_modal), use_container_width=True)
        else: st.error("File IFC Rusak.")

    st.markdown("---")
    st.subheader("🏗️ Simulasi Geometri Portal & Penskalaan Gempa")

    # Input Geometri
    c1, c2, c3 = st.columns(3)
    with c1:
        jml_lantai = st.number_input("Jumlah Lantai", 1, 50, 5, key="fem_jml_lantai")
        tinggi_lantai = st.number_input("Tinggi per Lantai (m)", 2.0, 6.0, 3.5, key="fem_tinggi_lantai")
    with c2:
        bentang_x = st.number_input("Bentang Arah X (m)", 3.0, 12.0, 6.0, key="fem_bentang_x")
        bentang_y = st.number_input("Bentang Arah Y (m)", 3.0, 12.0, 6.0, key="fem_bentang_y")
    with c3:
        fc_mutu = st.number_input("Mutu Beton (MPa)", 20, 60, 30, key="fem_fc")
        num_modes_in = st.number_input("Jumlah Mode Diekstrak", 3, 30, 10, key="fem_modes")

    st.markdown("**Simulasi Nilai Geser Dasar (Base Shear) - Diperlukan untuk Audit TPA**")
    c_v1, c_v2, c_v3 = st.columns(3)
    v_statik_in = c_v1.number_input("V Statik (V) [kN]", value=2000.0, step=100.0)
    v_din_x_in = c_v2.number_input("V Dinamik Arah X (Vt) [kN]", value=1850.0, step=100.0) # Sengaja dibuat < 2000 agar scaling aktif
    v_din_y_in = c_v3.number_input("V Dinamik Arah Y (Vt) [kN]", value=2100.0, step=100.0)

    if st.button("🚀 Pre-Audit & Run Dinamis", type="primary"):
        if tinggi_lantai > 5.0 and fc_mutu < 25: st.error("⛔ DITOLAK: Tinggi > 5m butuh mutu beton min 25 MPa.")
        elif 'libs_fem' not in sys.modules: st.error("❌ Modul FEM gagal load.")
        else:
            try:
                engine = sys.modules['libs_fem'].OpenSeesEngine()
                engine.build_simple_portal(bentang_x, bentang_y, tinggi_lantai, jml_lantai, fc_mutu)

                # 1. Analisis Modal
                df_modal = engine.run_modal_analysis(num_modes=num_modes_in)
                st.success("✅ Analisis Selesai! Berikut adalah laporan audit parameter dinamik.")

                st.markdown("#### 1️⃣ Evaluasi Partisipasi Massa Ragam (SNI 1726:2019 Pasal 7.9.1.1)")
                def style_modal(val):
                    if isinstance(val, str):
                        if '✅' in val: return 'color: #155724; background-color: #d4edda; font-weight: bold;'
                        elif '⚠️' in val: return 'color: #856404; background-color: #fff3cd;'
                    return ''
                st.dataframe(df_modal.style.map(style_modal), use_container_width=True)

                st.markdown("#### 2️⃣ Penskalaan Gaya Geser Dasar / Base Shear (SNI 1726:2019 Pasal 7.9.4.1)")
                df_scale = engine.check_base_shear_scaling(V_statik=v_statik_in, V_dinamik_x=v_din_x_in, V_dinamik_y=v_din_y_in)

                def style_scaling(val):
                    if isinstance(val, str):
                        if '✅' in val: return 'background-color: #d4edda; color: #155724; font-weight: bold;'
                        elif '❌' in val: return 'background-color: #f8d7da; color: #721c24; font-weight: bold;'
                    return ''
                st.dataframe(df_scale.style.map(style_scaling), use_container_width=True)

            except Exception as e: st.error(f"Error FEM: {e}")


def template():
    st.header("🏛️ Template Struktur Parametrik")
    st.caption("Generator instan model elemen hingga bergaya antarmuka SAP2000 Klasik.")

    if 'libs_fem' not in sys.modules:
        st.warning("⚠️ Modul `libs_fem` (OpenSees) belum dimuat oleh sistem.")
    else:
        # ZONA 1: Pemilihan Tipe (Top Bar)
        tipe_template = st.selectbox(
            "1. Pilih Tipe Struktur Dasar:",
            ["2D Portal Frame (Gedung)", "Continuous Beam (Menerus)", "2D Truss", "3D Building Frame"],
            index=0
        )

        st.divider()

        # ZONA 2 & 3: Input Kiri, Visualisasi Kanan
        col_input, col_viz = st.columns([1, 2.5])

        with col_input:
            st.markdown("### 2. Parameter Geometri")

            # --- JIKA MEMILIH PORTAL FRAME ---
            if tipe_template == "2D Portal Frame (Gedung)":
                st.info("Satuan standar: Meter (m)")
                jml_lantai = st.number_input("Number of Stories", min_value=1, max_value=50, value=3, step=1, key="tmpl_portal_lantai")
                jml_bentang = st.number_input("Number of Bays", min_value=1, max_value=20, value=4, step=1, key="tmpl_portal_bentang")
                tinggi_lt = st.number_input("Typical Story Height (m)", min_value=1.0, value=3.5, step=0.5, key="tmpl_portal_tinggi")
                lebar_btg = st.number_input("Typical Bay Width (m)", min_value=1.0, value=4.0, step=0.5, key="tmpl_portal_lebar")

                with st.expander("⚙️ Opsi Lanjutan (Material & Penampang)"):
                    st.selectbox("Material Dasar", ["Beton K-300", "Baja BJ-37", "Custom"])
                    st.caption("Di versi ini, penampang di-generate sebagai garis as (centerline) analitik.")

                st.write("") # Spacer
                if st.button("🚀 Generate Portal", type="primary", use_container_width=True):
                    with st.spinner("Merakit Matriks Kekakuan OpenSees..."):
                        generator = sys.modules['libs_fem'].OpenSeesTemplateGenerator()
                        fig_hasil, df_hasil = generator.generate_2d_portal(jml_lantai, jml_bentang, tinggi_lt, lebar_btg)
                        if fig_hasil is not None:
                            st.session_state['template_fig'] = fig_hasil
                            st.session_state['template_df'] = df_hasil
                            st.session_state['template_status'] = f"✅ Berhasil membuat {len(df_hasil)} elemen portal."
                        else:
                            st.error(df_hasil)

            # --- JIKA MEMILIH CONTINUOUS BEAM ---
            elif tipe_template == "Continuous Beam (Menerus)":
                st.info("Satuan standar: Meter (m)")
                jml_bentang = st.number_input("Number of Spans (Jumlah Bentang)", min_value=1, max_value=20, value=3, step=1, key="tmpl_beam_bentang")
                panjang_btg = st.number_input("Typical Span Length (m)", min_value=1.0, value=6.0, step=0.5, key="tmpl_beam_panjang")

                st.write("") # Spacer
                if st.button("🚀 Generate Balok Menerus", type="primary", use_container_width=True):
                    with st.spinner("Membangun model elemen hingga..."):
                        generator = sys.modules['libs_fem'].OpenSeesTemplateGenerator()
                        fig_hasil, df_hasil = generator.generate_continuous_beam(jml_bentang, panjang_btg)
                        if fig_hasil is not None:
                            st.session_state['template_fig'] = fig_hasil
                            st.session_state['template_df'] = df_hasil
                            st.session_state['template_status'] = f"✅ Berhasil membuat {len(df_hasil)} elemen balok menerus."
                        else:
                            st.error(df_hasil)

            # --- JIKA MEMILIH 2D TRUSS ---
            elif tipe_template == "2D Truss":
                st.info("Satuan standar: Meter (m)")
                span_truss = st.number_input("Panjang Bentang Total (L) [m]", min_value=2.0, value=12.0, step=1.0, key="tmpl_truss_span")
                tinggi_truss = st.number_input("Tinggi Puncak (H) [m]", min_value=1.0, value=3.0, step=0.5, key="tmpl_truss_height")
                panel_truss = st.number_input("Jumlah Panel Pias (Wajib Genap)", min_value=2, max_value=20, value=6, step=2, key="tmpl_truss_panel")

                st.write("") # Spacer
                if st.button("🚀 Generate Rangka Atap", type="primary", use_container_width=True):
                    with st.spinner("Membangun geometri Truss baja..."):
                        generator = sys.modules['libs_fem'].OpenSeesTemplateGenerator()
                        fig_hasil, df_hasil = generator.generate_2d_truss(span_truss, tinggi_truss, panel_truss)
                        if fig_hasil is not None:
                            st.session_state['template_fig'] = fig_hasil
                            st.session_state['template_df'] = df_hasil
                            st.session_state['template_status'] = f"✅ Berhasil membuat {len(df_hasil)} elemen rangka atap."
                        else:
                            st.error(df_hasil)
            # --- JIKA MEMILIH 3D BUILDING FRAME ---
            elif tipe_template == "3D Building Frame":
                st.info("Desain Gedung 3 Dimensi")

                col_3d_1, col_3d_2 = st.columns(2)
                jml_lantai_3d = col_3d_1.number_input("Jumlah Lantai (Tinggi)", 1, 20, 3, key="t3d_ly")
                tinggi_lt_3d = col_3d_2.number_input("Tinggi per Lantai (m)", 1.0, 6.0, 3.5, key="t3d_ty")

                col_3d_3, col_3d_4 = st.columns(2)
                jml_bentang_x = col_3d_3.number_input("Jumlah Bentang X", 1, 10, 3, key="t3d_bx")
                lebar_btg_x = col_3d_4.number_input("Lebar Bentang X (m)", 1.0, 10.0, 4.0, key="t3d_lx")

                col_3d_5, col_3d_6 = st.columns(2)
                jml_bentang_z = col_3d_5.number_input("Jumlah Bentang Z", 1, 10, 2, key="t3d_bz")
                lebar_btg_z = col_3d_6.number_input("Lebar Bentang Z (m)", 1.0, 10.0, 4.0, key="t3d_lz")

                st.write("") # Spacer
                if st.button("🚀 Generate 3D Frame", type="primary", use_container_width=True):
                    with st.spinner("Membangun ruang geometri 3D..."):
                        generator = sys.modules['libs_fem'].OpenSeesTemplateGenerator()
                        fig_hasil, df_hasil = generator.generate_3d_frame(
                            jml_lantai_3d, jml_bentang_x, jml_bentang_z,
                            tinggi_lt_3d, lebar_btg_x, lebar_btg_z
                        )
                        if fig_hasil is not None:
                            st.session_state['template_fig'] = fig_hasil
                            st.session_state['template_df'] = df_hasil
                            st.session_state['template_status'] = f"✅ Berhasil merakit {len(df_hasil)} elemen balok dan kolom 3D!"
                        else:
                            st.error(df_hasil)



        # --- ZONA VISUALISASI ---
        with col_viz:
            st.markdown("### 3. Visualisasi Model (Real-time)")

            if 'template_fig' in st.session_state:
                st.success(st.session_state['template_status'])
                with st.container(border=True):
                    st.plotly_chart(st.session_state['template_fig'], use_container_width=True, height=500)

                with st.expander("📋 Tabel Rekapitulasi Elemen Terbentuk", expanded=False):
                    st.dataframe(st.session_state['template_df'], use_container_width=True)

                # MENGHIDUPKAN FUNGSI TOMBOL
                c_act1, c_act2 = st.columns(2)

                if c_act1.button("⚖️ Lanjut: Define Beban & Kombinasi", use_container_width=True):
                    # Membuka gerbang UI pembebanan
                    st.session_state['mode_pembebanan'] = True
                    st.rerun()

                if c_act2.button("💾 Simpan ke Database Proyek", type="secondary", use_container_width=True):
                    st.session_state['model_ready_to_analyze'] = True
                    st.toast("✅ Geometri struktur berhasil dikunci ke dalam CDE (Common Data Environment) Proyek Anda!", icon="💾")

            else:
                st.info("👈 Masukkan parameter di sebelah kiri dan klik **Generate Model**.")
                with st.container(border=True):
                    st.markdown("<div style='height: 400px; display: flex; align-items: center; justify-content: center; color: gray;'>Ruang Gambar Geometri</div>", unsafe_allow_html=True)

        # ==========================================
        # ZONA 4: PEMBEBANAN & ANALISIS (FITUR BARU)
        # ==========================================
        if st.session_state.get('mode_pembebanan', False):
            st.markdown("---")
            st.markdown("### ⚖️ Definisi Beban & Jalankan Analisis (OpenSees Solver)")
            st.info("Masukkan intensitas beban. Sistem akan merakit ulang matriks kekakuan dan mengeksekusi analisis secara *real-time*.")

            c_beban1, c_beban2, c_beban3 = st.columns([1, 1, 1])
            q_load = c_beban1.number_input("Beban Merata Balok (q) [kN/m]", min_value=0.0, value=15.0, step=1.0)
            p_load = c_beban2.number_input("Beban Titik Lateral (P) [kN]", min_value=0.0, value=25.0, step=5.0, help="Bekerja pada kolom paling luar sebelah kiri")

            with c_beban3:
                st.write("") # Spacer agar tombol sejajar
                st.write("")
                if st.button("▶️ JALANKAN SOLVER", type="primary", use_container_width=True):
                    with st.spinner("OpenSees menyelesaikan persamaan matriks statik..."):
                        generator = sys.modules['libs_fem'].OpenSeesTemplateGenerator()

                        # 1. Rakit Ulang Geometri berdasarkan input di memory
                        if tipe_template == "2D Portal Frame (Gedung)":
                            generator.generate_2d_portal(st.session_state['tmpl_portal_lantai'], st.session_state['tmpl_portal_bentang'], st.session_state['tmpl_portal_tinggi'], st.session_state['tmpl_portal_lebar'])
                        elif tipe_template == "Continuous Beam (Menerus)":
                            generator.generate_continuous_beam(st.session_state['tmpl_beam_bentang'], st.session_state['tmpl_beam_panjang'])
                        elif tipe_template == "2D Truss":
                            generator.generate_2d_truss(st.session_state['tmpl_truss_span'], st.session_state['tmpl_truss_height'], st.session_state['tmpl_truss_panel'])
                        elif tipe_template == "3D Building Frame":
                            generator.generate_3d_frame(st.session_state['t3d_ly'], st.session_state['t3d_bx'], st.session_state['t3d_bz'], st.session_state['t3d_ty'], st.session_state['t3d_lx'], st.session_state['t3d_lz'])

                        # 2. Tembakkan Beban & Analisis
                        if tipe_template == "3D Building Frame":
                            df_forces, fig_deform = generator.apply_loads_and_analyze_3d(q_load, p_load)
                        else:
                            df_forces, fig_deform = generator.apply_loads_and_analyze(q_load, p_load)

                        # 3. Simpan Hasil Lengkap (Ini yang tadi hilang!)
                        if df_forces is not None:
                            st.session_state['hasil_df'] = df_forces
                            st.session_state['hasil_fig'] = fig_deform
                            st.success("✅ Analisis Konvergen & Selesai!")
                        else:
                            st.error(fig_deform)

            # Menampilkan Hasil Akhir di bawahnya
            if 'hasil_fig' in st.session_state:
                st.markdown("#### 📈 Hasil Deformasi & Gaya Dalam (Post-Processing)")
                col_hasil1, col_hasil2 = st.columns([1, 1.5])

                with col_hasil1:
                    st.markdown("**Rekapitulasi Gaya Dalam Maksimum**")
                    st.dataframe(st.session_state['hasil_df'].style.highlight_max(subset=['Momen Max (kNm)', 'Aksial (kN)'], color='lightcoral'), use_container_width=True, height=450)

                with col_hasil2:
                    with st.container(border=True):
                        st.plotly_chart(st.session_state['hasil_fig'], use_container_width=True)
                        st.caption("💡 *Arahkan kursor mouse (hover) ke garis elemen merah/biru untuk melihat nilai Momen dan Gaya Aksial pada elemen tersebut.*")


def audit():
    st.header("🏗️ Audit Forensik Struktur")

    if 'libs_beton' not in sys.modules:
        st.warning("⚠️ Modul `libs_beton` belum dimuat.")
    else:
        from modules.struktur.libs_beton import SNIBeton2019
        from modules.struktur.validator_sni import cek_dimensi_kolom, cek_rasio_tulangan

        # 1. INPUT PARAMETER
        with st.expander("⚙️ Parameter Struktur & Beban", expanded=True):
            col1, col2, col3 = st.columns(3)
            with col1:
                st.markdown("**Material**")
                # [KEY ADDED]
                fc_input = st.number_input("Mutu Beton (fc') [MPa]", value=25.0, step=5.0, key="audit_fc")
                fy_input = st.number_input("Mutu Baja (fy) [MPa]", value=420.0, step=10.0, key="audit_fy")
            with col2:
                st.markdown("**Dimensi Kolom**")
                # [KEY ADDED]
                b_input = st.number_input("Lebar (b) [mm]", value=400.0, step=50.0, key="audit_b")
                h_input = st.number_input("Tinggi (h) [mm]", value=400.0, step=50.0, key="audit_h")
            with col3:
                st.markdown("**Tulangan**")
                # [KEY ADDED]
                D_tul = st.number_input("Diameter Tulangan (D) [mm]", value=16.0, step=1.0, key="audit_D")
                n_tul = st.number_input("Jumlah Batang Total", value=8, step=2, key="audit_n")

            st.markdown("---")
            c_load1, c_load2 = st.columns(2)
            # [KEY ADDED]
            Pu_user = c_load1.number_input("Beban Aksial (Pu) [kN]", value=800.0, key="audit_Pu")
            Mu_user = c_load2.number_input("Momen Lentur (Mu) [kNm]", value=150.0, key="audit_Mu")

        # Hitung Luas Tulangan (Ast)
        Ast_input = n_tul * 0.25 * 3.14159 * (D_tul ** 2)

        # 2. LOGIKA VALIDASI & EKSEKUSI
        if st.button("🚀 Cek SNI & Jalankan Analisa"):

            st.divider()
            st.markdown("#### 🕵️ Laporan Pre-Audit SNI")

            lolos_audit = True

            # Cek Dimensi
            err_dim = cek_dimensi_kolom(b_input, h_input, 5)
            if err_dim:
                for e in err_dim:
                    if "GAGAL" in e:
                        st.error(e)
                        lolos_audit = False
                    else: st.warning(e)
            else:
                st.success("✅ Dimensi Kolom: Memenuhi Syarat Geometri.")

            # Cek Tulangan
            err_tul, rho_val = cek_rasio_tulangan(b_input, h_input, n_tul, D_tul)
            if err_tul:
                for e in err_tul:
                    if "GAGAL" in e:
                        st.error(e)
                        lolos_audit = False
                    else: st.warning(e)
            else:
                st.success(f"✅ Tulangan: Ideal (Rasio {rho_val:.2f}%).")

            # KEPUTUSAN FINAL
            if not lolos_audit:
                st.error("🚫 **STATUS: DITOLAK.** Harap perbaiki dimensi atau tulangan sebelum menghitung.")

            else:
                st.info("🎉 **STATUS: LOLOS PRE-AUDIT.** Melanjutkan ke analisis kapasitas...")
                try:
                    hasil = SNIBeton2019.analyze_column_capacity(b_input, h_input, fc_input, fy_input, Ast_input, Pu_user, Mu_user)
                    pm_data = SNIBeton2019.generate_interaction_diagram(b_input, h_input, fc_input, fy_input, Ast_input)

                    # VISUALISASI
                    st.divider()
                    st.subheader("📊 Hasil Analisa Akhir")

                    m1, m2, m3 = st.columns(3)
                    status_aman = hasil.get('Status','-')
                    m1.metric("Status Keamanan", status_aman, delta="OK" if "AMAN" in status_aman else "-BAHAYA", delta_color="normal")
                    m2.metric("Rasio DCR", f"{hasil.get('DCR_Ratio',0)} x")
                    m3.metric("Kapasitas Max", f"{hasil.get('Kapasitas_Max (kN)', 0)} kN")

                    df_plot = pm_data['Plot_Data']
                    fig = go.Figure()

                    # Area Kapasitas
                    fig.add_trace(go.Scatter(
                        x=df_plot['M_Capacity'], y=df_plot['P_Capacity'],
                        fill='toself', fillcolor='rgba(46, 204, 113, 0.2)',
                        line=dict(color='#2ecc71'), name='Zona Aman'
                    ))

                    # Titik Beban
                    fig.add_trace(go.Scatter(
                        x=[Mu_user], y=[Pu_user],
                        mode='markers+text',
                        marker=dict(size=12, color='red', symbol='x'),
                        name='Beban Terjadi',
                        text=["Beban"], textposition="top right"
                    ))

                    fig.update_layout(title="Diagram Interaksi P-M (SNI 2847:2019)", xaxis_title="Momen (kNm)", yaxis_title="Gaya Aksial (kN)", height=500)
                    st.plotly_chart(fig, use_container_width=True)

                except Exception as e:
                    st.error(f"Gagal hitung: {e}")


def baja():
    st.header("🌉 Audit Baja Struktural & Jembatan")
    st.caption("Pengecekan Kapasitas Profil (SNI 1729:2020) & Pembebanan Jembatan (SNI 1725:2016)")

    if 'libs_baja' not in sys.modules or 'libs_bridge' not in sys.modules:
        st.warning("⚠️ Modul `libs_baja` atau `libs_bridge` belum dimuat.")
    else:
        tab_baja, tab_jembatan, tab_truss, tab_portal = st.tabs([
            "🏗️ Audit Baja Gedung",
            "🛣️ Desain Gelagar Jembatan",
            "🔺 Kalkulator Truss (Sendi)",
            "🏭 Portal WF Gudang (Kaku)" # <--- TAB BARU
        ])

        # =========================================================
        # TAB 1: AUDIT BAJA GEDUNG (SNI 1729:2020)
        # =========================================================
        with tab_baja:
            st.markdown("#### 1. Evaluasi Kapasitas Kolom Baja (AISC / SNI)")
            with st.expander("⚙️ Parameter Profil & Beban", expanded=True):
                c_bj1, c_bj2 = st.columns(2)
                nama_profil = c_bj1.text_input("Nama Profil Baja", value="WF 300x150x6.5x9")
                fy_baja = c_bj2.number_input("Mutu Baja (fy) [MPa]", value=240.0, step=10.0, help="Misal: 240 untuk BJ-37")

                c_bj3, c_bj4 = st.columns(2)
                luas_ag = c_bj3.number_input("Luas Penampang (Ag) [cm²]", value=46.78, step=1.0)
                beban_pu = c_bj4.number_input("Beban Aksial Terfaktor (Pu) [Ton]", value=75.0, step=5.0)

            if st.button("🛡️ Cek Kapasitas Kolom", type="primary", use_container_width=True):
                # Memanggil fungsi check_steel_column dari libs_baja.py
                hasil_kolom = sys.modules['libs_baja'].check_steel_column(beban_pu, luas_ag, fy_baja, nama_profil)

                if "AMAN" in hasil_kolom['Status']:
                    st.success(f"**STATUS: {hasil_kolom['Status']}**")
                else:
                    st.error(f"**STATUS: {hasil_kolom['Status']}** (Perbesar profil atau gunakan mutu baja lebih tinggi)")

                m_b1, m_b2, m_b3 = st.columns(3)
                m_b1.metric("Kapasitas Desain (\u03c6 Pn)", f"{hasil_kolom['Capacity (phi Pn)']} Ton")
                m_b2.metric("Beban Rencana (Pu)", f"{hasil_kolom['Demand (Pu)']} Ton")
                m_b3.metric("DCR (Demand/Capacity Ratio)", f"{hasil_kolom['DCR Ratio']} x", delta="Harus < 1.0", delta_color="inverse")

            st.markdown("---")
            st.markdown("#### 2. Reduksi Kekakuan Direct Analysis Method (DAM)")
            st.caption("Pengecekan parameter reduksi inelastis ($\u03c4_b$) untuk analisis struktur lanjut.")
            with st.expander("⚙️ Parameter Gaya & Geometri", expanded=False):
                c_dam1, c_dam2 = st.columns(2)
                p_req = c_dam1.number_input("Kekuatan Perlu / Beban (Pr) [kN]", value=1500.0)
                p_yield = c_dam2.number_input("Kekuatan Leleh Aksial (Py) [kN]", value=3000.0)

                if st.button("🔄 Hitung Reduksi Kekakuan (Tau_b)"):
                    baja_eng = sys.modules['libs_baja'].SNI_Steel_2020(fy=fy_baja)
                    # Asumsi I dan A dummy untuk mendapatkan nilai Tau_b saja
                    EI_red, EA_red, tau_b, trace = baja_eng.hitung_kekakuan_dam(I_profil=1000, A_profil=10, P_required=p_req, P_yield=p_yield)
                    st.info(f"**Trace Perhitungan:** {trace}")
                    st.metric("Faktor Reduksi (\u03c4_b)", f"{tau_b:.3f}")

        # =========================================================
        # TAB 2: JEMBATAN BAJA (SNI 1725:2016)
        # =========================================================
        with tab_jembatan:
            st.markdown("#### Pembebanan Gelagar & Beban Lajur 'D' (SNI 1725:2016)")

            with st.expander("⚙️ Parameter Jembatan", expanded=True):
                c_br1, c_br2, c_br3 = st.columns(3)
                bentang_l = c_br1.number_input("Panjang Bentang (L) [m]", value=40.0, step=5.0)
                jarak_gelagar = c_br2.number_input("Jarak Antar Gelagar [m]", value=1.8, step=0.1)
                beban_mati_tmb = c_br3.number_input("Beban Mati Tambahan (SIDL) [kPa]", value=2.0, step=0.5)

            if st.button("🏗️ Analisis Momen Gelagar", type="primary", use_container_width=True):
                with st.spinner("Menghitung faktor dinamis & distribusi beban..."):
                    bridge_eng = sys.modules['libs_bridge'].SNI_Bridge_Loader(bentang_L=bentang_l)
                    res_bridge = bridge_eng.analisis_momen_gelagar(jarak_gelagar, beban_mati_tambahan_kpa=beban_mati_tmb)

                    st.success("✅ Analisis Pembebanan SNI 1725 Selesai!")

                    st.markdown("**1. Intensitas Beban Lajur 'D' & DLA**")
                    col_L1, col_L2, col_L3 = st.columns(3)
                    col_L1.metric("BTR (Beban Terbagi Rata)", f"{res_bridge['Detail']['q_btr']:.2f} kPa")
                    col_L2.metric("BGT (Beban Garis Terpusat)", f"{res_bridge['Detail']['p_bgt']:.2f} kN/m")
                    col_L3.metric("Faktor Beban Dinamis (DLA)", f"{res_bridge['DLA'] * 100}%")

                    st.markdown("**2. Rekapitulasi Momen Ultimate 1 Gelagar Interior**")
                    col_M1, col_M2, col_M3 = st.columns(3)
                    col_M1.metric("Momen Beban Mati (M_DL)", f"{res_bridge['M_DL']:.1f} kNm")
                    col_M2.metric("Momen Beban Hidup (M_LL)", f"{res_bridge['M_LL']:.1f} kNm", help="Sudah termasuk DLA")
                    col_M3.metric("Momen Ultimate (Mu) Total", f"{res_bridge['Mu_Total']:.1f} kNm", delta="Kombinasi Kuat I", delta_color="off")

                    # Menampilkan Database Profil Jembatan yang tersedia
                    st.markdown("---")
                    st.markdown("**📚 Database Profil Welded Beam (WB) Referensi:**")
                    db_profil = sys.modules['libs_bridge'].Bridge_Profile_DB.get_profiles()
                    df_profil = pd.DataFrame.from_dict(db_profil, orient='index')
                    st.dataframe(df_profil, use_container_width=True)
        # =========================================================
        # TAB 3: KALKULATOR TRUSS 2D (OPENSEES)
        # =========================================================
        with tab_truss:
            st.markdown("#### Generator Rangka Atap (Truss 2D)")
            st.write("Ditenagai oleh *OpenSees Engine* untuk komputasi gaya dalam matriks linear.")

            with st.expander("⚙️ Geometri & Beban Truss", expanded=True):
                c_tr1, c_tr2 = st.columns(2)
                span = c_tr1.number_input("Panjang Bentang Kuda-Kuda (L) [m]", value=12.0, step=1.0)
                height = c_tr2.number_input("Tinggi Puncak (H) [m]", value=3.0, step=0.5)

                c_tr3, c_tr4 = st.columns(2)
                panels = c_tr3.number_input("Jumlah Pias / Segmen (Wajib Genap)", value=6, step=2)
                load_p = c_tr4.number_input("Beban Titik per Buhul (P) [kN]", value=15.0, step=1.0, help="Kombinasi Beban Mati + Angin + Hidup")

            if st.button("🚀 Rakit Matriks & Hitung Gaya Aksial", type="primary", use_container_width=True):
                with st.spinner("OpenSees sedang membangun meshing & menjalankan solver statik..."):
                    try:
                        # Inisialisasi Class baru yang kita buat di sys.modules['libs_fem'].py
                        truss_eng = sys.modules['libs_fem'].OpenSeesTruss2D()

                        df_hasil, fig_truss = truss_eng.build_and_analyze(span, height, panels, load_p)

                        if df_hasil is not None:
                            st.success("✅ Analisis FEM Linear Statik Konvergen!")

                            # Layout 2 Kolom: Kiri untuk Tabel, Kanan untuk Gambar
                            col_hasil1, col_hasil2 = st.columns([1, 1.5])

                            with col_hasil1:
                                st.markdown("**Tabel Gaya Aksial Elemen:**")
                                # Highlight warna tabel
                                def color_status(val):
                                    if 'Tarik' in val: return 'color: white; background-color: #3b82f6; font-weight:bold;'
                                    if 'Tekan' in val: return 'color: white; background-color: #ef4444; font-weight:bold;'
                                    return ''
                                st.dataframe(df_hasil.style.map(color_status, subset=['Sifat Gaya']), height=400)

                            with col_hasil2:
                                st.markdown("**Diagram Geometri & Distribusi Gaya:**")
                                st.caption("Biru = Gaya Tarik | Merah = Gaya Tekan. Arahkan mouse ke garis untuk detail.")
                                st.plotly_chart(fig_truss, use_container_width=True)

                            # Info untuk Ekspor
                            max_tekan = df_hasil[df_hasil['Sifat Gaya'].str.contains('Tekan')]['Gaya Aksial (kN)'].max()
                            max_tarik = df_hasil[df_hasil['Sifat Gaya'].str.contains('Tarik')]['Gaya Aksial (kN)'].max()
                            st.info(f"💡 **Insight Desain:** Gunakan gaya Tarik maksimum (**{max_tarik} kN**) dan Tekan maksimum (**{max_tekan} kN**) dari tabel di atas untuk mengecek profil siku/WF di Tab 'Audit Baja Gedung'.")

                        else:
                            st.error(fig_truss) # Jika error, pesan errornya tersimpan di return kedua
                    except Exception as e:
                        st.error(f"Gagal menjalankan mesin: {e}")
        # =========================================================
        # TAB 4: PORTAL GUDANG WF (GABLE FRAME)
        # =========================================================
        with tab_portal:
            st.markdown("#### Kalkulator Portal Baja WF (Gable Frame)")
            st.write("Analisis struktur sambungan kaku (Rigid) untuk menghitung Momen Lentur & Aksial pada Kolom dan Rafter.")

            with st.expander("⚙️ Geometri Gudang & Beban", expanded=True):
                c_por1, c_por2, c_por3 = st.columns(3)
                span_portal = c_por1.number_input("Lebar Bentang Gudang (L) [m]", value=20.0, step=1.0)
                tinggi_kolom = c_por2.number_input("Tinggi Kolom (H1) [m]", value=6.0, step=0.5)
                tinggi_atap = c_por3.number_input("Tinggi Segitiga Atap (H2) [m]", value=2.5, step=0.5)

                beban_q = st.number_input("Beban Merata Rafter (q) [kN/m]", value=8.5, step=0.5, help="Beban atap + gording + angin")

            if st.button("🏗️ Analisis Momen Portal WF", type="primary", use_container_width=True):
                with st.spinner("OpenSees sedang menghitung matriks gaya dalam 3 Derajat Kebebasan..."):
                    try:
                        portal_eng = sys.modules['libs_fem'].OpenSeesPortal2D()
                        df_por, fig_por, insight = portal_eng.build_and_analyze(span_portal, tinggi_kolom, tinggi_atap, beban_q)

                        if df_por is not None:
                            st.success("✅ Analisis Portal Linear Selesai!")

                            col_p1, col_p2 = st.columns([1, 1.2])
                            with col_p1:
                                st.markdown("**Rekapitulasi Gaya Dalam (Envelopes):**")
                                st.dataframe(df_por, height=200, use_container_width=True)

                                st.info(f"💡 **Panduan Desain WF:**\n"
                                        f"1. Rafter memikul Momen sangat besar (**{insight['momen_rafter']} kNm**). Cek profil WF di Tab 1.\n"
                                        f"2. Kolom memikul Aksial sebesar (**{insight['aksial_kolom']} kN**).")

                            with col_p2:
                                st.plotly_chart(fig_por, use_container_width=True)
                        else:
                            st.error(fig_por)
                    except Exception as e:
                        st.error(f"Gagal menghitung Portal: {e}")
