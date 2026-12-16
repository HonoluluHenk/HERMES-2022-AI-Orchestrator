"""Find the Word template of a document: the project's own one, or the official one."""
import re
import unicodedata
import zipfile
from pathlib import Path, PurePosixPath

import state


def slug(text):
    """File name as hermes.admin.ch writes it: 'Prüfprotokoll' -> 'pruefprotokoll'."""
    text = text.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9.]+", "-", text).strip("-")


def search(place, names):
    """Return the bytes of the first matching file in a folder or ZIP file, or None."""
    if place.is_dir():
        files = sorted(p for p in place.rglob("*") if p.is_file())
        for file in files:
            if file.name.lower() in names:
                return file.read_bytes()
        archives = [f for f in files if f.suffix.lower() == ".zip"]
    else:
        archives = [place]
    for archive in archives:
        try:
            with zipfile.ZipFile(archive) as content:
                for member in content.namelist():
                    if PurePosixPath(member).name.lower() in names:
                        return content.read(member)
        except zipfile.BadZipFile:
            raise state.Invalid(f"{archive} is not a ZIP file")
    return None


def find(project, item, place):
    """Return the template's bytes."""
    own = (project.config.get("templates") or {}).get(item)
    if own:
        file = project.folder / own
        if not file.exists():
            raise state.Invalid(f"{file} not found; it is named under 'templates' in customization.yml")
        return file.read_bytes()
    if item in project.custom:
        raise state.Invalid(f"'{item}' is your own document, so it has no official template; "
                            "name a Word file for it under 'templates' in customization.yml")
    entry = project.entries[f"outcome/{item}"]
    if not entry.get("template"):
        raise state.Invalid(f"HERMES has no Word template for '{item}'")
    stem = entry["template"].rsplit(".", 1)[0] if project.lang == "en" else slug(entry["names"][project.lang])
    place = Path(place) if place else project.folder / "templates"
    found = search(place, {f"{stem}.dotx", f"{stem}.docx"}) if place.exists() else None
    if found is None:
        raise state.Invalid(f"template {stem}.dotx not found in {place}. Download it from "
                            f"{entry['links'][project.lang]} and put it there, or use --templates")
    return found
