import argparse
import html as html_lib
import json
import math
import re
import struct
import subprocess
import sys
import textwrap
from datetime import datetime
from itertools import zip_longest
from pathlib import Path
from urllib.parse import urljoin

parser = argparse.ArgumentParser()
parser.add_argument("--root", required=True, type=Path)
parser.add_argument("--source", required=True, type=Path)
parser.add_argument("--base-url", required=True)
parser.add_argument("--home", required=True)
parser.add_argument("--watch", required=True)
args = parser.parse_args()

ATTR = re.compile(r'([\w-]+)="([^"]*)"')
CHAPTER = re.compile(
    r'<(button|a)\b([^>]*)><span class="chap__tc">([^<]*)</span><span class="chap__title">([^<]*)</span></\1>'
)
LENGTH_TEXT = re.compile(r'(<(\w+)\b[^>]*\bdata-film-length="(clock|timecode)"[^>]*>)(</\2>)')
LENGTH_LABEL = re.compile(r'<\w+\b[^>]*\bdata-film-length="label"[^>]*>')
COUNT_TEXT = re.compile(r"(<(\w+)\b[^>]*\bdata-film-chapters(?![=\w-])[^>]*>)(</\2>)")
COUNT_ATTR = re.compile(r'<\w+\b[^>]*\bdata-film-chapters="([\w-]+)"[^>]*>')
COUNT_TOKEN = "{chapters}"
ABSOLUTE = re.compile(r"<(?:link|meta)\b[^>]*\bdata-absolute\b[^>]*>")
LD_SLOT = '<script type="application/ld+json" data-film-ld></script>'


def fail(message):
    sys.exit(f"stamp_film: {message}")


def attrs(tag):
    return dict(ATTR.findall(tag))


def one(pattern, text, what):
    found = re.findall(pattern, text)
    if len(found) != 1:
        fail(f"{what}要剛好一個，找到 {len(found)} 個")
    return found[0]


def site_file(page, relative):
    path = (args.root / page).parent.joinpath(relative).resolve()
    if not path.is_relative_to(args.root.resolve()) or not path.is_file():
        fail(f"{page} 指向的 {relative} 不在 {args.root} 裡或不存在")
    return path


def mp4_boxes(data, start, end):
    while start + 8 <= end:
        size, kind = struct.unpack_from(">I4s", data, start)
        header = 8
        if size == 1:
            size = struct.unpack_from(">Q", data, start + 8)[0]
            header = 16
        elif size == 0:
            size = end - start
        if size < header:
            fail(f"MP4 的 {kind!r} 區塊大小不合理：{size}")
        yield kind, start + header, start + size
        start += size


def film_seconds(path):
    data = path.read_bytes()
    for kind, body, end in mp4_boxes(data, 0, len(data)):
        if kind != b"moov":
            continue
        for child, payload, _ in mp4_boxes(data, body, end):
            if child != b"mvhd":
                continue
            if data[payload] == 1:
                timescale, duration = struct.unpack_from(">IQ", data, payload + 20)
            else:
                timescale, duration = struct.unpack_from(">II", data, payload + 12)
            return duration / timescale
    fail(f"{path} 找不到 moov/mvhd，讀不到片長")


def clock(seconds):
    return f"{seconds // 60}:{seconds % 60:02d}"


def timecode(seconds):
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def spoken(seconds):
    minutes, rest = divmod(seconds, 60)
    return "".join([f"{minutes} 分" if minutes else "", " " if minutes and rest else "", f"{rest} 秒" if rest else ""])


def iso_duration(seconds):
    minutes, rest = divmod(seconds, 60)
    return f"PT{minutes}M{rest}S"


def offset(seconds):
    return math.ceil(seconds)


def chapters(page, text):
    found = CHAPTER.findall(text)
    seeks = text.count('class="chap__seek"')
    if not found or len(found) != seeks:
        fail(f"{page} 的章節格式不對：chap__seek 有 {seeks} 個，認得的有 {len(found)} 個")
    marks = []
    for _, tag, tc, title in found:
        a = attrs(tag)
        start, end = float(a["data-start"]), float(a["data-end"])
        if tc != clock(math.floor(start)):
            fail(
                f"{page} 的章節「{html_lib.unescape(title)}」標 {tc}，但 data-start 是 {a['data-start']}，應該標 {clock(math.floor(start))}"
            )
        marks.append({"start": start, "end": end, "title": html_lib.unescape(title), "href": a.get("href")})
    return marks


def strip(marks):
    return [(m["start"], m["end"], m["title"]) for m in marks]


def fill_length(page, text, seconds):
    text, filled = LENGTH_TEXT.subn(
        lambda m: m.group(1) + {"clock": clock, "timecode": timecode}[m.group(3)](seconds) + m.group(4), text
    )

    def label(m):
        tag = m.group(0)
        name = one(r'\baria-label="([^"]*)"', tag, f"{page} 的 {tag} 的 aria-label ")
        return tag.replace(f'aria-label="{name}"', f'aria-label="{name}，{spoken(seconds)}"')

    text, labelled = LENGTH_LABEL.subn(label, text)
    marked = text.count("data-film-length=")
    if not marked or filled + labelled != marked:
        fail(
            f"{page} 有 {marked} 個 data-film-length，填進片長 {filled + labelled} 個；文字要寫成空元素，format 只能是 clock、timecode、label"
        )
    return text, marked


def fill_count(page, text, count):
    text, filled = COUNT_TEXT.subn(lambda m: m.group(1) + str(count) + m.group(3), text)

    def attribute(m):
        tag, name = m.group(0), m.group(1)
        value = one(rf'\s{name}="([^"]*)"', tag, f"{page} 的 {tag} 的 {name} ")
        if value.count(COUNT_TOKEN) != 1:
            fail(f"{page} 的 {tag} 的 {name} 要剛好有一個 {COUNT_TOKEN}")
        return tag.replace(f'{name}="{value}"', f'{name}="{value.replace(COUNT_TOKEN, str(count))}"')

    text, attributed = COUNT_ATTR.subn(attribute, text)
    marked = text.count("data-film-chapters")
    if filled + attributed != marked:
        fail(
            f"{page} 有 {marked} 個 data-film-chapters，填進章節數 {filled + attributed} 個；"
            f'文字要寫成空元素，屬性要寫成 data-film-chapters="屬性名稱" 並在該屬性放一個 {COUNT_TOKEN}'
        )
    return text, marked


def git_date(*paths):
    out = subprocess.run(
        ["git", "log", "-1", "--format=%cI", "--", *map(str, paths)], capture_output=True, text=True, check=True
    ).stdout.strip()
    if not out:
        fail(f"git 裡找不到 {'、'.join(map(str, paths))} 的 commit")
    if datetime.fromisoformat(out).tzinfo is None:
        fail(f"git 給的日期沒有時區：{out}")
    return out


def source_of(path):
    return args.source / path.relative_to(args.root.resolve())


base = args.base_url.rstrip("/") + "/"
home_text = (args.root / args.home).read_text(encoding="utf-8")
watch_text = (args.root / args.watch).read_text(encoding="utf-8")
watch_url = urljoin(base, Path(args.watch).parent.as_posix() + "/")

video = attrs(one(r"<video\b[^>]*>", watch_text, f"{args.watch} 的 <video>"))
mp4 = site_file(args.watch, video["src"])
poster = site_file(args.watch, video["poster"])
home_mp4 = one(r'\bdata-film-video\b[^>]*>\s*<source\b[^>]*\bsrc="([^"]+)"', home_text, f"{args.home} 的影片來源")
home_poster = one(r'\bdata-film-play\b[^>]*>\s*<img\b[^>]*?\bsrc="([^"]+)"', home_text, f"{args.home} 的影片封面")
if site_file(args.home, home_mp4) != mp4:
    fail(f"{args.home} 與 {args.watch} 的影片檔不同")
if site_file(args.home, home_poster) != poster:
    fail(f"{args.home} 與 {args.watch} 的影片封面不同")

home_marks = chapters(args.home, home_text)
watch_marks = chapters(args.watch, watch_text)
if strip(home_marks) != strip(watch_marks):
    diff = [f"{h} ≠ {w}" for h, w in zip_longest(strip(home_marks), strip(watch_marks)) if h != w]
    fail(f"{args.home} 與 {args.watch} 的章節不一致（{len(home_marks)} 對 {len(watch_marks)} 個）：{'；'.join(diff)}")

exact = film_seconds(mp4)
length = round(exact)
starts = [offset(m["start"]) for m in watch_marks]
for m, prev in zip(watch_marks, [None, *watch_marks[:-1]], strict=True):
    if not m["start"] < m["end"] <= exact or (prev and m["start"] < prev["end"]):
        fail(f"章節「{m['title']}」的 {m['start']}–{m['end']} 秒和前一段重疊、倒過來或超出片長 {exact:.3f} 秒")
if len(set(starts)) != len(starts):
    fail(f"章節起點取整數秒後有重複：{starts}")
for m, start in zip(watch_marks, starts, strict=True):
    if m["href"] != f"?t={start}":
        fail(f"{args.watch} 的章節「{m['title']}」連到 {m['href']}，應該是 ?t={start}")

home_text, home_slots = fill_length(args.home, home_text, length)
watch_text, watch_slots = fill_length(args.watch, watch_text, length)
home_text, home_counts = fill_count(args.home, home_text, len(watch_marks))
watch_text, watch_counts = fill_count(args.watch, watch_text, len(watch_marks))

watch_text, absolute = ABSOLUTE.subn(
    lambda tag: re.sub(
        r'\b(href|content)="([^"]*)"',
        lambda a: f'{a.group(1)}="{urljoin(watch_url, a.group(2))}"',
        tag.group(0),
        count=1,
    ),
    watch_text,
)
if not absolute:
    fail(f"{args.watch} 沒有標 data-absolute 的網址")

if watch_text.count(LD_SLOT) != 1:
    fail(f"{args.watch} 要剛好有一個 {LD_SLOT}")
data = {
    "@context": "https://schema.org",
    "@type": "VideoObject",
    "name": html_lib.unescape(one(r"<title>([^<]+)</title>", watch_text, f"{args.watch} 的 <title>")),
    "description": html_lib.unescape(
        one(r'<meta name="description" content="([^"]+)">', watch_text, f"{args.watch} 的 meta description")
    ),
    "inLanguage": one(r'<html lang="([^"]+)"', watch_text, f"{args.watch} 的 <html lang>"),
    "thumbnailUrl": urljoin(watch_url, video["poster"]),
    "contentUrl": urljoin(watch_url, video["src"]),
    "uploadDate": git_date(source_of(mp4)),
    "duration": iso_duration(length),
    "hasPart": [
        {
            "@type": "Clip",
            "name": m["title"],
            "startOffset": start,
            "endOffset": offset(m["end"]),
            "url": f"{watch_url}?t={start}",
        }
        for m, start in zip(watch_marks, starts, strict=True)
    ],
}
payload = textwrap.indent(json.dumps(data, ensure_ascii=False, indent=2).replace("</", "<\\/"), "    ")
watch_text = watch_text.replace(LD_SLOT, f'<script type="application/ld+json">\n{payload}\n  </script>')

(args.root / args.home).write_text(home_text, encoding="utf-8", newline="")
(args.root / args.watch).write_text(watch_text, encoding="utf-8", newline="")
print(f"url={watch_url}")
print(f"lastmod={git_date(source_of(mp4), source_of(poster), args.source / args.watch)}")
print(
    f"{args.watch}: 片長 {exact:.3f} 秒記為 {clock(length)}，{len(starts)} 個章節兩頁一致，"
    f"片長填進 {args.home} {home_slots} 處、{args.watch} {watch_slots} 處，"
    f"章節數填進 {args.home} {home_counts} 處、{args.watch} {watch_counts} 處，{absolute} 個網址以 {watch_url} 為基準",
    file=sys.stderr,
)
