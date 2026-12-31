"""The Sample Lab's background job: set up what separation needs if it is not
there yet, separate one source, keep its stems — and pull a part out of them
by name (`labask.Plan`), separating first when the song is not.

- **One at a time.** A separation holds about 1.5 GB and most of the P-cores
  for a minute or two; `start` refuses a second with "busy" rather than
  queueing it.
- **Off the request thread, outside the studio lock.** The job is a daemon
  thread that never touches `StudioState`: it reads the source store
  (self-locking), runs the model, and writes the stems through
  `sources.save_stems` (a temp folder, one rename, then the meta). A
  studio killed mid-job leaves only a temp folder, which `sources.sweep`
  removes when the next one starts — so a stem set is either whole or
  absent.
- **Progress** goes two ways: `events.Task` (the toast line on every open
  page: a step per megabyte downloaded, then per segment separated) and
  `state()` (what the Lab's own status line polls, so it works with no
  event stream too). `last` keeps how the previous job ended.
- **Stems are cached** per (source id, model id) on disk; `start` on a
  source that already has them answers "done" without running — also when
  they were made earlier with the *other* model and the source has since
  been separated again: the meta is pointed back at the folder that is
  still there.
- **What it may have to fetch first**: the helper that runs the model when
  this Python cannot (`synthlab/stemsruntime.py`), then the model file.
  `lacks` says which, in megabytes, before anything starts.
- **A pull** (`pull`) runs the same way: `set_for` picks the stem set (the
  one showing when it will do, another on disk, else the model to separate
  with), `labpull` takes the part, and it is kept beside the stems as a lane
  of its own (`sources.save_part`) under an id made of the plan and the set,
  so asking twice finds it again. One whole stem is not copied: its lane is
  selected.
- **Two models** (`stems.MODELS`): the 4-stem one and the 6-stem one that
  adds guitar and piano. `start` takes the one to use; `self.model` is the
  model of the job that is running (or ran last), and the seams below read
  it.
- **Cancel is at once**: it stops a download, a setup and a pull, and a
  model in the helper process is killed in the middle of a segment
  (`kill`). However a separation ends, the helper is closed with it.

`make_separator`, `fetch_model` and `setup_runtime` are the seams the tests
replace: a fake separator behind the same `run / sources / segment`
interface, and no network.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from pathlib import Path

import numpy as np

from .. import stems, stemsruntime
from ..core import SR
from . import lab, labpull, sources
from .events import EventBus, Task
from .labask import Plan

log = logging.getLogger("synthlab.studio")

PULL_REV = 1  # in a part's id: bump when `labpull` takes a part differently


class LabJobs:
    def __init__(self, data_dir: Path, bus: EventBus | None = None):
        self.data_dir = Path(data_dir)
        self.bus = bus
        self.model = stems.HTDEMUCS
        self.model_dir: Path | None = None  # None = stems.cache_dir()
        self._lock = threading.Lock()
        self._job: dict | None = None
        self._cancel = threading.Event()
        self._separator = None  # the one running, for `cancel` to kill
        self._thread: threading.Thread | None = None
        # {"source", "error", "at"}: how the last ended; a pull adds "said"
        self.last: dict | None = None
        try:
            sources.sweep(self.data_dir)
        except OSError:
            log.exception("lab: sweeping the source store failed")

    # -- the seams the tests replace -----------------------------------------
    def availability(self) -> dict:
        return stems.availability(self.model, self.model_dir)

    def fetch_model(self, progress, cancel) -> None:
        stems.download(self.model, self.model_dir, progress=progress, cancel=cancel)

    def setup_runtime(self, progress, cancel) -> None:
        stemsruntime.setup(progress=progress, cancel=cancel)

    def make_separator(self):
        return stems.make_separator(self.model, self.model_dir)

    # -- the job -------------------------------------------------------------
    def state(self) -> dict | None:
        """The running job as the status line draws it, or None."""
        with self._lock:
            return dict(self._job) if self._job else None

    def busy(self) -> bool:
        return self.state() is not None

    def models(self) -> list[dict]:
        """The models a Separate button offers: id, label, size, and
        whether the file is already in the cache."""
        return [
            {
                "id": m.id,
                "label": m.label,
                "megabytes": round(m.size / 1e6),
                "have": stems.verify(stems.model_path(m, self.model_dir), m),
            }
            for m in stems.MODELS.values()
        ]

    def lacks(self, model_id: str) -> dict:
        """What separating with that model would download first, in
        megabytes: `model` (its file) and `setup` (the helper), 0 for what
        is here; `reason` when it cannot run at all."""
        model = stems.MODELS[model_id]
        with self._lock:
            if self._job is None:
                self.model = model
        have = self.availability()
        return {
            "model": 0 if have["model"] else round(model.size / 1e6),
            "setup": have.get("setup", 0),
            "reason": have["reason"],
        }

    def set_for(self, sid: str, plan: Plan) -> tuple[str, bool]:
        """(the stem set a plan is taken from, is it on disk): the set the
        song shows when it holds what is asked, else another it keeps, else
        the model to separate it with."""
        holds = {m.id: m.sources for m in stems.MODELS.values()}
        fits = [m for m, names in holds.items() if not plan.six or "guitar" in names]
        meta = sources.read_meta(self.data_dir, sid)
        shown = meta["stems"]["model"] if meta else ""
        here = [m for m in sources.models_on_disk(self.data_dir, sid) if m in fits]
        if here:
            return (shown if shown in here else here[0]), True
        return fits[0], False

    def part_id(self, plan: Plan, model_id: str) -> str:
        what = json.dumps([PULL_REV, model_id, plan.include, plan.minus])
        return f"part-{hashlib.sha1(what.encode()).hexdigest()[:10]}"

    def shown(self, sid: str, plan: Plan) -> str:
        """The plan answered with what is already there — its whole stem's
        lane, or the part pulled before: selected, and what to say. "" when
        there is work to do."""
        model_id, here = self.set_for(sid, plan)
        meta = sources.read_meta(self.data_dir, sid)
        if not here or meta is None:
            return ""
        lane = plan.lane or self.part_id(plan, model_id)
        if not plan.lane and sources.find_part(meta, lane) is None:
            return ""
        return self._select(sid, model_id, lane)

    def _select(self, sid: str, model_id: str, lane: str) -> str:
        """Make `lane` what the region plays, where it is heard."""

        def change(m: dict) -> None:
            if not sources.is_part(lane):
                m["stems"]["model"] = model_id
            m["picked"] = [lane]
            lab.frame_heard(self.data_dir, m, lane)

        meta = sources.update_meta(self.data_dir, sid, change)
        if meta is None:
            return "That song is gone."
        name = sources.label_of(meta, lane)
        top = float(sources.peaks(self.data_dir, meta, lane).max())
        if top < 0.003:  # -50 dB: the model found none
            return f"The {name} lane is all but silent: this song may have none."
        return f"“{name}” is what the selection plays now."

    def pull(self, sid: str, plan: Plan, asked: str) -> str:
        """Begin pulling `plan` out of `sid`, separating it first when it
        has no stem set that will do. "" when it started, else why not —
        "busy" included."""
        meta = sources.read_meta(self.data_dir, sid)
        if meta is None:
            return "That song is gone."
        model_id, here = self.set_for(sid, plan)
        if not plan.lane:
            try:
                part = self.part_id(plan, model_id)
                sources.room_for_part(self.data_dir, sid, part)
            except sources.SourceError as err:
                return str(err)
        if self.busy():
            return "busy"
        if not here:
            self.model = stems.MODELS[model_id]
            have = self.availability()
            if have["reason"]:
                return have["reason"]
        return self._launch(sid, meta["name"], not here, (plan, asked))

    def start(self, sid: str, model_id: str = "") -> str:
        """Begin separating `sid` with `model_id` (default: the 4-stem
        model). "" when it started (or its stems already exist), else why
        not — "busy" included."""
        model = stems.MODELS.get(model_id) if model_id else stems.HTDEMUCS
        if model is None:
            return "No such separation model."
        meta = sources.read_meta(self.data_dir, sid)
        if meta is None:
            return "That song is gone."
        if meta["stems"]["model"] == model.id:
            return ""
        with self._lock:
            if self._job is not None:
                return "busy"
            folder = sources.source_dir(self.data_dir, sid)
            if folder is not None and sources.stem_dir_ok(folder, model.id):
                # made before, with this model: the stems are still there
                sources.update_meta(
                    self.data_dir, sid, lambda m: m["stems"].update(model=model.id)
                )
                return ""
            self.model = model
        have = self.availability()
        if have["reason"]:
            return have["reason"]
        return self._launch(sid, meta["name"], True, None)

    def _launch(self, sid: str, name: str, separate: bool, pull) -> str:
        with self._lock:
            if self._job is not None:
                return "busy"
            self._job = {
                "source": sid,
                "name": name,
                "label": "Starting",
                "done": 0,
                "total": 1,
                # what a separation is on its way to, for the status line
                "then": pull[0].name if pull and separate else "",
            }
            self._cancel.clear()
            self.last = None
            self._thread = threading.Thread(
                target=self._run, args=(sid, name, separate, pull), daemon=True
            )
            self._thread.start()
        return ""

    def cancel(self) -> None:
        self._cancel.set()
        with self._lock:
            kill = getattr(self._separator, "kill", None)
            if kill:
                kill()

    def join(self, timeout: float = 60.0) -> None:
        """Wait for the running job (tests; nothing in the studio blocks)."""
        t = self._thread
        if t is not None:
            t.join(timeout)

    def _show(self, label: str, done: int, total: int) -> None:
        with self._lock:
            if self._job is not None:
                self._job.update(label=label, done=done, total=max(1, total))

    def _run(self, sid: str, name: str, separate: bool, pull) -> None:
        error, said = "", ""
        try:
            if separate:
                self._setup()
                self._download()
                self._separate(sid, name)
            if pull:
                said = self._pull(sid, *pull)
        except stems.Cancelled:
            error = "Cancelled."
        except (stems.StemsError, sources.SourceError, labpull.PullError) as err:
            # a helper killed by `cancel` ends as a helper that stopped
            error = "Cancelled." if self._cancel.is_set() else str(err)
        except Exception:  # a daemon thread has no one above it to tell
            log.exception("lab: separation failed")
            error = "Separation failed: see the studio's log."
        with self._lock:
            self._job = None
            self.last = {"source": sid, "error": error, "at": time.time()}
            if said:
                self.last["said"] = said

    def _setup(self) -> None:
        """The helper's environment, when separation needs it made."""
        megabytes = self.availability().get("setup", 0)
        if not megabytes:
            return
        label = f"Setting up the separation runtime (about {megabytes} MB, once)"
        with Task(self.bus, label, stemsruntime.STEPS) as task:

            def progress(done: int, total: int) -> None:
                task.step()
                self._show(label, done, total)

            self._show(label, 0, stemsruntime.STEPS)
            self.setup_runtime(progress, self._cancel.is_set)

    def _pull(self, sid: str, plan: Plan, asked: str) -> str:
        """Take the plan's audio out of the stems and keep it as a lane:
        what to say about it."""
        model_id, here = self.set_for(sid, plan)
        meta = sources.read_meta(self.data_dir, sid)
        if meta is None or not here:
            raise sources.SourceError("That song is gone.")
        if plan.lane:
            return self._select(sid, model_id, plan.lane)
        label = f"Pulling out {plan.name}"
        cancel = self._cancel.is_set
        pieces = plan.of(sources.stem_names(model_id))
        with Task(self.bus, label, len(pieces) + 1) as task:
            self._show(label, 0, len(pieces) + 1)
            view = sources.with_model(meta, model_id)
            out, notes = None, []
            for i, (stem, take, leave) in enumerate(pieces):
                if cancel():
                    raise stems.Cancelled("Cancelled.")
                audio = sources.read(self.data_dir, view, stem)
                if not len(audio):
                    raise sources.SourceError(f"The {stem} stem could not be read.")
                if take or leave:
                    part, note = labpull.take(stem, audio, take or leave, cancel)
                    audio = part if take else audio - part
                    notes += [note] if note else []
                out = audio if out is None else out + audio
                task.step()
                self._show(label, i + 1, len(pieces) + 1)
            if out is None or float(np.max(np.abs(out))) < 1e-3:
                raise labpull.PullError(f"The {plan.name} came out silent.")
            if cancel():
                raise stems.Cancelled("Cancelled.")
            part_id = self.part_id(plan, model_id)
            part = {
                "id": part_id,
                "name": plan.name,
                "ask": asked,
                "stems": [stem for stem, _t, _l in pieces],
                "about": "; ".join([a for a in (plan.about, *notes) if a]),
                "level": 0.0,
            }
            if sources.save_part(self.data_dir, sid, part, out) is None:
                raise sources.SourceError("That song is gone.")
            self._select(sid, model_id, part_id)
            task.step()
        said = f"Pulled out “{plan.name}”: its lane is what the selection plays."
        return f"{said} It is {part['about']}." if part["about"] else said

    def _download(self) -> None:
        if self.availability()["model"]:
            return
        megabytes = max(1, round(self.model.size / 1e6))
        label = f"Downloading the separation model ({megabytes} MB)"
        with Task(self.bus, label, megabytes) as task:
            seen = 0

            def progress(done: int, _total: int) -> None:
                nonlocal seen
                mb = min(megabytes, done // 1_000_000)
                if mb > seen:
                    task.step(mb - seen)
                    seen = mb
                    self._show(label, mb, megabytes)

            self._show(label, 0, megabytes)
            self.fetch_model(progress, self._cancel.is_set)

    def _separate(self, sid: str, name: str) -> None:
        meta = sources.read_meta(self.data_dir, sid)
        if meta is None:
            raise sources.SourceError("That song is gone.")
        label = f"Separating “{name}”"
        started = time.monotonic()
        try:
            seconds = self._run_model(sid, label, meta, started)
        finally:
            self._drop_separator()
        log.info(
            "lab: separated %s (%.0f s of audio) in %.1f s",
            sid,
            seconds,
            time.monotonic() - started,
        )

    def _drop_separator(self) -> None:
        with self._lock:
            separator, self._separator = self._separator, None
        close = getattr(separator, "close", None)
        if close:
            close()

    def _run_model(self, sid: str, label: str, meta: dict, started: float) -> float:
        """Separate and keep the stems: the seconds of audio there were."""
        with Task(self.bus, label, 1) as task:
            self._show(label + ": loading the model", 0, 1)
            separator = self.make_separator()
            with self._lock:
                self._separator = separator
            if self._cancel.is_set():  # asked while the model was loading
                raise stems.Cancelled("Separation cancelled.")
            if tuple(separator.sources) != tuple(self.model.sources):
                # a model file that is not the model it was asked for
                raise sources.SourceError("The separator returned the wrong stems.")
            mix = sources.read(self.data_dir, meta)
            if not len(mix):
                raise sources.SourceError("That song's audio could not be read.")

            def progress(done: int, total: int) -> None:
                task.plan(total + 1)
                task.step()
                self._show(label, done, total + 1)

            out = stems.separate(
                mix,
                separator.run,
                sources=len(separator.sources),
                segment=separator.segment,
                progress=progress,
                cancel=self._cancel.is_set,
            )
            self._drop_separator()  # the session holds about a gigabyte
            del separator
            by_name = {s: out[i] for i, s in enumerate(self.model.sources)}
            sources.save_stems(
                self.data_dir, sid, self.model.id, by_name, time.monotonic() - started
            )
            del out, by_name
            # the key, read again without the drums (a kick is a pitched
            # thump and the mix's reading counts it as a note) and with the
            # bass line asked where the music rests. It replaces the mix's
            # reading only when it is the better one (`lab.better_key`)
            lab.reread_key(self.data_dir, sid)
            task.step()
            return len(mix) / SR
