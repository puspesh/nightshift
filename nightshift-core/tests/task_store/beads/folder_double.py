"""A stand-in for the shared project-files folder, built from the two-container results (design.md, "What the
two-container test showed"), so checks 3 to 6 run again where files arrive late (beads v1, check 7).

- Each container sees its own writes at once, and another container's only once they arrive: up to 10 seconds
  after the file was closed (``delay``), in the order they were closed, never half-written.
- A file still open (being written) is visible to no other container.
- A rename replaces an existing name, as the real folder's does. The double records every rename over a file, edit
  or delete in ``self.overwrites``, so a test can assert none ever happened.
- An exclusive create is refused for a name that exists; there are no hard links.

Time is a ``SimClock`` the stores share, so a 10-second arrival costs no real time.
"""

from __future__ import annotations

import random


class SimClock:
    def __init__(self):
        self.t = 0.0
        self.on_sleep = []

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += max(float(s), 0.0)
        for fn in list(self.on_sleep):
            fn()

    def advance(self, s: float) -> None:
        self.sleep(s)


class SharedFolder:
    """The folder as all containers share it. ``view(name)`` is one container's view of it."""

    def __init__(self, clock: SimClock, delay=None, seed: int = 7):
        self.clock = clock
        rnd = random.Random(seed)
        self.delay = delay if callable(delay) else (lambda: rnd.uniform(1.2, 10.0)) if delay is None \
            else (lambda d=float(delay): d)
        self.versions: dict[str, list[dict]] = {}   # name -> [{data, writer, arrives, gone}]
        self.open: dict[str, str] = {}              # name -> writer, while being written
        self.last_arrival: dict[str, float] = {}    # writer -> when its last closed file arrives elsewhere
        self.overwrites: list[str] = []

    def view(self, container: str) -> "View":
        return View(self, container)

    # ---- what a container sees --------------------------------------------

    def _visible(self, rel: str, who: str) -> dict | None:
        for v in reversed(self.versions.get(rel, [])):
            if v["writer"] == who or v["arrives"] <= self.clock.now():
                return None if v["gone"] else v
        return None

    def _arrives(self, writer: str) -> float:
        t = max(self.clock.now() + self.delay(), self.last_arrival.get(writer, 0.0))  # in close order
        self.last_arrival[writer] = t
        return t

    # ---- the folder's own operations --------------------------------------

    def open_file(self, rel: str, writer: str, exclusive: bool = True) -> "Handle":
        """Open a file to write: nobody sees it, the writer included, until it is closed."""
        if exclusive and (rel in self.open or any(not v["gone"] for v in self.versions.get(rel, []))):
            raise FileExistsError(rel)
        if not exclusive and self.versions.get(rel):
            self.overwrites.append(f"edit {rel}")
        self.open[rel] = writer
        return Handle(self, rel, writer)

    def write_closed(self, rel: str, data: bytes, writer: str, exclusive: bool):
        h = self.open_file(rel, writer, exclusive)
        h.write(data)
        h.close()

    def rename(self, src: str, dst: str, writer: str):
        """Rename replaces: a name that exists anywhere is replaced, and that is recorded."""
        v = self._visible(src, writer)
        if v is None:
            raise FileNotFoundError(src)
        if any(not x["gone"] for x in self.versions.get(dst, [])):
            self.overwrites.append(f"rename over {dst}")
        t = self._arrives(writer)
        self.versions.setdefault(dst, []).append({"data": v["data"], "writer": writer, "arrives": t, "gone": False})
        self.versions[src].append({"data": b"", "writer": writer, "arrives": t, "gone": True})

    def delete(self, rel: str, writer: str):
        self.overwrites.append(f"delete {rel}")
        self.versions.setdefault(rel, []).append({"data": b"", "writer": writer, "arrives": self._arrives(writer),
                                                  "gone": True})

    def link(self, src: str, dst: str):
        raise OSError("no hard links on the shared folder")

    def names(self) -> dict:
        """Every name that exists now (for anyone), with its bytes: what a test lists before and after."""
        out = {}
        for rel, vs in self.versions.items():
            if vs and not vs[-1]["gone"]:
                out[rel] = vs[-1]["data"]
        return out


class Handle:
    def __init__(self, shared: SharedFolder, rel: str, writer: str):
        self.shared, self.rel, self.writer, self.buf = shared, rel, writer, b""

    def write(self, data: bytes):
        self.buf += bytes(data)

    def close(self):
        """Closed: whole, and on its way to other containers (in close order)."""
        self.shared.open.pop(self.rel, None)
        self.shared.versions.setdefault(self.rel, []).append(
            {"data": self.buf, "writer": self.writer, "arrives": self.shared._arrives(self.writer), "gone": False})


class View:
    """One container's view, with the same five methods as snapshot.Folder."""

    PART = ".part"

    def __init__(self, shared: SharedFolder, container: str):
        self.shared = shared
        self.who = container

    def list(self, sub: str) -> list[str]:
        prefix = sub.rstrip("/") + "/"
        out = set()
        for rel in self.shared.versions:
            if rel.startswith(prefix) and self.shared._visible(rel, self.who) is not None:
                first = rel[len(prefix):].split("/", 1)[0]
                if not first.endswith(self.PART):
                    out.add(first)
        return sorted(out)

    def read(self, rel: str) -> bytes | None:
        v = self.shared._visible(rel, self.who)
        return None if v is None else v["data"]

    def exists(self, rel: str) -> bool:
        return self.read(rel) is not None or self.read(rel + self.PART) is not None \
            or any(rel2.startswith(rel + "/") and self.shared._visible(rel2, self.who) is not None
                   for rel2 in self.shared.versions)

    def mkdir(self, sub: str) -> None:
        pass  # folders exist as soon as a file in them does

    def create(self, rel: str, data: bytes, between=None) -> None:
        if self.read(rel) is not None:
            raise ExistsError(rel)
        try:
            self.shared.write_closed(rel + self.PART, data, self.who, exclusive=True)
        except FileExistsError:
            raise ExistsError(rel + self.PART) from None
        if between:
            between()
        if self.read(rel) is not None:
            raise ExistsError(rel)
        self.shared.rename(rel + self.PART, rel, self.who)


def _exists_error():
    # The adapter's own Exists, so the store treats the double's refusal as the folder's.
    import importlib.util
    import sys
    from pathlib import Path
    name = "ns_task_store_beads_snapshot"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[3] / "adapters" / "task_store" / "beads" / "snapshot.py"
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name].Exists


ExistsError = _exists_error()
