"""Model eğitimi: kural tabanlı ↔ Random Forest ↔ 1D-CNN karşılaştırması ve en iyisinin cihaza aktarılması.

Kullanım (als/sunucu klasöründe; egit.bat aynı şeyi yapar):
    python egit.py                    veri/kayitlar içindeki bütün kayıtlarla
    python egit.py --model cnn        CNN'i seç (varsayılan: en yüksek makro-F1 hangisindeyse)
    python egit.py --sentetik 6       DENEME: 6 sentetik kişi ekle (gerçek veri yoksa boru hattını sınamak için)
    python egit.py --aktarma          sadece karşılaştır, model.h'a dokunma
    python egit.py --sentetik 3 --aktarma --rapor deneme_rapor   DENEME: raporu veri/model yerine başka klasöre yaz

Değerlendirme: her yöntem aynı pencerelerle, üç ayrı bölmeyle sınanır.
    oturum bazlı  model test oturumunu hiç görmez (aynı günün öbür oturumları eğitimde olabilir)
    gün bazlı     bir kişinin bir günlük kayıtları (o günkü elektrot takışı) dışarıda: farklı günde test
    kişi bazlı    bir kişinin bütün kayıtları dışarıda: hiç görülmemiş kişide test
Eğitim pencereleri her oturumun kendi etiketlerinden hesaplanan kalibrasyonla çıkarılır. Test pencereleri ise cihazın
gerçek kullanımdaki gibi aynı gün yapılan kalibrasyon kaydının değerleriyle çıkarılır (test oturumunu kendi
etiketleriyle normalleştirmek sonucu iyimser yapıyordu). Otomatik seçim gün bazlı sonuca, o yoksa oturum bazlıya göre.
Çıktılar: ../cihaz/include/model.h (cihaza yüklenecek model), veri/model/rapor.json, rapor.md, *.png
"""
import argparse
import copy
import datetime
import json
import os
import re
import sys
import time

import numpy as np

KLASOR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, KLASOR)
import ayarlar  # noqa: E402
from yz import eog_isleme as E, model_c as M, sentetik as S, veri as V  # noqa: E402


# ================================================================ veri seti
def kayit_zamani(kayit):
    """Kaydın başlangıcı 'YYYY-AA-GGTSS:DD:ss': meta 'baslangic', yoksa dosya adındaki tarih (kisi_YYYYAAGG_SSDDss_tur)."""
    b = str(kayit["meta"].get("baslangic") or "")
    if len(b) >= 10:
        return b
    m = re.search(r"_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})", kayit["ad"])
    return f"{m[1]}-{m[2]}-{m[3]}T{m[4]}:{m[5]}:{m[6]}" if m else ""


def kayit_turu(kayit):
    """kalibrasyon / veri / serbest: meta 'tur', yoksa dosya adının sonu."""
    tur = kayit["meta"].get("tur")
    if tur:
        return tur
    for tur in ("kalibrasyon", "serbest", "veri"):
        if kayit["ad"].endswith("_" + tur):
            return tur
    return "veri"


def ayni_gun_kalibrasyonu(oturum, kalibrasyonlar):
    """Cihazın bu oturumdaki hareketleri tanırken kullandığı kalibrasyon: aynı kişinin aynı gün yaptığı kalibrasyon
    kaydı (oturumdan önceki en sonuncusu; önce yapılmamışsa o günün ilki). Yoksa None."""
    if oturum["gun"] == "?":
        return None
    adaylar = [k for k in kalibrasyonlar if k["kisi"] == oturum["kisi"] and k["gun"] == oturum["gun"]]
    once = [k for k in adaylar if k["zaman"] <= oturum["zaman"]]
    if once:
        return max(once, key=lambda k: k["zaman"])
    return min(adaylar, key=lambda k: k["zaman"]) if adaylar else None


def sentetik_kayitlar(no, rng):
    """DENEME: bir sentetik kişinin iki günlük kayıtları; her gün önce kalibrasyon, sonra veri toplama. Günler arasında
    elektrotlar yeniden takılmış gibi genlik ve gürültü değişir, gün içinde de biraz kayar."""
    temel = S.Kisi(rng)
    kisi = f"sentetik{no}"
    kayitlar = []
    for gun in (1, 2):
        ks = copy.copy(temel)
        ks.sakkad *= rng.uniform(0.85, 1.15)
        ks.kirpma *= rng.uniform(0.85, 1.15)
        ks.gurultu *= rng.uniform(0.8, 1.2)
        ks.taban = rng.uniform(1500, 1800)
        for saat, tur in (("10:00:00", "kalibrasyon"), ("10:05:00", "veri")):
            if tur == "veri":
                ks = copy.copy(ks)
                ks.sakkad *= rng.uniform(0.93, 1.07)
                ks.kirpma *= rng.uniform(0.93, 1.07)
            eog, gyro, et = S.oturum_uret(ks, S.plan_olustur(tur, 10, rng), rng, tur=tur)
            kayitlar.append(dict(eog=eog.astype(float), gyro=gyro.astype(float), etiket=et, lo=np.zeros(len(eog), int),
                                 meta=dict(kisi=kisi, tur=tur, baslangic=f"2000-01-0{gun}T{saat}"),
                                 ad=f"{kisi}_gun{gun}_{tur}"))
    return kayitlar


def _diziler(d):
    return dict(W=np.asarray(d["W"], np.float32).reshape(-1, E.PENCERE),
                G=np.asarray(d["G"], np.float32).reshape(-1, E.PENCERE),
                y=np.asarray(d["y"], dtype=int), grup=np.asarray(d["grup"], dtype=int))


def veri_seti(kayit_yollari, sentetik_kisi=0, tohum=0, yazdir=print):
    """Her oturumun pencereleri iki kez çıkarılır:
        egitim  oturumun kendi etiketlerinden hesaplanan kalibrasyonla (en temiz örnekler, eğitimde kullanılır)
        test    cihazın gerçek kullanımdaki gibi aynı gün yapılan kalibrasyon kaydının değerleriyle (testte
                kullanılır; kalibrasyon kaydının kendisinde ve o gün kalibrasyonu olmayan oturumda kendi etiketleriyle)"""
    kayitlar = []
    for yol in kayit_yollari:
        kayit = V.kayit_oku(yol)
        if kayit_turu(kayit) == "serbest":
            continue                       # yönergesiz kayıtta etiket yok
        sonuc = kayit["meta"].get("sonuc")
        if sonuc in ("iptal", "kalibrasyon_hatasi"):
            # Cihazda yarım kalan ya da kalibrasyonu tutmayan oturum: çoğunlukla yönergeye geç/erken uyulmuştur,
            # etiketlere güvenilmez (2026-12-02'deki ilk denemeler böyleydi).
            yazdir(f"  ATLANDI {kayit['ad']}: cihazda '{sonuc}' bitti")
            continue
        if kayit.get("bosluk"):
            yazdir(f"  {kayit['ad']}: {kayit['bosluk']} Wi-Fi kopukluğu, çevresi kullanılmadı")
        kayitlar.append(kayit)
    rng = np.random.default_rng(tohum)
    for i in range(sentetik_kisi):
        kayitlar += sentetik_kayitlar(i + 1, rng)

    oturumlar = []
    for kayit in kayitlar:
        k, hata = V.kalibrasyon_kayittan(kayit)
        if k is None:
            yazdir(f"  ATLANDI {kayit['ad']}: kalibrasyon çıkarılamadı ({hata})")
            continue
        zaman = kayit_zamani(kayit)
        oturumlar.append(dict(kayit=kayit, ad=kayit["ad"], kisi=kayit["meta"].get("kisi", "?"), tur=kayit_turu(kayit),
                              zaman=zaman, gun=zaman[:10] or "?", kal=k))
    kalibrasyonlar = [o for o in oturumlar if o["tur"] == "kalibrasyon"]

    egitim, test = (dict(W=[], G=[], y=[], grup=[]) for _ in range(2))
    kal_egitim, kal_test, ozet = [], [], []

    def ekle(hedef, pencereler, g):
        for w, gw, s, _, _ in pencereler:
            hedef["W"].append(w)
            hedef["G"].append(gw)
            hedef["y"].append(s)
            hedef["grup"].append(g)

    for o in oturumlar:
        p = V.pencereleri_cikar(o["kayit"], o["kal"])
        if not p:
            yazdir(f"  ATLANDI {o['ad']}: olay bulunamadı")
            continue
        kaynak = o if o["tur"] == "kalibrasyon" else ayni_gun_kalibrasyonu(o, kalibrasyonlar)
        kt = (kaynak or o)["kal"]
        pt = p if kt is o["kal"] else V.pencereleri_cikar(o["kayit"], kt)
        g = len(ozet)
        ekle(egitim, p, g)
        ekle(test, pt, g)
        kal_egitim.append(o["kal"])
        kal_test.append(kt)
        ozet.append(dict(ad=o["ad"], kisi=o["kisi"], gun=o["gun"], tur=o["tur"], baslangic=o["zaman"],
                         pencere=len(p), test_pencere=len(pt), kal=o["kal"].sozluk(),
                         test_kalibrasyonu=None if kaynak is None else ("kendisi" if kaynak is o else kaynak["ad"]),
                         sinif=[int(sum(1 for q in p if q[2] == c)) for c in range(E.SINIF_SAYISI)]))
    if not ozet:
        return None
    return dict(egitim=_diziler(egitim), test=_diziler(test), kal_egitim=kal_egitim, kal_test=kal_test, oturumlar=ozet)


def artir(W, G, y, rng, kat=3):
    """Veri artırma: genlik ölçekleme, zaman kaydırma, gürültü (az veriyle ezberlemeyi azaltır)."""
    Wl, Gl, yl = [W], [G], [y]
    for _ in range(kat):
        olcek = rng.uniform(0.8, 1.2, size=(len(y), 1)).astype(np.float32)
        kay = rng.integers(-4, 5, size=len(y))
        Wa = np.stack([np.roll(w, k) for w, k in zip(W, kay)]) * olcek
        Wa += rng.normal(0, 0.03, size=Wa.shape).astype(np.float32)
        Ga = np.stack([np.roll(g, k) for g, k in zip(G, kay)])
        Wl.append(Wa.astype(np.float32))
        Gl.append(Ga.astype(np.float32))
        yl.append(y)
    return np.concatenate(Wl), np.concatenate(Gl), np.concatenate(yl)


def oznitelikler(W, G):
    return np.stack([E.ozellik_cikar(w, g) for w, g in zip(W, G)])


# ================================================================ modeller
def rf_egit(X, y, tohum):
    from sklearn.ensemble import RandomForestClassifier
    return RandomForestClassifier(n_estimators=30, max_depth=10, min_samples_leaf=2, class_weight="balanced",
                                  random_state=tohum, n_jobs=-1).fit(X, y)


def keras_yukle():
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
    os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")
    import keras
    return keras


def cnn_egit(W, G, y, tohum, epok):
    keras = keras_yukle()
    keras.utils.set_random_seed(tohum)
    X = np.stack([W, G], axis=2)
    karis = np.random.default_rng(tohum).permutation(len(y))
    X, y = X[karis], y[karis]
    sayi = np.bincount(y, minlength=E.SINIF_SAYISI).astype(float)
    agirlik = {c: (len(y) / (E.SINIF_SAYISI * sayi[c]) if sayi[c] else 0.0) for c in range(E.SINIF_SAYISI)}
    model = M.cnn_olustur(keras)
    model.compile(optimizer=keras.optimizers.Adam(1e-3), loss="sparse_categorical_crossentropy", metrics=["accuracy"])
    model.fit(X, y, epochs=epok, batch_size=32, validation_split=0.15, class_weight=agirlik, verbose=0,
              callbacks=[keras.callbacks.EarlyStopping(patience=12, restore_best_weights=True)])
    return model


# ================================================================ değerlendirme
def olc(y, p):
    k = np.zeros((E.SINIF_SAYISI, E.SINIF_SAYISI), dtype=int)
    for a, b in zip(y, p):
        k[a, b] += 1
    duyarlilik, f1 = [], []
    for c in range(E.SINIF_SAYISI):
        tp = k[c, c]
        r = tp / k[c].sum() if k[c].sum() else 0.0
        pr = tp / k[:, c].sum() if k[:, c].sum() else 0.0
        duyarlilik.append(r)
        f1.append(2 * pr * r / (pr + r) if pr + r else 0.0)
    return dict(dogruluk=float(np.trace(k) / max(k.sum(), 1)), makro_f1=float(np.mean(f1)),
                duyarlilik=[float(x) for x in duyarlilik], f1=[float(x) for x in f1], karisiklik=k.tolist(),
                pencere=int(k.sum()))


DEGERLENDIRMELER = {"oturum": "Oturum bazlı", "gun": "Gün bazlı", "kisi": "Kişi bazlı"}


def katlar(veri, tur, tohum):
    """Bir değerlendirmenin katları. Kat = (eğitim indeksleri, test indeksleri, test kümesi): eğitim indeksleri
    veri['egitim']'e, test indeksleri veri[test kümesi]'ne bakar. Bölme oturumlara göre yapılır; bir oturumun bütün
    pencereleri aynı tarafta kalır. Döner: (katlar, açıklama); bu bölme yapılamıyorsa (None, neden)."""
    from sklearn.model_selection import GroupKFold, StratifiedKFold
    ot = veri["oturumlar"]
    grup, test_grup = veri["egitim"]["grup"], veri["test"]["grup"]

    def kat(test_oturumlari):
        return (np.flatnonzero(~np.isin(grup, test_oturumlari)), np.flatnonzero(np.isin(test_grup, test_oturumlari)),
                "test")

    if tur == "oturum":
        if len(ot) < 2:
            skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=tohum)
            return ([(eg, te, "egitim") for eg, te in skf.split(veri["egitim"]["W"], veri["egitim"]["y"])],
                    "tek oturum: tabakalı 5 katlı (iyimser!)")
        n = min(5, len(ot))
        return ([kat(np.unique(grup[te])) for _, te in GroupKFold(n_splits=n).split(grup, groups=grup)],
                f"{n} katlı; model test oturumunu hiç görmedi, aynı günün öbür oturumları eğitimde olabilir")
    anahtar = np.array([f"{o['kisi']} {o['gun']}" if tur == "gun" else o["kisi"] for o in ot])
    degerler = sorted(set(anahtar.tolist()))
    if len(degerler) < 2:
        return None, ("tek kişinin tek günlük kaydı var" if tur == "gun" else "tek kişinin kaydı var")
    aciklama = (f"bir günü dışarıda bırak ({len(degerler)} kişi-gün); o günün elektrot takışı eğitimde yok"
                if tur == "gun" else
                f"bir kişiyi dışarıda bırak ({len(degerler)} kişi); o kişinin hiçbir kaydı eğitimde yok")
    return [kat(np.flatnonzero(anahtar == d)) for d in degerler], aciklama


def capraz_dogrulama(veri, bolumler, epok, tohum, cnn_var=True, yazdir=print):
    """Her katta modeller eğitim pencereleriyle eğitilir, test pencereleriyle sınanır.
    Döner: {yöntem: ölçüler}; hiç test penceresi çıkmadıysa None."""
    rng = np.random.default_rng(tohum)
    A = veri["egitim"]
    gercek, tahmin = [], {k: [] for k in (["kural", "rf", "cnn", "cnn_int8"] if cnn_var else ["kural", "rf"])}
    for f, (eg, te, kume) in enumerate(bolumler):
        if len(eg) == 0 or len(te) == 0:
            yazdir(f"  kat {f + 1}/{len(bolumler)}: atlandı ({'eğitim' if len(eg) == 0 else 'test'} penceresi yok)")
            continue
        T, kal = veri[kume], veri["kal_" + kume]
        Wt, Gt = T["W"][te], T["G"][te]
        gercek += T["y"][te].tolist()
        tahmin["kural"] += [E.kural_sinifla(w, kal[g])[0] for w, g in zip(Wt, T["grup"][te])]
        Wa, Ga, ya = artir(A["W"][eg], A["G"][eg], A["y"][eg], rng)
        rf = M.rf_disa_aktar(rf_egit(oznitelikler(Wa, Ga), ya, tohum))
        tahmin["rf"] += [M.rf_tahmin(rf, x)[0] for x in oznitelikler(Wt, Gt)]
        if cnn_var:
            model = cnn_egit(Wa, Ga, ya, tohum + f, epok)
            tahmin["cnn"] += model.predict(np.stack([Wt, Gt], axis=2), verbose=0).argmax(axis=1).tolist()
            q = M.cnn_disa_aktar(model)
            tahmin["cnn_int8"] += [M.cnn_tahmin(q, w, g)[0] for w, g in zip(Wt, Gt)]
        yazdir(f"  kat {f + 1}/{len(bolumler)}: eğitim {len(eg)}, test {len(te)} pencere")
    if not gercek:
        return None
    y = np.asarray(gercek, dtype=int)
    return {k: olc(y, np.asarray(v, dtype=int)) for k, v in tahmin.items()}


# ================================================================ rapor
def karisiklik_ciz(k, baslik, yol):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    k = np.asarray(k)
    oran = k / np.maximum(k.sum(axis=1, keepdims=True), 1)
    fig, ax = plt.subplots(figsize=(4.2, 3.6), dpi=120)
    ax.imshow(oran, cmap="Blues", vmin=0, vmax=1)
    adlar = ["dinlenme", "sol", "sağ", "çift"]
    ax.set_xticks(range(4), adlar)
    ax.set_yticks(range(4), adlar)
    ax.set_xlabel("Tahmin")
    ax.set_ylabel("Gerçek")
    ax.set_title(baslik, fontsize=10)
    for i in range(4):
        for j in range(4):
            ax.text(j, i, str(k[i, j]), ha="center", va="center", color="white" if oran[i, j] > 0.5 else "black")
    fig.tight_layout()
    fig.savefig(yol)
    plt.close(fig)


YONTEM_ADI = {"kural": "Kural tabanlı", "rf": "Random Forest (cihazdaki hali)", "cnn": "1D-CNN (float32)",
              "cnn_int8": "1D-CNN (int8, cihazdaki hali)"}
YONTEM_KISA = {"kural": "Kural", "rf": "Random Forest", "cnn": "1D-CNN float32", "cnn_int8": "1D-CNN int8"}


def sonuc_tablosu(sonuc):
    s = ["| Yöntem | Doğruluk | Makro F1 | Dinlenme | Sol | Sağ | Çift |", "|---|---|---|---|---|---|---|"]
    for k, v in sonuc.items():
        d = v["duyarlilik"]
        s.append(f"| {YONTEM_ADI[k]} | %{100 * v['dogruluk']:.1f} | {v['makro_f1']:.3f} | %{100 * d[0]:.0f} | "
                 f"%{100 * d[1]:.0f} | %{100 * d[2]:.0f} | %{100 * d[3]:.0f} |")
    return s


def rapor_md(r):
    v = r["veri"]
    kal_sayi = sum(1 for o in v["oturumlar"] if o["tur"] == "kalibrasyon")
    s = [f"# Model eğitimi raporu ({r['tarih']})", "",
         f"Veri: {v['oturum']} oturum ({kal_sayi} kalibrasyon, {v['oturum'] - kal_sayi} veri toplama), {v['kisi']} kişi, "
         f"{v['gun']} kişi-gün, {v['pencere']} pencere (dinlenme {v['sinif'][0]}, sol {v['sinif'][1]}, "
         f"sağ {v['sinif'][2]}, çift {v['sinif'][3]})." + (" **SENTETİK VERİ İÇERİR.**" if v["sentetik"] else ""), "",
         "Normalleştirme: eğitim pencereleri her oturumun kendi etiketlerinden hesaplanan kalibrasyonla çıkarıldı. "
         "Test pencereleri, cihazın gerçek kullanımdaki gibi aynı gün yapılan kalibrasyon kaydının değerleriyle çıkarıldı"
         + (f"; aynı gün kalibrasyon kaydı olmayan {len(v['kalibrasyonsuz'])} oturumda kendi etiketleri kullanıldı "
            "(bu oturumlarda sonuç iyimser)." if v["kalibrasyonsuz"] else "."), ""]
    for b in r["sonuclar"].values():
        s += [f"## {b['baslik']}", ""]
        if not b["sonuc"]:
            s += [f"Yapılamadı: {b['aciklama']}.", ""]
            continue
        test = next(iter(b["sonuc"].values()))["pencere"]
        s += [f"{b['aciklama'][:1].upper()}{b['aciklama'][1:]}. Test: {test} pencere.", ""] + sonuc_tablosu(b["sonuc"])
        s.append("")
    olcut = r["sonuclar"][r["secim_olcutu"]]["baslik"].lower()
    s += ["Sınıf sütunları: o sınıfın doğru tanınma oranı (duyarlılık).", "",
          f"Seçilen model: **{r['secilen']}** ("
          + (f"{olcut} makro F1'e göre" if r["otomatik"] else "elle seçildi") + f") — {r['model_bilgi']}"]
    if r.get("boyut"):
        b = r["boyut"]
        s.append(f"Boyut: Random Forest {b.get('rf_bayt', 0) / 1024:.1f} KB; CNN {b.get('cnn_parametre', 0)} parametre, "
                 f"float32 {b.get('cnn_float_bayt', 0) / 1024:.1f} KB → int8 {b.get('cnn_int8_bayt', 0) / 1024:.1f} KB.")
    s += ["", "## Oturumlar", "",
          "| Oturum | Kişi | Gün | Tür | Pencere (eğitim / test) | Testte kullanılan kalibrasyon |", "|---|---|---|---|---|---|"]
    for o in v["oturumlar"]:
        s.append(f"| {o['ad']} | {o['kisi']} | {o['gun']} | {o['tur']} | {o['pencere']} / {o['test_pencere']} | "
                 f"{o['test_kalibrasyonu'] or 'yok (kendi etiketleri)'} |")
    return "\n".join(s) + "\n"


# ================================================================ ana akış
def egit(kayit_klasoru, model_turu="otomatik", sentetik_kisi=0, epok=80, tohum=0, aktar=True, model_h=None,
         rapor_klasoru=None, yazdir=print):
    t0 = time.time()
    model_h = model_h or ayarlar.MODEL_H
    rapor_klasoru = rapor_klasoru or ayarlar.MODEL_KLASORU
    os.makedirs(rapor_klasoru, exist_ok=True)
    yollar = V.kayitlari_listele(kayit_klasoru)
    yazdir(f"{len(yollar)} kayıt bulundu ({kayit_klasoru})" + (f", +{sentetik_kisi} sentetik kişi" if sentetik_kisi else ""))
    veri = veri_seti(yollar, sentetik_kisi, tohum, yazdir)
    if veri is None or len(np.unique(veri["egitim"]["y"])) < E.SINIF_SAYISI:
        raise SystemExit("Eğitim için yeterli veri yok: önce panelden 'Veri toplama' ile en az bir oturum kaydet "
                         "(her sınıftan örnek gerekli).")
    A, ot = veri["egitim"], veri["oturumlar"]
    sinif = np.bincount(A["y"], minlength=E.SINIF_SAYISI).tolist()
    kisi_sayisi = len({o["kisi"] for o in ot})
    gun_sayisi = len({(o["kisi"], o["gun"]) for o in ot})
    kalibrasyonsuz = [o["ad"] for o in ot if o["test_kalibrasyonu"] is None]
    yazdir(f"Pencereler: {len(A['y'])} (dinlenme {sinif[0]}, sol {sinif[1]}, sağ {sinif[2]}, çift {sinif[3]}); "
           f"{len(ot)} oturum, {kisi_sayisi} kişi, {gun_sayisi} kişi-gün")
    if kalibrasyonsuz:
        yazdir(f"  Aynı gün kalibrasyon kaydı yok, testte kendi etiketleriyle: {', '.join(kalibrasyonsuz)}")

    cnn_var = model_turu in ("otomatik", "cnn")
    sonuclar = {}
    for tur, baslik in DEGERLENDIRMELER.items():
        bolumler, aciklama = katlar(veri, tur, tohum)
        if bolumler is None:
            yazdir(f"\n{baslik}: yapılamadı ({aciklama})")
            sonuclar[tur] = dict(baslik=baslik, aciklama=aciklama, sonuc=None)
            continue
        yazdir(f"\n{baslik}: {aciklama}")
        s = capraz_dogrulama(veri, bolumler, epok, tohum, cnn_var, yazdir)
        sonuclar[tur] = dict(baslik=baslik, aciklama=aciklama if s else "test penceresi çıkmadı", sonuc=s)
        if s:
            yazdir("  Yöntem                          Doğruluk  Makro-F1")
            for k, v in s.items():
                yazdir(f"  {YONTEM_ADI[k]:30s} %{100 * v['dogruluk']:5.1f}    {v['makro_f1']:.3f}")
    olcut = "gun" if sonuclar["gun"]["sonuc"] else "oturum"
    sonuc = sonuclar[olcut]["sonuc"]
    if sonuc is None:
        raise SystemExit("Değerlendirme yapılamadı: test penceresi çıkmadı.")

    if model_turu == "otomatik":
        secilen = "cnn" if cnn_var and sonuc["cnn_int8"]["makro_f1"] >= sonuc["rf"]["makro_f1"] else "rf"
    else:
        secilen = model_turu
    anahtar = "cnn_int8" if secilen == "cnn" else "rf"

    # Son model: bütün veriyle eğitilir
    rng = np.random.default_rng(tohum)
    Wa, Ga, ya = artir(A["W"], A["G"], A["y"], rng)
    boyut = {}
    rf_m = M.rf_disa_aktar(rf_egit(oznitelikler(Wa, Ga), ya, tohum))
    boyut["rf_bayt"] = M.rf_boyut(rf_m)
    cnn_m = None
    if cnn_var:
        model = cnn_egit(Wa, Ga, ya, tohum, epok)
        cnn_m = M.cnn_disa_aktar(model)
        boyut["cnn_parametre"] = int(model.count_params())
        boyut["cnn_float_bayt"] = int(model.count_params()) * 4
        boyut["cnn_int8_bayt"] = int(M.cnn_boyut(cnn_m))
        model.save(os.path.join(rapor_klasoru, "cnn.keras"))
    d = sonuc[anahtar]
    bilgi = (f"{'1D-CNN' if secilen == 'cnn' else 'Random Forest'}, {len(ot)} oturum, "
             f"{'gun' if olcut == 'gun' else 'oturum'} bazli dogruluk %{100 * d['dogruluk']:.1f}")
    if sentetik_kisi:
        bilgi += ", SENTETIK veri"
    if aktar:
        M.model_h_yaz(model_h, secilen, cnn_m if secilen == "cnn" else rf_m, bilgi)
        yazdir(f"\nmodel.h yazıldı: {model_h}\n→ PlatformIO'da als/cihaz projesini derleyip cihaza yükle.")

    rapor = dict(tarih=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                 degerlendirme=f"{sonuclar[olcut]['baslik'].lower()}: {sonuclar[olcut]['aciklama']}",
                 veri=dict(oturum=len(ot), kisi=kisi_sayisi, gun=gun_sayisi, pencere=int(len(A["y"])), sinif=sinif,
                           sentetik=sentetik_kisi, kalibrasyonsuz=kalibrasyonsuz, oturumlar=ot),
                 sonuc=sonuc, sonuclar=sonuclar, secim_olcutu=olcut, otomatik=model_turu == "otomatik",
                 secilen=secilen, model_bilgi=bilgi, boyut=boyut, aktarildi=aktar, sure_sn=round(time.time() - t0, 1))
    with open(os.path.join(rapor_klasoru, "rapor.json"), "w", encoding="utf-8") as f:
        json.dump(rapor, f, ensure_ascii=False, indent=2)
    with open(os.path.join(rapor_klasoru, "rapor.md"), "w", encoding="utf-8") as f:
        f.write(rapor_md(rapor))
    for ad in os.listdir(rapor_klasoru):            # önceki eğitimin resimleri panelde karışmasın
        if ad.startswith("karisiklik_") and ad.endswith(".png"):
            os.remove(os.path.join(rapor_klasoru, ad))
    for tur, b in sonuclar.items():
        for k, v in (b["sonuc"] or {}).items():
            karisiklik_ciz(v["karisiklik"], f"{b['baslik']}: {YONTEM_KISA[k]}",
                           os.path.join(rapor_klasoru, f"karisiklik_{tur}_{k}.png"))
    yazdir(f"Rapor: {os.path.join(rapor_klasoru, 'rapor.md')}  ({rapor['sure_sn']} sn)")
    return rapor


def main():
    a = argparse.ArgumentParser(description="ALS göz hareketi modelini eğit ve cihaza aktar")
    a.add_argument("--kayitlar", default=ayarlar.KAYIT_KLASORU)
    a.add_argument("--model", choices=["otomatik", "rf", "cnn"], default="otomatik")
    a.add_argument("--sentetik", type=int, default=0, help="eklenecek sentetik kişi sayısı (deneme için)")
    a.add_argument("--epok", type=int, default=80)
    a.add_argument("--tohum", type=int, default=0)
    a.add_argument("--aktarma", action="store_true", help="model.h'ı değiştirme")
    a.add_argument("--cikti", default=None, help="model.h yolu (varsayılan: ../cihaz/include/model.h)")
    a.add_argument("--rapor", default=None, help="rapor klasörü (varsayılan: veri/model)")
    g = a.parse_args()
    egit(g.kayitlar, g.model, g.sentetik, g.epok, g.tohum, not g.aktarma, g.cikti, g.rapor)


if __name__ == "__main__":
    main()
