# ALS Göz İletişim Sistemi

Göz hareketiyle (EOG) iletişim: **sola/sağa bakış** menüde gezer, **çift kırpma** seçer. Seçilen cümle hoparlörden okunur,
**Blynk** ile bakıcının telefonuna ve MQTT ile bilgisayardaki panele gider. Tanımayı ESP32 üzerindeki 1D-CNN yapar.

- [KURULUM.html](KURULUM.html): bağlantı şeması, elektrot yerleri, kurulum, kullanım, sorun giderme (indirip tarayıcıda aç)
- **[KALAN_ISLER.md](KALAN_ISLER.md): yapılacaklar listesi (buradan devam)**
- [MIMARI.md](MIMARI.md): katmanlar, donanım, yazılım, iletişim, model eğitimi (rapordaki mimari şeması buradan)
- [NOTLAR.md](NOTLAR.md): dosyalar, kararların nedenleri

> **GÜVENLİK:** Elektrotlar yüzdeyken kart prize bağlı hiçbir şeye (bilgisayar, telefon şarjı) bağlı olmamalı. Pil ya da
> powerbank kullan; dizüstüyle çalışıyorsan şarj kablosunu çıkar, harici monitör takma. Bu bir ders projesidir, tıbbi cihaz değildir.

## Şu anki durum (11 Aralık 2026)

| Konu | Durum |
|---|---|
| ESP32 + OLED + AD8232 + DFPlayer, gözle menü | Gerçek kişide çalışıyor |
| Kalibrasyon (sesli yönergeli) | Çalışıyor: bakış 138 mV, kırpma 72 mV, gürültü 8 mV |
| Cihazdaki model | 1D-CNN, int8. Oturum bazlı testte CNN %96,1 · Random Forest %92,2 · kural %89,3 |
| Sunucu, panel, kayıt, eğitim hattı | Çalışıyor, 28 otomatik test geçiyor; oturum, gün ve kişi bazlı test var |
| Bakıcı bildirimi: Blynk | Kod hazır (`cihaz/src/bulut.cpp`), Blynk Console'da şablon, olaylar, pano ve "ALS Cihaz 1" kurulu (Numan'ın hesabı). Karta yüklendi, 11 Aralık'ta `blynk:bagli`. **Telefona bildirim henüz denenmedi** |
| Edge Impulse | Veri aktarma (`sunucu/ei_aktar.py`) ve cihazdaki `MODEL_TURU 3` hazır; Studio'da proje açılmadı (bkz. 9. iş) |
| Telegram (eski yol, isteğe bağlı) | Sunucu kodu hazır, sahte sunucuyla denendi; gerçek botla denenmedi |

**%96 iyimser bir sayıdır:** 1 kişi, 1 gün, 103 pencere; ayrıca test oturumu kendi etiketlerinden hesaplanan kalibrasyonla
normalleştiriliyordu (eğitim hattı artık aynı günün kalibrasyon kaydını kullanıyor; bu kayıtlarla yeniden eğitilince daha
gerçekçi sayı çıkar). Canlı kullanımda hareketlerin yaklaşık dörtte biri "emin değil" diye reddedildi, en çok sola bakışta.

## İlk kurulum (yeni bilgisayar)

1. Python 3.11 (3.13 de olur) ve VS Code + PlatformIO kur. Depoyu indir.
2. `sunucu\kurulum.bat` çalıştır (yaklaşık 1,5 GB).
3. `cihaz\include\gizli.ornek.h` dosyasını **`gizli.h`** adıyla kopyala, Wi-Fi adını ve şifresini yaz (2,4 GHz ağ).
   Blynk'in üç satırını da buraya ekle (bkz. 4. iş).
4. VS Code → PlatformIO → Open Project → `cihaz` → Upload. Kart bulunamazsa `yerel.ornek.ini`'yi `yerel.ini` adıyla kopyalayıp
   CP210x portunun numarasını yaz. "Connecting..." satırında takılırsa BOOT düğmesine basılı tut.
5. `sunucu\baslat.bat` → `http://localhost:5050`. Güvenlik duvarı sorarsa **Özel ağlar**'a izin ver. Bilgisayar ve kart aynı
   ağda olmalı; kart sunucuyu kendisi bulur.
6. SD kart yeniden hazırlanacaksa `sd_kart\mp3` **klasörünü** FAT32 kartın köküne kopyala.

Depoda olmayanlar: Wi-Fi bilgisi ve Blynk token'ı (`gizli.h`), Telegram token'ı, EOG kayıtları (`sunucu\veri`), öneri belgesi. Utkuhan'ın kayıtlarıyla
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

### 2. Gün ve kişi bazlı test — yapıldı (2 Aralık 2026)
`egit.py` üç testi birden yapıp `rapor.md`'ye (ve panele) yazıyor: oturum bazlı, gün bazlı (bir kişinin bir günü dışarıda),
kişi bazlı (bir kişi dışarıda). Test oturumu **aynı günün kalibrasyon kaydıyla** normalleştiriliyor; o gün kalibrasyonu
olmayan oturum raporda listeleniyor. Otomatik model seçimi gün bazlı sonuca göre. Gün ve kişi bazlı sonuç için en az
2 gün / 2 kişi gerekir, yani 1. adımdaki kayıtlarla anlam kazanır. Her gün kayda **kalibrasyonla** başla.

### 3. Yeniden eğit ve karta yükle
Panel → Eğitimi başlat (ya da `egit.bat`) → `cihaz/include/model.h` yenilenir → Upload. Açılışta seri monitörde `Model: ...`
satırını kontrol et. Mevcut model tek kişiyle eğitildi, sende kötü çalışabilir; o zamana kadar panel → Ayarlar'dan "Kural tabanlı" seç.

### 4. Blynk bildirimleri (2 Aralık kararı: Telegram yerine)
Neden Blynk: derste işlendi (5. ve 7. hafta), hocanın örnek projesi de bildirimi Blynk ile yapıyor; cihaz Blynk'e doğrudan
bağlandığı için bilgisayar kapalıyken de bildirim gider. Arduino Cloud'un ücretsiz planında telefona bildirim (Trigger) yok.
1. blynk.cloud'da hesap aç, şablonu kur: olaylar `mesaj`, `acil`, `acil_iptal`, `elektrot`; V0 son mesaj, V1 acil, V2 Geliyorum
   düğmesi, V3 elektrot (adım adım: KURULUM.html, bölüm 6.4).
   **Yapıldı (Numan'ın hesabında, cihaz "ALS Cihaz 1").** Başka bilgisayarda devam ederken üç satırı Numan'dan özel mesajla al;
   token git'e girmez.
2. Cihaz sayfasındaki üç satırı (`BLYNK_TEMPLATE_ID`, `BLYNK_TEMPLATE_NAME`, `BLYNK_AUTH_TOKEN`) `gizli.h`'a yapıştır, Upload.
3. Elektrotsuz dene: seri monitörde `d` `s` ile EVET'i seç; telefonda "Geliyorum"a bas.

**Bitti sayılır:** seçilen cümle telefona bildirim olarak düşüyor; "Geliyorum"a basınca cihazın ekranında ve hoparlöründe çıkıyor;
acil çağrı "Critical" bildirim olarak geliyor.

### 5. Gözle yazı yazma ve hız ölçümü
YAZI YAZ hiç denenmedi. Kısa bir mesajı birkaç kez yazıp gönder; panel → Mesajlar'daki harf/dk değerini rapora al.

### 6. Donanım
- **Güç:** powerbank kullanılacak (2 Aralık kararı); 18650, TP4056 ve MT3608 gerekmiyor. Elektrot takılıyken powerbank
  şarjda olmasın. Raporda: öneri "yalnızca pille çalışma" diyordu, powerbank de korumalı bir Li-ion pil paketi.
- **Ses:** DFPlayer VCC-GND arasına 470-1000 µF, RX hattına 1 kΩ; 3 Ω yerine 8 Ω hoparlör daha iyi.
- Buton 1-2 ve sessiz anahtarı denenmedi. Pinler KURULUM.html, bölüm 3.

### 7. Yanlış acil çağrı kontrolü
2 Aralık'ta 4 acil çağrı gitti, 3'ü gözle ve kural tabanlı yöntem açıkken; hepsi iptal edildi. Bilerek mi yapıldığı belli değil,
Utkuhan'a sor. Yeni modelle 10 dakika serbest kullanımda kaç yanlış seçim olduğunu say.

### 9. Edge Impulse ile model (11 Aralık: hocanın örnek projesi gibi TinyML Edge Impulse ile)
Adım adım: [MIMARI.md](MIMARI.md) → "Edge Impulse ile model". Kısaca:
1. Kayıtlar (1. iş) geldikten sonra `sunucu` klasöründe: `python ei_aktar.py` (kurulum.bat'ın kurduğu Python ortamıyla) →
   `sunucu\veri\edge_impulse\training` ve `testing`.
2. edgeimpulse.com'da proje aç, iki klasörü Data acquisition → Upload data ile kendi kategorisine yükle.
3. Impulse: 100 Hz, pencere 1500 ms, stride 1500 ms; Raw data + Classification; eğit; Model testing sonucunu not al.
4. Deployment → Arduino library (int8, EON) → zip'i `cihaz\lib\` altına aç → `yerel.ini`'ye
   `build_flags = -DEI_KUTUPHANE=\"<proje>_inferencing.h\"` → Upload.

**Bitti sayılır:** seri monitörde `model:edge-impulse`, gözle menü çalışıyor; rapora Edge Impulse ve kendi CNN'imizin gün bazlı
sonucu yan yana giriyor.

### 8. Rapor ve sunum
- Sonuç tabloları ve karışıklık matrisleri: `sunucu\veri\model`.
- Öneriden sapmaları gerekçelendir: ESP32-S3 yerine WROOM, 2,8" TFT yerine 0,96" OLED, pil modülü yerine powerbank,
  Telegram yerine Blynk (Telegram / Blynk / Arduino Cloud karşılaştırması).
- Prova: gözle cümle seç (hoparlör okusun), kısa mesaj yaz, ikisi de telefona gitsin. Yedek: `simulator.bat`.

## Dikkat
- `eog_isleme.h` ↔ `yz/eog_isleme.py` ve `siniflandirici.h` ↔ `yz/model_c.py` aynı hesabı yapmalı; birini değiştirirsen ötekini de değiştir.
- Cihaz açıldıktan sonraki ilk 20-30 sn hareketleri kaçırabilir.
- Testler (`sunucu` klasöründe): `%USERPROFILE%\als_venv\Scripts\python.exe -m unittest discover -s testler`
  (C karşılaştırması MSYS2 g++ ister, yoksa atlanır).
- Sentetik veriyle eğitilmiş modeli karta yükleme.
- Panelde giriş şifresi yok ve varsayılan cihaz anahtarı depoda duruyor; yalnızca güvendiğin ağda kullan.
