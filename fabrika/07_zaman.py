"""
FABRİKA · ADIM 7: Zaman sırasıyla eğitim ve hata analizi.

    Ocak-Ağustos ile öğren -> Eylül-Ekim ile kontrol et -> Kasım-Aralık son sınav

Yeni aylardaki dosyalar eğitimde daha ağır sayılır.
"Neyi kaçırıyor?" sorusu sınavla değil, Eylül-Ekim verisiyle incelenir.
Kullanım:  07_zaman.py --deneme   |   07_zaman.py
"""

import json
import math
import re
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
HAM, VEKTOR, MODEL = KOK / "ham", KOK / "vektor", KOK / "model"
BOYUT = 2381
TUR = 12
PAKET = 512
EN_YUKSEK_HIZ = 0.002
HAVUZ = 40000
CEKIRDEK = 4
RE_AY = re.compile(r'"appeared":\s*"\d{4}-(\d{2})"')
RE_ET = re.compile(r'"label":\s*(-?\d)')
RE_AI = re.compile(r'"avclass":\s*"([^"]*)"')


class GucluAg(nn.Module):
    def __init__(self):
        super().__init__()
        def blok(g, c, d):
            return [nn.Linear(g, c), nn.BatchNorm1d(c), nn.ReLU(), nn.Dropout(d)]
        self.ag = nn.Sequential(*blok(BOYUT, 1024, .25), *blok(1024, 512, .25), *blok(512, 256, .15), nn.Linear(256, 1))

    def forward(self, x):
        return self.ag(x).squeeze(1)


def bilgi_oku(ad, dosyalar, y):
    yol_a, yol_f = VEKTOR / f"ay_{ad}.npy", VEKTOR / f"aile_{ad}.npy"
    if yol_a.exists() and yol_f.exists():
        return np.load(yol_a), np.load(yol_f)
    aylar, aileler, etiket = [], [], []
    for d in dosyalar:
        with open(d, encoding="utf-8") as f:
            for s in f:
                b = s[:400]
                e = int(RE_ET.search(b).group(1))
                if e in (0, 1):
                    aylar.append(int(RE_AY.search(b).group(1)))
                    m = RE_AI.search(b)
                    aileler.append((m.group(1) if m else "")[:24])
                    etiket.append(e)
    if not np.array_equal(np.asarray(etiket, dtype=np.int8), y):
        raise SystemExit(f"{ad}: kayıt sırası vektörlerle uyuşmuyor")
    a, f_ = np.asarray(aylar, dtype=np.int8), np.asarray(aileler, dtype="U24")
    np.save(yol_a, a); np.save(yol_f, f_)
    return a, f_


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


def analiz(X, idx, y, p, esik, aile, egitim_aileleri):
    z = y == 1
    kacan = z & (p < esik)
    yanlis = (~z) & (p >= esik)
    A = np.asarray(X[idx], dtype=np.float32)
    def oran(m):
        return {"zararli": int((z & m).sum()), "kacirma": float(kacan[m & z].mean()) if (z & m).any() else None}
    yeni = np.array([bool(a) and a not in egitim_aileleri for a in aile])
    gruplar = {
        "Daha önce görülmüş aile": oran(np.array([a in egitim_aileleri for a in aile])),
        "Eğitimde hiç görülmemiş aile": oran(yeni),
        "Ailesi bilinmeyen": oran(aile == ""),
        "İşlev sayısı 0-5 (paketli olabilir)": oran(A[:, 620] <= 5),
        "İşlev sayısı 6+": oran(A[:, 620] > 5),
        "İmzalı görünen": oran(A[:, 623] > 0),
        "İmzasız": oran(A[:, 623] == 0),
        "1 MB'tan küçük": oran(A[:, 616] < 1e6),
        "1 MB ve üzeri": oran(A[:, 616] >= 1e6),
    }
    say = Counter(aile[z].tolist())
    aileler = []
    for ad, n in say.most_common(40):
        if ad and n >= 100:
            aileler.append({"aile": ad, "n": n, "kacirma": float(kacan[z & (aile == ad)].mean())})
    aileler.sort(key=lambda x: -x["kacirma"] * x["n"])
    temiz = {"Temiz toplam": int((~z).sum()), "Yanlış alarm": int(yanlis.sum()),
             "Yanlış alarmda imzalı": int((yanlis & (A[:, 623] > 0)).sum()),
             "Yanlış alarmda işlev 0-5": int((yanlis & (A[:, 620] <= 5)).sum())}
    return {"toplam_kacirma": float(kacan[z].mean()), "gruplar": gruplar, "aileler": aileler[:10], "temiz": temiz}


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
    ay, aile = bilgi_oku("train", [HAM / f"train_features_{i}.jsonl" for i in range(6)], ye)
    ayt, _ = bilgi_oku("test", [HAM / "test_features.jsonl"], yt)
    print("Eğitim verisi ay dağılımı:", {int(k): int((ay == k).sum()) for k in np.unique(ay)})
    print("Sınav verisi ay dağılımı:", {int(k): int((ayt == k).sum()) for k in np.unique(ayt)})
    maske = ay <= 8
    dog = np.flatnonzero((ay >= 9) & (ay <= 10))
    print(f"Öğrenme {int(maske.sum()):,} · kontrol {len(dog):,} · son sınav {len(yt):,}")

    ornek = np.sort(rng.choice(np.flatnonzero(maske), 50000, replace=False))
    A = np.asarray(Xe[ornek], dtype=np.float32)
    L = np.sign(A) * np.log1p(np.abs(A))
    ort, std = L.mean(0), L.std(0)
    std[std < 1e-6] = 1.0
    del A, L

    m = GucluAg()
    print("Düğme sayısı:", f"{sum(p.numel() for p in m.parameters() if p.requires_grad):,}")
    kayip = nn.BCEWithLogitsLoss(reduction="none")
    opt = torch.optim.AdamW(m.parameters(), lr=EN_YUKSEK_HIZ, weight_decay=1e-5)
    # Veri dosyada aylara ve etikete göre yığılı. Her havuz bütün eğitim verisinden rastgele çekilir.
    egitim_idx = np.flatnonzero(maske)
    havuz_sayisi = 2 if deneme else math.ceil(len(egitim_idx) / HAVUZ)
    boyutlar = [min(HAVUZ, len(egitim_idx) - h * HAVUZ) for h in range(havuz_sayisi)]
    turlar = 1 if deneme else TUR
    adim = turlar * sum(math.ceil(n / PAKET) for n in boyutlar)
    plan = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=EN_YUKSEK_HIZ, total_steps=max(adim, 2))
    en_iyi, en_iyi_tur, durum = -1.0, 0, None
    gunluk, basla = [], time.time()
    for tur in range(1, turlar + 1):
        toplam, sayi = 0.0, 0
        karisik = rng.permutation(egitim_idx)
        for h in range(havuz_sayisi):
            secim = np.sort(karisik[h * HAVUZ:(h + 1) * HAVUZ])
            P = on_isle(np.asarray(Xe[secim], dtype=np.float32), ort, std)
            Y = ye[secim].astype(np.float32)
            W = (1 + (ay[secim] - 1) / 7).astype(np.float32)   # Ağustos, Ocak'ın 2 katı önemli.
            sira = rng.permutation(len(Y))
            for i in range(0, len(Y), PAKET):
                j = sira[i:i + PAKET]
                if len(j) >= 2:
                    k = kayip(m(torch.from_numpy(P[j])), torch.from_numpy(Y[j]))
                    w = torch.from_numpy(W[j])
                    c = (k * w).sum() / w.sum()
                    opt.zero_grad(); c.backward(); opt.step()
                    toplam += float(c.item()) * len(j); sayi += len(j)
                plan.step()
        p = puanla(m, Xe, dog, ort, std)
        auc = float(roc_auc_score(ye[dog], p))
        if auc > en_iyi:
            en_iyi, en_iyi_tur = auc, tur
            durum = {k: v.clone() for k, v in m.state_dict().items()}
        gunluk.append({"tur": tur, "hata": toplam / sayi, "auc": auc, "sn": int(time.time() - basla)})
        print(f"Tur {tur}/{turlar} · hata {toplam / sayi:.4f} · Eylül-Ekim AUC {auc:.4f} · doğruluk %{((p >= .5) == ye[dog]).mean() * 100:.2f} · {int(time.time() - basla)} sn")
    if deneme:
        print("DENEME TAMAM")
        return

    m.load_state_dict(durum)
    print(f"\nEn iyi tur: {en_iyi_tur} (Eylül-Ekim AUC {en_iyi:.4f})")
    pd = puanla(m, Xe, dog, ort, std)
    temiz = np.sort(pd[ye[dog] == 0])
    esikler = {"%1": float(temiz[int(len(temiz) * .99)]), "%0,1": float(temiz[int(len(temiz) * .999)])}
    egitim_aileleri = set(np.unique(aile[maske & (ye == 1)]).tolist()) - {""}
    a = analiz(Xe, dog, ye[dog], pd, esikler["%0,1"], aile[dog], egitim_aileleri)
    print("\nNEYİ KAÇIRIYOR? (Eylül-Ekim, sıkı ayar) · toplam kaçırma %" + f"{a['toplam_kacirma'] * 100:.1f}")
    for k, v in a["gruplar"].items():
        print(f"  {k:<38} {v['zararli']:>7,} zararlı · kaçırma " + ("-" if v["kacirma"] is None else f"%{v['kacirma'] * 100:.1f}"))
    print("  En çok kaçırılan aileler:")
    for x in a["aileler"]:
        print(f"    {x['aile']:<22} {x['n']:>6,} · kaçırma %{x['kacirma'] * 100:.1f}")
    print("  Yanlış alarm:", a["temiz"])

    p = puanla(m, Xt, np.arange(len(yt)), ort, std)
    sonuc = {"en_iyi_tur": en_iyi_tur, "auc": float(roc_auc_score(yt, p)), "dogruluk": float(((p >= .5) == yt).mean()), "esikler": {}}
    print(f"\nSON SINAV (Kasım-Aralık) · AUC {sonuc['auc']:.4f} · doğruluk %{sonuc['dogruluk'] * 100:.2f}")
    for ad, e in esikler.items():
        ya, ka = float((p[yt == 1] >= e).mean()), float((p[yt == 0] >= e).mean())
        sonuc["esikler"][ad] = {"esik": e, "yakalama": ya, "yanlis_alarm": ka}
        print(f"Hedef yanlış alarm {ad}: zararlı yakalama %{ya * 100:.2f} · sınavdaki yanlış alarm %{ka * 100:.3f}")
    torch.save(m.state_dict(), MODEL / "zaman_ag.pt")
    np.savez(MODEL / "zaman_olcek.npz", ort=ort, std=std)
    (MODEL / "zaman_sonuc.json").write_text(json.dumps({"turlar": gunluk, "analiz": a, "sinav": sonuc}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("ZAMAN MODELİ KAYDEDİLDİ")


if __name__ == "__main__":
    main()
