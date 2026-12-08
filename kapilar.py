"""
BEKÇİ · GİRİŞ KAPILARI
Bilgisayara takılı ve bağlı bütün girişleri Windows'a sorarak kendisi bulur, deftere yazar.

Sadece okur. Cihazı kapatmaz, engellemez, hiçbir dosyayı açmaz, çalıştırmaz, silmez.
Harici sürücülerde yalnızca dosya adına, türüne ve gizli olup olmadığına bakar.
İlk tarama "evin hali" kabul edilir. Sonradan gelen her giriş onayına sunulur.
"""

import json
import os
import stat
import subprocess
import threading
import time
from pathlib import Path

TARAMA_ARALIGI = 30             # Saniyede bir kapılara bakar.
EN_COK_DOSYA = 50000            # Bir sürücüde bakılacak en fazla dosya.
EN_COK_SURE = 120               # Bir sürücü taraması en fazla bu kadar saniye sürer.

TURLER = {
    "Keyboard": "Klavye", "Mouse": "Fare", "HIDClass": "Giriş aygıtı", "DiskDrive": "Disk",
    "CDROM": "CD / sanal disk", "WPD": "Telefon / taşınabilir", "Bluetooth": "Bluetooth",
    "Net": "Ağ kartı", "Camera": "Kamera", "Image": "Tarayıcı / görüntü", "Printer": "Yazıcı",
    "Biometric": "Parmak izi", "SmartCardReader": "Akıllı kart", "Modem": "Modem",
    "Ports": "Seri port", "MEDIA": "Ses aygıtı", "USB": "USB aygıtı", "USBDevice": "USB aygıtı",
}
CALISTIRILABILIR = {".exe", ".dll", ".scr", ".com", ".pif", ".bat", ".cmd", ".ps1", ".vbs", ".vbe",
                    ".js", ".jse", ".wsf", ".wsh", ".hta", ".msi", ".msp", ".jar", ".cpl", ".reg"}

ENVANTER = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$s=@('Keyboard','Mouse','HIDClass','DiskDrive','CDROM','WPD','Bluetooth','Net','Camera','Image','Printer','Biometric','SmartCardReader','Modem','Ports','MEDIA','USB','USBDevice')
$c=@(Get-CimInstance Win32_PnPEntity -Property PNPClass,Name,PNPDeviceID | Where-Object { $s -contains $_.PNPClass } |
  ForEach-Object { [pscustomobject]@{s=$_.PNPClass;a=$_.Name;k=$_.PNPDeviceID} })
$d=@(Get-CimInstance Win32_LogicalDisk | ForEach-Object {
  $l=$_; $m=$null; $i=$null
  $b=Get-CimAssociatedInstance -InputObject $l -ResultClassName Win32_DiskPartition | Select-Object -First 1
  if($b){ $x=Get-CimAssociatedInstance -InputObject $b -ResultClassName Win32_DiskDrive | Select-Object -First 1; $m=$x.Model; $i=$x.InterfaceType }
  [pscustomobject]@{h=$l.DeviceID;t=[int]$l.DriveType;a=$l.VolumeName;seri=$l.VolumeSerialNumber;fs=$l.FileSystem;gb=[math]::Round($l.Size/1GB,1);ag=$l.ProviderName;m=$m;i=$i}
})
ConvertTo-Json -Compress -Depth 3 -InputObject ([pscustomobject]@{c=$c;d=$d})
"""


def risk_bul(sinif, anahtar):
    if sinif == "Keyboard" and not anahtar.upper().startswith("ACPI"):
        return "yuksek", "Yeni klavye. Bazı kötü USB'ler kendini klavye gibi tanıtıp komut yazar."
    if sinif in ("DiskDrive", "CDROM", "WPD", "Net", "Modem", "Ports"):
        return "orta", "Bilgisayara veri girebilen yeni bir kapı."
    return "dusuk", "Yeni aygıt."


class KapiBekcisi:
    def __init__(self, bekci):
        self.b = bekci
        self.uyari = ""
        self.son_tarama = 0
        self.taranan = set()
        with self.b.kilit:
            self.b.db.executescript("""
            CREATE TABLE IF NOT EXISTS kapi(id INTEGER PRIMARY KEY, anahtar TEXT UNIQUE, tur TEXT, ad TEXT,
                ayrinti TEXT, ilk INTEGER, son INTEGER, takili INTEGER DEFAULT 1,
                guven TEXT DEFAULT 'beklemede', risk TEXT DEFAULT 'dusuk', neden TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS kapi_tarama(id INTEGER PRIMARY KEY, kapi_id INTEGER, zaman INTEGER,
                dosya INTEGER, klasor INTEGER, calistirilabilir INTEGER, gizli INTEGER, autorun INTEGER,
                kisayol INTEGER, kesildi INTEGER, ornekler TEXT);
            """)
            self.b.db.commit()

    # ---------- Keşif ----------
    def topla(self):
        c = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ENVANTER],
                           capture_output=True, timeout=45,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        metin = c.stdout.decode("utf-8", errors="replace").strip()
        if not metin:
            raise RuntimeError("Windows aygıt listesi boş döndü")
        v = json.loads(metin)
        return {"c": self._liste(v.get("c")), "d": self._liste(v.get("d"))}

    @staticmethod
    def _liste(x):
        return [] if x is None else x if isinstance(x, list) else [x]

    @staticmethod
    def surucu_turu(d):
        if d.get("t") == 4:
            return "Ağ sürücüsü"
        if d.get("t") == 5:
            return "CD / sanal disk"
        if d.get("t") == 2:
            return "USB / SD sürücü"
        if str(d.get("i") or "").upper() in ("USB", "1394"):
            return "Harici disk"
        return "Yerel disk"

    def islenmis(self, ham):
        kayitlar = []
        for x in ham["c"]:
            if not x.get("k"):
                continue
            sinif = x.get("s") or ""
            r, n = risk_bul(sinif, x["k"])
            kayitlar.append({"anahtar": "aygit:" + x["k"], "tur": TURLER.get(sinif, sinif),
                             "ad": x.get("a") or sinif, "ayrinti": x["k"].split("\\")[0],
                             "risk": r, "neden": n, "yol": None})
        for d in ham["d"]:
            tur = self.surucu_turu(d)
            kimlik = d.get("seri") or d.get("ag") or d.get("h")
            ad = d.get("a") or d.get("m") or d.get("ag") or "Adsız sürücü"
            ayrinti = " · ".join(str(p) for p in (d.get("h"), d.get("fs"), f"{d.get('gb')} GB") if p)
            taranir = tur in ("USB / SD sürücü", "Harici disk", "CD / sanal disk") and d.get("h")
            kayitlar.append({"anahtar": f"surucu:{d.get('t')}:{kimlik}", "tur": tur, "ad": ad, "ayrinti": ayrinti,
                             "risk": "dusuk" if tur == "Yerel disk" else "orta",
                             "neden": "Yeni sürücü bağlandı.", "yol": (d["h"] + "\\") if taranir else None})
        return kayitlar

    def isle(self, kayitlar):
        simdi = int(time.time())
        db, kilit = self.b.db, self.b.kilit
        taban_var = self.b.ayar("kapi_taban") is not None
        taranacak = []
        with kilit:
            once = {a: (i, t) for a, i, t in db.execute("SELECT anahtar, id, takili FROM kapi")}
            gorulen = set()
            for k in kayitlar:
                gorulen.add(k["anahtar"])
                if k["anahtar"] in once:
                    kid, takili = once[k["anahtar"]]
                    db.execute("UPDATE kapi SET son=?, takili=1, ad=?, ayrinti=? WHERE id=?",
                               (simdi, k["ad"], k["ayrinti"], kid))
                    if k["yol"] and (not takili or kid not in self.taranan):
                        taranacak.append((kid, k["yol"]))
                else:
                    guven = "beklemede" if taban_var else "taban"
                    c = db.execute("""INSERT INTO kapi(anahtar, tur, ad, ayrinti, ilk, son, guven, risk, neden)
                                      VALUES(?,?,?,?,?,?,?,?,?)""",
                                   (k["anahtar"], k["tur"], k["ad"], k["ayrinti"], simdi, simdi, guven,
                                    k["risk"], k["neden"] if taban_var else "İlk envanterde vardı."))
                    if k["yol"]:
                        taranacak.append((c.lastrowid, k["yol"]))
            for a, (kid, t) in once.items():
                if a not in gorulen and t:
                    db.execute("UPDATE kapi SET takili=0 WHERE id=?", (kid,))
                    self.taranan.discard(kid)
            db.commit()
        if not taban_var:
            self.b.ayar("kapi_taban", simdi)
        self.son_tarama = simdi
        return taranacak

    # ---------- Harici sürücü taraması ----------
    def tara(self, kapi_id, kok):
        """Sadece dosya adlarına ve özelliklerine bakar. Hiçbir dosyayı açmaz."""
        s = {"dosya": 0, "klasor": 0, "cal": 0, "gizli": 0, "autorun": 0, "kisayol": 0, "kesildi": 0}
        ornekler = []
        basla = time.monotonic()
        yigin = [kok]
        kok_yol = Path(kok)
        # Dosya kapısı bu sürücüyü ilk kez görüyorsa, önceden bilinen sürücünün dosyaları "yeni" sayılmaz.
        isaret = f"dosya_taban_{kapi_id}"
        with self.b.kilit:
            g = self.b.db.execute("SELECT guven FROM kapi WHERE id=?", (kapi_id,)).fetchone()
            eski = self.b.db.execute("SELECT 1 FROM kapi_tarama WHERE kapi_id=? LIMIT 1", (kapi_id,)).fetchone()
        dosya_taban = self.b.ayar(isaret) is None and bool(eski or (g and g[0] == "taban"))
        while yigin and not self.b.dur.is_set():
            yol = yigin.pop()
            try:
                girdiler = list(os.scandir(yol))
            except OSError:
                continue
            for e in girdiler:
                if s["dosya"] >= EN_COK_DOSYA or time.monotonic() - basla > EN_COK_SURE:
                    s["kesildi"] = 1
                    yigin = []
                    break
                try:
                    bilgi = e.stat(follow_symlinks=False)
                    nitelik = getattr(bilgi, "st_file_attributes", 0)
                    if nitelik & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        continue
                    if e.is_dir(follow_symlinks=False):
                        s["klasor"] += 1
                        if e.name not in ("System Volume Information", "$RECYCLE.BIN"):
                            yigin.append(e.path)
                        continue
                except OSError:
                    continue
                s["dosya"] += 1
                if s["dosya"] % 200 == 0:
                    time.sleep(0.01)
                uzanti = Path(e.name).suffix.lower()
                gizli = bool(nitelik & stat.FILE_ATTRIBUTE_HIDDEN)
                cal = uzanti in CALISTIRILABILIR
                s["cal"] += cal
                if cal:
                    self.b.dosya.ekle(e.path, "USB / harici sürücü", taban=dosya_taban)
                s["gizli"] += int(gizli and cal)
                s["kisayol"] += uzanti == ".lnk" and Path(e.path).parent == kok_yol
                dikkat = e.name.lower() == "autorun.inf"
                s["autorun"] += dikkat
                if (dikkat or cal) and len(ornekler) < 12:
                    try:
                        goreli = str(Path(e.path).relative_to(kok_yol))
                    except ValueError:
                        goreli = e.name
                    ornekler.insert(0, goreli) if dikkat or gizli else ornekler.append(goreli)
        with self.b.kilit:
            once = self.b.db.execute("""SELECT calistirilabilir, gizli, autorun FROM kapi_tarama
                                        WHERE kapi_id=? ORDER BY id DESC LIMIT 1""", (kapi_id,)).fetchone()
            if once and (s["cal"] > once[0] or s["gizli"] > once[1] or s["autorun"] > once[2]):
                # Güvendiğin sürücüye sonradan çalıştırılabilir dosya eklendiyse yeniden sorar.
                self.b.db.execute("""UPDATE kapi SET guven='beklemede', risk='yuksek',
                    neden='Güvendiğin bu sürücüye yeni çalıştırılabilir dosya eklenmiş.'
                    WHERE id=? AND guven IN ('guvenli', 'taban')""", (kapi_id,))
            self.b.db.execute("""INSERT INTO kapi_tarama(kapi_id, zaman, dosya, klasor, calistirilabilir, gizli,
                                 autorun, kisayol, kesildi, ornekler) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                              (kapi_id, int(time.time()), s["dosya"], s["klasor"], s["cal"], s["gizli"],
                               s["autorun"], s["kisayol"], s["kesildi"], json.dumps(ornekler, ensure_ascii=False)))
            if s["autorun"] or s["gizli"]:
                self.b.db.execute("""UPDATE kapi SET risk='yuksek',
                    neden='Sürücüde otomatik çalıştırma dosyası veya gizli çalıştırılabilir dosya var.'
                    WHERE id=? AND guven='beklemede' AND risk<>'yuksek'""", (kapi_id,))
            self.b.db.commit()
        self.b.ayar(isaret, 1)
        self.taranan.add(kapi_id)
        return s

    def bir_tur(self):
        for kapi_id, yol in self.isle(self.islenmis(self.topla())):
            self.tara(kapi_id, yol)

    def calis(self):
        while not self.b.dur.is_set():
            try:
                self.bir_tur()
                self.uyari = ""
            except Exception as e:
                self.uyari = f"Kapı taraması bu turda yapılamadı: {type(e).__name__}"
            self.b.dur.wait(TARAMA_ARALIGI)

    # ---------- Panel ----------
    def durum(self):
        with self.b.kilit:
            satir = self.b.db.execute("""
                SELECT k.id, k.tur, k.ad, k.ayrinti, k.ilk, k.son, k.takili, k.guven, k.risk, k.neden,
                       t.dosya, t.calistirilabilir, t.gizli, t.autorun, t.kesildi, t.ornekler
                FROM kapi k LEFT JOIN kapi_tarama t ON t.id=(SELECT MAX(id) FROM kapi_tarama WHERE kapi_id=k.id)
                ORDER BY k.guven='beklemede' DESC, k.takili DESC, k.tur, k.ad""").fetchall()
        alan = ["id", "tur", "ad", "ayrinti", "ilk", "son", "takili", "guven", "risk", "neden",
                "dosya", "cal", "gizli", "autorun", "kesildi", "ornekler"]
        kapilar = [dict(zip(alan, r)) for r in satir]
        for k in kapilar:
            k["ornekler"] = json.loads(k["ornekler"]) if k["ornekler"] else []
        return {"son_tarama": self.son_tarama, "uyari": self.uyari, "liste": kapilar}

    def karar(self, kapi_id, karar):
        if karar not in ("guvenli", "supheli"):
            return False
        with self.b.kilit:
            c = self.b.db.execute("UPDATE kapi SET guven=? WHERE id=?", (karar, kapi_id))
            self.b.db.commit()
            return c.rowcount == 1
