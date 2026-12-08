"""
FABRİKA · ADIM 1: EMBER arşivini açar.
Sadece veri dosyalarını çıkarır, hiçbirini çalıştırmaz. Hedef klasörün dışına yazmaya izin vermez.
"""

import sys
import tarfile
import time
from pathlib import Path

import psutil

ARSIV = Path.home() / ".bekci" / "fabrika" / "indirme" / "ember_dataset_2018_2.tar.bz2"
HEDEF = Path.home() / ".bekci" / "fabrika" / "ham"
IZINLI = (".jsonl",)


def main():
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    HEDEF.mkdir(parents=True, exist_ok=True)
    basla = time.time()
    toplam = 0
    with tarfile.open(ARSIV, "r|bz2") as t:
        for u in t:
            if not u.isfile() or not u.name.endswith(IZINLI):
                print("atlandı:", u.name)
                continue
            u.name = Path(u.name).name          # Klasör bilgisi atılır, sadece dosya adı kalır.
            t.extract(u, HEDEF, filter="data")
            toplam += u.size
            print(f"{u.name}: {u.size / 1024 ** 3:.2f} GB · {int(time.time() - basla)} sn")
    print(f"TAMAM: {toplam / 1024 ** 3:.2f} GB · {int(time.time() - basla)} sn")


if __name__ == "__main__":
    main()
