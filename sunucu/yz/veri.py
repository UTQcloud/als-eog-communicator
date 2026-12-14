"""Kayıt dosyaları ve eğitim pencerelerinin çıkarılması.

Kayıt = bir yönergeli oturum (ya da serbest kayıt): veri/kayitlar/<ad>.csv + <ad>.json
CSV sütunları: n (örnek no), eog (mV), gyro (°/s), etiket (sol/sag/cift/tek/dinlen/-), lo (elektrot kopuk)
Etiket, cihazın ekranda gösterdiği yönergeden gelir ("sağa bak" yazarken kaydedilen örnekler "sag").
"""
import csv
import json
import os

import numpy as np

from . import eog_isleme as E

ETIKET_SINIF = {"sol": E.SOL, "sag": E.SAG, "cift": E.CIFT, "tek": E.DINLENME, "dinlen": E.DINLENME}


def kayit_yaz(yol_csv, eog, gyro, etiket, lo=None, meta=None):
    lo = lo if lo is not None else [0] * len(eog)
    with open(yol_csv, "w", newline="", encoding="utf-8") as f:
        y = csv.writer(f)
        y.writerow(["n", "eog", "gyro", "etiket", "lo"])
        for i in range(len(eog)):
            y.writerow([i, int(eog[i]), int(gyro[i]), etiket[i], int(lo[i])])
    if meta is not None:
        with open(os.path.splitext(yol_csv)[0] + ".json", "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)


BOSLUK_ONCE, BOSLUK_SONRA = 150, 100   # Wi-Fi kopukluğunun önünde/arkasında kullanılmayan örnek sayısı


def kayit_oku(yol_csv):
    """Kaydı okur. Wi-Fi koptuğunda örnek numarası (n) atlar: sunucu 3 sn'ye kadarki boşluğu lo=1 ile doldurur,
    daha uzununu dolduramaz ve boşluğun iki yanı dosyada yan yana gelir. Oradan yapay bir "olay" ya da iki ayrı
    anın yapıştığı bir pencere çıkmasın diye boşluğun çevresi "elektrot yok" (lo=1) sayılır."""
    n, eog, gyro, etiket, lo = [], [], [], [], []
    with open(yol_csv, newline="", encoding="utf-8") as f:
        for i, s in enumerate(csv.DictReader(f)):
            n.append(int(s.get("n") or i))
            eog.append(float(s["eog"]))
            gyro.append(float(s["gyro"]))
            etiket.append(s["etiket"])
            lo.append(int(s.get("lo") or 0))
    n, lo = np.asarray(n), np.asarray(lo, dtype=int)
    bosluklar = np.flatnonzero(np.diff(n) > 1) + 1 if len(n) > 1 else np.array([], int)
    for i in bosluklar:
        lo[max(0, i - BOSLUK_ONCE):i + BOSLUK_SONRA] = 1
    meta = {}
    yol_json = os.path.splitext(yol_csv)[0] + ".json"
    if os.path.exists(yol_json):
        with open(yol_json, encoding="utf-8") as f:
            meta = json.load(f)
    return dict(eog=np.asarray(eog), gyro=np.asarray(gyro), etiket=etiket, lo=lo, n=n, bosluk=len(bosluklar),
                meta=meta, ad=os.path.splitext(os.path.basename(yol_csv))[0])


def kayitlari_listele(klasor):
    if not os.path.isdir(klasor):
        return []
    return sorted(os.path.join(klasor, f) for f in os.listdir(klasor) if f.endswith(".csv"))


def eylem_bloklari(etiket):
    """Ardışık aynı etiketli (yönergeli) bölümler: [(baş, son, etiket), ...]"""
    bloklar = []
    i, N = 0, len(etiket)
    while i < N:
        if etiket[i] == "-":
            i += 1
            continue
        j = i
        while j < N and etiket[j] == etiket[i]:
            j += 1
        bloklar.append((i, j, etiket[i]))
        i = j
    return bloklar


def elektrot_maskesi(eog, lo):
    """Cihazdaki elektrotGuncelle'nin karşılığı: True = sinyal kullanılabilir."""
    maske = np.zeros(len(eog), dtype=bool)
    iyi, sorun_say, iyi_say = False, 0, 0
    for i in range(len(eog)):
        sorun = lo[i] != 0 or eog[i] < 170 or eog[i] > 3050
        if sorun:
            sorun_say += 1
            iyi_say = 0
        else:
            iyi_say += 1
            sorun_say = 0
        if iyi and sorun_say >= 30:
            iyi = False
        elif not iyi and iyi_say >= 100:
            iyi = True
        maske[i] = iyi
    return maske


def kalibrasyon_kayittan(kayit, onceki=None):
    """Cihazdaki oturum sonu hesabının aynısı: her denemede taban = eylemden önceki 0.5 sn'nin ortalaması,
    eylemdeki ilk sapma tepesi → bakış/kırpma genliği; dinlenmede gürbüz gürültü."""
    eog = kayit["eog"]
    sol, sag, kirp, gur = [], [], [], []
    for bas, son, et in eylem_bloklari(kayit["etiket"]):
        if bas < 50:
            continue
        taban = float(np.mean(eog[bas - 50:bas]))
        d = eog[bas:son] - taban
        if et == "dinlen":
            gur.append(E.gurbuz_std(d))
            continue
        if et in ("sol", "sag"):
            d = d[:E.BAKIS_OLCUM]                     # merkeze dönüş sapması karışmasın
        p, _ = E.ilk_sapma(d, 0, len(d), 0.5)
        if et == "sol":
            sol.append(p)
        elif et == "sag":
            sag.append(p)
        elif et in ("cift", "tek"):
            kirp.append(p)
    g = E.ortanca(gur) if gur else (onceki.gurultu if onceki else E.Kalibrasyon().gurultu)
    return E.kalibrasyon_hesapla(sol[:16], sag[:16], kirp[:32], g, onceki or E.Kalibrasyon())


def pencereleri_cikar(kayit, kal):
    """Cihazdaki tespitçiyle aynı pencereler + yönergeden gelen etiket.
    Yönergeli bölümdeki İLK olay o yönergenin cevabıdır (sonrakiler, ör. gözün geri dönüşü, kullanılmaz);
    'dinlen' bölümündeki bütün olaylar (doğal kırpmalar, baş hareketleri) 'dinlenme' sınıfıdır.
    Döner: [(w, gw, sinif, etiket, tetik_indeksi)]"""
    maske = elektrot_maskesi(kayit["eog"], kayit["lo"])
    olaylar = E.olaylari_bul(kayit["eog"], kayit["gyro"], kal, maske)
    etiket = kayit["etiket"]
    blok_no = np.full(len(etiket), -1)
    bloklar = eylem_bloklari(etiket)
    for b, (bas, son, _) in enumerate(bloklar):
        blok_no[bas:son] = b
    kullanildi = set()
    sonuc = []
    for tetik, w, gw in olaylar:
        if tetik < 0 or tetik >= len(etiket):
            continue
        b = blok_no[tetik]
        if b < 0:
            continue                     # yönerge dışında: ne olduğu bilinmiyor
        et = bloklar[b][2]
        if et == "dinlen":
            sonuc.append((w, gw, E.DINLENME, "dinlen", tetik))
        elif b not in kullanildi:
            kullanildi.add(b)
            sonuc.append((w, gw, ETIKET_SINIF[et], et, tetik))
    return sonuc
