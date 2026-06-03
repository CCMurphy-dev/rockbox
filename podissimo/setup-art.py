#!/usr/bin/env python3
"""
setup-art.py — Extract / download album art and artist images for Rockbox thumbnails.

For each album directory (contains audio files): saves cover.jpg
For each artist directory (contains album subdirs): saves folder.jpg

Sources (in priority order):
  Album art:  1) embedded ID3/FLAC/M4A tags  2) MusicBrainz Cover Art Archive
  Artist art: 1) Deezer API (free, no key)  2) MusicBrainz Wikimedia  3) Last.fm (deprecated)  4) copy of first album cover

Usage:
    python3 setup-art.py /Users/chris/Downloads/comp/slskd-shared/Music --verbose

Options:
    --dry-run          Print what would be done, don't write files
    --force            Overwrite existing cover.jpg / folder.jpg
    --verbose          Print progress for every directory
    --lastfm-key KEY   Last.fm API key (or set LASTFM_API_KEY env var)
    --skip-artist      Skip artist-level folder.jpg generation
    --skip-album       Skip album-level cover.jpg generation
"""

import argparse
import base64
import io
import os
import sys
import time
import shutil
import urllib.parse
from pathlib import Path

try:
    from PIL import Image as _PILImage
    _HAVE_PIL = True
except ImportError:
    _HAVE_PIL = False

try:
    import requests
except ImportError:
    sys.exit("Missing dependency: pip install requests")

try:
    import mutagen
    from mutagen.id3 import ID3, ID3NoHeaderError
    from mutagen.flac import FLAC
    from mutagen.mp4 import MP4
    from mutagen.oggvorbis import OggVorbis
    from mutagen.oggopus import OggOpus
except ImportError:
    sys.exit("Missing dependency: pip install mutagen")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

AUDIO_EXTENSIONS = {".mp3", ".flac", ".ogg", ".m4a", ".aac", ".opus", ".wav", ".wma", ".ape", ".mpc"}
MB_USER_AGENT = "classicpod-art-setup/1.0 (rockbox-theme-tool)"
MB_API_BASE = "https://musicbrainz.org/ws/2"
CAA_BASE = "https://coverartarchive.org"
LASTFM_API_BASE = "https://ws.audioscrobbler.com/2.0"

# ---------------------------------------------------------------------------
# .env file loader
# ---------------------------------------------------------------------------

def _load_dotenv():
    """
    Look for a .env file by walking up from the script's directory.
    Parse KEY=VALUE lines and set them in os.environ (only if not already set).
    """
    start = Path(__file__).resolve().parent
    for candidate in [start, start.parent, start.parent.parent, start.parent.parent.parent]:
        env_file = candidate / ".env"
        if env_file.is_file():
            try:
                with open(env_file) as f:
                    for line in f:
                        line = line.strip()
                        if not line or line.startswith('#') or '=' not in line:
                            continue
                        key, _, val = line.partition('=')
                        key = key.strip()
                        val = val.strip().strip('"').strip("'")
                        if key and key not in os.environ:
                            os.environ[key] = val
            except OSError:
                pass
            return  # stop at first .env found

_load_dotenv()

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_last_mb_call = 0.0

def mb_get(url, params=None):
    """Rate-limited MusicBrainz GET (max 1 req/sec)."""
    global _last_mb_call
    elapsed = time.time() - _last_mb_call
    if elapsed < 1.1:
        time.sleep(1.1 - elapsed)
    headers = {"User-Agent": MB_USER_AGENT, "Accept": "application/json"}
    try:
        r = requests.get(url, params=params, headers=headers, timeout=10)
        _last_mb_call = time.time()
        r.raise_for_status()
        return r.json()
    except Exception:
        _last_mb_call = time.time()
        return None


def mb_fetch_bytes(url):
    """Rate-limited MusicBrainz binary GET (for images)."""
    global _last_mb_call
    elapsed = time.time() - _last_mb_call
    if elapsed < 1.1:
        time.sleep(1.1 - elapsed)
    headers = {"User-Agent": MB_USER_AGENT}
    try:
        r = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
        _last_mb_call = time.time()
        if r.status_code == 200:
            return r.content
    except Exception:
        pass
    _last_mb_call = time.time()
    return None


def lastfm_get(method, params, api_key):
    """Last.fm API GET."""
    p = {"method": method, "api_key": api_key, "format": "json"}
    p.update(params)
    try:
        r = requests.get(LASTFM_API_BASE, params=p, timeout=10)
        time.sleep(0.2)
        r.raise_for_status()
        return r.json()
    except Exception:
        return None


def save_bytes(data, path, dry_run):
    """Write bytes to path unless dry_run."""
    if dry_run:
        return True
    try:
        with open(path, "wb") as f:
            f.write(data)
        return True
    except OSError as e:
        print(f"    [error] Could not write {path}: {e}", file=sys.stderr)
        return False


def normalize_jpeg(data, max_px=500):
    """Convert image bytes to a baseline JPEG, resized to at most max_px on the long edge.

    Rockbox's static decode buffer can't handle progressive JPEGs or very large images.
    Pillow saves as baseline JPEG by default, which the Rockbox JPEG decoder handles with
    minimal memory.  Falls back to returning the original bytes if PIL is unavailable.
    """
    if not _HAVE_PIL or not data:
        return data
    try:
        img = _PILImage.open(io.BytesIO(data)).convert("RGB")
        w, h = img.size
        if w > max_px or h > max_px:
            img.thumbnail((max_px, max_px), _PILImage.LANCZOS)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=85, progressive=False, optimize=True)
        return out.getvalue()
    except Exception:
        return data  # return original if PIL fails for any reason


def apply_rounded_corners(img, radius=6, bg_color=(17, 17, 17)):
    """Apply rounded-corner mask to a PIL Image, composited against bg_color.

    JPEGs don't support alpha, so corners are filled with the list background
    colour (#111111) so they blend invisibly on Rockbox's dark list background.
    """
    if not _HAVE_PIL:
        return img
    from PIL import ImageDraw
    mask = _PILImage.new('L', img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([(0, 0), img.size], radius=radius, fill=255)
    bg = _PILImage.new('RGB', img.size, bg_color)
    bg.paste(img, mask=mask)
    return bg


# WPS backdrop dimensions
_WPS_W, _WPS_H = 320, 240
_ART_SIZE = 144          # sharp art square (pixels)
_ART_X = (_WPS_W - _ART_SIZE) // 2   # = 88
_ART_Y = 28


def create_backdrop(cover_path, out_path, dry_run=False):
    """Create .cover_backdrop.jpg: blurred full-screen backdrop with sharp centred art.

    Layout:
      - Background: cover art resized to 320×240, heavy Gaussian blur, ~45% brightness
      - Sharp art: cover art 144×144 centred horizontally at y=28
      - Dark scrim baked over header (y=0..26) and bottom area (y=172..240)
    Rockbox loads this file automatically as album art (albumart.c searches it first).
    """
    if not _HAVE_PIL:
        return False
    if dry_run:
        return True
    try:
        from PIL import ImageFilter

        img = _PILImage.open(cover_path).convert("RGB")

        # 1. Blurred darkened background (adaptive brightness)
        from PIL import ImageStat
        bg = img.resize((_WPS_W, _WPS_H), _PILImage.LANCZOS)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=20))
        stat = ImageStat.Stat(bg)
        avg_brightness = sum(stat.mean) / (len(stat.mean) * 255.0)
        TARGET = 0.45
        factor = (TARGET / avg_brightness) if avg_brightness > 0.01 else 0.75
        factor = max(0.40, min(2.50, factor))
        bg = bg.point(lambda p: min(255, int(p * factor)))

        # 2. Sharp centred art (no rounded corners — corners blend into blurred bg)
        art = img.resize((_ART_SIZE, _ART_SIZE), _PILImage.LANCZOS)
        bg.paste(art, (_ART_X, _ART_Y))

        bg.save(str(out_path), "JPEG", quality=80, progressive=False, optimize=True)
        return True
    except Exception as e:
        print(f"    [warn] Could not create backdrop: {e}", file=sys.stderr)
        return False


_MENU_RIGHT_X = 177   # left panel ends / right panel starts (58% of 320)
_MENU_RIGHT_W = 143  # right panel width (320 - 186)


def create_menu_backdrop(cover_path, out_path, dry_run=False):
    """Create menu_backdrop.jpg: split-screen backdrop for the root menu.

    Layout (320×240):
      - Right panel (x=186..320, full height): album art scaled to fill 240px
        height, then center-cropped to 134px wide — crisp, no blur.
      - Left panel (x=0..186): the same art stretched to 320×240 and heavily
        blurred/darkened, so it bleeds softly into the left panel background.
    Used exclusively by root_menu.c (tree_update_album_menu_backdrop).
    """
    if not _HAVE_PIL:
        return False
    if dry_run:
        return True
    try:
        from PIL import ImageFilter, ImageStat

        img = _PILImage.open(cover_path).convert("RGB")

        # Right panel: scale art to fill screen height (240px), center-crop width to 134px
        art_tall = img.resize((_WPS_H, _WPS_H), _PILImage.LANCZOS)  # 240×240
        crop_x = (_WPS_H - _MENU_RIGHT_W) // 2                      # = 53
        right_panel = art_tall.crop((crop_x, 0, crop_x + _MENU_RIGHT_W, _WPS_H))

        # Left/background: scale art to full screen, blur, darken
        bg = img.resize((_WPS_W, _WPS_H), _PILImage.LANCZOS)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=22))
        stat = ImageStat.Stat(bg)
        avg = sum(stat.mean) / (len(stat.mean) * 255.0)
        TARGET = 0.35
        factor = (TARGET / avg) if avg > 0.01 else 0.50
        factor = max(0.20, min(2.00, factor))
        bg = bg.point(lambda p: min(255, int(p * factor)))

        # Composite: paste crisp right panel over blurred background
        result = bg.copy()
        result.paste(right_panel, (_MENU_RIGHT_X, 0))

        result.save(str(out_path), "JPEG", quality=82, progressive=False, optimize=True)
        return True
    except Exception as e:
        print(f"    [warn] Could not create menu backdrop: {e}", file=sys.stderr)
        return False


def create_folder_backdrop(src_path, out_path, dry_run=False):
    """Create folder_backdrop.jpg: blurred full-screen backdrop for menu/list screens.

    Unlike .cover_backdrop.jpg this has NO sharp art overlay — just a blurred,
    darkened fill. Used by the SBS to show a per-folder background.
    """
    if not _HAVE_PIL:
        return False
    if dry_run:
        return True
    try:
        from PIL import ImageFilter, ImageStat

        img = _PILImage.open(src_path).convert("RGB")
        bg = img.resize((_WPS_W, _WPS_H), _PILImage.LANCZOS)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=24))

        # Darken to ~35% brightness so list text stays readable
        stat = ImageStat.Stat(bg)
        avg_brightness = sum(stat.mean) / (len(stat.mean) * 255.0)
        TARGET = 0.35
        factor = (TARGET / avg_brightness) if avg_brightness > 0.01 else 0.50
        factor = max(0.20, min(2.00, factor))
        bg = bg.point(lambda p: min(255, int(p * factor)))

        bg.save(str(out_path), "JPEG", quality=75, progressive=False, optimize=True)
        return True
    except Exception as e:
        print(f"    [warn] Could not create folder backdrop: {e}", file=sys.stderr)
        return False


def is_audio(path):
    return path.suffix.lower() in AUDIO_EXTENSIONS


def first_audio_file(directory):
    """Return the first audio file found in directory (non-recursive)."""
    try:
        for entry in sorted(os.scandir(directory), key=lambda e: e.name):
            if entry.is_file() and Path(entry.path).suffix.lower() in AUDIO_EXTENSIONS:
                return Path(entry.path)
    except OSError:
        pass
    return None


# ---------------------------------------------------------------------------
# Embedded art extraction
# ---------------------------------------------------------------------------

def extract_embedded_art(audio_path):
    """
    Try to extract embedded cover art from an audio file.
    Returns raw bytes (JPEG/PNG) or None.
    """
    suffix = audio_path.suffix.lower()
    try:
        if suffix == ".mp3":
            try:
                tags = ID3(str(audio_path))
            except ID3NoHeaderError:
                return None
            for key in tags.keys():
                if key.startswith("APIC"):
                    return tags[key].data
            return None

        elif suffix == ".flac":
            tags = FLAC(str(audio_path))
            if tags.pictures:
                return tags.pictures[0].data
            return None

        elif suffix in (".m4a", ".aac", ".mp4"):
            tags = MP4(str(audio_path))
            covr = tags.get("covr")
            if covr:
                return bytes(covr[0])
            return None

        elif suffix in (".ogg",):
            tags = OggVorbis(str(audio_path))
            pics = tags.get("metadata_block_picture", [])
            if pics:
                raw = base64.b64decode(pics[0])
                # FLAC picture block: skip header to get to the image data
                # Format: 4 bytes type, 4 bytes mime_len, mime, 4 bytes desc_len, desc,
                #         4 bytes width, 4 bytes height, 4 bytes depth, 4 bytes colors,
                #         4 bytes data_len, data
                offset = 4  # skip type
                mime_len = int.from_bytes(raw[offset:offset+4], "big")
                offset += 4 + mime_len
                desc_len = int.from_bytes(raw[offset:offset+4], "big")
                offset += 4 + desc_len
                offset += 16  # width, height, depth, colors
                data_len = int.from_bytes(raw[offset:offset+4], "big")
                offset += 4
                return raw[offset:offset+data_len]
            return None

        elif suffix == ".opus":
            tags = OggOpus(str(audio_path))
            pics = tags.get("metadata_block_picture", [])
            if pics:
                raw = base64.b64decode(pics[0])
                offset = 4
                mime_len = int.from_bytes(raw[offset:offset+4], "big")
                offset += 4 + mime_len
                desc_len = int.from_bytes(raw[offset:offset+4], "big")
                offset += 4 + desc_len
                offset += 16
                data_len = int.from_bytes(raw[offset:offset+4], "big")
                offset += 4
                return raw[offset:offset+data_len]
            return None

    except Exception:
        pass
    return None


def read_tags(audio_path):
    """Return (artist, album) strings from audio file tags, or ('', '')."""
    suffix = audio_path.suffix.lower()
    try:
        if suffix == ".mp3":
            try:
                tags = ID3(str(audio_path))
            except ID3NoHeaderError:
                return "", ""
            artist = str(tags.get("TPE1", tags.get("TPE2", "")))
            album = str(tags.get("TALB", ""))
            return artist.strip(), album.strip()

        elif suffix == ".flac":
            tags = FLAC(str(audio_path))
            artist = (tags.get("albumartist") or tags.get("artist") or [""])[0]
            album = (tags.get("album") or [""])[0]
            return artist.strip(), album.strip()

        elif suffix in (".m4a", ".aac", ".mp4"):
            tags = MP4(str(audio_path))
            artist = (tags.get("aART") or tags.get("\xa9ART") or [""])[0]
            album = (tags.get("\xa9alb") or [""])[0]
            return str(artist).strip(), str(album).strip()

        elif suffix in (".ogg", ".opus"):
            tags = mutagen.File(str(audio_path))
            if tags:
                artist = (tags.get("albumartist") or tags.get("artist") or [""])[0]
                album = (tags.get("album") or [""])[0]
                return str(artist).strip(), str(album).strip()
    except Exception:
        pass
    return "", ""


# ---------------------------------------------------------------------------
# MusicBrainz album art
# ---------------------------------------------------------------------------

def mb_fetch_album_art(artist, album):
    """
    Query MusicBrainz for a release matching artist+album,
    then fetch the front cover from Cover Art Archive.
    Returns bytes or None.
    """
    if not artist and not album:
        return None
    query_parts = []
    if album:
        query_parts.append(f'release:"{urllib.parse.quote(album)}"')
    if artist:
        query_parts.append(f'artist:"{urllib.parse.quote(artist)}"')
    query = " AND ".join(query_parts)

    data = mb_get(f"{MB_API_BASE}/release", {"query": query, "limit": 5, "fmt": "json"})
    if not data:
        return None

    releases = data.get("releases", [])
    for release in releases:
        mbid = release.get("id")
        if not mbid:
            continue
        # Try front image
        img_data = mb_fetch_bytes(f"{CAA_BASE}/release/{mbid}/front")
        if img_data and len(img_data) > 1000:
            return img_data
    return None


# ---------------------------------------------------------------------------
# MusicBrainz artist image
# ---------------------------------------------------------------------------

def mb_fetch_artist_image(artist_name):
    """
    Search MusicBrainz for the artist, find their Wikimedia image URL,
    and download it. Returns bytes or None.
    """
    data = mb_get(f"{MB_API_BASE}/artist", {
        "query": f'artist:"{urllib.parse.quote(artist_name)}"',
        "limit": 3,
        "fmt": "json",
        "inc": "url-rels",
    })
    if not data:
        return None

    for artist in data.get("artists", []):
        mbid = artist.get("id")
        if not mbid:
            continue
        # Fetch full artist record with URL relations
        full = mb_get(f"{MB_API_BASE}/artist/{mbid}", {"inc": "url-rels", "fmt": "json"})
        if not full:
            continue
        relations = full.get("relations", [])
        for rel in relations:
            url_info = rel.get("url", {})
            url = url_info.get("resource", "")
            # Wikimedia Commons image pages
            if "commons.wikimedia.org" in url and "File:" in url:
                img = _wikimedia_image_bytes(url)
                if img:
                    return img
    return None


def _wikimedia_image_bytes(page_url):
    """
    Given a Wikimedia Commons file page URL, get the direct image URL via the API
    and download the image. Returns bytes or None.
    """
    # Extract filename from URL like https://commons.wikimedia.org/wiki/File:Foo.jpg
    if "File:" not in page_url:
        return None
    filename = page_url.split("File:")[-1]
    api_url = "https://commons.wikimedia.org/w/api.php"
    params = {
        "action": "query",
        "titles": f"File:{filename}",
        "prop": "imageinfo",
        "iiprop": "url",
        "iiurlwidth": 500,
        "format": "json",
    }
    try:
        r = requests.get(api_url, params=params, timeout=10,
                         headers={"User-Agent": MB_USER_AGENT})
        data = r.json()
        pages = data.get("query", {}).get("pages", {})
        for page in pages.values():
            ii = page.get("imageinfo", [{}])[0]
            thumb_url = ii.get("thumburl") or ii.get("url")
            if thumb_url:
                img_r = requests.get(thumb_url, timeout=15,
                                     headers={"User-Agent": MB_USER_AGENT})
                if img_r.status_code == 200:
                    return img_r.content
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Last.fm artist image
# NOTE: Last.fm removed artist images from their API in 2019.
# This function is kept for legacy compatibility but will almost always
# return None. Use deezer_fetch_artist_image() instead.
# ---------------------------------------------------------------------------

def lastfm_fetch_artist_image(artist_name, api_key):
    """Fetch artist image from Last.fm. Returns bytes or None."""
    data = lastfm_get("artist.getInfo", {"artist": artist_name, "autocorrect": "1"}, api_key)
    if not data:
        return None
    images = data.get("artist", {}).get("image", [])
    # Last.fm placeholder hashes — skip these
    LASTFM_PLACEHOLDERS = {
        "2a96cbd8b46e442fc41c2b86b821562f.png",
        "c6f59c1e5e7240a4c0d427abd71f3dbb.png",
    }
    for size in ("extralarge", "large", "medium"):
        for img in images:
            if img.get("size") == size:
                url = img.get("#text", "").strip()
                if url and not any(ph in url for ph in LASTFM_PLACEHOLDERS):
                    try:
                        r = requests.get(url, timeout=15,
                                         headers={"User-Agent": MB_USER_AGENT})
                        if r.status_code == 200 and len(r.content) > 5000:
                            return r.content
                    except Exception:
                        pass
    return None


# ---------------------------------------------------------------------------
# Deezer artist image (free public API, no key required)
# ---------------------------------------------------------------------------

DEEZER_API_BASE = "https://api.deezer.com"

def deezer_fetch_artist_image(artist_name):
    """
    Search Deezer for the artist and return their photo as bytes.
    Prefers picture_xl (1000×1000) → picture_big (500×500) → picture_medium.
    Returns bytes or None.
    """
    try:
        r = requests.get(
            f"{DEEZER_API_BASE}/search/artist",
            params={"q": artist_name, "limit": 5},
            headers={"User-Agent": MB_USER_AGENT},
            timeout=10,
        )
        time.sleep(0.3)
        if r.status_code != 200:
            return None
        data = r.json()
    except Exception:
        return None

    artists = data.get("data", [])
    if not artists:
        return None

    # Pick the best name match (case-insensitive prefix)
    candidate = None
    artist_lower = artist_name.lower()
    for a in artists:
        if a.get("name", "").lower() == artist_lower:
            candidate = a
            break
    if not candidate:
        candidate = artists[0]  # take top result

    for size_key in ("picture_xl", "picture_big", "picture_medium"):
        url = candidate.get(size_key, "").strip()
        # Deezer returns a placeholder URL ending in /image when no photo exists
        if not url or url.endswith("/image") or "default" in url:
            continue
        try:
            img_r = requests.get(url, timeout=15, headers={"User-Agent": MB_USER_AGENT})
            if img_r.status_code == 200 and len(img_r.content) > 5000:
                return img_r.content
        except Exception:
            continue
    return None


# ---------------------------------------------------------------------------
# Directory classification
# ---------------------------------------------------------------------------

def classify_dirs(root):
    """
    Walk root and classify each directory as:
      'album'  — contains at least one audio file directly
      'artist' — children are all album dirs (no direct audio files)
      'skip'   — empty or unclassifiable

    Returns dict: path -> 'album' | 'artist' | 'skip'
    """
    result = {}

    def _walk(path):
        try:
            entries = list(os.scandir(path))
        except PermissionError:
            return
        subdirs = [e for e in entries if e.is_dir() and not e.name.startswith(".")]
        audio_files = [e for e in entries if e.is_file() and is_audio(Path(e.path))]

        if audio_files:
            result[path] = "album"
        else:
            # Check if any subdirs contain audio files
            child_has_audio = False
            for sd in subdirs:
                try:
                    sd_entries = list(os.scandir(sd.path))
                    if any(e.is_file() and is_audio(Path(e.path)) for e in sd_entries):
                        child_has_audio = True
                        break
                except PermissionError:
                    pass
            if child_has_audio:
                result[path] = "artist"
            else:
                result[path] = "skip"

        for sd in subdirs:
            _walk(sd.path)

    _walk(root)
    return result


# ---------------------------------------------------------------------------
# Album art processing
# ---------------------------------------------------------------------------

_THUMB_DISPLAY_SIZE = 40   # pixels — matches THUMB_SIZE in thumb_cache.c


def _apply_rounded_corners_to_file(path):
    """Re-open a saved JPEG, apply rounded corners, and overwrite it.

    Scales the corner radius proportionally from 6px at THUMB_DISPLAY_SIZE.
    Silently skips if Pillow is unavailable or the file can't be opened.
    """
    if not _HAVE_PIL:
        return
    try:
        img = _PILImage.open(str(path)).convert("RGB")
        w, h = img.size
        radius = max(6, int(6 * min(w, h) / _THUMB_DISPLAY_SIZE))
        img = apply_rounded_corners(img, radius=radius)
        img.save(str(path), "JPEG", quality=85, progressive=False, optimize=True)
    except Exception:
        pass


def process_album(directory, verbose, dry_run, force):
    """Extract or download cover art for an album directory."""
    cover_path = Path(directory) / "cover.jpg"
    backdrop_path = Path(directory) / ".cover_backdrop.jpg"
    menu_backdrop_path = Path(directory) / ".menu_backdrop.jpg"

    need_cover = not cover_path.exists() or force
    need_backdrop = _HAVE_PIL and (not backdrop_path.exists() or force)
    need_menu_backdrop = _HAVE_PIL and (not menu_backdrop_path.exists() or force)

    # If cover exists and only derived files are missing, regenerate them
    if not need_cover and (need_backdrop or need_menu_backdrop):
        if need_backdrop:
            if verbose or dry_run:
                action = "[dry-run]" if dry_run else "[save]"
                print(f"  {action} {backdrop_path} ← cover.jpg (backdrop only)")
            create_backdrop(cover_path, backdrop_path, dry_run)
        if need_menu_backdrop:
            if verbose or dry_run:
                action = "[dry-run]" if dry_run else "[save]"
                print(f"  {action} {menu_backdrop_path} ← cover.jpg (menu backdrop only)")
            create_menu_backdrop(cover_path, menu_backdrop_path, dry_run)
        return

    if not need_cover and not need_backdrop and not need_menu_backdrop:
        if verbose:
            print(f"  [skip] {directory} (cover.jpg + backdrops exist)")
        return

    # 1. Try embedded art
    audio = first_audio_file(directory)
    art_bytes = None
    source = None

    if audio:
        art_bytes = extract_embedded_art(audio)
        if art_bytes:
            source = "embedded tags"

    # 2. Try MusicBrainz Cover Art Archive
    if not art_bytes and audio:
        artist, album = read_tags(audio)
        if artist or album:
            art_bytes = mb_fetch_album_art(artist, album)
            if art_bytes:
                source = f"MusicBrainz (artist={artist!r} album={album!r})"

    if art_bytes:
        # Normalize to baseline JPEG ≤500px (clean art, no corners yet — backdrop needs it)
        art_bytes = normalize_jpeg(art_bytes)
        if verbose or dry_run:
            action = "[dry-run]" if dry_run else "[save]"
            print(f"  {action} {cover_path} ← {source}")
        if save_bytes(art_bytes, cover_path, dry_run):
            # Create blurred WPS backdrop from the clean cover
            if need_backdrop:
                create_backdrop(cover_path, backdrop_path, dry_run)
                if verbose:
                    action = "[dry-run]" if dry_run else "[save]"
                    print(f"  {action} {backdrop_path} ← backdrop composite")
            # Create split-screen root menu backdrop from the clean cover
            if need_menu_backdrop:
                create_menu_backdrop(cover_path, menu_backdrop_path, dry_run)
                if verbose:
                    action = "[dry-run]" if dry_run else "[save]"
                    print(f"  {action} {menu_backdrop_path} ← menu backdrop")
            # Now bake rounded corners into cover.jpg for list thumbnail display
            if not dry_run:
                _apply_rounded_corners_to_file(cover_path)
    else:
        if verbose:
            print(f"  [miss]  {directory} — no art found")


# ---------------------------------------------------------------------------
# Artist art processing
# ---------------------------------------------------------------------------

def process_artist(directory, verbose, dry_run, force, lastfm_key):
    """Download or copy artist image for an artist directory."""
    folder_path = Path(directory) / "folder.jpg"
    if folder_path.exists() and not force:
        if verbose:
            print(f"  [skip] {directory} (folder.jpg exists)")
        # Still generate folder_backdrop.jpg if missing
        if _HAVE_PIL:
            backdrop_path = Path(directory) / "folder_backdrop.jpg"
            if not backdrop_path.exists() or force:
                action = "[dry-run]" if dry_run else "[backdrop]"
                if verbose or dry_run:
                    print(f"  {action} {backdrop_path}")
                create_folder_backdrop(folder_path, backdrop_path, dry_run)
        return

    # Derive artist name from folder name or from child audio tags
    artist_name = Path(directory).name
    # Try to get a cleaner name from child album tags
    try:
        for entry in os.scandir(directory):
            if entry.is_dir():
                audio = first_audio_file(entry.path)
                if audio:
                    tag_artist, _ = read_tags(audio)
                    if tag_artist:
                        artist_name = tag_artist
                        break
    except OSError:
        pass

    art_bytes = None
    source = None

    # 1. Deezer (free public API, best coverage for artist photos)
    art_bytes = deezer_fetch_artist_image(artist_name)
    if art_bytes:
        source = f"Deezer (artist={artist_name!r})"

    # 2. MusicBrainz Wikimedia image
    if not art_bytes:
        art_bytes = mb_fetch_artist_image(artist_name)
        if art_bytes:
            source = f"MusicBrainz Wikimedia (artist={artist_name!r})"

    # 3. Last.fm (deprecated — artist images removed 2019, rarely works)
    if not art_bytes and lastfm_key:
        art_bytes = lastfm_fetch_artist_image(artist_name, lastfm_key)
        if art_bytes:
            source = f"Last.fm (artist={artist_name!r})"

    # 4. Copy first child album's cover.jpg
    if not art_bytes:
        try:
            for entry in sorted(os.scandir(directory), key=lambda e: e.name):
                if entry.is_dir():
                    child_cover = Path(entry.path) / "cover.jpg"
                    if child_cover.exists():
                        art_bytes = child_cover.read_bytes()
                        source = f"copied from {child_cover}"
                        break
        except OSError:
            pass

    if art_bytes:
        art_bytes = normalize_jpeg(art_bytes)
        if verbose or dry_run:
            action = "[dry-run]" if dry_run else "[save]"
            print(f"  {action} {folder_path} ← {source}")
        if save_bytes(art_bytes, folder_path, dry_run):
            # Bake rounded corners into folder.jpg for list thumbnail display
            if not dry_run:
                _apply_rounded_corners_to_file(folder_path)
    else:
        if verbose:
            print(f"  [miss]  {directory} — no artist image found")

    # Always generate folder_backdrop.jpg if folder.jpg exists (even if we just skipped above)
    if _HAVE_PIL:
        src = folder_path if folder_path.exists() else None
        if src:
            backdrop_path = Path(directory) / "folder_backdrop.jpg"
            if not backdrop_path.exists() or force:
                action = "[dry-run]" if dry_run else "[backdrop]"
                if verbose or dry_run:
                    print(f"  {action} {backdrop_path}")
                create_folder_backdrop(src, backdrop_path, dry_run)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("music_dir", help="Root of music library to process")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print actions without writing files")
    parser.add_argument("--force", action="store_true",
                        help="Overwrite existing cover.jpg / folder.jpg")
    parser.add_argument("--verbose", action="store_true",
                        help="Print progress for every directory")
    parser.add_argument("--lastfm-key", metavar="KEY",
                        default=os.environ.get("LASTFM_API_KEY", ""),
                        help="Last.fm API key (or set LASTFM_API_KEY env var)")
    parser.add_argument("--skip-artist", action="store_true",
                        help="Skip artist-level folder.jpg generation")
    parser.add_argument("--skip-album", action="store_true",
                        help="Skip album-level cover.jpg generation")
    args = parser.parse_args()

    root = Path(args.music_dir).expanduser().resolve()
    if not root.is_dir():
        sys.exit(f"Error: {root} is not a directory")

    print(f"Scanning {root} ...")
    dirs = classify_dirs(str(root))

    albums = [d for d, kind in dirs.items() if kind == "album"]
    artists = [d for d, kind in dirs.items() if kind == "artist"]

    print(f"Found {len(albums)} album dirs, {len(artists)} artist dirs")

    if not args.skip_album:
        print(f"\nProcessing album art ({len(albums)} dirs)...")
        for i, d in enumerate(sorted(albums), 1):
            if args.verbose:
                print(f"[{i}/{len(albums)}] {d}")
            process_album(d, args.verbose, args.dry_run, args.force)

    if not args.skip_artist:
        print(f"\nProcessing artist art ({len(artists)} dirs)...")
        for i, d in enumerate(sorted(artists), 1):
            if args.verbose:
                print(f"[{i}/{len(artists)}] {d}")
            process_artist(d, args.verbose, args.dry_run, args.force, args.lastfm_key)

    print("\nDone.")
    if args.dry_run:
        print("(dry-run: no files written)")


if __name__ == "__main__":
    main()
