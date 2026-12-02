"""DFPlayer için ses dosyalarını üretir: als/sd_kart/mp3/0001.mp3 ...

Numaralar ve hazır cümlelerin metni cihazdaki als/cihaz/include/sesler.h'tan okunur (tek kaynak);
sistem seslerinin metni aşağıda. Ses Windows'un Türkçe "Microsoft Tolga" sesiyle sentezlenir
(Ayarlar > Saat ve dil > Konuşma'dan Türkçe ses paketi kurulu olmalı), seviyesi yükseltilir (yukselt) ve
lameenc ile MP3'e çevrilir.

Kullanım (als/sunucu klasöründe):  python araclar\\sesleri_olustur.py
Sonra als/sd_kart içindeki "mp3" klasörünü FAT32 biçimli microSD kartın KÖKÜNE kopyala.
"""
import os
import re
import subprocess
import sys
import tempfile
import wave

KLASOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESLER_H = os.path.normpath(os.path.join(KLASOR, "..", "cihaz", "include", "sesler.h"))
CIKTI = os.path.normpath(os.path.join(KLASOR, "..", "sd_kart", "mp3"))

# Hazır cümleler dışındaki sesler (cümlelerin metni sesler.h'taki CUMLELER tablosundan gelir)
SISTEM_SESLERI = {
    "SES_ACIL": "Acil durum! Lütfen hemen gelin!",
    "SES_GELIYOR": "Bakıcınız geliyor.",
    "SES_KAL_BASLA": "Kalibrasyon başlıyor. Ekrandaki yönergeleri izleyin.",
    "SES_SOLA_BAK": "Sola bak.",
    "SES_SAGA_BAK": "Sağa bak.",
    "SES_IKI_KIRP": "İki kez kırp.",
    "SES_BIR_KIRP": "Bir kez kırp.",
    "SES_DINLEN": "Dinlen.",
    "SES_KAL_TAMAM": "Kalibrasyon tamamlandı.",
    "SES_KAL_HATA": "Kalibrasyon başarısız. Elektrotları kontrol edin.",
    "SES_DURAKLAT": "Sistem duraklatıldı.",
    "SES_DEVAM": "Sistem tekrar açık.",
    "SES_ELEKTROT": "Elektrot teması yok.",
    "SES_VERI_BASLA": "Veri toplama başlıyor. Ekrandaki yönergeleri izleyin.",
    "SES_VERI_TAMAM": "Veri toplama tamamlandı.",
}


def ses_listesi():
    """sesler.h → [(numara, ad, metin)]"""
    with open(SESLER_H, encoding="utf-8") as f:
        icerik = f.read()
    numara = {ad: int(n) for ad, n in re.findall(r"#define\s+(SES_\w+)\s+(\d+)", icerik)}
    metin = dict(SISTEM_SESLERI)
    for _ekran, cumle, ad in re.findall(r'\{"([^"]+)",\s*"([^"]+)",\s*(SES_\w+)\}', icerik):
        metin.setdefault(ad, cumle if cumle.endswith(("?", "!", ".")) else cumle + ".")
    eksik = [ad for ad in numara if ad not in metin]
    if eksik:
        raise SystemExit(f"Metni olmayan sesler: {eksik} (SISTEM_SESLERI'ne ekle)")
    return sorted((n, ad, metin[ad]) for ad, n in numara.items())


def wav_uret(liste, klasor):
    """Hepsini tek PowerShell çağrısıyla sentezler (Windows SAPI + OneCore Türkçe ses)."""
    satirlar = [
        '$v = New-Object -ComObject SAPI.SpVoice',
        '$k = New-Object -ComObject SAPI.SpObjectTokenCategory',
        '$k.SetId("HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Speech_OneCore\\Voices", $false)',
        '$t = $k.EnumerateTokens(); $ses = $null',
        'for ($i = 0; $i -lt $t.Count; $i++) { if ($t.Item($i).GetDescription() -like "*Turkish*") { $ses = $t.Item($i) } }',
        'if ($ses -eq $null) { Write-Error "Turkce ses bulunamadi"; exit 2 }',
        '$v.Voice = $ses; $v.Rate = -1',
        '$b = New-Object -ComObject SAPI.SpAudioFormat; $b.Type = 22',
    ]
    for n, _ad, metin in liste:
        yol = os.path.join(klasor, f"{n:04d}.wav")
        guvenli = metin.replace("'", "''")
        satirlar += [
            '$a = New-Object -ComObject SAPI.SpFileStream; $a.Format = $b',
            f"$a.Open('{yol}', 3, $false); $v.AudioOutputStream = $a; [void]$v.Speak('{guvenli}'); $a.Close()",
        ]
    betik = os.path.join(klasor, "sentez.ps1")
    with open(betik, "w", encoding="utf-8-sig") as f:
        f.write("\n".join(satirlar))
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", betik],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("Ses sentezlenemedi: " + (r.stderr or r.stdout)[-500:] +
                         "\nTürkçe konuşma paketi kurulu mu? (Ayarlar > Saat ve dil > Konuşma)")


SIKISTIRMA = 2.0   # yumuşak sıkıştırma: alçak kısımlar ~6 dB kalkar, tepeler yerinde kalır


def yukselt(veri):
    """Konuşma küçük hoparlörde gür duyulsun: Windows'un sesi ortalama -21..-28 dBFS (kısık) çıkıyor.
    Tepe 0 dB'e çekilir, tanh ile yumuşak sıkıştırılır (sessiz heceler yükselir), sonunda tepe -1 dBFS'e indirilir."""
    import numpy as np
    x = np.frombuffer(veri, np.int16).astype(np.float64) / 32768.0
    tepe = np.abs(x).max()
    if tepe <= 0:
        return veri
    x = np.tanh(SIKISTIRMA * x / tepe) / np.tanh(SIKISTIRMA)
    return (x * 10 ** (-1 / 20) * 32767).astype(np.int16).tobytes()


def mp3e_cevir(wav_yolu, mp3_yolu):
    import lameenc
    with wave.open(wav_yolu, "rb") as w:
        hz, kanal, veri = w.getframerate(), w.getnchannels(), w.readframes(w.getnframes())
    veri = yukselt(veri)
    sessizlik = b"\x00\x00" * kanal * int(hz * 0.12)   # DFPlayer parçanın başını bazen yutar
    e = lameenc.Encoder()
    e.set_bit_rate(64)
    e.set_in_sample_rate(hz)
    e.set_channels(kanal)
    e.set_quality(2)
    mp3 = e.encode(sessizlik + veri) + e.flush()
    with open(mp3_yolu, "wb") as f:
        f.write(mp3)


def main():
    liste = ses_listesi()
    os.makedirs(CIKTI, exist_ok=True)
    with tempfile.TemporaryDirectory() as gecici:
        print(f"{len(liste)} ses sentezleniyor (Microsoft Tolga)...")
        wav_uret(liste, gecici)
        for n, ad, metin in liste:
            hedef = os.path.join(CIKTI, f"{n:04d}.mp3")
            mp3e_cevir(os.path.join(gecici, f"{n:04d}.wav"), hedef)
            print(f"  {n:04d}.mp3  {ad:15s} {metin}")
    with open(os.path.join(os.path.dirname(CIKTI), "OKU_BENI.txt"), "w", encoding="utf-8") as f:
        f.write("Bu klasördeki 'mp3' klasörünü FAT32 biçimli microSD kartın KÖKÜNE kopyalayın.\n"
                "Kartta /mp3/0001.mp3, /mp3/0002.mp3 ... olmalı (dosya adları değiştirilmemeli).\n"
                "Liste ve metinler: als/cihaz/include/sesler.h ve als/sunucu/araclar/sesleri_olustur.py\n")
    print(f"Tamam: {CIKTI}")


if __name__ == "__main__":
    sys.exit(main())
