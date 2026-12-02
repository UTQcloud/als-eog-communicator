"""Sentetik EOG üreticisi.

Donanım yokken boru hattını (veri toplama → eğitim → model.h) ve paneli denemek içindir. Gerçek verinin
yerine GEÇMEZ: cihaza yüklenecek model grup üyelerinden toplanan gerçek kayıtlarla eğitilmelidir.

Model (AD8232 çıkışında, mV):
  bakış      : gözün sağa/sola dönüp geri gelmesi → yumuşak kenarlı kutu (genlik ~ kişinin bakış genliği)
  kırpma     : ~0.1 sn'de yükselip ~0.3 sn'de sönen tepe (çift kırpmada iki tane, 0.25-0.45 sn arayla)
  doğal kırpma: 3-6 sn'de bir, biraz daha küçük
  baş hareketi: jiroskopta tümsek + gözün tersine dönmesi (VOR) yüzünden EOG'de yavaş sapma
  gürültü    : beyaz gürültü
  AD8232     : 2. derece 0.5 Hz yüksek geçiren filtre (bakışın "basamağı" sönümlenen bir darbeye döner)
Elektrot yerleşimi: sağ göz dış köşesi (IN+) - sol kaş üstü (IN-) → sola bakış ve kırpma negatif.
"""
import math

import numpy as np

from .eog_isleme import EOG_FS

FS = EOG_FS
ETIKET_KARAKTERI = {"sol": "L", "sag": "R", "cift": "C", "tek": "T", "dinlen": "D"}
KARAKTER_ETIKET = {v: k for k, v in ETIKET_KARAKTERI.items()}
KARAKTER_ETIKET["-"] = "-"

# Cihazdaki yönergeli oturumun süreleri (arayuz.cpp ile aynı)
GIRIS, HAZIR, EYLEM, ARA, DINLEN_KAL, DINLEN_VERI = 400, 120, 300, 80, 600, 800


class Kisi:
    """Bir deneğin rastgele özellikleri."""

    def __init__(self, rng, ters=None):
        self.sakkad = rng.uniform(220, 420)            # sağa/sola bakış genliği (mV)
        self.kirpma = rng.uniform(160, 380)            # kırpma genliği (mV)
        self.gurultu = rng.uniform(4, 10)              # beyaz gürültü (mV)
        self.ters = ters if ters is not None else int(rng.choice([1, -1]))   # elektrotlar ters takılmış mı
        self.taban = rng.uniform(1500, 1800)           # AD8232 çıkışının orta noktası
        self.dogal_aralik = rng.uniform(3.0, 6.0)      # doğal kırpmalar arası ortalama süre (sn)
        self.tepki = (0.2, 0.6)                        # işaretten sonra tepki süresi (sn)
        self.tutma = (0.3, 0.9)                        # bakışın tutulma süresi (sn)


class YuksekGeciren:
    """2. derece Butterworth yüksek geçiren (durumunu korur; parça parça çağrılabilir)."""

    def __init__(self, fc=0.5, fs=FS):
        K = math.tan(math.pi * fc / fs)
        n = 1 / (1 + math.sqrt(2) * K + K * K)
        self.b = (n, -2 * n, n)
        self.a = (2 * (K * K - 1) * n, (1 - math.sqrt(2) * K + K * K) * n)
        self.x1 = self.x2 = self.y1 = self.y2 = 0.0

    def filtre(self, x):
        b0, b1, b2 = self.b
        a1, a2 = self.a
        y = np.empty(len(x))
        x1, x2, y1, y2 = self.x1, self.x2, self.y1, self.y2
        for i, xi in enumerate(x):
            yi = b0 * xi + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
            x2, x1, y2, y1 = x1, xi, y1, yi
            y[i] = yi
        self.x1, self.x2, self.y1, self.y2 = x1, x2, y1, y2
        return y


def _sigmoid(t, sure):
    return 1.0 / (1.0 + np.exp(-np.clip(t / (sure / 4.4), -60, 60)))


class SurekliEOG:
    """Gerçek zamanlı sentetik EOG akışı. Hareketler 'gecikme' (örnek) sonra başlayacak şekilde eklenir."""

    UFUK = 30 * FS

    def __init__(self, kisi, rng, dogal_kirpma=True, bas_hareketi=True):
        self.k, self.rng = kisi, rng
        self.goz = np.zeros(self.UFUK)
        self.gyro = np.zeros(self.UFUK)
        self.hp = YuksekGeciren()
        self.n = 0
        self.onceki = 0.0
        self.dogal = dogal_kirpma
        self.bas = bas_hareketi
        self.sonraki_dogal = int(rng.exponential(kisi.dogal_aralik) * FS)
        self.sonraki_bas = int(rng.exponential(40.0) * FS)

    def _ekle(self, gecikme, dizi, hedef):
        gecikme = max(0, int(gecikme))
        m = min(len(dizi), self.UFUK - gecikme)
        if m > 0:
            hedef[gecikme:gecikme + m] += dizi[:m]

    def bakis(self, yon, gecikme=0, tutma=None, genlik_carpan=None):
        """yon: -1 sola, +1 sağa. Göz oraya gider, 'tutma' sn bekler, ortaya döner."""
        r = self.rng
        tutma = tutma if tutma is not None else r.uniform(*self.k.tutma)
        g = self.k.sakkad * (genlik_carpan if genlik_carpan is not None else r.uniform(0.8, 1.2))
        t = np.arange(int((tutma + 0.6) * FS)) / FS
        kutu = _sigmoid(t - 0.05, 0.04) - _sigmoid(t - 0.05 - tutma, 0.045)
        self._ekle(gecikme, yon * g * self.k.ters * kutu, self.goz)

    def kirp(self, gecikme=0, genlik_carpan=None):
        r = self.rng
        g = self.k.kirpma * (genlik_carpan if genlik_carpan is not None else r.uniform(0.85, 1.25))
        tp = r.uniform(0.07, 0.11)
        t = np.arange(int(0.7 * FS)) / FS
        sekil = (t / tp) ** 2 * np.exp(2 * (1 - t / tp))
        self._ekle(gecikme, -self.k.ters * g * sekil, self.goz)

    def cift_kirp(self, gecikme=0):
        self.kirp(gecikme)
        self.kirp(gecikme + int(self.rng.uniform(0.25, 0.45) * FS))

    def bas_hareketi(self, gecikme=0):
        r = self.rng
        sure = r.uniform(0.3, 0.7)
        t = np.arange(int(sure * FS)) / FS
        tumsek = np.sin(np.pi * t / sure)
        self._ekle(gecikme, r.uniform(60, 160) * tumsek, self.gyro)
        self._ekle(gecikme, r.choice([-1, 1]) * r.uniform(0.3, 1.0) * self.k.sakkad * tumsek, self.goz)

    def uret(self, n):
        """Sonraki n örnek: (eog mV tamsayı, gyro °/s tamsayı)"""
        cikti_e, cikti_g = [], []
        while n > 0:
            m = min(n, self.UFUK // 2)
            son = self.n + m
            while self.dogal and self.sonraki_dogal < son:
                self.kirp(self.sonraki_dogal - self.n, self.rng.uniform(0.5, 1.0))
                self.sonraki_dogal += int(max(0.8, self.rng.exponential(self.k.dogal_aralik)) * FS)
            while self.bas and self.sonraki_bas < son:
                self.bas_hareketi(self.sonraki_bas - self.n)
                self.sonraki_bas += int(max(5.0, self.rng.exponential(40.0)) * FS)
            goz = self.goz[:m].copy()
            gy = self.gyro[:m].copy()
            self.goz = np.concatenate([self.goz[m:], np.zeros(m)])
            self.gyro = np.concatenate([self.gyro[m:], np.zeros(m)])
            y = self.hp.filtre(goz)
            # cihazdaki 20 ms ortalamanın yaklaşık etkisi
            yumusak = 0.5 * (y + np.concatenate([[self.onceki], y[:-1]]))
            self.onceki = y[-1]
            e = self.k.taban + yumusak + self.rng.normal(0, self.k.gurultu, m)
            g = gy + np.abs(self.rng.normal(0, 1.5, m))
            cikti_e.append(np.rint(e).astype(int))
            cikti_g.append(np.rint(g).astype(int))
            self.n = son
            n -= m
        return np.concatenate(cikti_e), np.concatenate(cikti_g)


def plan_olustur(tur, tekrar, rng):
    """Cihazdaki planOlustur ile aynı: önce dinlenme, sonra karışık denemeler."""
    tekrar = 4 if tur == "kalibrasyon" else min(max(tekrar, 2), 15)
    g = ["sol", "sag", "cift"] * tekrar
    if tur == "veri":
        g += ["tek"] * (tekrar // 2) + ["dinlen"] * (tekrar // 5 if tekrar >= 5 else 1)
    rng.shuffle(g)
    return ["dinlen"] + g


def oturum_uret(kisi, plan, rng, tur="veri", bas_hareketi=True):
    """Cihazın yönergeli oturumunun sentetik karşılığı.
    Döner: eog (int), gyro (int), etiket (her örnek için 'sol' 'sag' 'cift' 'tek' 'dinlen' ya da '-')"""
    akis = SurekliEOG(kisi, rng, dogal_kirpma=True, bas_hareketi=bas_hareketi)
    zaman = []
    t = GIRIS
    etiket = ["-"] * GIRIS
    for d in plan:
        eylem = (DINLEN_KAL if tur == "kalibrasyon" else DINLEN_VERI) if d == "dinlen" else EYLEM
        etiket += ["-"] * HAZIR + [d] * eylem + ["-"] * ARA
        zaman.append((d, t + HAZIR))
        t += HAZIR + eylem + ARA
    N = len(etiket)
    eog = np.zeros(N, dtype=int)
    gyro = np.zeros(N, dtype=int)
    yapildi = 0
    olaylar = sorted(zaman, key=lambda z: z[1])
    j = 0
    while yapildi < N:
        # bu parçadaki deneme başlangıçlarını zamanla
        parca = min(500, N - yapildi)
        while j < len(olaylar) and olaylar[j][1] < yapildi + parca:
            d, bas = olaylar[j]
            gecikme = bas - yapildi + int(rng.uniform(*kisi.tepki) * FS)
            if d == "sol":
                akis.bakis(-1, gecikme)
            elif d == "sag":
                akis.bakis(+1, gecikme)
            elif d == "cift":
                akis.cift_kirp(gecikme)
            elif d == "tek":
                akis.kirp(gecikme)
            j += 1
        e, g = akis.uret(parca)
        eog[yapildi:yapildi + parca] = e
        gyro[yapildi:yapildi + parca] = g
        yapildi += parca
    return eog, gyro, etiket
