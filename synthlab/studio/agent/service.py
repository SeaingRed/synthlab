"""`AgentService`: one sound-agent session per studio process.

A turn is `begin` (under the studio lock: validate, render and measure the
current sound, describe it) and then `run` (the network calls OUTSIDE the
lock — the `render_outside_lock` pattern — re-taking the lock only to
apply a round of tool calls, render and measure the result). At most
`config.max_rounds` rounds of tool calls; after each the model gets the
new numbers and the self-check ("darker" must lower the centroid), and a
round that has used the last allowance gets no tools at all, only a
summary. The whole turn is ONE undo step of the sound's own ring (the
patch, and the layers, FX, curves, macros and phrase when it moved them),
and its outgoing stack is stashed as "Before last load".

The chat log and the budget (tokens, turns, the money estimate) persist
per data dir in `agent_log.json` (`schema.AGENT_LOG`: validated on load,
capped at `limits.MAX_AGENT_LOG_TURNS`, written atomically, every string
scrubbed of the key first); "New budget" zeroes the budget and keeps the
log. A turn is undone by the ring its step is on, the sound's or the song's,
and follows it: it holds the step's `stamp` (`state/history.py`), which says
whether that step is undone, whoever undid or redid it. The stamps and the
snapshots stay runtime: after a restart the logged turns are history.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from pathlib import Path
from time import localtime, monotonic, strftime, time

from ...synth import Patch
from .. import limits
from . import context as ctx
from .client import (
    AgentError,
    GeminiClient,
    ModelClient,
    ToolTurn,
    UserTurn,
    reply_cost,
    sdk_available,
)
from .config import AgentConfig, load_config, scrub
from .tools import TRACK_TOOLS, apply_call, declarations

log = logging.getLogger("synthlab.studio.agent")

MAX_MESSAGE = limits.MAX_AGENT_REQUEST_CHARS
MAX_CALLS_PER_ROUND = 12
MAX_TURNS_SHOWN = 30
MAX_CHATS_SHOWN = 20
SNAPS_KEPT = 8
# where the one control that helps is (fragments/assistant.html, _log.html)
NEW_BUDGET = (
    "To go on, open “What it has used” (the bars at the top of the "
    "Assistant) and press “Start a new budget”."
)

CHIPS = (
    ("darker", "Make it darker"),
    ("brighter", "Make it brighter"),
    ("more movement", "Give it more movement"),
    ("wider", "Make it wider"),
    ("punchier", "Make it punchier"),
    ("festival lead", "Turn this into a festival supersaw lead"),
    ("vocal-chop feel", "Give it a vocal-chop feel"),
)


@dataclass
class Turn:
    id: int
    request: str
    reply: str = ""
    changes: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    before: dict | None = None  # measured features
    after: dict | None = None
    checks: list[dict] = field(default_factory=list)
    tokens: int = 0
    tokens_cached: int = 0  # of `tokens`: input read from a context cache
    rounds: int = 0
    error: str = ""
    undone: bool = False
    model: str = ""  # the model that answered (the last reply's)
    cost_usd: float | None = None  # None: some reply had no known price
    where: str = "sound"  # the page it was asked on: "sound" (Synths) | "song"
    about: str = ""  # what it was about there: the sound's name, "Drop 1 · Bass"
    chat: int = 1  # the chat it is a line of
    at: float = 0.0  # when, in seconds since 1970
    # runtime: what A/B and "apply to layer" need, and its undo step
    snap: dict | None = None
    patch_after: dict | None = None
    active_layer: int = 0
    track: str | None = None  # the song track whose sound was being edited
    hand: int = 0  # which hand's sound (state/hands.py)
    # its undo steps, by the ring's own stamps: one, or one more for each time
    # the player edited the sound between two of its rounds
    steps: list[dict] = field(default_factory=list)

    @property
    def measured(self) -> list[tuple[str, str, str]]:
        """What the loop measures as, before and after: (what, was, is), the
        ones that moved."""
        if not (self.before and self.after and self.changes):
            return []
        rows = (
            ("Brightness", "centroid_hz", "{:,.0f} Hz"),
            ("Width", "width", "{:.2f}"),
            ("Movement", "movement", "{:.2f}"),
            ("Sub", "sub_pct", "{:.0f}%"),
        )
        said = [
            (name, form.format(self.before[k]), form.format(self.after[k]))
            for name, k, form in rows
            if k in self.before and k in self.after
        ]
        return [(name, was, now) for name, was, now in said if was != now]


# what `agent_log.json` leaves out of a turn: the runtime snapshots
_RUNTIME = ("snap", "patch_after", "active_layer", "track", "hand", "steps")


def clean_message(raw: str) -> str:
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    return text[:MAX_MESSAGE]


def money(usd: float | None) -> str:
    """The drawer's estimate: "≈ $0.004", "< $0.001", "" when unknown."""
    if usd is None:
        return ""
    if usd < 0.001:
        return "< $0.001" if usd > 0 else "$0"
    # two significant figures under a dollar: $0.0055, $0.004, $0.12
    return f"≈ ${usd:.2g}" if usd < 1 else f"≈ ${usd:,.2f}"


def _moved(s, turn: Turn) -> bool:
    """Whether another sound is being edited than when the turn began (a
    layer selected, a song track's sound opened or closed, the other
    hand's): the lock is free while the model thinks, and its tools write
    to the edited one."""
    now = (s.active_layer, s.song_edit_track, s.hand_live)
    return now != (turn.active_layer, turn.track, turn.hand)


def _before(s) -> dict:
    """The sound before a round, as its undo step holds it."""
    stack = s.undo_stack() | {"audition": s.audition}
    return s.patch_snapshot() | {"stack": stack}


def _step(s, turn: Turn, was: dict) -> None:
    """What a round changed, on the sound's undo ring: the turn's own step,
    which its later rounds are part of while it is still the newest. An
    edit the player made between two rounds stays a step of its own, and
    the rounds after it are another of the turn's. It holds more than the
    patch only once a round has moved more: undoing a change of the patch
    leaves the other layers as they are."""
    now, stack = _before(s), was["stack"]
    rest = now["stack"] != stack
    if turn.steps and s.sound_undo_stamp() is turn.steps[-1]:
        if rest:
            s.top_undo_step().setdefault("stack", stack)
    elif now != was:
        stamp = {"undone": False}
        if not rest:
            was = {k: v for k, v in was.items() if k != "stack"}
        s.push_undo_step(was, stamp=stamp)
        turn.steps.append(stamp)


class _Live:
    """The sound open on Synths, for `AgentService._run`: a round of tools
    writes to the session, and is the turn's step on the sound's undo ring."""

    tools: tuple[str, ...] = ()  # all of them
    system = ""  # said beside SYSTEM
    measures = True  # whether the editor's render is this sound

    def __init__(self, svc, turn: Turn):
        self.svc, self.turn = svc, turn

    @contextmanager
    def round(self) -> Iterator:
        """The state one round's tools write to, under the lock."""
        s, turn = self.svc.state, self.turn
        with s.lock:
            if _moved(s, turn):
                raise AgentError(
                    "you moved to another sound while it worked, so it stopped"
                )
            if turn.snap is None:
                turn.snap = ctx.snapshot(s)
            was = _before(s)
            try:
                yield s
            finally:
                _step(s, turn, was)

    def refuses(self, call) -> str:
        return ""


class _OnTrack:
    """A song track's sound, for `AgentService._run`: a round of tools writes
    to a draft of it (`StudioState.track_draft`), so nothing is heard or seen
    of it until the song takes `sound`."""

    system = ctx.TRACK_SYSTEM

    def __init__(self, svc, turn: Turn, track: dict):
        self.svc, self.turn, self.id = svc, turn, track["id"]
        self.measures = track["kind"] == "synth"
        self.tools = TRACK_TOOLS if self.measures else ("set_fx_chain",)
        self.sound = track_sound(track)

    @contextmanager
    def round(self) -> Iterator:
        s, turn = self.svc.state, self.turn
        with s.lock, s.track_draft(self.id, self.sound):
            if turn.snap is None:
                turn.snap = ctx.snapshot(s)
            yield s
            made = s.working_track_sound()
            self.sound |= made if self.measures else {"fx": made["fx"]}
            turn.changes = [
                c.removeprefix(f"Layer {s.active_layer + 1} ")
                for c in ctx.diff(turn.snap, ctx.snapshot(s))
            ]

    def refuses(self, call) -> str:
        if call.name not in self.tools:
            return f"not on a song track: use {', '.join(self.tools)}"
        master = isinstance(call.args, dict) and call.args.get("scope") == "master"
        return "a track has only its own chain: scope 'layer'" if master else ""


def track_sound(track: dict) -> dict:
    """What `_OnTrack` works on and the song takes back."""
    return {k: copy.deepcopy(track.get(k)) for k in ("patch", "curves", "fx")}


class AgentService:
    def __init__(
        self,
        config: AgentConfig | None = None,
        client_factory: Callable[[AgentConfig], ModelClient] | None = None,
        log_path: Path | None = None,
    ):
        self.config = config if config is not None else load_config()
        # tests hand in a scripted fake; the default reaches Gemini
        self.client_factory = client_factory
        self._client: ModelClient | None = None
        self.turns: list[Turn] = []
        self.tokens_used = 0
        self.turns_used = 0
        self.cost_usd = 0.0  # the budget's priced turns
        self.unpriced_turns = 0  # turns that spent tokens at no known price
        self.busy = False
        self._next_id = 1
        self.chat = 1  # the chat on the panel; every turn keeps its own
        self.rev = 0  # moves with anything the panel draws (its region's watch)
        self._guard = threading.Lock()  # `busy` across the unlocked half
        self.log_path = log_path  # None: nothing persisted (a bare service)
        self._load_log()

    # -- the persisted log ----------------------------------------------------
    def _load_log(self) -> None:
        """Adopt `agent_log.json` through `schema.AGENT_LOG`: a missing,
        unreadable or hostile file is an empty log, never an error."""
        from .. import schema

        if self.log_path is None:
            return
        try:
            raw = json.loads(self.log_path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return
        data = schema.conform(raw, schema.nodes().AGENT_LOG)
        self.tokens_used = data["tokens_used"]
        self.turns_used = data["turns_used"]
        self.cost_usd = data["cost_usd"]
        self.unpriced_turns = data["unpriced_turns"]
        self.turns = [Turn(**t) for t in data["turns"]]
        self._next_id = max([data["next_id"], *(t.id + 1 for t in self.turns)])
        self.chat = data["chat"]

    def _save_log(self) -> None:
        """Write the log (tempfile + replace, capped, scrubbed). A failure
        is a log line: the turn itself already happened."""
        from .. import schema

        self.rev += 1
        if self.log_path is None:
            return
        secrets = self.config.secrets()

        def clean(x):
            if isinstance(x, str):
                return scrub(x, secrets)
            if isinstance(x, list):
                return [clean(v) for v in x]
            if isinstance(x, dict):
                return {k: clean(v) for k, v in x.items()}
            return x

        turns = [
            {f.name: getattr(t, f.name) for f in fields(Turn) if f.name not in _RUNTIME}
            for t in self.turns[-limits.MAX_AGENT_LOG_TURNS :]
        ]
        payload = schema.conform(
            clean(
                {
                    "v": 1,
                    "tokens_used": self.tokens_used,
                    "turns_used": self.turns_used,
                    "cost_usd": self.cost_usd,
                    "unpriced_turns": self.unpriced_turns,
                    "next_id": self._next_id,
                    "chat": self.chat,
                    "turns": turns,
                }
            ),
            schema.nodes().AGENT_LOG,
        )
        tmp = None
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.log_path.parent, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps(payload, indent=1))
            os.replace(tmp, self.log_path)
        except OSError as err:
            log.warning("could not write %s: %s", self.log_path.name, err)
        finally:
            if tmp is not None and os.path.exists(tmp):
                os.unlink(tmp)

    def new_budget(self) -> None:
        """Zero the budget (tokens, turns, money); the log stays."""
        self.tokens_used = self.turns_used = self.unpriced_turns = 0
        self.cost_usd = 0.0
        self._save_log()

    # -- the chats ------------------------------------------------------------
    def chat_turns(self) -> list[Turn]:
        return [t for t in self.turns if t.chat == self.chat]

    def new_chat(self) -> None:
        """An empty panel. The one it replaces stays among the past chats; an
        empty one is used again, so pressing twice makes no blank chat."""
        if self.chat_turns():
            self.chat = max(self.chat, *(t.chat for t in self.turns)) + 1
        self._save_log()

    def open_chat(self, chat: str) -> str | None:
        """Back to a past chat. An error message, or None."""
        if not any(str(t.chat) == chat for t in self.turns):
            return "That chat is no longer kept."
        self.chat = int(chat)
        self._save_log()
        return None

    def chats(self) -> list[dict]:
        """The kept chats, the newest first: what each opened with and when."""
        out: dict[int, dict] = {}
        for t in self.turns:
            row = out.setdefault(
                t.chat, {"id": t.chat, "title": t.request, "where": t.where, "n": 0}
            )
            row["n"] += 1
            row["last"] = t.id
            row["at"] = strftime("%d %b %H:%M", localtime(t.at)) if t.at else ""
        rows = sorted(out.values(), key=lambda r: -r["last"])
        return rows[:MAX_CHATS_SHOWN]

    def log_song(
        self, q: str, about: str, said: dict, step: dict | None = None
    ) -> None:
        """A request on the Song page and what came of it (`routes/song_ask`),
        under the lock: a turn of the chat on the panel. `step` is the stamp
        of the undo step it made (None: it made none)."""
        self._follow_steps()
        self.turns.append(
            Turn(
                self._next_id,
                clean_message(q),
                reply=str(said.get("reply") or "")[: limits.MAX_AGENT_REPLY_CHARS],
                changes=[str(x) for x in said.get("said") or []],
                notes=[said["note"]] if said.get("note") else [],
                model="gemini" if said.get("by") == "gemini" else "",
                tokens=int(said.get("tokens") or 0),
                cost_usd=said.get("cost"),
                where="song",
                about=about,
                chat=self.chat,
                at=time(),
                steps=[step] if step else [],
            )
        )
        self._next_id += 1
        del self.turns[: -limits.MAX_AGENT_LOG_TURNS]
        self._save_log()

    def _follow_steps(self) -> bool:
        """Turns stand or are undone as their steps are: Ctrl+Z, the page's
        buttons and the panel's Undo all move the one ring. Whether any turn
        moved."""
        moved = False
        for t in self.turns:
            undone = all(s["undone"] for s in t.steps) if t.steps else t.undone
            moved |= t.undone != undone
            t.undone = undone
        return moved

    def _turn_of(self, stamp: dict | None) -> Turn | None:
        if stamp is None:
            return None
        return next((t for t in self.turns if any(s is stamp for s in t.steps)), None)

    def sound_turn(self, state) -> Turn | None:
        """The turn that made the newest undo step of the sound being edited,
        or None: some other edit did, or the turn was another sound's (each
        layer, song track and hand has a ring of its own)."""
        return self._turn_of(state.sound_undo_stamp())

    def song_turn(self, state) -> Turn | None:
        """The turn that made the song's newest undo step, or None: some
        other edit did."""
        return self._turn_of(state.song_undo_stamp())

    # -- availability ------------------------------------------------------
    def _refresh_config(self) -> None:
        """Pick up a key put in .env after the studio started (no restart)."""
        if not self.config.has_key and self.client_factory is None:
            self.config = load_config()
            self._client = None

    def unavailable_reason(self) -> str:
        if self.client_factory is not None:
            return ""
        if not sdk_available():
            return (
                "The sound agent needs the optional `agent` extra: "
                "run `uv sync --all-extras` (installs google-genai)."
            )
        if not self.config.has_key:
            return (
                "Add GEMINI_API_KEY=... to the .env file in the synthlab folder "
                "(optionally GEMINI_MODEL=gemini-flash-latest), then try again. "
                "The key stays on this machine; only the sound's settings and a "
                "2-second clip go to Gemini."
            )
        return ""

    def client(self) -> ModelClient:
        if self._client is None:
            factory = self.client_factory or GeminiClient
            self._client = factory(self.config)
        return self._client

    def view(self, page: str = "editor", state=None) -> dict:
        """The panel's context on `page`: cheap, no I/O beyond the .env read
        (and the log, when an undo moved a turn). A turn can be taken back
        from here while its step is the newest of the ring the page edits:
        `state`'s song on the Song page, the sound on Synths."""
        self._refresh_config()
        if self._follow_steps():
            self._save_log()
        reason = self.unavailable_reason()
        turns = self.chat_turns()[-MAX_TURNS_SHOWN:]
        undo = None
        if state is not None and page in ("editor", "song"):
            undo = (self.song_turn if page == "song" else self.sound_turn)(state)
        # the budget's money: its priced turns, "+" when some had no price,
        # nothing at all when none had one (no estimate beats a wrong one)
        cost = money(self.cost_usd) if self.tokens_used else ""
        if self.unpriced_turns:
            cost = f"{cost}+" if self.cost_usd else ""
        return {
            "available": not reason,
            "reason": reason,
            "model": self.config.model,
            "tokens_used": self.tokens_used,
            "token_budget": self.config.token_budget,
            "cost": cost,
            "money": money,
            "turns_used": self.turns_used,
            "turn_budget": self.config.turn_budget,
            "busy": self.busy,
            "page": page,
            "turns": turns,
            "undo": undo if undo in turns else None,
            "chat": self.chat,
            "chats": self.chats(),
            "chips": CHIPS,
            "audio": self.config.audio,
        }

    # -- a turn --------------------------------------------------------------
    def _clip(self, result) -> bytes | None:
        cfg = self.config
        return ctx.audio_clip(result, stereo=cfg.audio_stereo) if cfg.audio else None

    def begin(self, svc, request, message: str):
        """Under the studio lock. A `Response` (a toast) when the turn can't
        start, else `run`: a no-argument callable the route hands to
        `OutsideLock`."""
        from ..render import RenderError

        text = clean_message(message)
        if not text:
            return svc.toast("Tell the agent what to change first.")
        if svc.view_of(request) != "editor":
            return svc.toast("The sound agent works on Synths.")
        if refused := self._take_up():
            return svc.toast(refused)
        try:
            s = svc.state
            result = svc.render("editor")
            before = ctx.measure(result)
            clip = self._clip(result)
            described = ctx.describe(s)
        except RenderError as err:
            self.busy = False
            return svc.toast(str(err))
        except Exception:
            self.busy = False
            raise
        turn = Turn(
            self._next_id,
            text,
            before=before,
            active_layer=s.active_layer,
            track=s.song_edit_track,
            hand=s.hand_live,
            about=s.patch.name or "Untitled",
            chat=self.chat,
            at=time(),
        )
        self._next_id += 1

        def run():
            try:
                self._run(svc, turn, _Live(svc, turn), described, clip)
            finally:
                with s.lock:
                    response = self._finish(svc, request, turn)
            return response

        return run

    def _take_up(self) -> str:
        """Start on a request: "" when it may (`busy` is then this one's), else
        why not."""
        self._refresh_config()
        if reason := self.unavailable_reason():
            return f"Sound agent unavailable. {reason}"
        spent = ""
        if self.tokens_used >= self.config.token_budget:
            spent = f"{self.config.token_budget:,} tokens"
        elif self.turns_used >= self.config.turn_budget:
            spent = f"{self.config.turn_budget} requests"
        if spent:
            return f"The Assistant has used its budget of {spent}. {NEW_BUDGET}"
        with self._guard:
            if self.busy:
                return "The agent is still working on the last request."
            self.busy = True
        return ""

    def design(self, svc, track: dict, words: str) -> tuple[Turn, dict]:
        """A turn on a song track's sound (`routes/song_ask`), outside the
        lock: the turn, which is not put in the chat (the request it is part
        of is), and {"was", "sound"}: the track's patch, curves and FX before
        and after, for the song to take. `track` is the one to start from. A
        turn that could not start, or failed, says so in `error`; what it had
        made by then is in "sound". It counts against the budget."""
        turn = Turn(0, clean_message(words), where="song", about=track["name"])
        stage = _OnTrack(svc, turn, track)
        made = {"was": copy.deepcopy(stage.sound), "sound": stage.sound}
        turn.error = self._take_up()
        if turn.error:
            return turn, made
        s = svc.state
        try:
            with s.lock, s.track_draft(track["id"], stage.sound):
                described = ctx.describe_track(s, s.song, track)
                if stage.measures:
                    turn.before = ctx.measure(svc.render("editor"))
            # no clip: the Song page says its audio never leaves the machine
            self._run(svc, turn, stage, described, None)
        except Exception as err:  # noqa: BLE001 - the request it is part of goes on
            turn.error = "the sound could not be played"
            log.warning("track turn: %s", scrub(str(err), self.config.secrets()))
        finally:
            with s.lock:
                self._book(turn)
                self._save_log()
        return turn, made | {"sound": stage.sound}

    def _run(self, svc, turn: Turn, stage: _Live | _OnTrack, described: str, clip):
        """Outside the lock: the model calls. Each round of tool calls is
        applied, rendered and measured on `stage`, under the lock. An error
        ends the turn and is its `error`."""
        from ..render import RenderError

        cfg = self.config
        expect = ctx.expectations(turn.request) if stage.measures else []
        prompt = f"Request: {turn.request}\n\nCurrent sound:\n{described}"
        if turn.before:
            heard = ctx.features_text(turn.before)
            prompt += f"\n\nMeasured (the loop as the user hears it): {heard}"
        if expect:
            prompt += "\nDirections to verify: " + ", ".join(
                f"{f} {'up' if sgn > 0 else 'down'}" for f, sgn, _t in expect
            )
        if clip:
            prompt += "\n" + ctx.clip_note(clip)
        system = ctx.SYSTEM.format(rounds=cfg.max_rounds) + stage.system
        tools = declarations(stage.tools)
        history: list = [UserTurn(prompt, clip)]
        deadline = monotonic() + cfg.turn_deadline_s
        turn.cost_usd = 0.0
        try:
            client = self.client()
            while True:
                remaining = deadline - monotonic()
                if remaining < 2.0:
                    raise AgentError("the turn ran out of time", kind="timeout")
                allow = turn.rounds < cfg.max_rounds
                reply = client.generate(
                    system=system,
                    history=history,
                    tools=tools,
                    allow_tools=allow,
                    timeout_s=min(cfg.timeout_s, remaining),
                )
                turn.tokens += max(0, int(reply.tokens))
                turn.tokens_cached += max(0, int(reply.tokens_cached_in))
                turn.model = reply.model or cfg.model
                cost = reply_cost(reply, cfg.price(turn.model))
                if cost is None or turn.cost_usd is None:
                    turn.cost_usd = None
                else:
                    turn.cost_usd += cost
                history.append(reply)
                if not reply.calls or not allow:
                    turn.reply = reply.text[: limits.MAX_AGENT_REPLY_CHARS]
                    break
                turn.rounds += 1
                results = []
                after_clip, render_note = None, ""
                with stage.round() as s:
                    for i, call in enumerate(reply.calls):
                        if i >= MAX_CALLS_PER_ROUND:
                            res = {"ok": False, "error": "too many calls in one round"}
                        elif said := stage.refuses(call):
                            res = {"ok": False, "error": said}
                        else:
                            res = apply_call(s, svc, call.name, call.args)
                        for note in res.get("notes") or []:
                            turn.notes.append(f"{call.name}: {note}")
                        if not res.get("ok"):
                            turn.notes.append(f"{call.name}: {res.get('error')}")
                        results.append((call, res))
                    try:
                        if stage.measures:
                            rendered = svc.render("editor")
                            turn.after = ctx.measure(rendered)
                            after_clip = self._clip(rendered) if clip else None
                    except RenderError as err:
                        render_note = f"The render failed: {err}. Undo that change."
                turn.checks = (
                    ctx.check(expect, turn.before, turn.after) if turn.after else []
                )
                left = cfg.max_rounds - turn.rounds
                feedback = render_note
                if not render_note and turn.after:
                    now = ctx.features_text(turn.after)
                    feedback = f"Measured after these changes: {now}. "
                    feedback += ctx.check_text(turn.checks)
                feedback += (
                    f" You have {left} more round(s) of tool calls."
                    if left
                    else " No more tool calls: reply with your short summary."
                )
                history.append(ToolTurn(results, feedback, after_clip))
        except AgentError as err:
            turn.error = err.message
        except Exception as err:  # noqa: BLE001 - never a 500 with a key in it
            turn.error = "the agent failed unexpectedly"
            log.warning(
                "agent turn failed: %s",
                scrub(f"{type(err).__name__}: {err}", cfg.secrets()),
            )

    def _book(self, turn: Turn) -> None:
        """Under the lock: what a turn used, and the next may start."""
        self.busy = False
        self.tokens_used += turn.tokens
        self.turns_used += 1
        if turn.cost_usd is not None:
            self.cost_usd += turn.cost_usd
        elif turn.tokens:
            self.unpriced_turns += 1

    def _finish(self, svc, request, turn: Turn):
        """Under the lock: book the turn, stash what it replaced, answer
        with the page (its drawer shows the turn) and, on an error, a toast."""
        import json

        s = svc.state
        self._book(turn)
        if turn.snap is not None and _moved(s, turn):
            # what earlier rounds did went with its own layer; the undo ring,
            # the stash and the song track here now are another sound's
            turn.changes = self._changes_left(s, turn)
            s.save()
        elif turn.snap is not None:
            after = ctx.snapshot(s)
            turn.changes = ctx.diff(turn.snap, after)
            turn.patch_after = after["patch"]
            if turn.changes:
                before_patch = Patch.from_dict(turn.snap["patch"])
                s.slot_prev = before_patch  # "Before last load" brings back
                s.stack_prev = {  # the whole stack the turn replaced
                    "layers": turn.snap["layers"],
                    "main_fx": turn.snap["layers"][s.active_layer].get("fx") or [],
                    "curves": turn.snap["curves"],
                }
                mirror = getattr(s, "mirror_patch_to_track", None)
                if mirror is not None:
                    mirror()
                s.save()
            elif len(turn.steps) == 1:  # it ended where it began: no step
                s.drop_undo_step(turn.steps.pop())
        if turn.error and not turn.reply:
            turn.reply = ""
        self.turns.append(turn)
        # the snapshots A/B and "onto a layer" read: the newest few only
        for old in self.turns[:-SNAPS_KEPT]:
            old.snap = None
        del self.turns[: -limits.MAX_AGENT_LOG_TURNS]
        self._save_log()
        resp = svc.full_page_with_preview(request)
        if turn.error and resp.status_code == 200:
            trig = json.loads(resp.headers.get("HX-Trigger") or "{}")
            kept = " (its changes so far were kept)" if turn.changes else ""
            trig["studio-toast"] = {
                "message": f"Sound agent: {turn.error}{kept}",
                "kind": "error",
            }
            resp.headers["HX-Trigger"] = json.dumps(trig)
        return resp

    @staticmethod
    def _changes_left(s, turn: Turn) -> list[str]:
        """The changes of a turn whose layer is no longer the edited one,
        read off the slot it was put away in. (A song track's edit and the
        other hand's have no slot here: nothing to list, and nothing to undo
        from here.)"""
        elsewhere = turn.track is not None or s.song_edit_track is not None
        if elsewhere or s.hand_live != turn.hand:
            return []
        i, after = turn.active_layer, ctx.snapshot(s)
        put_away = after["layers"][i]
        after["patch"] = put_away.get("patch") or turn.snap["patch"]
        after["curves"] = put_away.get("curves") or {}
        after["active_layer"] = i
        # the layer edited now is the player's: never listed as the turn's
        after["layers"][s.active_layer] = turn.snap["layers"][s.active_layer]
        turn.patch_after = after["patch"]
        return ctx.diff(turn.snap, after)

    # -- after a turn ----------------------------------------------------------
    def standing(self, state, turn: str = "") -> tuple[Turn | None, str]:
        """The turn that can be undone, compared or moved to a layer from
        Synths (`turn`: the one whose button was pressed), or None and why
        not."""
        t = self.sound_turn(state)
        if t is not None and turn in ("", str(t.id)) and not t.undone:
            return t, ""
        return (
            None,
            "The sound has been edited since: Ctrl+Z goes back a step at a time.",
        )

    def store_ab(self, svc, turn: str = "") -> str | None:
        """A = the sound before the newest turn, B = after it. An error
        message, or None."""
        s = svc.state
        t, err = self.standing(s, turn)
        if t is None:
            return err
        if t.snap is None:
            return "That change is too old to compare: Ctrl+Z still takes it back."
        s.slot_a = Patch.from_dict(t.snap["patch"])
        s.slot_b = s.patch
        s.ab_live = "b"  # what plays now is the turn's result
        s.save()
        return None

    def apply_to_layer(self, svc, target: str, turn: str = "") -> str | None:
        """Move the edited sound onto another layer (a new one, following the
        main lane, or slot `target` 1-3), and put the edited layer back to how
        it was before the newest turn: one undo step."""
        s = svc.state
        t, err = self.standing(s, turn)
        if t is None:
            return err
        if t.snap is None:
            return "That change is too old to move: Ctrl+Z still takes it back."
        result = s.patch
        if target == "new":
            if s.free_slot() is None:
                return "Every layer holds a sound: clear one first (✕)."
        elif target not in ("1", "2", "3") or int(target) > len(s.layers):
            return "Pick a layer 1-3."
        elif int(target) - 1 == s.active_layer:
            return "That's the layer being edited: pick another one."
        with s.sound_step():
            if target == "new":
                s.add_layer(result, [], select=False, octave=0, gain=1.0)
            elif s.layers[i := int(target) - 1].get("patch"):
                s.layers[i] = {**s.layers[i], "patch": result.to_json()}
            else:
                from ..state import _empty_layer

                if s.main_layer is None:
                    s.main_layer = s.main_index()
                s.layers[i] = {
                    **_empty_layer(),
                    "patch": result.to_json(),
                    "follow": {"octave": 0},
                }
            s.patch = Patch.from_dict(t.snap["patch"])
        for step in t.steps:  # the edited layer is back where the turn found it
            step["undone"] = True
        t.undone = True
        s.save()
        self._save_log()
        return None
