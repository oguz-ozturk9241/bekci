"""
FABRİKA · ADIM 9: Ocak-Ekim verisiyle, aile dengeli eğitim.

Kök nedene karşı üç düzeltme:
  1. Eylül-Ekim artık eğitimde (yükselen aileleri görsün).
  2. Az görülen zararlı ailelerin örnekleri daha ağır sayılır.
  3. Yeni aylar eski aylardan daha ağır sayılır.

Eylül-Ekim'in %25'i ayrılır: en iyi tur ve alarm eşiği orada seçilir.
Kasım-Aralık son sınavı en sonda bir kez yapılır.
Kullanım:  09_dengeli.py --deneme   |   09_dengeli.py
"""

import json
import math
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import psutil
import torch
from sklearn.metrics import roc_auc_score
from torch import nn

KOK = Path.home() / ".bekci" / "fabrika"
VEKTOR, MODEL = KOK / "vektor", KOK / "model"
BOYUT = 2381
TUR = 8
PAKET = 512
HAVUZ = 40000
EN_YUKSEK_HIZ = 0.002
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


def agirliklar(y, ay, aile, idx):
    """Az görülen aile = daha ağır. Sınır 0,5 ile 5 kat. Temiz ve zararlı toplamı eşitlenir."""
    w = np.ones(len(y), dtype=np.float32)
    z = idx[y[idx] == 1]
    say = Counter(aile[z].tolist())
    bilinen = [n for a, n in say.items() if a]
    orta = float(np.median(bilinen))
    w[z] = np.clip([math.sqrt(orta / say[a]) if a else 1.0 for a in aile[z]], .5, 5)
    w[idx] *= (1 + (ay[idx] - 1) / 9).astype(np.float32)
    t = idx[y[idx] == 0]
    w[z] *= len(z) / w[z].sum()
    w[t] *= len(t) / w[t].sum()
    w[t] *= w[z].sum() / w[t].sum()
    w[idx] /= w[idx].mean()
    return w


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
    ay, aile = np.load(VEKTOR / "ay_train.npy"), np.load(VEKTOR / "aile_train.npy")
    aile_t = np.load(VEKTOR / "aile_test.npy")

    # Kasım-Aralık etiketli eğitim kayıtlarının hepsi temiz; zamanı ele vermesin diye kullanılmaz.
    gecerli = np.flatnonzero(ay <= 10)
    son = gecerli[ay[gecerli] >= 9]
    dog = np.sort(rng.choice(son, int(len(son) * .25), replace=False))
    maske = np.zeros(len(ye), dtype=bool)
    maske[gecerli] = True
    maske[dog] = False
    egitim_idx = np.flatnonzero(maske)
    w = agirliklar(ye, ay, aile, egitim_idx)
    print(f"Öğrenme {len(egitim_idx):,} · kontrol {len(dog):,} (temiz {int((ye[dog] == 0).sum()):,}) · son sınav {len(yt):,}")
    print("Ağırlık örnekleri:", {a: round(float(w[egitim_idx[(aile[egitim_idx] == a)]].mean()), 2) for a in ("xtrat", "ramnit", "emotet", "triusor")})

    o = np.sort(rng.choice(egitim_idx, 50000, replace=False))
    A = np.asarray(Xe[o], dtype=np.float32)
    L = np.sign(A) * np.log1p(np.abs(A))
    ort, std = L.mean(0), L.std(0)
    std[std < 1e-6] = 1.0
    del A, L

    m = GucluAg()
    print("Düğme sayısı:", f"{sum(p.numel() for p in m.parameters() if p.requires_grad):,}")
    kayip = nn.BCEWithLogitsLoss(reduction="none")
    opt = torch.optim.AdamW(m.parameters(), lr=EN_YUKSEK_HIZ, weight_decay=1e-5)
    havuz_sayisi = 2 if deneme else math.ceil(len(egitim_idx) / HAVUZ)
    boyutlar = [min(HAVUZ, len(egitim_idx) - h * HAVUZ) for h in range(havuz_sayisi)]
    turlar = 1 if deneme else TUR
    plan = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=EN_YUKSEK_HIZ,
                                               total_steps=max(2, turlar * sum(math.ceil(n / PAKET) for n in boyutlar)))
    en_iyi, en_iyi_tur, durum, gunluk, basla = -1.0, 0, None, [], time.time()
    for tur in range(1, turlar + 1):
        karisik = rng.permutation(egitim_idx)
        toplam, sayi = 0.0, 0
        for h in range(havuz_sayisi):
            secim = np.sort(karisik[h * HAVUZ:(h + 1) * HAVUZ])
            P = on_isle(np.asarray(Xe[secim], dtype=np.float32), ort, std)
            Y, W = ye[secim].astype(np.float32), w[secim]
            sira = rng.permutation(len(Y))
            for i in range(0, len(Y), PAKET):
                j = sira[i:i + PAKET]
                if len(j) >= 2:
                    a = torch.from_numpy(W[j])
                    c = (kayip(m(torch.from_numpy(P[j])), torch.from_numpy(Y[j])) * a).sum() / a.sum()
                    opt.zero_grad(); c.backward(); opt.step()
                    toplam += float(c.item()) * len(j); sayi += len(j)
                plan.step()
        p = puanla(m, Xe, dog, ort, std)
        auc = float(roc_auc_score(ye[dog], p))
        if auc > en_iyi:
            en_iyi, en_iyi_tur = auc, tur
            durum = {k: v.clone() for k, v in m.state_dict().items()}
        gunluk.append({"tur": tur, "hata": toplam / sayi, "auc": auc, "sn": int(time.time() - basla)})
        print(f"Tur {tur}/{turlar} · hata {toplam / sayi:.4f} · kontrol AUC {auc:.4f} · doğruluk %{((p >= .5) == ye[dog]).mean() * 100:.2f} · {int(time.time() - basla)} sn")
    if deneme:
        print("DENEME TAMAM")
        return

    m.load_state_dict(durum)
    print(f"\nEn iyi tur: {en_iyi_tur} (kontrol AUC {en_iyi:.4f})")
    pd = puanla(m, Xe, dog, ort, std)
    temiz = np.sort(pd[ye[dog] == 0])
    esikler = {"%1": float(temiz[int(len(temiz) * .99)]), "%0,1": float(temiz[int(len(temiz) * .999)])}
    p = puanla(m, Xt, np.arange(len(yt)), ort, std)
    sonuc = {"en_iyi_tur": en_iyi_tur, "auc": float(roc_auc_score(yt, p)), "dogruluk": float(((p >= .5) == yt).mean()), "esikler": {}}
    print(f"SON SINAV (Kasım-Aralık) · AUC {sonuc['auc']:.4f} · doğruluk %{sonuc['dogruluk'] * 100:.2f}")
    for ad, e in esikler.items():
        ya, ka = float((p[yt == 1] >= e).mean()), float((p[yt == 0] >= e).mean())
        sonuc["esikler"][ad] = {"esik": e, "yakalama": ya, "yanlis_alarm": ka}
        print(f"Hedef yanlış alarm {ad}: zararlı yakalama %{ya * 100:.2f} · sınavdaki yanlış alarm %{ka * 100:.3f}")
    e = esikler["%0,1"]
    z = yt == 1
    kacan = z & (p < e)
    print(f"\nSınavda en çok kaçırılan aileler (sıkı ayar, toplam kaçan {int(kacan.sum()):,}):")
    aileler = []
    for ad, n in Counter(aile_t[z].tolist()).most_common(50):
        if ad and n >= 100:
            aileler.append({"aile": ad, "n": n, "kacirma": float(kacan[z & (aile_t == ad)].mean())})
    aileler.sort(key=lambda x: -x["kacirma"] * x["n"])
    for x in aileler[:8]:
        print(f"  {x['aile']:<16} {x['n']:>6,} · kaçırma %{x['kacirma'] * 100:.1f} · kaçanların %{x['kacirma'] * x['n'] / max(1, kacan.sum()) * 100:.1f}'i")
    sonuc["aileler"] = aileler[:10]
    torch.save(m.state_dict(), MODEL / "dengeli_ag.pt")
    np.savez(MODEL / "dengeli_olcek.npz", ort=ort, std=std)
    (MODEL / "dengeli_sonuc.json").write_text(json.dumps({"turlar": gunluk, "sinav": sonuc}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("DENGELİ MODEL KAYDEDİLDİ")


if __name__ == "__main__":
    main()
