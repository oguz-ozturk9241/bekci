"""
FABRİKA · ADIM 5: Sinir ağını karar ağaçlarıyla yarıştırır.
Ağaçlar bellek sınırı için 200.000 eğitim dosyası görür. Yanlış alarm eşiği sınavdan değil,
ayrı doğrulama verisinden seçilir. Sınav aynı 200.000 yeni dosyadır.
"""

import json
import sys
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
import psutil
from sklearn.metrics import roc_auc_score

KOK = Path.home() / ".bekci" / "fabrika"
VEKTOR = KOK / "vektor"
MODEL = KOK / "model"
BOYUT = 2381


def main():
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    meta = json.loads((VEKTOR / "tamam.json").read_text(encoding="utf-8"))
    Xe = np.memmap(VEKTOR / "X_train.dat", dtype=np.float32, mode="r", shape=(meta["train"], BOYUT))
    ye = np.asarray(np.memmap(VEKTOR / "y_train.dat", dtype=np.int8, mode="r", shape=(meta["train"],)))
    Xt = np.memmap(VEKTOR / "X_test.dat", dtype=np.float32, mode="r", shape=(meta["test"], BOYUT))
    yt = np.asarray(np.memmap(VEKTOR / "y_test.dat", dtype=np.int8, mode="r", shape=(meta["test"],)))
    rng = np.random.default_rng(42)
    karisik = rng.permutation(len(ye))
    dog = np.sort(karisik[:30000])          # Sinir ağıyla aynı doğrulama dosyaları.
    egt = np.sort(karisik[30000:230000])
    basla = time.time()
    veri = lgb.Dataset(np.asarray(Xe[egt]), label=ye[egt], free_raw_data=True)
    Xd = np.asarray(Xe[dog])
    d = lgb.Dataset(Xd, label=ye[dog], reference=veri)
    m = lgb.train({"objective": "binary", "metric": "auc", "learning_rate": .05, "num_leaves": 255,
                   "feature_fraction": .5, "bagging_fraction": .5, "bagging_freq": 1, "max_bin": 127,
                   "num_threads": 4, "verbosity": -1, "seed": 42},
                  veri, num_boost_round=500, valid_sets=[d],
                  callbacks=[lgb.early_stopping(30, verbose=False), lgb.log_evaluation(100)])
    print(f"Ağaç sayısı: {m.best_iteration} · eğitim {int(time.time() - basla)} sn")
    pd = m.predict(Xd, num_iteration=m.best_iteration)
    temiz = np.sort(pd[ye[dog] == 0])
    p = np.concatenate([m.predict(np.asarray(Xt[i:i + 20000]), num_iteration=m.best_iteration)
                        for i in range(0, len(yt), 20000)])
    sonuc = {"agac": m.best_iteration, "auc": float(roc_auc_score(yt, p)), "dogruluk": float(((p >= .5) == yt).mean()), "esikler": {}}
    print(f"\nSON SINAV · AUC {sonuc['auc']:.4f} · doğruluk %{sonuc['dogruluk'] * 100:.2f}")
    for ad, o in (("%1", .99), ("%0,1", .999)):
        e = float(temiz[int(len(temiz) * o)])
        ya, ka = float((p[yt == 1] >= e).mean()), float((p[yt == 0] >= e).mean())
        sonuc["esikler"][ad] = {"esik": e, "yakalama": ya, "yanlis_alarm": ka}
        print(f"Hedef yanlış alarm {ad}: zararlı yakalama %{ya * 100:.2f} · sınavdaki yanlış alarm %{ka * 100:.3f}")
    m.save_model(str(MODEL / "agac.txt"), num_iteration=m.best_iteration)
    (MODEL / "agac_sonuc.json").write_text(json.dumps(sonuc, ensure_ascii=False, indent=1), encoding="utf-8")
    print("AĞAÇ MODELİ KAYDEDİLDİ")


if __name__ == "__main__":
    main()
