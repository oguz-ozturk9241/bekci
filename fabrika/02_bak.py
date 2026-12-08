"""
FABRİKA · ADIM 2: Gerçek EMBER kayıtlarına bakar. Hiçbir şey değiştirmez.
Kayıtta dosyanın kendisi yok, sadece ondan çıkarılmış özellikler var.
"""

import json
import sys
from pathlib import Path

HAM = Path.home() / ".bekci" / "fabrika" / "ham"


def kisalt(x):
    if isinstance(x, list):
        return f"liste, {len(x)} öğe"
    if isinstance(x, dict):
        return f"sözlük, {len(x)} alan: " + ", ".join(list(x)[:6])
    return repr(x)[:60]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dosyalar = sorted(HAM.glob("*.jsonl"))
    print("Dosyalar:", ", ".join(f"{d.name} ({d.stat().st_size / 1024 ** 3:.2f} GB)" for d in dosyalar))
    ornek = {}
    sayac = {}
    with open(dosyalar[0], encoding="utf-8") as f:
        for i, satir in enumerate(f):
            r = json.loads(satir)
            sayac[r["label"]] = sayac.get(r["label"], 0) + 1
            ornek.setdefault(r["label"], r)
            if i >= 4999:
                break
    print("İlk 5000 kayıtta etiketler:", sayac)
    r = ornek.get(1) or next(iter(ornek.values()))
    print("\nKayıt alanları:")
    for k, v in r.items():
        if k in ("sha256", "md5"):
            continue
        print(f"  {k:<16} {kisalt(v)}")
    print("\nZARARLI ÖRNEK · general:", r["general"])
    print("strings:", {k: v for k, v in r["strings"].items() if k != "printabledist"})
    print("header.coff:", r["header"]["coff"])
    print("imports kütüphane:", {k: len(v) for k, v in list(r["imports"].items())[:6]})
    t = ornek.get(0)
    if t:
        print("\nTEMİZ ÖRNEK · general:", t["general"])
        print("strings:", {k: v for k, v in t["strings"].items() if k != "printabledist"})
        print("imports kütüphane:", {k: len(v) for k, v in list(t["imports"].items())[:6]})


if __name__ == "__main__":
    main()
