"""Paneldeki kayıt görüntüleyici için bir kaydın sinyali ve deneme deneme ölçümleri.

Her yönergeli deneme (sağa bak, çift kırp...) için cihazın kalibrasyonda yaptığı ölçümün aynısı yapılır:
taban = denemeden önceki 0.5 sn'nin ortalaması, tepe = "ilk sapma" (bakışta sadece ilk 1.5 sn'de).
Böylece panelde hangi denemenin yanlış ölçüldüğü / ters çıktığı görülür.
"""
import os

import numpy as np

import ayarlar
from yz import eog_isleme as E
from yz import veri as V

ONCE = 50          # denemeden önceki taban penceresi (0.5 sn)


def _bloklar(maske):
    """True olan ardışık bölgeler: [[baş, son], ...]"""
    m = np.asarray(maske, dtype=np.int8)
    if not len(m):
        return []
    d = np.diff(np.concatenate(([0], m, [0])))
    return [[int(a), int(b)] for a, b in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1))]


def kayit_gorunumu(ad):
    yol = os.path.join(ayarlar.KAYIT_KLASORU, ad + ".csv")
    if not os.path.exists(yol):
        return None
    k = V.kayit_oku(yol)
    eog = k["eog"]
    denemeler, gurultuler = [], []
    for bas, son, et in V.eylem_bloklari(k["etiket"]):
        if bas < ONCE:
            continue
        taban = float(np.mean(eog[bas - ONCE:bas]))
        d = eog[bas:son] - taban
        kopuk = float(np.mean(k["lo"][bas:son])) if son > bas else 0.0
        if et == "dinlen":
            g = float(E.gurbuz_std(d))
            gurultuler.append(g)
            denemeler.append(dict(et=et, bas=bas, son=son, taban=round(taban, 1), gurultu=round(g, 1),
                                  kopuk=round(kopuk, 2)))
            continue
        olcum = min(len(d), E.BAKIS_OLCUM) if et in ("sol", "sag") else len(d)
        tepe, yer = E.ilk_sapma(d, 0, olcum, 0.5)
        denemeler.append(dict(et=et, bas=bas, son=son, taban=round(taban, 1), tepe=round(float(tepe), 1),
                              yer=int(yer), olcum=int(olcum), kopuk=round(kopuk, 2)))

    kal, hata = V.kalibrasyon_kayittan(k)
    lo = np.asarray(k["lo"]) != 0
    return dict(
        ad=ad, meta=k["meta"], fs=100, eog=[int(round(x)) for x in eog],
        bloklar=[[int(a), int(b), et] for a, b, et in V.eylem_bloklari(k["etiket"])],
        kopuk=_bloklar(lo), bosluk=int(k["bosluk"]), kopuk_orani=round(float(lo.mean()), 3) if len(lo) else 0,
        denemeler=denemeler,
        kal=dict(sakkad=round(kal.sakkad, 1), kirpma=round(kal.kirpma, 1), gurultu=round(kal.gurultu, 1),
                 isaret=int(kal.isaret), yon=int(kal.kirpma_yonu)) if kal else None,
        kal_hata=hata, bakis_olcum=E.BAKIS_OLCUM, once=ONCE)
