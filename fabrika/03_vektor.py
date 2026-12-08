"""
FABRİKA · ADIM 3: Her EMBER kaydını 2.381 sayıya çevirir.
Modelin göreceği şey budur. Etiketsiz kayıtlar (label = -1) eğitime alınmaz.
Kullanım:  03_vektor.py --deneme   (2.048 kayıtla hız ve boyut kontrolü)
           03_vektor.py            (bütün veri)
"""

import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

for _d in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_d] = "1"

import numpy as np
import psutil
from sklearn.feature_extraction import FeatureHasher

KOK = Path.home() / ".bekci" / "fabrika"
HAM = KOK / "ham"
VEKTOR = KOK / "vektor"
BOYUT = 2381
PAKET = 2048
ISCI = 4                    # 16 iş parçacığının sadece 4'ü kullanılır, bilgisayar kilitlenmesin.
SAYILAR = {"train": 600000, "test": 200000}

BOLUMLER = [("histogram", 256), ("byteentropy", 256), ("strings", 104), ("general", 10), ("header", 62),
            ("section", 255), ("imports", 1280), ("exports", 128), ("datadirectories", 30)]


def h(n, tur="string"):
    return FeatureHasher(n, input_type=tur, alternate_sign=True, dtype=np.float32)


H10, H50, H50P, H128, H256, H1024 = h(10), h(50), h(50, "pair"), h(128), h(256), h(1024)


def kes(x):
    return [str(s) for s in x if s is not None]


def vektorle(kayitlar):
    n = len(kayitlar)
    X = np.zeros((n, BOYUT), dtype=np.float32)

    for i, r in enumerate(kayitlar):
        a = np.asarray(r["histogram"], dtype=np.float32)
        X[i, 0:256] = a / max(float(a.sum()), 1.0)
        b = np.asarray(r["byteentropy"], dtype=np.float32)
        X[i, 256:512] = b / max(float(b.sum()), 1.0)
        s = r["strings"]
        X[i, 512:515] = [s["numstrings"], s["avlength"], s["printables"]]
        p = np.asarray(s["printabledist"], dtype=np.float32)
        X[i, 515:611] = p / (s["printables"] if s["printables"] > 0 else 1.0)
        X[i, 611:616] = [s["entropy"], s["paths"], s["urls"], s["registry"], s["MZ"]]
        g = r["general"]
        X[i, 616:626] = [g["size"], g["vsize"], g["has_debug"], g["exports"], g["imports"], g["has_relocations"],
                         g["has_resources"], g["has_signature"], g["has_tls"], g["symbols"]]
        o = r["header"]["optional"]
        X[i, 626] = r["header"]["coff"]["timestamp"]
        X[i, 677:688] = [o["major_image_version"], o["minor_image_version"], o["major_linker_version"],
                         o["minor_linker_version"], o["major_operating_system_version"],
                         o["minor_operating_system_version"], o["major_subsystem_version"],
                         o["minor_subsystem_version"], o["sizeof_code"], o["sizeof_headers"], o["sizeof_heap_commit"]]
        d = r["section"]["sections"]
        X[i, 688:693] = [len(d), sum(1 for x in d if x["size"] == 0), sum(1 for x in d if x["name"] == ""),
                         sum(1 for x in d if "MEM_READ" in x["props"] and "MEM_EXECUTE" in x["props"]),
                         sum(1 for x in d if "MEM_WRITE" in x["props"])]
        for j, dd in enumerate(r["datadirectories"][:15]):
            X[i, 2351 + 2 * j] = dd["size"]
            X[i, 2351 + 2 * j + 1] = dd["virtual_address"]

    X[:, 627:637] = H10.transform([kes([r["header"]["coff"]["machine"]]) for r in kayitlar]).toarray()
    X[:, 637:647] = H10.transform([kes(r["header"]["coff"]["characteristics"]) for r in kayitlar]).toarray()
    X[:, 647:657] = H10.transform([kes([r["header"]["optional"]["subsystem"]]) for r in kayitlar]).toarray()
    X[:, 657:667] = H10.transform([kes(r["header"]["optional"]["dll_characteristics"]) for r in kayitlar]).toarray()
    X[:, 667:677] = H10.transform([kes([r["header"]["optional"]["magic"]]) for r in kayitlar]).toarray()

    X[:, 693:743] = H50P.transform([[(x["name"], x["size"]) for x in r["section"]["sections"]] for r in kayitlar]).toarray()
    X[:, 743:793] = H50P.transform([[(x["name"], x["entropy"]) for x in r["section"]["sections"]] for r in kayitlar]).toarray()
    X[:, 793:843] = H50P.transform([[(x["name"], x["vsize"]) for x in r["section"]["sections"]] for r in kayitlar]).toarray()
    X[:, 843:893] = H50.transform([[str(r["section"]["entry"])] for r in kayitlar]).toarray()
    X[:, 893:943] = H50.transform([[p for x in r["section"]["sections"] if x["name"] == r["section"]["entry"]
                                    for p in x["props"]] for r in kayitlar]).toarray()

    X[:, 943:1199] = H256.transform([list({k.lower() for k in r["imports"]}) for r in kayitlar]).toarray()
    X[:, 1199:2223] = H1024.transform([[k.lower() + ":" + e for k, v in r["imports"].items() for e in v]
                                       for r in kayitlar]).toarray()
    X[:, 2223:2351] = H128.transform([[e[:10000] for e in r["exports"]] for r in kayitlar]).toarray()
    return np.nan_to_num(X, nan=0.0, posinf=0.0, neginf=0.0)


def isle(satirlar):
    kayitlar = [json.loads(s) for s in satirlar]
    secili = [r for r in kayitlar if r["label"] in (0, 1)]
    if not secili:
        return np.zeros((0, BOYUT), dtype=np.float32), np.zeros(0, dtype=np.int8), len(kayitlar)
    return vektorle(secili), np.asarray([r["label"] for r in secili], dtype=np.int8), len(kayitlar)


def isci_baslat():
    try:
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    except psutil.Error:
        pass


def paketler(dosyalar):
    p = []
    for d in dosyalar:
        with open(d, encoding="utf-8") as f:
            for satir in f:
                p.append(satir)
                if len(p) == PAKET:
                    yield p
                    p = []
    if p:
        yield p


def yaz(ad, dosyalar, havuz):
    n = SAYILAR[ad]
    X = np.memmap(VEKTOR / f"X_{ad}.dat", dtype=np.float32, mode="w+", shape=(n, BOYUT))
    y = np.memmap(VEKTOR / f"y_{ad}.dat", dtype=np.int8, mode="w+", shape=(n,))
    yazilan, okunan, bekleyen, basla = 0, 0, [], time.time()

    def bosalt(limit):
        nonlocal yazilan, okunan
        while len(bekleyen) > limit:
            A, b, k = bekleyen.pop(0).result()
            X[yazilan:yazilan + len(b)] = A
            y[yazilan:yazilan + len(b)] = b
            yazilan += len(b)
            okunan += k
            if okunan % (PAKET * 25) < PAKET:
                print(f"{ad}: {yazilan:,} etiketli · {okunan:,} okundu · {int(time.time() - basla)} sn", flush=True)

    for p in paketler(dosyalar):
        bekleyen.append(havuz.submit(isle, p))
        bosalt(ISCI * 2)                       # Belleğe aşırı yığılmasın.
    bosalt(0)
    X.flush(); y.flush()
    if yazilan != n:
        raise SystemExit(f"{ad}: beklenen {n}, bulunan {yazilan}")
    print(f"{ad} TAMAM: {yazilan:,} kayıt · zararlı oranı {float(np.mean(y)):.3f} · {int(time.time() - basla)} sn", flush=True)


def main():
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    isci_baslat()
    if "--deneme" in sys.argv:
        with open(HAM / "train_features_1.jsonl", encoding="utf-8") as f:
            s = [next(f) for _ in range(PAKET)]
        t = time.time(); A, b, _ = isle(s); sure = time.time() - t
        print(f"boyut {A.shape} | zararlı {int(b.sum())}/{len(b)} | NaN {int(np.isnan(A).sum())} | {sure:.2f} sn/paket")
        print("boş sütun oranı:", round(float((np.abs(A).sum(0) == 0).mean()), 3))
        print(f"tahmini süre ({ISCI} işçi): {sure * (1000000 / PAKET) / ISCI / 60:.0f} dk")
        return
    VEKTOR.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(ISCI, initializer=isci_baslat) as havuz:
        yaz("train", [HAM / f"train_features_{i}.jsonl" for i in range(6)], havuz)
        yaz("test", [HAM / "test_features.jsonl"], havuz)
    (VEKTOR / "tamam.json").write_text(json.dumps({"boyut": BOYUT, **SAYILAR}), encoding="utf-8")
    print("HEPSİ TAMAM", flush=True)


if __name__ == "__main__":
    main()
