"""Talk to an open DaVinci Resolve timeline through its scripting API.

This is the loop AutoSubs closes: read the current timeline, export its audio
so it can be transcribed, and push the finished captions back onto the
timeline as Fusion Text+ title clips. Nothing here vendors the Resolve API —
the ``fusionscript`` extension module is loaded at runtime from the Resolve
installation. The only bundled asset is the Text+ template bin.

All Resolve calls happen under :data:`SESSION`'s lock, since the scripting
API is not thread-safe and the HTTP server may poll it from another thread.
"""

import importlib.machinery
import importlib.util
import math
import os
import sys
import threading
import time
from contextlib import contextmanager

from . import resources
from .errors import ScriptError

DEFAULT_FPS = 24.0
TRACK_BATCH = 250
RENDER_SAMPLE_RATE = 48000
RENDER_BIT_DEPTH = 24


class ResolveUnavailable(ScriptError):
    """Resolve is not running, or its scripting API cannot be loaded."""


class ResolveBusy(ScriptError):
    """Another operation holds the Resolve session, or a render is running."""


# --------------------------------------------------------------- loading
_MODULE = None
_MODULE_LOCK = threading.Lock()

_OFFLINE_HELP = (
    "DaVinci Resolve is not reachable. Open Resolve, then enable "
    "Preferences \u2192 System \u2192 General \u2192 External scripting using = "
    "Local (and restart Resolve).")


def find_library():
    """Absolute path to the ``fusionscript`` extension module, or None."""
    env = os.environ.get("RESOLVE_SCRIPT_LIB")
    if env and os.path.isfile(env):
        return env
    candidates = []
    if sys.platform == "darwin":
        candidates += [
            "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/"
            "Libraries/Fusion/fusionscript.so",
        ]
    elif os.name == "nt":
        candidates += [
            r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll",
            r"C:\Program Files (x86)\Blackmagic Design\DaVinci Resolve"
            r"\fusionscript.dll",
        ]
    else:
        candidates += [
            "/opt/resolve/libs/Fusion/fusionscript.so",
            "/opt/resolve/Fusion/fusionscript.so",
        ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _load_module():
    global _MODULE
    with _MODULE_LOCK:
        if _MODULE is not None:
            return _MODULE
        path = find_library()
        if not path:
            raise ResolveUnavailable(
                "Could not find the DaVinci Resolve scripting library. "
                "Install Resolve, or set RESOLVE_SCRIPT_LIB to fusionscript.")
        try:
            loader = importlib.machinery.ExtensionFileLoader("fusionscript", path)
            spec = importlib.util.spec_from_loader("fusionscript", loader)
            module = importlib.util.module_from_spec(spec)
            loader.exec_module(module)
        except OSError as exc:
            raise ResolveUnavailable(
                "Could not load the Resolve scripting library at %s: %s"
                % (path, exc))
        _MODULE = module
        return module


def get_resolve():
    """The Resolve application object, or raise :class:`ResolveUnavailable`."""
    module = _load_module()
    try:
        app = module.scriptapp("Resolve")
    except Exception as exc:  # pragma: no cover - depends on Resolve state
        raise ResolveUnavailable("%s (%s)" % (_OFFLINE_HELP, exc))
    if app is None:
        raise ResolveUnavailable(_OFFLINE_HELP)
    return app


class Session:
    """Serialize every Resolve interaction, and resolve the live handles."""

    def __init__(self):
        self._lock = threading.RLock()

    @contextmanager
    def locked(self, timeout=10.0):
        if not self._lock.acquire(timeout=timeout):
            raise ResolveBusy("DaVinci Resolve is busy; try again in a moment.")
        try:
            yield self
        finally:
            self._lock.release()

    def resolve(self):
        return get_resolve()

    def project(self):
        project = self.resolve().GetCurrentProject()
        if project is None:
            raise ResolveUnavailable("Open a project in DaVinci Resolve first.")
        return project

    def timeline(self):
        timeline = self.project().GetCurrentTimeline()
        if timeline is None:
            raise ScriptError("Open a timeline in DaVinci Resolve first.")
        return timeline

    def media_pool(self):
        pool = self.project().GetMediaPool()
        if pool is None:
            raise ScriptError("Could not open the DaVinci Resolve media pool.")
        return pool


SESSION = Session()


# ---------------------------------------------------------- pure helpers
def seconds_to_frame(seconds, fps):
    """Snap ``seconds`` to the nearest frame index at ``fps``."""
    return int(math.floor(float(seconds) * float(fps) + 0.5))


def compose_text(cue, mode="bilingual"):
    """The caption text for one cue in bilingual/primary/secondary mode."""
    primary = (cue.get("primary") or "").strip()
    secondary = (cue.get("secondary") or "").strip()
    if mode == "primary":
        return primary
    if mode == "secondary":
        return secondary
    if primary and secondary:
        return primary + "\n" + secondary
    return primary or secondary


def build_clip_list(cues, fps, template_fps, tl_start, tl_end, track, template):
    """Build ``AppendToTimeline`` clip entries for ``cues``.

    Returns ``(clip_list, kept_indices, dropped_indices)``. Cues outside the
    timeline are dropped; partial overlaps are clamped. ``endFrame`` is a
    length in *template* source frames, not a timeline position.
    """
    fps = float(fps)
    template_fps = float(template_fps)
    tl_start = int(tl_start)
    tl_end = int(tl_end)
    clips, kept, dropped = [], [], []
    for index, cue in enumerate(cues):
        if cue.get("start") is None or cue.get("end") is None:
            dropped.append(index)
            continue
        start_frame = seconds_to_frame(cue["start"], fps)
        end_frame = seconds_to_frame(cue["end"], fps)
        if end_frame <= start_frame:
            end_frame = start_frame + 1

        pos = tl_start + start_frame
        duration = end_frame - start_frame
        if pos >= tl_end or pos + duration <= tl_start:
            dropped.append(index)
            continue
        if pos < tl_start:
            duration -= tl_start - pos
            pos = tl_start
        if pos + duration > tl_end:
            duration = tl_end - pos
        if duration <= 0:
            dropped.append(index)
            continue

        source_frames = max(
            1, int(math.floor((duration / fps) * template_fps + 0.5)))
        clips.append({
            "mediaPoolItem": template,
            "mediaType": 1,
            "startFrame": 0,
            "endFrame": source_frames,
            "recordFrame": pos,
            "trackIndex": track,
        })
        kept.append(index)
    return clips, kept, dropped


# ------------------------------------------------------------- internals
def _fps(timeline, default=DEFAULT_FPS):
    try:
        return float(timeline.GetSetting("timelineFrameRate"))
    except (TypeError, ValueError):
        return float(default)


def _frame_to_tc(frames, fps):
    fps_int = int(round(float(fps))) or 24
    frames = int(frames)
    ff = frames % fps_int
    total = frames // fps_int
    ss = total % 60
    mm = (total // 60) % 60
    hh = total // 3600
    return "%02d:%02d:%02d:%02d" % (hh, mm, ss, ff)


def _get_marks(timeline):
    """The timeline's in/out marks as ``{"in": frame, "out": frame}``."""
    try:
        marks = timeline.GetMarkInOut() or {}
    except Exception:
        return {}
    if not isinstance(marks, dict):
        return {}
    for key in ("audio", "video"):
        region = marks.get(key)
        if isinstance(region, dict) and "in" in region and "out" in region:
            return {"in": int(region["in"]), "out": int(region["out"])}
    if "in" in marks and "out" in marks:
        return {"in": int(marks["in"]), "out": int(marks["out"])}
    return {}


def _live(item):
    try:
        item.GetStart()
        return True
    except Exception:
        return False


def _track_enabled(timeline, index):
    try:
        return bool(timeline.GetIsTrackEnabled("audio", index))
    except Exception:
        return True


def _restore_tracks(timeline, prior):
    for index, state in enumerate(prior, start=1):
        try:
            timeline.SetTrackEnable("audio", index, state)
        except Exception:
            pass


def _walk_clips(folder):
    for clip in folder.GetClipList() or []:
        yield clip
    for sub in folder.GetSubFolderList() or []:
        yield from _walk_clips(sub)


def _find_template(media_pool):
    """The Text+ caption template clip already in the pool, or None."""
    root = media_pool.GetRootFolder()
    if root is None:
        return None
    preferred, alternate = None, None
    for clip in _walk_clips(root):
        try:
            name = clip.GetName() or ""
        except Exception:
            continue
        if name.startswith("Basic Template"):
            if preferred is None:
                preferred = clip
        elif name.startswith("AutoSubs Caption") and alternate is None:
            alternate = clip
    return preferred or alternate


def _template_sources():
    sources = []
    bundled = resources.caption_drb()
    if bundled:
        sources.append(bundled)
    if sys.platform == "darwin":
        sources.append(
            "/Applications/AutoSubs.app/Contents/Resources/resources/"
            "caption-bin.drb")
    sources.append(os.path.join(
        os.path.dirname(os.path.abspath(sys.executable)),
        "resources", "caption-bin.drb"))
    return sources


def _import_template(media_pool):
    """Import the caption bin and return the imported folder, or None."""
    path = next((p for p in _template_sources() if os.path.isfile(p)), None)
    if not path:
        return None
    previous = None
    try:
        previous = media_pool.GetCurrentFolder()
    except Exception:
        previous = None
    root = media_pool.GetRootFolder()
    try:
        if root is not None:
            media_pool.SetCurrentFolder(root)
        return media_pool.ImportFolderFromFile(path)
    except Exception:
        return None
    finally:
        if previous is not None:
            try:
                media_pool.SetCurrentFolder(previous)
            except Exception:
                pass


def ensure_template(session=None, cache=None):
    """Find (or import) the Text+ caption template.

    Returns ``{"item", "name", "fps", "kind", "source"}``. ``item`` is a live
    ``MediaPoolItem``. Raises :class:`ScriptError` if none can be found.
    """
    session = session or SESSION
    with session.locked():
        media_pool = session.media_pool()
        timeline = session.timeline()
        project = session.project()
        key = (project.GetName(), timeline.GetName())

        if cache is not None:
            entry = cache.get("template")
            item = entry and entry.get("item")
            if entry and entry.get("key") == key and item and _live(item):
                return entry["value"]

        item = _find_template(media_pool)
        source = "pool"
        if item is None:
            imported = _import_template(media_pool)
            if imported is not None:
                item = _find_template(media_pool)
                source = "imported"
        if item is None:
            raise ScriptError(
                "No caption template found. Expected the \"Basic Template\" "
                "Text+ clip from caption-bin.drb in the media pool; reinstall "
                "ApolloSubtitles or import that bin manually.")

        name = item.GetName() or "caption template"
        try:
            fps = float(item.GetProperty("FPS") or 0)
        except (TypeError, ValueError):
            fps = 0.0
        if fps <= 0:
            fps = _fps(timeline)
        kind = "basictemplate" if name.startswith("Basic Template") else "captions"
        value = {"item": item, "name": name, "fps": fps, "kind": kind,
                 "source": source}
        if cache is not None:
            cache["template"] = {"key": key, "item": item, "value": value}
        return value


def _resolve_track(timeline, track):
    """Return ``(track_index, created)`` — adding a video track when asked."""
    count = timeline.GetTrackCount("video")
    if track in (None, "", "new", "0", 0):
        timeline.AddTrack("video")
        return timeline.GetTrackCount("video"), True
    try:
        index = int(track)
    except (TypeError, ValueError):
        index = 0
    if index < 1 or index > count:
        timeline.AddTrack("video")
        return timeline.GetTrackCount("video"), True
    return index, False


def _cue_spans(cues, fps, tl_start):
    spans = []
    for cue in cues:
        if cue.get("start") is None or cue.get("end") is None:
            continue
        start = tl_start + seconds_to_frame(cue["start"], fps)
        end = tl_start + seconds_to_frame(cue["end"], fps)
        if end <= start:
            end = start + 1
        spans.append((start, end))
    return spans


def _existing_clips(timeline, track):
    try:
        return timeline.GetItemListInTrack("video", track) or []
    except Exception:
        return []


def _overlapping(items, spans):
    victims = []
    for item in items:
        try:
            start, end = item.GetStart(), item.GetEnd()
        except Exception:
            continue
        if any(start < span_end and end > span_start
               for span_start, span_end in spans):
            victims.append(item)
    return victims


def _apply_text(tool, text):
    for name in ("StyledText", "Text"):
        try:
            if tool.SetInput(name, text) is not False:
                return True
        except Exception:
            continue
    return False


def _append(mp, pairs):
    """Append ``(cue_index, clip)`` pairs, batching then falling back."""
    placed, failed = [], []
    for start in range(0, len(pairs), TRACK_BATCH):
        chunk = pairs[start:start + TRACK_BATCH]
        result = mp.AppendToTimeline([clip for _, clip in chunk])
        if result is not None and len(result) == len(chunk):
            placed.extend(zip([idx for idx, _ in chunk], result))
            continue
        for index, clip in chunk:
            single = mp.AppendToTimeline([clip])
            if single is not None and len(single) == 1:
                placed.append((index, single[0]))
            else:
                failed.append(index)
    return placed, failed


def insert_captions(cues, mode="bilingual", track=None, conflict="new_track",
                    session=None, cache=None):
    """Place ``cues`` on the timeline as Text+ caption clips.

    ``mode`` picks the placed text (bilingual/primary/secondary); ``track`` is
    a 1-based video track or a new-track sentinel; ``conflict`` chooses how to
    handle clips already on the target track (new_track/replace/skip).
    """
    if not cues:
        raise ScriptError("Nothing to send: run the alignment first.")
    if mode not in ("bilingual", "primary", "secondary"):
        raise ScriptError("Unknown caption mode: %s" % mode)
    if conflict not in ("new_track", "replace", "skip"):
        conflict = "new_track"

    session = session or SESSION
    with session.locked():
        timeline = session.timeline()
        media_pool = session.media_pool()
        fps = _fps(timeline)
        tl_start = int(timeline.GetStartFrame())
        tl_end = int(timeline.GetEndFrame())
        template = ensure_template(session, cache)
        spans = _cue_spans(cues, fps, tl_start)

        track, created_track = _resolve_track(timeline, track)
        items = _existing_clips(timeline, track)
        errors = []
        skipped = 0

        if conflict == "new_track" and items:
            timeline.AddTrack("video")
            track = timeline.GetTrackCount("video")
            created_track = True
            items = []
        elif conflict == "replace" and items:
            victims = _overlapping(items, spans)
            if victims:
                try:
                    timeline.DeleteClips(victims, False)
                except Exception as exc:
                    errors.append("could not clear track: %s" % exc)

        subset = list(enumerate(cues))
        if conflict == "skip" and items:
            covered = []
            for item in items:
                try:
                    covered.append((item.GetStart(), item.GetEnd()))
                except Exception:
                    continue
            filtered = []
            for original, cue in subset:
                if cue.get("start") is None or cue.get("end") is None:
                    continue
                start = tl_start + seconds_to_frame(cue["start"], fps)
                end = tl_start + seconds_to_frame(cue["end"], fps)
                if end <= start:
                    end = start + 1
                if any(start < c_end and end > c_start
                       for c_start, c_end in covered):
                    skipped += 1
                    continue
                filtered.append((original, cue))
            subset = filtered

        clips, kept, dropped = build_clip_list(
            [cue for _, cue in subset], fps, template["fps"], tl_start, tl_end,
            track, template["item"])
        skipped += len(dropped)

        was_locked = False
        try:
            was_locked = bool(timeline.GetIsTrackLocked("video", track))
        except Exception:
            was_locked = False
        if was_locked:
            try:
                timeline.SetTrackLock("video", track, False)
            except Exception:
                was_locked = False

        placed = failed = []
        try:
            pairs = [(subset[k][0], clip) for k, clip in zip(kept, clips)]
            placed, failed = _append(media_pool, pairs)
        finally:
            if was_locked:
                try:
                    timeline.SetTrackLock("video", track, True)
                except Exception:
                    pass

        errors.extend("clip %d could not be appended" % (index + 1)
                      for index in failed)

        for cue_index, item in placed:
            if not _live(item):
                errors.append("clip %d went stale after append" % (cue_index + 1))
                continue
            text = compose_text(cues[cue_index], mode)
            try:
                comp = item.GetFusionCompByIndex(1)
            except Exception:
                comp = None
            if comp is not None:
                tool = None
                try:
                    tool = comp.FindTool("Template")
                    if tool is None:
                        tool = comp.FindToolByID("TextPlus")
                except Exception:
                    tool = None
                if tool is not None and not _apply_text(tool, text):
                    errors.append("clip %d: could not set text" % (cue_index + 1))
            try:
                item.SetClipColor("Green")
            except Exception:
                pass

        return {
            "ok": True,
            "placed": len(placed),
            "skipped": skipped,
            "failed": len(failed),
            "track": track,
            "created_track": created_track,
            "template": template["name"],
            "template_fps": template["fps"],
            "mode": mode,
            "conflict": conflict,
            "errors": errors,
        }


# ------------------------------------------------------------- audio out
def _is_cancelled(cancelled):
    if cancelled is None:
        return False
    if hasattr(cancelled, "is_set"):
        return bool(cancelled.is_set())
    if callable(cancelled):
        return bool(cancelled())
    return False


def _job_info(project, pid):
    try:
        jobs = project.GetRenderJobList() or []
    except Exception:
        return None
    for job in jobs:
        if isinstance(job, dict) and (job.get("JobId") == pid
                                      or job.get("Id") == pid):
            return job
    return None


def start_audio_render(workdir, audio_tracks=None, use_in_out=False,
                       session=None):
    """Configure and start a WAV render of the timeline's audio.

    Returns the render handle used by :func:`export_timeline_audio`.
    """
    session = session or SESSION
    with session.locked():
        project = session.project()
        timeline = session.timeline()
        try:
            rendering = bool(project.IsRenderingInProgress())
        except Exception:
            rendering = False
        if rendering:
            raise ResolveBusy(
                "Resolve is already rendering; wait for it to finish first.")

        fps = _fps(timeline)
        tl_start = int(timeline.GetStartFrame())
        tl_end = int(timeline.GetEndFrame())
        count = timeline.GetTrackCount("audio")
        prior = [_track_enabled(timeline, index) for index in range(1, count + 1)]

        selected = []
        if audio_tracks:
            selected = sorted({int(t) for t in audio_tracks
                               if 1 <= int(t) <= count})
        if not selected:
            selected = list(range(1, count + 1))

        os.makedirs(workdir, exist_ok=True)
        handle = {
            "prior_tracks": prior,
            "selected": selected,
            "fps": fps,
            "timeline_start": tl_start,
            "timeline_end": tl_end,
            "workdir": workdir,
            "project": project.GetName(),
            "timeline": timeline.GetName(),
        }

        try:
            for index in range(1, count + 1):
                timeline.SetTrackEnable("audio", index, index in selected)

            if use_in_out:
                marks = _get_marks(timeline)
                mark_in = marks.get("in", tl_start)
                mark_out = marks.get("out", tl_end)
            else:
                mark_in, mark_out = tl_start, tl_end
            if mark_out <= mark_in:
                raise ScriptError(
                    "The export range is empty. Set in/out marks on the "
                    "timeline, or clear \"use in/out\".")

            name = "s2s-timeline-audio-" + time.strftime("%Y%m%d-%H%M%S")
            session.resolve().OpenPage("deliver")
            try:
                project.SetCurrentRenderFormatAndCodec("wav", "LinearPCM")
            except Exception:
                pass
            project.SetRenderSettings({
                "TargetDir": workdir,
                "CustomName": name,
                "RenderMode": "Single clip",
                "ExportVideo": False,
                "ExportAudio": True,
                "IsExportVideo": False,
                "IsExportAudio": True,
                "AudioBitDepth": RENDER_BIT_DEPTH,
                "AudioSampleRate": RENDER_SAMPLE_RATE,
                "MarkIn": mark_in,
                "MarkOut": mark_out,
            })
            pid = project.AddRenderJob()
            if not pid:
                raise ScriptError(
                    "Resolve did not create a render job. Check that the "
                    "timeline has audio clips.")
            started = project.StartRendering(pid)
            if started is False:
                raise ScriptError(
                    "Resolve refused to start the audio render. Is another "
                    "project rendering?")
        except Exception:
            _restore_tracks(timeline, prior)
            raise

        expected = os.path.join(workdir, name + ".wav")
        job = _job_info(project, pid)
        if job:
            target = job.get("TargetDir") or workdir
            filename = job.get("OutputFilename")
            if filename:
                expected = os.path.join(target, filename)
        handle.update({
            "pid": pid,
            "expected_path": expected,
            "mark_in": mark_in,
            "mark_out": mark_out,
            "offset_seconds": round((mark_in - tl_start) / fps, 3),
        })
        return handle


def export_timeline_audio(workdir, audio_tracks=None, use_in_out=False,
                          session=None, progress=None, cancelled=None):
    """Render the timeline audio to ``workdir`` and wait for the WAV.

    ``progress(phase, pct)`` receives ``setup`` / ``rendering`` /
    ``finalizing``; ``cancelled`` is a ``threading.Event``-like object.
    """
    session = session or SESSION
    handle = start_audio_render(workdir, audio_tracks, use_in_out, session)
    pid = handle["pid"]
    expected = handle["expected_path"]
    if progress:
        progress("rendering", 0)

    status = {}
    was_cancelled = False
    try:
        while True:
            if _is_cancelled(cancelled):
                was_cancelled = True
                try:
                    with session.locked(timeout=2.0):
                        session.project().StopRendering(pid)
                except Exception:
                    pass
                break
            with session.locked(timeout=2.0):
                project = session.project()
                rendering = bool(project.IsRenderingInProgress())
                status = _job_info(project, pid) or {}
                if not rendering:
                    try:
                        resolved = project.GetRenderJobStatus(pid)
                    except Exception:
                        resolved = None
                    if isinstance(resolved, dict):
                        status = resolved
                    break
            pct = status.get("CompletionPercentage")
            if progress and isinstance(pct, (int, float)):
                progress("rendering", int(pct))
            time.sleep(0.5)
    finally:
        try:
            with session.locked(timeout=5.0):
                _restore_tracks(session.timeline(), handle["prior_tracks"])
        except Exception:
            pass

    if was_cancelled:
        return {"ok": False, "cancelled": True, "path": None,
                "offset_seconds": handle["offset_seconds"],
                "mark_in": handle["mark_in"], "mark_out": handle["mark_out"],
                "fps": handle["fps"], "pid": pid,
                "project": handle["project"], "timeline": handle["timeline"]}

    if progress:
        progress("finalizing", 100)

    job_error = status.get("Error") if isinstance(status, dict) else None
    completion = status.get("CompletionPercentage") if isinstance(status, dict) else None
    path = status.get("OutputFilename") if isinstance(status, dict) else None
    if path:
        path = os.path.join(status.get("TargetDir") or workdir,
                            os.path.basename(path))
        if os.path.isfile(path):
            expected = path

    error = None
    if job_error:
        error = str(job_error)
    elif isinstance(completion, (int, float)) and completion < 100:
        error = "Resolve reported the render incomplete (%s%%)" % completion
    elif not os.path.isfile(expected):
        error = "The rendered WAV did not appear at %s" % expected

    return {
        "ok": error is None,
        "cancelled": False,
        "path": None if error else expected,
        "expected_path": expected,
        "offset_seconds": handle["offset_seconds"],
        "mark_in": handle["mark_in"],
        "mark_out": handle["mark_out"],
        "fps": handle["fps"],
        "pid": pid,
        "project": handle["project"],
        "timeline": handle["timeline"],
        "error": error,
    }


# --------------------------------------------------------------- status
def status(session=None):
    """A non-raising snapshot of Resolve availability for the UI."""
    session = session or SESSION
    info = {
        "available": False,
        "running": False,
        "busy": False,
        "version": None,
        "product": None,
        "library": find_library(),
        "platform": sys.platform,
        "error": None,
    }
    try:
        with session.locked(timeout=1.5):
            app = get_resolve()
            info["running"] = True
            info["available"] = True
            try:
                info["version"] = app.GetVersion()
            except Exception:
                pass
            try:
                info["product"] = app.GetProductName()
            except Exception:
                pass
    except ResolveBusy:
        info["busy"] = True
        info["available"] = True
        info["running"] = True
        info["error"] = "Resolve is busy"
    except Exception as exc:
        info["error"] = str(exc)
    return info


def timeline_info(session=None):
    """Details of the current project and timeline. Raises when offline."""
    session = session or SESSION
    with session.locked():
        project = session.project()
        timeline = session.timeline()
        fps = _fps(timeline)
        start = int(timeline.GetStartFrame())
        end = int(timeline.GetEndFrame())
        marks = _get_marks(timeline)
        mark_in = marks.get("in", start)
        mark_out = marks.get("out", end)

        video_count = int(timeline.GetTrackCount("video"))
        audio_count = int(timeline.GetTrackCount("audio"))
        video_names = [timeline.GetTrackName("video", i) or "Video %d" % i
                       for i in range(1, video_count + 1)]
        audio_names = [timeline.GetTrackName("audio", i) or "Audio %d" % i
                       for i in range(1, audio_count + 1)]
        audio_enabled = [_track_enabled(timeline, i)
                         for i in range(1, audio_count + 1)]

        return {
            "ok": True,
            "project": project.GetName(),
            "timeline": timeline.GetName(),
            "fps": fps,
            "start_frame": start,
            "end_frame": end,
            "start_tc": _frame_to_tc(start, fps),
            "duration_seconds": round((end - start) / fps, 3),
            "video_tracks": video_count,
            "audio_tracks": audio_count,
            "video_track_names": video_names,
            "audio_track_names": audio_names,
            "audio_enabled": audio_enabled,
            "mark_in": mark_in,
            "mark_out": mark_out,
            "has_in_out": bool(marks),
            "offset_seconds": round((mark_in - start) / fps, 3),
        }
