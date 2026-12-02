"""Sunucu keşfi: cihaz, sunucunun IP'sini bilmeden onu bulabilsin.

Cihaz ağa UDP yayını (broadcast) atar:  "ALS_KIM"
Bu dinleyici cevap verir:              "ALS_SUNUCU <mqtt portu>"
Cihaz, cevabın GELDİĞİ adresi sunucu olarak kullanır. Bilgisayarın IP'si değişse de kod değişmez.
(Otopark projesindeki yöntemin aynısı; port farklı olduğu için iki sunucu aynı anda çalışabilir.)
"""
import logging
import socket
import threading

import ayarlar

SORU = b"ALS_KIM"
log = logging.getLogger("als.kesif")


def _dinle(sock):
    cevap = f"ALS_SUNUCU {ayarlar.MQTT_PORTU}".encode()
    while True:
        try:
            veri, adres = sock.recvfrom(64)
            if veri.strip() == SORU:
                sock.sendto(cevap, adres)
                log.info("Kesif: %s sunucuyu sordu", adres[0])
        except OSError:
            continue        # Windows'ta ulaşamayan önceki cevap bir sonraki okumada hata verebilir


def baslat():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((ayarlar.DINLEME_ADRESI, ayarlar.KESIF_PORTU))
    except OSError:
        log.error("UDP %d kullanimda: sunucu zaten acik olabilir. Kesif calismayacak.", ayarlar.KESIF_PORTU)
        return False
    threading.Thread(target=_dinle, args=(sock,), name="kesif", daemon=True).start()
    return True
