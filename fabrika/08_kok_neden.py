"""
FABRİKA · ADIM 8: En çok kaçırılan aileler eğitimde ne kadar görülmüş?
Modeli değiştirmez. Sadece ay ve aile bilgilerini sayar.
"""

import json
import sys
from pathlib import Path

import numpy as np

KOK = Path.home() / ".bekci" / "fabrika"
V, M = KOK / "vektor", KOK / "model"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    meta = json.loads((V / "tamam.json").read_text(encoding="utf-8"))
    y = np.asarray(np.memmap(V / "y_train.dat", dtype=np.int8, mode="r", shape=(meta["train"],)))
    ay, aile = np.load(V / "ay_train.npy"), np.load(V / "aile_train.npy")
    a = json.loads((M / "zaman_sonuc.json").read_text(encoding="utf-8"))["analiz"]
    z = y == 1
    ogr, kon = z & (ay <= 8), z & (ay >= 9) & (ay <= 10)
    toplam_kacan = a["toplam_kacirma"] * int(kon.sum())
    print(f"Eylül-Ekim zararlı: {int(kon.sum()):,} · kaçan: {toplam_kacan:,.0f}\n")
    print(f"{'aile':<12}{'Oca-Ağu':>9}{'Eyl-Eki':>9}{'kaçırma':>9}{'kaçanların payı':>17}   son 3 ay (Haz/Tem/Ağu)")
    birikim = 0.0
    for x in a["aileler"]:
        ad = x["aile"]
        k = x["kacirma"] * x["n"]
        birikim += k
        son = [int(((aile == ad) & z & (ay == m)).sum()) for m in (6, 7, 8)]
        print(f"{ad:<12}{int(((aile == ad) & ogr).sum()):>9,}{int(((aile == ad) & kon).sum()):>9,}"
              f"{'%' + format(x['kacirma'] * 100, '.1f'):>9}{'%' + format(k / toplam_kacan * 100, '.1f'):>17}   {son}")
    print(f"\nBu 10 aile, kaçırılanların %{birikim / toplam_kacan * 100:.1f}'i")
    print("\nAy ay zararlı içindeki pay:")
    for ad in [x["aile"] for x in a["aileler"][:4]]:
        print(f"{ad:<10}", " ".join(f"{m}:%{((aile == ad) & z & (ay == m)).sum() / max(1, (z & (ay == m)).sum()) * 100:.1f}" for m in range(1, 11)))


if __name__ == "__main__":
    main()
