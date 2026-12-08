"""
FABRİKA · ADIM 12: Model, Windows'un kendi temiz programlarına ne diyor?
Dosyaları çalıştırmaz. Sadece toplu sonuç ve en yüksek puanlı dosya adlarını yazar.
"""

import random
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dosya_model import DosyaModeli  # noqa: E402

ORNEK = 1000


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    m = DosyaModeli()
    aday = [p for p in Path(r"C:\Windows\System32").iterdir() if p.suffix.lower() in (".exe", ".dll") and p.is_file()]
    random.Random(7).shuffle(aday)
    sonuc, hata, t = [], Counter(), time.time()
    for p in aday[:ORNEK]:
        try:
            r = m.dosya(p)
            sonuc.append((r["puan"], r["seviye"], p.name))
        except Exception as e:
            hata[type(e).__name__] += 1
    n = len(sonuc)
    s = Counter(x[1] for x in sonuc)
    P = np.array([x[0] for x in sonuc])
    print(f"Puanlanan {n} · hata {dict(hata)} · dosya başı {(time.time() - t) / max(n, 1):.2f} sn")
    print(f"Eşikler: dikkat {m.dikkat:.4f} · yüksek {m.yuksek:.4f}")
    for k in ("dusuk", "dikkat", "yuksek"):
        print(f"{k:<7} {s[k]:>5} · %{s[k] / n * 100:.2f}")
    print("Puan yüzdelikleri 50/90/99:", np.round(np.percentile(P, [50, 90, 99]), 4).tolist())
    print("En yüksek 8:", [(a, round(b, 3)) for b, _, a in sorted(sonuc, reverse=True)[:8]])


if __name__ == "__main__":
    main()
