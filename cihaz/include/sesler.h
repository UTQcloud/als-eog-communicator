#pragma once
// DFPlayer ses dosyaları ve hazır cümleler.
// SD kartta /mp3/0001.mp3, /mp3/0002.mp3 ... (als/sd_kart klasörünün İÇİNDEKİLERİ kartın köküne kopyalanır).
// Numaralar als/sunucu/araclar/sesleri_olustur.py içindeki SESLER listesiyle AYNI olmalı
// (test_sunucu.py bunu kontrol eder).

#define SES_EVET        1
#define SES_HAYIR       2
#define SES_SU          3
#define SES_AGRI        4
#define SES_CEVIR       5
#define SES_TUVALET     6
#define SES_USUYORUM    7
#define SES_SICAK       8
#define SES_NEFES       9
#define SES_YANIMA      10
#define SES_UYKU        11
#define SES_TESEKKUR    12
#define SES_ACIL        13
#define SES_GELIYOR     14
#define SES_KAL_BASLA   15
#define SES_SOLA_BAK    16
#define SES_SAGA_BAK    17
#define SES_IKI_KIRP    18
#define SES_BIR_KIRP    19
#define SES_DINLEN      20
#define SES_KAL_TAMAM   21
#define SES_KAL_HATA    22
#define SES_DURAKLAT    23
#define SES_DEVAM       24
#define SES_ELEKTROT    25
#define SES_VERI_BASLA  26
#define SES_VERI_TAMAM  27

// Hazır cümleler: ekranda kısa hali görünür, bakıcıya uzun hali gider, hoparlörden ses dosyası çalar.
struct Cumle {
  const char* ekran;
  const char* metin;
  uint8_t ses;
};

static const Cumle CUMLELER[] = {
    {"EVET", "Evet", SES_EVET},                                  // 0 (ana menüde)
    {"HAYIR", "Hayır", SES_HAYIR},                               // 1 (ana menüde)
    {"Su istiyorum", "Su istiyorum", SES_SU},                    // 2.. "CÜMLELER" alt menüsü
    {"Ağrım var", "Ağrım var", SES_AGRI},
    {"Beni çevirin", "Pozisyonumu değiştirin", SES_CEVIR},
    {"Tuvalet", "Tuvalete gitmem gerekiyor", SES_TUVALET},
    {"Üşüyorum", "Üşüyorum", SES_USUYORUM},
    {"Sıcakladım", "Çok sıcakladım", SES_SICAK},
    {"Nefes darlığı", "Nefes almakta zorlanıyorum", SES_NEFES},
    {"Yanıma gel", "Yanıma gelir misin?", SES_YANIMA},
    {"Uyumak istiyorum", "Uyumak istiyorum", SES_UYKU},
    {"Teşekkürler", "Teşekkür ederim", SES_TESEKKUR},
};
#define CUMLE_SAYISI (sizeof(CUMLELER) / sizeof(CUMLELER[0]))
#define ALT_CUMLE_BASI 2   // alt menü bu indeksten başlar
