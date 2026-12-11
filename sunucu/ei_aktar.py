"""Kayıtları Edge Impulse'a yüklenecek CSV dosyalarına çevirir.

Her pencere (1,5 sn, 150 örnek x eog/gyro, kalibrasyonla normalize) ayrı bir dosya olur:
    <cikti>/training/<sinif>.<oturum>_<no>.csv     timestamp,eog,gyro   (timestamp ms: 0, 10, ... 1490)
    <cikti>/testing/<sinif>.<oturum>_<no>.csv
Dosya adının ilk noktaya kadarki kısmı Edge Impulse'ta etiket olur (dinlenme/sol/sag/cift).

Pencereler egit.py'deki ile aynı yoldan çıkar, böylece Edge Impulse modeli cihazdaki pencereyi aynen görür:
eğitim pencereleri oturumun kendi kalibrasyonuyla, test pencereleri aynı günün kalibrasyon kaydıyla normalize.
Test için ayrılan gün (kişi+tarih) varsayılan olarak en son gündür; tek gün varsa oturumların sonuncusu.

Kullanım:
    python ei_aktar.py                       # veri/kayitlar → veri/edge_impulse
    python ei_aktar.py --sentetik 2          # kayıt yoksa denemek için
Yükleme (Edge Impulse CLI, npm install -g edge-impulse-cli):
    edge-impulse-uploader --category training veri/edge_impulse/training/*.csv
    edge-impulse-uploader --category testing  veri/edge_impulse/testing/*.csv
ya da Studio → Data acquisition → Upload data (klasörü seç, kategoriyi elle seç).
"""
import argparse
import glob
import os
import re
import shutil

import numpy as np

import ayarlar
import egit
from yz import eog_isleme as E

ADIM_MS = 1000 // E.EOG_FS


def dosya_adi(s):
    return re.sub(r"[^A-Za-z0-9_-]+", "-", s).strip("-") or "oturum"


def yaz(klasor, sinif, oturum, no, w, g):
    yol = os.path.join(klasor, f"{E.SINIF_ADI[sinif]}.{dosya_adi(oturum)}_{no:03d}.csv")
    with open(yol, "w", encoding="utf-8", newline="") as f:
        f.write("timestamp,eog,gyro\n")
        for t in range(E.PENCERE):
            f.write(f"{t * ADIM_MS},{w[t]:.5f},{g[t]:.5f}\n")


def aktar(kayit_klasoru, cikti, sentetik_kisi=0, tohum=0, yazdir=print):
    yollar = sorted(glob.glob(os.path.join(kayit_klasoru, "*.csv")))
    veri = egit.veri_seti(yollar, sentetik_kisi, tohum, yazdir)
    oturumlar = veri["oturumlar"]
    if not oturumlar:
        raise SystemExit("Kayıt yok: önce cihazla veri topla ya da --sentetik ile dene.")
    gunler = sorted({(o["kisi"], o["gun"]) for o in oturumlar}, key=lambda kg: (kg[1], kg[0]))
    if len(gunler) > 1:
        test_gun = gunler[-1]
        test_mi = [(o["kisi"], o["gun"]) == test_gun for o in oturumlar]
        aciklama = f"test: {test_gun[0]} / {test_gun[1]} günü"
    else:
        test_mi = [i == len(oturumlar) - 1 for i in range(len(oturumlar))]
        aciklama = f"test: tek gün var, son oturum ({oturumlar[-1]['ad']})"

    shutil.rmtree(cikti, ignore_errors=True)
    sayac = {"training": np.zeros(E.SINIF_SAYISI, int), "testing": np.zeros(E.SINIF_SAYISI, int)}
    for kume, dizi in (("training", veri["egitim"]), ("testing", veri["test"])):
        klasor = os.path.join(cikti, kume)
        os.makedirs(klasor, exist_ok=True)
        for i, (w, g, y, grup) in enumerate(zip(dizi["W"], dizi["G"], dizi["y"], dizi["grup"])):
            if test_mi[grup] != (kume == "testing"):
                continue
            yaz(klasor, int(y), oturumlar[grup]["ad"], i, w, g)
            sayac[kume][y] += 1
    yazdir(aciklama)
    for kume, s in sayac.items():
        yazdir(f"{kume}: " + ", ".join(f"{E.SINIF_ADI[o]} {s[o]}" for o in range(E.SINIF_SAYISI)))
    yazdir(f"Dosyalar: {os.path.abspath(cikti)}")
    return sayac


def main():
    a = argparse.ArgumentParser(description="Kayıtları Edge Impulse CSV biçimine çevir")
    a.add_argument("--kayitlar", default=ayarlar.KAYIT_KLASORU)
    a.add_argument("--cikti", default=os.path.join(os.path.dirname(ayarlar.KAYIT_KLASORU), "edge_impulse"))
    a.add_argument("--sentetik", type=int, default=0, help="eklenecek sentetik kişi sayısı (deneme için)")
    a.add_argument("--tohum", type=int, default=0)
    g = a.parse_args()
    aktar(g.kayitlar, g.cikti, g.sentetik, g.tohum)


if __name__ == "__main__":
    main()
