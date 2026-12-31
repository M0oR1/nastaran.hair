"""Portfolio uploads, previews, pagination and editing for the salon."""

import json
import re
import secrets
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from flask import abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

register_heif_opener(thumbnails=False)

MIB = 1024 * 1024
IMAGE_LIMIT = 12 * MIB
VIDEO_LIMIT = 100 * MIB
GALLERY_PAGE = 6
ADMIN_PAGE = 12
OWN_FILE = re.compile(r"uploads/gallery/[a-f0-9]{32}(?:-small)?\.(webp|mp4)")


class MediaError(Exception):
    """A message safe to display alongside the selected file."""


def image_files(source, stage, key):
    with Image.open(source, formats=("JPEG", "PNG", "WEBP", "HEIF")) as img:
        if img.width * img.height > 50_000_000:
            raise MediaError("ابعاد عکس بیش از ۵۰ مگاپیکسل است.")
        img.thumbnail((1800, 1800))
        photo = ImageOps.exif_transpose(img).convert("RGB")
        photo.save(stage / f"{key}.webp", quality=88)
        photo.thumbnail((600, 600))
        photo.save(stage / f"{key}-small.webp", quality=80)
    return {"image": f"uploads/gallery/{key}.webp", "thumb": f"uploads/gallery/{key}-small.webp"}


def video_files(source, stage, key, container):
    # Restrict demuxing to local camera files. Convert phone codecs and rotation
    # to an inline-friendly MP4 with its index at the beginning for fast seeking.
    base = [get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-protocol_whitelist", "file",
            "-f", container, "-threads", "2", "-i", str(source), "-map", "0:V:0"]
    poster = stage / f"{key}.webp"
    preview = subprocess.run(
        base + ["-frames:v", "1", "-vf", "scale=640:640:force_original_aspect_ratio=decrease",
                "-quality", "82", str(poster)],
        capture_output=True, timeout=25, check=True,
    )
    duration = re.search(rb"Duration: (\d+):(\d+):(\d+)\.(\d+)", preview.stderr)
    if duration:
        hours, minutes, seconds, fraction = map(int, duration.groups())
        length = hours * 3600 + minutes * 60 + seconds
        if length > 300 or (length == 300 and fraction):
            raise MediaError("مدت ویدیو باید حداکثر ۵ دقیقه باشد.")
    video = stage / f"{key}.mp4"
    scale = ("scale='min(iw,1280)':'min(ih,1280)':force_original_aspect_ratio=decrease:"
             "force_divisible_by=2,setsar=1,format=yuv420p")
    converted = subprocess.run(
        base + ["-map", "0:a:0?", "-map_metadata", "-1", "-map_chapters", "-1",
                "-vf", scale, "-c:v", "libx264", "-threads", "2", "-crf", "23",
                "-preset", "veryfast", "-fpsmax", "30", "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart", "-fs", str(VIDEO_LIMIT + MIB), "-t", "301",
                "-progress", "pipe:1", "-nostats", "-loglevel", "error", str(video)],
        capture_output=True, timeout=240, check=True,
    )
    timestamps = re.findall(rb"out_time_us=(\d+)", converted.stdout)
    if timestamps and int(timestamps[-1]) > 300_100_000:
        raise MediaError("مدت ویدیو باید حداکثر ۵ دقیقه باشد.")
    if not poster.exists() or not video.exists() or not timestamps:
        raise MediaError("ویدیو قابل خواندن نیست.")
    if video.stat().st_size > VIDEO_LIMIT:
        raise MediaError("حجم ویدیو پس از تبدیل بیش از ۱۰۰ مگابایت است.")
    return {"image": f"uploads/gallery/{poster.name}", "video": f"uploads/gallery/{video.name}"}



def process_file(file, stage):
    size = file.stream.seek(0, 2)
    file.stream.seek(0)
    if not size or size > VIDEO_LIMIT:
        raise MediaError("فایل خالی یا بزرگ‌تر از ۱۰۰ مگابایت است.")
    key = secrets.token_hex(16)
    header = file.stream.read(32)
    file.stream.seek(0)
    brands = {header[8:12]}
    brands.update(header[offset:offset + 4] for offset in range(16, len(header), 4))
    is_heif = (header[4:8] == b"ftyp" and b"avif" not in brands and
               bool(brands & {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"}))
    suffix = Path(file.filename or "").suffix.lower()
    raw_hevc = suffix in {".hevc", ".h265"} or file.mimetype in {
        "video/hevc", "video/h265", "application/x-hevc"
    }
    is_webm = header.startswith(bytes((0x1a, 0x45, 0xdf, 0xa3)))
    if not is_heif and (header[4:8] == b"ftyp" or is_webm or raw_hevc):
        source = stage / "source"
        file.save(source)
        try:
            container = "mov" if header[4:8] == b"ftyp" else "matroska" if is_webm else "hevc"
            return video_files(source, stage, key, container)
        except subprocess.TimeoutExpired as exc:
            raise MediaError("پردازش طولانی شد. ویدیوی کوتاه‌تری انتخاب کنید.") from exc
        except subprocess.CalledProcessError as exc:
            raise MediaError("ویدیو قابل پخش نیست. فایل MP4، MOV، WebM یا HEVC/H.265 دیگری انتخاب کنید.") from exc
        finally:
            source.unlink(missing_ok=True)
    if size > IMAGE_LIMIT:
        raise MediaError("حداکثر حجم عکس ۱۲ مگابایت است.")
    try:
        return image_files(file.stream, stage, key)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError) as exc:
        raise MediaError("عکس معتبر با فرمت JPG، PNG، WebP یا HEIF/HEIC انتخاب کنید.") from exc


def file_names(row):
    return {row[k] for k in ("image", "thumb", "video") if row.get(k)}


def media_overview(uploads):
    photos = g.site["photos"]
    count = len(photos)
    pages = max(1, (count + ADMIN_PAGE - 1) // ADMIN_PAGE)
    page = min(pages, max(1, request.args.get("page", 1, type=int)))
    offset = (page - 1) * ADMIN_PAGE
    videos = sum(bool(row.get("video")) for row in photos)
    size = 0
    paths = {path for row in photos for path in file_names(row)}
    for path in paths:
        try:
            size += (uploads.parent / path).stat().st_size
        except OSError:
            continue
    return dict(total=count, pictures=count - videos, videos=videos, mib=round(size / MIB, 1),
                page=page, pages=pages, offset=offset, items=photos[offset:offset + ADMIN_PAGE])


def save_media(uploads, stage, new_file):
    # Reacquire the lock after encoding. A stale form must not reorder or
    # remove a different photo, even when two phones are editing at once.
    g.db.execute("BEGIN IMMEDIATE")
    body, version = g.db.execute("SELECT body,version FROM site WHERE id=1").fetchone()
    if request.form.get("version", type=int) != version:
        raise MediaError("گالری تغییر کرده است. صفحه را تازه کنید و دوباره امتحان کنید.")
    site = json.loads(body)
    rows = site["photos"]
    form = request.form
    action = form.get("action")
    previous = {}
    if action == "add":
        position = 1
        if not new_file:
            raise MediaError("برای افزودن، یک فایل انتخاب کنید.")
    else:
        index = form.get("index", type=int)
        if index is None or not 0 <= index < len(rows):
            raise MediaError("نمونه‌کار پیدا نشد.")
        previous = rows.pop(index)
        position = form.get("position", type=int)

    if action != "remove":
        if position is None or not 1 <= position <= len(rows) + 1:
            raise MediaError("جایگاه نمایش معتبر نیست.")
        caption = form.get("caption", "").strip()
        if len(caption) > 160:
            raise MediaError("عنوان را به ۱۶۰ نویسه محدود کنید.")
        rows.insert(position - 1, {**(new_file or previous), "caption": caption})

    encoded = json.dumps(site, ensure_ascii=False)
    moved = []
    try:
        for path in file_names(new_file):
            target = uploads / "gallery" / Path(path).name
            target.parent.mkdir(exist_ok=True)
            moved.append(target)
            shutil.move(stage / target.name, target)
        g.db.execute("UPDATE site SET body=?, version=version+1 WHERE id=1", (encoded,))
        g.db.commit()
    except Exception:
        g.db.rollback()
        for target in moved:
            target.unlink(missing_ok=True)
        raise
    for old in file_names(previous):
        if OWN_FILE.fullmatch(old) and old not in encoded:
            try:
                (uploads / "gallery" / Path(old).name).unlink(missing_ok=True)
            except OSError:
                # A browser may still be streaming a removed video on Windows.
                pass
    return version + 1


def media_result(message, error=False, version=None):
    if request.accept_mimetypes.best == "application/json":
        return jsonify(message=message, version=version), 400 if error else 200
    flash(message)
    page = max(1, request.args.get("page", 1, type=int))
    return redirect(url_for("admin", section="media", page=page))


def register_media(app, uploads):
    @app.before_request
    def media_limits():
        if request.endpoint == "manage_media":
            if not session.get("admin"):
                abort(403)
            request.max_content_length = VIDEO_LIMIT + MIB
            if request.content_length and request.content_length > request.max_content_length:
                return media_result("حداکثر حجم ویدیو ۱۰۰ مگابایت است.", error=True)

    @app.template_global()
    def media_library():
        return media_overview(uploads)

    app.jinja_env.globals["gallery_page_size"] = GALLERY_PAGE

    @app.get("/gallery/page")
    def gallery_page():
        offset = max(0, request.args.get("offset", 0, type=int))
        if request.args.get("version", type=int) != g.version:
            abort(409)
        return render_template("gallery.html", fragment=True,
                               rows=g.site["photos"][offset:offset + GALLERY_PAGE])

    @app.post("/admin/media")
    def manage_media():
        if request.form.get("action") not in {"add", "edit", "remove"}:
            abort(400)
        g.db.commit()
        try:
            with TemporaryDirectory() as directory:
                stage = Path(directory)
                file = request.files.get("media")
                new_file = {}
                if file and request.form["action"] != "remove":
                    if min(shutil.disk_usage(path).free for path in (stage, uploads)) < 350 * MIB:
                        raise MediaError("فضای ذخیره‌سازی کم است. ابتدا مقداری فضا آزاد کنید.")
                    new_file = process_file(file, stage)
                version = save_media(uploads, stage, new_file)
        except MediaError as exc:
            return media_result(str(exc), error=True)
        except OSError:
            return media_result("ذخیره فایل انجام نشد. فضای آزاد را بررسی کنید.", error=True)
        return media_result("گالری به‌روز شد.", version=version)
