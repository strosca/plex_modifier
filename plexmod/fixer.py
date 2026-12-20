"""Umbenennen/Verschieben mit Vorschau, Journal und Rückgängig-Funktion."""
from __future__ import annotations

import errno
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

from . import naming as N


class PlanError(Exception):
    pass


def _inside(path: Path, roots: list[Path]) -> bool:
    rp = os.path.realpath(path)
    for r in roots:
        rr = os.path.realpath(r)
        try:
            if os.path.commonpath([rp, rr]) == rr and rp != rr:
                return True
        except ValueError:
            continue
    return False


def _raw_ext(name: str) -> str:
    """Endung in Original-Schreibweise (".VOB" bleibt ".VOB")."""
    stem, _ = N.split_ext(name)
    return name[len(stem):]


def _same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


class Fixer:
    def __init__(self, config, scanner) -> None:
        self.config = config
        self.scanner = scanner
        self.journal_path = config.data_dir / "journal.json"
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ Journal
    def _load_journal(self) -> list:
        if not self.journal_path.exists():
            return []
        try:
            return json.loads(self.journal_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def _save_journal(self, j: list) -> None:
        j = j[-5000:]  # Grundlage für den Export der Umbenennungen, daher großzügig
        tmp = self.journal_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.journal_path)

    def journal(self) -> list:
        """Alle Aktionen, älteste zuerst."""
        with self.lock:
            return self._load_journal()

    def history(self) -> list:
        return list(reversed(self._load_journal()))

    # ------------------------------------------------------------------ Planung
    def target_from_request(self, it: dict, req: dict) -> dict:
        title = N.sanitize_title(req.get("title") or "")
        if not title:
            raise PlanError("Titel fehlt")
        try:
            year = int(req.get("year")) if req.get("year") else None
        except ValueError as exc:
            raise PlanError("Jahr ungültig") from exc
        if not year or year < 1880 or year > N.max_year():
            raise PlanError("Bitte ein gültiges Erscheinungsjahr angeben – Plex braucht es zur Zuordnung.")
        edition = (req.get("edition") or "").strip() or None
        id_tag = None
        tag_mode = req.get("id_tag", self.config["folder_id_tag"])
        if tag_mode == "tmdb" and req.get("tmdb_id"):
            id_tag = f"tmdb-{int(req['tmdb_id'])}"
        elif tag_mode == "imdb" and req.get("imdb_id"):
            id_tag = f"imdb-{req['imdb_id']}"
        return {"title": title, "year": year, "edition": edition, "id_tag": id_tag,
                "folder": N.build_folder_name(title, year, edition, id_tag),
                "trash_junk": bool(req.get("trash_junk", True))}

    def plan(self, it: dict, target: dict) -> dict:
        """Erzeugt die Liste der Operationen, ohne etwas zu ändern."""
        lib = Path(it["library"])
        cur_dir = Path(it["dir_abs"])
        folder = target["folder"]
        tdir = lib / folder
        ops: list[dict] = []
        warnings: list[str] = []
        merge = False  # Zielordner existiert schon ohne Film -> Dateien hineinverschieben

        if it["owns_folder"]:
            if cur_dir != tdir:
                if tdir.exists() and not _same_file(tdir, cur_dir):
                    vids = [p for p in tdir.iterdir() if p.is_file() and p.suffix.lower() in N.VIDEO_EXT]
                    if vids:
                        raise PlanError(f"Zielordner „{folder}“ enthält bereits einen Film ({vids[0].name}) – "
                                        "vermutlich ein Duplikat, siehe Bereich „Duplikate“.")
                    merge = True
                    warnings.append(f"Ordner „{folder}“ existiert schon (ohne Film) – die Dateien werden "
                                    "hineinverschoben, vorhandene Dateien bleiben unangetastet.")
                else:
                    ops.append({"op": "move", "src": str(cur_dir), "dst": str(tdir), "kind": "dir"})
            base = cur_dir if merge else tdir
            if it["depth"] > 1:
                ops_parent = cur_dir.parent
                ops.append({"op": "rmdir_if_empty", "path": str(ops_parent)})
        else:
            if tdir.exists():
                vids = [p for p in tdir.iterdir() if p.is_file() and p.suffix.lower() in N.VIDEO_EXT]
                if vids:
                    raise PlanError(f"Zielordner „{folder}“ existiert bereits und enthält einen Film "
                                    f"({vids[0].name}) – vermutlich ein Duplikat.")
            else:
                ops.append({"op": "mkdir", "path": str(tdir)})
            base = cur_dir  # Dateien werden direkt mit neuem Namen ins Ziel verschoben

        def dst_of(name: str) -> Path:
            return tdir / name

        def src_of(name: str) -> Path:
            return (tdir if it["owns_folder"] and not merge else base) / name

        files = it["files"]
        parts = [f["part"] for f in files]
        multipart = len(files) > 1 and all(parts) and len(set(parts)) == len(parts)
        new_names: dict[str, str] = {}
        used: set = set()
        for idx, f in enumerate(files):
            ext = _raw_ext(f["name"])
            if len(files) == 1:
                stem = folder
            elif multipart:
                stem = N.build_file_stem(folder, f["part"])
            else:
                label = self._version_label(f, idx)
                stem = f"{folder} - {label}"
                while stem.lower() + ext in used:
                    label += "+"
                    stem = f"{folder} - {label}"
            new = stem + ext
            used.add(new.lower())
            new_names[f["name"]] = new

        # Sidecars: Untertitel, Bilder, NFO mit passendem Präfix
        video_stems = {N.split_ext(o)[0]: N.split_ext(n)[0] for o, n in new_names.items()}
        prim_new_stem = N.split_ext(new_names[it["primary"]])[0]
        is_mediathek = bool((it.get("file_parse") or {}).get("mediathek"))
        for coll in ("subs", "images", "nfos"):
            for name in it[coll]:
                stem = N.split_ext(name)[0]
                ext = _raw_ext(name)
                new = None
                for old_stem, new_stem in sorted(video_stems.items(), key=lambda kv: -len(kv[0])):
                    if stem.lower().startswith(old_stem.lower()):
                        rest = stem[len(old_stem):]
                        if coll == "subs" and not rest and is_mediathek:
                            rest = ".de"  # Mediathek-Untertitel sind deutsch, Plex braucht das Kürzel
                        new = new_stem + rest + ext
                        break
                if new is None and coll == "subs":
                    new = prim_new_stem + N.subtitle_suffix(os.path.basename(name), "") + ext
                    if "/" in name:
                        sub_dir = str(tdir / name.split("/")[0])
                        if not any(o.get("path") == sub_dir for o in ops):
                            ops.append({"op": "rmdir_if_empty", "path": sub_dir})
                if new is None:
                    continue
                if new.lower() in used:
                    warnings.append(f"„{name}“ würde mit einer anderen Datei kollidieren und bleibt unverändert.")
                    new_names[name] = name
                    used.add(name.lower())
                    continue
                used.add(new.lower())
                new_names[name] = new

        for old, new in new_names.items():
            src = src_of(old)
            dst = dst_of(new)
            if str(src) != str(dst):
                ops.append({"op": "move", "src": str(src), "dst": str(dst), "kind": "file"})

        if it["owns_folder"] and target.get("trash_junk") and it["junk"]:
            for name in it["junk"]:
                ops.append({"op": "trash", "src": str((cur_dir if merge else tdir) / name)})

        if merge:
            # restliche Ordnerinhalte (Poster, Extras) mitnehmen, sofern im Ziel noch nicht vorhanden
            for name in list(it.get("folder_files") or []) + list(it.get("extras_dirs") or []):
                if (tdir / name).exists():
                    warnings.append(f"„{name}“ gibt es im Zielordner schon – bleibt im alten Ordner.")
                else:
                    ops.append({"op": "move", "src": str(cur_dir / name), "dst": str(tdir / name),
                                "kind": "dir" if (cur_dir / name).is_dir() else "file"})

        if (not it["owns_folder"] or merge) and not it["in_root"]:
            ops.append({"op": "rmdir_if_empty", "path": str(cur_dir)})

        # Reihenfolge: Ordner-Move zuerst, dann Dateien, rmdir zuletzt
        order = {"mkdir": 0, "move": 1, "trash": 2, "rmdir_if_empty": 3}
        ops.sort(key=lambda o: (order[o["op"]], 0 if o.get("kind") == "dir" else 1))
        for o in ops:
            for k in ("src", "dst", "path"):
                if k in o:
                    o[k + "_rel"] = os.path.relpath(o[k], lib)
        return {"item": it["id"], "library": str(lib), "folder": folder, "ops": ops, "warnings": warnings,
                "noop": not any(o["op"] in ("move", "mkdir", "trash") for o in ops)}

    @staticmethod
    def _version_label(f: dict, idx: int) -> str:
        m = f.get("media") or {}
        h = m.get("height")
        if h:
            return "2160p" if h >= 1600 else "1080p" if h >= 900 else "720p" if h >= 650 else "SD"
        p = N.parse_name(f["name"])
        return p.get("resolution") or f"Version {idx + 1}"

    def trash_plan(self, it: dict) -> dict:
        lib = Path(it["library"])
        ops = []
        if it["owns_folder"]:
            ops.append({"op": "trash", "src": it["dir_abs"]})
        else:
            d = Path(it["dir_abs"])
            for f in it["files"]:
                ops.append({"op": "trash", "src": str(d / f["name"])})
            for coll in ("subs", "images", "nfos"):
                for name in it[coll]:
                    ops.append({"op": "trash", "src": str(d / name)})
        for o in ops:
            o["src_rel"] = os.path.relpath(o["src"], lib)
        return {"item": it["id"], "library": str(lib), "ops": ops, "warnings": [], "noop": False}

    # ------------------------------------------------------------------ Ausführung
    def trash_root(self, lib: Path) -> Path:
        root = lib / self.config["trash_dir_name"]
        if not root.exists():
            root.mkdir(parents=True, exist_ok=True)
            try:
                (root / ".plexignore").write_text("*\n", encoding="utf-8")
            except OSError:
                pass
        return root

    def apply(self, plans: list[dict], label: str) -> dict:
        roots = [Path(p) for p in self.config.library_roots()]
        batch = {"id": uuid.uuid4().hex[:10], "time": time.time(), "label": label,
                 "ops": [], "errors": [], "undone": False}
        stamp = time.strftime("%Y-%m-%d_%H%M%S")
        with self.lock:
            for plan in plans:
                lib = Path(plan["library"])
                for op in plan["ops"]:
                    try:
                        done = self._exec(op, lib, roots, stamp)
                        if done:
                            done["library"] = str(lib)
                            done["item"] = plan.get("item")
                            batch["ops"].append(done)
                    except (OSError, PlanError) as exc:
                        batch["errors"].append(f"{op.get('src_rel') or op.get('path_rel')}: {exc}")
                        break  # restliche Ops dieses Films überspringen
            if batch["ops"] or batch["errors"]:
                j = self._load_journal()
                j.append(batch)
                self._save_journal(j)
        return batch

    def _check(self, p: Path, roots: list[Path]) -> None:
        if not _inside(p, roots):
            raise PlanError(f"Pfad liegt außerhalb der Bibliothek: {p}")

    def _exec(self, op: dict, lib: Path, roots: list[Path], stamp: str) -> Optional[dict]:
        kind = op["op"]
        if kind == "mkdir":
            p = Path(op["path"])
            self._check(p, roots)
            if p.exists():
                return None
            p.mkdir()
            return {"op": "mkdir", "path": str(p)}
        if kind == "move":
            src, dst = Path(op["src"]), Path(op["dst"])
            self._check(src, roots)
            self._check(dst, roots)
            if not src.exists():
                raise PlanError("Quelle existiert nicht mehr – bitte neu scannen")
            if dst.exists() and not _same_file(src, dst):
                raise PlanError(f"Ziel existiert bereits: {dst.name}")
            self._move(src, dst)
            return {"op": "move", "src": str(src), "dst": str(dst)}
        if kind == "trash":
            src = Path(op["src"])
            self._check(src, roots)
            if not src.exists():
                return None
            rel = os.path.relpath(src, lib)
            dst = self.trash_root(lib) / stamp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            n = 1
            while dst.exists():
                dst = dst.with_name(f"{dst.name}.{n}")
                n += 1
            self._move(src, dst)
            return {"op": "trash", "src": str(src), "dst": str(dst)}
        if kind == "rmdir_if_empty":
            p = Path(op["path"])
            if p == lib or not _inside(p, roots) or not p.is_dir():
                return None
            leftovers = [x for x in p.iterdir()]
            if all(x.is_file() and x.name.lower() in ("thumbs.db", ".ds_store", "desktop.ini")
                   for x in leftovers):
                for x in leftovers:
                    x.unlink()
                p.rmdir()
                return {"op": "rmdir", "path": str(p)}
            return None
        raise PlanError(f"Unbekannte Operation {kind}")

    @staticmethod
    def _move(src: Path, dst: Path) -> None:
        if dst.exists() and _same_file(src, dst):
            # nur Groß-/Kleinschreibung (case-insensitive FS): über Zwischenname
            tmp = src.with_name(src.name + ".plexmod-tmp")
            os.rename(src, tmp)
            os.rename(tmp, dst)
            return
        try:
            os.rename(src, dst)
        except OSError as exc:
            if exc.errno == errno.EXDEV:
                shutil.move(str(src), str(dst))
            else:
                raise

    def undo(self, batch_id: str) -> dict:
        roots = [Path(p) for p in self.config.library_roots()]
        with self.lock:
            j = self._load_journal()
            batch = next((b for b in j if b["id"] == batch_id), None)
            if not batch:
                raise PlanError("Eintrag nicht gefunden")
            if batch.get("undone"):
                raise PlanError("Wurde bereits rückgängig gemacht")
            errors = []
            for op in reversed(batch["ops"]):
                try:
                    if op["op"] in ("move", "trash"):
                        src, dst = Path(op["src"]), Path(op["dst"])
                        if not dst.exists():
                            raise PlanError(f"{dst.name} existiert nicht mehr (Papierkorb geleert?)")
                        if src.exists() and not _same_file(src, dst):
                            raise PlanError(f"{src.name} existiert bereits wieder")
                        self._check(src, roots)
                        src.parent.mkdir(parents=True, exist_ok=True)
                        self._move(dst, src)
                    elif op["op"] == "mkdir":
                        p = Path(op["path"])
                        if p.is_dir() and not any(p.iterdir()):
                            p.rmdir()
                    elif op["op"] == "rmdir":
                        Path(op["path"]).mkdir(parents=True, exist_ok=True)
                except (OSError, PlanError) as exc:
                    errors.append(str(exc))
            batch["undone"] = True
            batch["undo_errors"] = errors
            self._save_journal(j)
        return {"ok": not errors, "errors": errors}

    # ------------------------------------------------------------------ Papierkorb
    def trash_info(self) -> list[dict]:
        out = []
        for lib in self.config.library_roots():
            root = lib / self.config["trash_dir_name"]
            if not root.is_dir():
                continue
            size, count = 0, 0
            for dp, _dn, fn in os.walk(root):
                for f in fn:
                    if f == ".plexignore":
                        continue
                    try:
                        size += os.path.getsize(os.path.join(dp, f))
                        count += 1
                    except OSError:
                        pass
            out.append({"library": str(lib), "path": str(root), "size": size, "files": count})
        return out

    def empty_trash(self) -> dict:
        freed = 0
        with self.lock:
            for info in self.trash_info():
                root = Path(info["path"])
                for child in root.iterdir():
                    if child.name == ".plexignore":
                        continue
                    if child.is_dir():
                        shutil.rmtree(child, ignore_errors=True)
                    else:
                        child.unlink()
                freed += info["size"]
        return {"freed": freed}
