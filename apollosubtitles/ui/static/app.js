"use strict";

/* ApolloSubtitles UI — no framework, no build step. */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const TOKEN = window.APOLLOSUBTITLES_TOKEN;

const ui = {
  data: null,
  lang: "en",
  theme: "light",
  step: 1,
  filter: "all",
  query: "",
  transcript: null,
  transcriptLoaded: "",
  transcriptBusy: false,
  browse: { kind: "media", target: "audio", folder: false, path: "" },
  jobTimer: null,
  renderTimer: null,
  resolveMeta: null,
  resolveStatus: null,
  resolveAt: 0,
  sending: false,
  aligning: false,
  playerKey: null,
  player: null,
  cues: [],
  active: -1,
  wave: null,
  waveDrawn: 0,
  exported: [],
  reflow: null,
  resultSig: "",
  sentSig: "",
  stale: false,
  auto: {
    transcribeFor: "",
    alignFor: "",
    running: false,
    timer: null,
    queued: false,
    error: "",
    errorKind: "",
  },
};

/* --------------------------------------------------------------- utilities */

async function api(path, { method = "GET", body = null } = {}) {
  const opts = { method, headers: {} };
  if (method !== "GET") {
    opts.headers["Content-Type"] = "application/json";
    opts.headers["X-ApolloSubtitles-Token"] = TOKEN;
  }
  if (body !== null) opts.body = JSON.stringify(body);
  const res = await fetch(path, opts);
  let data = {};
  try { data = await res.json(); } catch (err) { /* empty body */ }
  if (!res.ok) throw new Error(data.error || `${res.status} ${res.statusText}`);
  return data;
}

let toastTimer = null;
function toast(message, kind = "") {
  const el = $("#toast");
  el.textContent = message;
  el.className = "toast show" + (kind ? " " + kind : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.className = "toast " + kind; }, 3400);
}

function clock(t) {
  if (t === null || t === undefined || !isFinite(t)) return "—";
  const m = Math.floor(t / 60);
  const s = t - m * 60;
  return `${String(m).padStart(2, "0")}:${s.toFixed(2).padStart(5, "0")}`;
}

function humanBytes(n) {
  if (!n && n !== 0) return "";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0, v = n;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(i ? 1 : 0)} ${units[i]}`;
}

function basenameNoExt(path) {
  if (!path) return "";
  const name = path.split(/[\\/]/).pop();
  return name.replace(/\.[^.]+$/, "");
}

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

/* ------------------------------------------------------------------- i18n */

const LANG_KEY = "s2s.lang";
const THEME_KEY = "s2s.theme";
const ENGINE_KEY = "s2s.engine";
const AUTOSUBS_MODELS = ["large-v3-turbo", "large-v3", "medium", "small",
  "parakeet", "moonshine-base"];

const I18N = {
  en: {
    "brand.tag": "Verbatim bilingual subtitles",
    "engine.checking": "checking transcriber…",
    "engine.title": "Transcription engine",
    "engine.whisperReady": "Whisper ready",
    "engine.whisperOnlyTitle": "Local whisper.cpp will be used (AutoSubs not found)",
    "engine.noneTitle": "Install AutoSubs or whisper.cpp (with a ggml model) to transcribe here.",
    "engine.found": "AutoSubs found",
    "engine.ready": "AutoSubs ready",
    "engine.missing": "AutoSubs not found",
    "engine.missingTitle": "Install AutoSubs to transcribe here",
    "topbar.help": "Resolve guide",
    "topbar.theme": "Toggle light or dark",
    "topbar.settings": "Settings",
    "step.addSource": "Your media",
    "step.addScript": "Your script",
    "step.addCaptions": "Your captions",
    "step1.eyebrow": "Step 1",
    "step2.eyebrow": "Step 2",
    "step3.eyebrow": "Step 3",
    "common.browse": "Browse",
    "common.continue": "Continue",
    "common.back": "Back",
    "common.preview": "Preview",
    "common.apply": "Apply",
    "common.export": "Export",
    "common.optional": "Optional",
    "common.close": "Close",
    "common.refresh": "Refresh",
    "adv.options": "Advanced options",
    "s1.title": "Add your video or audio",
    "s1.lede": "Use the timeline that's open in DaVinci Resolve, or choose a file. We'll listen to it and find where every line of your script is spoken — your wording is never changed.",
    "s1.timelineTitle": "From DaVinci Resolve",
    "s1.timelineHint": "We'll copy the timeline's audio and add your captions back to the timeline at the end.",
    "s1.useTimeline": "Use this timeline",
    "s1.fileTitle": "Audio or video file",
    "s1.narration": "Narration",
    "s1.audioLabel": "Your video or audio",
    "s1.audioMeta": "No file selected.",
    "s1.timings": "Already have timings?",
    "s1.timingsLabel": "AutoSubs JSON or an SRT of the narration",
    "s1.timingsMeta": "No timings yet.",
    "s1.transcribe": "Transcription settings",
    "s1.transcribeBtn": "Transcribe",
    "s1.engine": "Engine",
    "s1.engineAuto": "Automatic",
    "s1.engineAutoSubs": "AutoSubs",
    "s1.engineWhisper": "Whisper.cpp (local)",
    "s1.model": "Model",
    "s1.noModel": "No local model found",
    "s1.language": "Language",
    "s1.langTitle": "Leave empty to auto-detect",
    "s1.forced": "Word alignment",
    "s1.log": "Transcription log",
    "s1.resolveImport": "From the Resolve timeline",
    "s1.audioTrack": "Timeline audio tracks",
    "s1.useInOut": "Use timeline in/out",
    "s1.importAudio": "Import timeline audio",
    "s1.renderLog": "Timeline audio",
    "s1.importDone": "Timeline audio ready",
    "s1.importSummary": "{name} · offset {offset}s",
    "resolve.checking": "checking…",
    "resolve.running": "Resolve connected",
    "resolve.offlineShort": "not connected",
    "resolve.checkAgain": "Check again",
    "resolve.offline": "Resolve is offline — open Resolve and enable External scripting (Local).",
    "resolve.timelineMeta": "{timeline} · {fps} fps · start {tc}",
    "source.resolveOfflineHint": "DaVinci Resolve isn't connected. Open Resolve with your project, then press Check again — or choose a file above.",
    "source.noTimelineHint": "Resolve is connected, but no timeline is open. Open your timeline, then press Check again — or choose a file above.",
    "src.timelineLoaded": "Using timeline audio · offset {offset}s",
    "resolve.hint": "Use the timeline open in Resolve to get captions placed straight back on it.",
    "render.phase.setup": "preparing",
    "render.phase.rendering": "rendering",
    "render.phase.finalizing": "finalizing",
    "render.phase.done": "done",
    "render.phase.failed": "failed",
    "render.phase.cancelled": "cancelled",
    "render.running": "Rendering timeline audio",
    "render.done": "Timeline audio imported",
    "render.failed": "Timeline audio render failed",
    "render.cancelled": "Timeline audio render cancelled",
    "render.cancel": "Cancel",
    "src.fromTimeline": "from the Resolve timeline",
    "s2.title": "Add your script",
    "s2.lede": "Pick a plain-text file with one caption per line. A second language is optional — if you add one, keep the same number of lines.",
    "s2.primary": "Main script",
    "s2.primaryLabel": "The narration's language — usually English",
    "s2.secondary": "Second language",
    "s2.secondaryLabel": "Usually Chinese",
    "s2.noScript": "No script selected.",
    "s2.pairInitial": "Choose your script to continue.",
    "s2.reflow": "Re-flow for readability",
    "s2.maxPrimary": "Max chars, primary",
    "s2.maxSecondary": "Max chars, second",
    "s2.minLen": "Min line length",
    "s3.title": "Get your captions",
    "s3.lede": "Check a few lines, then put the captions on your Resolve timeline or save them as subtitle files. Click a cue to hear it.",
    "s3.timing": "Timing",
    "s3.offset": "Offset (s)",
    "s3.minDur": "Min duration",
    "s3.gap": "Gap (s)",
    "s3.hold": "Hold (s)",
    "s3.linger": "Linger (s)",
    "s3.runAlign": "Update captions",
    "s3.stale": "Options changed — press Update captions to apply them.",
    "s3.checks": "Checks",
    "diag.empty": "Align to see diagnostics.",
    "s3.playerEmpty": "Add your video or audio in Step 1 to preview it.",
    "s3.playerEmptyCue": "No cue here.",
    "s3.search": "Search cues…",
    "s3.filterAll": "All cues",
    "s3.filterFlagged": "Flagged",
    "s3.filterOver": "Over limit",
    "s3.filterFast": "Too fast",
    "s3.filterDangling": "Weak ending",
    "s3.colNum": "#",
    "s3.colIn": "In",
    "s3.colOut": "Out",
    "s3.colDur": "Dur",
    "s3.colPrimary": "Primary",
    "s3.colSecond": "Second",
    "s3.colFlags": "Flags",
    "s3.tableEmpty": "Your captions will list here once they're ready.",
    "deliver.title": "Your captions",
    "deliver.empty": "Your captions will appear here once your script is matched to the audio.",
    "deliver.ready": "{n} captions, timed to your audio",
    "deliver.matched": "{pct}% of your script matched",
    "deliver.flags": "{n} line(s) to double-check",
    "deliver.send": "Put captions on the timeline",
    "deliver.save": "Save subtitle files",
    "deliver.openFolder": "Open folder",
    "deliver.sendHint": "Adds the captions on a new video track in Resolve.",
    "deliver.sentDone": "On the timeline",
    "deliver.sentAgain": "Captions changed since last sent — send again to update.",
    "deliver.noCaptions": "Make the captions first.",
    "adv.resolveOptions": "Resolve captions",
    "adv.exportOptions": "Subtitle files",
    "work.transcribing": "Transcribing your audio — this can take a minute…",
    "work.importing": "Copying timeline audio ({phase} · {pct}%)",
    "work.makingCaptions": "Matching your script to the audio…",
    "work.retry": "Try again",
    "work.openAdvanced": "Advanced options",
    "err.transcribeFailed": "Transcription didn't work. Check the transcription settings under Advanced options, then try again.",
    "err.alignFailed": "Couldn't match the script to the audio. Check the script, then try again.",
    "err.renderFailed": "Couldn't copy the timeline audio: {err}",
    "err.busy": "One moment — the current step has to finish first.",
    "s4.outdir": "Output folder",
    "s4.outdirPlaceholder": "Choose a folder",
    "s4.exportMeta": "Nothing written yet.",
    "s4.resolve1": "Set the timeline start timecode to <code>00:00:00:00</code> (or set an offset under Advanced options).",
    "s4.resolve2": "Media Pool → <em>Import Subtitle</em> → choose <code>bilingual.srt</code>.",
    "s4.resolve3": "Select it → <em>Insert Selected Subtitles to Timeline Using Timecode</em>.",
    "s4.resolve4": "Style the subtitle track in the Inspector. Use a font that covers both scripts — Noto Sans CJK SC or PingFang SC.",
    "s4.resolve5": "Social platforms ignore embedded captions — burn in the bilingual track for Douyin, WeChat Channels, and Reels.",
    "s4.manualRoute": "Manual SRT route",
    "s4.mode": "Caption text",
    "s4.modeAll": "All files",
    "s4.modeBilingual": "Bilingual",
    "s4.modePrimary": "Primary only",
    "s4.modeSecondary": "Second only",
    "s4.exportMode": "What to export",
    "s4.mediaName": "Name after the narration file",
    "s4.mediaNameHint": "Writes <video>.srt beside the video, replacing an existing file. Ignored for “All files”.",
    "s4.formats": "Formats",
    "s4.formatsHint": "SRT for editors and players, WebVTT for the web, ASS for styled subtitles.",
    "s4.track": "Video track",
    "s4.trackNew": "New track",
    "s4.conflict": "Existing clips",
    "s4.conflictNew": "On a new track",
    "s4.conflictReplace": "Replace on track",
    "s4.conflictSkip": "Skip occupied cues",
    "s4.send": "Send to timeline",
    "s4.sending": "Sending…",
    "s4.sendIdle": "not sent",
    "s4.sendNeedAlign": "Make the captions first.",
    "s4.sendReady": "ready to send",
    "s4.sent": "Sent {n} caption(s)",
    "s4.sentMeta": "Track {track} · {mode}",
    "s4.skipped": "Skipped {n} cue(s) that overlapped existing clips",
    "s4.sendFailed": "Could not send to Resolve",
    "browse.fileTitle": "Choose a file",
    "browse.up": "↑ Up",
    "browse.home": "Home",
    "browse.useFolder": "Use this folder",
    "browse.folders": "Folders",
    "browse.files": "Files",
    "browse.nothing": "Nothing here",
    "browse.title.media": "Choose narration audio or video",
    "browse.title.json": "Choose AutoSubs JSON or SRT",
    "browse.title.script": "Choose a script",
    "browse.title.folder": "Choose a folder",
    "help.title": "DaVinci Resolve checklist",
    "help.timecodeTitle": "Timecode",
    "help.timecode": "The insert uses absolute timecode. Set <code>Project Settings → Master Settings → Start TC</code> to <code>00:00:00:00</code>, or add an offset equal to your timeline start (e.g. <code>3600</code> for <code>01:00:00:00</code>).",
    "help.burnTitle": "Bilingual burn-in",
    "help.burn": "Resolve renders one subtitle track at a time, so use <code>bilingual.srt</code>: primary line on top, second language beneath, on every cue. Style it once at the track level.",
    "help.fontsTitle": "Fonts",
    "help.fonts": "Use a font that covers both scripts — Noto Sans CJK SC or PingFang SC on macOS. Western-only fonts fall back per glyph and can look uneven.",
    "help.deliveryTitle": "Delivery",
    "help.delivery": "YouTube takes the SRT as a caption file. Douyin, WeChat Channels and Reels ignore embedded captions — burn the bilingual track into the picture for those, and keep a clean master.",
    "settings.title": "Settings",
    "settings.language": "Language",
    "settings.languageHint": "Interface language",
    "settings.about": "About",
    "settings.version": "Version",
    "settings.licenseTitle": "License",
    "settings.license": "ApolloSubtitles is MIT licensed — free to use and modify. It is built on AutoSubs (MIT). The optional MMS forced-alignment weights download with AutoSubs and are CC BY-NC 4.0, non-commercial only; they are not bundled here.",
    "settings.links": "Source and releases",
    "kind.video": "video",
    "kind.audio": "audio",
    "kind.missing": "missing",
    "kind.none": "none",
    "kind.ready": "ready",
    "kind.installed": "installed",
    "kind.notFound": "not found",
    "src.previewUnsupported": "preview may be unsupported",
    "src.audioGone": "That audio file is no longer there.",
    "src.noFile": "No file selected.",
    "src.timingsGone": "Timings file not found. Re-transcribe or choose another file.",
    "src.timingsNone": "No timings yet. Transcribe or reuse a file.",
    "script.lines": "{n} lines",
    "script.cjk": "CJK (no word spaces)",
    "script.space": "space-delimited words",
    "script.notFound": "Script not found.",
    "script.none": "No script selected.",
    "script.pairBoth": "Choose your main script to continue.",
    "script.pairOther": "Choose your main script to continue.",
    "script.pairSingle": "{a} lines. No second language — captions will use only the main script.",
    "script.pairMissingSecondary": "Second script not found. Choose it again, or clear the field.",
    "script.pairOk": "{a} ↔ {b} lines. One line from each script per cue.",
    "script.pairBad": "Line counts differ: {a} vs {b}. The scripts must match line for line before aligning.",
    "job.running": "running…",
    "job.done": "done",
    "job.exit": "exit {n}",
    "job.finished": "Transcription finished",
    "job.failed": "Transcription failed — see the log",
    "transcribe.running": "Transcribing…",
    "transcribe.idle": "Transcribe",
    "result.cues": "{n} cues",
    "result.notRun": "not ready",
    "diag.cues": "Cues",
    "diag.matched": "Matched",
    "diag.tooFast": "Too fast",
    "diag.overLimit": "Over limit",
    "diag.metaWord": "Word-level AutoSubs timings · {words} script words · {pauses} pauses bridged",
    "diag.metaSegment": "Segment-level AutoSubs timings · {words} script words · {pauses} pauses bridged",
    "warn.lowMatch": "Only {pct}% of script words matched the transcript. Check that the script and the narration are the same take.",
    "warn.flicker": "{n} cue gap(s) are shorter than one 24 fps frame; the text may flicker. Use --gap 0 (the default) to butt-join cues.",
    "warn.readingSpeed": "{n} cue(s) exceed the recommended reading speed ({cps} cps).",
    "warn.overLimit": "{n} cue(s) exceed their line length target.",
    "warn.unmatched": "{n} script word(s) had no transcript match; their times were interpolated.",
    "flag.chars": "{n} chars",
    "flag.cps": "{n} cps",
    "flag.seconds": "{n}s",
    "flag.endsOn": "ends on “{word}”",
    "flag.secondPrefix": "2nd ",
    "flag.tooltip": "{cps} chars/sec ({dur}s)",
    "cue.noMatch": "No cue matches this filter.",
    "cue.alignFirst": "Your captions will list here once they're ready.",
    "cue.count": "{shown} / {total} cues",
    "cue.none": "No cue at this point in the take.",
    "reflow.confirm": "Re-flow both scripts in place? Originals are kept as *.orig.txt.",
    "reflow.previewReady": "Break preview ready",
    "reflow.applied": "Scripts re-flowed — wording verified unchanged",
    "reflow.primaryLines": "Primary lines",
    "reflow.overMax": "Over max",
    "reflow.dangling": "Dangling",
    "reflow.secondLines": "Second lines",
    "reflow.secondOverMax": "Second over max",
    "reflow.before": "Before",
    "reflow.after": "After",
    "reflow.columnTitle": "{title} · {n} lines",
    "reflow.more": "{n} more line(s) not shown",
    "align.running": "Aligning…",
    "align.done": "Aligned {n} cues",
    "options.saved": "Settings saved",
    "options.number": "Enter a number",
    "path.selected": "Selected {name} for {key}",
    "path.key.audio": "narration",
    "path.key.timings": "timings",
    "path.key.primary": "the primary script",
    "path.key.secondary": "the second script",
    "path.outdirSet": "Output folder set",
    "export.written": "Wrote {n} files to {dir}",
    "export.ready": "Ready to save. The bilingual file is the one to burn in.",
    "export.first": "Once your captions are ready, save them here.",
    "export.reveal": "Reveal",
    "export.notWritten": "not written",
    "export.done": "Exported {n} files",
    "app.unreachable": "Could not reach ApolloSubtitles: {err}",
    "tcol.text": "Text",
    "s1.transcriptEditor": "Edit transcript & word timings",
    "s1.transcriptHint": "Fix auto-transcribed words and their in/out times, then re-align.",
    "s1.transcriptApply": "Apply & re-align",
    "s1.transcriptSaving": "Saving…",
    "s1.transcriptSaved": "Transcript updated — aligning…",
    "s1.transcriptEmpty": "No transcript to edit yet.",
    "s1.transcriptCount": "{n} entries",
    "s3.cueEditHint": "Double-click a cue’s text to edit it; edit In or Out to nudge timing.",
    "s3.cueSaved": "Cue timing updated",
    "s3.cueTextSaved": "Cue text updated",
    "s3.cueInvalid": "A cue's end must be after its start.",
  },
  zh: {
    "brand.tag": "逐字双语字幕",
    "engine.checking": "正在检查转写引擎…",
    "engine.title": "转写引擎",
    "engine.whisperReady": "Whisper 就绪",
    "engine.whisperOnlyTitle": "将使用本地 whisper.cpp（未找到 AutoSubs）",
    "engine.noneTitle": "安装 AutoSubs 或 whisper.cpp（附带 ggml 模型）后即可在此转写。",
    "engine.found": "已找到 AutoSubs",
    "engine.ready": "AutoSubs 就绪",
    "engine.missing": "未找到 AutoSubs",
    "engine.missingTitle": "安装 AutoSubs 后可在此转写",
    "topbar.help": "Resolve 指南",
    "topbar.theme": "切换明暗主题",
    "topbar.settings": "设置",
    "step.addSource": "你的素材",
    "step.addScript": "你的脚本",
    "step.addCaptions": "你的字幕",
    "step1.eyebrow": "第 1 步",
    "step2.eyebrow": "第 2 步",
    "step3.eyebrow": "第 3 步",
    "common.browse": "浏览",
    "common.continue": "继续",
    "common.back": "返回",
    "common.preview": "预览",
    "common.apply": "应用",
    "common.export": "导出",
    "common.optional": "可选",
    "common.close": "关闭",
    "common.refresh": "刷新",
    "adv.options": "高级选项",
    "s1.title": "添加视频或音频",
    "s1.lede": "使用 DaVinci Resolve 中打开的时间线，或选择文件。我们会聆听音频，找出脚本每一行被说出的位置——文字内容始终不变。",
    "s1.timelineTitle": "来自 DaVinci Resolve",
    "s1.timelineHint": "我们会复制时间线的音频，最后把字幕加回时间线。",
    "s1.useTimeline": "使用此时间线",
    "s1.fileTitle": "音频或视频文件",
    "s1.narration": "旁白",
    "s1.audioLabel": "你的视频或音频",
    "s1.audioMeta": "尚未选择文件。",
    "s1.timings": "已有时间轴？",
    "s1.timingsLabel": "旁白的 AutoSubs JSON 或 SRT",
    "s1.timingsMeta": "还没有时间轴。",
    "s1.transcribe": "转写设置",
    "s1.transcribeBtn": "开始转写",
    "s1.engine": "引擎",
    "s1.engineAuto": "自动",
    "s1.engineAutoSubs": "AutoSubs",
    "s1.engineWhisper": "Whisper.cpp（本地）",
    "s1.model": "模型",
    "s1.noModel": "未找到本地模型",
    "s1.language": "语言",
    "s1.langTitle": "留空以自动识别",
    "s1.forced": "逐词对齐",
    "s1.log": "转写日志",
    "s1.resolveImport": "从 Resolve 时间线导入",
    "s1.audioTrack": "时间线音频轨道",
    "s1.useInOut": "使用时间线入/出点",
    "s1.importAudio": "导入时间线音频",
    "s1.renderLog": "时间线音频",
    "s1.importDone": "时间线音频已就绪",
    "s1.importSummary": "{name} · 偏移 {offset} 秒",
    "resolve.checking": "正在检查…",
    "resolve.running": "Resolve 已连接",
    "resolve.offlineShort": "未连接",
    "resolve.checkAgain": "重新检查",
    "resolve.offline": "Resolve 未连接——请打开 Resolve 并启用外部脚本（本地）。",
    "resolve.timelineMeta": "{timeline} · {fps} fps · 起点 {tc}",
    "source.resolveOfflineHint": "未检测到 DaVinci Resolve。请打开 Resolve 和你的项目，然后按“重新检查”——或直接在上方选择文件。",
    "source.noTimelineHint": "Resolve 已连接，但没有打开的时间线。请打开时间线，然后按“重新检查”——或直接在上方选择文件。",
    "src.timelineLoaded": "正在使用时间线音频 · 偏移 {offset} 秒",
    "resolve.hint": "使用 Resolve 中打开的时间线，字幕可直接放回时间线。",
    "render.phase.setup": "准备中",
    "render.phase.rendering": "渲染中",
    "render.phase.finalizing": "收尾中",
    "render.phase.done": "完成",
    "render.phase.failed": "失败",
    "render.phase.cancelled": "已取消",
    "render.running": "正在渲染时间线音频",
    "render.done": "时间线音频已导入",
    "render.failed": "时间线音频渲染失败",
    "render.cancelled": "时间线音频渲染已取消",
    "render.cancel": "取消",
    "src.fromTimeline": "来自 Resolve 时间线",
    "s2.title": "添加你的脚本",
    "s2.lede": "选择一个纯文本文件，每行一条字幕。第二语言是可选的——如果添加，行数必须相同。",
    "s2.primary": "主脚本",
    "s2.primaryLabel": "与旁白相同的语言——通常是英文",
    "s2.secondary": "第二语言",
    "s2.secondaryLabel": "通常是中文",
    "s2.noScript": "尚未选择脚本。",
    "s2.pairInitial": "选择脚本以继续。",
    "s2.reflow": "为易读性重排",
    "s2.maxPrimary": "主脚本字符上限",
    "s2.maxSecondary": "第二脚本字符上限",
    "s2.minLen": "最短行长",
    "s3.title": "获取你的字幕",
    "s3.lede": "检查几行字幕，然后把字幕放到 Resolve 时间线上，或保存为字幕文件。点击字幕可试听。",
    "s3.timing": "时间",
    "s3.offset": "偏移（秒）",
    "s3.minDur": "最短时长",
    "s3.gap": "间隔（秒）",
    "s3.hold": "保持（秒）",
    "s3.linger": "延留（秒）",
    "s3.runAlign": "更新字幕",
    "s3.stale": "选项已更改——按“更新字幕”以应用。",
    "s3.checks": "检查",
    "diag.empty": "对齐后显示诊断信息。",
    "s3.playerEmpty": "在第 1 步添加视频或音频后可在此预览。",
    "s3.playerEmptyCue": "此处没有字幕。",
    "s3.search": "搜索字幕…",
    "s3.filterAll": "全部字幕",
    "s3.filterFlagged": "有标记",
    "s3.filterOver": "超长",
    "s3.filterFast": "过快",
    "s3.filterDangling": "结尾虚浮",
    "s3.colNum": "#",
    "s3.colIn": "入",
    "s3.colOut": "出",
    "s3.colDur": "时长",
    "s3.colPrimary": "主脚本",
    "s3.colSecond": "第二脚本",
    "s3.colFlags": "标记",
    "s3.tableEmpty": "字幕生成后将在此列出。",
    "deliver.title": "你的字幕",
    "deliver.empty": "脚本与音频匹配后，字幕会显示在这里。",
    "deliver.ready": "{n} 条字幕，已对齐音频",
    "deliver.matched": "{pct}% 的脚本已匹配",
    "deliver.flags": "{n} 行建议检查",
    "deliver.send": "把字幕放到时间线",
    "deliver.save": "保存字幕文件",
    "deliver.openFolder": "打开文件夹",
    "deliver.sendHint": "将在 Resolve 中新建一条视频轨道放置字幕。",
    "deliver.sentDone": "已放到时间线",
    "deliver.sentAgain": "字幕已更改——请重新发送以更新。",
    "deliver.noCaptions": "请先生成字幕。",
    "adv.resolveOptions": "Resolve 字幕设置",
    "adv.exportOptions": "字幕文件",
    "work.transcribing": "正在转写音频——可能需要一分钟…",
    "work.importing": "正在复制时间线音频（{phase} · {pct}%）",
    "work.makingCaptions": "正在把脚本匹配到音频…",
    "work.retry": "再试一次",
    "work.openAdvanced": "高级选项",
    "err.transcribeFailed": "转写失败。请在“高级选项”中检查转写设置，然后重试。",
    "err.alignFailed": "无法把脚本匹配到音频。请检查脚本，然后重试。",
    "err.renderFailed": "无法复制时间线音频：{err}",
    "err.busy": "请稍候——当前步骤完成后再试。",
    "s4.outdir": "输出文件夹",
    "s4.outdirPlaceholder": "选择文件夹",
    "s4.exportMeta": "尚未写入任何文件。",
    "s4.resolve1": "将时间线起始时间码设为 <code>00:00:00:00</code>（或在高级选项中设置偏移）。",
    "s4.resolve2": "媒体池 → <em>导入字幕</em> → 选择 <code>bilingual.srt</code>。",
    "s4.resolve3": "选中它 → <em>按时间码将所选字幕插入时间线</em>。",
    "s4.resolve4": "在检查器中设置字幕轨道样式。使用覆盖两种文字的字体——Noto Sans CJK SC 或 PingFang SC。",
    "s4.resolve5": "社交平台会忽略内嵌字幕——抖音、视频号和 Reels 请烧录双语轨道。",
    "s4.manualRoute": "手动 SRT 流程",
    "s4.mode": "字幕文本",
    "s4.modeAll": "全部文件",
    "s4.modeBilingual": "双语",
    "s4.modePrimary": "仅主脚本",
    "s4.modeSecondary": "仅第二语言",
    "s4.exportMode": "导出内容",
    "s4.mediaName": "以旁白文件命名",
    "s4.mediaNameHint": "在视频旁写入 <video>.srt，覆盖已有文件。“全部文件”时忽略此项。",
    "s4.formats": "格式",
    "s4.formatsHint": "SRT 适合剪辑软件和播放器，WebVTT 适合网页，ASS 适合带样式的字幕。",
    "s4.track": "视频轨道",
    "s4.trackNew": "新轨道",
    "s4.conflict": "已有片段",
    "s4.conflictNew": "放到新轨道",
    "s4.conflictReplace": "替换轨道内容",
    "s4.conflictSkip": "跳过被占用的字幕",
    "s4.send": "发送到时间线",
    "s4.sending": "发送中…",
    "s4.sendIdle": "未发送",
    "s4.sendNeedAlign": "请先生成字幕。",
    "s4.sendReady": "可以发送",
    "s4.sent": "已发送 {n} 条字幕",
    "s4.sentMeta": "轨道 {track} · {mode}",
    "s4.skipped": "已跳过 {n} 条与现有片段重叠的字幕",
    "s4.sendFailed": "无法发送到 Resolve",
    "browse.fileTitle": "选择文件",
    "browse.up": "↑ 上一级",
    "browse.home": "主目录",
    "browse.useFolder": "使用此文件夹",
    "browse.folders": "文件夹",
    "browse.files": "文件",
    "browse.nothing": "此处为空",
    "browse.title.media": "选择旁白音频或视频",
    "browse.title.json": "选择 AutoSubs JSON 或 SRT",
    "browse.title.script": "选择脚本",
    "browse.title.folder": "选择文件夹",
    "help.title": "DaVinci Resolve 检查清单",
    "help.timecodeTitle": "时间码",
    "help.timecode": "插入使用绝对时间码。将 <code>项目设置 → 主设置 → 起始时间码</code> 设为 <code>00:00:00:00</code>，或添加等于时间线起点的偏移（例如 <code>01:00:00:00</code> 对应 <code>3600</code>）。",
    "help.burnTitle": "双语烧录",
    "help.burn": "Resolve 一次只渲染一条字幕轨道，因此请使用 <code>bilingual.srt</code>：每条字幕上方为主脚本，下方为第二语言。在轨道层级统一设置样式。",
    "help.fontsTitle": "字体",
    "help.fonts": "使用覆盖两种文字的字体——macOS 上的 Noto Sans CJK SC 或 PingFang SC。仅支持西文的字体会逐字回退，看起来不均匀。",
    "help.deliveryTitle": "交付",
    "help.delivery": "YouTube 可直接使用 SRT 作为字幕文件。抖音、视频号和 Reels 会忽略内嵌字幕——请把双语轨道烧录进画面，并保留一份干净母版。",
    "settings.title": "设置",
    "settings.language": "语言",
    "settings.languageHint": "界面语言",
    "settings.about": "关于",
    "settings.version": "版本",
    "settings.licenseTitle": "许可",
    "settings.license": "ApolloSubtitles 采用 MIT 许可，可自由使用和修改。它基于 AutoSubs（MIT）构建。可选的 MMS 强制对齐权重随 AutoSubs 下载，采用 CC BY-NC 4.0，仅限非商业用途；此处未捆绑。",
    "settings.links": "源码与发布",
    "kind.video": "视频",
    "kind.audio": "音频",
    "kind.missing": "缺失",
    "kind.none": "无",
    "kind.ready": "就绪",
    "kind.installed": "已安装",
    "kind.notFound": "未找到",
    "src.previewUnsupported": "可能无法预览",
    "src.audioGone": "该音频文件已不存在。",
    "src.noFile": "尚未选择文件。",
    "src.timingsGone": "未找到时间轴文件。请重新转写或选择其他文件。",
    "src.timingsNone": "还没有时间轴。会自动开始转写。",
    "script.lines": "{n} 行",
    "script.cjk": "中日韩文字（无词间空格）",
    "script.space": "以空格分词",
    "script.notFound": "未找到脚本。",
    "script.none": "尚未选择脚本。",
    "script.pairBoth": "选择主脚本以继续。",
    "script.pairOther": "选择主脚本以继续。",
    "script.pairSingle": "{a} 行。没有第二语言——字幕将只使用主脚本。",
    "script.pairMissingSecondary": "未找到第二脚本。请重新选择，或清空该字段。",
    "script.pairOk": "{a} ↔ {b} 行。每条字幕各取一行。",
    "script.pairBad": "行数不一致：{a} 与 {b}。对齐前两份脚本必须一一对应。",
    "job.running": "运行中…",
    "job.done": "完成",
    "job.exit": "退出 {n}",
    "job.finished": "转写完成",
    "job.failed": "转写失败，请查看日志",
    "transcribe.running": "转写中…",
    "transcribe.idle": "转写",
    "result.cues": "{n} 条字幕",
    "result.notRun": "未就绪",
    "diag.cues": "字幕",
    "diag.matched": "匹配",
    "diag.tooFast": "过快",
    "diag.overLimit": "超长",
    "diag.metaWord": "逐词 AutoSubs 时间轴 · {words} 个脚本词 · 合并 {pauses} 处停顿",
    "diag.metaSegment": "分段 AutoSubs 时间轴 · {words} 个脚本词 · 合并 {pauses} 处停顿",
    "warn.lowMatch": "脚本中仅 {pct}% 的词匹配到转写。请确认脚本与旁白来自同一段录音。",
    "warn.flicker": "{n} 处字幕间隔短于一帧（24 fps），文字可能闪烁。使用 --gap 0（默认值）让字幕首尾相接。",
    "warn.readingSpeed": "{n} 条字幕超过建议阅读速度（{cps} 字符/秒）。",
    "warn.overLimit": "{n} 条字幕超过行长目标。",
    "warn.unmatched": "{n} 个脚本词未匹配到转写，其时间由插值推算。",
    "flag.chars": "{n} 字符",
    "flag.cps": "{n} 字符/秒",
    "flag.seconds": "{n} 秒",
    "flag.endsOn": "以“{word}”结尾",
    "flag.secondPrefix": "副 ",
    "flag.tooltip": "{cps} 字符/秒（{dur} 秒）",
    "cue.noMatch": "没有符合条件的字幕。",
    "cue.alignFirst": "字幕准备好后会显示在这里。",
    "cue.count": "{shown} / {total} 条",
    "cue.none": "录音此处没有字幕。",
    "reflow.confirm": "就地重排两份脚本？原文件会保存为 *.orig.txt。",
    "reflow.previewReady": "预览已就绪",
    "reflow.applied": "脚本已重排，文字经校验未变",
    "reflow.primaryLines": "主脚本行数",
    "reflow.overMax": "超长",
    "reflow.dangling": "结尾虚浮",
    "reflow.secondLines": "第二脚本行数",
    "reflow.secondOverMax": "第二脚本超长",
    "reflow.before": "之前",
    "reflow.after": "之后",
    "reflow.columnTitle": "{title} · {n} 行",
    "reflow.more": "另有 {n} 行未显示",
    "align.running": "对齐中…",
    "align.done": "已对齐 {n} 条字幕",
    "options.saved": "设置已保存",
    "options.number": "请输入数字",
    "path.selected": "已为{key}选择 {name}",
    "path.key.audio": "旁白",
    "path.key.timings": "时间轴",
    "path.key.primary": "主脚本",
    "path.key.secondary": "第二脚本",
    "path.outdirSet": "输出文件夹已设置",
    "export.written": "已写入 {n} 个文件至 {dir}",
    "export.ready": "可以保存了。烧录用双语文件。",
    "export.first": "字幕准备好后，可在这里保存。",
    "export.reveal": "显示",
    "export.notWritten": "未写入",
    "export.done": "已导出 {n} 个文件",
    "app.unreachable": "无法连接 ApolloSubtitles：{err}",
    "tcol.text": "文本",
    "s1.transcriptEditor": "编辑转写与词级时间",
    "s1.transcriptHint": "修正自动转写的词语及其入点/出点，然后重新对齐。",
    "s1.transcriptApply": "应用并重新对齐",
    "s1.transcriptSaving": "正在保存…",
    "s1.transcriptSaved": "转写已更新——正在对齐…",
    "s1.transcriptEmpty": "暂无可编辑的转写。",
    "s1.transcriptCount": "{n} 条",
    "s3.cueEditHint": "双击字幕文本可编辑；编辑入点或出点以微调时间。",
    "s3.cueSaved": "字幕时间已更新",
    "s3.cueTextSaved": "字幕文本已更新",
    "s3.cueInvalid": "字幕的出点必须晚于入点。",
  },
};

function t(key, vars) {
  const table = I18N[ui.lang] || I18N.en;
  let s = table[key];
  if (s === undefined) s = I18N.en[key];
  if (s === undefined) return key;
  if (vars) {
    s = s.replace(/\{(\w+)\}/g, (m, k) =>
      vars[k] === undefined ? m : String(vars[k]));
  }
  return s;
}

function applyI18n() {
  $$("[data-i18n]").forEach((node) => {
    node.textContent = t(node.dataset.i18n);
  });
  $$("[data-i18n-html]").forEach((node) => {
    node.innerHTML = t(node.dataset.i18nHtml);
  });
  $$("[data-i18n-ph]").forEach((node) => {
    node.setAttribute("placeholder", t(node.dataset.i18nPh));
  });
  $$("[data-i18n-title]").forEach((node) => {
    node.setAttribute("title", t(node.dataset.i18nTitle));
  });
  document.documentElement.lang = ui.lang === "zh" ? "zh-Hans" : "en";
}

function preferredLang() {
  const stored = localStorage.getItem(LANG_KEY);
  if (stored === "en" || stored === "zh") return stored;
  return (navigator.language || "en").toLowerCase().startsWith("zh") ? "zh" : "en";
}

function updateLangChoice() {
  $$("#lang-choice button").forEach((b) => {
    b.classList.toggle("active", b.dataset.lang === ui.lang);
  });
}

function setLang(lang) {
  ui.lang = I18N[lang] ? lang : "en";
  localStorage.setItem(LANG_KEY, ui.lang);
  applyI18n();
  updateLangChoice();
  refreshLanguageDependent();
}

/* --------------------------------------------------------------- workflow */

function timelineReady() {
  const st = ui.resolveStatus || (ui.data && ui.data.resolve) || {};
  return Boolean(st.available && ui.resolveMeta);
}

function workBusy() {
  const d = ui.data;
  const jobRunning = Boolean(d && d.job && d.job.running);
  const renderRunning = Boolean(d && d.render && d.render.running);
  return jobRunning || renderRunning || ui.auto.running || ui.aligning
    || ui.sending;
}

function autoSettings() {
  const engine = $("#engine");
  const model = $("#model");
  const lang = $("#lang");
  const forced = $("#forced");
  return {
    engine: engine ? engine.value : "auto",
    model: model ? model.value : "",
    lang: lang ? lang.value.trim() : "",
    forced: forced ? forced.checked : true,
  };
}

function transcriptSig(d) {
  const a = d.files && d.files.audio;
  if (!a) return "";
  const s = autoSettings();
  return JSON.stringify([
    a.path, a.mtime, a.size,
    s.engine, s.model, s.lang, s.forced,
    Boolean(d.files && d.files.timings),
  ]);
}

function alignSig(d) {
  const p = d.files && d.files.primary;
  const tm = d.files && d.files.timings;
  if (!p || !tm) return "";
  const a = d.files.audio;
  const s = d.files.secondary;
  const paths = d.paths || {};
  return JSON.stringify([
    a ? [a.path, a.mtime, a.size] : null,
    [p.path, p.lines, p.bytes],
    paths.secondary || "",
    s ? [s.path, s.lines, s.bytes] : null,
    [tm.path, tm.bytes, tm.mtime],
  ]);
}

function scriptsEligible(d) {
  const p = d.files && d.files.primary;
  if (!p) return false;
  const s = d.files && d.files.secondary;
  const secondaryPath = d.paths && d.paths.secondary;
  if (secondaryPath) {
    if (!s) return false;
    if (p.lines !== s.lines) return false;
  }
  return true;
}

function resultSig(result) {
  if (!result || !result.cues) return "";
  return result.cues
    .map((c) => [c.n, c.start, c.end, c.primary, c.secondary].join("\u0001"))
    .join("\u0002");
}

function renderWork() {
  const box = $("#work-status");
  if (!box) return;
  const d = ui.data;
  const a = ui.auto;
  const render = d && d.render;
  const job = d && d.job;
  let text = "";
  let showRetry = false;
  let showAction = false;
  let showCancel = false;
  let error = false;
  if (render && render.running) {
    const phase = t("render.phase." + (render.phase || "setup"));
    text = t("work.importing", { phase, pct: Number(render.progress || 0) });
    showCancel = true;
    showAction = true;
  } else if (job && job.running) {
    text = t("work.transcribing");
    showAction = true;
  } else if (ui.auto.running || ui.aligning) {
    text = t("work.makingCaptions");
  } else if (a.error) {
    text = a.error;
    error = true;
    showRetry = true;
    showAction = a.errorKind === "transcribe" || a.errorKind === "render";
  }
  box.hidden = !text;
  box.classList.toggle("bad", error);
  const txt = $("#work-status-text");
  if (txt) txt.textContent = text;
  const retry = $("#work-retry");
  if (retry) retry.hidden = !showRetry;
  const action = $("#work-action");
  if (action) action.hidden = !showAction;
  const cancel = $("#render-cancel");
  if (cancel) cancel.hidden = !showCancel;
}

function renderSourceChoice() {
  const st = ui.resolveStatus || (ui.data && ui.data.resolve) || {};
  const ready = Boolean(st.available && ui.resolveMeta);
  const timeline = $("#timeline-card");
  if (timeline) timeline.hidden = !ready;
  const file = $("#file-source");
  if (file) file.classList.toggle("is-primary", !ready);
  const hint = $("#resolve-hint");
  const hintText = $("#resolve-hint-text");
  if (hint) hint.hidden = ready;
  if (hintText && !ready) {
    if (!st.checked) hintText.textContent = t("resolve.checking");
    else if (st.available) hintText.textContent = t("source.noTimelineHint");
    else hintText.textContent = t("source.resolveOfflineHint");
  }
}

function renderResultSummary() {
  const box = $("#result-summary");
  const d = ui.data;
  if (!box || !d) return;
  if (!d.result) {
    box.hidden = true;
    box.textContent = "";
    return;
  }
  const s = d.result.summary || {};
  const cues = d.result.cues || [];
  const flagged = cues.filter((c) => (c.flags || []).length).length;
  const parts = [t("deliver.ready", { n: s.cues != null ? s.cues : cues.length })];
  if (s.match_pct != null) parts.push(t("deliver.matched", { pct: s.match_pct }));
  if (flagged) parts.push(t("deliver.flags", { n: flagged }));
  box.hidden = false;
  box.textContent = parts.join(" · ");
}

function renderDelivery() {
  const d = ui.data;
  if (!d) return;
  const has = Boolean(d.result);
  const ready = has && !ui.stale;
  const actions = $("#delivery-actions");
  const empty = $("#delivery-empty");
  if (actions) actions.hidden = !ready;
  if (empty) empty.hidden = has;
  renderResultSummary();
  renderSend(d);
  renderExport(d);
}

function updateContinueButtons() {
  const d = ui.data;
  const ready = Boolean(d && d.result);
  $$('[data-next="3"]').forEach((btn) => { btn.disabled = !ready; });
}

function scheduleAutoChain() {
  const a = ui.auto;
  if (a.timer) return;
  a.timer = setTimeout(() => {
    a.timer = null;
    if (a.running) {
      a.queued = true;
      return;
    }
    runAutoChain();
  }, 0);
}

async function runAutoChain() {
  const a = ui.auto;
  const d = ui.data;
  if (!d || !d.files || a.running) return;
  const busy = (d.job && d.job.running) || (d.render && d.render.running)
    || ui.aligning || ui.sending;
  if (busy) return;
  if (d.result) {
    if (a.error && a.errorKind === "align") {
      a.error = "";
      a.errorKind = "";
    }
    renderWork();
    return;
  }
  a.running = true;
  try {
    if (d.files.audio && !d.files.timings) {
      const sig = transcriptSig(d);
      if (sig && sig !== a.transcribeFor) {
        a.transcribeFor = sig;
        a.error = "";
        a.errorKind = "";
        renderWork();
        const res = await startTranscription({ auto: true });
        if (!res.ok) {
          a.error = t("err.transcribeFailed");
          a.errorKind = "transcribe";
        }
      }
      return;
    }
    if (d.files.timings && scriptsEligible(d)) {
      const sig = alignSig(d);
      if (sig && sig !== a.alignFor) {
        a.alignFor = sig;
        a.error = "";
        a.errorKind = "";
        renderWork();
        const res = await alignNow({ auto: true });
        if (res.ok) {
          a.error = "";
          a.errorKind = "";
          if (ui.step === 2) setStep(3);
        } else if (res.error && res.error !== "busy") {
          a.error = t("err.alignFailed");
          a.errorKind = "align";
        }
      }
      return;
    }
  } finally {
    a.running = false;
    renderWork();
    if (a.queued) {
      a.queued = false;
      scheduleAutoChain();
    }
  }
}

function refreshLanguageDependent() {
  if (!ui.data) return;
  renderEngineBadge(ui.data);
  renderSource(ui.data);
  renderScripts(ui.data);
  renderJob(ui.data.job);
  renderResult(ui.data.result);
  renderResolveStatus(ui.resolveStatus || ui.data.resolve);
  renderResolveMeta(ui.resolveMeta);
  renderRender(ui.data.render);
  renderWork();
  renderSourceChoice();
  renderDelivery();
  renderReflow(ui.reflow);
  renderTranscript();
  updateTranscribeButton();
  updateContinueButtons();
  updateLangChoice();
}

/* ------------------------------------------------------------------- theme */

function preferredTheme() {
  const stored = localStorage.getItem(THEME_KEY);
  if (stored === "light" || stored === "dark") return stored;
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark" : "light";
}

function applyTheme(theme) {
  ui.theme = theme === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = ui.theme;
  const player = $("#player");
  if (ui.wave && player) {
    drawWave(player.currentTime / Math.max(ui.wave.duration, 0.001));
  }
}

function setTheme(theme) {
  localStorage.setItem(THEME_KEY, theme === "dark" ? "dark" : "light");
  applyTheme(theme);
}

function toggleTheme() {
  setTheme(ui.theme === "dark" ? "light" : "dark");
}

/* ------------------------------------------------------------------- steps */

function setStep(n) {
  const num = Math.max(1, Math.min(3, Number(n) || 1));
  ui.step = num;
  $$("#stepper .step").forEach((b) => {
    const s = Number(b.dataset.step);
    b.classList.toggle("active", s === num);
    b.classList.toggle("done", s < num);
  });
  $$("[data-panel]").forEach((p) => {
    p.classList.toggle("active", Number(p.dataset.panel) === num);
  });
  window.scrollTo({ top: 0, behavior: "smooth" });
  if (num === 1 || num === 3) refreshResolve();
  if (num === 3) {
    setupPlayer();
    applyCueFilter();
    renderDelivery();
  }
  if (num >= 2) scheduleAutoChain();
  updateContinueButtons();
}

/* ------------------------------------------------------------------ render */

function renderEngineBadge(d) {
  const engine = d.engine || {};
  const w = engine.whisper || {};
  const badge = $("#engine-badge");
  if (!badge) return;
  if (engine.autosubs) {
    badge.textContent = engine.autosubs.includes("/")
      ? t("engine.found") : t("engine.ready");
    badge.className = "badge ok";
    badge.title = engine.autosubs;
  } else if (w.binary && w.models && w.models.length) {
    badge.textContent = t("engine.whisperReady");
    badge.className = "badge ok";
    badge.title = t("engine.whisperOnlyTitle");
  } else {
    badge.textContent = t("engine.missing");
    badge.className = "badge warn";
    badge.title = t("engine.noneTitle");
  }
}

function currentEngineKind(d) {
  const sel = $("#engine");
  const choice = sel ? sel.value : "auto";
  const e = (d && d.engine) || {};
  const w = e.whisper || {};
  if (choice === "whisper") return "whisper";
  if (choice === "autosubs") return "autosubs";
  if (e.autosubs) return "autosubs";
  if (w.binary && w.models && w.models.length) return "whisper";
  return "autosubs";
}

function applyEngineChoice(d) {
  const e = (d && d.engine) || {};
  const w = e.whisper || {};
  const sel = $("#engine");
  if (sel) {
    if (!sel.dataset.ready) {
      sel.dataset.ready = "1";
      const stored = localStorage.getItem(ENGINE_KEY);
      if (stored === "auto" || stored === "autosubs" || stored === "whisper") {
        sel.value = stored;
      }
    }
  }
  const kind = currentEngineKind(d);
  const model = $("#model");
  if (!model) return;
  const models = w.models || [];
  const sig = kind + ":" + (kind === "whisper"
    ? models.map((m) => m.name).join(",") : "autosubs");
  if (model.dataset.sig === sig) return;
  const prev = model.value;
  model.dataset.sig = sig;
  model.replaceChildren();
  if (kind === "whisper") {
    if (!models.length) {
      const opt = el("option", "", t("s1.noModel"));
      opt.value = "";
      model.append(opt);
      model.disabled = true;
      return;
    }
    model.disabled = false;
    const names = models.map((m) => m.name);
    models.forEach((m) => {
      const opt = el("option", "", m.name);
      opt.value = m.name;
      opt.title = m.path;
      if (prev === m.name
          || (!names.includes(prev) && w.default === m.name)) {
        opt.selected = true;
      }
      model.append(opt);
    });
  } else {
    model.disabled = !e.autosubs;
    AUTOSUBS_MODELS.forEach((name) => {
      const opt = el("option", "", name);
      opt.value = name;
      if (prev === name
          || (!AUTOSUBS_MODELS.includes(prev) && name === "large-v3-turbo")) {
        opt.selected = true;
      }
      model.append(opt);
    });
  }
}

function render(data) {
  if (data) ui.data = data;
  const d = ui.data;
  if (!d) return;

  const sig = resultSig(d.result);
  if (sig !== ui.resultSig) {
    ui.resultSig = sig;
    ui.exported = [];
    ui.sentSig = "";
  }

  renderEngineBadge(d);
  const about = $("#about-version");
  if (about) about.textContent = "v" + d.version;

  bindValue("#audio-path", d.paths.audio);
  bindValue("#timings-path", d.paths.timings);
  bindValue("#primary-path", d.paths.primary);
  bindValue("#secondary-path", d.paths.secondary);
  bindValue("#outdir-path", d.outdir);

  const opts = d.options || {};
  bindValue("#opt-offset", opts.offset);
  bindValue("#opt-min-dur", opts.min_dur);
  bindValue("#opt-gap", opts.gap);
  bindValue("#opt-hold", opts.hold);
  bindValue("#opt-linger", opts.linger);
  bindValue("#reflow-max-primary", opts.max_primary);
  bindValue("#reflow-max-secondary", opts.max_secondary);
  bindValue("#reflow-min-len", opts.min_len);

  renderSource(d);
  renderScripts(d);
  renderJob(d.job);
  renderResult(d.result);
  renderResolveStatus(d.resolve);
  renderResolveMeta(ui.resolveMeta);
  renderRender(d.render);
  renderSourceChoice();
  renderDelivery();
  renderWork();
  updateContinueButtons();
  renderTranscript();
  if ($("#transcript-editor") && $("#transcript-editor").open) loadTranscript();
  updateTranscribeButton();
  scheduleAutoChain();
}

function bindValue(sel, value) {
  const input = $(sel);
  if (!input) return;
  if (document.activeElement === input) return;
  const text = value === null || value === undefined ? "" : String(value);
  if (input.value !== text) input.value = text;
}

function renderSource(d) {
  const audio = d.files.audio;
  const kind = $("#audio-kind");
  if (audio) {
    kind.textContent = audio.kind === "video" ? t("kind.video") : t("kind.audio");
    kind.className = "pill ok";
    $("#audio-meta").textContent =
      `${audio.name} · ${humanBytes(audio.size)}` +
      (audio.kind ? "" : " · " + t("src.previewUnsupported")) +
      (d.audio_source ? " · " + t("src.fromTimeline") : "");
  } else {
    kind.textContent = d.paths.audio ? t("kind.missing") : t("kind.none");
    kind.className = "pill" + (d.paths.audio ? " bad" : "");
    $("#audio-meta").textContent = d.paths.audio
      ? t("src.audioGone")
      : t("src.noFile");
  }

  const timings = d.files.timings;
  const tstate = $("#timings-state");
  if (timings) {
    tstate.textContent = t("kind.ready");
    tstate.className = "pill ok";
    $("#timings-meta").textContent = `${timings.name} · ${humanBytes(timings.bytes)}`;
  } else {
    tstate.textContent = d.paths.timings ? t("kind.missing") : t("kind.none");
    tstate.className = "pill" + (d.paths.timings ? " bad" : "");
    $("#timings-meta").textContent = d.paths.timings
      ? t("src.timingsGone")
      : t("src.timingsNone");
  }

  applyEngineChoice(d);

  const rsrc = $("#resolve-source-meta");
  if (rsrc) {
    if (d.audio_source) {
      rsrc.hidden = false;
      rsrc.textContent = t("src.timelineLoaded", {
        offset: Number(d.audio_source.offset_seconds || 0).toFixed(2),
      });
    } else {
      rsrc.hidden = true;
      rsrc.textContent = "";
    }
  }
}

function renderScripts(d) {
  const p = d.files.primary;
  const s = d.files.secondary;
  const pPill = $("#primary-lines");
  const sPill = $("#secondary-lines");

  if (p) {
    pPill.textContent = t("script.lines", { n: p.lines });
    pPill.className = "pill ok";
    $("#primary-meta").textContent = `${p.name} · ${humanBytes(p.bytes)} · ` +
      (p.cjk ? t("script.cjk") : t("script.space"));
  } else {
    pPill.textContent = "—";
    pPill.className = "pill";
    $("#primary-meta").textContent = d.paths.primary
      ? t("script.notFound") : t("script.none");
  }
  if (s) {
    sPill.textContent = t("script.lines", { n: s.lines });
    sPill.className = "pill ok";
    $("#secondary-meta").textContent = `${s.name} · ${humanBytes(s.bytes)} · ` +
      (s.cjk ? t("script.cjk") : t("script.space"));
  } else {
    sPill.textContent = "—";
    sPill.className = "pill";
    $("#secondary-meta").textContent = d.paths.secondary
      ? t("script.notFound") : t("script.none");
  }

  const status = $("#pair-status");
  status.className = "pair-status";
  if (!p) {
    status.textContent = t("script.pairBoth");
  } else if (d.paths.secondary && !s) {
    status.classList.add("bad");
    status.textContent = t("script.pairMissingSecondary");
  } else if (!s) {
    status.classList.add("ok");
    status.textContent = t("script.pairSingle", { a: p.lines });
  } else if (p.lines === s.lines) {
    status.classList.add("ok");
    status.textContent = t("script.pairOk", { a: p.lines, b: s.lines });
  } else {
    status.classList.add("bad");
    status.textContent = t("script.pairBad", { a: p.lines, b: s.lines });
  }
}

function renderJob(job) {
  const log = $("#job-log");
  if (!job || (!job.running && (!job.lines || !job.lines.length))) {
    log.hidden = true;
    return;
  }
  log.hidden = false;
  const state = $("#job-state");
  if (job.running) {
    state.textContent = t("job.running");
    state.className = "pill";
  } else if (job.exit_code === 0) {
    state.textContent = t("job.done");
    state.className = "pill ok";
  } else {
    state.textContent = t("job.exit", { n: job.exit_code });
    state.className = "pill bad";
  }
  const pre = $("#job-log-lines");
  const text = (job.lines || []).join("\n");
  pre.textContent = text;
  pre.scrollTop = pre.scrollHeight;
  if (job.json_ready && !$("#timings-path").value) {
    bindValue("#timings-path", job.json_path);
  }
}

function updateTranscribeButton() {
  const d = ui.data;
  const btn = $("#transcribe-btn");
  if (!d) return;
  const running = d.job && d.job.running;
  const e = d.engine || {};
  const w = e.whisper || {};
  const hasWhisper = Boolean(w.binary && w.models && w.models.length && w.ffmpeg);
  const sel = $("#engine");
  const choice = sel ? sel.value : "auto";
  let engineReady;
  if (choice === "whisper") engineReady = hasWhisper;
  else if (choice === "autosubs") engineReady = Boolean(e.autosubs);
  else engineReady = Boolean(e.autosubs) || hasWhisper;
  const ready = engineReady && Boolean(d.files.audio);
  btn.disabled = running || !ready;
  btn.textContent = running ? t("transcribe.running") : t("transcribe.idle");
}

/* -------------------------------------------------------------- diagnostics */

function renderResult(result) {
  ui.cues = result ? result.cues : [];
  const pill = $("#align-state");
  if (result) {
    pill.textContent = t("result.cues", { n: result.summary.cues });
    pill.className = "pill ok";
  } else {
    pill.textContent = t("result.notRun");
    pill.className = "pill";
  }
  renderDiagnostics(result);
  renderCues();
  updateStale();
  if (result) setupPlayer();
}

function stat(label, value, kind = "") {
  const box = el("div", "stat" + (kind ? " " + kind : ""));
  box.append(el("div", "v", String(value)), el("div", "k", label));
  return box;
}

function renderDiagnostics(result) {
  const wrap = $("#diagnostics");
  wrap.replaceChildren();
  if (!result) {
    wrap.append(el("p", "meta", t("diag.empty")));
    return;
  }
  const s = result.summary;
  const counts = s.counts || {};
  const grid = el("div", "stat-grid");
  grid.append(
    stat(t("diag.cues"), s.cues),
    stat(t("diag.matched"), s.match_pct + "%", s.match_pct >= 85 ? "good" : "warn"),
    stat(t("diag.tooFast"), counts["reading-speed"] || 0,
         counts["reading-speed"] ? "warn" : ""),
    stat(t("diag.overLimit"), counts["over-limit"] || 0,
         counts["over-limit"] ? "warn" : ""),
  );
  wrap.append(grid);

  const metaKey = s.transcript_kind === "word" ? "diag.metaWord" : "diag.metaSegment";
  wrap.append(el("p", "meta", t(metaKey, {
    words: s.script_tokens,
    pauses: s.pauses_bridged,
  })));

  if (s.warnings && s.warnings.length) {
    const list = el("div", "warnings");
    s.warnings.forEach((w) => list.append(el("div", "warning-item", warningText(w, s))));
    wrap.append(list);
  }
}

function warningText(w, s) {
  const counts = s.counts || {};
  const grab = (re) => {
    const m = (w.text || "").match(re);
    return m ? m[1] : "";
  };
  switch (w.code) {
    case "low-match":
      return t("warn.lowMatch", { pct: s.match_pct });
    case "flicker":
      return t("warn.flicker", {
        n: s.flicker_risks != null ? s.flicker_risks : grab(/(\d+) cue/),
      });
    case "reading-speed":
      return t("warn.readingSpeed", {
        n: counts["reading-speed"] || 0,
        cps: grab(/\((\d+) cps\)/),
      });
    case "over-limit":
      return t("warn.overLimit", { n: counts["over-limit"] || 0 });
    case "unmatched":
      return t("warn.unmatched", {
        n: Math.max(0, (s.script_tokens || 0) - (s.matched || 0)),
      });
    default:
      return w.text;
  }
}

function updateStale() {
  const d = ui.data;
  const banner = $("#stale-banner");
  if (!d || !d.result) {
    banner.hidden = true;
    ui.stale = false;
    renderDelivery();
    return;
  }
  const used = d.result.options || {};
  const now = d.options || {};
  const keys = ["offset", "min_dur", "gap", "hold", "linger",
                "max_primary", "max_secondary"];
  const dirty = keys.some((k) => Number(used[k]) !== Number(now[k]));
  banner.hidden = !dirty;
  ui.stale = dirty;
  renderDelivery();
}

/* ------------------------------------------------------------------- cues */

function cueMatches(cue) {
  if (ui.filter !== "all") {
    if (ui.filter === "flagged") {
      if (!cue.flags.length) return false;
    } else if (!cue.flags.some((f) => f.code === ui.filter)) {
      return false;
    }
  }
  if (ui.query) {
    const q = ui.query.toLowerCase();
    if (!cue.primary.toLowerCase().includes(q) &&
        !cue.secondary.toLowerCase().includes(q)) return false;
  }
  return true;
}

function cueTimeCell(cue, field) {
  const td = el("td", "c-time");
  const input = document.createElement("input");
  input.type = "number";
  input.step = "0.01";
  input.min = "0";
  input.className = "cue-time-input";
  input.value = Number(cue[field]).toFixed(2);
  input.dataset.field = field;
  const stop = (ev) => ev.stopPropagation();
  input.addEventListener("click", stop);
  input.addEventListener("mousedown", stop);
  input.addEventListener("change", () => commitCueTime(input, cue));
  td.append(input);
  return td;
}

async function commitCueTime(input, cue) {
  const field = input.dataset.field;
  const value = Number(input.value);
  const start = field === "start" ? value : cue.start;
  const end = field === "end" ? value : cue.end;
  if (!isFinite(value) || start < 0 || end <= start) {
    input.value = Number(cue[field]).toFixed(2);
    toast(t("s3.cueInvalid"), "error");
    return;
  }
  input.disabled = true;
  try {
    const d = await api("/api/cue", {
      method: "POST",
      body: { n: cue.n, start, end },
    });
    render(d.state);
    toast(t("s3.cueSaved"));
  } catch (err) {
    input.value = Number(cue[field]).toFixed(2);
    toast(err.message, "error");
  } finally {
    if (input.isConnected) input.disabled = false;
  }
}

function cueTextCell(cue, field) {
  const td = el("td", field === "primary" ? "primary-text" : "secondary-text");
  const span = el("span", "cue-text", cue[field] || "");
  span.title = t("s3.cueEditHint");
  span.addEventListener("dblclick", (ev) => {
    ev.stopPropagation();
    beginCueTextEdit(td, span, cue, field);
  });
  td.append(span);
  return td;
}

function beginCueTextEdit(td, span, cue, field) {
  const input = document.createElement("input");
  input.type = "text";
  input.className = "cue-text-input";
  input.value = cue[field] || "";
  input.spellcheck = false;
  const stop = (ev) => ev.stopPropagation();
  input.addEventListener("click", stop);
  input.addEventListener("dblclick", stop);
  input.addEventListener("mousedown", stop);
  let done = false;
  const finish = async (commit) => {
    if (done) return;
    done = true;
    const value = input.value.trim();
    if (!commit || value === (cue[field] || "")) {
      td.replaceChildren(span);
      return;
    }
    input.disabled = true;
    try {
      const body = { n: cue.n };
      body[field] = value;
      const d = await api("/api/cue", { method: "POST", body });
      render(d.state);
      toast(t("s3.cueTextSaved"));
    } catch (err) {
      toast(err.message, "error");
      td.replaceChildren(span);
    }
  };
  input.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      input.blur();
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      finish(false);
    }
  });
  input.addEventListener("blur", () => finish(true));
  td.replaceChildren(input);
  input.focus();
  input.select();
}

function renderCues() {
  const body = $("#cue-body");
  body.replaceChildren();
  const list = ui.cues.filter(cueMatches);

  list.forEach((cue) => {
    const tr = document.createElement("tr");
    tr.dataset.n = cue.n;
    if (ui.active === cue.n) tr.classList.add("active");
    if (cue.flags.length) tr.classList.add("has-flags");

    tr.append(
      el("td", "c-num", cue.n),
      cueTimeCell(cue, "start"),
      cueTimeCell(cue, "end"),
      el("td", "c-dur", cue.dur.toFixed(2)),
      cueTextCell(cue, "primary"),
      cueTextCell(cue, "secondary"),
    );

    const flags = el("td", "c-flags");
    cue.flags.forEach((f) => {
      const prefix = f.track === "secondary" ? t("flag.secondPrefix") : "";
      const badge = el("span", "flag " + f.code, prefix + flagLabel(f));
      badge.title = f.code + (f.track ? " (" + f.track + ")" : "");
      flags.append(badge);
    });
    if (cue.cps != null) {
      tr.title = t("flag.tooltip", { cps: cue.cps, dur: cue.dur.toFixed(2) });
    }
    tr.append(flags);
    tr.addEventListener("click", () => seekToCue(cue));
    body.append(tr);
  });

  $("#table-empty").hidden = list.length > 0;
  $("#table-empty").textContent = ui.cues.length
    ? t("cue.noMatch")
    : t("cue.alignFirst");
  $("#cue-count").textContent = ui.cues.length
    ? t("cue.count", { shown: list.length, total: ui.cues.length })
    : t("result.cues", { n: 0 });
}

function flagLabel(f) {
  const nums = (f.label || "").match(/-?\d+(?:\.\d+)?/);
  const n = nums ? nums[0] : "";
  switch (f.code) {
    case "over-limit":
      return t("flag.chars", { n });
    case "reading-speed":
      return t("flag.cps", { n });
    case "too-short":
      return t("flag.seconds", { n });
    case "dangling": {
      const m = (f.label || "").match(/“(.+?)”/);
      return t("flag.endsOn", { word: m ? m[1] : (f.label || "") });
    }
    default:
      return f.label;
  }
}

function applyCueFilter() {
  ui.query = $("#cue-search").value.trim();
  ui.filter = $("#cue-filter").value;
  renderCues();
}

function seekToCue(cue) {
  const player = $("#player");
  setActiveCue(cue, true);
  if (player) {
    try {
      player.currentTime = Math.max(0, cue.start + 0.01);
      player.play().catch(() => {});
    } catch (err) { /* ignore */ }
  }
}

function setActiveCue(cue, scroll = false) {
  if (ui.active === cue.n) return;
  ui.active = cue.n;
  $$("#cue-body tr").forEach((tr) => {
    tr.classList.toggle("active", Number(tr.dataset.n) === cue.n);
  });
  const overlay = $("#player-cue");
  overlay.classList.remove("empty");
  overlay.replaceChildren(
    el("span", "primary", cue.primary),
    el("span", "second", cue.secondary),
  );
  if (scroll) {
    const row = $(`#cue-body tr[data-n="${cue.n}"]`);
    if (row) row.scrollIntoView({ block: "nearest" });
  }
}

function clearActiveCue() {
  ui.active = -1;
  $$("#cue-body tr.active").forEach((tr) => tr.classList.remove("active"));
  const overlay = $("#player-cue");
  overlay.classList.add("empty");
  overlay.textContent = t("cue.none");
}

function updateActiveCue(time) {
  let found = null;
  for (const cue of ui.cues) {
    if (time >= cue.start && time < cue.end) { found = cue; break; }
    if (cue.start > time) break;
  }
  if (found) setActiveCue(found);
  else if (ui.active !== -1) clearActiveCue();
}

/* ----------------------------------------------------------------- player */

function setupPlayer() {
  const d = ui.data;
  const wrap = $("#player-wrap");
  const media = d && d.files.audio;
  if (!media) {
    if (ui.playerKey !== null) {
      ui.playerKey = null;
      ui.player = null;
      wrap.replaceChildren(el("div", "player-empty", t("s3.playerEmpty")));
      $("#wave-wrap").hidden = true;
      clearActiveCue();
    }
    return;
  }
  const key = media.path + ":" + media.mtime;
  if (ui.playerKey === key && $("#player")) return;
  ui.playerKey = key;
  wrap.replaceChildren();
  const tag = media.kind === "video" ? "video" : "audio";
  const player = document.createElement(tag);
  player.id = "player";
  player.controls = true;
  player.preload = "metadata";
  player.src = "/api/media?file=audio&v=" + encodeURIComponent(media.mtime);
  wrap.append(player);
  ui.player = player;
  player.addEventListener("timeupdate", onTime);
  player.addEventListener("loadedmetadata", onTime);
  player.addEventListener("play", onTime);
  setupWave(media, player);
  clearActiveCue();
}

let lastWaveDraw = 0;
function onTime() {
  const player = $("#player");
  if (!player) return;
  if (ui.wave) {
    const now = performance.now();
    if (now - lastWaveDraw > 100) {
      lastWaveDraw = now;
      drawWave(player.currentTime / Math.max(ui.wave.duration, 0.001));
    }
  }
  updateActiveCue(player.currentTime);
}

async function setupWave(media, player) {
  const wrap = $("#wave-wrap");
  const canvas = $("#waveform");
  ui.wave = null;
  canvas.onclick = null;
  if (media.kind !== "audio" || media.size > 90 * 1024 * 1024) {
    wrap.hidden = true;
    return;
  }
  wrap.hidden = false;
  try {
    const res = await fetch("/api/media?file=audio&v=" + encodeURIComponent(media.mtime));
    if (!res.ok) throw new Error("media fetch failed");
    const buf = await res.arrayBuffer();
    const Ctx = window.AudioContext || window.webkitAudioContext;
    const ctx = new Ctx();
    const audio = await ctx.decodeAudioData(buf);
    ctx.close();
    const data = audio.getChannelData(0);
    const buckets = 900;
    const step = Math.max(1, Math.floor(data.length / buckets));
    const peaks = [];
    for (let i = 0; i < buckets; i++) {
      let min = 1, max = -1;
      const off = i * step;
      for (let j = 0; j < step; j += 24) {
        const v = data[off + j] || 0;
        if (v < min) min = v;
        if (v > max) max = v;
      }
      peaks.push([min, max]);
    }
    ui.wave = { peaks, duration: audio.duration };
    drawWave(0);
    canvas.onclick = (ev) => {
      const rect = canvas.getBoundingClientRect();
      const ratio = (ev.clientX - rect.left) / rect.width;
      player.currentTime = Math.max(0, Math.min(audio.duration - 0.05,
        ratio * audio.duration));
      player.play().catch(() => {});
    };
  } catch (err) {
    wrap.hidden = true;
  }
}

function drawWave(progress) {
  const canvas = $("#waveform");
  if (!ui.wave || !canvas) return;
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const g = canvas.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const peaks = ui.wave.peaks;
  const bw = w / peaks.length;
  const styles = getComputedStyle(document.documentElement);
  const playedColor = styles.getPropertyValue("--wave-played").trim() || "#c2410c";
  const idleColor = styles.getPropertyValue("--wave-idle").trim() || "#dcdcd6";
  const headColor = styles.getPropertyValue("--wave-head").trim() || "#141414";
  for (let i = 0; i < peaks.length; i++) {
    const [min, max] = peaks[i];
    const y1 = (1 - max) * h / 2;
    const y2 = (1 - min) * h / 2;
    g.fillStyle = (i / peaks.length) <= progress ? playedColor : idleColor;
    g.fillRect(i * bw, y1, Math.max(1, bw - 0.5), Math.max(1, y2 - y1));
  }
  const x = Math.min(w, Math.max(0, progress * w));
  g.fillStyle = headColor;
  g.fillRect(x, 0, 1, h);
}

/* ------------------------------------------------------------------ reflow */

async function previewReflow() {
  const values = reflowValues();
  try {
    await saveOptions({
      max_primary: values.max_primary,
      max_secondary: values.max_secondary,
      min_len: values.min_len,
    }, true);
    const d = await api("/api/reflow", {
      method: "POST",
      body: { dry_run: true, ...values },
    });
    ui.reflow = d.reflow;
    renderReflow(d.reflow);
    render(d.state);
    toast(t("reflow.previewReady"));
  } catch (err) {
    toast(err.message, "error");
  }
}

async function applyReflow() {
  if (!confirm(t("reflow.confirm"))) {
    return;
  }
  const values = reflowValues();
  const btn = $("#apply-btn");
  btn.disabled = true;
  try {
    await saveOptions({
      max_primary: values.max_primary,
      max_secondary: values.max_secondary,
      min_len: values.min_len,
    }, true);
    const d = await api("/api/reflow", {
      method: "POST",
      body: { dry_run: false, ...values },
    });
    render(d.state);
    renderReflow(d.reflow);
    ui.auto.alignFor = "";
    if (ui.auto.errorKind === "align") {
      ui.auto.error = "";
      ui.auto.errorKind = "";
    }
    renderWork();
    scheduleAutoChain();
    toast(t("reflow.applied"));
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
}

function reflowValues() {
  const num = (sel, fallback) => {
    const v = Number($(sel).value);
    return Number.isFinite(v) ? v : fallback;
  };
  return {
    max_primary: num("#reflow-max-primary", 42),
    max_secondary: num("#reflow-max-secondary", 20),
    min_len: num("#reflow-min-len", 18),
  };
}

function renderReflow(data) {
  if (!data) return;
  const summary = $("#reflow-summary");
  summary.replaceChildren();
  const b = data.before, a = data.after;
  const sb = data.secondary_before, sa = data.secondary_after;
  const chip = (label, before, after, unit = "") => {
    const box = el("div", "chip");
    box.append(el("span", "", label), el("b", "", `${before}${unit}`));
    if (before !== after) {
      box.append(el("span", "delta", `→ ${after}${unit}`));
    }
    return box;
  };
  summary.append(
    chip(t("reflow.primaryLines"), b.lines, a.lines),
    chip(t("reflow.overMax"), b.over_max, a.over_max),
    chip(t("reflow.dangling"), b.dangling, a.dangling),
    chip(t("reflow.secondLines"), sb.lines, sa.lines),
    chip(t("reflow.secondOverMax"), sb.over_max, sa.over_max),
  );

  const diff = $("#reflow-diff");
  diff.replaceChildren();
  diff.append(
    diffColumn(t("reflow.before"), data.primary.before, 120),
    diffColumn(t("reflow.after"), data.primary.after, 120, data.primary.before),
  );
}

function diffColumn(title, lines, limit, compareWith) {
  const col = el("div", "reflow-col");
  col.append(el("h4", "", t("reflow.columnTitle", { title, n: lines.length })));
  const body = el("div", "reflow-lines");
  lines.slice(0, limit).forEach((line, i) => {
    const row = el("div", "reflow-line");
    const changed = compareWith && compareWith[i] !== line;
    if (changed) row.classList.add("changed");
    row.append(el("span", "", String(i + 1)), el("span", "", line));
    body.append(row);
  });
  if (lines.length > limit) {
    body.append(el("div", "reflow-line",
      t("reflow.more", { n: lines.length - limit })));
  }
  col.append(body);
  return col;
}

/* ------------------------------------------------------------------- jobs */

function pollJob() {
  clearInterval(ui.jobTimer);
  const tick = async () => {
    try {
      const d = await api("/api/job");
      renderJob(d);
      if (d.state && ui.data) {
        ui.data.paths = d.state.paths;
        ui.data.files = d.state.files;
        ui.data.job = d.state.job;
        ui.data.result = d.state.result;
        ui.data.last_send = d.state.last_send;
        renderSource(ui.data);
        renderScripts(ui.data);
        updateTranscribeButton();
        renderWork();
      }
      if (!d.running) {
        clearInterval(ui.jobTimer);
        ui.jobTimer = null;
        const state = await api("/api/state");
        render(state);
        const timings = state.files && state.files.timings;
        if (d.exit_code === 0 && timings) {
          ui.auto.error = "";
          ui.auto.errorKind = "";
          toast(t("job.finished"));
          if (ui.step === 1) setStep(2);
          scheduleAutoChain();
        } else {
          ui.auto.error = t("err.transcribeFailed");
          ui.auto.errorKind = "transcribe";
          if (state.files && state.files.audio) {
            ui.auto.transcribeFor = transcriptSig(state);
          }
          renderWork();
          toast(t("job.failed"), "error");
        }
      }
    } catch (err) {
      clearInterval(ui.jobTimer);
      ui.jobTimer = null;
      ui.auto.error = t("err.transcribeFailed");
      ui.auto.errorKind = "transcribe";
      renderWork();
      toast(err.message, "error");
    }
  };
  ui.jobTimer = setInterval(tick, 900);
  tick();
}

async function startTranscription({ auto = false } = {}) {
  const d = ui.data;
  if (!d || !d.files || !d.files.audio) {
    if (!auto) toast(t("src.noFile"), "error");
    return { ok: false, error: "no audio" };
  }
  const btn = $("#transcribe-btn");
  if (btn) btn.disabled = true;
  try {
    const settings = autoSettings();
    const body = {
      engine: settings.engine,
      model: settings.model,
      lang: settings.lang,
      forced_alignment: settings.forced,
    };
    const res = await api("/api/transcribe", { method: "POST", body });
    render(res.state);
    renderJob(res.job);
    pollJob();
    return { ok: true };
  } catch (err) {
    if (!auto) toast(err.message, "error");
    return { ok: false, error: err.message };
  } finally {
    updateTranscribeButton();
  }
}

async function transcribe() {
  const d = ui.data;
  if (!d || !d.files || !d.files.audio) {
    toast(t("src.noFile"), "error");
    return;
  }
  ui.auto.error = "";
  ui.auto.errorKind = "";
  ui.auto.transcribeFor = transcriptSig(d);
  await startTranscription({ auto: false });
}

/* ---------------------------------------------------------------- alignment */

async function alignNow({ auto = false } = {}) {
  if (ui.aligning) return { ok: false, error: "busy" };
  const btn = $("#align-btn");
  const label = btn ? btn.textContent : "";
  ui.aligning = true;
  if (!auto && btn) {
    btn.disabled = true;
    btn.textContent = t("align.running");
  }
  renderWork();
  try {
    const d = await api("/api/align", { method: "POST" });
    render(d.state);
    const cues = d.result && d.result.summary ? d.result.summary.cues : 0;
    if (!auto) toast(t("align.done", { n: cues }));
    return { ok: true };
  } catch (err) {
    if (!auto) toast(err.message || t("err.alignFailed"), "error");
    return { ok: false, error: err.message };
  } finally {
    ui.aligning = false;
    if (btn) {
      btn.disabled = false;
      btn.textContent = label || t("s3.runAlign");
    }
    renderWork();
  }
}

async function runAlign() {
  const d = ui.data;
  if (!d) return;
  const sig = alignSig(d);
  ui.auto.alignFor = sig;
  ui.auto.error = "";
  ui.auto.errorKind = "";
  renderWork();
  const res = await alignNow({ auto: false });
  if (res.ok) {
    if (ui.step !== 3) setStep(3);
  } else if (res.error && res.error !== "busy") {
    ui.auto.error = t("err.alignFailed");
    ui.auto.errorKind = "align";
  }
  renderWork();
}

function retryWork() {
  const a = ui.auto;
  const kind = a.errorKind;
  a.error = "";
  a.errorKind = "";
  if (kind === "render") {
    renderWork();
    importAudio();
    return;
  }
  if (kind === "transcribe") {
    a.transcribeFor = "";
  } else if (kind === "align") {
    a.alignFor = "";
  }
  renderWork();
  scheduleAutoChain();
}

function openAdvancedForStep() {
  let target = "#advanced-source";
  if (ui.step === 2) target = "#advanced-scripts";
  else if (ui.step === 3) target = "#advanced-captions";
  const panel = $(target);
  if (panel) panel.open = true;
  const focus = ui.step === 1 ? "#transcribe-settings"
    : ui.step === 3 ? "#align-btn" : null;
  const node = focus ? $(focus) : null;
  if (node && node.scrollIntoView) {
    node.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
}

async function saveOptions(patch, silent) {
  try {
    const d = await api("/api/state", { method: "POST", body: { options: patch } });
    ui.data.options = d.options;
    ui.data.result = d.result;
    updateStale();
    if (!silent) toast(t("options.saved"));
    return d;
  } catch (err) {
    toast(err.message, "error");
    throw err;
  }
}

/* ------------------------------------------------------------------- paths */

function afterPathChange(key) {
  const a = ui.auto;
  if (key === "audio" || key === "timings") {
    a.transcribeFor = "";
    a.alignFor = "";
    a.error = "";
    a.errorKind = "";
  } else {
    a.alignFor = "";
    if (a.errorKind === "align") {
      a.error = "";
      a.errorKind = "";
    }
  }
}

async function setPath(key, value) {
  if (workBusy()) {
    toast(t("err.busy"), "error");
    return;
  }
  try {
    const d = await api("/api/state", { method: "POST", body: { paths: { [key]: value } } });
    afterPathChange(key);
    render(d);
    toast(t("path.selected", {
      name: basenameNoExt(value),
      key: t("path.key." + key),
    }));
    scheduleAutoChain();
  } catch (err) {
    toast(err.message, "error");
    try {
      const d = await api("/api/state");
      render(d);
    } catch (inner) { /* state fetch failed too */ }
  }
}

async function chooseFolder(path) {
  try {
    const d = await api("/api/state", { method: "POST", body: { outdir: path } });
    render(d);
    $("#browser-dialog").close();
    toast(t("path.outdirSet"));
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ------------------------------------------------------------------ export */

function renderExport(d) {
  if (!d) return;
  const out = $("#outdir-path");
  if (document.activeElement !== out) out.value = d.outdir || "";

  const ex = d.export || { mode: "all", media_name: true };
  const modeSel = $("#export-mode");
  if (modeSel && document.activeElement !== modeSel) {
    modeSel.value = ex.mode || "all";
  }
  const mediaBox = $("#export-media-name");
  if (mediaBox && document.activeElement !== mediaBox) {
    mediaBox.checked = Boolean(ex.media_name);
  }
  const chosen = ex.formats || ["srt"];
  $$(".export-format").forEach((box) => {
    box.checked = chosen.includes(box.value);
  });

  const list = $("#export-files");
  list.replaceChildren();
  const files = ui.exported.length ? ui.exported : expectedFiles(d);
  files.forEach((item) => {
    const path = typeof item === "string" ? item : item.path;
    const name = typeof item === "string" ? item.split(/[\\/]/).pop() : item.name;
    const li = el("li", ui.exported.length ? "" : "muted");
    li.append(el("span", "", name));
    if (ui.exported.length) {
      const btn = el("button", "btn ghost small reveal", t("export.reveal"));
      btn.addEventListener("click", () => reveal(path));
      li.append(btn);
    } else {
      li.append(el("span", "size", t("export.notWritten")));
    }
    list.append(li);
  });
  const meta = $("#export-meta");
  if (ui.exported.length) {
    meta.textContent = t("export.written", { n: ui.exported.length, dir: d.outdir });
  } else if (d.result && !ui.stale) {
    meta.textContent = t("export.ready");
  } else if (d.result && ui.stale) {
    meta.textContent = t("s3.stale");
  } else {
    meta.textContent = t("export.first");
  }
  const ready = Boolean(d.result) && !ui.stale;
  const btn = $("#export-btn");
  if (btn) {
    btn.disabled = !ready;
    btn.className = ready && !timelineReady() ? "btn primary" : "btn";
  }
  const adv = $("#export-advanced-btn");
  if (adv) adv.disabled = !ready;
  const open = $("#export-open-folder");
  if (open) open.hidden = !ui.exported.length;
}

function expectedFiles(d) {
  const ex = d.export || {};
  const mode = ex.mode || "all";
  const formats = (ex.formats && ex.formats.length) ? ex.formats : ["srt"];
  const media = d.files && d.files.audio;
  const names = [];
  if (ex.media_name && media && mode !== "all") {
    formats.forEach((fmt) => names.push(basenameNoExt(media.path) + "." + fmt));
    return names;
  }
  if (mode === "bilingual") {
    formats.forEach((fmt) => names.push("bilingual." + fmt));
    return names;
  }
  if (mode === "primary") {
    const stem = d.paths.primary ? basenameNoExt(d.paths.primary) : "primary";
    formats.forEach((fmt) => names.push(stem + "." + fmt));
    return names;
  }
  if (mode === "secondary") {
    const stem = d.paths.secondary ? basenameNoExt(d.paths.secondary) : "secondary";
    formats.forEach((fmt) => names.push(stem + "." + fmt));
    return names;
  }
  formats.forEach((fmt) => {
    if (d.paths.primary) names.push(basenameNoExt(d.paths.primary) + "." + fmt);
    if (d.paths.secondary) names.push(basenameNoExt(d.paths.secondary) + "." + fmt);
    names.push("bilingual." + fmt);
  });
  names.push("timing_report.csv");
  return names;
}

function chosenFormats() {
  const out = $$(".export-format").filter((box) => box.checked).map((box) => box.value);
  return out.length ? out : ["srt"];
}

async function setExportChoice(patch) {
  try {
    const d = await api("/api/state", { method: "POST", body: { export: patch } });
    ui.exported = [];
    render(d);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function exportFiles(payload, btn) {
  if (!ui.data || !ui.data.result) return;
  const primary = $("#export-btn");
  const adv = $("#export-advanced-btn");
  if (primary) primary.disabled = true;
  if (adv) adv.disabled = true;
  try {
    const d = await api("/api/export", { method: "POST", body: payload });
    ui.exported = d.files || [];
    render(d.state);
    toast(t("export.done", { n: ui.exported.length }));
  } catch (err) {
    toast(err.message, "error");
  } finally {
    renderExport(ui.data);
  }
}

function exportPrimary() {
  if (!ui.data || !ui.data.result || ui.stale) return;
  exportFiles({ mode: "all" }, $("#export-btn"));
}

function exportAdvanced() {
  const mediaBox = $("#export-media-name");
  exportFiles({
    outdir: $("#outdir-path").value.trim(),
    mode: $("#export-mode").value,
    media_name: mediaBox ? mediaBox.checked : false,
    formats: chosenFormats(),
  }, $("#export-advanced-btn"));
}

function revealOutFolder() {
  if (ui.data && ui.data.outdir) reveal(ui.data.outdir);
}

async function reveal(path) {
  try {
    await api("/api/reveal", { method: "POST", body: { path } });
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ---------------------------------------------------------------- transcript */

function renderTranscript() {
  const body = $("#transcript-body");
  if (!body) return;
  const empty = $("#transcript-empty");
  const count = $("#transcript-count");
  const units = (ui.transcript && ui.transcript.units) || [];
  body.replaceChildren();
  if (count) {
    count.textContent = units.length
      ? t("s1.transcriptCount", { n: units.length }) : "—";
    count.className = "pill" + (units.length ? " ok" : "");
  }
  if (!units.length) {
    empty.hidden = false;
    return;
  }
  empty.hidden = true;
  units.forEach((unit, i) => {
    const tr = document.createElement("tr");
    tr.append(
      el("td", "c-num", i + 1),
      transcriptTimeCell(unit.start),
      transcriptTimeCell(unit.end),
      transcriptTextCell(unit.text),
    );
    body.append(tr);
  });
}

function transcriptTimeCell(value) {
  const td = el("td", "c-time");
  const input = document.createElement("input");
  input.type = "number";
  input.step = "0.01";
  input.min = "0";
  input.className = "t-time";
  input.value = Number(value).toFixed(3);
  td.append(input);
  return td;
}

function transcriptTextCell(value) {
  const td = el("td", "t-text");
  const input = document.createElement("input");
  input.type = "text";
  input.className = "t-text-input";
  input.value = value;
  input.spellcheck = false;
  td.append(input);
  return td;
}

async function loadTranscript(force = false) {
  const path = ui.data && ui.data.paths ? ui.data.paths.timings : "";
  if (!path) {
    ui.transcript = null;
    ui.transcriptLoaded = "";
    renderTranscript();
    return;
  }
  if (!force && ui.transcript && ui.transcriptLoaded === path) {
    renderTranscript();
    return;
  }
  try {
    const d = await api("/api/transcript");
    ui.transcript = { units: d.units, kind: d.kind };
    ui.transcriptLoaded = d.path;
    renderTranscript();
  } catch (err) {
    ui.transcript = null;
    ui.transcriptLoaded = "";
    renderTranscript();
    const meta = $("#transcript-meta");
    if (meta) meta.textContent = err.message;
  }
}

async function applyTranscript() {
  if (ui.transcriptBusy) return;
  const rows = $$("#transcript-body tr");
  if (!rows.length) return;
  const units = rows.map((tr) => {
    const inputs = tr.querySelectorAll("input");
    return {
      start: Number(inputs[0].value),
      end: Number(inputs[1].value),
      text: inputs[2].value,
    };
  });
  const btn = $("#transcript-apply");
  const label = btn.textContent;
  ui.transcriptBusy = true;
  btn.disabled = true;
  btn.textContent = t("s1.transcriptSaving");
  try {
    const saved = await api("/api/transcript", { method: "POST", body: { units } });
    render(saved.state);
    ui.transcriptLoaded = "";
    const meta = $("#transcript-meta");
    if (meta) meta.textContent = (saved.path || "").split(/[\\/]/).pop();
    toast(t("s1.transcriptSaved"));
    ui.auto.error = "";
    ui.auto.errorKind = "";
    const res = await alignNow({ auto: true });
    if (ui.data) {
      ui.auto.alignFor = alignSig(ui.data);
      if (!res.ok && res.error !== "busy") {
        ui.auto.error = t("err.alignFailed");
        ui.auto.errorKind = "align";
        renderWork();
      }
    }
    await loadTranscript(true);
  } catch (err) {
    toast(err.message, "error");
  } finally {
    ui.transcriptBusy = false;
    btn.disabled = false;
    btn.textContent = label;
  }
}

/* ------------------------------------------------------------------ Resolve */

function refreshResolve(force) {
  const now = Date.now();
  if (!force && now - ui.resolveAt < 4000) return;
  ui.resolveAt = now;
  api("/api/resolve/status").then((d) => {
    ui.resolveStatus = d.resolve;
    renderResolveStatus(d.resolve);
    if (d.resolve.available) loadTimeline();
    else {
      ui.resolveMeta = null;
      renderResolveMeta(null);
    }
  }).catch(() => {
    ui.resolveStatus = { available: false, checked: true, error: "unreachable" };
    ui.resolveMeta = null;
    renderResolveStatus(ui.resolveStatus);
    renderResolveMeta(null);
  });
}

async function loadTimeline() {
  try {
    const d = await api("/api/resolve/timeline");
    ui.resolveMeta = d.timeline;
    renderResolveStatus({ ...(ui.resolveStatus || {}), available: true });
    renderResolveMeta(d.timeline);
    if (d.state) render(d.state);
  } catch (err) {
    ui.resolveMeta = null;
    renderResolveMeta(null);
    const noTimeline = /timeline/i.test(err.message || "");
    renderResolveStatus({
      ...(ui.resolveStatus || {}),
      available: noTimeline,
      checked: true,
      error: noTimeline ? "" : err.message,
    });
  }
}

function renderResolveStatus(st) {
  const pill = $("#resolve-state");
  if (!pill || !st) return;
  ui.resolveStatus = st;
  pill.title = st.error || "";
  if (st.available) {
    const name = [st.product, st.version].filter(Boolean).join(" ");
    pill.textContent = name || t("resolve.running");
    pill.className = "pill ok";
  } else if (!st.checked) {
    pill.textContent = t("resolve.checking");
    pill.className = "pill";
  } else {
    pill.textContent = t("resolve.offlineShort");
    pill.className = "pill warn";
  }
  renderSourceChoice();
  renderDelivery();
}

function renderResolveMeta(info) {
  const meta = $("#resolve-timeline-meta");
  const select = $("#resolve-audio-track");
  const btn = $("#resolve-import-btn");
  const audioBlock = $("#timeline-audio-block");
  if (!meta || !select) return;

  if (!info) {
    meta.textContent = t("resolve.offline");
    meta.className = "meta";
    select.replaceChildren();
    select.dataset.sig = "";
    if (btn) btn.disabled = true;
    if (audioBlock) audioBlock.hidden = true;
    renderSendTrack(null);
    renderSourceChoice();
    renderDelivery();
    return;
  }

  meta.className = "meta";
  meta.textContent = t("resolve.timelineMeta", {
    timeline: info.timeline,
    fps: info.fps,
    tc: info.start_tc,
  });

  const names = info.audio_track_names || [];
  if (audioBlock) audioBlock.hidden = false;
  const rendering = Boolean(ui.data && ui.data.render && ui.data.render.running);
  if (btn) btn.disabled = !names.length || rendering;

  const sig = names.join("\u0001");
  const keep = select.dataset.sig === sig;
  const previous = new Set(Array.from(select.selectedOptions).map((o) => o.value));
  select.replaceChildren();
  names.forEach((name, i) => {
    const value = String(i + 1);
    const opt = el("option", "", `${i + 1}. ${name}`);
    opt.value = value;
    if (keep) opt.selected = previous.has(value);
    else opt.selected = (info.audio_enabled || [])[i] !== false;
    select.append(opt);
  });
  select.dataset.sig = sig;
  if (!Array.from(select.options).some((o) => o.selected) && select.options.length) {
    select.options[0].selected = true;
  }
  renderSendTrack(info);
  renderSourceChoice();
  renderDelivery();
}

function renderSendTrack(info) {
  const select = $("#send-track");
  if (!select) return;
  const current = select.value;
  select.replaceChildren();
  const fresh = el("option", "", t("s4.trackNew"));
  fresh.value = "new";
  select.append(fresh);
  (info && info.video_track_names || []).forEach((name, i) => {
    const opt = el("option", "", `${i + 1}. ${name}`);
    opt.value = String(i + 1);
    select.append(opt);
  });
  select.value = Array.from(select.options).some((o) => o.value === current)
    ? current : "new";
}

function renderRender(job) {
  const log = $("#render-log");
  if (!log) return;
  const active = job && (job.running || (job.phase && job.phase !== "idle"));
  log.hidden = !active;
  if (!active) return;
  const state = $("#render-state");
  const key = "render.phase." + (job.phase || "setup");
  state.textContent = t(key) + (job.running ? ` · ${job.progress}%` : "");
  state.className = "pill" + (job.phase === "done" ? " ok"
    : job.phase === "failed" ? " bad" : "");
  const pre = $("#render-log-lines");
  if (job.running) {
    pre.textContent = `${t("render.running")} ${job.progress}%`;
  } else if (job.phase === "done" && job.result) {
    const name = (job.result.path || "").split(/[\\/]/).pop();
    pre.textContent = t("s1.importSummary", {
      name, offset: (job.result.offset_seconds || 0).toFixed(2),
    });
  } else if (job.phase === "failed") {
    pre.textContent = job.error || t("render.failed");
  } else if (job.phase === "cancelled") {
    pre.textContent = t("render.cancelled");
  } else {
    pre.textContent = "";
  }
}

async function importAudio() {
  const btn = $("#resolve-import-btn");
  const tracks = Array.from($("#resolve-audio-track").selectedOptions)
    .map((o) => Number(o.value));
  if (btn) btn.disabled = true;
  try {
    const d = await api("/api/resolve/import-audio", {
      method: "POST",
      body: { audio_tracks: tracks, use_in_out: $("#resolve-use-inout").checked },
    });
    ui.auto.error = "";
    ui.auto.errorKind = "";
    render(d.state);
    renderRender(d.render);
    pollRender();
  } catch (err) {
    ui.auto.error = t("err.renderFailed", { err: err.message });
    ui.auto.errorKind = "render";
    if (btn) btn.disabled = !ui.resolveMeta;
    renderWork();
    toast(err.message, "error");
  }
}

function pollRender() {
  clearInterval(ui.renderTimer);
  const tick = async () => {
    try {
      const d = await api("/api/render");
      renderRender(d.render);
      if (d.state && ui.data) {
        ui.data = d.state;
        renderSource(ui.data);
        renderScripts(ui.data);
        renderResolveMeta(ui.resolveMeta);
        updateTranscribeButton();
      } else if (ui.data) {
        ui.data.render = d.render;
      }
      renderWork();
      if (!d.render.running) {
        clearInterval(ui.renderTimer);
        ui.renderTimer = null;
        const state = await api("/api/state");
        render(state);
        const phase = d.render.phase;
        if (phase === "done") {
          ui.auto.error = "";
          ui.auto.errorKind = "";
          toast(t("s1.importDone"));
          if (ui.step === 1) setStep(2);
          scheduleAutoChain();
        } else if (phase === "cancelled") {
          ui.auto.error = "";
          ui.auto.errorKind = "";
          toast(t("render.cancelled"));
        } else if (phase === "failed") {
          ui.auto.error = t("err.renderFailed", { err: d.render.error || t("render.failed") });
          ui.auto.errorKind = "render";
        }
        renderWork();
      }
    } catch (err) {
      clearInterval(ui.renderTimer);
      ui.renderTimer = null;
      if (ui.data) {
        ui.data.render = { ...(ui.data.render || {}), running: false, phase: "failed", error: err.message };
      }
      ui.auto.error = t("err.renderFailed", { err: err.message });
      ui.auto.errorKind = "render";
      renderWork();
      toast(err.message, "error");
    }
  };
  ui.renderTimer = setInterval(tick, 900);
  tick();
}

async function cancelRender() {
  try {
    const d = await api("/api/render/cancel", { method: "POST" });
    renderRender(d.render);
    renderWork();
  } catch (err) {
    toast(err.message, "error");
  }
}

function renderSend(d) {
  const title = $("#send-title");
  const btn = $("#send-btn");
  const meta = $("#send-meta");
  const box = $("#resolve-delivery");
  if (!title || !btn || !meta || !d) return;
  renderSendTrack(ui.resolveMeta);
  if (box) box.hidden = !timelineReady();
  const ready = Boolean(d.result) && !ui.stale;
  if (!d.result) {
    btn.disabled = true;
    btn.className = "btn";
    if (!ui.sending) btn.textContent = t("deliver.send");
    title.textContent = t("s4.sendIdle");
    title.className = "pill";
    meta.textContent = t("s4.sendNeedAlign");
    return;
  }
  const sentNow = Boolean(ui.resultSig) && ui.sentSig === ui.resultSig;
  btn.disabled = !ready || ui.sending || sentNow || !timelineReady();
  btn.className = ready && !sentNow ? "btn primary" : "btn";
  if (!ui.sending) btn.textContent = t("deliver.send");
  if (sentNow) {
    const last = d.last_send;
    title.textContent = t("deliver.sentDone");
    title.className = "pill ok";
    meta.textContent = last && last.sent
      ? t("s4.sent", { n: last.sent.placed })
      : t("deliver.sendHint");
  } else if (ui.sentSig && ui.sentSig !== ui.resultSig) {
    title.textContent = t("s4.sendReady");
    title.className = "pill";
    meta.textContent = t("deliver.sentAgain");
  } else {
    title.textContent = t("s4.sendReady");
    title.className = "pill";
    meta.textContent = t("deliver.sendHint");
  }
}

async function sendToResolve(payload, btn) {
  if (ui.sending) return;
  ui.sending = true;
  const label = btn ? btn.textContent : "";
  if (btn) {
    btn.disabled = true;
    btn.textContent = t("s4.sending");
  }
  try {
    const d = await api("/api/resolve/send", { method: "POST", body: payload });
    ui.sentSig = ui.resultSig;
    render(d.state);
    const sent = d.sent || {};
    if (sent.skipped) toast(t("s4.skipped", { n: sent.skipped }), "error");
    else if (sent.placed !== undefined) toast(t("s4.sent", { n: sent.placed }));
  } catch (err) {
    toast(err.message || t("s4.sendFailed"), "error");
  } finally {
    ui.sending = false;
    if (btn) btn.textContent = label;
    renderSend(ui.data);
    renderWork();
  }
}

function sendPrimary() {
  if (!ui.data || !ui.data.result || ui.stale) return;
  sendToResolve(
    { mode: "bilingual", track: "new", conflict: "new_track" },
    $("#send-btn"),
  );
}

function sendAdvanced() {
  const trackValue = $("#send-track").value;
  sendToResolve({
    mode: $("#send-mode").value,
    track: trackValue === "new" ? "new" : Number(trackValue),
    conflict: $("#send-conflict").value,
  }, $("#send-advanced-btn"));
}

/* ----------------------------------------------------------------- browser */

function startPathFor(target) {
  const d = ui.data;
  if (!d) return "";
  if (target === "outdir") return d.outdir || "";
  const path = d.paths[target];
  if (path) return path;
  return d.outdir || "";
}

async function openBrowser(kind, target, folder = false) {
  ui.browse = { kind, target, folder, path: "" };
  const titles = {
    media: "browse.title.media",
    json: "browse.title.json",
    script: "browse.title.script",
  };
  $("#browse-title").textContent = folder
    ? t("browse.title.folder")
    : t(titles[kind] || "browse.fileTitle");
  $("#browse-pick-folder").hidden = !folder;
  $("#browser-dialog").showModal();
  try {
    await loadBrowse(startPathFor(target));
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadBrowse(path) {
  const { kind } = ui.browse;
  const d = await api(`/api/browse?path=${encodeURIComponent(path || "")}&kind=${encodeURIComponent(kind)}`);
  ui.browse.path = d.path;
  ui.browse.parent = d.parent;
  $("#browse-path").textContent = d.path;
  const list = $("#browse-list");
  list.replaceChildren();

  const dirs = d.dirs || [];
  const files = d.files || [];
  if (dirs.length) {
    list.append(el("div", "browse-sep", t("browse.folders")));
    dirs.forEach((dir) => {
      const row = el("div", "browse-row dir");
      row.append(el("span", "ico", "▸"), el("span", "name", dir.name));
      row.addEventListener("click", () => loadBrowse(dir.path));
      list.append(row);
    });
  }
  if (!ui.browse.folder && files.length) {
    list.append(el("div", "browse-sep", t("browse.files")));
    files.forEach((file) => {
      const row = el("div", "browse-row");
      row.append(
        el("span", "ico", "•"),
        el("span", "name", file.name),
        el("span", "size", humanBytes(file.size)),
      );
      row.addEventListener("click", async () => {
        await setPath(ui.browse.target, file.path);
        $("#browser-dialog").close();
      });
      list.append(row);
    });
  }
  if (!dirs.length && (ui.browse.folder || !files.length)) {
    list.append(el("div", "browse-sep", t("browse.nothing")));
  }
}

/* ------------------------------------------------------------------ events */

function bindEvents() {
  $$("#stepper .step").forEach((btn) => {
    btn.addEventListener("click", () => setStep(btn.dataset.step));
  });
  $$("[data-next]").forEach((btn) => {
    btn.addEventListener("click", () => setStep(btn.dataset.next));
  });
  $$("[data-back]").forEach((btn) => {
    btn.addEventListener("click", () => setStep(btn.dataset.back));
  });

  const pathMap = {
    "#audio-path": "audio",
    "#timings-path": "timings",
    "#primary-path": "primary",
    "#secondary-path": "secondary",
  };
  Object.entries(pathMap).forEach(([sel, key]) => {
    const input = $(sel);
    input.addEventListener("change", () => {
      if (input.value.trim()) setPath(key, input.value.trim());
    });
    input.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") input.blur();
    });
  });

  $$("[data-browse]").forEach((btn) => {
    btn.addEventListener("click", () => {
      openBrowser(btn.dataset.browse, btn.dataset.target, false);
    });
  });

  const optionMap = {
    "#opt-offset": "offset",
    "#opt-min-dur": "min_dur",
    "#opt-gap": "gap",
    "#opt-hold": "hold",
    "#opt-linger": "linger",
  };
  Object.entries(optionMap).forEach(([sel, key]) => {
    $(sel).addEventListener("change", () => {
      const value = Number($(sel).value);
      if (!Number.isFinite(value)) return toast(t("options.number"), "error");
      saveOptions({ [key]: value }, true);
    });
  });

  const reflowMap = {
    "#reflow-max-primary": "max_primary",
    "#reflow-max-secondary": "max_secondary",
    "#reflow-min-len": "min_len",
  };
  Object.entries(reflowMap).forEach(([sel, key]) => {
    $(sel).addEventListener("change", () => {
      const value = Number($(sel).value);
      if (!Number.isFinite(value)) return toast(t("options.number"), "error");
      saveOptions({ [key]: value }, true);
    });
  });

  $("#preview-btn").addEventListener("click", previewReflow);
  $("#apply-btn").addEventListener("click", applyReflow);
  $("#transcribe-btn").addEventListener("click", transcribe);
  $("#align-btn").addEventListener("click", runAlign);
  const staleRealign = $("#stale-realign");
  if (staleRealign) staleRealign.addEventListener("click", runAlign);
  $("#export-btn").addEventListener("click", exportPrimary);
  const exportAdv = $("#export-advanced-btn");
  if (exportAdv) exportAdv.addEventListener("click", exportAdvanced);
  const exportOpen = $("#export-open-folder");
  if (exportOpen) exportOpen.addEventListener("click", revealOutFolder);
  const engineSel = $("#engine");
  if (engineSel) {
    engineSel.addEventListener("change", () => {
      localStorage.setItem(ENGINE_KEY, engineSel.value);
      applyEngineChoice(ui.data);
      updateTranscribeButton();
      scheduleAutoChain();
    });
  }
  ["#model", "#lang", "#forced"].forEach((sel) => {
    const input = $(sel);
    if (input) input.addEventListener("change", scheduleAutoChain);
  });
  const exportMode = $("#export-mode");
  if (exportMode) {
    exportMode.addEventListener("change", () => {
      setExportChoice({ mode: exportMode.value });
    });
  }
  const exportMedia = $("#export-media-name");
  if (exportMedia) {
    exportMedia.addEventListener("change", () => {
      setExportChoice({ media_name: exportMedia.checked });
    });
  }
  $$(".export-format").forEach((box) => {
    box.addEventListener("change", () => {
      if (!$$(".export-format").some((b) => b.checked)) box.checked = true;
      setExportChoice({ formats: chosenFormats() });
    });
  });
  $("#outdir-browse").addEventListener("click", () => {
    openBrowser("media", "outdir", true);
  });

  $("#resolve-import-btn").addEventListener("click", importAudio);
  $("#resolve-refresh").addEventListener("click", () => refreshResolve(true));
  $("#render-cancel").addEventListener("click", cancelRender);
  $("#send-btn").addEventListener("click", sendPrimary);
  const sendAdv = $("#send-advanced-btn");
  if (sendAdv) sendAdv.addEventListener("click", sendAdvanced);
  const retry = $("#work-retry");
  if (retry) retry.addEventListener("click", retryWork);
  const workAction = $("#work-action");
  if (workAction) workAction.addEventListener("click", openAdvancedForStep);
  window.addEventListener("focus", () => refreshResolve(true));
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshResolve(true);
  });

  $("#cue-search").addEventListener("input", applyCueFilter);
  $("#cue-filter").addEventListener("change", applyCueFilter);

  $("#browse-close").addEventListener("click", () => $("#browser-dialog").close());
  $("#browse-up").addEventListener("click", () => {
    loadBrowse(ui.browse.parent || "/").catch((err) => toast(err.message, "error"));
  });
  $("#browse-home").addEventListener("click", () => {
    loadBrowse("~").catch((err) => toast(err.message, "error"));
  });
  $("#browse-pick-folder").addEventListener("click", () => {
    chooseFolder(ui.browse.path);
  });

  $("#help-btn").addEventListener("click", () => $("#help-dialog").showModal());
  $("#help-close").addEventListener("click", () => $("#help-dialog").close());

  $("#theme-btn").addEventListener("click", toggleTheme);
  $("#settings-btn").addEventListener("click", () => $("#settings-dialog").showModal());
  $("#settings-close").addEventListener("click", () => $("#settings-dialog").close());
  $$("#lang-choice button").forEach((btn) => {
    btn.addEventListener("click", () => setLang(btn.dataset.lang));
  });

  const transcriptEditor = $("#transcript-editor");
  if (transcriptEditor) {
    transcriptEditor.addEventListener("toggle", () => {
      if (transcriptEditor.open) loadTranscript();
    });
  }
  $("#transcript-apply").addEventListener("click", applyTranscript);
  $$("dialog").forEach((dialog) => {
    dialog.addEventListener("click", (ev) => {
      if (ev.target === dialog) dialog.close();
    });
  });

  document.addEventListener("keydown", (ev) => {
    if (ev.target.matches("input, select, textarea")) return;
    if (ui.step !== 3) return;
    const player = $("#player");
    if (!player) return;
    if (ev.code === "Space") {
      ev.preventDefault();
      if (player.paused) player.play().catch(() => {});
      else player.pause();
    } else if (ev.key === "ArrowRight" || ev.key === "ArrowDown") {
      ev.preventDefault();
      jumpCue(1);
    } else if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") {
      ev.preventDefault();
      jumpCue(-1);
    }
  });
}

function jumpCue(direction) {
  const list = ui.cues;
  if (!list.length) return;
  let index = list.findIndex((cue) => cue.n === ui.active);
  if (index === -1) {
    const t = ui.player ? ui.player.currentTime : 0;
    index = list.findIndex((cue) => cue.start > t + 0.02);
    if (index === -1) index = list.length - 1;
  } else {
    index = Math.max(0, Math.min(list.length - 1, index + direction));
  }
  seekToCue(list[index]);
}

/* -------------------------------------------------------------------- init */

async function init() {
  applyTheme(preferredTheme());
  if (window.matchMedia) {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    if (mq.addEventListener) {
      mq.addEventListener("change", (e) => {
        if (!localStorage.getItem(THEME_KEY)) {
          applyTheme(e.matches ? "dark" : "light");
        }
      });
    }
  }
  ui.lang = preferredLang();
  applyI18n();
  updateLangChoice();
  bindEvents();
  setStep(1);
  try {
    const d = await api("/api/state");
    render(d);
    if (d.result) {
      ui.sentSig = d.last_send && d.last_send.sent ? ui.resultSig : "";
      setStep(3);
    }
    const jobRunning = Boolean(d.job && d.job.running);
    const renderRunning = Boolean(d.render && d.render.running);
    if (jobRunning) {
      pollJob();
    } else if (d.job && d.job.exit_code !== null && d.job.exit_code !== 0
               && !d.files.timings && d.files.audio) {
      ui.auto.transcribeFor = transcriptSig(d);
      ui.auto.error = t("err.transcribeFailed");
      ui.auto.errorKind = "transcribe";
      renderWork();
    }
    if (renderRunning) pollRender();
    if (!d.result && !jobRunning) scheduleAutoChain();
    refreshResolve(true);
  } catch (err) {
    toast(t("app.unreachable", { err: err.message }), "error");
    refreshResolve(true);
  }
}

init();
