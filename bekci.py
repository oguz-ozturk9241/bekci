"""
BEKÇİ · Bilgisayarının normalini öğrenen küçük güvenlik yapay zekâsı (ilk sürüm)

Ne yapar:   Programların davranış özetini okur, normali öğrenir, sapmaları panelde gösterir.
Ne yapmaz:  Hiçbir programı kapatmaz, engellemez, silmez. Dosyalarının içini okumaz.
            İnternete veri göndermez. Panel sadece bu bilgisayardan açılır (127.0.0.1).
Not:        Windows Defender'ın yerini tutmaz, onun yanında ek bir gözdür.
"""

import ipaddress
import json
import math
import os
import random
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil

from davranis import DavranisBekcisi
from dosya_kapisi import DosyaKapisi
from internet import InternetKapisi, arka_planda_guncelle
from kapilar import KapiBekcisi

VERI = Path(os.environ.get("BEKCI_VERI") or Path.home() / ".bekci")
PORT = int(os.environ.get("BEKCI_PORT") or 8765)
PANEL = Path(__file__).with_name("panel.html")

ORNEK_ARALIGI = 60          # Saniyede bir bakar.
ORNEK_PAKETI = 5            # 5 bakışı tek özet kayıt yapar (5 dakika).
OGRENME_GUNU = 1            # İlk 1 gün sadece öğrenir.
EN_AZ_KAYIT = 50            # Eğitim için gereken en az kayıt.
EGITIM_ORNEK = 4000
EGITIM_TUR = 40
OGRENME_HIZI = 0.05
ARA_NORON = 4               # Darboğaz: 8 özellik 4 nörona sıkıştırılır.
EN_BUYUK_DB = 200 * 1024 * 1024
EN_AZ_BOS_DISK = 2 * 1024 ** 3
GUVEN_KAT = 3.0             # Güvenilen program, normal eşiğin bu katını aşarsa yine sorulur.
ONAY_PAYI = 1.5             # Onaylanan sapmanın bu katına kadar yeniden sorulmaz.

OZELLIKLER = ["İşlemci", "Disk yazma", "Ağ bağlantısı", "Yeni adres",
              "Alt işlem", "Gece", "Geçici klasör", "İmzasız"]
N = len(OZELLIKLER)


def log_olcek(x, tavan):
    return min(1.0, math.log1p(max(0.0, x)) / math.log1p(tavan))


def sigmoid(z):
    z = max(-30.0, min(30.0, z))
    return 1.0 / (1.0 + math.exp(-z))


class Otokodlayici:
    """Girdiyi 4 nörona sıkıştırıp geri çizmeye çalışır. Çizemediği şey normal dışıdır."""

    def __init__(self, durum=None):
        if durum:
            self.v, self.c, self.u, self.b = durum["v"], durum["c"], durum["u"], durum["b"]
        else:
            self.v = [[random.uniform(-.5, .5) for _ in range(N)] for _ in range(ARA_NORON)]
            self.c = [random.uniform(-.2, .2) for _ in range(ARA_NORON)]
            self.u = [[random.uniform(-.5, .5) for _ in range(ARA_NORON)] for _ in range(N)]
            self.b = [0.0] * N

    def durum(self):
        return {"v": self.v, "c": self.c, "u": self.u, "b": self.b}

    def ara(self, x):
        return [math.tanh(sum(a * b for a, b in zip(self.v[j], x)) + self.c[j])
                for j in range(ARA_NORON)]

    def ciz(self, x):
        h = self.ara(x)
        return [sigmoid(sum(a * b for a, b in zip(self.u[k], h)) + self.b[k]) for k in range(N)]

    def hatalar(self, x):
        return [(o - xi) ** 2 for o, xi in zip(self.ciz(x), x)]

    def skor(self, x):
        return sum(self.hatalar(x)) / N

    def ogren(self, x):
        h = self.ara(x)
        geri = [0.0] * ARA_NORON
        for k in range(N):
            o = sigmoid(sum(a * b for a, b in zip(self.u[k], h)) + self.b[k])
            g = o - x[k]                        # Hata: çizim ile gerçeğin farkı.
            for j in range(ARA_NORON):
                geri[j] += g * self.u[k][j]     # Hata geriye, ara katmana paylaştırılır.
                self.u[k][j] -= OGRENME_HIZI * g * h[j]
            self.b[k] -= OGRENME_HIZI * g
        for j in range(ARA_NORON):
            pay = geri[j] * (1 - h[j] * h[j])
            for i in range(N):
                self.v[j][i] -= OGRENME_HIZI * pay * x[i]
            self.c[j] -= OGRENME_HIZI * pay


class Bekci:
    def __init__(self):
        VERI.mkdir(parents=True, exist_ok=True)
        self.db_yol = VERI / "bekci.db"
        self.db = sqlite3.connect(self.db_yol, check_same_thread=False)
        self.kilit = threading.RLock()
        self.dur = threading.Event()
        self.egitiliyor = False
        self.uyari = ""
        self.son_ornek = 0
        self.son_kayit = {}
        self.islemler = {}
        self.io_once = {}
        self.paket = {}
        self.bilinen_adres = {}
        with self.kilit:
            self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS program(id INTEGER PRIMARY KEY, yol TEXT UNIQUE, ad TEXT,
                ilk INTEGER, imza INTEGER, onay INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS kayit(id INTEGER PRIMARY KEY, zaman INTEGER, program_id INTEGER,
                v BLOB, egitime INTEGER DEFAULT 1);
            CREATE INDEX IF NOT EXISTS kayit_program ON kayit(program_id);
            CREATE TABLE IF NOT EXISTS adres(program_id INTEGER, adres TEXT, PRIMARY KEY(program_id, adres));
            CREATE TABLE IF NOT EXISTS egitim(gun TEXT PRIMARY KEY, zaman INTEGER, hata REAL, esik REAL,
                kayit INTEGER, w TEXT);
            CREATE TABLE IF NOT EXISTS olay(id INTEGER PRIMARY KEY, zaman INTEGER, gun TEXT, program_id INTEGER,
                skor REAL, kat REAL, neden TEXT, durum TEXT DEFAULT 'beklemede');
            CREATE TABLE IF NOT EXISTS ayar(k TEXT PRIMARY KEY, v TEXT);
            """)
            if "guven_skor" not in {r[1] for r in self.db.execute("PRAGMA table_info(program)")}:
                self.db.execute("ALTER TABLE program ADD COLUMN guven_skor REAL")
            self.db.commit()
        self.model, self.esik = None, None
        kayitli = self.ayar("model")
        if kayitli:
            d = json.loads(kayitli)
            self.model, self.esik = Otokodlayici(d["model"]), d["esik"]
        self.dosya = DosyaKapisi(self)
        self.kapi = KapiBekcisi(self)
        self.internet = InternetKapisi(self)
        self.davranis = DavranisBekcisi(self)

    # ---------- Depo ----------
    def ayar(self, k, v=None):
        with self.kilit:
            if v is None:
                r = self.db.execute("SELECT v FROM ayar WHERE k=?", (k,)).fetchone()
                return r[0] if r else None
            self.db.execute("INSERT OR REPLACE INTO ayar VALUES(?,?)", (k, str(v)))
            self.db.commit()

    def baslangic(self):
        b = self.ayar("baslangic")
        if b is None:
            b = int(time.time())
            self.ayar("baslangic", b)
        return int(b)

    def gun_no(self):
        return int((time.time() - self.baslangic()) // 86400) + 1

    def nobette(self):
        return self.gun_no() > OGRENME_GUNU and self.model is not None

    def program_id(self, yol, ad):
        with self.kilit:
            r = self.db.execute("SELECT id FROM program WHERE yol=?", (yol,)).fetchone()
            if r:
                return r[0]
            c = self.db.execute("INSERT INTO program(yol, ad, ilk) VALUES(?,?,?)", (yol, ad, int(time.time())))
            self.db.commit()
            return c.lastrowid

    def imza_durumu(self, pid_, yol):
        """Yeni görülen programın dijital imzasını Windows'a sorar, sonucu saklar."""
        with self.kilit:
            r = self.db.execute("SELECT imza FROM program WHERE id=?", (pid_,)).fetchone()
        if r and r[0] is not None:
            return r[0]
        try:
            ortam = dict(os.environ, BEKCI_YOL=yol)
            c = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "(Get-AuthenticodeSignature -LiteralPath $env:BEKCI_YOL).Status.ToString()"],
                env=ortam, capture_output=True, text=True, timeout=20,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            sonuc = c.stdout.strip()
            if not sonuc:
                return None
            imza = 1 if sonuc == "Valid" else 0
        except (OSError, subprocess.SubprocessError):
            return None
        with self.kilit:
            self.db.execute("UPDATE program SET imza=? WHERE id=?", (imza, pid_))
            self.db.commit()
        return imza

    def yer_kontrol(self):
        if shutil.disk_usage(VERI).free < EN_AZ_BOS_DISK:
            self.uyari = "Diskte 2 GB'tan az yer kaldı. Kayıt durdu."
            return False
        self.uyari = ""
        if self.db_yol.exists() and self.db_yol.stat().st_size > EN_BUYUK_DB:
            with self.kilit:     # Sınır doldu: en eski %10 silinir, boşalan yer tekrar kullanılır.
                self.db.execute("DELETE FROM kayit WHERE id IN (SELECT id FROM kayit ORDER BY id LIMIT "
                                "(SELECT COUNT(*)/10 FROM kayit))")
                self.db.commit()
        return True

    # ---------- Gözlem ----------
    def ornekle(self):
        cekirdek = psutil.cpu_count() or 1
        baglantilar = {}
        try:
            for b in psutil.net_connections("inet"):
                if b.pid and b.raddr:
                    try:
                        if ipaddress.ip_address(b.raddr.ip).is_global:
                            baglantilar.setdefault(b.pid, set()).add(b.raddr.ip)
                    except ValueError:
                        pass
        except (psutil.Error, OSError):
            pass
        cocuk = {}
        canli = set()
        for p in psutil.process_iter(["pid", "ppid", "exe", "name", "create_time"]):
            i = p.info
            if i["pid"] == os.getpid():
                continue
            cocuk[i["ppid"]] = cocuk.get(i["ppid"], 0) + 1
            if not i["exe"]:
                continue                        # Yönetici izni olmadan görülemeyen işlem.
            anahtar = (i["pid"], i["create_time"])
            canli.add(anahtar)
            try:
                if anahtar not in self.islemler:
                    self.islemler[anahtar] = p
                    p.cpu_percent(None)
                    self.io_once[anahtar] = p.io_counters().write_bytes
                    continue
                q = self.islemler[anahtar]
                cpu = q.cpu_percent(None) / cekirdek
                yaz = q.io_counters().write_bytes
                fark = max(0, yaz - self.io_once.get(anahtar, yaz))
                self.io_once[anahtar] = yaz
            except (psutil.Error, OSError):
                continue
            yol = i["exe"]
            d = self.paket.setdefault(yol, {"ad": i["name"] or Path(yol).name, "cpu": 0.0, "yaz": 0,
                                            "bag": 0, "adres": set(), "cocuk": 0})
            d["cpu"] = max(d["cpu"], cpu)
            d["yaz"] += fark
            adresler = baglantilar.get(i["pid"], set())
            d["bag"] = max(d["bag"], len(adresler))
            d["adres"] |= adresler
            d["cocuk"] = max(d["cocuk"], cocuk.get(i["pid"], 0))
        for k in set(self.islemler) - canli:
            self.islemler.pop(k, None)
            self.io_once.pop(k, None)
        self.son_ornek = int(time.time())

    def yeni_adres(self, pid_, adresler):
        with self.kilit:
            once = {r[0] for r in self.db.execute("SELECT adres FROM adres WHERE program_id=?", (pid_,))}
            yeni = set(adresler) - once
            if len(once) < 500:
                self.db.executemany("INSERT OR IGNORE INTO adres VALUES(?,?)", [(pid_, a) for a in yeni])
        return len(yeni) if once else 0        # İlk kez bakılan programda her adres "yeni" sayılmaz.

    def ozetle(self):
        if not self.paket:
            return
        if not self.yer_kontrol():
            self.paket = {}
            return
        simdi = int(time.time())
        gece = 1.0 if datetime.now().hour < 6 else 0.0
        imza_kotasi = 10
        for yol, d in self.paket.items():
            pid_ = self.program_id(yol, d["ad"])
            imza = None
            with self.kilit:
                r = self.db.execute("SELECT imza FROM program WHERE id=?", (pid_,)).fetchone()
                imza = r[0]
            if imza is None and imza_kotasi > 0:
                imza_kotasi -= 1
                imza = self.imza_durumu(pid_, yol)
            kucuk = yol.lower()
            gecici = float("\\temp\\" in kucuk or "\\downloads\\" in kucuk or "\\indirilenler\\" in kucuk)
            v = [log_olcek(d["cpu"], 100), log_olcek(d["yaz"] / 1024 ** 2, 1024), log_olcek(d["bag"], 100),
                 min(1.0, self.yeni_adres(pid_, d["adres"]) / 5), log_olcek(d["cocuk"], 20), gece, gecici,
                 0.5 if imza is None else float(imza == 0)]
            self.kaydet(pid_, v, simdi)
        self.paket = {}
        with self.kilit:
            self.db.commit()

    def kaydet(self, pid_, v, zaman):
        """Değişim varsa yazar, gerekiyorsa olay açar."""
        once = self.son_kayit.get(pid_)
        if once and zaman - once[0] < 3600 and max(abs(a - b) for a, b in zip(v, once[1])) < .05:
            return
        self.son_kayit[pid_] = (zaman, v)
        with self.kilit:
            onay, ilk, guven_skor = self.db.execute("SELECT onay, ilk, guven_skor FROM program WHERE id=?",
                                                    (pid_,)).fetchone()
        ogrenme_sonu = self.baslangic() + OGRENME_GUNU * 86400
        nobet = self.nobette()
        skor = self.model.skor(v) if self.model else 0.0
        guvenli = onay == 1
        sinir = self.esik if not guvenli or not self.model else \
            max(self.esik * GUVEN_KAT, (guven_skor or 0.0) * ONAY_PAYI)
        sapma = bool(self.model and skor > sinir)
        yeni_program = nobet and ilk >= ogrenme_sonu and onay == 0
        if onay == -1:
            egitime = 0
        elif guvenli:
            egitime = int(not sapma)            # Güvenilen programın aşırı sapması onaysız öğrenilmez.
        elif not nobet:
            egitime = 1
        else:
            egitime = int(not sapma and not yeni_program)
        with self.kilit:
            self.db.execute("INSERT INTO kayit(zaman, program_id, v, egitime) VALUES(?,?,?,?)",
                            (zaman, pid_, bytes(round(x * 255) for x in v), egitime))
        if nobet and (sapma or yeni_program):
            self.olay_ac(pid_, v, skor, zaman, yeni_program, guvenli)

    def olay_ac(self, pid_, v, skor, zaman, yeni_program, guvenli=False):
        gun = datetime.fromtimestamp(zaman).strftime("%Y-%m-%d")
        with self.kilit:
            # Güvenilen program aynı gün yeniden aşarsa, bekleyen uyarı yoksa yine sorulur.
            ek = " AND durum='beklemede'" if guvenli else ""
            if self.db.execute("SELECT 1 FROM olay WHERE program_id=? AND gun=?" + ek, (pid_, gun)).fetchone():
                return
        h = self.model.hatalar(v)
        sira = sorted(range(N), key=lambda i: -h[i])[:3]
        parcalar = [OZELLIKLER[i] for i in sira if h[i] > .01]
        neden = ("Güvendiğin program alışılmadık davranıyor. " if guvenli else "") + \
                ("İlk kez görüldü. " if yeni_program else "") + \
                ("En çok sapan: " + ", ".join(parcalar) if parcalar else "Davranışı normale yakın.")
        with self.kilit:
            self.db.execute("INSERT INTO olay(zaman, gun, program_id, skor, kat, neden) VALUES(?,?,?,?,?,?)",
                            (zaman, gun, pid_, skor, skor / self.esik, neden))
            self.db.commit()

    # ---------- Eğitim ----------
    def egit(self):
        with self.kilit:
            if self.egitiliyor:
                return False
            self.egitiliyor = True
        try:
            with self.kilit:
                satir = [r[0] for r in self.db.execute(
                    "SELECT v FROM kayit WHERE egitime=1 ORDER BY id DESC LIMIT 20000")]
            if len(satir) < EN_AZ_KAYIT:
                return False
            veri = [[b / 255 for b in s] for s in satir]
            secim = random.sample(veri, min(EGITIM_ORNEK, len(veri)))
            m = Otokodlayici(json.loads(json.dumps(self.model.durum()))) if self.model else Otokodlayici()
            for _ in range(EGITIM_TUR):
                random.shuffle(secim)
                for i, x in enumerate(secim):
                    m.ogren(x)
                    if i % 200 == 0:
                        time.sleep(0.001)       # Bilgisayarı yormamak için nefes alır.
            skorlar = sorted(m.skor(x) for x in secim)
            hata = sum(skorlar) / len(skorlar)
            esik = max(.02, skorlar[min(len(skorlar) - 1, int(len(skorlar) * .995))] * 1.5)
            gun = datetime.now().strftime("%Y-%m-%d")
            with self.kilit:
                self.model, self.esik = m, esik
                self.ayar("model", json.dumps({"model": m.durum(), "esik": esik}))
                self.db.execute("INSERT OR REPLACE INTO egitim VALUES(?,?,?,?,?,?)",
                                (gun, int(time.time()), hata, esik, len(veri),
                                 json.dumps([[round(a, 3) for a in sat] for sat in m.v])))
                self.db.commit()
            return True
        finally:
            self.egitiliyor = False

    def gunluk_egitim(self):
        gun = datetime.now().strftime("%Y-%m-%d")
        with self.kilit:
            var = self.db.execute("SELECT 1 FROM egitim WHERE gun=?", (gun,)).fetchone()
        if not var:
            self.egit()

    def calis(self):
        sayac = 0
        self.ornekle()
        while not self.dur.wait(ORNEK_ARALIGI):
            try:
                self.ornekle()
                sayac += 1
                if sayac >= ORNEK_PAKETI:
                    sayac = 0
                    self.ozetle()
                    self.gunluk_egitim()
            except Exception as e:              # Bekçi tek bir hatada nöbeti bırakmaz.
                self.uyari = f"Son turda sorun oldu: {type(e).__name__}"

    # ---------- Panel verisi ----------
    def durum(self):
        with self.kilit:
            program = self.db.execute("SELECT COUNT(*) FROM program").fetchone()[0]
            kayit = self.db.execute("SELECT COUNT(*) FROM kayit").fetchone()[0]
            gunler = [{"gun": g, "hata": h, "esik": e, "kayit": k, "w": json.loads(w)} for g, h, e, k, w in
                      self.db.execute("SELECT gun, hata, esik, kayit, w FROM egitim ORDER BY gun")]
            olaylar = [{"id": a, "zaman": b, "ad": c, "yol": d, "kat": e, "neden": f, "durum": g} for a, b, c, d, e, f, g in
                       self.db.execute("""SELECT o.id, o.zaman, p.ad, p.yol, o.kat, o.neden, o.durum
                                          FROM olay o JOIN program p ON p.id=o.program_id
                                          ORDER BY o.durum='beklemede' DESC, o.id DESC LIMIT 30""")]
        return {"gun_no": self.gun_no(), "ogrenme_gunu": OGRENME_GUNU, "nobet": self.nobette(),
                "program": program, "kayit": kayit,
                "db_mb": round(self.db_yol.stat().st_size / 1024 ** 2, 1), "son_ornek": self.son_ornek,
                "uyari": self.uyari, "egitiliyor": self.egitiliyor, "en_az_kayit": EN_AZ_KAYIT,
                "ozellikler": OZELLIKLER, "gunler": gunler, "olaylar": olaylar, "kapilar": self.kapi.durum(),
                "internet": self.internet.durum(), "dosya": self.dosya.durum(),
                "davranis": self.davranis.durum()}

    def karar(self, olay_id, karar):
        if karar not in ("normal", "supheli"):
            return False
        with self.kilit:
            r = self.db.execute("SELECT program_id, zaman FROM olay WHERE id=?", (olay_id,)).fetchone()
            if not r:
                return False
            if karar == "normal":
                en = self.db.execute("""SELECT MAX(skor), MAX(zaman) FROM olay
                                        WHERE program_id=? AND (durum='beklemede' OR id=?)""", (r[0], olay_id)).fetchone()
                self.db.execute("""UPDATE program SET onay=1, guven_skor=MAX(COALESCE(guven_skor, 0), ?)
                                   WHERE id=?""", (en[0] or 0.0, r[0]))
                self.db.execute("UPDATE kayit SET egitime=1 WHERE program_id=? AND zaman<=?", (r[0], en[1] or r[1]))
            else:
                self.db.execute("UPDATE program SET onay=-1, guven_skor=NULL WHERE id=?", (r[0],))
                self.db.execute("UPDATE kayit SET egitime=0 WHERE program_id=?", (r[0],))
            self.db.execute("UPDATE olay SET durum=? WHERE program_id=? AND durum='beklemede'", (karar, r[0]))
            self.db.commit()
        return True


def sunucu_yap(bekci):
    jeton = secrets.token_urlsafe(24)
    izinli = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}

    class Panel(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def yanit(self, kod, govde, tur="application/json; charset=utf-8"):
            if isinstance(govde, str):
                govde = govde.encode("utf-8")
            self.send_response(kod)
            self.send_header("Content-Type", tur)
            self.send_header("Content-Length", str(len(govde)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'")
            self.end_headers()
            self.wfile.write(govde)

        def guvenli(self, jeton_gerekli=True):
            if self.headers.get("Host") not in izinli:
                return False
            return not jeton_gerekli or secrets.compare_digest(self.headers.get("X-Bekci-Jeton", ""), jeton)

        def do_GET(self):
            if self.path == "/" and self.guvenli(False):
                self.yanit(200, PANEL.read_text(encoding="utf-8").replace("__JETON__", jeton),
                           "text/html; charset=utf-8")
            elif self.path == "/api/durum" and self.guvenli():
                self.yanit(200, json.dumps(bekci.durum(), ensure_ascii=False))
            else:
                self.yanit(404, "{}")

        def do_POST(self):
            if not self.guvenli():
                return self.yanit(403, "{}")
            uzunluk = min(int(self.headers.get("Content-Length") or 0), 4096)
            try:
                veri = json.loads(self.rfile.read(uzunluk) or b"{}")
            except ValueError:
                return self.yanit(400, "{}")
            if self.path == "/api/olay":
                return self.yanit(200, json.dumps({"ok": bekci.karar(int(veri.get("id", 0)), veri.get("karar"))}))
            if self.path == "/api/kapi":
                return self.yanit(200, json.dumps({"ok": bekci.kapi.karar(int(veri.get("id", 0)), veri.get("karar"))}))
            if self.path == "/api/ag-karar":
                return self.yanit(200, json.dumps({"ok": bekci.internet.karar(int(veri.get("id", 0)), veri.get("karar"))}))
            if self.path == "/api/tehdit-guncelle":     # Sadece panelde onaylanınca çağrılır.
                arka_planda_guncelle(bekci.internet)
                return self.yanit(200, '{"ok": true}')
            if self.path == "/api/egit":
                threading.Thread(target=bekci.egit, daemon=True).start()
                return self.yanit(200, '{"ok": true}')
            if self.path == "/api/durdur":
                self.yanit(200, '{"ok": true}')
                bekci.dur.set()
                return threading.Thread(target=self.server.shutdown, daemon=True).start()
            self.yanit(404, "{}")

    class TekSunucu(ThreadingHTTPServer):
        """Windows'ta ikinci bir Bekçi'nin aynı kapıyı açmasını engeller."""
        allow_reuse_address = False

        def server_bind(self):
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    return TekSunucu(("127.0.0.1", PORT), Panel)


def main():
    if hasattr(sys.stdout, "reconfigure") and sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)   # Nöbetçi işini arka planda yapar.
    except (psutil.Error, AttributeError):
        pass
    if "--tek-tur" in sys.argv:                 # Hızlı deneme: birkaç bakış, özet, eğitim.
        b = Bekci()
        b.baslangic()
        for _ in range(3):
            b.ornekle()
            time.sleep(3)
        b.ornekle()
        b.ozetle()
        ok = b.egit()
        d = b.durum()
        print(f"program={d['program']} kayit={d['kayit']} egitildi={ok} db_mb={d['db_mb']}")
        return
    try:
        sunucu = None
        b = Bekci()
        b.baslangic()
        sunucu = sunucu_yap(b)
    except OSError:                             # Zaten çalışıyorsa sadece paneli aç.
        if "--panel-acma" not in sys.argv:
            webbrowser.open(f"http://127.0.0.1:{PORT}/")
        return
    threading.Thread(target=b.calis, daemon=True).start()
    threading.Thread(target=b.kapi.calis, daemon=True).start()
    threading.Thread(target=b.internet.calis, daemon=True).start()
    threading.Thread(target=b.dosya.calis, daemon=True).start()
    threading.Thread(target=b.davranis.calis_zincir, daemon=True).start()
    threading.Thread(target=b.davranis.calis_tarama, daemon=True).start()
    if "--panel-acma" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}/")).start()
    sunucu.serve_forever()


if __name__ == "__main__":
    main()
