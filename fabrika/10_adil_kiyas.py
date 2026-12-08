"""
FABRİKA · ADIM 10: Modelleri AYNI yanlış alarm oranında karşılaştırır.
Sadece raporlama içindir; bu sayılarla model veya eşik seçilmez.
"""

import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import psutil
import torch
from torch import nn

KOK = Path.home() / ".bekci" / "fabrika"
V, M = KOK / "vektor", KOK / "model"
BOYUT = 2381


class GucluAg(nn.Module):
    def __init__(self):
        super().__init__()
        def blok(g, c, d):
            return [nn.Linear(g, c), nn.BatchNorm1d(c), nn.ReLU(), nn.Dropout(d)]
        self.ag = nn.Sequential(*blok(BOYUT, 1024, .25), *blok(1024, 512, .25), *blok(512, 256, .15), nn.Linear(256, 1))

    def forward(self, x):
        return self.ag(x).squeeze(1)


@torch.no_grad()
def ag_puan(X, ad, olcek):
    o = np.load(M / olcek)
    m = GucluAg()
    m.load_state_dict(torch.load(M / ad, weights_only=True))
    m.eval()
    c = []
    for i in range(0, len(X), 8192):
        A = np.asarray(X[i:i + 8192], dtype=np.float32)
        A = np.clip((np.sign(A) * np.log1p(np.abs(A)) - o["ort"]) / o["std"], -10, 10).astype(np.float32)
        c.append(torch.sigmoid(m(torch.from_numpy(A))).numpy())
    return np.concatenate(c)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    torch.set_num_threads(4)
    meta = json.loads((V / "tamam.json").read_text(encoding="utf-8"))
    X = np.memmap(V / "X_test.dat", dtype=np.float32, mode="r", shape=(meta["test"], BOYUT))
    y = np.asarray(np.memmap(V / "y_test.dat", dtype=np.int8, mode="r", shape=(meta["test"],)))
    agac = lgb.Booster(model_file=str(M / "agac.txt"), params={"num_threads": 4})
    puanlar = {"Derin ağ (karışım hatalı)": ag_puan(X, "guclu_ag.pt", "guclu_olcek.npz"),
               "Dengeli ağ": ag_puan(X, "dengeli_ag.pt", "dengeli_olcek.npz"),
               "Karar ağaçları (çıta)": np.concatenate([agac.predict(np.asarray(X[i:i + 20000]))
                                                         for i in range(0, len(y), 20000)])}
    oranlar = (.01, .003, .00135, .001)
    print(f"{'model':<28}" + "".join(f"{'FP %' + format(o * 100, 'g'):>12}" for o in oranlar))
    for ad, p in puanlar.items():
        t = np.sort(p[y == 0])
        sat = []
        for o in oranlar:
            e = t[int(len(t) * (1 - o))]
            sat.append(float((p[y == 1] > e).mean()))
        print(f"{ad:<28}" + "".join(f"{'%' + format(s * 100, '.2f'):>12}" for s in sat))


if __name__ == "__main__":
    main()
