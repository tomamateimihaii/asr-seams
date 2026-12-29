"""Self-contained transcript review, with optional local audio playback."""

import json
from typing import Any


def review_page(report: dict[str, Any]) -> str:
    """Embed a review-v1 report as inert JSON. Display transcript text via DOM text nodes."""
    data = json.dumps(report, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    # The HTML tokenizer sees script end tags even inside JSON strings.
    safe = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    return _PAGE.replace("__REPORT__", safe)


_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline';
               media-src blob:; base-uri 'none'; form-action 'none'">
<title>Review overlaps · ASR Seams</title>
<style>
*{box-sizing:border-box}
:root{color-scheme:light;--text:#172e2a;--sub:#475f59;--line:#cbd8d4;--accent:#11644e}
body{margin:0;color:var(--text);background:#f4f7f5;font:16px/1.5 system-ui,sans-serif}
main,.bar{width:min(960px,92%);margin:auto}
header{background:#fff;border-bottom:1px solid var(--line);position:sticky;top:0;z-index:1}
.bar,.brand,.head,.tools,.title,.controls{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.bar{padding:14px 0}
.brand{font-size:19px;font-weight:750;letter-spacing:-.7px;gap:9px}
.bar button,.controls,.head .status{margin-left:auto}
button,input{font:inherit;accent-color:var(--accent)}
button,input::file-selector-button{padding:9px 15px;border-radius:8px;font-size:14px;font-weight:650;
    cursor:pointer;border:1px solid var(--line);color:var(--accent);background:#fff}
button:hover:enabled,input::file-selector-button:hover{background:#eef6f1;border-color:var(--accent)}
button:disabled{opacity:.55;cursor:default}
#save,#save:hover{background:var(--accent);border-color:var(--accent);color:white}
#save:hover{background:#0d4e3d}
:focus-visible{outline:3px solid #6746cb;outline-offset:3px}
#progress,.status,small,.hint,.title,.controls,footer{font-size:14px;color:var(--sub)}
#progress{font-variant-numeric:tabular-nums}
main{padding:32px 0 42px}
h1{font-size:clamp(28px,5vw,42px);line-height:1.15;letter-spacing:-1.6px;margin:0 0 10px}
p{margin:6px 0;max-width:76ch}
.tools{margin:22px 0 6px;padding:14px 16px;border:1px dashed #b3c9bf;border-radius:12px}
.tools label{font-weight:650}
input[type=file]{font-size:14px;max-width:100%;min-width:0}
input::file-selector-button{margin-right:10px}
#feedback{margin:0;color:#824511;overflow-wrap:anywhere}
article{background:white;border:1px solid var(--line);border-radius:16px;margin-top:18px;
    box-shadow:0 3px 8px #173a2d05;padding:20px;scroll-margin-top:155px}
h2{font-size:15px;letter-spacing:.3px;margin:0}
.time{color:var(--sub);font:14px/1.4 ui-monospace,monospace}
.context{margin-top:14px;overflow-wrap:anywhere;color:var(--sub)}
.slot{background:#ddecf8;color:#173653;padding:1px 5px;border-radius:4px;font-weight:650}
.done .status{font-weight:700;color:var(--accent)}
.options{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:16px 0 12px}
label.option{display:block;border:1px solid var(--line);border-radius:10px;
    padding:13px 15px;cursor:pointer;min-width:0}
label.option:hover{border-color:var(--accent)}
label.option:has(:checked){background:#ecf8f2;box-shadow:inset 0 0 0 2px var(--accent)}
.title{font-weight:650;gap:8px}
input[type=radio]{width:17px;height:17px;margin:0}
.tag{color:#714c00;background:#fff2cf;border-radius:6px;font-size:12px;padding:2px 6px}
.reading{display:block;font-size:19px;margin-top:8px;overflow-wrap:anywhere;white-space:pre-wrap}
.empty{font-size:15px;color:var(--sub);font-style:italic}
.controls{margin:0;gap:8px}
.controls .option{margin-right:auto;display:flex;align-items:center}
.controls button{padding:8px 12px}
footer{padding-top:18px}
@media(max-width:620px){
    .options{grid-template-columns:1fr}
    .bar,.head{gap:8px}
    .brand{font-size:17px}
    #progress{width:100%;order:3}
    article{padding:14px}
    .head .status{margin-left:0}
    .controls .option{width:100%}
}
@media(max-height:500px){header{position:static}}
</style>
</head>
<body>
<header>
<div class="bar">
<div class="brand">
<svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
<rect width="32" height="32" rx="9" fill="#11644e"/>
<path d="M7 14v4m4-8v12m5-16v20m5-15v10m4-7v4" stroke="white" stroke-width="2.5" stroke-linecap="round"/>
</svg>ASR Seams
</div>
<span id="progress" role="status"></span>
<button id="save" type="button">Save decisions ↓</button>
</div>
</header>
<main>
<h1>Review overlaps</h1>
<p id="intro">Choose the words to keep at each clip boundary. Suggestions are starting points.
A choice counts only when you select it.</p>
<p class="hint">Save even a partial review as decisions.json before closing this page.
Changes stay in this tab until you download them.</p>
<div class="tools">
<label for="audio">Original recording <small>(optional)</small></label>
<input id="audio" type="file" accept="audio/*">
</div>
<p class="hint">Choose the full recording to play a short preview at each timestamp.
The audio stays on this device.</p>
<p id="feedback" role="status"></p>
<noscript>Enable JavaScript for the controls or edit the choice fields in review.json directly.</noscript>
<section id="items" aria-label="Overlapping transcript readings"></section>
<footer>ASR Seams · Offline review · Times are relative to the original recording.</footer>
</main>
<script id="review-data" type="application/json">__REPORT__</script>
<script>
"use strict";
const el = id => document.getElementById(id);
const report = JSON.parse(el("review-data").textContent);
const player = new Audio();
const playButtons = [];
let audioURL = null, active = null, timer = null, stopTime = 0;

function node(tag, parent, text = "", className = "") {
    const element = document.createElement(tag);
    element.className = className;
    element.textContent = text;
    parent.append(element);
    return element;
}
function timestamp(ms) {
    const pad = n => String(n).padStart(2, "0");
    return [Math.floor(ms / 3600000), Math.floor(ms / 60000) % 60,
            Math.floor(ms / 1000) % 60].map(pad).join(":") +
            "." + String(ms % 1000).padStart(3, "0");
}
function stop() {
    player.pause();
    clearInterval(timer);
    if (active) active.textContent = "Play preview";
    active = null;
}
function failed() {
    stop();
    el("feedback").textContent = "Playback failed. Try the original recording in a supported audio format.";
}
player.onerror = failed;
player.onended = stop;
el("audio").onchange = event => {
    stop();
    playButtons.forEach(button => button.disabled = true);
    if (audioURL) URL.revokeObjectURL(audioURL);
    audioURL = null;
    el("feedback").textContent = "";
    const file = event.target.files[0];
    if (!file) return;
    audioURL = URL.createObjectURL(file);
    player.onloadedmetadata = () => playButtons.forEach(button => button.disabled = false);
    player.src = audioURL;
};
async function preview(item, button) {
    const toggle = active === button;
    stop();
    if (toggle) return;
    if (item.start_ms / 1000 >= player.duration) {
        el("feedback").textContent = "This timestamp is past the end of the selected recording.";
        return;
    }
    el("feedback").textContent = "";
    active = button;
    button.textContent = "Stop preview";
    const start = Math.max(0, item.start_ms / 1000 - 1);
    stopTime = Math.min(start + 12, item.end_ms / 1000 + 1);
    try {
        player.currentTime = start;
        timer = setInterval(() => { if (player.currentTime >= stopTime) stop(); }, 40);
        await player.play();
    } catch (error) {
        if (active === button && error.name !== "AbortError") failed();
    }
}
function progress() {
    const done = report.items.filter(item => item.choice != null).length;
    el("progress").textContent = done + " of " + report.items.length + " reviewed";
}
report.items.forEach((item, index) => {
    const card = node("article", el("items"));
    const head = node("div", card, "", "head");
    const title = node("h2", head, "Overlap " + (index + 1));
    title.id = "overlap-" + index;
    card.setAttribute("aria-labelledby", title.id);
    node("span", head, timestamp(item.start_ms) + " – " + timestamp(item.end_ms), "time");
    const status = node("span", head, "", "status");
    const context = node("p", card, "", "context");
    context.dir = "auto";
    node("span", context, item.before ? item.before + " " : "");
    const slot = node("span", context, "", "slot");
    node("span", context, item.after ? " " + item.after : "");
    const options = node("div", card, "", "options");
    const controls = node("div", card, "", "controls");
    const radios = [];
    function option(where, key, heading) {
        const label = node("label", where, "", "option");
        const line = node("span", label, "", "title");
        const input = node("input", line);
        input.type = "radio";
        input.name = "choice-" + index;
        input.value = key;
        input.checked = item.choice === key;
        input.onchange = () => choose(key);
        radios.push(input);
        node("span", line, heading);
        if (item.suggested === key) node("span", line, "Suggested", "tag");
        if (key !== "both") {
            const reading = node("span", label, item[key] || "Omit this span", "reading");
            reading.dir = "auto";
            if (!item[key]) reading.className += " empty";
        }
    }
    option(options, "left", "Earlier clip");
    option(options, "right", "Later clip");
    option(controls, "both", "Keep both");
    const play = node("button", controls, "Play preview");
    play.disabled = true;
    playButtons.push(play);
    play.onclick = () => preview(item, play);
    const clear = node("button", controls, "Clear choice");
    function refresh() {
        const done = item.choice != null;
        const key = item.choice || item.suggested;
        slot.textContent = key === "both" ? [item.left, item.right].filter(Boolean).join(" / ")
                                            : (item[key] || "∅");
        card.classList.toggle("done", done);
        status.textContent = done ? "Reviewed" : "Needs review";
        clear.disabled = !done;
    }
    function choose(key) {
        item.choice = key;
        radios.forEach(input => input.checked = input.value === key);
        refresh();
        progress();
    }
    clear.onclick = () => choose(null);
    refresh();
});
if (report.items.length === 0) {
    el("intro").textContent = "No disagreements to review. Your transcript is ready.";
}
progress();
el("save").onclick = () => {
    const data = new Blob([JSON.stringify(report, null, 2) + "\n"], {type: "application/json"});
    const link = node("a", document.body);
    link.href = URL.createObjectURL(data);
    link.download = "decisions.json";
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
};
</script>
</body>
</html>
"""
