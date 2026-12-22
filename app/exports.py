from __future__ import annotations

import io
import itertools
import json
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from xml.sax.saxutils import escape

from .transcript import Segment, Speaker, Transcript

FORMATS = {
    "txt": "text/plain; charset=utf-8",
    "srt": "application/x-subrip; charset=utf-8",
    "vtt": "text/vtt; charset=utf-8",
    "ass": "text/x-ssa; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "json": "application/json; charset=utf-8",
}

_ASS_PLAY_WIDTH = 1920
_ASS_PLAY_HEIGHT = 1080
_ASS_FONT_SIZE = 64
_ASS_OUTLINE = 3
_ASS_SHADOW = 1
_ASS_MARGIN_SIDE = 80
_ASS_MARGIN_BOTTOM = 60
_ASS_WIDE_WIDTHS = frozenset("WFA")
_ASS_COLUMNS_PER_EM = 2
_ASS_LINE_BREAK = "\\N"
_MD_SPECIAL = re.compile(r"[\\\[\]<>]")
_SRT_TAG = re.compile(r"<(?=\s*[/A-Za-z])")
_SRT_OVERRIDE = re.compile(r"\{(?=\\)")
_SRT_ARROW = "-->"
_NO_LINE_START = frozenset(",.;:!?)]}%、。，．；：！？）］｝」』】〕〉》…～")
_NO_LINE_END = frozenset("([{（［｛「『【〔〈《")
_PARAGRAPH_SECONDS = 120
_XML_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass(frozen=True)
class ExportContext:
    title: str
    font: str
    video_size: tuple[int, int] | None


def _timestamp(seconds: float, separator: str) -> str:
    millis = round(max(seconds, 0.0) * 1000)
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{millis:03d}"


def _ass_time(seconds: float) -> str:
    centis = round(max(seconds, 0.0) * 100)
    hours, centis = divmod(centis, 360_000)
    minutes, centis = divmod(centis, 6000)
    secs, centis = divmod(centis, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def _clock(seconds: float) -> str:
    return _timestamp(seconds, ",")[:8]


def _vtt_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _srt_escape(text: str) -> str:
    return _SRT_OVERRIDE.sub("｛", _SRT_TAG.sub("＜", text)).replace(_SRT_ARROW, "--＞")


def _ass_escape(text: str) -> str:
    return text.replace("\\", "＼").replace("{", "｛").replace("}", "｝")


def turns(transcript: Transcript) -> list[tuple[str | None, list[Segment]]]:
    return [
        (transcript.speaker_name(speaker), list(group))
        for speaker, group in itertools.groupby(transcript.segments, key=lambda s: s.speaker)
    ]


def paragraphs(transcript: Transcript) -> list[tuple[float, str | None, str]]:
    result = []
    for who, group in turns(transcript):
        start = group[0].start
        texts: list[str] = []
        for segment in group:
            if texts and segment.start - start >= _PARAGRAPH_SECONDS:
                result.append((start, who, " ".join(texts)))
                start, texts = segment.start, []
            texts.append(segment.text)
        result.append((start, who, " ".join(texts)))
    return result


def ass_canvas(video_size: tuple[int, int] | None) -> tuple[int, int]:
    if video_size is None:
        return _ASS_PLAY_WIDTH, _ASS_PLAY_HEIGHT
    width, height = video_size
    scale = min(_ASS_PLAY_WIDTH, _ASS_PLAY_HEIGHT) / min(width, height)
    return round(width * scale), round(height * scale)


def _ass_line_columns(canvas_width: int) -> int:
    return (canvas_width - 2 * _ASS_MARGIN_SIDE) * _ASS_COLUMNS_PER_EM // _ASS_FONT_SIZE


def text_columns(text: str) -> int:
    return sum(_ASS_COLUMNS_PER_EM if unicodedata.east_asian_width(ch) in _ASS_WIDE_WIDTHS else 1 for ch in text)


def _atoms(text: str, limit: int) -> list[tuple[bool, str]]:
    atoms: list[tuple[bool, str]] = []
    spaced = False
    for ch in text:
        if ch.isspace():
            spaced = True
            continue
        if atoms and not spaced:
            previous = atoms[-1][1]
            latin = text_columns(ch) == 1 and text_columns(previous[-1]) == 1
            if latin or ch in _NO_LINE_START or previous[-1] in _NO_LINE_END:
                atoms[-1] = (atoms[-1][0], previous + ch)
                continue
        atoms.append((spaced, ch))
        spaced = False
    result: list[tuple[bool, str]] = []
    for spaced, atom in atoms:
        if text_columns(atom) > limit:
            result.extend((spaced and i == 0, ch) for i, ch in enumerate(atom))
        else:
            result.append((spaced, atom))
    return result


def _fill(atoms: list[tuple[bool, str]], limit: int) -> list[str]:
    lines: list[str] = []
    line, width = "", 0
    for spaced, atom in atoms:
        piece = f" {atom}" if spaced and line else atom
        size = text_columns(piece)
        if line and width + size > limit:
            lines.append(line)
            line, width = atom, text_columns(atom)
        else:
            line, width = line + piece, width + size
    lines.append(line)
    return lines


def wrap_line(text: str, limit: int) -> list[str]:
    if text_columns(text) <= limit or text.isspace():
        return [text]
    atoms = _atoms(text, limit)
    count = len(_fill(atoms, limit))
    total = sum(text_columns(atom) for _, atom in atoms)
    widest = max(text_columns(atom) for _, atom in atoms)
    for target in range(max(-(-total // count), widest), limit):
        lines = _fill(atoms, target)
        if len(lines) == count:
            return lines
    return _fill(atoms, limit)


def _ass(transcript: Transcript, context: ExportContext) -> str:
    font = context.font.replace(",", " ")
    width, height = ass_canvas(context.video_size)
    limit = _ass_line_columns(width)
    head = [
        "[Script Info]",
        f"Title: {context.title.replace(chr(10), ' ')}",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Default,{font},{_ASS_FONT_SIZE},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,"
        f"{_ASS_OUTLINE},{_ASS_SHADOW},2,{_ASS_MARGIN_SIDE},{_ASS_MARGIN_SIDE},{_ASS_MARGIN_BOTTOM},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    name = transcript.speaker_name
    events = []
    for seg in transcript.segments:
        who = name(seg.speaker) if seg.speaker else None
        text = f"{who}：{seg.text}" if who else seg.text
        speaker = (who or "").replace(",", "，")
        lines = [line for part in text.split("\n") for line in wrap_line(_ass_escape(part), limit)]
        events.append(
            f"Dialogue: 0,{_ass_time(seg.start)},{_ass_time(seg.end)},Default,{speaker},0,0,0,,"
            f"{_ASS_LINE_BREAK.join(lines)}"
        )
    return "\n".join(head + events) + "\n"


def _md_text(text: str) -> str:
    return _MD_SPECIAL.sub(r"\\\g<0>", text)


def _md(transcript: Transcript, context: ExportContext) -> str:
    lines = [f"# {_md_text(context.title)}", "", f"- 長度：{_clock(transcript.audio_seconds)}"]
    if transcript.speakers:
        listed = "、".join(f"{_md_text(s.name)}（{_clock(s.seconds)}）" for s in transcript.speakers)
        lines.append(f"- 說話者：{listed}")
    lines.append("")
    for start, who, text in paragraphs(transcript):
        body = _md_text(text)
        lines.append(f"[{_clock(start)}] **{_md_text(who)}**：{body}" if who else f"[{_clock(start)}] {body}")
        lines.append("")
    return "\n".join(lines)


def _xml_text(text: str) -> str:
    return escape(_XML_INVALID.sub("", text))


def _docx_run(text: str, bold: bool = False, size: int | None = None, color: str | None = None) -> str:
    props = ("<w:b/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "")
    props += f'<w:sz w:val="{size}"/>' if size else ""
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{_xml_text(text)}</w:t></w:r>'


def _docx(transcript: Transcript, context: ExportContext) -> bytes:
    body = [f"<w:p>{_docx_run(context.title, bold=True, size=32)}</w:p>"]
    meta = f"長度 {_clock(transcript.audio_seconds)}"
    if transcript.speakers:
        meta += "　說話者 " + "、".join(s.name for s in transcript.speakers)
    body.append(f"<w:p>{_docx_run(meta, color='666666')}</w:p>")
    for start, who, text in paragraphs(transcript):
        runs = _docx_run(f"[{_clock(start)}] ", color="666666")
        if who:
            runs += _docx_run(f"{who}：", bold=True)
        body.append(f"<w:p>{runs}{_docx_run(text)}</w:p>")
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body)}</w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


def _json_speaker(speaker: Speaker) -> dict:
    matched = speaker.voice_id is not None and speaker.similarity is not None
    return {
        "id": speaker.id,
        "name": speaker.name,
        "seconds": speaker.seconds,
        "voice_match": matched,
        "similarity": speaker.similarity if matched else None,
    }


def render(transcript: Transcript, fmt: str, context: ExportContext) -> str | bytes:
    segments = transcript.segments
    name = transcript.speaker_name
    if fmt == "txt":
        if transcript.speakers:
            blocks = [f"{who}：" + "\n".join(s.text for s in group) for who, group in turns(transcript)]
            return "\n\n".join(blocks) + "\n"
        lines = [seg.text for seg in segments] or [transcript.text]
        return "\n".join(lines) + "\n"
    if fmt == "srt":
        blocks = [
            f"{i}\n{_timestamp(seg.start, ',')} --> {_timestamp(seg.end, ',')}\n"
            f"{f'{_srt_escape(name(seg.speaker))}：' if seg.speaker else ''}{_srt_escape(seg.text)}\n"
            for i, seg in enumerate(segments, start=1)
        ]
        return "\n".join(blocks)
    if fmt == "vtt":
        blocks = [
            f"{_timestamp(seg.start, '.')} --> {_timestamp(seg.end, '.')}\n"
            f"{f'<v {_vtt_escape(name(seg.speaker))}>' if seg.speaker else ''}{_vtt_escape(seg.text)}\n"
            for seg in segments
        ]
        return "WEBVTT\n\n" + "\n".join(blocks)
    if fmt == "ass":
        return _ass(transcript, context)
    if fmt == "md":
        return _md(transcript, context)
    if fmt == "docx":
        return _docx(transcript, context)
    if fmt == "json":
        payload = {
            "text": transcript.text,
            "segments": [
                {"start": seg.start, "end": seg.end, "text": seg.text}
                | ({"speaker": seg.speaker, "speaker_name": name(seg.speaker)} if seg.speaker else {})
                for seg in segments
            ],
            "audio_seconds": transcript.audio_seconds,
            "processing_seconds": transcript.processing_seconds,
        }
        if transcript.speakers is not None:
            payload["speakers"] = [_json_speaker(s) for s in transcript.speakers]
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    raise ValueError(f"不支援的格式：{fmt}")
