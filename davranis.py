"""
BEKÇİ · DAVRANIŞ KATMANI
Dosya saklanabilir, ama çalışınca iz bırakır. Bu katman üç izi arar:
  1. Kalıcılık: bilgisayar açılınca çalışmak için kendine yeni yer açan şey
  2. İşlem zinciri: belge programının komut penceresi açması, gizlenmiş PowerShell komutu
  3. Yayılma: birbirinden farklı birçok programın aynı anda değişmesi

Sadece okur ve sorar. İşlem kapatmaz, kayıt veya dosya değiştirmez, dosya içi açmaz.
"""

import hashlib
import json
import os
import re
import stat
import subprocess
import time
from pathlib import Path

import psutil

ZINCIR_ARALIK = 5
KALICI_ARALIK = 300
PROGRAM_ARALIK = 900
YAYILMA_ESIK = 5                # Bu kadar farklı programda mevcut dosya değişirse sorar.
EN_COK_EXE = 40000

BELGE = {"winword.exe", "excel.exe", "powerpnt.exe", "outlook.exe", "onenote.exe", "mspub.exe",
         "acrord32.exe", "acrobat.exe", "foxitpdfreader.exe"}
KABUK = {"powershell.exe", "pwsh.exe", "cmd.exe", "wscript.exe", "cscript.exe", "mshta.exe",
         "rundll32.exe", "regsvr32.exe", "certutil.exe", "bitsadmin.exe"}
RISKLI = ("\\temp\\", "\\downloads\\", "\\indirilenler\\", "\\users\\public\\")
_GIZLI = re.compile(r"(?:^|\s)[-/]e(?:n|nc|nco\w*)?(?:\s|$)", re.IGNORECASE)
_UZANTI = re.compile(r"^(.+?\.(?:exe|com|bat|cmd|ps1|vbs|vbe|js|jse|wsf|hta|dll|scr|msi|lnk))(?:\s|,|$)", re.IGNORECASE)

GOREVLER = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$x=@(Get-ScheduledTask | ForEach-Object { $t=$_; foreach($a in $t.Actions){ if($a.Execute){
 [pscustomobject]@{a=($t.TaskPath+$t.TaskName);h=[string]$a.Execute} } } })
ConvertTo-Json -Compress -InputObject $x
"""


def hedef_yolu(komut):
    """Komuttan sadece program yolunu alır. Argümanlar atılır."""
    k = os.path.expandvars(str(komut or "").strip())
    if k.startswith('"'):
        return k[1:].split('"', 1)[0]
    m = _UZANTI.match(k)
    return m.group(1) if m else (k.split()[0] if k.split() else "")


def riskli_yer(yol):
    y = str(yol).lower().replace("/", "\\")
    return any(p in y for p in RISKLI)


def kalici_anahtar(tur, ad, hedef):
    """Sürüm numarası değişince aynı kayıt yeni sanılmasın diye rakamlar sadeleşir."""
    return re.sub(r"\d+", "#", f"{tur}|{ad}|{hedef}".lower())


def zincir_kural(ebeveyn, cocuk, komut=""):
    e, c = (ebeveyn or "").lower(), (cocuk or "").lower()
    if e in BELGE and c in KABUK:
        return "yuksek", f"zincir|{e}|{c}", f"{ebeveyn} belge programı {cocuk} açtı", \
            "Belge programlarının komut aracı açması sık görülen bir saldırı izidir."
    if c in ("powershell.exe", "pwsh.exe") and _GIZLI.search(komut or ""):
        return "orta", f"gizli|{e}", f"{ebeveyn or 'Bilinmeyen program'} gizlenmiş PowerShell komutu çalıştırdı", \
            "Komut içeriği saklanmadı. Bazı yönetim araçları da bu yöntemi kullanabilir."
    return None


def yayilma_bul(once, simdi):
    """Önceden var olan dosyaların boyutu değişen program klasörlerini bulur."""
    klasor = set()
    for yol, (boyut, kok) in simdi.items():
        if yol in once and once[yol][0] != boyut:
            try:
                klasor.add(Path(yol).relative_to(kok).parts[0].lower())
            except (ValueError, IndexError):
                pass
    return sorted(klasor)


class DavranisBekcisi:
    def __init__(self, bekci):
        self.b = bekci
        self.uyari = ""
        self.son_tarama = 0
        self.gorulen = None
        self.kesildi = False
        with self.b.kilit:
            self.b.db.executescript("""
            CREATE TABLE IF NOT EXISTS dav_kalici(anahtar TEXT PRIMARY KEY, tur TEXT, ad TEXT, hedef TEXT,
                ilk INTEGER, son INTEGER);
            CREATE TABLE IF NOT EXISTS dav_exe(yol TEXT PRIMARY KEY, boyut INTEGER, kok TEXT);
            """)
            self.b.db.commit()

    def olay(self, risk, baslik, ayrinti, anahtar):
        self.b.internet.olay("davranis", risk, baslik, ayrinti,
                             "davranis:" + hashlib.sha256(anahtar.encode("utf-8")).hexdigest(), int(time.time()))
        with self.b.kilit:
            self.b.db.commit()

    # ---------- 1. Kalıcılık ----------
    def kalici_topla(self):
        sonuc = []
        try:
            import winreg
            yerler = [(winreg.HKEY_CURRENT_USER, "HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run"),
                      (winreg.HKEY_CURRENT_USER, "HKCU", r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
                      (winreg.HKEY_LOCAL_MACHINE, "HKLM", r"Software\Microsoft\Windows\CurrentVersion\Run"),
                      (winreg.HKEY_LOCAL_MACHINE, "HKLM", r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
                      (winreg.HKEY_LOCAL_MACHINE, "HKLM", r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run")]
            for kok, ad, yol in yerler:
                try:
                    with winreg.OpenKey(kok, yol) as a:
                        for i in range(winreg.QueryInfoKey(a)[1]):
                            n, v, _ = winreg.EnumValue(a, i)
                            sonuc.append(("Başlangıç kaydı", f"{ad}:{n}", hedef_yolu(v)))
                except OSError:
                    pass
        except ImportError:
            pass
        for kl in (Path.home() / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup",
                   Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs/Startup"):
            try:
                for e in os.scandir(kl):
                    if e.name.lower() != "desktop.ini":
                        sonuc.append(("Başlangıç klasörü", e.name, e.path))
            except OSError:
                pass
        try:
            for s in psutil.win_service_iter():
                try:
                    sonuc.append(("Servis", re.sub(r"_[0-9a-f]{4,}$", "", s.name()), hedef_yolu(s.binpath())))
                except (psutil.Error, OSError):
                    pass
        except (AttributeError, psutil.Error, OSError):
            pass
        c = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", GOREVLER],
                           capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        metin = c.stdout.decode("utf-8", errors="replace").strip()
        if metin:
            v = json.loads(metin)
            for g in (v if isinstance(v, list) else [v]):
                sonuc.append(("Zamanlanmış görev", g.get("a") or "", hedef_yolu(g.get("h"))))
        return sonuc

    def kalici_isle(self, liste):
        simdi = int(time.time())
        taban = self.b.ayar("davranis_taban") is not None
        yeni = []
        with self.b.kilit:
            var = {r[0] for r in self.b.db.execute("SELECT anahtar FROM dav_kalici")}
            for tur, ad, hedef in liste:
                k = kalici_anahtar(tur, ad, hedef)
                if k in var:
                    self.b.db.execute("UPDATE dav_kalici SET son=? WHERE anahtar=?", (simdi, k))
                    continue
                var.add(k)
                self.b.db.execute("INSERT INTO dav_kalici VALUES(?,?,?,?,?,?)", (k, tur, ad, hedef, simdi, simdi))
                yeni.append((k, tur, ad, hedef))
            self.b.db.commit()
        if not taban:
            self.b.ayar("davranis_taban", simdi)
            return 0
        for k, tur, ad, hedef in yeni:
            r = "yuksek" if riskli_yer(hedef) else "orta"
            neden = " Geçici veya indirme klasöründen çalışıyor." if r == "yuksek" else ""
            self.olay(r, f"Bilgisayar açılınca çalışacak yeni kayıt: {ad}", f"{tur} · {hedef or 'yol okunamadı'}.{neden}", k)
        return len(yeni)

    # ---------- 2. İşlem zinciri ----------
    def zincir_tur(self):
        anlik = {}
        for p in psutil.process_iter(["pid", "ppid", "name", "create_time"]):
            i = p.info
            anlik[i["pid"]] = (i["name"], i["ppid"], i["create_time"], p)
        kimlik = {(pid, v[2]) for pid, v in anlik.items()}
        if self.gorulen is None:
            self.gorulen = kimlik
            return 0
        n = 0
        for pid, (ad, ppid, zaman, p) in anlik.items():
            if (pid, zaman) in self.gorulen or pid == os.getpid():
                continue
            komut = ""
            if (ad or "").lower() in ("powershell.exe", "pwsh.exe"):
                try:
                    komut = " ".join(p.cmdline())       # Sadece bu satırda kullanılır, saklanmaz.
                except (psutil.Error, OSError):
                    pass
            e = anlik.get(ppid)
            sonuc = zincir_kural(e[0] if e else "", ad, komut)
            del komut
            if sonuc:
                risk, anahtar, baslik, ayrinti = sonuc
                self.olay(risk, baslik, ayrinti, anahtar)
                n += 1
        self.gorulen = kimlik
        return n

    # ---------- 3. Yayılma ----------
    def exe_topla(self):
        sonuc, self.kesildi = {}, False
        kokler = [Path(r"C:\Program Files"), Path(r"C:\Program Files (x86)"), Path.home() / "AppData/Local/Programs"]
        for kok in kokler:
            yigin = [str(kok)]
            while yigin and not self.b.dur.is_set():
                y = yigin.pop()
                try:
                    girdiler = list(os.scandir(y))
                except OSError:
                    continue
                for e in girdiler:
                    try:
                        b = e.stat(follow_symlinks=False)
                        if getattr(b, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if e.name.lower() != "windowsapps":
                                yigin.append(e.path)
                        elif Path(e.name).suffix.lower() in (".exe", ".dll"):
                            if len(sonuc) >= EN_COK_EXE:
                                self.kesildi = True
                                return sonuc
                            sonuc[e.path] = (b.st_size, str(kok))
                            if len(sonuc) % 300 == 0:
                                time.sleep(.02)
                    except OSError:
                        continue
        return sonuc

    def program_isle(self, simdi):
        with self.b.kilit:
            once = {y: (b, k) for y, b, k in self.b.db.execute("SELECT yol, boyut, kok FROM dav_exe")}
        klasor = yayilma_bul(once, simdi) if once else []
        with self.b.kilit:
            self.b.db.execute("DELETE FROM dav_exe")
            self.b.db.executemany("INSERT INTO dav_exe VALUES(?,?,?)", [(y, b, k) for y, (b, k) in simdi.items()])
            self.b.db.commit()
        if len(klasor) >= YAYILMA_ESIK:
            self.olay("yuksek", f"{len(klasor)} farklı programın dosyaları aynı dönemde değişti",
                      "Değişen klasörler: " + ", ".join(klasor[:10]) + ". Toplu güncelleme olabilir, "
                      "dosya bulaştırıcı virüsler de böyle iz bırakır.", "yayilma|" + "|".join(klasor))
        return klasor

    # ---------- Döngüler ----------
    def calis_zincir(self):
        while not self.b.dur.is_set():
            try:
                self.zincir_tur()
            except Exception as e:
                self.uyari = f"İşlem zinciri okunamadı: {type(e).__name__}"
            self.b.dur.wait(ZINCIR_ARALIK)

    def calis_tarama(self):
        son_program = 0
        while not self.b.dur.is_set():
            try:
                self.kalici_isle(self.kalici_topla())
                if time.time() - son_program >= PROGRAM_ARALIK:
                    son_program = time.time()
                    self.program_isle(self.exe_topla())
                self.son_tarama = int(time.time())
                self.uyari = ""
            except Exception as e:
                self.uyari = f"Davranış taraması bu turda yapılamadı: {type(e).__name__}"
            self.b.dur.wait(KALICI_ARALIK)

    def durum(self):
        with self.b.kilit:
            kalici = self.b.db.execute("SELECT COUNT(*) FROM dav_kalici").fetchone()[0]
            exe = self.b.db.execute("SELECT COUNT(*) FROM dav_exe").fetchone()[0]
            bekleyen = self.b.db.execute(
                "SELECT COUNT(*) FROM ag_olay WHERE tur='davranis' AND durum='beklemede'").fetchone()[0]
        return {"uyari": self.uyari, "son_tarama": self.son_tarama, "kalici": kalici, "exe": exe,
                "bekleyen": bekleyen, "kesildi": self.kesildi}
