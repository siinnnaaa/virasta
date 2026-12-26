"""Font registry, discovery and resolution.

The tool ships with ten free Persian families (all SIL OFL):

* sans / UI: Vazirmatn (bundled fallback), Sahel, Samim, Lalezar (display)
* book / naskh: Amiri, Lateef, Scheherazade New
* display / calligraphy: Rakkas, Jomhuria, Gulzar (nastaliq)

The preferred default Persian family is **B Nazanin**, the most common
Persian document font on Windows.  It is proprietary and not bundled, so when
it is not installed the bundled Vazirmatn is used instead.  Any other font
installed in Windows (B Yekan, IRANSans, B Zar, ...) also works in both DOCX
and PDF output.  Latin text uses Times New Roman by default
(``defaults.latin_font``).

Windows fonts live in two places (system-wide and per-user).  We index them
once and cache the result in the user's cache directory.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent / "fonts"
_CACHE_VERSION = 3

# fontTools logs warnings for slightly malformed name tables in third-party
# fonts; they are harmless but must not pollute the CLI JSON output.
logging.getLogger("fontTools").setLevel(logging.ERROR)

BUNDLED_FONTS: dict[str, dict[str, str]] = {
    "Vazirmatn": {
        "regular": "Vazirmatn-Regular.ttf",
        "bold": "Vazirmatn-Bold.ttf",
        "medium": "Vazirmatn-Medium.ttf",
        "semibold": "Vazirmatn-SemiBold.ttf",
    },
    "Sahel": {
        "regular": "Sahel.ttf",
        "bold": "Sahel-Bold.ttf",
    },
    "Samim": {
        "regular": "Samim.ttf",
        "bold": "Samim-Bold.ttf",
    },
    "Amiri": {
        "regular": "Amiri-Regular.ttf",
        "bold": "Amiri-Bold.ttf",
    },
    "Lateef": {
        "regular": "Lateef-Regular.ttf",
        "bold": "Lateef-Bold.ttf",
    },
    "Scheherazade New": {
        "regular": "ScheherazadeNew-Regular.ttf",
        "bold": "ScheherazadeNew-Bold.ttf",
    },
    "Lalezar": {
        "regular": "Lalezar-Regular.ttf",
    },
    "Rakkas": {
        "regular": "Rakkas-Regular.ttf",
    },
    "Jomhuria": {
        "regular": "Jomhuria-Regular.ttf",
    },
    "Gulzar": {
        "regular": "Gulzar-Regular.ttf",
    },
}

ALIASES = {
    "vazir": "Vazirmatn",
    "vazirmatn": "Vazirmatn",
    "sahel": "Sahel",
    "samim": "Samim",
    "amiri": "Amiri",
    "lateef": "Lateef",
    "scheherazade": "Scheherazade New",
    "scheherazadenew": "Scheherazade New",
    "scheherazade new": "Scheherazade New",
    "lalezar": "Lalezar",
    "rakkas": "Rakkas",
    "jomhuria": "Jomhuria",
    "gulzar": "Gulzar",
    "bnazanin": "B Nazanin",
    "b-nazanin": "B Nazanin",
    "nazanin": "B Nazanin",
    "byekan": "B Yekan",
    "b-yekan": "B Yekan",
    "btitr": "B Titr",
    "bzar": "B Zar",
    "bmitra": "B Mitra",
}

#: Preferred default Persian family: B Nazanin is the common Persian document
#: font on Windows.  It is proprietary and not bundled, so machines without it
#: fall back to the bundled Vazirmatn.
PREFERRED_DEFAULT = "B Nazanin"
FALLBACK_DEFAULT = "Vazirmatn"
DEFAULT_FAMILY = PREFERRED_DEFAULT

#: Well-known Persian families shown by ``virasta fonts`` even when they are
#: not installed on the current machine.
COMMON_FAMILIES = (
    "B Nazanin", "B Yekan", "B Zar", "B Titr", "B Mitra", "IRANSans",
    "Vazirmatn", "Sahel", "Samim", "Amiri",
)

#: Characters that indicate real Persian support (پ چ ژ گ ک ی).
_PERSIAN_PROBES = (0x067E, 0x0686, 0x0698, 0x06AF, 0x06A9, 0x06CC)

_STYLE_KEYS = {
    "regular": "regular",
    "book": "regular",
    "normal": "regular",
    "bold": "bold",
    "italic": "italic",
    "oblique": "italic",
    "bold italic": "bolditalic",
    "bold oblique": "bolditalic",
    "bolditalic": "bolditalic",
    "medium": "medium",
    "semibold": "semibold",
    "semi bold": "semibold",
    "light": "light",
}


def default_family() -> str:
    """Return the default Persian family for this machine.

    B Nazanin when it is installed, otherwise the bundled Vazirmatn so a fresh
    install still renders and embeds the same family everywhere.
    """
    if _lookup(PREFERRED_DEFAULT) is not None:
        return PREFERRED_DEFAULT
    return FALLBACK_DEFAULT


def canonical_family(name: str | None) -> str:
    if not name:
        return default_family()
    key = name.strip().lower()
    if key in ("default", "persian"):
        return default_family()
    return ALIASES.get(key, name.strip())


# ---------------------------------------------------------------------------
# Installed font index
# ---------------------------------------------------------------------------


def _font_dirs() -> list[Path]:
    dirs = []
    windir = os.environ.get("WINDIR", r"C:\Windows")
    dirs.append(Path(windir) / "Fonts")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    return [d for d in dirs if d.exists()]


def _dir_signature(dirs: list[Path]) -> list:
    sig = []
    for d in dirs:
        try:
            sig.append([str(d), d.stat().st_mtime_ns, len(list(d.glob("*.ttf")))])
        except OSError:
            sig.append([str(d), 0, 0])
    return sig


def _iter_font_files(dirs: list[Path]):
    for d in dirs:
        for p in sorted(d.iterdir()):
            if p.suffix.lower() in (".ttf", ".otf", ".ttc"):
                yield p


def _scan_family_names(path: Path):
    """Yield (family, style_key, is_persian, fs_type) for a font file."""
    try:
        from fontTools.ttLib import TTFont, TTCollection
    except Exception:  # pragma: no cover
        return
    try:
        if path.suffix.lower() == ".ttc":
            coll = TTCollection(str(path), lazy=True)
            fonts = list(coll.fonts)
        else:
            fonts = [TTFont(str(path), lazy=True)]
    except Exception:
        return
    for font in fonts:
        try:
            names = font["name"]
            family = names.getDebugName(1) or ""
            subfamily = (names.getDebugName(2) or "Regular").strip().lower()
            if not family:
                continue
            fs_type = int(font["OS/2"].fsType) if "OS/2" in font else 0
            cmap = font.getBestCmap() or {}
            is_persian = all(cp in cmap for cp in _PERSIAN_PROBES)
            yield family, _STYLE_KEYS.get(subfamily, "other"), is_persian, fs_type
        except Exception:
            continue
        finally:
            pass
    try:
        for font in fonts:
            font.close()
    except Exception:
        pass


def _build_index() -> dict:
    dirs = _font_dirs()
    index: dict[str, dict] = {}
    for path in _iter_font_files(dirs):
        for family, style, is_persian, fs_type in _scan_family_names(path):
            entry = index.setdefault(family, {
                "styles": {}, "persian": False, "fs_type": fs_type,
                "file": str(path),
            })
            entry["persian"] = entry["persian"] or is_persian
            # Keep the least restrictive fsType seen for the family.
            if fs_type & 0x0002 == 0:
                entry["fs_type"] = fs_type
            if style != "other":
                entry["styles"].setdefault(style, str(path))
    return index


def _cache_path() -> Path | None:
    """Per-user cache location for the installed-font index."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        folder = Path(base) / "virasta" if base else Path.home() / ".virasta"
    else:
        root = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
        folder = Path(root) / "virasta"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return folder / "font_index.json"


def installed_fonts(refresh: bool = False) -> dict:
    """Return {family: {styles, persian, fs_type, file}} for installed fonts."""
    dirs = _font_dirs()
    sig = _dir_signature(dirs)
    cache = _cache_path()
    if not refresh and cache is not None and cache.exists():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if (data.get("version") == _CACHE_VERSION
                    and data.get("signature") == sig
                    and time.time() - data.get("created", 0) < 7 * 86400):
                return data["index"]
        except Exception:
            pass
    index = _build_index()
    if cache is not None:
        try:
            cache.write_text(
                json.dumps({"version": _CACHE_VERSION, "signature": sig,
                            "created": time.time(), "index": index}, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass
    return index


def is_installed(name: str) -> bool:
    family = canonical_family(name)
    if family in BUNDLED_FONTS:
        return True
    return _lookup(family) is not None


def _lookup(family: str) -> dict | None:
    index = installed_fonts()
    if family in index:
        return index[family]
    low = family.lower()
    for fam, info in index.items():
        if fam.lower() == low:
            return info
    # tolerate a missing space, e.g. "BNazanin" vs "B Nazanin"
    compact = low.replace(" ", "")
    for fam, info in index.items():
        if fam.lower().replace(" ", "") == compact:
            return info
    return None


def bundled_font_files(name: str | None) -> dict[str, str]:
    """Return {style: absolute path} for a bundled family, or {} if not bundled."""
    family = canonical_family(name)
    files = BUNDLED_FONTS.get(family)
    if not files:
        return {}
    out = {}
    for style, fname in files.items():
        p = FONT_DIR / fname
        if p.exists():
            out[style] = str(p)
    return out


def resolve_font_files(name: str | None) -> dict[str, str]:
    """Return available files for *name* (bundled first, then installed)."""
    family = canonical_family(name)
    files = bundled_font_files(family)
    if files:
        return files
    info = _lookup(family)
    if not info:
        return {}
    out = {}
    for style, path in info["styles"].items():
        if path.lower().endswith(".ttc"):
            extracted = extract_ttc_face(path, family, style)
            if extracted:
                out[style] = extracted
            continue
        out[style] = path
    return out


def ttc_cache_dir() -> Path | None:
    cache = _cache_path()
    if cache is None:
        return None
    folder = cache.parent / "ttc"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return folder


def extract_ttc_face(path: str | Path, family: str, style: str) -> str | None:
    """Extract one face from a TrueType Collection into a cached ``.ttf``.

    ODTTF embedding needs a standalone TrueType file; ``.ttc`` collections are
    skipped by :func:`can_embed`.  The extracted face is cached per
    (collection, family, style) so repeated builds are cheap.
    """
    path = Path(path)
    cache = ttc_cache_dir()
    if cache is None:
        return None
    key = hashlib.sha1(
        f"{path}|{family}|{style}".encode("utf-8")).hexdigest()[:20]
    out = cache / f"{key}.ttf"
    if out.exists():
        return str(out)
    try:
        from fontTools.ttLib import TTCollection
    except Exception:  # pragma: no cover
        return None
    collection = None
    try:
        collection = TTCollection(str(path), lazy=False)
        chosen = None
        fallback = None
        for font in collection.fonts:
            if "glyf" not in font:
                # ODTTF expects TrueType outlines, not CFF.
                continue
            if fallback is None:
                fallback = font
            try:
                names = font["name"]
                fam = names.getDebugName(1) or ""
                subfamily = (names.getDebugName(2) or "Regular").strip().lower()
            except Exception:
                continue
            if fam.lower() == family.lower() and \
                    _STYLE_KEYS.get(subfamily, "other") == style:
                chosen = font
                break
        chosen = chosen or fallback
        if chosen is None:
            return None
        chosen.save(str(out))
        return str(out)
    except Exception:
        try:
            if out.exists():
                out.unlink()
        except OSError:
            pass
        return None
    finally:
        if collection is not None:
            try:
                collection.close()
            except Exception:
                pass


def is_bundled(name: str | None) -> bool:
    return canonical_family(name) in BUNDLED_FONTS


def can_embed(path: str | None) -> bool:
    """Check the OS/2 fsType embedding permission of a TTF file."""
    if not path or not path.lower().endswith(".ttf"):
        return False
    try:
        from fontTools.ttLib import TTFont
        font = TTFont(path, lazy=True)
        fs_type = int(font["OS/2"].fsType) if "OS/2" in font else 0
        font.close()
        return (fs_type & 0x0002) == 0
    except Exception:
        return False


def available_fonts(persian_only: bool = False, refresh: bool = False) -> dict:
    """Describe fonts usable by the toolchain."""
    index = installed_fonts(refresh=refresh)
    system = []
    for family, info in sorted(index.items()):
        if persian_only and not info["persian"]:
            continue
        system.append({
            "family": family,
            "persian": info["persian"],
            "embedding": (info["fs_type"] & 0x0002) == 0,
            "styles": sorted(info["styles"]),
        })
    bundled = [{"family": fam, "styles": sorted(files)}
               for fam, files in BUNDLED_FONTS.items()]
    common = []
    for family in COMMON_FAMILIES:
        info = _lookup(family)
        common.append({
            "family": family,
            "installed": info is not None,
            "bundled": family in BUNDLED_FONTS,
            "styles": sorted(info["styles"]) if info else sorted(
                BUNDLED_FONTS.get(family, {})),
        })
    return {"default": default_family(), "preferred": PREFERRED_DEFAULT,
            "fallback": FALLBACK_DEFAULT, "common": common,
            "bundled": bundled, "installed": system,
            "font_dir": str(FONT_DIR)}
