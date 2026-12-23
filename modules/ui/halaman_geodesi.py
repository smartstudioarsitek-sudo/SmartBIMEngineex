"""Halaman Geodesi: DTM, Cut & Fill, dan simulasi genangan banjir."""
import sys

import pandas as pd
import streamlit as st


def render():
    st.header("🗺️ Analisis Digital Terrain Model (DTM)")
    st.caption("Perhitungan Volume Galian & Timbunan (Metode Prisma TIN) dan Simulasi Genangan 3D")

    if 'libs_topografi' not in sys.modules:
        st.warning("⚠️ Modul `libs_topografi` belum dimuat oleh sistem.")
    else:
        topo_eng = sys.modules['libs_topografi'].Topografi_Engine()

        st.markdown("### 📥 1. Input Data Topografi")
        st.info("Mendukung: CSV/XLSX (Tabel XYZ), DXF (AutoCAD), GPX (GPS), dan DEM/TIF (DEMNAS/Raster).")
        file_xyz = st.file_uploader("Upload File Topografi", type=['csv', 'xlsx', 'xls', 'dxf', 'gpx', 'tif', 'tiff', 'dem'])

        if file_xyz:
            df_points = None
            filename = file_xyz.name.lower()

            try:
                with st.spinner(f"Mengekstrak dan memproyeksikan data dari {filename}..."):

                    # 1. FORMAT EXCEL / CSV
                    if filename.endswith(('.csv', '.xlsx', '.xls')):
                        if filename.endswith('.csv'): df_points = pd.read_csv(file_xyz)
                        else: df_points = pd.read_excel(file_xyz)
                        df_points.columns = [str(c).upper().strip() for c in df_points.columns]

                    # 2. FORMAT DXF (AutoCAD)
                    elif filename.endswith('.dxf'):
                        _, _, df_data = sys.modules['libs_loader'].process_special_file(file_xyz)
                        if df_data is not None and not df_data.empty:
                            df_points = df_data
                        else:
                            st.error("Gagal mengekstrak koordinat Z dari DXF.")

                    # 3. FORMAT GPX (Alat GPS)
                    elif filename.endswith('.gpx'):
                        import gpxpy
                        import geopandas as gpd

                        gpx = gpxpy.parse(file_xyz.getvalue().decode('utf-8', errors='ignore'))
                        points_data = [{'lon': pt.longitude, 'lat': pt.latitude, 'Z': pt.elevation or 0.0}
                                       for track in gpx.tracks for segment in track.segments for pt in segment.points]

                        if points_data:
                            df_gpx = pd.DataFrame(points_data)
                            gdf = gpd.GeoDataFrame(df_gpx, geometry=gpd.points_from_xy(df_gpx.lon, df_gpx.lat), crs="EPSG:4326")
                            gdf_metric = gdf.to_crs(epsg=3857) # Proyeksi ke Meter
                            df_points = pd.DataFrame({'X': gdf_metric.geometry.x, 'Y': gdf_metric.geometry.y, 'Z': gdf_metric['Z']})

                    # 4. FORMAT DEM / TIF (DEMNAS / RASTER) - FITUR BARU!
                    elif filename.endswith(('.tif', '.tiff', '.dem')):
                        import rasterio
                        import numpy as np
                        import tempfile
                        import os

                        # Simpan ke temp file karena rasterio butuh file path fisik
                        with tempfile.NamedTemporaryFile(delete=False, suffix=".tif") as tmp:
                            tmp.write(file_xyz.getvalue())
                            tmp_path = tmp.name

                        try:
                            with rasterio.open(tmp_path) as src:
                                # [SANGAT KRUSIAL] DOWNSAMPLING
                                # Kita baca hanya 5% dari resolusi asli agar RAM tidak jebol
                                scale_factor = 0.05
                                out_shape = (int(src.height * scale_factor), int(src.width * scale_factor))

                                # Resample data Z
                                z_data = src.read(1, out_shape=out_shape)

                                # Hitung ulang sistem koordinat (Transform) agar sesuai dengan ukuran baru
                                transform = src.transform * src.transform.scale(
                                    (src.width / z_data.shape[1]),
                                    (src.height / z_data.shape[0])
                                )

                                # Ekstrak koordinat X dan Y untuk setiap pixel
                                rows, cols = np.indices(z_data.shape)
                                xs, ys = rasterio.transform.xy(transform, rows, cols)

                                # Rata-kan matriks menjadi tabel 1 dimensi
                                df_points = pd.DataFrame({
                                    'X': np.array(xs).flatten(),
                                    'Y': np.array(ys).flatten(),
                                    'Z': z_data.flatten()
                                })

                                # Buang pixel kosong (NoData di DEM biasanya bernilai minus puluhan ribu)
                                nodata_val = src.nodata if src.nodata is not None else -9999
                                df_points = df_points[df_points['Z'] > -100] # Buang outlier laut dalam
                        finally:
                            if os.path.exists(tmp_path): os.remove(tmp_path)

                # --- LANJUTKAN PROSES JIKA DF_POINTS BERHASIL DIBUAT ---
                if df_points is not None and all(k in df_points.columns for k in ['X', 'Y', 'Z']):
                    st.success(f"✅ Berhasil memuat dan mengekstrak {len(df_points)} titik spasial.")

                    z_min = df_points['Z'].min()
                    z_max = df_points['Z'].max()
                    z_avg = df_points['Z'].mean()



                    # =========================================================
                    # TAB 1: CUT & FILL
                    # =========================================================
                    tab_cutfill, tab_banjir = st.tabs(["⛏️ Analisis Cut & Fill", "🌊 Simulasi Genangan Banjir"])
                    with tab_cutfill:
                        c_cf1, c_cf2 = st.columns([1, 2])
                        with c_cf1:
                            st.markdown("**Parameter Perataan Tanah (Grading)**")
                            st.caption(f"Elevasi Eksisting: {z_min:.2f} m s/d {z_max:.2f} m")
                            elevasi_rencana = st.number_input("Target Elevasi Rencana [m]", value=float(z_avg), step=0.5)

                            if st.button("⛏️ Hitung Volume & Render 3D", type="primary", use_container_width=True):
                                with st.spinner("Membangun jaring segitiga (Delaunay TIN) & menghitung volume prisma..."):
                                    hasil_cf = topo_eng.hitung_cut_fill(df_points, elevasi_rencana)

                                    if "error" not in hasil_cf:
                                        st.success(hasil_cf["Status"])
                                        st.metric("Total Volume Galian (Cut) \U0001f7eb", f"{hasil_cf['Volume_Galian_m3']} m³")
                                        st.metric("Total Volume Timbunan (Fill) \U0001f7e9", f"{hasil_cf['Volume_Timbunan_m3']} m³")
                                        st.caption(f"Estimasi Luas Area Terdampak: {hasil_cf['Luas_Area_m2']} m²")
                                    else:
                                        st.error(hasil_cf["error"])

                        with c_cf2:
                            if 'hasil_cf' in locals() and "error" not in hasil_cf:
                                fig_cf = topo_eng.visualisasi_3d_terrain(df_points, elevasi_rencana)
                                st.plotly_chart(fig_cf, use_container_width=True)

                    # =========================================================
                    # TAB 2: SIMULASI BANJIR
                    # =========================================================
                    with tab_banjir:
                        c_bj1, c_bj2 = st.columns([1, 2])
                        with c_bj1:
                            st.markdown("**Parameter Muka Air Banjir (MAB)**")
                            elevasi_banjir = st.number_input("Elevasi MAB Rencana [m]", value=float(z_max - (z_max-z_min)*0.2), step=0.5)

                            if st.button("🌊 Jalankan Simulasi Genangan", type="primary", use_container_width=True):
                                with st.spinner("Memodelkan genangan bathtub dan area terendam kritis..."):
                                    fig_bj, hasil_bj = topo_eng.simulasi_genangan_banjir_3d(df_points, elevasi_banjir)

                                    if fig_bj:
                                        st.success(hasil_bj['Status'])
                                        st.metric("Estimasi Luas Tergenang", f"{hasil_bj['Estimasi_Luas_Genangan_m2']} m²", delta=f"{hasil_bj['Estimasi_Luas_Genangan_Ha']} Ha", delta_color="off")
                                        st.metric("Volume Tampungan Air", f"{hasil_bj['Volume_Tampungan_Banjir_m3']} m³")
                                    else:
                                        st.error(hasil_bj.get("error", "Gagal merender."))
                        with c_bj2:
                            if 'fig_bj' in locals() and fig_bj:
                                st.plotly_chart(fig_bj, use_container_width=True)
                else:
                    st.error("❌ Format tabel salah! File harus memiliki header kolom bernama 'X', 'Y', dan 'Z'.")
            except Exception as e:
                st.error(f"Gagal membaca file: {e}")
        else:
            st.info("💡 **Petunjuk:** Buat file Excel sederhana berisi 3 kolom (X, Y, Z), isi dengan titik kordinat hasil survey lapangan (atau hasil ekstraksi DXF dari AI Assistant), lalu unggah ke sini.")
