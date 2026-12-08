"""
BEKÇİ · DOSYA KAPISI
İndirilenlere veya USB/harici sürücüye YENİ gelen .exe ve .dll dosyalarını sıraya alır,
ayrı bir işlemde yapay zekâ modeline puanlatır, şüpheliyi sahibine sorar.

Dosyayı çalıştırmaz, değiştirmez, silmez, taşımaz, göndermez.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

UZANTI = {".exe", ".dll"}
EN_BUYUK = 100 * 1024 * 1024
PARTI = 16
SURE = 180
KOD = Path(__file__).with_name("dosya_model.py")


def calistirici():
    p = Path(sys.executable)
    python = p.with_name("python.exe")
    return str(python if python.exists() else p)


class DosyaKapisi:
    def __init__(self, bekci):
        self.b = bekci
        self.uyari = ""
        self.son_tarama = 0
        with self.b.kilit:
            self.b.db.executescript("""
            CREATE TABLE IF NOT EXISTS dosya(id INTEGER PRIMARY KEY, anahtar TEXT UNIQUE, yol TEXT, ad TEXT,
                kaynak TEXT, zaman INTEGER, durum TEXT, sha256 TEXT, puan REAL, seviye TEXT);
            CREATE INDEX IF NOT EXISTS dosya_durum ON dosya(durum);
            """)
            self.b.db.commit()

    def ekle(self, yol, kaynak, taban=False):
        """Yeni dosyayı sıraya alır. Taban dosyaları sadece 'görüldü' sayılır, okunmaz."""
        if Path(yol).suffix.lower() not in UZANTI:
            return False
        try:
            s = os.stat(yol, follow_symlinks=False)
        except OSError:
            return False
        durum = "taban" if taban else "buyuk" if s.st_size > EN_BUYUK else "sirada"
        with self.b.kilit:
            c = self.b.db.execute("""INSERT OR IGNORE INTO dosya(anahtar, yol, ad, kaynak, zaman, durum)
                                     VALUES(?,?,?,?,?,?)""",
                                  (f"{yol}|{s.st_mtime_ns}|{s.st_size}", str(yol), Path(yol).name, kaynak,
                                   int(time.time()), durum))
        return c.rowcount == 1

    def sonuc_isle(self, rid, r):
        simdi = int(time.time())
        with self.b.kilit:
            satir = self.b.db.execute("SELECT ad, kaynak FROM dosya WHERE id=?", (rid,)).fetchone()
            if "hata" in r:
                durum = "yapi_degil" if r["hata"] == "PEDegil" else "okunamadi"
                self.b.db.execute("UPDATE dosya SET durum=? WHERE id=?", (durum, rid))
            else:
                self.b.db.execute("UPDATE dosya SET durum='bakildi', sha256=?, puan=?, seviye=? WHERE id=?",
                                  (r["sha256"], r["puan"], r["seviye"], rid))
            self.b.db.commit()
        if satir and r.get("seviye") in ("dikkat", "yuksek"):
            risk = "yuksek" if r["seviye"] == "yuksek" else "orta"
            self.b.internet.olay("dosya", risk, f"Yapay zekâ bu dosyayı şüpheli buldu: {satir[0]}",
                                 f"Model puanı: %{r['puan'] * 100:.1f} · Geldiği yer: {satir[1]} · "
                                 "Kesin hüküm değil. Dosya çalıştırılmadı ve yerinde duruyor.", r["sha256"], simdi)
            with self.b.kilit:
                self.b.db.commit()

    def bir_parti(self):
        with self.b.kilit:
            satir = self.b.db.execute("SELECT id, yol FROM dosya WHERE durum='sirada' ORDER BY id LIMIT ?",
                                      (PARTI,)).fetchall()
        if not satir:
            return 0
        girdi = json.dumps([y for _, y in satir], ensure_ascii=False).encode("utf-8")
        ortam = dict(os.environ, PYTHONIOENCODING="utf-8")
        try:
            c = subprocess.run([calistirici(), "-I", str(KOD)], input=girdi, capture_output=True, timeout=SURE,
                               cwd=str(KOD.parent), env=ortam,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            cikti = c.stdout
        except subprocess.TimeoutExpired as e:
            cikti = e.stdout or b""
        hazir, sonuclar = False, {}
        for s in cikti.decode("utf-8", errors="replace").splitlines():
            try:
                r = json.loads(s)
            except ValueError:
                continue
            if r.get("hazir"):
                hazir = True
            elif "yol" in r:
                sonuclar[r["yol"]] = r
        if not hazir:
            self.uyari = "Dosya modeli başlatılamadı. Sıradaki dosyalar bekliyor."
            return 0
        self.uyari = ""
        islenen = 0
        for rid, yol in satir:
            if yol in sonuclar:
                self.sonuc_isle(rid, sonuclar[yol])
                islenen += 1
            else:                       # Modeli düşüren dosya işaretlenir, kalanlar sonraki partide okunur.
                self.sonuc_isle(rid, {"hata": "Kesildi"})
                islenen += 1
                break
        self.son_tarama = int(time.time())
        return islenen

    def calis(self):
        while not self.b.dur.is_set():
            try:
                n = self.bir_parti()
            except Exception as e:
                n = 0
                self.uyari = f"Dosya kapısı bu turda çalışamadı: {type(e).__name__}"
            self.b.dur.wait(2 if n else 15)

    def durum(self):
        with self.b.kilit:
            sayi = dict(self.b.db.execute("SELECT durum, COUNT(*) FROM dosya GROUP BY durum").fetchall())
            supheli = self.b.db.execute("SELECT COUNT(*) FROM dosya WHERE seviye IN ('dikkat','yuksek')").fetchone()[0]
            son = [dict(zip(("ad", "kaynak", "zaman", "durum", "puan", "seviye"), r)) for r in self.b.db.execute(
                """SELECT ad, kaynak, zaman, durum, puan, seviye FROM dosya WHERE durum<>'taban'
                   ORDER BY id DESC LIMIT 8""")]
        return {"uyari": self.uyari, "son_tarama": self.son_tarama, "bakildi": sayi.get("bakildi", 0),
                "sirada": sayi.get("sirada", 0), "supheli": supheli,
                "okunamayan": sayi.get("okunamadi", 0) + sayi.get("yapi_degil", 0) + sayi.get("buyuk", 0), "son": son}
