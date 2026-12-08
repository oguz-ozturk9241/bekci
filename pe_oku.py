"""
BEKÇİ · PROGRAM YAPISI OKUYUCU
Bir .exe veya .dll dosyasını, EMBER 2018'in kayıt biçimine çevirir.

Dosyayı salt okunur açar. Çalıştırmaz, değiştirmez, hiçbir yere göndermez.
Çıkan özet sadece bellekte kullanılır; dosyanın metni saklanmaz.
"""

import io
import re
from pathlib import Path

import lief
import numpy as np

EN_BUYUK_DOSYA = 100 * 1024 * 1024
PENCERE, ADIM = 2048, 1024

DLL_BAYRAK = {0x20: "HIGH_ENTROPY_VA", 0x40: "DYNAMIC_BASE", 0x80: "FORCE_INTEGRITY", 0x100: "NX_COMPAT",
              0x200: "NO_ISOLATION", 0x400: "NO_SEH", 0x800: "NO_BIND", 0x1000: "APPCONTAINER",
              0x2000: "WDM_DRIVER", 0x4000: "GUARD_CF", 0x8000: "TERMINAL_SERVER_AWARE"}

_METIN = re.compile(rb"[\x20-\x7f]{5,}")
_YOL = re.compile(rb"c:\\", re.IGNORECASE)
_URL = re.compile(rb"https?://", re.IGNORECASE)
_KAYIT = re.compile(rb"HKEY_")
_MZ = re.compile(rb"MZ")


class PEDegil(ValueError):
    """Dosya geçerli bir Windows programı değil."""


def ad(x):
    return str(x).split(".")[-1]


def bayt_entropi(a):
    cikti = np.zeros((16, 16), dtype=np.int64)

    def blok_isle(b):
        c = np.bincount(b >> 4, minlength=16)
        p = c.astype(np.float32) / PENCERE
        w = np.flatnonzero(c)
        H = float(np.sum(-p[w] * np.log2(p[w]))) * 2
        cikti[min(int(H * 2), 15), :] += c

    if len(a) < PENCERE:
        blok_isle(a)
    else:
        for b in np.lib.stride_tricks.sliding_window_view(a, PENCERE)[::ADIM]:
            blok_isle(b)
    return cikti.flatten().tolist()


def metin_ozeti(bayt):
    hepsi = _METIN.findall(bayt)
    if hepsi:
        ort = sum(map(len, hepsi)) / len(hepsi)
        c = np.bincount(np.frombuffer(b"".join(hepsi), dtype=np.uint8) - 0x20, minlength=96)[:96]
        toplam = int(c.sum())
        p = c.astype(np.float32) / toplam
        w = np.flatnonzero(c)
        H = float(np.sum(-p[w] * np.log2(p[w])))
    else:
        ort, c, toplam, H = 0, np.zeros(96, dtype=np.int64), 0, 0.0
    return {"numstrings": len(hepsi), "avlength": ort, "printabledist": c.tolist(), "printables": toplam,
            "entropy": H, "paths": len(_YOL.findall(bayt)), "urls": len(_URL.findall(bayt)),
            "registry": len(_KAYIT.findall(bayt)), "MZ": len(_MZ.findall(bayt))}


def giris_bolumu(pe):
    try:
        s = pe.section_from_offset(pe.entrypoint)     # EMBER'in kullandığı arama, aynen korunur.
        if s is not None:
            return s.name
    except Exception:
        pass
    for s in pe.sections:
        if any(ad(k) == "MEM_EXECUTE" for k in s.characteristics_lists):
            return s.name
    return ""


def kayit_yap(bayt):
    if len(bayt) > EN_BUYUK_DOSYA:
        raise PEDegil("dosya sınırdan büyük")
    if bayt[:2] != b"MZ":
        raise PEDegil("MZ imzası yok")
    lief.logging.disable()
    pe = lief.PE.parse(io.BytesIO(bayt))
    if pe is None:
        raise PEDegil("yapı çözülemedi")
    a = np.frombuffer(bayt, dtype=np.uint8)
    h, o = pe.header, pe.optional_header
    ithal = {}
    toplam_ithal = 0
    for lib in pe.imports:
        liste = ithal.setdefault(lib.name[:10000], [])
        for e in lib.entries:
            toplam_ithal += 1
            liste.append("ordinal" + str(e.ordinal) if e.is_ordinal else e.name[:10000])
    ihrac = [e.name[:10000] for e in pe.get_export().entries if e.name] if pe.has_exports else []
    bolumler = [{"name": s.name, "size": s.size, "entropy": float(s.entropy), "vsize": s.virtual_size,
                 "props": [ad(k) for k in s.characteristics_lists]} for s in pe.sections]
    return {
        "histogram": np.bincount(a, minlength=256).tolist(),
        "byteentropy": bayt_entropi(a),
        "strings": metin_ozeti(bayt),
        "general": {"size": len(bayt), "vsize": pe.virtual_size, "has_debug": int(pe.has_debug),
                    "exports": len(ihrac), "imports": toplam_ithal, "has_relocations": int(pe.has_relocations),
                    "has_resources": int(pe.has_resources), "has_signature": int(pe.has_signatures),
                    "has_tls": int(pe.has_tls), "symbols": len(list(pe.symbols))},
        "header": {
            "coff": {"timestamp": h.time_date_stamps, "machine": ad(h.machine),
                     "characteristics": [ad(k) for k in h.characteristics_list]},
            "optional": {"subsystem": ad(o.subsystem),
                         "dll_characteristics": [n for b, n in DLL_BAYRAK.items() if o.dll_characteristics & b],
                         "magic": ad(o.magic), "major_image_version": o.major_image_version,
                         "minor_image_version": o.minor_image_version, "major_linker_version": o.major_linker_version,
                         "minor_linker_version": o.minor_linker_version,
                         "major_operating_system_version": o.major_operating_system_version,
                         "minor_operating_system_version": o.minor_operating_system_version,
                         "major_subsystem_version": o.major_subsystem_version,
                         "minor_subsystem_version": o.minor_subsystem_version, "sizeof_code": o.sizeof_code,
                         "sizeof_headers": o.sizeof_headers, "sizeof_heap_commit": o.sizeof_heap_commit}},
        "section": {"entry": giris_bolumu(pe), "sections": bolumler},
        "imports": ithal,
        "exports": ihrac,
        "datadirectories": [{"size": d.size, "virtual_address": d.rva} for d in list(pe.data_directories)[:15]],
    }


def dosyadan(yol):
    with open(Path(yol), "rb") as f:
        bayt = f.read(EN_BUYUK_DOSYA + 1)
    return kayit_yap(bayt)
