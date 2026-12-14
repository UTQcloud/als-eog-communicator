"""Cihazdaki sinyal işlemenin (als/cihaz/include/eog_isleme.h) birebir Python karşılığı.

Neden iki kopya? Model cihazda çalışacak; eğitimde de cihazın göreceği pencerelerin AYNISI kullanılmalı.
Bu yüzden olay tespiti, normalizasyon, öznitelikler ve kural tabanlı sınıflandırıcı burada da var.
testler/test_c_python.py C kodunu bilgisayarda derleyip aynı veride sonuçları karşılaştırır.
Bir sabiti ya da kuralı değiştirirsen C dosyasında da AYNISINI değiştir.
"""
from dataclasses import dataclass, asdict
import math

import numpy as np

EOG_FS = 100          # örnek/sn
PENCERE = 150         # 1.5 sn
BAKIS_OLCUM = 150     # kalibrasyonda sol/sağ genliği denemenin ilk 1.5 sn'sinden (sonra göz merkeze döner)
ON_ORNEK = 30         # tetiklemeden önceki 0.3 sn
HALKA = 64
OZ_SAYISI = 18
SINIF_SAYISI = 4

TABAN_ALFA = 0.005
GURULTU_ALFA = 0.01
ISINMA_ORNEK = 200
K_GURULTU = 6.0
ESIK_ORAN = 0.40
SAKIN_ORNEK = 20
ARA_SAKIN = 8
GYRO_OLCEK = 100.0

# Cihazdaki karar kuralları (ayarlar.h ile aynı)
MIN_GUVEN = 0.60
GYRO_ESIK = 60.0
DONUS_ORNEK = 80

DINLENME, SOL, SAG, CIFT = 0, 1, 2, 3
SINIF_ADI = ["dinlenme", "sol", "sag", "cift"]

OZ_ADLARI = ["en_buyuk", "en_kucuk", "en_buyuk_zamani", "en_kucuk_zamani", "tepeden_tepeye", "ortalama",
             "std", "ilk_yari_ort", "ikinci_yari_ort", "en_hizli_yukselis", "en_hizli_dusus",
             "pozitif_tepe_sayisi", "negatif_tepe_sayisi", "baskin_genislik", "enerji", "sifir_gecis",
             "gyro_en_buyuk", "gyro_ortalama"]


@dataclass
class Kalibrasyon:
    sakkad: float = 300.0      # bakış genliği (mV)
    kirpma: float = 250.0      # kırpma genliği (mV)
    gurultu: float = 10.0      # dinlenme gürültüsü (mV)
    isaret: float = 1.0        # ham sinyal bununla çarpılınca SOLA bakış negatif olur
    kirpma_yonu: float = -1.0  # normalize sinyalde kırpma tepesinin yönü
    gecerli: int = 0

    def sozluk(self):
        return asdict(self)


# ---------------------------------------------------------------- yardımcılar
def ortanca(v):
    v = sorted(v[:64])
    n = len(v)
    if n == 0:
        return 0.0
    return v[n // 2] if n % 2 else 0.5 * (v[n // 2 - 1] + v[n // 2])


def gurbuz_std(v):
    """Ortanca mutlak sapma x 1.4826 (kırpmalar sonucu bozmaz)."""
    v = np.asarray(v, dtype=float)
    if len(v) < 3:
        return 0.0
    med = float(np.median(v))
    return 1.4826 * float(np.median(np.abs(v - med)))


def bolge_genisligi(v, n, i, h):
    a = b = i
    while a > 0 and v[a - 1] > h:
        a -= 1
    while b < n - 1 and v[b + 1] > h:
        b += 1
    return b - a + 1


def tepeler(v, n, bas, son, esik, ayrim):
    """[bas, son) içinde eşikten büyük, aralarında en az 'ayrim' örnek olan yerel tepelerin yerleri."""
    konum = []
    son_tepe = -100000
    bas = max(bas, 1)
    son = min(son, n - 1)
    for i in range(bas, son):
        if v[i] > esik and v[i] > v[i - 1] and v[i] >= v[i + 1] and i - son_tepe >= ayrim:
            konum.append(i)
            son_tepe = i
    return konum


def ilk_sapma(v, bas, son, oran):
    """En büyük |v|'nin 'oran' katını İLK aşan sapmanın tepesi: (işaretli değer, yeri)."""
    m = 0.0
    for i in range(bas, son):
        if abs(v[i]) > m:
            m = abs(v[i])
    if m <= 0:
        return 0.0, bas
    i = bas
    while i < son and abs(v[i]) < oran * m:
        i += 1
    if i >= son:
        return 0.0, bas
    s = 1.0 if v[i] > 0 else -1.0
    eniyi = i
    while i < son and v[i] * s > 0:
        if v[i] * s > v[eniyi] * s:
            eniyi = i
        i += 1
    return float(v[eniyi]), eniyi


# ---------------------------------------------------------------- olay tespiti
class Tespitci:
    def __init__(self, kal):
        self.n = 0
        self.baslat(kal)

    def baslat(self, kal):
        n = getattr(self, "n", 0)
        self.taban = 0.0
        self.gurultu_ort = kal.gurultu / 1.25
        self.halka = [0.0] * HALKA
        self.halka_g = [0.0] * HALKA
        self.halka_yaz = 0
        self.isinma = ISINMA_ORNEK
        self.olayda = False
        self.dolu = 0
        self.refrakter = False
        self.sakin_say = 0
        self.tara = False
        self.tetik_n = 0
        self.olay_taban = 0.0
        self.ham = [0.0] * PENCERE
        self.gyro = [0.0] * PENCERE
        self.n = n

    def esik(self, kal):
        sigma = 1.25 * self.gurultu_ort
        a = min(kal.sakkad, kal.kirpma)
        return max(K_GURULTU * sigma, ESIK_ORAN * a)

    def ikinci_olay(self, kal):
        """Biten pencerede, ilk olay sakinleştikten sonra başlayan ikinci olay varsa pencereyi oradan başlat
        (ör. doğal kırpmadan hemen sonra yapılan bakış)."""
        esik = self.esik(kal)
        sakin = 0
        j = ON_ORNEK
        while j < PENCERE:
            if abs(self.ham[j] - self.olay_taban) < 0.35 * esik:
                sakin += 1
                if sakin >= ARA_SAKIN:
                    break
            else:
                sakin = 0
            j += 1
        for j in range(j + 1, PENCERE):
            if abs(self.ham[j] - self.olay_taban) > esik:
                bas = j - (ON_ORNEK - 1)
                m = PENCERE - bas
                self.ham[:m] = self.ham[bas:]
                self.gyro[:m] = self.gyro[bas:]
                self.dolu = m
                self.olayda = True
                self.refrakter = False
                self.tetik_n += bas
                return

    def ornek(self, kal, x, g):
        """Yeni örnek. Pencere tamamlanınca True döner (pencere self.ham / self.gyro'da)."""
        if self.tara:
            self.tara = False
            self.ikinci_olay(kal)
        self.halka[self.halka_yaz] = x
        self.halka_g[self.halka_yaz] = g
        self.halka_yaz = (self.halka_yaz + 1) % HALKA
        self.n += 1

        if self.isinma > 0:
            if self.isinma == ISINMA_ORNEK:
                self.taban = x
            else:
                self.taban += (x - self.taban) * 0.05
            self.isinma -= 1
            return False

        if self.olayda:
            self.ham[self.dolu] = x
            self.gyro[self.dolu] = g
            self.dolu += 1
            if self.dolu >= PENCERE:
                self.olayda = False
                self.refrakter = True
                self.sakin_say = 0
                self.tara = True
                return True
            return False

        esik = self.esik(kal)
        d = x - self.taban
        ad = abs(d)

        if self.refrakter:
            self.sakin_say = self.sakin_say + 1 if ad < 0.5 * esik else 0
            if self.sakin_say >= SAKIN_ORNEK:
                self.refrakter = False
            self.taban += d * TABAN_ALFA
            return False

        if ad > esik:
            self.olayda = True
            self.olay_taban = self.taban
            self.tetik_n = self.n
            for i in range(ON_ORNEK):
                j = (self.halka_yaz - ON_ORNEK + i + 2 * HALKA) % HALKA
                self.ham[i] = self.halka[j]
                self.gyro[i] = self.halka_g[j]
            self.dolu = ON_ORNEK
            return False

        self.taban += d * TABAN_ALFA
        self.gurultu_ort += (ad - self.gurultu_ort) * GURULTU_ALFA
        return False

    def normalize(self, kal):
        olcek = kal.isaret / kal.sakkad
        w = (np.asarray(self.ham, dtype=float) - self.olay_taban) * olcek
        gw = np.asarray(self.gyro, dtype=float) / GYRO_OLCEK
        return w, gw


def olaylari_bul(eog, gyro, kal, gecerli=None):
    """Bütün kayıt üzerinde tespitçiyi çalıştırır. gecerli[i] False ise (elektrot kopuk) örnek atlanır ve
    tespitçi cihazdaki gibi yeniden ısınır. Döner: [(tetik_indeksi, w, gw), ...]
    tetik_indeksi: tetiklemenin olduğu örneğin dizideki yeri (0'dan)."""
    t = Tespitci(kal)
    olaylar = []
    onceki_iyi = True
    for i in range(len(eog)):
        iyi = True if gecerli is None else bool(gecerli[i])
        if not iyi:
            t.n += 1
            onceki_iyi = False
            continue
        if not onceki_iyi:
            t.baslat(kal)
            onceki_iyi = True
        if t.ornek(kal, float(eog[i]), float(gyro[i])):
            w, gw = t.normalize(kal)
            tetik_i = i - (PENCERE - ON_ORNEK)       # pencere tetiklemeden 120 örnek sonra biter
            olaylar.append((tetik_i, w, gw))
    return olaylar


# ---------------------------------------------------------------- öznitelikler
def ozellik_cikar(w, gw):
    N = PENCERE
    w = [float(a) for a in w]
    mx = mn = w[0]
    imx = imn = 0
    top = 0.0
    for i in range(N):
        if w[i] > mx:
            mx, imx = w[i], i
        if w[i] < mn:
            mn, imn = w[i], i
        top += w[i]
    ort = top / N
    var = enerji = ilk = son = 0.0
    for i in range(N):
        d = w[i] - ort
        var += d * d
        enerji += w[i] * w[i]
        if i < N // 2:
            ilk += w[i]
        else:
            son += w[i]
    dmx = dmn = w[1] - w[0]
    for i in range(N - 1):
        d = w[i + 1] - w[i]
        dmx = max(dmx, d)
        dmn = min(dmn, d)
    ters = [-a for a in w]
    t_poz = len(tepeler(w, N, 1, N - 1, 0.5 * mx, 10)) if mx > 0.15 else 0
    t_neg = len(tepeler(ters, N, 1, N - 1, -0.5 * mn, 10)) if mn < -0.15 else 0
    gen = bolge_genisligi(w, N, imx, 0.5 * mx) if mx >= -mn else bolge_genisligi(ters, N, imn, -0.5 * mn)
    sifir = sum(1 for i in range(N - 1) if w[i] * w[i + 1] < 0)
    ga = np.abs(np.asarray(gw, dtype=float))
    return np.array([mx, mn, imx / N, imn / N, mx - mn, ort, math.sqrt(var / N), ilk / (N // 2),
                     son / (N - N // 2), dmx, dmn, t_poz, t_neg, gen / N, enerji / N, sifir / N,
                     float(ga.max()), float(ga.sum() / N)], dtype=float)


# ---------------------------------------------------------------- kural tabanlı sınıflandırıcı
def kural_sinifla(w, kal):
    """C'deki kuralSinifla'nın aynısı. Döner: (sınıf, olasılıklar[4])"""
    N = PENCERE
    olas = [0.0] * SINIF_SAYISI
    rb = kal.kirpma / kal.sakkad
    sb = kal.kirpma_yonu
    w = [float(a) for a in w]
    v = [sb * a for a in w]
    bas = ON_ORNEK - 5

    poz = tepeler(v, N, bas, N - 1, 0.5 * rb, 12)[:6]
    for a, b in zip(poz, poz[1:]):
        if not 20 <= b - a <= 70:
            continue
        if bolge_genisligi(v, N, a, 0.5 * v[a]) > 30 or bolge_genisligi(v, N, b, 0.5 * v[b]) > 30:
            continue
        if min(v[a:b + 1]) < 0.5 * min(v[a], v[b]):      # aralarında derin vadi: iki ayrı kırpma
            olas[CIFT], olas[DINLENME] = 0.9, 0.1
            return CIFT, olas

    e, yer = ilk_sapma(w, bas, N, 0.5)
    ae = abs(e)
    if ae < 0.5:
        olas[DINLENME], olas[SOL], olas[SAG] = 0.85, 0.075, 0.075
        return DINLENME, olas
    yon = 1.0 if e > 0 else -1.0
    bakis = True
    if yon == sb:
        ters = 0.0
        for i in range(yer + 5, N):
            ters = max(ters, -yon * w[i])
        bakis = ters >= 0.8 * ae
    if not bakis:
        olas[DINLENME], olas[CIFT] = 0.75, 0.25
        return DINLENME, olas
    s = SOL if e < 0 else SAG
    g = min(0.55 + 0.25 * ae, 0.95)
    olas[s] = g
    olas[DINLENME] = 1.0 - g
    return s, olas


# ---------------------------------------------------------------- kalibrasyon
def kalibrasyon_hesapla(sol, sag, kirp, gurultu, onceki=None):
    """Döner: (Kalibrasyon ya da None, hata metni). C'deki kalibrasyonHesapla ile aynı kurallar."""
    k = Kalibrasyon(**(onceki.sozluk() if onceki else {}))
    if len(sol) < 2 or len(sag) < 2:
        return None, "Yeterli bakis yok"
    ms, mr = ortanca(list(sol)), ortanca(list(sag))
    if ms * mr >= 0:
        return None, "Sol ve sag ayirt edilemedi"
    gurultu = max(gurultu, 1.0)
    sakkad = 0.5 * (abs(ms) + abs(mr))
    if sakkad < 4.0 * gurultu:
        return None, "Sinyal zayif (gurultu yuksek)"
    isaret = 1.0 if ms < 0 else -1.0
    k.sakkad, k.isaret, k.gurultu = sakkad, isaret, gurultu
    if len(kirp) >= 2:
        mb = ortanca(list(kirp))
        if abs(mb) > 2.0 * gurultu:
            k.kirpma = abs(mb)
            k.kirpma_yonu = 1.0 if mb * isaret > 0 else -1.0
    k.gecerli = 1
    return k, ""
