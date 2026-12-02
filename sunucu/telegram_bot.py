"""Telegram bildirimleri.

Hastanın seçtiği cümle / yazdığı mesaj bakıcının telefonuna gider. Mesajın altındaki "Geliyorum" düğmesine
basılınca cihazın ekranında "... geliyor" yazar ve hoparlörden "Bakıcınız geliyor" söylenir.

Kurulum (bir kez):
  1. Telegram'da @BotFather'a yaz → /newbot → bota ad ver → verilen TOKEN'ı panelde Ayarlar'a yapıştır, Kaydet.
     Panelde botun adı görünürse token doğrudur.
  2. Bakıcının telefonundan bota /start yaz → panelde "Bota yazanlar" listesinde görünür → Ekle, Kaydet.
Sadece eklenen sohbetlere bildirim gider ve sadece onlar "Geliyorum" diyebilir.

Gönderme ayrı bir iş parçacığında, sırayla yapılır. Eskiden cihazla konuşan MQTT iş parçacığında yapılıyordu: Telegram
10 sn cevap vermeyince cihazın onayı da 10 sn gecikiyor, cihaz mesaj ulaştığı halde "İletilemedi!" yazabiliyordu.
"""
import json
import logging
import queue
import threading
import time
import urllib.error
import urllib.request

log = logging.getLogger("als.telegram")

API = "https://api.telegram.org"         # testlerde sahte sunucuya çevrilir
AG_DENEME, AG_BEKLEME = 3, 3.0           # internet kesikse bir bildirim kaç kez, kaç saniye arayla denenir


class TelegramHatasi(RuntimeError):
    """Telegram isteği reddetti (token yanlış, sohbet botu engellemiş...). Tekrar denemek işe yaramaz."""


class TelegramBot:
    def __init__(self, ayar_al, geliyorum, bagli_mi=lambda: True):
        self.ayar_al = ayar_al            # () → panel ayarları (token, sohbetler)
        self.geliyorum = geliyorum        # (mesaj_id, kim) → True/False
        self.bagli_mi = bagli_mi          # () → hasta cihazı şu an bağlı mı
        self.bot_adi = None               # token doğrulanınca botun kullanıcı adı
        self.bulunan = {}                 # bota yazan sohbetler: kimlik → ad
        self.gonderilen = {}              # mesaj_id → [(sohbet, telegram_mesaj_id, metin)]
        self.yanitlanan = set()           # sırada beklerken yanıtlanan mesaj bir daha gönderilmesin
        self.gonderme_hatasi = self.dinleme_hatasi = None
        self.kuyruk = queue.Queue(maxsize=200)
        self._ofset = 0
        self._token = None
        threading.Thread(target=self._gonderici, name="telegram-gonder", daemon=True).start()
        threading.Thread(target=self._dinle, name="telegram-dinle", daemon=True).start()

    @property
    def son_hata(self):
        return self.gonderme_hatasi or self.dinleme_hatasi

    def ayarli(self):
        a = self.ayar_al()
        return bool(a.get("telegram_token")) and bool(a.get("telegram_sohbetler"))

    def _istek(self, yontem, veri=None, zaman_asimi=10):
        token = (self.ayar_al().get("telegram_token") or "").strip()
        if not token:
            raise TelegramHatasi("Telegram token girilmemiş")
        istek = urllib.request.Request(f"{API}/bot{token}/{yontem}", data=json.dumps(veri or {}).encode(),
                                       headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(istek, timeout=zaman_asimi) as r:
                sonuc = json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                sonuc = json.loads(e.read() or b"{}")
            except ValueError:
                sonuc = {"description": f"HTTP {e.code}"}
        if not sonuc.get("ok"):
            aciklama = sonuc.get("description") or "Telegram hatası"
            raise TelegramHatasi("Token yanlış" if aciklama in ("Unauthorized", "Not Found") else aciklama)
        return sonuc["result"]

    # ------------------------------------------------------------ gönderme (sıra + tek iş parçacığı)
    def gonder(self, metin, mesaj_id=None):
        """Bildirimi sıraya koyar ve hemen döner. mesaj_id verilirse mesajın altına 'Geliyorum' düğmesi eklenir."""
        if self.ayarli():
            self._sirala(self._gonder, metin, mesaj_id)

    def test_gonder(self, metin):
        """Paneldeki 'Test mesajı': bekler, kaç sohbete gittiğini döndürür."""
        return self._gonder(metin, deneme=1)

    def onaylandi(self, mesaj_id, kim):
        """Bakıcı geliyor: telefonlardaki mesajın düğmesini kaldır, kimin geldiğini yaz."""
        self.yanitlanan.add(mesaj_id)
        self._sirala(self._onaylandi, mesaj_id, kim, time.strftime("%H:%M"))

    def _sirala(self, islev, *arg):
        try:
            self.kuyruk.put_nowait((islev, arg))
        except queue.Full:
            log.warning("Telegram kuyrugu dolu, bildirim atlandi")

    def _gonderici(self):
        while True:
            islev, arg = self.kuyruk.get()
            try:
                islev(*arg)
            except Exception:
                log.exception("Telegram gonderici hatasi")

    def _gonder(self, metin, mesaj_id=None, deneme=AG_DENEME):
        adet = 0
        for sohbet in self.ayar_al().get("telegram_sohbetler") or []:
            if mesaj_id is not None and mesaj_id in self.yanitlanan:
                break                              # sırada beklerken bakıcı panelden yanıtladı
            veri = {"chat_id": sohbet, "text": metin}
            if mesaj_id is not None:
                veri["reply_markup"] = {"inline_keyboard": [[{"text": "Geliyorum ✅", "callback_data": f"g:{mesaj_id}"}]]}
            for i in range(deneme):
                try:
                    r = self._istek("sendMessage", veri)
                    if mesaj_id is not None:
                        self.gonderilen.setdefault(mesaj_id, []).append((sohbet, r["message_id"], metin))
                    adet += 1
                    self.gonderme_hatasi = None
                    break
                except OSError as e:               # internet yok ya da yavaş: biraz sonra yeniden dene
                    self.gonderme_hatasi = f"Telegram'a ulaşılamıyor ({e})"
                    log.warning("Telegram'a ulasilamadi (%d. deneme): %s", i + 1, e)
                    if i + 1 < deneme:
                        time.sleep(AG_BEKLEME)
                except Exception as e:             # token yanlış, sohbet botu engellemiş...
                    self.gonderme_hatasi = str(e)
                    log.warning("Telegram gonderilemedi: %s", e)
                    break
        return adet

    def _onaylandi(self, mesaj_id, kim, saat):
        for sohbet, tid, metin in self.gonderilen.pop(mesaj_id, []):
            try:
                self._istek("editMessageText", {"chat_id": sohbet, "message_id": tid,
                                                "text": f"{metin}\n\n✅ {kim} geliyor ({saat})"})
            except Exception as e:
                log.warning("Telegram mesaji guncellenemedi: %s", e)

    # ------------------------------------------------------------ dinleme ("Geliyorum" düğmesi, /start)
    def _dinle(self):
        """Uzun sorgu (long polling): düğmeye basılmasını ve /start yazanları bekler."""
        while True:
            token = (self.ayar_al().get("telegram_token") or "").strip()
            if not token:
                self._token = self.bot_adi = self.dinleme_hatasi = None
                time.sleep(3)
                continue
            try:
                if token != self._token:           # yeni token: önce doğru mu diye bota adını sor
                    self.bot_adi, self.bulunan, self._ofset = None, {}, 0
                    self.bot_adi = self._istek("getMe").get("username")
                    self._token = token
                    log.info("Telegram botu: @%s", self.bot_adi)
                guncellemeler = self._istek("getUpdates", {"offset": self._ofset, "timeout": 25}, zaman_asimi=35)
                self.dinleme_hatasi = None
            except Exception as e:
                self.dinleme_hatasi = f"Telegram'a ulaşılamıyor ({e})" if isinstance(e, OSError) else str(e)
                time.sleep(5)
                continue
            for g in guncellemeler:
                self._ofset = g["update_id"] + 1
                try:
                    self._isle(g)
                except Exception as e:
                    log.warning("Telegram guncellemesi islenemedi: %s", e)

    def _isle(self, g):
        sohbetler = [str(s) for s in (self.ayar_al().get("telegram_sohbetler") or [])]
        if "callback_query" in g:
            q = g["callback_query"]
            sohbet = str(q["message"]["chat"]["id"])
            kim = q["from"].get("first_name") or "Bakıcı"
            cevap = "Yetkiniz yok"
            if sohbet in sohbetler and q.get("data", "").startswith("g:"):
                if not self.geliyorum(int(q["data"][2:]), kim):
                    cevap = "Bu mesaj zaten yanıtlanmış"
                elif self.bagli_mi():
                    cevap = "Hastaya iletildi"
                else:
                    cevap = "Kaydedildi, ama hasta cihazı şu an bağlı değil"
            self._istek("answerCallbackQuery", {"callback_query_id": q["id"], "text": cevap})
        elif "message" in g:
            m = g["message"]
            sohbet = str(m["chat"]["id"])
            ad = m["chat"].get("first_name") or m["chat"].get("title") or sohbet
            self.bulunan[sohbet] = ad
            if sohbet not in sohbetler:
                self._istek("sendMessage", {"chat_id": sohbet, "text":
                            f"Merhaba {ad}. Bu sohbetin kimliği: {sohbet}\nBildirim almak için ALS panelinde "
                            "Ayarlar > Telegram bölümünden bu sohbeti ekleyin."})
