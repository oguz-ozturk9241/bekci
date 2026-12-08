"""
BEKÇİ · DOSYA MODELİ (ayrı işlem)
Girdi: stdin'den JSON yol listesi. Çıktı: her dosya için bir JSON satırı.

Ana Bekçi'den ayrı çalışır: bozuk bir dosya sadece bu işlemi düşürür.
Dosyaları salt okunur açar. Çalıştırmaz, değiştirmez, göndermez.
"""

import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

for _d in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_d] = "1"

import numpy as np
import psutil
import torch
from torch import nn

KOK = Path(__file__).resolve().parent
sys.path.insert(0, str(KOK))        # -I ile çalışınca kendi klasörünü açıkça ekler.
import pe_oku  # noqa: E402

MODEL = Path.home() / ".bekci" / "fabrika" / "model"
BOYUT = 2381


class GucluAg(nn.Module):
    def __init__(self):
        super().__init__()
        def blok(g, c, d):
            return [nn.Linear(g, c), nn.BatchNorm1d(c), nn.ReLU(), nn.Dropout(d)]
        self.ag = nn.Sequential(*blok(BOYUT, 1024, .25), *blok(1024, 512, .25), *blok(512, 256, .15), nn.Linear(256, 1))

    def forward(self, x):
        return self.ag(x).squeeze(1)


def vektorleyici():
    t = importlib.util.spec_from_file_location("vektor03", KOK / "fabrika" / "03_vektor.py")
    m = importlib.util.module_from_spec(t)
    t.loader.exec_module(m)
    return m.vektorle


class DosyaModeli:
    def __init__(self):
        torch.set_num_threads(1)
        self.vektorle = vektorleyici()
        o = np.load(MODEL / "dengeli_olcek.npz")
        self.ort, self.std = o["ort"], o["std"]
        self.ag = GucluAg()
        self.ag.load_state_dict(torch.load(MODEL / "dengeli_ag.pt", weights_only=True))
        self.ag.eval()
        e = json.loads((MODEL / "dengeli_sonuc.json").read_text(encoding="utf-8"))["sinav"]["esikler"]
        self.dikkat, self.yuksek = e["%1"]["esik"], e["%0,1"]["esik"]

    @torch.no_grad()
    def puanla(self, kayit):
        A = self.vektorle([kayit]).astype(np.float32)
        A = np.clip((np.sign(A) * np.log1p(np.abs(A)) - self.ort) / self.std, -10, 10).astype(np.float32)
        return float(torch.sigmoid(self.ag(torch.from_numpy(A)))[0])

    def seviye(self, p):
        return "yuksek" if p >= self.yuksek else "dikkat" if p >= self.dikkat else "dusuk"

    def dosya(self, yol):
        with open(yol, "rb") as f:
            bayt = f.read(pe_oku.EN_BUYUK_DOSYA + 1)
        ozet = hashlib.sha256(bayt).hexdigest()
        p = self.puanla(pe_oku.kayit_yap(bayt))
        return {"yol": str(yol), "sha256": ozet, "puan": p, "seviye": self.seviye(p)}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    m = DosyaModeli()
    print('{"hazir": true}', flush=True)
    for yol in json.load(sys.stdin):
        try:
            print(json.dumps(m.dosya(yol), ensure_ascii=False), flush=True)
        except Exception as e:
            print(json.dumps({"yol": str(yol), "hata": type(e).__name__}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
