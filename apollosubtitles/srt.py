"""Subtitle writers (SRT, WebVTT, ASS) and the timing report."""

import csv


def _ms(t):
    return int(round(max(0.0, t) * 1000))


def srt_time(t):
    h, ms = divmod(_ms(t), 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def vtt_time(t):
    h, ms = divmod(_ms(t), 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d.%03d" % (h, m, s, ms)


def ass_time(t):
    cs = int(round(max(0.0, t) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return "%d:%02d:%02d.%02d" % (h, m, s, cs)


def _bodies(cues, second):
    for idx, (start, end, text) in enumerate(cues, 1):
        body = text if second is None else text + "\n" + second[idx - 1]
        yield idx, start, end, body


def write_srt(path, cues, second=None):
    """Write cues; `second` adds a translation line under each cue."""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for idx, start, end, body in _bodies(cues, second):
            f.write("%d\n%s --> %s\n%s\n\n"
                    % (idx, srt_time(start), srt_time(end), body))


def write_vtt(path, cues, second=None):
    """Write WebVTT; `second` adds a translation line under each cue."""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("WEBVTT\n\n")
        for idx, start, end, body in _bodies(cues, second):
            f.write("%d\n%s --> %s\n%s\n\n"
                    % (idx, vtt_time(start), vtt_time(end), body))


ASS_HEADER = """\
[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,64,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,3,1,2,80,80,70,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _ass_text(text):
    return (text.replace("\\", "\\\\")
                .replace("{", "\\{")
                .replace("}", "\\}")
                .replace("\r\n", "\n")
                .replace("\n", "\\N"))


def write_ass(path, cues, second=None):
    """Write an ASS/SSA script; `second` stacks the translation under each cue."""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(ASS_HEADER)
        for _idx, start, end, body in _bodies(cues, second):
            f.write("Dialogue: 0,%s,%s,Default,,0,0,0,,%s\n"
                    % (ass_time(start), ass_time(end), _ass_text(body)))


def write_report(path, cues, second=None):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["line", "start", "end", "dur", "text", "translation"])
        for li, (st, et, text) in enumerate(cues, 1):
            w.writerow([li, srt_time(st), srt_time(et), "%.2f" % (et - st),
                        text, second[li - 1] if second else ""])
