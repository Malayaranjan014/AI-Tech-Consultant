from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from .models import Project


class Store:
    def __init__(self, d: str, persist: bool = True):
        self.dir, self.persist, self.mem = Path(d), persist, {}
        if persist:
            self.dir.mkdir(parents=True, exist_ok=True)

    def create(self, name: str, client: str) -> Project:
        p = Project(id=uuid.uuid4().hex[:8], name=name, client=client)
        self.save(p)
        return p

    def get(self, pid: str) -> Project:
        if not self.persist:
            return self.mem[pid]
        f = self.dir / f"{pid}.json"
        if not f.exists() or not pid.isalnum():
            raise KeyError(pid)
        return Project.model_validate_json(f.read_text())

    def save(self, p: Project) -> None:
        if not self.persist:
            self.mem[p.id] = p
            return
        tmp = self.dir / f"{p.id}.json.tmp"
        tmp.write_text(p.model_dump_json())
        os.replace(tmp, self.dir / f"{p.id}.json")

    def all(self) -> list[Project]:
        return [self.get(f.stem) for f in sorted(self.dir.glob("*.json"))] if self.persist else list(self.mem.values())
