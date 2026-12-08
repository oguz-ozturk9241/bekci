"""
FABRİKA · ADIM 11: Bizim okuyucu EMBER ile aynı dili konuşuyor mu?
EMBER'deki kelimeleri, Windows'un kendi programlarından çıkan kelimelerle karşılaştırır.
Dosyaları çalıştırmaz. Sadece toplu sayıları yazar.
"""

import json
import random
import sys
from collections import Counter
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pe_oku  # noqa: E402

HAM = Path.home() / ".bekci" / "fabrika" / "ham"
EMBER_ORNEK = 30000
DOSYA_ORNEK = 300


def kelimeler(r):
    o = r["header"]["optional"]
    c = r["header"]["coff"]
    return {"machine": [c["machine"]], "characteristics": c["characteristics"], "subsystem": [o["subsystem"]],
            "dll_characteristics": o["dll_characteristics"], "magic": [o["magic"]],
            "props": [p for s in r["section"]["sections"] for p in s["props"]]}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    ember = {}
    with open(HAM / "train_features_1.jsonl", encoding="utf-8") as f:
        for i, s in enumerate(f):
            if i >= EMBER_ORNEK:
                break
            for k, v in kelimeler(json.loads(s)).items():
                ember.setdefault(k, Counter()).update(v)
    kok = Path(r"C:\Windows\System32")
    adaylar = [p for p in kok.iterdir() if p.suffix.lower() in (".exe", ".dll") and p.is_file()]
    random.Random(42).shuffle(adaylar)
    bizim, ok, hata = {}, 0, Counter()
    for p in adaylar[:DOSYA_ORNEK]:
        try:
            r = pe_oku.dosyadan(p)
            assert sum(r["histogram"]) == r["general"]["size"]
            assert sum(r["byteentropy"]) > 0
            for k, v in kelimeler(r).items():
                bizim.setdefault(k, Counter()).update(v)
            ok += 1
        except Exception as e:
            hata[type(e).__name__] += 1
    print(f"Okunan {ok}/{min(DOSYA_ORNEK, len(adaylar))} · hata {dict(hata)}")
    for k in ember:
        yabanci = sorted(set(bizim.get(k, {})) - set(ember[k]))
        print(f"{k:<20} EMBER {len(ember[k]):>3} kelime · bizde {len(bizim.get(k, {})):>3} · EMBER'de olmayan: {yabanci}")
    print("EMBER magic:", dict(ember["magic"]), "| bizim:", dict(bizim.get("magic", {})))
    print("EMBER dll örnek:", [a for a, _ in ember["dll_characteristics"].most_common(6)])


if __name__ == "__main__":
    main()
