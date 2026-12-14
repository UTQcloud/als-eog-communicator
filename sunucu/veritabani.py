"""SQLite: hastanın mesajları, tanınan göz hareketleri, uyarılar ve veri kayıtları (iletişim günlüğü)."""
import datetime
import json
import sqlite3
import threading

TABLOLAR = """
CREATE TABLE IF NOT EXISTS mesajlar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cihaz_no INTEGER,          -- cihazın verdiği mesaj numarası (tekrar gelirse ikinci kez yazılmaz)
    zaman TEXT NOT NULL,
    tur TEXT NOT NULL,         -- evet, hayir, cumle, yazi, acil, acil_iptal
    metin TEXT NOT NULL,
    sure_ms INTEGER,           -- yazılan mesajlarda yazma süresi
    harf INTEGER,              -- yazılan mesajlarda karakter sayısı
    onay_zaman TEXT,           -- bakıcı "geliyorum" dedi
    onaylayan TEXT
);
CREATE TABLE IF NOT EXISTS olaylar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zaman TEXT NOT NULL,
    sinif TEXT NOT NULL,       -- dinlenme, sol, sag, cift
    guven REAL,
    kaynak TEXT,               -- kural, rf, cnn
    red TEXT                   -- yok sayıldıysa sebebi
);
CREATE TABLE IF NOT EXISTS uyarilar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zaman TEXT NOT NULL,
    tur TEXT NOT NULL,
    metin TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gunluk (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zaman TEXT NOT NULL,
    seviye TEXT NOT NULL,      -- iyi, kotu, orta, bilgi (paneldeki renk)
    metin TEXT NOT NULL        -- cihaz bağlandı/koptu, yeniden başladı (sebebiyle), Wi-Fi, elektrot, oturum...
);
CREATE TABLE IF NOT EXISTS kayitlar (
    ad TEXT PRIMARY KEY,       -- dosya adı (uzantısız)
    kisi TEXT,
    tur TEXT,                  -- kalibrasyon, veri, serbest
    baslangic TEXT,
    bitis TEXT,
    ornek INTEGER,
    durum TEXT,                -- kayitta, tamam, iptal, kalibrasyon_hatasi
    bilgi TEXT
);
"""


def simdi():
    return datetime.datetime.now().isoformat(timespec="seconds")


class Veritabani:
    def __init__(self, yol):
        self.kilit = threading.Lock()
        self.db = sqlite3.connect(yol, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(TABLOLAR)
        self.db.commit()

    def _yaz(self, sql, args=()):
        with self.kilit:
            c = self.db.execute(sql, args)
            self.db.commit()
            return c.lastrowid

    def _oku(self, sql, args=()):
        with self.kilit:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    # ---------------------------------------------------------- mesajlar
    def mesaj_var_mi(self, cihaz_no):
        """Aynı mesaj (onay kaybolup cihaz tekrar gönderdiyse) son 10 dakikada kaydedildi mi?"""
        sinir = (datetime.datetime.now() - datetime.timedelta(minutes=10)).isoformat(timespec="seconds")
        r = self._oku("SELECT id FROM mesajlar WHERE cihaz_no=? AND zaman>=?", (cihaz_no, sinir))
        return r[0]["id"] if r else None

    def mesaj_ekle(self, cihaz_no, tur, metin, sure_ms=None, harf=None):
        return self._yaz("INSERT INTO mesajlar (cihaz_no, zaman, tur, metin, sure_ms, harf) VALUES (?,?,?,?,?,?)",
                         (cihaz_no, simdi(), tur, metin, sure_ms, harf))

    def mesaj_onayla(self, mid, kim):
        self._yaz("UPDATE mesajlar SET onay_zaman=?, onaylayan=? WHERE id=? AND onay_zaman IS NULL", (simdi(), kim, mid))

    def mesaj(self, mid):
        r = self._oku("SELECT * FROM mesajlar WHERE id=?", (mid,))
        return r[0] if r else None

    def mesajlar(self, limit=100):
        return self._oku("SELECT * FROM mesajlar ORDER BY id DESC LIMIT ?", (limit,))

    def onaysiz_mesajlar(self, saat=12):
        sinir = (datetime.datetime.now() - datetime.timedelta(hours=saat)).isoformat(timespec="seconds")
        return self._oku("SELECT * FROM mesajlar WHERE onay_zaman IS NULL AND tur!='acil_iptal' AND zaman>=? "
                         "ORDER BY id DESC", (sinir,))

    def yazma_istatistigi(self):
        r = self._oku("SELECT COUNT(*) n, SUM(harf) harf, SUM(sure_ms) sure FROM mesajlar "
                      "WHERE tur='yazi' AND sure_ms>0 AND harf>0")[0]
        if not r["n"]:
            return dict(mesaj=0, harf=0, dakikada_harf=None)
        return dict(mesaj=r["n"], harf=r["harf"], dakikada_harf=round(r["harf"] / (r["sure"] / 60000), 2))

    # ---------------------------------------------------------- olaylar
    def olay_ekle(self, sinif, guven, kaynak, red):
        self._yaz("INSERT INTO olaylar (zaman, sinif, guven, kaynak, red) VALUES (?,?,?,?,?)",
                  (simdi(), sinif, guven, kaynak, red))

    def olaylar(self, limit=50):
        return self._oku("SELECT * FROM olaylar ORDER BY id DESC LIMIT ?", (limit,))

    def olay_istatistigi(self, saat=24):
        sinir = (datetime.datetime.now() - datetime.timedelta(hours=saat)).isoformat(timespec="seconds")
        return self._oku("SELECT sinif, CASE WHEN red IS NULL OR red='' THEN 0 ELSE 1 END reddedildi, COUNT(*) n "
                         "FROM olaylar WHERE zaman>=? GROUP BY 1, 2", (sinir,))

    # ---------------------------------------------------------- uyarılar
    def uyari_ekle(self, tur, metin):
        return self._yaz("INSERT INTO uyarilar (zaman, tur, metin) VALUES (?,?,?)", (simdi(), tur, metin))

    def uyarilar(self, limit=20):
        return self._oku("SELECT * FROM uyarilar ORDER BY id DESC LIMIT ?", (limit,))

    # ---------------------------------------------------------- cihaz günlüğü
    def gunluk_ekle(self, seviye, metin):
        return self._yaz("INSERT INTO gunluk (zaman, seviye, metin) VALUES (?,?,?)", (simdi(), seviye, metin))

    def gunluk(self, limit=200):
        return self._oku("SELECT * FROM gunluk ORDER BY id DESC LIMIT ?", (limit,))

    # ---------------------------------------------------------- kayıtlar
    def kayit_baslat(self, ad, kisi, tur):
        self._yaz("INSERT OR REPLACE INTO kayitlar (ad, kisi, tur, baslangic, ornek, durum) VALUES (?,?,?,?,0,'kayitta')",
                  (ad, kisi, tur, simdi()))

    def kayit_bitir(self, ad, ornek, durum, bilgi=None):
        self._yaz("UPDATE kayitlar SET bitis=?, ornek=?, durum=?, bilgi=? WHERE ad=?",
                  (simdi(), ornek, durum, json.dumps(bilgi, ensure_ascii=False) if bilgi else None, ad))

    def kayitlar(self):
        r = self._oku("SELECT * FROM kayitlar ORDER BY baslangic DESC")
        for k in r:
            k["bilgi"] = json.loads(k["bilgi"]) if k["bilgi"] else None
        return r

    def kayit_sil(self, ad):
        self._yaz("DELETE FROM kayitlar WHERE ad=?", (ad,))
