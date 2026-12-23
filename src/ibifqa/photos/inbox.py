"""Reading photos from the inbox folder (COL-04, COL-10, COL-14).

Files are only read: never renamed, changed, or removed. A photo's location, if
it has one, is not returned; only the fact that there is one.
"""

from __future__ import annotations

import hashlib
import io
import warnings
from collections.abc import Collection, Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from PIL import ExifTags, Image, ImageOps, UnidentifiedImageError

from ibifqa.photos.engraving import read_text

FORMATS = frozenset({"JPEG", "MPO", "PNG", "TIFF"})
"""Accepted formats, recognised by content. MPO is a JPEG with extra pictures, as some
phones write. Of a TIFF with several pages, the first is used."""

PHOTO_MODES = frozenset({"1", "L", "LA", "P", "RGB", "RGBA", "CMYK", "YCbCr"})

REDUCED_LONG_SIDE = 2000
"""Below this many pixels on the long side, a photo was probably reduced on its way (COL-14)."""

PREVIEW_LONG_SIDE = 1600

SKIP_SUFFIXES = frozenset({".tmp", ".part", ".partial", ".crdownload", ".ini", ".db"})
_HEIF_BRANDS = frozenset({b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1"})

NO_TIME = "no time taken in the photo"
REDUCED = "the photo looks reduced in size; send it at full size"
DUPLICATE = "the same photo is already filed or in the inbox"


class PhotoError(ValueError):
    """The file cannot be used as a photo; the message says why."""


@dataclass(frozen=True)
class Photo:
    """What was read from one file."""

    path: Path
    sha256: str
    format: str
    width: int
    height: int
    taken: datetime | None
    """Local time on the phone when the picture was taken."""
    has_location: bool
    warnings: tuple[str, ...]
    texts: tuple[str, ...] = ()
    """Lines of text in the picture; see :func:`with_text`."""

    @property
    def name(self) -> str:
        """File name as received."""
        return self.path.name


@dataclass(frozen=True)
class Unreadable:
    """A file in the inbox that is not a usable photo."""

    path: Path
    reason: str


def _is_heif(data: bytes) -> bool:
    return data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS


def _open(data: bytes) -> Image.Image:
    if _is_heif(data):
        raise PhotoError("HEIC photo: export it as PNG or TIFF")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
            if image.format not in FORMATS:
                raise PhotoError(f"{image.format} is not a photo format the hub accepts")
            if image.mode not in PHOTO_MODES:
                raise PhotoError(f"not a phone photo ({image.mode} pixels, as microscopes write)")
            image.load()
    except (Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise PhotoError("the picture has too many pixels") from None
    except UnidentifiedImageError:
        raise PhotoError("not a picture") from None
    except (OSError, SyntaxError, ValueError) as exc:
        if isinstance(exc, PhotoError):
            raise
        raise PhotoError(f"damaged or incomplete picture ({exc})") from None
    return image


def _taken(image: Image.Image) -> datetime | None:
    exif = image.getexif()
    details = exif.get_ifd(ExifTags.IFD.Exif)
    for value in (
        details.get(ExifTags.Base.DateTimeOriginal),
        details.get(ExifTags.Base.DateTimeDigitized),
    ):
        try:
            return datetime.strptime(str(value).strip("\0 "), "%Y:%m:%d %H:%M:%S")
        except ValueError:
            continue
    return None


def read_photo(path: Path, known: Collection[str] = ()) -> Photo:
    """Read one file.

    Parameters
    ----------
    path
        File in the inbox, under any name.
    known
        SHA-256 of photos already filed or read, to find duplicates.

    Raises
    ------
    PhotoError
        If the file is not a usable photo.
    """
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise PhotoError(f"cannot be read ({exc.strerror or exc})") from None
    digest = hashlib.sha256(data).hexdigest()
    image = _open(data)
    kind = "JPEG" if image.format == "MPO" else str(image.format)
    taken = _taken(image)
    has_location = bool(image.getexif().get_ifd(ExifTags.IFD.GPSInfo))
    upright = ImageOps.exif_transpose(image)
    notes = []
    if digest in known:
        notes.append(DUPLICATE)
    if taken is None:
        notes.append(NO_TIME)
    if max(upright.size) < REDUCED_LONG_SIDE:
        notes.append(REDUCED)
    return Photo(
        path,
        digest,
        kind,
        *upright.size,
        taken,
        has_location,
        tuple(notes),
    )


def with_text(photo: Photo) -> Photo:
    """Return the photo with the text in its picture, which takes a second or two."""
    try:
        data = photo.path.read_bytes()
    except OSError as exc:
        raise PhotoError(f"cannot be read ({exc.strerror or exc})") from None
    return replace(photo, texts=read_text(ImageOps.exif_transpose(_open(data))))


def preview(data: bytes) -> bytes:
    """Return a photo as an upright JPEG that every browser shows, also of a TIFF."""
    upright = ImageOps.exif_transpose(_open(data))
    profile = upright.info.get("icc_profile") if upright.mode == "RGB" else None
    small = upright.convert("RGB")
    small.thumbnail((PREVIEW_LONG_SIDE, PREVIEW_LONG_SIDE))
    out = io.BytesIO()
    small.save(out, "JPEG", quality=88, icc_profile=profile)
    return out.getvalue()


def scan(folder: Path, filed: Collection[str] = ()) -> Iterator[Photo | Unreadable]:
    """Read every file in the inbox, in name order; a bad file does not stop the rest."""
    seen = set(filed)
    for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if (
            not path.is_file()
            or path.name.startswith((".", "~$"))
            or path.suffix.lower() in SKIP_SUFFIXES
        ):
            continue
        try:
            photo = with_text(read_photo(path, seen))
        except PhotoError as exc:
            yield Unreadable(path, str(exc))
            continue
        seen.add(photo.sha256)
        yield photo
