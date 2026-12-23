# modules/struktur/peta_gempa_indo.py

def get_data_kota():
    """
    Database Parameter Gempa Wilayah Indonesia (SNI 1726:2019).
    Nilai Ss (Short Period) dan S1 (1-Second Period) untuk Tanah Batuan (SB).
    """
    # Format: "Nama Kota": {"Ss": nilai, "S1": nilai}
    database = {
        "Pilih Manual": {"Ss": 0.0, "S1": 0.0},
        "Aceh - Banda Aceh": {"Ss": 1.45, "S1": 0.60},
        "Sumut - Medan": {"Ss": 0.90, "S1": 0.40},
        "Sumbar - Padang": {"Ss": 1.50, "S1": 0.65},
        "Riau - Pekanbaru": {"Ss": 0.25, "S1": 0.15},
        "Kepri - Batam": {"Ss": 0.18, "S1": 0.10},
        "Jambi - Jambi": {"Ss": 0.30, "S1": 0.20},
        "Sumsel - Palembang": {"Ss": 0.35, "S1": 0.25},
        "Lampung - Bandar Lampung": {"Ss": 1.10, "S1": 0.45},
        "Bengkulu - Bengkulu": {"Ss": 1.30, "S1": 0.60},
        "DKI Jakarta": {"Ss": 0.75, "S1": 0.35},
        "Jabar - Bandung": {"Ss": 1.10, "S1": 0.50},
        "Jateng - Semarang": {"Ss": 0.80, "S1": 0.35},
        "Jateng - Solo": {"Ss": 0.90, "S1": 0.40},
        "DIY - Yogyakarta": {"Ss": 1.25, "S1": 0.55},
        "Jatim - Surabaya": {"Ss": 0.65, "S1": 0.30},
        "Jatim - Malang": {"Ss": 0.80, "S1": 0.40},
        "Bali - Denpasar": {"Ss": 1.05, "S1": 0.45},
        "NTB - Mataram": {"Ss": 1.15, "S1": 0.50},
        "NTT - Kupang": {"Ss": 0.90, "S1": 0.35},
        "Kalbar - Pontianak": {"Ss": 0.15, "S1": 0.10},
        "Kaltim - IKN (Nusantara)": {"Ss": 0.20, "S1": 0.10}, 
        "Kalsel - Banjarmasin": {"Ss": 0.10, "S1": 0.05},
        "Sulsel - Makassar": {"Ss": 0.40, "S1": 0.20},
        "Sulteng - Palu": {"Ss": 1.60, "S1": 0.70}, 
        "Sulut - Manado": {"Ss": 1.05, "S1": 0.45},
        "Maluku - Ambon": {"Ss": 1.00, "S1": 0.40},
        "Papua - Jayapura": {"Ss": 1.55, "S1": 0.65},
        "Papua - Merauke": {"Ss": 0.20, "S1": 0.10},
    }
    return database

def hitung_respon_spektrum(Ss, S1, kelas_situs):
    """
    Menghitung Parameter Desain (SDS, SD1) otomatis.
    """
    # 1. Tabel Faktor Amplifikasi Fa (Tabel 6 SNI 1726:2019)
    # Kelas Situs: SA(Batuan Keras) s/d SE(Tanah Lunak)
    
    # Logic Fa Sederhana (Interpolasi Linear pendekatan)
    # SNI 1726:2019 Tabel 6 (Fa) dan Tabel 7 (Fv), interpolasi linier.
    # SB = batuan dengan pengukuran Vs; tanpa pengukuran, SNI meminta Fa = Fv = 1,0.
    ss_tab = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5]
    fa_tab = {"SA": [0.8] * 6, "SB": [0.9] * 6,
              "SC": [1.3, 1.3, 1.2, 1.2, 1.2, 1.2],
              "SD": [1.6, 1.4, 1.2, 1.1, 1.0, 1.0],
              "SE": [2.4, 1.7, 1.3, 1.1, 0.9, 0.8]}
    s1_tab = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
    fv_tab = {"SA": [0.8] * 6, "SB": [0.8] * 6,
              "SC": [1.5, 1.5, 1.5, 1.5, 1.5, 1.4],
              "SD": [2.4, 2.2, 2.0, 1.9, 1.8, 1.7],
              "SE": [4.2, 3.3, 2.8, 2.4, 2.2, 2.0]}

    def interp(x, xs, ys):
        if x <= xs[0]:
            return ys[0]
        for x1, x2, y1, y2 in zip(xs, xs[1:], ys, ys[1:]):
            if x <= x2:
                return y1 + (y2 - y1) * (x - x1) / (x2 - x1)
        return ys[-1]

    def get_Fa(Ss, site):
        return interp(Ss, ss_tab, fa_tab[site])

    def get_Fv(S1, site):
        return interp(S1, s1_tab, fv_tab[site])

    Fa = get_Fa(Ss, kelas_situs)
    Fv = get_Fv(S1, kelas_situs)

    # 2. Hitung Parameter Respons Spektral
    SMS = Fa * Ss
    SM1 = Fv * S1
    SDS = (2/3) * SMS
    SD1 = (2/3) * SM1
    
    # 3. Periode Transisi (T0 dan Ts)
    T0 = 0.2 * (SD1 / SDS) if SDS > 0 else 0
    Ts = SD1 / SDS if SDS > 0 else 0
    
    return {
        "Fa": Fa, "Fv": Fv, 
        "SMS": SMS, "SM1": SM1, 
        "SDS": SDS, "SD1": SD1,
        "T0": T0, "Ts": Ts
    }
