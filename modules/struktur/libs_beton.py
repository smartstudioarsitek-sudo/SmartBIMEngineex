import math
import pandas as pd
import numpy as np

class SNIBeton2019:
    """
    LIBRARY ANALISIS STRUKTUR BETON BERTULANG
    Referensi: SNI 2847:2019 (Persyaratan Beton Struktural untuk Bangunan Gedung)
    Created for: SmartBIMEngineex Forensic Audit
    """

    @staticmethod
    def get_beta1(fc):
        """
        Menghitung faktor beta1 untuk distribusi tegangan beton (Pasal 22.2.2.4.3)
        fc dalam MPa
        """
        if fc <= 28:
            return 0.85
        else:
            beta = 0.85 - 0.05 * ((fc - 28) / 7)
            return max(beta, 0.65)

    @staticmethod
    def _kurva_pm(b, h, fc, fy, ast, cover=40):
        """
        Titik (phi.Mn [kNm], phi.Pn [kN]) dari tekan murni sampai tarik murni.
        Asumsi: tulangan simetris di 2 sisi (ast/2 tiap sisi), sengkang ikat,
        cover = jarak serat terluar ke TITIK BERAT tulangan.
        """
        beta1 = SNIBeton2019.get_beta1(fc)
        Es, ecu = 200000.0, 0.003
        ey = fy / Es
        d, d_prime = h - cover, cover
        Pn0 = 0.85 * fc * (b * h - ast) + fy * ast
        batas_tekan = 0.65 * 0.80 * Pn0  # phi.Pn,max

        titik = [(0.0, batas_tekan / 1000)]
        for c in np.geomspace(h * 5.0, h * 0.01, 400):
            a = min(beta1 * c, h)
            Cc = 0.85 * fc * a * b
            P = Cc
            M = Cc * (h / 2 - a / 2)
            for di in (d_prime, d):
                fs = min(max(ecu * (c - di) / c * Es, -fy), fy)  # tekan positif
                if a > di:
                    fs -= 0.85 * fc  # beton yang terdesak tulangan
                F = fs * ast / 2
                P += F
                M += F * (h / 2 - di)
            et = ecu * (d - c) / c
            phi = min(max(0.65 + 0.25 * (et - ey) / (0.005 - ey), 0.65), 0.90)
            titik.append((max(phi * M, 0.0) / 1e6, min(phi * P, batas_tekan) / 1000))

        titik.append((0.0, -0.90 * fy * ast / 1000))  # tarik murni
        return titik

    @staticmethod
    def analyze_column_capacity(b, h, fc, fy, total_rebar_area, Pu_input, Mu_input=0, cover=40):
        """
        Cek kolom terhadap diagram interaksi P-M.
        DCR = jarak titik beban / jarak batas kurva, pada garis lurus dari (0,0).
        Pu_input (kN, tekan positif), Mu_input (kNm).
        Belum termasuk kelangsingan (P-delta) dan momen dua arah (biaksial).
        """
        titik = SNIBeton2019._kurva_pm(b, h, fc, fy, total_rebar_area, cover)
        M_u, P_u = abs(Mu_input), Pu_input
        P_max = titik[0][1]

        if M_u == 0 and P_u == 0:
            dcr = 0.0
        else:
            faktor = []  # pengali beban sampai menyentuh kurva
            for (m1, p1), (m2, p2) in zip(titik, titik[1:]):
                dm, dp = m2 - m1, p2 - p1
                det = M_u * dp - P_u * dm
                if abs(det) < 1e-12:
                    continue
                k = (m1 * dp - p1 * dm) / det
                t = (m1 * P_u - p1 * M_u) / det
                if k > 0 and -1e-9 <= t <= 1 + 1e-9:
                    faktor.append(k)
            if M_u == 0:  # beban aksial murni
                faktor = [(P_max if P_u > 0 else titik[-1][1]) / P_u]
            dcr = 1.0 / min(faktor) if faktor else float("inf")

        return {
            "Komponen": f"Kolom {b}x{h}",
            "Kapasitas_Max (kN)": round(P_max, 2),
            "Beban_Rencana (kN)": round(Pu_input, 2),
            "Momen_Rencana (kNm)": round(Mu_input, 2),
            "DCR_Ratio": round(dcr, 3),
            "Status": "AMAN (SAFE)" if dcr <= 1.0 else "BAHAYA (UNSAFE)",
            "Ref_SNI": "SNI 2847:2019 Pasal 21.2 & 22.4"
        }

    @staticmethod
    def generate_interaction_diagram(b, h, fc, fy, ast, cover=40):
        """Data kurva interaksi P-M untuk grafik (kurva sama dengan yang dipakai cek DCR)."""
        titik = SNIBeton2019._kurva_pm(b, h, fc, fy, ast, cover)
        M = [m for m, _ in titik]
        P = [p for _, p in titik]
        i = M.index(max(M))
        lentur = next((m1 + (m2 - m1) * p1 / (p1 - p2)
                       for (m1, p1), (m2, p2) in zip(titik, titik[1:]) if p1 >= 0 > p2), 0.0)
        return {
            "Point_A (Tekan)": (0, P[0]),
            "Point_B (Balance)": (M[i], P[i]),
            "Point_C (Lentur)": (lentur, 0),
            "Plot_Data": pd.DataFrame({"M_Capacity": M + [M[0]], "P_Capacity": P + [P[0]]})
        }

    @staticmethod
    def analyze_beam_flexure(b, h, fc, fy, As_bottom, Mu_input, cover=40):
        """
        AUDIT FORENSIK BALOK (Momen Lentur)
        -----------------------------------
        As_bottom: Luas tulangan tarik (mm2)
        Mu_input: Momen Perlu (kNm)
        """
        d = h - cover
        
        # 1. Hitung tinggi blok tekan beton (a) - Pasal 22.2.2.4.1
        # a = (As * fy) / (0.85 * fc * b)
        a = (As_bottom * fy) / (0.85 * fc * b)
        
        # 2. Cek apakah a < h (Validasi Geometri)
        if a > h:
            return {"Status": "GAGAL (Concrete Crushing)", "DCR": 9.99}
            
        # 3. Hitung Momen Nominal (Mn)
        Mn = As_bottom * fy * (d - a/2) # N.mm
        
        # 4. Faktor Reduksi (Phi) - Lentur Murni
        phi = 0.90
        
        # 5. Kapasitas Desain
        Phi_Mn = phi * Mn
        Cap_Momen_kNm = Phi_Mn / 1000000
        
        # 6. DCR Check
        dcr = Mu_input / Cap_Momen_kNm
        status = "AMAN (SAFE)" if dcr <= 1.0 else "KRITIS (UNSAFE)"
        
        return {
            "Komponen": f"Balok {b}x{h}",
            "Tulangan_Tarik": f"{As_bottom} mm2",
            "Kapasitas_Momen (kNm)": round(Cap_Momen_kNm, 2),
            "Momen_Rencana (kNm)": round(Mu_input, 2),
            "DCR_Ratio": round(dcr, 3),
            "Status": status,
            "Ref_SNI": "SNI 2847:2019 Pasal 21.2"
        }
