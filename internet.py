"""
BEKÇİ · İNTERNET KAPISI
Hangi program nereye bağlanıyor, indirilen dosya nereden gelmiş, adres bilinen kötüler listesinde mi?

Sadece okur ve haber verir. Bağlantı kesmez, dosya silmez.
Sayfa içeriğini görmez, indirilen dosyanın içini açmaz.
Tehdit listesi sadece sahibi paneldeki düğmeyle onaylayınca indirilir.
"""

import ipaddress
import os
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import psutil

from kapilar import CALISTIRILABILIR

TARAMA_ARALIGI = 30
KAYNAK_ADI = "abuse.ch Feodo Tracker"
KAYNAK_URL = "https://feodotracker.abuse.ch/downloads/ipblocklist_recommended.txt"
EN_BUYUK_LISTE = 8 * 1024 * 1024
DIKKAT_UZANTI = CALISTIRILABILIR | {".iso", ".img", ".vhd", ".vhdx", ".lnk"}
BOLGE = {"0": "Bu bilgisayar", "1": "Yerel ağ", "2": "Güvenilen site", "3": "İnternet", "4": "Kısıtlı site"}


def listeyi_ayikla(metin):
    """Listeden sadece geçerli, internete açık IP adreslerini alır. Gerisini yok sayar."""
    sonuc = set()
    for satir in metin.splitlines():
        s = satir.split("#", 1)[0].strip()
        if not s:
            continue
        try:
            ip = ipaddress.ip_address(s)
        except ValueError:
            continue
        if ip.is_global:
            sonuc.add(str(ip))
    return sonuc


def indirilenler_klasoru():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as a:
            deger, _ = winreg.QueryValueEx(a, "{374DE290-123F-4565-9164-39C4925E467B}")
            return Path(os.path.expandvars(deger))
    except (OSError, ImportError):
        return Path.home() / "Downloads"


def bolge_oku(yol):
    """Windows'un dosyanın yanına yazdığı 'nereden geldi' notunu okur. Dosyanın içini açmaz."""
    try:
        with open(str(yol) + ":Zone.Identifier", encoding="utf-8", errors="replace") as f:
            metin = f.read(4096)
    except OSError:
        return None, None
    alan = {}
    for satir in metin.splitlines():
        if "=" in satir:
            k, v = satir.split("=", 1)
            alan[k.strip().lower()] = v.strip()
    adres = alan.get("hosturl") or alan.get("referrerurl") or ""
    if adres.lower().startswith("blob:"):
        adres = adres[5:]
    try:
        host = urlsplit(adres).hostname       # Sadece site adı saklanır, tam adres saklanmaz.
    except ValueError:
        host = None
    return alan.get("zoneid"), host


class InternetKapisi:
    def __init__(self, bekci):
        self.b = bekci
        self.uyari = ""
        self.son_tarama = 0
        self.guncelleniyor = False
        self.guncelleme_mesaji = ""
        self.exe_on = {}
        with self.b.kilit:
            self.b.db.executescript("""
            CREATE TABLE IF NOT EXISTS ag_adres(program_id INTEGER, adres TEXT, port INTEGER, ilk INTEGER,
                son INTEGER, sayi INTEGER DEFAULT 1, PRIMARY KEY(program_id, adres));
            CREATE TABLE IF NOT EXISTS tehdit(adres TEXT PRIMARY KEY, kaynak TEXT, eklendi INTEGER);
            CREATE TABLE IF NOT EXISTS tehdit_kaynak(ad TEXT PRIMARY KEY, son INTEGER, sayi INTEGER);
            CREATE TABLE IF NOT EXISTS indirilen(anahtar TEXT PRIMARY KEY, ad TEXT, zaman INTEGER, bolge TEXT,
                host TEXT, dikkat INTEGER);
            CREATE TABLE IF NOT EXISTS ag_olay(id INTEGER PRIMARY KEY, zaman INTEGER, gun TEXT, tur TEXT, risk TEXT,
                baslik TEXT, ayrinti TEXT, anahtar TEXT, durum TEXT DEFAULT 'beklemede', UNIQUE(tur, anahtar, gun));
            CREATE TABLE IF NOT EXISTS ag_izin(anahtar TEXT PRIMARY KEY, zaman INTEGER);
            """)
            self.b.db.commit()

    # ---------- Bağlantılar ----------
    def baglantilar(self):
        sonuc = []
        for c in psutil.net_connections("inet"):
            if c.status != psutil.CONN_ESTABLISHED or not c.raddr or not c.pid or c.pid == os.getpid():
                continue
            try:
                if not ipaddress.ip_address(c.raddr.ip).is_global:
                    continue
                if c.pid not in self.exe_on:
                    p = psutil.Process(c.pid)
                    self.exe_on[c.pid] = (p.exe(), p.name())
            except (ValueError, psutil.Error, OSError):
                continue
            yol, ad = self.exe_on[c.pid]
            if yol:
                sonuc.append((yol, ad, c.raddr.ip, c.raddr.port))
        canli = set(psutil.pids())
        self.exe_on = {k: v for k, v in self.exe_on.items() if k in canli}
        return sonuc

    def olay(self, tur, risk, baslik, ayrinti, anahtar, zaman):
        gun = datetime.fromtimestamp(zaman).strftime("%Y-%m-%d")
        with self.b.kilit:
            if self.b.db.execute("SELECT 1 FROM ag_izin WHERE anahtar=?", (anahtar,)).fetchone():
                return
            self.b.db.execute("""INSERT OR IGNORE INTO ag_olay(zaman, gun, tur, risk, baslik, ayrinti, anahtar)
                                 VALUES(?,?,?,?,?,?,?)""", (zaman, gun, tur, risk, baslik, ayrinti, anahtar))

    def tehdit_olayi(self, program_id, ad, adres, zaman):
        with self.b.kilit:
            r = self.b.db.execute("SELECT kaynak FROM tehdit WHERE adres=?", (adres,)).fetchone()
        if r:
            self.olay("tehdit", "yuksek", f"{ad} bilinen kötü bir adrese bağlandı",
                      f"Adres: {adres} · Kaynak: {r[0]}", f"{program_id}|{adres}", zaman)

    def baglanti_isle(self, liste):
        simdi = int(time.time())
        for yol, ad, adres, port in liste:
            pid_ = self.b.program_id(yol, ad)
            with self.b.kilit:
                self.b.db.execute("""INSERT INTO ag_adres(program_id, adres, port, ilk, son) VALUES(?,?,?,?,?)
                    ON CONFLICT(program_id, adres) DO UPDATE SET son=excluded.son, sayi=sayi+1""",
                                  (pid_, adres, port, simdi, simdi))
            self.tehdit_olayi(pid_, ad, adres, simdi)
        with self.b.kilit:
            self.b.db.execute("""DELETE FROM ag_adres WHERE rowid IN (SELECT rowid FROM ag_adres ORDER BY son DESC
                                 LIMIT -1 OFFSET 50000)""")
            self.b.db.commit()

    # ---------- İndirilenler ----------
    def indirilen_tara(self, klasor=None):
        klasor = Path(klasor or indirilenler_klasoru())
        taban = self.b.ayar("indirme_taban") is not None
        simdi = int(time.time())
        try:
            girdiler = list(os.scandir(klasor))
        except OSError:
            return
        for e in girdiler[:5000]:
            try:
                if not e.is_file(follow_symlinks=False):
                    continue
                anahtar = f"{e.path}|{e.stat().st_mtime_ns}"
            except OSError:
                continue
            with self.b.kilit:
                if self.b.db.execute("SELECT 1 FROM indirilen WHERE anahtar=?", (anahtar,)).fetchone():
                    continue
            uzanti = Path(e.name).suffix.lower()
            dikkat = uzanti in DIKKAT_UZANTI
            bolge, host = bolge_oku(e.path)
            with self.b.kilit:
                self.b.db.execute("INSERT OR IGNORE INTO indirilen VALUES(?,?,?,?,?,?)",
                                  (anahtar, e.name, simdi, bolge, host, int(dikkat)))
            self.b.dosya.ekle(e.path, f"İndirilenler ({host or 'kaynak bilinmiyor'})", taban=not taban)
            if taban and dikkat and bolge in ("3", "4"):
                self.olay("indirme", "orta", f"İnternetten çalıştırılabilir dosya indi: {e.name}",
                          f"Geldiği yer: {host or 'bilinmiyor'} · Bölge: {BOLGE.get(bolge, bolge)}", anahtar, simdi)
        with self.b.kilit:
            self.b.db.commit()
        if not taban:
            self.b.ayar("indirme_taban", simdi)

    # ---------- Tehdit listesi (sadece onayla) ----------
    def listeyi_kaydet(self, adresler, kaynak=KAYNAK_ADI):
        simdi = int(time.time())
        with self.b.kilit:
            self.b.db.execute("DELETE FROM tehdit WHERE kaynak=?", (kaynak,))
            self.b.db.executemany("INSERT OR REPLACE INTO tehdit VALUES(?,?,?)",
                                  [(a, kaynak, simdi) for a in adresler])
            self.b.db.execute("INSERT OR REPLACE INTO tehdit_kaynak VALUES(?,?,?)", (kaynak, simdi, len(adresler)))
            eslesen = self.b.db.execute("""SELECT a.program_id, p.ad, a.adres FROM ag_adres a
                JOIN tehdit t ON t.adres=a.adres JOIN program p ON p.id=a.program_id""").fetchall()
            self.b.db.commit()
        for pid_, ad, adres in eslesen:         # Geçmiş bağlantılar da yeni listeyle kontrol edilir.
            self.tehdit_olayi(pid_, ad, adres, simdi)
        with self.b.kilit:
            self.b.db.commit()
        return len(eslesen)

    def guncelle(self):
        if self.guncelleniyor:
            return
        self.guncelleniyor = True
        self.guncelleme_mesaji = "Liste indiriliyor"
        try:
            istek = urllib.request.Request(KAYNAK_URL, headers={"User-Agent": "Bekci/1.0"})
            with urllib.request.urlopen(istek, timeout=30) as y:
                ham = y.read(EN_BUYUK_LISTE + 1)
            if len(ham) > EN_BUYUK_LISTE:
                raise ValueError("liste beklenenden büyük")
            adresler = listeyi_ayikla(ham.decode("utf-8", errors="replace"))
            if not adresler:
                self.guncelleme_mesaji = "Listede geçerli adres bulunamadı. Eski liste korundu."
                return
            eslesen = self.listeyi_kaydet(adresler)
            self.guncelleme_mesaji = f"{len(adresler)} adres alındı. Geçmiş bağlantılarda {eslesen} eşleşme."
        except Exception as e:
            self.guncelleme_mesaji = f"Liste alınamadı ({type(e).__name__}). Eski liste korundu."
        finally:
            self.guncelleniyor = False

    def calis(self):
        while not self.b.dur.is_set():
            try:
                self.baglanti_isle(self.baglantilar())
                self.indirilen_tara()
                self.son_tarama = int(time.time())
                self.uyari = ""
            except Exception as e:
                self.uyari = f"İnternet kapısı bu turda okunamadı: {type(e).__name__}"
            self.b.dur.wait(TARAMA_ARALIGI)

    # ---------- Panel ----------
    def durum(self):
        db = self.b.db
        with self.b.kilit:
            adres = db.execute("SELECT COUNT(DISTINCT adres) FROM ag_adres").fetchone()[0]
            program = db.execute("SELECT COUNT(DISTINCT program_id) FROM ag_adres").fetchone()[0]
            indirilen = db.execute("SELECT COUNT(*) FROM indirilen").fetchone()[0]
            k = db.execute("SELECT son, sayi FROM tehdit_kaynak WHERE ad=?", (KAYNAK_ADI,)).fetchone()
            enler = [{"ad": a, "adres": b_} for a, b_ in db.execute("""SELECT p.ad, COUNT(DISTINCT a.adres) n FROM ag_adres a
                JOIN program p ON p.id=a.program_id GROUP BY a.program_id ORDER BY n DESC LIMIT 6""")]
            olaylar = [dict(zip(("id", "zaman", "tur", "risk", "baslik", "ayrinti", "durum"), r)) for r in db.execute(
                """SELECT id, zaman, tur, risk, baslik, ayrinti, durum FROM ag_olay
                   ORDER BY durum='beklemede' DESC, id DESC LIMIT 30""")]
        return {"son_tarama": self.son_tarama, "uyari": self.uyari, "adres": adres, "program": program,
                "indirilen": indirilen, "liste_son": k[0] if k else 0, "liste_sayi": k[1] if k else 0,
                "kaynak": KAYNAK_ADI, "guncelleniyor": self.guncelleniyor, "mesaj": self.guncelleme_mesaji,
                "enler": enler, "olaylar": olaylar}

    def karar(self, olay_id, karar):
        if karar not in ("normal", "supheli"):
            return False
        with self.b.kilit:
            r = self.b.db.execute("SELECT anahtar FROM ag_olay WHERE id=?", (olay_id,)).fetchone()
            if not r:
                return False
            self.b.db.execute("UPDATE ag_olay SET durum=? WHERE id=?", (karar, olay_id))
            if karar == "normal":
                self.b.db.execute("INSERT OR REPLACE INTO ag_izin VALUES(?,?)", (r[0], int(time.time())))
            else:
                self.b.db.execute("DELETE FROM ag_izin WHERE anahtar=?", (r[0],))
            self.b.db.commit()
        return True


def arka_planda_guncelle(kapi):
    threading.Thread(target=kapi.guncelle, daemon=True).start()
