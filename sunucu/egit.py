"""Model eğitimi: kural tabanlı ↔ Random Forest ↔ 1D-CNN karşılaştırması ve en iyisinin cihaza aktarılması.

Kullanım (als/sunucu klasöründe; egit.bat aynı şeyi yapar):
    python egit.py                    veri/kayitlar içindeki bütün kayıtlarla
    python egit.py --model cnn        CNN'i seç (varsayılan: en yüksek makro-F1 hangisindeyse)
    python egit.py --sentetik 6       DENEME: 6 sentetik kişi ekle (gerçek veri yoksa boru hattını sınamak için)
    python egit.py --aktarma          sadece karşılaştır, model.h'a dokunma

Değerlendirme: kayıtlar oturum (gün) bazında ayrılır; model hiç görmediği bir oturumda test edilir
(farklı günlerde alınan kayıtlarla test). Her yöntem aynı pencerelerle sınanır.
Çıktılar: ../cihaz/include/model.h (cihaza yüklenecek model), veri/model/rapor.json, rapor.md, *.png
"""
import argparse
import datetime
import json
import os
import sys
import time

import numpy as np

KLASOR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, KLASOR)
import ayarlar  # noqa: E402
from yz import eog_isleme as E, model_c as M, sentetik as S, veri as V  # noqa: E402


# ================================================================ veri seti
def veri_seti(kayit_yollari, sentetik_kisi=0, tohum=0, yazdir=print):
    W, G, y, grup, kisi, kal = [], [], [], [], [], []
    oturumlar = []

    def ekle(kayit, ad, kisi_adi):
        k, hata = V.kalibrasyon_kayittan(kayit)
        if k is None:
            yazdir(f"  ATLANDI {ad}: kalibrasyon çıkarılamadı ({hata})")
            return
        p = V.pencereleri_cikar(kayit, k)
        if not p:
            yazdir(f"  ATLANDI {ad}: olay bulunamadı")
            return
        g = len(oturumlar)
        oturumlar.append(dict(ad=ad, kisi=kisi_adi, pencere=len(p), kal=k.sozluk(),
                              sinif=[int(sum(1 for q in p if q[2] == c)) for c in range(E.SINIF_SAYISI)]))
        kal.append(k)
        for w, gw, s, _, _ in p:
            W.append(w)
            G.append(gw)
            y.append(s)
            grup.append(g)
            kisi.append(kisi_adi)

    for yol in kayit_yollari:
        kayit = V.kayit_oku(yol)
        if kayit["meta"].get("tur") == "serbest":
            continue                       # yönergesiz kayıtta etiket yok
        sonuc = kayit["meta"].get("sonuc")
        if sonuc in ("iptal", "kalibrasyon_hatasi"):
            # Cihazda yarım kalan ya da kalibrasyonu tutmayan oturum: çoğunlukla yönergeye geç/erken uyulmuştur,
            # etiketlere güvenilmez (2026-12-02'deki ilk denemeler böyleydi).
            yazdir(f"  ATLANDI {kayit['ad']}: cihazda '{sonuc}' bitti")
            continue
        if kayit.get("bosluk"):
            yazdir(f"  {kayit['ad']}: {kayit['bosluk']} Wi-Fi kopukluğu, çevresi kullanılmadı")
        ekle(kayit, kayit["ad"], kayit["meta"].get("kisi", "?"))
    rng = np.random.default_rng(tohum)
    for i in range(sentetik_kisi):
        ks = S.Kisi(rng)
        for o in range(2):                 # her sentetik kişi için iki "gün"
            eog, gyro, et = S.oturum_uret(ks, S.plan_olustur("veri", 10, rng), rng)
            kayit = dict(eog=eog.astype(float), gyro=gyro.astype(float), etiket=et, lo=np.zeros(len(eog), int))
            ekle(kayit, f"sentetik{i + 1}_{o + 1}", f"sentetik{i + 1}")
    if not y:
        return None
    return dict(W=np.asarray(W, np.float32), G=np.asarray(G, np.float32), y=np.asarray(y), grup=np.asarray(grup),
                kisi=np.asarray(kisi), kal=kal, oturumlar=oturumlar)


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
                duyarlilik=[float(x) for x in duyarlilik], f1=[float(x) for x in f1], karisiklik=k.tolist())


def katlar(veri, tohum):
    from sklearn.model_selection import GroupKFold, StratifiedKFold
    gruplar = np.unique(veri["grup"])
    if len(gruplar) >= 2:
        n = min(5, len(gruplar))
        return list(GroupKFold(n_splits=n).split(veri["W"], veri["y"], veri["grup"])), f"oturum bazlı {n} katlı"
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=tohum)
    return list(skf.split(veri["W"], veri["y"])), "tek oturum: tabakalı 5 katlı (iyimser!)"


def capraz_dogrulama(veri, epok, tohum, cnn_var=True, yazdir=print):
    rng = np.random.default_rng(tohum)
    N = len(veri["y"])
    tahmin = {"kural": np.zeros(N, int), "rf": np.zeros(N, int), "cnn": np.zeros(N, int), "cnn_int8": np.zeros(N, int)}
    for i in range(N):
        tahmin["kural"][i] = E.kural_sinifla(veri["W"][i], veri["kal"][veri["grup"][i]])[0]
    bolumler, aciklama = katlar(veri, tohum)
    yazdir(f"Çapraz doğrulama: {aciklama}")
    for f, (eg, te) in enumerate(bolumler):
        Wa, Ga, ya = artir(veri["W"][eg], veri["G"][eg], veri["y"][eg], rng)
        rf = rf_egit(oznitelikler(Wa, Ga), ya, tohum)
        m = M.rf_disa_aktar(rf)
        Xte = oznitelikler(veri["W"][te], veri["G"][te])
        for j, x in zip(te, Xte):
            tahmin["rf"][j] = M.rf_tahmin(m, x)[0]
        if cnn_var:
            model = cnn_egit(Wa, Ga, ya, tohum + f, epok)
            p = model.predict(np.stack([veri["W"][te], veri["G"][te]], axis=2), verbose=0)
            tahmin["cnn"][te] = p.argmax(axis=1)
            q = M.cnn_disa_aktar(model)
            for j in te:
                tahmin["cnn_int8"][j] = M.cnn_tahmin(q, veri["W"][j], veri["G"][j])[0]
        yazdir(f"  kat {f + 1}/{len(bolumler)}: test {len(te)} pencere")
    sonuc = {k: olc(veri["y"], v) for k, v in tahmin.items() if cnn_var or not k.startswith("cnn")}
    return sonuc, aciklama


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


def rapor_md(r):
    s = [f"# Model eğitimi raporu ({r['tarih']})", "",
         f"Veri: {r['veri']['oturum']} oturum, {r['veri']['kisi']} kişi, {r['veri']['pencere']} pencere "
         f"(dinlenme {r['veri']['sinif'][0]}, sol {r['veri']['sinif'][1]}, sağ {r['veri']['sinif'][2]}, "
         f"çift {r['veri']['sinif'][3]}).", f"Değerlendirme: {r['degerlendirme']}.", "",
         "| Yöntem | Doğruluk | Makro F1 | Dinlenme | Sol | Sağ | Çift |", "|---|---|---|---|---|---|---|"]
    for k, v in r["sonuc"].items():
        d = v["duyarlilik"]
        s.append(f"| {YONTEM_ADI[k]} | %{100 * v['dogruluk']:.1f} | {v['makro_f1']:.3f} | %{100 * d[0]:.0f} | "
                 f"%{100 * d[1]:.0f} | %{100 * d[2]:.0f} | %{100 * d[3]:.0f} |")
    s += ["", "Sınıf sütunları: o sınıfın doğru tanınma oranı (duyarlılık).", "",
          f"Seçilen model: **{r['secilen']}** — {r['model_bilgi']}"]
    if r.get("boyut"):
        b = r["boyut"]
        s.append(f"Boyut: Random Forest {b.get('rf_bayt', 0) / 1024:.1f} KB; CNN {b.get('cnn_parametre', 0)} parametre, "
                 f"float32 {b.get('cnn_float_bayt', 0) / 1024:.1f} KB → int8 {b.get('cnn_int8_bayt', 0) / 1024:.1f} KB.")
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
    if veri is None or len(np.unique(veri["y"])) < E.SINIF_SAYISI:
        raise SystemExit("Eğitim için yeterli veri yok: önce panelden 'Veri toplama' ile en az bir oturum kaydet "
                         "(her sınıftan örnek gerekli).")
    sinif = np.bincount(veri["y"], minlength=E.SINIF_SAYISI).tolist()
    yazdir(f"Pencereler: {len(veri['y'])} (dinlenme {sinif[0]}, sol {sinif[1]}, sağ {sinif[2]}, çift {sinif[3]})")

    cnn_var = model_turu in ("otomatik", "cnn")
    sonuc, aciklama = capraz_dogrulama(veri, epok, tohum, cnn_var, yazdir)
    yazdir("\nYöntem                          Doğruluk  Makro-F1")
    for k, v in sonuc.items():
        yazdir(f"  {YONTEM_ADI[k]:30s} %{100 * v['dogruluk']:5.1f}    {v['makro_f1']:.3f}")

    if model_turu == "otomatik":
        secilen = "cnn" if cnn_var and sonuc["cnn_int8"]["makro_f1"] >= sonuc["rf"]["makro_f1"] else "rf"
    else:
        secilen = model_turu
    anahtar = "cnn_int8" if secilen == "cnn" else "rf"

    # Son model: bütün veriyle eğitilir
    rng = np.random.default_rng(tohum)
    Wa, Ga, ya = artir(veri["W"], veri["G"], veri["y"], rng)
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
        os.makedirs(rapor_klasoru, exist_ok=True)
        model.save(os.path.join(rapor_klasoru, "cnn.keras"))
    kisi_sayisi = len(set(veri["kisi"].tolist()))
    d = sonuc[anahtar]
    bilgi = (f"{'1D-CNN' if secilen == 'cnn' else 'Random Forest'}, {len(veri['oturumlar'])} oturum, "
             f"dogruluk %{100 * d['dogruluk']:.1f}")
    if sentetik_kisi:
        bilgi += ", SENTETIK veri"
    if aktar:
        M.model_h_yaz(model_h, secilen, cnn_m if secilen == "cnn" else rf_m, bilgi)
        yazdir(f"\nmodel.h yazıldı: {model_h}\n→ PlatformIO'da als/cihaz projesini derleyip cihaza yükle.")

    rapor = dict(tarih=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), degerlendirme=aciklama,
                 veri=dict(oturum=len(veri["oturumlar"]), kisi=kisi_sayisi, pencere=int(len(veri["y"])), sinif=sinif,
                           sentetik=sentetik_kisi, oturumlar=veri["oturumlar"]),
                 sonuc=sonuc, secilen=secilen, model_bilgi=bilgi, boyut=boyut, aktarildi=aktar,
                 sure_sn=round(time.time() - t0, 1))
    with open(os.path.join(rapor_klasoru, "rapor.json"), "w", encoding="utf-8") as f:
        json.dump(rapor, f, ensure_ascii=False, indent=2)
    with open(os.path.join(rapor_klasoru, "rapor.md"), "w", encoding="utf-8") as f:
        f.write(rapor_md(rapor))
    for k, v in sonuc.items():
        karisiklik_ciz(v["karisiklik"], YONTEM_ADI[k], os.path.join(rapor_klasoru, f"karisiklik_{k}.png"))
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
    g = a.parse_args()
    egit(g.kayitlar, g.model, g.sentetik, g.epok, g.tohum, not g.aktarma, g.cikti)


if __name__ == "__main__":
    main()
