# ALS Göz İletişim Sistemi

Göz hareketiyle (EOG) iletişim: **sola/sağa bakış** menüde gezer, **çift kırpma** seçer. Seçilen cümle hoparlörden okunur,
MQTT ile bakıcı paneline (ve kurulunca Telegram'a) gider. Tanımayı ESP32 üzerindeki 1D-CNN yapar.

- [KURULUM.html](KURULUM.html): bağlantı şeması, elektrot yerleri, kurulum, kullanım, sorun giderme (indirip tarayıcıda aç)
- [NOTLAR.md](NOTLAR.md): mimari, dosyalar, kararların nedenleri

> **GÜVENLİK:** Elektrotlar yüzdeyken kart prize bağlı hiçbir şeye (bilgisayar, telefon şarjı) bağlı olmamalı. Pil ya da
> powerbank kullan; dizüstüyle çalışıyorsan şarj kablosunu çıkar, harici monitör takma. Bu bir ders projesidir, tıbbi cihaz değildir.

## Şu anki durum (2 Aralık 2026)

| Konu | Durum |
|---|---|
| ESP32 + OLED + AD8232 + DFPlayer, gözle menü | Gerçek kişide çalışıyor |
| Kalibrasyon (sesli yönergeli) | Çalışıyor: bakış 138 mV, kırpma 72 mV, gürültü 8 mV |
| Cihazdaki model | 1D-CNN, int8. Oturum bazlı testte CNN %96,1 · Random Forest %92,2 · kural %89,3 |
| Sunucu, panel, kayıt, eğitim hattı | Çalışıyor, 21 otomatik test geçiyor |
| Telegram | Kod hazır, sahte sunucuyla denendi; **gerçek botla denenmedi** |

**%96 iyimser bir sayıdır:** 1 kişi, 1 gün, 103 pencere; ayrıca her oturum kendi etiketlerinden hesaplanan kalibrasyonla
normalleştiriliyor. Canlı kullanımda hareketlerin yaklaşık dörtte biri "emin değil" diye reddedildi, en çok sola bakışta.

## İlk kurulum (yeni bilgisayar)

1. Python 3.11 ve VS Code + PlatformIO kur. Depoyu indir.
2. `sunucu\kurulum.bat` çalıştır (yaklaşık 1,5 GB).
3. `cihaz\include\gizli.ornek.h` dosyasını **`gizli.h`** adıyla kopyala, Wi-Fi adını ve şifresini yaz (2,4 GHz ağ).
4. VS Code → PlatformIO → Open Project → `cihaz` → Upload. Kart bulunamazsa `yerel.ornek.ini`'yi `yerel.ini` adıyla kopyalayıp
   CP210x portunun numarasını yaz. "Connecting..." satırında takılırsa BOOT düğmesine basılı tut.
5. `sunucu\baslat.bat` → `http://localhost:5050`. Güvenlik duvarı sorarsa **Özel ağlar**'a izin ver. Bilgisayar ve kart aynı
   ağda olmalı; kart sunucuyu kendisi bulur.
6. SD kart yeniden hazırlanacaksa `sd_kart\mp3` **klasörünü** FAT32 kartın köküne kopyala.

Depoda olmayanlar: Wi-Fi bilgisi, Telegram token'ı, EOG kayıtları (`sunucu\veri`), öneri belgesi. Utkuhan'ın kayıtlarıyla
birlikte eğitmek için `sunucu\veri\kayitlar` klasörünü ondan al ve aynı yere koy.

## Kalan işler (sırayla)

### 1. Kendi verini topla
1. Deriyi alkolle sil, elektrotları tak: **L (sarı)** kendi sağ gözünün dış köşesi · **kırmızı** kendi sol kaşının 1-2 cm üstü ·
   **yeşil** alın ortası. Her seferinde aynı yerlere.
2. Panel → Veri & Model: denek adına kendi adını yaz (eski kayıtlar `denek1` = Utkuhan).
3. **Kalibrasyon başlat** (yaklaşık 1 dk). Panele değil **cihazın ekranına** bak; panel 1 sn geç gösterir.
   - "HAZIR OL" yazarken bekle. Yön çıkıp hoparlör söyleyince yap.
   - Bakış: yana git ve **hemen ortaya dön**. Yanda beklersen dönüş, ters yöne bakış sanılır.
   - Çift kırpma: hızlı "kırp-kırp", arası en çok 0,7 sn. Belirgin kırp.
   - Dinlen: gözler açık, ekrana normal bak.
4. **Veri toplama başlat.** Günde 2 oturum, **3 farklı gün**. Günler arasında elektrotları çıkar, her takışta yeniden kalibre et.
5. Kartı modeme yakın tut; sinyal zayıfken (−70 dBm ve altı) kayıtta boşluk oluştu.

**Bitti sayılır:** 2 kişi × 3 gün, panelde durumları "tamam".

### 2. Gün ve kişi bazlı testi ekle (`sunucu/egit.py`)
Öneride "farklı günlerde alınan kayıtlarla test" sözü var; `katlar()` şu an oturuma göre ayırıyor (`veri["grup"]`).
- Kayıt meta verisindeki `baslangic` ile "bir günü dışarıda bırak", `kisi` ile "bir kişiyi dışarıda bırak" ekle.
- Test oturumunu kendi etiketlerinden değil, **aynı gün yapılmış kalibrasyon kaydından** hesaplanan değerlerle normalleştir
  (`veri_seti` içindeki `kalibrasyon_kayittan`).

**Bitti sayılır:** `rapor.md`'de oturum, gün ve kişi bazlı sonuçlar görünüyor.

### 3. Yeniden eğit ve karta yükle
Panel → Eğitimi başlat (ya da `egit.bat`) → `cihaz/include/model.h` yenilenir → Upload. Açılışta seri monitörde `Model: ...`
satırını kontrol et. Mevcut model tek kişiyle eğitildi, sende kötü çalışabilir; o zamana kadar panel → Ayarlar'dan "Kural tabanlı" seç.

### 4. Telegram botu
1. @BotFather → `/newbot`. Token'ı **yalnızca panele** yapıştır (Ayarlar), Kaydet; "Bot bulundu" yazmalı.
2. Bakıcının telefonundan bota Başlat → panelde Ekle → Test mesajı gönder.

**Bitti sayılır:** gözle seçilen cümle telefona düşüyor; "Geliyorum"a basınca cihazın ekranında ve hoparlöründe çıkıyor.

### 5. Gözle yazı yazma ve hız ölçümü
YAZI YAZ hiç denenmedi. Kısa bir mesajı birkaç kez yazıp gönder; panel → Mesajlar'daki harf/dk değerini rapora al.

### 6. Donanım
- **Pil:** öneride "yalnızca pille çalışma" yazıyor. 18650 + TP4056 gerekli, MT3608 var. MT3608'i bağlamadan önce **5,0 V**'a ayarla.
- **Ses:** DFPlayer VCC-GND arasına 470-1000 µF, RX hattına 1 kΩ; 3 Ω yerine 8 Ω hoparlör daha iyi.
- Buton 1-2 ve sessiz anahtarı denenmedi. Pinler KURULUM.html, bölüm 3.

### 7. Yanlış acil çağrı kontrolü
2 Aralık'ta 4 acil çağrı gitti, 3'ü gözle ve kural tabanlı yöntem açıkken; hepsi iptal edildi. Bilerek mi yapıldığı belli değil,
Utkuhan'a sor. Yeni modelle 10 dakika serbest kullanımda kaç yanlış seçim olduğunu say.

### 8. Rapor ve sunum
- Sonuç tabloları ve karışıklık matrisleri: `sunucu\veri\model`.
- Öneriden sapmaları gerekçelendir: ESP32-S3 yerine WROOM, 2,8" TFT yerine 0,96" OLED.
- Prova: gözle cümle seç (hoparlör okusun), kısa mesaj yaz, ikisi de telefona gitsin. Yedek: `simulator.bat`.

## Dikkat
- `eog_isleme.h` ↔ `yz/eog_isleme.py` ve `siniflandirici.h` ↔ `yz/model_c.py` aynı hesabı yapmalı; birini değiştirirsen ötekini de değiştir.
- Cihaz açıldıktan sonraki ilk 20-30 sn hareketleri kaçırabilir.
- Testler (`sunucu` klasöründe): `%USERPROFILE%\als_venv\Scripts\python.exe -m unittest discover -s testler`
  (C karşılaştırması MSYS2 g++ ister, yoksa atlanır).
- Sentetik veriyle eğitilmiş modeli karta yükleme.
- Panelde giriş şifresi yok ve varsayılan cihaz anahtarı depoda duruyor; yalnızca güvendiğin ağda kullan.
