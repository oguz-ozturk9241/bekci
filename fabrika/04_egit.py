"""
FABRİKA · ADIM 4: Zararlı dosya tanıyan sinir ağını eğitir.

    2.381 girdi -> 256 nöron -> 64 nöron -> 1 karar  (626.305 düğme)

Her pakette:  1) tahmin et  2) hatayı ölç  3) hatayı geriye dağıt  4) düğmeleri azıcık düzelt
Sınav verisi (test) eğitimde hiç görülmez, sadece en sonda bir kez kullanılır.
Kullanım:  04_egit.py --deneme   (kısa deneme)
           04_egit.py            (tam eğitim)
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
import psutil
import torch
from sklearn.metrics import roc_auc_score
from torch import nn

KOK = Path.home() / ".bekci" / "fabrika"
VEKTOR = KOK / "vektor"
MODEL = KOK / "model"
BOYUT = 2381
TUR = 8
PAKET = 512
OGRENME_HIZI = 0.001
PARCA = 20000               # Veri belleğe parça parça alınır.
DOGRULAMA = 30000
CEKIRDEK = 4
IZLENEN = {"Metin sayısı": 512, "Ort. metin uzunluğu": 513, "Metin karmaşıklığı": 611, "MZ izi": 615,
           "Dosya boyutu": 616, "İşlev sayısı": 620, "İmza": 623}


class Ag(nn.Module):
    def __init__(self):
        super().__init__()
        self.k1 = nn.Linear(BOYUT, 256)
        self.k2 = nn.Linear(256, 64)
        self.cikis = nn.Linear(64, 1)
        self.buk = nn.ReLU()

    def forward(self, x):
        return self.cikis(self.buk(self.k2(self.buk(self.k1(x))))).squeeze(1)


def on_isle(A, ort, std):
    """Çok büyük ve çok küçük sayıları aynı ölçeğe getirir."""
    return (np.sign(A) * np.log1p(np.abs(A)) - ort) / std


@torch.no_grad()
def puanla(m, X, idx, ort, std):
    m.eval()
    c = []
    for i in range(0, len(idx), 8192):
        A = on_isle(np.asarray(X[idx[i:i + 8192]], dtype=np.float32), ort, std)
        c.append(torch.sigmoid(m(torch.from_numpy(A))).numpy())
    m.train()
    return np.concatenate(c)


def yakalama(p, y, esik):
    return float((p[y == 1] >= esik).mean()), float((p[y == 0] >= esik).mean())


def main():
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    torch.set_num_threads(CEKIRDEK)
    deneme = "--deneme" in sys.argv
    torch.manual_seed(42)
    rng = np.random.default_rng(42)
    meta = json.loads((VEKTOR / "tamam.json").read_text(encoding="utf-8"))
    Xe = np.memmap(VEKTOR / "X_train.dat", dtype=np.float32, mode="r", shape=(meta["train"], BOYUT))
    ye = np.asarray(np.memmap(VEKTOR / "y_train.dat", dtype=np.int8, mode="r", shape=(meta["train"],)))
    Xt = np.memmap(VEKTOR / "X_test.dat", dtype=np.float32, mode="r", shape=(meta["test"], BOYUT))
    yt = np.asarray(np.memmap(VEKTOR / "y_test.dat", dtype=np.int8, mode="r", shape=(meta["test"],)))
    print(f"Eğitim {len(ye):,} (zararlı %{ye.mean() * 100:.1f}) · Sınav {len(yt):,} (zararlı %{yt.mean() * 100:.1f})")

    karisik = rng.permutation(len(ye))
    dog = np.sort(karisik[:DOGRULAMA])
    egitim_maske = np.ones(len(ye), dtype=bool)
    egitim_maske[dog] = False
    ornek = np.sort(rng.choice(np.flatnonzero(egitim_maske), 50000, replace=False))
    A = np.asarray(Xe[ornek], dtype=np.float32)
    L = np.sign(A) * np.log1p(np.abs(A))
    ort, std = L.mean(0), L.std(0)
    std[std < 1e-6] = 1.0
    del A, L

    m = Ag()
    print("Düğme sayısı:", f"{sum(p.numel() for p in m.parameters()):,}")
    kayip = nn.BCEWithLogitsLoss()
    opt = torch.optim.Adam(m.parameters(), lr=OGRENME_HIZI)
    gunluk = {"izlenen": list(IZLENEN), "turlar": []}

    def dugmeler():
        w = m.k1.weight.detach().numpy()
        return {k: round(float(w[0, i]), 5) for k, i in IZLENEN.items()}

    bas = puanla(m, Xe, dog, ort, std)
    print(f"Eğitimsiz beyin · doğrulama AUC {roc_auc_score(ye[dog], bas):.4f} · doğruluk %{((bas >= .5) == ye[dog]).mean() * 100:.1f}")
    gunluk["baslangic"] = {"auc": float(roc_auc_score(ye[dog], bas)), "dugme": dugmeler()}

    tek_adim = False
    basla = time.time()
    turlar = 1 if deneme else TUR
    for tur in range(1, turlar + 1):
        parcalar = rng.permutation(range(0, len(ye), PARCA))
        if deneme:
            parcalar = parcalar[:2]
        toplam, sayi = 0.0, 0
        for b in parcalar:
            son = min(b + PARCA, len(ye))
            secim = np.flatnonzero(egitim_maske[b:son]) + b
            P = on_isle(np.asarray(Xe[secim], dtype=np.float32), ort, std)
            Y = ye[secim].astype(np.float32)
            sira = rng.permutation(len(Y))
            for i in range(0, len(Y), PAKET):
                j = sira[i:i + PAKET]
                x, h = torch.from_numpy(P[j]), torch.from_numpy(Y[j])
                if not tek_adim:
                    once_d = dugmeler()
                    with torch.no_grad():
                        once_p = torch.sigmoid(m(x[:1])).item()
                c = kayip(m(x), h)              # 1-2. Tahmin et, hatayı ölç.
                opt.zero_grad()
                c.backward()                    # 3. Hatayı geriye dağıt.
                opt.step()                      # 4. Düğmeleri azıcık düzelt.
                if not tek_adim:
                    tek_adim = True
                    with torch.no_grad():
                        sonra_p = torch.sigmoid(m(x[:1])).item()
                    sonra_d = dugmeler()
                    gunluk["tek_adim"] = {"cevap": int(h[0].item()), "once_tahmin": once_p, "sonra_tahmin": sonra_p,
                                          "hata": float(c.item()), "once": once_d, "sonra": sonra_d}
                    print(f"\nİLK ADIM (gerçek bir dosya) · cevap {int(h[0].item())} · tahmin %{once_p * 100:.2f} -> %{sonra_p * 100:.2f}")
                    for k in IZLENEN:
                        print(f"  {k:<22} {once_d[k]:+.5f} -> {sonra_d[k]:+.5f}")
                    print()
                toplam += float(c.item()) * len(j)
                sayi += len(j)
        p = puanla(m, Xe, dog, ort, std)
        auc = float(roc_auc_score(ye[dog], p))
        kayit = {"tur": tur, "hata": toplam / sayi, "auc": auc, "dogruluk": float(((p >= .5) == ye[dog]).mean()),
                 "sn": int(time.time() - basla), "dugme": dugmeler()}
        gunluk["turlar"].append(kayit)
        print(f"Tur {tur}/{turlar} · hata {kayit['hata']:.4f} · doğrulama AUC {auc:.4f} · doğruluk %{kayit['dogruluk'] * 100:.2f} · {kayit['sn']} sn")

    if deneme:
        print("DENEME TAMAM")
        return

    p_dog = puanla(m, Xe, dog, ort, std)
    temiz = np.sort(p_dog[ye[dog] == 0])
    esikler = {"%1": float(temiz[int(len(temiz) * .99)]), "%0,1": float(temiz[int(len(temiz) * .999)])}
    p = puanla(m, Xt, np.arange(len(yt)), ort, std)
    sonuc = {"auc": float(roc_auc_score(yt, p)), "dogruluk": float(((p >= .5) == yt).mean()), "esikler": {}}
    print(f"\nSON SINAV (hiç görülmemiş, daha yeni {len(yt):,} dosya)")
    print(f"AUC {sonuc['auc']:.4f} · doğruluk %{sonuc['dogruluk'] * 100:.2f}")
    for ad, e in esikler.items():
        ya, ka = yakalama(p, yt, e)
        sonuc["esikler"][ad] = {"esik": e, "yakalama": ya, "yanlis_alarm": ka}
        print(f"Hedef yanlış alarm {ad}: zararlı yakalama %{ya * 100:.2f} · sınavdaki yanlış alarm %{ka * 100:.3f}")
    gunluk["sinav"] = sonuc
    MODEL.mkdir(parents=True, exist_ok=True)
    torch.save(m.state_dict(), MODEL / "ag.pt")
    np.savez(MODEL / "olcek.npz", ort=ort, std=std)
    (MODEL / "gunluk.json").write_text(json.dumps(gunluk, ensure_ascii=False, indent=1), encoding="utf-8")
    print("MODEL KAYDEDİLDİ")


if __name__ == "__main__":
    main()
