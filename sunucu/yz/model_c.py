"""Eğitilen modeli cihaza aktarma (TinyML): model.h üretimi + cihazdaki hesabın Python karşılığı.

Random Forest: her ağacın düğümleri (öznitelik, eşik, sol/sağ çocuk) ve yaprak olasılıkları (x255) dizilere
yazılır. 1D-CNN: Keras ağırlıkları katman başına tek ölçekle int8'e çevrilir (flaşta 4 kat küçük), cihaz
açılışta float'a geri çevirir. Buradaki rf_tahmin / cnn_tahmin cihazdaki C koduyla AYNI hesabı yapar;
böylece "cihazda çalışacak hali" bilgisayarda değerlendirilebilir.
"""
import datetime

import numpy as np

from . import eog_isleme as E

# CNN mimarisi (siniflandirici.h ile aynı katman sırası; boyutlar model.h'a yazılır)
CNN = dict(K1=7, F1=8, H1=3, K2=5, F2=16, H2=2, K3=5, F3=16, H3=5, D1=16)


# ================================================================ Random Forest
def rf_disa_aktar(rf):
    """scikit-learn RandomForestClassifier → düz diziler."""
    kok, oz, esik, sol, sag, yaprak = [], [], [], [], [], []
    siniflar = [int(c) for c in rf.classes_]
    for agac in rf.estimators_:
        t = agac.tree_
        ofset = len(oz)
        kok.append(ofset)
        for d in range(t.node_count):
            if t.children_left[d] == -1:
                v = np.zeros(E.SINIF_SAYISI)
                ham = t.value[d][0]
                for j, c in enumerate(siniflar):
                    v[c] = ham[j]
                p = v / v.sum() if v.sum() > 0 else np.full(E.SINIF_SAYISI, 1 / E.SINIF_SAYISI)
                oz.append(-1)
                esik.append(0.0)
                sol.append(len(yaprak))
                sag.append(0)
                yaprak.append([int(round(x * 255)) for x in p])
            else:
                oz.append(int(t.feature[d]))
                esik.append(float(t.threshold[d]))
                sol.append(ofset + int(t.children_left[d]))
                sag.append(ofset + int(t.children_right[d]))
    if len(oz) > 65535 or len(yaprak) > 65535:
        raise ValueError("Orman cihaz için çok büyük: ağaç sayısını ya da derinliği azalt")
    return dict(kok=kok, oz=oz, esik=np.asarray(esik, dtype=np.float32), sol=sol, sag=sag,
                yaprak=np.asarray(yaprak, dtype=np.uint8))


def rf_tahmin(m, oz):
    """Cihazdaki modelSinifla (MODEL_TURU 1) ile aynı hesap. Döner: (sınıf, olasılıklar)"""
    oz = np.asarray(oz, dtype=np.float32)
    top = np.zeros(E.SINIF_SAYISI)
    for k in m["kok"]:
        d = k
        while m["oz"][d] >= 0:
            d = m["sol"][d] if oz[m["oz"][d]] <= m["esik"][d] else m["sag"][d]
        y = m["yaprak"][m["sol"][d]].astype(float)
        s = y.sum() or 1.0
        top += y / s
    olas = top / len(m["kok"])
    return int(np.argmax(olas)), olas


def rf_boyut(m):
    n, l = len(m["oz"]), len(m["yaprak"])
    return n * (1 + 4 + 2 + 2) + l * 4 + len(m["kok"]) * 2


# ================================================================ 1D-CNN
def cnn_olustur(keras):
    """Keras modeli. siniflandirici.h'daki C kodu bu katman sırasını varsayar."""
    c = CNN
    L = keras.layers
    model = keras.Sequential([
        keras.Input(shape=(E.PENCERE, 2)),
        L.Conv1D(c["F1"], c["K1"], padding="same", activation="relu"),
        L.MaxPooling1D(c["H1"]),
        L.Conv1D(c["F2"], c["K2"], padding="same", activation="relu"),
        L.MaxPooling1D(c["H2"]),
        L.Conv1D(c["F3"], c["K3"], padding="same", activation="relu"),
        L.MaxPooling1D(c["H3"]),
        L.Flatten(),
        L.Dropout(0.3),
        L.Dense(c["D1"], activation="relu"),
        L.Dense(E.SINIF_SAYISI, activation="softmax"),
    ])
    return model


def _nicemle(w):
    w = np.asarray(w, dtype=np.float32)
    olcek = float(np.abs(w).max()) / 127.0 or 1e-8
    q = np.clip(np.round(w / olcek), -127, 127).astype(np.int8)
    return q, olcek


def cnn_disa_aktar(model):
    """Keras ağırlıkları → int8 + ölçek (katman başına)."""
    katmanlar = [k for k in model.layers if k.get_weights()]
    if len(katmanlar) != 5:
        raise ValueError("Beklenmeyen CNN mimarisi")
    m = {}
    for ad, k in zip(["1", "2", "3", "d1", "d2"], katmanlar):
        W, b = k.get_weights()
        q, s = _nicemle(W)
        m["W" + ad + "q"], m["W" + ad + "s"], m["B" + ad] = q, s, np.asarray(b, dtype=np.float32)
    return m


def _evrisim(x, W, b):
    K = W.shape[0]
    pad = (K - 1) // 2
    L = x.shape[0]
    xp = np.zeros((L + 2 * pad, x.shape[1]), dtype=np.float32)
    xp[pad:pad + L] = x
    y = np.tile(b, (L, 1)).astype(np.float32)
    for k in range(K):
        y += xp[k:k + L] @ W[k]
    return np.maximum(y, 0)


def _havuz(x, P):
    Lo = x.shape[0] // P
    return x[:Lo * P].reshape(Lo, P, -1).max(axis=1)


def cnn_tahmin(m, w, gw):
    """Cihazdaki modelSinifla (MODEL_TURU 2) ile aynı hesap (int8'den çözülmüş ağırlıklarla)."""
    c = CNN
    x = np.stack([np.asarray(w, np.float32), np.asarray(gw, np.float32)], axis=1)
    cz = lambda a: (m[a + "q"].astype(np.float32) * np.float32(m[a + "s"]))
    x = _havuz(_evrisim(x, cz("W1"), m["B1"]), c["H1"])
    x = _havuz(_evrisim(x, cz("W2"), m["B2"]), c["H2"])
    x = _havuz(_evrisim(x, cz("W3"), m["B3"]), c["H3"])
    x = x.reshape(-1)
    x = np.maximum(x @ cz("Wd1") + m["Bd1"], 0)
    z = x @ cz("Wd2") + m["Bd2"]
    e = np.exp(z - z.max())
    olas = e / e.sum()
    return int(np.argmax(olas)), olas


def cnn_parametre(m):
    return sum(m[k].size for k in m if k.endswith("q")) + sum(m[k].size for k in m if k.startswith("B"))


def cnn_boyut(m):
    return sum(m[k].size for k in m if k.endswith("q")) + 4 * sum(m[k].size for k in m if k.startswith("B"))


# ================================================================ model.h yazımı
def _dizi(tur, ad, veri, satir=16, bicim="{}"):
    veri = list(np.asarray(veri).reshape(-1))
    parcalar = []
    for i in range(0, len(veri), satir):
        parcalar.append("    " + ", ".join(bicim.format(v) for v in veri[i:i + satir]))
    return f"static const {tur} {ad}[{len(veri)}] = {{\n" + ",\n".join(parcalar) + "\n};\n"


def _f(x):
    s = f"{float(x):.9g}"   # 9 hane: float32 birebir geri okunur (8 hanede eşik 1 basamak kayabiliyor)
    if "e" not in s and "." not in s:
        s += ".0"
    return s + "f"


def model_h_metni(tur, m, bilgi):
    tarih = datetime.date.today().isoformat()
    bas = ("// model.h — als/sunucu/egit.py tarafından OTOMATİK üretildi, elle değiştirme.\n"
           f"// {bilgi} ({tarih})\n#pragma once\n#include <stdint.h>\n")
    if tur == "rf":
        s = bas + (f"#define MODEL_TURU 1\n#define MODEL_ADI \"rf\"\n#define MODEL_BILGI \"{bilgi}\"\n"
                   f"#define RF_AGAC_SAYISI {len(m['kok'])}\n\n")
        s += _dizi("uint16_t", "rfKok", m["kok"])
        s += _dizi("int8_t", "rfOz", m["oz"], 24)
        esik = [_f(v) for v in m["esik"]]
        s += f"static const float rfEsik[{len(esik)}] = {{\n"
        s += ",\n".join("    " + ", ".join(esik[i:i + 6]) for i in range(0, len(esik), 6)) + "\n};\n"
        s += _dizi("uint16_t", "rfSol", m["sol"])
        s += _dizi("uint16_t", "rfSag", m["sag"])
        s += f"static const uint8_t rfYaprak[{len(m['yaprak'])}][4] = {{\n"
        s += ",\n".join("    {" + ", ".join(str(int(v)) for v in r) + "}" for r in m["yaprak"]) + "\n};\n"
        return s
    if tur == "cnn":
        c = CNN
        s = bas + f"#define MODEL_TURU 2\n#define MODEL_ADI \"cnn\"\n#define MODEL_BILGI \"{bilgi}\"\n"
        for k, v in c.items():
            s += f"#define CNN_{k} {v}\n"
        s += "\n"
        for ad in ["1", "2", "3", "d1", "d2"]:
            s += _dizi("int8_t", f"cnnW{ad}q", m[f"W{ad}q"], 24)
            s += f"static const float cnnW{ad}s = {_f(m[f'W{ad}s'])};\n"
            b = m[f"B{ad}"]
            s += f"static const float cnnB{ad}[{b.size}] = {{" + ", ".join(_f(v) for v in b) + "};\n\n"
        return s
    raise ValueError(tur)


def model_h_yaz(yol, tur, m, bilgi):
    with open(yol, "w", encoding="utf-8", newline="\n") as f:
        f.write(model_h_metni(tur, m, bilgi))


def bos_model_h_metni():
    return ("// model.h — als/sunucu/egit.py tarafından OTOMATİK üretilir, elle değiştirme.\n"
            "#pragma once\n#define MODEL_TURU  0\n#define MODEL_ADI   \"yok\"\n#define MODEL_BILGI \"Henuz egitilmedi\"\n")
