"""
FABRİKA · ADIM 6: Daha derin sinir ağı.

    2.381 girdi -> 1024 -> 512 -> 256 nöron -> 1 karar

İlk modele göre üç yenilik:
  Dengeleme (BatchNorm): Her katmanın sayılarını sağlıklı aralıkta tutar.
  Unutturma (Dropout):   Eğitimde rastgele nöronları kapatır, ezberi zorlaştırır.
  Azalan adım:           Önce büyük, sona doğru çok küçük düzeltmeler yapar.

En iyi tur, sınavla değil ayrı doğrulama verisiyle seçilir. Sınav en sonda bir kez yapılır.
Kullanım:  06_guclu_ag.py --deneme   |   06_guclu_ag.py
"""

import json
import math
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
TUR = 12
PAKET = 512
EN_YUKSEK_HIZ = 0.002
PARCA = 20000
DOGRULAMA = 30000
CEKIRDEK = 4


class GucluAg(nn.Module):
    def __init__(self):
        super().__init__()
        def blok(g, c, d):
            return [nn.Linear(g, c), nn.BatchNorm1d(c), nn.ReLU(), nn.Dropout(d)]
        self.ag = nn.Sequential(*blok(BOYUT, 1024, .25), *blok(1024, 512, .25), *blok(512, 256, .15), nn.Linear(256, 1))

    def forward(self, x):
        return self.ag(x).squeeze(1)


def on_isle(A, ort, std):
    return np.clip((np.sign(A) * np.log1p(np.abs(A)) - ort) / std, -10, 10).astype(np.float32)


@torch.no_grad()
def puanla(m, X, idx, ort, std):
    m.eval()
    c = []
    for i in range(0, len(idx), 8192):
        A = on_isle(np.asarray(X[idx[i:i + 8192]], dtype=np.float32), ort, std)
        c.append(torch.sigmoid(m(torch.from_numpy(A))).numpy())
    m.train()
    return np.concatenate(c)


def main():
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    torch.set_num_threads(CEKIRDEK)
    torch.manual_seed(42)
    deneme = "--deneme" in sys.argv
    rng = np.random.default_rng(42)
    meta = json.loads((VEKTOR / "tamam.json").read_text(encoding="utf-8"))
    Xe = np.memmap(VEKTOR / "X_train.dat", dtype=np.float32, mode="r", shape=(meta["train"], BOYUT))
    ye = np.asarray(np.memmap(VEKTOR / "y_train.dat", dtype=np.int8, mode="r", shape=(meta["train"],)))
    Xt = np.memmap(VEKTOR / "X_test.dat", dtype=np.float32, mode="r", shape=(meta["test"], BOYUT))
    yt = np.asarray(np.memmap(VEKTOR / "y_test.dat", dtype=np.int8, mode="r", shape=(meta["test"],)))

    karisik = rng.permutation(len(ye))
    dog = np.sort(karisik[:DOGRULAMA])          # Önceki modellerle aynı doğrulama dosyaları.
    maske = np.ones(len(ye), dtype=bool)
    maske[dog] = False
    ornek = np.sort(rng.choice(np.flatnonzero(maske), 50000, replace=False))
    A = np.asarray(Xe[ornek], dtype=np.float32)
    L = np.sign(A) * np.log1p(np.abs(A))
    ort, std = L.mean(0), L.std(0)
    std[std < 1e-6] = 1.0
    del A, L

    m = GucluAg()
    print("Düğme sayısı:", f"{sum(p.numel() for p in m.parameters() if p.requires_grad):,}")
    kayip = nn.BCEWithLogitsLoss()
    opt = torch.optim.AdamW(m.parameters(), lr=EN_YUKSEK_HIZ, weight_decay=1e-5)
    turlar = 1 if deneme else TUR
    parca_sayisi = 2 if deneme else math.ceil(len(ye) / PARCA)
    adim = (math.ceil(PARCA / PAKET) + 1) * parca_sayisi * turlar
    plan = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=EN_YUKSEK_HIZ, total_steps=adim)
    en_iyi, en_iyi_tur, en_iyi_durum = -1.0, 0, None
    gunluk = []
    basla = time.time()
    for tur in range(1, turlar + 1):
        parcalar = rng.permutation(range(0, len(ye), PARCA))[:parca_sayisi]
        toplam, sayi = 0.0, 0
        for b in parcalar:
            son = min(b + PARCA, len(ye))
            secim = np.flatnonzero(maske[b:son]) + b
            P = on_isle(np.asarray(Xe[secim], dtype=np.float32), ort, std)
            Y = ye[secim].astype(np.float32)
            sira = rng.permutation(len(Y))
            for i in range(0, len(Y), PAKET):
                j = sira[i:i + PAKET]
                if len(j) < 2:
                    continue
                c = kayip(m(torch.from_numpy(P[j])), torch.from_numpy(Y[j]))
                opt.zero_grad()
                c.backward()
                opt.step()
                plan.step()
                toplam += float(c.item()) * len(j)
                sayi += len(j)
        p = puanla(m, Xe, dog, ort, std)
        auc = float(roc_auc_score(ye[dog], p))
        if auc > en_iyi:
            en_iyi, en_iyi_tur = auc, tur
            en_iyi_durum = {k: v.clone() for k, v in m.state_dict().items()}
        k = {"tur": tur, "hata": toplam / sayi, "auc": auc, "dogruluk": float(((p >= .5) == ye[dog]).mean()),
             "sn": int(time.time() - basla)}
        gunluk.append(k)
        print(f"Tur {tur}/{turlar} · hata {k['hata']:.4f} · doğrulama AUC {auc:.4f} · doğruluk %{k['dogruluk'] * 100:.2f} · {k['sn']} sn")
    if deneme:
        print("DENEME TAMAM")
        return

    m.load_state_dict(en_iyi_durum)
    print(f"\nEn iyi tur: {en_iyi_tur} (doğrulama AUC {en_iyi:.4f})")
    pd = puanla(m, Xe, dog, ort, std)
    temiz = np.sort(pd[ye[dog] == 0])
    p = puanla(m, Xt, np.arange(len(yt)), ort, std)
    sonuc = {"en_iyi_tur": en_iyi_tur, "auc": float(roc_auc_score(yt, p)), "dogruluk": float(((p >= .5) == yt).mean()), "esikler": {}}
    print(f"SON SINAV · AUC {sonuc['auc']:.4f} · doğruluk %{sonuc['dogruluk'] * 100:.2f}")
    for ad, o in (("%1", .99), ("%0,1", .999)):
        e = float(temiz[int(len(temiz) * o)])
        ya, ka = float((p[yt == 1] >= e).mean()), float((p[yt == 0] >= e).mean())
        sonuc["esikler"][ad] = {"esik": e, "yakalama": ya, "yanlis_alarm": ka}
        print(f"Hedef yanlış alarm {ad}: zararlı yakalama %{ya * 100:.2f} · sınavdaki yanlış alarm %{ka * 100:.3f}")
    MODEL.mkdir(parents=True, exist_ok=True)
    torch.save(m.state_dict(), MODEL / "guclu_ag.pt")
    np.savez(MODEL / "guclu_olcek.npz", ort=ort, std=std)
    (MODEL / "guclu_sonuc.json").write_text(json.dumps({"turlar": gunluk, "sinav": sonuc}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("GÜÇLÜ MODEL KAYDEDİLDİ")


if __name__ == "__main__":
    main()
