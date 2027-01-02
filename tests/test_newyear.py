import json
import re
import shutil
import subprocess
from datetime import date, timedelta

import pytest

from app.main import STATIC_DIR, public_paths

FIRST = date(2027, 1, 1)
LAST = date(2027, 2, 20)
ROWS = 24
DIGITS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
FILES = sorted(STATIC_DIR.glob("newyear-2027*"))
SCRIPTS = [path for path in FILES if path.suffix == ".js"]
SOUNDS = [path for path in FILES if path.suffix == ".mp3"]
RUNTIME = shutil.which("node") or shutil.which("bun")


def _text(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


def _charts() -> dict[str, str]:
    return dict(re.findall(r'^  (\S+): "([^"]+)",$', _text("newyear-2027-charts.js"), re.MULTILINE))


def _run(script: str, tmp_path, name: str = "days") -> object:
    shutil.copyfile(STATIC_DIR / f"newyear-2027-{name}.js", tmp_path / f"{name}.mjs")
    runner = tmp_path / "run.mjs"
    runner.write_text(f'import * as {name} from "./{name}.mjs";\n{script}\n', encoding="utf-8")
    done = subprocess.run([RUNTIME, str(runner)], capture_output=True, encoding="utf-8", check=True, timeout=60)
    return json.loads(done.stdout)


def test_files_load_before_login_and_stay_on_this_server():
    assert len(FILES) == 15
    paths = public_paths(STATIC_DIR)
    for path in FILES:
        assert f"/{path.name}" in paths
        if path in SOUNDS:
            continue
        outside = set(re.findall(r"https?://[^\s\"'`)]+", path.read_text(encoding="utf-8")))
        assert outside <= {"http://www.w3.org/2000/svg"}, path.name
    for name in re.findall(
        r'(?:from |SCENE = |STYLES = |MARK_2027 = )"(?:\./)?([^"]+)"',
        "".join(_text(path.name) for path in SCRIPTS),
    ):
        assert (STATIC_DIR / name).is_file(), name


def test_page_still_has_what_the_scene_reads():
    page = _text("index.html")
    app = _text("app.js")
    assert page.count('<script type="module" src="newyear-2027.js"></script>') == 1
    assert '<p class="grid-empty" id="grid-empty">沒有字幕</p>' in page
    assert '? "辨識中…" : ""' in app
    assert 'job: "breeze-asr:job"' in app
    assert '$("eta").style.transform = `scaleX(' in app
    assert 'setStatus(opened ? "已開啟" : "完成"' in app
    assert '$("record-btn").disabled = true' in app
    assert '$("record-btn").setAttribute("aria-pressed", "true")' in app
    assert 'document.body.classList.add("locked")' in app
    assert page.count('src="mark.svg"') == 2
    for name in (
        "eta",
        "eta-wrap",
        "announcer",
        "status-detail",
        "status-line",
        "record-btn",
        "media",
        "version-btn",
        "about-dialog",
        "login-dialog",
        "login-secret",
        "segments",
    ):
        assert f'id="{name}"' in page
    assert 'class="about-cat"' in page


def test_every_chart_matches_its_text():
    charts = _charts()
    assert charts
    for text, stitches in charts.items():
        assert len(stitches) == len(text) * ROWS * 4, text
        assert set(stitches) <= DIGITS, text
    used = set(re.findall(r'\["([^"]+)"(?:, "nan-Hant")?\]', _text("newyear-2027-days.js")))
    used |= set(re.findall(r'\[\d{8}, "([^"]+)"', _text("newyear-2027-days.js")))
    used |= set(re.findall(r'\[\d+, "([^"]+)"\]', _text("newyear-2027-scene.js")))
    verses = re.search(r"VERSES = \[(.+?)\]", _text("newyear-2027-door.js"))
    used |= set(re.findall(r'"([^"]+)"', verses[1]))
    assert used == set(charts)


@pytest.mark.skipif(RUNTIME is None, reason="這台電腦沒有 Node.js 或 Bun")
def test_season_starts_and_ends_on_the_local_date(tmp_path):
    script = """
const at = (...parts) => days.inSeason(days.dayOf(new Date(...parts)));
console.log(JSON.stringify([
  at(2026, 11, 31, 23, 59, 59), at(2027, 0, 1), at(2027, 1, 20, 23, 59, 59), at(2027, 1, 21),
  at(2026, 1, 1), at(2028, 0, 15), at(2037, 0, 15),
]));
"""
    assert _run(script, tmp_path) == [False, True, True, False, False, False, False]


@pytest.mark.skipif(RUNTIME is None, reason="這台電腦沒有 Node.js 或 Bun")
def test_every_day_has_its_own_phrase(tmp_path):
    days = [FIRST + timedelta(days=n) for n in range((LAST - FIRST).days + 1)]
    numbers = [int(day.strftime("%Y%m%d")) for day in days]
    pools = _run(f"console.log(JSON.stringify({json.dumps(numbers)}.map(days.phrasesOn)));", tmp_path)
    charts = _charts()
    for pool in pools:
        texts = [phrase["text"] for phrase in pool]
        assert len(texts) == len(set(texts)) >= 5
        assert set(texts) <= set(charts)
        assert {phrase["lang"] for phrase in pool} <= {"zh-Hant-TW", "nan-Hant"}
    first = {day: pool[0]["text"] for day, pool in zip(days, pools, strict=True)}
    assert first[date(2027, 1, 1)] == first[date(2027, 1, 10)] == "新年快樂"
    assert first[date(2027, 2, 4)] == "欲過年矣"
    assert first[date(2027, 2, 5)] == "二九暝圍爐"
    assert first[date(2027, 2, 6)] == "初一早"
    assert first[date(2027, 2, 11)] == "開工大吉"
    assert first[date(2027, 2, 20)] == "十五上元暝"


@pytest.mark.skipif(RUNTIME is None, reason="這台電腦沒有 Node.js 或 Bun")
def test_midnight_is_counted_from_the_local_clock(tmp_path):
    script = """
console.log(JSON.stringify([
  days.msUntilTomorrow(new Date(2026, 11, 31, 23, 59, 30)),
  days.msUntilTomorrow(new Date(2027, 1, 20, 0, 0, 0)),
]));
"""
    assert _run(script, tmp_path) == [30_000, 86_400_000]


def test_sound_files_match_the_script():
    listed = set(re.findall(r'"(newyear-2027-[a-z]+\.mp3)"', _text("newyear-2027-sound.js")))
    assert listed == {path.name for path in SOUNDS}
    assert sum(path.stat().st_size for path in SOUNDS) < 200_000
    others = "".join(_text(path.name) for path in SCRIPTS if path.name != "newyear-2027-sound.js")
    assert not re.search(r"newyear-2027-[a-z]+\.mp3", others + _text("index.html") + _text("newyear-2027.css"))


@pytest.mark.skipif(RUNTIME is None, reason="這台電腦沒有 Node.js 或 Bun")
def test_every_scarf_has_one_note_for_each_character(tmp_path):
    lengths = sorted({len(text) for text in _charts()})
    script = f"""
const all = {lengths}.map((count) => [0, 1, 2, 3].map((turn) => sound.tuneFor(count, turn)));
console.log(JSON.stringify(all));
"""
    for length, tunes in zip(lengths, _run(script, tmp_path, "sound"), strict=True):
        assert [len(tune) for tune in tunes] == [length] * 4
        assert {note for tune in tunes for note in tune} <= set(range(7))
        if length <= 5:
            assert len({tuple(tune) for tune in tunes}) == 4


SOUND_STAGE = """
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const starts = [];
const stops = [];
const fetched = [];
const store = new Map();
const observers = [];
let contexts = 0;
const media = { paused: true };
const recorder = { disabled: false, pressed: "false", getAttribute: () => recorder.pressed };
const locked = { on: false };
class Node {
  constructor(ctx, options) { Object.assign(this, options); this.listeners = []; this.gain = { cancelScheduledValues() {}, setTargetAtTime() {} }; }
  connect(to) { return to; }
  disconnect() {}
  addEventListener(type, listener) { this.listeners.push(listener); }
  start() { starts.push(this.buffer.file); }
  stop() { stops.push(this.buffer.file); for (const listener of this.listeners) listener(); }
}
const page = Object.assign(new EventTarget(), {
  hidden: false,
  body: { classList: { contains: () => locked.on } },
  getElementById: () => recorder,
  querySelectorAll: () => [media],
});
const put = (name, value) => Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
put("document", page);
put("window", new EventTarget());
put("navigator", { userActivation: { hasBeenActive: true } });
put("localStorage", { getItem: (key) => store.get(key) ?? null, setItem: (key, value) => store.set(key, value), removeItem: (key) => store.delete(key) });
put("MutationObserver", class { constructor(callback) { observers.push(callback); } observe() {} disconnect() {} });
put("AudioBufferSourceNode", Node);
put("GainNode", Node);
put("AudioContext", class { constructor() { contexts += 1; this.state = "running"; this.currentTime = 0; } resume() { return Promise.resolve(); } suspend() { return Promise.resolve(); } close() { return Promise.resolve(); } });
put("OfflineAudioContext", class { decodeAudioData(file) { return Promise.resolve({ file, sampleRate: 48000, duration: 1, getChannelData: () => [1] }); } });
put("fetch", (file) => { fetched.push(file); return Promise.resolve({ ok: true, arrayBuffer: () => Promise.resolve(file.slice(13, -4)) }); });
const played = async (action) => { starts.length = 0; await action(); await wait(20); return [...starts]; };
const changed = () => { for (const callback of observers) callback(); };
const result = {};
const player = sound.createSound(() => {});
"""


@pytest.mark.skipif(RUNTIME is None, reason="這台電腦沒有 Node.js 或 Bun")
def test_sound_stays_off_until_it_is_chosen(tmp_path):
    script = """
result.off = await played(async () => { await player.meow(); await player.done("a"); await player.sing([1], [0]); });
result.before = [player.on, fetched.length, contexts];
result.chosen = await played(() => player.choose(true));
result.after = [player.on, fetched.length, store.get("listenmiao:newyear-2027-sound")];
player.choose(false);
result.again = await played(async () => { await player.meow(); await player.done("b"); });
result.stored = store.size;
console.log(JSON.stringify(result));
process.exit(0);
"""
    result = _run(SOUND_STAGE + script, tmp_path, "sound")
    assert result["off"] == result["again"] == []
    assert result["before"] == [False, 0, 0]
    assert result["chosen"] == ["notes"] * 3
    assert result["after"] == [True, 5, "on"]
    assert result["stored"] == 0


@pytest.mark.skipif(RUNTIME is None, reason="這台電腦沒有 Node.js 或 Bun")
def test_sound_is_silent_while_audio_plays_or_records(tmp_path):
    script = """
player.choose(true);
await wait(20);
const every = async () => { await player.meow(); await player.roll(); await player.thud(1); await player.sing([1], [0]); await player.done(String(Math.random())); };
result.normal = await played(every);
media.paused = false;
stops.length = 0;
page.dispatchEvent(new Event("play"));
result.stopped = stops.length;
result.playing = await played(every);
media.paused = true;
page.dispatchEvent(new Event("pause"));
result.later = await played(() => wait(300));
recorder.disabled = true;
changed();
result.asking = await played(every);
recorder.disabled = false;
recorder.pressed = "true";
changed();
result.recording = await played(every);
recorder.pressed = "false";
changed();
locked.on = true;
result.login = await played(every);
locked.on = false;
const other = new BroadcastChannel("listenmiao:newyear-2027");
other.onmessage = ({ data }) => { if (data.ask) other.postMessage({ id: 0.5, busy: true }); };
other.postMessage({ id: 0.5, busy: true });
await wait(50);
result.elsewhere = await played(every);
other.onmessage = ({ data }) => { if (data.ask) setTimeout(() => other.postMessage({ id: 0.5, busy: true }), 700); };
result.slow = await played(() => player.done("slow"));
await wait(800);
other.onmessage = null;
result.gone = await played(() => player.done("gone"));
player.remove();
result.removed = await played(every);
console.log(JSON.stringify(result));
process.exit(0);
"""
    result = _run(SOUND_STAGE + script, tmp_path, "sound")
    assert sorted(set(result["normal"])) == ["done", "meow", "notes", "roll", "thud"]
    assert result["stopped"] > 0
    for quiet in ("playing", "later", "asking", "recording", "login", "elsewhere", "slow", "removed"):
        assert result[quiet] == [], quiet
    assert result["gone"] == ["done"]


@pytest.mark.skipif(RUNTIME is None, reason="這台電腦沒有 Node.js 或 Bun")
def test_finished_job_rings_once_across_tabs(tmp_path):
    script = """
player.choose(true);
await wait(20);
result.first = await played(() => player.done("job"));
result.second = await played(() => player.done("job"));
const other = new BroadcastChannel("listenmiao:newyear-2027");
other.postMessage({ id: 0, job: "shared" });
await wait(50);
result.shared = await played(() => player.done("shared"));
console.log(JSON.stringify(result));
process.exit(0);
"""
    assert _run(SOUND_STAGE + script, tmp_path, "sound") == {"first": ["done"], "second": [], "shared": []}
