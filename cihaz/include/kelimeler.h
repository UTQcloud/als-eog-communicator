#pragma once
// Kelime tamamlama sözlüğü (büyük harf, UTF-8). Sıra önemlidir: yazılan harflerle başlayan İLK kelime
// önerilir, bu yüzden hasta bakımında sık kullanılanlar başta. Hastanın gönderdiği mesajlardaki kelimeler
// ayrıca cihazda öğrenilir ve bu listeden önce önerilir (kişiye uyarlama, arayuz.cpp).

static const char* const KELIMELER[] = {
    // en sık / hasta bakımı
    "BEN", "SU", "EVET", "HAYIR", "TAMAM", "LÜTFEN", "TEŞEKKÜRLER", "AĞRIM", "VAR", "YOK", "İSTİYORUM",
    "İSTEMİYORUM", "BİR", "BU", "NE", "ÇOK", "DAHA", "AZ", "BİRAZ", "İYİ", "KÖTÜ", "GEL", "GELİR", "MİSİN",
    "MİSİNİZ", "YARDIM", "ANNE", "BABA", "ANNEM", "BABAM", "EŞİM", "OĞLUM", "KIZIM", "KARDEŞİM", "ABLA", "ABİ",
    "DOKTOR", "DOKTORU", "HEMŞİRE", "İLAÇ", "İLACIMI", "YEMEK", "AÇIM", "TOKUM", "SUSADIM", "ÜŞÜDÜM",
    "ÜŞÜYORUM", "SICAK", "SOĞUK", "SICAKLADIM", "TERLEDİM", "TUVALET", "TUVALETE", "ALTIMI", "DEĞİŞTİR",
    "DEĞİŞTİRİN", "ÇEVİR", "ÇEVİRİN", "KALDIR", "KALDIRIN", "YATIR", "YATIRIN", "OTUR", "OTURT", "OTURTUN",
    "YASTIK", "YASTIĞI", "BATTANİYE", "YORGAN", "ÖRTÜ", "PENCERE", "PENCEREYİ", "KAPI", "KAPIYI", "AÇ", "AÇIN",
    "KAPAT", "KAPATIN", "IŞIK", "IŞIĞI", "PERDE", "PERDEYİ",
    // gündelik istekler
    "TELEVİZYON", "TELEVİZYONU", "SESİ", "KIS", "YÜKSELT", "KANAL", "KANALI", "MÜZİK", "RADYO", "TELEFON",
    "TELEFONU", "ARA", "ARAYIN", "KİTAP", "GAZETE", "GÖZLÜK", "GÖZLÜĞÜMÜ", "UYKU", "UYKUM", "UYUMAK",
    "UYUYAMIYORUM", "YORGUNUM", "DİNLENMEK", "NASILSIN", "NASILSINIZ", "NASIL", "İYİYİM", "KÖTÜYÜM",
    // vücut / şikâyet
    "BAŞIM", "KARNIM", "SIRTIM", "BELİM", "BACAĞIM", "BACAKLARIM", "AYAĞIM", "AYAKLARIM", "KOLUM", "KOLLARIM",
    "ELİM", "BOYNUM", "GÖĞSÜM", "GÖZÜM", "GÖZLERİM", "AĞZIM", "BOĞAZIM", "DİŞİM", "KULAĞIM", "KAŞINIYOR",
    "ACIYOR", "AĞRIYOR", "YANIYOR", "UYUŞTU", "KRAMP", "NEFES", "NEFESİM", "DARALIYOR", "DARALDI", "ÖKSÜRÜK",
    "BALGAM", "MİDEM", "BULANIYOR", "KUSACAĞIM", "ATEŞİM", "BURNUM", "TIKALI", "DUDAKLARIM", "KURUDU", "SALYA",
    "AĞZIMI", "GÖZÜMÜ", "SİL", "SİLİN", "MASAJ", "KREM", "MENDİL", "BEZ", "POZİSYON", "POZİSYONUMU", "RAHAT",
    "RAHATSIZIM",
    // zaman / soru
    "ŞİMDİ", "HEMEN", "SONRA", "BEKLE", "BEKLEYİN", "BUGÜN", "YARIN", "DÜN", "SABAH", "ÖĞLE", "AKŞAM", "GECE",
    "SAAT", "KAÇ", "ZAMAN", "NEREDE", "NEREYE", "KİM", "NEDEN", "NİÇİN", "ÇÜNKÜ",
    // duygu / sosyal
    "SEVİYORUM", "SENİ", "SİZİ", "ÖZLEDİM", "MERHABA", "GÜNAYDIN", "HOŞÇAKAL", "GÜLE", "GECELER", "AFERİN",
    "ÖZÜR", "DİLERİM", "PARDON", "KORKUYORUM", "ÜZGÜNÜM", "MUTLUYUM", "SIKILDIM", "CANIM", "TORUNUM",
    "TORUNLARIM", "ARKADAŞIM", "KOMŞU", "MİSAFİR",
    // bakım
    "DIŞARI", "DIŞARIYA", "ÇIKMAK", "BANYO", "DUŞ", "YIKA", "YIKAYIN", "TIRAŞ", "SAÇIMI", "TARA", "TARAYIN",
    "DİŞLERİMİ", "FIRÇALA", "ÇORAP", "PİJAMA", "KIYAFET", "ÜSTÜMÜ", "HASTANE", "AMBULANS", "ACİL",
    // yiyecek / içecek
    "ÇAY", "KAHVE", "SÜT", "AYRAN", "MEYVE", "EKMEK", "ÇORBA", "TATLI", "TUZ", "ŞEKER", "BARDAK", "PİPET",
    "KAŞIK",
    // fiiller
    "ANLADIM", "ANLAMADIM", "BİLİYORUM", "BİLMİYORUM", "DUYDUM", "DUYMADIM", "GÖRÜYORUM", "GÖRMÜYORUM", "OKU",
    "OKUR", "OKUYUN", "SÖYLE", "SÖYLEYİN", "ÇAĞIR", "ÇAĞIRIN", "GİT", "GİTSİN", "GELSİN", "GELDİ", "KONUŞ",
    "KONUŞALIM", "DİNLE", "İZLE", "İZLEMEK", "İSTER", "İSTERİM", "OLUR", "OLMAZ",
    // genel
    "VE", "AMA", "VEYA", "DE", "DA", "İLE", "İÇİN", "GİBİ", "KADAR", "BELKİ", "HEPSİ", "HİÇ", "HER", "ŞEY",
    "BAŞKA", "AYNI", "YENİ", "ESKİ", "BÜYÜK", "KÜÇÜK", "UZUN", "KISA", "YAVAŞ", "HIZLI", "SAĞ", "SOL",
    "YUKARI", "AŞAĞI", "İÇERİ", "BURADA", "ORADA", "BURAYA", "ORAYA", "EV", "EVE", "ODA", "ODAYI", "YATAK",
    "YATAĞI", "SANDALYE", "TEKERLEKLİ", "KOLTUK", "TERS", "DÜZ", "ZOR", "KOLAY", "ÖNEMLİ", "ACELE", "DUA",
    "NAMAZ", "ŞARKI", "FİLM", "MAÇ", "HABER", "HABERLER", "KİMSE", "HERKES", "BİZ", "SİZ", "ONLAR", "ONU",
    "BENİ", "BANA", "SANA", "ONA", "BENİM", "SENİN", "ONUN",
};
#define KELIME_SAYISI (sizeof(KELIMELER) / sizeof(KELIMELER[0]))
