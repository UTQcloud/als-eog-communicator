"""Küçük bir MQTT 3.1.1 aracısı (broker).

MQTT'de cihazlar birbirine doğrudan değil, aracı üzerinden konuşur: biri bir "konuya" (topic) yayın yapar,
o konuya abone olan herkes mesajı alır. Bu projede:
    cihaz  → als/als1/mesaj, olay, durum, ekran, ham, oturum, baglanti     (yayın)
    panel  → als/als1/komut                                                 (yayın)
    cihaz  ← als/als1/komut   ;   panel ← als/als1/#                       (abonelik)

Ayrı bir program (ör. Mosquitto) kurmak gerekmesin diye sunucuyla birlikte çalışan basit bir aracı.
Desteklenenler: bağlanma (kullanıcı/şifre), yayın (QoS 0/1/2), abonelik (+ ve # joker), saklanan (retained)
mesajlar, son arzu (will: cihaz habersiz koparsa "0" yayınlanır), canlı tutma (keepalive).
Basitlik için abonelere QoS 0 ile iletilir (TCP zaten sıralı ve güvenilirdir).
"""
import asyncio
import logging
import threading

log = logging.getLogger("als.mqtt")

CONNECT, CONNACK, PUBLISH, PUBACK, PUBREC, PUBREL, PUBCOMP = 1, 2, 3, 4, 5, 6, 7
SUBSCRIBE, SUBACK, UNSUBSCRIBE, UNSUBACK, PINGREQ, PINGRESP, DISCONNECT = 8, 9, 10, 11, 12, 13, 14


class ProtokolHatasi(Exception):
    pass


def konu_eslesir(filtre, konu):
    """'als/+/komut' ya da 'als/#' gibi filtreler konuya uyuyor mu?"""
    f, k = filtre.split("/"), konu.split("/")
    for i, p in enumerate(f):
        if p == "#":
            return True
        if i >= len(k):
            return False
        if p != "+" and p != k[i]:
            return False
    return len(f) == len(k)


def _uzunluk_kodla(n):
    cikti = bytearray()
    while True:
        b = n % 128
        n //= 128
        if n:
            b |= 0x80
        cikti.append(b)
        if not n:
            return bytes(cikti)


def _paket(tur, bayrak, govde=b""):
    return bytes([(tur << 4) | bayrak]) + _uzunluk_kodla(len(govde)) + govde


def _metin(b):
    return len(b).to_bytes(2, "big") + b


class _Okuyucu:
    """Paket gövdesinden sırayla alan okur."""

    def __init__(self, veri):
        self.v, self.i = veri, 0

    def bayt(self):
        if self.i >= len(self.v):
            raise ProtokolHatasi("eksik paket")
        self.i += 1
        return self.v[self.i - 1]

    def iki(self):
        return (self.bayt() << 8) | self.bayt()

    def ikili(self):
        n = self.iki()
        if self.i + n > len(self.v):
            raise ProtokolHatasi("eksik alan")
        self.i += n
        return self.v[self.i - n:self.i]

    def metin(self):
        return self.ikili().decode("utf-8", errors="replace")

    def kalan(self):
        return self.v[self.i:]

    def bitti(self):
        return self.i >= len(self.v)


class _Istemci:
    def __init__(self, yazici, adres):
        self.yazici = yazici
        self.adres = adres
        self.kimlik = None
        self.abonelikler = set()
        self.will = None              # (konu, veri, sakla)
        self.duzgun_ayrildi = False

    def gonder(self, veri):
        if self.yazici.is_closing():
            return
        if self.yazici.transport.get_write_buffer_size() > 2_000_000:   # okumayan istemci: kopar
            self.yazici.close()
            return
        self.yazici.write(veri)


class MiniBroker:
    def __init__(self, port=1883, kullanicilar=None, adres="0.0.0.0"):
        self.port = port
        self.adres = adres
        self.kullanicilar = kullanicilar        # {kullanıcı: şifre}; None: herkes bağlanabilir
        self.istemciler = {}                    # kimlik → _Istemci
        self.saklanan = {}                      # konu → veri
        self.hazir = threading.Event()
        self.hata = None
        self._dongu = None

    # ------------------------------------------------------------ çalıştırma
    def baslat(self):
        threading.Thread(target=self._calis, name="mqtt-broker", daemon=True).start()
        self.hazir.wait(5)
        if self.hata:
            raise self.hata
        return self

    def durdur(self):
        if self._dongu:
            self._dongu.call_soon_threadsafe(self._dongu.stop)

    def _calis(self):
        self._dongu = asyncio.new_event_loop()
        asyncio.set_event_loop(self._dongu)
        try:
            sunucu = self._dongu.run_until_complete(asyncio.start_server(self._baglanti, self.adres, self.port))
        except OSError as e:
            self.hata = e
            self.hazir.set()
            return
        log.info("MQTT aracisi dinliyor: %s:%d", self.adres, self.port)
        self.hazir.set()
        try:
            self._dongu.run_forever()
        finally:
            sunucu.close()

    # ------------------------------------------------------------ yönlendirme
    def _yayinla(self, konu, veri, sakla):
        if sakla:
            if veri:
                self.saklanan[konu] = veri
            else:
                self.saklanan.pop(konu, None)   # boş saklanan mesaj = sil
        paket = _paket(PUBLISH, 0, _metin(konu.encode()) + veri)
        for ist in list(self.istemciler.values()):
            if any(konu_eslesir(f, konu) for f in ist.abonelikler):
                ist.gonder(paket)

    # ------------------------------------------------------------ istemci
    async def _paket_oku(self, okuyucu):
        b1 = (await okuyucu.readexactly(1))[0]
        carpan, uz = 1, 0
        for _ in range(4):
            b = (await okuyucu.readexactly(1))[0]
            uz += (b & 0x7F) * carpan
            if not b & 0x80:
                break
            carpan *= 128
        else:
            raise ProtokolHatasi("uzunluk hatali")
        govde = await okuyucu.readexactly(uz) if uz else b""
        return b1 >> 4, b1 & 0x0F, govde

    async def _baglanti(self, okuyucu, yazici):
        adres = yazici.get_extra_info("peername")
        ist = _Istemci(yazici, adres[0] if adres else "?")
        canli = 0
        try:
            tur, _, govde = await asyncio.wait_for(self._paket_oku(okuyucu), 10)
            if tur != CONNECT:
                raise ProtokolHatasi("ilk paket CONNECT degil")
            canli = self._connect(ist, govde)
            if canli is None:
                return
            while True:
                zaman_asimi = canli * 1.5 if canli else None
                tur, bayrak, govde = await asyncio.wait_for(self._paket_oku(okuyucu), zaman_asimi)
                if tur == PUBLISH:
                    self._publish(ist, bayrak, govde)
                elif tur == PUBREL:
                    ist.gonder(_paket(PUBCOMP, 0, govde[:2]))
                elif tur in (PUBACK, PUBREC, PUBCOMP):
                    pass
                elif tur == SUBSCRIBE:
                    self._subscribe(ist, govde)
                elif tur == UNSUBSCRIBE:
                    o = _Okuyucu(govde)
                    pid = o.iki()
                    while not o.bitti():
                        ist.abonelikler.discard(o.metin())
                    ist.gonder(_paket(UNSUBACK, 0, pid.to_bytes(2, "big")))
                elif tur == PINGREQ:
                    ist.gonder(_paket(PINGRESP, 0))
                elif tur == DISCONNECT:
                    ist.duzgun_ayrildi = True
                    break
                else:
                    raise ProtokolHatasi(f"beklenmeyen paket {tur}")
                if yazici.transport.get_write_buffer_size() > 64_000:
                    await yazici.drain()
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.TimeoutError, TimeoutError):
            pass
        except ProtokolHatasi as e:
            log.warning("MQTT %s (%s): %s", ist.kimlik, ist.adres, e)
        finally:
            if ist.kimlik and self.istemciler.get(ist.kimlik) is ist:
                del self.istemciler[ist.kimlik]
                log.info("MQTT ayrildi: %s (%s)", ist.kimlik, ist.adres)
                if not ist.duzgun_ayrildi and ist.will:
                    self._yayinla(*ist.will)        # habersiz koptu: son arzusunu yayınla
            yazici.close()

    def _connect(self, ist, govde):
        o = _Okuyucu(govde)
        protokol = o.metin()
        seviye = o.bayt()
        bayrak = o.bayt()
        canli = o.iki()
        if protokol not in ("MQTT", "MQIsdp") or seviye not in (3, 4):
            ist.gonder(_paket(CONNACK, 0, b"\x00\x01"))
            return None
        kimlik = o.metin()
        will = None
        if bayrak & 0x04:
            will_konu = o.metin()
            will_veri = o.ikili()
            will = (will_konu, bytes(will_veri), bool(bayrak & 0x20))
        kullanici = o.metin() if bayrak & 0x80 else None
        sifre = o.ikili().decode("utf-8", "replace") if bayrak & 0x40 else None
        if self.kullanicilar is not None and self.kullanicilar.get(kullanici) != sifre:
            log.warning("MQTT reddedildi: kullanici '%s' (%s)", kullanici, ist.adres)
            ist.gonder(_paket(CONNACK, 0, b"\x00\x05"))
            return None
        if not kimlik:
            kimlik = f"anonim-{id(ist):x}"
        eski = self.istemciler.get(kimlik)
        if eski:                                 # aynı kimlikle yeniden bağlandı: eskisini kapat
            eski.duzgun_ayrildi = True
            eski.yazici.close()
        ist.kimlik, ist.will = kimlik, will
        self.istemciler[kimlik] = ist
        ist.gonder(_paket(CONNACK, 0, b"\x00\x00"))
        log.info("MQTT baglandi: %s (%s)", kimlik, ist.adres)
        return canli

    def _publish(self, ist, bayrak, govde):
        qos = (bayrak >> 1) & 3
        o = _Okuyucu(govde)
        konu = o.metin()
        pid = o.iki() if qos else None
        veri = bytes(o.kalan())
        if "+" in konu or "#" in konu:
            raise ProtokolHatasi("yayin konusunda joker olamaz")
        self._yayinla(konu, veri, bool(bayrak & 1))
        if qos == 1:
            ist.gonder(_paket(PUBACK, 0, pid.to_bytes(2, "big")))
        elif qos == 2:
            ist.gonder(_paket(PUBREC, 0, pid.to_bytes(2, "big")))

    def _subscribe(self, ist, govde):
        o = _Okuyucu(govde)
        pid = o.iki()
        kodlar = bytearray()
        yeni = []
        while not o.bitti():
            filtre = o.metin()
            o.bayt()                             # istenen QoS (hepsine 0 verilir)
            ist.abonelikler.add(filtre)
            yeni.append(filtre)
            kodlar.append(0)
        ist.gonder(_paket(SUBACK, 0, pid.to_bytes(2, "big") + bytes(kodlar)))
        for konu, veri in self.saklanan.items():       # saklanan mesajları yeni aboneye hemen ver
            if any(konu_eslesir(f, konu) for f in yeni):
                ist.gonder(_paket(PUBLISH, 1, _metin(konu.encode()) + veri))
